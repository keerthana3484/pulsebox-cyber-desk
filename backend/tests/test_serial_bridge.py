import io
import json
import time
import secrets
import queue
import threading
from typing import Optional, List
from unittest.mock import MagicMock, patch

import pytest
from serial_bridge import SerialDeviceBridge, find_esp32_serial_port
from routes.websocket import WebSocketManager, ConnectionContext
from auth import TokenStore, PairingManager
from models import make_envelope


class MockSerialPort:
    """In-memory mock for a serial.Serial device."""
    def __init__(self, in_data: bytes = b"", read_delay: float = 0.0):
        self.is_open = True
        self._in_buffer = io.BytesIO(in_data)
        self._out_buffer = io.BytesIO()
        self.read_delay = read_delay
        self.closed = False
        self._lock = threading.Lock()

    def readline(self) -> bytes:
        if not self.is_open:
            raise OSError("Port closed")
        if self.read_delay > 0:
            time.sleep(self.read_delay)
        with self._lock:
            line = self._in_buffer.readline()
            if not line:
                # Keep thread from spinning too fast on EOF
                time.sleep(0.01)
            return line

    def write(self, data: bytes) -> int:
        if not self.is_open:
            raise OSError("Port closed")
        with self._lock:
            self._out_buffer.write(data)
            return len(data)

    def flush(self):
        pass

    def close(self):
        self.is_open = False
        self.closed = True

    def get_written_lines(self) -> List[str]:
        with self._lock:
            val = self._out_buffer.getvalue().decode("utf-8")
        return [l.strip() for l in val.split("\n") if l.strip()]


class MockPortInfo:
    def __init__(self, device: str, description: str, hwid: str):
        self.device = device
        self.description = description
        self.hwid = hwid


def test_find_esp32_serial_port_ignores_bluetooth():
    mock_ports = [
        MockPortInfo("COM7", "Standard Serial over Bluetooth link (COM7)", "BTHENUM\\{00001101}"),
        MockPortInfo("COM8", "Standard Serial over Bluetooth link (COM8)", "BTHENUM\\{00001102}"),
        MockPortInfo("COM3", "Silicon Labs CP210x USB to UART Bridge (COM3)", "USB\\VID_10C4&PID_EA60"),
    ]
    with patch("serial.tools.list_ports.comports", return_value=mock_ports):
        chosen = find_esp32_serial_port()
        assert chosen == "COM3"


def test_find_esp32_serial_port_no_usb_candidate():
    mock_ports = [
        MockPortInfo("COM7", "Standard Serial over Bluetooth link (COM7)", "BTHENUM\\{00001101}"),
    ]
    with patch("serial.tools.list_ports.comports", return_value=mock_ports):
        chosen = find_esp32_serial_port()
        assert chosen is None


def test_serial_bridge_initial_handshake_and_connect(tmp_path):
    # Setup WS Manager with mock dependencies
    token_store = TokenStore(tmp_path)
    test_token = secrets.token_hex(32)
    token_store.register_token(test_token)
    pairing_manager = PairingManager(token_store)

    github_provider = MagicMock()
    github_provider.get_projects.return_value = []
    deploy_provider = MagicMock()

    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=github_provider,
        deploy_provider=deploy_provider
    )

    # Inbound data: ESP32 debug line, then a valid CONNECT frame, then another debug line
    connect_payload = json.dumps({
        "protocol_version": "1.0",
        "type": "CONNECT",
        "payload": {"token": test_token}
    })
    inbound_stream = (
        b"[WiFi] Connecting to AP...\n"
        b"[mDNS] pulsebox.local query...\n"
        + connect_payload.encode("utf-8") + b"\n"
        b"[TFT] Display initialized.\n"
    )

    mock_port = MockSerialPort(in_data=inbound_stream)

    def mock_factory(port, baudrate, timeout=1.0):
        return mock_port

    bridge = SerialDeviceBridge(
        ws_manager=ws_manager,
        port="COM3",
        baudrate=115200,
        reconnect_delay=0.05,
        serial_factory=mock_factory
    )

    bridge.start()
    # Allow worker thread to process initial handshake and the CONNECT message
    time.sleep(0.3)
    bridge.stop()

    written = mock_port.get_written_lines()
    assert len(written) >= 2, f"Expected at least PAIRING_REQUIRED and PAIRING_RESULT, got: {written}"

    # Envelope 1: PAIRING_REQUIRED from initial handshake
    env0 = json.loads(written[0])
    assert env0["type"] == "PAIRING_REQUIRED"
    assert "code" in env0["payload"]

    # Envelope 2: PAIRING_RESULT status APPROVED from CONNECT
    env1 = json.loads(written[1])
    assert env1["type"] == "PAIRING_RESULT"
    assert env1["payload"]["status"] == "APPROVED"


