"""Tenant-isolated SQLite WAL store & safe filesystem persistence for Vibe Workspaces.

Stores structured workspace metadata, persistent research artifacts (markdown notes, JSON/CSV
snapshots, read-only Python analysis scripts, and compiled HTML dashboards), and live parallel
subagent runs with verbatim mid-run steering guidance.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from ..store import StoreError

log = logging.getLogger(__name__)

DB_FILENAME = "vibe_workspaces.sqlite3"
FILES_DIRNAME = "vibe_workspace_files"
MAX_ARTIFACT_BYTES = 5 * 1024 * 1024  # 5 MiB per artifact

_FALLBACK_LOCK = RLock()

WORKSPACE_KINDS: tuple[str, ...] = ("company", "thesis", "strategy", "portfolio")
_WORKSPACE_KIND_SET = frozenset(WORKSPACE_KINDS)

ARTIFACT_TYPES: tuple[str, ...] = (
    "note",
    "snapshot_json",
    "snapshot_csv",
    "script",
    "html_dashboard",
)
_ARTIFACT_TYPE_SET = frozenset(ARTIFACT_TYPES)

SUBAGENT_STATUSES: tuple[str, ...] = ("queued", "running", "completed", "steered", "failed")
_SUBAGENT_STATUS_SET = frozenset(SUBAGENT_STATUSES)

_ARTIFACT_MIME_MAP: dict[str, str] = {
    "note": "text/markdown; charset=utf-8",
    "snapshot_json": "application/json; charset=utf-8",
    "snapshot_csv": "text/csv; charset=utf-8",
    "script": "text/x-python; charset=utf-8",
    "html_dashboard": "text/html; charset=utf-8",
}

_WORKSPACE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")
_FILENAME_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}$")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS vibe_workspaces (
    workspace_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    symbol TEXT NOT NULL DEFAULT '',
    thesis_statement TEXT NOT NULL DEFAULT '',
    invalidation_criteria TEXT NOT NULL DEFAULT '',
    conviction_score INTEGER NOT NULL DEFAULT 50,
    linked_draft_ids_json TEXT NOT NULL DEFAULT '[]',
    tags_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vibe_ws_owner_updated
    ON vibe_workspaces(owner, updated_at DESC, workspace_id DESC);

CREATE TABLE IF NOT EXISTS vibe_workspace_artifacts (
    artifact_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES vibe_workspaces(workspace_id),
    owner TEXT NOT NULL,
    filename TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    read_only INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner, workspace_id, rel_path)
);

CREATE INDEX IF NOT EXISTS idx_vibe_art_owner_ws
    ON vibe_workspace_artifacts(owner, workspace_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS vibe_subagent_runs (
    run_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES vibe_workspaces(workspace_id),
    owner TEXT NOT NULL,
    role TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    tool_calls_count INTEGER NOT NULL DEFAULT 0,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    cost_cny REAL NOT NULL DEFAULT 0.0,
    findings_summary TEXT NOT NULL DEFAULT '',
    steer_messages_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_vibe_sub_owner_ws
    ON vibe_subagent_runs(owner, workspace_id, created_at ASC);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def require_owner(owner: str) -> str:
    cleaned = owner.strip() if isinstance(owner, str) else ""
    if not cleaned or cleaned == "__unidentified_tenant__":
        raise StoreError("缺少有效租户身份", "vibe_workspace_identity_required", 403)
    return cleaned


def safe_owner_hash(owner: str) -> str:
    cleaned = require_owner(owner)
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:24]


def _store_root(store: Any) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise StoreError("存储根目录不可用", "store_root_missing", 500)
    base = Path(root).resolve()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base


def _store_lock(store: Any) -> RLock:
    return getattr(store, "write_lock", _FALLBACK_LOCK)


def _harden_file(path: Path) -> None:
    try:
        if path.exists() and not path.is_symlink():
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        log.debug("vibe_workspace_chmod_skipped path=%s", path)


@contextmanager
def connect_db(store: Any, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    """Open the per-store WAL SQLite database with strict locking & transaction safety."""
    db_file = _store_root(store) / DB_FILENAME
    lock = _store_lock(store)
    with lock:
        conn = sqlite3.connect(str(db_file), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(_SCHEMA_SQL)
            _harden_file(db_file)
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write and conn.in_transaction:
                conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()


def _validate_workspace_id(workspace_id: str) -> str:
    cleaned = workspace_id.strip() if isinstance(workspace_id, str) else ""
    if not _WORKSPACE_ID_RE.match(cleaned):
        raise StoreError("工作区编号格式无效", "vibe_invalid_workspace_id", 400)
    return cleaned


def _validate_conviction(value: Any) -> int:
    if type(value) is not int or value < 0 or value > 100:
        raise StoreError("置信度必须为 0 至 100 的整数", "vibe_invalid_conviction", 422)
    return value


def _validate_kind(kind: str) -> str:
    cleaned = kind.strip().lower() if isinstance(kind, str) else ""
    if cleaned not in _WORKSPACE_KIND_SET:
        raise StoreError(
            f"不支持的工作区类型: {kind}",
            "vibe_invalid_workspace_kind",
            422,
        )
    return cleaned


def _validate_artifact_type(artifact_type: str) -> str:
    cleaned = artifact_type.strip().lower() if isinstance(artifact_type, str) else ""
    if cleaned not in _ARTIFACT_TYPE_SET:
        raise StoreError(
            f"不支持的产物类型: {artifact_type}",
            "vibe_invalid_artifact_type",
            422,
        )
    return cleaned


def _validate_subagent_status(status: str) -> str:
    cleaned = status.strip().lower() if isinstance(status, str) else ""
    if cleaned not in _SUBAGENT_STATUS_SET:
        raise StoreError(
            f"不支持的子代理状态: {status}",
            "vibe_invalid_subagent_status",
            422,
        )
    return cleaned


def _normalize_string_list(values: list[str] | tuple[str, ...] | None) -> list[str]:
    if not values:
        return []
    result: list[str] = []
    for item in values:
        if isinstance(item, str):
            clean = item.strip()
            if clean and clean not in result:
                result.append(clean)
    return result


def _validate_relative_filename(filename: str) -> str:
    """Validate a workspace-relative artifact path and block all traversal attempts."""
    if not isinstance(filename, str):
        raise StoreError("文件名必须为字符串", "vibe_path_traversal_blocked", 400)
    raw = filename.strip()
    if (
        not raw
        or "\x00" in raw
        or "\\" in raw
        or ":" in raw
        or raw.startswith("/")
        or raw.endswith("/")
    ):
        raise StoreError("工作区文件路径越界或格式非法", "vibe_path_traversal_blocked", 400)

    parts = raw.split("/")
    if len(parts) > 3:
        raise StoreError("工作区文件路径层级过深", "vibe_path_traversal_blocked", 400)

    clean_parts: list[str] = []
    for part in parts:
        if part in ("", ".", "..") or not _FILENAME_SEGMENT_RE.match(part):
            raise StoreError(
                "工作区文件路径越界或包含非法字符",
                "vibe_path_traversal_blocked",
                400,
            )
        clean_parts.append(part)
    return "/".join(clean_parts)


def _assert_no_symlink_components(base_dir: Path, target: Path) -> None:
    """Ensure neither base_dir nor any path component leading to target is a symlink."""
    rel = target.relative_to(base_dir)
    cursor = base_dir
    if cursor.is_symlink():
        raise StoreError("检测到非法符号链接目录", "vibe_path_traversal_blocked", 400)
    for part in rel.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise StoreError(
                "工作区文件路径包含非法符号链接",
                "vibe_path_traversal_blocked",
                400,
            )


def _resolve_workspace_dir(store: Any, owner: str, workspace_id: str, *, create: bool) -> Path:
    ws_id = _validate_workspace_id(workspace_id)
    root = _store_root(store)
    files_root = root / FILES_DIRNAME
    owner_dir = files_root / safe_owner_hash(owner)
    workspace_dir = owner_dir / ws_id

    for ancestor in (files_root, owner_dir, workspace_dir):
        if ancestor.is_symlink():
            raise StoreError("检测到非法符号链接目录", "vibe_path_traversal_blocked", 400)

    if create:
        files_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        owner_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        workspace_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    resolved_root = files_root.resolve()
    resolved_ws = workspace_dir.resolve()
    if not resolved_ws.is_relative_to(resolved_root):
        raise StoreError("工作区目录越界", "vibe_path_traversal_blocked", 400)
    return resolved_ws


def _resolve_safe_artifact_path(
    store: Any,
    owner: str,
    workspace_id: str,
    rel_path: str,
    *,
    create_parents: bool,
) -> tuple[Path, Path]:
    """Return `(workspace_dir, resolved_target)` with strict containment & symlink checks."""
    clean_rel = _validate_relative_filename(rel_path)
    workspace_dir = _resolve_workspace_dir(store, owner, workspace_id, create=create_parents)
    candidate = workspace_dir / clean_rel

    _assert_no_symlink_components(workspace_dir, candidate)
    resolved_ws = workspace_dir.resolve()
    resolved_target = candidate.resolve()
    if not resolved_target.is_relative_to(resolved_ws) or resolved_target == resolved_ws:
        raise StoreError("工作区文件路径越界", "vibe_path_traversal_blocked", 400)

    if create_parents:
        candidate.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _assert_no_symlink_components(workspace_dir, candidate)
        if not candidate.parent.resolve().is_relative_to(resolved_ws):
            raise StoreError("工作区父目录越界", "vibe_path_traversal_blocked", 400)

    return resolved_ws, candidate


def _decode_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _decode_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _workspace_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "workspace_id": str(row["workspace_id"]),
        "owner": str(row["owner"]),
        "title": str(row["title"]),
        "kind": str(row["kind"]),
        "symbol": str(row["symbol"]),
        "thesis_statement": str(row["thesis_statement"]),
        "invalidation_criteria": str(row["invalidation_criteria"]),
        "conviction_score": int(row["conviction_score"]),
        "linked_draft_ids": _decode_json_list(row["linked_draft_ids_json"]),
        "tags": _decode_json_list(row["tags_json"]),
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _artifact_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "artifact_id": str(row["artifact_id"]),
        "workspace_id": str(row["workspace_id"]),
        "filename": str(row["filename"]),
        "rel_path": str(row["rel_path"]),
        "artifact_type": str(row["artifact_type"]),
        "mime_type": str(row["mime_type"]),
        "sha256": str(row["sha256"]),
        "size_bytes": int(row["size_bytes"]),
        "read_only": bool(row["read_only"]),
        "summary": str(row["summary"]),
        "metadata": _decode_json_dict(row["metadata_json"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _subagent_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": str(row["run_id"]),
        "workspace_id": str(row["workspace_id"]),
        "role": str(row["role"]),
        "task": str(row["task"]),
        "status": str(row["status"]),
        "tool_calls_count": int(row["tool_calls_count"]),
        "tokens_used": int(row["tokens_used"]),
        "cost_cny": round(float(row["cost_cny"]), 4),
        "findings_summary": str(row["findings_summary"]),
        "steer_messages": _decode_json_list(row["steer_messages_json"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _require_workspace_row(conn: sqlite3.Connection, owner: str, workspace_id: str) -> sqlite3.Row:
    ws_id = _validate_workspace_id(workspace_id)
    row = conn.execute(
        "SELECT * FROM vibe_workspaces WHERE workspace_id = ? AND owner = ?",
        (ws_id, owner),
    ).fetchone()
    if row is None:
        raise StoreError("工作区不存在或无权访问", "vibe_workspace_not_found", 404)
    return row


def create_workspace(
    store: Any,
    *,
    owner: str,
    title: str,
    kind: str = "company",
    symbol: str = "",
    thesis_statement: str = "",
    invalidation_criteria: str = "",
    conviction_score: int = 50,
    linked_draft_ids: list[str] | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Create a new persistent investment workspace for `owner`."""
    clean_owner = require_owner(owner)
    clean_title = title.strip() if isinstance(title, str) else ""
    if not clean_title:
        raise StoreError("工作区名称不能为空", "vibe_invalid_title", 422)
    clean_kind = _validate_kind(kind)
    clean_conviction = _validate_conviction(conviction_score)
    clean_symbol = symbol.strip().upper()[:32] if isinstance(symbol, str) else ""
    clean_thesis = thesis_statement.strip() if isinstance(thesis_statement, str) else ""
    clean_invalidation = (
        invalidation_criteria.strip() if isinstance(invalidation_criteria, str) else ""
    )
    draft_ids = _normalize_string_list(linked_draft_ids)
    tag_list = _normalize_string_list(tags)

    ws_id = f"ws-{uuid4().hex[:12]}"
    ts = now_iso()

    _resolve_workspace_dir(store, clean_owner, ws_id, create=True)
    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            INSERT INTO vibe_workspaces (
                workspace_id, owner, title, kind, symbol,
                thesis_statement, invalidation_criteria, conviction_score,
                linked_draft_ids_json, tags_json, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                ws_id,
                clean_owner,
                clean_title[:200],
                clean_kind,
                clean_symbol,
                clean_thesis[:8000],
                clean_invalidation[:4000],
                clean_conviction,
                json.dumps(draft_ids, ensure_ascii=False),
                json.dumps(tag_list, ensure_ascii=False),
                ts,
                ts,
            ),
        )
        row = _require_workspace_row(conn, clean_owner, ws_id)

    log.info("vibe_workspace_created workspace_id=%s kind=%s", ws_id, clean_kind)
    payload = _workspace_row_to_dict(row)
    payload["artifact_count"] = 0
    payload["subagent_count"] = 0
    payload["latest_dashboard_artifact_id"] = None
    return payload


