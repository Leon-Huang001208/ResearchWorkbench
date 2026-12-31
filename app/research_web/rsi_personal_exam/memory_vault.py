"""Confirmed & Revocable Personal Memory Vault with derivation revocation propagation.

Covers RSI-600 Q45, Q139, Q144, Q235, Q249, Q589:
- Strict ``origin_type`` tagging: ``user_verbatim``, ``ai_inference``, ``fact``,
  ``method``, ``experiment``, ``failure``.
- Strict confirmation lifecycle: ``pending_user_confirm``, ``confirmed``,
  ``rejected``, ``revoked``.
- Q45/Q589 invariants:
  - Unconfirmed ``ai_inference`` is NEVER returned by ``active_memories`` or allowed
    into downstream derivations.
  - ``revoke_memory`` marks the memory permanently revoked, writes an immutable
    revocation tombstone, automatically propagates ``revocation_required`` /
    ``invalidated`` status to ALL downstream ``memory_derivations``, blocks
    re-citation, and NEVER resurrects revoked memory on version rollback (Q144).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterable
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

DB_FILENAME = "rsi_personal_exam.sqlite3"

ORIGIN_TYPES: tuple[str, ...] = (
    "user_verbatim",
    "ai_inference",
    "fact",
    "method",
    "experiment",
    "failure",
)
CONFIRMATION_STATUSES: tuple[str, ...] = (
    "pending_user_confirm",
    "confirmed",
    "rejected",
    "revoked",
)
DERIVATION_ARTIFACT_TYPES: tuple[str, ...] = (
    "summary",
    "report",
    "rule",
    "playbook",
    "prompt_context",
)
DERIVATION_STATUSES: tuple[str, ...] = (
    "active",
    "revocation_required",
    "invalidated",
)

_ORIGIN_SET = frozenset(ORIGIN_TYPES)
_STATUS_SET = frozenset(CONFIRMATION_STATUSES)
_ARTIFACT_TYPE_SET = frozenset(DERIVATION_ARTIFACT_TYPES)
_MAX_TITLE_LEN = 240
_MAX_CONTENT_LEN = 8000
_MAX_REASON_LEN = 1000


class MemoryVaultError(Exception):
    """Domain error for Personal Memory Vault operations."""

    def __init__(self, message: str, code: str = "memory_vault_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _require_str(value: Any, field: str, *, max_len: int = 256) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MemoryVaultError(f"{field} 不能为空", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise MemoryVaultError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _clean_optional_str(value: Any, field: str, *, max_len: int = 1000) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise MemoryVaultError(f"{field} 必须为字符串", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise MemoryVaultError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _clean_tags(tags: Iterable[Any] | None) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, (str, bytes)) or not isinstance(tags, Iterable):
        raise MemoryVaultError("tags 必须为字符串列表", "invalid_tags", 400)
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        if not isinstance(raw, str):
            raise MemoryVaultError("tags 项必须为字符串", "invalid_tags", 400)
        cleaned = raw.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned[:64])
    return out[:50]


def _db_path(store: object) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise MemoryVaultError("存储根目录未配置", "store_unconfigured", 500)
    return Path(root) / DB_FILENAME


def _open_db(store: object) -> sqlite3.Connection:
    path = _db_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS memory_items (
            memory_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            origin_type TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            source_ref TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            confirmation_status TEXT NOT NULL DEFAULT 'pending_user_confirm',
            version INTEGER NOT NULL DEFAULT 1,
            confirmed_at TEXT,
            revoked_at TEXT,
            revocation_reason TEXT NOT NULL DEFAULT '',
            permanently_revoked INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_memory_items_owner_status
            ON memory_items(owner, confirmation_status, origin_type);

        CREATE TABLE IF NOT EXISTS memory_versions (
            version_id TEXT PRIMARY KEY,
            memory_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            version INTEGER NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            confirmation_status TEXT NOT NULL,
            change_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_memory_versions_item
            ON memory_versions(owner, memory_id, version);

        CREATE TABLE IF NOT EXISTS memory_derivations (
            derivation_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            memory_id TEXT NOT NULL,
            artifact_type TEXT NOT NULL,
            artifact_id TEXT NOT NULL,
            artifact_title TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            invalidated_at TEXT,
            invalidation_reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_memory_derivations_memory
            ON memory_derivations(owner, memory_id, status);

        CREATE TABLE IF NOT EXISTS memory_revocation_tombstones (
            memory_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            revoked_at TEXT NOT NULL,
            reason TEXT NOT NULL,
            propagated_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_memory_tombstones_owner
            ON memory_revocation_tombstones(owner, memory_id);
        """)
    return conn


