"""Read-only browser catalog; authenticated native-only query and cancel ingress."""

import asyncio
import json
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from core.asset_registry import CORE_BENCHMARK_INDICES, registry_summary

from ..market_store import MarketStoreError
from ..mcp_facade.read_policy import HEADER, VERSION, strict_read
from ..scenario_handoffs import trusted_context as scenario_context
from ..store import StoreError
from .connections import (
    CredentialStoreError,
    MySQLConfiguration,
    canonical_source_id,
)
from .contracts import (
    InternalBusinessQuery,
    InternalCancel,
    ToolExecutionRequest,
)
from .snapshots import SYSTEM_SCOPES
from .task_contracts import TASKS, business_directory

router = APIRouter(prefix="/api/research")


class MySQLConfigurationUpdate(MySQLConfiguration):
    model_config = ConfigDict(extra="forbid", strict=True)

    password: SecretStr | None = None


class WarehouseControl(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["save", "initialize", "disable"]
    configuration: dict[str, Any] | None = None
    profile_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    database_confirmation: str | None = Field(default=None, max_length=64)


@router.get("/data/warehouse")
async def research_warehouse_status(request: Request):
    hub = request.app.state.research.datahub
    if not callable(getattr(hub.warehouse, "status", None)):
        raise StoreError("当前宿主未接入可管理研究仓", "warehouse_management_unavailable", 409)
    try:
        return await hub.storage_runner.run(hub.warehouse.status)
    except MarketStoreError:
        raise StoreError("研究仓状态不可读取", "warehouse_status_unavailable", 503) from None


@router.post("/data/warehouse")
async def research_warehouse_control(body: WarehouseControl, request: Request):
    hub = request.app.state.research.datahub
    if not callable(getattr(hub.warehouse, "status", None)):
        raise StoreError("当前宿主未接入可管理研究仓", "warehouse_management_unavailable", 409)
    try:
        if body.operation == "save":
            if body.configuration is None:
                raise ValueError("configuration_required")
            return await hub.storage_runner.run(hub.warehouse.save, body.configuration)
        if body.operation == "initialize":
            return await hub.storage_runner.run(
                hub.warehouse.initialize, body.profile_id, body.database_confirmation
            )
        return await hub.storage_runner.run(hub.warehouse.disable, body.profile_id)
    except MarketStoreError as exc:
        codes = {
            "warehouse_confirmation_mismatch",
            "warehouse_credentials_unavailable",
            "warehouse_database_unavailable",
            "warehouse_database_operation_failed",
        }
        code = str(exc) if str(exc) in codes else "warehouse_operation_rejected"
        raise StoreError("研究仓操作未完成，请核对配置和明确确认的专用数据库", code, 409) from None
    except ValueError:
        raise StoreError(
            "研究仓配置字段或确认信息非法", "warehouse_configuration_invalid", 422
        ) from None


class MigrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source_ids: list[str] = Field(min_length=1, max_length=7)
    confirm: Literal[True]


class SkillAdmissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    )
    native_name: str | None = Field(
        default=None, min_length=1, max_length=160, pattern=r"^[a-z0-9][a-z0-9_-]*$"
    )
    loaded: bool = False
    pack_execution: dict | None = None
    method_execution: dict | None = None
    pack_start: bool = False
    call_id: str | None = Field(
        default=None, min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.:-]+$"
    )
    source_operation: Literal["list", "read"] | None = None
    source_id: str | None = Field(
        default=None,
        pattern=r"^(?:(?:web|file|dataset):[a-f0-9]{24}|dossier:[a-f0-9]{32}:[a-f0-9]{32}:[1-9][0-9]{0,9})$",
    )
    tool_name: str | None = Field(
        default=None, min_length=1, max_length=300, pattern=r"^[A-Za-z][A-Za-z0-9_.:-]*$"
    )


class QualityCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    operation: Literal["check"] = "check"


