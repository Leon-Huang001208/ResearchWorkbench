"""Personal Investment Handbook: layered rules, version history, and pre-decision evaluator.

Covers RSI-600 Q137-Q144 and Q257-Q264:
- Layered rules: ``hard_red_line``, ``scenario_playbook``, ``pre_check_rule``, ``case_lesson``
  with immutable version history and explicit stage applicability tags.
- Deterministic ``evaluate_against_handbook`` pre-decision rule checker that:
  - ALWAYS blocks on ``hard_red_line`` violations (never auto-relaxes or waives).
  - Allows explicitly registered scoped expiring exceptions ONLY for non-hard rules.
  - Persists every evaluation to a tenant-scoped SQLite usage audit log.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from collections.abc import Iterable
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

DB_FILENAME = "rsi_personal_exam.sqlite3"

RULE_LAYERS: tuple[str, ...] = (
    "hard_red_line",
    "scenario_playbook",
    "pre_check_rule",
    "case_lesson",
)
APPLICABILITY_STAGES: tuple[str, ...] = (
    "screening",
    "research",
    "valuation",
    "pre_decision",
    "review",
)
CONDITION_OPERATORS: tuple[str, ...] = (
    "gt",
    "gte",
    "lt",
    "lte",
    "eq",
    "ne",
    "in",
    "not_in",
    "contains",
    "missing",
)

_LAYER_SET = frozenset(RULE_LAYERS)
_STAGE_SET = frozenset(APPLICABILITY_STAGES)
_OPERATOR_SET = frozenset(CONDITION_OPERATORS)
_MAX_TITLE_LEN = 240
_MAX_DESC_LEN = 4000
_MAX_REASON_LEN = 1000
_MAX_SCOPE_LEN = 160


class HandbookError(Exception):
    """Domain error for Personal Investment Handbook operations."""

    def __init__(self, message: str, code: str = "handbook_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _utc_now_iso() -> str:
    return _utc_now().isoformat(timespec="microseconds")


def _parse_iso_utc(raw: Any, field: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise HandbookError(f"{field} 必须为有效的 ISO-8601 时间戳", "invalid_timestamp", 400)
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise HandbookError(f"{field} 格式无效: {raw}", "invalid_timestamp", 400) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _require_str(value: Any, field: str, *, max_len: int = 256) -> str:
    if not isinstance(value, str) or not value.strip():
        raise HandbookError(f"{field} 不能为空", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise HandbookError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _clean_optional_str(value: Any, field: str, *, max_len: int = 4000) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise HandbookError(f"{field} 必须为字符串", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise HandbookError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _normalize_stages(stages: Iterable[Any] | None) -> list[str]:
    if stages is None:
        return ["pre_decision"]
    if isinstance(stages, (str, bytes)) or not isinstance(stages, Iterable):
        raise HandbookError("applicability_tags 必须为阶段列表", "invalid_stage", 400)
    out: list[str] = []
    seen: set[str] = set()
    for item in stages:
        if not isinstance(item, str) or item.strip() not in _STAGE_SET:
            raise HandbookError(
                f"不支持的适用阶段: {item!r}，可选: {', '.join(APPLICABILITY_STAGES)}",
                "invalid_stage",
                400,
            )
        cleaned = item.strip()
        if cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    if not out:
        raise HandbookError("applicability_tags 至少包含一个适用阶段", "invalid_stage", 400)
    return out


def _is_real_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _validate_condition(condition: Any) -> dict[str, Any]:
    if condition is None:
        return {}
    if not isinstance(condition, dict):
        raise HandbookError("condition 必须为 JSON 对象", "invalid_condition", 400)
    if not condition:
        return {}
    if "all" in condition or "any" in condition:
        key = "all" if "all" in condition else "any"
        clauses = condition[key]
        if not isinstance(clauses, list) or not clauses:
            raise HandbookError(f"condition.{key} 必须为非空条件列表", "invalid_condition", 400)
        return {key: [_validate_condition(clause) for clause in clauses]}
    field = _require_str(condition.get("field"), "condition.field", max_len=128)
    op = _require_str(condition.get("op"), "condition.op", max_len=32)
    if op not in _OPERATOR_SET:
        raise HandbookError(
            f"不支持的条件运算符: {op}，可选: {', '.join(CONDITION_OPERATORS)}",
            "invalid_condition",
            400,
        )
    cleaned: dict[str, Any] = {"field": field, "op": op}
    if op != "missing":
        if "threshold" not in condition and "value" not in condition:
            raise HandbookError(
                f"运算符 {op} 需要提供 threshold 或 value", "invalid_condition", 400
            )
        threshold = condition["threshold"] if "threshold" in condition else condition["value"]
        if op in {"gt", "gte", "lt", "lte"} and not _is_real_number(threshold):
            raise HandbookError(f"数值运算符 {op} 的阈值必须为有限数字", "invalid_condition", 400)
        if op in {"in", "not_in"} and not isinstance(threshold, list):
            raise HandbookError(f"集合运算符 {op} 的阈值必须为列表", "invalid_condition", 400)
        cleaned["threshold"] = threshold
    try:
        _canonical_json(cleaned)
    except (TypeError, ValueError) as exc:
        raise HandbookError("condition 包含不可序列化的值", "invalid_condition", 400) from exc
    return cleaned


def _resolve_field(context: dict[str, Any], field_path: str) -> tuple[bool, Any]:
    if field_path in context:
        return True, context[field_path]
    current: Any = context
    for part in field_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def _evaluate_condition(
    condition: dict[str, Any], context: dict[str, Any]
) -> tuple[bool, str | None]:
    """Evaluate a deterministic rule condition.

    Returns ``(triggered, reason)`` where ``triggered=True`` means the rule
    condition fired (e.g. a violation or trigger was detected).
    """
    if not condition:
        return False, None
    if "all" in condition:
        reasons: list[str] = []
        for clause in condition["all"]:
            hit, detail = _evaluate_condition(clause, context)
            if not hit:
                return False, None
            if detail:
                reasons.append(detail)
        return True, " 且 ".join(reasons) if reasons else "满足全部触发条件"
    if "any" in condition:
        for clause in condition["any"]:
            hit, detail = _evaluate_condition(clause, context)
            if hit:
                return True, detail
        return False, None

    field = str(condition["field"])
    op = str(condition["op"])
    exists, actual = _resolve_field(context, field)

    if op == "missing":
        if not exists or actual is None or (isinstance(actual, str) and not actual.strip()):
            return True, f"缺少必需字段 {field}"
        return False, None

    if not exists or actual is None:
        return False, None

    threshold = condition.get("threshold")
    if op in {"gt", "gte", "lt", "lte"}:
        if not _is_real_number(actual) or not _is_real_number(threshold):
            return False, None
        lhs = float(actual)
        rhs = float(threshold)
        matched = (
            (lhs > rhs)
            if op == "gt"
            else (lhs >= rhs) if op == "gte" else (lhs < rhs) if op == "lt" else (lhs <= rhs)
        )
        if matched:
            symbol_map = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
            return True, f"{field}={actual} 触发阈值 ({symbol_map[op]} {threshold})"
        return False, None

    if op == "eq":
        if type(actual) is bool or type(threshold) is bool:
            matched = type(actual) is type(threshold) and actual == threshold
        else:
            matched = actual == threshold
        return (True, f"{field}={actual!r} 等于 {threshold!r}") if matched else (False, None)

    if op == "ne":
        if type(actual) is bool or type(threshold) is bool:
            matched = not (type(actual) is type(threshold) and actual == threshold)
        else:
            matched = actual != threshold
        return (True, f"{field}={actual!r} 不等于 {threshold!r}") if matched else (False, None)

    if op == "in":
        matched = isinstance(threshold, list) and actual in threshold
        return (
            (True, f"{field}={actual!r} 命中受限集合 {threshold!r}") if matched else (False, None)
        )

    if op == "not_in":
        matched = isinstance(threshold, list) and actual not in threshold
        return (
            (True, f"{field}={actual!r} 不在允许集合 {threshold!r} 内")
            if matched
            else (False, None)
        )

    if op == "contains":
        if (isinstance(actual, str) and isinstance(threshold, str)) or isinstance(actual, list):
            matched = threshold in actual
        else:
            matched = False
        return (True, f"{field} 包含受限项 {threshold!r}") if matched else (False, None)

    return False, None


def _db_path(store: object) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise HandbookError("存储根目录未配置", "store_unconfigured", 500)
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
        CREATE TABLE IF NOT EXISTS handbook_rules (
            rule_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            layer TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            applicability_tags_json TEXT NOT NULL,
            condition_json TEXT NOT NULL DEFAULT '{}',
            action_guidance TEXT NOT NULL DEFAULT '',
            severity TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_handbook_rules_owner
            ON handbook_rules(owner, status, layer);

        CREATE TABLE IF NOT EXISTS handbook_rule_versions (
            version_id TEXT PRIMARY KEY,
            rule_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            version INTEGER NOT NULL,
            snapshot_json TEXT NOT NULL,
            change_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_handbook_rule_versions_rule
            ON handbook_rule_versions(owner, rule_id, version);

        CREATE TABLE IF NOT EXISTS handbook_exceptions (
            exception_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            rule_id TEXT NOT NULL,
            target_scope TEXT NOT NULL,
            reason TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_handbook_exceptions_lookup
            ON handbook_exceptions(owner, rule_id, target_scope, revoked);

        CREATE TABLE IF NOT EXISTS handbook_usage_audit (
            audit_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            stage TEXT NOT NULL,
            target_scope TEXT NOT NULL DEFAULT '',
            blocked INTEGER NOT NULL DEFAULT 0,
            matched_rule_ids_json TEXT NOT NULL,
            violated_rule_ids_json TEXT NOT NULL,
            applied_exception_ids_json TEXT NOT NULL,
            context_summary_json TEXT NOT NULL,
            evaluated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_handbook_audit_owner
            ON handbook_usage_audit(owner, evaluated_at DESC);
        """)
    return conn


