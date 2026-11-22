import json
import time
import uuid
import pytest
import websocket
import requests
from clock import FakeClock
from models import ProjectType, ActionType, ActionState, MascotMood, ProjectStatus
from action_engine import ActionEngine
from agent_manager import AgentManager
from providers.mock_providers import GitHubMockProvider, DeployMockProvider
from auth import TokenStore
from audit import ActionAuditLog
from conftest import get_admin_session

def pair_device(live_server):
    """Helper to pair a device on live_server and return ws and token."""
    ws = websocket.create_connection(live_server["ws_url"], timeout=5)
    init_msg = json.loads(ws.recv())
    code = init_msg["payload"]["code"]

    admin = get_admin_session(live_server["http_url"])
    res = admin.post(f"{live_server['http_url']}/api/admin/pairing/approve", json={"code": code}, timeout=5)
    assert res.status_code == 200

    # Drain initial messages until SYSTEM_STATUS
    res_msg = json.loads(ws.recv())
    assert res_msg["type"] == "PAIRING_RESULT"
    token = res_msg["payload"]["token"]
    while True:
        m = json.loads(ws.recv())
        if m["type"] == "SYSTEM_STATUS":
            break
    return ws, token

def test_wrong_or_missing_agent_token_rejected_and_rate_limited(live_server, caplog):
    """
    Validates:
    - Missing token rejected (ERR_UNAUTHORIZED)
    - Wrong token rejected (ERR_UNAUTHORIZED)
    - 5 bad attempts trigger lockout (ERR_RATE_LIMITED)
    - Raw token never appears in logs
    """
    secret_token = live_server["app"].agent_manager.agent_token
    bad_token = "wrong_secret_attempt_9999"

    ws = websocket.create_connection(live_server["agent_ws_url"], timeout=5)

    # 1. Missing token
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"agent_id": "test-agent"}
    }))
    m1 = json.loads(ws.recv())
    assert m1["type"] == "ERROR"
    assert m1["payload"]["code"] == "ERR_UNAUTHORIZED"

    # 2. Present wrong token 4 more times to reach 5 failed attempts
    for _ in range(4):
        ws.send(json.dumps({
            "protocol_version": "1.0",
            "type": "AGENT_HELLO",
            "payload": {"token": bad_token, "agent_id": "test-agent"}
        }))
        m = json.loads(ws.recv())
        assert m["type"] == "ERROR"
        assert m["payload"]["code"] == "ERR_UNAUTHORIZED"

    # 3. 6th attempt triggers ERR_RATE_LIMITED lockout
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": bad_token, "agent_id": "test-agent"}
    }))
    m_locked = json.loads(ws.recv())
    assert m_locked["type"] == "ERROR"
    assert m_locked["payload"]["code"] == "ERR_RATE_LIMITED"

    # 4. Security check: neither secret token nor bad token ever in caplog
    for rec in caplog.records:
        assert secret_token not in rec.message
        assert bad_token not in rec.message

    ws.close()

def test_second_agent_connection_rejected(live_server):
    """Validates that only ONE agent connection is allowed at a time."""
    token = live_server["app"].agent_manager.agent_token

    ws1 = websocket.create_connection(live_server["agent_ws_url"], timeout=5)
    ws1.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": token, "agent_id": "primary-agent"}
    }))
    ack1 = json.loads(ws1.recv())
    assert ack1["type"] == "AGENT_HELLO_ACK"

    # Second agent attempts connection while first is active
    ws2 = websocket.create_connection(live_server["agent_ws_url"], timeout=5)
    m2 = json.loads(ws2.recv())
    assert m2["type"] == "ERROR"
    assert m2["payload"]["code"] == "ERR_AGENT_ALREADY_CONNECTED"

    ws1.close()
    ws2.close()

