"""Tenant-isolated SQLite persistence, permission intersection, atomic budget ledger & kill-switch.

Implements hard governance gates for Q37, Q43, Q49, and Q585–Q592:
- Reusable authorization templates with expiration, immediate revocation, and strict
  subtask permission intersection (a child scope can NEVER widen parent permissions).
- Atomic budget reservation, idempotent actual cost settlement (`settlement_id`),
  release on cancel, and automatic pause on unknown/unbounded cost.
- Graded project/global kill-switch that blocks new dispatches while preserving
  in-flight receipts/settlements and requiring explicit human resume.
"""

from __future__ import annotations

import json
import logging
import os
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

DB_FILENAME = "rsi_autopilot.sqlite3"
_FALLBACK_LOCK = RLock()

SUPPORTED_CURRENCIES: tuple[str, ...] = ("CNY", "USD")
# Ordered from strictest to loosest:
# A = offline / zero external egress, B = local-only default, C = redacted external allowed.
CLOUD_EGRESS_POLICIES: tuple[str, ...] = ("A", "B", "C")
_EGRESS_RANK: dict[str, int] = {"A": 0, "B": 1, "C": 2}

DEFAULT_ALLOWED_SOURCES: tuple[str, ...] = (
    "local_draft",
    "local_catalog",
    "datahub_local",
    "public_filings",
)

DEFAULT_ALLOWED_ACTIONS: tuple[str, ...] = (
    "intake_evidence",
    "data_coverage_check",
    "reproduction_experiment",
    "independent_verify",
    "red_team_challenge",
    "ic_deliberation",
    "human_decision_gate",
)

FORBIDDEN_AUTONOMOUS_ACTIONS: frozenset[str] = frozenset(
    {
        "live_trade",
        "broker_execute",
        "auto_sim_start",
        "auto_promote_live",
        "unbounded_paid_call",
    }
)

