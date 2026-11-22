import ipaddress
import json
import logging
import time
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse
from typing import Optional, Dict, Any, List

from flask import Blueprint, request, jsonify, make_response
from config import Config
from auth import PairingManager, TokenStore, hash_token
from admin_auth import AdminAuthManager
from models import ProjectType, make_envelope
from projects_config import (
    load_projects_config,
    save_projects_config,
    validate_project_fields,
    ProjectConfig
)

logger = logging.getLogger(__name__)

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")

# Module-level instances set by app factory
admin_auth_manager: Optional[AdminAuthManager] = None
pairing_manager: Optional[PairingManager] = None
token_store: Optional[TokenStore] = None
audit_log = None  # ActionAuditLog instance
ws_notifier = None  # Callable(conn_id, raw_token)
ws_broadcaster = None  # Callable(envelope_dict)
ws_manager = None  # WebSocketManager instance
action_engine = None  # ActionEngine instance
agent_manager = None  # AgentManager instance
cost_store = None  # CostHistoryStore instance
providers_status_getter = None  # Callable returning dict
github_provider = None  # GitHub provider instance
aws_provider = None  # AWS provider instance
config_class = Config  # Config class reference

# Telemetry & Cost Cache telemetry stats
cache_stats = {
    "hits": 0,
    "misses": 0,
    "last_refresh_ts": time.time()
}

# ==========================================================================
# Security Middleware
# ==========================================================================

def is_allowed_admin_ip(remote: str) -> bool:
    """
    Validates if incoming request originates from authorized source.
    - Native host execution: strictly 127.0.0.1 / ::1 / localhost / loopback / testclient.
    - Docker container execution: strictly localhost or the configured Docker gateway address.
    - Cloud Mode execution: permits public ingress protected by password auth + CSRF,
      or validates against ADMIN_ALLOWED_IPS (if configured).
    """
    if not remote:
        return False
    if remote in ("127.0.0.1", "::1", "localhost", "testclient"):
        return True
    try:
        remote_ip = ipaddress.ip_address(remote)
        if remote_ip.is_loopback:
            return True
    except ValueError:
        remote_ip = None

    cfg = config_class or Config
    if getattr(cfg, "CLOUD_MODE", False):
        allowed_ips = getattr(cfg, "ADMIN_ALLOWED_IPS", [])
        if not allowed_ips:
            # In Cloud Mode without explicit IP restrictions, access is strictly governed
            # by PBKDF2 password authentication, lockout rate limiter, HttpOnly session cookies, and CSRF token.
            return True
        if remote_ip is not None:
            for item in allowed_ips:
                try:
                    if "/" in item:
                        if remote_ip in ipaddress.ip_network(item, strict=False):
                            return True
                    elif remote_ip == ipaddress.ip_address(item):
                        return True
                except ValueError:
                    continue
        return False

    if getattr(cfg, "IN_DOCKER", False):
        gateway_ip = getattr(cfg, "DOCKER_GATEWAY_IP", "172.17.0.1")
        return remote == gateway_ip

    return False

def is_allowed_host(host_header: str) -> bool:
    """
    Validates Host header to defeat DNS rebinding attacks.
    Permits strictly 127.0.0.1:<port> or localhost:<port> (or testclient).
    In Cloud Mode: permits configured ALLOWED_HOSTS patterns or cloud domains.
    Rejects any attacker-controlled host (e.g. evil.com).
    """
    if not host_header:
        return False
    host_part = host_header.split(":")[0].strip().lower()
    if host_part in ("127.0.0.1", "localhost", "testclient"):
        return True

    cfg = config_class or Config
    if getattr(cfg, "CLOUD_MODE", False):
        allowed_hosts = getattr(cfg, "ALLOWED_HOSTS", [])
        if not allowed_hosts:
            return True  # If no explicit filter in Cloud Mode, accept request host
        import fnmatch
        for pattern in allowed_hosts:
            if fnmatch.fnmatch(host_part, pattern.lower()):
                return True
        return False

    return False

def is_allowed_origin(origin_header: Optional[str]) -> bool:
    """
    Validates Origin header for cross-origin defense.
    Permits strictly http://127.0.0.1:<port> or http://localhost:<port>.
    In Cloud Mode: permits ALLOWED_ORIGINS, or origins matching ALLOWED_HOSTS.
    Rejects cross-origin requests.
    """
    if not origin_header:
        return True  # Same-origin navigation without Origin header
    origin = origin_header.strip().lower()
    if origin.startswith("http://") or origin.startswith("https://"):
        parsed = urlparse(origin)
        hostname = (parsed.hostname or "").lower()
        if hostname in ("127.0.0.1", "localhost", "testclient"):
            return True

        cfg = config_class or Config
        if getattr(cfg, "CLOUD_MODE", False):
            allowed_origins = getattr(cfg, "ALLOWED_ORIGINS", [])
            for allowed in allowed_origins:
                if origin.rstrip("/") == allowed.lower().rstrip("/"):
                    return True
            allowed_hosts = getattr(cfg, "ALLOWED_HOSTS", [])
            if not allowed_hosts and not allowed_origins:
                return True  # Cloud mode default
            import fnmatch
            for pattern in allowed_hosts:
                if fnmatch.fnmatch(hostname, pattern.lower()):
                    return True
            return False

    return False

def localhost_only(f):
    """Enforces strict source-address check with Docker gateway & Cloud Mode awareness."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        remote = request.remote_addr or ""
        if not is_allowed_admin_ip(remote):
            logger.warning(f"[Security] Denied unauthorized admin request from: {remote} to {request.path}")
            return jsonify({
                "error": "Forbidden: Admin endpoints are restricted to authorized clients only",
                "code": "ERR_FORBIDDEN_SOURCE_IP"
            }), 403
        return f(*args, **kwargs)
    return decorated_function

def validate_host_and_origin(f):
    """Enforces Host header inspection (DNS rebinding defense) and Origin validation."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        host = request.headers.get("Host") or request.host or ""
        if not is_allowed_host(host):
            logger.warning(f"[Security] Denied request with invalid Host header: '{host}' to {request.path}")
            return jsonify({
                "error": "Forbidden: Invalid Host header (DNS rebinding protection)",
                "code": "ERR_INVALID_HOST"
            }), 403

        origin = request.headers.get("Origin")
        if origin and not is_allowed_origin(origin):
            logger.warning(f"[Security] Denied cross-origin request from Origin: '{origin}' to {request.path}")
            return jsonify({
                "error": "Forbidden: Cross-origin requests are rejected",
                "code": "ERR_CROSS_ORIGIN"
            }), 403

        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    """
    Requires active admin session cookie and valid CSRF token on state-changing requests.
    """
    @wraps(f)
    @localhost_only
    @validate_host_and_origin
    def decorated_function(*args, **kwargs):
        if not admin_auth_manager:
            return jsonify({"error": "Admin auth manager not initialized", "code": "ERR_NOT_INITIALIZED"}), 500

        session_id = request.cookies.get("pulsebox_session")
        session = admin_auth_manager.validate_session(session_id)
        if not session:
            return jsonify({
                "error": "Unauthorized: Admin session required",
                "code": "ERR_UNAUTHORIZED"
            }), 401

        # CSRF token check on state-changing requests
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            csrf_token = request.headers.get("X-CSRF-Token")
            if not admin_auth_manager.validate_csrf(session_id, csrf_token):
                logger.warning("[Security] Denied state-changing admin request with missing or invalid CSRF token")
                return jsonify({
                    "error": "Forbidden: Missing or invalid CSRF token header (X-CSRF-Token)",
                    "code": "ERR_CSRF_INVALID"
                }), 403

        return f(*args, **kwargs)
    return decorated_function

# ==========================================================================
# Authentication & Session Routes
# ==========================================================================

@admin_bp.route("/login", methods=["POST"])
@localhost_only
@validate_host_and_origin
def login():
    if not admin_auth_manager:
        return jsonify({"error": "Admin auth manager not initialized", "code": "ERR_NOT_INITIALIZED"}), 500

    client_ip = request.remote_addr or "127.0.0.1"
    data = request.get_json(silent=True) or {}
    password = data.get("password", "")

    ok, session_id, csrf_token, err_code, retry_after = admin_auth_manager.authenticate(password, client_ip)

    if err_code == "ERR_RATE_LIMITED":
        return jsonify({
            "error": f"Too many failed login attempts. Locked out for {retry_after}s.",
            "code": "ERR_RATE_LIMITED",
            "retry_after": retry_after
        }), 429

    if not ok:
        return jsonify({
            "error": "Invalid administrator password",
            "code": "ERR_INVALID_PASSWORD"
        }), 401

    resp = make_response(jsonify({
        "status": "AUTHENTICATED",
        "csrf_token": csrf_token
    }), 200)

    # Issue HttpOnly, SameSite=Strict session cookie
    cfg = config_class or Config
    is_secure = getattr(cfg, "COOKIE_SECURE", False) or getattr(cfg, "CLOUD_MODE", False)
    resp.set_cookie(
        "pulsebox_session",
        session_id,
        httponly=True,
        samesite="Strict",
        secure=is_secure,
        path="/"
    )
    return resp

@admin_bp.route("/logout", methods=["POST"])
@localhost_only
@validate_host_and_origin
def logout():
    session_id = request.cookies.get("pulsebox_session")
    if admin_auth_manager and session_id:
        admin_auth_manager.logout(session_id)

    resp = make_response(jsonify({"status": "LOGGED_OUT"}), 200)
    resp.set_cookie("pulsebox_session", "", expires=0, path="/")
    return resp

@admin_bp.route("/session", methods=["GET"])
@localhost_only
@validate_host_and_origin
def check_session():
    session_id = request.cookies.get("pulsebox_session")
    if admin_auth_manager:
        session = admin_auth_manager.validate_session(session_id)
        if session:
            return jsonify({
                "authenticated": True,
                "csrf_token": session["csrf_token"]
            }), 200
    return jsonify({"authenticated": False}), 200

