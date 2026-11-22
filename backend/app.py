import os
import time
import atexit
import logging
import threading
from pathlib import Path
from werkzeug.serving import run_simple
from flask import Flask, jsonify, send_from_directory, request
from flask_sock import Sock
from config import Config
from auth import TokenStore, PairingManager
from models import make_envelope
from audit import ActionAuditLog
from action_engine import ActionEngine
from agent_manager import AgentManager
from admin_auth import AdminAuthManager
from providers import get_providers
from projects_config import load_projects_config, validate_real_mode_projects
from mdns import MDNSAdvertiser
import routes.admin as admin_routes
from routes.websocket import WebSocketManager, register_websocket_routes
from routes.agent_ws import register_agent_routes

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s"
)
logger = logging.getLogger("pulsebox")

def init_core_services(config_class=Config, clock=None):
    """Initializes shared state, providers, token store, pairing manager, audit log, and action engine."""
    if not config_class.USE_MOCKS:
        if not config_class.GITHUB_READ_TOKEN:
            raise RuntimeError(
                "GITHUB_READ_TOKEN is required when USE_MOCKS=false. "
                "Set GITHUB_READ_TOKEN in your environment or .env file."
            )
        projects_file = config_class.get_projects_file_path()
        if projects_file.exists():
            projs = load_projects_config(projects_file)
            validate_real_mode_projects(projs)

    data_path = config_class.get_data_path()
    token_store = TokenStore(data_path)
    audit_log = ActionAuditLog(data_path / "audit.db")
    pairing_manager = PairingManager(
        token_store,
        code_ttl_seconds=config_class.PAIRING_CODE_TTL_SECONDS,
        max_attempts=config_class.RATE_LIMIT_MAX_ATTEMPTS,
        lockout_seconds=config_class.RATE_LIMIT_LOCKOUT_SECONDS
    )
    config_class.validate_admin_password()
    config_class.validate_agent_token()

    providers = get_providers(config_class.USE_MOCKS, config=config_class, clock=clock)
    agent_manager = AgentManager(
        agent_token=config_class.AGENT_TOKEN,
        github_provider=providers["github"],
        audit_log=audit_log,
        config=config_class,
        clock=clock,
        idle_threshold_seconds=getattr(config_class, "IDLE_THRESHOLD_SECONDS", 300)
    )
    action_engine = ActionEngine(
        token_store=token_store,
        github_provider=providers["github"],
        deploy_provider=providers["deploy"],
        audit_log=audit_log,
        config=config_class,
        clock=clock,
        agent_manager=agent_manager
    )
    from habits_financial import CostHistoryStore
    cost_store = CostHistoryStore(data_path / "cost_history.db")
    if config_class.USE_MOCKS:
        # Seed 7 daily samples for mock projects so the dashboard chart has rich data
        now_ts = clock.now() if clock else time.time()
        for d in range(7, 0, -1):
            day_ts = now_ts - (d * 86400)
            cost_store.record_cost_sample("core-api", round(75.0 + (d * 0.5), 2), timestamp=day_ts)
            cost_store.record_cost_sample("web-portal", round(85.0 + (d * 1.2), 2), timestamp=day_ts)
            cost_store.record_cost_sample("docs-wiki", round(13.8 + (d * 0.1), 2), timestamp=day_ts)
        # Today's samples
        cost_store.record_cost_sample("core-api", 78.40, timestamp=now_ts)
        cost_store.record_cost_sample("web-portal", 135.50, timestamp=now_ts)
        cost_store.record_cost_sample("docs-wiki", 14.20, timestamp=now_ts)

    ws_manager = WebSocketManager(
        pairing_manager=pairing_manager,
        token_store=token_store,
        github_provider=providers["github"],
        deploy_provider=providers["deploy"],
        action_engine=action_engine,
        agent_manager=agent_manager,
        clock=clock
    )
    action_engine.set_broadcast_callback(ws_manager.broadcast_envelope)
    agent_manager.set_broadcast_callback(ws_manager.broadcast_envelope)

    # Wire change detection to broadcast PROJECT_STATE only when device-facing fields change
    def handle_project_changed(p):
        ws_manager.broadcast_envelope(make_envelope("PROJECT_STATE", p.to_dict()))

    if hasattr(providers["github"], "on_project_changed"):
        providers["github"].on_project_changed = handle_project_changed

    # Validate admin password requirement at startup (>= 12 chars)
    config_class.validate_admin_password()

    # Wire Admin Auth Manager with PBKDF2 in-memory hashing and rate limiting
    admin_auth_manager = AdminAuthManager(
        admin_password=config_class.ADMIN_PASSWORD,
        session_ttl_seconds=getattr(config_class, "ADMIN_SESSION_TTL_SECONDS", 3600),
        max_attempts=config_class.RATE_LIMIT_MAX_ATTEMPTS,
        lockout_seconds=config_class.RATE_LIMIT_LOCKOUT_SECONDS,
        clock=clock
    )
    admin_routes.admin_auth_manager = admin_auth_manager
    admin_routes.action_engine = action_engine
    admin_routes.agent_manager = agent_manager
    admin_routes.ws_manager = ws_manager
    admin_routes.pairing_manager = pairing_manager
    admin_routes.token_store = token_store
    admin_routes.audit_log = audit_log
    admin_routes.cost_store = cost_store
    admin_routes.ws_notifier = ws_manager.notify_pairing_approved
    admin_routes.ws_broadcaster = ws_manager.broadcast_envelope
    admin_routes.github_provider = providers.get("github")
    admin_routes.aws_provider = providers.get("aws")
    admin_routes.config_class = config_class
    admin_routes.providers_status_getter = (
        providers["github"].get_status if hasattr(providers["github"], "get_status") else None
    )

    return token_store, pairing_manager, ws_manager, providers, audit_log, action_engine, agent_manager

