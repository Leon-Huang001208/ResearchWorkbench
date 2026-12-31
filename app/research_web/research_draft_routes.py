"""Web-only draft API. Re-resolve the signed-in account on each request."""

import hashlib
import re
from pathlib import Path as FsPath
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Path, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.observability import get_logger

from .datahub.rsi_monthly_store import DB_FILENAME, RsiMonthlyStore
from .report_workflow_routes import upload_principal
from .report_workflows.draft_handoff import resolve_request_principal
from .report_workflows.models import WorkflowError
from .research_drafts import DraftCreate, DraftEdit, ResearchDrafts, SourceRef
from .research_rsi import (
    controls,
    etf_backtest_builder,
    grants,
    local_catalog,
    param_sensitivity,
    service,
)
from .research_rsi import sources as material
from .research_rsi import wave11_routes as wave11
from .research_rsi.contracts import Command
from .store import StoreError

router = APIRouter(prefix="/api/research/research-drafts")
log = get_logger(__name__)
DraftId = Annotated[str, Path(description="研究项目草稿编号")]
UploadVersion = Annotated[str, Path(description="已上传原件的 SHA-256 版本")]
GrantId = Annotated[str, Path(description="模型提取授权编号")]
BindingId = Annotated[str, Path(description="月度数据源绑定编号")]
ForecastId = Annotated[str, Path(description="预测追踪记录编号")]
ComponentId = Annotated[str, Path(description="研究资产组件编号")]
_BINDING_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,128}$")
_PREVIEW_CSP = (
    "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'"
)


class RsiAdminExtractionGrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    owner: str | None = Field(default=None, min_length=1, max_length=128)
    recipient: str = Field(min_length=1, max_length=256)
    model: str = Field(min_length=1, max_length=128)
    limit_cents: int = Field(
        default=100,
        ge=grants.SELF_SERVE_MIN_LIMIT_CENTS,
        le=grants.SELF_SERVE_MAX_LIMIT_CENTS,
    )
    version: str | None = Field(default=None, min_length=64, max_length=64)
    ttl_days: int = Field(
        default=grants.SELF_SERVE_DEFAULT_TTL_DAYS,
        ge=1,
        le=grants.SELF_SERVE_MAX_TTL_DAYS,
    )
    expires_at: str | None = Field(default=None, min_length=1, max_length=64)
    preference_version: str = Field(default="admin-selfserve-v1", min_length=1, max_length=64)
    note: str = Field(default="", max_length=500)

    @field_validator("limit_cents", "ttl_days", mode="before")
    @classmethod
    def _reject_bool_int(cls, value):
        if type(value) is bool:
            raise ValueError("整数字段不能为布尔值")
        return value


class RsiAdminDataBindingBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    owner: str | None = Field(default=None, min_length=1, max_length=128)
    market: str = Field(min_length=1, max_length=64)
    fields: list[str] | None = None
    role: Literal["original", "target"] = "original"
    source_id: str | None = Field(default=None, min_length=1, max_length=128)
    provenance_mode: Literal["realtime_captured", "historical_vintage"] | None = None
    allow_post_hoc_acknowledged: bool | None = None


class LocalCatalogImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    rel_path: str = Field(min_length=1, max_length=512)


class EtfBacktestPlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision_id: str = Field(min_length=1, max_length=128)
    symbol: str = Field(min_length=1, max_length=64)
    account_id: str = Field(min_length=1, max_length=128)
    initial_cash: float = Field(default=100000.0, gt=0, le=1e14)
    fee_bps: float = Field(default=1.0, ge=0, le=500)
    slippage_bps: float = Field(default=2.0, ge=0, le=500)
    fill_price_basis: Literal["open", "close"] = "open"
    include_dividends: bool = True
    bind_pit_replay_receipt: bool = False
    periods: list[str] | None = None

    @field_validator("initial_cash", "fee_bps", "slippage_bps", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value):
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class EtfBacktestCompareBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision_id: str = Field(min_length=1, max_length=128)
    symbols: list[str] = Field(max_length=50)
    account_id: str = Field(default="paper-etf", min_length=1, max_length=128)
    initial_cash: float = Field(default=100000.0, gt=0, le=1e14)
    fee_bps: float = Field(default=1.0, ge=0, le=500)
    slippage_bps: float = Field(default=2.0, ge=0, le=500)
    fill_price_basis: Literal["open", "close"] = "open"
    include_dividends: bool = True

    @field_validator("initial_cash", "fee_bps", "slippage_bps", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value):
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class RsiParamSensitivityBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    windows: list[Any] | None = None
    thresholds: list[Any] | None = None
    variant: str = "original"
    strategy_template: str | None = Field(default=None, min_length=1, max_length=64)
    base_params: dict[str, Any] | None = None
    start_month: str | None = Field(default=None, min_length=7, max_length=7)
    end_month: str | None = Field(default=None, min_length=7, max_length=7)
    market: str | None = Field(default=None, min_length=1, max_length=64)