def test_heartbeat_loss_sets_agent_online_false(temp_data_dir):
    """Validates that missed heartbeats set agent_online to false using FakeClock."""
    clock = FakeClock(1000.0)
    audit_log = ActionAuditLog(temp_data_dir / "audit.db")
    github_prov = GitHubMockProvider()

    manager = AgentManager(
        agent_token="test_agent_token",
        github_provider=github_prov,
        audit_log=audit_log,
        clock=clock
    )

    class MockWS:
        def __init__(self):
            self.sent = []
        def send(self, data):
            self.sent.append(data)

    mock_ws = MockWS()
    manager.handle_connect(mock_ws, "127.0.0.1")

    # Send HELLO -> agent online
    manager.handle_message(mock_ws, json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": "test_agent_token", "agent_id": "a1"}
    }))
    assert manager.is_agent_online() is True

    # Advance clock past heartbeat timeout (25s) without a heartbeat
    manager.advance_clock(30.0)
    assert manager.is_agent_online() is False

    # Send HEARTBEAT -> agent online restored
    manager.handle_message(mock_ws, json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HEARTBEAT",
        "payload": {"token": "test_agent_token", "timestamp": clock.now()}
    }))
    assert manager.is_agent_online() is True

def test_push_round_trip_through_action_engine(live_server):
    """
    Validates end-to-end PUSH_GITHUB:
    - Device requests PUSH_GITHUB
    - Backend commands agent via AGENT_COMMAND
    - Agent returns AGENT_RESULT
    - Device transitions DISPATCHING -> IN_PROGRESS -> SUCCESS
    - Audit log receives full detail; device receives machine code
    """
    dev_ws, dev_token = pair_device(live_server)
    agent_token = live_server["app"].agent_manager.agent_token

    agent_ws = websocket.create_connection(live_server["agent_ws_url"], timeout=5)
    agent_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": agent_token, "agent_id": "test-agent"}
    }))
    json.loads(agent_ws.recv()) # AGENT_HELLO_ACK

    # Drain SYSTEM_STATUS on device triggered by agent coming online
    while True:
        m = json.loads(dev_ws.recv())
        if m["type"] == "SYSTEM_STATUS":
            assert m["payload"]["agent_online"] is True
            break

    # Device initiates PUSH_GITHUB
    action_id = f"act_push_{uuid.uuid4().hex[:6]}"
    dev_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": dev_token, "action_id": action_id, "project_id": "auth-srv", "action": "PUSH_GITHUB"}
    }))

    # Device receives DISPATCHING and IN_PROGRESS
    m_disp = json.loads(dev_ws.recv())
    assert m_disp["payload"]["state"] == "DISPATCHING"
    m_prog = json.loads(dev_ws.recv())
    assert m_prog["payload"]["state"] == "IN_PROGRESS"

    # Agent receives AGENT_COMMAND down
    cmd_msg = json.loads(agent_ws.recv())
    assert cmd_msg["type"] == "AGENT_COMMAND"
    assert cmd_msg["payload"]["command"] == "push"
    assert cmd_msg["payload"]["project_id"] == "auth-srv"
    assert cmd_msg["payload"]["action_id"] == action_id

    # Agent replies with AGENT_RESULT
    test_commit_sha = "abcdef1234567890abcdef1234567890abcdef12"
    agent_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_RESULT",
        "payload": {
            "token": agent_token,
            "action_id": action_id,
            "ok": True,
            "commit_sha": test_commit_sha,
            "detail": "Pushed HEAD to deploy/pulsebox without touching working tree"
        }
    }))
    json.loads(agent_ws.recv()) # AGENT_RESULT_ACK

    # Device receives SUCCESS
    m_succ = json.loads(dev_ws.recv())
    assert m_succ["payload"]["state"] == "SUCCESS"
    assert m_succ["payload"]["action_id"] == action_id

    # Audit log check: full detail stored in audit log
    admin = get_admin_session(live_server["http_url"])
    audit_res = admin.get(f"{live_server['http_url']}/api/admin/audit/{action_id}", timeout=5)
    assert audit_res.status_code == 200
    ev = audit_res.json()
    assert ev["result"] == "SUCCESS"
    assert ev["error_detail"]["commit_sha"] == test_commit_sha
    assert "Pushed HEAD" in ev["error_detail"]["detail"]

    dev_ws.close()
    agent_ws.close()


