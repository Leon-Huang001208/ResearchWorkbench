"""Production HTTP routes for unified Analytics computation & audit modules (R22 / R22.5)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from core.observability import get_logger

from .analytics_catalog import resolve_metric
from .analytics_comparison import compare_values, series_changes
from .analytics_history import Observation
from .analytics_impact import CalculationContext, CalculationKey, Dependency, revision_impact
from .analytics_navhistory import historical_drawdown
from .analytics_revisions import SeriesKey, Vintage
from .analytics_roe import FilingAmount, trace_roe
from .analytics_score_replay import ScoreTrace, trace_score
from .analytics_scores import ScorePreview
from .analytics_splits import ExperimentSample, split_experiment
from .analytics_trials import TrialRecord, audit_trials

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/analytics", tags=["analytics"])

_Label = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, max_length=160)]
_MetricIdPath = Annotated[str, Path(min_length=1, max_length=96, description="注册指标标识")]
_VersionQuery = Annotated[str, Query(min_length=1, max_length=64, description="显式指标版本号")]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def _error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _decimal(raw: str | float) -> Decimal:
    if type(raw) is bool:
        raise ValueError("decimal_invalid")
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("decimal_invalid") from exc
    if not value.is_finite():
        raise ValueError("decimal_invalid")
    return value


# ---------------------------------------------------------------------------
# 1. Catalog exact version resolution
# ---------------------------------------------------------------------------


@router.get("/metrics/{metric_id}")
def get_metric_version(
    metric_id: _MetricIdPath,
    version: _VersionQuery,
) -> Any:
    """按精确版本号查询已注册内置指标契约，绝不隐式推断最新版本。"""
    try:
        metric = resolve_metric(metric_id, version=version)
        return asdict(metric)
    except ValueError as exc:
        return _error(str(exc) or "metric_version_unknown", "未找到指定版本的指标定义", 404)


# ---------------------------------------------------------------------------
# 2. Sample splits (R22 / R22.5)
# ---------------------------------------------------------------------------


class SampleRowInput(_StrictModel):
    reference: _Label
    signal_at: datetime
    latest_input_at: datetime | None = None
    outcome_end: datetime | None = None
    outcome_known_at: datetime | None = None


class SplitExperimentRequest(_StrictModel):
    rows: list[SampleRowInput] = Field(min_length=1, max_length=512)
    validation_at: datetime
    holdout_at: datetime
    as_of: datetime


@router.post("/splits")
def split_experiment_endpoint(body: SplitExperimentRequest) -> Any:
    """按信号与真实结果可得时钟切分训练/验证/留出样本，拒绝未来信息泄漏。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        samples = [
            ExperimentSample(
                reference=row.reference,
                signal_at=row.signal_at,
                latest_input_at=row.latest_input_at,
                outcome_end=row.outcome_end,
                outcome_known_at=row.outcome_known_at,
            )
            for row in body.rows
        ]
        result = split_experiment(
            samples,
            validation_at=body.validation_at,
            holdout_at=body.holdout_at,
            as_of=body.as_of,
        )
        log.info(
            "analytics_route_splits_evaluated",
            train=len(result.train),
            validation=len(result.validation),
            holdout=len(result.holdout),
            excluded=len(result.excluded),
        )
        return {
            "validation_at": result.validation_at.isoformat(),
            "holdout_at": result.holdout_at.isoformat(),
            "as_of": result.as_of.isoformat(),
            "train": list(result.train),
            "validation": list(result.validation),
            "holdout": list(result.holdout),
            "excluded": [{"reference": ref, "reason": reason} for ref, reason in result.excluded],
        }
    except ValueError as exc:
        return _error(str(exc) or "split_rejected", "实验样本切分参数或时钟无效", 422)


# ---------------------------------------------------------------------------
# 3. Cross-source comparison & series口径 change detection
# ---------------------------------------------------------------------------


class ObservationInput(_StrictModel):
    revision: _Label
    published_at: datetime | None = None
    known_at: datetime | None = None


class SourceKeyInput(_StrictModel):
    scope: _Label
    subject: _Label
    metric: _Label
    source_kind: Literal["computed", "vendor", "disclosed"]
    source: _Label
    formula_version: _Label | None = None


class SelectedValueInput(_StrictModel):
    key: SourceKeyInput
    period: _Label
    definition: _Label
    unit: _Label
    value: str | float
    evidence: ObservationInput
    historical_vintage: bool


