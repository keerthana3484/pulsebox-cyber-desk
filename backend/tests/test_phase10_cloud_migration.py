import json
import pytest
import yaml
from pathlib import Path
from flask import Flask

from config import Config
from app import create_app
import routes.admin as admin_routes
from routes.admin import is_allowed_admin_ip, is_allowed_host, is_allowed_origin

class CloudTestConfig(Config):
    TESTING = True
    USE_MOCKS = True
    CLOUD_MODE = True
    PORT_CONSOLIDATION = True
    SERVE_DASHBOARD = True
    ADMIN_PASSWORD = "test_admin_password_1234"
    AGENT_TOKEN = "test_agent_token_1234567890abcdef"
    ALLOWED_HOSTS = ["*.awsapprunner.com", "pulsebox.example.com"]
    ALLOWED_ORIGINS = ["https://pulsebox.example.com"]
    ADMIN_ALLOWED_IPS = []
    COOKIE_SECURE = True

def test_health_check_endpoint(temp_data_dir):
    """Verifies that /health endpoint returns 200 OK with expected JSON keys."""
    class HealthConfig(CloudTestConfig):
        DATA_DIR = str(temp_data_dir)

    app = create_app(HealthConfig, start_mdns=False)
    client = app.test_client()

    res = client.get("/health")
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "healthy"
    assert data["service"] == "pulsebox"
    assert data["cloud_mode"] is True

def test_is_allowed_admin_ip_local_vs_cloud():
    """Verifies source IP enforcement in local vs cloud mode."""
    admin_routes.config_class = Config

    # 1. Local mode (CLOUD_MODE=False): non-loopback rejected
    Config.CLOUD_MODE = False
    Config.IN_DOCKER = False
    assert is_allowed_admin_ip("127.0.0.1") is True
    assert is_allowed_admin_ip("::1") is True
    assert is_allowed_admin_ip("203.0.113.195") is False

    # 2. Cloud mode without IP restrictions: open to public ingress (protected by PBKDF2 auth)
    Config.CLOUD_MODE = True
    Config.ADMIN_ALLOWED_IPS = []
    assert is_allowed_admin_ip("203.0.113.195") is True
    assert is_allowed_admin_ip("198.51.100.4") is True

    # 3. Cloud mode WITH specific allowed IPs/CIDRs
    Config.ADMIN_ALLOWED_IPS = ["203.0.113.5", "198.51.100.0/24"]
    assert is_allowed_admin_ip("203.0.113.5") is True
    assert is_allowed_admin_ip("198.51.100.42") is True
    assert is_allowed_admin_ip("198.51.100.254") is True
    assert is_allowed_admin_ip("203.0.113.6") is False
    assert is_allowed_admin_ip("1.2.3.4") is False

    # Reset
    Config.CLOUD_MODE = False
    Config.ADMIN_ALLOWED_IPS = []

def test_is_allowed_host_cloud_wildcards():
    """Verifies that Host header matches allowed patterns including wildcards."""
    Config.CLOUD_MODE = True
    Config.ALLOWED_HOSTS = ["*.awsapprunner.com", "pulsebox.example.com"]

    # Localhost always permitted
    assert is_allowed_host("127.0.0.1:5000") is True
    assert is_allowed_host("localhost:5000") is True

    # Allowed wildcards and exact hosts
    assert is_allowed_host("my-service-xyz.us-east-1.awsapprunner.com") is True
    assert is_allowed_host("pulsebox.example.com") is True
    assert is_allowed_host("pulsebox.example.com:443") is True

    # Disallowed hosts
    assert is_allowed_host("attacker.com") is False
    assert is_allowed_host("fake-awsapprunner.com.attacker.com") is False

    # Reset
    Config.CLOUD_MODE = False
    Config.ALLOWED_HOSTS = []

def test_is_allowed_origin_cloud():
    """Verifies Origin validation in cloud mode."""
    Config.CLOUD_MODE = True
    Config.ALLOWED_HOSTS = ["pulsebox.example.com", "*.awsapprunner.com"]
    Config.ALLOWED_ORIGINS = ["https://pulsebox.example.com"]

    # Local origins
    assert is_allowed_origin("http://127.0.0.1:5000") is True
    assert is_allowed_origin(None) is True

    # Cloud origins matching allowed list or allowed hosts
    assert is_allowed_origin("https://pulsebox.example.com") is True
    assert is_allowed_origin("https://app123.us-east-1.awsapprunner.com") is True

    # Disallowed origins
    assert is_allowed_origin("https://evil-site.com") is False

    # Reset
    Config.CLOUD_MODE = False
    Config.ALLOWED_HOSTS = []
    Config.ALLOWED_ORIGINS = []