def test_err_agent_timeout_using_fake_clock(temp_data_dir):
    """Validates that agent not answering within 60s fails with ERR_AGENT_TIMEOUT."""
    clock = FakeClock(1000.0)
    audit_log = ActionAuditLog(temp_data_dir / "audit.db")
    github_prov = GitHubMockProvider()
    deploy_prov = DeployMockProvider()
    token_store = TokenStore(temp_data_dir)
    token = "test_dev_token_1"
    token_store.register_token(token)

    class TestConfig:
        AGENT_ONLINE = True
        ARM_TIMEOUT_SECONDS = 5.0
        BUDGET_GUARD = True

    manager = AgentManager(
        agent_token="agent_secret",
        github_provider=github_prov,
        audit_log=audit_log,
        clock=clock
    )
    engine = ActionEngine(
        token_store=token_store,
        github_provider=github_prov,
        deploy_provider=deploy_prov,
        audit_log=audit_log,
        config=TestConfig,
        clock=clock,
        agent_manager=manager
    )

    class MockWS:
        def __init__(self):
            self.sent = []
        def send(self, data):
            self.sent.append(data)

    mock_ws = MockWS()
    manager.handle_connect(mock_ws, "127.0.0.1")
    manager.handle_message(mock_ws, json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": "agent_secret", "agent_id": "test-agent"}
    }))

    # Start push in background thread
    import threading
    res_box = {}
    def do_push():
        res_box["res"] = engine.handle_action_request(token, "act_tmo_1", "auth-srv", "PUSH_GITHUB")

    t = threading.Thread(target=do_push)
    t.start()

    time.sleep(0.05)
    # Advance clock by 61 seconds (exceeding 60s timeout)
    engine.advance_clock(61.0)
    t.join(timeout=2.0)

    res = res_box.get("res", {})
    assert res.get("state") == ActionState.FAILED.value
    assert res.get("error_code") == "ERR_AGENT_TIMEOUT"

    # Audit log validation
    event = audit_log.get_event_by_action_id("act_tmo_1")
    assert event["result"] == "FAILED"
    assert "timed out" in event["error_detail"]["message"]

def test_err_agent_disconnected_mid_action(temp_data_dir):
    """Validates that agent disconnecting mid-action fails with ERR_AGENT_DISCONNECTED."""
    clock = FakeClock(1000.0)
    audit_log = ActionAuditLog(temp_data_dir / "audit.db")
    github_prov = GitHubMockProvider()
    deploy_prov = DeployMockProvider()
    token_store = TokenStore(temp_data_dir)
    token = "test_dev_token_1"
    token_store.register_token(token)

    class TestConfig:
        AGENT_ONLINE = True
        ARM_TIMEOUT_SECONDS = 5.0
        BUDGET_GUARD = True

    manager = AgentManager(
        agent_token="agent_secret",
        github_provider=github_prov,
        audit_log=audit_log,
        clock=clock
    )
    engine = ActionEngine(
        token_store=token_store,
        github_provider=github_prov,
        deploy_provider=deploy_prov,
        audit_log=audit_log,
        config=TestConfig,
        clock=clock,
        agent_manager=manager
    )

    class MockWS:
        def __init__(self):
            self.sent = []
        def send(self, data):
            self.sent.append(data)

    mock_ws = MockWS()
    manager.handle_connect(mock_ws, "127.0.0.1")
    manager.handle_message(mock_ws, json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": "agent_secret", "agent_id": "test-agent"}
    }))

    res_box = {}
    import threading
    def do_push():
        res_box["res"] = engine.handle_action_request(token, "act_disc_1", "auth-srv", "PUSH_GITHUB")

    t = threading.Thread(target=do_push)
    t.start()

    time.sleep(0.05)
    # Agent abruptly disconnects
    manager.handle_disconnect(mock_ws)
    t.join(timeout=2.0)

    res = res_box.get("res", {})
    assert res.get("state") == ActionState.FAILED.value
    assert res.get("error_code") == "ERR_AGENT_DISCONNECTED"

    # Audit log validation
    event = audit_log.get_event_by_action_id("act_disc_1")
    assert event["result"] == "FAILED"
    assert "disconnected" in event["error_detail"]["message"]