def create_admin_app(config_class=Config, token_store=None, pairing_manager=None, ws_manager=None, audit_log=None, providers=None, action_engine=None, agent_manager=None):
    """Dedicated Flask application for Admin and Dashboard routes (served on ADMIN_PORT)."""
    dashboard_dir = Path(__file__).parent.parent / "dashboard"
    admin_app = Flask("pulsebox_admin", static_folder=str(dashboard_dir), static_url_path="")
    admin_app.config.from_object(config_class)

    if token_store is None:
        token_store, pairing_manager, ws_manager, providers, audit_log, action_engine, agent_manager = init_core_services(config_class)

    admin_routes.pairing_manager = pairing_manager
    admin_routes.token_store = token_store
    admin_routes.audit_log = audit_log
    admin_routes.config_class = config_class
    if ws_manager:
        admin_routes.ws_manager = ws_manager
        admin_routes.ws_notifier = ws_manager.notify_pairing_approved
        admin_routes.ws_broadcaster = ws_manager.broadcast_envelope
    if providers:
        admin_routes.github_provider = providers.get("github")
        admin_routes.aws_provider = providers.get("aws")
        if "github" in providers and hasattr(providers["github"], "get_status"):
            admin_routes.providers_status_getter = providers["github"].get_status
    if action_engine:
        admin_routes.action_engine = action_engine
    if agent_manager:
        admin_routes.agent_manager = agent_manager

    # Mount WebSocket for laptop agent channel on admin_app (port 5001, loopback only)
    admin_sock = Sock(admin_app)
    if agent_manager:
        register_agent_routes(admin_sock, agent_manager)

    # Wire admin_auth_manager if not already initialized
    if admin_routes.admin_auth_manager is None:
        config_class.validate_admin_password()
        admin_routes.admin_auth_manager = AdminAuthManager(
            admin_password=config_class.ADMIN_PASSWORD,
            session_ttl_seconds=getattr(config_class, "ADMIN_SESSION_TTL_SECONDS", 3600),
            max_attempts=config_class.RATE_LIMIT_MAX_ATTEMPTS,
            lockout_seconds=config_class.RATE_LIMIT_LOCKOUT_SECONDS
        )

    # Global security enforcement on admin_app before every request
    @admin_app.before_request
    def check_admin_security():
        # 1. Localhost only check
        remote = request.remote_addr or ""
        if not admin_routes.is_allowed_admin_ip(remote):
            return jsonify({
                "error": "Forbidden: Admin endpoints are restricted to localhost only",
                "code": "ERR_FORBIDDEN_SOURCE_IP"
            }), 403

        # 2. Host header check (DNS rebinding defense)
        host = request.headers.get("Host") or request.host or ""
        if not admin_routes.is_allowed_host(host):
            return jsonify({
                "error": "Forbidden: Invalid Host header (DNS rebinding protection)",
                "code": "ERR_INVALID_HOST"
            }), 403

        # 3. Origin check (reject cross-origin requests)
        origin = request.headers.get("Origin")
        if origin and not admin_routes.is_allowed_origin(origin):
            return jsonify({
                "error": "Forbidden: Cross-origin requests are rejected",
                "code": "ERR_CROSS_ORIGIN"
            }), 403

    # Add strict security headers to every response (simulator allows WS gateway connect-src, zero unsafe-inline)
    @admin_app.after_request
    def add_security_headers(response):
        if request.path.startswith("/simulator"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self'; "
                "img-src 'self' data:; "
                "connect-src 'self' ws://localhost:* ws://127.0.0.1:* http://localhost:* http://127.0.0.1:*; "
                "frame-ancestors 'none'; "
                "base-uri 'self';"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self'; "
                "img-src 'self' data:; "
                "connect-src 'self'; "
                "frame-ancestors 'none'; "
                "base-uri 'self';"
            )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    admin_app.register_blueprint(admin_routes.admin_bp)

    @admin_app.route("/")
    def admin_index():
        index_file = dashboard_dir / "index.html"
        accept = request.headers.get("Accept", "")
        if "text/html" in accept and index_file.exists():
            return send_from_directory(str(dashboard_dir), "index.html")
        return jsonify({
            "service": "PulseBox Admin Console",
            "admin_port": config_class.ADMIN_PORT,
            "routes": {
                "websocket_agent": "/ws/agent",
                "approve": "/api/admin/pairing/approve",
                "revoke": "/api/admin/pairing/revoke",
                "tokens": "/api/admin/pairing/tokens",
                "projects": "/api/admin/projects",
                "cache": "/api/admin/cache/status",
                "audit": "/api/admin/audit",
                "health": "/api/admin/health"
            }
        })

    @admin_app.route("/index.html")
    def admin_index_html():
        return send_from_directory(str(dashboard_dir), "index.html")

    simulator_dir = Path(__file__).parent.parent / "simulator"

    @admin_app.route("/simulator")
    @admin_app.route("/simulator/")
    def admin_simulator():
        return send_from_directory(str(simulator_dir), "index.html")

    @admin_app.route("/simulator/<path:filename>")
    def admin_simulator_file(filename):
        return send_from_directory(str(simulator_dir), filename)

    return admin_app

