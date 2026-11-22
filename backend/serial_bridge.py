"""
PulseBox USB Serial Device Bridge
Manages bidirectional JSON-line communication over USB serial (115200 baud)
between the local backend and a physical ESP32 device.
"""

import json
import time
import logging
import threading
from typing import Optional, List, Dict, Any

try:
    import serial
    import serial.tools.list_ports
    PYSERIAL_AVAILABLE = True
except ImportError:
    serial = None
    PYSERIAL_AVAILABLE = False

logger = logging.getLogger("pulsebox.serial_bridge")

# Known USB-to-UART vendor/product substrings and IDs for ESP32 boards
USB_UART_PATTERNS = [
    "CP210",       # Silicon Labs CP2102/CP2104
    "CH340",       # WCH CH340 / CH341
    "CH341",
    "FT232",       # FTDI FT232R
    "FTDI",
    "ESP32",       # Espressif ESP32 built-in JTAG/Serial
    "ESPRESSIF",
    "USB TO UART",
    "USB-SERIAL",
    "USB SERIAL",
]

def find_esp32_serial_port() -> Optional[str]:
    """
    Scans available COM/serial ports, filtering out Bluetooth ports
    and identifying known USB-to-UART bridges used on ESP32 development boards.
    Returns the port name (e.g. 'COM3' or '/dev/ttyUSB0') or None if not found.
    """
    if not PYSERIAL_AVAILABLE:
        logger.warning("[SerialBridge] pyserial is not installed; cannot scan ports.")
        return None

    try:
        ports = list(serial.tools.list_ports.comports())
    except Exception as e:
        logger.warning(f"[SerialBridge] Failed to enumerate ports: {e}")
        return None

    valid_candidates = []
    for p in ports:
        desc = (p.description or "").upper()
        hwid = (p.hwid or "").upper()
        dev = p.device

        # Exclude Bluetooth serial links
        if "BTHENUM" in hwid or "BLUETOOTH" in desc or "BTH" in hwid:
            continue

        # Check known chip patterns
        for pattern in USB_UART_PATTERNS:
            if pattern in desc or pattern in hwid:
                logger.info(f"[SerialBridge] Identified ESP32 UART candidate: {dev} ({p.description})")
                return dev

        valid_candidates.append(dev)

    # If no specific chip matched, return first non-bluetooth port if available
    if valid_candidates:
        chosen = valid_candidates[0]
        logger.info(f"[SerialBridge] Using non-bluetooth serial candidate: {chosen}")
        return chosen

    return None


