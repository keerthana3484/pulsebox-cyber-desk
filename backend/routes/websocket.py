import json
import time
import uuid
import logging
import threading
from typing import Dict, Optional, Any, List
from flask_sock import Sock
from models import make_envelope, ProjectType, is_valid_uuid
from auth import PairingManager, TokenStore, RateLimiter
from providers.base import BaseGitHubProvider, BaseDeployProvider

logger = logging.getLogger(__name__)

class ConnectionContext:
    def __init__(self, conn_id: str, ws: Any = None, send_callback=None, close_callback=None, transport: str = "WIFI"):
        self.conn_id = conn_id
        self.ws = ws
        self._send_cb = send_callback
        self._close_cb = close_callback
        self.transport = transport
        self.lock = threading.Lock()
        self.authenticated_token: Optional[str] = None
        self.failed_auth_attempts = 0
        self.is_closed = False
        self.last_seen = time.time()

    def send(self, message: Dict[str, Any]) -> bool:
        with self.lock:
            if self.is_closed:
                return False
            try:
                data = json.dumps(message)
                if self._send_cb:
                    self._send_cb(data)
                elif self.ws:
                    self.ws.send(data)
                return True
            except Exception as e:
                logger.warning(f"[WS] Send failed for {self.conn_id}: {e}")
                self.is_closed = True
                return False

    def close(self):
        with self.lock:
            self.is_closed = True
            if self._close_cb:
                try:
                    self._close_cb()
                except Exception:
                    pass
            elif self.ws:
                try:
                    self.ws.close()
                except Exception:
                    pass

