import time
import json
import secrets
import hashlib
import logging
from pathlib import Path
from typing import Dict, Optional, Tuple, List, Any
from dataclasses import dataclass

logger = logging.getLogger(__name__)

def hash_token(raw_token: str) -> str:
    """Computes SHA-256 digest of device token. Raw tokens are never stored."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

class RateLimiter:
    """Tracks failed attempts and enforces temporary lockout."""
    def __init__(self, max_attempts: int = 5, lockout_seconds: int = 60):
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        # client_id -> list of failure timestamps
        self._failures: Dict[str, List[float]] = {}
        # client_id -> lockout until timestamp
        self._lockouts: Dict[str, float] = {}

    def is_locked_out(self, client_id: str) -> Tuple[bool, int]:
        now = time.time()
        lockout_until = self._lockouts.get(client_id, 0)
        if now < lockout_until:
            remaining = int(lockout_until - now) + 1
            return True, remaining

        # Lockout expired
        if client_id in self._lockouts:
            del self._lockouts[client_id]
        return False, 0

    def record_failure(self, client_id: str) -> Tuple[bool, int]:
        now = time.time()
        locked, remaining = self.is_locked_out(client_id)
        if locked:
            return True, remaining

        attempts = self._failures.setdefault(client_id, [])
        # Prune failures older than lockout window
        attempts = [t for t in attempts if now - t < self.lockout_seconds]
        attempts.append(now)
        self._failures[client_id] = attempts

        if len(attempts) >= self.max_attempts:
            self._lockouts[client_id] = now + self.lockout_seconds
            self._failures.pop(client_id, None)
            logger.warning(f"[RateLimit] Client '{client_id}' exceeded {self.max_attempts} failed attempts. Locked out for {self.lockout_seconds}s.")
            return True, self.lockout_seconds

        return False, 0

    def record_success(self, client_id: str) -> None:
        self._failures.pop(client_id, None)
        self._lockouts.pop(client_id, None)

@dataclass
class PendingPairing:
    code: str
    connection_id: str
    created_at: float
    expires_at: float
    token_hash: Optional[str] = None
    status: str = "PENDING"  # PENDING, APPROVED, EXPIRED

class TokenStore:
    """Manages active device tokens stored strictly as SHA-256 hashes."""
    def __init__(self, storage_dir: Optional[Path] = None):
        self.storage_dir = storage_dir
        self.tokens_file = storage_dir / "paired_tokens.json" if storage_dir else None
        # token_hash -> metadata dict
        self._token_hashes: Dict[str, Dict] = {}
        self._load_tokens()

    def _load_tokens(self) -> None:
        if self.tokens_file and self.tokens_file.exists():
            try:
                with open(self.tokens_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        for item in data:
                            if isinstance(item, str):
                                h = item if len(item) == 64 and all(c in "0123456789abcdef" for c in item.lower()) else hash_token(item)
                                self._token_hashes[h] = {"created_at": time.time(), "prefix": h[:8]}
                            elif isinstance(item, dict) and "hash" in item:
                                self._token_hashes[item["hash"]] = item
                    logger.info(f"[TokenStore] Loaded {len(self._token_hashes)} hashed tokens from {self.tokens_file}")
            except Exception as e:
                logger.error(f"[TokenStore] Failed to load tokens: {e}")

    def _save_tokens(self) -> None:
        if self.tokens_file:
            try:
                self.tokens_file.parent.mkdir(parents=True, exist_ok=True)
                with open(self.tokens_file, "w", encoding="utf-8") as f:
                    records = [{"hash": h, **meta} for h, meta in self._token_hashes.items()]
                    json.dump(records, f, indent=2)
            except Exception as e:
                logger.error(f"[TokenStore] Failed to save tokens: {e}")

    def register_token(self, raw_token: str) -> str:
        h = hash_token(raw_token)
        meta = {
            "created_at": time.time(),
            "prefix": h[:8]
        }
        self._token_hashes[h] = meta
        self._save_tokens()
        logger.info(f"[TokenStore] Registered new device token hash: {h[:8]}... (raw token discarded)")
        return h

    def is_valid_token(self, raw_token: Optional[str]) -> bool:
        if not raw_token or not isinstance(raw_token, str):
            return False
        h = hash_token(raw_token)
        return h in self._token_hashes

    def revoke_token(self, identifier: str) -> bool:
        """Revokes token by raw token OR by token hash prefix/full hash."""
        target_hash = None
        if len(identifier) == 64 and identifier in self._token_hashes:
            target_hash = identifier
        else:
            raw_h = hash_token(identifier)
            if raw_h in self._token_hashes:
                target_hash = raw_h
            else:
                for h in list(self._token_hashes.keys()):
                    if h.startswith(identifier):
                        target_hash = h
                        break

        if target_hash:
            del self._token_hashes[target_hash]
            self._save_tokens()
            logger.info(f"[TokenStore] Revoked token hash: {target_hash[:8]}...")
            return True
        return False

    def list_tokens(self) -> List[Dict]:
        """Returns safe metadata (hash prefixes and creation timestamps), never raw tokens."""
        return [
            {"token_id": meta.get("prefix", h[:8]), "created_at": meta.get("created_at", 0)}
            for h, meta in self._token_hashes.items()
        ]

class PairingManager:
    """Manages ephemeral 6-digit codes and pairing state machine with rate limiting."""
    def __init__(self, token_store: TokenStore, code_ttl_seconds: int = 300, max_attempts: int = 5, lockout_seconds: int = 60):
        self.token_store = token_store
        self.code_ttl = code_ttl_seconds
        self.rate_limiter = RateLimiter(max_attempts=max_attempts, lockout_seconds=lockout_seconds)
        self._pending_by_code: Dict[str, PendingPairing] = {}
        self._conn_to_code: Dict[str, str] = {}

    def _cleanup_expired(self) -> None:
        now = time.time()
        # Keep expired records for 60s so approve_code can distinguish EXPIRED vs NOT FOUND
        prune_codes = [c for c, p in self._pending_by_code.items() if now > p.expires_at + 60]
        for c in prune_codes:
            p = self._pending_by_code.pop(c, None)
            if p and p.connection_id in self._conn_to_code:
                self._conn_to_code.pop(p.connection_id, None)

        # Mark expired records
        for p in self._pending_by_code.values():
            if now > p.expires_at:
                p.status = "EXPIRED"

    def create_pairing_code(self, connection_id: str) -> str:
        self._cleanup_expired()
        
        if connection_id in self._conn_to_code:
            existing_code = self._conn_to_code[connection_id]
            existing = self._pending_by_code.get(existing_code)
            if existing and time.time() < existing.expires_at:
                return existing.code

        while True:
            code = f"{secrets.randbelow(1000000):06d}"
            if code not in self._pending_by_code:
                break

        now = time.time()
        pending = PendingPairing(
            code=code,
            connection_id=connection_id,
            created_at=now,
            expires_at=now + self.code_ttl,
            status="PENDING"
        )
        self._pending_by_code[code] = pending
        self._conn_to_code[connection_id] = code
        logger.info(f"[PairingManager] Generated 6-digit code {code} for connection {connection_id} (TTL: {self.code_ttl}s)")
        return code

    def approve_code(self, code: str, client_ip: str = "127.0.0.1") -> Tuple[Optional[Dict[str, str]], Optional[str], int]:
        """
        Attempts to approve a 6-digit code.
        Returns: (result_dict, error_code, retry_after)
        """
        # Rate limit check on client IP
        locked, remaining = self.rate_limiter.is_locked_out(client_ip)
        if locked:
            logger.warning(f"[PairingManager] Approval request rejected: {client_ip} is locked out for {remaining}s")
            return None, "ERR_RATE_LIMITED", remaining

        self._cleanup_expired()
        pending = self._pending_by_code.get(code)
        if not pending:
            locked, remaining = self.rate_limiter.record_failure(client_ip)
            err = "ERR_RATE_LIMITED" if locked else "ERR_PAIRING_FAILED"
            return None, err, remaining

        if pending.status == "EXPIRED" or time.time() > pending.expires_at:
            pending.status = "EXPIRED"
            locked, remaining = self.rate_limiter.record_failure(client_ip)
            err = "ERR_RATE_LIMITED" if locked else "ERR_PAIRING_EXPIRED"
            return None, err, remaining

        # Success - reset failure counter
        self.rate_limiter.record_success(client_ip)

        # Generate secure raw token
        raw_token = "pb_dev_" + secrets.token_urlsafe(32)
        # Store as hash ONLY
        self.token_store.register_token(raw_token)

        conn_id = pending.connection_id
        pending.status = "APPROVED"
        self._pending_by_code.pop(code, None)
        self._conn_to_code.pop(conn_id, None)

        logger.info(f"[PairingManager] Code {code} approved for connection {conn_id}. Returning raw token once.")
        return {
            "token": raw_token,
            "connection_id": conn_id
        }, None, 0

    def reject_code(self, code: str) -> bool:
        """Rejects a pending pairing request and marks it REJECTED."""
        self._cleanup_expired()
        pending = self._pending_by_code.get(code)
        if not pending or pending.status != "PENDING":
            return False
        conn_id = pending.connection_id
        pending.status = "REJECTED"
        self._pending_by_code.pop(code, None)
        self._conn_to_code.pop(conn_id, None)
        logger.info(f"[PairingManager] Pairing code {code} rejected by admin.")
        return True

    def get_pending_codes(self) -> List[Dict[str, Any]]:
        """Returns list of currently pending, unexpired pairing requests."""
        self._cleanup_expired()
        now = time.time()
        return [
            {
                "code": p.code,
                "connection_id": p.connection_id,
                "created_at": p.created_at,
                "expires_in": max(0, int(p.expires_at - now)),
                "status": p.status
            }
            for p in self._pending_by_code.values()
            if p.status == "PENDING" and now <= p.expires_at
        ]