def test_idle_sets_sleeping_without_changing_status_colours(live_server):
    """
    Validates:
    - Agent sends AGENT_PRESENCE idle >= 300s
    - Backend sets mascot mood SLEEPING on all projects
    - Status colours (GREEN, AMBER, RED, NO_CI) are UNCHANGED!
    - Resume activity restores original mascot moods
    """
    dev_ws, dev_token = pair_device(live_server)
    agent_token = live_server["app"].agent_manager.agent_token

    agent_ws = websocket.create_connection(live_server["agent_ws_url"], timeout=5)
    agent_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": agent_token, "agent_id": "test-agent"}
    }))
    json.loads(agent_ws.recv()) # ACK

    # Verify initial statuses and moods before idle
    p_core = live_server["app"].providers["github"].get_project("core-api")
    p_auth = live_server["app"].providers["github"].get_project("auth-srv")
    assert p_core.status == ProjectStatus.GREEN
    assert p_core.mascot_mood == MascotMood.HAPPY
    assert p_auth.status == ProjectStatus.RED
    assert p_auth.mascot_mood == MascotMood.PANIC

    # 1. Agent reports IDLE for 310s (>= 300s threshold)
    agent_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_PRESENCE",
        "payload": {
            "token": agent_token,
            "state": "idle",
            "idle_seconds": 310
        }
    }))
    json.loads(agent_ws.recv()) # ACK

    # Both projects must now have SLEEPING mascot mood, but their statuses are completely intact!
    p_core_idle = live_server["app"].providers["github"].get_project("core-api")
    p_auth_idle = live_server["app"].providers["github"].get_project("auth-srv")
    assert p_core_idle.mascot_mood == MascotMood.SLEEPING
    assert p_core_idle.status == ProjectStatus.GREEN # Status colour preserved!
    assert p_auth_idle.mascot_mood == MascotMood.SLEEPING
    assert p_auth_idle.status == ProjectStatus.RED   # Status colour preserved!

    # 2. Activity resumes: Agent reports ACTIVE
    agent_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_PRESENCE",
        "payload": {
            "token": agent_token,
            "state": "active",
            "idle_seconds": 0
        }
    }))
    json.loads(agent_ws.recv()) # ACK

    # Mascot moods restored
    p_core_active = live_server["app"].providers["github"].get_project("core-api")
    p_auth_active = live_server["app"].providers["github"].get_project("auth-srv")
    assert p_core_active.mascot_mood == MascotMood.HAPPY
    assert p_auth_active.mascot_mood == MascotMood.PANIC

    dev_ws.close()
    agent_ws.close()


def test_agent_status_updates_uncommitted_and_broadcasts(live_server):
    """
    Validates:
    - Agent sends AGENT_STATUS with has_uncommitted=True
    - Device receives PROJECT_STATE with has_uncommitted=True
    - branch name is NOT sent to the device
    """
    dev_ws, dev_token = pair_device(live_server)
    agent_token = live_server["app"].agent_manager.agent_token

    agent_ws = websocket.create_connection(live_server["agent_ws_url"], timeout=5)
    agent_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_HELLO",
        "payload": {"token": agent_token, "agent_id": "test-agent"}
    }))
    json.loads(agent_ws.recv())

    # Send AGENT_STATUS
    agent_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "AGENT_STATUS",
        "payload": {
            "token": agent_token,
            "project_id": "core-api",
            "has_uncommitted": True,
            "branch": "feature/secret-work"
        }
    }))
    json.loads(agent_ws.recv()) # ACK

    # Device receives PROJECT_STATE
    while True:
        m = json.loads(dev_ws.recv())
        if m["type"] == "PROJECT_STATE" and m["payload"].get("id") == "core-api":
            assert m["payload"]["has_uncommitted"] is True
            # CRITICAL PRIVACY GUARANTEE: Branch name must NEVER be sent to device
            assert "branch" not in m["payload"]
            assert "feature/secret-work" not in json.dumps(m)
            break

    dev_ws.close()
    agent_ws.close()