def test_cloud_cookie_secure_flag(temp_data_dir):
    """Verifies that the session cookie sets Secure=True in Cloud Mode."""
    class CookieSecureConfig(CloudTestConfig):
        DATA_DIR = str(temp_data_dir)
        CLOUD_MODE = True
        COOKIE_SECURE = True

    app = create_app(CookieSecureConfig, start_mdns=False)
    client = app.test_client()

    res = client.post(
        "/api/admin/login",
        json={"password": "test_admin_password_1234"},
        headers={"Host": "pulsebox.example.com"},
        environ_base={"REMOTE_ADDR": "198.51.100.1"}
    )
    assert res.status_code == 200
    cookie_header = res.headers.get("Set-Cookie", "")
    assert "pulsebox_session=" in cookie_header
    assert "Secure" in cookie_header
    assert "HttpOnly" in cookie_header
    assert "SameSite=Strict" in cookie_header

def test_consolidated_single_port_routing(temp_data_dir):
    """Verifies single-port app serves dashboard, API, and health endpoints."""
    class ConsolidatedConfig(CloudTestConfig):
        DATA_DIR = str(temp_data_dir)
        CLOUD_MODE = True
        PORT_CONSOLIDATION = True
        SERVE_DASHBOARD = True

    app = create_app(ConsolidatedConfig, start_mdns=False)
    client = app.test_client()

    # 1. Health endpoint
    h_res = client.get("/health")
    assert h_res.status_code == 200

    # 2. Static dashboard UI
    ui_res = client.get("/", headers={"Host": "pulsebox.example.com", "Accept": "text/html"})
    assert ui_res.status_code == 200
    assert b"PulseBox" in ui_res.data or b"html" in ui_res.data.lower()

    # 3. Admin API endpoint
    api_res = client.get("/api/admin/health", headers={"Host": "pulsebox.example.com"})
    assert api_res.status_code == 200
    assert api_res.get_json()["status"] == "ok"

def test_cloud_admin_rate_limit_lockout(temp_data_dir):
    """Verifies rate-limiting lockout operates on cloud ingress."""
    class LockoutConfig(CloudTestConfig):
        DATA_DIR = str(temp_data_dir)
        RATE_LIMIT_MAX_ATTEMPTS = 3
        RATE_LIMIT_LOCKOUT_SECONDS = 30

    app = create_app(LockoutConfig, start_mdns=False)
    client = app.test_client()
    cloud_ip = "198.51.100.99"

    # First 2 attempts fail with 401
    for _ in range(2):
        res = client.post(
            "/api/admin/login",
            json={"password": "wrong_password"},
            headers={"Host": "pulsebox.example.com"},
            environ_base={"REMOTE_ADDR": cloud_ip}
        )
        assert res.status_code == 401

    # 3rd failed attempt triggers lockout (HTTP 429)
    res_trigger = client.post(
        "/api/admin/login",
        json={"password": "wrong_password"},
        headers={"Host": "pulsebox.example.com"},
        environ_base={"REMOTE_ADDR": cloud_ip}
    )
    assert res_trigger.status_code == 429
    assert res_trigger.get_json()["code"] == "ERR_RATE_LIMITED"

    # 4th attempt (even with correct password) is blocked by active lockout
    res_locked = client.post(
        "/api/admin/login",
        json={"password": "test_admin_password_1234"},
        headers={"Host": "pulsebox.example.com"},
        environ_base={"REMOTE_ADDR": cloud_ip}
    )
    assert res_locked.status_code == 429
    assert res_locked.get_json()["code"] == "ERR_RATE_LIMITED"

def test_cloudformation_templates_validity():
    """Validates CloudFormation YAML syntax and resource definitions."""
    workspace_dir = Path(__file__).parent.parent.parent
    apprunner_file = workspace_dir / "infra" / "cloud-apprunner.yml"
    ecs_file = workspace_dir / "infra" / "cloud-ecs-fargate.yml"

    assert apprunner_file.exists(), "cloud-apprunner.yml must exist"
    assert ecs_file.exists(), "cloud-ecs-fargate.yml must exist"

    class SafeCfnLoader(yaml.SafeLoader):
        pass

    def cfn_tag_constructor(loader, tag_suffix, node):
        if isinstance(node, yaml.ScalarNode):
            return loader.construct_scalar(node)
        elif isinstance(node, yaml.SequenceNode):
            return loader.construct_sequence(node)
        elif isinstance(node, yaml.MappingNode):
            return loader.construct_mapping(node)
        return None

    SafeCfnLoader.add_multi_constructor("!", cfn_tag_constructor)

    # Validate App Runner template
    with open(apprunner_file, "r") as f:
        apprunner_data = yaml.load(f, Loader=SafeCfnLoader)
    assert "AWSTemplateFormatVersion" in apprunner_data
    assert "PulseBoxAppRunnerService" in apprunner_data["Resources"]
    assert "PulseBoxECRRepository" in apprunner_data["Resources"]
    assert "AdminPassword" in apprunner_data["Parameters"]

    # Validate ECS template
    with open(ecs_file, "r") as f:
        ecs_data = yaml.load(f, Loader=SafeCfnLoader)
    assert "AWSTemplateFormatVersion" in ecs_data
    assert "ApplicationLoadBalancer" in ecs_data["Resources"]
    assert "ECSService" in ecs_data["Resources"]
    assert "CertificateArn" in ecs_data["Parameters"]
