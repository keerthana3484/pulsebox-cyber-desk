import sys
import time
import logging
from typing import Tuple, Optional

logger = logging.getLogger(__name__)

class PresenceDetector:
    """
    Detects laptop user presence and idle time.
    
    Implementation:
    - Windows: Uses ctypes to invoke GetLastInputInfo (user32.dll) and GetTickCount (kernel32.dll).
    - Linux / macOS / Other: Graceful fallback with informative log message, defaulting to active.
    - Transitions: Tracks state changes and signals has_changed=True only upon active/idle transitions.
    """
    def __init__(self, idle_threshold_seconds: int = 300):
        self.idle_threshold_seconds = idle_threshold_seconds
        self.last_state: Optional[str] = None
        self._is_windows = sys.platform == "win32"
        self._warned_unsupported = False

        if self._is_windows:
            import ctypes
            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", ctypes.c_uint),
                    ("dwTime", ctypes.c_uint)
                ]
            self._LASTINPUTINFO = LASTINPUTINFO
            self._user32 = ctypes.windll.user32
            self._kernel32 = ctypes.windll.kernel32
        else:
            self._LASTINPUTINFO = None
            self._user32 = None
            self._kernel32 = None

    def get_idle_seconds(self) -> int:
        """Calculates current user idle seconds since last keyboard/mouse input."""
        if not self._is_windows:
            if not self._warned_unsupported:
                logger.info(
                    f"[PresenceDetector] Platform '{sys.platform}' does not support GetLastInputInfo; "
                    "native idle detection disabled (defaulting to active)."
                )
                self._warned_unsupported = True
            return 0

        try:
            import ctypes
            lii = self._LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(self._LASTINPUTINFO)
            if not self._user32.GetLastInputInfo(ctypes.byref(lii)):
                return 0

            # Get current tick count
            tick = self._kernel32.GetTickCount()
            idle_ms = tick - lii.dwTime
            return max(0, int(idle_ms / 1000))
        except Exception as e:
            logger.debug(f"[PresenceDetector] Error querying idle time: {e}")
            return 0

    def check_presence(self) -> Tuple[str, int, bool]:
        """
        Evaluates current user presence.
        Returns:
            (state: "active"|"idle", idle_seconds: int, has_changed: bool)
        """
        idle_sec = self.get_idle_seconds()
        current_state = "idle" if idle_sec >= self.idle_threshold_seconds else "active"

        has_changed = (self.last_state is not None and self.last_state != current_state)
        self.last_state = current_state

        return current_state, idle_sec, has_changed