class NativeSearchActivity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=241)
    title: Literal[
        "web_search",
        "search_research_reports",
        "search_announcements",
        "get_financial_news",
        "search_wechat_articles",
        "get_intel_feed",
        "datahub_search_web",
        "datahub_search_research",
    ]
    status: Literal["completed"]
    detail: str = Field(max_length=16000)


class SourceReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    call_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,241}$")
    operation: Literal["list", "read"]
    source_id: str | None = Field(
        default=None,
        pattern=r"^(?:(?:web|file|dataset):[a-f0-9]{24}|dossier:[a-f0-9]{32}:[a-f0-9]{32}:[1-9][0-9]{0,9})$",
    )
    search_activities: list[NativeSearchActivity] = Field(default_factory=list, max_length=16)


class SourceCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    call_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,241}$")


def _credential_error(exc: CredentialStoreError):
    code = str(exc)
    if code == "credential_store_unavailable":
        status = 503
    elif code in {
        "configuration_not_supported",
        "migration_selection_invalid",
        "migration_source_invalid",
    }:
        status = 422
    else:
        status = 409
    return JSONResponse(
        {"error": {"code": code, "message": "本机凭据库或连接配置不可用"}},
        status_code=status,
    )


@router.get("/data/catalog")
def catalog(request: Request):
    if request.headers.get(HEADER) == "probe-v1":
        return JSONResponse({"frozen_read_protocol": VERSION}, headers={HEADER: VERSION})
    return request.app.state.research.datahub.catalog()


@router.get("/data/reliability")
def data_reliability(request: Request) -> dict[str, Any]:
    """Read-only DataHub FinOps local-lake hit-rate and circuit-breaker snapshot (zero secrets)."""
    return request.app.state.research.datahub.reliability_snapshot()


@router.get("/data/registry")
def data_registry() -> dict[str, Any]:
    """Read-only SSOT summary of asset families and canonical benchmark indices (zero secrets)."""
    summary = registry_summary()
    summary["benchmark_indices"] = [
        {
            "symbol": spec.symbol,
            "name": spec.name,
            "market": spec.market,
            "exchange": spec.exchange,
            "family_id": spec.family_id,
            "aliases": list(spec.aliases),
        }
        for spec in CORE_BENCHMARK_INDICES
    ]
    return summary


@router.get("/data/connections")
def connections(request: Request):
    return request.app.state.research.datahub.connection_center()


@router.get("/data/connections/migration-preview")
def migration_preview(request: Request):
    try:
        return request.app.state.research.datahub.connections.migration_preview()
    except CredentialStoreError as exc:
        return _credential_error(exc)


@router.post("/data/connections/migrations")
def apply_migration(body: MigrationRequest, request: Request):
    try:
        return request.app.state.research.datahub.connections.apply_migration(body.source_ids)
    except CredentialStoreError as exc:
        return _credential_error(exc)


@router.get("/data/sources/{source_id}/configuration")
def source_configuration(source_id: str, request: Request):
    try:
        hub = request.app.state.research.datahub
        result = hub.connections.source_status(source_id)
        check = hub.authorization_checks.get(source_id)
        if check and check["configuration_digest"] == hub.source_configuration_digest(source_id):
            result["authorization_check"] = check["result"]
        return result
    except CredentialStoreError as exc:
        return _credential_error(exc)


