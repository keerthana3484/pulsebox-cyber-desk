import re
import json
import hashlib
import pytest
from auth import PairingManager, TokenStore, hash_token, RateLimiter
from config import Config
from app import create_admin_app

def test_generate_6_digit_code(temp_data_dir):
    store = TokenStore(temp_data_dir)
    manager = PairingManager(store, code_ttl_seconds=300)

    code = manager.create_pairing_code("conn-1")
    assert re.match(r"^\d{6}$", code)
    assert len(code) == 6

def test_token_stored_as_hash_never_raw(temp_data_dir):
    store = TokenStore(temp_data_dir)
    manager = PairingManager(store, code_ttl_seconds=300)

    code = manager.create_pairing_code("conn-sec")
    res, err, _ = manager.approve_code(code)
    assert res is not None
    raw_token = res["token"]

    # Raw token starts with pb_dev_
    assert raw_token.startswith("pb_dev_")

    # Verify memory store contains SHA-256 hash, NOT raw token
    expected_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    assert expected_hash in store._token_hashes
    assert raw_token not in store._token_hashes

    # Verify disk file contains only hashes, NEVER raw token
    tokens_file = temp_data_dir / "paired_tokens.json"
    assert tokens_file.exists()
    with open(tokens_file, "r", encoding="utf-8") as f:
        disk_content = f.read()
        assert raw_token not in disk_content
        assert expected_hash in disk_content

    # Token validation works by hashing candidate
    assert store.is_valid_token(raw_token)
    assert not store.is_valid_token("wrong_token")

def test_pairing_code_approval(temp_data_dir):
    store = TokenStore(temp_data_dir)
    manager = PairingManager(store, code_ttl_seconds=300)

    code = manager.create_pairing_code("conn-2")
    res, err, _ = manager.approve_code(code)
    assert res is not None
    token = res["token"]
    assert token.startswith("pb_dev_")
    assert res["connection_id"] == "conn-2"

    # Token must be in store
    assert store.is_valid_token(token)

    # Re-approving same code fails (one-time use)
    res_again, _, _ = manager.approve_code(code)
    assert res_again is None

def test_pairing_code_expiration(temp_data_dir):
    store = TokenStore(temp_data_dir)
    # 0 second TTL for instant expiration
    manager = PairingManager(store, code_ttl_seconds=0)

    code = manager.create_pairing_code("conn-exp")
    res, err, _ = manager.approve_code(code)
    assert res is None
    assert err == "ERR_PAIRING_EXPIRED"

def test_rate_limiting_lockout_on_pairing(auth_client, app):
    headers = {"X-CSRF-Token": auth_client.csrf_token}
    # Attempt 5 bad codes
    for _ in range(5):
        res = auth_client.post(
            "/api/admin/pairing/approve",
            json={"code": "000000"},
            headers=headers,
            environ_base={"REMOTE_ADDR": "127.0.0.1"}
        )
        assert res.status_code in (400, 429)

    # 6th attempt must trigger rate limit lockout (HTTP 429)
    res_locked = auth_client.post(
        "/api/admin/pairing/approve",
        json={"code": "000000"},
        headers=headers,
        environ_base={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res_locked.status_code == 429
    data = res_locked.get_json()
    assert data["code"] == "ERR_RATE_LIMITED"
    assert data["retry_after"] > 0

def test_admin_approve_and_revoke_endpoints(auth_client, app):
    manager = app.pairing_manager
    code = manager.create_pairing_code("conn-api")
    headers = {"X-CSRF-Token": auth_client.csrf_token}

    # 1. Approve via admin route on localhost
    res = auth_client.post(
        "/api/admin/pairing/approve",
        json={"code": code},
        headers=headers,
        environ_base={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "APPROVED"
    assert "token_prefix" in data
    token_prefix = data["token_prefix"]

    # Verify tokens list only shows safe prefixes, never raw token
    tokens_res = auth_client.get(
        "/api/admin/pairing/tokens",
        environ_base={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert tokens_res.status_code == 200
    tokens_data = tokens_res.get_json()["tokens"]
    assert len(tokens_data) >= 1
    assert tokens_data[0]["token_prefix"] == token_prefix

    # 2. Revoke token
    rev_res = auth_client.post(
        "/api/admin/pairing/revoke",
        json={"token": token_prefix},
        headers=headers,
        environ_base={"REMOTE_ADDR": "127.0.0.1"}
    )
    assert rev_res.status_code == 200
    rev_data = rev_res.get_json()
    assert rev_data["status"] == "REVOKED"

def test_admin_source_ip_check_native(client, app):
    # Non-localhost IP must get 403 Forbidden natively
    res = client.post(
        "/api/admin/pairing/approve",
        json={"code": "123456"},
        environ_base={"REMOTE_ADDR": "192.168.1.50"}
    )
    assert res.status_code == 403
    data = res.get_json()
    assert data["code"] == "ERR_FORBIDDEN_SOURCE_IP"

def test_admin_source_ip_check_docker_mode(client, app, monkeypatch):
    # In Docker mode, accept strictly the Docker gateway address, not all 10/8, 172.16/12 or 192.168/16
    monkeypatch.setattr(Config, "IN_DOCKER", True)
    monkeypatch.setattr(Config, "DOCKER_GATEWAY_IP", "172.17.0.1")

    # 1. Configured Docker gateway IP (172.17.0.1) -> Allowed
    res_gateway = client.post(
        "/api/admin/pairing/approve",
        json={"code": "000000"},
        environ_base={"REMOTE_ADDR": "172.17.0.1"}
    )
    assert res_gateway.status_code != 403

    # 2. Other private RFC1918 IPs (10/8, 172.16/12, 192.168/16) -> Rejected (403)
    for other_private_ip in ("10.0.0.1", "172.16.5.10", "192.168.1.50"):
        res = client.post(
            "/api/admin/pairing/approve",
            json={"code": "000000"},
            environ_base={"REMOTE_ADDR": other_private_ip}
        )
        assert res.status_code == 403, f"Expected 403 Forbidden for non-gateway private IP {other_private_ip}"

    # 3. Public internet IP -> Rejected (403)
    res_public = client.post(
        "/api/admin/pairing/approve",
        json={"code": "000000"},
        environ_base={"REMOTE_ADDR": "198.51.100.1"}
    )
    assert res_public.status_code == 403

    # 4. Configurable via environment variable
    monkeypatch.setattr(Config, "DOCKER_GATEWAY_IP", "172.28.0.1")
    res_custom_gw = client.post(
        "/api/admin/pairing/approve",
        json={"code": "000000"},
        environ_base={"REMOTE_ADDR": "172.28.0.1"}
    )
    assert res_custom_gw.status_code != 403

    # Old gateway is now rejected
    res_old_gw = client.post(
        "/api/admin/pairing/approve",
        json={"code": "000000"},
        environ_base={"REMOTE_ADDR": "172.17.0.1"}
    )
    assert res_old_gw.status_code == 403

def test_dedicated_admin_app():
    admin_app = create_admin_app()
    client = admin_app.test_client()

    # Index
    res = client.get("/")
    assert res.status_code == 200
    assert res.get_json()["service"] == "PulseBox Admin Console"

    # Health
    h_res = client.get("/api/admin/health", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert h_res.status_code == 200
    assert h_res.get_json()["status"] == "ok"
