"""FastAPI router for Unified Multi-Account Portfolio Ledger, Look-through Risk,
Opportunity Pool / Immutable Decision Memos, and Performance / Human-vs-AI Attribution.

Matches `research_draft_routes.py` auth & privacy contract:
- Re-resolves signed-in principal on every request (`resolve_request_principal`) -> fail-closed 403.
- Sets `Cache-Control: private, no-store` on every response.
- Strict `owner` tenant scoping across all SQLite tables and queries.
- Enforces `live_execution_enabled: False` invariant (ZERO live execution authority).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path as FsPath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .attribution import AttributionError, compute_portfolio_attribution
from .decision_center import DecisionCenterError, DecisionCenterStore
from .ledger import (
    LIVE_EXECUTION_ENABLED,
    PortfolioLedgerError,
    PortfolioLedgerStore,
    assert_no_live_execution,
)
from .lookthrough_risk import (
    LookthroughRiskError,
    compute_lookthrough_risk,
    plan_risk_trim,
)

router = APIRouter(prefix="/api/research/rsi-portfolio", tags=["rsi-portfolio"])
log = logging.getLogger(__name__)
AccountId = Annotated[str, Path(description="组合账本账户编号")]


# ── Pydantic Request Schemas ─────────────────────────────────────────────────


class AccountCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=128)
    account_type: Literal["paper_simulation", "personal_readonly"] = "paper_simulation"
    account_id: str | None = Field(default=None, min_length=1, max_length=128)
    base_currency: str = Field(default="CNY", min_length=1, max_length=16)
    benchmark_code: str = Field(default="000300.SH", max_length=64)
    note: str = Field(default="", max_length=500)
    live_execution_enabled: bool = False
    initial_cash: float = Field(default=0.0, ge=0.0, le=1e15)
    initial_receipt_id: str | None = Field(default=None, min_length=1, max_length=128)
    as_of: str | None = Field(default=None, max_length=64)

    @field_validator("initial_cash", mode="before")
    @classmethod
    def _reject_bool_cash(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("initial_cash 不能为布尔值")
        return value


class LedgerEventBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    event_type: Literal[
        "deposit",
        "withdraw",
        "buy_fill",
        "sell_fill",
        "dividend",
        "fee",
        "cancel_fill_reconcile",
        "settlement_arrive",
        "internal_transfer",
    ]
    receipt_id: str = Field(min_length=1, max_length=160)
    event_time: str | None = Field(default=None, max_length=64)
    security_id: str = Field(default="", max_length=64)
    quantity: float = Field(default=0.0, ge=0.0, le=1e14)
    price: float = Field(default=0.0, ge=0.0, le=1e12)
    amount: float = Field(default=0.0, ge=0.0, le=1e15)
    fee: float = Field(default=0.0, ge=0.0, le=1e12)
    tax: float = Field(default=0.0, ge=0.0, le=1e12)
    payload: dict[str, Any] = Field(default_factory=dict)
    note: str = Field(default="", max_length=500)

    @field_validator("quantity", "price", "amount", "fee", "tax", mode="before")
    @classmethod
    def _reject_bool_numbers(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class ReconcileGapBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    order_id: str = Field(min_length=1, max_length=128)
    security_id: str = Field(min_length=1, max_length=64)
    side: Literal["buy", "sell"]
    ordered_quantity: float = Field(gt=0.0, le=1e14)
    filled_quantity: float = Field(default=0.0, ge=0.0, le=1e14)
    filled_price: float = Field(default=0.0, ge=0.0, le=1e12)
    order_limit_price: float = Field(gt=0.0, le=1e12)
    next_open_price: float = Field(gt=0.0, le=1e12)
    frozen_cash: float = Field(default=0.0, ge=0.0, le=1e15)
    gap_threshold_pct: float = Field(default=0.03, ge=0.0, le=1.0)
    policy: Literal["carry_forward", "cancel_remaining"] = "carry_forward"
    fee: float = Field(default=0.0, ge=0.0, le=1e12)
    tax: float = Field(default=0.0, ge=0.0, le=1e12)
    receipt_id: str | None = Field(default=None, max_length=160)
    event_time: str | None = Field(default=None, max_length=64)
    book_event: bool = True


class LookthroughRiskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str | None = Field(default=None, min_length=1, max_length=128)
    as_of: str | None = Field(default=None, max_length=64)
    holdings: list[dict[str, Any]] | None = None
    lookthrough_map: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    entity_metadata: dict[str, dict[str, Any]] = Field(default_factory=dict)
    limits: dict[str, float] | None = None
    drawdown_pct: float = Field(default=0.0, ge=0.0, le=1.0)
    portfolio_nav: float | None = Field(default=None, gt=0.0, le=1e15)


class TrimPlanBody(LookthroughRiskBody):
    buffer_ratio: float = Field(default=0.05, ge=0.0, lt=0.5)


class OpportunityUpsertBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    opportunity_id: str | None = Field(default=None, min_length=1, max_length=128)
    security_id: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=128)
    stage: Literal["candidate", "watchlist", "deep_research", "investable"] = "candidate"
    thesis_summary: str = Field(default="", max_length=2000)
    price_limit: float | None = Field(default=None, gt=0.0, le=1e12)
    current_price: float | None = Field(default=None, gt=0.0, le=1e12)
    evidence_condition: str = Field(default="", max_length=1000)
    evidence_met: bool = False
    valuation_expires_at: str = Field(default="", max_length=64)
    portfolio_constraint_ok: bool = True
    source_ref: str = Field(default="", max_length=256)
    as_of: str | None = Field(default=None, max_length=64)


class DecisionMemoCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    security_id: str = Field(min_length=1, max_length=64)
    as_of: str = Field(min_length=1, max_length=64)
    evidence_refs: list[Any] = Field(default_factory=list)
    strongest_counter_evidence: str = Field(default="", max_length=4000)
    ai_recommendation: dict[str, Any] | str = Field(default_factory=dict)
    human_judgment: dict[str, Any] | str = Field(default_factory=dict)
    verdict: Literal["buy_staged", "hold", "trim", "exit", "wait", "reject"]
    tranches: list[dict[str, Any]] = Field(default_factory=list)
    exit_plan: dict[str, Any] | str = Field(default_factory=dict)
    restart_condition: str = Field(default="", max_length=1000)
    account_id: str = Field(default="", max_length=128)
    memo_group_id: str | None = Field(default=None, max_length=128)
    parent_memo_id: str | None = Field(default=None, max_length=128)


class AttributionComputeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valuations: list[dict[str, Any]] = Field(min_length=2)
    flow_timing: Literal["start", "end"] = "start"
    benchmark_return: float = 0.0
    target_model_return: float | None = None
    feasible_portfolio_return: float | None = None
    gross_executed_return: float | None = None
    constraint_feasibility_drag: float | None = None
    execution_slippage_drag: float | None = None
    fee_drag: float = 0.0
    actual_net_return: float | None = None
    decisions: list[dict[str, Any]] = Field(default_factory=list)


# ── Auth & Store Helpers ─────────────────────────────────────────────────────


def _require_owner_store(request: Request, response: Response) -> tuple[FsPath, str]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        log.warning("rsi_portfolio_identity_unresolved")
        raise StoreError("无法核实当前账号", "portfolio_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_portfolio_identity_required")
        raise StoreError("无法核实当前账号", "portfolio_identity_required", 403)

    store = request.app.state.research.store
    return FsPath(store.root), owner


def _parse_market_prices(raw: str | None) -> dict[str, float] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise StoreError(
            "market_prices 必须是合法 JSON 对象", "invalid_market_prices", 422
        ) from exc
    if not isinstance(parsed, dict):
        raise StoreError("market_prices 必须是 JSON 对象", "invalid_market_prices", 422)
    out: dict[str, float] = {}
    for k, v in parsed.items():
        try:
            out[str(k)] = float(v)
        except (TypeError, ValueError) as exc:
            raise StoreError(
                f"market_prices[{k}] 不是有效数字", "invalid_market_prices", 422
            ) from exc
    return out


def _resolve_holdings_for_risk(
    root: FsPath,
    owner: str,
    body: LookthroughRiskBody,
) -> tuple[list[dict[str, Any]], float | None]:
    if body.holdings is not None:
        return body.holdings, body.portfolio_nav
    if body.account_id:
        ledger = PortfolioLedgerStore(root)
        snap = ledger.get_snapshot(owner, body.account_id, as_of=body.as_of)
        holdings = list(snap["positions"])
        if snap["cash_total"] > 0:
            holdings.append(
                {
                    "security_id": "__CASH__",
                    "name": "现金及等价物",
                    "holding_type": "cash",
                    "market_value": snap["cash_total"],
                }
            )
        return holdings, body.portfolio_nav or snap["nav"]
    raise StoreError("必须提供 holdings 或 account_id", "holdings_or_account_required", 422)


# ── Route Handlers ───────────────────────────────────────────────────────────


@router.get("/overview")
def get_portfolio_overview(
    request: Request,
    response: Response,
    as_of: str | None = Query(default=None),
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        ledger = PortfolioLedgerStore(root)
        decision_store = DecisionCenterStore(root)
        consolidated = ledger.get_consolidated_overview(owner, as_of=as_of)
        opportunities = decision_store.list_opportunities(owner, as_of=as_of)
        memos = decision_store.list_decision_memos(owner)
    except (PortfolioLedgerError, DecisionCenterError) as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc

    return {
        "owner": owner,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "disclaimer": "仅支持模拟推演与个人持仓只读复盘，禁止实盘下单授权",
        "consolidated": consolidated,
        "opportunity_summary": {
            "total": len(opportunities),
            "investable": sum(1 for o in opportunities if o["stage"] == "investable"),
            "actionable": sum(1 for o in opportunities if o["readiness"]["actionable"]),
            "by_stage": {
                stage: sum(1 for o in opportunities if o["stage"] == stage)
                for stage in ("candidate", "watchlist", "deep_research", "investable")
            },
        },
        "decision_summary": {
            "total_memos": len(memos),
            "memo_groups": len({m["memo_group_id"] for m in memos}),
        },
    }


@router.get("/accounts")
def list_portfolio_accounts(request: Request, response: Response) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        ledger = PortfolioLedgerStore(root)
        accounts = ledger.list_accounts(owner)
        snapshots = [ledger.get_snapshot(owner, a["account_id"]) for a in accounts]
    except PortfolioLedgerError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc
    return {
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "items": accounts,
        "snapshots": snapshots,
    }


@router.post("/accounts", status_code=201)
def create_portfolio_account(
    body: AccountCreateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        assert_no_live_execution(body.live_execution_enabled)
        ledger = PortfolioLedgerStore(root)
        account = ledger.create_account(
            owner,
            name=body.name,
            account_type=body.account_type,
            account_id=body.account_id,
            base_currency=body.base_currency,
            benchmark_code=body.benchmark_code,
            note=body.note,
            live_execution_enabled=body.live_execution_enabled,
            initial_cash=body.initial_cash,
            initial_receipt_id=body.initial_receipt_id,
            as_of=body.as_of,
        )
        snapshot = ledger.get_snapshot(owner, account["account_id"])
    except PortfolioLedgerError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc
    return {"account": account, "snapshot": snapshot}


@router.post("/accounts/{account_id}/events", status_code=201)
def append_account_event(
    account_id: AccountId,
    body: LedgerEventBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        ledger = PortfolioLedgerStore(root)
        result = ledger.append_event(
            owner,
            account_id,
            event_type=body.event_type,
            receipt_id=body.receipt_id,
            event_time=body.event_time,
            security_id=body.security_id,
            quantity=body.quantity,
            price=body.price,
            amount=body.amount,
            fee=body.fee,
            tax=body.tax,
            payload=body.payload,
            note=body.note,
        )
        snapshot = ledger.get_snapshot(owner, account_id)
    except PortfolioLedgerError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc
    if result["deduplicated"]:
        response.status_code = 200
    return {**result, "snapshot": snapshot}


@router.post("/accounts/{account_id}/reconcile-gap")
def reconcile_account_gap(
    account_id: AccountId,
    body: ReconcileGapBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        ledger = PortfolioLedgerStore(root)
        return ledger.reconcile_partial_cancel_and_gap(
            owner,
            account_id,
            order_id=body.order_id,
            security_id=body.security_id,
            side=body.side,
            ordered_quantity=body.ordered_quantity,
            filled_quantity=body.filled_quantity,
            filled_price=body.filled_price,
            order_limit_price=body.order_limit_price,
            next_open_price=body.next_open_price,
            frozen_cash=body.frozen_cash,
            gap_threshold_pct=body.gap_threshold_pct,
            policy=body.policy,
            fee=body.fee,
            tax=body.tax,
            receipt_id=body.receipt_id,
            event_time=body.event_time,
            book_event=body.book_event,
        )
    except PortfolioLedgerError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.get("/accounts/{account_id}/snapshot")
def get_account_snapshot(
    account_id: AccountId,
    request: Request,
    response: Response,
    as_of: str | None = Query(default=None),
    market_prices: str | None = Query(default=None),
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    parsed_prices = _parse_market_prices(market_prices)
    try:
        ledger = PortfolioLedgerStore(root)
        return ledger.get_snapshot(owner, account_id, as_of=as_of, market_prices=parsed_prices)
    except PortfolioLedgerError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.post("/risk/lookthrough")
def run_lookthrough_risk(
    body: LookthroughRiskBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        holdings, nav = _resolve_holdings_for_risk(root, owner, body)
        report = compute_lookthrough_risk(
            holdings,
            lookthrough_map=body.lookthrough_map,
            entity_metadata=body.entity_metadata,
            limits=body.limits,
            drawdown_pct=body.drawdown_pct,
            portfolio_nav=nav,
        )
        report.pop("_holding_sensitivities", None)
        return report
    except (PortfolioLedgerError, LookthroughRiskError) as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.post("/risk/trim-plan")
def run_risk_trim_plan(
    body: TrimPlanBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        holdings, nav = _resolve_holdings_for_risk(root, owner, body)
        return plan_risk_trim(
            holdings,
            lookthrough_map=body.lookthrough_map,
            entity_metadata=body.entity_metadata,
            limits=body.limits,
            drawdown_pct=body.drawdown_pct,
            portfolio_nav=nav,
            buffer_ratio=body.buffer_ratio,
        )
    except (PortfolioLedgerError, LookthroughRiskError) as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.get("/decisions")
def list_decisions_and_opportunities(
    request: Request,
    response: Response,
    stage: str | None = Query(default=None),
    security_id: str | None = Query(default=None),
    memo_group_id: str | None = Query(default=None),
    as_of: str | None = Query(default=None),
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        store = DecisionCenterStore(root)
        opportunities = store.list_opportunities(
            owner, stage=stage, security_id=security_id, as_of=as_of
        )
        memos = store.list_decision_memos(
            owner, security_id=security_id, memo_group_id=memo_group_id
        )
    except DecisionCenterError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc

    return {
        "opportunities": opportunities,
        "memos": memos,
        "summary": {
            "opportunity_count": len(opportunities),
            "actionable_opportunity_count": sum(
                1 for o in opportunities if o["readiness"]["actionable"]
            ),
            "memo_count": len(memos),
            "memo_group_count": len({m["memo_group_id"] for m in memos}),
        },
    }


@router.post("/opportunities", status_code=201)
def upsert_opportunity(
    body: OpportunityUpsertBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        store = DecisionCenterStore(root)
        opp = store.upsert_opportunity(
            owner,
            opportunity_id=body.opportunity_id,
            security_id=body.security_id,
            name=body.name,
            stage=body.stage,
            thesis_summary=body.thesis_summary,
            price_limit=body.price_limit,
            current_price=body.current_price,
            evidence_condition=body.evidence_condition,
            evidence_met=body.evidence_met,
            valuation_expires_at=body.valuation_expires_at,
            portfolio_constraint_ok=body.portfolio_constraint_ok,
            source_ref=body.source_ref,
            as_of=body.as_of,
        )
    except DecisionCenterError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc
    return {"opportunity": opp}


@router.post("/decisions", status_code=201)
def create_decision_memo(
    body: DecisionMemoCreateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        store = DecisionCenterStore(root)
        memo = store.create_decision_memo(
            owner,
            security_id=body.security_id,
            as_of=body.as_of,
            evidence_refs=body.evidence_refs,
            strongest_counter_evidence=body.strongest_counter_evidence,
            ai_recommendation=body.ai_recommendation,
            human_judgment=body.human_judgment,
            verdict=body.verdict,
            tranches=body.tranches,
            exit_plan=body.exit_plan,
            restart_condition=body.restart_condition,
            account_id=body.account_id,
            memo_group_id=body.memo_group_id,
            parent_memo_id=body.parent_memo_id,
        )
    except DecisionCenterError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc
    return {"memo": memo}


@router.post("/attribution/compute")
def compute_attribution_route(
    body: AttributionComputeBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    _require_owner_store(request, response)
    try:
        return compute_portfolio_attribution(
            valuations=body.valuations,
            flow_timing=body.flow_timing,
            benchmark_return=body.benchmark_return,
            target_model_return=body.target_model_return,
            feasible_portfolio_return=body.feasible_portfolio_return,
            gross_executed_return=body.gross_executed_return,
            constraint_feasibility_drag=body.constraint_feasibility_drag,
            execution_slippage_drag=body.execution_slippage_drag,
            fee_drag=body.fee_drag,
            actual_net_return=body.actual_net_return,
            decisions=body.decisions,
        )
    except AttributionError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc
