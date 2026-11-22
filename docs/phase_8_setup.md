# PulseBox Desk — Phase 8 AWS Setup & Teardown Guide

> [!WARNING]
> **IMPORTANT SPENDING NOTICE**: AWS Budgets only alert and do not cap spending. Setting a budget does NOT automatically stop resources or cap charges; you must act upon alerts to prevent unexpected costs.
>
> **SECURITY DIRECTIVES**:
> - **NO REAL CREDENTIALS IN CODE OR REPOSITORY**: Never commit AWS access keys, secret keys, session tokens, or account IDs to git.
> - **ZERO ROOT USAGE**: Never use your AWS root account for running services or CLI operations. At startup, PulseBox verifies caller identity and refuses to run under root credentials.
> - **KEYLESS DEPLOYMENTS**: Deployments from GitHub Actions use ephemeral OpenID Connect (OIDC) JWT tokens. Long-lived AWS secret access keys are strictly prohibited in GitHub Actions.

---

## Execution Order

1. [Step 1: Create an AWS Budget Alert](#step-1-create-an-aws-budget-alert)
2. [Step 2: Enable Cost Explorer and Wait for It](#step-2-enable-cost-explorer-and-wait-for-it)
3. [Step 3: Create a Dedicated IAM User or Profile for Cost Reading (`ce:GetCostAndUsage` only)](#step-3-create-a-dedicated-iam-user-or-profile-for-cost-reading)
4. [Step 4: Deploy the CloudFormation Stack](#step-4-deploy-the-cloudformation-stack)
5. [Step 5: Activate the `Project` Cost Allocation Tag and Wait Up to 24 Hours](#step-5-activate-the-project-cost-allocation-tag)
6. [Step 6: Create the Throwaway Repo with the Sample Site](#step-6-create-the-throwaway-repo-with-the-sample-site)
7. [Step 7: Add GitHub Repository Variables](#step-7-add-github-repository-variables)
8. [Step 8: Run the First Deploy from the Desk](#step-8-run-the-first-deploy-from-the-desk)
9. [Step 9: Full Teardown with Exact Commands](#step-9-full-teardown-with-exact-commands)

---

## Step 1: Create an AWS Budget Alert

> [!NOTE]
> AWS Budgets only alert and do not cap spending. They provide email notifications when forecasted or actual spend crosses thresholds.

Create a $5.00 monthly cost budget alert:

```bash
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

cat << 'EOF' > budget.json
{
  "BudgetLimit": {
    "Amount": "5.0",
    "Unit": "USD"
  },
  "BudgetName": "pulsebox-hard-stop-guard",
  "BudgetType": "COST",
  "CostTypes": {
    "IncludeCredit": false,
    "IncludeDiscount": true,
    "IncludeOtherSubscription": true,
    "IncludeRecurring": true,
    "IncludeRefund": false,
    "IncludeSubscription": true,
    "IncludeSupport": true,
    "IncludeTax": true,
    "IncludeUpfront": true,
    "UseBlended": false
  },
  "TimeUnit": "MONTHLY"
}
EOF

cat << 'EOF' > notifications.json
[
  {
    "Notification": {
      "ComparisonOperator": "GREATER_THAN",
      "NotificationType": "ACTUAL",
      "Threshold": 80.0,
      "ThresholdType": "PERCENTAGE"
    },
    "Subscribers": [
      {
        "Address": "your-email@example.com",
        "SubscriptionType": "EMAIL"
      }
    ]
  },
  {
    "Notification": {
      "ComparisonOperator": "GREATER_THAN",
      "NotificationType": "ACTUAL",
      "Threshold": 100.0,
      "ThresholdType": "PERCENTAGE"
    },
    "Subscribers": [
      {
        "Address": "your-email@example.com",
        "SubscriptionType": "EMAIL"
      }
    ]
  }
]
EOF

aws budgets create-budget \
  --account-id "$ACCOUNT_ID" \
  --budget file://budget.json \
  --notifications-with-subscribers file://notifications.json

rm -f budget.json notifications.json
```

Or via AWS Console:
1. Navigate to **AWS Budgets** (`https://console.aws.amazon.com/billing/home#/budgets`).
2. Click **Create budget** > **Cost budget - Recommended**.
3. Set Budget name `pulsebox-hard-stop-guard`, monthly, recurring, fixed amount `$5.00`.
4. Configure email alert thresholds at 80% and 100%.

---

## Step 2: Enable Cost Explorer and Wait for It

1. Open the AWS Console and navigate to **Cost Management > Cost Explorer** (`https://console.aws.amazon.com/costmanagement/home#/cost-explorer`).
2. If Cost Explorer is not already enabled, click **Enable Cost Explorer** (or **Launch Cost Explorer**).
3. AWS will begin preparing your cost and usage data. Initial activation takes up to 24 hours before data is accessible via the `ce:GetCostAndUsage` API.

---

## Step 3: Create a Dedicated IAM User or Profile for Cost Reading

Create a dedicated IAM user `pulsebox-cost-reader` with permission strictly limited to `ce:GetCostAndUsage` (read-only):

```bash
# 1. Create the user without console access
aws iam create-user --user-name pulsebox-cost-reader

# 2. Create the minimal inline policy for Cost Explorer GetCostAndUsage only
cat << 'EOF' > cost-policy.json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "CostExplorerGetCostAndUsageOnly",
      "Effect": "Allow",
      "Action": [
        "ce:GetCostAndUsage"
      ],
      "Resource": "*"
    }
  ]
}
EOF

aws iam put-user-policy \
  --user-name pulsebox-cost-reader \
  --policy-name PulseBoxCostExplorerReadOnlyPolicy \
  --policy-document file://cost-policy.json

rm -f cost-policy.json

# 3. Create access keys for the user
aws iam create-access-key --user-name pulsebox-cost-reader
```

Store the credentials in a local AWS named profile `pulsebox` in `~/.aws/credentials`:
```ini
[pulsebox]
aws_access_key_id = AKIA...
aws_secret_access_key = ...
```
And set in your local environment or `.env` (never committed):
```bash
AWS_PROFILE=pulsebox
AWS_COST_ENABLED=true
USE_MOCKS=false
```

---

## Step 4: Deploy the CloudFormation Stack

Deploy `examples/sample-s3-site/infra/oidc-s3.yml` to create the S3 bucket with the `Project` tag and the IAM OIDC deploy role:

```bash
aws cloudformation deploy \
  --template-file examples/sample-s3-site/infra/oidc-s3.yml \
  --stack-name pulsebox-s3-oidc-stack \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
    GitHubOrg="YOUR_GITHUB_ORG" \
    GitHubRepo="YOUR_SAMPLE_REPO" \
    DeployRef="refs/heads/deploy/pulsebox" \
    ProjectTagValue="PulseBox" \
    CreateOIDCProvider="false"
```
*(Set `CreateOIDCProvider="true"` if your AWS account does not already have an OIDC provider for `token.actions.githubusercontent.com`).*

Fetch outputs:
```bash
aws cloudformation describe-stacks \
  --stack-name pulsebox-s3-oidc-stack \
  --query "Stacks[0].Outputs" \
  --output table
```
Record the `RoleArn` and `BucketName`.

---

## Step 5: Activate the `Project` Cost Allocation Tag

Cost Explorer cannot group by tag until the user-defined cost allocation tag is activated.

1. Navigate to **Billing and Cost Management > Cost allocation tags** (`https://console.aws.amazon.com/billing/home#/tags`).
2. Click the **User-defined cost allocation tags** tab.
3. Search for `Project`.
4. Check the box next to `Project` and click **Activate**.
5. Wait up to 24 hours for AWS to process and backfill tagged cost metrics into Cost Explorer.

---

## Step 6: Create the Throwaway Repo with the Sample Site

Create a dedicated throwaway repository on GitHub (e.g. `your-org/pulsebox-sample-s3`):

1. Copy the contents of `examples/sample-s3-site/`:
   ```bash
   cp -r examples/sample-s3-site /tmp/pulsebox-sample-s3
   cd /tmp/pulsebox-sample-s3
   git init -b main
   git add .
   git commit -m "Initial sample site"
   git remote add origin git@github.com:YOUR_GITHUB_ORG/YOUR_SAMPLE_REPO.git
   git push -u origin main
   ```
2. Create and push the deploy branch `deploy/pulsebox`:
   ```bash
   git checkout -b deploy/pulsebox
   git push -u origin deploy/pulsebox
   ```
3. Keep the workflow on `main` and keep `deploy/pulsebox` as the deploy branch.

---

## Step 7: Add GitHub Repository Variables

In GitHub under **Settings > Secrets and variables > Actions > Variables** (NOT Secrets, these are non-sensitive values):

- `AWS_OIDC_ROLE_ARN`: Value of `RoleArn` from CloudFormation output.
- `AWS_REGION`: e.g. `us-east-1` (matching your S3 bucket region).
- `S3_BUCKET_NAME`: Value of `BucketName` from CloudFormation output.

In the backend environment, set `GITHUB_DEPLOY_TOKEN` with a fine-grained GitHub token scoped to that repository with `Actions: Read and write` permission.

---

## Step 8: Run the First Deploy from the Desk

1. Ensure the project is configured in `projects.json` with:
   - `type`: `GITHUB_AWS`
   - `repo`: `YOUR_GITHUB_ORG/YOUR_SAMPLE_REPO`
   - `deploy_ref`: `deploy/pulsebox`
   - `deploy_workflow_file`: `deploy.yml`
   - `aws_cost_tag`: `PulseBox`
2. On the PulseBox desk device:
   - Swipe to the project card.
   - Press-and-hold the orange Deploy slot for 2 seconds until the countdown bar begins and the device transitions to `ARMED`.
   - Tap within the 5-second countdown to confirm.
3. The device enters `IN_PROGRESS` with the 2-frame pixel spinner.
4. The backend dispatches `POST /repos/.../actions/workflows/deploy.yml/dispatches` with `action_id`, polls the workflow run, and confirms completion.
5. On success, the device enters `SUCCESS` and displays the checkmark glyph.

---

## Step 9: Full Teardown with Exact Commands

When testing is complete, destroy all AWS resources in reverse order:

### 1. Empty and Delete S3 Bucket
```bash
BUCKET_NAME=$(aws cloudformation describe-stacks \
  --stack-name pulsebox-s3-oidc-stack \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" \
  --output text)

# Delete all versions and delete markers
aws s3api delete-objects --bucket "$BUCKET_NAME" \
  --delete "$(aws s3api list-object-versions --bucket "$BUCKET_NAME" --query='{Objects: Versions[].{Key:Key,VersionId:VersionId}}' --output json)" 2>/dev/null || true

aws s3api delete-objects --bucket "$BUCKET_NAME" \
  --delete "$(aws s3api list-object-versions --bucket "$BUCKET_NAME" --query='{Objects: DeleteMarkers[].{Key:Key,VersionId:VersionId}}' --output json)" 2>/dev/null || true

# Delete any remaining objects
aws s3 rm "s3://$BUCKET_NAME" --recursive
```

### 2. Delete CloudFormation Stack
```bash
aws cloudformation delete-stack --stack-name pulsebox-s3-oidc-stack
aws cloudformation wait stack-delete-complete --stack-name pulsebox-s3-oidc-stack
```

### 3. Delete Cost Reader IAM User and Policy
```bash
# Delete access keys
for key in $(aws iam list-access-keys --user-name pulsebox-cost-reader --query 'AccessKeyMetadata[].AccessKeyId' --output text); do
  aws iam delete-access-key --user-name pulsebox-cost-reader --access-key-id "$key"
done

# Delete user policy
aws iam delete-user-policy --user-name pulsebox-cost-reader --policy-name PulseBoxCostExplorerReadOnlyPolicy

# Delete IAM user
aws iam delete-user --user-name pulsebox-cost-reader
```

### 4. Delete AWS Budget Alert
```bash
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
aws budgets delete-budget --account-id "$ACCOUNT_ID" --budget-name "pulsebox-hard-stop-guard"
```