class SerialDeviceBridge:
    """
    Background worker that connects to an ESP32 over USB Serial,
    maintains a ConnectionContext registered with WebSocketManager,
    sends initial PAIRING_REQUIRED handshake, and relays JSON-line frames.
    """
    def __init__(self, ws_manager, port: Optional[str] = None, baudrate: int = 115200,
                 auto_detect: bool = True, reconnect_delay: float = 2.0, serial_factory=None):
        self.ws_manager = ws_manager
        self.explicit_port = port
        self.baudrate = baudrate
        self.auto_detect = auto_detect
        self.reconnect_delay = reconnect_delay
        self.serial_factory = serial_factory or (serial.Serial if PYSERIAL_AVAILABLE else None)

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._ser = None
        self._write_lock = threading.Lock()
        self._active_ctx = None
        self.connected_port: Optional[str] = None

    def start(self):
        """Starts the serial bridge background thread."""
        if not PYSERIAL_AVAILABLE and self.serial_factory is None:
            logger.warning("[SerialBridge] PySerial not available. Serial bridge disabled.")
            return

        if self._running:
            return

        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="PulseBox-SerialBridge", daemon=True)
        self._thread.start()
        logger.info("[SerialBridge] Worker thread started.")

    def stop(self, timeout: float = 2.0):
        """Stops the serial bridge and disconnects cleanly."""
        self._running = False
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None

        if self._active_ctx:
            try:
                self.ws_manager.unregister(self._active_ctx.conn_id)
            except Exception:
                pass
            self._active_ctx = None

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self.connected_port = None
        logger.info("[SerialBridge] Worker stopped.")

    def _resolve_port(self) -> Optional[str]:
        if self.explicit_port:
            return self.explicit_port
        if self.auto_detect:
            return find_esp32_serial_port()
        return None

    def _run_loop(self):
        while self._running:
            target_port = self._resolve_port()
            if not target_port:
                logger.debug("[SerialBridge] No physical USB-serial device detected. Waiting...")
                time.sleep(self.reconnect_delay)
                continue

            # Try to connect to serial port
            try:
                ser = self.serial_factory(target_port, self.baudrate, timeout=1.0)
            except Exception as e:
                logger.debug(f"[SerialBridge] Unable to open serial port {target_port}: {e}")
                time.sleep(self.reconnect_delay)
                continue

            self._ser = ser
            self.connected_port = target_port
            conn_id = f"serial_{target_port.replace('/', '_').replace('\\', '_')}"
            logger.info(f"[SerialBridge] Connected to ESP32 on {target_port} ({self.baudrate} baud)")

            # Define transport callbacks
            def serial_send(data_str: str) -> None:
                with self._write_lock:
                    if self._ser and hasattr(self._ser, "write"):
                        try:
                            line = (data_str + "\n").encode("utf-8")
                            self._ser.write(line)
                            if hasattr(self._ser, "flush"):
                                self._ser.flush()
                        except Exception as write_err:
                            logger.warning(f"[SerialBridge] Write error: {write_err}")

            def serial_close() -> None:
                with self._write_lock:
                    if self._ser:
                        try:
                            self._ser.close()
                        except Exception:
                            pass

            ctx = self.ws_manager.register(conn_id, send_callback=serial_send, close_callback=serial_close, transport="SERIAL")
            self._active_ctx = ctx
            logger.info(f"[SERIAL] New device connection established over USB Serial: {conn_id} on {target_port}")

            # Send initial pairing / connect handshake envelope
            self.ws_manager.send_initial_handshake(ctx)

            # Read loop
            try:
                while self._running and self._ser and getattr(self._ser, "is_open", True):
                    try:
                        raw_bytes = self._ser.readline()
                    except Exception as read_err:
                        logger.warning(f"[SerialBridge] Read exception on {target_port}: {read_err}")
                        break

                    if not raw_bytes:
                        continue

                    try:
                        line = raw_bytes.decode("utf-8", errors="replace").strip()
                    except Exception:
                        continue

                    if not line:
                        continue

                    # Protocol hygiene:
                    # 1. Ignore firmware debug logs starting with '#'
                    if line.startswith("#"):
                        logger.debug(f"[ESP32-Log] {line}")
                        continue

                    # 2. Must start with '{' and end with '}'
                    if not (line.startswith("{") and line.endswith("}")):
                        logger.debug(f"[ESP32-NonJson] {line}")
                        continue

                    # 3. Must be a complete, valid JSON object (dict)
                    try:
                        parsed = json.loads(line)
                        if not isinstance(parsed, dict):
                            logger.debug(f"[ESP32-NonObject] Dropping non-dict JSON: {line}")
                            continue
                    except (json.JSONDecodeError, ValueError) as json_err:
                        logger.debug(f"[ESP32-CorruptJson] Dropping corrupt/partial frame: {json_err} | Line: {line}")
                        continue

                    # 4. Valid complete JSON object -> dispatch to protocol handler
                    try:
                        self.ws_manager.handle_device_message(ctx, line)
                    except Exception as handler_err:
                        logger.error(f"[SerialBridge] Error processing message: {handler_err}")

            finally:
                logger.info(f"[SerialBridge] Disconnected from {target_port}")
                self.ws_manager.unregister(conn_id)
                self._active_ctx = None
                self.connected_port = None
                if self._ser:
                    try:
                        self._ser.close()
                    except Exception:
                        pass
                    self._ser = None

            time.sleep(self.reconnect_delay)