@router.post("/data/sources/{source_id}/configuration/verify")
async def verify_source_authorization(source_id: str, request: Request):
    import httpx

    from .providers import ProviderError
    from .providers_external import verify_quantapi_authorization
    from .providers_finance_mcp import verify_finance_mcp_authorization
    from .providers_gjresearch import verify_gjresearch_authorization

    if source_id not in {"ext_ths", "ext_finance_mcp", "ext_gjresearch"} or (
        request.headers.get("X-Research-User-Action") != "?1"
    ):
        raise StoreError("只允许显式验证已支持数据源授权", "authorization_check_not_admitted", 403)
    hub = request.app.state.research.datahub
    before = hub.source_configuration_digest(source_id)
    try:
        if source_id == "ext_finance_mcp":
            result = await verify_finance_mcp_authorization(
                hub.connections, transport=hub.transport
            )
        elif source_id == "ext_gjresearch":
            result = await verify_gjresearch_authorization(hub.connections, transport=hub.transport)
        else:
            result = await verify_quantapi_authorization(hub.connections, transport=hub.transport)
    except (ProviderError, httpx.HTTPError, TimeoutError):
        if source_id == "ext_finance_mcp":
            raise StoreError(
                "公开金融 MCP 授权未验证，请核对 API Key 或网络连接",
                "source_authorization_unverified",
                409,
            ) from None
        if source_id == "ext_gjresearch":
            raise StoreError(
                "国金金工 GJ-Research MCP 授权未验证，请核对 API Key 或网络连接",
                "source_authorization_unverified",
                409,
            ) from None
        raise StoreError(
            "HTTP授权未验证，请核对现有refresh_token和账号权限；未更新或轮换token",
            "source_authorization_unverified",
            409,
        ) from None
    if before != hub.source_configuration_digest(source_id):
        raise StoreError("验证期间凭据配置发生变化", "data_source_authorization_changed", 409)
    hub.authorization_checks[source_id] = {"configuration_digest": before, "result": result}
    return result


@router.put("/data/sources/{source_id}/configuration")
def save_source_configuration(body: dict[str, Any], source_id: str, request: Request):
    store = request.app.state.research.datahub.connections
    try:
        if canonical_source_id(source_id) == "mysql":
            update = MySQLConfigurationUpdate.model_validate(body)
            password = update.password.get_secret_value() if update.password is not None else None
            configuration = MySQLConfiguration.model_validate(
                update.model_dump(exclude={"password"})
            )
            return store.save(configuration, password=password)
        return store.save_source(source_id, body)
    except ValidationError:
        return JSONResponse(
            {"error": {"code": "invalid_configuration", "message": "连接配置字段非法"}},
            status_code=422,
        )
    except ValueError:
        return JSONResponse(
            {"error": {"code": "invalid_configuration", "message": "连接配置字段非法"}},
            status_code=422,
        )
    except CredentialStoreError as exc:
        return _credential_error(exc)


@router.delete("/data/sources/{source_id}/configuration")
def delete_source_configuration(source_id: str, request: Request):
    try:
        return request.app.state.research.datahub.connections.delete_source(source_id)
    except CredentialStoreError as exc:
        return _credential_error(exc)


@router.get("/data/capabilities/{capability_id}")
def capability_detail(capability_id: str, request: Request):
    detail = request.app.state.research.datahub.catalog_capability(capability_id)
    if detail is None:
        raise StoreError("数据能力不存在")
    return detail


@router.get("/data/sources/{source_id}")
def source_detail(source_id: str, request: Request):
    detail = request.app.state.research.datahub.catalog_source(source_id)
    if detail is None:
        raise StoreError("数据来源不存在")
    return detail


