"""HTTP routes for DataHub execution governance (R5, R7, R11, R16, R17)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..store import StoreError
from .execution import (
    AutoEnrollmentCandidate,
    ConnectionOptimizationPolicy,
    DataHubExecutionFacade,
    DependentConsumer,
    DeprecationMetadata,
    DownstreamDependent,
    LicensedConnection,
    PriorityLane,
    QuerySchedulerError,
    ResourceType,
    RoutingLifecycleError,
    StorageObservation,
    StoreSnapshotState,
    TierCode,
    TierPolicyError,
    ToolVersionContract,
    ToolVersioningError,
    VersionManifestError,
    estimate_query_cost,
    forecast_storage_growth,
    optimize_connection_selection,
    plan_multi_domain_query,
    validate_declarative_source_spec,
)

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/datahub/execution", tags=["datahub-execution"])


def _facade(request: Request) -> DataHubExecutionFacade:
    facade = getattr(request.app.state, "datahub_execution", None)
    if facade is None:
        research = getattr(request.app.state, "research", None)
        store = getattr(research, "store", None)
        root = getattr(store, "root", None)
        facade = DataHubExecutionFacade(data_root=root)
        request.app.state.datahub_execution = facade
    return facade


def _require_user_action(request: Request) -> None:
    if request.headers.get("X-Research-User-Action") != "?1":
        raise StoreError("需要明确用户操作", "explicit_user_action_required", 403)


_DOMAIN_ERRORS = (
    TierPolicyError,
    RoutingLifecycleError,
    ToolVersioningError,
    VersionManifestError,
    QuerySchedulerError,
)

_DomainError = (
    TierPolicyError
    | RoutingLifecycleError
    | ToolVersioningError
    | VersionManifestError
    | QuerySchedulerError
)


def _to_store_error(exc: _DomainError) -> StoreError:
    return StoreError(str(exc), exc.code, exc.status_code)


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TierEnrollRequest(StrictBody):
    dataset_id: str = Field(min_length=1, max_length=120)
    domain: str = Field(min_length=1, max_length=64)
    tier: TierCode
    estimated_storage_mb: float = Field(ge=0.0)
    estimated_daily_api_calls: int = Field(ge=0)
    estimated_monthly_cost_cny: float = Field(default=0.0, ge=0.0)
    storage_permitted: bool = True
    requires_new_auth: bool = False
    update_mechanism: Literal["scheduled", "event_driven", "on_demand", "gap_repair"] = "scheduled"
    requested_by: str = Field(default="ai_agent", min_length=1, max_length=64)
    rationale: str = Field(default="", max_length=500)


class TierApprovalReviewRequest(StrictBody):
    decision: Literal["approve", "reject"]
    raise_budget: bool = False
    reviewer: str = Field(default="user", min_length=1, max_length=64)
    note: str = Field(default="", max_length=500)


class SourceSpecValidateRequest(StrictBody):
    spec: dict[str, Any]
    register_source: bool = False


class ConnectionSpecPayload(StrictBody):
    connection_id: str = Field(min_length=1, max_length=96)
    source_id: str = Field(min_length=1, max_length=96)
    vendor: str = Field(min_length=1, max_length=96)
    account_group: str = Field(default="default", min_length=1, max_length=64)
    license_seat_id: str = Field(default="", max_length=96)
    authorized_tenants: list[str] = Field(default_factory=lambda: ["default"])
    authorized_purposes: list[str] = Field(default_factory=lambda: ["research"])
    cost_per_call: float = Field(default=0.0, ge=0.0)
    remaining_quota: int = Field(default=10000, ge=0)
    rate_limit_rpm: int = Field(default=60, ge=1)
    status: Literal["healthy", "degraded", "rate_limited", "paused", "revoked"] = "healthy"
    credential_ref: str = Field(default="", max_length=160)


class RoutingSelectRequest(StrictBody):
    domain: str = Field(min_length=1, max_length=64)
    capability_id: str | None = Field(default=None, max_length=96)
    required_source: str | None = Field(default=None, max_length=96)
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    purpose: str = Field(default="research", min_length=1, max_length=64)
    required_calls: int = Field(default=1, ge=1)
    strategy: str = Field(default="min_cost_authorized", min_length=1, max_length=64)
    rotate_accounts: bool = False
    evade_rate_limit: bool = False
    round_robin_on_429: bool = False
    primary_connection_id: str | None = Field(default=None, max_length=96)
    connections: list[ConnectionSpecPayload] | None = None


class SourceRetireRequest(StrictBody):
    reason: str = Field(min_length=1, max_length=500)
    user_confirmed: bool = False
    acknowledge_dependents: bool = False
    actor: str = Field(default="user", min_length=1, max_length=64)
    register_dependents: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


class ToolVersionMutateRequest(StrictBody):
    operation: Literal["register_contract", "deprecate", "register_dependent", "retire"]
    tool_id: str = Field(min_length=1, max_length=96)
    tool_version: str = Field(default="v1", min_length=2, max_length=16)
    semver: str = Field(default="1.0.0", min_length=1, max_length=32)
    status: Literal["active", "deprecated", "sunset_pending", "retired"] = "active"
    required_params: list[str] = Field(default_factory=list)
    optional_params: list[str] = Field(default_factory=list)
    default_values: dict[str, Any] = Field(default_factory=dict)
    output_fields: dict[str, str] = Field(default_factory=dict)
    semantic_rules: dict[str, str] = Field(default_factory=dict)
    breaking_changes: list[str] = Field(default_factory=list)
    deprecated_since: str | None = None
    sunset_date: str | None = None
    replacement_version: str = "v2"
    migration_guide: str = ""
    reason: str = ""
    user_confirmed: bool = False
    consumer_id: str | None = None
    consumer_type: Literal[
        "report", "strategy", "workflow", "skill", "scheduled_job", "external_client"
    ] = "report"
    used_params: list[str] = Field(default_factory=list)
    consumed_fields: list[str] = Field(default_factory=list)
    depends_on_defaults: bool = True
    critical_reproducibility: bool = False


class ToolImpactAnalysisRequest(StrictBody):
    mode: Literal["impact_analysis", "resolve_invocation"] = "impact_analysis"
    tool_id: str = Field(min_length=1, max_length=96)
    from_version: str = Field(default="v1", min_length=2, max_length=16)
    to_version: str = Field(default="v2", min_length=2, max_length=16)
    tool_version: str | None = Field(default=None, min_length=2, max_length=16)
    arguments: dict[str, Any] = Field(default_factory=dict)


class StoreStatePayload(StrictBody):
    logical_version: str = Field(min_length=1, max_length=64)
    row_count: int = Field(ge=0)
    min_date: str | None = None
    max_date: str | None = None
    markets: list[str] = Field(default_factory=list)
    complete: bool = True
    partition_count: int = Field(default=1, ge=1)
    digest: str = Field(default="", max_length=128)


class ManifestReconcileRequest(StrictBody):
    dataset_id: str = Field(min_length=1, max_length=120)
    sqlite_metadata: StoreStatePayload
    catalog_revision: StoreStatePayload
    duckdb_parquet_snapshot: StoreStatePayload


class StorageObservationPayload(StrictBody):
    observed_date: str = Field(min_length=10, max_length=10)
    used_mb: float = Field(ge=0.0)


class StorageForecastRequest(StrictBody):
    observations: list[StorageObservationPayload] = Field(min_length=2, max_length=366)
    capacity_limit_mb: float = Field(gt=0.0)
    warning_threshold_ratio: float = Field(default=0.75, gt=0.0, le=1.0)
    auto_pause_threshold_ratio: float = Field(default=0.85, gt=0.0, le=1.0)
    method: Literal["linear", "ewma", "blend"] = "blend"


class PlannerRequest(StrictBody):
    domains: list[str] = Field(min_length=1, max_length=12)
    custom_dependencies: dict[str, list[str]] | None = None
    symbols: list[str] = Field(default_factory=list, max_length=5000)
    symbol_count: int | None = Field(default=None, ge=1, le=100000)
    lookback_days: int = Field(default=252, ge=1, le=10000)
    start_date: str | None = None
    end_date: str | None = None
    local_cache_hit_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    cost_per_api_call_cny: float = Field(default=0.002, ge=0.0)
    contract_remaining_calls: int = Field(default=10000, ge=0)
    max_auto_rows: int = Field(default=500_000, ge=1)
    max_auto_api_calls: int = Field(default=500, ge=1)
    max_auto_duration_ms: int = Field(default=30_000, ge=1)
    max_auto_cost_cny: float = Field(default=10.0, ge=0.0)


class SchedulerTaskRequest(StrictBody):
    operation: Literal["submit", "dequeue", "complete", "configure_quota", "configure_limit"]
    resource_type: ResourceType | None = None
    lane: PriorityLane = "interactive"
    vendor_id: str | None = Field(default=None, max_length=96)
    contract_id: str = Field(default="default-contract", max_length=96)
    estimated_calls: int = Field(default=1, ge=0)
    description: str = Field(default="", max_length=300)
    task_id: str | None = Field(default=None, max_length=96)
    daily_call_limit: int = Field(default=10000, ge=0)
    reserved_interactive_calls: int = Field(default=0, ge=0)
    used_calls: int = Field(default=0, ge=0)
    max_concurrency: int = Field(default=4, ge=1, le=64)
    now_seconds: float | None = None


@router.get("/status")
async def execution_status(request: Request) -> dict[str, Any]:
    """查看 DataHub 执行治理（分级更新、L4 路由、工具版本、清单与 12 资源调度）总览。"""
    return _facade(request).status()


@router.get("/tiers")
async def list_tiers(
    request: Request,
    tier: TierCode | None = None,
) -> dict[str, Any]:
    """查看 S/A/B/C 四级更新策略、配额预算、已纳入数据集与待审批队列。"""
    mgr = _facade(request).tiers
    return {
        "tiers": mgr.list_tier_policies(),
        "budget": mgr.get_budget(),
        "enrolled_datasets": mgr.list_enrolled_datasets(tier=tier),
        "pending_approvals": mgr.list_approvals(status="pending_user_approval"),
    }


@router.post("/tiers/enroll")
async def propose_tier_enrollment(body: TierEnrollRequest, request: Request) -> dict[str, Any]:
    """提议将数据集纳入 S/A/B/C 更新计划；限额内自动纳入，超额进入用户审批队列。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    try:
        candidate = AutoEnrollmentCandidate(
            dataset_id=body.dataset_id,
            domain=body.domain,
            tier=body.tier,
            estimated_storage_mb=body.estimated_storage_mb,
            estimated_daily_api_calls=body.estimated_daily_api_calls,
            estimated_monthly_cost_cny=body.estimated_monthly_cost_cny,
            storage_permitted=body.storage_permitted,
            requires_new_auth=body.requires_new_auth,
            update_mechanism=body.update_mechanism,
            requested_by=body.requested_by,
            rationale=body.rationale,
        )
        return _facade(request).tiers.propose_auto_enrollment(candidate)
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/tiers/approvals/{approval_id}")
async def review_tier_approval(
    approval_id: str,
    body: TierApprovalReviewRequest,
    request: Request,
) -> dict[str, Any]:
    """审批或拒绝超预算的数据集更新纳入申请。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    try:
        return _facade(request).tiers.review_approval(
            approval_id,
            body.decision,
            raise_budget=body.raise_budget,
            reviewer=body.reviewer,
            note=body.note,
        )
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/sources/validate-spec")
async def validate_source_spec(body: SourceSpecValidateRequest, request: Request) -> dict[str, Any]:
    """校验声明式数据源/插件清单（禁止明文凭据），可选注册至动态路由器。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    try:
        if body.register_source:
            return _facade(request).routing.register_source_spec(body.spec)
        return validate_declarative_source_spec(body.spec)
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/routing/select")
async def select_dynamic_route(body: RoutingSelectRequest, request: Request) -> dict[str, Any]:
    """执行 L4+ 动态选源与多连接成本优化；严禁通过轮换账号规避限流。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    policy = ConnectionOptimizationPolicy(
        tenant_id=body.tenant_id,
        purpose=body.purpose,
        required_calls=body.required_calls,
        strategy=body.strategy,
        rotate_accounts=body.rotate_accounts,
        evade_rate_limit=body.evade_rate_limit,
        round_robin_on_429=body.round_robin_on_429,
        primary_connection_id=body.primary_connection_id,
    )
    try:
        if body.connections is not None:
            conn_objs = [
                LicensedConnection(
                    connection_id=c.connection_id,
                    source_id=c.source_id,
                    vendor=c.vendor,
                    account_group=c.account_group,
                    license_seat_id=c.license_seat_id,
                    authorized_tenants=tuple(c.authorized_tenants),
                    authorized_purposes=tuple(c.authorized_purposes),
                    cost_per_call=c.cost_per_call,
                    remaining_quota=c.remaining_quota,
                    rate_limit_rpm=c.rate_limit_rpm,
                    status=c.status,
                    credential_ref=c.credential_ref,
                )
                for c in body.connections
            ]
            return optimize_connection_selection(conn_objs, policy)
        return _facade(request).routing.select_route(
            domain=body.domain,
            capability_id=body.capability_id,
            required_source=body.required_source,
            tenant_id=body.tenant_id,
            purpose=body.purpose,
            required_calls=body.required_calls,
            connection_policy=policy,
        )
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/sources/{source_id}/retire")
async def retire_source(
    source_id: str, body: SourceRetireRequest, request: Request
) -> dict[str, Any]:
    """检查下游依赖并提交或执行数据源退役审批，保留历史血缘记录。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    routing = _facade(request).routing
    try:
        for dep in body.register_dependents:
            routing.register_downstream_dependent(
                DownstreamDependent(
                    dependent_id=str(dep["dependent_id"]),
                    dependent_type=dep.get("dependent_type", "report"),
                    source_id=source_id,
                    active=bool(dep.get("active", True)),
                    owner=str(dep.get("owner", "workspace")),
                )
            )
        return routing.request_or_execute_retirement(
            source_id,
            reason=body.reason,
            user_confirmed=body.user_confirmed,
            acknowledge_dependents=body.acknowledge_dependents,
            actor=body.actor,
        )
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.get("/tools/versions")
async def list_tool_versions(
    request: Request,
    tool_id: str | None = None,
) -> dict[str, Any]:
    """查询 DataHub 双主版本工具契约与已登记下游依赖。"""
    registry = _facade(request).tool_versions
    return {
        "contracts": registry.list_contracts(tool_id=tool_id),
        "dependents": [
            d
            for d in registry.snapshot_summary()["dependents"]
            if tool_id is None or d["tool_id"] == tool_id
        ],
    }