def list_workspaces(
    store: Any,
    *,
    owner: str,
    kind: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List persistent workspaces owned by `owner` ordered by most recently updated."""
    clean_owner = require_owner(owner)
    if type(limit) is not int or limit < 1 or limit > 200:
        raise StoreError("分页上限必须在 1 至 200 之间", "vibe_invalid_limit", 422)

    params: list[Any] = [clean_owner]
    where = "WHERE owner = ?"
    if kind is not None and kind.strip():
        where += " AND kind = ?"
        params.append(_validate_kind(kind))
    params.append(limit)

    with connect_db(store, write=False) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM vibe_workspaces
            {where}
            ORDER BY updated_at DESC, workspace_id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            ws = _workspace_row_to_dict(row)
            ws_id = ws["workspace_id"]
            art_count_row = conn.execute(
                "SELECT COUNT(*) AS c FROM vibe_workspace_artifacts "
                "WHERE owner = ? AND workspace_id = ?",
                (clean_owner, ws_id),
            ).fetchone()
            sub_count_row = conn.execute(
                "SELECT COUNT(*) AS c FROM vibe_subagent_runs "
                "WHERE owner = ? AND workspace_id = ?",
                (clean_owner, ws_id),
            ).fetchone()
            dash_row = conn.execute(
                "SELECT artifact_id FROM vibe_workspace_artifacts "
                "WHERE owner = ? AND workspace_id = ? AND artifact_type = 'html_dashboard' "
                "ORDER BY updated_at DESC LIMIT 1",
                (clean_owner, ws_id),
            ).fetchone()
            ws["artifact_count"] = int(art_count_row["c"]) if art_count_row else 0
            ws["subagent_count"] = int(sub_count_row["c"]) if sub_count_row else 0
            ws["latest_dashboard_artifact_id"] = (
                str(dash_row["artifact_id"]) if dash_row is not None else None
            )
            results.append(ws)
    return results


def get_workspace(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
) -> dict[str, Any]:
    """Load full workspace detail including persistent artifacts and parallel subagent runs."""
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        row = _require_workspace_row(conn, clean_owner, workspace_id)
        ws = _workspace_row_to_dict(row)
        ws_id = ws["workspace_id"]
        art_rows = conn.execute(
            """
            SELECT * FROM vibe_workspace_artifacts
            WHERE owner = ? AND workspace_id = ?
            ORDER BY updated_at DESC, artifact_id DESC
            """,
            (clean_owner, ws_id),
        ).fetchall()
        sub_rows = conn.execute(
            """
            SELECT * FROM vibe_subagent_runs
            WHERE owner = ? AND workspace_id = ?
            ORDER BY created_at ASC, run_id ASC
            """,
            (clean_owner, ws_id),
        ).fetchall()

    artifacts = [_artifact_row_to_dict(r) for r in art_rows]
    subagents = [_subagent_row_to_dict(r) for r in sub_rows]
    latest_dash = next(
        (a["artifact_id"] for a in artifacts if a["artifact_type"] == "html_dashboard"),
        None,
    )
    ws["artifacts"] = artifacts
    ws["subagent_runs"] = subagents
    ws["artifact_count"] = len(artifacts)
    ws["subagent_count"] = len(subagents)
    ws["latest_dashboard_artifact_id"] = latest_dash
    return ws


def update_thesis(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
    title: str | None = None,
    kind: str | None = None,
    symbol: str | None = None,
    thesis_statement: str | None = None,
    invalidation_criteria: str | None = None,
    conviction_score: int | None = None,
    linked_draft_ids: list[str] | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Update investment thesis, invalidation criteria, conviction, and linked drafts."""
    clean_owner = require_owner(owner)
    with connect_db(store, write=True) as conn:
        row = _require_workspace_row(conn, clean_owner, workspace_id)
        current = _workspace_row_to_dict(row)

        next_title = current["title"]
        if title is not None:
            stripped = title.strip()
            if not stripped:
                raise StoreError("工作区名称不能为空", "vibe_invalid_title", 422)
            next_title = stripped[:200]

        next_kind = _validate_kind(kind) if kind is not None else current["kind"]
        next_symbol = symbol.strip().upper()[:32] if symbol is not None else current["symbol"]
        next_thesis = (
            thesis_statement.strip()[:8000]
            if thesis_statement is not None
            else current["thesis_statement"]
        )
        next_invalidation = (
            invalidation_criteria.strip()[:4000]
            if invalidation_criteria is not None
            else current["invalidation_criteria"]
        )
        next_conviction = (
            _validate_conviction(conviction_score)
            if conviction_score is not None
            else current["conviction_score"]
        )
        next_drafts = (
            _normalize_string_list(linked_draft_ids)
            if linked_draft_ids is not None
            else current["linked_draft_ids"]
        )
        next_tags = _normalize_string_list(tags) if tags is not None else current["tags"]
        ts = now_iso()

        conn.execute(
            """
            UPDATE vibe_workspaces
            SET title = ?, kind = ?, symbol = ?,
                thesis_statement = ?, invalidation_criteria = ?,
                conviction_score = ?, linked_draft_ids_json = ?,
                tags_json = ?, updated_at = ?
            WHERE workspace_id = ? AND owner = ?
            """,
            (
                next_title,
                next_kind,
                next_symbol,
                next_thesis,
                next_invalidation,
                next_conviction,
                json.dumps(next_drafts, ensure_ascii=False),
                json.dumps(next_tags, ensure_ascii=False),
                ts,
                current["workspace_id"],
                clean_owner,
            ),
        )

    log.info("vibe_workspace_thesis_updated workspace_id=%s", current["workspace_id"])
    return get_workspace(store, owner=clean_owner, workspace_id=current["workspace_id"])


def save_artifact(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
    filename: str,
    content: str,
    artifact_type: str = "note",
    summary: str = "",
    metadata: dict[str, Any] | None = None,
    read_only: bool | None = None,
) -> dict[str, Any]:
    """Persist an artifact file safely under the tenant/workspace directory & index in SQLite.

    Python analysis scripts (`artifact_type == 'script'` or `.py` extension) are ALWAYS stored
    as read-only non-executable text and are never executed by this module.
    """
    clean_owner = require_owner(owner)
    clean_type = _validate_artifact_type(artifact_type)
    clean_rel = _validate_relative_filename(filename)

    if not isinstance(content, str):
        raise StoreError("产物内容必须为文本", "vibe_invalid_artifact_content", 422)

    raw_bytes = content.encode("utf-8")
    if len(raw_bytes) > MAX_ARTIFACT_BYTES:
        raise StoreError("产物文件大小超过 5 MiB 上限", "vibe_artifact_too_large", 413)

    is_script = clean_type == "script" or clean_rel.lower().endswith(".py")
    effective_read_only = True if is_script else bool(read_only)
    meta_dict = dict(metadata) if isinstance(metadata, dict) else {}
    if is_script:
        meta_dict["execution_policy"] = "stored_read_only_never_executed"
        meta_dict["read_only_enforced"] = True

    digest = hashlib.sha256(raw_bytes).hexdigest()
    mime_type = _ARTIFACT_MIME_MAP[clean_type]
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        ws_row = _require_workspace_row(conn, clean_owner, workspace_id)
        ws_id = str(ws_row["workspace_id"])

        existing = conn.execute(
            """
            SELECT * FROM vibe_workspace_artifacts
            WHERE owner = ? AND workspace_id = ? AND rel_path = ?
            """,
            (clean_owner, ws_id, clean_rel),
        ).fetchone()
        if existing is not None and bool(existing["read_only"]):
            raise StoreError(
                "只读分析脚本或已锁定产物不可覆盖，请另存为新文件名",
                "vibe_artifact_read_only",
                409,
            )

        _ws_dir, target = _resolve_safe_artifact_path(
            store, clean_owner, ws_id, clean_rel, create_parents=True
        )
        # Re-verify target is not a symlink immediately before writing.
        if target.is_symlink():
            raise StoreError("拒绝写入符号链接目标", "vibe_path_traversal_blocked", 400)
        target.write_bytes(raw_bytes)
        _harden_file(target)

        if existing is not None:
            artifact_id = str(existing["artifact_id"])
            conn.execute(
                """
                UPDATE vibe_workspace_artifacts
                SET artifact_type = ?, mime_type = ?, sha256 = ?, size_bytes = ?,
                    read_only = ?, summary = ?, metadata_json = ?, updated_at = ?
                WHERE artifact_id = ? AND owner = ?
                """,
                (
                    clean_type,
                    mime_type,
                    digest,
                    len(raw_bytes),
                    1 if effective_read_only else 0,
                    summary.strip()[:500],
                    json.dumps(meta_dict, ensure_ascii=False),
                    ts,
                    artifact_id,
                    clean_owner,
                ),
            )
        else:
            artifact_id = f"art-{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO vibe_workspace_artifacts (
                    artifact_id, workspace_id, owner, filename, artifact_type,
                    mime_type, rel_path, sha256, size_bytes, read_only,
                    summary, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_id,
                    ws_id,
                    clean_owner,
                    Path(clean_rel).name,
                    clean_type,
                    mime_type,
                    clean_rel,
                    digest,
                    len(raw_bytes),
                    1 if effective_read_only else 0,
                    summary.strip()[:500],
                    json.dumps(meta_dict, ensure_ascii=False),
                    ts,
                    ts,
                ),
            )

        conn.execute(
            "UPDATE vibe_workspaces SET updated_at = ? WHERE workspace_id = ? AND owner = ?",
            (ts, ws_id, clean_owner),
        )
        saved_row = conn.execute(
            "SELECT * FROM vibe_workspace_artifacts WHERE artifact_id = ? AND owner = ?",
            (artifact_id, clean_owner),
        ).fetchone()

    assert saved_row is not None
    log.info(
        "vibe_artifact_saved workspace_id=%s artifact_id=%s type=%s bytes=%d",
        ws_id,
        artifact_id,
        clean_type,
        len(raw_bytes),
    )
    return _artifact_row_to_dict(saved_row)


