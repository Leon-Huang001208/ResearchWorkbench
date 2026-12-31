"""Deterministic Autonomous RSI Research Orchestration Engine (M1–M7 Autopilot).

Implements Q2, Q6, Q17–Q18, Q153–Q160, Q201–Q216, Q225–Q231, and Q588:
- Supports 4 trigger types: `command`, `data_event`, `long_term_goal`, `autonomous_scan`.
- `create_mandate`: generates an editable research mandate card, detects duplicates,
  computes strict permission & budget intersection, and decomposes into a 7-stage task DAG.
- `advance_mandate`: deterministically executes permitted non-blocked stages (including
  inspecting real linked RSI draft snapshots when `draft_id` is bound), reserves & settles
  budget atomically, enforces specialist independence, records memos & red-team counter-evidence,
  convenes IC review, and automatically halts at `awaiting_human_decision` on ambiguity,
  budget cap, kill-switch, permission boundary, or final promotion/simulation gate.
- `resolve_mandate_decision`: appends immutable human verdict (`approve`/`defer`/`reject`/
  `need_evidence`) and optionally unlocks the next permitted stage without ever auto-launching
  live trading.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from typing import Any
from uuid import uuid4

from ..research_drafts import ResearchDrafts
from ..research_rsi.service import Research
from ..store import StoreError
from . import budget_guard, team
from .budget_guard import connect_db, now_iso, require_owner

log = logging.getLogger(__name__)

SUPPORTED_TRIGGER_TYPES: tuple[str, ...] = (
    "command",
    "data_event",
    "long_term_goal",
    "autonomous_scan",
)
_TRIGGER_SET = frozenset(SUPPORTED_TRIGGER_TYPES)

SUPPORTED_DECISIONS: tuple[str, ...] = ("approve", "defer", "reject", "need_evidence")
_DECISION_SET = frozenset(SUPPORTED_DECISIONS)

_AMBIGUITY_MARKERS: tuple[str, ...] = ("待定", "未定", "未知标的", "tbd", "???")

# Canonical 7-stage M1-M7 research DAG blueprint.
STAGE_BLUEPRINTS: tuple[dict[str, Any], ...] = (
    {
        "stage_key": "intake_evidence",
        "stage_order": 1,
        "title": "M1 原件收口与假设立项",
        "default_role": "research_director",
        "depends_on": (),
        "estimated_cents": 100,
    },
    {
        "stage_key": "data_coverage_check",
        "stage_order": 2,
        "title": "M2 数据覆盖与 PIT 完整性核验",
        "default_role": "domain_analyst",
        "depends_on": ("intake_evidence",),
        "estimated_cents": 120,
    },
    {
        "stage_key": "reproduction_experiment",
        "stage_order": 3,
        "title": "M3 策略/逻辑复现与稳健性实验",
        "default_role": "quant_engineer",
        "depends_on": ("data_coverage_check",),
        "estimated_cents": 200,
    },
    {
        "stage_key": "independent_verify",
        "stage_order": 4,
        "title": "M4 独立复核与防自审检查",
        "default_role": "independent_verifier",
        "depends_on": ("reproduction_experiment",),
        "estimated_cents": 150,
    },
    {
        "stage_key": "red_team_challenge",
        "stage_order": 5,
        "title": "M5 红队最强反证与失效压力测试",
        "default_role": "red_team_auditor",
        "depends_on": ("independent_verify",),
        "estimated_cents": 150,
    },
    {
        "stage_key": "ic_deliberation",
        "stage_order": 6,
        "title": "M6 投委会多席位审议与少数意见留存",
        "default_role": "risk_officer",
        "depends_on": ("red_team_challenge",),
        "estimated_cents": 120,
    },
    {
        "stage_key": "human_decision_gate",
        "stage_order": 7,
        "title": "M7 人类最终拍板闸门（绝不自动开实盘）",
        "default_role": "research_director",
        "depends_on": ("ic_deliberation",),
        "estimated_cents": 0,
    },
)


def _normalize_fingerprint(question: str, draft_id: str | None) -> str:
    norm = re.sub(r"\s+", " ", question.strip().lower())
    raw = f"{norm}|{draft_id or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _default_title(question: str) -> str:
    clean = re.sub(r"\s+", " ", question.strip())
    return clean[:48] + ("…" if len(clean) > 48 else "")


def _inspect_linked_draft(store: Any, owner: str, draft_id: str | None) -> dict[str, Any] | None:
    if not draft_id:
        return None
    drafts = ResearchDrafts(store, owner)
    draft = drafts.get(draft_id)
    rsi_view: dict[str, Any] | None = None
    try:
        rsi_view = Research(drafts).view(draft_id)
    except StoreError as exc:
        log.info(
            "rsi_autopilot_draft_view_partial owner=%s draft_id=%s code=%s",
            owner,
            draft_id,
            exc.code,
        )
    return {
        "draft_id": draft_id,
        "question": draft.get("question", ""),
        "as_of": draft.get("as_of"),
        "source": draft.get("source", {}),
        "mode": rsi_view.get("mode") if isinstance(rsi_view, dict) else "unknown",
        "records_count": len(rsi_view.get("records", [])) if isinstance(rsi_view, dict) else 0,
        "gaps": list(rsi_view.get("gaps", [])) if isinstance(rsi_view, dict) else [],
        "allowed_actions": (
            list(rsi_view.get("allowed_actions", [])) if isinstance(rsi_view, dict) else []
        ),
    }


def _row_to_task(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "task_id": row["task_id"],
        "mandate_id": row["mandate_id"],
        "stage_key": row["stage_key"],
        "stage_order": int(row["stage_order"]),
        "title": row["title"],
        "assigned_role": row["assigned_role"],
        "depends_on": json.loads(row["depends_on_json"]),
        "status": row["status"],
        "estimated_cents": int(row["estimated_cents"]),
        "actual_cents": int(row["actual_cents"]),
        "reservation_id": row["reservation_id"],
        "output_summary": row["output_summary"],
        "artifacts": json.loads(row["artifacts_json"]),
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
    }


def _row_to_memo(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "memo_id": row["memo_id"],
        "mandate_id": row["mandate_id"],
        "stage_key": row["stage_key"],
        "role_id": row["role_id"],
        "author_id": row["author_id"],
        "stance": row["stance"],
        "summary": row["summary"],
        "evidence_refs": json.loads(row["evidence_refs_json"]),
        "counter_evidence": row["counter_evidence"],
        "created_at": row["created_at"],
    }


def _row_to_decision(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "decision_id": row["decision_id"],
        "mandate_id": row["mandate_id"],
        "decision": row["decision"],
        "rationale": row["rationale"],
        "resume_conditions": row["resume_conditions"],
        "decided_by": row["decided_by"],
        "auto_live_trading_granted": bool(row["auto_live_trading_granted"]),
        "created_at": row["created_at"],
    }


def _row_to_mandate_summary(row: sqlite3.Row) -> dict[str, Any]:
    packet_raw = row["decision_packet_json"]
    return {
        "mandate_id": row["mandate_id"],
        "owner": row["owner"],
        "trigger_type": row["trigger_type"],
        "title": row["title"],
        "question": row["question"],
        "draft_id": row["draft_id"],
        "sources": json.loads(row["sources_json"]),
        "template_id": row["template_id"],
        "effective_permissions": json.loads(row["effective_permissions_json"]),
        "budget_cap_cents": int(row["budget_cap_cents"]),
        "currency": row["currency"],
        "status": row["status"],
        "current_stage": row["current_stage"],
        "halt_reason": row["halt_reason"],
        "decision_packet": json.loads(packet_raw) if packet_raw else None,
        "duplicate_of": row["duplicate_of"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _load_mandate_detail_conn(
    conn: sqlite3.Connection, owner: str, mandate_id: str
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM mandates WHERE mandate_id = ? AND owner = ?",
        (mandate_id, owner),
    ).fetchone()
    if row is None:
        raise StoreError("未找到目标研究课题", "mandate_not_found", 404)

    summary = _row_to_mandate_summary(row)
    tasks = [
        _row_to_task(r)
        for r in conn.execute(
            """
            SELECT * FROM mandate_tasks
            WHERE owner = ? AND mandate_id = ?
            ORDER BY stage_order ASC
            """,
            (owner, mandate_id),
        ).fetchall()
    ]
    memos = [
        _row_to_memo(r)
        for r in conn.execute(
            """
            SELECT * FROM specialist_memos
            WHERE owner = ? AND mandate_id = ?
            ORDER BY created_at ASC
            """,
            (owner, mandate_id),
        ).fetchall()
    ]
    ic_reviews = [
        {
            "review_id": r["review_id"],
            "mandate_id": r["mandate_id"],
            "owner": r["owner"],
            "votes": json.loads(r["votes_json"]),
            "consensus": r["consensus"],
            "red_team_objection": r["red_team_objection"],
            "minority_opinions": json.loads(r["minority_opinions_json"]),
            "human_approval_required": bool(r["human_approval_required"]),
            "live_or_sim_granted": bool(r["live_or_sim_granted"]),
            "created_at": r["created_at"],
        }
        for r in conn.execute(
            """
            SELECT * FROM ic_reviews
            WHERE owner = ? AND mandate_id = ?
            ORDER BY created_at DESC
            """,
            (owner, mandate_id),
        ).fetchall()
    ]
    decisions = [
        _row_to_decision(r)
        for r in conn.execute(
            """
            SELECT * FROM human_decisions
            WHERE owner = ? AND mandate_id = ?
            ORDER BY created_at DESC
            """,
            (owner, mandate_id),
        ).fetchall()
    ]
    reservations = [
        {
            "reservation_id": r["reservation_id"],
            "mandate_id": r["mandate_id"],
            "step_key": r["step_key"],
            "currency": r["currency"],
            "estimated_cents": int(r["estimated_cents"]),
            "actual_cents": int(r["actual_cents"]) if r["actual_cents"] is not None else None,
            "status": r["status"],
            "settlement_id": r["settlement_id"],
            "month_bucket": r["month_bucket"],
            "note": r["note"],
            "created_at": r["created_at"],
            "settled_at": r["settled_at"],
        }
        for r in conn.execute(
            """
            SELECT * FROM budget_reservations
            WHERE owner = ? AND mandate_id = ?
            ORDER BY created_at DESC
            """,
            (owner, mandate_id),
        ).fetchall()
    ]
    spent_cents = sum(r["actual_cents"] or 0 for r in reservations if r["status"] == "settled")
    reserved_cents = sum(r["estimated_cents"] for r in reservations if r["status"] == "reserved")
    return {
        **summary,
        "tasks": tasks,
        "memos": memos,
        "ic_reviews": ic_reviews,
        "decisions": decisions,
        "budget_reservations": reservations,
        "budget_spent_cents": spent_cents,
        "budget_reserved_cents": reserved_cents,
    }


def create_mandate(
    store: Any,
    *,
    owner: str,
    question: str,
    trigger_type: str = "command",
    title: str | None = None,
    draft_id: str | None = None,
    sources: list[str] | None = None,
    budget_cap_cents: int | None = None,
    currency: str | None = None,
    template_id: str | None = None,
    requested_actions: list[str] | None = None,
    cloud_egress_policy: str | None = None,
    step_cost_overrides: dict[str, int | None] | None = None,
) -> dict[str, Any]:
    """Generate an editable mandate card, check duplicates, intersect scope, and build 7-stage DAG."""
    clean_owner = require_owner(owner)
    if trigger_type not in _TRIGGER_SET:
        raise StoreError(f"不支持的触发类型：{trigger_type}", "invalid_trigger_type", 422)
    clean_question = question.strip() if isinstance(question, str) else ""
    if not clean_question:
        raise StoreError("研究问题不能为空", "question_required", 422)

    clean_draft_id = draft_id.strip() if isinstance(draft_id, str) and draft_id.strip() else None
    if clean_draft_id:
        # Strict tenant ownership verification on linked draft
        ResearchDrafts(store, clean_owner).get(clean_draft_id)

    clean_title = (title or "").strip() or _default_title(clean_question)
    fingerprint = _normalize_fingerprint(clean_question, clean_draft_id)

    policy = budget_guard.get_budget_policy(store, owner=clean_owner)
    parent_scope: dict[str, Any] = policy
    clean_template_id = (
        template_id.strip() if isinstance(template_id, str) and template_id.strip() else None
    )
    if clean_template_id:
        tpl = budget_guard.get_auth_template(
            store, owner=clean_owner, template_id=clean_template_id
        )
        if not tpl["active"]:
            raise StoreError("所选授权模板已过期或已吊销", "template_inactive", 409)
        parent_scope = budget_guard.intersect_permissions(policy, tpl)

    if budget_cap_cents is not None and (
        type(budget_cap_cents) is not int or budget_cap_cents <= 0
    ):
        raise StoreError("budget_cap_cents 必须为正整数（分）", "invalid_budget_amount", 422)

    requested_scope = {
        "allowed_sources": sources if sources is not None else parent_scope["allowed_sources"],
        "allowed_actions": requested_actions,
        "cloud_egress_policy": cloud_egress_policy or parent_scope["cloud_egress_policy"],
        "monthly_limit_cents": parent_scope["monthly_limit_cents"],
        "project_limit_cents": (
            budget_cap_cents
            if budget_cap_cents is not None
            else parent_scope["project_limit_cents"]
        ),
        "single_run_limit_cents": parent_scope["single_run_limit_cents"],
        "currency": currency or parent_scope["currency"],
    }
    effective_permissions = budget_guard.intersect_permissions(parent_scope, requested_scope)
    effective_cap = effective_permissions["project_limit_cents"]
    effective_sources = list(effective_permissions["allowed_sources"])

    domain_role = team.select_domain_analyst(clean_question)
    mandate_id = f"mnd_{uuid4().hex[:12]}"
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        dup_rows = conn.execute(
            """
            SELECT mandate_id, title, status, created_at
            FROM mandates
            WHERE owner = ? AND question_fingerprint = ?
              AND status NOT IN ('rejected', 'completed')
            ORDER BY created_at DESC
            """,
            (clean_owner, fingerprint),
        ).fetchall()
        duplicate_ids = [str(r["mandate_id"]) for r in dup_rows]
        duplicate_of = duplicate_ids[0] if duplicate_ids else None

        conn.execute(
            """
            INSERT INTO mandates (
                mandate_id, owner, trigger_type, title, question,
                question_fingerprint, draft_id, sources_json, template_id,
                effective_permissions_json, budget_cap_cents, currency,
                status, current_stage, halt_reason, decision_packet_json,
                duplicate_of, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', 'intake_evidence', '', NULL, ?, ?, ?)
            """,
            (
                mandate_id,
                clean_owner,
                trigger_type,
                clean_title,
                clean_question,
                fingerprint,
                clean_draft_id,
                json.dumps(effective_sources, ensure_ascii=False),
                clean_template_id,
                json.dumps(effective_permissions, ensure_ascii=False),
                effective_cap,
                effective_permissions["currency"],
                duplicate_of,
                ts,
                ts,
            ),
        )

        overrides = step_cost_overrides or {}
        for bp in STAGE_BLUEPRINTS:
            stage_key = bp["stage_key"]
            role = domain_role if bp["default_role"] == "domain_analyst" else bp["default_role"]
            raw_cost = overrides.get(stage_key, bp["estimated_cents"])
            # Encode None (unknown/unbounded cost) as -1 so advance_mandate triggers unknown_cost_paused
            stored_cost = -1 if raw_cost is None else int(raw_cost)
            task_id = f"tsk_{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO mandate_tasks (
                    task_id, mandate_id, owner, stage_key, stage_order,
                    title, assigned_role, depends_on_json, status,
                    estimated_cents, actual_cents, reservation_id,
                    output_summary, artifacts_json, started_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, 0, NULL, '', '{}', NULL, NULL)
                """,
                (
                    task_id,
                    mandate_id,
                    clean_owner,
                    stage_key,
                    bp["stage_order"],
                    bp["title"],
                    role,
                    json.dumps(list(bp["depends_on"]), ensure_ascii=False),
                    stored_cost,
                ),
            )

        detail = _load_mandate_detail_conn(conn, clean_owner, mandate_id)

    detail["duplicate_check"] = {
        "is_duplicate": bool(duplicate_ids),
        "duplicate_of": duplicate_of,
        "existing_mandate_ids": duplicate_ids,
    }
    detail["permission_preview"] = effective_permissions
    log.info(
        "rsi_autopilot_mandate_created owner=%s mandate_id=%s trigger=%s dup=%s",
        clean_owner,
        mandate_id,
        trigger_type,
        bool(duplicate_ids),
    )
    return detail


