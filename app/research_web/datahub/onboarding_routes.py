"""HTTP routes for AI Autonomous Data-Source Onboarding (R1, R2, R19).

Mounted at `/api/research/datahub/onboarding/*`:
- Every write endpoint requires `X-Research-User-Action: ?1` and `Content-Length <= 64 KiB`.
- Uses strict lazy SQLite initialization via `OnboardingWorkspace` (zero filesystem I/O at import/startup).
- Never auto-promotes any source to long-term default without explicit user approval + actor + rationale.
"""

from __future__ import annotations

import pathlib
from typing import Any, Literal

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from core.observability import get_logger

from .onboarding.discovery_triage import CandidateSourceSpec, CapabilityOffering
from .onboarding.workspace import OnboardingError, OnboardingWorkspace

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/datahub/onboarding", tags=["datahub-onboarding"])

MAX_WRITE_BYTES = 64 * 1024


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CapabilityOfferingInput(_StrictModel):
    capability_id: str = Field(min_length=1, max_length=120)
    dataset_name: str = Field(default="", max_length=120)
    markets: list[str] = Field(default_factory=list, max_length=20)
    frequency: str = Field(default="daily", max_length=32)
    adjustment: str = Field(default="raw", max_length=32)
    historical_pit: bool = False
    cost_tier: str | None = Field(default=None, max_length=32)
    license_type: str | None = Field(default=None, max_length=32)
    requires_new_authorization: bool = False
    independent_upstream: bool = False
    quality_improvement: bool = False
    storage_rights: str | None = Field(default=None, max_length=32)


class DiscoverTaskRequest(_StrictModel):
    source_id: str = Field(min_length=1, max_length=96, pattern=r"^[a-zA-Z0-9._-]+$")
    display_name: str = Field(min_length=1, max_length=160)
    doc_url: str = Field(default="", max_length=1024)
    license_type: Literal["open", "commercial", "restricted", "unknown"] = "unknown"
    cost_tier: Literal["free", "included_subscription", "metered", "paid_new", "unknown"] = (
        "unknown"
    )
    storage_rights: Literal["allow_long_term", "cache_only", "no_storage", "unknown"] = "unknown"
    redistribution_rights: Literal["allow", "internal_only", "prohibited", "unknown"] = "unknown"
    existing_authorization: bool = False
    credential_required: bool = False
    credential_configured: bool = False
    research_question: str = Field(default="", max_length=1000)
    capabilities: list[CapabilityOfferingInput] = Field(default_factory=list, max_length=50)
    existing_capabilities: list[str] | None = Field(default=None, max_length=200)


class ResolveDecisionRequest(_StrictModel):
    action: Literal["approve", "reject", "defer"]
    actor: str = Field(min_length=1, max_length=96)
    rationale: str = Field(default="", max_length=1000)


class MappingAndEquivalenceRequest(_StrictModel):
    capability_id: str = Field(min_length=1, max_length=120)
    doc_url: str = Field(min_length=1, max_length=1024)
    doc_spec: dict[str, Any] = Field(default_factory=dict)
    candidate_samples: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    golden_samples: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    mapping_overrides: dict[str, str] | None = None
    require_pit: bool = False


class VerifyL4Request(_StrictModel):
    capability_id: str = Field(min_length=1, max_length=120)
    existing_provider_registered: bool = False
    protocol: str = Field(default="https_rest", max_length=48)
    requires_custom_session: bool = False
    requires_async_multistage: bool = False
    requires_local_terminal: bool = False
    contract_checks: dict[str, bool] | None = None


class DriftCheckRequest(_StrictModel):
    capability_id: str = Field(min_length=1, max_length=120)
    baseline_schema: dict[str, str]
    observed_schema: dict[str, str]
    baseline_null_rates: dict[str, float] | None = None
    observed_null_rates: dict[str, float] | None = None
    baseline_p95_ms: float = Field(default=400.0, gt=0)
    observed_p95_ms: float | None = Field(default=None, ge=0)
    baseline_error_rate: float = Field(default=0.01, ge=0, le=1)
    observed_error_rate: float | None = Field(default=None, ge=0, le=1)
    baseline_medians: dict[str, float] | None = None
    observed_medians: dict[str, float] | None = None
    official_rename_map: dict[str, str] | None = None