class WebSocketManager:
    def __init__(self, pairing_manager: PairingManager, token_store: TokenStore, github_provider: BaseGitHubProvider, deploy_provider: BaseDeployProvider, action_engine=None, agent_manager=None, clock=None):
        self.pairing_manager = pairing_manager
        self.token_store = token_store
        self.github_provider = github_provider
        self.deploy_provider = deploy_provider
        self.action_engine = action_engine
        self.agent_manager = agent_manager
        self.clock = clock
        self.connections: Dict[str, ConnectionContext] = {}
        self._lock = threading.Lock()
        self.ws_rate_limiter = RateLimiter(max_attempts=5, lockout_seconds=60)

    def register(self, conn_id: str, ws: Any = None, send_callback=None, close_callback=None, transport: str = "WIFI") -> ConnectionContext:
        ctx = ConnectionContext(conn_id, ws=ws, send_callback=send_callback, close_callback=close_callback, transport=transport)
        with self._lock:
            self.connections[conn_id] = ctx
        return ctx

    def send_initial_handshake(self, ctx: ConnectionContext) -> str:
        """Sends the initial PAIRING_REQUIRED envelope with 6-digit PIN."""
        pairing_code = self.pairing_manager.create_pairing_code(ctx.conn_id)
        ctx.send(make_envelope("PAIRING_REQUIRED", {
            "code": pairing_code,
            "expires_in": self.pairing_manager.code_ttl,
            "message": "Enter this 6-digit code on the local dashboard to pair device"
        }))
        return pairing_code

    def unregister(self, conn_id: str):
        with self._lock:
            ctx = self.connections.pop(conn_id, None)
            if ctx:
                ctx.is_closed = True
        if self.action_engine:
            self.action_engine.handle_disconnect(conn_id)

    def broadcast_envelope(self, envelope: Dict[str, Any]):
        """Broadcasts an envelope to all authenticated active WebSocket connections."""
        with self._lock:
            active_connections = list(self.connections.values())
        for ctx in active_connections:
            if ctx.authenticated_token and not ctx.is_closed:
                ctx.send(envelope)

    def notify_pairing_approved(self, conn_id: str, raw_token: str):
        with self._lock:
            ctx = self.connections.get(conn_id)
        if ctx:
            ctx.authenticated_token = raw_token
            # 1. Send pairing result approved with raw token (shown only once)
            ctx.send(make_envelope("PAIRING_RESULT", {
                "token": raw_token,
                "status": "APPROVED",
                "message": "Device pairing approved by dashboard"
            }))
            # 2. Immediately stream initial projects (one per message)
            self.stream_initial_projects(ctx)

    def stream_initial_projects(self, ctx: ConnectionContext):
        projects = self.github_provider.get_projects()
        logger.info(f"[WS] Streaming {len(projects)} initial projects to {ctx.conn_id} (one per message)")
        for p in projects:
            ctx.send(make_envelope("PROJECT_STATE", p.to_dict()))

        # Replay any active non-idle action states
        if self.action_engine:
            active_states = self.action_engine.get_all_active_states()
            for st in active_states:
                ctx.send(make_envelope("ACTION_STATE", st))

        # Send system status flag
        agent_online = False
        if self.agent_manager:
            agent_online = self.agent_manager.is_agent_online()
        elif self.action_engine:
            agent_online = getattr(self.action_engine, "agent_online", True)

        from habits_financial import is_night_in_kolkata
        is_night = is_night_in_kolkata(self.clock)
        now_ts = int(self.clock.now() if self.clock else time.time())

        ctx.send(make_envelope("SYSTEM_STATUS", {
            "is_stale": False,
            "backend_unreachable": False,
            "agent_online": agent_online,
            "night": is_night,
            "server_time": now_ts,
            "project_count": len(projects)
        }))

    def disconnect_token(self, token_identifier: str):
        """Immediately closes and unregisters any active connection using this token or token hash."""
        from auth import hash_token
        to_disconnect = []
        with self._lock:
            for conn_id, ctx in list(self.connections.items()):
                if ctx.authenticated_token:
                    h = hash_token(ctx.authenticated_token)
                    if (ctx.authenticated_token == token_identifier or 
                        h == token_identifier or 
                        h.startswith(token_identifier) or 
                        token_identifier.startswith(h[:8])):
                        to_disconnect.append(ctx)

        for ctx in to_disconnect:
            try:
                ctx.send(make_envelope("ERROR", {
                    "code": "ERR_UNAUTHORIZED",
                    "message": "Device token has been revoked"
                }))
                ctx.close()
            except Exception:
                pass
            self.unregister(ctx.conn_id)
            logger.info(f"[WS] Disconnected device connection {ctx.conn_id} due to token revocation")

    def get_connected_devices(self) -> List[Dict[str, Any]]:
        """Returns list of active connected devices with token prefix, transport, and last_seen."""
        from auth import hash_token
        active = []
        with self._lock:
            for conn_id, ctx in self.connections.items():
                if ctx.authenticated_token and not ctx.is_closed:
                    h = hash_token(ctx.authenticated_token)
                    active.append({
                        "connection_id": conn_id,
                        "token_prefix": h[:8],
                        "transport": getattr(ctx, "transport", "WIFI"),
                        "last_seen": getattr(ctx, "last_seen", time.time())
                    })
        return active

    def get_device_status(self) -> Dict[str, Any]:
        """Returns overall device connectivity status for dashboard overview."""
        devices = self.get_connected_devices()
        connected = len(devices) > 0
        latest_seen = max((d["last_seen"] for d in devices), default=None) if connected else None
        transports = sorted(list({d["transport"] for d in devices if "transport" in d}))
        return {
            "connected": connected,
            "count": len(devices),
            "last_seen": latest_seen,
            "transports": transports,
            "devices": devices
        }

    def handle_device_message(self, ctx: ConnectionContext, raw_data: str) -> None:
        """
        Handles an incoming JSON line message from a connected device
        (via WebSocket or USB Serial), dispatching to auth, streaming, or action engine.
        """
        if raw_data is None:
            return
        ctx.last_seen = time.time()

        try:
            msg = json.loads(raw_data)
        except Exception:
            ctx.send(make_envelope("ERROR", {
                "code": "ERR_INVALID_JSON",
                "message": "Failed to parse JSON payload"
            }))
            return

        msg_type = msg.get("type", "")
        payload = msg.get("payload", {})
        token = payload.get("token") or ctx.authenticated_token

        transport_tag = getattr(ctx, "transport", "UNKNOWN")
        logger.info(f"[{transport_tag}] RX {msg_type} from {ctx.conn_id}")

        # Helper to validate and rate-limit bad tokens
        def check_auth(raw_tok: Optional[str]) -> bool:
            locked, rem = self.ws_rate_limiter.is_locked_out(ctx.conn_id)
            if locked:
                ctx.send(make_envelope("ERROR", {
                    "code": "ERR_RATE_LIMITED",
                    "message": f"Too many failed authentication attempts. Locked out for {rem}s."
                }))
                return False

            if not self.token_store.is_valid_token(raw_tok):
                locked, rem = self.ws_rate_limiter.record_failure(ctx.conn_id)
                code = "ERR_RATE_LIMITED" if locked else "ERR_UNAUTHORIZED"
                ctx.send(make_envelope("ERROR", {
                    "code": code,
                    "message": "Missing, wrong or revoked device token"
                }))
                return False

            self.ws_rate_limiter.record_success(ctx.conn_id)
            return True

        if msg_type == "CONNECT":
            given_token = payload.get("token")
            if check_auth(given_token):
                ctx.authenticated_token = given_token
                ctx.send(make_envelope("PAIRING_RESULT", {
                    "status": "APPROVED",
                    "token": given_token,
                    "message": "Existing token authenticated"
                }))
                self.stream_initial_projects(ctx)

        elif msg_type == "HEARTBEAT":
            if check_auth(token):
                ctx.send(make_envelope("HEARTBEAT_ACK", {
                    "timestamp": int(time.time()),
                    "status": "OK"
                }))

        # Phase 3: Two-Tier Action Engine Protocol
        elif msg_type == "ACTION_REQUEST":
            if not check_auth(token):
                return
            action_id = payload.get("action_id") or str(uuid.uuid4())
            project_id = payload.get("project_id", "")
            action_val = payload.get("action", "")
            if self.action_engine:
                self.action_engine.handle_action_request(
                    token=token,
                    action_id=action_id,
                    project_id=project_id,
                    action_raw=action_val,
                    conn_id=ctx.conn_id
                )

        elif msg_type == "ACTION_CONFIRM":
            if not check_auth(token):
                return
            action_id = payload.get("action_id", "")
            project_id = payload.get("project_id", "")
            action_val = payload.get("action", "")
            if self.action_engine:
                self.action_engine.handle_action_confirm(
                    token=token,
                    action_id=action_id,
                    project_id=project_id,
                    action_raw=action_val
                )

        elif msg_type == "ACTION_ACK":
            if not check_auth(token):
                return
            action_id = payload.get("action_id", "")
            project_id = payload.get("project_id", "")
            if self.action_engine:
                self.action_engine.handle_action_ack(
                    token=token,
                    action_id=action_id,
                    project_id=project_id
                )

        elif msg_type == "ACTION_TRIGGER":
            if not check_auth(token):
                return

            action = payload.get("action", "")
            project_id = payload.get("project_id", "")

            if action == "DEPLOY":
                project = self.github_provider.get_project(project_id)
                if not project:
                    ctx.send(make_envelope("ACTION_FEEDBACK", {
                        "action": "DEPLOY",
                        "project_id": project_id,
                        "status": "REJECTED",
                        "code": "ERR_PROJECT_NOT_FOUND",
                        "message": f"Project '{project_id}' not found"
                    }))
                    return

                # Requirement 8: Permission check
                # Deploy request for VIEW_ONLY or GITHUB_ONLY is rejected with ERR_FORBIDDEN_PROJECT_TYPE
                if project.type in (ProjectType.VIEW_ONLY, ProjectType.GITHUB_ONLY):
                    logger.warning(f"[Security] Denied deploy request for project '{project_id}' of type '{project.type.value}'")
                    ctx.send(make_envelope("ACTION_FEEDBACK", {
                        "action": "DEPLOY",
                        "project_id": project_id,
                        "status": "REJECTED",
                        "code": "ERR_FORBIDDEN_PROJECT_TYPE",
                        "message": f"Deploy not permitted for project type {project.type.value}"
                    }))
                elif project.type == ProjectType.GITHUB_AWS:
                    logger.info(f"[Deploy] Authorized deploy request for project '{project_id}'")
                    deploy_res = self.deploy_provider.deploy(project_id)
                    ctx.send(make_envelope("ACTION_FEEDBACK", {
                        "action": "DEPLOY",
                        "project_id": project_id,
                        "status": "DISPATCHED",
                        "code": "OK",
                        "message": deploy_res.get("message", "Deploy dispatched")
                    }))
                else:
                    ctx.send(make_envelope("ACTION_FEEDBACK", {
                        "action": "DEPLOY",
                        "project_id": project_id,
                        "status": "REJECTED",
                        "code": "ERR_UNKNOWN_PROJECT_TYPE",
                        "message": "Unknown project type"
                    }))

            elif action == "REFRESH":
                self.stream_initial_projects(ctx)

            else:
                ctx.send(make_envelope("ACTION_FEEDBACK", {
                    "action": action,
                    "status": "UNKNOWN_ACTION",
                    "code": "ERR_UNKNOWN_ACTION",
                    "message": f"Action '{action}' not recognized"
                }))

        else:
            if not check_auth(token):
                return
            logger.debug(f"[WS] Unhandled message type: {msg_type}")


def register_websocket_routes(sock: Sock, ws_manager: WebSocketManager):
    @sock.route("/ws/device")
    def device_websocket(ws):
        conn_id = uuid.uuid4().hex
        ctx = ws_manager.register(conn_id, ws, transport="WIFI")
        logger.info(f"[WIFI] New device connection established over Wi-Fi (WS): {conn_id}")

        # Unpaired connection receives 6-digit PIN on initial handshake
        ws_manager.send_initial_handshake(ctx)

        try:
            while not ctx.is_closed:
                raw_data = ws.receive()
                if raw_data is None:
                    break
                ws_manager.handle_device_message(ctx, raw_data)
        except Exception as e:
            logger.info(f"[WS] Connection {conn_id} closed: {e}")
        finally:
            ws_manager.unregister(conn_id)
            logger.info(f"[WS] Connection {conn_id} unregistered")
