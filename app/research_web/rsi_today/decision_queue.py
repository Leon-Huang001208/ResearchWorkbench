"""Tenant-isolated Today Command Deck persistence: decisions, merged events & checkpoints.

Implements Q219, Q221, Q222, Q223, Q330, Q333, Q334, Q335:
- Independent human decisions (`today_decisions`) with Q219/Q330 priority ranking
  (hard risk & deadline first, then impact, evidence reliability, actionability),
  3-level reading sharing a single `as_of` & `status` (Q223), default consequences,
  restart conditions, and an immutable append-only resolution audit log.
- Deterministic change-event deduplication (`today_events`) keyed by
  `(owner, source_event_key, version_hash)`: absorbs duplicate reprints while
  preserving all impacted links & independent action items, and re-surfaces on
  material revision (Q222/Q334).
- One-click interrupt checkpoints (`today_checkpoints`) for resuming interrupted
  research work (Q335).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import stat
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_today_command.sqlite3"

DECISION_CATEGORIES: tuple[str, ...] = (
    "risk_override",
    "research_promotion",
    "simulation_approval",
    "ambiguity_resolution",
    "forecast_settlement",
    "budget_exception",
)
_DECISION_CATEGORY_SET = frozenset(DECISION_CATEGORIES)

DECISION_STATUSES: tuple[str, ...] = (
    "pending",
    "approved",
    "deferred",
    "rejected",
    "need_evidence",
)
_DECISION_STATUS_SET = frozenset(DECISION_STATUSES)

RESOLUTION_STATUSES: tuple[str, ...] = (
    "approved",
    "deferred",
    "rejected",
    "need_evidence",
)
_RESOLUTION_STATUS_SET = frozenset(RESOLUTION_STATUSES)

EVENT_CATEGORIES: tuple[str, ...] = (
    "market",
    "fundamental",
    "risk",
    "data",
    "research",
    "policy",
    "simulation",
)
_EVENT_CATEGORY_SET = frozenset(EVENT_CATEGORIES)

EVENT_SEVERITIES: tuple[str, ...] = ("critical", "high", "medium", "low")
_EVENT_SEVERITY_SET = frozenset(EVENT_SEVERITIES)
_SEVERITY_WEIGHT: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}

CHECKPOINT_WORK_KINDS: tuple[str, ...] = (
    "draft",
    "forecast",
    "simulation",
    "report",
    "decision",
    "research",
)
_CHECKPOINT_WORK_KIND_SET = frozenset(CHECKPOINT_WORK_KINDS)

CHECKPOINT_STATUSES: tuple[str, ...] = ("active", "resumed", "completed")
_CHECKPOINT_STATUS_SET = frozenset(CHECKPOINT_STATUSES)

_CATEGORY_RISK_FLOOR: dict[str, int] = {
    "risk_override": 2,
    "budget_exception": 1,
    "simulation_approval": 1,
    "forecast_settlement": 1,
    "research_promotion": 0,
    "ambiguity_resolution": 0,
}

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SAFE_HREF_PREFIXES = ("#/", "/", "http://", "https://")
_MAX_LIMIT = 500
_MAX_JSON_BYTES = 64 * 1024

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS today_decisions (
    decision_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    summary_1m TEXT NOT NULL,
    brief_5m TEXT NOT NULL,
    deep_evidence_json TEXT NOT NULL,
    as_of TEXT NOT NULL,
    hard_risk_level INTEGER NOT NULL,
    impact_score INTEGER NOT NULL,
    evidence_reliability REAL NOT NULL,
    actionability_score INTEGER NOT NULL,
    priority_rank REAL NOT NULL,
    estimated_minutes INTEGER NOT NULL,
    deadline_at TEXT,
    default_consequence TEXT NOT NULL,
    restart_condition TEXT NOT NULL,
    impacted_links_json TEXT NOT NULL,
    source_event_key TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS today_decision_audit (
    audit_id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL REFERENCES today_decisions(decision_id),
    owner TEXT NOT NULL,
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    rationale TEXT NOT NULL,
    restart_condition TEXT NOT NULL,
    actor TEXT NOT NULL,
    resolved_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS today_events (
    event_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    source_event_key TEXT NOT NULL,
    version_hash TEXT NOT NULL,
    revision_count INTEGER NOT NULL DEFAULT 1,
    merge_count INTEGER NOT NULL DEFAULT 1,
    source_name TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    summary_1m TEXT NOT NULL,
    brief_5m TEXT NOT NULL,
    deep_evidence_json TEXT NOT NULL,
    as_of TEXT NOT NULL,
    impacted_links_json TEXT NOT NULL,
    action_items_json TEXT NOT NULL,
    material_revision_note TEXT NOT NULL,
    resurfaced INTEGER NOT NULL DEFAULT 0,
    superseded INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    UNIQUE(owner, source_event_key, version_hash)
);

CREATE TABLE IF NOT EXISTS today_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    work_kind TEXT NOT NULL,
    work_ref_id TEXT NOT NULL,
    title TEXT NOT NULL,
    route_href TEXT NOT NULL,
    context_note TEXT NOT NULL,
    next_action TEXT NOT NULL,
    state_snapshot_json TEXT NOT NULL,
    estimated_minutes INTEGER NOT NULL DEFAULT 10,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resumed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_today_decisions_owner_status
    ON today_decisions(owner, status, priority_rank DESC, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_today_decision_audit_owner_dec
    ON today_decision_audit(owner, decision_id, resolved_at ASC);

CREATE INDEX IF NOT EXISTS idx_today_events_owner_key
    ON today_events(owner, source_event_key, revision_count DESC);

CREATE INDEX IF NOT EXISTS idx_today_events_owner_active
    ON today_events(owner, superseded, last_seen_at DESC);

CREATE INDEX IF NOT EXISTS idx_today_checkpoints_owner_status
    ON today_checkpoints(owner, status, updated_at DESC);

CREATE TRIGGER IF NOT EXISTS trg_today_decision_audit_immutable_update
BEFORE UPDATE ON today_decision_audit
BEGIN
    SELECT RAISE(ABORT, 'today_decision_audit_is_append_only');
END;

CREATE TRIGGER IF NOT EXISTS trg_today_decision_audit_immutable_delete
BEFORE DELETE ON today_decision_audit
BEGIN
    SELECT RAISE(ABORT, 'today_decision_audit_is_append_only');
END;
"""


