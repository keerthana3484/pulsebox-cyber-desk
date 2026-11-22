import json
import logging
from flask import request
from flask_sock import Sock

logger = logging.getLogger(__name__)

def register_agent_routes(sock: Sock, agent_manager):
    """Registers /ws/agent route with the provided AgentManager instance."""
    
    @sock.route("/ws/agent")
    def ws_agent_endpoint(ws):
        remote_addr = request.remote_addr
        ok, err = agent_manager.handle_connect(ws, remote_addr)
        if not ok:
            try:
                ws.send(json.dumps({
                    "protocol_version": "1.0",
                    "type": "ERROR",
                    "payload": {
                        "code": err,
                        "message": "Connection rejected by policy"
                    }
                }))
                ws.close()
            except Exception:
                pass
            return

        try:
            while True:
                data = ws.receive()
                if data is None:
                    break
                resp = agent_manager.handle_message(ws, data)
                if resp is not None:
                    ws.send(json.dumps(resp))
        except Exception as e:
            logger.warning(f"[AgentWS] Connection exception or close: {e}", exc_info=True)
        finally:
            agent_manager.handle_disconnect(ws)
