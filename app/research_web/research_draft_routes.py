"""Web-only draft API. Re-resolve the signed-in account on each request."""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Path, Request, Response, UploadFile

from core.observability import get_logger

from .report_workflow_routes import upload_principal
from .report_workflows.draft_handoff import resolve_request_principal
from .report_workflows.models import WorkflowError
from .research_drafts import DraftCreate, DraftEdit, ResearchDrafts, SourceRef
from .research_rsi import controls, service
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


@router.get("/{draft_id}")
async def detail(request: Request, response: Response, draft_id: DraftId):
    return _drafts(request, response).get(draft_id)


@router.patch("/{draft_id}")
async def edit(request: Request, response: Response, draft_id: DraftId, body: DraftEdit):
    return _drafts(request, response).save(body, draft_id)
