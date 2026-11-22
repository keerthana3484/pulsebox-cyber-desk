import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

# Load .env file if present
load_dotenv()

class Config:
    PORT: int = int(os.getenv("PORT", "5000"))
    ADMIN_PORT: int = int(os.getenv("ADMIN_PORT", "5001"))
    SECRET_KEY: str = os.getenv("SECRET_KEY", "") or secrets.token_hex(32)
    MDNS_NAME: str = os.getenv("MDNS_NAME", "pulsebox")
    DATA_DIR: str = os.getenv("DATA_DIR", "./data")
    USE_MOCKS: bool = os.getenv("USE_MOCKS", "true").lower() in ("true", "1", "yes", "t")
    BUDGET_GUARD: bool = os.getenv("BUDGET_GUARD", "true").lower() in ("true", "1", "yes", "t")
    PROTOCOL_VERSION: str = "1.0"
    PAIRING_CODE_TTL_SECONDS: int = int(os.getenv("PAIRING_CODE_TTL_SECONDS", "300"))  # 5 minutes

    # Security: Rate limiting & Lockout
    RATE_LIMIT_MAX_ATTEMPTS: int = int(os.getenv("RATE_LIMIT_MAX_ATTEMPTS", "5"))
    RATE_LIMIT_LOCKOUT_SECONDS: int = int(os.getenv("RATE_LIMIT_LOCKOUT_SECONDS", "60"))

    # Docker environment detection & admin gateway security
    IN_DOCKER: bool = (
        os.path.exists("/.dockerenv") or
        os.getenv("IN_DOCKER", "false").lower() in ("true", "1", "yes", "t")
    )
    DOCKER_GATEWAY_IP: str = os.getenv("DOCKER_GATEWAY_IP", "172.17.0.1")

    # Phase 4: Scoped Read-Only GitHub Configuration
    GITHUB_READ_TOKEN: str = os.getenv("GITHUB_READ_TOKEN", "") or os.getenv("GITHUB_TOKEN", "")
    GITHUB_AUTHOR: str = os.getenv("GITHUB_AUTHOR", "") or os.getenv("GITHUB_USERNAME", "")
    GITHUB_REPO_OWNER: str = os.getenv("GITHUB_REPO_OWNER", "")
    GITHUB_REPO_NAME: str = os.getenv("GITHUB_REPO_NAME", "")
    GITHUB_TIMEZONE: str = os.getenv("GITHUB_TIMEZONE", "Asia/Kolkata")
    GITHUB_CACHE_TTL_SECONDS: int = int(os.getenv("GITHUB_CACHE_TTL_SECONDS", "60"))
    GITHUB_API_URL: str = os.getenv("GITHUB_API_URL", "https://api.github.com")
    PROJECTS_FILE: str = os.getenv("PROJECTS_FILE", "projects.json")

    # Phase 5: Laptop Agent Configuration
    AGENT_TOKEN: str = os.getenv("AGENT_TOKEN", "")
    IDLE_THRESHOLD_SECONDS: int = int(os.getenv("IDLE_THRESHOLD_SECONDS", "300"))

    # Phase 6: Local Dashboard Admin Authentication
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "")

    # Phase 7: Habits & Financial Configuration
    COST_SPIKE_PERCENT: float = float(os.getenv("COST_SPIKE_PERCENT", "25.0"))
    COST_SPIKE_MIN_INCREASE: float = float(os.getenv("COST_SPIKE_MIN_INCREASE", "2.0"))
    ZOMBIE_DAYS_INACTIVE: int = int(os.getenv("ZOMBIE_DAYS_INACTIVE", "14"))
    ZOMBIE_MIN_COST: float = float(os.getenv("ZOMBIE_MIN_COST", "10.0"))
    TREE_GROWN_DAYS: int = int(os.getenv("TREE_GROWN_DAYS", "7"))
    TREE_SAPLING_DAYS: int = int(os.getenv("TREE_SAPLING_DAYS", "21"))
    NIGHT_START_HOUR: int = int(os.getenv("NIGHT_START_HOUR", "22"))
    NIGHT_END_HOUR: int = int(os.getenv("NIGHT_END_HOUR", "6"))
    TIMEZONE_KOLKATA: str = os.getenv("TIMEZONE_KOLKATA", "Asia/Kolkata")

    # Phase 8: Keyless AWS OIDC Deploy & Tagged Cost Explorer
    GITHUB_DEPLOY_TOKEN: str = os.getenv("GITHUB_DEPLOY_TOKEN", "")
    DEPLOY_TIMEOUT_SECONDS: int = int(os.getenv("DEPLOY_TIMEOUT_SECONDS", "900"))
    AWS_COST_ENABLED: bool = os.getenv("AWS_COST_ENABLED", "false").lower() in ("true", "1", "yes", "t")
    AWS_PROFILE: str = os.getenv("AWS_PROFILE", "")
    COST_CACHE_TTL_HOURS: float = float(os.getenv("COST_CACHE_TTL_HOURS", "12.0"))

    # Phase 9: Hardware USB Serial Bridge
    SERIAL_PORT: str = os.getenv("SERIAL_PORT", "")
    SERIAL_BAUDRATE: int = int(os.getenv("SERIAL_BAUDRATE", "115200"))
    SERIAL_ENABLED: bool = os.getenv("SERIAL_ENABLED", "true").lower() in ("true", "1", "yes", "t")

    # Phase 10: Cloud Backend Migration & Deployment
    CLOUD_MODE: bool = os.getenv("CLOUD_MODE", "false").lower() in ("true", "1", "yes", "t")
    PORT_CONSOLIDATION: bool = os.getenv("PORT_CONSOLIDATION", "false").lower() in ("true", "1", "yes", "t")
    SERVE_DASHBOARD: bool = os.getenv("SERVE_DASHBOARD", "false").lower() in ("true", "1", "yes", "t")
    ALLOWED_HOSTS: list = [h.strip().lower() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
    ALLOWED_ORIGINS: list = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
    ADMIN_ALLOWED_IPS: list = [ip.strip() for ip in os.getenv("ADMIN_ALLOWED_IPS", "").split(",") if ip.strip()]
    COOKIE_SECURE: bool = os.getenv("COOKIE_SECURE", "false").lower() in ("true", "1", "yes", "t")

    @classmethod
    def validate_admin_password(cls) -> None:
        """Enforces that ADMIN_PASSWORD is set and at least 12 characters."""
        if not cls.ADMIN_PASSWORD or len(cls.ADMIN_PASSWORD) < 12:
            raise RuntimeError(
                "ADMIN_PASSWORD environment variable must be set and at least 12 characters long. "
                "Configure ADMIN_PASSWORD in your .env file or environment."
            )

    @classmethod
    def validate_agent_token(cls) -> None:
        """Enforces that AGENT_TOKEN is set and non-empty."""
        if not cls.AGENT_TOKEN:
            raise RuntimeError(
                "AGENT_TOKEN environment variable must be set. "
                "Configure AGENT_TOKEN in your .env file or environment."
            )


    @classmethod
    def get_data_path(cls) -> Path:
        path = Path(cls.DATA_DIR)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @classmethod
    def get_projects_file_path(cls) -> Path:
        """Finds projects.json (or specified PROJECTS_FILE) in current working dir or workspace root."""
        candidate = Path(cls.PROJECTS_FILE)
        if candidate.is_file():
            return candidate
        root_candidate = Path(__file__).resolve().parent.parent / cls.PROJECTS_FILE
        if root_candidate.is_file():
            return root_candidate
        data_candidate = cls.get_data_path() / cls.PROJECTS_FILE
        if data_candidate.is_file():
            return data_candidate
        return candidate