def _serialize_rule(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "rule_id": str(row["rule_id"]),
        "owner": str(row["owner"]),
        "layer": str(row["layer"]),
        "title": str(row["title"]),
        "description": str(row["description"]),
        "applicability_tags": json.loads(row["applicability_tags_json"]),
        "condition": json.loads(row["condition_json"]),
        "action_guidance": str(row["action_guidance"]),
        "severity": str(row["severity"]),
        "waivable": str(row["layer"]) != "hard_red_line",
        "status": str(row["status"]),
        "version": int(row["version"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _serialize_exception(row: sqlite3.Row, *, now: datetime | None = None) -> dict[str, Any]:
    ref_now = now or _utc_now()
    expires_dt = _parse_iso_utc(str(row["expires_at"]), "expires_at")
    is_expired = expires_dt <= ref_now
    is_revoked = bool(row["revoked"])
    return {
        "exception_id": str(row["exception_id"]),
        "owner": str(row["owner"]),
        "rule_id": str(row["rule_id"]),
        "target_scope": str(row["target_scope"]),
        "reason": str(row["reason"]),
        "expires_at": str(row["expires_at"]),
        "revoked": is_revoked,
        "expired": is_expired,
        "active": (not is_revoked) and (not is_expired),
        "created_at": str(row["created_at"]),
    }


def _default_severity(layer: str) -> str:
    if layer == "hard_red_line":
        return "block"
    if layer == "pre_check_rule":
        return "warn"
    if layer == "scenario_playbook":
        return "advisory"
    return "info"


def create_handbook_rule(
    store: object,
    *,
    owner: str,
    layer: str,
    title: str,
    description: str = "",
    applicability_tags: Iterable[str] | None = None,
    condition: dict[str, Any] | None = None,
    action_guidance: str = "",
    change_note: str = "initial",
) -> dict[str, Any]:
    """Create a versioned Personal Investment Handbook rule scoped to ``owner``."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_layer = _require_str(layer, "layer", max_len=64)
    if clean_layer not in _LAYER_SET:
        raise HandbookError(
            f"无效的手册层级: {clean_layer}，可选: {', '.join(RULE_LAYERS)}",
            "invalid_layer",
            400,
        )
    clean_title = _require_str(title, "title", max_len=_MAX_TITLE_LEN)
    clean_desc = _clean_optional_str(description, "description", max_len=_MAX_DESC_LEN)
    clean_guidance = _clean_optional_str(action_guidance, "action_guidance", max_len=_MAX_DESC_LEN)
    clean_note = _clean_optional_str(change_note, "change_note", max_len=_MAX_REASON_LEN)
    tags = _normalize_stages(applicability_tags)
    clean_cond = _validate_condition(condition)
    severity = _default_severity(clean_layer)
    now = _utc_now_iso()
    rule_id = f"hbr_{uuid4().hex[:12]}"
    version_id = f"hbrv_{uuid4().hex[:12]}"

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO handbook_rules (
                        rule_id, owner, layer, title, description,
                        applicability_tags_json, condition_json, action_guidance,
                        severity, status, version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 1, ?, ?)
                    """,
                    (
                        rule_id,
                        clean_owner,
                        clean_layer,
                        clean_title,
                        clean_desc,
                        _canonical_json(tags),
                        _canonical_json(clean_cond),
                        clean_guidance,
                        severity,
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM handbook_rules WHERE rule_id = ? AND owner = ?",
                    (rule_id, clean_owner),
                ).fetchone()
                serialized = _serialize_rule(row)
                conn.execute(
                    """
                    INSERT INTO handbook_rule_versions (
                        version_id, rule_id, owner, version, snapshot_json, change_note, created_at
                    ) VALUES (?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        version_id,
                        rule_id,
                        clean_owner,
                        _canonical_json(serialized),
                        clean_note or "initial",
                        now,
                    ),
                )
            logger.info(
                "handbook_rule_created",
                extra={"owner": clean_owner, "rule_id": rule_id, "layer": clean_layer},
            )
            return serialized
        finally:
            conn.close()


def update_handbook_rule(
    store: object,
    *,
    owner: str,
    rule_id: str,
    title: str | None = None,
    description: str | None = None,
    applicability_tags: Iterable[str] | None = None,
    condition: dict[str, Any] | None = None,
    action_guidance: str | None = None,
    status: str | None = None,
    change_note: str = "",
) -> dict[str, Any]:
    """Update a handbook rule, incrementing version and appending immutable history."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_rule_id = _require_str(rule_id, "rule_id", max_len=64)
    clean_note = _clean_optional_str(change_note, "change_note", max_len=_MAX_REASON_LEN)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            existing = conn.execute(
                "SELECT * FROM handbook_rules WHERE rule_id = ? AND owner = ?",
                (clean_rule_id, clean_owner),
            ).fetchone()
            if existing is None:
                raise HandbookError("手册规则不存在或无权访问", "rule_not_found", 404)

            new_title = (
                _require_str(title, "title", max_len=_MAX_TITLE_LEN)
                if title is not None
                else str(existing["title"])
            )
            new_desc = (
                _clean_optional_str(description, "description", max_len=_MAX_DESC_LEN)
                if description is not None
                else str(existing["description"])
            )
            new_tags = (
                _normalize_stages(applicability_tags)
                if applicability_tags is not None
                else json.loads(existing["applicability_tags_json"])
            )
            new_cond = (
                _validate_condition(condition)
                if condition is not None
                else json.loads(existing["condition_json"])
            )
            new_guidance = (
                _clean_optional_str(action_guidance, "action_guidance", max_len=_MAX_DESC_LEN)
                if action_guidance is not None
                else str(existing["action_guidance"])
            )
            new_status = str(existing["status"])
            if status is not None:
                if status not in {"active", "archived"}:
                    raise HandbookError("status 仅支持 active 或 archived", "invalid_status", 400)
                new_status = status

            next_version = int(existing["version"]) + 1
            now = _utc_now_iso()
            version_id = f"hbrv_{uuid4().hex[:12]}"

            with conn:
                conn.execute(
                    """
                    UPDATE handbook_rules
                    SET title = ?, description = ?, applicability_tags_json = ?,
                        condition_json = ?, action_guidance = ?, status = ?,
                        version = ?, updated_at = ?
                    WHERE rule_id = ? AND owner = ?
                    """,
                    (
                        new_title,
                        new_desc,
                        _canonical_json(new_tags),
                        _canonical_json(new_cond),
                        new_guidance,
                        new_status,
                        next_version,
                        now,
                        clean_rule_id,
                        clean_owner,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM handbook_rules WHERE rule_id = ? AND owner = ?",
                    (clean_rule_id, clean_owner),
                ).fetchone()
                serialized = _serialize_rule(row)
                conn.execute(
                    """
                    INSERT INTO handbook_rule_versions (
                        version_id, rule_id, owner, version, snapshot_json, change_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        clean_rule_id,
                        clean_owner,
                        next_version,
                        _canonical_json(serialized),
                        clean_note or f"update v{next_version}",
                        now,
                    ),
                )
            return serialized
        finally:
            conn.close()


def list_handbook_rules(
    store: object,
    *,
    owner: str,
    layer: str | None = None,
    stage: str | None = None,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    """List handbook rules owned by ``owner`` with optional layer and stage filters."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    if layer is not None and layer not in _LAYER_SET:
        raise HandbookError(f"无效的手册层级: {layer}", "invalid_layer", 400)
    if stage is not None and stage not in _STAGE_SET:
        raise HandbookError(f"无效的适用阶段: {stage}", "invalid_stage", 400)

    conn = _open_db(store)
    try:
        sql = "SELECT * FROM handbook_rules WHERE owner = ?"
        params: list[Any] = [clean_owner]
        if not include_archived:
            sql += " AND status = 'active'"
        if layer is not None:
            sql += " AND layer = ?"
            params.append(layer)
        sql += " ORDER BY CASE layer WHEN 'hard_red_line' THEN 0 WHEN 'pre_check_rule' THEN 1 WHEN 'scenario_playbook' THEN 2 ELSE 3 END, created_at DESC"
        rows = conn.execute(sql, params).fetchall()
        items = [_serialize_rule(row) for row in rows]
        if stage is not None:
            items = [item for item in items if stage in item["applicability_tags"]]
        return items
    finally:
        conn.close()


def get_rule_versions(store: object, *, owner: str, rule_id: str) -> list[dict[str, Any]]:
    """Return immutable version history for a handbook rule."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_rule_id = _require_str(rule_id, "rule_id", max_len=64)
    conn = _open_db(store)
    try:
        rows = conn.execute(
            """
            SELECT * FROM handbook_rule_versions
            WHERE owner = ? AND rule_id = ?
            ORDER BY version ASC
            """,
            (clean_owner, clean_rule_id),
        ).fetchall()
        return [
            {
                "version_id": str(row["version_id"]),
                "rule_id": str(row["rule_id"]),
                "version": int(row["version"]),
                "snapshot": json.loads(row["snapshot_json"]),
                "change_note": str(row["change_note"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]
    finally:
        conn.close()


def register_handbook_exception(
    store: object,
    *,
    owner: str,
    rule_id: str,
    target_scope: str,
    reason: str,
    expires_at: str,
) -> dict[str, Any]:
    """Register a scoped expiring exception for a NON-hard handbook rule.

    Hard red lines (``layer == "hard_red_line"``) can NEVER receive exceptions.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_rule_id = _require_str(rule_id, "rule_id", max_len=64)
    clean_scope = _require_str(target_scope, "target_scope", max_len=_MAX_SCOPE_LEN)
    clean_reason = _require_str(reason, "reason", max_len=_MAX_REASON_LEN)
    expires_dt = _parse_iso_utc(expires_at, "expires_at")
    now_dt = _utc_now()
    if expires_dt <= now_dt:
        raise HandbookError(
            "例外有效期 expires_at 必须晚于当前时间", "exception_already_expired", 400
        )

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            rule = conn.execute(
                "SELECT * FROM handbook_rules WHERE rule_id = ? AND owner = ?",
                (clean_rule_id, clean_owner),
            ).fetchone()
            if rule is None:
                raise HandbookError("手册规则不存在或无权访问", "rule_not_found", 404)
            if str(rule["layer"]) == "hard_red_line":
                logger.warning(
                    "handbook_hard_red_line_waiver_rejected",
                    extra={"owner": clean_owner, "rule_id": clean_rule_id},
                )
                raise HandbookError(
                    "硬红线规则（hard_red_line）禁止豁免或自动放松",
                    "hard_red_line_non_waivable",
                    409,
                )

            exception_id = f"hbex_{uuid4().hex[:12]}"
            now_iso = now_dt.isoformat(timespec="microseconds")
            expires_iso = expires_dt.isoformat(timespec="microseconds")
            with conn:
                conn.execute(
                    """
                    INSERT INTO handbook_exceptions (
                        exception_id, owner, rule_id, target_scope, reason,
                        expires_at, revoked, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        exception_id,
                        clean_owner,
                        clean_rule_id,
                        clean_scope,
                        clean_reason,
                        expires_iso,
                        now_iso,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM handbook_exceptions WHERE exception_id = ? AND owner = ?",
                    (exception_id, clean_owner),
                ).fetchone()
            return _serialize_exception(row, now=now_dt)
        finally:
            conn.close()


def list_handbook_exceptions(
    store: object, *, owner: str, active_only: bool = False
) -> list[dict[str, Any]]:
    """List scoped exceptions registered for ``owner``."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    now_dt = _utc_now()
    conn = _open_db(store)
    try:
        rows = conn.execute(
            """
            SELECT * FROM handbook_exceptions
            WHERE owner = ?
            ORDER BY created_at DESC
            """,
            (clean_owner,),
        ).fetchall()
        items = [_serialize_exception(row, now=now_dt) for row in rows]
        if active_only:
            items = [item for item in items if item["active"]]
        return items
    finally:
        conn.close()


def evaluate_against_handbook(
    store: object,
    *,
    owner: str,
    stage: str,
    context: dict[str, Any],
    target_scope: str = "",
) -> dict[str, Any]:
    """Evaluate a decision context against all applicable handbook rules for ``stage``.

    - Hard red lines block immediately and NEVER consult exceptions.
    - Non-hard rules check explicitly registered non-expired scoped exceptions.
    - Every evaluation is persisted to ``handbook_usage_audit``.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_stage = _require_str(stage, "stage", max_len=64)
    if clean_stage not in _STAGE_SET:
        raise HandbookError(
            f"无效的评估阶段: {clean_stage}，可选: {', '.join(APPLICABILITY_STAGES)}",
            "invalid_stage",
            400,
        )
    if not isinstance(context, dict):
        raise HandbookError("context 必须为字典对象", "invalid_context", 400)

    effective_scope = target_scope.strip()
    if not effective_scope:
        for candidate_key in ("target_scope", "symbol", "ticker", "project_id"):
            val = context.get(candidate_key)
            if isinstance(val, str) and val.strip():
                effective_scope = val.strip()[:_MAX_SCOPE_LEN]
                break

    now_dt = _utc_now()
    now_iso = now_dt.isoformat(timespec="microseconds")

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            rule_rows = conn.execute(
                """
                SELECT * FROM handbook_rules
                WHERE owner = ? AND status = 'active'
                ORDER BY CASE layer
                    WHEN 'hard_red_line' THEN 0
                    WHEN 'pre_check_rule' THEN 1
                    WHEN 'scenario_playbook' THEN 2
                    ELSE 3
                END, created_at ASC
                """,
                (clean_owner,),
            ).fetchall()

            exc_rows = conn.execute(
                """
                SELECT * FROM handbook_exceptions
                WHERE owner = ? AND revoked = 0
                ORDER BY expires_at DESC
                """,
                (clean_owner,),
            ).fetchall()
            active_exceptions_by_rule: dict[str, list[dict[str, Any]]] = {}
            for erow in exc_rows:
                exc_obj = _serialize_exception(erow, now=now_dt)
                if exc_obj["active"]:
                    active_exceptions_by_rule.setdefault(exc_obj["rule_id"], []).append(exc_obj)

            matched_rules: list[dict[str, Any]] = []
            hard_blocks: list[dict[str, Any]] = []
            warnings: list[dict[str, Any]] = []
            waived_rules: list[dict[str, Any]] = []
            advisories: list[dict[str, Any]] = []
            applied_exception_ids: list[str] = []

            for rrow in rule_rows:
                rule = _serialize_rule(rrow)
                if clean_stage not in rule["applicability_tags"]:
                    continue
                matched_rules.append(rule)
                cond = rule["condition"]
                if not cond:
                    advisories.append(
                        {
                            "rule_id": rule["rule_id"],
                            "layer": rule["layer"],
                            "title": rule["title"],
                            "action_guidance": rule["action_guidance"],
                            "reason": "清单提醒（无自动阈值条件）",
                        }
                    )
                    continue

                triggered, detail = _evaluate_condition(cond, context)
                if not triggered:
                    continue

                entry = {
                    "rule_id": rule["rule_id"],
                    "layer": rule["layer"],
                    "title": rule["title"],
                    "severity": rule["severity"],
                    "reason": detail or "触发规则条件",
                    "action_guidance": rule["action_guidance"],
                    "version": rule["version"],
                }

                # Q262-Q263: hard_red_line NEVER auto-relaxes and NEVER accepts exceptions.
                if rule["layer"] == "hard_red_line":
                    hard_blocks.append(entry)
                    continue

                matched_exc = None
                if effective_scope:
                    for exc_obj in active_exceptions_by_rule.get(rule["rule_id"], []):
                        if exc_obj["target_scope"] == effective_scope:
                            matched_exc = exc_obj
                            break
                if matched_exc is not None:
                    applied_exception_ids.append(matched_exc["exception_id"])
                    waived_rules.append(
                        {
                            **entry,
                            "exception_id": matched_exc["exception_id"],
                            "target_scope": matched_exc["target_scope"],
                            "exception_reason": matched_exc["reason"],
                            "expires_at": matched_exc["expires_at"],
                        }
                    )
                else:
                    warnings.append(entry)

            blocked = len(hard_blocks) > 0
            decision = "blocked" if blocked else ("warning" if warnings else "pass")
            audit_id = f"hbaud_{uuid4().hex[:12]}"
            matched_ids = [r["rule_id"] for r in matched_rules]
            violated_ids = [r["rule_id"] for r in hard_blocks] + [r["rule_id"] for r in warnings]
            context_summary = {
                "keys": sorted(str(k) for k in context)[:32],
                "target_scope": effective_scope,
            }

            with conn:
                conn.execute(
                    """
                    INSERT INTO handbook_usage_audit (
                        audit_id, owner, stage, target_scope, blocked,
                        matched_rule_ids_json, violated_rule_ids_json,
                        applied_exception_ids_json, context_summary_json, evaluated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audit_id,
                        clean_owner,
                        clean_stage,
                        effective_scope,
                        1 if blocked else 0,
                        _canonical_json(matched_ids),
                        _canonical_json(violated_ids),
                        _canonical_json(applied_exception_ids),
                        _canonical_json(context_summary),
                        now_iso,
                    ),
                )

            logger.info(
                "handbook_evaluated",
                extra={
                    "owner": clean_owner,
                    "stage": clean_stage,
                    "blocked": blocked,
                    "hard_blocks": len(hard_blocks),
                    "warnings": len(warnings),
                    "waived": len(waived_rules),
                },
            )
            return {
                "audit_id": audit_id,
                "owner": clean_owner,
                "stage": clean_stage,
                "target_scope": effective_scope,
                "blocked": blocked,
                "decision": decision,
                "matched_count": len(matched_rules),
                "hard_blocks": hard_blocks,
                "warnings": warnings,
                "waived_rules": waived_rules,
                "advisories": advisories,
                "evaluated_at": now_iso,
            }
        finally:
            conn.close()


def list_handbook_audit(store: object, *, owner: str, limit: int = 50) -> list[dict[str, Any]]:
    """Return recent handbook evaluation audit entries for ``owner``."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    safe_limit = max(1, min(int(limit), 200))
    conn = _open_db(store)
    try:
        rows = conn.execute(
            """
            SELECT * FROM handbook_usage_audit
            WHERE owner = ?
            ORDER BY evaluated_at DESC
            LIMIT ?
            """,
            (clean_owner, safe_limit),
        ).fetchall()
        return [
            {
                "audit_id": str(row["audit_id"]),
                "owner": str(row["owner"]),
                "stage": str(row["stage"]),
                "target_scope": str(row["target_scope"]),
                "blocked": bool(row["blocked"]),
                "matched_rule_ids": json.loads(row["matched_rule_ids_json"]),
                "violated_rule_ids": json.loads(row["violated_rule_ids_json"]),
                "applied_exception_ids": json.loads(row["applied_exception_ids_json"]),
                "context_summary": json.loads(row["context_summary_json"]),
                "evaluated_at": str(row["evaluated_at"]),
            }
            for row in rows
        ]
    finally:
        conn.close()


def get_handbook_summary(store: object, *, owner: str) -> dict[str, Any]:
    """Return compact tenant-scoped KPI counts for the Personal Investment Handbook."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    rules = list_handbook_rules(store, owner=clean_owner, include_archived=False)
    exceptions = list_handbook_exceptions(store, owner=clean_owner, active_only=True)
    audits = list_handbook_audit(store, owner=clean_owner, limit=200)
    by_layer = {layer: 0 for layer in RULE_LAYERS}
    for r in rules:
        by_layer[r["layer"]] = by_layer.get(r["layer"], 0) + 1
    return {
        "total_active_rules": len(rules),
        "hard_red_line_count": by_layer["hard_red_line"],
        "by_layer": by_layer,
        "active_exceptions_count": len(exceptions),
        "evaluation_count": len(audits),
        "blocked_evaluation_count": sum(1 for a in audits if a["blocked"]),
    }
