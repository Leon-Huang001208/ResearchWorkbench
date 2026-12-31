"""Opportunity pool & immutable versioned Decision Memo center (Q131-Q132, Q193-Q200, Q289-Q304, Q424-Q432).

Strict invariants:
- Stored in `Path(store.root) / "rsi_portfolio_center.sqlite3"` (WAL mode, strict `owner` scoping).
- Opportunity Pool tracks stage (`candidate` | `watchlist` | `deep_research` | `investable`)
  and explicit waiting conditions (`price_limit`, `evidence_condition`, `valuation_expires_at`,
  `portfolio_constraint_ok` — Q197).
- Decision Memos are IMMUTABLE & VERSIONED:
  - Rejects empty `strongest_counter_evidence` (Q198).
  - Each tranche binds `price_condition`, `evidence_condition`, and `cancel_condition` (Q293).
  - Modifying a memo ALWAYS creates a new version (`version + 1`) preserving the prior frozen version.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .ledger import DB_FILENAME

log = logging.getLogger(__name__)

ALLOWED_OPPORTUNITY_STAGES = frozenset({"candidate", "watchlist", "deep_research", "investable"})
ALLOWED_VERDICTS = frozenset({"buy_staged", "hold", "trim", "exit", "wait", "reject"})


class DecisionCenterError(Exception):
    """Domain error raised by Opportunity Pool or Decision Memo center."""

    def __init__(self, message: str, code: str = "decision_center_error", status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _normalize_owner(owner: str) -> str:
    cleaned = str(owner or "").strip()
    if not cleaned:
        raise DecisionCenterError("owner 不能为空", "owner_required", 403)
    return cleaned


def _canonical_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _init_decision_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS portfolio_opportunities (
            opportunity_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            security_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            stage TEXT NOT NULL CHECK (stage IN ('candidate', 'watchlist', 'deep_research', 'investable')),
            thesis_summary TEXT NOT NULL DEFAULT '',
            price_limit REAL,
            current_price REAL,
            evidence_condition TEXT NOT NULL DEFAULT '',
            evidence_met INTEGER NOT NULL DEFAULT 0,
            valuation_expires_at TEXT NOT NULL DEFAULT '',
            portfolio_constraint_ok INTEGER NOT NULL DEFAULT 1,
            source_ref TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (owner, opportunity_id)
        );

        CREATE INDEX IF NOT EXISTS idx_portfolio_opps_owner_stage
            ON portfolio_opportunities(owner, stage, updated_at);

        CREATE TABLE IF NOT EXISTS portfolio_decision_memos (
            memo_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            memo_group_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            supersedes_memo_id TEXT NOT NULL DEFAULT '',
            security_id TEXT NOT NULL,
            account_id TEXT NOT NULL DEFAULT '',
            as_of TEXT NOT NULL,
            verdict TEXT NOT NULL CHECK (verdict IN ('buy_staged', 'hold', 'trim', 'exit', 'wait', 'reject')),
            evidence_refs_json TEXT NOT NULL,
            strongest_counter_evidence TEXT NOT NULL,
            ai_recommendation_json TEXT NOT NULL,
            human_judgment_json TEXT NOT NULL,
            tranches_json TEXT NOT NULL,
            exit_plan_json TEXT NOT NULL,
            restart_condition TEXT NOT NULL DEFAULT '',
            content_hash TEXT NOT NULL,
            is_frozen INTEGER NOT NULL DEFAULT 1 CHECK (is_frozen = 1),
            created_at TEXT NOT NULL,
            PRIMARY KEY (owner, memo_id),
            UNIQUE (owner, memo_group_id, version)
        );

        CREATE INDEX IF NOT EXISTS idx_portfolio_memos_owner_group
            ON portfolio_decision_memos(owner, memo_group_id, version DESC);
        """)


