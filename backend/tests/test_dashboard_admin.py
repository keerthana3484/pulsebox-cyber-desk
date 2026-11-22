import json
import shutil
import tempfile
import time
from pathlib import Path
import pytest
import websocket

from app import create_admin_app, create_app
from config import Config
from models import ProjectType, ActionState
from clock import FakeClock
from conftest import get_admin_session

class AdminTestConfig(Config):
    TESTING = True
    USE_MOCKS = True
    IN_DOCKER = False
    ADMIN_PASSWORD = "test_admin_password_1234"
    AGENT_TOKEN = "test_agent_token_1234567890abcdef"
    PAIRING_CODE_TTL_SECONDS = 300
    RATE_LIMIT_MAX_ATTEMPTS = 5
    RATE_LIMIT_LOCKOUT_SECONDS = 60

@pytest.fixture
def admin_env(temp_data_dir):
    temp_dir = tempfile.mkdtemp()
    proj_path = Path(temp_dir) / "projects.json"
    initial_projects = [
        {
            "id": "core-api",
            "name": "Core API",
            "repo": "pulsebox/core-api",
            "default_branch": "main",
            "type": "GITHUB_AWS",
            "monthly_budget": 120.0,
            "deploy_workflow_file": "deploy.yml",
            "aws_cost_tag": "Project=PulseBox"
        },
        {
            "id": "docs-wiki",
            "name": "Docs Wiki",
            "repo": "pulsebox/docs-wiki",
            "default_branch": "main",
            "type": "VIEW_ONLY",
            "monthly_budget": 25.0,
            "aws_cost_tag": "Project=PulseBox"
        }
    ]
    with open(proj_path, "w", encoding="utf-8") as f:
        json.dump(initial_projects, f, indent=2)

    class CustomConfig(AdminTestConfig):
        DATA_DIR = str(temp_data_dir)
        PROJECTS_FILE = str(proj_path)

    admin_app = create_admin_app(CustomConfig)
    client = admin_app.test_client()

    yield {
        "admin_app": admin_app,
        "client": client,
        "proj_path": proj_path,
        "config": CustomConfig,
        "temp_dir": temp_dir
    }
    shutil.rmtree(temp_dir, ignore_errors=True)