@admin_bp.route("/health", methods=["GET"])
@localhost_only
@validate_host_and_origin
def admin_health():
    return jsonify({
        "status": "ok",
        "service": "PulseBox Admin Console",
        "docker_mode": Config.IN_DOCKER
    }), 200

# ==========================================================================
# Overview Route (Page 1)
# ==========================================================================

@admin_bp.route("/overview", methods=["GET"])
@admin_required
def get_overview():
    # 1. Device connectivity & last seen
    device_status = {
        "connected": False,
        "count": 0,
        "last_seen": None,
        "devices": []
    }
    if ws_manager and hasattr(ws_manager, "get_device_status"):
        device_status = ws_manager.get_device_status()

    # 2. Agent status
    agent_status = {
        "online": False,
        "is_idle": False
    }
    if agent_manager:
        agent_status["online"] = agent_manager.is_agent_online()
        agent_status["is_idle"] = agent_manager.is_agent_idle()

    # 3. GitHub Provider Status
    gh_status = {
        "last_success_time": None,
        "last_error_reason": None,
        "rate_limit_remaining": None
    }
    if callable(providers_status_getter):
        gh_status = providers_status_getter()
    elif github_provider:
        if hasattr(github_provider, "last_success_time") and github_provider.last_success_time:
            gh_status["last_success_time"] = github_provider.last_success_time.isoformat()
        if hasattr(github_provider, "last_error_reason"):
            gh_status["last_error_reason"] = github_provider.last_error_reason
        if hasattr(github_provider, "rate_limit_remaining"):
            gh_status["rate_limit_remaining"] = github_provider.rate_limit_remaining

    # 4. Mode
    is_mock = getattr(config_class, "USE_MOCKS", True) if config_class else True

    # 5. Project Health Tiles
    projects_summary = []
    if github_provider and hasattr(github_provider, "get_projects"):
        for p in github_provider.get_projects():
            hist = cost_store.get_cost_history(p.id, 7) if cost_store else []
            projects_summary.append({
                "id": p.id,
                "name": p.name,
                "type": p.type.value if hasattr(p.type, "value") else str(p.type),
                "status": p.status.value if hasattr(p.status, "value") else str(p.status),
                "mascot_mood": p.mascot_mood.value if hasattr(p.mascot_mood, "value") else str(p.mascot_mood),
                "monthly_cost": float(p.monthly_cost),
                "monthly_budget": float(p.monthly_budget),
                "streak": p.streak,
                "has_uncommitted": p.has_uncommitted,
                "budget_state": p.budget_state.value if hasattr(p.budget_state, "value") else str(p.budget_state),
                "alert": p.alert.value if hasattr(p.alert, "value") else str(p.alert),
                "tree_stage": p.tree_stage.value if hasattr(p.tree_stage, "value") else str(p.tree_stage),
                "cost_history": hist
            })

    return jsonify({
        "device": device_status,
        "agent": agent_status,
        "github": gh_status,
        "mode": {
            "is_mock": is_mock,
            "label": "Mock Telemetry (USE_MOCKS=True)" if is_mock else "Live Scoped GitHub API"
        },
        "projects": projects_summary,
        "server_time": int(time.time())
    }), 200

# ==========================================================================
# Device Pairing & Tokens (Page 2)
# ==========================================================================

@admin_bp.route("/pairing/pending", methods=["GET"])
@admin_required
def get_pending_pairings():
    if not pairing_manager:
        return jsonify({"pending": []}), 200
    return jsonify({
        "pending": pairing_manager.get_pending_codes()
    }), 200

@admin_bp.route("/pairing/approve", methods=["POST"])
@admin_required
def approve_pairing():
    client_ip = request.remote_addr or "127.0.0.1"
    data = request.get_json(silent=True) or {}
    code = data.get("code", "").strip()

    if not code:
        return jsonify({"error": "Missing pairing code", "code": "ERR_INVALID_CODE"}), 400

    result, err_code, retry_after = pairing_manager.approve_code(code, client_ip=client_ip)

    if err_code == "ERR_RATE_LIMITED":
        return jsonify({
            "error": f"Too many failed pairing attempts. Temporarily locked out for {retry_after}s.",
            "code": "ERR_RATE_LIMITED",
            "retry_after": retry_after
        }), 429

    if not result:
        return jsonify({
            "error": "Invalid or expired pairing code",
            "code": err_code or "ERR_PAIRING_FAILED"
        }), 400

    raw_token = result["token"]
    conn_id = result["connection_id"]

    # Notify waiting device WebSocket with the token (streamed to hardware/simulator directly)
    if ws_notifier:
        try:
            ws_notifier(conn_id, raw_token)
        except Exception as e:
            logger.error(f"[Admin] Failed to notify device websocket {conn_id}: {e}")

    # Compute safe token prefix - NEVER return raw token or full hash to dashboard!
    token_prefix = hash_token(raw_token)[:8]

    return jsonify({
        "status": "APPROVED",
        "token_prefix": token_prefix,
        "connection_id": conn_id,
        "message": "Device paired successfully. Token dispatched to hardware screen."
    }), 200

