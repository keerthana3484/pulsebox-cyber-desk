import hashlib
import hmac
import logging
import secrets
import time
from typing import Dict, Any, Optional, Tuple, List

logger = logging.getLogger(__name__)

class AdminAuthManager:
    """
    Manages local administrator authentication, session lifecycles, and CSRF protection.
    
    Security Architecture:
    - Stores ADMIN_PASSWORD hashed in-memory strictly using PBKDF2-HMAC-SHA256 with unique salt.
    - Constant-time verification prevents timing side-channel attacks.
    - Rate limits consecutive failed login attempts; triggers temporary lockout (HTTP 429).
    - Issues cryptographically random session IDs (HttpOnly, SameSite=Strict cookies).
    - Generates and verifies per-session CSRF tokens required on state-changing requests.
    - Never logs passwords, salts, hashes, or session tokens.
    """
    def __init__(
        self,
        password: str = "",
        admin_password: Optional[str] = None,
        lockout_seconds: int = 60,
        max_attempts: int = 5,
        session_ttl: int = 3600,
        session_ttl_seconds: Optional[int] = None,
        clock=None
    ):
        raw_pw = admin_password if admin_password is not None else password
        if not raw_pw or len(raw_pw) < 12:
            raise ValueError("ADMIN_PASSWORD must be at least 12 characters.")

        self.lockout_seconds = lockout_seconds
        self.max_attempts = max_attempts
        self.session_ttl = session_ttl_seconds if session_ttl_seconds is not None else session_ttl
        self.clock = clock

        # In-memory hashed password storage only
        self._salt = secrets.token_bytes(16)
        self._password_hash = hashlib.pbkdf2_hmac(
            "sha256",
            raw_pw.encode("utf-8"),
            self._salt,
            100000
        )

        # Rate limiting state: ip -> [timestamps]
        self._failed_attempts: Dict[str, List[float]] = {}
        self._lockouts: Dict[str, float] = {}

        # Active session storage: session_id -> metadata
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def _now(self) -> float:
        if self.clock is not None:
            return self.clock.now() if hasattr(self.clock, "now") else self.clock()
        return time.time()

    def _is_locked_out(self, client_ip: str) -> Tuple[bool, int]:
        now = self._now()
        locked_until = self._lockouts.get(client_ip, 0)
        if now < locked_until:
            return True, int(locked_until - now)
        if client_ip in self._lockouts:
            del self._lockouts[client_ip]
        return False, 0

    def _record_failure(self, client_ip: str) -> Tuple[bool, int]:
        now = self._now()
        attempts = [t for t in self._failed_attempts.get(client_ip, []) if now - t < self.lockout_seconds]
        attempts.append(now)
        self._failed_attempts[client_ip] = attempts

        if len(attempts) >= self.max_attempts:
            self._lockouts[client_ip] = now + self.lockout_seconds
            self._failed_attempts.pop(client_ip, None)
            logger.warning(
                f"[AdminAuth] Client '{client_ip}' exceeded {self.max_attempts} failed login attempts. "
                f"Locked out for {self.lockout_seconds}s."
            )
            return True, self.lockout_seconds

        return False, 0

    def authenticate(self, candidate_password: str, client_ip: str = "127.0.0.1") -> Tuple[bool, Optional[str], Optional[str], Optional[str], int]:
        """
        Validates login candidate.
        Returns: (success, session_id, csrf_token, error_code, retry_after)
        """
        # Check lockout
        is_locked, retry_after = self._is_locked_out(client_ip)
        if is_locked:
            return False, None, None, "ERR_RATE_LIMITED", retry_after

        if not candidate_password:
            is_locked, retry_after = self._record_failure(client_ip)
            return False, None, None, "ERR_INVALID_PASSWORD", retry_after

        # Constant-time comparison
        candidate_hash = hashlib.pbkdf2_hmac(
            "sha256",
            candidate_password.encode("utf-8"),
            self._salt,
            100000
        )

        if not hmac.compare_digest(candidate_hash, self._password_hash):
            is_locked, retry_after = self._record_failure(client_ip)
            err = "ERR_RATE_LIMITED" if is_locked else "ERR_INVALID_PASSWORD"
            return False, None, None, err, retry_after

        # Successful login
        self._failed_attempts.pop(client_ip, None)
        self._lockouts.pop(client_ip, None)

        now = self._now()
        session_id = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)

        self._sessions[session_id] = {
            "created_at": now,
            "expires_at": now + self.session_ttl,
            "csrf_token": csrf_token,
            "client_ip": client_ip
        }

        # Cleanup expired sessions
        self._cleanup_sessions()

        logger.info(f"[AdminAuth] Successful admin login from '{client_ip}'")
        return True, session_id, csrf_token, None, 0

    def validate_session(self, session_id: Optional[str]) -> Optional[Dict[str, Any]]:
        """Validates session token and returns session metadata if valid."""
        if not session_id:
            return None

        self._cleanup_sessions()
        session = self._sessions.get(session_id)
        if not session:
            return None

        if self._now() > session["expires_at"]:
            self._sessions.pop(session_id, None)
            return None

        return session

    def validate_csrf(self, session_id: str, candidate_csrf: Optional[str]) -> bool:
        """Validates CSRF token against session metadata using constant-time comparison."""
        session = self.validate_session(session_id)
        if not session or not candidate_csrf:
            return False
        return hmac.compare_digest(session["csrf_token"], candidate_csrf)

    def logout(self, session_id: Optional[str]) -> bool:
        """Terminates session."""
        if session_id and session_id in self._sessions:
            del self._sessions[session_id]
            return True
        return False

    def _cleanup_sessions(self) -> None:
        now = self._now()
        expired = [sid for sid, meta in self._sessions.items() if now > meta["expires_at"]]
        for sid in expired:
            self._sessions.pop(sid, None)