class PromoteDefaultRequest(_StrictModel):
    mode: Literal["request", "approve"] = "approve"
    explicit_user_approval: bool = False
    auto_promote: bool = False
    actor: str = Field(default="", max_length=96)
    rationale: str = Field(default="", max_length=1000)
    capability_ids: list[str] | None = Field(default=None, max_length=50)


def _error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _enforce_write_guard(request: Request) -> JSONResponse | None:
    if request.headers.get("X-Research-User-Action") != "?1":
        log.warning("datahub_onboarding_explicit_action_missing", path=request.url.path)
        return _error(
            "explicit_user_action_required", "需要明确用户操作（X-Research-User-Action: ?1）", 403
        )
    length = request.headers.get("content-length", "")
    if length and length.isdecimal() and int(length) > MAX_WRITE_BYTES:
        log.warning("datahub_onboarding_request_too_large", path=request.url.path)
        return _error("onboarding_request_too_large", "请求体超过 64 KiB 上限", 413)
    return None


def _workspace(request: Request) -> OnboardingWorkspace:
    existing = getattr(request.app.state, "datahub_onboarding_workspace", None)
    if isinstance(existing, OnboardingWorkspace):
        return existing
    research = getattr(request.app.state, "research", None)
    root = pathlib.Path(
        getattr(
            getattr(research, "store", None), "root", pathlib.Path.cwd() / ".datahub-onboarding"
        )
    )
    ws = OnboardingWorkspace(root / "datahub-onboarding" / "workspace.sqlite3")
    request.app.state.datahub_onboarding_workspace = ws
    return ws


def _catalog_capability_ids(request: Request) -> set[str]:
    research = getattr(request.app.state, "research", None)
    datahub = getattr(research, "datahub", None)
    if datahub is None or not callable(getattr(datahub, "catalog", None)):
        return set()
    try:
        cat = datahub.catalog()
        return {
            str(item["id"])
            for item in cat.get("capabilities", [])
            if isinstance(item, dict) and item.get("id")
        }
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError) as exc:
        log.warning("datahub_onboarding_catalog_read_failed", error_type=type(exc).__name__)
        return set()