@admin_bp.route("/pairing/reject", methods=["POST"])
@admin_required
def reject_pairing():
    data = request.get_json(silent=True) or {}
    code = data.get("code", "").strip()

    if not code:
        return jsonify({"error": "Missing pairing code", "code": "ERR_INVALID_CODE"}), 400

    success = pairing_manager.reject_code(code)
    if not success:
        return jsonify({"error": "Pending code not found or already processed", "code": "ERR_NOT_FOUND"}), 404

    return jsonify({
        "status": "REJECTED",
        "code": code
    }), 200

@admin_bp.route("/pairing/revoke", methods=["POST"])
@admin_required
def revoke_pairing():
    data = request.get_json(silent=True) or {}
    token_identifier = data.get("token", "").strip()

    if not token_identifier:
        return jsonify({"error": "Missing token identifier to revoke", "code": "ERR_MISSING_TOKEN"}), 400

    success = token_store.revoke_token(token_identifier)
    if not success:
        return jsonify({"error": "Token not found or already revoked", "code": "ERR_TOKEN_NOT_FOUND"}), 404

    # Immediately terminate any active device WebSocket connection using this token!
    if ws_manager and hasattr(ws_manager, "disconnect_token"):
        try:
            ws_manager.disconnect_token(token_identifier)
        except Exception as e:
            logger.error(f"[Admin] Failed to disconnect device websocket for token {token_identifier}: {e}")

    safe_prefix = token_identifier[:8]
    return jsonify({
        "status": "REVOKED",
        "token_prefix": safe_prefix
    }), 200

@admin_bp.route("/pairing/tokens", methods=["GET"])
@admin_required
def list_tokens():
    # Only returns safe token metadata (never raw tokens, never full hashes)
    tokens = token_store.list_tokens()
    # Enrich with live connection last seen and transport if active
    connected_map = {}
    if ws_manager and hasattr(ws_manager, "get_connected_devices"):
        for dev in ws_manager.get_connected_devices():
            connected_map[dev["token_prefix"]] = {
                "last_seen": dev.get("last_seen"),
                "transport": dev.get("transport", "WIFI")
            }

    result = []
    for t in tokens:
        prefix = t.get("token_id", "")
        conn_info = connected_map.get(prefix)
        result.append({
            "token_prefix": prefix,
            "created_at": t.get("created_at", 0),
            "is_connected": conn_info is not None,
            "transport": conn_info["transport"] if conn_info else None,
            "last_seen": conn_info["last_seen"] if conn_info else None
        })

    return jsonify({"tokens": result}), 200

# ==========================================================================
# Projects Management (Page 3)
# ==========================================================================

@admin_bp.route("/projects", methods=["GET"])
@admin_required
def list_projects():
    cfg = config_class or Config
    projects_file = cfg.get_projects_file_path()
    try:
        project_configs = load_projects_config(projects_file)
    except Exception as e:
        logger.error(f"[Admin] Failed to load projects config: {e}")
        return jsonify({"error": f"Failed to load projects: {e}", "code": "ERR_CONFIG_LOAD"}), 500

    live_models = {}
    if github_provider and hasattr(github_provider, "get_projects"):
        try:
            for p in github_provider.get_projects():
                live_models[p.id] = p
        except Exception as e:
            logger.warning(f"[Admin] Could not fetch live projects from provider: {e}")

    result = []
    for pc in project_configs:
        item = pc.to_dict()
        hist = cost_store.get_cost_history(pc.id, 7) if cost_store else []
        item["cost_history"] = hist
        live = live_models.get(pc.id)
        if live:
            item["status"] = live.status.value if hasattr(live.status, "value") else str(live.status)
            item["mascot_mood"] = live.mascot_mood.value if hasattr(live.mascot_mood, "value") else str(live.mascot_mood)
            item["monthly_cost"] = float(live.monthly_cost)
            item["streak"] = live.streak
            item["has_uncommitted"] = live.has_uncommitted
            item["deploy_history"] = live.deploy_history
            item["budget_state"] = live.budget_state.value if hasattr(live.budget_state, "value") else str(live.budget_state)
            item["alert"] = live.alert.value if hasattr(live.alert, "value") else str(live.alert)
            item["tree_stage"] = live.tree_stage.value if hasattr(live.tree_stage, "value") else str(live.tree_stage)
        else:
            item["status"] = "NO_CI"
            item["mascot_mood"] = "SLEEPING"
            item["monthly_cost"] = 0.0
            item["streak"] = 0
            item["has_uncommitted"] = False
            item["deploy_history"] = []
            item["budget_state"] = "OK"
            item["alert"] = "NONE"
            item["tree_stage"] = "WILTED"
        result.append(item)

    return jsonify({"projects": result}), 200

