import json
import time
import uuid
import pytest
import websocket
import requests
from clock import FakeClock
from models import ProjectType, ActionType, ActionState
from action_engine import ActionEngine
from providers import get_providers
from auth import TokenStore
from audit import ActionAuditLog
from conftest import get_admin_session

def pair_and_drain(live_server):
    """Helper to pair a client and drain initial messages."""
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    ws = websocket.create_connection(ws_url, timeout=5)
    init_msg = json.loads(ws.recv())
    code = init_msg["payload"]["code"]

    admin = get_admin_session(http_url)
    approve_res = admin.post(f"{http_url}/api/admin/pairing/approve", json={"code": code}, timeout=5)
    assert approve_res.status_code == 200

    # Drain PAIRING_RESULT, initial project stream, and final SYSTEM_STATUS
    res_msg = json.loads(ws.recv())
    assert res_msg["type"] == "PAIRING_RESULT"
    token = res_msg["payload"]["token"]
    while True:
        m = json.loads(ws.recv())
        if m["type"] == "SYSTEM_STATUS":
            break

    return ws, token, http_url

# Requirement 1: Permission matrix for all 3 project types and both actions
def test_permission_matrix_push_and_deploy(live_server):
    """
    Validates the 3x2 matrix:
    - VIEW_ONLY ('docs-wiki'): PUSH_GITHUB -> REJECTED, DEPLOY_AWS -> REJECTED
    - GITHUB_ONLY ('auth-srv'): PUSH_GITHUB -> ALLOWED, DEPLOY_AWS -> REJECTED
    - GITHUB_AWS ('core-api'): PUSH_GITHUB -> ALLOWED, DEPLOY_AWS -> ALLOWED (ARMED)
    """
    ws, token, http_url = pair_and_drain(live_server)

    # 1. VIEW_ONLY: PUSH_GITHUB -> ERR_FORBIDDEN_PROJECT_TYPE
    act_1 = f"act_vo_push_{uuid.uuid4().hex[:6]}"
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": act_1, "project_id": "docs-wiki", "action": "PUSH_GITHUB"}
    }))
    m1 = json.loads(ws.recv())
    assert m1["payload"]["state"] == "FAILED"
    assert m1["payload"]["error_code"] == "ERR_FORBIDDEN_PROJECT_TYPE"

    # 2. VIEW_ONLY: DEPLOY_AWS -> ERR_FORBIDDEN_PROJECT_TYPE
    act_2 = f"act_vo_dep_{uuid.uuid4().hex[:6]}"
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": act_2, "project_id": "docs-wiki", "action": "DEPLOY_AWS"}
    }))
    m2 = json.loads(ws.recv())
    assert m2["payload"]["state"] == "FAILED"
    assert m2["payload"]["error_code"] == "ERR_FORBIDDEN_PROJECT_TYPE"

    # 3. GITHUB_ONLY: PUSH_GITHUB -> ALLOWED (DISPATCHING -> IN_PROGRESS -> SUCCESS)
    act_3 = f"act_gh_push_{uuid.uuid4().hex[:6]}"
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": act_3, "project_id": "auth-srv", "action": "PUSH_GITHUB"}
    }))
    for expected_st in ["DISPATCHING", "IN_PROGRESS", "SUCCESS"]:
        st_msg = json.loads(ws.recv())
        assert st_msg["payload"]["state"] == expected_st

    # 4. GITHUB_ONLY: DEPLOY_AWS -> ERR_FORBIDDEN_PROJECT_TYPE
    act_4 = f"act_gh_dep_{uuid.uuid4().hex[:6]}"
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": act_4, "project_id": "auth-srv", "action": "DEPLOY_AWS"}
    }))
    m4 = json.loads(ws.recv())
    assert m4["payload"]["state"] == "FAILED"
    assert m4["payload"]["error_code"] == "ERR_FORBIDDEN_PROJECT_TYPE"

    # 5. GITHUB_AWS: PUSH_GITHUB -> ALLOWED
    act_5 = f"act_aws_push_{uuid.uuid4().hex[:6]}"
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": act_5, "project_id": "core-api", "action": "PUSH_GITHUB"}
    }))
    for expected_st in ["DISPATCHING", "IN_PROGRESS", "SUCCESS"]:
        st_msg = json.loads(ws.recv())
        assert st_msg["payload"]["state"] == expected_st

    # 6. GITHUB_AWS: DEPLOY_AWS -> ALLOWED (Enters ARMED state)
    act_6 = f"act_aws_dep_{uuid.uuid4().hex[:6]}"
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": act_6, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    m6 = json.loads(ws.recv())
    assert m6["payload"]["state"] == "ARMED"
    assert m6["payload"]["remaining_ms"] > 0

    ws.close()