def list_artifacts(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
    artifact_type: str | None = None,
) -> list[dict[str, Any]]:
    """List persisted artifacts belonging to a workspace."""
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        ws_row = _require_workspace_row(conn, clean_owner, workspace_id)
        ws_id = str(ws_row["workspace_id"])
        params: list[Any] = [clean_owner, ws_id]
        where = "WHERE owner = ? AND workspace_id = ?"
        if artifact_type is not None and artifact_type.strip():
            where += " AND artifact_type = ?"
            params.append(_validate_artifact_type(artifact_type))
        rows = conn.execute(
            f"""
            SELECT * FROM vibe_workspace_artifacts
            {where}
            ORDER BY updated_at DESC, artifact_id DESC
            """,
            params,
        ).fetchall()
    return [_artifact_row_to_dict(r) for r in rows]


def read_artifact(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
    artifact_id: str,
) -> dict[str, Any]:
    """Read an artifact's metadata and content with symlink containment & SHA-256 verification."""
    clean_owner = require_owner(owner)
    clean_art_id = artifact_id.strip() if isinstance(artifact_id, str) else ""
    if not clean_art_id:
        raise StoreError("产物编号不能为空", "vibe_artifact_not_found", 404)

    with connect_db(store, write=False) as conn:
        ws_row = _require_workspace_row(conn, clean_owner, workspace_id)
        ws_id = str(ws_row["workspace_id"])
        row = conn.execute(
            """
            SELECT * FROM vibe_workspace_artifacts
            WHERE artifact_id = ? AND workspace_id = ? AND owner = ?
            """,
            (clean_art_id, ws_id, clean_owner),
        ).fetchone()
        if row is None:
            raise StoreError("工作区产物不存在", "vibe_artifact_not_found", 404)
        art = _artifact_row_to_dict(row)

    _ws_dir, target = _resolve_safe_artifact_path(
        store, clean_owner, ws_id, art["rel_path"], create_parents=False
    )
    if not target.is_file() or target.is_symlink():
        raise StoreError("工作区产物文件缺失或已被非法替换", "vibe_artifact_missing", 404)

    raw_bytes = target.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha != art["sha256"]:
        log.error(
            "vibe_artifact_checksum_mismatch workspace_id=%s artifact_id=%s",
            ws_id,
            clean_art_id,
        )
        raise StoreError("工作区产物校验和不一致", "vibe_artifact_corrupted", 500)

    art["content"] = raw_bytes.decode("utf-8", errors="replace")
    return art


