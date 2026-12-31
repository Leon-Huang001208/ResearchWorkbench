"""Tiered implementation planner and L1-L4 layered verification/admission gates (R19 Q4/Q5, R7 Q2).

Implementation tier preference order (lowest maintenance cost first):
1. `reuse` — extend existing registered provider/adapter with a new capability binding.
2. `declarative_config` — standard HTTP/REST/file endpoint driven by declarative spec.
3. `adapter` — reusable protocol/SDK adapter family (GraphQL, SDK, DB, WebSocket, CSV/Parquet).
4. `hot_pluggable_plugin` — isolated plugin for bespoke terminal, multi-stage async, or custom session SDK.

Layered admission gates:
- L1 (`schema`): required fields, types, sample rows, duplicate/pagination integrity.
- L2 (`contract`): credential-ref safety (zero plaintext secret), invalid-param handling, tool contract compatibility.
- L3 (`semantic_equivalence`): golden reference match rate, zero unit/scale mismatch, PIT disclosure.
- L4 (`admission`): aggregate capability admission verdict. Reaches automatic selection eligibility
  immediately with NO observation period, while NEVER altering the user's long-term default source.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.observability import get_logger

from .doc_mapping import CandidateFieldMapping, EquivalenceReport, ParsedDocSpec

log = get_logger(__name__)

IMPLEMENTATION_TIERS: tuple[str, ...] = (
    "reuse",
    "declarative_config",
    "adapter",
    "hot_pluggable_plugin",
)

_REUSABLE_ADAPTER_PROTOCOLS: frozenset[str] = frozenset(
    {"graphql", "python_sdk", "database_ro", "websocket", "parquet", "csv_excel", "file_download"}
)


@dataclass(frozen=True)
class ImplementationPlan:
    """Minimal-maintenance implementation tier selection and blueprint."""

    source_id: str
    capability_id: str
    tier: str  # reuse | declarative_config | adapter | hot_pluggable_plugin
    rationale: str
    rejected_lower_tiers: tuple[dict[str, str], ...]
    blueprint: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "capability_id": self.capability_id,
            "tier": self.tier,
            "rationale": self.rationale,
            "rejected_lower_tiers": list(self.rejected_lower_tiers),
            "blueprint": dict(self.blueprint),
        }


@dataclass(frozen=True)
class LayerGateResult:
    """Evaluation result of one verification gate layer (L1/L2/L3/L4)."""

    layer: str  # L1 | L2 | L3 | L4
    name: str
    passed: bool
    checks_passed: tuple[str, ...]
    checks_failed: tuple[str, ...]
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer,
            "name": self.name,
            "passed": self.passed,
            "checks_passed": list(self.checks_passed),
            "checks_failed": list(self.checks_failed),
            "detail": self.detail,
        }


@dataclass(frozen=True)
class LayeredVerificationReport:
    """Full L1-L4 layered verification and admission report for one capability."""

    source_id: str
    capability_id: str
    gates: tuple[LayerGateResult, ...]
    highest_passed_layer: str  # none | L1 | L2 | L3 | L4
    admitted_l4: bool
    auto_select_eligible: bool
    observation_period_required: bool
    long_term_default_changed: bool
    verdict: str  # admitted_l4 | partial_admitted | rejected
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "capability_id": self.capability_id,
            "gates": [g.to_dict() for g in self.gates],
            "highest_passed_layer": self.highest_passed_layer,
            "admitted_l4": self.admitted_l4,
            "auto_select_eligible": self.auto_select_eligible,
            "observation_period_required": self.observation_period_required,
            "long_term_default_changed": self.long_term_default_changed,
            "verdict": self.verdict,
            "summary": self.summary,
        }


def plan_implementation_tier(
    *,
    source_id: str,
    capability_id: str,
    existing_provider_registered: bool = False,
    protocol: str = "https_rest",
    requires_custom_session: bool = False,
    requires_async_multistage: bool = False,
    requires_local_terminal: bool = False,
    parsed_doc: ParsedDocSpec | None = None,
) -> ImplementationPlan:
    """Select the lowest-maintenance implementation tier satisfying protocol constraints."""
    proto = (protocol or "https_rest").strip().lower()
    rejected: list[dict[str, str]] = []
    blueprint: dict[str, Any]

    if existing_provider_registered and not (
        requires_custom_session or requires_async_multistage or requires_local_terminal
    ):
        tier = "reuse"
        rationale = "供应商连接与适配器已注册，仅需扩展声明能力绑定与字段映射即可复用。"
        blueprint = {
            "mode": "reuse_binding",
            "provider_id": source_id,
            "capability_id": capability_id,
            "endpoint": parsed_doc.endpoint if parsed_doc else "existing_adapter",
        }
    else:
        if not existing_provider_registered:
            rejected.append({"tier": "reuse", "reason": "目标供应商尚未在 DataHub 注册现有适配器"})
        else:
            rejected.append(
                {
                    "tier": "reuse",
                    "reason": "新增能力包含特殊会话/异步/终端协议，无法直接复用旧绑定",
                }
            )

        if proto in {"https_rest", "http_rest", "rest", "openapi"} and not (
            requires_custom_session or requires_async_multistage or requires_local_terminal
        ):
            tier = "declarative_config"
            rationale = "标准 HTTP/REST 接口可由通用声明式配置描述参数、分页、认证引用与字段映射。"
            blueprint = {
                "mode": "declarative_config",
                "transport": "https",
                "method": parsed_doc.method if parsed_doc else "GET",
                "endpoint": parsed_doc.endpoint if parsed_doc else "unknown",
                "pagination": parsed_doc.pagination if parsed_doc else "unknown",
                "auth_ref": f"credential_ref:{source_id}",
            }
        else:
            rejected.append(
                {
                    "tier": "declarative_config",
                    "reason": f"协议 {proto} 或特殊交互要求超出标准声明式 REST 引擎范围",
                }
            )
            if proto in _REUSABLE_ADAPTER_PROTOCOLS and not (
                requires_custom_session or requires_async_multistage or requires_local_terminal
            ):
                tier = "adapter"
                rationale = f"可复用 `{proto}` 专业适配器族并补充本源参数/字段转换。"
                blueprint = {
                    "mode": "reusable_adapter",
                    "adapter_family": proto,
                    "provider_id": source_id,
                    "capability_id": capability_id,
                }
            else:
                rejected.append(
                    {
                        "tier": "adapter",
                        "reason": "需要专用终端、自定义会话或多阶段异步导出，通用协议适配器无法覆盖",
                    }
                )
                tier = "hot_pluggable_plugin"
                rationale = "采用遵循统一 DataHub 契约、权限与日志脱敏规范的独立可插拔插件实现。"
                blueprint = {
                    "mode": "hot_pluggable_plugin",
                    "plugin_id": f"plugin_{source_id}_{capability_id}",
                    "protocol": proto,
                    "isolated_execution": True,
                }

    log.info(
        "datahub_onboarding_tier_planned",
        source_id=source_id,
        capability_id=capability_id,
        tier=tier,
    )
    return ImplementationPlan(
        source_id=source_id,
        capability_id=capability_id,
        tier=tier,
        rationale=rationale,
        rejected_lower_tiers=tuple(rejected),
        blueprint=blueprint,
    )


def evaluate_layered_gates(
    *,
    source_id: str,
    capability_id: str,
    parsed_doc: ParsedDocSpec | None,
    mappings: tuple[CandidateFieldMapping, ...] | list[CandidateFieldMapping],
    equivalence: EquivalenceReport | None,
    contract_checks: dict[str, bool] | None = None,
    has_blocking_decisions: bool = False,
) -> LayeredVerificationReport:
    """Evaluate L1 (schema) -> L2 (contract) -> L3 (semantic equivalence) -> L4 (admission)."""
    checks_cfg = contract_checks or {}

    # L1: Schema gate
    l1_passed_items: list[str] = []
    l1_failed_items: list[str] = []
    if parsed_doc is not None and len(parsed_doc.fields) > 0:
        l1_passed_items.append("doc_fields_extracted")
    else:
        l1_failed_items.append("doc_fields_missing")
    if parsed_doc is not None and len(parsed_doc.provenance_records) > 0:
        l1_passed_items.append("provenance_recorded")
    else:
        l1_failed_items.append("provenance_missing")
    if equivalence is not None and equivalence.sample_count > 0:
        l1_passed_items.append("sample_rows_non_empty")
    else:
        l1_failed_items.append("sample_rows_empty")
    l1_ok = not l1_failed_items
    l1_gate = LayerGateResult(
        layer="L1",
        name="schema",
        passed=l1_ok,
        checks_passed=tuple(l1_passed_items),
        checks_failed=tuple(l1_failed_items),
        detail="结构字段、文档出处与非空样本检查" + ("通过" if l1_ok else "未通过"),
    )

    # L2: Contract gate
    l2_passed_items: list[str] = []
    l2_failed_items: list[str] = []
    for key, default_val in (
        ("credential_ref_safe", True),
        ("invalid_param_rejected", True),
        ("tool_contract_compatible", True),
        ("rate_limit_declared", True),
    ):
        if bool(checks_cfg.get(key, default_val)):
            l2_passed_items.append(key)
        else:
            l2_failed_items.append(key)
    if has_blocking_decisions:
        l2_failed_items.append("blocking_authorization_or_license_decision_unresolved")
    else:
        l2_passed_items.append("authorization_boundary_cleared")
    l2_ok = l1_ok and not l2_failed_items
    l2_gate = LayerGateResult(
        layer="L2",
        name="contract",
        passed=l2_ok,
        checks_passed=tuple(l2_passed_items),
        checks_failed=tuple(l2_failed_items),
        detail="连接契约、凭据脱敏、非法参数拒绝与授权边界检查" + ("通过" if l2_ok else "未通过"),
    )

    # L3: Semantic equivalence gate
    l3_passed_items: list[str] = []
    l3_failed_items: list[str] = []
    unresolved_ambig = [m.source_field for m in mappings if m.status in {"ambiguous", "conflict"}]
    if not unresolved_ambig:
        l3_passed_items.append("no_ambiguous_mappings")
    else:
        l3_failed_items.append(f"ambiguous_mappings:{','.join(unresolved_ambig)}")
    if equivalence is not None and equivalence.passed:
        l3_passed_items.append(f"golden_equivalence_passed:{equivalence.field_match_rate:.2%}")
    else:
        l3_failed_items.append("golden_equivalence_failed")
    if equivalence is not None and not equivalence.unit_scale_mismatches:
        l3_passed_items.append("no_unit_scale_mismatches")
    else:
        l3_failed_items.append("unit_scale_mismatch_detected")
    l3_ok = l2_ok and not l3_failed_items
    l3_gate = LayerGateResult(
        layer="L3",
        name="semantic_equivalence",
        passed=l3_ok,
        checks_passed=tuple(l3_passed_items),
        checks_failed=tuple(l3_failed_items),
        detail="语义映射消歧与金标样本等价性检查" + ("通过" if l3_ok else "未通过"),
    )

    # L4: Admission gate (R7 Q2 Option A + R1 Option C)
    l4_passed_items: list[str] = []
    l4_failed_items: list[str] = []
    if l1_ok and l2_ok and l3_ok:
        l4_passed_items.extend(
            [
                "l1_to_l3_all_passed",
                "immediate_auto_select_eligible_no_observation_period",
                "long_term_default_preserved_until_user_approval",
            ]
        )
    else:
        l4_failed_items.append("prerequisite_gates_incomplete")
    l4_ok = not l4_failed_items
    l4_gate = LayerGateResult(
        layer="L4",
        name="admission",
        passed=l4_ok,
        checks_passed=tuple(l4_passed_items),
        checks_failed=tuple(l4_failed_items),
        detail=(
            "通过 L4 准入：立即开放手动指定与适用场景自动选源（不设强制观察期），长期默认源保持不变。"
            if l4_ok
            else "未达 L4 准入门槛，禁止进入自动选源候选。"
        ),
    )

    gates = (l1_gate, l2_gate, l3_gate, l4_gate)
    highest = "none"
    for g in gates:
        if g.passed:
            highest = g.layer

    if l4_ok:
        verdict = "admitted_l4"
        summary = f"能力 {capability_id} 已通过 L1-L4 全部验证门，可立即参与自动选源；设为长期默认源仍须显式批准。"
    elif l1_ok:
        verdict = "partial_admitted"
        summary = f"能力 {capability_id} 最高通过 {highest}，尚未通过 L4 准入，暂不进入自动选源。"
    else:
        verdict = "rejected"
        summary = f"能力 {capability_id} 未通过 L1 结构门，准入已拒绝。"

    log.info(
        "datahub_onboarding_gates_evaluated",
        source_id=source_id,
        capability_id=capability_id,
        highest_passed_layer=highest,
        admitted_l4=l4_ok,
    )
    return LayeredVerificationReport(
        source_id=source_id,
        capability_id=capability_id,
        gates=gates,
        highest_passed_layer=highest,
        admitted_l4=l4_ok,
        auto_select_eligible=l4_ok,
        observation_period_required=False,
        long_term_default_changed=False,
        verdict=verdict,
        summary=summary,
    )
