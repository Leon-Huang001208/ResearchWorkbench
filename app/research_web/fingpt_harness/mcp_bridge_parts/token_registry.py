"""Per-turn bearer token registry and TurnMCPConfig lifecycle for local /mcp/harness."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from core.observability import get_logger

from .constants import _TURN_TOKEN_PREFIX, DEFAULT_TURN_TOKEN_TTL_SECONDS

log = get_logger(__name__)


@dataclass(frozen=True)
class TurnTokenRecord:
    """Short-lived, per-turn in-memory authorization record for local /mcp/harness."""

    token_hash: str
    session_id: str
    turn_id: str
    harness_id: str
    as_of: str | None
    issued_at: float
    expires_at: float
    expires_at_mono: float
    allow_subagents: bool = False
    owner: str | None = None


class LocalMCPTokenRegistry:
    """Thread-safe in-memory store for short-lived per-turn bearer tokens (hashed at rest)."""

    def __init__(self, *, default_ttl_seconds: float = DEFAULT_TURN_TOKEN_TTL_SECONDS) -> None:
        self._lock = threading.RLock()
        self._default_ttl_seconds = max(5.0, float(default_ttl_seconds))
        self._tokens: dict[str, TurnTokenRecord] = {}

    @staticmethod
    def _hash(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    def _prune_expired_locked(self, now_mono: float, now_wall: float) -> None:
        expired = [
            key
            for key, rec in self._tokens.items()
            if now_mono >= rec.expires_at_mono or now_wall >= rec.expires_at
        ]
        for key in expired:
            self._tokens.pop(key, None)

    def issue(
        self,
        *,
        session_id: str,
        turn_id: str,
        harness_id: str,
        as_of: str | None = None,
        ttl_seconds: float | None = None,
        raw_token: str | None = None,
        allow_subagents: bool = False,
        owner: str | None = None,
    ) -> tuple[str, TurnTokenRecord]:
        token = (
            raw_token.strip()
            if isinstance(raw_token, str) and raw_token.strip()
            else f"{_TURN_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        )
        ttl = self._default_ttl_seconds if ttl_seconds is None else max(0.05, float(ttl_seconds))
        now_wall = time.time()
        now_mono = time.monotonic()
        digest = self._hash(token)
        rec = TurnTokenRecord(
            token_hash=digest,
            session_id=session_id,
            turn_id=turn_id,
            harness_id=harness_id,
            as_of=str(as_of) if as_of else None,
            issued_at=now_wall,
            expires_at=now_wall + ttl,
            expires_at_mono=now_mono + ttl,
            allow_subagents=bool(allow_subagents),
            owner=owner,
        )
        with self._lock:
            self._prune_expired_locked(now_mono, now_wall)
            self._tokens[digest] = rec
        return token, rec

    def verify(self, raw_token: str | None) -> tuple[TurnTokenRecord | None, str | None]:
        """Verify bearer token. Returns (record, None) or (None, error_code)."""
        if not isinstance(raw_token, str) or not raw_token.strip():
            return None, "unauthorized"
        cleaned = raw_token.strip()
        if len(cleaned) > 512 or any(ord(ch) < 33 or ord(ch) == 127 for ch in cleaned):
            return None, "invalid_mcp_token"
        digest = self._hash(cleaned)
        now_wall = time.time()
        now_mono = time.monotonic()
        with self._lock:
            rec = self._tokens.get(digest)
            if rec is None or not hmac.compare_digest(rec.token_hash, digest):
                return None, "invalid_mcp_token"
            if now_mono >= rec.expires_at_mono or now_wall >= rec.expires_at:
                self._tokens.pop(digest, None)
                return None, "expired_mcp_token"
            return rec, None

    def revoke(self, raw_token: str | None) -> bool:
        if not isinstance(raw_token, str) or not raw_token.strip():
            return False
        digest = self._hash(raw_token.strip())
        with self._lock:
            return self._tokens.pop(digest, None) is not None

    def revoke_turn(self, session_id: str, turn_id: str) -> int:
        with self._lock:
            to_drop = [
                key
                for key, rec in self._tokens.items()
                if rec.session_id == session_id and rec.turn_id == turn_id
            ]
            for key in to_drop:
                self._tokens.pop(key, None)
            return len(to_drop)

    def active_count(self) -> int:
        now_wall = time.time()
        now_mono = time.monotonic()
        with self._lock:
            self._prune_expired_locked(now_mono, now_wall)
            return len(self._tokens)


_DEFAULT_TOKEN_REGISTRY = LocalMCPTokenRegistry()


def default_token_registry() -> LocalMCPTokenRegistry:
    return _DEFAULT_TOKEN_REGISTRY


@dataclass(frozen=True)
class TurnMCPConfig:
    """Scoped per-turn /mcp/harness connection config for an external harness process."""

    server_name: str
    url: str
    headers: dict[str, str]
    config_path: Path | None
    env: dict[str, str] = field(default_factory=dict)
    codex_config_args: list[str] = field(default_factory=list)
    enabled: bool = True
    _revoke_callback: Callable[[], None] | None = field(default=None, repr=False, compare=False)

    def cleanup(self) -> None:
        if callable(self._revoke_callback):
            try:
                self._revoke_callback()
            except Exception as exc:  # noqa: BLE001 - cleanup must not fail turn shutdown
                log.warning("fingpt_mcp_token_revoke_failed", error_type=type(exc).__name__)
        if self.config_path is not None:
            try:
                self.config_path.unlink(missing_ok=True)
            except OSError:
                log.warning("fingpt_mcp_config_cleanup_failed")