# Requirement 2: Arm then confirm in time
def test_deploy_arm_then_confirm_in_time(live_server):
    ws, token, http_url = pair_and_drain(live_server)
    action_id = f"act_confirm_{uuid.uuid4().hex[:8]}"

    # Step 1: Arm
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    arm_msg = json.loads(ws.recv())
    assert arm_msg["payload"]["state"] == "ARMED"

    # Step 2: Confirm immediately
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_CONFIRM",
        "payload": {"token": token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))

    # Verify transitions
    assert json.loads(ws.recv())["payload"]["state"] == "DISPATCHING"
    assert json.loads(ws.recv())["payload"]["state"] == "IN_PROGRESS"
    succ = json.loads(ws.recv())["payload"]
    assert succ["state"] == "SUCCESS"
    assert succ["error_code"] is None

    ws.close()

# Requirement 3: Confirm after 5s rejected (tested with FakeClock and fast timeout)
def test_deploy_confirm_after_5s_rejected(live_server):
    ws, token, http_url = pair_and_drain(live_server)
    action_id = f"act_exp_{uuid.uuid4().hex[:8]}"

    # Arm
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    assert json.loads(ws.recv())["payload"]["state"] == "ARMED"

    # Wait for auto-disarm broadcast (50ms configured in TestConfig)
    disarm_msg = json.loads(ws.recv())
    assert disarm_msg["payload"]["state"] == "IDLE"

    # Send confirm after expiration -> Must be rejected
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_CONFIRM",
        "payload": {"token": token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    rej_msg = json.loads(ws.recv())
    assert rej_msg["payload"]["state"] == "FAILED"
    assert rej_msg["payload"]["error_code"] in ("ERR_ARM_EXPIRED", "ERR_NOT_ARMED")

    ws.close()

# Requirement 4: Confirm without arm rejected
def test_deploy_confirm_without_arm_rejected(live_server):
    ws, token, http_url = pair_and_drain(live_server)
    action_id = f"act_no_arm_{uuid.uuid4().hex[:8]}"

    # Confirm sent on un-armed project
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_CONFIRM",
        "payload": {"token": token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    rej_msg = json.loads(ws.recv())
    assert rej_msg["payload"]["state"] == "FAILED"
    assert rej_msg["payload"]["error_code"] == "ERR_NOT_ARMED"

    ws.close()

# Requirement 5: Duplicate action_id ignored
def test_duplicate_action_id_ignored(live_server):
    ws, token, http_url = pair_and_drain(live_server)
    action_id = f"act_dup_{uuid.uuid4().hex[:8]}"

    # First execution
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": action_id, "project_id": "auth-srv", "action": "PUSH_GITHUB"}
    }))
    for _ in range(3):  # DISPATCHING, IN_PROGRESS, SUCCESS
        ws.recv()

    # Second execution with exact same action_id
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": action_id, "project_id": "auth-srv", "action": "PUSH_GITHUB"}
    }))
    cached_msg = json.loads(ws.recv())
    assert cached_msg["payload"]["action_id"] == action_id
    assert cached_msg["payload"]["state"] == "SUCCESS"

    ws.close()

