"""Live FastAPI routes wiring all 7 Wave 5 platform engines into Research Web.

Endpoints mounted under ``/api/research/platform/*``:
1. FinOps: ``GET /finops/summary``, ``POST /finops/route`` (``ai_finops``)
2. Product Analytics: ``POST /analytics/event``, ``GET /analytics/funnel`` (``product_analytics``)
3. Decision Attribution BI: ``POST /attribution/evaluate`` (``decision_attribution``)
4. AI-Native Copilot: ``POST /copilot/parse``, ``POST /copilot/compare``, ``POST /copilot/recall``
   (``ai_native_copilot``)
5. Domain Event Bus: ``GET /events/stats`` (``domain_events`` + live subscriber hooks)
6. Task Backpressure: ``GET /backpressure/status`` + 503 ``Retry-After`` helper
   (``task_backpressure``)
7. Outbound LLM Privacy Guard: ``POST /privacy/redact-preview`` + global guard on ``app.state``
   (``llm_privacy_guard``)
"""

from __future__ import annotations

import os
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.observability import get_logger

from .ai_finops import (
    DEFAULT_TIER_PROFILES,
    ModelTier,
    ModelTierRouter,
    SemanticResponseCache,
)
from .ai_native_copilot import (
    build_multidoc_comparison_matrix,
    parse_nl_automation_draft,
    recall_research_memory,
)
from .decision_attribution import evaluate_decision_outcomes
from .domain_events import KNOWN_DOMAIN_EVENTS, DomainEvent, DomainEventBus
from .llm_privacy_guard import LlmPrivacyGuard, RedactionReport
from .product_analytics import LocalProductAnalytics
from .runtime_telemetry import RuntimeTelemetry, get_runtime_telemetry
from .task_backpressure import (
    BackpressureRegistry,
    BackpressureRejectedError,
    backpressure_error_payload,
    retry_after_header_value,
)

log = get_logger(__name__)

router = APIRouter(prefix="/api/research/platform", tags=["platform"])


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# ---------------------------------------------------------------------------
# App-state lifecycle & live cross-engine subscriber hooks
# ---------------------------------------------------------------------------


