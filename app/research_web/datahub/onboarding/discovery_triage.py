"""Discovery, capability deduplication, and license/cost/rights auto-triage (R1, R2, R19).

Implements R2 Option B (conditional autonomous onboarding) and R19 Q1/Q6:
- Evaluates license (`open`, `commercial`, `restricted`, `unknown`), cost tier,
  storage rights, and redistribution rights.
- Strictly refuses to auto-proceed paid, restricted, or unknown-license sources.
- Triages into `auto_proceed`, `partial_pause_decision_queue`, or `blocked`.
- Deduplicates shared authorization/license gaps into a single decision queue item
  while letting independently eligible capabilities proceed.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

LICENSE_TYPES: frozenset[str] = frozenset({"open", "commercial", "restricted", "unknown"})
COST_TIERS: frozenset[str] = frozenset(
    {"free", "included_subscription", "metered", "paid_new", "unknown"}
)
STORAGE_RIGHTS: frozenset[str] = frozenset(
    {"allow_long_term", "cache_only", "no_storage", "unknown"}
)
REDISTRIBUTION_RIGHTS: frozenset[str] = frozenset(
    {"allow", "internal_only", "prohibited", "unknown"}
)
TRIAGE_VERDICTS: frozenset[str] = frozenset(
    {"auto_proceed", "partial_pause_decision_queue", "blocked"}
)


@dataclass(frozen=True)
class CapabilityOffering:
    """One business capability offered by a candidate data source."""

    capability_id: str
    dataset_name: str = ""
    markets: tuple[str, ...] = ()
    frequency: str = "daily"
    adjustment: str = "raw"
    historical_pit: bool = False
    cost_tier: str | None = None
    license_type: str | None = None
    requires_new_authorization: bool = False
    independent_upstream: bool = False
    quality_improvement: bool = False
    storage_rights: str | None = None


@dataclass(frozen=True)
class CandidateSourceSpec:
    """Normalized candidate source specification entering discovery & triage."""

    source_id: str
    display_name: str
    doc_url: str = ""
    license_type: str = "unknown"
    cost_tier: str = "unknown"
    storage_rights: str = "unknown"
    redistribution_rights: str = "unknown"
    existing_authorization: bool = False
    credential_required: bool = False
    credential_configured: bool = False
    research_question: str = ""
    capabilities: tuple[CapabilityOffering, ...] = ()


@dataclass(frozen=True)
class DecisionQueueItem:
    """Consolidated user decision item for authorization, license, cost, or rights gaps."""

    decision_id: str
    category: (
        str  # license | cost | authorization | storage_rights | redistribution_rights | credentials
    )
    title: str
    reason: str
    affected_capabilities: tuple[str, ...]
    blocking: bool = True
    status: str = "pending"  # pending | approved | rejected | deferred
    resolved_by: str | None = None
    resolved_at: str | None = None
    resolution_note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["affected_capabilities"] = list(self.affected_capabilities)
        return payload


@dataclass(frozen=True)
class CapabilityAssessment:
    """Capability-level deduplication, value gain, and proceedability assessment."""

    capability_id: str
    value_classification: str  # new_coverage | quality_improvement | independent_corroboration | backup | duplicate_skip
    proceedable: bool
    blocked_reason: str | None = None
    effective_license: str = "unknown"
    effective_cost_tier: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TriageResult:
    """Deterministic auto-triage verdict for a candidate source."""

    source_id: str
    verdict: str  # auto_proceed | partial_pause_decision_queue | blocked
    auto_proceed_allowed: bool
    license_type: str
    cost_tier: str
    storage_rights: str
    redistribution_rights: str
    existing_authorization: bool
    summary: str
    proceedable_capabilities: tuple[str, ...] = ()
    paused_capabilities: tuple[str, ...] = ()
    blocked_capabilities: tuple[str, ...] = ()
    capability_assessments: tuple[CapabilityAssessment, ...] = ()
    decision_queue: tuple[DecisionQueueItem, ...] = ()
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "verdict": self.verdict,
            "auto_proceed_allowed": self.auto_proceed_allowed,
            "license_type": self.license_type,
            "cost_tier": self.cost_tier,
            "storage_rights": self.storage_rights,
            "redistribution_rights": self.redistribution_rights,
            "existing_authorization": self.existing_authorization,
            "summary": self.summary,
            "proceedable_capabilities": list(self.proceedable_capabilities),
            "paused_capabilities": list(self.paused_capabilities),
            "blocked_capabilities": list(self.blocked_capabilities),
            "capability_assessments": [item.to_dict() for item in self.capability_assessments],
            "decision_queue": [item.to_dict() for item in self.decision_queue],
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class ResearchGapReport:
    """Active discovery gap analysis from a user research need against existing DataHub catalog."""

    research_question: str
    required_capabilities: tuple[str, ...]
    covered_capabilities: tuple[str, ...]
    missing_capabilities: tuple[str, ...]
    recommended_sources: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "research_question": self.research_question,
            "required_capabilities": list(self.required_capabilities),
            "covered_capabilities": list(self.covered_capabilities),
            "missing_capabilities": list(self.missing_capabilities),
            "recommended_sources": list(self.recommended_sources),
        }


def _normalize_enum(value: str | None, allowed: frozenset[str], default: str = "unknown") -> str:
    cleaned = (value or "").strip().lower()
    return cleaned if cleaned in allowed else default


def _decision_id(source_id: str, category: str, key: str) -> str:
    digest = hashlib.sha256(f"{source_id}:{category}:{key}".encode()).hexdigest()[:12]
    return f"dec-{digest}"


def _classify_capability_value(cap: CapabilityOffering, existing_capabilities: set[str]) -> str:
    if cap.capability_id not in existing_capabilities:
        return "new_coverage"
    if cap.quality_improvement:
        return "quality_improvement"
    if cap.independent_upstream:
        return "independent_corroboration"
    if cap.historical_pit:
        return "quality_improvement"
    return "backup"


def triage_candidate_source(
    candidate: CandidateSourceSpec,
    *,
    existing_capabilities: set[str] | frozenset[str] | None = None,
) -> TriageResult:
    """Evaluate license, cost, storage/redistribution rights, and capability gain.

    Safety invariants (R2 Option B & R19 Q6):
    1. `restricted` license without explicit authorization -> `blocked`.
    2. `unknown` license -> NEVER `auto_proceed` (requires decision queue).
    3. `paid_new`, `metered`, or `unknown` cost tier -> NEVER `auto_proceed`.
    4. `commercial` license without `existing_authorization=True` -> NEVER `auto_proceed`.
    5. `unknown` storage or redistribution rights -> NEVER `auto_proceed`.
    6. Mixed capabilities (some free/authorized, some paid/unlicensed) ->
       `partial_pause_decision_queue`, keeping eligible capabilities proceedable while
       consolidating blocked capabilities into deduplicated decision items.
    """
    existing = set(existing_capabilities or ())
    license_type = _normalize_enum(candidate.license_type, LICENSE_TYPES)
    cost_tier = _normalize_enum(candidate.cost_tier, COST_TIERS)
    storage_rights = _normalize_enum(candidate.storage_rights, STORAGE_RIGHTS)
    redistribution_rights = _normalize_enum(candidate.redistribution_rights, REDISTRIBUTION_RIGHTS)

    capabilities = candidate.capabilities or (
        CapabilityOffering(capability_id=f"{candidate.source_id}.default"),
    )
    all_cap_ids = tuple(cap.capability_id for cap in capabilities)

    reasons: list[str] = []
    decision_buckets: dict[tuple[str, str], dict[str, Any]] = {}

    def _add_decision(
        category: str,
        key: str,
        title: str,
        reason: str,
        cap_ids: list[str],
        *,
        blocking: bool = True,
    ) -> None:
        bucket_key = (category, key)
        if bucket_key not in decision_buckets:
            decision_buckets[bucket_key] = {
                "decision_id": _decision_id(candidate.source_id, category, key),
                "category": category,
                "title": title,
                "reason": reason,
                "caps": [],
                "blocking": blocking,
            }
        for cid in cap_ids:
            if cid not in decision_buckets[bucket_key]["caps"]:
                decision_buckets[bucket_key]["caps"].append(cid)

    # Hard block checks at source level
    if license_type == "restricted" and not candidate.existing_authorization:
        reasons.append("restricted_license_without_authorization")
        _add_decision(
            "license",
            "restricted_license",
            "受限许可来源已拦截",
            "数据源声明为 restricted 受限许可且当前账号无有效授权，禁止自动接入。",
            list(all_cap_ids),
            blocking=True,
        )
        assessments = tuple(
            CapabilityAssessment(
                capability_id=cap.capability_id,
                value_classification=_classify_capability_value(cap, existing),
                proceedable=False,
                blocked_reason="restricted_license_without_authorization",
                effective_license="restricted",
                effective_cost_tier=_normalize_enum(cap.cost_tier or cost_tier, COST_TIERS),
            )
            for cap in capabilities
        )
        decisions = tuple(
            DecisionQueueItem(
                decision_id=b["decision_id"],
                category=b["category"],
                title=b["title"],
                reason=b["reason"],
                affected_capabilities=tuple(b["caps"]),
                blocking=b["blocking"],
            )
            for b in decision_buckets.values()
        )
        log.info(
            "datahub_onboarding_triaged",
            source_id=candidate.source_id,
            verdict="blocked",
            license_type=license_type,
            cost_tier=cost_tier,
        )
        return TriageResult(
            source_id=candidate.source_id,
            verdict="blocked",
            auto_proceed_allowed=False,
            license_type=license_type,
            cost_tier=cost_tier,
            storage_rights=storage_rights,
            redistribution_rights=redistribution_rights,
            existing_authorization=candidate.existing_authorization,
            summary="来源许可受限且未获授权，已自动拦截（blocked）。",
            blocked_capabilities=all_cap_ids,
            capability_assessments=assessments,
            decision_queue=decisions,
            reasons=tuple(reasons),
        )

    # Source-wide decision checks that pause full auto-proceed
    source_level_pause = False
    if license_type == "unknown":
        source_level_pause = True
        reasons.append("unknown_license_requires_confirmation")
        _add_decision(
            "license",
            "unknown_license",
            "确认数据源许可协议",
            "数据源许可类型未知（unknown），不得自动接纳，需人工核对官方许可条款。",
            list(all_cap_ids),
        )
    elif license_type == "commercial" and not candidate.existing_authorization:
        source_level_pause = True
        reasons.append("commercial_license_requires_authorization")
        _add_decision(
            "authorization",
            "commercial_authorization",
            "确认商业数据源授权",
            "商业许可（commercial）未声明已有授权，需用户确认授权范围后方可接入。",
            list(all_cap_ids),
        )

    if storage_rights == "unknown":
        source_level_pause = True
        reasons.append("unknown_storage_rights")
        _add_decision(
            "storage_rights",
            "unknown_storage_rights",
            "确认本地存储与缓存许可",
            "未明确允许长期存储、仅缓存或禁止存储（storage_rights=unknown），需用户确认落库边界。",
            list(all_cap_ids),
        )

    if redistribution_rights == "unknown":
        source_level_pause = True
        reasons.append("unknown_redistribution_rights")
        _add_decision(
            "redistribution_rights",
            "unknown_redistribution_rights",
            "确认加工与再分发许可",
            "再分发与导出权限未知（redistribution_rights=unknown），需用户确认展示与导出限制。",
            list(all_cap_ids),
        )

    if candidate.credential_required and not candidate.credential_configured:
        source_level_pause = True
        reasons.append("credential_configuration_required")
        _add_decision(
            "credentials",
            "missing_credentials",
            "在本机凭据库配置访问凭据",
            "数据源需要认证凭据，请通过本机设置页或系统凭据库配置后继续（禁止写入代码或日志）。",
            list(all_cap_ids),
        )

    # Per-capability evaluation (supports partial pause where free caps proceed while paid caps wait)
    assessments_list: list[CapabilityAssessment] = []
    proceedable_caps: list[str] = []
    paused_caps: list[str] = []
    blocked_caps: list[str] = []

    for cap in capabilities:
        eff_license = _normalize_enum(cap.license_type or license_type, LICENSE_TYPES)
        eff_cost = _normalize_enum(cap.cost_tier or cost_tier, COST_TIERS)
        eff_storage = _normalize_enum(cap.storage_rights or storage_rights, STORAGE_RIGHTS)
        val_cls = _classify_capability_value(cap, existing)

        cap_blocked_reason: str | None = None
        if eff_license == "restricted" and not candidate.existing_authorization:
            cap_blocked_reason = "capability_restricted_license"
            blocked_caps.append(cap.capability_id)
            _add_decision(
                "license",
                "cap_restricted_license",
                "部分能力受限许可已拦截",
                f"能力 {cap.capability_id} 属于受限许可且未授权，已隔离拦截。",
                [cap.capability_id],
            )
        elif eff_license == "unknown":
            cap_blocked_reason = "capability_unknown_license"
            paused_caps.append(cap.capability_id)
            _add_decision(
                "license",
                "unknown_license",
                "确认数据源许可协议",
                "数据源许可类型未知（unknown），不得自动接纳，需人工核对官方许可条款。",
                [cap.capability_id],
            )
        elif eff_cost in {"paid_new", "metered", "unknown"}:
            cap_blocked_reason = f"cost_requires_approval:{eff_cost}"
            paused_caps.append(cap.capability_id)
            reasons.append(f"capability_cost_pause:{cap.capability_id}:{eff_cost}")
            _add_decision(
                "cost",
                f"cost_{eff_cost}",
                "确认新增费用或计费额度",
                f"费用等级为 {eff_cost}，禁止自动产生新增费用或消耗计费额度，需用户确认预算边界。",
                [cap.capability_id],
            )
        elif eff_cost == "included_subscription" and not candidate.existing_authorization:
            cap_blocked_reason = "subscription_authorization_unconfirmed"
            paused_caps.append(cap.capability_id)
            reasons.append(f"subscription_unconfirmed:{cap.capability_id}")
            _add_decision(
                "authorization",
                "subscription_authorization",
                "确认既有订阅授权有效",
                "能力依赖既有订阅，但当前未确认账号授权有效，需用户核实授权后再接入。",
                [cap.capability_id],
            )
        elif cap.requires_new_authorization:
            cap_blocked_reason = "capability_requires_new_authorization"
            paused_caps.append(cap.capability_id)
            reasons.append(f"new_auth_required:{cap.capability_id}")
            _add_decision(
                "authorization",
                "new_capability_authorization",
                "确认扩展能力授权",
                "该能力需额外开通字段或市场权限，暂挂起等待确认，不影响其余已获权能力。",
                [cap.capability_id],
            )
        elif eff_storage == "unknown":
            cap_blocked_reason = "unknown_storage_rights"
            paused_caps.append(cap.capability_id)
            _add_decision(
                "storage_rights",
                "unknown_storage_rights",
                "确认本地存储与缓存许可",
                "未明确允许长期存储、仅缓存或禁止存储（storage_rights=unknown），需用户确认落库边界。",
                [cap.capability_id],
            )
        elif source_level_pause:
            cap_blocked_reason = "source_level_decision_pending"
            paused_caps.append(cap.capability_id)
        else:
            proceedable_caps.append(cap.capability_id)

        assessments_list.append(
            CapabilityAssessment(
                capability_id=cap.capability_id,
                value_classification=val_cls,
                proceedable=cap_blocked_reason is None,
                blocked_reason=cap_blocked_reason,
                effective_license=eff_license,
                effective_cost_tier=eff_cost,
            )
        )

    decisions = tuple(
        DecisionQueueItem(
            decision_id=b["decision_id"],
            category=b["category"],
            title=b["title"],
            reason=b["reason"],
            affected_capabilities=tuple(b["caps"]),
            blocking=b["blocking"],
        )
        for b in decision_buckets.values()
    )

    if blocked_caps and not proceedable_caps and not paused_caps:
        verdict = "blocked"
        auto_proceed_allowed = False
        summary = "所有候选能力均因许可受限被拦截（blocked）。"
    elif not decisions and proceedable_caps and not paused_caps and not blocked_caps:
        verdict = "auto_proceed"
        auto_proceed_allowed = True
        summary = (
            f"满足有条件自主接入标准（许可={license_type}，费用={cost_tier}），"
            f"共 {len(proceedable_caps)} 项能力可自动推进验证；变更长期默认源仍须用户显式批准。"
        )
    else:
        verdict = "partial_pause_decision_queue"
        auto_proceed_allowed = False
        if proceedable_caps:
            summary = (
                f"局部等待决策：{len(proceedable_caps)} 项符合条件能力可继续推进，"
                f"{len(paused_caps) + len(blocked_caps)} 项受阻能力已合并为 {len(decisions)} 项待决事项。"
            )
        else:
            summary = (
                f"待用户决策：存在 {len(decisions)} 项许可/费用/授权待决事项，"
                "未确认前不会自动接入或产生费用。"
            )

    dedup_reasons = tuple(dict.fromkeys(reasons))
    log.info(
        "datahub_onboarding_triaged",
        source_id=candidate.source_id,
        verdict=verdict,
        proceedable=len(proceedable_caps),
        paused=len(paused_caps),
        blocked=len(blocked_caps),
        decisions=len(decisions),
    )
    return TriageResult(
        source_id=candidate.source_id,
        verdict=verdict,
        auto_proceed_allowed=auto_proceed_allowed,
        license_type=license_type,
        cost_tier=cost_tier,
        storage_rights=storage_rights,
        redistribution_rights=redistribution_rights,
        existing_authorization=candidate.existing_authorization,
        summary=summary,
        proceedable_capabilities=tuple(proceedable_caps),
        paused_capabilities=tuple(paused_caps),
        blocked_capabilities=tuple(blocked_caps),
        capability_assessments=tuple(assessments_list),
        decision_queue=decisions,
        reasons=dedup_reasons,
    )


def analyze_research_gap(
    research_question: str,
    required_capabilities: list[str] | tuple[str, ...],
    existing_capabilities: set[str] | frozenset[str],
    candidate_pool: list[CandidateSourceSpec] | tuple[CandidateSourceSpec, ...] = (),
) -> ResearchGapReport:
    """Identify uncovered capabilities for a research question and triage candidate sources."""
    req = tuple(dict.fromkeys(cap.strip() for cap in required_capabilities if cap.strip()))
    covered = tuple(cap for cap in req if cap in existing_capabilities)
    missing = tuple(cap for cap in req if cap not in existing_capabilities)
    missing_set = set(missing)

    recommended: list[dict[str, Any]] = []
    for candidate in candidate_pool:
        matched = [
            cap.capability_id for cap in candidate.capabilities if cap.capability_id in missing_set
        ]
        if not matched:
            continue
        triage = triage_candidate_source(candidate, existing_capabilities=existing_capabilities)
        recommended.append(
            {
                "source_id": candidate.source_id,
                "display_name": candidate.display_name,
                "fills_gaps": matched,
                "triage_verdict": triage.verdict,
                "auto_proceed_allowed": triage.auto_proceed_allowed,
                "decision_count": len(triage.decision_queue),
            }
        )

    return ResearchGapReport(
        research_question=research_question.strip(),
        required_capabilities=req,
        covered_capabilities=covered,
        missing_capabilities=missing,
        recommended_sources=tuple(recommended),
    )