def _is_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & reparse_flag)


def today_db_path(store: Any) -> Path:
    """Resolve the Today Command Deck SQLite database path under `store.root`."""
    root = getattr(store, "root", None)
    if root is None:
        raise ValueError("store.root is required")
    root_path = Path(root)
    if _is_reparse(root_path):
        raise ValueError("store.root cannot be a symlink or reparse point")
    db_path = root_path / DB_FILENAME
    if _is_reparse(db_path):
        raise ValueError("today command database path cannot be a symlink")
    return db_path


@contextmanager
def _store_write_lock(store: Any):
    lock_obj = getattr(store, "write_lock", None)
    if lock_obj is not None:
        lock_obj.acquire()
    try:
        yield
    finally:
        if lock_obj is not None:
            lock_obj.release()


@contextmanager
def _connect(store: Any):
    db_path = today_db_path(store)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.executescript(_SCHEMA_SQL)
        yield conn
    except sqlite3.Error as exc:
        log.error("rsi_today_sqlite_error: %s", type(exc).__name__)
        raise
    finally:
        conn.close()


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _utc_now_iso() -> str:
    return _utc_now().isoformat(timespec="seconds")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _require_text(
    value: Any,
    field_name: str,
    *,
    max_len: int = 256,
    allow_newlines: bool = False,
) -> str:
    _require(isinstance(value, str), f"{field_name} must be a string")
    cleaned = value.strip()
    _require(bool(cleaned), f"{field_name} is required")
    _require(len(cleaned) <= max_len, f"{field_name} exceeds maximum length ({max_len})")
    _require(
        not _CONTROL_CHAR_RE.search(cleaned),
        f"{field_name} contains disallowed control characters",
    )
    if not allow_newlines:
        _require("\n" not in cleaned and "\r" not in cleaned, f"{field_name} must be single-line")
    return cleaned


def _clean_optional_text(
    value: Any,
    field_name: str,
    *,
    max_len: int = 4000,
    allow_newlines: bool = True,
) -> str:
    if value is None:
        return ""
    _require(isinstance(value, str), f"{field_name} must be a string")
    cleaned = value.strip()
    _require(len(cleaned) <= max_len, f"{field_name} exceeds maximum length ({max_len})")
    _require(
        not _CONTROL_CHAR_RE.search(cleaned),
        f"{field_name} contains disallowed control characters",
    )
    if not allow_newlines:
        _require("\n" not in cleaned and "\r" not in cleaned, f"{field_name} must be single-line")
    return cleaned


def _validate_int_range(
    value: Any,
    field_name: str,
    *,
    min_value: int,
    max_value: int,
) -> int:
    _require(
        type(value) is int and min_value <= value <= max_value,
        f"{field_name} must be an integer between {min_value} and {max_value}",
    )
    return int(value)


def _validate_float_range(
    value: Any,
    field_name: str,
    *,
    min_value: float,
    max_value: float,
) -> float:
    _require(
        not isinstance(value, bool) and isinstance(value, (int, float)),
        f"{field_name} must be a finite number",
    )
    num = float(value)
    _require(
        math.isfinite(num) and min_value <= num <= max_value,
        f"{field_name} must be between {min_value} and {max_value}",
    )
    return num


