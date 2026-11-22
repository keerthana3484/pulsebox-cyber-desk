import json
import time
import pytest
import websocket
import requests

from conftest import get_admin_session

def test_websocket_pairing_and_project_streaming(live_server):
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    # 1. Connect without token -> Receive 6-digit pairing code
    ws = websocket.create_connection(ws_url, timeout=5)
    raw = ws.recv()
    msg = json.loads(raw)

    assert msg["type"] == "PAIRING_REQUIRED"
    code = msg["payload"]["code"]
    assert len(code) == 6
    assert msg["payload"]["expires_in"] == 300

    # 2. Approve pairing on dashboard (via authenticated HTTP session)
    admin = get_admin_session(http_url)
    approve_res = admin.post(
        f"{http_url}/api/admin/pairing/approve",
        json={"code": code},
        timeout=5
    )
    assert approve_res.status_code == 200
    assert "token_prefix" in approve_res.json()

    # 3. WebSocket should receive PAIRING_RESULT approved with token
    raw_res = ws.recv()
    pairing_res_msg = json.loads(raw_res)
    assert pairing_res_msg["type"] == "PAIRING_RESULT"
    assert pairing_res_msg["payload"]["status"] == "APPROVED"
    token = pairing_res_msg["payload"]["token"]
    assert token.startswith("pb_dev_")

    # 4. WebSocket immediately receives initial mock projects (one per message)
    received_projects = []
    status_msg = None
    while True:
        p_raw = ws.recv()
        p_msg = json.loads(p_raw)
        if p_msg["type"] == "PROJECT_STATE":
            received_projects.append(p_msg["payload"])
        elif p_msg["type"] == "SYSTEM_STATUS":
            status_msg = p_msg
            break

    assert len(received_projects) >= 4
    project_ids = [p["id"] for p in received_projects]
    assert "core-api" in project_ids
    assert "web-portal" in project_ids
    assert "auth-srv" in project_ids
    assert "docs-wiki" in project_ids

    # System status was received
    assert status_msg is not None
    assert status_msg["type"] == "SYSTEM_STATUS"
    assert status_msg["payload"]["is_stale"] is False

    # 5. Heartbeat with valid token succeeds
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "HEARTBEAT",
        "payload": {"token": token}
    }))
    hb_raw = ws.recv()
    hb_msg = json.loads(hb_raw)
    assert hb_msg["type"] == "HEARTBEAT_ACK"

    ws.close()

def test_websocket_unauthorized_token_rejection(live_server):
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    ws = websocket.create_connection(ws_url, timeout=5)
    # Drain PAIRING_REQUIRED
    ws.recv()

    # Send heartbeat with invalid/wrong token
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "HEARTBEAT",
        "payload": {"token": "invalid_wrong_token"}
    }))

    err_raw = ws.recv()
    err_msg = json.loads(err_raw)
    assert err_msg["type"] == "ERROR"
    assert err_msg["payload"]["code"] == "ERR_UNAUTHORIZED"

    ws.close()

def pair_device_helper(ws, http_url):
    code = json.loads(ws.recv())["payload"]["code"]
    admin = get_admin_session(http_url)
    res = admin.post(f"{http_url}/api/admin/pairing/approve", json={"code": code}, timeout=5)
    assert res.status_code == 200
    res_msg = json.loads(ws.recv())
    assert res_msg["type"] == "PAIRING_RESULT"
    return res_msg["payload"]["token"], res.json()["token_prefix"]

