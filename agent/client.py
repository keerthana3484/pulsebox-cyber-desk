import json
import logging
import random
import threading
import time
from typing import Dict, Any, Optional
import websocket
from git_ops import GitOps, GitOpsError
from presence import PresenceDetector

logger = logging.getLogger(__name__)

class AgentClient:
    """
    Outbound WebSocket client for Laptop Agent.
    
    Security & Architecture:
    - Zero listening ports on host; initiates pure outbound connection to /ws/agent.
    - Employs exponential backoff with jitter on reconnect.
    - Sends AGENT_HELLO on connect and AGENT_HEARTBEAT every 10 seconds.
    - Runs 5-second git status polling across whitelisted repos, sending AGENT_STATUS only on changes.
    - Detects active/idle user presence and emits AGENT_PRESENCE only on state transitions.
    - Receives AGENT_COMMAND down and executes local git push via GitOps, returning AGENT_RESULT.
    - Strictly never logs or leaks AGENT_TOKEN.
    """
    def __init__(
        self,
        backend_url: str,
        agent_token: str,
        whitelist: Dict[str, Dict[str, str]],
        snapshot_uncommitted: bool = False,
        idle_threshold_seconds: int = 300,
        poll_interval_seconds: float = 5.0,
        heartbeat_interval_seconds: float = 10.0,
        agent_id: str = "laptop-agent",
        git_bin: Optional[str] = None,
        dry_run: bool = False
    ):
        self.backend_url = backend_url
        self.agent_token = agent_token
        self.whitelist = whitelist
        self.snapshot_uncommitted = snapshot_uncommitted
        self.idle_threshold_seconds = idle_threshold_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.agent_id = agent_id
        self.dry_run = dry_run

        self.git_ops = GitOps(whitelist=whitelist, git_bin=git_bin)
        self.presence = PresenceDetector(idle_threshold_seconds=idle_threshold_seconds)

        self._ws: Optional[websocket.WebSocketApp] = None
        self._is_running = False
        self._connected = False
        self._lock = threading.Lock()

        # Cache last known uncommitted status per project
        self._last_uncommitted_status: Dict[str, bool] = {}
        self._threads: list = []

    def is_connected(self) -> bool:
        with self._lock:
            return self._connected

    def send_envelope(self, msg_type: str, payload: Dict[str, Any]) -> bool:
        """Wraps payload in standard envelope and injects AGENT_TOKEN."""
        payload_with_token = dict(payload)
        payload_with_token["token"] = self.agent_token
        envelope = {
            "protocol_version": "1.0",
            "type": msg_type,
            "payload": payload_with_token
        }
        with self._lock:
            if not self._ws or not self._connected:
                return False
            try:
                self._ws.send(json.dumps(envelope))
                return True
            except Exception as e:
                logger.warning(f"[AgentClient] Send failed: {e}")
                return False

    def start(self, blocking: bool = False):
        """Starts client connection and background polling threads."""
        self._is_running = True
        
        t_conn = threading.Thread(target=self._connection_loop, daemon=True)
        t_conn.start()
        self._threads.append(t_conn)

        t_heartbeat = threading.Thread(target=self._heartbeat_loop, daemon=True)
        t_heartbeat.start()
        self._threads.append(t_heartbeat)

        t_status = threading.Thread(target=self._status_poll_loop, daemon=True)
        t_status.start()
        self._threads.append(t_status)

        t_presence = threading.Thread(target=self._presence_loop, daemon=True)
        t_presence.start()
        self._threads.append(t_presence)

        logger.info("[AgentClient] Started background daemon threads.")

        if blocking:
            try:
                while self._is_running:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                self.stop()

    def stop(self):
        """Stops client connection and background loops."""
        logger.info("[AgentClient] Stopping agent client...")
        self._is_running = False
        with self._lock:
            if self._ws:
                try:
                    self._ws.close()
                except Exception:
                    pass
                self._ws = None
            self._connected = False

    def _connection_loop(self):
        """Manages outbound WebSocket connection with exponential backoff and jitter."""
        backoff = 1.0
        max_backoff = 30.0

        while self._is_running:
            try:
                logger.info(f"[AgentClient] Connecting outbound to {self.backend_url}...")
                
                ws_app = websocket.WebSocketApp(
                    self.backend_url,
                    on_open=self._on_open,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close
                )
                with self._lock:
                    self._ws = ws_app

                # Run WebSocket listener (blocks until disconnect)
                ws_app.run_forever(ping_interval=20, ping_timeout=10)

            except Exception as e:
                logger.warning(f"[AgentClient] Connection error: {e}")

            with self._lock:
                self._connected = False
                self._ws = None

            if not self._is_running:
                break

            # Calculate backoff with jitter
            jitter = random.uniform(0.5, 1.5)
            sleep_duration = min(backoff * jitter, max_backoff)
            logger.info(f"[AgentClient] Disconnected. Reconnecting in {sleep_duration:.1f}s...")
            time.sleep(sleep_duration)
            backoff = min(backoff * 1.5, max_backoff)

    def _on_open(self, ws):
        with self._lock:
            self._connected = True
        logger.info("[AgentClient] Outbound WebSocket connected successfully.")

        # 1. Send AGENT_HELLO
        self.send_envelope("AGENT_HELLO", {
            "agent_id": self.agent_id,
            "version": "1.0.0"
        })

        # 2. Immediately send initial presence state
        state, idle_sec, _ = self.presence.check_presence()
        self.send_envelope("AGENT_PRESENCE", {
            "state": state,
            "idle_seconds": idle_sec
        })

        # 3. Immediately query and report initial status for all whitelisted projects
        self._check_and_report_all_projects(force=True)

    def _on_close(self, ws, close_status_code, close_msg):
        with self._lock:
            self._connected = False
        logger.info(f"[AgentClient] Outbound WebSocket closed: code={close_status_code}, msg={close_msg}")

    def _on_error(self, ws, error):
        logger.warning(f"[AgentClient] WebSocket transport error: {error}")

    def _on_message(self, ws, message_str):
        try:
            msg = json.loads(message_str)
        except Exception as e:
            logger.warning(f"[AgentClient] Failed to parse message: {e}")
            return

        msg_type = msg.get("type")
        payload = msg.get("payload", {})

        if msg_type == "AGENT_COMMAND":
            self._handle_command(payload)
        elif msg_type in ("AGENT_HELLO_ACK", "AGENT_HEARTBEAT_ACK", "AGENT_STATUS_ACK", "AGENT_PRESENCE_ACK", "AGENT_RESULT_ACK"):
            logger.debug(f"[AgentClient] Received ACK for {msg_type}")
        elif msg_type == "ERROR":
            code = payload.get("code")
            message = payload.get("message")
            logger.error(f"[AgentClient] Backend returned ERROR {code}: {message}")

    def _handle_command(self, payload: Dict[str, Any]):
        """Executes incoming AGENT_COMMAND (e.g. push)."""
        action_id = payload.get("action_id")
        project_id = payload.get("project_id")
        command = payload.get("command")

        logger.info(f"[AgentClient] Received AGENT_COMMAND: action_id={action_id}, project_id={project_id}, command={command}")

        if command != "push":
            self.send_envelope("AGENT_RESULT", {
                "action_id": action_id,
                "ok": False,
                "error_code": "ERR_UNKNOWN_COMMAND",
                "commit_sha": None,
                "detail": f"Unknown agent command '{command}'"
            })
            return

        # Execute push
        dry_run = payload.get("dry_run", self.dry_run)
        try:
            res = self.git_ops.push_project(
                project_id=project_id,
                snapshot_uncommitted=self.snapshot_uncommitted,
                dry_run=dry_run
            )
            self.send_envelope("AGENT_RESULT", {
                "action_id": action_id,
                "ok": True,
                "error_code": None,
                "commit_sha": res.get("commit_sha"),
                "detail": res.get("detail", "Git push completed successfully")
            })
            logger.info(f"[AgentClient] Push succeeded for '{project_id}': sha={res.get('commit_sha')}")
        except GitOpsError as ge:
            logger.warning(f"[AgentClient] Push refused/failed ({ge.code}): {ge.message}")
            self.send_envelope("AGENT_RESULT", {
                "action_id": action_id,
                "ok": False,
                "error_code": ge.code,
                "commit_sha": None,
                "detail": ge.message
            })
        except Exception as e:
            logger.error(f"[AgentClient] Push execution error: {e}")
            self.send_envelope("AGENT_RESULT", {
                "action_id": action_id,
                "ok": False,
                "error_code": "ERR_PUSH_FAILED",
                "commit_sha": None,
                "detail": str(e)
            })

    def _heartbeat_loop(self):
        """Sends AGENT_HEARTBEAT every heartbeat_interval_seconds."""
        while self._is_running:
            time.sleep(self.heartbeat_interval_seconds)
            if self.is_connected():
                self.send_envelope("AGENT_HEARTBEAT", {
                    "timestamp": time.time()
                })

    def _status_poll_loop(self):
        """Checks git status --porcelain every poll_interval_seconds and emits on changes."""
        while self._is_running:
            time.sleep(self.poll_interval_seconds)
            if self.is_connected():
                self._check_and_report_all_projects(force=False)

    def _check_and_report_all_projects(self, force: bool = False):
        """Checks status for all whitelisted projects and emits AGENT_STATUS on change."""
        for project_id in list(self.whitelist.keys()):
            try:
                has_uncommitted, branch = self.git_ops.get_status_porcelain(project_id)
                last_status = self._last_uncommitted_status.get(project_id)

                if force or (last_status is None) or (last_status != has_uncommitted):
                    self._last_uncommitted_status[project_id] = has_uncommitted
                    self.send_envelope("AGENT_STATUS", {
                        "project_id": project_id,
                        "has_uncommitted": has_uncommitted,
                        "branch": branch
                    })
                    logger.debug(f"[AgentClient] Emitted AGENT_STATUS for '{project_id}': uncommitted={has_uncommitted}")
            except Exception as e:
                logger.debug(f"[AgentClient] Status check failed for '{project_id}': {e}")

    def _presence_loop(self):
        """Monitors presence and reports transitions only when active/idle state changes."""
        while self._is_running:
            time.sleep(2.0)
            if self.is_connected():
                state, idle_sec, has_changed = self.presence.check_presence()
                if has_changed:
                    self.send_envelope("AGENT_PRESENCE", {
                        "state": state,
                        "idle_seconds": idle_sec
                    })
                    logger.info(f"[AgentClient] Presence transition -> {state} ({idle_sec}s idle)")