def _parse_iso_datetime(raw: str, field_name: str) -> datetime:
    cleaned = _require_text(raw, field_name, max_len=64, allow_newlines=False)
    if len(cleaned) == 10:
        try:
            d = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise ValueError(f"invalid {field_name}: expected YYYY-MM-DD or ISO-8601") from exc
        return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=UTC)
    normalized = f"{cleaned[:-1]}+00:00" if cleaned.endswith("Z") else cleaned
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"invalid {field_name}: expected YYYY-MM-DD or ISO-8601") from exc
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _validate_optional_iso(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    _require(isinstance(value, str), f"{field_name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        return None
    _parse_iso_datetime(cleaned, field_name)
    return cleaned


def _validate_safe_href(value: Any, field_name: str = "href") -> str:
    cleaned = _clean_optional_text(value, field_name, max_len=512, allow_newlines=False)
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if not any(lowered.startswith(prefix) for prefix in _SAFE_HREF_PREFIXES):
        raise ValueError(f"unsafe {field_name}: must start with #/, /, http://, or https://")
    return cleaned


def _validate_json_payload(value: Any, field_name: str) -> Any:
    if value is None:
        return {}
    try:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be valid JSON without NaN/Inf") from exc
    _require(
        len(encoded.encode("utf-8")) <= _MAX_JSON_BYTES,
        f"{field_name} exceeds maximum serialized size",
    )
    return json.loads(encoded)


def _validate_impacted_links(links: Any) -> list[dict[str, str]]:
    if links is None:
        return []
    _require(isinstance(links, list), "impacted_links must be a list")
    _require(len(links) <= 64, "impacted_links cannot exceed 64 items")
    normalized: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in links:
        _require(isinstance(item, dict), "each impacted_link must be an object")
        kind = _require_text(item.get("kind"), "impacted_link.kind", max_len=48)
        item_id = _require_text(item.get("id"), "impacted_link.id", max_len=128)
        label = _require_text(item.get("label"), "impacted_link.label", max_len=200)
        href = _validate_safe_href(item.get("href", ""), "impacted_link.href")
        key = (kind, item_id)
        if key not in seen:
            seen.add(key)
            normalized.append({"kind": kind, "id": item_id, "label": label, "href": href})
    return normalized


def _validate_action_items(items: Any) -> list[dict[str, str]]:
    if items is None:
        return []
    _require(isinstance(items, list), "action_items must be a list")
    _require(len(items) <= 64, "action_items cannot exceed 64 items")
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for idx, item in enumerate(items):
        _require(isinstance(item, dict), "each action_item must be an object")
        label = _require_text(item.get("label"), "action_item.label", max_len=240)
        raw_id = item.get("action_id") or item.get("id")
        action_id = (
            _require_text(raw_id, "action_item.action_id", max_len=128)
            if raw_id is not None and str(raw_id).strip()
            else f"act_{hashlib.sha256(f'{idx}:{label}'.encode()).hexdigest()[:12]}"
        )
        owner_hint = _clean_optional_text(
            item.get("owner_hint", ""), "action_item.owner_hint", max_len=128, allow_newlines=False
        )
        href = _validate_safe_href(item.get("href", ""), "action_item.href")
        status = (
            _clean_optional_text(
                item.get("status", "open"), "action_item.status", max_len=32, allow_newlines=False
            )
            or "open"
        )
        if action_id not in seen:
            seen.add(action_id)
            normalized.append(
                {
                    "action_id": action_id,
                    "label": label,
                    "owner_hint": owner_hint,
                    "href": href,
                    "status": status,
                }
            )
    return normalized


def _merge_impacted_links(
    existing: list[dict[str, str]], incoming: list[dict[str, str]]
) -> list[dict[str, str]]:
    merged: dict[tuple[str, str], dict[str, str]] = {}
    order: list[tuple[str, str]] = []
    for item in [*existing, *incoming]:
        key = (item["kind"], item["id"])
        if key not in merged:
            order.append(key)
            merged[key] = dict(item)
        else:
            # Prefer non-empty href/label updates while keeping original identity
            if item.get("href") and not merged[key].get("href"):
                merged[key]["href"] = item["href"]
            if item.get("label"):
                merged[key]["label"] = item["label"]
    return [merged[key] for key in order][:64]


def _merge_action_items(
    existing: list[dict[str, str]], incoming: list[dict[str, str]]
) -> list[dict[str, str]]:
    merged: dict[str, dict[str, str]] = {}
    order: list[str] = []
    for item in [*existing, *incoming]:
        key = item["action_id"]
        if key not in merged:
            order.append(key)
            merged[key] = dict(item)
        else:
            if item.get("href") and not merged[key].get("href"):
                merged[key]["href"] = item["href"]
    return [merged[key] for key in order][:64]


def compute_priority_rank(
    *,
    category: str,
    hard_risk_level: int,
    deadline_at: str | None,
    impact_score: int,
    evidence_reliability: float,
    actionability_score: int,
    now_dt: datetime | None = None,
) -> tuple[float, dict[str, Any]]:
    """Compute Q219/Q330 deterministic priority rank.

    Strict ordering:
      1. Hard risk level (0..3) & deadline urgency (overdue > <=4h > <=24h > <=72h > later > none)
      2. Decision impact (1..5)
      3. Evidence reliability (0.0..1.0)
      4. Actionability (1..5)
    """
    ref_now = now_dt or _utc_now()
    effective_risk = max(hard_risk_level, _CATEGORY_RISK_FLOOR.get(category, 0))
    effective_risk = max(0, min(3, effective_risk))

    overdue = False
    deadline_tier = 0
    hours_remaining: float | None = None
    if deadline_at:
        deadline_dt = _parse_iso_datetime(deadline_at, "deadline_at")
        delta_hours = (deadline_dt - ref_now).total_seconds() / 3600.0
        hours_remaining = round(delta_hours, 2)
        if delta_hours < 0:
            overdue = True
            deadline_tier = 5
        elif delta_hours <= 4.0:
            deadline_tier = 4
        elif delta_hours <= 24.0:
            deadline_tier = 3
        elif delta_hours <= 72.0:
            deadline_tier = 2
        else:
            deadline_tier = 1

    # Lexicographically weighted score preserving exact Q219/Q330 precedence:
    # - Hard risk:       0 / 1000 / 2000 / 3000
    # - Deadline tier:   0 / 100 / 200 / 300 / 400 / 500
    # - Impact (1..5):   10..50
    # - Evidence (0..1): 0.00..9.00
    # - Actionability:   0.10..0.50
    score = round(
        effective_risk * 1000.0
        + deadline_tier * 100.0
        + impact_score * 10.0
        + evidence_reliability * 9.0
        + actionability_score * 0.1,
        3,
    )
    breakdown = {
        "hard_risk_level": effective_risk,
        "deadline_tier": deadline_tier,
        "overdue": overdue,
        "hours_remaining": hours_remaining,
        "impact_score": impact_score,
        "evidence_reliability": round(evidence_reliability, 3),
        "actionability_score": actionability_score,
    }
    return score, breakdown


def _build_reading_layers(
    *,
    summary_1m: str,
    brief_5m: str,
    deep_evidence: Any,
    as_of: str,
    status: str,
) -> dict[str, dict[str, Any]]:
    """Build Q223 3-level reading views strictly sharing identical `as_of` and `status`."""
    effective_5m = brief_5m or summary_1m
    return {
        "1m": {
            "depth": "1m",
            "as_of": as_of,
            "status": status,
            "summary": summary_1m,
        },
        "5m": {
            "depth": "5m",
            "as_of": as_of,
            "status": status,
            "summary": summary_1m,
            "brief": effective_5m,
        },
        "deep": {
            "depth": "deep",
            "as_of": as_of,
            "status": status,
            "summary": summary_1m,
            "brief": effective_5m,
            "evidence": deep_evidence,
        },
    }


def _row_to_decision(
    row: sqlite3.Row,
    audit_rows: list[sqlite3.Row],
    *,
    now_dt: datetime,
) -> dict[str, Any]:
    deep_evidence = json.loads(row["deep_evidence_json"])
    impacted_links = json.loads(row["impacted_links_json"])
    as_of = row["as_of"]
    status = row["status"]
    priority_rank, priority_breakdown = compute_priority_rank(
        category=row["category"],
        hard_risk_level=int(row["hard_risk_level"]),
        deadline_at=row["deadline_at"],
        impact_score=int(row["impact_score"]),
        evidence_reliability=float(row["evidence_reliability"]),
        actionability_score=int(row["actionability_score"]),
        now_dt=now_dt,
    )
    audit_log = [
        {
            "audit_id": a["audit_id"],
            "decision_id": a["decision_id"],
            "from_status": a["from_status"],
            "to_status": a["to_status"],
            "rationale": a["rationale"],
            "restart_condition": a["restart_condition"],
            "actor": a["actor"],
            "resolved_at": a["resolved_at"],
        }
        for a in audit_rows
    ]
    return {
        "decision_id": row["decision_id"],
        "owner": row["owner"],
        "category": row["category"],
        "title": row["title"],
        "summary_1m": row["summary_1m"],
        "brief_5m": row["brief_5m"],
        "deep_evidence": deep_evidence,
        "as_of": as_of,
        "reading_layers": _build_reading_layers(
            summary_1m=row["summary_1m"],
            brief_5m=row["brief_5m"],
            deep_evidence=deep_evidence,
            as_of=as_of,
            status=status,
        ),
        "priority_rank": priority_rank,
        "priority_breakdown": priority_breakdown,
        "hard_risk_level": priority_breakdown["hard_risk_level"],
        "impact_score": int(row["impact_score"]),
        "evidence_reliability": float(row["evidence_reliability"]),
        "actionability_score": int(row["actionability_score"]),
        "estimated_minutes": int(row["estimated_minutes"]),
        "deadline_at": row["deadline_at"],
        "overdue": bool(status == "pending" and priority_breakdown["overdue"]),
        "default_consequence": row["default_consequence"],
        "restart_condition": row["restart_condition"],
        "impacted_links": impacted_links,
        "source_event_key": row["source_event_key"],
        "status": status,
        "audit_log": audit_log,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    deep_evidence = json.loads(row["deep_evidence_json"])
    impacted_links = json.loads(row["impacted_links_json"])
    action_items = json.loads(row["action_items_json"])
    as_of = row["as_of"]
    status = (
        "superseded"
        if bool(row["superseded"])
        else ("resurfaced" if bool(row["resurfaced"]) else "active")
    )
    return {
        "event_id": row["event_id"],
        "owner": row["owner"],
        "source_event_key": row["source_event_key"],
        "version_hash": row["version_hash"],
        "revision_count": int(row["revision_count"]),
        "merge_count": int(row["merge_count"]),
        "source_name": row["source_name"],
        "category": row["category"],
        "severity": row["severity"],
        "title": row["title"],
        "summary_1m": row["summary_1m"],
        "brief_5m": row["brief_5m"],
        "deep_evidence": deep_evidence,
        "as_of": as_of,
        "status": status,
        "reading_layers": _build_reading_layers(
            summary_1m=row["summary_1m"],
            brief_5m=row["brief_5m"],
            deep_evidence=deep_evidence,
            as_of=as_of,
            status=status,
        ),
        "impacted_links": impacted_links,
        "impact_fanout_count": len(impacted_links),
        "action_items": action_items,
        "independent_action_count": len(action_items),
        "material_revision_note": row["material_revision_note"],
        "resurfaced": bool(row["resurfaced"]),
        "superseded": bool(row["superseded"]),
        "first_seen_at": row["first_seen_at"],
        "last_seen_at": row["last_seen_at"],
    }


def _row_to_checkpoint(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "checkpoint_id": row["checkpoint_id"],
        "owner": row["owner"],
        "work_kind": row["work_kind"],
        "work_ref_id": row["work_ref_id"],
        "title": row["title"],
        "route_href": row["route_href"],
        "context_note": row["context_note"],
        "next_action": row["next_action"],
        "state_snapshot": json.loads(row["state_snapshot_json"]),
        "estimated_minutes": int(row["estimated_minutes"]),
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "resumed_at": row["resumed_at"],
    }


def enqueue_decision(
    store: Any,
    *,
    owner: str,
    category: str,
    title: str,
    summary_1m: str,
    brief_5m: str = "",
    deep_evidence: Any = None,
    as_of: str | None = None,
    hard_risk_level: int | None = None,
    impact_score: int = 3,
    evidence_reliability: float = 0.7,
    actionability_score: int = 3,
    estimated_minutes: int = 5,
    deadline_at: str | None = None,
    default_consequence: str = "",
    restart_condition: str = "",
    impacted_links: list[dict[str, str]] | None = None,
    source_event_key: str | None = None,
) -> dict[str, Any]:
    """Enqueue an independent human decision item scoped to `owner`."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_category = _require_text(category, "category", max_len=64)
    if clean_category not in _DECISION_CATEGORY_SET:
        raise ValueError(f"unsupported decision category: {clean_category}")
    clean_title = _require_text(title, "title", max_len=240)
    clean_summary_1m = _require_text(summary_1m, "summary_1m", max_len=1000, allow_newlines=True)
    clean_brief_5m = (
        _clean_optional_text(brief_5m, "brief_5m", max_len=4000, allow_newlines=True)
        or clean_summary_1m
    )
    clean_evidence = _validate_json_payload(deep_evidence, "deep_evidence")
    clean_as_of = _validate_optional_iso(as_of, "as_of") or _utc_now_iso()
    clean_deadline = _validate_optional_iso(deadline_at, "deadline_at")

    default_risk = _CATEGORY_RISK_FLOOR.get(clean_category, 0)
    clean_risk = (
        default_risk
        if hard_risk_level is None
        else _validate_int_range(hard_risk_level, "hard_risk_level", min_value=0, max_value=3)
    )
    clean_impact = _validate_int_range(impact_score, "impact_score", min_value=1, max_value=5)
    clean_reliability = _validate_float_range(
        evidence_reliability, "evidence_reliability", min_value=0.0, max_value=1.0
    )
    clean_actionability = _validate_int_range(
        actionability_score, "actionability_score", min_value=1, max_value=5
    )
    clean_est_minutes = _validate_int_range(
        estimated_minutes, "estimated_minutes", min_value=1, max_value=240
    )
    clean_consequence = (
        _clean_optional_text(
            default_consequence, "default_consequence", max_len=1000, allow_newlines=True
        )
        or "逾期未决将保持现状并阻断下游自动流转"
    )
    clean_restart = _clean_optional_text(
        restart_condition, "restart_condition", max_len=1000, allow_newlines=True
    )
    clean_links = _validate_impacted_links(impacted_links)
    clean_event_key = (
        _clean_optional_text(
            source_event_key, "source_event_key", max_len=160, allow_newlines=False
        )
        or None
    )

    now_dt = _utc_now()
    now_iso = now_dt.isoformat(timespec="seconds")
    priority_rank, _ = compute_priority_rank(
        category=clean_category,
        hard_risk_level=clean_risk,
        deadline_at=clean_deadline,
        impact_score=clean_impact,
        evidence_reliability=clean_reliability,
        actionability_score=clean_actionability,
        now_dt=now_dt,
    )
    decision_id = f"dec_{uuid4().hex[:16]}"

    with _store_write_lock(store), _connect(store) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO today_decisions (
                    decision_id, owner, category, title, summary_1m, brief_5m,
                    deep_evidence_json, as_of, hard_risk_level, impact_score,
                    evidence_reliability, actionability_score, priority_rank,
                    estimated_minutes, deadline_at, default_consequence,
                    restart_condition, impacted_links_json, source_event_key,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    clean_owner,
                    clean_category,
                    clean_title,
                    clean_summary_1m,
                    clean_brief_5m,
                    json.dumps(clean_evidence, ensure_ascii=False, sort_keys=True),
                    clean_as_of,
                    clean_risk,
                    clean_impact,
                    clean_reliability,
                    clean_actionability,
                    priority_rank,
                    clean_est_minutes,
                    clean_deadline,
                    clean_consequence,
                    clean_restart,
                    json.dumps(clean_links, ensure_ascii=False),
                    clean_event_key,
                    "pending",
                    now_iso,
                    now_iso,
                ),
            )
        row = conn.execute(
            "SELECT * FROM today_decisions WHERE decision_id = ? AND owner = ?",
            (decision_id, clean_owner),
        ).fetchone()

    log.info(
        "rsi_today_decision_enqueued owner=%s decision_id=%s category=%s rank=%.3f",
        clean_owner,
        decision_id,
        clean_category,
        priority_rank,
    )
    assert row is not None
    return _row_to_decision(row, [], now_dt=now_dt)


def resolve_decision(
    store: Any,
    *,
    owner: str,
    decision_id: str,
    status: str,
    rationale: str,
    restart_condition: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Resolve an independent decision and append an immutable audit log entry."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_id = _require_text(decision_id, "decision_id", max_len=128)
    clean_status = _require_text(status, "status", max_len=32).lower()
    if clean_status not in _RESOLUTION_STATUS_SET:
        raise ValueError(f"unsupported resolution status: {clean_status}")
    clean_rationale = _require_text(rationale, "rationale", max_len=2000, allow_newlines=True)
    clean_restart_input = _clean_optional_text(
        restart_condition, "restart_condition", max_len=1000, allow_newlines=True
    )
    clean_actor = (
        _clean_optional_text(actor, "actor", max_len=128, allow_newlines=False) or clean_owner
    )

    now_dt = _utc_now()
    now_iso = now_dt.isoformat(timespec="seconds")
    audit_id = f"aud_{uuid4().hex[:16]}"

    with _store_write_lock(store), _connect(store) as conn:
        row = conn.execute(
            "SELECT * FROM today_decisions WHERE decision_id = ? AND owner = ?",
            (clean_id, clean_owner),
        ).fetchone()
        if row is None:
            log.warning(
                "rsi_today_decision_not_found owner=%s decision_id=%s",
                clean_owner,
                clean_id,
            )
            raise KeyError("decision_not_found")

        from_status = str(row["status"])
        if from_status in ("approved", "rejected"):
            raise ValueError(f"decision already finalized with status={from_status}")

        effective_restart = clean_restart_input or str(row["restart_condition"] or "")
        if clean_status in ("deferred", "need_evidence") and not effective_restart:
            effective_restart = "补充关键证据或触发条件满足后重新进入待决队列"

        with conn:
            conn.execute(
                """
                UPDATE today_decisions
                SET status = ?, restart_condition = ?, updated_at = ?
                WHERE decision_id = ? AND owner = ?
                """,
                (clean_status, effective_restart, now_iso, clean_id, clean_owner),
            )
            conn.execute(
                """
                INSERT INTO today_decision_audit (
                    audit_id, decision_id, owner, from_status, to_status,
                    rationale, restart_condition, actor, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    clean_id,
                    clean_owner,
                    from_status,
                    clean_status,
                    clean_rationale,
                    effective_restart,
                    clean_actor,
                    now_iso,
                ),
            )

        updated = conn.execute(
            "SELECT * FROM today_decisions WHERE decision_id = ? AND owner = ?",
            (clean_id, clean_owner),
        ).fetchone()
        audits = conn.execute(
            """
            SELECT * FROM today_decision_audit
            WHERE decision_id = ? AND owner = ?
            ORDER BY resolved_at ASC, audit_id ASC
            """,
            (clean_id, clean_owner),
        ).fetchall()

    log.info(
        "rsi_today_decision_resolved owner=%s decision_id=%s from=%s to=%s",
        clean_owner,
        clean_id,
        from_status,
        clean_status,
    )
    assert updated is not None
    return _row_to_decision(updated, audits, now_dt=now_dt)


def get_decision(
    store: Any,
    *,
    owner: str,
    decision_id: str,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Fetch a single tenant-scoped decision with its immutable audit trail."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_id = _require_text(decision_id, "decision_id", max_len=128)
    now_dt = _parse_iso_datetime(as_of, "as_of") if as_of else _utc_now()
    if not today_db_path(store).is_file():
        raise KeyError("decision_not_found")
    with _connect(store) as conn:
        row = conn.execute(
            "SELECT * FROM today_decisions WHERE decision_id = ? AND owner = ?",
            (clean_id, clean_owner),
        ).fetchone()
        if row is None:
            raise KeyError("decision_not_found")
        audits = conn.execute(
            """
            SELECT * FROM today_decision_audit
            WHERE decision_id = ? AND owner = ?
            ORDER BY resolved_at ASC, audit_id ASC
            """,
            (clean_id, clean_owner),
        ).fetchall()
    return _row_to_decision(row, audits, now_dt=now_dt)


def list_decisions(
    store: Any,
    *,
    owner: str,
    status: str | None = None,
    category: str | None = None,
    limit: int = 100,
    as_of: str | None = None,
) -> list[dict[str, Any]]:
    """List tenant-scoped decisions strictly ordered by Q219/Q330 priority rank."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_status: str | None = None
    if status is not None and status.strip() and status.strip().lower() != "all":
        lowered = status.strip().lower()
        if lowered not in _DECISION_STATUS_SET:
            raise ValueError(f"unsupported decision status filter: {status}")
        clean_status = lowered

    clean_category: str | None = None
    if category is not None and category.strip():
        cat = category.strip()
        if cat not in _DECISION_CATEGORY_SET:
            raise ValueError(f"unsupported decision category filter: {category}")
        clean_category = cat

    clean_limit = _validate_int_range(limit, "limit", min_value=1, max_value=_MAX_LIMIT)
    now_dt = _parse_iso_datetime(as_of, "as_of") if as_of else _utc_now()

    if not today_db_path(store).is_file():
        return []

    clauses = ["owner = ?"]
    params: list[Any] = [clean_owner]
    if clean_status is not None:
        clauses.append("status = ?")
        params.append(clean_status)
    if clean_category is not None:
        clauses.append("category = ?")
        params.append(clean_category)

    where_sql = " AND ".join(clauses)
    with _connect(store) as conn:
        rows = conn.execute(
            f"SELECT * FROM today_decisions WHERE {where_sql}",
            params,
        ).fetchall()
        if not rows:
            return []
        decision_ids = [str(r["decision_id"]) for r in rows]
        placeholders = ",".join("?" for _ in decision_ids)
        audit_rows = conn.execute(
            f"""
            SELECT * FROM today_decision_audit
            WHERE owner = ? AND decision_id IN ({placeholders})
            ORDER BY resolved_at ASC, audit_id ASC
            """,
            [clean_owner, *decision_ids],
        ).fetchall()

    audits_by_id: dict[str, list[sqlite3.Row]] = {}
    for a in audit_rows:
        audits_by_id.setdefault(str(a["decision_id"]), []).append(a)

    items = [
        _row_to_decision(row, audits_by_id.get(str(row["decision_id"]), []), now_dt=now_dt)
        for row in rows
    ]
    # Re-sort dynamically using freshly computed priority_rank (reflects live deadline urgency)
    items.sort(
        key=lambda item: (
            -float(item["priority_rank"]),
            item["deadline_at"] or "9999-12-31T23:59:59+00:00",
            item["created_at"],
            item["decision_id"],
        )
    )
    return items[:clean_limit]


def ingest_change_event(
    store: Any,
    *,
    owner: str,
    source_event_key: str,
    title: str,
    summary_1m: str,
    version_hash: str | None = None,
    source_name: str = "workspace",
    category: str = "research",
    severity: str = "medium",
    brief_5m: str = "",
    deep_evidence: Any = None,
    as_of: str | None = None,
    impacted_links: list[dict[str, str]] | None = None,
    action_items: list[dict[str, str]] | None = None,
    material_revision_note: str = "",
) -> dict[str, Any]:
    """Ingest a change alert with deterministic dedup & material revision re-surfacing (Q222/Q334)."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_key = _require_text(source_event_key, "source_event_key", max_len=160)
    clean_title = _require_text(title, "title", max_len=240)
    clean_summary_1m = _require_text(summary_1m, "summary_1m", max_len=1000, allow_newlines=True)
    clean_brief_5m = (
        _clean_optional_text(brief_5m, "brief_5m", max_len=4000, allow_newlines=True)
        or clean_summary_1m
    )
    clean_source = _require_text(source_name, "source_name", max_len=128)
    clean_category = _require_text(category, "category", max_len=32).lower()
    if clean_category not in _EVENT_CATEGORY_SET:
        raise ValueError(f"unsupported event category: {clean_category}")
    clean_severity = _require_text(severity, "severity", max_len=16).lower()
    if clean_severity not in _EVENT_SEVERITY_SET:
        raise ValueError(f"unsupported event severity: {clean_severity}")

    clean_evidence = _validate_json_payload(deep_evidence, "deep_evidence")
    clean_as_of = _validate_optional_iso(as_of, "as_of") or _utc_now_iso()
    clean_links = _validate_impacted_links(impacted_links)
    clean_actions = _validate_action_items(action_items)
    clean_rev_note = _clean_optional_text(
        material_revision_note, "material_revision_note", max_len=1000, allow_newlines=True
    )

    if version_hash is not None and str(version_hash).strip():
        clean_version_hash = _require_text(version_hash, "version_hash", max_len=128)
    else:
        canonical = json.dumps(
            {
                "title": clean_title,
                "summary_1m": clean_summary_1m,
                "brief_5m": clean_brief_5m,
                "deep_evidence": clean_evidence,
                "category": clean_category,
                "severity": clean_severity,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        clean_version_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]

    now_iso = _utc_now_iso()

    with _store_write_lock(store), _connect(store) as conn:
        exact = conn.execute(
            """
            SELECT * FROM today_events
            WHERE owner = ? AND source_event_key = ? AND version_hash = ?
            """,
            (clean_owner, clean_key, clean_version_hash),
        ).fetchone()

        if exact is not None:
            merged_links = _merge_impacted_links(
                json.loads(exact["impacted_links_json"]), clean_links
            )
            merged_actions = _merge_action_items(
                json.loads(exact["action_items_json"]), clean_actions
            )
            new_merge_count = int(exact["merge_count"]) + 1
            with conn:
                conn.execute(
                    """
                    UPDATE today_events
                    SET merge_count = ?,
                        impacted_links_json = ?,
                        action_items_json = ?,
                        last_seen_at = ?
                    WHERE event_id = ? AND owner = ?
                    """,
                    (
                        new_merge_count,
                        json.dumps(merged_links, ensure_ascii=False),
                        json.dumps(merged_actions, ensure_ascii=False),
                        now_iso,
                        exact["event_id"],
                        clean_owner,
                    ),
                )
            updated = conn.execute(
                "SELECT * FROM today_events WHERE event_id = ? AND owner = ?",
                (exact["event_id"], clean_owner),
            ).fetchone()
            assert updated is not None
            result = _row_to_event(updated)
            result["dedup_status"] = "merged_duplicate"
            log.info(
                "rsi_today_event_merged owner=%s key=%s version=%s merge_count=%d fanout=%d",
                clean_owner,
                clean_key,
                clean_version_hash[:12],
                new_merge_count,
                len(merged_links),
            )
            return result

        # Check for prior revisions of the same source_event_key
        prior_rows = conn.execute(
            """
            SELECT * FROM today_events
            WHERE owner = ? AND source_event_key = ?
            ORDER BY revision_count DESC, last_seen_at DESC
            """,
            (clean_owner, clean_key),
        ).fetchall()

        event_id = f"evt_{uuid4().hex[:16]}"
        if prior_rows:
            latest_prior = prior_rows[0]
            revision_count = int(latest_prior["revision_count"]) + 1
            carried_links = _merge_impacted_links(
                json.loads(latest_prior["impacted_links_json"]), clean_links
            )
            carried_actions = _merge_action_items(
                json.loads(latest_prior["action_items_json"]), clean_actions
            )
            rev_note = (
                clean_rev_note
                or f"实质修订 #{revision_count}（较前版 {str(latest_prior['version_hash'])[:8]} 更新）"
            )
            resurfaced_flag = 1
            dedup_status = "material_revision_resurfaced"
        else:
            revision_count = 1
            carried_links = clean_links
            carried_actions = clean_actions
            rev_note = clean_rev_note
            resurfaced_flag = 0
            dedup_status = "created"

        with conn:
            if prior_rows:
                conn.execute(
                    """
                    UPDATE today_events
                    SET superseded = 1
                    WHERE owner = ? AND source_event_key = ?
                    """,
                    (clean_owner, clean_key),
                )
            conn.execute(
                """
                INSERT INTO today_events (
                    event_id, owner, source_event_key, version_hash, revision_count,
                    merge_count, source_name, category, severity, title,
                    summary_1m, brief_5m, deep_evidence_json, as_of,
                    impacted_links_json, action_items_json, material_revision_note,
                    resurfaced, superseded, first_seen_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    clean_owner,
                    clean_key,
                    clean_version_hash,
                    revision_count,
                    1,
                    clean_source,
                    clean_category,
                    clean_severity,
                    clean_title,
                    clean_summary_1m,
                    clean_brief_5m,
                    json.dumps(clean_evidence, ensure_ascii=False, sort_keys=True),
                    clean_as_of,
                    json.dumps(carried_links, ensure_ascii=False),
                    json.dumps(carried_actions, ensure_ascii=False),
                    rev_note,
                    resurfaced_flag,
                    0,
                    now_iso,
                    now_iso,
                ),
            )

        created = conn.execute(
            "SELECT * FROM today_events WHERE event_id = ? AND owner = ?",
            (event_id, clean_owner),
        ).fetchone()

    assert created is not None
    result = _row_to_event(created)
    result["dedup_status"] = dedup_status
    log.info(
        "rsi_today_event_ingested owner=%s key=%s status=%s rev=%d fanout=%d",
        clean_owner,
        clean_key,
        dedup_status,
        revision_count,
        len(carried_links),
    )
    return result


def list_change_events(
    store: Any,
    *,
    owner: str,
    include_superseded: bool = False,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """List tenant-scoped merged change events ordered by severity & recency."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_limit = _validate_int_range(limit, "limit", min_value=1, max_value=_MAX_LIMIT)
    if not today_db_path(store).is_file():
        return []

    clauses = ["owner = ?"]
    params: list[Any] = [clean_owner]
    if not include_superseded:
        clauses.append("superseded = 0")

    where_sql = " AND ".join(clauses)
    with _connect(store) as conn:
        rows = conn.execute(
            f"SELECT * FROM today_events WHERE {where_sql}",
            params,
        ).fetchall()

    items = [_row_to_event(row) for row in rows]
    items.sort(
        key=lambda ev: (
            -int(ev["resurfaced"]),
            -_SEVERITY_WEIGHT.get(ev["severity"], 0),
            ev["last_seen_at"],
            ev["event_id"],
        )
    )
    # Most recent first within same resurfaced/severity bucket
    items.sort(
        key=lambda ev: (
            int(ev["resurfaced"]),
            _SEVERITY_WEIGHT.get(ev["severity"], 0),
            ev["last_seen_at"],
        ),
        reverse=True,
    )
    return items[:clean_limit]


def save_interrupt_checkpoint(
    store: Any,
    *,
    owner: str,
    work_kind: str,
    work_ref_id: str,
    title: str,
    route_href: str = "#/today",
    context_note: str = "",
    next_action: str = "",
    state_snapshot: Any = None,
    estimated_minutes: int = 10,
    checkpoint_id: str | None = None,
) -> dict[str, Any]:
    """Save an interrupt recovery checkpoint for one-click continuation (Q335)."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_kind = _require_text(work_kind, "work_kind", max_len=32).lower()
    if clean_kind not in _CHECKPOINT_WORK_KIND_SET:
        raise ValueError(f"unsupported checkpoint work_kind: {clean_kind}")
    clean_ref_id = _require_text(work_ref_id, "work_ref_id", max_len=128)
    clean_title = _require_text(title, "title", max_len=240)
    clean_href = _validate_safe_href(route_href or "#/today", "route_href") or "#/today"
    clean_context = _clean_optional_text(
        context_note, "context_note", max_len=2000, allow_newlines=True
    )
    clean_next = _clean_optional_text(next_action, "next_action", max_len=1000, allow_newlines=True)
    clean_snapshot = _validate_json_payload(state_snapshot, "state_snapshot")
    clean_est = _validate_int_range(
        estimated_minutes, "estimated_minutes", min_value=1, max_value=240
    )
    now_iso = _utc_now_iso()

    with _store_write_lock(store), _connect(store) as conn:
        if checkpoint_id is not None and checkpoint_id.strip():
            clean_chk_id = _require_text(checkpoint_id, "checkpoint_id", max_len=128)
            existing = conn.execute(
                "SELECT * FROM today_checkpoints WHERE checkpoint_id = ? AND owner = ?",
                (clean_chk_id, clean_owner),
            ).fetchone()
            if existing is None:
                raise KeyError("checkpoint_not_found")
            with conn:
                conn.execute(
                    """
                    UPDATE today_checkpoints
                    SET work_kind = ?, work_ref_id = ?, title = ?, route_href = ?,
                        context_note = ?, next_action = ?, state_snapshot_json = ?,
                        estimated_minutes = ?, status = 'active', updated_at = ?
                    WHERE checkpoint_id = ? AND owner = ?
                    """,
                    (
                        clean_kind,
                        clean_ref_id,
                        clean_title,
                        clean_href,
                        clean_context,
                        clean_next,
                        json.dumps(clean_snapshot, ensure_ascii=False, sort_keys=True),
                        clean_est,
                        now_iso,
                        clean_chk_id,
                        clean_owner,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM today_checkpoints WHERE checkpoint_id = ? AND owner = ?",
                (clean_chk_id, clean_owner),
            ).fetchone()
        else:
            clean_chk_id = f"chk_{uuid4().hex[:16]}"
            with conn:
                conn.execute(
                    """
                    INSERT INTO today_checkpoints (
                        checkpoint_id, owner, work_kind, work_ref_id, title,
                        route_href, context_note, next_action, state_snapshot_json,
                        estimated_minutes, status, created_at, updated_at, resumed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, NULL)
                    """,
                    (
                        clean_chk_id,
                        clean_owner,
                        clean_kind,
                        clean_ref_id,
                        clean_title,
                        clean_href,
                        clean_context,
                        clean_next,
                        json.dumps(clean_snapshot, ensure_ascii=False, sort_keys=True),
                        clean_est,
                        now_iso,
                        now_iso,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM today_checkpoints WHERE checkpoint_id = ? AND owner = ?",
                (clean_chk_id, clean_owner),
            ).fetchone()

    log.info(
        "rsi_today_checkpoint_saved owner=%s checkpoint_id=%s kind=%s ref=%s",
        clean_owner,
        clean_chk_id,
        clean_kind,
        clean_ref_id,
    )
    assert row is not None
    return _row_to_checkpoint(row)


def resume_checkpoint(
    store: Any,
    *,
    owner: str,
    checkpoint_id: str,
    mark_completed: bool = False,
) -> dict[str, Any]:
    """Resume (or complete) a saved interrupt checkpoint scoped to `owner` (Q335)."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_chk_id = _require_text(checkpoint_id, "checkpoint_id", max_len=128)
    now_iso = _utc_now_iso()
    target_status = "completed" if mark_completed else "resumed"

    if not today_db_path(store).is_file():
        raise KeyError("checkpoint_not_found")

    with _store_write_lock(store), _connect(store) as conn:
        existing = conn.execute(
            "SELECT * FROM today_checkpoints WHERE checkpoint_id = ? AND owner = ?",
            (clean_chk_id, clean_owner),
        ).fetchone()
        if existing is None:
            raise KeyError("checkpoint_not_found")
        with conn:
            conn.execute(
                """
                UPDATE today_checkpoints
                SET status = ?, resumed_at = ?, updated_at = ?
                WHERE checkpoint_id = ? AND owner = ?
                """,
                (target_status, now_iso, now_iso, clean_chk_id, clean_owner),
            )
        row = conn.execute(
            "SELECT * FROM today_checkpoints WHERE checkpoint_id = ? AND owner = ?",
            (clean_chk_id, clean_owner),
        ).fetchone()

    log.info(
        "rsi_today_checkpoint_resumed owner=%s checkpoint_id=%s status=%s",
        clean_owner,
        clean_chk_id,
        target_status,
    )
    assert row is not None
    return _row_to_checkpoint(row)


def list_checkpoints(
    store: Any,
    *,
    owner: str,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List tenant-scoped interrupt checkpoints ordered by most recently updated."""
    clean_owner = _require_text(owner, "owner", max_len=128)
    clean_limit = _validate_int_range(limit, "limit", min_value=1, max_value=_MAX_LIMIT)
    clean_status: str | None = None
    if status is not None and status.strip() and status.strip().lower() != "all":
        lowered = status.strip().lower()
        if lowered not in _CHECKPOINT_STATUS_SET:
            raise ValueError(f"unsupported checkpoint status filter: {status}")
        clean_status = lowered

    if not today_db_path(store).is_file():
        return []

    clauses = ["owner = ?"]
    params: list[Any] = [clean_owner]
    if clean_status is not None:
        clauses.append("status = ?")
        params.append(clean_status)

    where_sql = " AND ".join(clauses)
    with _connect(store) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM today_checkpoints
            WHERE {where_sql}
            ORDER BY updated_at DESC, checkpoint_id DESC
            LIMIT ?
            """,
            [*params, clean_limit],
        ).fetchall()
    return [_row_to_checkpoint(row) for row in rows]