# Requirement 6: Disconnect while ARMED disarms
def test_disconnect_while_armed_disarms(live_server):
    engine = live_server["app"].action_engine
    orig_timeout = engine.arm_timeout_seconds
    engine.arm_timeout_seconds = 5.0
    try:
        ws1, token1, http_url = pair_and_drain(live_server)
        action_id = f"act_dc_{uuid.uuid4().hex[:8]}"

        # Client 1 arms core-api
        ws1.send(json.dumps({
            "protocol_version": "1.0",
            "type": "ACTION_REQUEST",
            "payload": {"token": token1, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
        }))
        assert json.loads(ws1.recv())["payload"]["state"] == "ARMED"

        # Client 2 connects to observe broadcast
        ws2, token2, _ = pair_and_drain(live_server)

        # Disconnect client 1 while ARMED
        ws1.close()

        # Client 2 receives auto-disarm broadcast to IDLE
        disarm_msg = json.loads(ws2.recv())
        assert disarm_msg["type"] == "ACTION_STATE"
        assert disarm_msg["payload"]["project_id"] == "core-api"
        assert disarm_msg["payload"]["state"] == "IDLE"

        # Audit log records result="DISARMED"
        admin = get_admin_session(http_url)
        audit_res = admin.get(f"{http_url}/api/admin/audit/{action_id}", timeout=5)
        assert audit_res.status_code == 200
        assert audit_res.json()["result"] == "DISARMED"

        ws2.close()
    finally:
        engine.arm_timeout_seconds = orig_timeout

# Requirement 7: Bad or revoked token rejected
def test_bad_or_revoked_token_rejected(live_server):
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    # 1. Bad token rejected
    ws = websocket.create_connection(ws_url, timeout=5)
    ws.recv()  # PAIRING_REQUIRED
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": "bad_token_12345", "action_id": "act_bad", "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    err_msg = json.loads(ws.recv())
    assert err_msg["payload"]["code"] == "ERR_UNAUTHORIZED"
    ws.close()

    # 2. Revoked token rejected
    ws2, valid_token, _ = pair_and_drain(live_server)
    admin = get_admin_session(http_url)
    rev_res = admin.post(f"{http_url}/api/admin/pairing/revoke", json={"token": valid_token}, timeout=5)
    assert rev_res.status_code == 200

    try:
        ws2.send(json.dumps({
            "protocol_version": "1.0",
            "type": "ACTION_REQUEST",
            "payload": {"token": valid_token, "action_id": "act_rev", "project_id": "core-api", "action": "DEPLOY_AWS"}
        }))
        err_msg2 = json.loads(ws2.recv())
        assert err_msg2["payload"]["code"] == "ERR_UNAUTHORIZED"
    except (websocket.WebSocketConnectionClosedException, ConnectionResetError, BrokenPipeError):
        pass
    ws2.close()

# Requirement 8: Failure sends only machine code to device while full detail goes to audit log
def test_failure_code_to_device_detail_to_audit_log(live_server):
    ws, token, http_url = pair_and_drain(live_server)
    action_id = f"act_sec_{uuid.uuid4().hex[:8]}"

    # web-portal cost exceeds budget -> triggers failure
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": action_id, "project_id": "web-portal", "action": "DEPLOY_AWS"}
    }))
    fail_msg = json.loads(ws.recv())
    payload = fail_msg["payload"]

    # Device message verification: ONLY machine code, no verbose string/trace
    assert payload["state"] == "FAILED"
    assert payload["error_code"] == "ERR_BUDGET_EXCEEDED"
    assert "error_detail" not in payload
    assert "stack" not in payload
    assert "message" not in payload

    # SQLite audit log verification: Full dictionary is stored
    admin = get_admin_session(http_url)
    audit_res = admin.get(f"{http_url}/api/admin/audit/{action_id}", timeout=5)
    assert audit_res.status_code == 200
    entry = audit_res.json()
    assert entry["result"] == "FAILED"
    assert isinstance(entry["error_detail"], dict)
    assert "monthly_cost" in entry["error_detail"]
    assert "monthly_budget" in entry["error_detail"]
    assert entry["error_detail"]["monthly_cost"] > entry["error_detail"]["monthly_budget"]

    ws.close()

