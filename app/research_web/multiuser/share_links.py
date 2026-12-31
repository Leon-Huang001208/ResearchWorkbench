"""Controlled read-only share snapshot links with HMAC-SHA256 signing and access audit.

Pure standard-library persistence and verification (plus project structured logging):
- Freezes an immutable read-only JSON snapshot at creation time and binds its SHA-256 digest
  into an HMAC-SHA256 signed, expiring token (``rwbsh1.<payload>.<signature>``).
- Supports configurable TTL, optional watermark label, immediate revocation, and bounded
  access audit history (never logging raw tokens or signing secrets).
- Never hardcodes signing keys: uses an explicit secret, ``RWB_SHARE_LINK_SECRET`` env var,
  a private mode-0600 key file inside the store directory, or an ephemeral CSPRNG key.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import stat
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

TOKEN_VERSION = "rwbsh1"
DEFAULT_TTL_SECONDS = 86400
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 30 * 86400
MAX_WATERMARK_LEN = 120
MAX_SNAPSHOT_BYTES = 512 * 1024
SECRET_ENV_VAR = "RWB_SHARE_LINK_SECRET"
_SECRET_KEY_FILENAME = ".share_link_hmac_key"


class ShareLinkError(Exception):
    """Structured error for read-only share link creation, verification, and revocation."""

    def __init__(self, message: str, code: str = "share_link_invalid", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status

    def to_payload(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self)}


@dataclass(frozen=True)
class ShareLinkAuditHit:
    """Single read-only share link verification or lifecycle audit record."""

    link_id: str
    outcome: str
    accessed_at: str
    actor_id: str | None = None
    viewer_ip: str | None = None
    user_agent_hash: str | None = None
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "link_id": self.link_id,
            "outcome": self.outcome,
            "accessed_at": self.accessed_at,
        }
        if self.actor_id:
            payload["actor_id"] = self.actor_id
        if self.viewer_ip:
            payload["viewer_ip"] = self.viewer_ip
        if self.user_agent_hash:
            payload["user_agent_hash"] = self.user_agent_hash
        if self.detail:
            payload["detail"] = self.detail
        return payload


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(encoded: str) -> bytes:
    if not isinstance(encoded, str) or not encoded:
        raise ShareLinkError("分享令牌格式无效", "share_link_invalid", 400)
    padding = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode(encoded + padding)
    except (ValueError, TypeError) as exc:
        raise ShareLinkError("分享令牌编码无效", "share_link_invalid", 400) from exc


def _iso_from_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).isoformat().replace("+00:00", "Z")


def _clean_short_str(value: Any, *, field: str, max_len: int = 128, required: bool = True) -> str:
    if not isinstance(value, str):
        if not required and value is None:
            return ""
        raise ShareLinkError(f"{field} 必须为字符串", "share_link_invalid", 400)
    cleaned = "".join(ch for ch in value.strip() if ord(ch) >= 32 and ord(ch) != 127)
    if required and not cleaned:
        raise ShareLinkError(f"{field} 不能为空", "share_link_invalid", 400)
    return cleaned[:max_len]


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    try:
        raw = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ShareLinkError("分享快照无法序列化为 JSON", "share_link_invalid", 400) from exc
    if len(raw) > MAX_SNAPSHOT_BYTES:
        raise ShareLinkError("分享快照超过大小上限", "share_link_too_large", 413)
    return raw


def _hash_user_agent(user_agent: str | None) -> str | None:
    if not isinstance(user_agent, str) or not user_agent.strip():
        return None
    return hashlib.sha256(user_agent.strip()[:512].encode("utf-8")).hexdigest()[:16]


def _load_or_create_signing_key(
    root: Path | None,
    signing_secret: str | bytes | None,
) -> bytes:
    if signing_secret is not None:
        raw_key = (
            signing_secret.encode("utf-8")
            if isinstance(signing_secret, str)
            else bytes(signing_secret)
        )
        if len(raw_key) < 16:
            raise ShareLinkError("签名密钥长度不足", "share_link_secret_invalid", 500)
        return raw_key

    env_val = os.environ.get(SECRET_ENV_VAR, "").strip()
    if env_val:
        raw_env = env_val.encode("utf-8")
        if len(raw_env) < 16:
            raise ShareLinkError("环境变量签名密钥长度不足", "share_link_secret_invalid", 500)
        return raw_env

    if root is not None:
        root.mkdir(parents=True, exist_ok=True)
        key_path = root / _SECRET_KEY_FILENAME
        if key_path.exists():
            existing = key_path.read_bytes().strip()
            if len(existing) >= 32:
                return existing
        generated = secrets.token_hex(32).encode("ascii")
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        fd = os.open(str(key_path), flags, 0o600)
        try:
            os.write(fd, generated)
        finally:
            os.close(fd)
        try:
            os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
        return generated

    return secrets.token_bytes(32)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS share_links (
    link_id TEXT PRIMARY KEY,
    resource_kind TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    snapshot_hash TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    ttl_seconds INTEGER NOT NULL,
    watermark_label TEXT,
    read_only INTEGER NOT NULL DEFAULT 1 CHECK(read_only = 1),
    revoked_at REAL,
    revoked_by TEXT,
    revoke_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_share_links_creator ON share_links(created_by, created_at DESC);
CREATE TABLE IF NOT EXISTS share_link_audit_hits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    link_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    accessed_at REAL NOT NULL,
    actor_id TEXT,
    viewer_ip TEXT,
    user_agent_hash TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_share_hits_link ON share_link_audit_hits(link_id, id DESC);
"""


