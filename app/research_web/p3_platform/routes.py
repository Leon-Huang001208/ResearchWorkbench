"""FastAPI routes for Phase P3 platform depth at ``/api/research/platform-v3/*``.

All mutating routes (POST/PUT/PATCH/DELETE) require ``X-Research-User-Action: ?1``
and an explicit ``Content-Length <= 64 KiB`` enforced by ``main.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import PlatformV3Error, PlatformV3Service

router = APIRouter(prefix="/api/research/platform-v3", tags=["platform-v3"])


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def _platform(request: Request) -> PlatformV3Service:
    research = request.app.state.research
    svc = getattr(research, "p3_platform", None)
    if svc is None:
        svc = PlatformV3Service(research.store.root / "p3-platform")
        research.p3_platform = svc
    return svc


# ---------------------------------------------------------------------------
# 1. R23.5 Knowledge Depth
# ---------------------------------------------------------------------------


@router.get("/knowledge/parsers")
def list_deep_parsers(request: Request) -> dict[str, Any]:
    """列出已注册的深度解析适配器（Excel 公式依赖、OCR 页区块、ASR 转录）。"""
    return {"adapters": _platform(request).knowledge.parsers.list_adapters()}


class DeepParseRequest(_StrictModel):
    adapter_id: Literal["excel_formula", "ocr_page_blocks", "asr_transcript"]
    source_doc_id: str | None = Field(default=None, max_length=128)
    xlsx_base64: str | None = None
    prefer_stdlib: bool = False
    blocks: list[dict[str, Any]] | None = None
    segments: list[dict[str, Any]] | None = None
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


@router.post("/knowledge/parse")
def run_deep_parser(request: Request, body: DeepParseRequest) -> dict[str, Any]:
    """执行确定性深度解析（需 X-Research-User-Action: ?1 且请求体 ≤ 64 KiB）。"""
    platform = _platform(request)
    if body.adapter_id == "excel_formula":
        if not body.xlsx_base64:
            raise PlatformV3Error("缺少 xlsx_base64 内容", code="missing_xlsx_payload", status=400)
        return platform.knowledge.parsers.parse(
            "excel_formula",
            body.xlsx_base64,
            source_doc_id=body.source_doc_id,
            prefer_stdlib=body.prefer_stdlib,
        )
    if body.adapter_id == "ocr_page_blocks":
        kwargs: dict[str, Any] = {"source_doc_id": body.source_doc_id}
        if body.confidence_threshold is not None:
            kwargs["confidence_threshold"] = body.confidence_threshold
        return platform.knowledge.parsers.parse("ocr_page_blocks", body.blocks or [], **kwargs)
    kwargs = {"source_doc_id": body.source_doc_id}
    if body.confidence_threshold is not None:
        kwargs["confidence_threshold"] = body.confidence_threshold
    return platform.knowledge.parsers.parse("asr_transcript", body.segments or [], **kwargs)


class GraphEdgeCreate(_StrictModel):
    subject_id: str = Field(min_length=1, max_length=128)
    predicate: str = Field(min_length=1, max_length=128)
    object_id: str = Field(min_length=1, max_length=128)
    valid_from: str = Field(min_length=1, max_length=64)
    valid_to: str | None = Field(default=None, max_length=64)
    known_at: str | None = Field(default=None, max_length=64)
    source_doc_id: str = Field(min_length=1, max_length=128)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    evidence_status: str = Field(default="disclosed", max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)
    edge_id: str | None = Field(default=None, max_length=64)


@router.post("/knowledge/graph/edges")
def add_graph_edge(request: Request, body: GraphEdgeCreate) -> dict[str, Any]:
    """写入时序实体关系边（受 knowledge 只读回退开关约束，需 X-Research-User-Action: ?1 且 ≤ 64 KiB）。"""
    platform = _platform(request)
    platform.cutover.fallback.require_write_allowed("knowledge")
    return platform.knowledge.graph.add_edge(
        subject_id=body.subject_id,
        predicate=body.predicate,
        object_id=body.object_id,
        valid_from=body.valid_from,
        valid_to=body.valid_to,
        known_at=body.known_at,
        source_doc_id=body.source_doc_id,
        confidence=body.confidence,
        evidence_status=body.evidence_status,
        metadata=body.metadata,
        edge_id=body.edge_id,
    )


@router.get("/knowledge/graph/query")
def query_graph_as_of(
    request: Request,
    as_of: str = Query(min_length=1, max_length=64),
    subject_id: str | None = Query(default=None, max_length=128),
    object_id: str | None = Query(default=None, max_length=128),
    predicate: str | None = Query(default=None, max_length=128),
    min_confidence: float = Query(default=0.0, ge=0.0, le=1.0),
    respect_known_at: bool = Query(default=True),
) -> dict[str, Any]:
    """按 PIT ``as_of`` 时点查询有效的实体关系历史图谱（在只读回退期间仍保持读取连续性）。"""
    platform = _platform(request)
    read_check = platform.cutover.fallback.check_operation("knowledge", "read")
    if not read_check["allowed"]:
        raise PlatformV3Error(
            "knowledge 模块已暂停读取",
            code=read_check["error_code"],
            status=503,
        )
    edges = platform.knowledge.graph.query_as_of(
        as_of,
        subject_id=subject_id,
        object_id=object_id,
        predicate=predicate,
        min_confidence=min_confidence,
        respect_known_at=respect_known_at,
    )
    return {
        "as_of": as_of,
        "count": len(edges),
        "edges": edges,
        "read_only_fallback": bool(read_check.get("read_only_notice")),
    }


class ForecastEvaluateRequest(_StrictModel):
    forecasts: list[dict[str, Any]] = Field(min_length=1, max_length=200)
    actuals: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    hit_tolerance_pct: float = Field(default=0.05, ge=0.0, le=10.0)
    independent_only: bool = False


@router.post("/knowledge/forecasts/evaluate")
def evaluate_report_forecasts(request: Request, body: ForecastEvaluateRequest) -> dict[str, Any]:
    """评估研报历史预测（目标价/EPS/营收/毛利率）与实际披露值的偏差、MAE/MAPE、命中率及归因。"""
    return _platform(request).knowledge.forecasts.evaluate(
        body.forecasts,
        body.actuals,
        hit_tolerance_pct=body.hit_tolerance_pct,
        independent_only=body.independent_only,
    )


class ScopedMemoryCreate(_StrictModel):
    scope: Literal["personal", "team"]
    owner_id: str = Field(min_length=1, max_length=128)
    team_id: str | None = Field(default=None, max_length=128)
    source_doc_id: str | None = Field(default=None, max_length=128)
    subject_id: str | None = Field(default=None, max_length=128)
    memory_type: str = Field(default="research_note", max_length=64)
    content: str = Field(min_length=1, max_length=8000)
    is_ephemeral: bool = False
    memory_id: str | None = Field(default=None, max_length=64)


@router.post("/knowledge/memories")
def store_scoped_memory(request: Request, body: ScopedMemoryCreate) -> dict[str, Any]:
    """写入分作用域长期研究记忆（个人/团队隔离；临时讨论禁止落库；需 X-Research-User-Action: ?1）。"""
    platform = _platform(request)
    platform.cutover.fallback.require_write_allowed("knowledge")
    return platform.knowledge.memory.store_memory(
        scope=body.scope,
        owner_id=body.owner_id,
        team_id=body.team_id,
        source_doc_id=body.source_doc_id,
        subject_id=body.subject_id,
        memory_type=body.memory_type,
        content=body.content,
        is_ephemeral=body.is_ephemeral,
        memory_id=body.memory_id,
    )


@router.get("/knowledge/memories")
def query_scoped_memories(
    request: Request,
    actor_id: str = Query(min_length=1, max_length=128),
    team_ids: str | None = Query(default=None, max_length=512),
    scope: str | None = Query(default=None, max_length=32),
    subject_id: str | None = Query(default=None, max_length=128),
    q: str | None = Query(default=None, max_length=256),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """按权限查询长期研究记忆（强制隔离个人/团队范围并排除已撤权用户或文档）。"""
    parsed_teams = [t.strip() for t in (team_ids or "").split(",") if t.strip()]
    items = _platform(request).knowledge.memory.query_memories(
        actor_id=actor_id,
        team_ids=parsed_teams,
        scope=scope,
        subject_id=subject_id,
        q=q,
        limit=limit,
    )
    return {"count": len(items), "items": items}


class MemoryRevokeRequest(_StrictModel):
    target_type: Literal["user", "doc", "memory"]
    target_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(default="access_revoked", max_length=256)


@router.post("/knowledge/memories/revoke")
def revoke_scoped_memory(request: Request, body: MemoryRevokeRequest) -> dict[str, Any]:
    """撤销指定用户/文档/条目的长期记忆访问权并立即清除匹配记录。"""
    return _platform(request).knowledge.memory.revoke(
        target_type=body.target_type,
        target_id=body.target_id,
        reason=body.reason,
    )


# ---------------------------------------------------------------------------
# 2. R25.5 Capabilities Depth
# ---------------------------------------------------------------------------


@router.get("/capabilities/industry-map")
def get_industry_coverage_map(
    request: Request,
    taxonomy: str | None = Query(default=None, max_length=32),
    min_level: str | None = Query(default=None, max_length=8),
) -> dict[str, Any]:
    """获取 L0-L4 全行业研究能力覆盖地图、覆盖率指标与按优先级排序的缺口清单。"""
    return _platform(request).capabilities.industry_map.get_map(
        taxonomy=taxonomy, min_level=min_level
    )


class IndustryCoverageUpsert(_StrictModel):
    industry_id: str = Field(min_length=1, max_length=96)
    name: str = Field(min_length=1, max_length=128)
    taxonomy: Literal["SW", "GICS", "CUSTOM"] = "SW"
    gics_equivalent: str | None = Field(default=None, max_length=128)
    level: Literal["L0", "L1", "L2", "L3", "L4"] = "L0"
    target_level: Literal["L0", "L1", "L2", "L3", "L4"] = "L3"
    strategic_weight: float = Field(default=0.5, ge=0.0, le=2.0)
    upstream: list[str] = Field(default_factory=list, max_length=32)
    downstream: list[str] = Field(default_factory=list, max_length=32)
    data_coverage: list[str] = Field(default_factory=list, max_length=64)
    method_coverage: list[str] = Field(default_factory=list, max_length=64)
    validation_status: str = Field(default="unvalidated", max_length=64)
    missing_data: list[str] = Field(default_factory=list, max_length=64)
    missing_methods: list[str] = Field(default_factory=list, max_length=64)
    missing_validation: list[str] = Field(default_factory=list, max_length=64)


@router.post("/capabilities/industry-map/upsert")
def upsert_industry_coverage(request: Request, body: IndustryCoverageUpsert) -> dict[str, Any]:
    """登记或更新单个行业的 L0-L4 研究能力覆盖项。"""
    platform = _platform(request)
    platform.cutover.fallback.require_write_allowed("capabilities")
    return platform.capabilities.industry_map.upsert_industry(body.model_dump())


class FrameworkResolveRequest(_StrictModel):
    base_framework: dict[str, Any]
    industry_override: dict[str, Any] | None = None
    company_adaptation: dict[str, Any] | None = None
    segment_adaptations: list[dict[str, Any]] | None = None


@router.post("/capabilities/frameworks/resolve")
def resolve_framework_inheritance(
    request: Request, body: FrameworkResolveRequest
) -> dict[str, Any]:
    """解析通用框架 -> 行业覆盖 -> 分部/公司适配，完整披露继承、替换、排除、并列与冲突。"""
    return _platform(request).capabilities.inheritance.resolve(
        base_framework=body.base_framework,
        industry_override=body.industry_override,
        company_adaptation=body.company_adaptation,
        segment_adaptations=body.segment_adaptations,
    )


class SkillOnboardRequest(_StrictModel):
    skill_dir: str = Field(min_length=1, max_length=512)
    allowed_root: str | None = Field(default=None, max_length=512)


@router.post("/capabilities/skills/onboard")
def onboard_local_skill(request: Request, body: SkillOnboardRequest) -> dict[str, Any]:
    """校验本地 Skill 目录（frontmatter、资产上限、路径穿越拦截、敏感凭据扫描与权限声明）。"""
    platform = _platform(request)
    root_guard = (
        Path(body.allowed_root) if body.allowed_root else request.app.state.research.store.root
    )
    return platform.capabilities.onboarding.evaluate_directory(
        body.skill_dir, allowed_root=root_guard
    )


# ---------------------------------------------------------------------------
# 3. R26.5 Unified Scheduler Plane & Multi-Device Capability Router
# ---------------------------------------------------------------------------


@router.get("/scheduler/nodes")
def list_scheduler_nodes(
    request: Request,
    as_of: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    """查看多设备调度平面已登记宿主节点及其心跳鲜活度与负载。"""
    nodes = _platform(request).scheduler.list_nodes(as_of=as_of)
    return {"count": len(nodes), "nodes": nodes}


class NodeRegisterRequest(_StrictModel):
    node_id: str = Field(min_length=1, max_length=96)
    host_type: Literal["macos_mini", "windows_workstation", "linux_worker", "docker_worker"]
    capabilities: list[str] = Field(default_factory=list, max_length=64)
    status: Literal["online", "offline", "draining"] = "online"
    heartbeat_at: str | None = Field(default=None, max_length=64)
    heartbeat_ttl_seconds: int = Field(default=120, ge=1, le=86400)
    current_load: float = Field(default=0.0, ge=0.0, le=1.0)
    max_concurrency: int = Field(default=4, ge=1, le=256)
    active_tasks: int = Field(default=0, ge=0, le=256)
    allowed_data_scopes: list[str] = Field(default_factory=list, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


@router.post("/scheduler/nodes")
def register_scheduler_node(request: Request, body: NodeRegisterRequest) -> dict[str, Any]:
    """登记或续约宿主节点及其能力标签（受 scheduler 只读回退开关约束）。"""
    platform = _platform(request)
    platform.cutover.fallback.require_write_allowed("scheduler")
    return platform.scheduler.register_node(**body.model_dump())


class RouteTaskRequest(_StrictModel):
    task_id: str = Field(min_length=1, max_length=96)
    task_type: str = Field(min_length=1, max_length=96)
    required_capabilities: list[str] = Field(min_length=1, max_length=32)
    priority: Literal["P0", "P1", "P2", "P3", "P4", "P5"] = "P3"
    preferred_host_type: (
        Literal["macos_mini", "windows_workstation", "linux_worker", "docker_worker"] | None
    ) = None
    required_data_scope: str | None = Field(default=None, max_length=96)
    as_of: str | None = Field(default=None, max_length=64)
    record_audit: bool = True


@router.post("/scheduler/route")
def route_scheduler_task(request: Request, body: RouteTaskRequest) -> dict[str, Any]:
    """按能力与心跳路由任务；当所需专属平台能力离线时严格 fail-closed 返回 host_capability_unavailable。"""
    return _platform(request).scheduler.route_task(**body.model_dump())


# ---------------------------------------------------------------------------
# 4. R32 Isolated Shadow Comparison, Cutover Handover & Read-Only Fallback
# ---------------------------------------------------------------------------


class ShadowCompareRequest(_StrictModel):
    case_id: str = Field(min_length=1, max_length=128)
    inputs: Any = Field(default_factory=dict)
    legacy_output: Any
    candidate_output: Any
    abs_tol: float = Field(default=1e-6, ge=0.0)
    rel_tol: float = Field(default=1e-4, ge=0.0)
    expected_diff_reasons: dict[str, dict[str, str]] = Field(default_factory=dict)
    legacy_latency_ms: float = Field(default=0.0, ge=0.0)
    candidate_latency_ms: float = Field(default=0.0, ge=0.0)


@router.post("/cutover/shadow-compare")
def run_shadow_compare(request: Request, body: ShadowCompareRequest) -> dict[str, Any]:
    """执行隔离只读影子对照，输出字段级差异、数值容差校验、延迟差与通过门禁结论。"""
    return _platform(request).cutover.shadow.compare_outputs(**body.model_dump())


class HandoverUpsertRequest(_StrictModel):
    handover_id: str | None = Field(default=None, max_length=96)
    module_id: str = Field(min_length=1, max_length=96)
    candidate_version: str = Field(min_length=1, max_length=96)
    rollback_anchor: str = Field(max_length=128)
    parity_threshold: float = Field(default=0.99, ge=0.0, le=1.0)
    observed_parity_score: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_links: list[str] = Field(default_factory=list, max_length=64)
    checklist_items: list[dict[str, Any]] = Field(default_factory=list, max_length=64)
    in_flight_tasks: list[dict[str, Any]] = Field(default_factory=list, max_length=64)


@router.post("/cutover/handovers")
def upsert_cutover_handover(request: Request, body: HandoverUpsertRequest) -> dict[str, Any]:
    """登记或更新模块切换交接清单与就绪门禁状态。"""
    return _platform(request).cutover.handovers.upsert_handover(**body.model_dump())


@router.get("/cutover/handovers/{handover_id}")
def get_cutover_handover(request: Request, handover_id: str) -> dict[str, Any]:
    """读取切换交接清单的就绪检查与签字记录。"""
    return _platform(request).cutover.handovers.get_handover(handover_id)


class HandoverSignoffRequest(_StrictModel):
    operator_id: str = Field(min_length=1, max_length=96)
    note: str = Field(default="", max_length=512)
    complete_cutover: bool = True


@router.post("/cutover/handovers/{handover_id}/signoff")
def signoff_cutover_handover(
    request: Request, handover_id: str, body: HandoverSignoffRequest
) -> dict[str, Any]:
    """操作人显式签字放行切换；未满足就绪门禁或存在未知外部回执时返回 409。"""
    return _platform(request).cutover.handovers.sign_off(
        handover_id,
        operator_id=body.operator_id,
        note=body.note,
        complete_cutover=body.complete_cutover,
    )


@router.get("/cutover/fallback/{module_id}")
def get_module_fallback(request: Request, module_id: str) -> dict[str, Any]:
    """查询指定模块的当前运行模式（active / read_only_fallback / paused）与审计轨迹。"""
    return _platform(request).cutover.fallback.get_mode(module_id)


class FallbackModeRequest(_StrictModel):
    mode: Literal["active", "read_only_fallback", "paused"]
    actor: str = Field(min_length=1, max_length=96)
    reason: str = Field(min_length=1, max_length=512)
    incident_id: str | None = Field(default=None, max_length=96)


@router.post("/cutover/fallback/{module_id}")
def set_module_fallback(
    request: Request, module_id: str, body: FallbackModeRequest
) -> dict[str, Any]:
    """切换单个模块的运行模式（read_only_fallback 立即阻断写入并保全历史只读连续性）。"""
    return _platform(request).cutover.fallback.set_mode(
        module_id,
        body.mode,
        actor=body.actor,
        reason=body.reason,
        incident_id=body.incident_id,
    )


__all__ = ["router"]
