# PulseBox Desk — Phase 10: Cloud Backend Migration & Deployment Guide

**Status:** Implementation Complete  
**Specification Reference:** [message_spec.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/message_spec.md)  
**Master Roadmap:** [ROADMAP.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/ROADMAP.md) Phase 10  
**Target Infrastructure:** AWS App Runner or AWS ECS Fargate + ALB (TLS Termination, WebSocket Ingress, Password-Protected Admin Console)

---

## ⚡ 1. Executive Summary

Phase 10 transitions PulseBox from a purely local development appliance to a production cloud backend hosted on AWS. In this architecture:
- Telemetry from GitHub and AWS Cost Explorer is processed continuously in a small, secure cloud container.
- The physical ESP32 Desk Device connects securely across the internet over encrypted WebSockets (`wss://<domain>/ws/device` on port 443).
- The Laptop Agent connects outbound over encrypted WebSockets (`wss://<domain>/ws/agent` on port 443) with zero incoming open ports.
- The Local Dashboard is protected by PBKDF2-HMAC-SHA256 password authentication (12+ characters), rate-limiting lockout protection, HttpOnly SameSite=Strict secure session cookies, and per-session CSRF tokens.

```mermaid
flowchart TD
    subgraph Workstation["Developer Workstation"]
        Browser["Admin Browser\nHTTPS /"]
        Agent["Laptop Agent\nOutbound WSS /ws/agent\n(Zero Listening Ports)"]
    end

    subgraph Internet["Public Internet (Encrypted TLS 443)"]
        ESP32["ESP32 Touchscreen Device\nWSS /ws/device"]
    end

    subgraph AWS["AWS Cloud Backend (App Runner or ECS + ALB)"]
        TLS["TLS 1.2/1.3 Termination\n(ACM Certificate / App Runner Managed TLS)"]
        Health["/health Check"]
        Auth["AdminAuthManager\nPBKDF2-HMAC-SHA256\nRate-Limit Lockout\nHttpOnly Secure Cookie\nCSRF Defense"]
        WS["Device & Agent\nWebSocket Gateway\n/ws/device & /ws/agent"]
        API["Admin API & Dashboard\n/api/admin/* & Static UI"]
        Cost["Tagged AWS Cost Explorer\nProject=PulseBox"]
    end

    ESP32 -->|WSS :443| TLS
    Agent -->|WSS :443| TLS
    Browser -->|HTTPS :443| TLS

    TLS --> Health
    TLS --> WS
    TLS --> Auth
    Auth --> API
    API --> Cost
```

---

## 🛡️ 2. Cloud Security Controls

When running in `CLOUD_MODE=true`:
1. **Password Protection**:
   - Access to `/api/admin/*` and the web dashboard strictly requires logging in with `ADMIN_PASSWORD` (minimum 12 characters).
   - In-memory PBKDF2-HMAC-SHA256 hashing (100,000 iterations) with cryptographic 16-byte salt.
   - 5 consecutive failed attempts trigger a 60-second lockout (`ERR_RATE_LIMITED`, HTTP 429).
2. **Session Security & TLS**:
   - Cryptographically random session tokens stored in `HttpOnly`, `SameSite=Strict`, `Secure=True` cookies.
   - All state-changing endpoints (`POST`, `PUT`, `DELETE`) require a valid `X-CSRF-Token` header.
3. **DNS Rebinding & Cross-Origin Defense**:
   - `ALLOWED_HOSTS`: Enforces incoming `Host` header against configured patterns (e.g. `*.awsapprunner.com`, `pulsebox.mydomain.com`). Rejects unauthorized host headers with HTTP 403.
   - `ALLOWED_ORIGINS`: Verifies that browser fetch requests originate only from approved origins.
4. **Optional Source IP Allowlisting**:
   - `ADMIN_ALLOWED_IPS`: Comma-separated list of individual IPs or CIDR subnets (e.g. `203.0.113.4,198.51.100.0/24`). When configured, only traffic originating from these addresses can reach `/api/admin/*`. If unset, access is protected by password authentication.

---

## 🚀 3. Deployment Option A: AWS App Runner (Recommended)

AWS App Runner provides fully managed container execution, automated TLS certificate provisioning, native WebSocket support, and automatic scaling.

### Step 1: Authenticate and Create ECR Repository

```bash
# Set AWS Region and Account ID
export AWS_REGION="us-east-1"
export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

# Deploy CloudFormation template (creates ECR repo and IAM roles)
aws cloudformation deploy \
  --template-file infra/cloud-apprunner.yml \
  --stack-name pulsebox-cloud \
  --region $AWS_REGION \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
    AdminPassword="<choose a password of at least 16 characters>" \
    AgentToken="<run tools/generate_token.py and paste the result>" \
    UseMocks="true"
```