# Requirement 9: Agent offline
def test_agent_offline_rejection(live_server):
    ws, token, http_url = pair_and_drain(live_server)
    action_id = f"act_offline_{uuid.uuid4().hex[:8]}"

    engine = live_server["app"].action_engine
    engine.agent_online = False
    try:
        ws.send(json.dumps({
            "protocol_version": "1.0",
            "type": "ACTION_REQUEST",
            "payload": {"token": token, "action_id": action_id, "project_id": "auth-srv", "action": "PUSH_GITHUB"}
        }))
        fail_msg = json.loads(ws.recv())
        assert fail_msg["payload"]["state"] == "FAILED"
        assert fail_msg["payload"]["error_code"] == "ERR_AGENT_OFFLINE"
    finally:
        engine.agent_online = True

    ws.close()

# Requirement 10: Budget guard on and off
def test_budget_guard_on_and_off(live_server):
    ws, token, http_url = pair_and_drain(live_server)
    engine = live_server["app"].action_engine

    # Part A: Budget guard ON (default) -> REJECTED
    act_on = f"act_bgt_on_{uuid.uuid4().hex[:6]}"
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": act_on, "project_id": "web-portal", "action": "DEPLOY_AWS"}
    }))
    m_on = json.loads(ws.recv())
    assert m_on["payload"]["state"] == "FAILED"
    assert m_on["payload"]["error_code"] == "ERR_BUDGET_EXCEEDED"

    # Part B: Budget guard OFF -> PERMITTED (ARMED)
    class TempConfig:
        BUDGET_GUARD = False
        ARM_TIMEOUT_SECONDS = 0.05
    orig_config = engine.config
    engine.config = TempConfig()
    try:
        act_off = f"act_bgt_off_{uuid.uuid4().hex[:6]}"
        ws.send(json.dumps({
            "protocol_version": "1.0",
            "type": "ACTION_REQUEST",
            "payload": {"token": token, "action_id": act_off, "project_id": "web-portal", "action": "DEPLOY_AWS"}
        }))
        m_off = json.loads(ws.recv())
        assert m_off["payload"]["state"] == "ARMED"
    finally:
        engine.config = orig_config

    ws.close()

# Requirement 11: Reconnect resumes state
def test_reconnect_resumes_state(live_server):
    ws1, token, http_url = pair_and_drain(live_server)
    action_id = f"act_res_{uuid.uuid4().hex[:8]}"

    # Arm deployment
    ws1.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    assert json.loads(ws1.recv())["payload"]["state"] == "ARMED"

    # Reconnect new client with valid token
    ws2 = websocket.create_connection(live_server["ws_url"], timeout=5)
    ws2.recv()  # PAIRING_REQUIRED
    ws2.send(json.dumps({
        "protocol_version": "1.0",
        "type": "CONNECT",
        "payload": {"token": token}
    }))
    assert json.loads(ws2.recv())["type"] == "PAIRING_RESULT"
    while True:
        raw = ws2.recv()
        msg = json.loads(raw)
        if msg["type"] != "PROJECT_STATE":
            break

    # Replay message transmits the active ARMED state!
    resume_msg = msg
    assert resume_msg["type"] == "ACTION_STATE"
    assert resume_msg["payload"]["project_id"] == "core-api"
    assert resume_msg["payload"]["state"] == "ARMED"
    assert resume_msg["payload"]["action_id"] == action_id

    ws1.close()
    ws2.close()

