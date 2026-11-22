import json
import secrets
import pytest
from unittest.mock import MagicMock
from routes.websocket import WebSocketManager, ConnectionContext
from auth import TokenStore, PairingManager, hash_token
from models import make_envelope


@pytest.fixture
def mock_providers():
    github_mock = MagicMock()
    github_mock.get_projects.return_value = []
    deploy_mock = MagicMock()
    return github_mock, deploy_mock


@pytest.fixture
def ws_manager(mock_providers):
    gh, deploy = mock_providers
    token_store = TokenStore()
    pairing_mgr = PairingManager(token_store=token_store, code_ttl_seconds=300)
    return WebSocketManager(
        pairing_manager=pairing_mgr,
        token_store=token_store,
        github_provider=gh,
        deploy_provider=deploy
    )


def test_transport_registration_telemetry(ws_manager, caplog):
    """Verifies that connections track transport type and tag messages accordingly."""
    # Register Wi-Fi context
    wifi_sent = []
    wifi_ctx = ws_manager.register(
        "wifi_conn_1",
        send_callback=lambda msg: wifi_sent.append(msg),
        transport="WIFI"
    )
    assert wifi_ctx.transport == "WIFI"

    # Register Serial context
    serial_sent = []
    serial_ctx = ws_manager.register(
        "serial_conn_1",
        send_callback=lambda msg: serial_sent.append(msg),
        transport="SERIAL"
    )
    assert serial_ctx.transport == "SERIAL"

    # Send message over Wi-Fi
    with caplog.at_level("INFO"):
        ws_manager.handle_device_message(wifi_ctx, json.dumps({"type": "HEARTBEAT", "payload": {}}))
    assert "[WIFI] RX HEARTBEAT from wifi_conn_1" in caplog.text

    # Send message over Serial
    with caplog.at_level("INFO"):
        ws_manager.handle_device_message(serial_ctx, json.dumps({"type": "HEARTBEAT", "payload": {}}))
    assert "[SERIAL] RX HEARTBEAT from serial_conn_1" in caplog.text


def test_token_parity_and_transport_switching(ws_manager):
    """
    Verifies that a token registered via USB Serial is immediately valid
    over Wi-Fi without re-pairing, and device reporting tracks active transport.
    """
    # 1. Pair over USB Serial
    serial_out = []
    serial_ctx = ws_manager.register("serial_dev", send_callback=lambda m: serial_out.append(m), transport="SERIAL")
    pin = ws_manager.send_initial_handshake(serial_ctx)

    # Approve pairing in backend
    res, err, _ = ws_manager.pairing_manager.approve_code(pin)
    assert res is not None
    raw_token = res["token"]
    ws_manager.notify_pairing_approved("serial_dev", raw_token)

    # Serial connection is now authenticated
    assert serial_ctx.authenticated_token == raw_token

    # Verify active devices list reports SERIAL transport
    active_devs = ws_manager.get_connected_devices()
    assert len(active_devs) == 1
    assert active_devs[0]["transport"] == "SERIAL"
    status = ws_manager.get_device_status()
    assert status["connected"] is True
    assert status["transports"] == ["SERIAL"]

    # 2. Simulate unplugging USB (serial unregisters)
    ws_manager.unregister("serial_dev")
    assert len(ws_manager.get_connected_devices()) == 0

    # 3. Device connects over Wi-Fi using the exact same stored NVS token
    wifi_out = []
    wifi_ctx = ws_manager.register("wifi_dev", send_callback=lambda m: wifi_out.append(m), transport="WIFI")
    ws_manager.handle_device_message(wifi_ctx, json.dumps({
        "type": "CONNECT",
        "payload": {"token": raw_token}
    }))

    # Wi-Fi is authenticated with zero re-pairing
    assert wifi_ctx.authenticated_token == raw_token
    assert len(wifi_out) > 0
    resp = json.loads(wifi_out[-1])
    assert resp["type"] == "SYSTEM_STATUS"  # initial stream completed

    # Verify active devices list now reports WIFI transport
    active_devs = ws_manager.get_connected_devices()
    assert len(active_devs) == 1
    assert active_devs[0]["transport"] == "WIFI"
    status = ws_manager.get_device_status()
    assert status["connected"] is True
    assert status["transports"] == ["WIFI"]


def test_token_revocation_disconnects_active_transports(ws_manager):
    """Revoking a token disconnects active transport connections regardless of Wi-Fi or Serial."""
    token = secrets.token_hex(32)
    ws_manager.token_store.register_token(token)

    closed = []
    wifi_ctx = ws_manager.register("wifi_dev", close_callback=lambda: closed.append("WIFI"), transport="WIFI")
    wifi_ctx.authenticated_token = token

    ws_manager.disconnect_token(hash_token(token))
    assert wifi_ctx.is_closed is True
    assert "WIFI" in closed


def test_connected_devices_transport_metadata(ws_manager):
    """Verifies that active connections enrich device list with transport info."""
    token1 = "pb_dev_" + secrets.token_urlsafe(32)
    token2 = "pb_dev_" + secrets.token_urlsafe(32)
    ws_manager.token_store.register_token(token1)
    ws_manager.token_store.register_token(token2)

    # 1. Serial device
    s_ctx = ws_manager.register("s_dev", transport="SERIAL")
    s_ctx.authenticated_token = token1

    # 2. Wi-Fi device
    w_ctx = ws_manager.register("w_dev", transport="WIFI")
    w_ctx.authenticated_token = token2

    devs = ws_manager.get_connected_devices()
    assert len(devs) == 2
    dev_map = {d["token_prefix"]: d["transport"] for d in devs}
    assert dev_map[hash_token(token1)[:8]] == "SERIAL"
    assert dev_map[hash_token(token2)[:8]] == "WIFI"

    status = ws_manager.get_device_status()
    assert status["connected"] is True
    assert status["count"] == 2
    assert status["transports"] == ["SERIAL", "WIFI"]