class _LiveHookRegistry:
    """Thread-safe counter and handle registry for built-in DomainEventBus hooks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.subscription_ids: list[str] = []
        self.hook_names: list[str] = []
        self.events_by_type: dict[str, int] = {}
        self.cache_invalidations: int = 0
        self.analytics_exports_recorded: int = 0
        self.last_event_at: str | None = None

    def record_observed(self, event: DomainEvent) -> None:
        with self._lock:
            self.events_by_type[event.event_type] = self.events_by_type.get(event.event_type, 0) + 1
            self.last_event_at = event.occurred_at

    def record_cache_invalidation(self, removed: int) -> None:
        if removed > 0:
            with self._lock:
                self.cache_invalidations += removed

    def record_analytics_export(self) -> None:
        with self._lock:
            self.analytics_exports_recorded += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "installed_hooks": list(self.hook_names),
                "subscription_count": len(self.subscription_ids),
                "events_observed_by_type": dict(sorted(self.events_by_type.items())),
                "cache_invalidations_triggered": self.cache_invalidations,
                "analytics_exports_recorded": self.analytics_exports_recorded,
                "last_event_at": self.last_event_at,
            }


def init_wave6_platform_state(app: FastAPI) -> None:
    """Attach isolated per-app Wave 5 engine instances and wire live domain-event hooks."""
    cache = SemanticResponseCache()
    tier_router = ModelTierRouter()
    bus = DomainEventBus()
    backpressure = BackpressureRegistry()
    privacy_guard = LlmPrivacyGuard()
    hooks = _LiveHookRegistry()

    app.state.finops_cache = cache
    app.state.finops_router = tier_router
    app.state.domain_event_bus = bus
    app.state.domain_event_hooks = hooks
    app.state.backpressure_registry = backpressure
    app.state.llm_privacy_guard = privacy_guard
    app.state.product_analytics = None
    app.state._product_analytics_lock = threading.Lock()

    def _on_any_event(event: DomainEvent) -> None:
        hooks.record_observed(event)
        log.debug(
            "platform_domain_event_observed",
            event_type=event.event_type,
            event_id=event.event_id,
            source=event.source,
        )

    def _on_lake_sync_completed(event: DomainEvent) -> None:
        symbol = event.payload.get("symbol")
        if isinstance(symbol, str) and symbol.strip():
            removed = cache.invalidate(symbol=symbol.strip())
            hooks.record_cache_invalidation(removed)
        elif event.payload.get("invalidate_all") is True:
            removed = cache.invalidate()
            hooks.record_cache_invalidation(removed)

    def _on_report_published(event: DomainEvent) -> None:
        analytics: LocalProductAnalytics | None = getattr(app.state, "product_analytics", None)
        if analytics is None:
            return
        try:
            analytics.record_event(
                "export_report",
                session_id=str(event.payload.get("session_id") or "") or None,
                metadata={
                    "source": event.source,
                    "event_type": event.event_type,
                },
            )
            hooks.record_analytics_export()
        except Exception as exc:  # noqa: BLE001 - subscriber fault isolation
            log.warning(
                "platform_report_analytics_hook_failed",
                error_type=type(exc).__name__,
            )

    for topic, fn, name in (
        ("*", _on_any_event, "platform_audit_observer"),
        ("lake.sync.completed", _on_lake_sync_completed, "finops_cache_invalidation"),
        ("report.published", _on_report_published, "analytics_report_published"),
    ):
        handle = bus.subscribe(topic, fn, name=name)
        hooks.subscription_ids.append(handle.subscription_id)
        hooks.hook_names.append(name)


def close_wave6_platform_state(app: FastAPI) -> None:
    """Close persistent Wave 6 platform handles cleanly during app shutdown."""
    analytics: LocalProductAnalytics | None = getattr(app.state, "product_analytics", None)
    if analytics is not None:
        try:
            analytics.close()
        except Exception as exc:  # noqa: BLE001 - best-effort shutdown cleanup
            log.warning("product_analytics_close_failed", error_type=type(exc).__name__)
        app.state.product_analytics = None


def _telemetry(request: Request) -> RuntimeTelemetry:
    active = getattr(request.app.state, "runtime_telemetry", None)
    return active if isinstance(active, RuntimeTelemetry) else get_runtime_telemetry()


def _finops_cache(request: Request) -> SemanticResponseCache:
    cache = getattr(request.app.state, "finops_cache", None)
    if not isinstance(cache, SemanticResponseCache):
        cache = SemanticResponseCache()
        request.app.state.finops_cache = cache
    return cache


def _finops_router(request: Request) -> ModelTierRouter:
    tier_router = getattr(request.app.state, "finops_router", None)
    if not isinstance(tier_router, ModelTierRouter):
        tier_router = ModelTierRouter()
        request.app.state.finops_router = tier_router
    return tier_router


def _domain_bus(request: Request) -> DomainEventBus:
    bus = getattr(request.app.state, "domain_event_bus", None)
    if not isinstance(bus, DomainEventBus):
        bus = DomainEventBus()
        request.app.state.domain_event_bus = bus
    return bus


def _backpressure(request: Request) -> BackpressureRegistry:
    reg = getattr(request.app.state, "backpressure_registry", None)
    if not isinstance(reg, BackpressureRegistry):
        reg = BackpressureRegistry()
        request.app.state.backpressure_registry = reg
    return reg


def _privacy_guard(request: Request) -> LlmPrivacyGuard:
    guard = getattr(request.app.state, "llm_privacy_guard", None)
    if not isinstance(guard, LlmPrivacyGuard):
        guard = LlmPrivacyGuard()
        request.app.state.llm_privacy_guard = guard
    return guard


def _product_analytics(request: Request) -> LocalProductAnalytics:
    existing: LocalProductAnalytics | None = getattr(request.app.state, "product_analytics", None)
    if existing is not None:
        return existing
    lock = getattr(request.app.state, "_product_analytics_lock", None)
    if lock is None:
        lock = threading.Lock()
        request.app.state._product_analytics_lock = lock
    with lock:
        existing = getattr(request.app.state, "product_analytics", None)
        if existing is not None:
            return existing
        research = getattr(request.app.state, "research", None)
        store_root = getattr(getattr(research, "store", None), "root", None)
        if store_root is not None:
            analytics_dir = Path(store_root) / "analytics"
        else:
            data_home = Path(
                os.environ.get(
                    "RESEARCH_DATA_HOME",
                    str(Path.home() / ".research-workbench" / "research-web"),
                )
            )
            analytics_dir = data_home / "analytics"
        created = LocalProductAnalytics(analytics_dir)
        request.app.state.product_analytics = created
        return created


def backpressure_503_response(exc: BackpressureRejectedError) -> JSONResponse:
    """Build a live HTTP 503 JSONResponse with RFC ``Retry-After`` header for backpressure."""
    return JSONResponse(
        backpressure_error_payload(exc),
        status_code=503,
        headers={"Retry-After": retry_after_header_value(exc)},
    )


def _validation_error_response(code: str, exc: Exception) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": str(exc)}},
        status_code=422,
    )


# ---------------------------------------------------------------------------
# 1. AI FinOps routes (semantic cache + model tier router + budget guardrail)
# ---------------------------------------------------------------------------


@router.get("/finops/summary")
def finops_summary(
    request: Request,
    workspace_id: str | None = Query(default=None, max_length=128),
) -> dict[str, Any]:
    """Return live semantic cache stats, LLM cost ledger rollup, model tier specs, and budget status."""
    cache = _finops_cache(request)
    tier_router = _finops_router(request)
    ledger = _telemetry(request).llm_ledger
    target_ws = workspace_id.strip() if workspace_id and workspace_id.strip() else "research"
    budget_check = ledger.check_budget(target_ws)
    tiers_out = {
        tier: {
            "tier": spec.tier,
            "model_id": spec.model_id,
            "provider": spec.provider,
            "max_context_tokens": spec.max_context_tokens,
            "prompt_usd_per_1m": spec.prompt_usd_per_1m,
            "completion_usd_per_1m": spec.completion_usd_per_1m,
            "supports_tools": spec.supports_tools,
            "description": spec.description,
        }
        for tier in DEFAULT_TIER_PROFILES
        for spec in (tier_router.profile_for(tier),)
    }
    return {
        "semantic_cache": cache.stats(),
        "ledger": ledger.workspace_rollup(workspace_id if workspace_id else None),
        "budget_guardrail": asdict(budget_check),
        "tiers": tiers_out,
    }


class FinOpsRouteRequest(_StrictModel):
    task_kind: str = Field(min_length=1, max_length=64)
    context_chars: int = Field(default=0, ge=0, le=5_000_000)
    context_tokens: int | None = Field(default=None, ge=0, le=2_000_000)
    tool_depth: int = Field(default=0, ge=0, le=64)
    expected_completion_tokens: int = Field(default=800, ge=0, le=200_000)
    requires_reasoning: bool = False
    multi_doc_count: int = Field(default=1, ge=1, le=200)
    baseline_tier: ModelTier = "flagship"
    workspace_id: str | None = Field(default="research", max_length=128)
    workspace_budget_usd: float | None = Field(default=None, ge=0.0)
    symbol: str | None = Field(default=None, max_length=64)
    prompt: str | None = Field(default=None, max_length=100_000)
    context_digest: Any = None
    cache_value: Any = None
    cache_ttl_seconds: float | None = Field(default=None, gt=0.0, le=86400.0)
    record_usage: bool = False


@router.post("/finops/route")
def finops_route(request: Request, body: FinOpsRouteRequest) -> Any:
    """Route a task to fast/standard/flagship tier with budget guardrails and optional cache lookup."""
    cache = _finops_cache(request)
    tier_router = _finops_router(request)
    ledger = _telemetry(request).llm_ledger
    ws = body.workspace_id.strip() if body.workspace_id and body.workspace_id.strip() else None

    try:
        if body.workspace_budget_usd is not None and ws:
            ledger.set_workspace_budget(ws, body.workspace_budget_usd)

        decision = tier_router.route(
            body.task_kind,
            context_chars=body.context_chars,
            context_tokens=body.context_tokens,
            tool_depth=body.tool_depth,
            expected_completion_tokens=body.expected_completion_tokens,
            requires_reasoning=body.requires_reasoning,
            multi_doc_count=body.multi_doc_count,
            baseline_tier=body.baseline_tier,
            workspace_id=ws,
            ledger=ledger,
        )

        cache_info: dict[str, Any] = {
            "checked": False,
            "hit": False,
            "stored": False,
            "value": None,
            "estimated_usd_saved": 0.0,
        }
        cache_hit = False
        if body.prompt is not None and body.prompt.strip():
            lookup = cache.lookup(
                body.task_kind,
                body.symbol,
                body.prompt,
                body.context_digest,
            )
            cache_hit = lookup.hit
            cache_info["checked"] = True
            cache_info["hit"] = lookup.hit
            cache_info["value"] = lookup.value
            cache_info["estimated_usd_saved"] = lookup.estimated_usd_saved
            if not lookup.hit and body.cache_value is not None:
                cache.put(
                    body.task_kind,
                    body.symbol,
                    body.prompt,
                    body.cache_value,
                    body.context_digest,
                    ttl_seconds=body.cache_ttl_seconds,
                    estimated_cost_usd=decision.estimated_cost_usd,
                    model=decision.model_id,
                )
                cache_info["stored"] = True

        usage_recorded: dict[str, Any] | None = None
        if body.record_usage and ws:
            usage_recorded = tier_router.record_routed_usage(
                ledger,
                ws,
                decision,
                prompt_tokens=decision.estimated_prompt_tokens,
                completion_tokens=decision.expected_completion_tokens,
                cache_hit=cache_hit,
                request_id=getattr(request.state, "request_id", None),
            )

        budget_status = asdict(
            ledger.check_budget(
                ws or "research",
                additional_cost_usd=(
                    0.0 if (cache_hit or body.record_usage) else decision.estimated_cost_usd
                ),
            )
        )
    except ValueError as exc:
        return _validation_error_response("invalid_finops_route", exc)

    return {
        "decision": decision.to_dict(),
        "budget_status": budget_status,
        "cache": {**cache_info, "stats": cache.stats()},
        "usage_recorded": usage_recorded,
    }


# ---------------------------------------------------------------------------
# 2. Local Product Analytics routes (zero-PII local SQLite funnel)
# ---------------------------------------------------------------------------


class ProductAnalyticsEventRequest(_StrictModel):
    stage: str = Field(min_length=1, max_length=64)
    session_id: str | None = Field(default=None, max_length=128)
    query: str | None = Field(default=None, max_length=500)
    result_count: int | None = Field(default=None, ge=0)
    tool_name: str | None = Field(default=None, max_length=128)
    success: bool = True
    error_code: str | None = Field(default=None, max_length=128)
    duration_ms: float | None = Field(default=None, ge=0.0)
    metadata: dict[str, Any] | None = None
    timestamp_utc: str | None = Field(default=None, max_length=64)


@router.post("/analytics/event")
def record_product_analytics_event(request: Request, body: ProductAnalyticsEventRequest) -> Any:
    """Record one zero-PII local product analytics event into SQLite."""
    analytics = _product_analytics(request)
    try:
        record = analytics.record_event(
            body.stage,
            session_id=body.session_id,
            query=body.query,
            result_count=body.result_count,
            tool_name=body.tool_name,
            success=body.success,
            error_code=body.error_code,
            duration_ms=body.duration_ms,
            metadata=body.metadata,
            timestamp_utc=body.timestamp_utc,
        )
    except ValueError as exc:
        return _validation_error_response("invalid_analytics_event", exc)
    return {
        "ok": True,
        "privacy_mode": "local_only_no_pii",
        "event": record,
    }


@router.get("/analytics/funnel")
def get_product_analytics_funnel(
    request: Request,
    since_utc: str | None = Query(default=None, max_length=64),
    until_utc: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=10, ge=1, le=100),
) -> Any:
    """Return local-only conversion funnel, top zero-result queries, and top failed tools."""
    analytics = _product_analytics(request)
    try:
        funnel = analytics.funnel_summary(since_utc=since_utc, until_utc=until_utc)
        zero_results = analytics.top_zero_result_queries(limit=limit, since_utc=since_utc)
        failed_tools = analytics.top_failed_tools(limit=limit, since_utc=since_utc)
    except ValueError as exc:
        return _validation_error_response("invalid_analytics_window", exc)
    return {
        **funnel,
        "top_zero_result_queries": zero_results,
        "top_failed_tools": failed_tools,
    }


# ---------------------------------------------------------------------------
# 3. PIT Decision Attribution BI route (1W / 1M / 3M)
# ---------------------------------------------------------------------------


class DecisionAttributionRequest(_StrictModel):
    decisions: list[dict[str, Any]] = Field(min_length=1, max_length=500)
    price_series_by_symbol: dict[str, Any] = Field(default_factory=dict)
    benchmark_series: Any = None
    horizons: dict[str, int] | None = None
    as_of_date: str | None = Field(default=None, max_length=32)


@router.post("/attribution/evaluate")
def evaluate_attribution(request: Request, body: DecisionAttributionRequest) -> Any:
    """Evaluate strict PIT 1W/1M/3M forward outcomes and equity attribution."""
    try:
        return evaluate_decision_outcomes(
            body.decisions,
            body.price_series_by_symbol,
            body.benchmark_series,
            horizons=body.horizons,
            as_of_date=body.as_of_date,
        )
    except ValueError as exc:
        return _validation_error_response("invalid_attribution_request", exc)


# ---------------------------------------------------------------------------
# 4. AI-Native Copilot routes (NL automation draft + multi-doc matrix + memory recall)
# ---------------------------------------------------------------------------


class CopilotParseRequest(_StrictModel):
    prompt: str = Field(min_length=1, max_length=4000)
    symbol: str | None = Field(default=None, max_length=64)
    memory_cards: list[dict[str, Any]] | None = Field(default=None, max_length=200)
    current_facts: dict[str, Any] | None = None
    memory_limit: int = Field(default=5, ge=1, le=50)


@router.post("/copilot/parse")
def copilot_parse_automation(request: Request, body: CopilotParseRequest) -> Any:
    """Parse CN/EN natural language into a human-confirmable automation draft and optional memory recall."""
    try:
        plan = parse_nl_automation_draft(body.prompt)
        recall: dict[str, Any] | None = None
        if body.memory_cards is not None:
            inferred_symbol = body.symbol or (plan.symbols[0] if plan.symbols else None)
            recall = recall_research_memory(
                inferred_symbol,
                body.prompt,
                body.memory_cards,
                limit=body.memory_limit,
                current_facts=body.current_facts,
            )
    except ValueError as exc:
        return _validation_error_response("invalid_copilot_parse_request", exc)
    return {
        "draft": plan.to_dict(),
        "memory_recall": recall,
    }


class CopilotCompareRequest(_StrictModel):
    documents: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    metrics: list[str | dict[str, Any]] = Field(min_length=1, max_length=100)
    symbol: str | None = Field(default=None, max_length=64)
    query: str | None = Field(default=None, max_length=1000)
    memory_cards: list[dict[str, Any]] | None = Field(default=None, max_length=200)
    current_facts: dict[str, Any] | None = None
    memory_limit: int = Field(default=5, ge=1, le=50)


@router.post("/copilot/compare")
def copilot_compare_documents(request: Request, body: CopilotCompareRequest) -> Any:
    """Build multi-document metric comparison matrix with page-level citation provenance and optional memory recall."""
    try:
        matrix = build_multidoc_comparison_matrix(body.documents, body.metrics)
        recall: dict[str, Any] | None = None
        if body.memory_cards is not None:
            recall_query = body.query or " ".join(str(m) for m in matrix["metrics"])
            recall = recall_research_memory(
                body.symbol,
                recall_query,
                body.memory_cards,
                limit=body.memory_limit,
                current_facts=body.current_facts,
            )
    except ValueError as exc:
        return _validation_error_response("invalid_copilot_compare_request", exc)
    return {
        **matrix,
        "memory_recall": recall,
    }


class CopilotRecallRequest(_StrictModel):
    symbol: str | None = Field(default=None, max_length=64)
    query: str = Field(min_length=1, max_length=2000)
    memory_cards: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    current_facts: dict[str, Any] | None = None
    limit: int = Field(default=5, ge=1, le=50)


@router.post("/copilot/recall")
def copilot_recall_memory(request: Request, body: CopilotRecallRequest) -> dict[str, Any]:
    """Recall relevant research memory cards with assumption-drift and falsification alerts."""
    return recall_research_memory(
        body.symbol,
        body.query,
        body.memory_cards,
        limit=body.limit,
        current_facts=body.current_facts,
    )


# ---------------------------------------------------------------------------
# 5. Domain Event Bus stats + live subscriber hooks
# ---------------------------------------------------------------------------


@router.get("/events/stats")
def domain_events_stats(
    request: Request,
    event_type: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=20, ge=0, le=256),
) -> Any:
    """Return DomainEventBus telemetry snapshot, installed live hooks, and recent events."""
    bus = _domain_bus(request)
    hooks: _LiveHookRegistry | None = getattr(request.app.state, "domain_event_hooks", None)
    try:
        recent = [evt.to_dict() for evt in bus.recent_events(event_type=event_type, limit=limit)]
    except ValueError as exc:
        return _validation_error_response("invalid_event_type", exc)
    return {
        **bus.snapshot(),
        "known_event_types": sorted(KNOWN_DOMAIN_EVENTS),
        "live_hooks": hooks.snapshot() if hooks is not None else {"installed_hooks": []},
        "recent_events": recent,
    }


# ---------------------------------------------------------------------------
# 6. Task Backpressure live status
# ---------------------------------------------------------------------------


@router.get("/backpressure/status")
def backpressure_status(
    request: Request,
    lane: str | None = Query(default=None, max_length=64),
) -> Any:
    """Return live backpressure concurrency/queue utilization across all lanes or one specific lane."""
    registry = _backpressure(request)
    if lane is not None and lane.strip():
        target = lane.strip()
        try:
            gate_snap = registry.gate(target).snapshot()
        except KeyError:
            return JSONResponse(
                {
                    "error": {
                        "code": "unknown_backpressure_lane",
                        "message": f"未知限流通道: {target}",
                    }
                },
                status_code=404,
            )
        return {
            "lane": target,
            "status": gate_snap,
            "available_lanes": list(registry.lanes()),
            "http_rejection_status": 503,
        }
    return {
        **registry.snapshot(),
        "available_lanes": list(registry.lanes()),
        "http_rejection_status": 503,
    }


# ---------------------------------------------------------------------------
# 7. Outbound LLM Privacy Guard redact-preview + live audit counters
# ---------------------------------------------------------------------------


class PrivacyRedactPreviewRequest(_StrictModel):
    text: str | None = Field(default=None, max_length=200_000)
    payload: dict[str, Any] | list[Any] | None = None
    redact_amounts: bool = False
    redact_account_ids: bool = True

    @model_validator(mode="after")
    def require_text_or_payload(self) -> PrivacyRedactPreviewRequest:
        if self.text is None and self.payload is None:
            raise ValueError("must provide at least one of text or payload")
        return self


@router.post("/privacy/redact-preview")
def privacy_redact_preview(request: Request, body: PrivacyRedactPreviewRequest) -> dict[str, Any]:
    """Run live outbound LLM redaction preview and update zero-secret cumulative audit counters."""
    guard = _privacy_guard(request)
    redacted_text: str | None = None
    redacted_payload: Any = None
    merged_counts: dict[str, int] = {}
    orig_len = 0
    redacted_len = 0

    def _accumulate(rep: RedactionReport) -> None:
        nonlocal orig_len, redacted_len
        orig_len += rep.original_length
        redacted_len += rep.redacted_length
        for cat, cnt in rep.counts_by_category.items():
            merged_counts[cat] = merged_counts.get(cat, 0) + cnt

    if body.text is not None:
        redacted_text, text_report = guard.redact_text(
            body.text,
            redact_amounts=body.redact_amounts,
            redact_account_ids=body.redact_account_ids,
        )
        _accumulate(text_report)

    if body.payload is not None:
        redacted_payload, payload_report = guard.redact_mapping(
            body.payload,
            redact_amounts=body.redact_amounts,
            redact_account_ids=body.redact_account_ids,
        )
        _accumulate(payload_report)

    total = sum(merged_counts.values())
    combined_report = RedactionReport(
        redacted=total > 0,
        total_redactions=total,
        counts_by_category=dict(sorted(merged_counts.items())),
        categories=tuple(sorted(merged_counts.keys())),
        original_length=orig_len,
        redacted_length=redacted_len,
    )
    return {
        "redacted_text": redacted_text,
        "redacted_payload": redacted_payload,
        "report": combined_report.to_dict(),
        "audit_stats": guard.audit_stats(),
    }


__all__ = [
    "backpressure_503_response",
    "close_wave6_platform_state",
    "init_wave6_platform_state",
    "router",
]