class ShareLinkStore:
    """SQLite-backed HMAC-SHA256 expiring read-only share snapshot link store."""

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        signing_secret: str | bytes | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._lock = threading.RLock()
        self._clock = clock
        self._root = Path(root) if root is not None else None
        if self._root is not None:
            self._root.mkdir(parents=True, exist_ok=True)
            self._db_path: str = str(self._root / "share_links.sqlite3")
            self._memory_conn: sqlite3.Connection | None = None
        else:
            self._db_path = ":memory:"
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)

        self._signing_key = _load_or_create_signing_key(self._root, signing_secret)
        with self._db(write=True) as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _db(self, *, write: bool = False):
        with self._lock:
            try:
                if self._memory_conn is not None:
                    conn = self._memory_conn
                    conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                    try:
                        yield conn
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
                else:
                    with closing(sqlite3.connect(self._db_path, timeout=15.0)) as conn:
                        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                        try:
                            yield conn
                            conn.commit()
                        except Exception:
                            conn.rollback()
                            raise
            except ShareLinkError:
                raise
            except (sqlite3.Error, OSError) as exc:
                log.error("share_link_store_failed", error_type=type(exc).__name__)
                raise ShareLinkError(
                    "只读分享存储暂时不可用", "share_link_store_unavailable", 503
                ) from exc

    def _sign_payload(self, encoded_payload: str) -> str:
        signing_input = f"{TOKEN_VERSION}.{encoded_payload}".encode("ascii")
        digest = hmac.new(self._signing_key, signing_input, hashlib.sha256).digest()
        return _b64url_encode(digest)

    def _record_hit(
        self,
        conn: sqlite3.Connection,
        *,
        link_id: str,
        outcome: str,
        ts: float,
        actor_id: str | None = None,
        viewer_ip: str | None = None,
        user_agent: str | None = None,
        detail: str | None = None,
    ) -> None:
        clean_actor = _clean_short_str(actor_id, field="actor_id", required=False) or None
        clean_ip = (
            _clean_short_str(viewer_ip, field="viewer_ip", max_len=64, required=False) or None
        )
        ua_hash = _hash_user_agent(user_agent)
        clean_detail = _clean_short_str(detail, field="detail", max_len=240, required=False) or None
        conn.execute(
            """
            INSERT INTO share_link_audit_hits
                (link_id, outcome, accessed_at, actor_id, viewer_ip, user_agent_hash, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (link_id, outcome, ts, clean_actor, clean_ip, ua_hash, clean_detail),
        )

    def create_link(
        self,
        *,
        resource_kind: str,
        resource_id: str,
        snapshot: dict[str, Any],
        created_by: str,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        watermark_label: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Freeze a read-only snapshot and issue an HMAC-SHA256 signed expiring token."""
        clean_kind = _clean_short_str(resource_kind, field="resource_kind", max_len=64)
        clean_resource_id = _clean_short_str(resource_id, field="resource_id", max_len=128)
        clean_creator = _clean_short_str(created_by, field="created_by", max_len=128)
        if not isinstance(snapshot, dict):
            raise ShareLinkError("snapshot 必须为 JSON 对象", "share_link_invalid", 400)
        if (
            type(ttl_seconds) is not int
            or ttl_seconds < MIN_TTL_SECONDS
            or ttl_seconds > MAX_TTL_SECONDS
        ):
            raise ShareLinkError(
                f"ttl_seconds 必须在 {MIN_TTL_SECONDS} 至 {MAX_TTL_SECONDS} 秒之间",
                "share_link_invalid_ttl",
                400,
            )
        clean_watermark = (
            _clean_short_str(
                watermark_label,
                field="watermark_label",
                max_len=MAX_WATERMARK_LEN,
                required=False,
            )
            or None
        )

        frozen_snapshot = deepcopy(snapshot)
        snapshot_bytes = _canonical_json_bytes(frozen_snapshot)
        snapshot_hash = hashlib.sha256(snapshot_bytes).hexdigest()

        created_ts = float(now if now is not None else self._clock())
        expires_ts = created_ts + float(ttl_seconds)
        link_id = f"sh_{secrets.token_hex(12)}"

        token_payload: dict[str, Any] = {
            "v": 1,
            "id": link_id,
            "kind": clean_kind,
            "rid": clean_resource_id,
            "exp": int(expires_ts),
            "ro": True,
            "snap": snapshot_hash[:32],
        }
        if clean_watermark:
            token_payload["wm"] = clean_watermark

        encoded_payload = _b64url_encode(_canonical_json_bytes(token_payload))
        signature = self._sign_payload(encoded_payload)
        token = f"{TOKEN_VERSION}.{encoded_payload}.{signature}"

        with self._db(write=True) as conn:
            conn.execute(
                """
                INSERT INTO share_links (
                    link_id, resource_kind, resource_id, snapshot_hash, snapshot_json,
                    created_by, created_at, expires_at, ttl_seconds, watermark_label, read_only
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    link_id,
                    clean_kind,
                    clean_resource_id,
                    snapshot_hash,
                    snapshot_bytes.decode("utf-8"),
                    clean_creator,
                    created_ts,
                    expires_ts,
                    ttl_seconds,
                    clean_watermark,
                ),
            )
            self._record_hit(
                conn,
                link_id=link_id,
                outcome="created",
                ts=created_ts,
                actor_id=clean_creator,
                detail=f"{clean_kind}:{clean_resource_id}",
            )

        log.info(
            "share_link_created",
            link_id=link_id,
            resource_kind=clean_kind,
            ttl_seconds=ttl_seconds,
            has_watermark=bool(clean_watermark),
        )
        return {
            "link_id": link_id,
            "token": token,
            "share_path": f"/share/{token}",
            "resource_kind": clean_kind,
            "resource_id": clean_resource_id,
            "read_only": True,
            "watermark_label": clean_watermark,
            "snapshot_hash": snapshot_hash,
            "created_by": clean_creator,
            "created_at": _iso_from_ts(created_ts),
            "expires_at": _iso_from_ts(expires_ts),
            "ttl_seconds": ttl_seconds,
        }

    def verify_link(
        self,
        token: str,
        *,
        viewer_ip: str | None = None,
        user_agent: str | None = None,
        actor_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Verify token HMAC signature, expiry, revocation, and snapshot integrity; audit every attempt."""
        ts = float(now if now is not None else self._clock())
        if not isinstance(token, str) or not token.strip():
            raise ShareLinkError("缺少分享令牌", "share_link_invalid", 400)

        parts = token.strip().split(".")
        if len(parts) != 3 or parts[0] != TOKEN_VERSION:
            raise ShareLinkError("分享令牌格式无效", "share_link_invalid", 400)

        _, encoded_payload, supplied_sig = parts
        expected_sig = self._sign_payload(encoded_payload)
        raw_payload: dict[str, Any] | None = None
        claimed_link_id = "unknown"
        try:
            decoded = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
            if isinstance(decoded, dict):
                raw_payload = decoded
                if isinstance(decoded.get("id"), str) and decoded["id"].strip():
                    claimed_link_id = decoded["id"].strip()[:64]
        except (ShareLinkError, UnicodeDecodeError, json.JSONDecodeError):
            raw_payload = None

        if not hmac.compare_digest(supplied_sig, expected_sig):
            with self._db(write=True) as conn:
                self._record_hit(
                    conn,
                    link_id=claimed_link_id,
                    outcome="invalid_signature",
                    ts=ts,
                    actor_id=actor_id,
                    viewer_ip=viewer_ip,
                    user_agent=user_agent,
                )
            log.warning("share_link_signature_rejected", link_id=claimed_link_id)
            raise ShareLinkError("分享链接签名校验失败", "share_link_signature_invalid", 403)

        if not isinstance(raw_payload, dict) or raw_payload.get("ro") is not True:
            raise ShareLinkError("分享令牌载荷无效", "share_link_invalid", 400)

        link_id = _clean_short_str(raw_payload.get("id"), field="id", max_len=64)
        token_exp = raw_payload.get("exp")
        if type(token_exp) is not int:
            raise ShareLinkError("分享令牌过期时间无效", "share_link_invalid", 400)

        rejection: ShareLinkError | None = None
        verified_result: dict[str, Any] | None = None

        with self._db(write=True) as conn:
            row = conn.execute(
                """
                SELECT
                    link_id, resource_kind, resource_id, snapshot_hash, snapshot_json,
                    created_by, created_at, expires_at, ttl_seconds, watermark_label,
                    read_only, revoked_at, revoked_by
                FROM share_links
                WHERE link_id = ?
                """,
                (link_id,),
            ).fetchone()

            if row is None:
                self._record_hit(
                    conn,
                    link_id=link_id,
                    outcome="not_found",
                    ts=ts,
                    actor_id=actor_id,
                    viewer_ip=viewer_ip,
                    user_agent=user_agent,
                )
                rejection = ShareLinkError("分享链接不存在", "share_link_not_found", 404)
            else:
                (
                    db_link_id,
                    resource_kind,
                    resource_id,
                    snapshot_hash,
                    snapshot_json,
                    created_by,
                    created_at,
                    expires_at,
                    ttl_seconds,
                    watermark_label,
                    read_only,
                    revoked_at,
                    _revoked_by,
                ) = row

                if revoked_at is not None:
                    self._record_hit(
                        conn,
                        link_id=db_link_id,
                        outcome="revoked",
                        ts=ts,
                        actor_id=actor_id,
                        viewer_ip=viewer_ip,
                        user_agent=user_agent,
                    )
                    rejection = ShareLinkError("该分享链接已被撤销", "share_link_revoked", 403)
                elif ts >= float(expires_at) or ts >= float(token_exp):
                    self._record_hit(
                        conn,
                        link_id=db_link_id,
                        outcome="expired",
                        ts=ts,
                        actor_id=actor_id,
                        viewer_ip=viewer_ip,
                        user_agent=user_agent,
                    )
                    rejection = ShareLinkError("该分享链接已过期", "share_link_expired", 410)
                else:
                    actual_hash = hashlib.sha256(snapshot_json.encode()).hexdigest()
                    if (
                        read_only != 1
                        or actual_hash != snapshot_hash
                        or raw_payload.get("snap") != snapshot_hash[:32]
                        or raw_payload.get("kind") != resource_kind
                        or raw_payload.get("rid") != resource_id
                    ):
                        self._record_hit(
                            conn,
                            link_id=db_link_id,
                            outcome="integrity_mismatch",
                            ts=ts,
                            actor_id=actor_id,
                            viewer_ip=viewer_ip,
                            user_agent=user_agent,
                        )
                        rejection = ShareLinkError(
                            "分享快照完整性校验失败", "share_link_integrity_error", 409
                        )
                    else:
                        self._record_hit(
                            conn,
                            link_id=db_link_id,
                            outcome="allowed",
                            ts=ts,
                            actor_id=actor_id,
                            viewer_ip=viewer_ip,
                            user_agent=user_agent,
                        )
                        verified_result = {
                            "link_id": db_link_id,
                            "resource_kind": resource_kind,
                            "resource_id": resource_id,
                            "read_only": True,
                            "watermark_label": watermark_label,
                            "viewer_watermark": {
                                "label": watermark_label or f"只读分享 · {created_by}",
                                "created_by": created_by,
                                "link_id": db_link_id,
                                "read_only": True,
                                "verified_at": _iso_from_ts(ts),
                                "expires_at": _iso_from_ts(float(expires_at)),
                            },
                            "snapshot": json.loads(snapshot_json),
                            "snapshot_hash": snapshot_hash,
                            "created_by": created_by,
                            "created_at": _iso_from_ts(float(created_at)),
                            "expires_at": _iso_from_ts(float(expires_at)),
                            "ttl_seconds": int(ttl_seconds),
                        }

        if rejection is not None:
            raise rejection
        assert verified_result is not None
        return verified_result

    def revoke_link(
        self,
        link_id: str,
        *,
        revoked_by: str,
        reason: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Revoke an active share link immediately and record the revocation audit entry."""
        clean_id = _clean_short_str(link_id, field="link_id", max_len=64)
        clean_actor = _clean_short_str(revoked_by, field="revoked_by", max_len=128)
        clean_reason = _clean_short_str(reason, field="reason", max_len=240, required=False) or None
        ts = float(now if now is not None else self._clock())

        with self._db(write=True) as conn:
            row = conn.execute(
                "SELECT link_id, resource_kind, resource_id, revoked_at FROM share_links WHERE link_id = ?",
                (clean_id,),
            ).fetchone()
            if row is None:
                raise ShareLinkError("分享链接不存在", "share_link_not_found", 404)
            already_revoked = row[3] is not None
            if not already_revoked:
                conn.execute(
                    """
                    UPDATE share_links
                    SET revoked_at = ?, revoked_by = ?, revoke_reason = ?
                    WHERE link_id = ?
                    """,
                    (ts, clean_actor, clean_reason, clean_id),
                )
            self._record_hit(
                conn,
                link_id=clean_id,
                outcome="revoked_by_actor",
                ts=ts,
                actor_id=clean_actor,
                detail=clean_reason or ("already_revoked" if already_revoked else "revoked"),
            )

        log.info("share_link_revoked", link_id=clean_id, already_revoked=already_revoked)
        return {
            "link_id": clean_id,
            "resource_kind": row[1],
            "resource_id": row[2],
            "revoked": True,
            "revoked_at": _iso_from_ts(float(row[3]) if already_revoked else ts),
            "revoked_by": clean_actor,
            "already_revoked": already_revoked,
        }

    def _row_to_meta(self, row: tuple[Any, ...], *, now_ts: float) -> dict[str, Any]:
        (
            link_id,
            resource_kind,
            resource_id,
            snapshot_hash,
            created_by,
            created_at,
            expires_at,
            ttl_seconds,
            watermark_label,
            read_only,
            revoked_at,
            revoked_by,
            revoke_reason,
        ) = row
        is_revoked = revoked_at is not None
        is_expired = now_ts >= float(expires_at)
        status = "revoked" if is_revoked else ("expired" if is_expired else "active")
        return {
            "link_id": str(link_id),
            "resource_kind": str(resource_kind),
            "resource_id": str(resource_id),
            "snapshot_hash": str(snapshot_hash),
            "created_by": str(created_by),
            "created_at": _iso_from_ts(float(created_at)),
            "expires_at": _iso_from_ts(float(expires_at)),
            "ttl_seconds": int(ttl_seconds),
            "watermark_label": watermark_label,
            "read_only": bool(read_only),
            "revoked": is_revoked,
            "revoked_at": _iso_from_ts(float(revoked_at)) if revoked_at is not None else None,
            "revoked_by": revoked_by,
            "revoke_reason": revoke_reason,
            "expired": is_expired,
            "status": status,
        }

    def get_link_meta(self, link_id: str, *, now: float | None = None) -> dict[str, Any]:
        """Return non-secret metadata for a single share link, raising 404 if absent."""
        clean_id = _clean_short_str(link_id, field="link_id", max_len=64)
        now_ts = float(now if now is not None else self._clock())
        with self._db(write=False) as conn:
            row = conn.execute(
                """
                SELECT
                    link_id, resource_kind, resource_id, snapshot_hash,
                    created_by, created_at, expires_at, ttl_seconds,
                    watermark_label, read_only, revoked_at, revoked_by, revoke_reason
                FROM share_links
                WHERE link_id = ?
                """,
                (clean_id,),
            ).fetchone()
        if row is None:
            raise ShareLinkError("分享链接不存在", "share_link_not_found", 404)
        return self._row_to_meta(row, now_ts=now_ts)

    def list_links(
        self,
        *,
        created_by: str | None = None,
        resource_kind: str | None = None,
        resource_id: str | None = None,
        include_revoked: bool = True,
        include_expired: bool = True,
        limit: int = 100,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """List share link metadata newest-first without exposing raw tokens or secrets."""
        bounded = max(1, min(int(limit), 500))
        now_ts = float(now if now is not None else self._clock())
        clauses: list[str] = []
        params: list[Any] = []
        if created_by is not None:
            clauses.append("created_by = ?")
            params.append(_clean_short_str(created_by, field="created_by", max_len=128))
        if resource_kind is not None:
            clauses.append("resource_kind = ?")
            params.append(_clean_short_str(resource_kind, field="resource_kind", max_len=64))
        if resource_id is not None:
            clauses.append("resource_id = ?")
            params.append(_clean_short_str(resource_id, field="resource_id", max_len=128))
        if not include_revoked:
            clauses.append("revoked_at IS NULL")
        if not include_expired:
            clauses.append("expires_at > ?")
            params.append(now_ts)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(bounded)
        with self._db(write=False) as conn:
            rows = conn.execute(
                f"""
                SELECT
                    link_id, resource_kind, resource_id, snapshot_hash,
                    created_by, created_at, expires_at, ttl_seconds,
                    watermark_label, read_only, revoked_at, revoked_by, revoke_reason
                FROM share_links
                {where_sql}
                ORDER BY created_at DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [self._row_to_meta(row, now_ts=now_ts) for row in rows]

    def revoke_links_for_creators(
        self,
        creators: Iterable[str],
        *,
        revoked_by: str,
        reason: str = "account_offboarded",
        now: float | None = None,
    ) -> dict[str, Any]:
        """Atomically revoke every active share link owned by any creator id in ``creators``."""
        clean_creators: list[str] = []
        for raw in creators:
            if isinstance(raw, str) and raw.strip():
                cleaned = _clean_short_str(raw, field="created_by", max_len=128)
                if cleaned not in clean_creators:
                    clean_creators.append(cleaned)
        if not clean_creators:
            return {"revoked_count": 0, "revoked_link_ids": []}
        clean_actor = _clean_short_str(revoked_by, field="revoked_by", max_len=128)
        clean_reason = (
            _clean_short_str(reason, field="reason", max_len=240, required=False)
            or "account_offboarded"
        )
        ts = float(now if now is not None else self._clock())
        placeholders = ",".join("?" for _ in clean_creators)
        revoked_ids: list[str] = []
        with self._db(write=True) as conn:
            rows = conn.execute(
                f"""
                SELECT link_id
                FROM share_links
                WHERE created_by IN ({placeholders}) AND revoked_at IS NULL
                """,
                tuple(clean_creators),
            ).fetchall()
            for (link_id,) in rows:
                conn.execute(
                    """
                    UPDATE share_links
                    SET revoked_at = ?, revoked_by = ?, revoke_reason = ?
                    WHERE link_id = ? AND revoked_at IS NULL
                    """,
                    (ts, clean_actor, clean_reason, link_id),
                )
                self._record_hit(
                    conn,
                    link_id=str(link_id),
                    outcome="revoked_by_offboard",
                    ts=ts,
                    actor_id=clean_actor,
                    detail=clean_reason,
                )
                revoked_ids.append(str(link_id))
        if revoked_ids:
            log.info(
                "share_links_bulk_revoked",
                count=len(revoked_ids),
                revoked_by=clean_actor,
            )
        return {
            "revoked_count": len(revoked_ids),
            "revoked_link_ids": revoked_ids,
        }

    def list_audit_hits(
        self,
        link_id: str | None = None,
        *,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Return newest-first access and lifecycle audit hits for a link or the entire store."""
        bounded = max(1, min(int(limit), 500))
        with self._db(write=False) as conn:
            if link_id is not None:
                clean_id = _clean_short_str(link_id, field="link_id", max_len=64)
                rows = conn.execute(
                    """
                    SELECT link_id, outcome, accessed_at, actor_id, viewer_ip, user_agent_hash, detail
                    FROM share_link_audit_hits
                    WHERE link_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (clean_id, bounded),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT link_id, outcome, accessed_at, actor_id, viewer_ip, user_agent_hash, detail
                    FROM share_link_audit_hits
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (bounded,),
                ).fetchall()
        return [
            ShareLinkAuditHit(
                link_id=r[0],
                outcome=r[1],
                accessed_at=_iso_from_ts(float(r[2])),
                actor_id=r[3],
                viewer_ip=r[4],
                user_agent_hash=r[5],
                detail=r[6],
            ).to_dict()
            for r in rows
        ]