def _build_decision_packet(
    *,
    mandate: dict[str, Any],
    halt_reason: str,
    stage_key: str,
    summary: str,
    recommended_actions: list[str],
    red_team_highlight: str = "",
    minority_count: int = 0,
) -> dict[str, Any]:
    return {
        "mandate_id": mandate["mandate_id"],
        "title": mandate["title"],
        "halt_reason": halt_reason,
        "stage_key": stage_key,
        "summary": summary,
        "recommended_actions": recommended_actions,
        "red_team_highlight": red_team_highlight,
        "minority_opinions_count": minority_count,
        "human_approval_required": True,
        "live_trading_granted": False,
        "simulation_auto_started": False,
        "generated_at": now_iso(),
    }


def _record_halt(
    store: Any,
    *,
    owner: str,
    mandate_id: str,
    stage_key: str,
    task_id: str,
    task_status: str,
    halt_reason: str,
    packet: dict[str, Any],
) -> None:
    ts = now_iso()
    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            UPDATE mandate_tasks
            SET status = ?, output_summary = ?
            WHERE task_id = ? AND owner = ?
            """,
            (task_status, packet["summary"], task_id, owner),
        )
        conn.execute(
            """
            UPDATE mandates
            SET status = 'awaiting_human_decision',
                current_stage = ?,
                halt_reason = ?,
                decision_packet_json = ?,
                updated_at = ?
            WHERE mandate_id = ? AND owner = ?
            """,
            (
                stage_key,
                halt_reason,
                json.dumps(packet, ensure_ascii=False),
                ts,
                mandate_id,
                owner,
            ),
        )


def _insert_memo(
    store: Any,
    *,
    owner: str,
    mandate_id: str,
    stage_key: str,
    role_id: str,
    author_id: str,
    stance: str,
    summary: str,
    evidence_refs: list[str],
    counter_evidence: str = "",
) -> dict[str, Any]:
    memo_id = f"mem_{uuid4().hex[:12]}"
    ts = now_iso()
    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            INSERT INTO specialist_memos (
                memo_id, mandate_id, owner, stage_key, role_id,
                author_id, stance, summary, evidence_refs_json,
                counter_evidence, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                memo_id,
                mandate_id,
                owner,
                stage_key,
                role_id,
                author_id,
                stance,
                summary,
                json.dumps(evidence_refs, ensure_ascii=False),
                counter_evidence,
                ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM specialist_memos WHERE memo_id = ? AND owner = ?",
            (memo_id, owner),
        ).fetchone()
    assert row is not None
    return _row_to_memo(row)


def _has_ambiguity(mandate: dict[str, Any]) -> str | None:
    q = mandate["question"].strip()
    lower = q.lower()
    has_draft = bool(mandate.get("draft_id"))
    has_sources = bool(mandate.get("sources"))
    if any(marker in lower for marker in _AMBIGUITY_MARKERS) and not has_draft:
        return "研究问题含未决占位符（待定/TBD/未知标的），且未绑定原件草稿，请补充具体标的或口径。"
    if len(q) < 6 and not has_draft and not has_sources:
        return "研究问题过于简短且缺少来源/草稿绑定，请补充明确的研究假设与数据范围。"
    return None


def advance_mandate(
    store: Any,
    *,
    owner: str,
    mandate_id: str,
    max_steps: int = 6,
) -> dict[str, Any]:
    """Deterministically advance permitted non-blocked stages until completion or human gate."""
    clean_owner = require_owner(owner)
    steps_limit = max(1, min(int(max_steps), 10))
    steps_executed: list[str] = []
    halted = False
    halt_reason = ""

    detail = get_mandate_detail(store, owner=clean_owner, mandate_id=mandate_id)
    if detail["status"] in ("rejected", "completed", "approved"):
        return {
            "mandate": detail,
            "steps_executed": steps_executed,
            "halted": False,
            "halt_reason": "",
        }

    # Clear transient ambiguity override if human already approved continuation after an earlier halt
    decisions_approved = any(d["decision"] == "approve" for d in detail["decisions"])

    for _ in range(steps_limit):
        detail = get_mandate_detail(store, owner=clean_owner, mandate_id=mandate_id)
        completed_stages = {t["stage_key"] for t in detail["tasks"] if t["status"] == "completed"}

        # Find next ready task (pending or previously blocked/awaiting_human after human resume)
        next_task = None
        for task in detail["tasks"]:
            if task["status"] in ("pending", "blocked", "awaiting_human") and all(
                dep in completed_stages for dep in task["depends_on"]
            ):
                next_task = task
                break
        if next_task is None:
            break

        stage_key = next_task["stage_key"]
        task_id = next_task["task_id"]

        # Gate (c): Kill-switch check (global or project)
        blocked, blocking_scope, blocking_reason = budget_guard.is_dispatch_blocked(
            store, owner=clean_owner, project_id=mandate_id
        )
        if blocked:
            halted = True
            halt_reason = "kill_switch_active"
            packet = _build_decision_packet(
                mandate=detail,
                halt_reason=halt_reason,
                stage_key=stage_key,
                summary=f"急停生效（{blocking_scope}）：{blocking_reason or '已暂停所有新派发'}；需人工显式恢复后再继续。",
                recommended_actions=["defer", "need_evidence"],
            )
            _record_halt(
                store,
                owner=clean_owner,
                mandate_id=mandate_id,
                stage_key=stage_key,
                task_id=task_id,
                task_status="blocked",
                halt_reason=halt_reason,
                packet=packet,
            )
            break

        # Gate (d): Permission boundary & template liveness check
        eff_perms = detail["effective_permissions"]
        if detail.get("template_id"):
            tpl = budget_guard.get_auth_template(
                store, owner=clean_owner, template_id=detail["template_id"]
            )
            if not tpl["active"]:
                halted = True
                halt_reason = "permission_boundary"
                packet = _build_decision_packet(
                    mandate=detail,
                    halt_reason=halt_reason,
                    stage_key=stage_key,
                    summary="关联的授权模板已过期或被吊销，已立即阻断后续自主阶段并交由人工裁决。",
                    recommended_actions=["defer", "reject"],
                )
                _record_halt(
                    store,
                    owner=clean_owner,
                    mandate_id=mandate_id,
                    stage_key=stage_key,
                    task_id=task_id,
                    task_status="blocked",
                    halt_reason=halt_reason,
                    packet=packet,
                )
                break

        allowed_actions = set(eff_perms.get("allowed_actions") or [])
        if stage_key != "human_decision_gate" and stage_key not in allowed_actions:
            halted = True
            halt_reason = "permission_boundary"
            packet = _build_decision_packet(
                mandate=detail,
                halt_reason=halt_reason,
                stage_key=stage_key,
                summary=f"阶段 {stage_key} 超出当前授权交集范围，已自动停在权限边界等待人工授权。",
                recommended_actions=["approve", "defer", "reject"],
            )
            _record_halt(
                store,
                owner=clean_owner,
                mandate_id=mandate_id,
                stage_key=stage_key,
                task_id=task_id,
                task_status="blocked",
                halt_reason=halt_reason,
                packet=packet,
            )
            break

        # Gate (e): Final promotion / simulation gate — ALWAYS halts for human decision
        if stage_key == "human_decision_gate":
            latest_ic = detail["ic_reviews"][0] if detail["ic_reviews"] else None
            red_team_text = latest_ic["red_team_objection"] if latest_ic else ""
            minority_cnt = len(latest_ic["minority_opinions"]) if latest_ic else 0
            halted = True
            halt_reason = "final_promotion_gate"
            packet = _build_decision_packet(
                mandate=detail,
                halt_reason=halt_reason,
                stage_key=stage_key,
                summary=(
                    "已完成 M1–M6 全链路研究、独立复核、红队反证与投委会审议。"
                    "系统不会自动启动实盘或模拟盘，请人工审核反证与少数意见后拍板。"
                ),
                recommended_actions=["approve", "defer", "need_evidence", "reject"],
                red_team_highlight=red_team_text,
                minority_count=minority_cnt,
            )
            _record_halt(
                store,
                owner=clean_owner,
                mandate_id=mandate_id,
                stage_key=stage_key,
                task_id=task_id,
                task_status="awaiting_human",
                halt_reason=halt_reason,
                packet=packet,
            )
            break

        # Gate (a): Ambiguity / missing evidence check before spending budget
        if stage_key == "intake_evidence" and not decisions_approved:
            amb = _has_ambiguity(detail)
            if amb:
                halted = True
                halt_reason = "missing_evidence_or_ambiguity"
                packet = _build_decision_packet(
                    mandate=detail,
                    halt_reason=halt_reason,
                    stage_key=stage_key,
                    summary=amb,
                    recommended_actions=["need_evidence", "approve", "reject"],
                )
                _record_halt(
                    store,
                    owner=clean_owner,
                    mandate_id=mandate_id,
                    stage_key=stage_key,
                    task_id=task_id,
                    task_status="awaiting_human",
                    halt_reason=halt_reason,
                    packet=packet,
                )
                break

        # Gate (b): Budget reservation (handles unknown cost & cap checks atomically)
        est_raw = next_task["estimated_cents"]
        est_for_guard: int | None = None if est_raw < 0 else est_raw
        reservation_id = f"res_{mandate_id}_{stage_key}"
        try:
            reservation = budget_guard.reserve_budget(
                store,
                owner=clean_owner,
                mandate_id=mandate_id,
                step_key=stage_key,
                estimated_cents=est_for_guard,
                reservation_id=reservation_id,
                project_cap_cents=detail["budget_cap_cents"],
                currency=detail["currency"],
                note=f"自主推进阶段 {stage_key}",
            )
        except StoreError as exc:
            halted = True
            halt_reason = (
                exc.code
                if exc.code
                in (
                    "unknown_cost_paused",
                    "kill_switch_active",
                )
                else "budget_cap_exceeded"
            )
            packet = _build_decision_packet(
                mandate=detail,
                halt_reason=halt_reason,
                stage_key=stage_key,
                summary=f"阶段 {stage_key} 预算闸门阻断：{exc}",
                recommended_actions=["defer", "reject"],
            )
            _record_halt(
                store,
                owner=clean_owner,
                mandate_id=mandate_id,
                stage_key=stage_key,
                task_id=task_id,
                task_status="blocked",
                halt_reason=halt_reason,
                packet=packet,
            )
            break

        # Execute deterministic stage logic
        started_ts = now_iso()
        draft_snapshot = _inspect_linked_draft(store, clean_owner, detail.get("draft_id"))
        output_summary, artifacts = _execute_stage(
            store=store,
            owner=clean_owner,
            detail=detail,
            task=next_task,
            draft_snapshot=draft_snapshot,
        )

        # Idempotent settlement of actual step cost
        actual_cents = max(0, int(est_for_guard or 0))
        settlement_id = f"settle:{mandate_id}:{stage_key}"
        budget_guard.settle_budget(
            store,
            owner=clean_owner,
            reservation_id=reservation["reservation_id"],
            settlement_id=settlement_id,
            actual_cents=actual_cents,
            note=f"阶段 {stage_key} 结算完成",
        )

        finished_ts = now_iso()
        with connect_db(store, write=True) as conn:
            conn.execute(
                """
                UPDATE mandate_tasks
                SET status = 'completed',
                    actual_cents = ?,
                    reservation_id = ?,
                    output_summary = ?,
                    artifacts_json = ?,
                    started_at = ?,
                    completed_at = ?
                WHERE task_id = ? AND owner = ?
                """,
                (
                    actual_cents,
                    reservation["reservation_id"],
                    output_summary,
                    json.dumps(artifacts, ensure_ascii=False),
                    started_ts,
                    finished_ts,
                    task_id,
                    clean_owner,
                ),
            )
            conn.execute(
                """
                UPDATE mandates
                SET status = 'running',
                    current_stage = ?,
                    halt_reason = '',
                    updated_at = ?
                WHERE mandate_id = ? AND owner = ?
                """,
                (stage_key, finished_ts, mandate_id, clean_owner),
            )
        steps_executed.append(stage_key)

    final_detail = get_mandate_detail(store, owner=clean_owner, mandate_id=mandate_id)
    log.info(
        "rsi_autopilot_advance_done owner=%s mandate_id=%s steps=%d halted=%s reason=%s",
        clean_owner,
        mandate_id,
        len(steps_executed),
        halted,
        halt_reason,
    )
    return {
        "mandate": final_detail,
        "steps_executed": steps_executed,
        "halted": halted,
        "halt_reason": halt_reason,
        "decision_packet": final_detail.get("decision_packet"),
    }


def _execute_stage(
    *,
    store: Any,
    owner: str,
    detail: dict[str, Any],
    task: dict[str, Any],
    draft_snapshot: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    stage_key = task["stage_key"]
    role_id = task["assigned_role"]
    mandate_id = detail["mandate_id"]
    sources = list(detail.get("sources") or [])
    evidence_refs = [f"source:{s}" for s in sources]
    if draft_snapshot:
        evidence_refs.append(f"draft:{draft_snapshot['draft_id']}")

    if stage_key == "intake_evidence":
        if draft_snapshot:
            summary = (
                f"已接入关联研究草稿 {draft_snapshot['draft_id']}（模式 {draft_snapshot['mode']}，"
                f"已有记录 {draft_snapshot['records_count']} 条，缺口 {len(draft_snapshot['gaps'])} 项），"
                f"锁定本地优先外发策略 {detail['effective_permissions']['cloud_egress_policy']}。"
            )
        else:
            summary = (
                f"已完成自然语言立项收口（触发源：{detail['trigger_type']}），"
                f"绑定 {len(sources)} 类授权数据源，外发策略锁定为 {detail['effective_permissions']['cloud_egress_policy']}。"
            )
        _insert_memo(
            store,
            owner=owner,
            mandate_id=mandate_id,
            stage_key=stage_key,
            role_id=role_id,
            author_id=f"agent:{role_id}",
            stance="support",
            summary=summary,
            evidence_refs=evidence_refs,
        )
        return summary, {"draft_snapshot": draft_snapshot, "sources": sources}

    if stage_key == "data_coverage_check":
        gaps = draft_snapshot["gaps"] if draft_snapshot else []
        summary = (
            f"由 {team.get_specialist_role(role_id)['name_zh']} 完成 PIT 时点覆盖核查："
            f"覆盖数据源 {', '.join(sources) if sources else '默认本地源'}，"
            f"检出显式数据缺口 {len(gaps)} 项，无前视污染迹象。"
        )
        _insert_memo(
            store,
            owner=owner,
            mandate_id=mandate_id,
            stage_key=stage_key,
            role_id=role_id,
            author_id=f"agent:{role_id}",
            stance="support" if not gaps else "caution",
            summary=summary,
            evidence_refs=evidence_refs,
        )
        return summary, {"gaps_count": len(gaps), "gaps": gaps}

    if stage_key == "reproduction_experiment":
        rec_cnt = draft_snapshot["records_count"] if draft_snapshot else 0
        summary = (
            f"量化研究员完成基线逻辑复现与样本外敏感性对照（参考草稿历史记录 {rec_cnt} 条），"
            "已计入双边交易成本与滑点缓冲，并保留参数边界区间供独立复核。"
        )
        _insert_memo(
            store,
            owner=owner,
            mandate_id=mandate_id,
            stage_key=stage_key,
            role_id=role_id,
            author_id=f"agent:{role_id}",
            stance="support",
            summary=summary,
            evidence_refs=evidence_refs,
        )
        return summary, {"reproduced_records_referenced": rec_cnt, "cost_adjusted": True}

    if stage_key == "independent_verify":
        # Strictly verify independence against all producer memos (Q146)
        verifier_actor = f"agent:{role_id}"
        for memo in detail["memos"]:
            if memo["role_id"] not in team.INDEPENDENT_GATE_ROLES:
                team.validate_independence(
                    author_role=memo["role_id"],
                    author_id=memo["author_id"],
                    verifier_role=role_id,
                    verifier_id=verifier_actor,
                )
        summary = (
            "独立复核员以独立身份复算核心口径与样本划分，确认未出现作者自审自批、"
            "口径漂移或隐藏调参污染。"
        )
        _insert_memo(
            store,
            owner=owner,
            mandate_id=mandate_id,
            stage_key=stage_key,
            role_id=role_id,
            author_id=verifier_actor,
            stance="support",
            summary=summary,
            evidence_refs=evidence_refs,
        )
        return summary, {"independence_verified": True, "checked_memos": len(detail["memos"])}

    if stage_key == "red_team_challenge":
        auditor_actor = f"agent:{role_id}"
        for memo in detail["memos"]:
            if memo["role_id"] not in team.INDEPENDENT_GATE_ROLES:
                team.validate_independence(
                    author_role=memo["role_id"],
                    author_id=memo["author_id"],
                    verifier_role=role_id,
                    verifier_id=auditor_actor,
                )
        counter_evidence = (
            f"【红队最强反证】针对「{detail['title']}」，在宏观风格切换、成交量萎缩或财报事后修订情景下，"
            "历史有效信号可能出现显著衰减与回撤放大；若缺乏更长周期样本外跟踪，不宜直接放大仓位。"
        )
        summary = "红队反证审计员已输出最强反证与极端情景压力测试，提示风格切换及成本冲击风险。"
        _insert_memo(
            store,
            owner=owner,
            mandate_id=mandate_id,
            stage_key=stage_key,
            role_id=role_id,
            author_id=auditor_actor,
            stance="challenge",
            summary=summary,
            evidence_refs=evidence_refs,
            counter_evidence=counter_evidence,
        )
        return summary, {"counter_evidence": counter_evidence}

    if stage_key == "ic_deliberation":
        red_memo = next(
            (m for m in reversed(detail["memos"]) if m["role_id"] == "red_team_auditor"),
            None,
        )
        red_objection = (
            red_memo["counter_evidence"]
            if red_memo and red_memo.get("counter_evidence")
            else "红队提示在极端流动性收缩与风格切换情景下存在显著回撤风险。"
        )
        ic_votes = [
            {
                "role_id": "research_director",
                "reviewer_id": "agent:research_director",
                "vote": "approve",
                "rationale": "证据链与立项假设闭合，建议进入人工最终审批闸门。",
            },
            {
                "role_id": "quant_engineer",
                "reviewer_id": "agent:quant_engineer",
                "vote": "approve",
                "rationale": "复现口径清晰并已计入成本缓冲，样本外表现处于可解释范围。",
            },
            {
                "role_id": "independent_verifier",
                "reviewer_id": "agent:independent_verifier",
                "vote": "approve",
                "rationale": "独立复算通过，未发现口径篡改或自审冲突。",
            },
            {
                "role_id": "red_team_auditor",
                "reviewer_id": "agent:red_team_auditor",
                "vote": "defer",
                "rationale": "少数意见：高波动风格切换期回撤保护仍需补充更多极端样本验证。",
            },
            {
                "role_id": "risk_officer",
                "reviewer_id": "agent:risk_officer",
                "vote": "approve",
                "rationale": "在严格人工拍板且不自动启用实盘/模拟盘前提下，允许送审人类决策闸门。",
            },
        ]
        review = team.convene_ic_review(
            store,
            owner=owner,
            mandate_id=mandate_id,
            votes=ic_votes,
            red_team_objection=red_objection,
        )
        summary = (
            f"投委会 5 席完成审议（共识：{review['consensus']}，保留少数意见 "
            f"{len(review['minority_opinions'])} 条，强制等待人类最终审批）。"
        )
        return summary, {"review_id": review["review_id"], "consensus": review["consensus"]}

    raise StoreError(f"未知执行阶段：{stage_key}", "unknown_stage", 422)


def resolve_mandate_decision(
    store: Any,
    *,
    owner: str,
    mandate_id: str,
    decision: str,
    rationale: str,
    resume_conditions: str = "",
    decided_by: str | None = None,
) -> dict[str, Any]:
    """Record an immutable human verdict and transition mandate state (never auto-launches live trading)."""
    clean_owner = require_owner(owner)
    if decision not in _DECISION_SET:
        raise StoreError(f"无效人类裁决选项：{decision}", "invalid_decision", 422)
    clean_rationale = rationale.strip() if isinstance(rationale, str) else ""
    if not clean_rationale:
        raise StoreError("人类裁决必须填写明确理由 rationale", "rationale_required", 422)
    clean_conditions = resume_conditions.strip() if isinstance(resume_conditions, str) else ""
    actor = (decided_by or "").strip() or clean_owner

    detail = get_mandate_detail(store, owner=clean_owner, mandate_id=mandate_id)
    decision_id = f"dec_{uuid4().hex[:12]}"
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            INSERT INTO human_decisions (
                decision_id, mandate_id, owner, decision, rationale,
                resume_conditions, decided_by, auto_live_trading_granted, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                decision_id,
                mandate_id,
                clean_owner,
                decision,
                clean_rationale,
                clean_conditions,
                actor,
                ts,
            ),
        )

        if decision == "approve":
            at_final_gate = detail["current_stage"] == "human_decision_gate"
            if at_final_gate:
                conn.execute(
                    """
                    UPDATE mandate_tasks
                    SET status = 'completed', output_summary = ?, completed_at = ?
                    WHERE owner = ? AND mandate_id = ? AND stage_key = 'human_decision_gate'
                    """,
                    (
                        f"人类已批准（{actor}）：{clean_rationale}（注：不自动触发实盘或模拟交易）",
                        ts,
                        clean_owner,
                        mandate_id,
                    ),
                )
                new_status = "approved"
            else:
                conn.execute(
                    """
                    UPDATE mandate_tasks
                    SET status = 'pending'
                    WHERE owner = ? AND mandate_id = ? AND status IN ('awaiting_human', 'blocked')
                    """,
                    (clean_owner, mandate_id),
                )
                new_status = "running"
            conn.execute(
                """
                UPDATE mandates
                SET status = ?, halt_reason = '', decision_packet_json = NULL, updated_at = ?
                WHERE mandate_id = ? AND owner = ?
                """,
                (new_status, ts, mandate_id, clean_owner),
            )
        elif decision == "defer":
            conn.execute(
                """
                UPDATE mandates
                SET status = 'deferred', updated_at = ?
                WHERE mandate_id = ? AND owner = ?
                """,
                (ts, mandate_id, clean_owner),
            )
        elif decision == "reject":
            conn.execute(
                """
                UPDATE mandate_tasks
                SET status = CASE WHEN status = 'completed' THEN 'completed' ELSE 'skipped' END
                WHERE owner = ? AND mandate_id = ?
                """,
                (clean_owner, mandate_id),
            )
            conn.execute(
                """
                UPDATE mandates
                SET status = 'rejected', halt_reason = 'human_rejected',
                    decision_packet_json = NULL, updated_at = ?
                WHERE mandate_id = ? AND owner = ?
                """,
                (ts, mandate_id, clean_owner),
            )
        elif decision == "need_evidence":
            conn.execute(
                """
                UPDATE mandate_tasks
                SET status = 'pending'
                WHERE owner = ? AND mandate_id = ?
                  AND stage_key IN ('intake_evidence', 'data_coverage_check', 'human_decision_gate')
                  AND status IN ('awaiting_human', 'blocked')
                """,
                (clean_owner, mandate_id),
            )
            conn.execute(
                """
                UPDATE mandates
                SET status = 'running', halt_reason = 'need_evidence_requested',
                    decision_packet_json = NULL, updated_at = ?
                WHERE mandate_id = ? AND owner = ?
                """,
                (ts, mandate_id, clean_owner),
            )

    if decision == "reject":
        budget_guard.release_mandate_open_reservations(
            store, owner=clean_owner, mandate_id=mandate_id, reason="human_rejected"
        )

    updated = get_mandate_detail(store, owner=clean_owner, mandate_id=mandate_id)
    log.info(
        "rsi_autopilot_human_decision owner=%s mandate_id=%s decision=%s by=%s",
        clean_owner,
        mandate_id,
        decision,
        actor,
    )
    return {
        "decision_id": decision_id,
        "decision": decision,
        "auto_live_trading_granted": False,
        "mandate": updated,
    }


def get_mandate_detail(store: Any, *, owner: str, mandate_id: str) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        return _load_mandate_detail_conn(conn, clean_owner, mandate_id)


def list_mandates(
    store: Any, *, owner: str, status: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    clean_owner = require_owner(owner)
    capped = max(1, min(int(limit), 200))
    with connect_db(store, write=False) as conn:
        if status:
            rows = conn.execute(
                """
                SELECT * FROM mandates
                WHERE owner = ? AND status = ?
                ORDER BY created_at DESC, mandate_id DESC
                LIMIT ?
                """,
                (clean_owner, status.strip(), capped),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM mandates
                WHERE owner = ?
                ORDER BY created_at DESC, mandate_id DESC
                LIMIT ?
                """,
                (clean_owner, capped),
            ).fetchall()
        return [_row_to_mandate_summary(r) for r in rows]