@admin_bp.route("/projects/<project_id>/cost-history", methods=["GET"])
@admin_required
def get_project_cost_history(project_id: str):
    days = request.args.get("days", 7, type=int)
    hist = cost_store.get_cost_history(project_id, days) if cost_store else []
    is_mock = getattr(config_class, "USE_MOCKS", True) if config_class else True
    return jsonify({
        "project_id": project_id,
        "is_mock": is_mock,
        "label": "Mock History" if is_mock else "Live History",
        "history": hist
    }), 200

@admin_bp.route("/projects", methods=["POST"])
@admin_required
def create_project():
    data = request.get_json(silent=True) or {}
    cfg = config_class or Config
    projects_file = cfg.get_projects_file_path()

    try:
        project_configs = load_projects_config(projects_file)
    except Exception as e:
        return jsonify({"error": f"Failed to load projects config: {e}", "code": "ERR_CONFIG_LOAD"}), 500

    existing_ids = {p.id for p in project_configs}

    # Validate with exact startup rules
    valid, field, err_msg = validate_project_fields(data, existing_ids=existing_ids, is_create=True)
    if not valid:
        return jsonify({
            "error": err_msg,
            "field": field,
            "code": f"ERR_INVALID_{field.upper()}"
        }), 400

    new_cfg = ProjectConfig(
        id=data["id"].strip(),
        name=data["name"].strip(),
        repo=data["repo"].strip(),
        default_branch=data.get("default_branch", "main").strip(),
        type=ProjectType(data["type"].strip().upper()),
        monthly_budget=float(data["monthly_budget"]),
        deploy_workflow_file=data.get("deploy_workflow_file"),
        aws_cost_tag=data.get("aws_cost_tag", "Project=PulseBox").strip() or "Project=PulseBox"
    )

    project_configs.append(new_cfg)

    # Save to disk with timestamped backup
    try:
        backup_path = save_projects_config(projects_file, project_configs)
    except Exception as e:
        logger.error(f"[Admin] Failed to save project configs: {e}")
        return jsonify({"error": f"Failed to persist new project: {e}", "code": "ERR_CONFIG_SAVE"}), 500

    # Live update in memory
    if github_provider:
        if hasattr(github_provider, "repo_configs"):
            github_provider.repo_configs.append(new_cfg)
        if hasattr(github_provider, "_projects"):
            from models import ProjectModel, ProjectStatus, MascotMood
            github_provider._projects[new_cfg.id] = ProjectModel(
                id=new_cfg.id,
                name=new_cfg.name,
                type=new_cfg.type,
                status=ProjectStatus.NO_CI,
                mascot_mood=MascotMood.SLEEPING,
                monthly_cost=0.0,
                monthly_budget=new_cfg.monthly_budget,
                streak=0,
                deploy_history=["no_data"] * 5,
                has_uncommitted=False
            )

    # Record config change in audit log
    if audit_log:
        audit_log.record_event(
            timestamp=time.time(),
            action_id=f"cfg_add_{new_cfg.id}_{int(time.time())}",
            project=new_cfg.id,
            action="CONFIG_CHANGE",
            state_transitions=["PROJECT_ADDED"],
            result="COMPLETED",
            error_detail={
                "change": "PROJECT_ADD",
                "config": new_cfg.to_dict()
            },
            device_token_id_prefix="admin"
        )

    # Broadcast new project state
    if ws_broadcaster:
        try:
            from models import ProjectModel, ProjectStatus, MascotMood
            model = ProjectModel(
                id=new_cfg.id,
                name=new_cfg.name,
                type=new_cfg.type,
                status=ProjectStatus.NO_CI,
                mascot_mood=MascotMood.SLEEPING,
                monthly_cost=0.0,
                monthly_budget=new_cfg.monthly_budget,
                streak=0,
                deploy_history=["no_data"] * 5,
                has_uncommitted=False
            )
            ws_broadcaster(make_envelope("PROJECT_STATE", model.to_dict()))
        except Exception as e:
            logger.warning(f"[Admin] Failed to broadcast PROJECT_STATE after create: {e}")

    return jsonify({
        "status": "CREATED",
        "project": new_cfg.to_dict(),
        "backup_created": str(backup_path) if backup_path else None
    }), 201