### Step 2: Build and Push Docker Image

```bash
# Log in to ECR
aws ecr get-login-password --region $AWS_REGION | \
  docker login --username AWS --password-stdin ${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com

# Build the container image
docker build -t pulsebox-backend ./backend

# Tag and push
docker tag pulsebox-backend:latest ${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/pulsebox-backend:latest
docker push ${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/pulsebox-backend:latest
```

### Step 3: Retrieve Public Endpoints

Once the App Runner service transitions to `RUNNING`:

```bash
aws cloudformation describe-stacks \
  --stack-name pulsebox-cloud \
  --region $AWS_REGION \
  --query "Stacks[0].Outputs" \
  --output table
```

You will receive:
- **`ServiceUrl`**: `https://<random-id>.<region>.awsapprunner.com`
- **`DeviceWebSocketUrl`**: `wss://<random-id>.<region>.awsapprunner.com/ws/device`
- **`AgentWebSocketUrl`**: `wss://<random-id>.<region>.awsapprunner.com/ws/agent`

---

## 🏢 4. Deployment Option B: AWS ECS Fargate + Application Load Balancer

For enterprise architectures requiring a private VPC, custom ACM certificates, and Application Load Balancers:

```bash
# Deploy ECS Fargate Stack
aws cloudformation deploy \
  --template-file infra/cloud-ecs-fargate.yml \
  --stack-name pulsebox-ecs \
  --region $AWS_REGION \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
    CertificateArn="arn:aws:acm:us-east-1:123456789012:certificate/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" \
    ContainerImage="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/pulsebox-backend:latest" \
    AdminPassword="<choose a password of at least 16 characters>" \
    AgentToken="<run tools/generate_token.py and paste the result>" \
    AllowedHosts="pulsebox.yourdomain.com" \
    UseMocks="true"
```

---

## 📟 5. Connecting Physical ESP32 Hardware to the Cloud Backend

To direct your physical ESP32 Desk device to the cloud backend over encrypted TLS:

1. Open `firmware/src/config.h` (or add `-D` flags in `firmware/platformio.ini`):
   ```cpp
   #define BACKEND_DEFAULT_HOST  "your-service.awsapprunner.com"
   #define BACKEND_PORT          443
   #define BACKEND_WS_PATH       "/ws/device"
   #define BACKEND_USE_SSL       true
   ```
2. Upload the firmware to the ESP32:
   ```bash
   cd firmware
   pio run --target upload
   ```
3. On first boot, the ESP32 connects to `wss://your-service.awsapprunner.com/ws/device`, generates a 6-digit PIN, and displays:
   ```text
   PAIRING REQUIRED
   PIN: 849201
   ```
4. Open your cloud dashboard (`https://your-service.awsapprunner.com/`), log in with `ADMIN_PASSWORD`, and approve PIN `849201`.
5. The ESP32 saves the issued token to NVS `Preferences` and begins streaming live cloud telemetry.

---

## 💻 6. Connecting Laptop Agent to the Cloud Backend

Update your local agent configuration in `agent/config.json`:

```json
{
  "backend_ws_url": "wss://your-service.awsapprunner.com/ws/agent",
  "agent_token": "<agent_token>",
  "repos": [
    {
      "project_id": "core-api",
      "path": "C:\\path\\to\\repo"
    }
  ]
}
```

Run the agent daemon:
```bash
python agent/agent.py
```
The agent establishes an outbound TLS connection (`wss://...`), requires zero open incoming ports on your workstation, and dispatches git push operations upon touch requests.

---

## 🧹 7. Teardown & Clean Up Commands

To stop cloud billing and delete all allocated resources:

### Teardown Option A (App Runner):
```bash
# Delete the CloudFormation stack
aws cloudformation delete-stack --stack-name pulsebox-cloud --region $AWS_REGION

# Wait for deletion
aws cloudformation wait stack-delete-complete --stack-name pulsebox-cloud --region $AWS_REGION

# Delete the ECR images and repository
aws ecr delete-repository --repository-name pulsebox-backend --region $AWS_REGION --force
```

### Teardown Option B (ECS Fargate + ALB):
```bash
aws cloudformation delete-stack --stack-name pulsebox-ecs --region $AWS_REGION
aws cloudformation wait stack-delete-complete --stack-name pulsebox-ecs --region $AWS_REGION
```