def evaluate_opportunity_readiness(
    opp: dict[str, Any],
    *,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Evaluate Q197 waiting conditions for an opportunity pool entry."""
    check_date = str(as_of or "").strip() or _utc_now_iso()[:10]
    blocking: list[str] = []

    price_limit = opp.get("price_limit")
    current_price = opp.get("current_price")
    if price_limit is not None:
        if current_price is None:
            blocking.append("price_unobserved")
        elif float(current_price) > float(price_limit):
            blocking.append("price_above_limit")

    evidence_cond = str(opp.get("evidence_condition") or "").strip()
    if evidence_cond and not bool(opp.get("evidence_met")):
        blocking.append("evidence_condition_unmet")

    val_exp = str(opp.get("valuation_expires_at") or "").strip()
    if val_exp and check_date[:10] > val_exp[:10]:
        blocking.append("valuation_expired")

    if not bool(opp.get("portfolio_constraint_ok")):
        blocking.append("portfolio_constraint_blocked")

    return {
        "actionable": len(blocking) == 0 and opp.get("stage") == "investable",
        "conditions_met": len(blocking) == 0,
        "blocking_conditions": blocking,
        "evaluated_as_of": check_date,
    }


def _validate_tranches(tranches: list[dict[str, Any]], *, verdict: str) -> list[dict[str, Any]]:
    if not isinstance(tranches, list):
        raise DecisionCenterError("tranches 必须是列表", "invalid_tranches", 422)
    if verdict == "buy_staged" and len(tranches) == 0:
        raise DecisionCenterError(
            "verdict=buy_staged 必须包含至少一个分批执行计划 tranche（Q293）",
            "tranches_required",
            422,
        )
    normalized: list[dict[str, Any]] = []
    for idx, raw in enumerate(tranches, start=1):
        if not isinstance(raw, dict):
            raise DecisionCenterError("每个 tranche 必须是对象", "invalid_tranche", 422)
        price_cond = str(raw.get("price_condition") or "").strip()
        evidence_cond = str(raw.get("evidence_condition") or "").strip()
        cancel_cond = str(raw.get("cancel_condition") or "").strip()
        if not price_cond or not evidence_cond or not cancel_cond:
            raise DecisionCenterError(
                f"第 {idx} 批 tranche 必须同时绑定价格条件(price_condition)、证据条件(evidence_condition)和撤单条件(cancel_condition)",
                "tranche_conditions_incomplete",
                422,
            )
        normalized.append(
            {
                "tranche_no": int(raw.get("tranche_no") or idx),
                "weight_pct": float(raw.get("weight_pct", 0.0) or 0.0),
                "quantity": float(raw.get("quantity", 0.0) or 0.0),
                "price_condition": price_cond,
                "evidence_condition": evidence_cond,
                "cancel_condition": cancel_cond,
            }
        )
    return normalized


class DecisionCenterStore:
    """SQLite-backed Opportunity Pool and immutable versioned Decision Memo store."""

    def __init__(self, store_root: Path | str, *, db_path: Path | None = None):
        self.root = Path(store_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path.resolve() if db_path else (self.root / DB_FILENAME)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            _init_decision_schema(conn)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def upsert_opportunity(
        self,
        owner: str,
        *,
        security_id: str,
        stage: str = "candidate",
        name: str = "",
        thesis_summary: str = "",
        price_limit: float | None = None,
        current_price: float | None = None,
        evidence_condition: str = "",
        evidence_met: bool = False,
        valuation_expires_at: str = "",
        portfolio_constraint_ok: bool = True,
        source_ref: str = "",
        opportunity_id: str | None = None,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Create or update an Opportunity Pool item with Q197 waiting conditions."""
        owner_id = _normalize_owner(owner)
        sec_id = str(security_id or "").strip()
        if not sec_id:
            raise DecisionCenterError("security_id 不能为空", "security_id_required", 422)
        if stage not in ALLOWED_OPPORTUNITY_STAGES:
            raise DecisionCenterError(
                f"不支持的机会池阶段: {stage}", "invalid_opportunity_stage", 422
            )
        if price_limit is not None and float(price_limit) <= 0:
            raise DecisionCenterError("price_limit 必须大于 0", "invalid_price_limit", 422)
        if current_price is not None and float(current_price) <= 0:
            raise DecisionCenterError("current_price 必须大于 0", "invalid_current_price", 422)

        opp_id = (opportunity_id or "").strip() or f"opp_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM portfolio_opportunities WHERE owner = ? AND opportunity_id = ?",
                (owner_id, opp_id),
            ).fetchone()
            created_at = str(existing["created_at"]) if existing else now
            conn.execute(
                """
                INSERT INTO portfolio_opportunities (
                    opportunity_id, owner, security_id, name, stage, thesis_summary,
                    price_limit, current_price, evidence_condition, evidence_met,
                    valuation_expires_at, portfolio_constraint_ok, source_ref,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner, opportunity_id) DO UPDATE SET
                    security_id = excluded.security_id,
                    name = excluded.name,
                    stage = excluded.stage,
                    thesis_summary = excluded.thesis_summary,
                    price_limit = excluded.price_limit,
                    current_price = excluded.current_price,
                    evidence_condition = excluded.evidence_condition,
                    evidence_met = excluded.evidence_met,
                    valuation_expires_at = excluded.valuation_expires_at,
                    portfolio_constraint_ok = excluded.portfolio_constraint_ok,
                    source_ref = excluded.source_ref,
                    updated_at = excluded.updated_at
                """,
                (
                    opp_id,
                    owner_id,
                    sec_id,
                    str(name or sec_id).strip(),
                    stage,
                    str(thesis_summary or "").strip(),
                    float(price_limit) if price_limit is not None else None,
                    float(current_price) if current_price is not None else None,
                    str(evidence_condition or "").strip(),
                    1 if evidence_met else 0,
                    str(valuation_expires_at or "").strip(),
                    1 if portfolio_constraint_ok else 0,
                    str(source_ref or "").strip(),
                    created_at,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM portfolio_opportunities WHERE owner = ? AND opportunity_id = ?",
                (owner_id, opp_id),
            ).fetchone()

        log.info(
            "rsi_portfolio_opportunity_upserted",
            extra={"owner": owner_id, "opportunity_id": opp_id, "stage": stage},
        )
        return self._serialize_opportunity(row, as_of=as_of)

    def list_opportunities(
        self,
        owner: str,
        *,
        stage: str | None = None,
        security_id: str | None = None,
        as_of: str | None = None,
    ) -> list[dict[str, Any]]:
        owner_id = _normalize_owner(owner)
        clauses = ["owner = ?"]
        params: list[Any] = [owner_id]
        if stage:
            if stage not in ALLOWED_OPPORTUNITY_STAGES:
                raise DecisionCenterError(
                    f"不支持的机会池阶段: {stage}", "invalid_opportunity_stage", 422
                )
            clauses.append("stage = ?")
            params.append(stage)
        if security_id:
            clauses.append("security_id = ?")
            params.append(security_id.strip())

        sql = f"SELECT * FROM portfolio_opportunities WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, opportunity_id ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._serialize_opportunity(r, as_of=as_of) for r in rows]

    @staticmethod
    def _serialize_opportunity(row: sqlite3.Row, *, as_of: str | None = None) -> dict[str, Any]:
        item = {
            "opportunity_id": str(row["opportunity_id"]),
            "owner": str(row["owner"]),
            "security_id": str(row["security_id"]),
            "name": str(row["name"]),
            "stage": str(row["stage"]),
            "thesis_summary": str(row["thesis_summary"]),
            "price_limit": float(row["price_limit"]) if row["price_limit"] is not None else None,
            "current_price": (
                float(row["current_price"]) if row["current_price"] is not None else None
            ),
            "evidence_condition": str(row["evidence_condition"]),
            "evidence_met": bool(row["evidence_met"]),
            "valuation_expires_at": str(row["valuation_expires_at"]),
            "portfolio_constraint_ok": bool(row["portfolio_constraint_ok"]),
            "source_ref": str(row["source_ref"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }
        item["readiness"] = evaluate_opportunity_readiness(item, as_of=as_of)
        return item

    def create_decision_memo(
        self,
        owner: str,
        *,
        security_id: str,
        as_of: str,
        evidence_refs: list[Any],
        strongest_counter_evidence: str,
        ai_recommendation: dict[str, Any] | str,
        human_judgment: dict[str, Any] | str,
        verdict: str,
        tranches: list[dict[str, Any]] | None = None,
        exit_plan: dict[str, Any] | str | None = None,
        restart_condition: str = "",
        account_id: str = "",
        memo_group_id: str | None = None,
        parent_memo_id: str | None = None,
    ) -> dict[str, Any]:
        """Create an immutable versioned Decision Memo.

        - Q198: Rejects empty `strongest_counter_evidence`.
        - Q293: Every tranche must bind price, evidence, and cancel conditions.
        - Q301: `exit_plan` required for `buy_staged` / `hold`.
        - Revising a memo creates version `N+1` while preserving all prior frozen versions.
        """
        owner_id = _normalize_owner(owner)
        sec_id = str(security_id or "").strip()
        if not sec_id:
            raise DecisionCenterError("security_id 不能为空", "security_id_required", 422)
        clean_as_of = str(as_of or "").strip()
        if not clean_as_of:
            raise DecisionCenterError("决策书必须冻结 as_of 时间点", "as_of_required", 422)
        if verdict not in ALLOWED_VERDICTS:
            raise DecisionCenterError(f"不支持的决策结论: {verdict}", "invalid_verdict", 422)

        counter_ev = str(strongest_counter_evidence or "").strip()
        if not counter_ev:
            raise DecisionCenterError(
                "决策书必须填写最强反证 strongest_counter_evidence，禁止留空（Q198）",
                "counter_evidence_required",
                422,
            )

        if not isinstance(evidence_refs, list):
            raise DecisionCenterError("evidence_refs 必须是列表", "invalid_evidence_refs", 422)

        norm_tranches = _validate_tranches(list(tranches or []), verdict=verdict)
        norm_exit = (
            exit_plan if isinstance(exit_plan, dict) else {"summary": str(exit_plan or "").strip()}
        )
        if verdict in {"buy_staged", "hold"}:
            has_exit = any(str(v or "").strip() for v in norm_exit.values())
            if not has_exit:
                raise DecisionCenterError(
                    "买入/持有决策必须包含明确退出计划 exit_plan（Q301）",
                    "exit_plan_required",
                    422,
                )

        norm_ai = (
            ai_recommendation
            if isinstance(ai_recommendation, dict)
            else {"summary": str(ai_recommendation or "").strip()}
        )
        norm_human = (
            human_judgment
            if isinstance(human_judgment, dict)
            else {"summary": str(human_judgment or "").strip()}
        )

        now = _utc_now_iso()
        memo_id = f"memo_{uuid.uuid4().hex[:12]}"

        with self._connect() as conn:
            resolved_group_id = (memo_group_id or "").strip()
            supersedes_id = ""
            next_version = 1

            if parent_memo_id:
                parent = conn.execute(
                    """
                    SELECT memo_id, memo_group_id, version, security_id
                    FROM portfolio_decision_memos
                    WHERE owner = ? AND memo_id = ?
                    """,
                    (owner_id, parent_memo_id.strip()),
                ).fetchone()
                if parent is None:
                    raise DecisionCenterError(
                        f"未找到父版本决策书: {parent_memo_id}", "parent_memo_not_found", 404
                    )
                resolved_group_id = str(parent["memo_group_id"])
                supersedes_id = str(parent["memo_id"])

            if resolved_group_id:
                latest = conn.execute(
                    """
                    SELECT memo_id, version
                    FROM portfolio_decision_memos
                    WHERE owner = ? AND memo_group_id = ?
                    ORDER BY version DESC
                    LIMIT 1
                    """,
                    (owner_id, resolved_group_id),
                ).fetchone()
                if latest is not None:
                    next_version = int(latest["version"]) + 1
                    if not supersedes_id:
                        supersedes_id = str(latest["memo_id"])
            else:
                resolved_group_id = f"mgrp_{uuid.uuid4().hex[:10]}"

            frozen_payload = {
                "memo_group_id": resolved_group_id,
                "version": next_version,
                "supersedes_memo_id": supersedes_id,
                "security_id": sec_id,
                "account_id": str(account_id or "").strip(),
                "as_of": clean_as_of,
                "verdict": verdict,
                "evidence_refs": evidence_refs,
                "strongest_counter_evidence": counter_ev,
                "ai_recommendation": norm_ai,
                "human_judgment": norm_human,
                "tranches": norm_tranches,
                "exit_plan": norm_exit,
                "restart_condition": str(restart_condition or "").strip(),
            }
            content_hash = _canonical_hash(frozen_payload)

            conn.execute(
                """
                INSERT INTO portfolio_decision_memos (
                    memo_id, owner, memo_group_id, version, supersedes_memo_id,
                    security_id, account_id, as_of, verdict, evidence_refs_json,
                    strongest_counter_evidence, ai_recommendation_json, human_judgment_json,
                    tranches_json, exit_plan_json, restart_condition,
                    content_hash, is_frozen, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    memo_id,
                    owner_id,
                    resolved_group_id,
                    next_version,
                    supersedes_id,
                    sec_id,
                    str(account_id or "").strip(),
                    clean_as_of,
                    verdict,
                    json.dumps(evidence_refs, sort_keys=True, ensure_ascii=False),
                    counter_ev,
                    json.dumps(norm_ai, sort_keys=True, ensure_ascii=False),
                    json.dumps(norm_human, sort_keys=True, ensure_ascii=False),
                    json.dumps(norm_tranches, sort_keys=True, ensure_ascii=False),
                    json.dumps(norm_exit, sort_keys=True, ensure_ascii=False),
                    str(restart_condition or "").strip(),
                    content_hash,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM portfolio_decision_memos WHERE owner = ? AND memo_id = ?",
                (owner_id, memo_id),
            ).fetchone()

        log.info(
            "rsi_portfolio_decision_memo_frozen",
            extra={
                "owner": owner_id,
                "memo_id": memo_id,
                "memo_group_id": resolved_group_id,
                "version": next_version,
                "verdict": verdict,
            },
        )
        return self._serialize_memo(row)

    def get_decision_memo(self, owner: str, memo_id: str) -> dict[str, Any]:
        owner_id = _normalize_owner(owner)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM portfolio_decision_memos WHERE owner = ? AND memo_id = ?",
                (owner_id, str(memo_id or "").strip()),
            ).fetchone()
        if row is None:
            raise DecisionCenterError(f"未找到决策书: {memo_id}", "memo_not_found", 404)
        return self._serialize_memo(row)

    def list_decision_memos(
        self,
        owner: str,
        *,
        security_id: str | None = None,
        memo_group_id: str | None = None,
    ) -> list[dict[str, Any]]:
        owner_id = _normalize_owner(owner)
        clauses = ["owner = ?"]
        params: list[Any] = [owner_id]
        if security_id:
            clauses.append("security_id = ?")
            params.append(security_id.strip())
        if memo_group_id:
            clauses.append("memo_group_id = ?")
            params.append(memo_group_id.strip())

        sql = f"""
            SELECT * FROM portfolio_decision_memos
            WHERE {' AND '.join(clauses)}
            ORDER BY created_at DESC, version DESC, memo_id ASC
        """
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._serialize_memo(r) for r in rows]

    @staticmethod
    def _serialize_memo(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "memo_id": str(row["memo_id"]),
            "owner": str(row["owner"]),
            "memo_group_id": str(row["memo_group_id"]),
            "version": int(row["version"]),
            "supersedes_memo_id": str(row["supersedes_memo_id"]),
            "security_id": str(row["security_id"]),
            "account_id": str(row["account_id"]),
            "as_of": str(row["as_of"]),
            "verdict": str(row["verdict"]),
            "evidence_refs": json.loads(row["evidence_refs_json"]),
            "strongest_counter_evidence": str(row["strongest_counter_evidence"]),
            "ai_recommendation": json.loads(row["ai_recommendation_json"]),
            "human_judgment": json.loads(row["human_judgment_json"]),
            "tranches": json.loads(row["tranches_json"]),
            "exit_plan": json.loads(row["exit_plan_json"]),
            "restart_condition": str(row["restart_condition"]),
            "content_hash": str(row["content_hash"]),
            "is_frozen": True,
            "created_at": str(row["created_at"]),
        }