@router.get("/tasks")
async def list_onboarding_tasks(
    request: Request,
    state: str | None = Query(default=None, max_length=48),
    limit: int = Query(default=50, ge=1, le=200),
) -> Any:
    """列出 AI 数据源自主接入工作区任务（惰性只读，未落库时返回空列表）。"""
    ws = _workspace(request)
    try:
        items = await run_in_threadpool(lambda: ws.list_tasks(state=state, limit=limit))
        return {"items": items, "count": len(items)}
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/tasks", status_code=201)
async def create_onboarding_task(body: DiscoverTaskRequest, request: Request) -> Any:
    """登记候选数据源并执行许可/费用/存储与再分发权利自动分诊。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    ws = _workspace(request)
    existing_caps = (
        set(body.existing_capabilities)
        if body.existing_capabilities is not None
        else _catalog_capability_ids(request)
    )
    candidate = CandidateSourceSpec(
        source_id=body.source_id,
        display_name=body.display_name,
        doc_url=body.doc_url,
        license_type=body.license_type,
        cost_tier=body.cost_tier,
        storage_rights=body.storage_rights,
        redistribution_rights=body.redistribution_rights,
        existing_authorization=body.existing_authorization,
        credential_required=body.credential_required,
        credential_configured=body.credential_configured,
        research_question=body.research_question,
        capabilities=tuple(
            CapabilityOffering(
                capability_id=c.capability_id,
                dataset_name=c.dataset_name,
                markets=tuple(c.markets),
                frequency=c.frequency,
                adjustment=c.adjustment,
                historical_pit=c.historical_pit,
                cost_tier=c.cost_tier,
                license_type=c.license_type,
                requires_new_authorization=c.requires_new_authorization,
                independent_upstream=c.independent_upstream,
                quality_improvement=c.quality_improvement,
                storage_rights=c.storage_rights,
            )
            for c in body.capabilities
        ),
    )
    try:
        return await run_in_threadpool(
            lambda: ws.discover_and_triage(candidate, existing_capabilities=existing_caps)
        )
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.get("/tasks/{task_id}")
async def get_onboarding_task(
    request: Request,
    task_id: str = Path(min_length=1, max_length=64),
) -> Any:
    """查看单个数据源接入任务的完整状态、待决队列、文档出处、L1-L4 准入与漂移告警。"""
    ws = _workspace(request)
    try:
        return await run_in_threadpool(lambda: ws.get_task(task_id))
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/tasks/{task_id}/decisions/{decision_id}")
async def resolve_onboarding_decision(
    body: ResolveDecisionRequest,
    request: Request,
    task_id: str = Path(min_length=1, max_length=64),
    decision_id: str = Path(min_length=1, max_length=64),
) -> Any:
    """处理待决队列中的许可/费用/授权/存储权利决策项。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    ws = _workspace(request)
    try:
        return await run_in_threadpool(
            lambda: ws.resolve_decision(
                task_id,
                decision_id,
                action=body.action,
                actor=body.actor,
                rationale=body.rationale,
            )
        )
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/tasks/{task_id}/resume")
async def resume_onboarding_task(
    request: Request,
    task_id: str = Path(min_length=1, max_length=64),
) -> Any:
    """从检查点恢复中断或暂停的接入任务，自动跳过已完成步骤而不重复执行。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    ws = _workspace(request)
    try:
        return await run_in_threadpool(lambda: ws.resume_task(task_id))
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/tasks/{task_id}/mapping")
async def map_and_verify_equivalence(
    body: MappingAndEquivalenceRequest,
    request: Request,
    task_id: str = Path(min_length=1, max_length=64),
) -> Any:
    """解析文档并记录精确出处、生成候选语义字段映射并执行金标样本等价性核验。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    ws = _workspace(request)
    try:
        return await run_in_threadpool(
            lambda: ws.run_doc_mapping_and_equivalence(
                task_id,
                capability_id=body.capability_id,
                doc_url=body.doc_url,
                doc_spec=body.doc_spec,
                candidate_samples=body.candidate_samples,
                golden_samples=body.golden_samples,
                mapping_overrides=body.mapping_overrides,
                require_pit=body.require_pit,
            )
        )
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/tasks/{task_id}/verify")
async def plan_and_verify_l4(
    body: VerifyL4Request,
    request: Request,
    task_id: str = Path(min_length=1, max_length=64),
) -> Any:
    """选择最低维护成本实现层级并执行 L1-L4 分层准入验证。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    ws = _workspace(request)
    try:
        return await run_in_threadpool(
            lambda: ws.run_plan_and_l4_verification(
                task_id,
                capability_id=body.capability_id,
                existing_provider_registered=body.existing_provider_registered,
                protocol=body.protocol,
                requires_custom_session=body.requires_custom_session,
                requires_async_multistage=body.requires_async_multistage,
                requires_local_terminal=body.requires_local_terminal,
                contract_checks=body.contract_checks,
            )
        )
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/tasks/{task_id}/drift-check")
async def run_onboarding_drift_check(
    body: DriftCheckRequest,
    request: Request,
    task_id: str = Path(min_length=1, max_length=64),
) -> Any:
    """执行持续漂移巡检（结构变更、缺失字段、空值飙升、延迟飙升与单位量级突变）。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    ws = _workspace(request)
    try:
        return await run_in_threadpool(
            lambda: ws.run_drift_check(
                task_id,
                capability_id=body.capability_id,
                baseline_schema=body.baseline_schema,
                observed_schema=body.observed_schema,
                baseline_null_rates=body.baseline_null_rates,
                observed_null_rates=body.observed_null_rates,
                baseline_p95_ms=body.baseline_p95_ms,
                observed_p95_ms=body.observed_p95_ms,
                baseline_error_rate=body.baseline_error_rate,
                observed_error_rate=body.observed_error_rate,
                baseline_medians=body.baseline_medians,
                observed_medians=body.observed_medians,
                official_rename_map=body.official_rename_map,
            )
        )
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/tasks/{task_id}/promote-default")
async def promote_onboarding_default_source(
    body: PromoteDefaultRequest,
    request: Request,
    task_id: str = Path(min_length=1, max_length=64),
) -> Any:
    """提交或显式审批将已通过 L4 的来源晋升为长期默认数据源（禁止未经批准的自动晋升）。

    必须发送 `X-Research-User-Action: ?1` 与明确 `Content-Length`（<= 64 KiB）。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    ws = _workspace(request)
    try:
        return await run_in_threadpool(
            lambda: ws.promote_default_source(
                task_id,
                mode=body.mode,
                explicit_user_approval=body.explicit_user_approval,
                auto_promote=body.auto_promote,
                actor=body.actor,
                rationale=body.rationale,
                capability_ids=body.capability_ids,
            )
        )
    except OnboardingError as exc:
        return _error(exc.code, exc.message, exc.status_code)