@router.post("/data/sources/{source_id}/probes", status_code=202)
async def start_probe(
    source_id: str,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    return request.app.state.research.datahub.start_probe(source_id, idempotency_key)


@router.get("/data/probes/{probe_id}")
async def probe(probe_id: str, request: Request):
    return request.app.state.research.datahub.probe(probe_id)


def _default_system_scope(tool_name: str) -> str:
    if tool_name == "get_intel_feed":
        return "intel"
    if tool_name == "get_economic_calendar":
        return "calendar"
    if tool_name in {"get_economic_series", "get_macro_allocation_signals"}:
        return "frameworks"
    return "market"


@router.get("/data/tools")
async def data_tools():
    return business_directory()


@router.get("/data/tools/{tool_name}")
async def data_tool_detail(tool_name: str):
    if tool_name not in TASKS:
        raise StoreError("业务工具不存在", "unknown_business_tool", 404)
    directory = business_directory(tool_names=[tool_name])
    tool_item = None
    domain_item = None
    for domain in directory.get("domains") or []:
        for item in domain.get("tools") or []:
            if item.get("name") == tool_name:
                tool_item = item
                domain_item = {k: v for k, v in domain.items() if k != "tools"}
                break
        if tool_item is not None:
            break
    if tool_item is None:
        raise StoreError("业务工具不存在", "unknown_business_tool", 404)
    return {"tool": tool_item, "domain": domain_item}


@router.post("/data/tools/{tool_name}/execute")
async def execute_data_tool(tool_name: str, body: ToolExecutionRequest, request: Request):
    if tool_name not in TASKS:
        raise StoreError("业务工具不存在", "unknown_business_tool", 404)
    hub = request.app.state.research.datahub
    call_id = body.call_id or f"tool-{uuid4().hex[:16]}"
    overrides: dict[str, Any] = (
        {"source_override": body.source_override} if body.source_override else {}
    )
    if body.session_id is not None:
        if body.refresh:
            overrides["refresh"] = True
        result = await hub.execute_tool(
            body.session_id,
            call_id,
            tool_name,
            body.arguments,
            overrides=overrides or None,
        )
        scope_or_sid = body.session_id
        is_system = False
    else:
        scope_key = body.scope or _default_system_scope(tool_name)
        if scope_key not in SYSTEM_SCOPES:
            raise StoreError("系统数据域未登记", "invalid_system_scope", 422)
        result = await hub.query_system(
            scope_key,
            tool_name,
            body.arguments,
            refresh=body.refresh,
            call_id=call_id,
            overrides=overrides or None,
        )
        scope_or_sid = scope_key
        is_system = True
    dataset_id = result.get("dataset_id")
    rows_payload: list[dict[str, Any]] = list(result.get("sample") or [])
    if isinstance(dataset_id, str) and dataset_id:
        try:
            raw_rows = hub.snapshots.read(scope_or_sid, dataset_id, "rows.json")
            parsed_rows = json.loads(raw_rows)
            if isinstance(parsed_rows, list):
                rows_payload = parsed_rows
        except (StoreError, ValueError, TypeError):
            pass
    provider_metadata = dict(result.get("provider_metadata") or {})
    payload = provider_metadata.get("payload")
    export_url = None
    if isinstance(dataset_id, str) and dataset_id:
        export_url = (
            f"/api/research/data/system/{scope_or_sid}/datasets/{dataset_id}/files/rows.csv"
            if is_system
            else f"/api/research/sessions/{scope_or_sid}/datasets/{dataset_id}/files/rows.csv"
        )
    return {
        "query_id": result.get("call_id") or call_id,
        "tool_name": tool_name,
        "scope": scope_or_sid if is_system else None,
        "session_id": None if is_system else scope_or_sid,
        "status": result.get("status"),
        "data_success": bool(result.get("data_success")),
        "source": result.get("source"),
        "provider": result.get("provider"),
        "dataset_id": dataset_id,
        "retrieved_at": result.get("retrieved_at"),
        "as_of": result.get("as_of"),
        "row_count": result.get("row_count", len(rows_payload)),
        "rows": rows_payload,
        "payload": payload,
        "provider_metadata": provider_metadata,
        "limitations": list(result.get("limitations") or []),
        "missing": list(result.get("missing") or []),
        "cache_hit": bool(result.get("cache_hit")),
        "export_url": export_url,
        "manifest": result,
    }


@router.get("/data/system/{scope_key}/datasets/{did}/files/{name}")
async def system_dataset_file(
    scope_key: str,
    did: str,
    name: Literal["rows.csv", "rows.json", "manifest.json"],
    request: Request,
):
    if scope_key not in SYSTEM_SCOPES:
        raise StoreError("系统数据域未登记", "invalid_system_scope", 404)
    service = request.app.state.research
    readonly = strict_read(request)
    content = service.datahub.snapshots.read(scope_key, did, name)
    return Response(
        content,
        media_type="text/csv; charset=utf-8" if name.endswith(".csv") else "application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            **({HEADER: VERSION} if readonly else {}),
        },
    )