@admin_bp.route("/projects/<project_id>", methods=["PUT"])
@admin_required
def update_project(project_id: str):
    data = request.get_json(silent=True) or {}
    cfg = config_class or Config
    projects_file = cfg.get_projects_file_path()

    try:
        project_configs = load_projects_config(projects_file)
    except Exception as e:
        return jsonify({"error": f"Failed to load projects config: {e}", "code": "ERR_CONFIG_LOAD"}), 500

    target = None
    for pc in project_configs:
        if pc.id == project_id:
            target = pc
            break

    if not target:
        return jsonify({"error": f"Project '{project_id}' not found", "code": "ERR_NOT_FOUND"}), 404

    # Validate update fields
    valid, field, err_msg = validate_project_fields(data, is_create=False)
    if not valid:
        return jsonify({
            "error": err_msg,
            "field": field,
            "code": f"ERR_INVALID_{field.upper()}"
        }), 400

    old_dict = target.to_dict()
    old_type = target.type

    # Enforce explicit confirmation when upgrading TO GITHUB_AWS
    if "type" in data:
        new_type = ProjectType(data["type"].strip().upper())
        if old_type != ProjectType.GITHUB_AWS and new_type == ProjectType.GITHUB_AWS:
            if not data.get("confirm_aws"):
                return jsonify({
                    "error": "Explicit confirmation required to upgrade project to GITHUB_AWS (allows AWS deploys from device)",
                    "code": "ERR_AWS_CONFIRMATION_REQUIRED"
                }), 400
        target.type = new_type

    if "name" in data:
        target.name = data["name"].strip()
    if "repo" in data:
        target.repo = data["repo"].strip()
    if "default_branch" in data:
        target.default_branch = data["default_branch"].strip()
    if "monthly_budget" in data:
        target.monthly_budget = float(data["monthly_budget"])
    if "aws_cost_tag" in data:
        target.aws_cost_tag = data["aws_cost_tag"].strip() or "Project=PulseBox"
    if "deploy_workflow_file" in data:
        target.deploy_workflow_file = data["deploy_workflow_file"].strip() if data["deploy_workflow_file"] else None

    # If downgraded from GITHUB_AWS: disarm active armed action immediately!
    if old_type == ProjectType.GITHUB_AWS and target.type != ProjectType.GITHUB_AWS:
        if action_engine and hasattr(action_engine, "disarm_project"):
            action_engine.disarm_project(project_id, reason="CONFIG_DOWNGRADE")

    # Atomic write to disk with timestamped backup
    try:
        backup_path = save_projects_config(projects_file, project_configs)
    except Exception as e:
        logger.error(f"[Admin] Failed to save project configs: {e}")
        return jsonify({"error": f"Failed to persist project update: {e}", "code": "ERR_CONFIG_SAVE"}), 500

    # Live update running provider
    if github_provider:
        if hasattr(github_provider, "repo_configs"):
            for idx, r_cfg in enumerate(github_provider.repo_configs):
                if r_cfg.id == target.id:
                    github_provider.repo_configs[idx] = target
                    break
        if hasattr(github_provider, "_projects") and target.id in github_provider._projects:
            mock_p = github_provider._projects[target.id]
            mock_p.type = target.type
            mock_p.monthly_budget = target.monthly_budget
            mock_p.name = target.name
            if getattr(cfg, "USE_MOCKS", True):
                if "status" in data and data["status"]:
                    from models import ProjectStatus
                    try:
                        mock_p.status = ProjectStatus(str(data["status"]).strip().upper())
                    except ValueError:
                        pass
                if "monthly_cost" in data and data["monthly_cost"] is not None:
                    try:
                        mock_p.monthly_cost = float(data["monthly_cost"])
                        if mock_p.monthly_budget > 0:
                            from models import BudgetState
                            mock_p.budget_state = BudgetState.OVER if mock_p.monthly_cost >= mock_p.monthly_budget else BudgetState.OK
                    except (ValueError, TypeError):
                        pass
                if "mascot_mood" in data and data["mascot_mood"]:
                    from models import MascotMood
                    try:
                        mock_p.mascot_mood = MascotMood(str(data["mascot_mood"]).strip().upper())
                    except ValueError:
                        pass
        elif hasattr(github_provider, "_cached_projects") and target.id in github_provider._cached_projects:
            cached_p = github_provider._cached_projects[target.id]
            cached_p.type = target.type
            cached_p.monthly_budget = target.monthly_budget
            cached_p.name = target.name

    # Record config change in audit log
    if audit_log:
        audit_log.record_event(
            timestamp=time.time(),
            action_id=f"cfg_upd_{target.id}_{int(time.time())}",
            project=target.id,
            action="CONFIG_CHANGE",
            state_transitions=["PROJECT_UPDATED"],
            result="COMPLETED",
            error_detail={
                "change": "PROJECT_UPDATE",
                "before": old_dict,
                "after": target.to_dict()
            },
            device_token_id_prefix="admin"
        )

    # Broadcast updated project state to connected devices immediately
    if ws_broadcaster:
        try:
            updated_model = None
            if github_provider and hasattr(github_provider, "get_project"):
                updated_model = github_provider.get_project(target.id)
            if updated_model:
                ws_broadcaster(make_envelope("PROJECT_STATE", updated_model.to_dict()))
        except Exception as e:
            logger.warning(f"[Admin] Failed to broadcast PROJECT_STATE after update: {e}")

    return jsonify({
        "status": "UPDATED",
        "project": target.to_dict(),
        "backup_created": str(backup_path) if backup_path else None
    }), 200