def test_websocket_revoked_token_rejection(live_server):
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    # Connect and pair
    ws = websocket.create_connection(ws_url, timeout=5)
    token, token_prefix = pair_device_helper(ws, http_url)

    # Drain initial projects + status
    while True:
        p_raw = ws.recv()
        p_msg = json.loads(p_raw)
        if p_msg["type"] == "SYSTEM_STATUS":
            break

    # Revoke token on admin API (closes device connection immediately)
    admin = get_admin_session(http_url)
    rev_res = admin.post(f"{http_url}/api/admin/pairing/revoke", json={"token": token_prefix}, timeout=5)
    assert rev_res.status_code == 200

    # Message with revoked token must be rejected or connection terminated
    try:
        ws.send(json.dumps({
            "protocol_version": "1.0",
            "type": "HEARTBEAT",
            "payload": {"token": token}
        }))
        err_msg = json.loads(ws.recv())
        assert err_msg["type"] == "ERROR"
        assert err_msg["payload"]["code"] == "ERR_UNAUTHORIZED"
    except (websocket.WebSocketConnectionClosedException, ConnectionResetError, BrokenPipeError):
        pass  # Connection severed on revoke

    try:
        ws.close()
    except Exception:
        pass

def test_deploy_permissions_enforcement(live_server):
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    # Connect and pair
    ws = websocket.create_connection(ws_url, timeout=5)
    token, _ = pair_device_helper(ws, http_url)

    # Drain initial setup
    while True:
        p_raw = ws.recv()
        p_msg = json.loads(p_raw)
        if p_msg["type"] == "SYSTEM_STATUS":
            break

    # Case 1: Deploy on GITHUB_ONLY project ('auth-srv') -> Must be REJECTED with ERR_FORBIDDEN_PROJECT_TYPE
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_TRIGGER",
        "payload": {
            "token": token,
            "action": "DEPLOY",
            "project_id": "auth-srv"
        }
    }))
    fb1 = json.loads(ws.recv())
    assert fb1["type"] == "ACTION_FEEDBACK"
    assert fb1["payload"]["status"] == "REJECTED"
    assert fb1["payload"]["code"] == "ERR_FORBIDDEN_PROJECT_TYPE"
    assert "GITHUB_ONLY" in fb1["payload"]["message"]

    # Case 2: Deploy on VIEW_ONLY project ('docs-wiki') -> Must be REJECTED with ERR_FORBIDDEN_PROJECT_TYPE
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_TRIGGER",
        "payload": {
            "token": token,
            "action": "DEPLOY",
            "project_id": "docs-wiki"
        }
    }))
    fb2 = json.loads(ws.recv())
    assert fb2["type"] == "ACTION_FEEDBACK"
    assert fb2["payload"]["status"] == "REJECTED"
    assert fb2["payload"]["code"] == "ERR_FORBIDDEN_PROJECT_TYPE"
    assert "VIEW_ONLY" in fb2["payload"]["message"]

    # Case 3: Deploy on GITHUB_AWS project ('core-api') -> Must SUCCEED with OK / DISPATCHED
    ws.send(json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_TRIGGER",
        "payload": {
            "token": token,
            "action": "DEPLOY",
            "project_id": "core-api"
        }
    }))
    fb3 = json.loads(ws.recv())
    assert fb3["type"] == "ACTION_FEEDBACK"
    assert fb3["payload"]["status"] == "DISPATCHED"
    assert fb3["payload"]["code"] == "OK"

    ws.close()

def test_reconnect_with_existing_token(live_server):
    ws_url = live_server["ws_url"]
    http_url = live_server["http_url"]

    # Pair once to get token
    ws1 = websocket.create_connection(ws_url, timeout=5)
    token, _ = pair_device_helper(ws1, http_url)
    ws1.close()

    # Reconnect presenting token via CONNECT message
    ws2 = websocket.create_connection(ws_url, timeout=5)
    # Drain initial PAIRING_REQUIRED
    ws2.recv()

    ws2.send(json.dumps({
        "protocol_version": "1.0",
        "type": "CONNECT",
        "payload": {"token": token}
    }))

    res = json.loads(ws2.recv())
    assert res["type"] == "PAIRING_RESULT"
    assert res["payload"]["status"] == "APPROVED"

    # Verify project streams follow
    p_res = json.loads(ws2.recv())
    assert p_res["type"] == "PROJECT_STATE"

    ws2.close()