DEFAULT_MONTHLY_LIMIT_CENTS = 50000  # 500.00 CNY
DEFAULT_PROJECT_LIMIT_CENTS = 10000  # 100.00 CNY
DEFAULT_SINGLE_RUN_LIMIT_CENTS = 2500  # 25.00 CNY

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS budget_policies (
    owner TEXT PRIMARY KEY,
    currency TEXT NOT NULL DEFAULT 'CNY',
    monthly_limit_cents INTEGER NOT NULL DEFAULT 50000,
    project_limit_cents INTEGER NOT NULL DEFAULT 10000,
    single_run_limit_cents INTEGER NOT NULL DEFAULT 2500,
    cloud_egress_policy TEXT NOT NULL DEFAULT 'B',
    allowed_sources_json TEXT NOT NULL,
    allowed_actions_json TEXT NOT NULL,
    pause_on_unknown_cost INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_templates (
    template_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    parent_template_id TEXT,
    allowed_sources_json TEXT NOT NULL,
    allowed_actions_json TEXT NOT NULL,
    cloud_egress_policy TEXT NOT NULL DEFAULT 'B',
    monthly_limit_cents INTEGER NOT NULL,
    project_limit_cents INTEGER NOT NULL,
    single_run_limit_cents INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'CNY',
    expires_at TEXT,
    revoked INTEGER NOT NULL DEFAULT 0,
    revoked_at TEXT,
    revoke_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auth_templates_owner
    ON auth_templates(owner, created_at DESC);

CREATE TABLE IF NOT EXISTS budget_reservations (
    reservation_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    mandate_id TEXT,
    step_key TEXT NOT NULL DEFAULT '',
    currency TEXT NOT NULL DEFAULT 'CNY',
    estimated_cents INTEGER NOT NULL,
    actual_cents INTEGER,
    status TEXT NOT NULL,
    settlement_id TEXT,
    month_bucket TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    settled_at TEXT,
    UNIQUE(owner, settlement_id)
);

CREATE INDEX IF NOT EXISTS idx_budget_res_owner_month
    ON budget_reservations(owner, month_bucket, status);

CREATE INDEX IF NOT EXISTS idx_budget_res_owner_mandate
    ON budget_reservations(owner, mandate_id, status);

CREATE TABLE IF NOT EXISTS kill_switches (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    scope TEXT NOT NULL,
    project_id TEXT NOT NULL DEFAULT '',
    paused INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    paused_at TEXT,
    resumed_at TEXT,
    resumed_by TEXT,
    resume_note TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kill_switches_owner
    ON kill_switches(owner, scope, project_id);

CREATE TABLE IF NOT EXISTS mandates (
    mandate_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    trigger_type TEXT NOT NULL,
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    question_fingerprint TEXT NOT NULL,
    draft_id TEXT,
    sources_json TEXT NOT NULL,
    template_id TEXT,
    effective_permissions_json TEXT NOT NULL,
    budget_cap_cents INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'CNY',
    status TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    halt_reason TEXT NOT NULL DEFAULT '',
    decision_packet_json TEXT,
    duplicate_of TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mandates_owner_created
    ON mandates(owner, created_at DESC, mandate_id DESC);

CREATE INDEX IF NOT EXISTS idx_mandates_owner_fingerprint
    ON mandates(owner, question_fingerprint);

CREATE TABLE IF NOT EXISTS mandate_tasks (
    task_id TEXT PRIMARY KEY,
    mandate_id TEXT NOT NULL REFERENCES mandates(mandate_id),
    owner TEXT NOT NULL,
    stage_key TEXT NOT NULL,
    stage_order INTEGER NOT NULL,
    title TEXT NOT NULL,
    assigned_role TEXT NOT NULL,
    depends_on_json TEXT NOT NULL,
    status TEXT NOT NULL,
    estimated_cents INTEGER NOT NULL DEFAULT 0,
    actual_cents INTEGER NOT NULL DEFAULT 0,
    reservation_id TEXT,
    output_summary TEXT NOT NULL DEFAULT '',
    artifacts_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT,
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_mandate_tasks_mandate
    ON mandate_tasks(owner, mandate_id, stage_order ASC);

CREATE TABLE IF NOT EXISTS specialist_memos (
    memo_id TEXT PRIMARY KEY,
    mandate_id TEXT NOT NULL REFERENCES mandates(mandate_id),
    owner TEXT NOT NULL,
    stage_key TEXT NOT NULL,
    role_id TEXT NOT NULL,
    author_id TEXT NOT NULL,
    stance TEXT NOT NULL,
    summary TEXT NOT NULL,
    evidence_refs_json TEXT NOT NULL,
    counter_evidence TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_specialist_memos_mandate
    ON specialist_memos(owner, mandate_id, created_at ASC);

CREATE TABLE IF NOT EXISTS ic_reviews (
    review_id TEXT PRIMARY KEY,
    mandate_id TEXT NOT NULL REFERENCES mandates(mandate_id),
    owner TEXT NOT NULL,
    votes_json TEXT NOT NULL,
    consensus TEXT NOT NULL,
    red_team_objection TEXT NOT NULL,
    minority_opinions_json TEXT NOT NULL,
    human_approval_required INTEGER NOT NULL DEFAULT 1,
    live_or_sim_granted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ic_reviews_mandate
    ON ic_reviews(owner, mandate_id, created_at DESC);

CREATE TABLE IF NOT EXISTS human_decisions (
    decision_id TEXT PRIMARY KEY,
    mandate_id TEXT NOT NULL REFERENCES mandates(mandate_id),
    owner TEXT NOT NULL,
    decision TEXT NOT NULL,
    rationale TEXT NOT NULL,
    resume_conditions TEXT NOT NULL DEFAULT '',
    decided_by TEXT NOT NULL,
    auto_live_trading_granted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_human_decisions_mandate
    ON human_decisions(owner, mandate_id, created_at DESC);

CREATE TRIGGER IF NOT EXISTS trg_human_decisions_no_update
BEFORE UPDATE ON human_decisions
BEGIN
    SELECT RAISE(ABORT, 'human_decisions_table_is_immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_human_decisions_no_delete
BEFORE DELETE ON human_decisions
BEGIN
    SELECT RAISE(ABORT, 'human_decisions_table_is_immutable');
END;
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def current_month_bucket() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def require_owner(owner: str) -> str:
    cleaned = owner.strip() if isinstance(owner, str) else ""
    if not cleaned or cleaned == "__unidentified_tenant__":
        raise StoreError("缺少有效租户身份", "autopilot_identity_required", 403)
    return cleaned


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    raw = ts.strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise StoreError(
            "时间格式无效，请使用 ISO-8601 UTC 时间", "invalid_timestamp", 422
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _validate_positive_int(value: Any, field_name: str, *, allow_zero: bool = False) -> int:
    if type(value) is not int:
        raise StoreError(f"{field_name} 必须为整数（分）", "invalid_budget_amount", 422)
    if allow_zero:
        if value < 0:
            raise StoreError(f"{field_name} 不能为负数", "invalid_budget_amount", 422)
    elif value <= 0:
        raise StoreError(f"{field_name} 必须大于 0", "invalid_budget_amount", 422)
    return value


def _normalize_string_list(
    values: list[str] | tuple[str, ...] | None, fallback: tuple[str, ...]
) -> list[str]:
    if values is None:
        return list(fallback)
    seen: list[str] = []
    for item in values:
        if isinstance(item, str):
            clean = item.strip()
            if clean and clean not in seen:
                seen.append(clean)
    return seen


def _db_path(store: Any) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise StoreError("存储根目录不可用", "store_root_missing", 500)
    base = Path(root).resolve()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base / DB_FILENAME


def _store_lock(store: Any) -> RLock:
    return getattr(store, "write_lock", _FALLBACK_LOCK)


def _harden_db_file(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        log.debug("rsi_autopilot_chmod_skipped path=%s", path)


@contextmanager
def connect_db(store: Any, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    """Open the per-store WAL SQLite database with strict transaction discipline."""
    db_file = _db_path(store)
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
            _harden_db_file(db_file)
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


def _default_policy(owner: str) -> dict[str, Any]:
    return {
        "owner": owner,
        "currency": "CNY",
        "monthly_limit_cents": DEFAULT_MONTHLY_LIMIT_CENTS,
        "project_limit_cents": DEFAULT_PROJECT_LIMIT_CENTS,
        "single_run_limit_cents": DEFAULT_SINGLE_RUN_LIMIT_CENTS,
        "cloud_egress_policy": "B",
        "allowed_sources": list(DEFAULT_ALLOWED_SOURCES),
        "allowed_actions": list(DEFAULT_ALLOWED_ACTIONS),
        "pause_on_unknown_cost": True,
        "updated_at": None,
    }


def _row_to_policy(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "owner": row["owner"],
        "currency": row["currency"],
        "monthly_limit_cents": int(row["monthly_limit_cents"]),
        "project_limit_cents": int(row["project_limit_cents"]),
        "single_run_limit_cents": int(row["single_run_limit_cents"]),
        "cloud_egress_policy": row["cloud_egress_policy"],
        "allowed_sources": json.loads(row["allowed_sources_json"]),
        "allowed_actions": json.loads(row["allowed_actions_json"]),
        "pause_on_unknown_cost": bool(row["pause_on_unknown_cost"]),
        "updated_at": row["updated_at"],
    }


def _get_policy_conn(conn: sqlite3.Connection, owner: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM budget_policies WHERE owner = ?", (owner,)).fetchone()
    return _row_to_policy(row) if row is not None else _default_policy(owner)


def get_budget_policy(store: Any, *, owner: str) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        return _get_policy_conn(conn, clean_owner)


def configure_budget_policy(
    store: Any,
    *,
    owner: str,
    monthly_limit_cents: int,
    project_limit_cents: int,
    single_run_limit_cents: int,
    currency: str = "CNY",
    cloud_egress_policy: str = "B",
    allowed_sources: list[str] | None = None,
    allowed_actions: list[str] | None = None,
    pause_on_unknown_cost: bool = True,
) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    monthly = _validate_positive_int(monthly_limit_cents, "monthly_limit_cents")
    project = _validate_positive_int(project_limit_cents, "project_limit_cents")
    single = _validate_positive_int(single_run_limit_cents, "single_run_limit_cents")
    if project > monthly:
        raise StoreError("单项目预算上限不能高于月度总预算", "invalid_budget_hierarchy", 422)
    if single > project:
        raise StoreError("单次运行预算上限不能高于单项目预算", "invalid_budget_hierarchy", 422)
    if currency not in SUPPORTED_CURRENCIES:
        raise StoreError("仅支持 CNY 或 USD 币种", "invalid_currency", 422)
    if cloud_egress_policy not in CLOUD_EGRESS_POLICIES:
        raise StoreError("外发策略仅支持 A / B / C", "invalid_egress_policy", 422)

    sources = _normalize_string_list(allowed_sources, DEFAULT_ALLOWED_SOURCES)
    raw_actions = _normalize_string_list(allowed_actions, DEFAULT_ALLOWED_ACTIONS)
    actions = [a for a in raw_actions if a not in FORBIDDEN_AUTONOMOUS_ACTIONS]
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            INSERT INTO budget_policies (
                owner, currency, monthly_limit_cents, project_limit_cents,
                single_run_limit_cents, cloud_egress_policy, allowed_sources_json,
                allowed_actions_json, pause_on_unknown_cost, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(owner) DO UPDATE SET
                currency = excluded.currency,
                monthly_limit_cents = excluded.monthly_limit_cents,
                project_limit_cents = excluded.project_limit_cents,
                single_run_limit_cents = excluded.single_run_limit_cents,
                cloud_egress_policy = excluded.cloud_egress_policy,
                allowed_sources_json = excluded.allowed_sources_json,
                allowed_actions_json = excluded.allowed_actions_json,
                pause_on_unknown_cost = excluded.pause_on_unknown_cost,
                updated_at = excluded.updated_at
            """,
            (
                clean_owner,
                currency,
                monthly,
                project,
                single,
                cloud_egress_policy,
                json.dumps(sources, ensure_ascii=False),
                json.dumps(actions, ensure_ascii=False),
                1 if pause_on_unknown_cost else 0,
                ts,
            ),
        )
        policy = _get_policy_conn(conn, clean_owner)
    log.info(
        "rsi_autopilot_budget_policy_updated owner=%s currency=%s monthly=%d project=%d single=%d",
        clean_owner,
        currency,
        monthly,
        project,
        single,
    )
    return policy


def intersect_permissions(
    parent_scope: dict[str, Any],
    child_scope: dict[str, Any],
) -> dict[str, Any]:
    """Enforce Q585 strict permission intersection: subtasks can NEVER widen parent scope."""
    p_sources = _normalize_string_list(parent_scope.get("allowed_sources"), DEFAULT_ALLOWED_SOURCES)
    c_sources_raw = child_scope.get("allowed_sources")
    if c_sources_raw is None:
        c_sources = list(p_sources)
    else:
        c_sources = _normalize_string_list(c_sources_raw, ())
    p_source_set = set(p_sources)
    effective_sources = [s for s in c_sources if s in p_source_set]

    p_actions = [
        a
        for a in _normalize_string_list(
            parent_scope.get("allowed_actions"), DEFAULT_ALLOWED_ACTIONS
        )
        if a not in FORBIDDEN_AUTONOMOUS_ACTIONS
    ]
    c_actions_raw = child_scope.get("allowed_actions")
    if c_actions_raw is None:
        c_actions = list(p_actions)
    else:
        c_actions = _normalize_string_list(c_actions_raw, ())
    p_action_set = set(p_actions)
    effective_actions = [
        a for a in c_actions if a in p_action_set and a not in FORBIDDEN_AUTONOMOUS_ACTIONS
    ]

    p_egress = str(parent_scope.get("cloud_egress_policy") or "B")
    c_egress = str(child_scope.get("cloud_egress_policy") or p_egress)
    if p_egress not in _EGRESS_RANK or c_egress not in _EGRESS_RANK:
        raise StoreError("外发策略仅支持 A / B / C", "invalid_egress_policy", 422)
    effective_egress = p_egress if _EGRESS_RANK[p_egress] <= _EGRESS_RANK[c_egress] else c_egress

    def _min_cap(key: str, default: int) -> int:
        p_val = int(parent_scope.get(key, default))
        c_raw = child_scope.get(key)
        if c_raw is None:
            return p_val
        c_val = int(c_raw)
        return min(p_val, c_val)

    monthly_cap = _min_cap("monthly_limit_cents", DEFAULT_MONTHLY_LIMIT_CENTS)
    project_cap = min(monthly_cap, _min_cap("project_limit_cents", DEFAULT_PROJECT_LIMIT_CENTS))
    single_cap = min(
        project_cap, _min_cap("single_run_limit_cents", DEFAULT_SINGLE_RUN_LIMIT_CENTS)
    )

    p_exp = _parse_iso(parent_scope.get("expires_at"))
    c_exp = _parse_iso(child_scope.get("expires_at"))
    if p_exp and c_exp:
        eff_exp = min(p_exp, c_exp).isoformat().replace("+00:00", "Z")
    elif p_exp:
        eff_exp = p_exp.isoformat().replace("+00:00", "Z")
    elif c_exp:
        eff_exp = c_exp.isoformat().replace("+00:00", "Z")
    else:
        eff_exp = None

    revoked = bool(parent_scope.get("revoked", False)) or bool(child_scope.get("revoked", False))
    denied_sources = [s for s in c_sources if s not in p_source_set]
    denied_actions = [
        a for a in c_actions if a not in p_action_set or a in FORBIDDEN_AUTONOMOUS_ACTIONS
    ]

    return {
        "allowed_sources": effective_sources,
        "allowed_actions": effective_actions,
        "cloud_egress_policy": effective_egress,
        "monthly_limit_cents": monthly_cap,
        "project_limit_cents": project_cap,
        "single_run_limit_cents": single_cap,
        "currency": str(parent_scope.get("currency") or child_scope.get("currency") or "CNY"),
        "expires_at": eff_exp,
        "revoked": revoked,
        "widening_blocked": {
            "denied_sources": denied_sources,
            "denied_actions": denied_actions,
            "egress_clamped": c_egress != effective_egress,
        },
    }


def _row_to_template(row: sqlite3.Row) -> dict[str, Any]:
    expires_at = row["expires_at"]
    exp_dt = _parse_iso(expires_at) if expires_at else None
    is_expired = bool(exp_dt is not None and exp_dt <= datetime.now(UTC))
    revoked = bool(row["revoked"])
    return {
        "template_id": row["template_id"],
        "owner": row["owner"],
        "name": row["name"],
        "parent_template_id": row["parent_template_id"],
        "allowed_sources": json.loads(row["allowed_sources_json"]),
        "allowed_actions": json.loads(row["allowed_actions_json"]),
        "cloud_egress_policy": row["cloud_egress_policy"],
        "monthly_limit_cents": int(row["monthly_limit_cents"]),
        "project_limit_cents": int(row["project_limit_cents"]),
        "single_run_limit_cents": int(row["single_run_limit_cents"]),
        "currency": row["currency"],
        "expires_at": expires_at,
        "revoked": revoked,
        "revoked_at": row["revoked_at"],
        "revoke_reason": row["revoke_reason"],
        "expired": is_expired,
        "active": (not revoked) and (not is_expired),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_auth_template(
    store: Any,
    *,
    owner: str,
    name: str,
    allowed_sources: list[str] | None = None,
    allowed_actions: list[str] | None = None,
    cloud_egress_policy: str = "B",
    monthly_limit_cents: int | None = None,
    project_limit_cents: int | None = None,
    single_run_limit_cents: int | None = None,
    currency: str = "CNY",
    expires_at: str | None = None,
    parent_template_id: str | None = None,
) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    clean_name = name.strip() if isinstance(name, str) else ""
    if not clean_name:
        raise StoreError("授权模板名称不能为空", "invalid_template", 422)
    if currency not in SUPPORTED_CURRENCIES:
        raise StoreError("仅支持 CNY 或 USD 币种", "invalid_currency", 422)
    if cloud_egress_policy not in CLOUD_EGRESS_POLICIES:
        raise StoreError("外发策略仅支持 A / B / C", "invalid_egress_policy", 422)
    parsed_exp = _parse_iso(expires_at)
    exp_str = parsed_exp.isoformat().replace("+00:00", "Z") if parsed_exp else None

    with connect_db(store, write=True) as conn:
        policy = _get_policy_conn(conn, clean_owner)
        parent_scope: dict[str, Any] = policy
        clean_parent_id = parent_template_id.strip() if isinstance(parent_template_id, str) else ""
        if clean_parent_id:
            parent_row = conn.execute(
                "SELECT * FROM auth_templates WHERE template_id = ? AND owner = ?",
                (clean_parent_id, clean_owner),
            ).fetchone()
            if parent_row is None:
                raise StoreError("父级授权模板不存在", "template_not_found", 404)
            parent_tpl = _row_to_template(parent_row)
            if not parent_tpl["active"]:
                raise StoreError("父级授权模板已失效或已吊销", "template_inactive", 409)
            parent_scope = parent_tpl

        child_scope = {
            "allowed_sources": allowed_sources,
            "allowed_actions": allowed_actions,
            "cloud_egress_policy": cloud_egress_policy,
            "monthly_limit_cents": (
                _validate_positive_int(monthly_limit_cents, "monthly_limit_cents")
                if monthly_limit_cents is not None
                else parent_scope["monthly_limit_cents"]
            ),
            "project_limit_cents": (
                _validate_positive_int(project_limit_cents, "project_limit_cents")
                if project_limit_cents is not None
                else parent_scope["project_limit_cents"]
            ),
            "single_run_limit_cents": (
                _validate_positive_int(single_run_limit_cents, "single_run_limit_cents")
                if single_run_limit_cents is not None
                else parent_scope["single_run_limit_cents"]
            ),
            "currency": currency,
            "expires_at": exp_str,
        }
        effective = intersect_permissions(parent_scope, child_scope)
        template_id = f"tpl_{uuid4().hex[:12]}"
        ts = now_iso()
        conn.execute(
            """
            INSERT INTO auth_templates (
                template_id, owner, name, parent_template_id,
                allowed_sources_json, allowed_actions_json, cloud_egress_policy,
                monthly_limit_cents, project_limit_cents, single_run_limit_cents,
                currency, expires_at, revoked, revoked_at, revoke_reason,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, '', ?, ?)
            """,
            (
                template_id,
                clean_owner,
                clean_name,
                clean_parent_id or None,
                json.dumps(effective["allowed_sources"], ensure_ascii=False),
                json.dumps(effective["allowed_actions"], ensure_ascii=False),
                effective["cloud_egress_policy"],
                effective["monthly_limit_cents"],
                effective["project_limit_cents"],
                effective["single_run_limit_cents"],
                effective["currency"],
                effective["expires_at"],
                ts,
                ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM auth_templates WHERE template_id = ? AND owner = ?",
            (template_id, clean_owner),
        ).fetchone()
    assert row is not None
    result = _row_to_template(row)
    result["widening_blocked"] = effective["widening_blocked"]
    log.info("rsi_autopilot_template_created owner=%s template_id=%s", clean_owner, template_id)
    return result


def revoke_auth_template(
    store: Any,
    *,
    owner: str,
    template_id: str,
    reason: str = "",
) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    ts = now_iso()
    with connect_db(store, write=True) as conn:
        row = conn.execute(
            "SELECT * FROM auth_templates WHERE template_id = ? AND owner = ?",
            (template_id, clean_owner),
        ).fetchone()
        if row is None:
            raise StoreError("授权模板不存在", "template_not_found", 404)
        conn.execute(
            """
            UPDATE auth_templates
            SET revoked = 1, revoked_at = ?, revoke_reason = ?, updated_at = ?
            WHERE template_id = ? AND owner = ?
            """,
            (ts, reason.strip(), ts, template_id, clean_owner),
        )
        updated = conn.execute(
            "SELECT * FROM auth_templates WHERE template_id = ? AND owner = ?",
            (template_id, clean_owner),
        ).fetchone()
    assert updated is not None
    log.info("rsi_autopilot_template_revoked owner=%s template_id=%s", clean_owner, template_id)
    return _row_to_template(updated)


def get_auth_template(store: Any, *, owner: str, template_id: str) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        row = conn.execute(
            "SELECT * FROM auth_templates WHERE template_id = ? AND owner = ?",
            (template_id, clean_owner),
        ).fetchone()
        if row is None:
            raise StoreError("授权模板不存在", "template_not_found", 404)
        return _row_to_template(row)


def list_auth_templates(store: Any, *, owner: str) -> list[dict[str, Any]]:
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        rows = conn.execute(
            "SELECT * FROM auth_templates WHERE owner = ? ORDER BY created_at DESC",
            (clean_owner,),
        ).fetchall()
        return [_row_to_template(r) for r in rows]


def _kill_switch_key(owner: str, scope: str, project_id: str) -> str:
    return f"{owner}:{scope}:{project_id or '*'}"


def _row_to_kill_switch(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "scope": row["scope"],
        "project_id": row["project_id"] or None,
        "paused": bool(row["paused"]),
        "reason": row["reason"],
        "paused_at": row["paused_at"],
        "resumed_at": row["resumed_at"],
        "resumed_by": row["resumed_by"],
        "resume_note": row["resume_note"],
        "revision": int(row["revision"]),
        "updated_at": row["updated_at"],
    }


def _default_kill_switch(scope: str, project_id: str | None = None) -> dict[str, Any]:
    return {
        "scope": scope,
        "project_id": project_id,
        "paused": False,
        "reason": "",
        "paused_at": None,
        "resumed_at": None,
        "resumed_by": None,
        "resume_note": "",
        "revision": 0,
        "updated_at": None,
    }


def _kill_switch_status_conn(
    conn: sqlite3.Connection, owner: str, project_id: str | None = None
) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT * FROM kill_switches WHERE owner = ? ORDER BY updated_at DESC",
        (owner,),
    ).fetchall()
    global_entry = _default_kill_switch("global")
    projects: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = _row_to_kill_switch(row)
        if item["scope"] == "global":
            global_entry = item
        elif item["project_id"]:
            projects[item["project_id"]] = item

    effective_paused = global_entry["paused"]
    blocking_scope = "global" if global_entry["paused"] else None
    blocking_reason = global_entry["reason"] if global_entry["paused"] else ""
    if project_id and project_id in projects and projects[project_id]["paused"]:
        effective_paused = True
        if blocking_scope is None:
            blocking_scope = f"project:{project_id}"
            blocking_reason = projects[project_id]["reason"]

    return {
        "global": global_entry,
        "projects": projects,
        "effective_paused": effective_paused,
        "blocking_scope": blocking_scope,
        "blocking_reason": blocking_reason,
    }


def get_kill_switch_status(
    store: Any, *, owner: str, project_id: str | None = None
) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        return _kill_switch_status_conn(conn, clean_owner, project_id=project_id)


def is_dispatch_blocked(
    store: Any, *, owner: str, project_id: str | None = None
) -> tuple[bool, str, str]:
    status = get_kill_switch_status(store, owner=owner, project_id=project_id)
    if status["effective_paused"]:
        return True, str(status["blocking_scope"] or "global"), str(status["blocking_reason"] or "")
    return False, "", ""


def set_kill_switch(
    store: Any,
    *,
    owner: str,
    scope: str,
    paused: bool,
    reason: str,
    project_id: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Activate graded project/global stop or explicitly resume after human review (Q591–Q592)."""
    clean_owner = require_owner(owner)
    if scope not in ("global", "project"):
        raise StoreError("急停范围仅支持 global 或 project", "invalid_kill_switch_scope", 422)
    clean_project = project_id.strip() if isinstance(project_id, str) else ""
    if scope == "project" and not clean_project:
        raise StoreError("项目级急停必须提供 project_id", "project_id_required", 422)
    if scope == "global":
        clean_project = ""
    clean_reason = reason.strip() if isinstance(reason, str) else ""
    if not clean_reason:
        raise StoreError("急停或恢复必须填写明确原因", "reason_required", 422)

    clean_actor = (actor or "").strip()
    if not paused and not clean_actor:
        raise StoreError("解除急停必须记录明确的人工复核操作者", "human_resume_required", 422)

    key = _kill_switch_key(clean_owner, scope, clean_project)
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute("SELECT * FROM kill_switches WHERE id = ?", (key,)).fetchone()
        prev_rev = int(existing["revision"]) if existing else 0
        prev_paused_at = existing["paused_at"] if existing else None
        prev_resumed_at = existing["resumed_at"] if existing else None
        prev_resumed_by = existing["resumed_by"] if existing else None
        prev_resume_note = existing["resume_note"] if existing else ""

        new_rev = prev_rev + 1
        if paused:
            paused_at = ts
            resumed_at = prev_resumed_at
            resumed_by = prev_resumed_by
            resume_note = prev_resume_note
            stored_reason = clean_reason
        else:
            paused_at = prev_paused_at
            resumed_at = ts
            resumed_by = clean_actor
            resume_note = clean_reason
            stored_reason = clean_reason

        conn.execute(
            """
            INSERT INTO kill_switches (
                id, owner, scope, project_id, paused, reason,
                paused_at, resumed_at, resumed_by, resume_note, revision, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                paused = excluded.paused,
                reason = excluded.reason,
                paused_at = excluded.paused_at,
                resumed_at = excluded.resumed_at,
                resumed_by = excluded.resumed_by,
                resume_note = excluded.resume_note,
                revision = excluded.revision,
                updated_at = excluded.updated_at
            """,
            (
                key,
                clean_owner,
                scope,
                clean_project,
                1 if paused else 0,
                stored_reason,
                paused_at,
                resumed_at,
                resumed_by,
                resume_note,
                new_rev,
                ts,
            ),
        )
        status = _kill_switch_status_conn(conn, clean_owner, project_id=clean_project or None)
    log.info(
        "rsi_autopilot_kill_switch owner=%s scope=%s project_id=%s paused=%s rev=%d",
        clean_owner,
        scope,
        clean_project or "*",
        paused,
        new_rev,
    )
    return status


def _row_to_reservation(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "reservation_id": row["reservation_id"],
        "owner": row["owner"],
        "mandate_id": row["mandate_id"],
        "step_key": row["step_key"],
        "currency": row["currency"],
        "estimated_cents": int(row["estimated_cents"]),
        "actual_cents": int(row["actual_cents"]) if row["actual_cents"] is not None else None,
        "status": row["status"],
        "settlement_id": row["settlement_id"],
        "month_bucket": row["month_bucket"],
        "note": row["note"],
        "created_at": row["created_at"],
        "settled_at": row["settled_at"],
    }


def _committed_cents_for_month(
    conn: sqlite3.Connection, owner: str, month_bucket: str
) -> tuple[int, int]:
    row = conn.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN status = 'reserved' THEN estimated_cents ELSE 0 END), 0) AS reserved,
            COALESCE(SUM(CASE WHEN status = 'settled' THEN COALESCE(actual_cents, 0) ELSE 0 END), 0) AS settled
        FROM budget_reservations
        WHERE owner = ? AND month_bucket = ?
        """,
        (owner, month_bucket),
    ).fetchone()
    assert row is not None
    return int(row["reserved"]), int(row["settled"])


def _committed_cents_for_mandate(conn: sqlite3.Connection, owner: str, mandate_id: str) -> int:
    row = conn.execute(
        """
        SELECT
            COALESCE(SUM(
                CASE
                    WHEN status = 'reserved' THEN estimated_cents
                    WHEN status = 'settled' THEN COALESCE(actual_cents, 0)
                    ELSE 0
                END
            ), 0) AS total
        FROM budget_reservations
        WHERE owner = ? AND mandate_id = ?
        """,
        (owner, mandate_id),
    ).fetchone()
    assert row is not None
    return int(row["total"])


def reserve_budget(
    store: Any,
    *,
    owner: str,
    mandate_id: str | None,
    step_key: str,
    estimated_cents: int | None,
    reservation_id: str | None = None,
    project_cap_cents: int | None = None,
    currency: str | None = None,
    note: str = "",
) -> dict[str, Any]:
    """Atomically reserve step budget after checking kill-switch, unknown cost, and caps."""
    clean_owner = require_owner(owner)
    res_id = (reservation_id or "").strip() or f"res_{uuid4().hex[:12]}"
    month_bucket = current_month_bucket()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        policy = _get_policy_conn(conn, clean_owner)

        # Idempotent retry for same reservation_id
        existing = conn.execute(
            "SELECT * FROM budget_reservations WHERE reservation_id = ? AND owner = ?",
            (res_id, clean_owner),
        ).fetchone()
        if existing is not None:
            if estimated_cents is not None and int(existing["estimated_cents"]) != estimated_cents:
                raise StoreError("同一预留单号金额不一致", "reservation_conflict", 409)
            return _row_to_reservation(existing)

        # Block new dispatches when global or project kill-switch is active
        ks = _kill_switch_status_conn(conn, clean_owner, project_id=mandate_id)
        if ks["effective_paused"]:
            raise StoreError(
                f"当前范围已触发急停（{ks['blocking_scope']}），禁止新派发",
                "kill_switch_active",
                409,
            )

        # Unknown or unbounded cost automatically pauses paid calls
        if (
            estimated_cents is None
            or type(estimated_cents) is bool
            or not isinstance(estimated_cents, int)
            or estimated_cents < 0
        ):
            if policy["pause_on_unknown_cost"]:
                conn.execute(
                    """
                    INSERT INTO budget_reservations (
                        reservation_id, owner, mandate_id, step_key, currency,
                        estimated_cents, actual_cents, status, settlement_id,
                        month_bucket, note, created_at, settled_at
                    ) VALUES (?, ?, ?, ?, ?, 0, NULL, 'paused_unknown_cost', NULL, ?, ?, ?, NULL)
                    """,
                    (
                        res_id,
                        clean_owner,
                        mandate_id,
                        step_key,
                        currency or policy["currency"],
                        month_bucket,
                        note or "成本未知或无上界，已自动暂停付费调用",
                        ts,
                    ),
                )
            raise StoreError(
                "步骤成本未知或无上界，已自动暂停付费调用并等待人工确认",
                "unknown_cost_paused",
                409,
            )

        if estimated_cents > policy["single_run_limit_cents"]:
            raise StoreError(
                f"单步预估费用 {estimated_cents} 分超过单次运行上限 {policy['single_run_limit_cents']} 分",
                "single_run_budget_exceeded",
                409,
            )

        if mandate_id:
            effective_project_cap = policy["project_limit_cents"]
            if project_cap_cents is not None:
                effective_project_cap = min(effective_project_cap, int(project_cap_cents))
            project_used = _committed_cents_for_mandate(conn, clean_owner, mandate_id)
            if project_used + estimated_cents > effective_project_cap:
                raise StoreError(
                    f"项目累计费用将达 {project_used + estimated_cents} 分，超出项目上限 {effective_project_cap} 分",
                    "project_budget_exceeded",
                    409,
                )

        reserved_m, settled_m = _committed_cents_for_month(conn, clean_owner, month_bucket)
        if reserved_m + settled_m + estimated_cents > policy["monthly_limit_cents"]:
            raise StoreError(
                f"本月累计占用将达 {reserved_m + settled_m + estimated_cents} 分，超出月度预算 {policy['monthly_limit_cents']} 分",
                "monthly_budget_exceeded",
                409,
            )

        conn.execute(
            """
            INSERT INTO budget_reservations (
                reservation_id, owner, mandate_id, step_key, currency,
                estimated_cents, actual_cents, status, settlement_id,
                month_bucket, note, created_at, settled_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, 'reserved', NULL, ?, ?, ?, NULL)
            """,
            (
                res_id,
                clean_owner,
                mandate_id,
                step_key,
                currency or policy["currency"],
                estimated_cents,
                month_bucket,
                note.strip(),
                ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM budget_reservations WHERE reservation_id = ? AND owner = ?",
            (res_id, clean_owner),
        ).fetchone()
    assert row is not None
    log.info(
        "rsi_autopilot_budget_reserved owner=%s mandate_id=%s step=%s cents=%d",
        clean_owner,
        mandate_id,
        step_key,
        estimated_cents,
    )
    return _row_to_reservation(row)


def settle_budget(
    store: Any,
    *,
    owner: str,
    reservation_id: str,
    settlement_id: str,
    actual_cents: int,
    note: str = "",
) -> dict[str, Any]:
    """Settle a reserved hold idempotently by `settlement_id` (Q587).

    Allowed even when a kill-switch is active so in-flight receipts reconcile cleanly.
    """
    clean_owner = require_owner(owner)
    clean_settlement_id = settlement_id.strip() if isinstance(settlement_id, str) else ""
    if not clean_settlement_id:
        raise StoreError("结算单号 settlement_id 不能为空", "settlement_id_required", 422)
    actual = _validate_positive_int(actual_cents, "actual_cents", allow_zero=True)
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        # Check idempotent replay by (owner, settlement_id) first
        by_sid = conn.execute(
            "SELECT * FROM budget_reservations WHERE owner = ? AND settlement_id = ?",
            (clean_owner, clean_settlement_id),
        ).fetchone()
        if by_sid is not None:
            if by_sid["reservation_id"] == reservation_id and int(by_sid["actual_cents"]) == actual:
                return _row_to_reservation(by_sid)
            raise StoreError(
                "重复 settlement_id 指向冲突的结算金额或预留单", "settlement_conflict", 409
            )

        row = conn.execute(
            "SELECT * FROM budget_reservations WHERE reservation_id = ? AND owner = ?",
            (reservation_id, clean_owner),
        ).fetchone()
        if row is None:
            raise StoreError("未找到对应的预算预留单", "reservation_not_found", 404)
        if row["status"] == "settled":
            raise StoreError("该预留单已按其他 settlement_id 结算", "settlement_conflict", 409)
        if row["status"] == "released":
            raise StoreError("已释放的预留单无法结算", "reservation_released", 409)
        if actual > int(row["estimated_cents"]):
            raise StoreError("实际结算费用不得超过预留上界", "settlement_exceeds_reservation", 422)

        conn.execute(
            """
            UPDATE budget_reservations
            SET status = 'settled', actual_cents = ?, settlement_id = ?,
                note = CASE WHEN ? != '' THEN ? ELSE note END, settled_at = ?
            WHERE reservation_id = ? AND owner = ?
            """,
            (
                actual,
                clean_settlement_id,
                note.strip(),
                note.strip(),
                ts,
                reservation_id,
                clean_owner,
            ),
        )
        updated = conn.execute(
            "SELECT * FROM budget_reservations WHERE reservation_id = ? AND owner = ?",
            (reservation_id, clean_owner),
        ).fetchone()
    assert updated is not None
    log.info(
        "rsi_autopilot_budget_settled owner=%s reservation_id=%s settlement_id=%s actual=%d",
        clean_owner,
        reservation_id,
        clean_settlement_id,
        actual,
    )
    return _row_to_reservation(updated)


def release_budget(
    store: Any,
    *,
    owner: str,
    reservation_id: str,
    reason: str = "",
) -> dict[str, Any]:
    """Release an unused budget reservation on cancel/reject (allowed during kill-switch)."""
    clean_owner = require_owner(owner)
    ts = now_iso()
    with connect_db(store, write=True) as conn:
        row = conn.execute(
            "SELECT * FROM budget_reservations WHERE reservation_id = ? AND owner = ?",
            (reservation_id, clean_owner),
        ).fetchone()
        if row is None:
            raise StoreError("未找到对应的预算预留单", "reservation_not_found", 404)
        if row["status"] == "released":
            return _row_to_reservation(row)
        if row["status"] == "settled":
            raise StoreError("已结算费用不可释放", "reservation_already_settled", 409)
        conn.execute(
            """
            UPDATE budget_reservations
            SET status = 'released', actual_cents = 0,
                note = CASE WHEN ? != '' THEN ? ELSE note END, settled_at = ?
            WHERE reservation_id = ? AND owner = ?
            """,
            (reason.strip(), reason.strip(), ts, reservation_id, clean_owner),
        )
        updated = conn.execute(
            "SELECT * FROM budget_reservations WHERE reservation_id = ? AND owner = ?",
            (reservation_id, clean_owner),
        ).fetchone()
    assert updated is not None
    log.info(
        "rsi_autopilot_budget_released owner=%s reservation_id=%s", clean_owner, reservation_id
    )
    return _row_to_reservation(updated)


def release_mandate_open_reservations(
    store: Any,
    *,
    owner: str,
    mandate_id: str,
    reason: str = "mandate_cancelled",
) -> int:
    clean_owner = require_owner(owner)
    ts = now_iso()
    with connect_db(store, write=True) as conn:
        cur = conn.execute(
            """
            UPDATE budget_reservations
            SET status = 'released', actual_cents = 0, note = ?, settled_at = ?
            WHERE owner = ? AND mandate_id = ? AND status = 'reserved'
            """,
            (reason, ts, clean_owner, mandate_id),
        )
        return int(cur.rowcount)


def list_mandate_reservations(store: Any, *, owner: str, mandate_id: str) -> list[dict[str, Any]]:
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        rows = conn.execute(
            """
            SELECT * FROM budget_reservations
            WHERE owner = ? AND mandate_id = ?
            ORDER BY created_at DESC
            """,
            (clean_owner, mandate_id),
        ).fetchall()
        return [_row_to_reservation(r) for r in rows]


def get_budget_ledger(
    store: Any, *, owner: str, month_bucket: str | None = None, limit: int = 50
) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    bucket = month_bucket or current_month_bucket()
    capped_limit = max(1, min(int(limit), 200))
    with connect_db(store, write=False) as conn:
        policy = _get_policy_conn(conn, clean_owner)
        reserved_cents, settled_cents = _committed_cents_for_month(conn, clean_owner, bucket)
        remaining_cents = max(0, policy["monthly_limit_cents"] - reserved_cents - settled_cents)
        rows = conn.execute(
            """
            SELECT * FROM budget_reservations
            WHERE owner = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (clean_owner, capped_limit),
        ).fetchall()
        templates = [
            _row_to_template(r)
            for r in conn.execute(
                "SELECT * FROM auth_templates WHERE owner = ? ORDER BY created_at DESC",
                (clean_owner,),
            ).fetchall()
        ]
    return {
        "month_bucket": bucket,
        "currency": policy["currency"],
        "policy": policy,
        "monthly_limit_cents": policy["monthly_limit_cents"],
        "monthly_reserved_cents": reserved_cents,
        "monthly_settled_cents": settled_cents,
        "monthly_remaining_cents": remaining_cents,
        "reservations": [_row_to_reservation(r) for r in rows],
        "templates": templates,
    }