def register_subagent_run(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
    role: str,
    task: str,
    status: str = "queued",
    tool_calls_count: int = 0,
    tokens_used: int = 0,
    cost_cny: float = 0.0,
    findings_summary: str = "",
) -> dict[str, Any]:
    """Register a parallel specialist subagent run card on a workspace."""
    clean_owner = require_owner(owner)
    clean_role = role.strip() if isinstance(role, str) else ""
    clean_task = task.strip() if isinstance(task, str) else ""
    if not clean_role or not clean_task:
        raise StoreError("子代理角色与任务描述不能为空", "vibe_invalid_subagent", 422)
    clean_status = _validate_subagent_status(status)
    if type(tool_calls_count) is not int or tool_calls_count < 0:
        raise StoreError("工具调用次数必须为非负整数", "vibe_invalid_subagent", 422)
    if type(tokens_used) is not int or tokens_used < 0:
        raise StoreError("Token 用量必须为非负整数", "vibe_invalid_subagent", 422)
    if isinstance(cost_cny, bool) or not isinstance(cost_cny, (int, float)) or cost_cny < 0:
        raise StoreError("成本必须为非负数值", "vibe_invalid_subagent", 422)

    run_id = f"sub-{uuid4().hex[:12]}"
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        ws_row = _require_workspace_row(conn, clean_owner, workspace_id)
        ws_id = str(ws_row["workspace_id"])
        conn.execute(
            """
            INSERT INTO vibe_subagent_runs (
                run_id, workspace_id, owner, role, task, status,
                tool_calls_count, tokens_used, cost_cny, findings_summary,
                steer_messages_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?)
            """,
            (
                run_id,
                ws_id,
                clean_owner,
                clean_role[:120],
                clean_task[:2000],
                clean_status,
                tool_calls_count,
                tokens_used,
                float(cost_cny),
                findings_summary.strip()[:4000],
                ts,
                ts,
            ),
        )
        conn.execute(
            "UPDATE vibe_workspaces SET updated_at = ? WHERE workspace_id = ? AND owner = ?",
            (ts, ws_id, clean_owner),
        )
        row = conn.execute(
            "SELECT * FROM vibe_subagent_runs WHERE run_id = ? AND owner = ?",
            (run_id, clean_owner),
        ).fetchone()

    assert row is not None
    log.info(
        "vibe_subagent_registered workspace_id=%s run_id=%s role=%s", ws_id, run_id, clean_role
    )
    return _subagent_row_to_dict(row)


