"""FastAPI router for RSI Strategy Studio, Factor Factory, ML Walk-Forward & Sector Rotation."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .factor_factory import (
    FactorCatalogStore,
    build_reference_factor_panel,
    evaluate_factor_panel,
)
from .ml_bench import build_reference_ml_samples, run_walkforward_benchmark
from .schema import StrategyStudioStore
from .sector_rotation import build_reference_sector_panels, run_sector_rotation_backtest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/rsi-studio", tags=["rsi-strategy-studio"])


def _resolve_owner_and_store(request: Request, response: Response) -> tuple[str, Any]:
    """Resolve authenticated tenant owner matching research_draft_routes conventions."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "studio_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        logger.warning("rsi_studio_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "studio_identity_required", 403)
    return owner, request.app.state.research.store


class StrategyCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    fork_from_id: str | None = Field(default=None, min_length=2, max_length=80)
    strategy_id: str | None = Field(default=None, min_length=2, max_length=80)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    universe: list[str] | None = None
    rebalance_freq: Literal["daily", "weekly", "monthly", "quarterly"] | None = None
    lifecycle_stage: Literal["R0", "R1", "R2", "R3", "R4", "R5", "R6"] | None = None
    params: dict[str, Any] | None = None
    risk_guards: dict[str, Any] | None = None
    nodes: list[dict[str, Any]] | None = None
    edges: list[dict[str, Any]] | None = None
    assumptions: list[str] | None = None
    reuse_provenance: dict[str, Any] | None = None


class StrategyPatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_view: Literal["form", "canvas", "natural_language", "code_snippet"] = "form"
    change_summary: str | None = Field(default=None, max_length=300)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    universe: list[str] | None = None
    rebalance_freq: Literal["daily", "weekly", "monthly", "quarterly"] | None = None
    lifecycle_stage: Literal["R0", "R1", "R2", "R3", "R4", "R5", "R6"] | None = None
    params: dict[str, Any] | None = None
    risk_guards: dict[str, Any] | None = None
    node_params: dict[str, dict[str, Any]] | None = None
    nodes: list[dict[str, Any]] | None = None
    edges: list[dict[str, Any]] | None = None
    add_nodes: list[dict[str, Any]] | None = None
    update_nodes: list[dict[str, Any]] | None = None
    remove_node_ids: list[str] | None = None
    add_edges: list[dict[str, Any]] | None = None
    remove_edge_ids: list[str] | None = None
    nl_instruction: str | None = Field(default=None, max_length=1000)
    code_snippet_patch: dict[str, Any] | None = None


class FactorCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    library_scope: Literal["draft", "shared"] = "draft"
    lifecycle_stage: Literal["R0", "R1", "R2", "R3", "R4", "R5", "R6"] = "R1"
    market: str = Field(default="CN_A", min_length=1, max_length=64)
    purpose: str = Field(default="alpha_selection", min_length=1, max_length=64)
    formula: str = Field(default="", max_length=1000)
    available_lag: int = Field(default=1, ge=0, le=30)
    tags: list[str] = Field(default_factory=list)

    @field_validator("available_lag", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("整数字段不能为布尔值")
        return value


class FactorEvaluateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    factor_id: str | None = Field(default=None, min_length=2, max_length=80)
    factor_code: str = Field(default="val_pb_pct_60m", min_length=1, max_length=80)
    records: list[dict[str, Any]] | None = None
    fee_bps: float = Field(default=15.0, ge=0.0, le=500.0)
    n_quantiles: int = Field(default=5, ge=2, le=10)
    use_reference_demo: bool = False

    @field_validator("fee_bps", "n_quantiles", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class MlWalkforwardBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    samples: list[dict[str, Any]] | None = None
    train_periods: int = Field(default=12, ge=2, le=240)
    test_periods: int = Field(default=3, ge=1, le=60)
    holdout_periods: int = Field(default=6, ge=1, le=60)
    ridge_alpha: float = Field(default=1.0, gt=0.0, le=1000.0)
    model_type: Literal["ridge_logistic", "ridge_linear"] = "ridge_logistic"
    n_calibration_bins: int = Field(default=5, ge=2, le=10)
    use_reference_demo: bool = False

    @field_validator(
        "train_periods",
        "test_periods",
        "holdout_periods",
        "ridge_alpha",
        "n_calibration_bins",
        mode="before",
    )
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class SectorRotationBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    sector_panels: list[dict[str, Any]] | None = None
    top_k: int = Field(default=3, ge=1, le=15)
    weights: dict[str, float] | None = None
    fee_bps: float = Field(default=15.0, ge=0.0, le=500.0)
    rebalance_freq: Literal["monthly", "quarterly", "weekly"] = "monthly"
    weighting_mode: Literal["equal", "score_weighted"] = "equal"
    strategy_id: str | None = Field(default=None, min_length=2, max_length=80)

    @field_validator("top_k", "fee_bps", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


@router.get("/strategies")
def list_strategies(request: Request, response: Response) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    studio = StrategyStudioStore(store)
    return studio.list_strategies(owner)


@router.post("/strategies", status_code=201)
def create_strategy(
    body: StrategyCreateBody, request: Request, response: Response
) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    studio = StrategyStudioStore(store)
    raw_ir = body.model_dump(exclude={"fork_from_id"}, exclude_none=True)
    try:
        return studio.create_strategy(
            owner,
            raw_ir if raw_ir else None,
            fork_from_id=body.fork_from_id,
            title_override=body.title,
        )
    except KeyError as exc:
        raise StoreError("未找到要分叉的源策略", "strategy_not_found", 404) from exc
    except (ValueError, TypeError) as exc:
        logger.warning("rsi_studio_create_strategy_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_strategy_ir", 400) from exc


@router.get("/strategies/{strategy_id}")
def get_strategy(
    request: Request,
    response: Response,
    strategy_id: str = Path(..., min_length=2, max_length=80),
    version: int | None = Query(default=None, ge=1),
) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    studio = StrategyStudioStore(store)
    try:
        return studio.get_strategy(owner, strategy_id, version=version)
    except KeyError as exc:
        raise StoreError("未找到对应策略或版本", "strategy_not_found", 404) from exc


@router.patch("/strategies/{strategy_id}")
def patch_strategy(
    body: StrategyPatchBody,
    request: Request,
    response: Response,
    strategy_id: str = Path(..., min_length=2, max_length=80),
) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    studio = StrategyStudioStore(store)
    patch_dict = body.model_dump(exclude_none=True)
    try:
        return studio.patch_strategy(owner, strategy_id, patch_dict)
    except KeyError as exc:
        raise StoreError("未找到对应策略", "strategy_not_found", 404) from exc
    except (ValueError, TypeError) as exc:
        logger.warning(
            "rsi_studio_patch_strategy_invalid owner=%s strategy_id=%s err=%s",
            owner,
            strategy_id,
            exc,
        )
        raise StoreError(str(exc), "invalid_strategy_patch", 400) from exc


@router.get("/factors")
def list_factors(
    request: Request,
    response: Response,
    library_scope: Literal["draft", "shared"] | None = Query(default=None),
    lifecycle_stage: Literal["R0", "R1", "R2", "R3", "R4", "R5", "R6"] | None = Query(default=None),
) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    catalog = FactorCatalogStore(store)
    try:
        return catalog.list_factors(
            owner, library_scope=library_scope, lifecycle_stage=lifecycle_stage
        )
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_factor_query", 400) from exc


@router.post("/factors", status_code=201)
def create_factor(body: FactorCreateBody, request: Request, response: Response) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    catalog = FactorCatalogStore(store)
    try:
        return catalog.create_factor(owner, body.model_dump())
    except ValueError as exc:
        logger.warning("rsi_studio_create_factor_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_factor", 400) from exc


@router.post("/factors/evaluate")
def evaluate_factor(
    body: FactorEvaluateBody, request: Request, response: Response
) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    if body.records is not None:
        records = body.records
        mode = "custom"
    elif body.use_reference_demo:
        records = build_reference_factor_panel(body.factor_code)
        mode = "reference_demo"
    else:
        raise StoreError(
            "请提供横截面 records 面板，或显式启用 use_reference_demo=true 查看内置演示样本",
            "factor_records_required",
            400,
        )
    try:
        result = evaluate_factor_panel(
            records, fee_bps=body.fee_bps, n_quantiles=body.n_quantiles, mode=mode
        )
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_factor_evaluation", 400) from exc

    updated_factor = None
    if body.factor_id:
        catalog = FactorCatalogStore(store)
        try:
            updated_factor = catalog.save_evaluation(owner, body.factor_id, result)
        except KeyError as exc:
            raise StoreError("未找到要写入评测结果的因子", "factor_not_found", 404) from exc

    return {**result, "factor": updated_factor}


@router.post("/ml/walkforward")
def run_ml_walkforward(
    body: MlWalkforwardBody, request: Request, response: Response
) -> dict[str, Any]:
    owner, _store = _resolve_owner_and_store(request, response)
    if body.samples is not None:
        samples = body.samples
        mode = "custom"
    elif body.use_reference_demo:
        samples = build_reference_ml_samples()
        mode = "reference_demo"
    else:
        raise StoreError(
            "请提供 samples 样本，或显式启用 use_reference_demo=true 运行内置演示面板",
            "ml_samples_required",
            400,
        )
    try:
        return run_walkforward_benchmark(
            samples,
            train_periods=body.train_periods,
            test_periods=body.test_periods,
            holdout_periods=body.holdout_periods,
            ridge_alpha=body.ridge_alpha,
            model_type=body.model_type,
            n_calibration_bins=body.n_calibration_bins,
            mode=mode,
        )
    except ValueError as exc:
        logger.warning("rsi_studio_ml_walkforward_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "insufficient_walkforward_samples", 400) from exc


@router.post("/sector-rotation/backtest")
def run_sector_rotation(
    body: SectorRotationBody, request: Request, response: Response
) -> dict[str, Any]:
    owner, store = _resolve_owner_and_store(request, response)
    if body.sector_panels is not None:
        panels = body.sector_panels
        mode = "custom"
    else:
        panels = build_reference_sector_panels()
        mode = "reference_demo"
    try:
        result = run_sector_rotation_backtest(
            panels,
            top_k=body.top_k,
            weights=body.weights,
            fee_bps=body.fee_bps,
            rebalance_freq=body.rebalance_freq,
            weighting_mode=body.weighting_mode,
            mode=mode,
        )
    except ValueError as exc:
        logger.warning("rsi_studio_sector_rotation_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_sector_rotation", 400) from exc

    experiment = None
    if body.strategy_id:
        studio = StrategyStudioStore(store)
        try:
            experiment = studio.record_experiment(
                owner,
                body.strategy_id,
                kind="sector_rotation_backtest",
                label=f"行业轮动 Top-{body.top_k} ({mode})",
                metrics={
                    "mode": mode,
                    "top_k": body.top_k,
                    "fee_bps": body.fee_bps,
                    "strategy_cumulative_return": result["strategy_metrics"]["cumulative_return"],
                    "benchmark_cumulative_return": result["benchmark_metrics"]["cumulative_return"],
                    "cumulative_excess": result["excess_metrics"]["cumulative_excess"],
                    "sharpe_ratio": result["strategy_metrics"]["sharpe_ratio"],
                    "max_drawdown": result["strategy_metrics"]["max_drawdown"],
                },
            )
        except KeyError as exc:
            raise StoreError("未找到要挂载实验记录的策略", "strategy_not_found", 404) from exc

    return {**result, "experiment": experiment}
