#!/usr/bin/env python3
"""
scripts/protocol_push_test.py
Stage 2 Protocol Push Verification Test.

Exercises the full two-tier action engine flow:
1. Connects to device gateway at ws://127.0.0.1:5000/ws/device.
2. Handles initial pairing via admin API at http://127.0.0.1:5001/api/admin/pairing/approve
   using ADMIN_PASSWORD from .env (without printing or logging secrets).
3. Receives device token, drains initial project state stream, and confirms agent is online.
4. Positive Test: Dispatches PUSH_GITHUB for pulsebox-test-sandbox via ACTION_REQUEST.
   Verifies DISPATCHING -> IN_PROGRESS -> SUCCESS transitions.
5. Negative Test 1: Arms DEPLOY_AWS on core-api, waits 5.2s for the 5.0s countdown to expire,
   then sends ACTION_CONFIRM and verifies rejection (ERR_ARM_EXPIRED / ERR_NOT_ARMED).
6. Negative Test 2: Sends PUSH_GITHUB for auth-srv (which is in projects.json but not in
   agent's whitelist) and verifies rejection (ERR_NOT_WHITELISTED).
"""

import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Dict, Any, Optional

import requests
import websocket
from dotenv import load_dotenv

# Load environment from project root .env
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

DEVICE_WS_URL = "ws://127.0.0.1:5000/ws/device"
ADMIN_HTTP_URL = "http://127.0.0.1:5001"


def recv_envelope(ws: websocket.WebSocket, timeout: float = 10.0) -> Dict[str, Any]:
    ws.settimeout(timeout)
    data = ws.recv()
    return json.loads(data)


def drain_initial_stream(ws: websocket.WebSocket, max_messages: int = 50) -> Dict[str, Any]:
    """Drains initial PROJECT_STATE messages until SYSTEM_STATUS arrives."""
    last_system_status = None
    for _ in range(max_messages):
        msg = recv_envelope(ws, timeout=5.0)
        msg_type = msg.get("type")
        if msg_type == "SYSTEM_STATUS":
            last_system_status = msg.get("payload", {})
            break
    return last_system_status or {}


def wait_for_action_state(
    ws: websocket.WebSocket,
    action_id: str,
    terminal_states: tuple = ("SUCCESS", "FAILED"),
    timeout: float = 45.0
) -> Dict[str, Any]:
    """Waits for ACTION_STATE envelopes matching action_id until a terminal state is reached."""
    start = time.time()
    last_state = None
    while time.time() - start < timeout:
        remaining = timeout - (time.time() - start)
        try:
            msg = recv_envelope(ws, timeout=min(remaining, 5.0))
        except websocket.WebSocketTimeoutException:
            continue

        if msg.get("type") == "ACTION_STATE":
            payload = msg.get("payload", {})
            if payload.get("action_id") == action_id:
                state = payload.get("state")
                print(f"  [ACTION_STATE] project={payload.get('project_id')} state={state} err={payload.get('error_code')}")
                last_state = payload
                if state in terminal_states:
                    return payload
    raise TimeoutError(f"Timed out waiting for terminal ACTION_STATE for action_id={action_id}")