def test_non_loopback_agent_source_rejected(temp_data_dir):
    """
    Validates Requirement 4 & 7:
    - /ws/agent route rejects non-loopback IP addresses.
    - admin_app rejects non-loopback HTTP/WS connection attempts with HTTP 403 (ERR_FORBIDDEN_SOURCE_IP).
    - The real /ws/agent route handler sends ERR_FORBIDDEN_SOURCE and closes socket for non-loopback IPs.
    - Loopback IPs (127.0.0.1, ::1) are accepted by the real handler.
    - In cloud mode (CLOUD_MODE=True), non-loopback ingress is allowed (protected by WSS + AGENT_TOKEN).
    """
    class FakeWs:
        def __init__(self):
            self.sent = []
            self.closed = False
        def send(self, data):
            self.sent.append(data)
        def close(self):
            self.closed = True
        def receive(self):
            return None

    from config import Config
    from app import create_app, create_admin_app

    class LocalConfig(Config):
        DATA_DIR = str(temp_data_dir)
        CLOUD_MODE = False
        IN_DOCKER = False
        ADMIN_PASSWORD = "test_admin_password_1234"
        AGENT_TOKEN = "test_agent_token_1234567890abcdef"

    app = create_app(LocalConfig)
    handler = app.view_functions["ws_agent_endpoint"].__wrapped__

    # 1. Non-loopback source through the real route handler
    bad_ips = ["192.168.1.100", "10.0.0.5", "172.16.5.20", "8.8.8.8"]
    for bad_ip in bad_ips:
        fake_ws = FakeWs()
        with app.test_request_context("/ws/agent", environ_base={"REMOTE_ADDR": bad_ip}):
            handler(fake_ws)
        assert fake_ws.closed is True
        assert len(fake_ws.sent) == 1
        payload = json.loads(fake_ws.sent[0])
        assert payload["type"] == "ERROR"
        assert payload["payload"]["code"] == "ERR_FORBIDDEN_SOURCE"

    # 2. Loopback source through the real route handler is accepted
    fake_ws_loopback = FakeWs()
    with app.test_request_context("/ws/agent", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        handler(fake_ws_loopback)
    assert len(fake_ws_loopback.sent) == 0

    # 3. admin_app route rejection for non-loopback
    admin_app = create_admin_app(LocalConfig)
    client = admin_app.test_client()
    resp = client.get("/ws/agent", environ_base={"REMOTE_ADDR": "192.168.1.100"})
    assert resp.status_code == 403
    assert resp.get_json()["code"] == "ERR_FORBIDDEN_SOURCE_IP"

    # 4. Cloud mode allows non-loopback ingress (governed by WSS + AGENT_TOKEN)
    class CloudConfig(Config):
        DATA_DIR = str(temp_data_dir)
        CLOUD_MODE = True
        IN_DOCKER = False
        ADMIN_PASSWORD = "test_admin_password_1234"
        AGENT_TOKEN = "test_agent_token_1234567890abcdef"

    cloud_app = create_app(CloudConfig)
    cloud_handler = cloud_app.view_functions["ws_agent_endpoint"].__wrapped__
    fake_ws_cloud = FakeWs()
    with cloud_app.test_request_context("/ws/agent", environ_base={"REMOTE_ADDR": "203.0.113.45"}):
        cloud_handler(fake_ws_cloud)
    assert len(fake_ws_cloud.sent) == 0