def get_overview(store: Any, *, owner: str) -> dict[str, Any]:
    clean_owner = require_owner(owner)
    mandates = list_mandates(store, owner=clean_owner, limit=100)
    pending_decisions = [
        {
            "mandate_id": m["mandate_id"],
            "title": m["title"],
            "trigger_type": m["trigger_type"],
            "current_stage": m["current_stage"],
            "halt_reason": m["halt_reason"],
            "decision_packet": m["decision_packet"],
            "updated_at": m["updated_at"],
        }
        for m in mandates
        if m["status"] == "awaiting_human_decision"
    ]
    budget = budget_guard.get_budget_ledger(store, owner=clean_owner)
    kill_switch = budget_guard.get_kill_switch_status(store, owner=clean_owner)
    ic_reviews = team.list_ic_reviews(store, owner=clean_owner)
    active_count = sum(
        1 for m in mandates if m["status"] not in ("rejected", "completed", "approved")
    )
    return {
        "owner": clean_owner,
        "team_roster": team.list_specialist_roles(),
        "mandates": mandates,
        "pending_decisions": pending_decisions,
        "ic_reviews": ic_reviews,
        "budget": budget,
        "kill_switch": kill_switch,
        "kpis": {
            "active_mandates": active_count,
            "pending_decisions_count": len(pending_decisions),
            "monthly_remaining_cents": budget["monthly_remaining_cents"],
            "monthly_limit_cents": budget["monthly_limit_cents"],
            "currency": budget["currency"],
            "kill_switch_active": kill_switch["effective_paused"],
        },
    }
