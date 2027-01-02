"""FastAPI router for AlphaPurify Polars factor purification, white-box backtesting & exposures."""

from __future__ import annotations

import logging
from typing import Any, Literal

import polars as pl
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .exposures import compute_factor_exposures
from .purifier import PURIFICATION_FAMILIES, list_purification_methods, purify_factor_panel
from .whitebox_backtest import build_reference_factor_panel, run_whitebox_quantile_backtest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/rsi-alphapurify", tags=["rsi-alphapurify"])


def _resolve_owner(request: Request, response: Response) -> str:
    """Resolve authenticated tenant owner matching rsi_strategy_studio conventions."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "alphapurify_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        logger.warning("alphapurify_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "alphapurify_identity_required", 403)
    return owner


class PurifyRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    steps: list[str] = Field(min_length=1, max_length=20)
    records: list[dict[str, Any]] | None = None
    use_reference_demo: bool = False
    factor_col: str = Field(default="factor", min_length=1, max_length=64)
    date_col: str = Field(default="date", min_length=1, max_length=64)
    asset_col: str = Field(default="asset", min_length=1, max_length=64)
    industry_col: str = Field(default="industry", min_length=1, max_length=64)
    mcap_col: str = Field(default="market_cap", min_length=1, max_length=64)
    style_cols: list[str] | None = None
    include_records: bool = True


SideMode = Literal["long", "short", "long_short"]


def _default_side_modes() -> list[SideMode]:
    return ["long", "short", "long_short"]


class WhiteboxBacktestBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    records: list[dict[str, Any]] | None = None
    use_reference_demo: bool = False
    purify_steps: list[str] | None = Field(default=None, max_length=20)
    n_quantiles: int = Field(default=5, ge=2, le=10)
    fee_bps: float = Field(default=15.0, ge=0.0, le=500.0)
    slippage_bps: float = Field(default=5.0, ge=0.0, le=500.0)
    rebalance_every: int = Field(default=1, ge=1, le=24)
    side_modes: list[SideMode] = Field(default_factory=_default_side_modes)
    factor_col: str = Field(default="factor", min_length=1, max_length=64)
    return_col: str = Field(default="fwd_return", min_length=1, max_length=64)
    date_col: str = Field(default="date", min_length=1, max_length=64)
    asset_col: str = Field(default="asset", min_length=1, max_length=64)
    industry_col: str = Field(default="industry", min_length=1, max_length=64)
    mcap_col: str = Field(default="market_cap", min_length=1, max_length=64)
    periods_per_year: int = Field(default=12, ge=1, le=365)

    @field_validator("n_quantiles", "rebalance_every", "periods_per_year", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("整数字段不能为布尔值")
        return value


class ExposuresBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    records: list[dict[str, Any]] | None = None
    use_reference_demo: bool = False
    factor_cols: list[str] = Field(
        default_factory=lambda: ["factor", "beta", "value", "momentum", "volatility"],
        min_length=1,
        max_length=24,
    )
    return_col: str = Field(default="fwd_return", min_length=1, max_length=64)
    date_col: str = Field(default="date", min_length=1, max_length=64)
    standardize_factors: bool = True


@router.get("/methods")
def get_purification_methods(request: Request, response: Response) -> dict[str, Any]:
    """Return all 44 implemented Polars factor purification methods grouped by family."""
    _resolve_owner(request, response)
    methods = list_purification_methods()
    grouped: dict[str, list[dict[str, Any]]] = {fam["id"]: [] for fam in PURIFICATION_FAMILIES}
    for m in methods:
        grouped.setdefault(m["family"], []).append(m)
    families = [
        {
            **fam,
            "count": len(grouped.get(fam["id"], [])),
            "methods": grouped.get(fam["id"], []),
        }
        for fam in PURIFICATION_FAMILIES
    ]
    return {
        "engine": "polars",
        "polars_version": pl.__version__,
        "method_count": len(methods),
        "families": families,
        "methods": methods,
    }


@router.post("/purify")
def run_factor_purify(
    body: PurifyRequestBody, request: Request, response: Response
) -> dict[str, Any]:
    """Run a custom multi-step Polars factor purification pipeline."""
    owner = _resolve_owner(request, response)
    if body.records is not None:
        records = body.records
        mode = "custom"
    elif body.use_reference_demo:
        records = build_reference_factor_panel()
        mode = "reference_demo"
    else:
        raise StoreError(
            "请提供横截面 records 面板，或显式启用 use_reference_demo=true 运行演示面板",
            "alphapurify_records_required",
            400,
        )

    try:
        result = purify_factor_panel(
            records,
            steps=body.steps,
            factor_col=body.factor_col,
            date_col=body.date_col,
            asset_col=body.asset_col,
            industry_col=body.industry_col,
            mcap_col=body.mcap_col,
            style_cols=body.style_cols,
        )
    except ValueError as exc:
        logger.warning("alphapurify_purify_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_purify_request", 400) from exc

    if not body.include_records:
        result = {k: v for k, v in result.items() if k != "records"}
    return {**result, "mode": mode}


@router.post("/whitebox-backtest")
def run_whitebox_backtest(
    body: WhiteboxBacktestBody, request: Request, response: Response
) -> dict[str, Any]:
    """Run Polars quantile backtest with dynamic weight drift & transparent white-box snapshots."""
    owner = _resolve_owner(request, response)
    if body.records is not None:
        records = body.records
        mode = "custom"
    elif body.use_reference_demo:
        records = build_reference_factor_panel()
        mode = "reference_demo"
    else:
        raise StoreError(
            "请提供横截面 records 面板，或显式启用 use_reference_demo=true 运行演示面板",
            "alphapurify_records_required",
            400,
        )

    purification_summary: dict[str, Any] | None = None
    active_records = records
    if body.purify_steps:
        try:
            purified = purify_factor_panel(
                records,
                steps=body.purify_steps,
                factor_col=body.factor_col,
                date_col=body.date_col,
                asset_col=body.asset_col,
                industry_col=body.industry_col,
                mcap_col=body.mcap_col,
            )
            active_records = purified["records"]
            purification_summary = {
                "steps": purified["steps"],
                "before": purified["before"],
                "after": purified["after"],
                "outliers_clipped": purified["outliers_clipped"],
                "elapsed_ms": purified["elapsed_ms"],
                "step_trace": purified["step_trace"],
            }
        except ValueError as exc:
            logger.warning("alphapurify_backtest_purify_invalid owner=%s err=%s", owner, exc)
            raise StoreError(str(exc), "invalid_purify_request", 400) from exc

    try:
        result = run_whitebox_quantile_backtest(
            active_records,
            n_quantiles=body.n_quantiles,
            fee_bps=body.fee_bps,
            slippage_bps=body.slippage_bps,
            rebalance_every=body.rebalance_every,
            side_modes=tuple(body.side_modes),
            factor_col=body.factor_col,
            return_col=body.return_col,
            date_col=body.date_col,
            asset_col=body.asset_col,
            industry_col=body.industry_col,
            periods_per_year=body.periods_per_year,
            mode=mode,
        )
    except ValueError as exc:
        logger.warning("alphapurify_backtest_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_backtest_request", 400) from exc

    return {**result, "purification": purification_summary}


@router.post("/exposures")
def run_factor_exposures(
    body: ExposuresBody, request: Request, response: Response
) -> dict[str, Any]:
    """Compute Pearson/Spearman correlation matrices & Fama-MacBeth factor return attribution."""
    owner = _resolve_owner(request, response)
    if body.records is not None:
        records = body.records
        mode = "custom"
    elif body.use_reference_demo:
        records = build_reference_factor_panel()
        mode = "reference_demo"
    else:
        raise StoreError(
            "请提供横截面 records 面板，或显式启用 use_reference_demo=true 运行演示面板",
            "alphapurify_records_required",
            400,
        )

    try:
        return compute_factor_exposures(
            records,
            factor_cols=body.factor_cols,
            return_col=body.return_col,
            date_col=body.date_col,
            standardize_factors=body.standardize_factors,
            mode=mode,
        )
    except ValueError as exc:
        logger.warning("alphapurify_exposures_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_exposures_request", 400) from exc