def test_serial_bridge_heartbeat_ack(tmp_path):
    token_store = TokenStore(tmp_path)
    test_token = secrets.token_hex(32)
    token_store.register_token(test_token)
    pairing_manager = PairingManager(token_store)

    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=MagicMock(),
        deploy_provider=MagicMock()
    )

    heartbeat_msg = json.dumps({
        "protocol_version": "1.0",
        "type": "HEARTBEAT",
        "payload": {"token": test_token}
    })
    mock_port = MockSerialPort(in_data=heartbeat_msg.encode("utf-8") + b"\n")

    bridge = SerialDeviceBridge(
        ws_manager=ws_manager,
        port="COM3",
        reconnect_delay=0.05,
        serial_factory=lambda p, b, timeout=1.0: mock_port
    )
    bridge.start()
    time.sleep(0.2)
    bridge.stop()

    written = mock_port.get_written_lines()
    types = [json.loads(line)["type"] for line in written]
    assert "PAIRING_REQUIRED" in types
    assert "HEARTBEAT_ACK" in types


def test_serial_bridge_invalid_token_error(tmp_path):
    token_store = TokenStore(tmp_path)
    pairing_manager = PairingManager(token_store)

    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=MagicMock(),
        deploy_provider=MagicMock()
    )

    bad_connect = json.dumps({
        "protocol_version": "1.0",
        "type": "CONNECT",
        "payload": {"token": "invalid_wrong_token_12345"}
    })
    mock_port = MockSerialPort(in_data=bad_connect.encode("utf-8") + b"\n")

    bridge = SerialDeviceBridge(
        ws_manager=ws_manager,
        port="COM3",
        reconnect_delay=0.05,
        serial_factory=lambda p, b, timeout=1.0: mock_port
    )
    bridge.start()
    time.sleep(0.2)
    bridge.stop()

    written = mock_port.get_written_lines()
    types = [json.loads(line)["type"] for line in written]
    assert "ERROR" in types
    error_env = next(json.loads(l) for l in written if json.loads(l)["type"] == "ERROR")
    assert error_env["payload"]["code"] == "ERR_UNAUTHORIZED"


def test_serial_bridge_action_request_routing(tmp_path):
    token_store = TokenStore(tmp_path)
    test_token = secrets.token_hex(32)
    token_store.register_token(test_token)
    pairing_manager = PairingManager(token_store)

    action_engine = MagicMock()
    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=MagicMock(),
        deploy_provider=MagicMock(),
        action_engine=action_engine
    )

    action_req = json.dumps({
        "protocol_version": "1.0",
        "type": "ACTION_REQUEST",
        "payload": {
            "token": test_token,
            "action_id": "act_test_123",
            "project_id": "core-api",
            "action": "PUSH_GITHUB"
        }
    })
    mock_port = MockSerialPort(in_data=action_req.encode("utf-8") + b"\n")

    bridge = SerialDeviceBridge(
        ws_manager=ws_manager,
        port="COM3",
        reconnect_delay=0.05,
        serial_factory=lambda p, b, timeout=1.0: mock_port
    )
    bridge.start()
    time.sleep(0.2)
    bridge.stop()

    assert action_engine.handle_action_request.called
    kwargs = action_engine.handle_action_request.call_args[1]
    assert kwargs["action_id"] == "act_test_123"
    assert kwargs["project_id"] == "core-api"
    assert kwargs["action_raw"] == "PUSH_GITHUB"


def test_serial_bridge_clean_stop_unregisters(tmp_path):
    token_store = TokenStore(tmp_path)
    pairing_manager = PairingManager(token_store)

    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=MagicMock(),
        deploy_provider=MagicMock()
    )

    mock_port = MockSerialPort()
    bridge = SerialDeviceBridge(
        ws_manager=ws_manager,
        port="COM3",
        reconnect_delay=0.05,
        serial_factory=lambda p, b, timeout=1.0: mock_port
    )
    bridge.start()
    time.sleep(0.1)
    assert len(ws_manager.connections) == 1
    bridge.stop()
    assert len(ws_manager.connections) == 0
    assert mock_port.closed is True


def test_serial_bridge_protocol_hygiene(tmp_path):
    token_store = TokenStore(tmp_path)
    test_token = secrets.token_hex(32)
    token_store.register_token(test_token)
    pairing_manager = PairingManager(token_store)

    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=MagicMock(),
        deploy_provider=MagicMock()
    )

    # Spy on handle_device_message
    handled_messages = []
    orig_handle = ws_manager.handle_device_message
    def spy_handle(ctx, line):
        handled_messages.append(line)
        return orig_handle(ctx, line)
    ws_manager.handle_device_message = spy_handle

    valid_heartbeat = json.dumps({
        "protocol_version": "1.0",
        "type": "HEARTBEAT",
        "payload": {"token": test_token}
    })

    # Mixed stream with '#' debug logs, bootloader lines, partial frames, garbage, non-dict JSON, and one valid frame
    dirty_stream = (
        b"# [WiFi] Connecting to network...\n"
        b"# [mDNS] Resolved pulsebox.local to 192.168.1.100\n"
        b"rst:0x1 (POWERON_RESET),boot:0x13 (SPI_FAST_FLASH_BOOT)\n"
        b"configsip: 0, SPIWP:0xee\n"
        b"\xff\xfe\x00\x01\n"
        b"{\"truncated\": \"missing end brace\n"
        b"{\"broken_json\": 123,,}\n"
        b"[1, 2, 3]\n"
        b"42\n"
        b"plain text line without braces\n"
        + valid_heartbeat.encode("utf-8") + b"\n"
        b"# [TAP] Deploy CONFIRMED\n"
        b"{corrupt: not_quoted}\n"
    )

    mock_port = MockSerialPort(in_data=dirty_stream)
    bridge = SerialDeviceBridge(
        ws_manager=ws_manager,
        port="COM3",
        reconnect_delay=0.05,
        serial_factory=lambda p, b, timeout=1.0: mock_port
    )
    bridge.start()
    time.sleep(0.3)
    bridge.stop()

    # Protocol handler MUST only receive the single valid JSON object
    assert len(handled_messages) == 1
    assert json.loads(handled_messages[0])["type"] == "HEARTBEAT"

    # Confirm bridge answered with HEARTBEAT_ACK without crashing
    written = mock_port.get_written_lines()
    types = [json.loads(line)["type"] for line in written]
    assert "PAIRING_REQUIRED" in types
    assert "HEARTBEAT_ACK" in types


def test_serial_bridge_reconnect_on_unplug_replug(tmp_path):
    token_store = TokenStore(tmp_path)
    test_token = secrets.token_hex(32)
    token_store.register_token(test_token)
    pairing_manager = PairingManager(token_store)

    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=MagicMock(),
        deploy_provider=MagicMock()
    )

    port1_mock = MockSerialPort(in_data=b"# First connection\n")
    port2_mock = MockSerialPort(in_data=json.dumps({
        "protocol_version": "1.0",
        "type": "HEARTBEAT",
        "payload": {"token": test_token}
    }).encode("utf-8") + b"\n")

    port_call_count = [0]
    def alternating_factory(p, b, timeout=1.0):
        port_call_count[0] += 1
        if port_call_count[0] == 1:
            return port1_mock
        return port2_mock

    bridge = SerialDeviceBridge(
        ws_manager=ws_manager,
        port="COM3",
        reconnect_delay=0.05,
        serial_factory=alternating_factory
    )
    bridge.start()
    time.sleep(0.15)
    assert bridge.connected_port == "COM3"
    assert len(ws_manager.connections) == 1

    # Simulate USB cable unplug by closing port1 and making next read raise an OSError/SerialException
    port1_mock.is_open = False

    # Wait for bridge to detect disconnect and reconnect to port2
    time.sleep(0.3)
    assert bridge.connected_port == "COM3"
    assert len(ws_manager.connections) == 1

    # Verify heartbeat was processed on reconnected port2
    written2 = port2_mock.get_written_lines()
    types2 = [json.loads(line)["type"] for line in written2]
    assert "HEARTBEAT_ACK" in types2

    bridge.stop()
    assert len(ws_manager.connections) == 0