@dataclass(frozen=True)
class _BoundSelectedValue:
    key: SeriesKey
    period: str
    definition: str
    unit: str
    value: Decimal
    evidence: Observation
    historical_vintage: bool


def _to_selected_value(item: SelectedValueInput) -> _BoundSelectedValue:
    return _BoundSelectedValue(
        key=SeriesKey(
            scope=item.key.scope,
            subject=item.key.subject,
            metric=item.key.metric,
            source_kind=item.key.source_kind,
            source=item.key.source,
            formula_version=item.key.formula_version,
        ),
        period=item.period,
        definition=item.definition,
        unit=item.unit,
        value=_decimal(item.value),
        evidence=Observation(
            revision=item.evidence.revision,
            published_at=item.evidence.published_at,
            known_at=item.evidence.known_at,
        ),
        historical_vintage=item.historical_vintage,
    )


class CompareValuesRequest(_StrictModel):
    scope: _Label
    left: SelectedValueInput
    right: SelectedValueInput


@router.post("/compare")
def compare_values_endpoint(body: CompareValuesRequest) -> Any:
    """在统一作用域下对照两条已授权观测值的口径与精确差值（right - left）。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        left = _to_selected_value(body.left)
        right = _to_selected_value(body.right)
        comparison = compare_values(left, right, scope=body.scope)
        return {
            "compatible": len(comparison.incompatible) == 0,
            "incompatible": list(comparison.incompatible),
            "delta": str(comparison.delta) if comparison.delta is not None else None,
            "left_period": comparison.left.period,
            "right_period": comparison.right.period,
        }
    except PermissionError as exc:
        return _error(str(exc) or "comparison_scope_mismatch", "对照作用域不匹配", 403)
    except ValueError as exc:
        return _error(str(exc) or "comparison_invalid", "对照观测输入无效", 422)


class SeriesChangesRequest(_StrictModel):
    scope: _Label
    rows: list[SelectedValueInput] = Field(min_length=1, max_length=256)


@router.post("/series-changes")
def series_changes_endpoint(body: SeriesChangesRequest) -> Any:
    """按调用顺序检测同一标的指标时间序列上的来源、定义、单位或公式版本变化。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        rows = [_to_selected_value(item) for item in body.rows]
        changes = series_changes(rows, scope=body.scope)
        return {
            "count": len(changes),
            "changes": [
                {
                    "previous_period": item.previous_period,
                    "period": item.period,
                    "fields": list(item.fields),
                }
                for item in changes
            ],
        }
    except PermissionError as exc:
        return _error(str(exc) or "comparison_scope_mismatch", "序列作用域不匹配", 403)
    except ValueError as exc:
        return _error(str(exc) or "comparison_series_invalid", "序列输入无效", 422)


# ---------------------------------------------------------------------------
# 4. Cross-sectional factor evaluation
# ---------------------------------------------------------------------------


class FactorDefinitionInput(_StrictModel):
    factor_id: _Label
    name: _Label
    category: Literal[
        "value",
        "quality",
        "growth",
        "momentum",
        "reversal",
        "risk",
        "liquidity",
        "flow",
        "sentiment",
        "crowding",
        "event",
        "narrative",
        "timing",
    ]
    direction: Literal["positive", "negative", "neutral"] = "positive"
    description: str = ""
    version: _Label = "v1"
    horizon_days: int | None = Field(default=None, ge=1)
    refresh_frequency: str = "1d"
    metadata: dict[str, Any] = Field(default_factory=dict)


class FactorPairInput(_StrictModel):
    subject: _Label
    value: float | None = None
    available_at: datetime | None = None
    target: float | None = None
    target_start: datetime | None = None
    target_end: datetime | None = None
    target_known_at: datetime | None = None


class FactorReviewRequest(_StrictModel):
    definition: FactorDefinitionInput
    rows: list[FactorPairInput] = Field(min_length=1, max_length=512)
    purpose: Literal["forward_return", "risk_exposure"]
    sample_version: _Label
    signal_at: datetime
    evaluated_at: datetime