def _drafts(request: Request, response: Response) -> ResearchDrafts:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "draft_identity_required", 403) from exc
    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("research_draft_identity_required")
        raise StoreError("无法核实当前账号", "draft_identity_required", 403)
    material.bind_request(request)
    return ResearchDrafts(request.app.state.research.store, owner)


def _authenticated_upload_drafts(request: Request, response: Response) -> ResearchDrafts:
    drafts = _drafts(request, response)
    try:
        principal = upload_principal(request)
    except WorkflowError as exc:
        raise StoreError(
            "上传或预览真实原件需要已核实的独立账号", "upload_identity_required", 403
        ) from exc
    if not principal or principal != drafts.owner or drafts.owner == "local_primary":
        log.warning("research_draft_upload_identity_required")
        raise StoreError("上传或预览真实原件需要已核实的独立账号", "upload_identity_required", 403)
    return drafts


def _require_rsi_admin(request: Request, response: Response) -> tuple[object, str]:
    """Fail-closed admin guard matching multiuser admin contract (never trusts client headers)."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        log.warning("research_rsi_admin_denied", reason="principal_unresolved")
        raise StoreError(
            "仅管理员可管理研报解读授权与月度数据源绑定", "administrator_required", 403
        ) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner in {"local_primary", "__unidentified_tenant__"}
        or principal.auth_source == "local_resident"
    ):
        log.warning(
            "research_rsi_admin_denied",
            reason="unverified_or_local_fallback",
            auth_source=principal.auth_source,
        )
        raise StoreError(
            "仅管理员可管理研报解读授权与月度数据源绑定", "administrator_required", 403
        )

    state_user = getattr(request.state, "user", None)
    if state_user is not None and getattr(state_user, "enabled", True) is False:
        log.warning("research_rsi_admin_denied", reason="user_disabled")
        raise StoreError(
            "仅管理员可管理研报解读授权与月度数据源绑定", "administrator_required", 403
        )

    if principal.is_admin is not True or (
        principal.auth_source == "tenant_gateway" and principal.is_primary is not True
    ):
        log.warning(
            "research_rsi_admin_denied",
            reason="not_admin",
            auth_source=principal.auth_source,
        )
        raise StoreError(
            "仅管理员可管理研报解读授权与月度数据源绑定", "administrator_required", 403
        )

    # Anti-spoofing: reject mismatched page-user headers or query parameters.
    identities = request.headers.getlist("X-RWB-Page-User") + request.query_params.getlist(
        "rwb_user"
    )
    if any(value.strip() != owner for value in identities):
        log.warning("research_rsi_admin_denied", reason="identity_header_mismatch")
        raise StoreError(
            "仅管理员可管理研报解读授权与月度数据源绑定", "administrator_required", 403
        )

    material.bind_request(request)
    return request.app.state.research.store, owner


def _binding_id(owner: str, market: str, role: str) -> str:
    digest = hashlib.sha256(f"{owner}\0{market}\0{role}".encode()).hexdigest()[:16]
    return f"bnd_{digest}"


def _open_existing_monthly_store(store) -> RsiMonthlyStore | None:
    root = getattr(store, "root", None)
    if root is None:
        return None
    db_path = FsPath(root) / DB_FILENAME
    if not db_path.is_file():
        return None
    return RsiMonthlyStore(FsPath(root), db_path=db_path)


def _serialize_data_binding(row: dict) -> dict:
    fields = list(row.get("fields") or [])
    owner = str(row.get("owner") or "")
    market = str(row.get("market") or "")
    role = str(row.get("role") or "original")
    return {
        "id": _binding_id(owner, market, role),
        "owner": owner,
        "market": market,
        "role": role,
        "source_id": str(row.get("source_id") or ""),
        "fields": fields,
        "field_count": len(fields),
        "provenance_mode": str(row.get("provenance_mode") or ""),
        "allow_post_hoc_acknowledged": bool(row.get("allow_post_hoc_acknowledged", False)),
        "active": bool(row.get("active", False)),
        "granted_by": str(row.get("granted_by") or ""),
        "granted_at": str(row.get("granted_at") or ""),
        "revoked_at": row.get("revoked_at"),
    }


def _summarize_monthly_store(status: dict) -> dict:
    datasets = list(status.get("datasets") or [])
    by_market: dict[str, list[dict]] = {}
    for row in datasets:
        market = str(row.get("market") or "")
        if market:
            by_market.setdefault(market, []).append(row)

    markets: list[dict] = []
    for market in sorted(by_market):
        rows = by_market[market]
        all_fields = sorted({str(r["field"]) for r in rows if r.get("field")})
        periods = [int(r["period_count"]) for r in rows if isinstance(r.get("period_count"), int)]
        starts = [str(r["start_month"]) for r in rows if r.get("start_month")]
        ends = [str(r["end_month"]) for r in rows if r.get("end_month")]

        by_source: dict[str, list[dict]] = {}
        for r in rows:
            sid = str(r.get("source_id") or "")
            if sid:
                by_source.setdefault(sid, []).append(r)

        sources_summary: list[dict] = []
        for sid in sorted(by_source):
            srows = by_source[sid]
            sfields = sorted({str(r["field"]) for r in srows if r.get("field")})
            speriods = [
                int(r["period_count"]) for r in srows if isinstance(r.get("period_count"), int)
            ]
            sstarts = [str(r["start_month"]) for r in srows if r.get("start_month")]
            sends = [str(r["end_month"]) for r in srows if r.get("end_month")]
            modes = {str(r["provenance_mode"]) for r in srows if r.get("provenance_mode")}
            primary_mode = (
                "realtime_captured"
                if modes == {"realtime_captured"}
                else (
                    "historical_vintage" if "historical_vintage" in modes else next(iter(modes), "")
                )
            )
            sources_summary.append(
                {
                    "source_id": sid,
                    "fields": sfields,
                    "field_count": len(sfields),
                    "provenance_mode": primary_mode,
                    "post_hoc_export_unverified": any(
                        bool(r.get("post_hoc_export_unverified")) for r in srows
                    ),
                    "post_hoc_acknowledged": any(
                        bool(r.get("post_hoc_acknowledged")) for r in srows
                    ),
                    "min_periods": min(speriods) if speriods else 0,
                    "max_periods": max(speriods) if speriods else 0,
                    "start_month": min(sstarts) if sstarts else "",
                    "end_month": max(sends) if sends else "",
                }
            )

        markets.append(
            {
                "market": market,
                "fields": all_fields,
                "field_count": len(all_fields),
                "min_periods": min(periods) if periods else 0,
                "max_periods": max(periods) if periods else 0,
                "start_month": min(starts) if starts else "",
                "end_month": max(ends) if ends else "",
                "sources": sources_summary,
            }
        )

    return {
        "available": True,
        "market_count": len(markets),
        "dataset_count": len(datasets),
        "markets": markets,
        "datasets": datasets,
    }


def _resolve_store_binding_target(
    monthly: RsiMonthlyStore,
    *,
    market: str,
    fields: list[str] | None,
    source_id: str | None,
    provenance_mode: Literal["realtime_captured", "historical_vintage"] | None,
    allow_post_hoc_acknowledged: bool | None,
) -> tuple[str, tuple[str, ...], Literal["realtime_captured", "historical_vintage"], bool]:
    """Validate requested market/fields strictly against existing SQLite monthly facts."""
    status = monthly.status()
    datasets = [row for row in status.get("datasets", []) if row.get("market") == market]
    if not datasets:
        raise StoreError(
            f"本地月度数据仓中不存在市场 {market} 的已入库数据", "market_not_found", 404
        )
    if source_id is not None:
        datasets = [row for row in datasets if row.get("source_id") == source_id]
        if not datasets:
            raise StoreError(
                f"本地月度数据仓中不存在市场 {market}（来源 {source_id}）的数据",
                "market_not_found",
                404,
            )

    if fields is not None:
        cleaned_fields = tuple(dict.fromkeys(str(f).strip() for f in fields if str(f).strip()))
        if not cleaned_fields:
            raise StoreError("请至少指定一个已入库字段", "invalid_fields", 422)
    else:
        cleaned_fields = None

    by_source: dict[str, list[dict]] = {}
    for row in datasets:
        by_source.setdefault(str(row["source_id"]), []).append(row)

    selected_source: str | None = None
    if cleaned_fields is not None:
        requested_set = set(cleaned_fields)
        matching_sources = [
            sid
            for sid, rows in sorted(by_source.items())
            if requested_set.issubset({str(r["field"]) for r in rows})
        ]
        if not matching_sources:
            available_fields = sorted({str(r["field"]) for r in datasets})
            missing = sorted(requested_set - set(available_fields))
            raise StoreError(
                f"本地月度数据仓缺少字段：{', '.join(missing or sorted(requested_set))}",
                "fields_not_found",
                422,
            )
        if len(matching_sources) > 1 and source_id is None:
            raise StoreError(
                f"市场 {market} 存在多个来源涵盖所选字段，请显式指定 source_id",
                "ambiguous_source",
                422,
            )
        selected_source = matching_sources[0]
        resolved_fields = cleaned_fields
    else:
        if len(by_source) > 1 and source_id is None:
            ranked = sorted(
                by_source.items(),
                key=lambda item: len({str(r["field"]) for r in item[1]}),
                reverse=True,
            )
            top_count = len({str(r["field"]) for r in ranked[0][1]})
            second_count = len({str(r["field"]) for r in ranked[1][1]})
            if top_count == second_count:
                raise StoreError(
                    f"市场 {market} 存在多个来源，请显式指定 source_id",
                    "ambiguous_source",
                    422,
                )
            selected_source = ranked[0][0]
        else:
            selected_source = next(iter(sorted(by_source)))
        resolved_fields = tuple(sorted({str(r["field"]) for r in by_source[selected_source]}))
        if not resolved_fields:
            raise StoreError(f"市场 {market} 暂无可用字段", "fields_not_found", 422)

    source_rows = [
        row for row in by_source[selected_source] if str(row["field"]) in set(resolved_fields)
    ]
    modes_by_field: dict[str, set[str]] = {}
    for row in source_rows:
        modes_by_field.setdefault(str(row["field"]), set()).add(str(row["provenance_mode"]))
    common_modes = set.intersection(*(modes_by_field[f] for f in resolved_fields))

    resolved_mode: Literal["realtime_captured", "historical_vintage"]
    if provenance_mode is not None:
        if provenance_mode not in common_modes:
            raise StoreError(
                f"所选字段在本地月度数据仓中不具备 {provenance_mode} 溯源凭证",
                "provenance_mode_mismatch",
                422,
            )
        resolved_mode = provenance_mode
    elif "realtime_captured" in common_modes:
        resolved_mode = "realtime_captured"
    elif "historical_vintage" in common_modes:
        resolved_mode = "historical_vintage"
    else:
        raise StoreError(
            "所选字段缺少一致的溯源凭证，无法创建绑定", "provenance_mode_mismatch", 422
        )

    if allow_post_hoc_acknowledged is None:
        resolved_allow_post_hoc = resolved_mode == "historical_vintage" and any(
            bool(r.get("post_hoc_acknowledged")) for r in source_rows
        )
    else:
        resolved_allow_post_hoc = bool(allow_post_hoc_acknowledged)
        if resolved_allow_post_hoc and resolved_mode != "historical_vintage":
            raise StoreError(
                "仅 historical_vintage 模式允许启用 post_hoc 确认标志",
                "invalid_binding",
                422,
            )

    return selected_source, resolved_fields, resolved_mode, resolved_allow_post_hoc


@router.get("/local-catalog")
def list_local_catalog(
    request: Request,
    response: Response,
    q: Annotated[str, Query(max_length=200)] = "",
    broker: Annotated[str, Query(max_length=120)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    drafts = _authenticated_upload_drafts(request, response)
    return local_catalog.list_catalog(
        drafts.store,
        drafts.owner,
        q=q,
        broker=broker,
        limit=limit,
    )


@router.post("/local-catalog/import", status_code=201)
def import_local_catalog(
    request: Request,
    response: Response,
    body: LocalCatalogImportBody,
):
    drafts = _authenticated_upload_drafts(request, response)
    return local_catalog.import_catalog_pdf(drafts.store, drafts.owner, body.rel_path)


@router.get("/sources")
async def sources(request: Request, response: Response):
    return {"items": _drafts(request, response).sources()}


@router.post("/uploads", status_code=201)
async def upload_pdf(
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File()],
):
    drafts = _authenticated_upload_drafts(request, response)
    try:
        raw = await file.read(material._MAX_BYTES + 1)
    finally:
        await file.close()
    saved = material.save_upload(drafts.store, drafts.owner, file.filename or "", raw)
    receipt = saved["upload"]
    return {
        "source": saved["source"],
        "upload": {
            "owner": receipt["owner"],
            "sha256": receipt["sha256"],
            "filename": receipt["filename"],
            "size_bytes": receipt["size_bytes"],
            "uploaded_at": receipt["uploaded_at"],
        },
    }


@router.get("/sources/upload/{version}/preview")
def preview_upload(request: Request, response: Response, version: UploadVersion):
    drafts = _authenticated_upload_drafts(request, response)
    raw, filename = material.read_upload_bytes(drafts.store, drafts.owner, version)
    log.info("research_draft_upload_preview", owner=drafts.owner, version=version[:12])
    return Response(
        content=raw,
        media_type="application/pdf",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": _PREVIEW_CSP,
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"inline; filename*=utf-8''{quote(filename)}",
        },
    )


@router.post("/preview")
async def preview(request: Request, response: Response, body: SourceRef):
    return _drafts(request, response).preview(body)


@router.get("")
async def history(request: Request, response: Response):
    return {"items": _drafts(request, response).history()}


@router.post("", status_code=201)
async def create(request: Request, response: Response, body: DraftCreate):
    return _drafts(request, response).save(body)


def _research(request: Request, response: Response) -> service.Research:
    return service.Research(
        _drafts(request, response), getattr(request.app.state.research, "daily_host", None)
    )


@router.get("/rsi-controls")
def current_controls(request: Request, response: Response):
    drafts = _drafts(request, response)
    with drafts.store.write_lock:
        return controls.audit(drafts.store, drafts.owner)


@router.post("/rsi-controls")
def control(request: Request, response: Response, body: Command):
    return controls.change(_drafts(request, response), body)


@router.get("/rsi-admin/grants")
def admin_list_grants(
    request: Request,
    response: Response,
    owner: Annotated[str | None, Query(max_length=128)] = None,
    include_revoked: Annotated[bool, Query()] = False,
):
    store, admin_owner = _require_rsi_admin(request, response)
    filter_owner = owner.strip() if isinstance(owner, str) and owner.strip() else None
    extraction_grants = grants.list_admin_grants(
        store,
        owner=filter_owner,
        include_revoked=include_revoked,
    )
    monthly = _open_existing_monthly_store(store)
    if monthly is None:
        monthly_summary = {
            "available": False,
            "market_count": 0,
            "dataset_count": 0,
            "markets": [],
            "datasets": [],
        }
        data_bindings: list[dict] = []
    else:
        status = monthly.status()
        monthly_summary = _summarize_monthly_store(status)
        raw_bindings = monthly.list_bindings(
            owner=filter_owner,
            active_only=not include_revoked,
        )
        data_bindings = [_serialize_data_binding(row) for row in raw_bindings]
    log.info(
        "research_rsi_admin_grants_listed",
        admin_owner=admin_owner,
        grant_count=len(extraction_grants),
        binding_count=len(data_bindings),
        store_available=monthly_summary["available"],
    )
    return {
        "admin_owner": admin_owner,
        "allowed_recipients": [dict(item) for item in grants.SELF_SERVE_ALLOWED_RECIPIENTS],
        "extraction_grants": extraction_grants,
        "data_bindings": data_bindings,
        "monthly_store": monthly_summary,
    }


@router.post("/rsi-admin/grants/extraction", status_code=201)
def admin_grant_extraction(
    request: Request,
    response: Response,
    body: RsiAdminExtractionGrantBody,
):
    store, admin_owner = _require_rsi_admin(request, response)
    target_owner = body.owner or admin_owner
    granted = grants.grant_admin_extraction(
        store,
        owner=target_owner,
        recipient=body.recipient,
        model=body.model,
        limit_cents=body.limit_cents,
        granted_by=admin_owner,
        version=body.version,
        ttl_days=body.ttl_days,
        expires_at=body.expires_at,
        preference_version=body.preference_version,
        note=body.note,
    )
    return {"ok": True, "grant": granted}


@router.delete("/rsi-admin/grants/extraction/{grant_id}")
def admin_revoke_extraction(
    request: Request,
    response: Response,
    grant_id: GrantId,
):
    store, admin_owner = _require_rsi_admin(request, response)
    revoked = grants.revoke_admin_extraction_grant(
        store,
        grant_id=grant_id,
        revoked_by=admin_owner,
    )
    return {"ok": True, "revoked": True, "grant": revoked}


@router.post("/rsi-admin/grants/data-binding", status_code=201)
def admin_grant_data_binding(
    request: Request,
    response: Response,
    body: RsiAdminDataBindingBody,
):
    store, admin_owner = _require_rsi_admin(request, response)
    target_owner = (body.owner or admin_owner).strip()
    if not target_owner or target_owner in {"local_primary", "__unidentified_tenant__"}:
        raise StoreError("不能为未核实或本机默认账号绑定月度数据源", "invalid_binding", 422)
    monthly = _open_existing_monthly_store(store)
    if monthly is None:
        raise StoreError(
            "本地月度数据仓尚未初始化，无法创建数据源绑定", "monthly_store_missing", 404
        )
    resolved_source, resolved_fields, resolved_mode, allow_post_hoc = _resolve_store_binding_target(
        monthly,
        market=body.market,
        fields=body.fields,
        source_id=body.source_id,
        provenance_mode=body.provenance_mode,
        allow_post_hoc_acknowledged=body.allow_post_hoc_acknowledged,
    )
    try:
        saved = monthly.grant_binding(
            target_owner,
            body.market,
            role=body.role,
            source_id=resolved_source,
            fields=resolved_fields,
            provenance_mode=resolved_mode,
            allow_post_hoc_acknowledged=allow_post_hoc,
            granted_by=admin_owner,
        )
    except ValueError as exc:
        log.warning(
            "research_rsi_admin_binding_failed",
            admin_owner=admin_owner,
            market=body.market,
            error_type=type(exc).__name__,
        )
        raise StoreError(f"月度数据源绑定参数无效（{exc}）", "invalid_binding", 422) from exc

    serialized = _serialize_data_binding(saved)
    log.info(
        "research_rsi_admin_binding_saved",
        admin_owner=admin_owner,
        binding_id=serialized["id"],
        owner=target_owner,
        market=body.market,
        role=body.role,
        field_count=len(resolved_fields),
        provenance_mode=resolved_mode,
    )
    return {"ok": True, "binding": serialized}


@router.delete("/rsi-admin/grants/data-binding/{binding_id}")
def admin_revoke_data_binding(
    request: Request,
    response: Response,
    binding_id: BindingId,
):
    store, admin_owner = _require_rsi_admin(request, response)
    clean_id = binding_id.strip()
    if not _BINDING_ID_RE.fullmatch(clean_id):
        raise StoreError("绑定编号格式无效", "invalid_binding", 422)
    monthly = _open_existing_monthly_store(store)
    if monthly is None:
        raise StoreError("未找到对应的数据源绑定", "binding_not_found", 404)

    matched = next(
        (
            row
            for row in monthly.list_bindings(active_only=False)
            if _binding_id(str(row["owner"]), str(row["market"]), str(row["role"])) == clean_id
        ),
        None,
    )
    if matched is None:
        raise StoreError("未找到对应的数据源绑定", "binding_not_found", 404)

    try:
        monthly.revoke_binding(
            str(matched["owner"]),
            str(matched["market"]),
            role=matched["role"],
        )
    except ValueError as exc:
        log.warning(
            "research_rsi_admin_binding_revoke_failed",
            admin_owner=admin_owner,
            binding_id=clean_id,
            error_type=type(exc).__name__,
        )
        raise StoreError("解除数据源绑定失败", "invalid_binding", 422) from exc

    updated = monthly.get_binding(
        str(matched["owner"]),
        str(matched["market"]),
        role=matched["role"],
    )
    serialized = _serialize_data_binding(updated or {**matched, "active": False})
    log.info(
        "research_rsi_admin_binding_revoked",
        admin_owner=admin_owner,
        binding_id=clean_id,
        owner=serialized["owner"],
        market=serialized["market"],
        role=serialized["role"],
    )
    return {"ok": True, "revoked": True, "binding": serialized}


@router.get("/review-inbox")
def inbox(request: Request, response: Response):
    return {"items": _research(request, response).inbox()}


@router.get("/review-inbox/{assignment_id}")
def assignment(request: Request, response: Response, assignment_id: str):
    return _research(request, response).assignment(assignment_id)


@router.post("/review-inbox/{assignment_id}")
def submit_review(request: Request, response: Response, assignment_id: str, body: Command):
    return _research(request, response).assignment(assignment_id, body)


@router.get("/{draft_id}/rsi")
def research(request: Request, response: Response, draft_id: DraftId):
    return _research(request, response).view(draft_id)


@router.post("/{draft_id}/rsi")
def advance(request: Request, response: Response, draft_id: DraftId, body: Command):
    return _research(request, response).execute(draft_id, body)


@router.get("/{draft_id}/rsi/pages/{page}")
def page_text(request: Request, response: Response, draft_id: DraftId, page: int):
    return _research(request, response).page(draft_id, page)


@router.get("/{draft_id}/rsi/pages/{page}/image")
def page_image(
    request: Request,
    response: Response,
    draft_id: DraftId,
    page: Annotated[int, Path(description="原件页码（从 1 开始）")],
):
    png = _research(request, response).page_image(draft_id, page)
    return Response(
        content=png,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{draft_id}/rsi/reproduction/sensitivity")
def reproduction_sensitivity(
    request: Request,
    response: Response,
    draft_id: DraftId,
    body: RsiParamSensitivityBody | None = None,
):
    drafts = _drafts(request, response)
    drafts.get(draft_id)
    payload = body or RsiParamSensitivityBody()
    return param_sensitivity.run_parameter_sensitivity(
        drafts.store,
        draft_id,
        owner=drafts.owner,
        windows=(param_sensitivity.DEFAULT_WINDOWS if payload.windows is None else payload.windows),
        thresholds=(
            param_sensitivity.DEFAULT_THRESHOLDS
            if payload.thresholds is None
            else payload.thresholds
        ),
        variant=payload.variant,
        strategy_template=payload.strategy_template,
        base_params=payload.base_params,
        start_month=payload.start_month,
        end_month=payload.end_month,
        market=payload.market,
        daily_host=getattr(request.app.state.research, "daily_host", None),
    )


@router.get("/{draft_id}/rsi/backtest/vehicles")
def backtest_vehicles(
    request: Request,
    response: Response,
    draft_id: DraftId,
    q: Annotated[str, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    drafts = _authenticated_upload_drafts(request, response)
    drafts.get(draft_id)
    return etf_backtest_builder.list_backtest_vehicles(drafts.store, q=q, limit=limit)


@router.post("/{draft_id}/rsi/backtest/plan")
def backtest_plan(
    request: Request,
    response: Response,
    draft_id: DraftId,
    body: EtfBacktestPlanBody,
):
    drafts = _authenticated_upload_drafts(request, response)
    drafts.get(draft_id)
    return etf_backtest_builder.build_etf_backtest_plan(
        drafts.store,
        drafts.owner,
        draft_id,
        decision_id=body.decision_id,
        symbol=body.symbol,
        account_id=body.account_id,
        initial_cash=body.initial_cash,
        fee_bps=body.fee_bps,
        slippage_bps=body.slippage_bps,
        fill_price_basis=body.fill_price_basis,
        include_dividends=body.include_dividends,
        bind_pit_replay_receipt=body.bind_pit_replay_receipt,
        periods_filter=body.periods,
    )


@router.post("/{draft_id}/rsi/backtest/compare")
def backtest_compare(
    request: Request,
    response: Response,
    draft_id: DraftId,
    body: EtfBacktestCompareBody,
):
    drafts = _authenticated_upload_drafts(request, response)
    drafts.get(draft_id)
    return etf_backtest_builder.compare_etf_vehicles(
        drafts.store,
        draft_id,
        owner=drafts.owner,
        decision_id=body.decision_id,
        symbols=body.symbols,
        account_id=body.account_id,
        initial_cash=body.initial_cash,
        fee_bps=body.fee_bps,
        slippage_bps=body.slippage_bps,
        fill_price_basis=body.fill_price_basis,
        include_dividends=body.include_dividends,
    )


@router.get("/rsi/forecasts")
def rsi_list_forecasts(
    request: Request,
    response: Response,
    draft_id: Annotated[str | None, Query(max_length=128, description="按研究草稿编号筛选")] = None,
    symbol: Annotated[str | None, Query(max_length=64, description="按标的代码筛选")] = None,
    status: Annotated[
        str | None,
        Query(max_length=16, description="按预测状态筛选：all、open 或 settled"),
    ] = None,
    limit: Annotated[
        int, Query(ge=1, le=500, description="返回预测记录条数上限（1–500，默认 100）")
    ] = 100,
):
    drafts = _drafts(request, response)
    return wave11.list_forecasts_adapter(
        drafts,
        draft_id=draft_id,
        symbol=symbol,
        status=status,
        limit=limit,
    )


@router.post("/rsi/forecasts", status_code=201)
def rsi_create_forecast(
    request: Request,
    response: Response,
    body: wave11.ForecastCreateBody,
):
    drafts = _drafts(request, response)
    return wave11.create_forecast_adapter(drafts, body)


@router.post("/rsi/forecasts/{forecast_id}/settle")
def rsi_settle_forecast(
    request: Request,
    response: Response,
    forecast_id: ForecastId,
    body: wave11.ForecastSettleBody,
):
    drafts = _drafts(request, response)
    return wave11.settle_forecast_adapter(drafts, forecast_id, body)


@router.get("/rsi/evolution/summary")
def rsi_evolution_summary(
    request: Request,
    response: Response,
    kind: Annotated[
        str | None,
        Query(
            max_length=32,
            description="按研究资产类型筛选：rule、factor、template_preset 或 risk_guard",
        ),
    ] = None,
    lifecycle: Annotated[
        str | None,
        Query(
            max_length=32,
            description="按资产状态筛选：candidate、verified、adopted 或 retired",
        ),
    ] = None,
    q: Annotated[
        str | None, Query(max_length=200, description="按标题、摘要或标签关键词筛选")
    ] = None,
    months: Annotated[
        int, Query(ge=1, le=24, description="纵向研究进展统计月数（1–24，默认 6）")
    ] = 6,
    limit: Annotated[
        int, Query(ge=1, le=500, description="返回研究资产条数上限（1–500，默认 100）")
    ] = 100,
):
    drafts = _drafts(request, response)
    return wave11.evolution_summary_adapter(
        drafts,
        kind=kind,
        lifecycle=lifecycle,
        q=q,
        months=months,
        limit=limit,
    )


@router.post("/rsi/evolution/distill")
def rsi_evolution_distill(
    request: Request,
    response: Response,
    body: wave11.EvolutionDistillBody,
):
    drafts = _drafts(request, response)
    return wave11.evolution_distill_adapter(drafts, body)


@router.post("/rsi/evolution/components", status_code=201)
def rsi_evolution_register_component(
    request: Request,
    response: Response,
    body: wave11.EvolutionComponentCreateBody,
):
    drafts = _drafts(request, response)
    return wave11.evolution_register_component_adapter(drafts, body)


@router.patch("/rsi/evolution/components/{component_id}")
def rsi_evolution_patch_component(
    request: Request,
    response: Response,
    component_id: ComponentId,
    body: wave11.EvolutionComponentPatchBody,
):
    drafts = _drafts(request, response)
    return wave11.evolution_patch_component_adapter(drafts, component_id, body)


@router.get("/{draft_id}/rsi/prelive-readiness")
def rsi_prelive_readiness(
    request: Request,
    response: Response,
    draft_id: DraftId,
    min_months: Annotated[
        int, Query(ge=1, le=60, description="实盘前最少连续月度模拟观察月数（1–60，默认 3）")
    ] = 3,
    account_id: Annotated[
        str | None,
        Query(max_length=128, description="可选账号上下文标识（服务端按会话身份严格隔离）"),
    ] = None,
):
    del account_id
    drafts = _drafts(request, response)
    return wave11.prelive_readiness_adapter(
        drafts,
        draft_id,
        min_months=min_months,
        daily_host=getattr(request.app.state.research, "daily_host", None),
    )


@router.get("/{draft_id}")
async def detail(request: Request, response: Response, draft_id: DraftId):
    return _drafts(request, response).get(draft_id)


@router.patch("/{draft_id}")
async def edit(request: Request, response: Response, draft_id: DraftId, body: DraftEdit):
    return _drafts(request, response).save(body, draft_id)