@admin_bp.route("/projects/<project_id>", methods=["DELETE"])
@admin_required
def delete_project(project_id: str):
    cfg = config_class or Config
    projects_file = cfg.get_projects_file_path()

    try:
        project_configs = load_projects_config(projects_file)
    except Exception as e:
        return jsonify({"error": f"Failed to load projects config: {e}", "code": "ERR_CONFIG_LOAD"}), 500

    target = None
    remaining = []
    for pc in project_configs:
        if pc.id == project_id:
            target = pc
        else:
            remaining.append(pc)

    if not target:
        return jsonify({"error": f"Project '{project_id}' not found", "code": "ERR_NOT_FOUND"}), 404

    if len(remaining) == 0:
        return jsonify({
            "error": "Cannot delete the last remaining project in projects.json",
            "code": "ERR_CANNOT_DELETE_LAST_PROJECT"
        }), 400

    # Save to disk with timestamped backup
    try:
        backup_path = save_projects_config(projects_file, remaining)
    except Exception as e:
        logger.error(f"[Admin] Failed to save project configs: {e}")
        return jsonify({"error": f"Failed to delete project: {e}", "code": "ERR_CONFIG_SAVE"}), 500

    # Live update in memory
    if github_provider:
        if hasattr(github_provider, "repo_configs"):
            github_provider.repo_configs = [c for c in github_provider.repo_configs if c.id != project_id]
        if hasattr(github_provider, "_projects"):
            github_provider._projects.pop(project_id, None)
        if hasattr(github_provider, "_cached_projects"):
            github_provider._cached_projects.pop(project_id, None)

    # Disarm if active
    if action_engine and hasattr(action_engine, "disarm_project"):
        action_engine.disarm_project(project_id, reason="PROJECT_DELETED")

    # Record config change in audit log
    if audit_log:
        audit_log.record_event(
            timestamp=time.time(),
            action_id=f"cfg_del_{project_id}_{int(time.time())}",
            project=project_id,
            action="CONFIG_CHANGE",
            state_transitions=["PROJECT_DELETED"],
            result="COMPLETED",
            error_detail={
                "change": "PROJECT_DELETE",
                "config": target.to_dict()
            },
            device_token_id_prefix="admin"
        )

    return jsonify({
        "status": "DELETED",
        "project_id": project_id,
        "backup_created": str(backup_path) if backup_path else None
    }), 200

# ==========================================================================
# Activity & Failure Inspector (Page 4)
# ==========================================================================

@admin_bp.route("/audit", methods=["GET"])
@admin_required
def get_audit_log():
    limit = request.args.get("limit", 100, type=int)
    offset = request.args.get("offset", 0, type=int)
    project = request.args.get("project")
    action_filter = request.args.get("action")
    result_filter = request.args.get("result") or request.args.get("status")
    date_filter = request.args.get("date")

    if not audit_log:
        return jsonify({"events": [], "total": 0, "limit": limit, "offset": offset}), 200

    events = audit_log.list_events(
        limit=limit,
        offset=offset,
        project=project,
        action=action_filter,
        result=result_filter,
        date_str=date_filter
    )
    total = audit_log.count_events(
        project=project,
        action=action_filter,
        result=result_filter,
        date_str=date_filter
    ) if hasattr(audit_log, "count_events") else len(events)

    return jsonify({
        "events": events,
        "total": total,
        "limit": limit,
        "offset": offset
    }), 200

@admin_bp.route("/audit/<action_id>", methods=["GET"])
@admin_required
def get_audit_event(action_id: str):
    if not audit_log:
        return jsonify({"error": "Audit log not initialized", "code": "ERR_NOT_INITIALIZED"}), 500
    event = audit_log.get_event_by_action_id(action_id)
    if not event:
        return jsonify({"error": f"Action ID '{action_id}' not found", "code": "ERR_NOT_FOUND"}), 404

    # Enrich with step name and mock stack trace if FAILED and not already present
    if event["result"] in ("FAILED", "REJECTED"):
        err = event.get("error_detail")
        if not isinstance(err, dict):
            event["error_detail"] = {
                "message": str(err) if err else "Action failed during execution",
                "code": "ERR_BUILD_FAILED"
            }
        if "step" not in event["error_detail"]:
            event["error_detail"]["step"] = "action_dispatch" if event["result"] == "FAILED" else "policy_evaluation"
        if "stack_trace" not in event["error_detail"] and event["result"] == "FAILED":
            event["error_detail"]["stack_trace"] = (
                f"Traceback (most recent call last):\n"
                f"  File 'action_engine.py', line 510, in dispatch\n"
                f"    res = self.deploy_provider.deploy('{event['project']}')\n"
                f"ExecutionError: Deployment pipeline simulated failure for {event['action_id']}"
            )

    return jsonify(event), 200

# ==========================================================================
# Telemetry & Cost Cache Controls (Section 5)
# ==========================================================================