def create_app(config_class=Config, start_mdns=False, clock=None, start_serial=False):
    """
    Main application factory.
    Hosts device routes (/ws/device) on PORT, and mounts admin routes as well
    for unified local testing.
    """
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Initialize shared core services
    token_store, pairing_manager, ws_manager, providers, audit_log, action_engine, agent_manager = init_core_services(config_class, clock=clock)

    # Setup WebSocket
    sock = Sock(app)
    register_websocket_routes(sock, ws_manager)
    register_agent_routes(sock, agent_manager)

    # Register admin blueprint
    app.register_blueprint(admin_routes.admin_bp)

    # Attach objects to app for test/runtime inspection
    app.token_store = token_store
    app.pairing_manager = pairing_manager
    app.ws_manager = ws_manager
    app.providers = providers
    app.audit_log = audit_log
    app.action_engine = action_engine
    app.agent_manager = agent_manager
    app.admin_auth_manager = admin_routes.admin_auth_manager
    app.cost_store = getattr(admin_routes, "cost_store", None)

    # mDNS Advertiser lifecycle
    mdns_advertiser = None
    if start_mdns:
        mdns_advertiser = MDNSAdvertiser(name=config_class.MDNS_NAME, port=config_class.PORT)
        mdns_advertiser.start()
        atexit.register(mdns_advertiser.stop)
    app.mdns_advertiser = mdns_advertiser

    # Serial Device Bridge lifecycle
    serial_bridge = None
    if start_serial and getattr(config_class, "SERIAL_ENABLED", True) and not getattr(config_class, "CLOUD_MODE", False):
        from serial_bridge import SerialDeviceBridge
        serial_port = getattr(config_class, "SERIAL_PORT", None) or None
        serial_baud = getattr(config_class, "SERIAL_BAUDRATE", 115200)
        serial_bridge = SerialDeviceBridge(ws_manager, port=serial_port, baudrate=serial_baud)
        serial_bridge.start()
        atexit.register(serial_bridge.stop)
    app.serial_bridge = serial_bridge

    @app.route("/health")
    def health():
        return jsonify({
            "status": "healthy",
            "service": "pulsebox",
            "protocol_version": config_class.PROTOCOL_VERSION,
            "cloud_mode": getattr(config_class, "CLOUD_MODE", False)
        }), 200

    dashboard_dir = Path(__file__).parent.parent / "dashboard"

    @app.route("/")
    def index():
        index_file = dashboard_dir / "index.html"
        accept = request.headers.get("Accept", "")
        serve_ui = getattr(config_class, "CLOUD_MODE", False) or getattr(config_class, "SERVE_DASHBOARD", False) or getattr(config_class, "PORT_CONSOLIDATION", False)
        if ("text/html" in accept or serve_ui) and index_file.exists():
            return send_from_directory(str(dashboard_dir), "index.html")
        return jsonify({
            "service": "PulseBox Backend",
            "protocol_version": config_class.PROTOCOL_VERSION,
            "device_port": config_class.PORT,
            "admin_port": config_class.ADMIN_PORT,
            "mdns_name": f"{config_class.MDNS_NAME}.local",
            "mocks_enabled": config_class.USE_MOCKS,
            "cloud_mode": getattr(config_class, "CLOUD_MODE", False),
            "routes": {
                "websocket_device": "/ws/device",
                "websocket_agent": "/ws/agent",
                "admin_approve_pairing": "/api/admin/pairing/approve",
                "admin_revoke_pairing": "/api/admin/pairing/revoke",
                "admin_tokens": "/api/admin/pairing/tokens"
            }
        })

    @app.route("/index.html")
    def index_html():
        return send_from_directory(str(dashboard_dir), "index.html")

    @app.route("/dashboard.js")
    def dashboard_js():
        return send_from_directory(str(dashboard_dir), "dashboard.js")

    @app.route("/dashboard.css")
    def dashboard_css():
        return send_from_directory(str(dashboard_dir), "dashboard.css")

    @app.after_request
    def add_security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self';"
        )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    return app