@router.get("/data/system/{scope_key}/{did}/export")
async def system_dataset_export(scope_key: str, did: str, request: Request):
    if scope_key not in SYSTEM_SCOPES:
        raise StoreError("系统数据域未登记", "invalid_system_scope", 404)
    service = request.app.state.research
    content = service.datahub.snapshots.read(scope_key, did, "rows.csv")
    return Response(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{scope_key}-{did}.csv"'},
    )


@router.get("/sessions/{sid}/datasets")
async def datasets(sid: str, request: Request):
    return {"items": request.app.state.research.datahub.summaries(sid)}


@router.get("/sessions/{sid}/datasets/{did}")
async def detail(sid: str, did: str, request: Request, response: Response):
    service = request.app.state.research
    readonly = strict_read(request)
    scenario_context(
        service,
        sid,
        check_capabilities=False,
        read_only=readonly or getattr(service, "service_only", False),
    )
    if readonly:
        response.headers[HEADER] = VERSION
    metadata = service.datahub.detail(sid, did)
    if metadata.get("snapshot_kind") == "mcp_evidence":
        service.mcp_runtime.assert_frozen_result_authorized(sid, did)
    return metadata


@router.get("/sessions/{sid}/datasets/{did}/rows")
async def rows(
    sid: str,
    did: str,
    request: Request,
    response: Response,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    service = request.app.state.research
    readonly = strict_read(request)
    scenario_context(
        service,
        sid,
        check_capabilities=False,
        read_only=readonly or getattr(service, "service_only", False),
    )
    if readonly:
        response.headers[HEADER] = VERSION
    metadata = service.datahub.detail(sid, did)
    if metadata.get("snapshot_kind") == "mcp_evidence":
        service.mcp_runtime.assert_frozen_result_authorized(sid, did)
    return service.datahub.rows(sid, did, offset, limit)


@router.get("/sessions/{sid}/datasets/{did}/files/{name}")
async def download(
    sid: str, did: str, name: Literal["rows.csv", "rows.json", "manifest.json"], request: Request
):
    service = request.app.state.research
    readonly = strict_read(request)
    scenario_context(
        service,
        sid,
        check_capabilities=False,
        read_only=readonly or getattr(service, "service_only", False),
    )
    metadata = service.datahub.detail(sid, did)
    if metadata.get("snapshot_kind") == "mcp_evidence":
        service.mcp_runtime.assert_frozen_result_authorized(sid, did)
    content = service.datahub.snapshots.read(sid, did, name)
    return Response(
        content,
        media_type="text/csv" if name.endswith(".csv") else "application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            **({HEADER: VERSION} if readonly else {}),
        },
    )


class OwnedLatestClsNews(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_kind: Literal["owned-latest-cls-news-v1"]
    session_id: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    call_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,241}$")
    arguments: dict[str, Any]


class InternalToolQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    call_id: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,241}$")
    tool_name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    refresh: bool = False
    source: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,64}$")
    allow_fallback: bool | None = None
    purpose: Literal["display", "research", "backtest"] | None = None
    quality: Literal["strict", "allow_stale"] | None = None
    as_of: str | None = Field(default=None, max_length=64)


