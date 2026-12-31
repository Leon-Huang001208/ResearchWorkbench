"""FastAPI routes for Pillar 6 Macro, Industry & Company Fundamental Deep Research Center."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .company_valuation import CompanyValuationStore
from .industry_hub import IndustryHubStore, list_industry_templates
from .macro_clock import MacroClockStore

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/research/rsi-deep", tags=["rsi-deep-research"])


def _reject_bool_numeric(value: Any) -> Any:
    if type(value) is bool:
        raise ValueError("数值字段不能为布尔值")
    return value


class MacroIndicatorInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    indicator_code: str = Field(min_length=1, max_length=64)
    indicator_name: str = Field(default="", max_length=128)
    cycle_bucket: str | None = Field(default=None, max_length=32)
    value: float | None = None
    prior_value: float | None = None
    yoy_delta: float | None = None
    momentum: float | None = None
    threshold: float | None = None
    inverse_direction: bool = False
    effective_at: str = Field(min_length=1, max_length=64)
    published_at: str = Field(min_length=1, max_length=64)
    ingested_at: str | None = Field(default=None, max_length=64)
    revision_tag: str = Field(default="preliminary", min_length=1, max_length=32)
    source_ref: str = Field(default="", max_length=256)

    @field_validator("value", "prior_value", "yoy_delta", "momentum", "threshold", mode="before")
    @classmethod
    def _validate_numeric(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class PolicyEventInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    stage: Literal["expectation", "text", "funding", "real_effect"]
    summary: str = Field(min_length=1, max_length=500)
    is_counter_evidence: bool = False
    observed_at: str | None = Field(default=None, max_length=64)
    source_ref: str = Field(default="", max_length=256)


class MacroAnalyzeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    region: Literal["CN", "US", "GLOBAL"] = "CN"
    as_of: str | None = Field(default=None, max_length=32)
    inflation_signal: float | None = Field(default=None, ge=-10.0, le=10.0)
    indicators: list[MacroIndicatorInput] = Field(default_factory=list, max_length=200)
    policy_events: list[PolicyEventInput] = Field(default_factory=list, max_length=100)

    @field_validator("inflation_signal", mode="before")
    @classmethod
    def _validate_inflation(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class ProsperityDimensionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    score: float | None = Field(default=None, ge=-2.0, le=2.0)
    trend: Literal["up", "flat", "down", "unknown", "not_applicable"] = "unknown"
    metric_value: float | None = None
    unit: str = Field(default="", max_length=32)
    evidence: str = Field(default="", max_length=500)
    applicable: bool = True

    @field_validator("score", "metric_value", mode="before")
    @classmethod
    def _validate_numeric(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class FinancialOverrideInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nim_pct: float | None = Field(default=None, ge=-5.0, le=25.0)
    credit_cost_pct: float | None = Field(default=None, ge=-5.0, le=25.0)
    roe_pct: float | None = Field(default=None, ge=-100.0, le=100.0)

    @field_validator("nim_pct", "credit_cost_pct", "roe_pct", mode="before")
    @classmethod
    def _validate_numeric(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class ValueChainSplitInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    upstream_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    midstream_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    downstream_pct: float = Field(default=0.0, ge=0.0, le=100.0)

    @field_validator("upstream_pct", "midstream_pct", "downstream_pct", mode="before")
    @classmethod
    def _validate_numeric(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class CompetitiveLandscapeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    cr3_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    cr5_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    leader_share_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    barriers: list[str] = Field(default_factory=list, max_length=20)
    value_chain_profit_split: ValueChainSplitInput = Field(default_factory=ValueChainSplitInput)

    @field_validator("cr3_pct", "cr5_pct", "leader_share_pct", mode="before")
    @classmethod
    def _validate_numeric(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class IndustryDossierBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    industry_code: str = Field(min_length=1, max_length=64)
    industry_name: str = Field(min_length=1, max_length=128)
    template_key: Literal["consumer", "manufacturing", "tech", "cyclical", "financial"]
    as_of: str | None = Field(default=None, max_length=32)
    prosperity_dimensions: dict[str, ProsperityDimensionInput] = Field(default_factory=dict)
    financial_overrides: FinancialOverrideInput | None = None
    inflection_stage: Literal["early_clue", "cross_verified", "confirmed", "invalidated"] | None = (
        None
    )
    competitive_landscape: CompetitiveLandscapeInput = Field(
        default_factory=CompetitiveLandscapeInput
    )
    evidence_sources: list[str] = Field(default_factory=list, max_length=50)
    counter_evidence: list[str] = Field(default_factory=list, max_length=50)
    summary: str = Field(default="", max_length=2000)


class CompanyModelBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    symbol: str = Field(min_length=1, max_length=64)
    company_name: str = Field(default="", max_length=128)
    as_of: str | None = Field(default=None, max_length=32)
    current_price: float = Field(gt=0, le=1e8)
    diluted_shares: float = Field(default=100.0, gt=0, le=1e12)
    horizon_years: int = Field(default=5, ge=1, le=15)

    # Order-driven operating model
    order_backlog: float = Field(default=1000.0, gt=0, le=1e12)
    order_growth_rate: float = Field(default=0.12, ge=-0.8, le=3.0)
    acceptance_rate: float = Field(default=0.85, gt=0, le=1.0)
    asp: float = Field(default=1.2, gt=0, le=1e9)
    asp_growth_rate: float = Field(default=0.01, ge=-0.5, le=2.0)
    gross_margin: float = Field(default=0.36, gt=0, lt=1.0)
    opex_ratio: float = Field(default=0.14, ge=0, lt=1.0)
    depreciation_rate: float = Field(default=0.10, ge=0, le=1.0)
    interest_rate: float = Field(default=0.04, ge=0, le=0.5)
    tax_rate: float = Field(default=0.15, ge=0, le=0.6)
    dividend_payout_ratio: float = Field(default=0.30, ge=0, le=1.0)
    ar_days: float = Field(default=55.0, ge=0, le=730.0)
    inv_days: float = Field(default=65.0, ge=0, le=730.0)
    ap_days: float = Field(default=50.0, ge=0, le=730.0)
    capex_ratio: float = Field(default=0.06, ge=0, le=0.8)

    # Opening balance sheet
    opening_cash: float = Field(default=400.0, ge=0, le=1e12)
    opening_ar: float = Field(default=160.0, ge=0, le=1e12)
    opening_inventory: float = Field(default=120.0, ge=0, le=1e12)
    opening_ppe: float = Field(default=520.0, ge=0, le=1e12)
    opening_other_assets: float = Field(default=80.0, ge=0, le=1e12)
    opening_ap: float = Field(default=100.0, ge=0, le=1e12)
    opening_debt: float = Field(default=250.0, ge=0, le=1e12)
    opening_other_liabilities: float = Field(default=30.0, ge=0, le=1e12)
    opening_equity: float | None = Field(default=None, ge=-1e12, le=1e12)

    # Valuation & dual price ceiling
    wacc: float = Field(default=0.095, gt=0.01, lt=0.5)
    terminal_growth: float = Field(default=0.025, ge=-0.05, le=0.15)
    exit_fcf_multiple: float = Field(default=15.0, gt=0.5, le=120.0)
    terminal_method: Literal["exit_multiple", "gordon"] = "exit_multiple"
    non_operating_assets: float = Field(default=0.0, ge=0, le=1e12)
    minority_interest: float = Field(default=0.0, ge=0, le=1e12)
    peer_pe_multiple: float = Field(default=18.0, gt=0.5, le=200.0)
    peer_ev_ebitda_multiple: float = Field(default=11.0, gt=0.5, le=120.0)
    required_mos: float = Field(default=0.25, ge=0.0, lt=0.85)
    required_irr: float = Field(default=0.15, gt=0.0, lt=1.0)
    holding_years: int = Field(default=3, ge=1, le=15)
    evidence_complete: bool = True

    bull_overrides: dict[str, float] | None = None
    bear_overrides: dict[str, float] | None = None
    stress_overrides: dict[str, float] | None = None

    @field_validator(
        "current_price",
        "diluted_shares",
        "horizon_years",
        "order_backlog",
        "order_growth_rate",
        "acceptance_rate",
        "asp",
        "asp_growth_rate",
        "gross_margin",
        "opex_ratio",
        "depreciation_rate",
        "interest_rate",
        "tax_rate",
        "dividend_payout_ratio",
        "ar_days",
        "inv_days",
        "ap_days",
        "capex_ratio",
        "opening_cash",
        "opening_ar",
        "opening_inventory",
        "opening_ppe",
        "opening_other_assets",
        "opening_ap",
        "opening_debt",
        "opening_other_liabilities",
        "opening_equity",
        "wacc",
        "terminal_growth",
        "exit_fcf_multiple",
        "non_operating_assets",
        "minority_interest",
        "peer_pe_multiple",
        "peer_ev_ebitda_multiple",
        "required_mos",
        "required_irr",
        "holding_years",
        mode="before",
    )
    @classmethod
    def _validate_numeric(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class OrderContractInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    contract_id: str = Field(min_length=1, max_length=128)
    parent_contract_id: str | None = Field(default=None, max_length=128)
    performance_obligation_id: str = Field(default="OBL-DEFAULT", min_length=1, max_length=128)
    customer: str = Field(default="", max_length=128)
    amount: float | None = Field(default=None, ge=0.0, le=1e12)
    signed_date: str = Field(default="", max_length=32)
    payment_terms: str = Field(default="", max_length=256)
    has_independent_payment_terms: bool = False
    event_type: Literal["auto", "new", "supplement", "amendment", "cancellation", "deferral"] = (
        "auto"
    )
    evidence_status: Literal["verified", "partial", "missing"] = "verified"
    evidence_min_amount: float | None = Field(default=None, ge=0.0, le=1e12)
    evidence_max_amount: float | None = Field(default=None, ge=0.0, le=1e12)
    note: str = Field(default="", max_length=500)

    @field_validator("amount", "evidence_min_amount", "evidence_max_amount", mode="before")
    @classmethod
    def _validate_numeric(cls, value: Any) -> Any:
        return _reject_bool_numeric(value)


class OrderReconcileBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    symbol: str = Field(min_length=1, max_length=64)
    company_name: str = Field(default="", max_length=128)
    as_of: str | None = Field(default=None, max_length=32)
    orders: list[OrderContractInput] = Field(min_length=1, max_length=500)


def _require_context(request: Request, response: Response) -> tuple[Path, str]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        log.warning("rsi_deep_research_identity_unresolved")
        raise StoreError("无法核实当前账号", "deep_research_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_deep_research_identity_denied owner=%s", owner or "<empty>")
        raise StoreError("无法核实当前账号", "deep_research_identity_required", 403)

    research_state = getattr(request.app.state, "research", None)
    store = getattr(research_state, "store", None)
    root = getattr(store, "root", None)
    if root is None:
        log.error("rsi_deep_research_store_uninitialized")
        raise StoreError("研究存储未初始化", "deep_research_store_unavailable", 500)
    return Path(root), owner


@router.get("/overview")
async def get_deep_research_overview(request: Request, response: Response) -> dict[str, Any]:
    root, owner = _require_context(request, response)
    macro_ov = MacroClockStore(root).overview(owner)
    industry_ov = IndustryHubStore(root).overview(owner)
    company_ov = CompanyValuationStore(root).overview(owner)
    return {
        "owner": owner,
        "macro": macro_ov,
        "industries": industry_ov,
        "companies": {
            "model_count": company_ov["model_count"],
            "ready_for_deliberation_count": company_ov["ready_for_deliberation_count"],
            "recent": company_ov["recent_models"],
        },
        "orders": {
            "audit_count": company_ov["order_audit_count"],
            "confirmed_net_total": company_ov["confirmed_net_total"],
            "duplicate_stripped_total": company_ov["duplicate_stripped_total"],
            "pending_verification_range": company_ov["pending_verification_range"],
            "recent": company_ov["recent_order_audits"],
        },
    }


@router.post("/macro/analyze")
async def analyze_macro_clock(
    body: MacroAnalyzeBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_context(request, response)
    try:
        return MacroClockStore(root).analyze_and_persist(
            owner,
            region=body.region,
            as_of=body.as_of,
            indicators=[item.model_dump() for item in body.indicators],
            policy_events=[ev.model_dump() for ev in body.policy_events],
            inflation_signal=body.inflation_signal,
        )
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_macro_payload", 400) from exc


@router.get("/industries")
async def list_industries(
    request: Request,
    response: Response,
    template_key: str | None = Query(default=None),
    inflection_stage: str | None = Query(default=None),
) -> dict[str, Any]:
    root, owner = _require_context(request, response)
    dossiers = IndustryHubStore(root).list_dossiers(
        owner,
        template_key=template_key,
        inflection_stage=inflection_stage,
    )
    return {
        "templates": list_industry_templates(),
        "dossiers": dossiers,
        "count": len(dossiers),
    }


@router.post("/industries/dossier")
async def upsert_industry_dossier(
    body: IndustryDossierBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_context(request, response)
    try:
        return IndustryHubStore(root).upsert_dossier(owner, body.model_dump())
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_industry_dossier", 400) from exc


@router.get("/companies")
async def list_companies(
    request: Request,
    response: Response,
    symbol: str | None = Query(default=None),
) -> dict[str, Any]:
    root, owner = _require_context(request, response)
    store = CompanyValuationStore(root)
    models = store.list_models(owner, symbol=symbol)
    audits = store.list_order_audits(owner, symbol=symbol)
    return {
        "models": models,
        "order_audits": audits,
        "model_count": len(models),
        "order_audit_count": len(audits),
    }


@router.post("/companies/model")
async def run_company_model(
    body: CompanyModelBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_context(request, response)
    try:
        return CompanyValuationStore(root).run_and_persist_model(owner, body.model_dump())
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_company_model", 400) from exc


@router.post("/companies/orders/reconcile")
async def reconcile_company_orders(
    body: OrderReconcileBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_context(request, response)
    try:
        return CompanyValuationStore(root).reconcile_and_persist_orders(
            owner,
            symbol=body.symbol,
            company_name=body.company_name,
            orders=[item.model_dump() for item in body.orders],
            as_of=body.as_of,
        )
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_order_reconcile", 400) from exc