if __name__ == "__main__":
    Config.validate_admin_password()
    Config.validate_agent_token()
    is_cloud = getattr(Config, "CLOUD_MODE", False)
    is_consolidated = is_cloud or getattr(Config, "PORT_CONSOLIDATION", False) or (Config.PORT == Config.ADMIN_PORT)

    logger.info("==================================================")
    if is_consolidated:
        logger.info("☁️ Starting PulseBox Cloud Consolidated Backend")
        logger.info(f"   Single Port: {Config.PORT} (WebSocket + Admin + Dashboard)")
        logger.info(f"   Cloud Mode:  {is_cloud}")
    else:
        logger.info("⚡ Starting PulseBox Dual-Port Backend")
        logger.info(f"   Device Port: {Config.PORT} (LAN /ws/device)")
        logger.info(f"   Admin Port:  {Config.ADMIN_PORT} (Localhost only /api/admin)")
        logger.info(f"   mDNS Host:   {Config.MDNS_NAME}.local")
    logger.info(f"   In Docker:   {Config.IN_DOCKER}")
    logger.info("==================================================")

    if is_consolidated:
        # Cloud / Consolidated single-port mode: unified app on PORT
        unified_app = create_app(Config, start_mdns=False)
        logger.info(f"[Cloud Gateway] Listening on 0.0.0.0:{Config.PORT}")
        run_simple("0.0.0.0", Config.PORT, unified_app, threaded=True)
    else:
        # Standard local dual-port mode
        token_store, pairing_manager, ws_manager, providers, audit_log, action_engine, agent_manager = init_core_services(Config)

        # 1. Device App (Port 5000) - LAN exposed strictly for ESP32 display device
        device_app = Flask("pulsebox_device")
        device_app.config.from_object(Config)
        sock = Sock(device_app)
        register_websocket_routes(sock, ws_manager)

        @device_app.route("/health")
        def dev_health():
            return jsonify({
                "status": "healthy",
                "service": "pulsebox_device",
                "cloud_mode": False
            }), 200

        @device_app.route("/")
        def dev_index():
            return jsonify({
                "service": "PulseBox Device Gateway",
                "websocket": "/ws/device",
                "status": "online"
            })

        # 2. Admin App (Port 5001)
        admin_app = create_admin_app(Config, token_store, pairing_manager, ws_manager, audit_log, providers, action_engine, agent_manager)

        # Start mDNS
        mdns = MDNSAdvertiser(name=Config.MDNS_NAME, port=Config.PORT)
        mdns.start()
        atexit.register(mdns.stop)

        # Start USB Serial Bridge if enabled
        serial_bridge = None
        if getattr(Config, "SERIAL_ENABLED", True):
            from serial_bridge import SerialDeviceBridge
            serial_port = getattr(Config, "SERIAL_PORT", None) or None
            serial_baud = getattr(Config, "SERIAL_BAUDRATE", 115200)
            serial_bridge = SerialDeviceBridge(ws_manager, port=serial_port, baudrate=serial_baud)
            serial_bridge.start()
            atexit.register(serial_bridge.stop)

        # Run Admin server in background thread
        admin_host = "0.0.0.0" if Config.IN_DOCKER else "127.0.0.1"
        admin_thread = threading.Thread(
            target=run_simple,
            args=(admin_host, Config.ADMIN_PORT, admin_app),
            kwargs={"threaded": True},
            daemon=True
        )
        admin_thread.start()
        logger.info(f"[Admin] Listening on {admin_host}:{Config.ADMIN_PORT}")

        # Run Device server in main thread
        logger.info(f"[Device] Listening on 0.0.0.0:{Config.PORT}")
        run_simple("0.0.0.0", Config.PORT, device_app, threaded=True)