# Requirement 12: End-to-end scripted-device test
def test_scripted_device_e2e(live_server):
    """Simulates a complete scripted device lifecycle from pairing to confirmation to audit."""
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    # 1. Device powers up and connects to websocket
    dev_ws = websocket.create_connection(ws_url, timeout=5)
    p_req = json.loads(dev_ws.recv())
    assert p_req["type"] == "PAIRING_REQUIRED"
    pairing_code = p_req["payload"]["code"]

    # 2. Operator enters pairing code into admin console
    admin = get_admin_session(http_url)
    appr_res = admin.post(f"{http_url}/api/admin/pairing/approve", json={"code": pairing_code}, timeout=5)
    assert appr_res.status_code == 200

    # 3. Device receives PAIRING_RESULT and project states
    p_res = json.loads(dev_ws.recv())
    assert p_res["type"] == "PAIRING_RESULT"
    assert p_res["payload"]["status"] == "APPROVED"
    device_token = p_res["payload"]["token"]
    projects = []
    while True:
        msg = json.loads(dev_ws.recv())
        if msg["type"] == "PROJECT_STATE":
            projects.append(msg["payload"]["id"])
        elif msg["type"] == "SYSTEM_STATUS":
            break
    assert "core-api" in projects

    # 4. Operator performs 2s button hold on core-api -> triggers ACTION_REQUEST DEPLOY_AWS
    action_id = f"act_e2e_{uuid.uuid4().hex[:8]}"
    dev_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {"token": device_token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))
    armed_msg = json.loads(dev_ws.recv())
    assert armed_msg["type"] == "ACTION_STATE"
    assert armed_msg["payload"]["state"] == "ARMED"

    # 5. Operator taps button within 5s to confirm -> triggers ACTION_CONFIRM
    dev_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_CONFIRM",
        "payload": {"token": device_token, "action_id": action_id, "project_id": "core-api", "action": "DEPLOY_AWS"}
    }))

    # 6. Device displays progress spinner and then success checkmark
    disp = json.loads(dev_ws.recv())["payload"]
    assert disp["state"] == "DISPATCHING"
    prog = json.loads(dev_ws.recv())["payload"]
    assert prog["state"] == "IN_PROGRESS"
    succ = json.loads(dev_ws.recv())["payload"]
    assert succ["state"] == "SUCCESS"

    # 7. Operator taps button to clear success modal -> triggers ACTION_ACK
    dev_ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_ACK",
        "payload": {"token": device_token, "action_id": action_id, "project_id": "core-api"}
    }))
    idle_msg = json.loads(dev_ws.recv())
    assert idle_msg["payload"]["state"] == "IDLE"

    # 8. Audit log records complete execution
    admin = get_admin_session(http_url)
    audit_res = admin.get(f"{http_url}/api/admin/audit/{action_id}", timeout=5)
    assert audit_res.status_code == 200
    entry = audit_res.json()
    assert entry["action_id"] == action_id
    assert entry["result"] == "SUCCESS"
    assert entry["state_transitions"] == ["ARMED", "DISPATCHING", "IN_PROGRESS", "SUCCESS"]

    dev_ws.close()

# Requirement 13: Time / FakeClock direct unit test without real sleeps
def test_action_engine_fake_clock_injection(temp_data_dir):
    """Confirms clock is injectable and uses FakeClock for instantaneous time manipulation."""
    token_store = TokenStore(temp_data_dir)
    audit_log = ActionAuditLog(temp_data_dir / "audit_test.db")
    providers = get_providers(use_mocks=True)
    fake_clock = FakeClock(initial_time=1700000000.0)

    class FastConfig:
        ARM_TIMEOUT_SECONDS = 5.0
        BUDGET_GUARD = True
        AGENT_ONLINE = True

    engine = ActionEngine(
        token_store=token_store,
        github_provider=providers["github"],
        deploy_provider=providers["deploy"],
        audit_log=audit_log,
        config=FastConfig(),
        clock=fake_clock
    )

    valid_token = "pb_dev_test_fake_token_12345"
    token_store.register_token(valid_token)
    action_id = "fake_act_123"
    # Step 1: Arm deployment at T = 1700000000.0
    arm_res = engine.handle_action_request(
        token=valid_token,
        action_id=action_id,
        project_id="core-api",
        action_raw="DEPLOY_AWS"
    )
    assert arm_res["state"] == "ARMED"
    assert arm_res["remaining_ms"] == 5000

    # Advance clock by 2.0 seconds -> T = 1700000002.0
    fake_clock.advance(2.0)
    st_info = engine.get_project_state("core-api")
    assert st_info["state"] == "ARMED"
    assert st_info["remaining_ms"] == 3000

    # Advance clock past timeout (+ 3.1s) -> T = 1700000005.1
    engine.advance_clock(3.1)
    st_expired = engine.get_project_state("core-api")
    assert st_expired["state"] == "IDLE"

    # Confirm attempt after expiration must be rejected
    rej = engine.handle_action_confirm(
        token=valid_token,
        action_id=action_id,
        project_id="core-api",
        action_raw="DEPLOY_AWS"
    )
    assert rej["state"] == "FAILED"
    assert rej["error_code"] in ("ERR_ARM_EXPIRED", "ERR_NOT_ARMED")