def update_subagent_run(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
    run_id: str,
    status: str | None = None,
    tool_calls_count: int | None = None,
    tokens_used: int | None = None,
    cost_cny: float | None = None,
    findings_summary: str | None = None,
) -> dict[str, Any]:
    """Update live metrics, status, or findings summary for a parallel subagent run."""
    clean_owner = require_owner(owner)
    clean_run_id = run_id.strip() if isinstance(run_id, str) else ""
    with connect_db(store, write=True) as conn:
        ws_row = _require_workspace_row(conn, clean_owner, workspace_id)
        ws_id = str(ws_row["workspace_id"])
        row = conn.execute(
            """
            SELECT * FROM vibe_subagent_runs
            WHERE run_id = ? AND workspace_id = ? AND owner = ?
            """,
            (clean_run_id, ws_id, clean_owner),
        ).fetchone()
        if row is None:
            raise StoreError("子代理运行记录不存在", "vibe_subagent_not_found", 404)

        current = _subagent_row_to_dict(row)
        next_status = _validate_subagent_status(status) if status is not None else current["status"]

        if tool_calls_count is not None:
            if type(tool_calls_count) is not int or tool_calls_count < 0:
                raise StoreError("工具调用次数必须为非负整数", "vibe_invalid_subagent", 422)
            next_tools = tool_calls_count
        else:
            next_tools = current["tool_calls_count"]

        if tokens_used is not None:
            if type(tokens_used) is not int or tokens_used < 0:
                raise StoreError("Token 用量必须为非负整数", "vibe_invalid_subagent", 422)
            next_tokens = tokens_used
        else:
            next_tokens = current["tokens_used"]

        if cost_cny is not None:
            if isinstance(cost_cny, bool) or not isinstance(cost_cny, (int, float)) or cost_cny < 0:
                raise StoreError("成本必须为非负数值", "vibe_invalid_subagent", 422)
            next_cost = float(cost_cny)
        else:
            next_cost = current["cost_cny"]

        next_findings = (
            findings_summary.strip()[:4000]
            if findings_summary is not None
            else current["findings_summary"]
        )
        ts = now_iso()

        conn.execute(
            """
            UPDATE vibe_subagent_runs
            SET status = ?, tool_calls_count = ?, tokens_used = ?,
                cost_cny = ?, findings_summary = ?, updated_at = ?
            WHERE run_id = ? AND workspace_id = ? AND owner = ?
            """,
            (
                next_status,
                next_tools,
                next_tokens,
                next_cost,
                next_findings,
                ts,
                clean_run_id,
                ws_id,
                clean_owner,
            ),
        )
        conn.execute(
            "UPDATE vibe_workspaces SET updated_at = ? WHERE workspace_id = ? AND owner = ?",
            (ts, ws_id, clean_owner),
        )
        updated_row = conn.execute(
            "SELECT * FROM vibe_subagent_runs WHERE run_id = ? AND owner = ?",
            (clean_run_id, clean_owner),
        ).fetchone()

    assert updated_row is not None
    return _subagent_row_to_dict(updated_row)