@router.post("/factors/review")
def review_factor_endpoint(body: FactorReviewRequest) -> Any:
    """在统一信号与评估时点下检验单期截面因子 IC / Rank IC / 暴露相关性。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        from core.contracts.factors import FactorDefinition

        from .analytics_factors import FactorPair, review_factor
    except ModuleNotFoundError:
        log.warning("analytics_factor_contracts_unavailable")
        return _error("factor_contracts_unavailable", "因子检验契约模块在当前镜像不可用", 503)
    try:
        definition = FactorDefinition.model_validate(body.definition.model_dump())
        pairs = [
            FactorPair(
                subject=row.subject,
                value=row.value,
                available_at=row.available_at,
                target=row.target,
                target_start=row.target_start,
                target_end=row.target_end,
                target_known_at=row.target_known_at,
            )
            for row in body.rows
        ]
        review = review_factor(
            definition,
            pairs,
            purpose=body.purpose,
            sample_version=body.sample_version,
            signal_at=body.signal_at,
            evaluated_at=body.evaluated_at,
        )
        log.info(
            "analytics_route_factor_reviewed",
            factor_id=review.factor_id,
            sample_size=review.sample_size,
            excluded=len(review.excluded),
        )
        return {
            "factor_id": review.factor_id,
            "version": review.version,
            "direction": review.direction,
            "purpose": review.purpose,
            "sample_version": review.sample_version,
            "signal_at": review.signal_at.isoformat(),
            "evaluated_at": review.evaluated_at.isoformat(),
            "horizon_days": review.horizon_days,
            "sample_size": review.sample_size,
            "coverage": review.coverage,
            "excluded": [{"subject": sub, "reason": rsn} for sub, rsn in review.excluded],
            "reason": review.reason,
            "ic": review.ic,
            "rank_ic": review.rank_ic,
            "exposure_correlation": review.exposure_correlation,
        }
    except ValueError as exc:
        return _error(str(exc) or "factor_review_rejected", "因子截面检验输入无效", 422)


# ---------------------------------------------------------------------------
# 5. Dependency graph & revision impact planning
# ---------------------------------------------------------------------------


class CalculationContextInput(_StrictModel):
    scope: _Label
    as_of: datetime
    universe: _Label
    snapshot: _Label | None = None


class CalculationKeyInput(_StrictModel):
    subject: _Label
    period: _Label
    operation: _Label
    version: _Label
    basis: _Label
    parameters: dict[str, str] = Field(default_factory=dict)


class DependencyNodeInput(_StrictModel):
    context: CalculationContextInput
    key: CalculationKeyInput


class DependencyEdgeInput(_StrictModel):
    node: DependencyNodeInput
    depends_on: list[DependencyNodeInput] = Field(default_factory=list, max_length=64)


class RevisionImpactRequest(_StrictModel):
    context: CalculationContextInput
    graph: list[DependencyEdgeInput] = Field(min_length=1, max_length=256)
    changed: list[DependencyNodeInput] = Field(min_length=1, max_length=128)


def _to_context(item: CalculationContextInput) -> CalculationContext:
    return CalculationContext(
        scope=item.scope,
        as_of=item.as_of,
        universe=item.universe,
        snapshot=item.snapshot,
    )


def _to_dependency(item: DependencyNodeInput) -> Dependency:
    key = CalculationKey(
        subject=item.key.subject,
        period=item.key.period,
        operation=item.key.operation,
        version=item.key.version,
        basis=item.key.basis,
        parameters=tuple(sorted(item.key.parameters.items())),
    )
    return Dependency(context=_to_context(item.context), key=key)


def _serialize_key(key: CalculationKey) -> dict[str, Any]:
    return {
        "subject": key.subject,
        "period": key.period,
        "operation": key.operation,
        "version": key.version,
        "basis": key.basis,
        "parameters": dict(key.parameters),
    }


@router.post("/impact")
def revision_impact_endpoint(body: RevisionImpactRequest) -> Any:
    """基于显式指标依赖有向无环图规划数据修订后的最小重算拓扑顺序（只规划不落盘）。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        context = _to_context(body.context)
        graph: dict[Dependency, list[Dependency]] = {}
        for entry in body.graph:
            node = _to_dependency(entry.node)
            graph[node] = [_to_dependency(dep) for dep in entry.depends_on]
        changed = [_to_dependency(item) for item in body.changed]
        plan = revision_impact(graph, changed, context=context)
        return {
            "scope": context.scope,
            "as_of": context.as_of.isoformat(),
            "universe": context.universe,
            "affected_count": len(plan),
            "affected": [
                {
                    "target": _serialize_key(item.target.key),
                    "causes": [_serialize_key(cause.key) for cause in item.causes],
                }
                for item in plan
            ],
        }
    except ValueError as exc:
        return _error(str(exc) or "impact_rejected", "修订影响分析输入或依赖图无效", 422)


# ---------------------------------------------------------------------------
# 6. Score trace & deterministic replay
# ---------------------------------------------------------------------------


class ScoreTraceRequest(_StrictModel):
    scope: _Label
    preview: ScorePreview


