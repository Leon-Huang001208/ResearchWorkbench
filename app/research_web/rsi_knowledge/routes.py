"""FastAPI router for RSI Pillar 5: Knowledge Graph, Tiered Report Intake, Lineage & Obsidian Sync."""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import graph_engine, intake_pipeline, lineage, obsidian_sync

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/rsi-knowledge", tags=["rsi-knowledge"])

ReportId = Annotated[str, Path(description="研报编号")]
NodeId = Annotated[str, Path(description="知识节点编号（研报或方法）")]
MergeId = Annotated[str, Path(description="实体合并审计编号")]


def _resolve_store_owner(request: Request, response: Response) -> tuple[Any, str]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "knowledge_identity_required", 403) from exc
    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_knowledge_identity_required")
        raise StoreError("无法核实当前账号", "knowledge_identity_required", 403)
    return request.app.state.research.store, owner


class ReportIngestBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=320)
    category: Literal[
        "macro",
        "strategy",
        "industry",
        "equity",
        "quant",
        "fixed_income",
        "fund",
        "commodity",
        "overseas",
    ]
    author: str = Field(default="", max_length=160)
    institution: str = Field(default="", max_length=160)
    published_date: str = Field(default="", max_length=32)
    abstract: str = Field(default="", max_length=8000)
    full_text: str = Field(default="", max_length=200000)
    full_text_available: bool | None = None
    tier: Literal["L0_indexed", "L1_extracted", "L2_reproduced", "L3_tracked"] = "L0_indexed"
    exploration_budget: (
        Literal["priority_core", "standard", "low_budget_scan", "deferred"] | None
    ) = None
    source_ref: str = Field(default="", max_length=500)
    cited_origin_ref: str = Field(default="", max_length=500)
    cited_origin_report_id: str | None = Field(default=None, max_length=128)
    supersedes_report_id: str | None = Field(default=None, max_length=128)


class ReportPromoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target_tier: Literal["L0_indexed", "L1_extracted", "L2_reproduced", "L3_tracked"]
    claims: list[str] | None = None
    formulas: list[str] | None = None
    methods: list[str] | None = None
    evidence_anchors: list[str] | None = None
    full_text: str | None = Field(default=None, max_length=200000)
    note: str = Field(default="", max_length=1000)


class MethodRegisterBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=240)
    method_type: Literal[
        "factor", "strategy", "valuation", "macro_model", "risk_rule", "signal"
    ] = "factor"
    summary: str = Field(default="", max_length=4000)
    formula: str = Field(default="", max_length=4000)
    parameters: dict[str, Any] | None = None
    source_report_id: str | None = Field(default=None, max_length=128)
    validity_status: Literal[
        "unverified", "reproduced", "approved", "needs_revalidation", "invalidated", "deprecated"
    ] = "unverified"
    approval_status: Literal["pending", "approved", "rejected", "revoked"] = "pending"
    evidence_level: str = Field(default="statistical", max_length=64)


class LineageLinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_node_id: str = Field(min_length=1, max_length=128)
    target_node_id: str = Field(min_length=1, max_length=128)
    source_node_type: Literal["report", "method"] | None = None
    target_node_type: Literal["report", "method"] | None = None
    relation_type: Literal[
        "origin",
        "secondary_cite",
        "equivalent_reuse",
        "variant",
        "cross_market_migration",
        "independent_verification",
        "counter_evidence",
    ]
    evidence_anchor: str = Field(default="", max_length=500)
    note: str = Field(default="", max_length=1000)
    validity_inherited: bool = False


class InvalidateNodeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=2000)
    severity: Literal["minor", "major", "critical", "invalidation"] = "major"


class AliasSpecBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    alias_name: str = Field(min_length=1, max_length=160)
    valid_from: str = Field(min_length=4, max_length=32)
    valid_to: str | None = Field(default=None, max_length=32)
    source_ref: str = Field(default="", max_length=256)


class EntityCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    entity_type: Literal[
        "company", "group", "security", "industry", "product", "macro_indicator", "method"
    ]
    canonical_name: str = Field(min_length=1, max_length=200)
    ticker_or_code: str = Field(default="", max_length=64)
    description: str = Field(default="", max_length=2000)
    metadata: dict[str, Any] | None = None
    aliases: list[AliasSpecBody] | None = None


class EntityMergeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_entity_id: str = Field(min_length=1, max_length=128)
    target_entity_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=1000)


class EdgeCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_entity_id: str = Field(min_length=1, max_length=128)
    target_entity_id: str = Field(min_length=1, max_length=128)
    relation_type: Literal[
        "supplies",
        "customer_of",
        "competes_with",
        "macro_drives",
        "cost_input",
        "depends_on",
        "contradicts",
    ]
    direction: Literal["+1", "-1", "mixed"]
    exposure_ratio: float | None = None
    lag_days: int = Field(default=0, ge=0, le=3650)
    offset_factors: list[str] | None = None
    evidence_level: Literal["fact", "statistical", "mechanism_hypothesis", "conditional_causal"] = (
        "fact"
    )
    source_ref: str = Field(default="", max_length=500)
    valid_from: str | None = Field(default=None, max_length=32)
    valid_to: str | None = Field(default=None, max_length=32)
    conflict_status: Literal["none", "detected", "under_review", "resolved"] | None = None
    note: str = Field(default="", max_length=1000)

    @field_validator("exposure_ratio", "lag_days", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class PropagateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    start_entity_id: str = Field(min_length=1, max_length=128)
    shock_direction: Literal["+1", "-1"] = "+1"
    shock_magnitude: float = Field(default=1.0, gt=0.0, le=1e6)
    max_hops: int = Field(default=3, ge=1, le=6)
    as_of: str | None = Field(default=None, max_length=32)

    @field_validator("shock_magnitude", "max_hops", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class ObsidianAnnotationBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target_id: str = Field(min_length=1, max_length=128)
    markdown_note: str = Field(min_length=1, max_length=20000)
    author: str = Field(default="", max_length=128)


def _map_domain_error(exc: Exception) -> StoreError:
    if isinstance(exc, KeyError):
        return StoreError(str(exc.args[0] if exc.args else exc), "knowledge_not_found", 404)
    if isinstance(exc, ValueError):
        return StoreError(str(exc), "knowledge_invalid_request", 400)
    raise exc


@router.get("/overview")
def get_overview(request: Request, response: Response) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    reports_data = intake_pipeline.list_reports(store, owner=owner, limit=500)
    methods_data = lineage.list_methods(store, owner=owner, limit=500)
    graph_data = graph_engine.get_graph(store, owner=owner)
    annotations_data = obsidian_sync.list_obsidian_annotations(
        store, owner=owner, queue_status="candidate_review", limit=200
    )

    needs_revalidation_reports = [
        r for r in reports_data["items"] if r["status"] in ("needs_revalidation", "invalidated")
    ]
    needs_revalidation_methods = [
        m
        for m in methods_data["items"]
        if m["validity_status"] in ("needs_revalidation", "invalidated")
    ]
    return {
        "owner": owner,
        "counts": {
            "reports": len(reports_data["items"]),
            "methods": len(methods_data["items"]),
            "entities": len(graph_data["entities"]),
            "edges": len(graph_data["edges"]),
            "needs_revalidation": len(needs_revalidation_reports) + len(needs_revalidation_methods),
            "conflicts": len(graph_data["conflicts"]),
            "candidate_annotations": len(annotations_data["items"]),
        },
        "tier_counts": reports_data["tier_counts"],
        "category_counts": reports_data["category_counts"],
        "needs_revalidation_queue": {
            "reports": needs_revalidation_reports,
            "methods": needs_revalidation_methods,
        },
        "conflict_queue": graph_data["conflicts"],
        "candidate_review_annotations": annotations_data["items"],
    }


@router.get("/reports")
def list_reports_route(
    request: Request,
    response: Response,
    category: Annotated[str | None, Query(max_length=32)] = None,
    tier: Annotated[str | None, Query(max_length=32)] = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
    dedup_status: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return intake_pipeline.list_reports(
            store,
            owner=owner,
            category=category,
            tier=tier,
            status=status,
            dedup_status=dedup_status,
            limit=limit,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/reports", status_code=201)
def ingest_report_route(
    request: Request,
    response: Response,
    body: ReportIngestBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return intake_pipeline.ingest_report(
            store,
            owner=owner,
            title=body.title,
            category=body.category,
            author=body.author,
            institution=body.institution,
            published_date=body.published_date,
            abstract=body.abstract,
            full_text=body.full_text,
            full_text_available=body.full_text_available,
            tier=body.tier,
            exploration_budget=body.exploration_budget,
            source_ref=body.source_ref,
            cited_origin_ref=body.cited_origin_ref,
            cited_origin_report_id=body.cited_origin_report_id,
            supersedes_report_id=body.supersedes_report_id,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/reports/{report_id}/promote")
def promote_report_route(
    request: Request,
    response: Response,
    report_id: ReportId,
    body: ReportPromoteBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return intake_pipeline.promote_report_tier(
            store,
            owner=owner,
            report_id=report_id,
            target_tier=body.target_tier,
            claims=body.claims,
            formulas=body.formulas,
            methods=body.methods,
            evidence_anchors=body.evidence_anchors,
            full_text=body.full_text,
            note=body.note,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.get("/lineage/methods")
def list_methods_route(
    request: Request,
    response: Response,
    validity_status: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return lineage.list_methods(
            store, owner=owner, validity_status=validity_status, limit=limit
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/lineage/methods", status_code=201)
def register_method_route(
    request: Request,
    response: Response,
    body: MethodRegisterBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return lineage.register_method(
            store,
            owner=owner,
            name=body.name,
            method_type=body.method_type,
            summary=body.summary,
            formula=body.formula,
            parameters=body.parameters,
            source_report_id=body.source_report_id,
            validity_status=body.validity_status,
            approval_status=body.approval_status,
            evidence_level=body.evidence_level,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/lineage/links", status_code=201)
def create_lineage_link_route(
    request: Request,
    response: Response,
    body: LineageLinkBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return lineage.create_lineage_link(
            store,
            owner=owner,
            source_node_id=body.source_node_id,
            target_node_id=body.target_node_id,
            relation_type=body.relation_type,
            source_node_type=body.source_node_type,
            target_node_type=body.target_node_type,
            evidence_anchor=body.evidence_anchor,
            note=body.note,
            validity_inherited=body.validity_inherited,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.get("/lineage/{node_id}")
def get_lineage_route(
    request: Request,
    response: Response,
    node_id: NodeId,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return lineage.get_lineage(store, owner=owner, node_id=node_id)
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/lineage/{node_id}/invalidate")
def invalidate_node_route(
    request: Request,
    response: Response,
    node_id: NodeId,
    body: InvalidateNodeBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return lineage.record_revision_or_invalidation(
            store,
            owner=owner,
            node_id=node_id,
            reason=body.reason,
            severity=body.severity,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.get("/graph")
def get_graph_route(
    request: Request,
    response: Response,
    include_merged: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    return graph_engine.get_graph(store, owner=owner, include_merged=include_merged)


@router.post("/graph/entities", status_code=201)
def create_entity_route(
    request: Request,
    response: Response,
    body: EntityCreateBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        aliases_payload = [a.model_dump() for a in body.aliases] if body.aliases else None
        return graph_engine.create_entity(
            store,
            owner=owner,
            entity_type=body.entity_type,
            canonical_name=body.canonical_name,
            ticker_or_code=body.ticker_or_code,
            description=body.description,
            metadata=body.metadata,
            aliases=aliases_payload,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/graph/entities/merge", status_code=201)
def merge_entities_route(
    request: Request,
    response: Response,
    body: EntityMergeBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return graph_engine.merge_entities(
            store,
            owner=owner,
            source_entity_id=body.source_entity_id,
            target_entity_id=body.target_entity_id,
            reason=body.reason,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/graph/merges/{merge_id}/revert")
def revert_merge_route(
    request: Request,
    response: Response,
    merge_id: MergeId,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return graph_engine.revert_entity_merge(store, owner=owner, merge_id=merge_id)
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/graph/edges", status_code=201)
def create_edge_route(
    request: Request,
    response: Response,
    body: EdgeCreateBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return graph_engine.create_edge(
            store,
            owner=owner,
            source_entity_id=body.source_entity_id,
            target_entity_id=body.target_entity_id,
            relation_type=body.relation_type,
            direction=body.direction,
            exposure_ratio=body.exposure_ratio,
            lag_days=body.lag_days,
            offset_factors=body.offset_factors,
            evidence_level=body.evidence_level,
            source_ref=body.source_ref,
            valid_from=body.valid_from,
            valid_to=body.valid_to,
            conflict_status=body.conflict_status,
            note=body.note,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.post("/graph/propagate")
def propagate_route(
    request: Request,
    response: Response,
    body: PropagateBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return graph_engine.simulate_propagation(
            store,
            owner=owner,
            start_entity_id=body.start_entity_id,
            shock_direction=body.shock_direction,
            shock_magnitude=body.shock_magnitude,
            max_hops=body.max_hops,
            as_of=body.as_of,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc


@router.get("/obsidian/export")
def obsidian_export_route(
    request: Request,
    response: Response,
    as_of: Annotated[str | None, Query(max_length=32)] = None,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    return obsidian_sync.export_obsidian_vault_bundle(store, owner=owner, as_of=as_of)


@router.get("/obsidian/annotations")
def list_obsidian_annotations_route(
    request: Request,
    response: Response,
    queue_status: Annotated[str | None, Query(max_length=32)] = None,
    target_id: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    return obsidian_sync.list_obsidian_annotations(
        store, owner=owner, queue_status=queue_status, target_id=target_id, limit=limit
    )


@router.post("/obsidian/annotations", status_code=201)
def import_obsidian_annotation_route(
    request: Request,
    response: Response,
    body: ObsidianAnnotationBody,
) -> dict[str, Any]:
    store, owner = _resolve_store_owner(request, response)
    try:
        return obsidian_sync.import_obsidian_annotation(
            store,
            owner=owner,
            target_id=body.target_id,
            markdown_note=body.markdown_note,
            author=body.author or owner,
        )
    except (KeyError, ValueError) as exc:
        raise _map_domain_error(exc) from exc