def steer_subagent_run(
    store: Any,
    *,
    owner: str,
    workspace_id: str,
    run_id: str,
    message: str,
    sender: str = "user",
) -> dict[str, Any]:
    """Inject verbatim mid-run steering guidance into a parallel subagent run."""
    clean_owner = require_owner(owner)
    clean_run_id = run_id.strip() if isinstance(run_id, str) else ""
    if not isinstance(message, str) or not message.strip():
        raise StoreError("中途纠偏指令不能为空", "vibe_invalid_steer_message", 422)
    verbatim_message = message[:2000]
    clean_sender = sender.strip()[:64] if isinstance(sender, str) and sender.strip() else "user"

    with connect_db(store, write=True) as conn:
        ws_row = _require_workspace_row(conn, clean_owner, workspace_id)
        ws_id = str(ws_row["workspace_id"])
        row = conn.execute(
            """
            SELECT * FROM vibe_subagent_runs
            WHERE run_id = ? AND workspace_id = ? AND owner = ?
            """,
            (clean_run_id, ws_id, clean_owner),
        ).fetchone()
        if row is None:
            raise StoreError("子代理运行记录不存在", "vibe_subagent_not_found", 404)

        steer_list = _decode_json_list(row["steer_messages_json"])
        ts = now_iso()
        steer_list.append(
            {
                "message": verbatim_message,
                "sender": clean_sender,
                "created_at": ts,
            }
        )
        conn.execute(
            """
            UPDATE vibe_subagent_runs
            SET status = 'steered', steer_messages_json = ?, updated_at = ?
            WHERE run_id = ? AND workspace_id = ? AND owner = ?
            """,
            (
                json.dumps(steer_list, ensure_ascii=False),
                ts,
                clean_run_id,
                ws_id,
                clean_owner,
            ),
        )
        conn.execute(
            "UPDATE vibe_workspaces SET updated_at = ? WHERE workspace_id = ? AND owner = ?",
            (ts, ws_id, clean_owner),
        )
        updated_row = conn.execute(
            "SELECT * FROM vibe_subagent_runs WHERE run_id = ? AND owner = ?",
            (clean_run_id, clean_owner),
        ).fetchone()

    assert updated_row is not None
    log.info("vibe_subagent_steered workspace_id=%s run_id=%s", ws_id, clean_run_id)
    return _subagent_row_to_dict(updated_row)