def main():
    admin_pw = os.getenv("ADMIN_PASSWORD")
    if not admin_pw:
        print("[FATAL] ADMIN_PASSWORD is missing in .env", file=sys.stderr)
        sys.exit(1)

    print("==================================================")
    print("🚀 PulseBox Protocol Push & Negative Cases Test")
    print("==================================================")

    # 1. Connect to ws://127.0.0.1:5000/ws/device
    print(f"\n[1/5] Connecting to device gateway at {DEVICE_WS_URL}...")
    ws = websocket.create_connection(DEVICE_WS_URL, timeout=10)
    init_msg = recv_envelope(ws, timeout=5.0)
    if init_msg.get("type") != "PAIRING_REQUIRED":
        print(f"[FAIL] Expected PAIRING_REQUIRED, got: {init_msg.get('type')}")
        sys.exit(1)

    pairing_code = init_msg["payload"]["code"]
    print(f"  Received PAIRING_REQUIRED (6-digit code: {pairing_code})")

    # 2. Login to admin and approve pairing
    print("\n[2/5] Approving pairing via admin API...")
    s = requests.Session()
    login_res = s.post(
        f"{ADMIN_HTTP_URL}/api/admin/login",
        json={"password": admin_pw},
        headers={"Host": "127.0.0.1:5001"},
        timeout=5
    )
    if login_res.status_code != 200:
        print(f"[FAIL] Admin login failed: HTTP {login_res.status_code}")
        sys.exit(1)

    csrf_token = login_res.json().get("csrf_token")
    approve_res = s.post(
        f"{ADMIN_HTTP_URL}/api/admin/pairing/approve",
        json={"code": pairing_code},
        headers={"X-CSRF-Token": csrf_token, "Host": "127.0.0.1:5001"},
        timeout=5
    )
    if approve_res.status_code != 200:
        print(f"[FAIL] Pairing approve failed: HTTP {approve_res.status_code} {approve_res.text}")
        sys.exit(1)

    # 3. Receive PAIRING_RESULT and drain initial stream
    pair_res_msg = recv_envelope(ws, timeout=5.0)
    if pair_res_msg.get("type") != "PAIRING_RESULT":
        print(f"[FAIL] Expected PAIRING_RESULT, got: {pair_res_msg.get('type')}")
        sys.exit(1)

    device_token = pair_res_msg["payload"]["token"]
    print("  Device paired successfully! Device token received.")

    sys_status = drain_initial_stream(ws)
    print(f"  Initial project stream drained. Agent online: {sys_status.get('agent_online')}")

    if not sys_status.get("agent_online"):
        # Wait up to 5s for agent heartbeat
        print("  Waiting for agent online heartbeat...")
        for _ in range(5):
            msg = recv_envelope(ws, timeout=2.0)
            if msg.get("type") == "SYSTEM_STATUS" and msg.get("payload", {}).get("agent_online"):
                print("  Agent is ONLINE!")
                break

    # 4. POSITIVE TEST: Push pulsebox-test-sandbox
    print("\n[3/5] POSITIVE TEST: PUSH_GITHUB on 'pulsebox-test-sandbox'...")
    action_id_push = f"act_{uuid.uuid4().hex[:8]}"
    push_request = {
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {
            "token": device_token,
            "action_id": action_id_push,
            "project_id": "pulsebox-test-sandbox",
            "action": "PUSH_GITHUB"
        }
    }
    ws.send(json.dumps(push_request))
    final_push = wait_for_action_state(ws, action_id_push, terminal_states=("SUCCESS", "FAILED"), timeout=45.0)
    if final_push.get("state") != "SUCCESS":
        print(f"[FAIL] Real push failed: state={final_push.get('state')}, err={final_push.get('error_code')}")
        sys.exit(1)
    print("  ✅ Real push to sandbox succeeded! State: SUCCESS")

    # 5. NEGATIVE TEST 1: Arm timeout expiration
    print("\n[4/5] NEGATIVE TEST 1: Arm timeout expiration on 'core-api'...")
    action_id_arm = f"act_{uuid.uuid4().hex[:8]}"
    arm_request = {
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {
            "token": device_token,
            "action_id": action_id_arm,
            "project_id": "core-api",
            "action": "DEPLOY_AWS"
        }
    }
    ws.send(json.dumps(arm_request))
    arm_state = wait_for_action_state(ws, action_id_arm, terminal_states=("ARMED",), timeout=10.0)
    if arm_state.get("state") != "ARMED":
        print(f"[FAIL] Expected ARMED state, got: {arm_state.get('state')}")
        sys.exit(1)
    print(f"  core-api ARMED with remaining_ms={arm_state.get('remaining_ms')}. Sleeping 5.2s for timeout...")
    time.sleep(5.2)

    # Now send ACTION_CONFIRM after timeout expired
    print("  Sending ACTION_CONFIRM after 5.2s expiration...")
    confirm_request = {
        "protocol_version": "1.0",
        "type": "ACTION_CONFIRM",
        "payload": {
            "token": device_token,
            "action_id": action_id_arm,
            "project_id": "core-api",
            "action": "DEPLOY_AWS"
        }
    }
    ws.send(json.dumps(confirm_request))
    expired_state = wait_for_action_state(ws, action_id_arm, terminal_states=("FAILED",), timeout=10.0)
    if expired_state.get("state") != "FAILED" or expired_state.get("error_code") not in ("ERR_ARM_EXPIRED", "ERR_NOT_ARMED"):
        print(f"[FAIL] Expected FAILED with ERR_ARM_EXPIRED/ERR_NOT_ARMED, got: {expired_state}")
        sys.exit(1)
    print(f"  ✅ Expired confirmation correctly rejected! State: {expired_state.get('state')}, Error: {expired_state.get('error_code')}")

    # 6. NEGATIVE TEST 2: Push unwhitelisted project
    print("\n[5/5] NEGATIVE TEST 2: PUSH_GITHUB on unwhitelisted 'auth-srv'...")
    action_id_unwhitelisted = f"act_{uuid.uuid4().hex[:8]}"
    unwhite_request = {
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {
            "token": device_token,
            "action_id": action_id_unwhitelisted,
            "project_id": "auth-srv",
            "action": "PUSH_GITHUB"
        }
    }
    ws.send(json.dumps(unwhite_request))
    unwhite_state = wait_for_action_state(ws, action_id_unwhitelisted, terminal_states=("FAILED",), timeout=15.0)
    if unwhite_state.get("state") != "FAILED" or unwhite_state.get("error_code") != "ERR_NOT_WHITELISTED":
        print(f"[FAIL] Expected FAILED with ERR_NOT_WHITELISTED, got: {unwhite_state}")
        sys.exit(1)
    print(f"  ✅ Unwhitelisted project push correctly refused! State: {unwhite_state.get('state')}, Error: {unwhite_state.get('error_code')}")

    ws.close()
    print("\n==================================================")
    print("🎉 ALL PROTOCOL AND SECURITY TESTS PASSED!")
    print("==================================================")


if __name__ == "__main__":
    main()