@router.post("/scores/trace")
def trace_score_endpoint(body: ScoreTraceRequest) -> Any:
    """冻结指定评分方法与输入观测，返回可独立验签重放的 ScoreTrace。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        trace = trace_score(body.preview, scope=body.scope)
        return {
            "scope": trace.scope,
            "request": trace.request,
            "result": trace.result,
            "implementation": trace.implementation,
            "digest": trace.digest,
        }
    except ValueError as exc:
        return _error(str(exc) or "score_trace_invalid", "评分追踪请求无效", 422)
    except OSError as exc:
        return _error(str(exc) or "score_implementation_unavailable", "评分实现校验不可用", 503)


class ScoreReplayRequest(_StrictModel):
    scope: _Label
    trace_scope: _Label
    request: str = Field(min_length=2, max_length=48_000)
    result: str = Field(min_length=2, max_length=48_000)
    implementation: Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
    digest: Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


@router.post("/scores/replay")
def replay_score_endpoint(body: ScoreReplayRequest) -> Any:
    """在显式授权作用域下校验摘要与实现版本，并确定性重放冻结评分。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        trace = ScoreTrace(
            scope=body.trace_scope,
            request=body.request,
            result=body.result,
            implementation=body.implementation,
            digest=body.digest,
        )
        replayed = trace.replay(scope=body.scope)
        return {"verified": True, "scope": body.scope, "result": replayed}
    except PermissionError as exc:
        return _error(str(exc) or "score_replay_scope_mismatch", "评分重放作用域不匹配", 403)
    except ValueError as exc:
        return _error(str(exc) or "score_replay_mismatch", "评分追踪记录已变化或重放不一致", 409)
    except OSError as exc:
        return _error(str(exc) or "score_implementation_unavailable", "评分实现校验不可用", 503)


# ---------------------------------------------------------------------------
# 7. Historical NAV drawdown trace
# ---------------------------------------------------------------------------


class NavDrawdownRequest(_StrictModel):
    scope: _Label
    key: SourceKeyInput
    basis: _Label
    currency: _Label
    window: list[datetime] = Field(min_length=1, max_length=512)
    prior: datetime | None = None
    as_of: datetime
    version: _Label
    rows: list[SelectedValueInput] = Field(min_length=1, max_length=512)