def _serialize_derivation(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "derivation_id": str(row["derivation_id"]),
        "owner": str(row["owner"]),
        "memory_id": str(row["memory_id"]),
        "artifact_type": str(row["artifact_type"]),
        "artifact_id": str(row["artifact_id"]),
        "artifact_title": str(row["artifact_title"]),
        "status": str(row["status"]),
        "invalidated_at": row["invalidated_at"],
        "invalidation_reason": str(row["invalidation_reason"]),
        "created_at": str(row["created_at"]),
    }


def _serialize_memory(
    row: sqlite3.Row, derivations: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    derived_list = derivations if derivations is not None else []
    revocation_required_count = sum(
        1 for d in derived_list if d["status"] in {"revocation_required", "invalidated"}
    )
    active_derivation_count = sum(1 for d in derived_list if d["status"] == "active")
    return {
        "memory_id": str(row["memory_id"]),
        "owner": str(row["owner"]),
        "origin_type": str(row["origin_type"]),
        "title": str(row["title"]),
        "content": str(row["content"]),
        "source_ref": str(row["source_ref"]),
        "tags": json.loads(row["tags_json"]),
        "confirmation_status": str(row["confirmation_status"]),
        "active_for_injection": (
            str(row["confirmation_status"]) == "confirmed" and not bool(row["permanently_revoked"])
        ),
        "permanently_revoked": bool(row["permanently_revoked"]),
        "version": int(row["version"]),
        "confirmed_at": row["confirmed_at"],
        "revoked_at": row["revoked_at"],
        "revocation_reason": str(row["revocation_reason"]),
        "derivations": derived_list,
        "derivation_count": len(derived_list),
        "active_derivation_count": active_derivation_count,
        "revocation_required_count": revocation_required_count,
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _fetch_derivations_map(
    conn: sqlite3.Connection, owner: str, memory_ids: list[str]
) -> dict[str, list[dict[str, Any]]]:
    if not memory_ids:
        return {}
    placeholders = ",".join("?" for _ in memory_ids)
    rows = conn.execute(
        f"""
        SELECT * FROM memory_derivations
        WHERE owner = ? AND memory_id IN ({placeholders})
        ORDER BY created_at ASC
        """,
        [owner, *memory_ids],
    ).fetchall()
    grouped: dict[str, list[dict[str, Any]]] = {mid: [] for mid in memory_ids}
    for row in rows:
        grouped.setdefault(str(row["memory_id"]), []).append(_serialize_derivation(row))
    return grouped


def _is_tombstoned(conn: sqlite3.Connection, owner: str, memory_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM memory_revocation_tombstones WHERE owner = ? AND memory_id = ?",
        (owner, memory_id),
    ).fetchone()
    return row is not None


def create_memory_item(
    store: object,
    *,
    owner: str,
    origin_type: str,
    title: str,
    content: str,
    source_ref: str = "",
    tags: Iterable[str] | None = None,
    user_confirmed: bool = False,
) -> dict[str, Any]:
    """Create a personal memory item.

    Q45 invariant: ``ai_inference`` ALWAYS starts as ``pending_user_confirm``
    regardless of ``user_confirmed`` and requires explicit user confirmation.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_origin = _require_str(origin_type, "origin_type", max_len=64)
    if clean_origin not in _ORIGIN_SET:
        raise MemoryVaultError(
            f"不支持的记忆来源类型: {clean_origin}，可选: {', '.join(ORIGIN_TYPES)}",
            "invalid_origin_type",
            400,
        )
    clean_title = _require_str(title, "title", max_len=_MAX_TITLE_LEN)
    clean_content = _require_str(content, "content", max_len=_MAX_CONTENT_LEN)
    clean_source = _clean_optional_str(source_ref, "source_ref", max_len=512)
    clean_tags = _clean_tags(tags)

    # Strict Q45 guard: AI inference can never bypass user confirmation on creation.
    if clean_origin == "ai_inference":
        status = "pending_user_confirm"
    else:
        status = "confirmed" if bool(user_confirmed) else "pending_user_confirm"

    now = _utc_now_iso()
    confirmed_at = now if status == "confirmed" else None
    memory_id = f"mem_{uuid4().hex[:12]}"
    version_id = f"memv_{uuid4().hex[:12]}"

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO memory_items (
                        memory_id, owner, origin_type, title, content, source_ref,
                        tags_json, confirmation_status, version, confirmed_at,
                        revoked_at, revocation_reason, permanently_revoked,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, NULL, '', 0, ?, ?)
                    """,
                    (
                        memory_id,
                        clean_owner,
                        clean_origin,
                        clean_title,
                        clean_content,
                        clean_source,
                        _canonical_json(clean_tags),
                        status,
                        confirmed_at,
                        now,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO memory_versions (
                        version_id, memory_id, owner, version, title, content,
                        confirmation_status, change_note, created_at
                    ) VALUES (?, ?, ?, 1, ?, ?, ?, 'initial', ?)
                    """,
                    (
                        version_id,
                        memory_id,
                        clean_owner,
                        clean_title,
                        clean_content,
                        status,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                    (memory_id, clean_owner),
                ).fetchone()
            logger.info(
                "memory_item_created",
                extra={
                    "owner": clean_owner,
                    "memory_id": memory_id,
                    "origin_type": clean_origin,
                    "status": status,
                },
            )
            return _serialize_memory(row, [])
        finally:
            conn.close()


def update_memory_item(
    store: object,
    *,
    owner: str,
    memory_id: str,
    title: str | None = None,
    content: str | None = None,
    change_note: str = "",
) -> dict[str, Any]:
    """Update a non-revoked memory item and append a version snapshot."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_id = _require_str(memory_id, "memory_id", max_len=64)
    clean_note = _clean_optional_str(change_note, "change_note", max_len=_MAX_REASON_LEN)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            row = conn.execute(
                "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                (clean_id, clean_owner),
            ).fetchone()
            if row is None:
                raise MemoryVaultError("记忆条目不存在或无权访问", "memory_not_found", 404)
            if (
                bool(row["permanently_revoked"])
                or str(row["confirmation_status"]) == "revoked"
                or _is_tombstoned(conn, clean_owner, clean_id)
            ):
                raise MemoryVaultError(
                    "已撤销记忆不可修改或重新激活",
                    "memory_revoked_immutable",
                    409,
                )

            new_title = (
                _require_str(title, "title", max_len=_MAX_TITLE_LEN)
                if title is not None
                else str(row["title"])
            )
            new_content = (
                _require_str(content, "content", max_len=_MAX_CONTENT_LEN)
                if content is not None
                else str(row["content"])
            )
            next_version = int(row["version"]) + 1
            now = _utc_now_iso()
            version_id = f"memv_{uuid4().hex[:12]}"

            with conn:
                conn.execute(
                    """
                    UPDATE memory_items
                    SET title = ?, content = ?, version = ?, updated_at = ?
                    WHERE memory_id = ? AND owner = ?
                    """,
                    (new_title, new_content, next_version, now, clean_id, clean_owner),
                )
                conn.execute(
                    """
                    INSERT INTO memory_versions (
                        version_id, memory_id, owner, version, title, content,
                        confirmation_status, change_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        clean_id,
                        clean_owner,
                        next_version,
                        new_title,
                        new_content,
                        str(row["confirmation_status"]),
                        clean_note or f"edit v{next_version}",
                        now,
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                    (clean_id, clean_owner),
                ).fetchone()
            derivations = _fetch_derivations_map(conn, clean_owner, [clean_id]).get(clean_id, [])
            return _serialize_memory(updated, derivations)
        finally:
            conn.close()


def confirm_memory(store: object, *, owner: str, memory_id: str, note: str = "") -> dict[str, Any]:
    """Explicitly confirm a pending/rejected memory item (never allowed if revoked)."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_id = _require_str(memory_id, "memory_id", max_len=64)
    clean_note = _clean_optional_str(note, "note", max_len=_MAX_REASON_LEN)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            row = conn.execute(
                "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                (clean_id, clean_owner),
            ).fetchone()
            if row is None:
                raise MemoryVaultError("记忆条目不存在或无权访问", "memory_not_found", 404)
            if (
                bool(row["permanently_revoked"])
                or str(row["confirmation_status"]) == "revoked"
                or _is_tombstoned(conn, clean_owner, clean_id)
            ):
                raise MemoryVaultError(
                    "已撤销的记忆已被永久锁定，禁止再次确认或恢复",
                    "memory_revoked_immutable",
                    409,
                )
            now = _utc_now_iso()
            next_version = int(row["version"]) + 1
            version_id = f"memv_{uuid4().hex[:12]}"
            with conn:
                conn.execute(
                    """
                    UPDATE memory_items
                    SET confirmation_status = 'confirmed',
                        confirmed_at = ?,
                        version = ?,
                        updated_at = ?
                    WHERE memory_id = ? AND owner = ?
                    """,
                    (now, next_version, now, clean_id, clean_owner),
                )
                conn.execute(
                    """
                    INSERT INTO memory_versions (
                        version_id, memory_id, owner, version, title, content,
                        confirmation_status, change_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'confirmed', ?, ?)
                    """,
                    (
                        version_id,
                        clean_id,
                        clean_owner,
                        next_version,
                        str(row["title"]),
                        str(row["content"]),
                        clean_note or "user_confirmed",
                        now,
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                    (clean_id, clean_owner),
                ).fetchone()
            derivations = _fetch_derivations_map(conn, clean_owner, [clean_id]).get(clean_id, [])
            logger.info("memory_confirmed", extra={"owner": clean_owner, "memory_id": clean_id})
            return _serialize_memory(updated, derivations)
        finally:
            conn.close()


def reject_memory(store: object, *, owner: str, memory_id: str, reason: str = "") -> dict[str, Any]:
    """Mark a pending memory item as rejected."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_id = _require_str(memory_id, "memory_id", max_len=64)
    clean_reason = _clean_optional_str(reason, "reason", max_len=_MAX_REASON_LEN)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            row = conn.execute(
                "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                (clean_id, clean_owner),
            ).fetchone()
            if row is None:
                raise MemoryVaultError("记忆条目不存在或无权访问", "memory_not_found", 404)
            if bool(row["permanently_revoked"]) or str(row["confirmation_status"]) == "revoked":
                raise MemoryVaultError("已撤销的记忆状态不可更改", "memory_revoked_immutable", 409)
            now = _utc_now_iso()
            next_version = int(row["version"]) + 1
            version_id = f"memv_{uuid4().hex[:12]}"
            with conn:
                conn.execute(
                    """
                    UPDATE memory_items
                    SET confirmation_status = 'rejected', version = ?, updated_at = ?
                    WHERE memory_id = ? AND owner = ?
                    """,
                    (next_version, now, clean_id, clean_owner),
                )
                conn.execute(
                    """
                    INSERT INTO memory_versions (
                        version_id, memory_id, owner, version, title, content,
                        confirmation_status, change_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'rejected', ?, ?)
                    """,
                    (
                        version_id,
                        clean_id,
                        clean_owner,
                        next_version,
                        str(row["title"]),
                        str(row["content"]),
                        clean_reason or "user_rejected",
                        now,
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                    (clean_id, clean_owner),
                ).fetchone()
            derivations = _fetch_derivations_map(conn, clean_owner, [clean_id]).get(clean_id, [])
            return _serialize_memory(updated, derivations)
        finally:
            conn.close()


def register_memory_derivation(
    store: object,
    *,
    owner: str,
    memory_id: str,
    artifact_type: str,
    artifact_id: str,
    artifact_title: str = "",
) -> dict[str, Any]:
    """Record a downstream summary/report/rule derived from a confirmed memory item.

    Blocks citation of revoked or unconfirmed memory items.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_id = _require_str(memory_id, "memory_id", max_len=64)
    clean_type = _require_str(artifact_type, "artifact_type", max_len=64)
    if clean_type not in _ARTIFACT_TYPE_SET:
        raise MemoryVaultError(
            f"不支持的衍生产物类型: {clean_type}，可选: {', '.join(DERIVATION_ARTIFACT_TYPES)}",
            "invalid_artifact_type",
            400,
        )
    clean_artifact_id = _require_str(artifact_id, "artifact_id", max_len=128)
    clean_artifact_title = _clean_optional_str(
        artifact_title, "artifact_title", max_len=_MAX_TITLE_LEN
    )

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            row = conn.execute(
                "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                (clean_id, clean_owner),
            ).fetchone()
            if row is None:
                raise MemoryVaultError("记忆条目不存在或无权访问", "memory_not_found", 404)
            if (
                bool(row["permanently_revoked"])
                or str(row["confirmation_status"]) == "revoked"
                or _is_tombstoned(conn, clean_owner, clean_id)
            ):
                logger.warning(
                    "memory_revoked_citation_blocked",
                    extra={"owner": clean_owner, "memory_id": clean_id},
                )
                raise MemoryVaultError(
                    "该记忆已撤销，严禁重新引用或生成衍生产物",
                    "memory_citation_blocked",
                    409,
                )
            if str(row["confirmation_status"]) != "confirmed":
                raise MemoryVaultError(
                    "未确认记忆禁止注入或派生下游摘要/规则",
                    "memory_unconfirmed_citation_blocked",
                    409,
                )

            derivation_id = f"mder_{uuid4().hex[:12]}"
            now = _utc_now_iso()
            with conn:
                conn.execute(
                    """
                    INSERT INTO memory_derivations (
                        derivation_id, owner, memory_id, artifact_type,
                        artifact_id, artifact_title, status,
                        invalidated_at, invalidation_reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'active', NULL, '', ?)
                    """,
                    (
                        derivation_id,
                        clean_owner,
                        clean_id,
                        clean_type,
                        clean_artifact_id,
                        clean_artifact_title or clean_artifact_id,
                        now,
                    ),
                )
                drow = conn.execute(
                    "SELECT * FROM memory_derivations WHERE derivation_id = ? AND owner = ?",
                    (derivation_id, clean_owner),
                ).fetchone()
            return _serialize_derivation(drow)
        finally:
            conn.close()


def revoke_memory(store: object, *, owner: str, memory_id: str, reason: str) -> dict[str, Any]:
    """Permanently revoke a memory item and propagate revocation to ALL downstream derivations.

    - Writes an immutable revocation tombstone (prevents Q144 resurrection on rollback).
    - Marks all downstream ``memory_derivations`` as ``revocation_required`` (for reports/rules/playbooks)
      or ``invalidated`` (for summaries/prompt contexts), ensuring zero remain ``active``.
    - Blocks any future re-citation.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_id = _require_str(memory_id, "memory_id", max_len=64)
    clean_reason = _require_str(reason, "reason", max_len=_MAX_REASON_LEN)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            row = conn.execute(
                "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                (clean_id, clean_owner),
            ).fetchone()
            if row is None:
                raise MemoryVaultError("记忆条目不存在或无权访问", "memory_not_found", 404)

            now = _utc_now_iso()
            next_version = int(row["version"]) + 1
            version_id = f"memv_{uuid4().hex[:12]}"

            with conn:
                conn.execute(
                    """
                    UPDATE memory_items
                    SET confirmation_status = 'revoked',
                        revoked_at = ?,
                        revocation_reason = ?,
                        permanently_revoked = 1,
                        version = ?,
                        updated_at = ?
                    WHERE memory_id = ? AND owner = ?
                    """,
                    (now, clean_reason, next_version, now, clean_id, clean_owner),
                )
                conn.execute(
                    """
                    INSERT INTO memory_versions (
                        version_id, memory_id, owner, version, title, content,
                        confirmation_status, change_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'revoked', ?, ?)
                    """,
                    (
                        version_id,
                        clean_id,
                        clean_owner,
                        next_version,
                        str(row["title"]),
                        str(row["content"]),
                        f"revoked: {clean_reason}",
                        now,
                    ),
                )

                # Propagate to ALL downstream derivations of this memory item.
                existing_derivations = conn.execute(
                    "SELECT * FROM memory_derivations WHERE owner = ? AND memory_id = ?",
                    (clean_owner, clean_id),
                ).fetchall()
                for drow in existing_derivations:
                    target_status = (
                        "invalidated"
                        if str(drow["artifact_type"]) in {"summary", "prompt_context"}
                        else "revocation_required"
                    )
                    conn.execute(
                        """
                        UPDATE memory_derivations
                        SET status = ?, invalidated_at = ?, invalidation_reason = ?
                        WHERE derivation_id = ? AND owner = ?
                        """,
                        (target_status, now, clean_reason, str(drow["derivation_id"]), clean_owner),
                    )

                conn.execute(
                    """
                    INSERT INTO memory_revocation_tombstones (
                        memory_id, owner, revoked_at, reason, propagated_count
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(memory_id) DO UPDATE SET
                        revoked_at = excluded.revoked_at,
                        reason = excluded.reason,
                        propagated_count = excluded.propagated_count
                    """,
                    (clean_id, clean_owner, now, clean_reason, len(existing_derivations)),
                )

                updated = conn.execute(
                    "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                    (clean_id, clean_owner),
                ).fetchone()

            derivations = _fetch_derivations_map(conn, clean_owner, [clean_id]).get(clean_id, [])
            result = _serialize_memory(updated, derivations)
            result["propagated_derivations"] = derivations
            result["propagated_count"] = len(derivations)
            logger.info(
                "memory_revoked_and_propagated",
                extra={
                    "owner": clean_owner,
                    "memory_id": clean_id,
                    "propagated_count": len(derivations),
                },
            )
            return result
        finally:
            conn.close()


def rollback_memory_version(
    store: object, *, owner: str, memory_id: str, target_version: int
) -> dict[str, Any]:
    """Roll back a memory item's text to an earlier version.

    Q144 invariant: NEVER resurrects a revoked memory item.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_id = _require_str(memory_id, "memory_id", max_len=64)
    if type(target_version) is bool or not isinstance(target_version, int) or target_version < 1:
        raise MemoryVaultError("target_version 必须为正整数", "invalid_version", 400)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            current = conn.execute(
                "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                (clean_id, clean_owner),
            ).fetchone()
            if current is None:
                raise MemoryVaultError("记忆条目不存在或无权访问", "memory_not_found", 404)

            if (
                bool(current["permanently_revoked"])
                or str(current["confirmation_status"]) == "revoked"
                or _is_tombstoned(conn, clean_owner, clean_id)
            ):
                logger.warning(
                    "memory_rollback_resurrection_blocked",
                    extra={
                        "owner": clean_owner,
                        "memory_id": clean_id,
                        "target_version": target_version,
                    },
                )
                raise MemoryVaultError(
                    "已撤销记忆受墓碑保护，版本回滚严禁复活已撤销记忆",
                    "revoked_memory_cannot_resurrect",
                    409,
                )

            snapshot = conn.execute(
                """
                SELECT * FROM memory_versions
                WHERE owner = ? AND memory_id = ? AND version = ?
                """,
                (clean_owner, clean_id, target_version),
            ).fetchone()
            if snapshot is None:
                raise MemoryVaultError("目标历史版本不存在", "version_not_found", 404)

            now = _utc_now_iso()
            next_version = int(current["version"]) + 1
            version_id = f"memv_{uuid4().hex[:12]}"

            with conn:
                conn.execute(
                    """
                    UPDATE memory_items
                    SET title = ?, content = ?, version = ?, updated_at = ?
                    WHERE memory_id = ? AND owner = ?
                    """,
                    (
                        str(snapshot["title"]),
                        str(snapshot["content"]),
                        next_version,
                        now,
                        clean_id,
                        clean_owner,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO memory_versions (
                        version_id, memory_id, owner, version, title, content,
                        confirmation_status, change_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        clean_id,
                        clean_owner,
                        next_version,
                        str(snapshot["title"]),
                        str(snapshot["content"]),
                        str(current["confirmation_status"]),
                        f"rollback to v{target_version}",
                        now,
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM memory_items WHERE memory_id = ? AND owner = ?",
                    (clean_id, clean_owner),
                ).fetchone()
            derivations = _fetch_derivations_map(conn, clean_owner, [clean_id]).get(clean_id, [])
            return _serialize_memory(updated, derivations)
        finally:
            conn.close()


def active_memories(
    store: object,
    *,
    owner: str,
    origin_type: str | None = None,
    tag: str | None = None,
) -> list[dict[str, Any]]:
    """Return ONLY confirmed, non-revoked memories eligible for active preference injection.

    Unconfirmed ``ai_inference``, ``pending_user_confirm``, ``rejected``, and ``revoked``
    items are strictly excluded (Q45/Q589).
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    if origin_type is not None and origin_type not in _ORIGIN_SET:
        raise MemoryVaultError(f"不支持的记忆来源类型: {origin_type}", "invalid_origin_type", 400)

    conn = _open_db(store)
    try:
        sql = """
            SELECT m.* FROM memory_items m
            LEFT JOIN memory_revocation_tombstones t
              ON t.memory_id = m.memory_id AND t.owner = m.owner
            WHERE m.owner = ?
              AND m.confirmation_status = 'confirmed'
              AND m.permanently_revoked = 0
              AND t.memory_id IS NULL
        """
        params: list[Any] = [clean_owner]
        if origin_type is not None:
            sql += " AND m.origin_type = ?"
            params.append(origin_type)
        sql += " ORDER BY m.updated_at DESC"
        rows = conn.execute(sql, params).fetchall()
        ids = [str(r["memory_id"]) for r in rows]
        deriv_map = _fetch_derivations_map(conn, clean_owner, ids)
        items = [_serialize_memory(r, deriv_map.get(str(r["memory_id"]), [])) for r in rows]
        if tag is not None and tag.strip():
            needle = tag.strip()
            items = [item for item in items if needle in item["tags"]]
        return items
    finally:
        conn.close()


def list_memories(
    store: object,
    *,
    owner: str,
    status: str | None = None,
    origin_type: str | None = None,
) -> list[dict[str, Any]]:
    """List all memories for ``owner`` with optional status/origin filters."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    if status is not None and status not in _STATUS_SET:
        raise MemoryVaultError(f"不支持的确认状态: {status}", "invalid_status", 400)
    if origin_type is not None and origin_type not in _ORIGIN_SET:
        raise MemoryVaultError(f"不支持的记忆来源类型: {origin_type}", "invalid_origin_type", 400)

    conn = _open_db(store)
    try:
        sql = "SELECT * FROM memory_items WHERE owner = ?"
        params: list[Any] = [clean_owner]
        if status is not None:
            sql += " AND confirmation_status = ?"
            params.append(status)
        if origin_type is not None:
            sql += " AND origin_type = ?"
            params.append(origin_type)
        sql += " ORDER BY updated_at DESC"
        rows = conn.execute(sql, params).fetchall()
        ids = [str(r["memory_id"]) for r in rows]
        deriv_map = _fetch_derivations_map(conn, clean_owner, ids)
        return [_serialize_memory(r, deriv_map.get(str(r["memory_id"]), [])) for r in rows]
    finally:
        conn.close()


def get_memory_summary(store: object, *, owner: str) -> dict[str, Any]:
    """Return compact tenant-scoped KPI counts for the Personal Memory Vault."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    all_items = list_memories(store, owner=clean_owner)
    by_status = {st: 0 for st in CONFIRMATION_STATUSES}
    by_origin = {ot: 0 for ot in ORIGIN_TYPES}
    revocation_required_derivations = 0
    total_derivations = 0
    for item in all_items:
        by_status[item["confirmation_status"]] = by_status.get(item["confirmation_status"], 0) + 1
        by_origin[item["origin_type"]] = by_origin.get(item["origin_type"], 0) + 1
        total_derivations += int(item["derivation_count"])
        revocation_required_derivations += int(item["revocation_required_count"])
    return {
        "total_memories": len(all_items),
        "confirmed_count": by_status["confirmed"],
        "pending_count": by_status["pending_user_confirm"],
        "revoked_count": by_status["revoked"],
        "by_status": by_status,
        "by_origin": by_origin,
        "total_derivations": total_derivations,
        "revocation_required_derivations": revocation_required_derivations,
    }