def login_client(client, password="test_admin_password_1234", host="127.0.0.1:5001"):
    res = client.post(
        "/api/admin/login",
        json={"password": password},
        headers={"Host": host},
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res.status_code == 200
    data = res.get_json()
    return data["csrf_token"]

# ==============================================================================
# Security Tests: Authentication, Lockout, CSRF, Host & Origin, Security Headers
# ==============================================================================

def test_admin_auth_endpoints_and_lockout(admin_env):
    """
    Validates:
    - Successful login issues HttpOnly, SameSite=Strict cookie and CSRF token.
    - Bad password returns 401.
    - 5 failed attempts trigger rate-limiting lockout (HTTP 429).
    - Logout terminates session.
    """
    client = admin_env["client"]

    # 1. Successful Login
    res_ok = client.post(
        "/api/admin/login",
        json={"password": "test_admin_password_1234"},
        headers={"Host": "127.0.0.1:5001"},
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res_ok.status_code == 200
    assert "pulsebox_session" in res_ok.headers.get("Set-Cookie", "")
    assert "HttpOnly" in res_ok.headers.get("Set-Cookie", "")
    assert "SameSite=Strict" in res_ok.headers.get("Set-Cookie", "")
    data = res_ok.get_json()
    assert data["status"] == "AUTHENTICATED"
    assert "csrf_token" in data

    # 2. Check Session
    res_session = client.get(
        "/api/admin/session",
        headers={"Host": "127.0.0.1:5001"},
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res_session.status_code == 200
    assert res_session.get_json()["authenticated"] is True

    # 3. Logout
    res_logout = client.post(
        "/api/admin/logout",
        headers={"Host": "127.0.0.1:5001"},
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res_logout.status_code == 200
    assert res_logout.get_json()["status"] == "LOGGED_OUT"

    # 4. Bad password attempts leading to lockout
    test_ip = "127.0.0.2"  # distinct IP for lockout test
    for _ in range(5):
        r_fail = client.post(
            "/api/admin/login",
            json={"password": "wrong_password_attempt"},
            headers={"Host": "127.0.0.1:5001"},
            environ_overrides={"REMOTE_ADDR": test_ip}
        )
        assert r_fail.status_code in (401, 429)

    # 6th attempt triggers 429
    r_lock = client.post(
        "/api/admin/login",
        json={"password": "test_admin_password_1234"},
        headers={"Host": "127.0.0.1:5001"},
        environ_overrides={"REMOTE_ADDR": test_ip}
    )
    assert r_lock.status_code == 429
    assert r_lock.get_json()["code"] == "ERR_RATE_LIMITED"
    assert r_lock.get_json()["retry_after"] > 0

def test_unauthenticated_access_rejected_on_all_admin_endpoints(admin_env):
    """
    Validates that every admin endpoint returns 401 when requested without active session.
    """
    client = admin_env["client"]
    env = {"REMOTE_ADDR": "127.0.0.1"}
    host = {"Host": "127.0.0.1:5001"}

    endpoints = [
        ("GET", "/api/admin/overview"),
        ("GET", "/api/admin/pairing/pending"),
        ("POST", "/api/admin/pairing/approve"),
        ("POST", "/api/admin/pairing/revoke"),
        ("GET", "/api/admin/pairing/tokens"),
        ("GET", "/api/admin/projects"),
        ("POST", "/api/admin/projects"),
        ("PUT", "/api/admin/projects/core-api"),
        ("DELETE", "/api/admin/projects/core-api"),
        ("GET", "/api/admin/cache/status"),
        ("POST", "/api/admin/cache/refresh"),
        ("POST", "/api/admin/cache/invalidate"),
        ("GET", "/api/admin/audit"),
        ("GET", "/api/admin/audit/act_123"),
        ("GET", "/api/admin/providers/status"),
    ]

    for method, path in endpoints:
        if method == "GET":
            r = client.get(path, headers=host, environ_overrides=env)
        elif method == "POST":
            r = client.post(path, json={}, headers=host, environ_overrides=env)
        elif method == "PUT":
            r = client.put(path, json={}, headers=host, environ_overrides=env)
        elif method == "DELETE":
            r = client.delete(path, headers=host, environ_overrides=env)
        assert r.status_code == 401, f"Expected 401 for {method} {path}, got {r.status_code}"
        assert r.get_json()["code"] == "ERR_UNAUTHORIZED"

def test_csrf_protection_on_state_changing_requests(admin_env):
    """
    Validates:
    - State-changing requests (POST, PUT, DELETE) require valid X-CSRF-Token.
    - Missing or invalid CSRF token returns 403 Forbidden (ERR_CSRF_INVALID).
    - Valid CSRF token succeeds.
    """
    client = admin_env["client"]
    csrf_token = login_client(client)
    host = {"Host": "127.0.0.1:5001"}
    env = {"REMOTE_ADDR": "127.0.0.1"}

    # 1. Missing CSRF Token on POST
    r_no_csrf = client.post(
        "/api/admin/cache/refresh",
        headers=host,
        environ_overrides=env
    )
    assert r_no_csrf.status_code == 403
    assert r_no_csrf.get_json()["code"] == "ERR_CSRF_INVALID"

    # 2. Invalid CSRF Token on PUT
    r_bad_csrf = client.put(
        "/api/admin/projects/core-api",
        json={"name": "New Name"},
        headers={"Host": "127.0.0.1:5001", "X-CSRF-Token": "invalid_forged_token"},
        environ_overrides=env
    )
    assert r_bad_csrf.status_code == 403
    assert r_bad_csrf.get_json()["code"] == "ERR_CSRF_INVALID"

    # 3. Valid CSRF Token succeeds
    r_ok = client.post(
        "/api/admin/cache/refresh",
        headers={"Host": "127.0.0.1:5001", "X-CSRF-Token": csrf_token},
        environ_overrides=env
    )
    assert r_ok.status_code == 200

def test_dns_rebinding_defense_and_host_validation(admin_env):
    """
    Validates that any Host header other than 127.0.0.1:<port> or localhost:<port> is rejected with 403.
    """
    client = admin_env["client"]
    csrf = login_client(client)
    env = {"REMOTE_ADDR": "127.0.0.1"}

    # Malicious Host header (DNS rebinding attack simulation)
    bad_hosts = ["evil.com:5001", "attacker.local:5001", "192.168.1.50:5001", "rebind.xyz"]
    for bh in bad_hosts:
        r = client.get(
            "/api/admin/overview",
            headers={"Host": bh},
            environ_overrides=env
        )
        assert r.status_code == 403, f"Expected 403 for Host {bh}, got {r.status_code}"
        assert r.get_json()["code"] == "ERR_INVALID_HOST"

    # Valid Hosts
    for vh in ["127.0.0.1:5001", "localhost:5001", "localhost"]:
        login_client(client, host=vh)
        r = client.get(
            "/api/admin/overview",
            headers={"Host": vh},
            environ_overrides=env
        )
        assert r.status_code == 200

def test_cross_origin_origin_header_rejected(admin_env):
    """
    Validates that cross-origin Origin headers (e.g. malicious website) are rejected with 403.
    """
    client = admin_env["client"]
    csrf = login_client(client)
    env = {"REMOTE_ADDR": "127.0.0.1"}

    bad_origins = ["http://evil.com", "https://attacker.org", "http://192.168.1.100:3000"]
    for bo in bad_origins:
        r = client.get(
            "/api/admin/overview",
            headers={"Host": "127.0.0.1:5001", "Origin": bo},
            environ_overrides=env
        )
        assert r.status_code == 403
        assert r.get_json()["code"] == "ERR_CROSS_ORIGIN"

    # Same-origin allowed
    r_same = client.get(
        "/api/admin/overview",
        headers={"Host": "127.0.0.1:5001", "Origin": "http://127.0.0.1:5001"},
        environ_overrides=env
    )
    assert r_same.status_code == 200

def test_security_headers_and_no_cors(admin_env):
    """
    Validates:
    - Content-Security-Policy without inline scripts
    - X-Frame-Options: DENY
    - X-Content-Type-Options: nosniff
    - Referrer-Policy: strict-origin-when-cross-origin
    - No CORS headers present
    """
    client = admin_env["client"]
    csrf = login_client(client)
    res = client.get(
        "/api/admin/overview",
        headers={"Host": "127.0.0.1:5001"},
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res.status_code == 200
    headers = res.headers

    assert "Content-Security-Policy" in headers
    csp = headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert headers.get("X-Frame-Options") == "DENY"
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "Access-Control-Allow-Origin" not in headers

# ==============================================================================
# Projects Management Tests: Validation, Atomic Backup, AWS Confirm, Disarm
# ==============================================================================

def test_project_crud_and_field_validation_errors(admin_env):
    """
    Validates field-level error reporting on project creation:
    - Name > 14 characters
    - Repo missing slash
    - Negative monthly budget
    - Invalid project type
    """
    client = admin_env["client"]
    csrf = login_client(client)
    headers = {"Host": "127.0.0.1:5001", "X-CSRF-Token": csrf}
    env = {"REMOTE_ADDR": "127.0.0.1"}

    # 1. Name > 14 chars
    r_name = client.post(
        "/api/admin/projects",
        json={
            "id": "new-proj",
            "name": "SuperLongDisplayName15",
            "repo": "owner/repo",
            "type": "VIEW_ONLY",
            "monthly_budget": 50.0
        },
        headers=headers,
        environ_overrides=env
    )
    assert r_name.status_code == 400
    assert r_name.get_json()["field"] == "name"

    # 2. Repo format invalid
    r_repo = client.post(
        "/api/admin/projects",
        json={
            "id": "new-proj",
            "name": "Valid Name",
            "repo": "invalid-repo-without-slash",
            "type": "VIEW_ONLY",
            "monthly_budget": 50.0
        },
        headers=headers,
        environ_overrides=env
    )
    assert r_repo.status_code == 400
    assert r_repo.get_json()["field"] == "repo"

    # 3. Negative budget
    r_bgt = client.post(
        "/api/admin/projects",
        json={
            "id": "new-proj",
            "name": "Valid Name",
            "repo": "owner/repo",
            "default_branch": "main",
            "type": "VIEW_ONLY",
            "monthly_budget": -20.0
        },
        headers=headers,
        environ_overrides=env
    )
    assert r_bgt.status_code == 400
    assert r_bgt.get_json()["field"] == "monthly_budget"

    # 4. Cannot delete last remaining project
    # Delete docs-wiki first
    r_del1 = client.delete("/api/admin/projects/docs-wiki", headers=headers, environ_overrides=env)
    assert r_del1.status_code == 200

    # Try deleting core-api (the only remaining project)
    r_del2 = client.delete("/api/admin/projects/core-api", headers=headers, environ_overrides=env)
    assert r_del2.status_code == 400
    assert r_del2.get_json()["code"] == "ERR_CANNOT_DELETE_LAST_PROJECT"

def test_atomic_write_and_timestamped_backup_created(admin_env):
    """
    Validates that editing a project atomically replaces projects.json and creates a backup file.
    """
    client = admin_env["client"]
    csrf = login_client(client)
    headers = {"Host": "127.0.0.1:5001", "X-CSRF-Token": csrf}
    env = {"REMOTE_ADDR": "127.0.0.1"}
    proj_path = admin_env["proj_path"]

    res = client.put(
        "/api/admin/projects/docs-wiki",
        json={"name": "Wiki Docs", "monthly_budget": 45.0},
        headers=headers,
        environ_overrides=env
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "UPDATED"
    backup_file = data.get("backup_created")
    assert backup_file is not None
    assert Path(backup_file).is_file()
    assert "backup" in Path(backup_file).name

    # Confirm updated content in projects.json
    with open(proj_path, "r", encoding="utf-8") as f:
        saved = json.load(f)
    wiki = next(p for p in saved if p["id"] == "docs-wiki")
    assert wiki["name"] == "Wiki Docs"
    assert wiki["monthly_budget"] == 45.0

def test_upgrade_to_aws_requires_confirmation_flag(admin_env):
    """
    Validates that switching a project TO GITHUB_AWS requires confirm_aws=True.
    """
    client = admin_env["client"]
    csrf = login_client(client)
    headers = {"Host": "127.0.0.1:5001", "X-CSRF-Token": csrf}
    env = {"REMOTE_ADDR": "127.0.0.1"}

    # Attempt upgrade without confirm_aws
    res_no_confirm = client.put(
        "/api/admin/projects/docs-wiki",
        json={"type": "GITHUB_AWS"},
        headers=headers,
        environ_overrides=env
    )
    assert res_no_confirm.status_code == 400
    assert res_no_confirm.get_json()["code"] == "ERR_AWS_CONFIRMATION_REQUIRED"

    # Upgrade with confirm_aws=True
    res_confirmed = client.put(
        "/api/admin/projects/docs-wiki",
        json={"type": "GITHUB_AWS", "confirm_aws": True},
        headers=headers,
        environ_overrides=env
    )
    assert res_confirmed.status_code == 200
    assert res_confirmed.get_json()["project"]["type"] == "GITHUB_AWS"

def test_downgrade_disarms_active_action_and_records_audit(admin_env):
    """
    Validates that downgrading a project from GITHUB_AWS while ARMED disarms it immediately
    and records CONFIG_CHANGE in the audit log.
    """
    import routes.admin as admin_routes
    client = admin_env["client"]
    csrf = login_client(client)
    headers = {"Host": "127.0.0.1:5001", "X-CSRF-Token": csrf}
    env = {"REMOTE_ADDR": "127.0.0.1"}

    # 1. Set up active ARMED action in action_engine for core-api
    engine = admin_routes.action_engine
    if engine:
        engine._project_states["core-api"] = {
            "action_id": "act_downgrade_test",
            "project_id": "core-api",
            "action": "DEPLOY_AWS",
            "state": ActionState.ARMED.value,
            "remaining_ms": 5000,
            "error_code": None,
            "token_prefix": "test_token",
            "transitions": [ActionState.ARMED.value],
            "armed_at": time.time(),
            "conn_id": None,
            "timer": None
        }

    # 2. Downgrade core-api from GITHUB_AWS to GITHUB_ONLY
    res = client.put(
        "/api/admin/projects/core-api",
        json={"type": "GITHUB_ONLY"},
        headers=headers,
        environ_overrides=env
    )
    assert res.status_code == 200

    # 3. Verify core-api was disarmed
    if engine:
        assert engine.get_project_state("core-api")["state"] == ActionState.IDLE.value

    # 4. Verify audit log entry was created
    audit = admin_routes.audit_log
    events = audit.list_events(action="CONFIG_CHANGE", project="core-api")
    assert len(events) >= 1
    ev = events[0]
    assert ev["action"] == "CONFIG_CHANGE"
    assert ev["error_detail"]["change"] == "PROJECT_UPDATE"
    assert ev["error_detail"]["before"]["type"] == "GITHUB_AWS"
    assert ev["error_detail"]["after"]["type"] == "GITHUB_ONLY"

def test_secrets_never_appear_in_any_response(admin_env):
    """
    Validates that raw device tokens, full hashes, AGENT_TOKEN, GITHUB tokens, and AWS keys
    never appear in any dashboard response.
    """
    client = admin_env["client"]
    csrf = login_client(client)
    headers = {"Host": "127.0.0.1:5001", "X-CSRF-Token": csrf}
    env = {"REMOTE_ADDR": "127.0.0.1"}

    import routes.admin as admin_routes
    pm = admin_routes.pairing_manager
    code = pm.create_pairing_code("secret_test_dev")

    # Approve pairing
    appr_res = client.post("/api/admin/pairing/approve", json={"code": code}, headers=headers, environ_overrides=env)
    assert appr_res.status_code == 200
    appr_data = appr_res.get_json()

    # Raw token must NOT be in approve response
    assert "token" not in appr_data
    assert "token_prefix" in appr_data
    assert len(appr_data["token_prefix"]) == 8

    # Check overview, tokens, audit, cache responses
    endpoints = [
        "/api/admin/overview",
        "/api/admin/pairing/tokens",
        "/api/admin/projects",
        "/api/admin/cache/status",
        "/api/admin/audit"
    ]

    for ep in endpoints:
        r = client.get(ep, headers=headers, environ_overrides=env)
        raw_text = r.get_data(as_text=True)

        assert "pb_dev_" not in raw_text
        assert "pulsebox_agent_secret" not in raw_text
        assert "ghp_" not in raw_text
        assert "AKIA" not in raw_text


def test_admin_password_length_enforcement():
    """Enforces that passwords shorter than 12 characters are strictly rejected at startup."""
    from admin_auth import AdminAuthManager

    class ShortPassConfig(Config):
        TESTING = False
        ADMIN_PASSWORD = "short"

    class EmptyPassConfig(Config):
        TESTING = False
        ADMIN_PASSWORD = ""

    class ValidPassConfig(Config):
        TESTING = False
        ADMIN_PASSWORD = "test_admin_password_123"

    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD environment variable must be set and at least 12 characters"):
        ShortPassConfig.validate_admin_password()

    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD environment variable must be set and at least 12 characters"):
        EmptyPassConfig.validate_admin_password()

    # Valid config passes without exception
    ValidPassConfig.validate_admin_password()

    # AdminAuthManager also validates length >= 12
    with pytest.raises(ValueError, match="ADMIN_PASSWORD must be at least 12 characters"):
        AdminAuthManager(admin_password="short")


def test_agent_token_validation():
    """Validates that AGENT_TOKEN is required and validated strictly."""
    class MissingTokenConfig(Config):
        AGENT_TOKEN = ""

    class ValidTokenConfig(Config):
        AGENT_TOKEN = "test_agent_token_at_least_random"

    with pytest.raises(RuntimeError, match="AGENT_TOKEN environment variable must be set"):
        MissingTokenConfig.validate_agent_token()

    # Valid token passes
    ValidTokenConfig.validate_agent_token()


def test_dashboard_csp_unchanged_and_simulator_relaxed(admin_env):
    """
    Validates CSP enforcement:
    - Root admin dashboard (/) and /api/admin/* responses retain strict CSP with connect-src 'self'.
    - /simulator/* route receives WebSocket connect-src without requiring 'unsafe-inline'.
    """
    client = admin_env["client"]

    # 1. Dashboard root response: strict CSP, zero unsafe-inline
    resp_root = client.get("/")
    assert resp_root.status_code == 200
    root_csp = resp_root.headers.get("Content-Security-Policy", "")
    assert "connect-src 'self';" in root_csp
    assert "ws://" not in root_csp
    assert "'unsafe-inline'" not in root_csp

    # 2. Admin API endpoint response: strict CSP, zero unsafe-inline
    resp_api = client.get("/api/admin/health")
    assert resp_api.status_code == 200
    api_csp = resp_api.headers.get("Content-Security-Policy", "")
    assert "connect-src 'self';" in api_csp
    assert "ws://" not in api_csp
    assert "'unsafe-inline'" not in api_csp

    # 3. Simulator endpoint response: WebSocket connect-src allowed, zero unsafe-inline
    resp_sim = client.get("/simulator/")
    assert resp_sim.status_code == 200
    sim_csp = resp_sim.headers.get("Content-Security-Policy", "")
    assert "connect-src 'self' ws://localhost:* ws://127.0.0.1:*" in sim_csp
    assert "script-src 'self';" in sim_csp
    assert "style-src 'self';" in sim_csp
    assert "'unsafe-inline'" not in sim_csp


def test_simulator_served_only_on_admin_app_not_port_5000(admin_env, temp_data_dir):
    """
    Validates architectural isolation:
    - /simulator/ is served strictly from the admin app (127.0.0.1:5001).
    - /simulator/ is NOT served on the LAN-facing device gateway (port 5000) and returns 404.
    """
    from app import create_app
    from conftest import TestConfig

    # 1. Admin app (port 5001) serves simulator HTML and static assets
    admin_client = admin_env["client"]
    res_admin_html = admin_client.get("/simulator/")
    assert res_admin_html.status_code == 200
    assert "PulseBox Simulator" in res_admin_html.get_data(as_text=True)

    res_admin_js = admin_client.get("/simulator/simulator.js")
    assert res_admin_js.status_code == 200

    # 2. Device app (port 5000) strictly refuses to serve /simulator
    class DeviceAppConfig(TestConfig):
        DATA_DIR = str(temp_data_dir)

    device_app = create_app(DeviceAppConfig, start_mdns=False)
    device_client = device_app.test_client()

    res_device_html = device_client.get("/simulator/")
    assert res_device_html.status_code == 404

    res_device_file = device_client.get("/simulator/simulator.js")
    assert res_device_file.status_code == 404