@router.post("/tools/versions")
async def mutate_tool_versions(body: ToolVersionMutateRequest, request: Request) -> dict[str, Any]:
    """登记/弃用/退役工具主版本或登记下游调用方依赖。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    registry = _facade(request).tool_versions
    try:
        if body.operation == "register_contract":
            dep = (
                DeprecationMetadata(
                    deprecated_since=body.deprecated_since,
                    sunset_date=body.sunset_date,
                    replacement_version=body.replacement_version,
                    migration_guide=body.migration_guide,
                    reason=body.reason,
                )
                if body.deprecated_since
                else None
            )
            return registry.register_contract(
                ToolVersionContract(
                    tool_id=body.tool_id,
                    tool_version=body.tool_version,
                    semver=body.semver,
                    status=body.status,
                    required_params=tuple(body.required_params),
                    optional_params=tuple(body.optional_params),
                    default_values=dict(body.default_values),
                    output_fields=dict(body.output_fields),
                    semantic_rules=dict(body.semantic_rules),
                    deprecation=dep,
                    breaking_changes=tuple(body.breaking_changes),
                )
            )
        if body.operation == "deprecate":
            return registry.deprecate_version(
                body.tool_id,
                body.tool_version,
                DeprecationMetadata(
                    deprecated_since=body.deprecated_since or "2026-12-25",
                    sunset_date=body.sunset_date,
                    replacement_version=body.replacement_version,
                    migration_guide=body.migration_guide,
                    reason=body.reason,
                ),
            )
        if body.operation == "register_dependent":
            if not body.consumer_id:
                raise ToolVersioningError("consumer_id is required", "consumer_id_required", 422)
            return registry.register_dependent(
                DependentConsumer(
                    consumer_id=body.consumer_id,
                    consumer_type=body.consumer_type,
                    tool_id=body.tool_id,
                    pinned_version=body.tool_version,
                    used_params=tuple(body.used_params),
                    consumed_fields=tuple(body.consumed_fields),
                    depends_on_defaults=body.depends_on_defaults,
                    critical_reproducibility=body.critical_reproducibility,
                )
            )
        return registry.retire_version(
            body.tool_id,
            body.tool_version,
            user_confirmed=body.user_confirmed,
        )
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/tools/impact-analysis")
async def analyze_tool_impact(body: ToolImpactAnalysisRequest, request: Request) -> dict[str, Any]:
    """执行工具双主版本路由解析或跨主版本升级的下游影响与迁移分析。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    registry = _facade(request).tool_versions
    try:
        if body.mode == "resolve_invocation":
            return registry.resolve_tool_invocation(
                body.tool_id,
                tool_version=body.tool_version,
                arguments=body.arguments,
            )
        return registry.analyze_major_bump_impact(
            body.tool_id,
            body.from_version,
            body.to_version,
        )
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/manifest/reconcile")
async def reconcile_logical_manifest(
    body: ManifestReconcileRequest, request: Request
) -> dict[str, Any]:
    """对账 SQLite 元数据、目录修订与 DuckDB/Parquet 快照并生成统一校验和清单。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    try:
        return _facade(request).manifests.reconcile_manifest(
            body.dataset_id,
            sqlite_metadata=StoreSnapshotState(
                store_kind="sqlite_metadata",
                logical_version=body.sqlite_metadata.logical_version,
                row_count=body.sqlite_metadata.row_count,
                min_date=body.sqlite_metadata.min_date,
                max_date=body.sqlite_metadata.max_date,
                markets=tuple(body.sqlite_metadata.markets),
                complete=body.sqlite_metadata.complete,
                partition_count=body.sqlite_metadata.partition_count,
                digest=body.sqlite_metadata.digest,
            ),
            catalog_revision=StoreSnapshotState(
                store_kind="catalog_revision",
                logical_version=body.catalog_revision.logical_version,
                row_count=body.catalog_revision.row_count,
                min_date=body.catalog_revision.min_date,
                max_date=body.catalog_revision.max_date,
                markets=tuple(body.catalog_revision.markets),
                complete=body.catalog_revision.complete,
                partition_count=body.catalog_revision.partition_count,
                digest=body.catalog_revision.digest,
            ),
            duckdb_parquet_snapshot=StoreSnapshotState(
                store_kind="duckdb_parquet_snapshot",
                logical_version=body.duckdb_parquet_snapshot.logical_version,
                row_count=body.duckdb_parquet_snapshot.row_count,
                min_date=body.duckdb_parquet_snapshot.min_date,
                max_date=body.duckdb_parquet_snapshot.max_date,
                markets=tuple(body.duckdb_parquet_snapshot.markets),
                complete=body.duckdb_parquet_snapshot.complete,
                partition_count=body.duckdb_parquet_snapshot.partition_count,
                digest=body.duckdb_parquet_snapshot.digest,
            ),
        )
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/storage/forecast")
async def storage_growth_forecast(body: StorageForecastRequest, request: Request) -> dict[str, Any]:
    """预测 30/90/365 天存储增长并在超阈值时自动发出低级别（B/C）暂停指令，保护 S/A 核心数据。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    try:
        observations = [
            StorageObservation(observed_date=o.observed_date, used_mb=o.used_mb)
            for o in body.observations
        ]
        return forecast_storage_growth(
            observations,
            capacity_limit_mb=body.capacity_limit_mb,
            warning_threshold_ratio=body.warning_threshold_ratio,
            auto_pause_threshold_ratio=body.auto_pause_threshold_ratio,
            method=body.method,
        )
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.post("/planner/plan")
async def plan_and_estimate_query(body: PlannerRequest, request: Request) -> dict[str, Any]:
    """生成跨域 DAG 查询计划并执行干跑成本预估（零实际取数与零补数副作用）。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    try:
        dag = plan_multi_domain_query(
            body.domains,
            custom_dependencies=body.custom_dependencies,
            symbols=body.symbols,
            start_date=body.start_date,
            end_date=body.end_date,
        )
        effective_symbols = (
            body.symbol_count if body.symbol_count is not None else max(1, len(body.symbols))
        )
        cost = estimate_query_cost(
            domains=body.domains,
            symbol_count=effective_symbols,
            lookback_days=body.lookback_days,
            local_cache_hit_ratio=body.local_cache_hit_ratio,
            cost_per_api_call_cny=body.cost_per_api_call_cny,
            contract_remaining_calls=body.contract_remaining_calls,
            max_auto_rows=body.max_auto_rows,
            max_auto_api_calls=body.max_auto_api_calls,
            max_auto_duration_ms=body.max_auto_duration_ms,
            max_auto_cost_cny=body.max_auto_cost_cny,
        )
        return {"plan": dag, "cost_estimate": cost}
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc


@router.get("/scheduler/status")
async def scheduler_status(request: Request) -> dict[str, Any]:
    """查看 12 类资源调度队列、并发槽位、合同配额与 Singleflight 合并统计。"""
    return _facade(request).scheduler.snapshot_status()


@router.post("/scheduler/tasks")
async def scheduler_task_action(body: SchedulerTaskRequest, request: Request) -> dict[str, Any]:
    """提交、出队、完成 12 资源调度任务或配置合同配额与并发上限。

    必须发送 `X-Research-User-Action: ?1` 和明确的 `Content-Length`，请求体最多 64 KiB。"""
    _require_user_action(request)
    sched = _facade(request).scheduler
    try:
        if body.operation == "configure_quota":
            if not body.vendor_id:
                raise QuerySchedulerError("vendor_id is required", "vendor_id_required", 422)
            return sched.configure_contract_quota(
                body.vendor_id,
                contract_id=body.contract_id,
                daily_call_limit=body.daily_call_limit,
                reserved_interactive_calls=body.reserved_interactive_calls,
                used_calls=body.used_calls,
            )
        if body.operation == "configure_limit":
            if body.resource_type is None:
                raise QuerySchedulerError(
                    "resource_type is required", "resource_type_required", 422
                )
            return sched.configure_resource_limit(body.resource_type, body.max_concurrency)
        if body.operation == "submit":
            if body.resource_type is None:
                raise QuerySchedulerError(
                    "resource_type is required", "resource_type_required", 422
                )
            return sched.submit_task(
                resource_type=body.resource_type,
                lane=body.lane,
                vendor_id=body.vendor_id,
                estimated_calls=body.estimated_calls,
                description=body.description,
                now=body.now_seconds,
            )
        if body.operation == "dequeue":
            dispatched = sched.dequeue_next(now=body.now_seconds)
            return {"dispatched": dispatched}
        if not body.task_id:
            raise QuerySchedulerError("task_id is required", "task_id_required", 422)
        return sched.complete_task(body.task_id, now=body.now_seconds)
    except _DOMAIN_ERRORS as exc:
        raise _to_store_error(exc) from exc
