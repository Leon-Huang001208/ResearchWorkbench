"""Web-only draft API. Re-resolve the signed-in account on each request."""

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Path, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.observability import get_logger

from .report_workflow_routes import upload_principal
from .report_workflows.draft_handoff import resolve_request_principal
from .report_workflows.models import WorkflowError
from .research_drafts import DraftCreate, DraftEdit, ResearchDrafts, SourceRef
from .research_rsi import controls, etf_backtest_builder, local_catalog, service
from .research_rsi import sources as material
from .research_rsi.contracts import Command
from .store import StoreError

router = APIRouter(prefix="/api/research/research-drafts")
log = get_logger(__name__)
DraftId = Annotated[str, Path(description="研究项目草稿编号")]
UploadVersion = Annotated[str, Path(description="已上传原件的 SHA-256 版本")]
_PREVIEW_CSP = (
    "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'"
)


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


@router.get("/{draft_id}")
async def detail(request: Request, response: Response, draft_id: DraftId):
    return _drafts(request, response).get(draft_id)


@router.patch("/{draft_id}")
async def edit(request: Request, response: Response, draft_id: DraftId, body: DraftEdit):
    return _drafts(request, response).save(body, draft_id)
