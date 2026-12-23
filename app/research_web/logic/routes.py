"""FastAPI routes for Logic OS (`/api/research/logic/*`).

Every mutating endpoint (`POST`/`PATCH`/`PUT`/`DELETE`) enforces `X-Research-User-Action: ?1` (403 if absent).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Header, Query, Request, UploadFile

from app.research_web.logic.discovery_claims import DiscoveryClaim, promote
from core.observability import get_logger

from ..store import StoreError
from .adjudication import Review
from .intake_parser import MAX_ZIP_TOTAL_BYTES
from .models import (
    AttributionRecomputeRequest,
    ClaimCreate,
    ClaimPatch,
    CockpitLinkCreate,
    EntityCreate,
    EntityPatch,
    EventWindowCreate,
    EventWindowPatch,
    ForensicScanRequest,
    HarnessApplyRequest,
    IntakeCommitRequest,
    RadarRefreshRequest,
    ReportDraftHandoffRequest,
    ResonanceUpdate,
    ThemeCreate,
    ThemePatch,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/research/logic", tags=["logic-os"])


def _require_user_action(x_research_user_action: str | None) -> None:
    if (x_research_user_action or "").strip() != "?1":
        log.warning("logic_explicit_user_action_missing")
        raise StoreError("需要明确用户操作", "explicit_user_action_required", 403)


def _svc(request: Request):
    return request.app.state.research.logic


# ---------- Pulse ----------


@router.get("/pulse")
async def get_pulse(request: Request):
    return _svc(request).get_pulse()


# ---------- Themes ----------


@router.get("/themes")
async def list_themes(
    request: Request,
    domain: str | None = Query(default=None),
    beta_stage: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    include_archived: bool = Query(default=False),
):
    return _svc(request).list_themes(
        domain=domain, beta_stage=beta_stage, q=q, include_archived=include_archived
    )


@router.post("/themes", status_code=201)
async def create_theme(
    body: ThemeCreate,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).create_theme(body)


@router.get("/themes/{slug}")
async def get_theme(slug: str, request: Request):
    return _svc(request).get_theme(slug)


@router.patch("/themes/{slug}")
async def update_theme(
    slug: str,
    body: ThemePatch,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).update_theme(slug, body)


# ---------- Entities ----------


@router.get("/entities")
async def list_entities(
    request: Request,
    stage: str | None = Query(default=None),
    theme: str | None = Query(default=None),
    verdict: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    include_archived: bool = Query(default=False),
):
    return _svc(request).list_entities(
        stage=stage, theme=theme, verdict=verdict, q=q, include_archived=include_archived
    )


@router.post("/entities", status_code=201)
async def create_entity(
    body: EntityCreate,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).create_entity(body)


@router.get("/entities/{id_or_symbol}")
async def get_entity(id_or_symbol: str, request: Request):
    return _svc(request).get_entity(id_or_symbol)


@router.patch("/entities/{id_or_symbol}")
async def update_entity(
    id_or_symbol: str,
    body: EntityPatch,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).update_entity(id_or_symbol, body)


@router.put("/entities/{id_or_symbol}/resonance")
async def update_entity_resonance(
    id_or_symbol: str,
    body: ResonanceUpdate,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).update_resonance(id_or_symbol, body)


@router.post("/entities/{id_or_symbol}/forensic-scan")
async def run_forensic_scan(
    id_or_symbol: str,
    request: Request,
    body: ForensicScanRequest | None = None,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).forensic_scan(id_or_symbol, body or ForensicScanRequest())


# ---------- Claims ----------


@router.post("/discovery-claims")
async def create_discovery_claim(body: DiscoveryClaim, request: Request):
    """须发送 X-Research-User-Action: ?1。收到 503 discovery_claim_link_pending 时用原请求重试关联。"""
    _require_user_action(request.headers.get("X-Research-User-Action"))
    return promote(_svc(request), body)


@router.post("/claims", status_code=201)
async def create_claim(
    body: ClaimCreate,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).create_claim(body)


@router.patch("/claims/{claim_id}")
async def update_claim(
    claim_id: str,
    body: ClaimPatch,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).update_claim(claim_id, body)


# ---------- Intake ----------


@router.get("/intakes")
async def list_intakes(
    request: Request,
    review_status: str | None = Query(default=None),
    target_symbol: str | None = Query(default=None),
    target_theme_slug: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    return _svc(request).list_intakes(
        review_status=review_status,
        target_symbol=target_symbol,
        target_theme_slug=target_theme_slug,
        limit=limit,
    )


@router.post("/intake/analyze", status_code=201)
async def analyze_intake(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
    text: Annotated[str | None, Form()] = None,
    title: Annotated[str | None, Form()] = None,
    source_label: Annotated[str, Form()] = "",
    source_type: Annotated[str, Form()] = "sellside",
    evidence_tier: Annotated[str, Form()] = "L2",
    target_theme_slug: Annotated[str | None, Form()] = None,
    target_symbol: Annotated[str | None, Form()] = None,
    doc_date: Annotated[str | None, Form()] = None,
    x_research_user_action: Annotated[str | None, Header(alias="X-Research-User-Action")] = None,
):
    _require_user_action(x_research_user_action)
    if evidence_tier not in {"L0", "L1", "L2"}:
        raise StoreError("evidence_tier 必须为 L0/L1/L2", "logic_invalid_tier", 422)
    if source_type not in {"sellside", "buyside_private", "internal", "media", "official"}:
        raise StoreError("source_type 非法", "logic_invalid_source_type", 422)

    file_bytes: bytes | None = None
    filename = ""
    if file is not None:
        filename = str(file.filename or "upload.txt")
        chunks: list[bytes] = []
        total = 0
        try:
            while True:
                chunk = await file.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ZIP_TOTAL_BYTES:
                    raise StoreError("上传文件超出最大体积限制", "logic_intake_file_too_large", 413)
                chunks.append(chunk)
        finally:
            await file.close()
        file_bytes = b"".join(chunks)

    return _svc(request).analyze_intake(
        file_bytes=file_bytes,
        filename=filename,
        text=text,
        title=title,
        source_label=source_label,
        source_type=source_type,
        evidence_tier=evidence_tier,
        doc_date=doc_date,
        target_theme_slug=target_theme_slug,
        target_symbol=target_symbol,
    )


@router.get("/intake/{batch_id}")
async def get_intake(batch_id: str, request: Request):
    return _svc(request).get_intake(batch_id)


@router.post("/intake/{batch_id}/commit")
async def commit_intake(
    batch_id: str,
    body: IntakeCommitRequest,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).commit_intake(batch_id, body)


@router.post("/intake/{batch_id}/harness-apply")
async def harness_apply(
    batch_id: str,
    body: HarnessApplyRequest,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).harness_apply(batch_id, body)


# ---------- Sources & Events ----------


@router.get("/sources")
async def list_sources(request: Request):
    return _svc(request).list_sources()


@router.get("/events")
async def list_events(
    request: Request,
    theme_slug: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    status: str | None = Query(default=None),
):
    return _svc(request).list_events(theme_slug=theme_slug, symbol=symbol, status=status)


@router.post("/events", status_code=201)
async def create_event(
    body: EventWindowCreate,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).create_event(body)


@router.patch("/events/{event_id}")
async def update_event(
    event_id: str,
    body: EventWindowPatch,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).update_event(event_id, body)


# ---------- Phase 2: 4-Source Consensus Migration Radar ----------


@router.get("/radar")
async def get_radar(
    request: Request,
    refresh: bool = Query(default=False),
):
    return _svc(request).get_radar(refresh=refresh)


@router.post("/radar/refresh")
async def refresh_radar(
    request: Request,
    body: RadarRefreshRequest | None = None,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).refresh_radar(body)


# ---------- Phase 2: Cockpit Links & Beta/Alpha Attribution ----------


@router.get("/cockpit-links")
async def list_cockpit_links(
    request: Request,
    symbol: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    theme_slug: str | None = Query(default=None),
):
    return _svc(request).list_cockpit_links(
        symbol=symbol, entity_id=entity_id, theme_slug=theme_slug
    )


@router.post("/cockpit-links", status_code=201)
async def upsert_cockpit_link(
    body: CockpitLinkCreate,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).upsert_cockpit_link(body)


@router.post("/attribution/recompute")
async def recompute_attribution(
    request: Request,
    body: AttributionRecomputeRequest | None = None,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).recompute_attribution(body)


# ---------- Phase 2: Report Draft Handoff ----------


@router.post("/handoff/report-draft", status_code=201)
async def handoff_report_draft(
    body: ReportDraftHandoffRequest,
    request: Request,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
):
    _require_user_action(x_research_user_action)
    return _svc(request).build_report_draft_handoff(body)


@router.post("/claims/{claim_id}/condition")
async def check_condition(claim_id: str, request: Request):
    """复核主张条件需携带 `X-Research-User-Action: ?1`，缺少或无效时返回 403。"""
    _require_user_action(request.headers.get("X-Research-User-Action"))
    return _svc(request).check_condition(claim_id)


@router.post("/claims/{claim_id}/review")
async def review_condition(claim_id: str, body: Review, request: Request):
    """提交主张复核决定需携带 `X-Research-User-Action: ?1`，缺少或无效时返回 403。"""
    _require_user_action(request.headers.get("X-Research-User-Action"))
    return _svc(request).store.update_claim(claim_id, {}, review=body)