@router.post("/internal/data/business-query")
async def business_query(
    body: InternalBusinessQuery | OwnedLatestClsNews | InternalToolQuery,
    request: Request,
):
    service = request.app.state.research
    await service.ensure_owned()
    owned_cls_params: dict[str, Any] | None = None
    if isinstance(body, OwnedLatestClsNews):
        from ..scenarios.native_argument_adapters import ArgumentAdapterError, adapt_query_news

        try:
            owned_cls_params = adapt_query_news(body.arguments)
        except ArgumentAdapterError as exc:
            raise StoreError("CLS最新快照参数非法", "owned_news_arguments_invalid", 422) from exc
        admission = service.native_admission(body.session_id, tool_name="rwb_query_latest_cls_news")
        if not admission["admitted"]:
            raise StoreError("CLS最新快照尚未获准", "data_source_unavailable", 409)
    try:
        if isinstance(body, InternalToolQuery):
            overrides: dict[str, Any] = {}
            if body.refresh:
                overrides["refresh"] = True
            for key in ("source", "allow_fallback", "purpose", "quality", "as_of"):
                value = getattr(body, key)
                if value is not None:
                    overrides[key] = value
            result = await service.datahub.execute_tool(
                body.session_id,
                body.call_id,
                body.tool_name,
                body.arguments,
                overrides=overrides or None,
            )
        elif isinstance(body, OwnedLatestClsNews):
            result = await service.datahub.execute_owned_latest_cls_news(
                body.session_id,
                body.call_id,
                owned_cls_params or {},
            )
        else:
            result = await service.datahub.execute_internal_business_query(
                body.session_id,
                body.call_id,
                body.query,
            )
        if service.store.session(body.session_id).get("report_workflow", {}).get("quality_policy"):
            from ..report_workflows.evidence import refresh_weekly_news_evidence
            from ..research_quality_service import latest_receipt, write_business_snapshot

            refresh_weekly_news_evidence(service, body.session_id)
            contract = latest_receipt(service, body.session_id).get("research_contract")
            if contract:
                write_business_snapshot(service, body.session_id, contract)
        service.notify()
        return result
    except asyncio.CancelledError:
        return JSONResponse({"status": "cancelled"}, status_code=409)


@router.post("/internal/data/skill-preflight")
async def skill_preflight(body: SkillAdmissionRequest, request: Request):
    service = request.app.state.research
    await service.ensure_owned()
    async with service.lock:
        return service.native_admission(
            body.session_id,
            body.native_name,
            body.tool_name,
            loaded=body.loaded,
            source_operation=body.source_operation,
            source_id=body.source_id,
            pack_execution=body.pack_execution,
            method_execution=body.method_execution,
            call_id=body.call_id,
            pack_start=body.pack_start,
        )


class PackCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    execution_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    call_id: str = Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.:-]+$")
    result: dict


class MethodCompletionRequest(PackCompletionRequest):
    kind: Literal["owned-method"]


@router.post("/internal/data/pack-completion")
async def pack_completion(body: PackCompletionRequest | MethodCompletionRequest, request: Request):
    from ..scenario_pack_execution import complete_execution

    service = request.app.state.research
    await service.ensure_owned()
    async with service.lock:
        if isinstance(body, MethodCompletionRequest):
            from ..scenario_method_sources import complete_execution as complete_method_execution

            return complete_method_execution(
                service, body.session_id, body.execution_id, body.call_id, body.result
            )
        return complete_execution(
            service, body.session_id, body.execution_id, body.call_id, body.result
        )


@router.post("/internal/data/research-quality")
async def research_quality(body: QualityCheckRequest, request: Request):
    from ..research_quality_service import check_quality

    service = request.app.state.research
    await service.ensure_owned()
    return await check_quality(service, body.session_id)


@router.post("/internal/data/research-source")
async def research_source(body: SourceReadRequest, request: Request):
    from ..research_web_sources import execute_source

    service = request.app.state.research
    await service.ensure_owned()
    return await execute_source(
        service,
        body.session_id,
        body.call_id,
        body.operation,
        body.source_id,
        [activity.model_dump() for activity in body.search_activities],
    )


@router.post("/internal/data/research-source/cancel")
async def research_source_cancel(body: SourceCancelRequest, request: Request):
    from ..research_web_sources import cancel_source

    return cancel_source(request.app.state.research, body.session_id, body.call_id)


@router.post("/internal/data/cancel")
async def cancel(body: InternalCancel, request: Request):
    return await request.app.state.research.datahub.cancel(body.session_id, body.call_id)


@router.get("/internal/data/model-connection")
async def model_connection(request: Request):
    """Instance-private public facts; credentials never cross this HTTP channel."""
    service = request.app.state.research
    await service.ensure_owned()
    # The detached synchronous projection must not hold the mutation lock:
    # its owner can be waiting for a native metadata callback through this API.
    return {"connection": service.compatible_connection()}
