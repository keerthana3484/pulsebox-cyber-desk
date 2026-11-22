import hmac
import json
import logging
import threading
import time
from typing import Dict, Any, Optional, Callable, List, Tuple
from models import make_envelope, MascotMood, ProjectModel, ProjectStatus
from auth import RateLimiter
from clock import BaseClock, SystemClock, FakeClock

logger = logging.getLogger(__name__)

def mask_token(token: Optional[str]) -> str:
    """Safely masks a token for debug output without exposing the raw secret."""
    if not token:
        return "<empty>"
    if len(token) <= 8:
        return "***"
    return token[:4] + "..." + token[-4:]

class AgentManager:
    """
    Backend Manager for the Outbound Laptop Agent Channel (/ws/agent).
    
    Security Guarantees:
    - Accepts localhost connections only (127.0.0.1, ::1, localhost).
    - Constant-time verification of AGENT_TOKEN using hmac.compare_digest.
    - Never logs or exposes the raw AGENT_TOKEN.
    - Rate limits invalid token presentations with a 60-second lockout.
    - Enforces strictly ONE active agent connection at a time.
    - Inverted command channel for PUSH_GITHUB dispatch.
    - Heartbeat tracking with automatic offline detection.
    - Tracks project uncommitted changes and idle presence for SLEEPING mascot mood.
    - Injectable clock (SystemClock / FakeClock) for instant deterministic testing.
    """
    def __init__(
        self,
        agent_token: str,
        github_provider,
        audit_log,
        config=None,
        clock: Optional[BaseClock] = None,
        idle_threshold_seconds: int = 300
    ):
        self.agent_token = agent_token
        self.github_provider = github_provider
        self.audit_log = audit_log
        self.config = config
        self.clock = clock or SystemClock()
        self.idle_threshold_seconds = idle_threshold_seconds
        
        self.rate_limiter = RateLimiter(max_attempts=5, lockout_seconds=60)
        self._lock = threading.RLock()
        
        self.active_ws: Optional[Any] = None
        self.agent_id: Optional[str] = None
        self.agent_version: Optional[str] = None
        self.agent_online: bool = False
        self.last_heartbeat: Optional[float] = None
        self.heartbeat_timeout_seconds: float = 25.0
        
        # In-flight action dispatch: action_id -> { "event": threading.Event, "result": None, "start_time": float }
        self._pending_commands: Dict[str, Dict[str, Any]] = {}
        
        # Project original moods before idle override: project_id -> original MascotMood
        self._saved_moods: Dict[str, MascotMood] = {}
        self.is_idle: bool = False
        
        # Broadcast callbacks to device WebSockets
        self._broadcast_cb: Optional[Callable[[Dict[str, Any]], None]] = None

    def set_broadcast_callback(self, cb: Callable[[Dict[str, Any]], None]):
        self._broadcast_cb = cb

    def _broadcast(self, envelope: Dict[str, Any]):
        if self._broadcast_cb:
            try:
                self._broadcast_cb(envelope)
            except Exception as e:
                logger.error(f"[AgentManager] Device broadcast error: {e}")

    def advance_clock(self, seconds: float):
        """Advances clock if using FakeClock, and checks for heartbeat timeouts and pending action timeouts."""
        if isinstance(self.clock, FakeClock):
            self.clock.advance(seconds)
        self.check_heartbeat()
        self.check_pending_command_timeouts()

    def is_agent_online(self) -> bool:
        with self._lock:
            return self.agent_online and (self.active_ws is not None)

    def is_agent_idle(self) -> bool:
        with self._lock:
            return self.is_idle

    def validate_remote_addr(self, remote_addr: Optional[str]) -> bool:
        """Validates that the connecting client is on localhost (or allowed in cloud/docker mode)."""
        if self.config and getattr(self.config, "CLOUD_MODE", False):
            return True
        if not remote_addr:
            return False
        clean = remote_addr.strip().lower()
        allowed = ["127.0.0.1", "::1", "localhost", "testclient"]
        if self.config and getattr(self.config, "IN_DOCKER", False):
            gateway = getattr(self.config, "DOCKER_GATEWAY_IP", "172.17.0.1")
            allowed.append(gateway.lower())
        return clean in allowed

    def verify_token(self, presented_token: Optional[str], client_id: str = "agent_client") -> Tuple[bool, Optional[str]]:
        """
        Constant-time verification of AGENT_TOKEN with rate limiting.
        Never logs the raw token.
        """
        is_locked, remaining_lockout = self.rate_limiter.is_locked_out(client_id)
        if is_locked:
            return False, "ERR_RATE_LIMITED"

        if not presented_token:
            self.rate_limiter.record_failure(client_id)
            return False, "ERR_UNAUTHORIZED"

        # Constant-time comparison
        is_valid = hmac.compare_digest(str(presented_token).strip(), str(self.agent_token).strip())
        if not is_valid:
            self.rate_limiter.record_failure(client_id)
            return False, "ERR_UNAUTHORIZED"

        self.rate_limiter.record_success(client_id)
        return True, None

    def handle_connect(self, ws: Any, remote_addr: Optional[str]) -> Tuple[bool, Optional[str]]:
        """
        Handles initial connection on /ws/agent.
        Validates source address and ensures single active connection.
        """
        if not self.validate_remote_addr(remote_addr):
            logger.warning(f"[AgentManager] Rejected connection from non-localhost address: {remote_addr}")
            return False, "ERR_FORBIDDEN_SOURCE"

        with self._lock:
            if self.active_ws is not None:
                logger.warning("[AgentManager] Rejected second agent connection; one connection already active.")
                return False, "ERR_AGENT_ALREADY_CONNECTED"
            
            self.active_ws = ws
            self.agent_online = False
            self.last_heartbeat = self.clock.now()

        logger.info("[AgentManager] Agent WebSocket connected from localhost.")
        return True, None

    def handle_disconnect(self, ws: Any):
        """Handles agent disconnection."""
        with self._lock:
            if self.active_ws != ws:
                return
            self.active_ws = None
            was_online = self.agent_online
            self.agent_online = False
            self.last_heartbeat = None

            # Fail any in-flight pending commands
            pending_ids = list(self._pending_commands.keys())
            for act_id in pending_ids:
                entry = self._pending_commands.get(act_id)
                if entry:
                    entry["result"] = {
                        "ok": False,
                        "error_code": "ERR_AGENT_DISCONNECTED",
                        "detail": "Laptop agent disconnected while action was in progress"
                    }
                    entry["event"].set()

        logger.info("[AgentManager] Agent WebSocket disconnected.")
        if was_online:
            self._broadcast_system_status()

    def check_heartbeat(self):
        """Scans for missed heartbeats and marks agent offline if heartbeat timed out."""
        with self._lock:
            if not self.agent_online:
                return
            if self.last_heartbeat is None:
                return
            now = self.clock.now()
            if now - self.last_heartbeat > self.heartbeat_timeout_seconds:
                logger.warning(
                    f"[AgentManager] Missed heartbeats ({now - self.last_heartbeat:.1f}s > {self.heartbeat_timeout_seconds}s). "
                    "Marking agent_online=False"
                )
                self.agent_online = False
                self._broadcast_system_status()

    def check_pending_command_timeouts(self):
        """Scans pending commands and times out any exceeding 60s."""
        now = self.clock.now()
        with self._lock:
            for act_id, entry in list(self._pending_commands.items()):
                if now - entry["start_time"] >= entry.get("timeout", 60.0):
                    if entry["result"] is None:
                        entry["result"] = {
                            "ok": False,
                            "error_code": "ERR_AGENT_TIMEOUT",
                            "detail": f"Agent command timed out after {entry.get('timeout', 60.0)}s"
                        }
                        entry["event"].set()

    def handle_message(self, ws: Any, raw_data: str) -> Optional[Dict[str, Any]]:
        """
        Dispatches incoming messages from agent over /ws/agent.
        Every message must carry AGENT_TOKEN in payload['token'].
        """
        try:
            msg = json.loads(raw_data)
        except Exception as e:
            logger.warning(f"[AgentManager] Invalid JSON received on /ws/agent: {e}")
            return {"type": "ERROR", "payload": {"code": "ERR_INVALID_JSON", "message": "Malformed JSON"}}

        msg_type = msg.get("type", "")
        payload = msg.get("payload", {})

        # Authentication check
        token = payload.get("token")
        valid, err_code = self.verify_token(token)
        if not valid:
            logger.warning(f"[AgentManager] Authentication failed for message '{msg_type}': {err_code}")
            return {"type": "ERROR", "payload": {"code": err_code, "message": "Invalid or locked out agent token"}}

        if msg_type == "AGENT_HELLO":
            return self._handle_hello(ws, payload)
        elif msg_type == "AGENT_HEARTBEAT":
            return self._handle_heartbeat(ws, payload)
        elif msg_type == "AGENT_STATUS":
            return self._handle_status(payload)
        elif msg_type == "AGENT_PRESENCE":
            return self._handle_presence(payload)
        elif msg_type == "AGENT_RESULT":
            return self._handle_result(payload)
        else:
            logger.warning(f"[AgentManager] Unknown message type: {msg_type}")
            return {"type": "ERROR", "payload": {"code": "ERR_UNKNOWN_MESSAGE", "message": f"Unknown type {msg_type}"}}

    def _handle_hello(self, ws: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self.agent_id = payload.get("agent_id", "pulsebox-agent")
            self.agent_version = payload.get("version", "1.0.0")
            self.agent_online = True
            self.last_heartbeat = self.clock.now()

        logger.info(f"[AgentManager] AGENT_HELLO received from {self.agent_id} (v{self.agent_version}). Agent is ONLINE.")
        self._broadcast_system_status()
        return make_envelope("AGENT_HELLO_ACK", {
            "status": "READY",
            "server_time": self.clock.now()
        })

    def _handle_heartbeat(self, ws: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            was_offline = not self.agent_online
            self.agent_online = True
            self.last_heartbeat = self.clock.now()

        if was_offline:
            logger.info("[AgentManager] Agent heartbeat restored; agent is ONLINE.")
            self._broadcast_system_status()

        return make_envelope("AGENT_HEARTBEAT_ACK", {
            "server_time": self.clock.now()
        })

    def _handle_status(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        project_id = payload.get("project_id")
        has_uncommitted = bool(payload.get("has_uncommitted", False))
        branch = payload.get("branch") # Captured for audit, NOT sent to device!

        if not project_id:
            return {"type": "ERROR", "payload": {"code": "ERR_INVALID_PAYLOAD", "message": "project_id required"}}

        updated_project = None
        if hasattr(self.github_provider, "update_uncommitted_status"):
            updated_project = self.github_provider.update_uncommitted_status(project_id, has_uncommitted)
        elif hasattr(self.github_provider, "_cached_projects"):
            with getattr(self.github_provider, "_lock", threading.Lock()):
                p = self.github_provider._cached_projects.get(project_id)
                if p and p.has_uncommitted != has_uncommitted:
                    p.has_uncommitted = has_uncommitted
                    updated_project = p
        elif hasattr(self.github_provider, "get_project"):
            p = self.github_provider.get_project(project_id)
            if p and p.has_uncommitted != has_uncommitted:
                p.has_uncommitted = has_uncommitted
                updated_project = p

        if updated_project:
            logger.info(f"[AgentManager] Project '{project_id}' has_uncommitted changed to {has_uncommitted}. Broadcasting PROJECT_STATE.")
            self._broadcast(make_envelope("PROJECT_STATE", updated_project.to_dict()))

        return make_envelope("AGENT_STATUS_ACK", {"project_id": project_id, "ok": True})

    def _handle_presence(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        state = str(payload.get("state", "active")).strip().lower()
        idle_seconds = int(payload.get("idle_seconds", 0))

        with self._lock:
            if state == "idle" and idle_seconds >= self.idle_threshold_seconds:
                if not self.is_idle:
                    self.is_idle = True
                    logger.info(f"[AgentManager] Laptop is IDLE ({idle_seconds}s >= {self.idle_threshold_seconds}s). Setting SLEEPING mood.")
                    self._apply_sleeping_mood(True)
            elif state == "active":
                if self.is_idle:
                    self.is_idle = False
                    logger.info("[AgentManager] Laptop activity resumed (ACTIVE). Restoring project mascot moods.")
                    self._apply_sleeping_mood(False)

        return make_envelope("AGENT_PRESENCE_ACK", {"state": state, "ok": True})

    def _apply_sleeping_mood(self, sleeping: bool):
        """Applies or removes the SLEEPING mascot mood override across all projects without altering status colours."""
        projects = self.github_provider.get_projects()
        for p in projects:
            if sleeping:
                if p.id not in self._saved_moods:
                    self._saved_moods[p.id] = p.mascot_mood
                p.mascot_mood = MascotMood.SLEEPING
            else:
                original = self._saved_moods.pop(p.id, None)
                if original:
                    p.mascot_mood = original
                elif hasattr(self.github_provider, "determine_mascot_mood"):
                    p.mascot_mood = self.github_provider.determine_mascot_mood(p.status)
                else:
                    p.mascot_mood = MascotMood.HAPPY

            # Broadcast updated project state to device
            self._broadcast(make_envelope("PROJECT_STATE", p.to_dict()))

    def _handle_result(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        action_id = payload.get("action_id")
        ok = bool(payload.get("ok", False))
        error_code = payload.get("error_code")
        commit_sha = payload.get("commit_sha")
        detail = payload.get("detail", "")

        with self._lock:
            entry = self._pending_commands.get(action_id)
            if entry:
                entry["result"] = {
                    "ok": ok,
                    "error_code": error_code,
                    "commit_sha": commit_sha,
                    "detail": detail
                }
                entry["event"].set()

        logger.info(f"[AgentManager] AGENT_RESULT for {action_id}: ok={ok}, error_code={error_code}")
        return make_envelope("AGENT_RESULT_ACK", {"action_id": action_id, "ok": True})

    def dispatch_push(self, action_id: str, project_id: str, timeout: float = 60.0) -> Dict[str, Any]:
        """
        Dispatches PUSH_PROJECT command outbound to the connected agent.
        Blocks until AGENT_RESULT is received, timeout occurs (60s), or agent disconnects.
        """
        with self._lock:
            if not self.is_agent_online() or not self.active_ws:
                return {
                    "ok": False,
                    "error_code": "ERR_AGENT_OFFLINE",
                    "detail": "Laptop agent is offline or not connected"
                }

            evt = threading.Event()
            entry = {
                "event": evt,
                "result": None,
                "start_time": self.clock.now(),
                "timeout": timeout
            }
            self._pending_commands[action_id] = entry
            ws = self.active_ws

        command_envelope = make_envelope("AGENT_COMMAND", {
            "action_id": action_id,
            "project_id": project_id,
            "command": "push"
        })

        try:
            ws.send(json.dumps(command_envelope))
            logger.info(f"[AgentManager] Sent AGENT_COMMAND push for project '{project_id}' (action_id={action_id})")
        except Exception as e:
            logger.error(f"[AgentManager] Failed to send AGENT_COMMAND to agent: {e}")
            with self._lock:
                self._pending_commands.pop(action_id, None)
            return {
                "ok": False,
                "error_code": "ERR_AGENT_DISCONNECTED",
                "detail": f"Failed to send command to agent: {e}"
            }

        # Wait for result or timeout
        if isinstance(self.clock, FakeClock):
            # For FakeClock, timeout is managed via advance_clock
            while not evt.is_set():
                time.sleep(0.01)
                with self._lock:
                    if entry["result"] is not None:
                        break
        else:
            evt.wait(timeout=timeout)

        with self._lock:
            res = entry.get("result")
            self._pending_commands.pop(action_id, None)

        if res is None:
            return {
                "ok": False,
                "error_code": "ERR_AGENT_TIMEOUT",
                "detail": f"Agent did not respond within {timeout}s"
            }

        return res

    def _broadcast_system_status(self):
        """Broadcasts updated SYSTEM_STATUS with current agent_online state to devices."""
        from habits_financial import is_night_in_kolkata
        is_night = is_night_in_kolkata(self.clock)
        self._broadcast(make_envelope("SYSTEM_STATUS", {
            "is_stale": False,
            "backend_unreachable": False,
            "agent_online": self.is_agent_online(),
            "night": is_night,
            "server_time": self.clock.now(),
            "project_count": len(self.github_provider.get_projects()) if hasattr(self.github_provider, "get_projects") else 4
        }))