@admin_bp.route("/cache/status", methods=["GET"])
@admin_required
def get_cache_status():
    cache_stats["hits"] += 1
    is_mock = getattr(config_class, "USE_MOCKS", True) if config_class else True
    ttl = getattr(config_class, "GITHUB_CACHE_TTL_SECONDS", 60) if config_class else 60

    now_ts = time.time()
    cache_age = max(0, int(now_ts - cache_stats["last_refresh_ts"]))

    status_info = {
        "status": "HEALTHY",
        "is_mock": is_mock,
        "ttl_seconds": ttl,
        "cache_age_seconds": cache_age,
        "hit_count": cache_stats["hits"],
        "miss_count": cache_stats["misses"],
        "cached_projects_count": 0,
        "last_refresh": None,
        "rate_limit_remaining": None,
        "project_costs": {}
    }

    if github_provider:
        if hasattr(github_provider, "last_success_time") and github_provider.last_success_time:
            status_info["last_refresh"] = github_provider.last_success_time.isoformat()
        if hasattr(github_provider, "rate_limit_remaining"):
            status_info["rate_limit_remaining"] = github_provider.rate_limit_remaining
        if hasattr(github_provider, "get_projects"):
            projects = github_provider.get_projects()
            status_info["cached_projects_count"] = len(projects)
            for p in projects:
                status_info["project_costs"][p.id] = {
                    "name": p.name,
                    "monthly_cost": float(p.monthly_cost),
                    "monthly_budget": float(p.monthly_budget),
                    "is_mock": is_mock
                }

    return jsonify(status_info), 200

@admin_bp.route("/cache/refresh", methods=["POST"])
@admin_required
def refresh_cache():
    cache_stats["misses"] += 1
    cache_stats["last_refresh_ts"] = time.time()

    if github_provider:
        if hasattr(github_provider, "poll_once"):
            try:
                github_provider.poll_once()
            except Exception as e:
                logger.error(f"[Admin] Error during manual poll_once: {e}")
                return jsonify({"error": f"Poll refresh failed: {e}", "code": "ERR_REFRESH_FAILED"}), 500
        elif hasattr(github_provider, "_projects"):
            logger.info("[Admin] Mock provider cache refreshed")

    return jsonify({
        "status": "REFRESHED",
        "refreshed_at": cache_stats["last_refresh_ts"],
        "message": "Telemetry and AWS cost cache successfully refreshed"
    }), 200

@admin_bp.route("/cache/invalidate", methods=["POST"])
@admin_required
def invalidate_cache():
    cache_stats["last_refresh_ts"] = 0
    if github_provider:
        if hasattr(github_provider, "_etags"):
            github_provider._etags.clear()
        if hasattr(github_provider, "_etag_cache"):
            github_provider._etag_cache.clear()
        if hasattr(github_provider, "last_success_time"):
            github_provider.last_success_time = None
        logger.info("[Admin] Telemetry cache invalidated")

    return jsonify({
        "status": "INVALIDATED",
        "invalidated_at": time.time(),
        "message": "Telemetry and AWS cost cache successfully invalidated"
    }), 200

@admin_bp.route("/cost/status", methods=["GET"])
@admin_required
def get_cost_status():
    if aws_provider and hasattr(aws_provider, "get_status_summary"):
        status_info = aws_provider.get_status_summary()
    else:
        status_info = {
            "source": "mock",
            "cost_enabled": False,
            "last_fetched": None,
            "cache_age_seconds": None,
            "ttl_seconds": 43200,
            "is_stale": False,
            "api_calls_this_month": 0,
            "estimated_charge_usd": 0.0,
            "last_error": None
        }

    cfg = config_class or Config
    try:
        from projects_config import load_projects_config, check_duplicate_cost_tags
        projects_file = cfg.get_projects_file_path()
        p_configs = load_projects_config(projects_file)
        status_info["tag_warnings"] = check_duplicate_cost_tags(p_configs)
    except Exception:
        status_info["tag_warnings"] = []

    return jsonify(status_info), 200

@admin_bp.route("/cost/refresh", methods=["POST"])
@admin_required
def refresh_aws_costs():
    if not aws_provider or not hasattr(aws_provider, "refresh_costs"):
        return jsonify({"status": "MOCK", "message": "Using mock AWS provider"}), 200
    try:
        res = aws_provider.refresh_costs(force=True, is_manual=True)
        return jsonify(res), 200
    except RuntimeError as e:
        return jsonify({"error": str(e), "code": "ERR_RATE_LIMITED"}), 429
    except Exception as e:
        logger.error(f"[Admin] Cost refresh error: {e}")
        return jsonify({"error": str(e), "code": "ERR_REFRESH_FAILED"}), 500


@admin_bp.route("/providers/status", methods=["GET"])
@admin_required
def get_providers_status():
    if callable(providers_status_getter):
        return jsonify(providers_status_getter()), 200
    return jsonify({
        "status": "OK",
        "last_success_time": None,
        "last_error_reason": None,
        "rate_limit_remaining": None
    }), 200

@admin_bp.after_request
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
