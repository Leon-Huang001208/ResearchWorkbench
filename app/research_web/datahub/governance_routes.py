"""Production HTTP routes for DataHub governance (R4.2, R6.2, R14, R15, R18).

Mounted at ``/api/research/datahub/governance/*`` in ``app/research_web/main.py``.
All write operations require ``X-Research-User-Action: ?1`` and ``Content-Length <= 64 KiB``.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from core.observability import get_logger

from .governance import (
    BarObservation,
    DataDictionaryError,
    DictionaryDomain,
    GovernanceFacade,
    MarketCode,
    MaturityStage,
    MaturityTransitionError,
    QualityGovernanceError,
    RedistributionScope,
    ScenarioPresetName,
    SemanticGovernanceError,
    StorageLicenseError,
    SubjectRecord,
    UniverseMember,
    WriteBackTarget,
)

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/datahub/governance", tags=["datahub-governance"])

_Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
_ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def _error(
    code: str, message: str, status: int, *, extra: dict[str, Any] | None = None
) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "message": message}
    if extra:
        body.update(extra)
    return JSONResponse({"error": body}, status_code=status)


def _facade(request: Request) -> GovernanceFacade:
    existing = getattr(request.app.state, "datahub_governance", None)
    if isinstance(existing, GovernanceFacade):
        return existing
    research = getattr(request.app.state, "research", None)
    store = getattr(research, "store", None)
    root = getattr(store, "root", None)
    db_path = (root / "datahub_governance.sqlite3") if root is not None else None
    facade = GovernanceFacade(db_path=db_path)
    request.app.state.datahub_governance = facade
    return facade


# ---------------------------------------------------------------------------
# 1. R4.2 Storage License Policy & Auto-Classify Write-Back
# ---------------------------------------------------------------------------


@router.get("/storage-license/policies")
def list_storage_license_policies(
    request: Request,
    provider_id: str | None = Query(default=None, min_length=1, max_length=120),
) -> Any:
    """列出按供应商/接口粒度的存储与分发许可策略表。"""
    try:
        items = _facade(request).storage_licenses.list_policies(provider_id=provider_id)
        return {"items": [item.to_dict() for item in items], "count": len(items)}
    except StorageLicenseError as exc:
        return _error(exc.code, exc.message, 422)


class EvaluateWriteBackRequest(_StrictModel):
    provider_id: _Key
    endpoint_id: _Key
    intended_target: WriteBackTarget = "local_research_db"
    requested_retention_days: int | None = Field(default=None, ge=0, le=36500)
    requested_scope: RedistributionScope = "private"
    requested_external_export: bool = False
    quality_passed: bool = True
    long_term_research_value: bool = True
    is_realtime: bool = False
    quality_issues: list[str] = Field(default_factory=list, max_length=32)


@router.post("/storage-license/evaluate")
def evaluate_storage_write_back(body: EvaluateWriteBackRequest, request: Request) -> Any:
    """按存储许可与质量门自动分类写回动作；未知或禁止存储时严格 fail-closed 拒绝。"""
    try:
        decision = _facade(request).storage_licenses.evaluate_write_back(
            provider_id=body.provider_id,
            endpoint_id=body.endpoint_id,
            intended_target=body.intended_target,
            requested_retention_days=body.requested_retention_days,
            requested_scope=body.requested_scope,
            requested_external_export=body.requested_external_export,
            quality_passed=body.quality_passed,
            long_term_research_value=body.long_term_research_value,
            is_realtime=body.is_realtime,
            quality_issues=body.quality_issues,
        )
        return decision.to_dict()
    except StorageLicenseError as exc:
        return _error(exc.code, exc.message, 422)


# ---------------------------------------------------------------------------
# 2. R14 Global Standard Data Dictionary & L0-L5 Source Maturity
# ---------------------------------------------------------------------------


@router.get("/dictionary/fields")
def list_dictionary_fields(
    request: Request,
    domain: Annotated[DictionaryDomain | None, Query()] = None,
    q: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
) -> Any:
    """列出或按域/别名检索全局标准数据字典字段定义。"""
    try:
        items = _facade(request).dictionary.list_fields(domain=domain, query=q)
        return {"items": [item.to_dict() for item in items], "count": len(items)}
    except DataDictionaryError as exc:
        return _error(exc.code, exc.message, 422)


@router.get("/dictionary/fields/{field_code}")
def get_dictionary_field(field_code: str, request: Request) -> Any:
    """按精确 field_code 获取全局标准数据字典定义及非等价警示。"""
    try:
        return _facade(request).dictionary.require(field_code).to_dict()
    except DataDictionaryError as exc:
        return _error(exc.code, exc.message, 404)


@router.get("/maturity")
def list_source_maturity(
    request: Request,
    source_id: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
    stage: Annotated[MaturityStage | None, Query()] = None,
) -> Any:
    """按来源与能力查看 L0-L5 成熟度状态机记录。"""
    try:
        items = _facade(request).maturity.list_states(source_id=source_id, stage=stage)
        return {"items": [item.to_dict() for item in items], "count": len(items)}
    except MaturityTransitionError as exc:
        return _error(exc.code, exc.message, 422)


class MaturityTransitionRequest(_StrictModel):
    source_id: _Key
    capability_id: _Key
    target_stage: MaturityStage
    evidence: dict[str, Any] = Field(default_factory=dict)
    user_approved: bool = False
    approved_by: str | None = Field(default=None, max_length=120)
    approval_reason: str | None = Field(default=None, max_length=500)
    reason: str = Field(default="", max_length=500)
    suspend: bool = False


@router.post("/maturity/transition")
def transition_source_maturity(body: MaturityTransitionRequest, request: Request) -> Any:
    """推进或降级 L0-L5 来源能力成熟度；禁止跳级，L5 须已达 L4 且获明确用户批准。"""
    try:
        record = _facade(request).maturity.transition(
            source_id=body.source_id,
            capability_id=body.capability_id,
            target_stage=body.target_stage,
            evidence=body.evidence,
            user_approved=body.user_approved,
            approved_by=body.approved_by,
            approval_reason=body.approval_reason,
            reason=body.reason,
            suspend=body.suspend,
        )
        return record.to_dict()
    except MaturityTransitionError as exc:
        status = 409 if exc.code in {"illegal_stage_jump", "capability_suspended"} else 422
        return _error(
            exc.code,
            exc.message,
            status,
            extra={"missing_gates": list(exc.missing_gates)},
        )


# ---------------------------------------------------------------------------
# 3. R15 Subject Master-Data, Semantic Mapping, Calendars & NL Ambiguity
# ---------------------------------------------------------------------------


@router.get("/subjects/resolve")
def resolve_subject_identity(
    request: Request,
    q: str = Query(min_length=1, max_length=120),
    provider_id: str | None = Query(default=None, min_length=1, max_length=120),
    as_of: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
) -> Any:
    """跨 Wind/Tushare/AKShare/Tinysoft/OpenBB 别名与更名/退市历史解析规范研究对象 ID。"""
    try:
        return _facade(request).subjects.resolve(q, provider_id=provider_id, as_of=as_of)
    except SemanticGovernanceError as exc:
        return _error(exc.code, exc.message, 422)


class RegisterSubjectRequest(_StrictModel):
    canonical_id: _Key
    kind: Literal["company", "security", "fund", "index", "bond", "futures"] = "security"
    primary_name: _Key
    market: _Key
    issuer_id: str | None = Field(default=None, max_length=120)
    status: Literal["active", "renamed", "delisted"] = "active"
    list_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    delist_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    provider_aliases: dict[str, list[str]] = Field(default_factory=dict)
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=64)


@router.post("/subjects")
def register_subject_identity(body: RegisterSubjectRequest, request: Request) -> Any:
    """登记或更新研究对象主数据记录及跨供应商别名。"""
    try:
        record = SubjectRecord(
            canonical_id=body.canonical_id,
            kind=body.kind,
            primary_name=body.primary_name,
            market=body.market,
            issuer_id=body.issuer_id,
            status=body.status,
            list_date=body.list_date,
            delist_date=body.delist_date,
            provider_aliases={k: tuple(v) for k, v in body.provider_aliases.items()},
            history=tuple(body.history),
        )
        saved = _facade(request).subjects.register_subject(record)
        return saved.to_dict()
    except SemanticGovernanceError as exc:
        return _error(exc.code, exc.message, 422)


class SemanticConvertRequest(_StrictModel):
    provider_id: _Key
    source_field: _Key
    raw_value: str | int | float
    fx_rate: str | int | float | None = None
    adjustment_override: str | None = Field(default=None, max_length=64)


@router.post("/semantics/convert")
def convert_semantic_value(body: SemanticConvertRequest, request: Request) -> Any:
    """执行跨供应商字段语义映射与可逆单位/量纲/币种换算并输出血缘公式。"""
    try:
        return _facade(request).semantics.convert(
            provider_id=body.provider_id,
            source_field=body.source_field,
            raw_value=body.raw_value,
            fx_rate=body.fx_rate,
            adjustment_override=body.adjustment_override,
        )
    except SemanticGovernanceError as exc:
        status = 404 if exc.code == "semantic_mapping_not_found" else 422
        return _error(exc.code, exc.message, status)


class VerifyCalendarRequest(_StrictModel):
    market: MarketCode
    timestamp: datetime
    extra_holidays: list[str] = Field(default_factory=list, max_length=64)
    extra_half_days: list[str] = Field(default_factory=list, max_length=64)
    typhoon_closures: list[str] = Field(default_factory=list, max_length=32)
    typhoon_morning_delayed_dates: list[str] = Field(default_factory=list, max_length=32)
    night_session_close_hour: int = Field(default=2, ge=0, le=5)


@router.post("/calendar/verify")
def verify_market_calendar(body: VerifyCalendarRequest, request: Request) -> Any:
    """核验多市场交易日历与时段（A股/北交所、港股半日市与台风、美股夏令时、期货夜盘 T+1 归属）。"""
    try:
        return _facade(request).calendar.verify_timestamp(
            market=body.market,
            timestamp=body.timestamp,
            extra_holidays=body.extra_holidays,
            extra_half_days=body.extra_half_days,
            typhoon_closures=body.typhoon_closures,
            typhoon_morning_delayed_dates=body.typhoon_morning_delayed_dates,
            night_session_close_hour=body.night_session_close_hour,
        )
    except SemanticGovernanceError as exc:
        return _error(exc.code, exc.message, 422)


class ResolveNLAmbiguityRequest(_StrictModel):
    query: _ShortText
    user_id: str | None = Field(default=None, max_length=120)
    scenario: str = Field(default="general_research", max_length=64)
    locked_parameters: dict[str, str] = Field(default_factory=dict)
    require_confirmation_on_high_impact: bool = False


@router.post("/nl/resolve")
def resolve_nl_ambiguity(body: ResolveNLAmbiguityRequest, request: Request) -> Any:
    """解析自然语言金融查询歧义并返回结构化显式口径披露（永不静默猜测）。"""
    try:
        return _facade(request).nl_resolver.resolve(
            query=body.query,
            user_id=body.user_id,
            scenario=body.scenario,
            locked_parameters=body.locked_parameters,
            require_confirmation_on_high_impact=body.require_confirmation_on_high_impact,
        )
    except SemanticGovernanceError as exc:
        return _error(exc.code, exc.message, 422)


class SetNLPreferenceRequest(_StrictModel):
    dimension: Literal[
        "price_adjustment",
        "profit_scope",
        "statement_consolidation",
        "period_basis",
    ]
    preferred_value: _Key


@router.put("/nl/preferences/{user_id}")
def set_nl_preference(user_id: str, body: SetNLPreferenceRequest, request: Request) -> Any:
    """保存单用户长期自然语言语义偏好（后续每次解析仍强制显式披露）。"""
    try:
        prefs = _facade(request).nl_resolver.set_preference(
            user_id=user_id,
            dimension=body.dimension,
            preferred_value=body.preferred_value,
        )
        return {"user_id": user_id, "preferences": prefs}
    except SemanticGovernanceError as exc:
        return _error(exc.code, exc.message, 422)


# ---------------------------------------------------------------------------
# 4. R6.2 & R18 10-D Quality Scoring, Anomaly/Error & Full-Universe Gap Engine
# ---------------------------------------------------------------------------


class QualityScoreRequest(_StrictModel):
    source_id: _Key
    capability_id: _Key
    scenario: ScenarioPresetName
    metrics: dict[str, float | None]
    sample_size: int = Field(default=0, ge=0)
    verified_scope: str = Field(default="", max_length=240)


@router.post("/quality/score")
def score_scenario_quality(body: QualityScoreRequest, request: Request) -> Any:
    """按 10 维权重与场景硬门槛评估来源能力质量，严格区分未验证/门槛失败/低质量。"""
    try:
        return _facade(request).quality_scorer.score(
            source_id=body.source_id,
            capability_id=body.capability_id,
            scenario=body.scenario,
            metrics=body.metrics,
            sample_size=body.sample_size,
            verified_scope=body.verified_scope,
        )
    except QualityGovernanceError as exc:
        return _error(exc.code, exc.message, 422)


class ClassifyBarRequest(_StrictModel):
    symbol: _Key
    trade_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    open: float
    high: float
    low: float
    close: float
    volume: float
    prev_close: float | None = None
    amount: float | None = None
    avg_volume_20d: float | None = None
    board: Literal["CN_MAIN", "CN_ST", "CN_CHINEXT", "CN_STAR", "CN_BSE", "HKEX", "US"] = "CN_MAIN"
    is_suspended: bool = False
    is_ipo_uncapped: bool = False


@router.post("/quality/classify")
def classify_anomaly_or_error(body: ClassifyBarRequest, request: Request) -> Any:
    """区分真实市场异动（如 20%/30% 涨跌停或停牌）与真实数据错误（如负成交量或最高价低于最低价）。"""
    obs = BarObservation(
        symbol=body.symbol,
        trade_date=body.trade_date,
        open=body.open,
        high=body.high,
        low=body.low,
        close=body.close,
        volume=body.volume,
        prev_close=body.prev_close,
        amount=body.amount,
        avg_volume_20d=body.avg_volume_20d,
        board=body.board,
        is_suspended=body.is_suspended,
        is_ipo_uncapped=body.is_ipo_uncapped,
    )
    return _facade(request).anomaly_classifier.classify_bar(obs)


class UniverseMemberInput(_StrictModel):
    symbol: _Key
    list_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    delist_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    suspended_dates: list[str] = Field(default_factory=list, max_length=64)
    authorized: bool = True


class ReconcileGapsRequest(_StrictModel):
    market: MarketCode
    start_date: date
    end_date: date
    universe: list[UniverseMemberInput] = Field(min_length=1, max_length=256)
    catalog_present: list[tuple[str, str]] = Field(default_factory=list, max_length=4096)
    raw_partition_present: list[tuple[str, str]] = Field(default_factory=list, max_length=4096)
    quarantined_records: list[tuple[str, str]] = Field(default_factory=list, max_length=1024)
    include_suspended_rows: bool = False
    primary_source: _Key = "baostock"
    fallback_sources: list[str] = Field(
        default_factory=lambda: ["akshare", "tushare"], max_length=8
    )
    locked_source_backtest: bool = False
    extra_holidays: list[str] = Field(default_factory=list, max_length=64)
    typhoon_closures: list[str] = Field(default_factory=list, max_length=32)


@router.post("/quality/reconcile-gaps")
def reconcile_universe_gaps(body: ReconcileGapsRequest, request: Request) -> Any:
    """全市场应有范围对账并生成分级自动修复计划（Tier1->Tier2->Tier3，严禁合成伪造价格）。"""
    try:
        members = [
            UniverseMember(
                symbol=m.symbol,
                list_date=m.list_date,
                delist_date=m.delist_date,
                suspended_dates=tuple(m.suspended_dates),
                authorized=m.authorized,
            )
            for m in body.universe
        ]
        return _facade(request).gap_engine.reconcile(
            market=body.market,
            start_date=body.start_date,
            end_date=body.end_date,
            universe=members,
            catalog_present=body.catalog_present,
            raw_partition_present=body.raw_partition_present,
            quarantined_records=body.quarantined_records,
            include_suspended_rows=body.include_suspended_rows,
            primary_source=body.primary_source,
            fallback_sources=body.fallback_sources,
            locked_source_backtest=body.locked_source_backtest,
            extra_holidays=body.extra_holidays,
            typhoon_closures=body.typhoon_closures,
        )
    except (QualityGovernanceError, SemanticGovernanceError) as exc:
        return _error(exc.code, exc.message, 422)