@router.post("/nav-history/drawdown")
def historical_drawdown_endpoint(body: NavDrawdownRequest) -> Any:
    """按系统可得时钟筛选历史净值版本并生成可重放最大回撤追踪记录。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        key = SeriesKey(
            scope=body.key.scope,
            subject=body.key.subject,
            metric=body.key.metric,
            source_kind=body.key.source_kind,
            source=body.key.source,
            formula_version=body.key.formula_version,
        )
        vintages = [
            Vintage(
                key=SeriesKey(
                    scope=row.key.scope,
                    subject=row.key.subject,
                    metric=row.key.metric,
                    source_kind=row.key.source_kind,
                    source=row.key.source,
                    formula_version=row.key.formula_version,
                ),
                period=row.period,
                definition=row.definition,
                unit=row.unit,
                value=_decimal(row.value),
                evidence=Observation(
                    revision=row.evidence.revision,
                    published_at=row.evidence.published_at,
                    known_at=row.evidence.known_at,
                ),
                historical_vintage=row.historical_vintage,
            )
            for row in body.rows
        ]
        trace = historical_drawdown(
            vintages,
            scope=body.scope,
            key=key,
            basis=body.basis,
            currency=body.currency,
            window=body.window,
            prior=body.prior,
            as_of=body.as_of,
            version=body.version,
        )
        return {
            "metric_id": trace.result.metric_id,
            "version": trace.result.version,
            "baseline": trace.result.baseline,
            "initial_nav": trace.result.initial_nav,
            "signed_ratio": trace.result.signed_ratio,
            "loss_ratio": trace.result.loss_ratio,
            "peak_index": trace.result.peak_index,
            "trough_index": trace.result.trough_index,
            "peak_at": trace.peak.observed_at.isoformat() if trace.peak else None,
            "trough_at": trace.trough.observed_at.isoformat() if trace.trough else None,
            "as_of": trace.as_of.isoformat(),
            "calculated_at": trace.calculated_at.isoformat(),
            "implementation": trace.implementation,
            "input_id": trace.input_id,
            "points_count": len(trace.points),
        }
    except PermissionError as exc:
        return _error(str(exc) or "nav_scope_mismatch", "净值回撤作用域不匹配", 403)
    except ValueError as exc:
        return _error(str(exc) or "nav_history_rejected", "历史净值回撤输入或证据无效", 422)
    except RuntimeError as exc:
        return _error(str(exc) or "drawdown_source_unavailable", "回撤实现校验不可用", 503)


# ---------------------------------------------------------------------------
# 8. Experiment trial family audit
# ---------------------------------------------------------------------------


class TrialRecordInput(_StrictModel):
    scope: _Label
    family: _Label
    reference: _Label
    parameters: dict[str, str] = Field(default_factory=dict)
    benchmark: _Label
    cost_model: _Label
    outcome: Literal["selected", "eliminated", "failed"]
    summary: _Label
    reason: _Label
    holdout_uses: list[_Label] | None = None


class TrialAuditRequest(_StrictModel):
    scope: _Label
    family: _Label
    expected: list[_Label] = Field(min_length=1, max_length=256)
    records: list[TrialRecordInput] = Field(default_factory=list, max_length=256)


@router.post("/trials/audit")
def audit_trials_endpoint(body: TrialAuditRequest) -> Any:
    """对照冻结试验族清单核对所有已记录试验，显式暴露遗漏、计划外尝试与留出集复用。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        rows = [
            TrialRecord(
                scope=row.scope,
                family=row.family,
                reference=row.reference,
                parameters=tuple(sorted(row.parameters.items())),
                benchmark=row.benchmark,
                cost_model=row.cost_model,
                outcome=row.outcome,
                summary=row.summary,
                reason=row.reason,
                holdout_uses=tuple(row.holdout_uses) if row.holdout_uses is not None else None,
            )
            for row in body.records
        ]
        audit = audit_trials(rows, scope=body.scope, family=body.family, expected=body.expected)
        return {
            "scope": body.scope,
            "family": body.family,
            "record_count": len(audit.records),
            "selected": list(audit.selected),
            "missing": list(audit.missing),
            "unplanned": list(audit.unplanned),
            "unknown_usage": list(audit.unknown_usage),
            "observed_uses": [{"key": k, "count": c} for k, c in audit.observed_uses],
            "reused": list(audit.reused),
        }
    except PermissionError as exc:
        return _error(str(exc) or "trial_context_mismatch", "试验审计上下文不匹配", 403)
    except (ValueError, TypeError) as exc:
        return _error(str(exc) or "trial_audit_rejected", "试验审计输入无效", 422)


# ---------------------------------------------------------------------------
# 9. Consolidated parent-profit TTM ROE trace
# ---------------------------------------------------------------------------


class FilingAmountInput(_StrictModel):
    scope: _Label
    subject: _Label
    source: _Label
    version_id: _Label
    business_date: date
    metric_key: Literal["parent_equity", "parent_net_profit_ytd"]
    value_num: _Label
    currency: _Label
    unit_scale: _Label
    statement_basis: Literal["consolidated"]
    published_at: datetime
    known_at: datetime


class RoeTraceRequest(_StrictModel):
    definition: _Label
    period: date
    as_of: datetime
    rows: list[FilingAmountInput] = Field(min_length=1, max_length=16)


@router.post("/roe/trace")
def trace_roe_endpoint(body: RoeTraceRequest) -> Any:
    """在已选合并报表修订窗口上运行滚动归母 TTM ROE 计算并返回可重放指纹。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    try:
        filings = [
            FilingAmount(
                scope=row.scope,
                subject=row.subject,
                source=row.source,
                version_id=row.version_id,
                business_date=row.business_date,
                metric_key=row.metric_key,
                value_num=row.value_num,
                currency=row.currency,
                unit_scale=row.unit_scale,
                statement_basis=row.statement_basis,
                published_at=row.published_at,
                known_at=row.known_at,
            )
            for row in body.rows
        ]
        result = trace_roe(
            filings,
            definition=body.definition,
            period=body.period,
            as_of=body.as_of,
        )
        return {
            "definition": result.definition,
            "period": result.period.isoformat(),
            "as_of": result.as_of.isoformat(),
            "ratio": result.ratio,
            "input_id": result.input_id,
            "implementation": result.implementation,
            "calculated_at": result.calculated_at.isoformat(),
            "input_count": len(result.inputs),
        }
    except ValueError as exc:
        return _error(str(exc) or "roe_rejected", "滚动 ROE 财报输入或时点无效", 422)
    except OSError as exc:
        return _error(str(exc) or "roe_implementation_unavailable", "ROE 实现校验不可用", 503)
