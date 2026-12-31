"""Canonical 9-specialist research team, independence guard & Investment Committee deliberation.

Implements Q8, Q35, and Q145–Q152:
- 9 canonical specialist researcher roles with distinct mandates and coverage domains.
- Strict conflict-of-interest enforcement: authors can NEVER self-verify or self-approve
  as `independent_verifier` or `red_team_auditor` (Q146).
- Investment Committee (`convene_ic_review`) recording structured votes, mandatory
  strongest counter-evidence (`red_team_objection`), verbatim minority opinions (Q149),
  and explicit `human_approval_required: True` (IC NEVER grants live/sim approval).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any
from uuid import uuid4

from ..store import StoreError
from .budget_guard import connect_db, now_iso, require_owner

log = logging.getLogger(__name__)

INDEPENDENT_GATE_ROLES: frozenset[str] = frozenset({"independent_verifier", "red_team_auditor"})
IC_VOTE_VALUES: tuple[str, ...] = ("approve", "defer", "reject", "need_evidence")
_IC_VOTE_SET = frozenset(IC_VOTE_VALUES)

CANONICAL_SPECIALIST_ROLES: tuple[dict[str, Any], ...] = (
    {
        "role_id": "research_director",
        "name_zh": "研究总监",
        "name_en": "Research Director",
        "mandate": "负责自然语言立项拆解、查重、权限预算交集预览、阶段调度与投委会召集。",
        "coverage_domains": ("mandate_intake", "dag_planning", "ic_coordination"),
        "can_author": True,
        "can_verify": False,
        "is_independent_gate": False,
    },
    {
        "role_id": "macro_analyst",
        "name_zh": "宏观研究员",
        "name_en": "Macro Analyst",
        "mandate": "负责利率、流动性、政策周期、通胀与跨资产宏观土壤判别。",
        "coverage_domains": ("macro_cycle", "rates_liquidity", "policy_regime"),
        "can_author": True,
        "can_verify": False,
        "is_independent_gate": False,
    },
    {
        "role_id": "strategy_analyst",
        "name_zh": "策略研究员",
        "name_en": "Strategy Analyst",
        "mandate": "负责市场风格、估值分位、大类配置与行业轮动框架评估。",
        "coverage_domains": ("market_regime", "style_rotation", "asset_allocation"),
        "can_author": True,
        "can_verify": False,
        "is_independent_gate": False,
    },
    {
        "role_id": "industry_analyst",
        "name_zh": "行业研究员",
        "name_en": "Industry Analyst",
        "mandate": "负责产业链供需、景气追踪、竞争格局与行业数据覆盖度核查。",
        "coverage_domains": ("supply_chain", "sector_prosperity", "competitive_landscape"),
        "can_author": True,
        "can_verify": False,
        "is_independent_gate": False,
    },
    {
        "role_id": "equity_analyst",
        "name_zh": "个股研究员",
        "name_en": "Equity Analyst",
        "mandate": "负责公司财报质量、盈利预测假设、估值锚定与公司治理核查。",
        "coverage_domains": ("financials", "earnings_forecast", "valuation", "governance"),
        "can_author": True,
        "can_verify": False,
        "is_independent_gate": False,
    },
    {
        "role_id": "quant_engineer",
        "name_zh": "量化研究员",
        "name_en": "Quant Engineer",
        "mandate": "负责因子/策略复现实验、样本外稳健性、参数敏感性与交易成本建模。",
        "coverage_domains": ("reproduction", "factor_testing", "oos_validation", "cost_model"),
        "can_author": True,
        "can_verify": False,
        "is_independent_gate": False,
    },
    {
        "role_id": "independent_verifier",
        "name_zh": "独立复核员",
        "name_en": "Independent Verifier",
        "mandate": "独立复算原件口径与回测指标，阻断过拟合与自审自批（禁止兼任作者）。",
        "coverage_domains": ("independent_recompute", "pit_integrity", "reproducibility"),
        "can_author": False,
        "can_verify": True,
        "is_independent_gate": True,
    },
    {
        "role_id": "red_team_auditor",
        "name_zh": "红队反证审计员",
        "name_en": "Red-Team Auditor",
        "mandate": "主动构建最强反证、幸存者/前视偏差质疑与极端失效情景压力测试。",
        "coverage_domains": ("counter_evidence", "bias_audit", "failure_scenarios"),
        "can_author": False,
        "can_verify": True,
        "is_independent_gate": True,
    },
    {
        "role_id": "risk_officer",
        "name_zh": "首席风控官",
        "name_en": "Chief Risk Officer",
        "mandate": "审查回撤/仓位/流动性约束、合规红线与人类审批闸门，拥有一票否决建议权。",
        "coverage_domains": ("drawdown_limits", "liquidity_risk", "compliance_gates"),
        "can_author": False,
        "can_verify": True,
        "is_independent_gate": False,
    },
)

_ROLE_BY_ID: dict[str, dict[str, Any]] = {
    role["role_id"]: {**role, "coverage_domains": list(role["coverage_domains"])}
    for role in CANONICAL_SPECIALIST_ROLES
}


def list_specialist_roles() -> list[dict[str, Any]]:
    return [
        {**role, "coverage_domains": list(role["coverage_domains"])}
        for role in CANONICAL_SPECIALIST_ROLES
    ]


def get_specialist_role(role_id: str) -> dict[str, Any]:
    clean = role_id.strip() if isinstance(role_id, str) else ""
    if clean not in _ROLE_BY_ID:
        raise StoreError(f"未知研究员角色：{clean}", "unknown_specialist_role", 422)
    role = _ROLE_BY_ID[clean]
    return {**role, "coverage_domains": list(role["coverage_domains"])}


def select_domain_analyst(question: str) -> str:
    """Deterministically route a research question to the best-fit coverage specialist."""
    text = (question or "").lower()
    if any(
        k in text
        for k in ("宏观", "利率", "降息", "社融", "cpi", "ppi", "美联储", "fed", "gdp", "汇率")
    ):
        return "macro_analyst"
    if any(
        k in text
        for k in ("轮动", "风格", "配置", "大类", "红利", "宽基", "指数", "etf", "择时", "土壤")
    ):
        return "strategy_analyst"
    if any(
        k in text
        for k in ("财报", "毛利率", "roe", "估值", "pe", "pb", "个股", "龙头", "公司", ".sh", ".sz")
    ):
        return "equity_analyst"
    return "industry_analyst"


def validate_independence(
    *,
    author_role: str,
    author_id: str,
    verifier_role: str,
    verifier_id: str,
) -> None:
    """Enforce Q146: authors can NEVER self-verify or self-approve as independent verifier/red-team."""
    get_specialist_role(author_role)
    get_specialist_role(verifier_role)

    clean_author = author_id.strip().lower() if isinstance(author_id, str) else ""
    clean_verifier = verifier_id.strip().lower() if isinstance(verifier_id, str) else ""
    if not clean_author or not clean_verifier:
        raise StoreError("缺少作者或复核人身份标识", "identity_required", 422)

    if verifier_role in INDEPENDENT_GATE_ROLES:
        if author_role == verifier_role:
            log.warning(
                "rsi_autopilot_coi_blocked reason=same_role role=%s actor=%s",
                verifier_role,
                clean_verifier,
            )
            raise StoreError(
                f"利益冲突阻断：角色 {author_role} 不得自审或自批独立复核/红队闸门",
                "conflict_of_interest",
                409,
            )
        if clean_author == clean_verifier:
            log.warning(
                "rsi_autopilot_coi_blocked reason=same_actor author=%s verifier_role=%s",
                clean_author,
                verifier_role,
            )
            raise StoreError(
                f"利益冲突阻断：作者 {author_id} 不得担任 {verifier_role} 对本人研究结论进行独立复核或红队批准",
                "conflict_of_interest",
                409,
            )
    elif clean_author == clean_verifier and author_role == verifier_role:
        raise StoreError(
            f"利益冲突阻断：{author_id}（{author_role}）不能自我复核",
            "conflict_of_interest",
            409,
        )


def _row_to_ic_review(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "review_id": row["review_id"],
        "mandate_id": row["mandate_id"],
        "owner": row["owner"],
        "votes": json.loads(row["votes_json"]),
        "consensus": row["consensus"],
        "red_team_objection": row["red_team_objection"],
        "minority_opinions": json.loads(row["minority_opinions_json"]),
        "human_approval_required": bool(row["human_approval_required"]),
        "live_or_sim_granted": bool(row["live_or_sim_granted"]),
        "created_at": row["created_at"],
    }


def _compute_ic_consensus(votes: list[dict[str, Any]]) -> str:
    vote_counts = {v: 0 for v in IC_VOTE_VALUES}
    for entry in votes:
        vote_counts[entry["vote"]] += 1

    # Risk officer or red-team reject triggers reject consensus immediately
    if any(
        entry["role_id"] in ("risk_officer", "red_team_auditor") and entry["vote"] == "reject"
        for entry in votes
    ):
        return "reject"
    if vote_counts["reject"] >= max(1, (len(votes) + 1) // 2):
        return "reject"
    if vote_counts["need_evidence"] > 0:
        return "need_evidence"
    if vote_counts["approve"] > len(votes) / 2:
        return "approve"
    if vote_counts["defer"] > 0 or vote_counts["reject"] > 0:
        return "defer"
    return "approve"


def convene_ic_review(
    store: Any,
    *,
    owner: str,
    mandate_id: str,
    votes: list[dict[str, Any]],
    red_team_objection: str,
    minority_opinions: list[dict[str, Any]] | list[str] | None = None,
    author_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Record a formal Investment Committee deliberation with verbatim minority opinions (Q149).

    IC votes NEVER grant live trading or simulation execution approval (`human_approval_required=True`).
    """
    clean_owner = require_owner(owner)
    if not isinstance(votes, list) or len(votes) == 0:
        raise StoreError("投委会审议至少需要一条结构化投票记录", "ic_votes_required", 422)

    clean_objection = red_team_objection.strip() if isinstance(red_team_objection, str) else ""
    if len(clean_objection) < 5:
        raise StoreError(
            "投委会审议必须包含有效的最强反证（red_team_objection 至少 5 个字符）",
            "red_team_objection_required",
            422,
        )

    normalized_votes: list[dict[str, Any]] = []
    seen_roles: set[str] = set()
    for item in votes:
        if not isinstance(item, dict):
            raise StoreError("投票记录格式无效", "invalid_ic_vote", 422)
        role_id = str(item.get("role_id") or "").strip()
        get_specialist_role(role_id)
        reviewer_id = str(item.get("reviewer_id") or "").strip()
        if not reviewer_id:
            raise StoreError(f"角色 {role_id} 缺少投票人标识 reviewer_id", "invalid_ic_vote", 422)
        vote = str(item.get("vote") or "").strip()
        if vote not in _IC_VOTE_SET:
            raise StoreError(f"无效投票选项：{vote}", "invalid_ic_vote", 422)
        rationale = str(item.get("rationale") or "").strip()
        if not rationale:
            raise StoreError(f"角色 {role_id} 投票必须附带理由 rationale", "invalid_ic_vote", 422)
        if role_id in seen_roles:
            raise StoreError(f"投委会角色 {role_id} 不可重复投票", "duplicate_ic_role", 422)
        seen_roles.add(role_id)
        normalized_votes.append(
            {
                "role_id": role_id,
                "reviewer_id": reviewer_id,
                "vote": vote,
                "rationale": rationale,
            }
        )

    with connect_db(store, write=True) as conn:
        mandate = conn.execute(
            "SELECT mandate_id FROM mandates WHERE mandate_id = ? AND owner = ?",
            (mandate_id, clean_owner),
        ).fetchone()
        if mandate is None:
            raise StoreError("未找到目标研究课题", "mandate_not_found", 404)

        # Collect known producer authors from memos plus caller-supplied author_ids
        memo_authors = conn.execute(
            """
            SELECT DISTINCT role_id, author_id
            FROM specialist_memos
            WHERE owner = ? AND mandate_id = ?
              AND role_id NOT IN ('independent_verifier', 'red_team_auditor', 'risk_officer')
            """,
            (clean_owner, mandate_id),
        ).fetchall()
        author_pairs: list[tuple[str, str]] = [
            (str(r["role_id"]), str(r["author_id"])) for r in memo_authors
        ]
        for aid in author_ids or []:
            if isinstance(aid, str) and aid.strip():
                author_pairs.append(("quant_engineer", aid.strip()))

        # Enforce Q146 conflict-of-interest check on independent gate roles
        for entry in normalized_votes:
            if entry["role_id"] in INDEPENDENT_GATE_ROLES:
                for author_role, author_id in author_pairs:
                    validate_independence(
                        author_role=author_role,
                        author_id=author_id,
                        verifier_role=entry["role_id"],
                        verifier_id=entry["reviewer_id"],
                    )

        consensus = _compute_ic_consensus(normalized_votes)

        # Preserve verbatim dissenting votes plus any explicit minority opinions (Q149)
        preserved_minorities: list[dict[str, Any]] = []
        for entry in normalized_votes:
            if entry["vote"] != consensus:
                preserved_minorities.append(
                    {
                        "role_id": entry["role_id"],
                        "reviewer_id": entry["reviewer_id"],
                        "vote": entry["vote"],
                        "verbatim_opinion": entry["rationale"],
                    }
                )
        for raw_m in minority_opinions or []:
            if isinstance(raw_m, str) and raw_m.strip():
                preserved_minorities.append(
                    {
                        "role_id": "minority_dissent",
                        "reviewer_id": "recorded_verbatim",
                        "vote": "defer",
                        "verbatim_opinion": raw_m,
                    }
                )
            elif isinstance(raw_m, dict):
                text = str(
                    raw_m.get("verbatim_opinion")
                    or raw_m.get("opinion")
                    or raw_m.get("rationale")
                    or ""
                )
                if text.strip():
                    preserved_minorities.append(
                        {
                            "role_id": str(raw_m.get("role_id") or "minority_dissent"),
                            "reviewer_id": str(raw_m.get("reviewer_id") or "recorded_verbatim"),
                            "vote": str(raw_m.get("vote") or "defer"),
                            "verbatim_opinion": text,
                        }
                    )

        review_id = f"icr_{uuid4().hex[:12]}"
        ts = now_iso()
        conn.execute(
            """
            INSERT INTO ic_reviews (
                review_id, mandate_id, owner, votes_json, consensus,
                red_team_objection, minority_opinions_json,
                human_approval_required, live_or_sim_granted, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
            """,
            (
                review_id,
                mandate_id,
                clean_owner,
                json.dumps(normalized_votes, ensure_ascii=False),
                consensus,
                clean_objection,
                json.dumps(preserved_minorities, ensure_ascii=False),
                ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM ic_reviews WHERE review_id = ? AND owner = ?",
            (review_id, clean_owner),
        ).fetchone()
    assert row is not None
    log.info(
        "rsi_autopilot_ic_review_recorded owner=%s mandate_id=%s review_id=%s consensus=%s minorities=%d",
        clean_owner,
        mandate_id,
        review_id,
        consensus,
        len(preserved_minorities),
    )
    return _row_to_ic_review(row)


def list_ic_reviews(
    store: Any, *, owner: str, mandate_id: str | None = None
) -> list[dict[str, Any]]:
    clean_owner = require_owner(owner)
    with connect_db(store, write=False) as conn:
        if mandate_id:
            rows = conn.execute(
                """
                SELECT * FROM ic_reviews
                WHERE owner = ? AND mandate_id = ?
                ORDER BY created_at DESC
                """,
                (clean_owner, mandate_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM ic_reviews
                WHERE owner = ?
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (clean_owner,),
            ).fetchall()
        return [_row_to_ic_review(r) for r in rows]
