"""Formal strategy experiment freezing, PIT reproducibility, revision lineage, and access verification (R29.5 C).

Design invariants:
- Working drafts (`ExperimentDraft`) may follow live upstream objects (Market watchlists,
  Logic OS claims, rule mappings, metrics, parameters) without ever mutating past runs.
- Formal experiments (`FormalExperimentRun`) immutably lock all 6 inputs:
  (1) claim versions, (2) rule mappings, (3) frozen sample snapshot,
  (4) metric versions + implementation digests, (5) parameters, and (6) `known_as_of` UTC cutoff.
- Historical evaluation strictly obeys `max(published_at, known_at, observed_at?) <= known_as_of`.
  Missing contemporaneous evidence is explicitly marked `irreproducible`; backfilling with
  current or post-cutoff revisions is strictly forbidden.
- Revisions always execute as a new linked immutable experiment (`revise_and_rerun`),
  preserving prior runs for replay and side-by-side comparison (`compare_runs`).
- Server-side access & version verification (`verify_experiment_access`) binds strictly to
  gateway/service-injected `AuthorizedPrincipal` (never trusts client-supplied identity) and
  avoids cross-subject/cross-workspace existence leaks.
- Strictly research/simulation only (`research_only=True`, `trading_authorized=False`).
- Pure stdlib + FastAPI/Pydantic + `analytics_drawdown.MAX_DRAWDOWN`; zero `research_engine` imports.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from . import tenant_policy
from .analytics_drawdown import MAX_DRAWDOWN, DrawdownResult, MaxDrawdown, _positive
from .strategy_parts.auth import (
    ExperimentAccessVerdict,
    _check_revocation,
    _enforce_tenant_binding,
    _read_tenant_gateway_key_live,
    _tenant_backend_binding,
    resolve_authorized_principal,
    resolve_service_principal,
)
from .strategy_parts.common import (
    _FROZEN_VERSION_RE,
    _ISO_DATE_RE,
    _KEY_RE,
    _PRINCIPAL_ID_RE,
    _SHA256_RE,
    _WATCHLIST_EXECUTION_ID_RE,
    DEFAULT_WORKSPACE_ID,
    MAX_CLAIMS_PER_RUN,
    MAX_DRAFTS,
    MAX_IDEMPOTENCY_KEYS,
    MAX_INTERVALS_PER_RUN,
    MAX_METRICS_PER_RUN,
    MAX_OBSERVATIONS_PER_INTERVAL,
    MAX_PARAM_DEPTH,
    MAX_PARAM_KEYS,
    MAX_RULES_PER_RUN,
    MAX_RUNS,
    MAX_SAMPLE_MEMBERS,
    SCHEMA_VERSION,
    TENANT_GENERATION_ENV,
    TENANT_USER_ENV,
    TENANT_WORKSPACE_ENV,
    WATCHLIST_EXECUTION_PARAM,
    WATCHLIST_EXECUTION_PURPOSE,
    ClaimReviewState,
    ClaimStance,
    ClaimStatus,
    IntervalStatus,
    IsoDateStr,
    Key,
    MediumText,
    OptionalText,
    ReproducibilityStatus,
    RuleMappingType,
    RunLifecycleStatus,
    Sha256Hex,
    ShortText,
    StrategyExperimentError,
    WatchlistExecutionResolver,
    WatchlistReplayFn,
    _canonical_json,
    _check_no_control_chars,
    _format_utc,
    _max_drawdown_implementation_sha256,
    _parse_iso_date,
    _parse_numeric_observation,
    _parse_utc_instant,
    _sha256_canonical,
    _sha256_text,
    _utc_now_iso,
    _validate_json_value,
)
from .strategy_parts.evaluation import (
    _build_canonical_manifest,
    _dedupe_latest_observations,
    _evaluate_manifest,
    _primary_metric_value,
    _verify_builtin_implementations,
    compare_runs,
    replay_experiment,
)
from .strategy_parts.models import (
    ClaimVersionRef,
    DraftCreateRequest,
    DraftUpdateRequest,
    EvidenceInterval,
    FormalExperimentCreateRequest,
    FormalExperimentRevisionRequest,
    FrozenSampleSpec,
    MetricVersionSpec,
    PointInTimeObservation,
    RuleMappingSpec,
    SampleMember,
    _invoke_watchlist_replay,
    _market_watchlist_digest,
    _parse_market_frozen_at,
    _sample_identity_tuple,
    _StrictModel,
    _validate_watchlist_execution_id,
    _verify_watchlist_sample_against_market,
    compute_sample_membership_sha256,
    freeze_watchlist_sample,
    rebuild_authoritative_watchlist_sample,
)
from .strategy_parts.store import StrategyExperimentStore, verify_experiment_access

log = get_logger(__name__)

router = APIRouter(prefix="/api/research/strategy-experiments", tags=["strategy-experiments"])
_STORE_CACHE_LOCK = threading.Lock()
_STORE_CACHE: dict[Path, StrategyExperimentStore] = {}


@dataclass(frozen=True)
class AuthorizedPrincipal:
    """Server/tenant-backend verified identity.

    Never construct from client request payloads, query params, arbitrary headers,
    or sponsor/owner delegation ("责任人代授权").
    """

    subject: str
    workspace_id: str = DEFAULT_WORKSPACE_ID
    granted_by: Literal["tenant_backend", "service_local"] = "tenant_backend"
    generation: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.subject, str)
            or not _PRINCIPAL_ID_RE.fullmatch(self.subject)
            or not isinstance(self.workspace_id, str)
            or not _PRINCIPAL_ID_RE.fullmatch(self.workspace_id)
            or self.granted_by not in {"tenant_backend", "service_local"}
            or (
                self.generation is not None
                and (
                    not isinstance(self.generation, str)
                    or not _PRINCIPAL_ID_RE.fullmatch(self.generation)
                )
            )
        ):
            log.warning("strategy_experiment_principal_invalid")
            raise StrategyExperimentError(
                "principal_invalid", 403, "Invalid server authorization principal"
            )


# ---------------------------------------------------------------------------
# FastAPI HTTP router (ready for coordinator mount into app/research_web/main.py)
# ---------------------------------------------------------------------------


def _resolve_store(request: Request) -> StrategyExperimentStore:
    injected = getattr(request.app.state, "strategy_experiments_store", None)
    if isinstance(injected, StrategyExperimentStore):
        return injected
    research = getattr(request.app.state, "research", None)
    store = getattr(research, "store", None)
    root = getattr(store, "root", None)
    if root is None:
        raise StrategyExperimentError("strategy_experiments_store_unavailable", 503)
    resolved_root = Path(root).absolute()
    with _STORE_CACHE_LOCK:
        cached = _STORE_CACHE.get(resolved_root)
        if cached is None:
            cached = StrategyExperimentStore(resolved_root)
            _STORE_CACHE[resolved_root] = cached
        request.app.state.strategy_experiments_store = cached
        return cached


def _resolve_watchlist_replay_fn(request: Request) -> WatchlistReplayFn | None:
    """Bind the app-configured authorized request-scoped read-only market resolver to `request`."""
    resolver = getattr(request.app.state, "strategy_watchlist_execution_resolver", None)
    if not callable(resolver):
        return None

    def _bound(
        *,
        principal: AuthorizedPrincipal,
        pool_id: str,
        purpose: Literal["experiment"],
        execution_id: str,
    ) -> Mapping[str, Any]:
        return resolver(
            request,
            principal=principal,
            pool_id=pool_id,
            purpose=purpose,
            execution_id=execution_id,
        )

    return _bound


def _require_user_action(header_value: str | None) -> None:
    if header_value != "?1":
        raise StrategyExperimentError(
            "explicit_user_action_required",
            403,
            "Explicit X-Research-User-Action: ?1 header is required",
        )


def _error_response(exc: StrategyExperimentError) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}},
        status_code=exc.status,
    )


@router.get("/drafts")
def list_drafts_endpoint(request: Request) -> Any:
    try:
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return {"items": store.list_drafts(principal)}
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.post("/drafts", status_code=201)
def create_draft_endpoint(
    request: Request,
    payload: DraftCreateRequest,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Required explicit user action marker (`?1`).",
    ),
) -> Any:
    try:
        _require_user_action(x_research_user_action)
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.create_draft(principal, payload)
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.get("/drafts/{draft_id}")
def get_draft_endpoint(request: Request, draft_id: str) -> Any:
    try:
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.get_draft(principal, draft_id)
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.patch("/drafts/{draft_id}")
def update_draft_endpoint(
    request: Request,
    draft_id: str,
    payload: DraftUpdateRequest,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Required explicit user action marker (`?1`).",
    ),
) -> Any:
    try:
        _require_user_action(x_research_user_action)
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.update_draft(principal, draft_id, payload)
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.get("/runs")
def list_runs_endpoint(
    request: Request,
    root_run_id: str | None = Query(
        default=None,
        description="Optional root lineage run identifier to filter revisions.",
    ),
) -> Any:
    try:
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return {"items": store.list_runs(principal, root_run_id=root_run_id)}
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.post("/runs", status_code=201)
def create_run_endpoint(
    request: Request,
    payload: FormalExperimentCreateRequest,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Required explicit user action marker (`?1`).",
    ),
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="Optional idempotency key for safe retries.",
    ),
) -> Any:
    try:
        _require_user_action(x_research_user_action)
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.create_run(
            principal,
            payload,
            idempotency_key=idempotency_key,
            watchlist_resolver=_resolve_watchlist_replay_fn(request),
        )
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.get("/runs/{run_id}")
def get_run_endpoint(request: Request, run_id: str) -> Any:
    try:
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.get_run(principal, run_id)
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.post("/runs/{run_id}/replay")
def replay_run_endpoint(
    request: Request,
    run_id: str,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Required explicit user action marker (`?1`).",
    ),
) -> Any:
    try:
        _require_user_action(x_research_user_action)
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.replay_run(principal, run_id)
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.post("/runs/{run_id}/revise", status_code=201)
def revise_run_endpoint(
    request: Request,
    run_id: str,
    payload: FormalExperimentRevisionRequest,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Required explicit user action marker (`?1`).",
    ),
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="Optional idempotency key for safe revision retries.",
    ),
) -> Any:
    try:
        _require_user_action(x_research_user_action)
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.revise_and_rerun(
            principal,
            run_id,
            payload,
            idempotency_key=idempotency_key,
            watchlist_resolver=_resolve_watchlist_replay_fn(request),
        )
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.get("/runs/{run_id}/verify")
def verify_experiment_access_endpoint(
    request: Request,
    run_id: str,
    frozen_version: str = Query(
        description="Exact frozen experiment version (`v<seq>:<64-hex-sha256>`) to verify."
    ),
    require_fully_reproducible: bool = Query(
        default=False,
        description="If true, partially reproducible runs are marked `valid=false`.",
    ),
) -> Any:
    """Server-side visibility & validity verification endpoint for Harness R29.8."""
    try:
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)

        def _live_recheck(current: AuthorizedPrincipal) -> bool:
            try:
                refreshed = resolve_authorized_principal(request)
            except StrategyExperimentError:
                return False
            return refreshed == current

        verdict = verify_experiment_access(
            store,
            principal=principal,
            experiment_id=run_id,
            frozen_version=frozen_version,
            require_fully_reproducible=require_fully_reproducible,
            revocation_check=_live_recheck,
        )
        return verdict.to_dict()
    except StrategyExperimentError as exc:
        return _error_response(exc)


@router.get("/compare")
def compare_runs_endpoint(
    request: Request,
    base_run_id: str = Query(description="Base formal experiment run identifier."),
    target_run_id: str = Query(description="Target formal experiment run identifier."),
) -> Any:
    try:
        principal = resolve_authorized_principal(request)
        store = _resolve_store(request)
        return store.compare_runs(principal, base_run_id, target_run_id)
    except StrategyExperimentError as exc:
        return _error_response(exc)


__all__ = [
    "DEFAULT_WORKSPACE_ID",
    "MAX_CLAIMS_PER_RUN",
    "MAX_DRAFTS",
    "MAX_DRAWDOWN",
    "MAX_IDEMPOTENCY_KEYS",
    "MAX_INTERVALS_PER_RUN",
    "MAX_METRICS_PER_RUN",
    "MAX_OBSERVATIONS_PER_INTERVAL",
    "MAX_PARAM_DEPTH",
    "MAX_PARAM_KEYS",
    "MAX_RULES_PER_RUN",
    "MAX_RUNS",
    "MAX_SAMPLE_MEMBERS",
    "SCHEMA_VERSION",
    "TENANT_GENERATION_ENV",
    "TENANT_USER_ENV",
    "TENANT_WORKSPACE_ENV",
    "WATCHLIST_EXECUTION_PARAM",
    "WATCHLIST_EXECUTION_PURPOSE",
    "_FROZEN_VERSION_RE",
    "_ISO_DATE_RE",
    "_KEY_RE",
    "_PRINCIPAL_ID_RE",
    "_SHA256_RE",
    "_STORE_CACHE",
    "_STORE_CACHE_LOCK",
    "_WATCHLIST_EXECUTION_ID_RE",
    "AuthorizedPrincipal",
    "ClaimReviewState",
    "ClaimStance",
    "ClaimStatus",
    "ClaimVersionRef",
    "DraftCreateRequest",
    "DraftUpdateRequest",
    "DrawdownResult",
    "EvidenceInterval",
    "ExperimentAccessVerdict",
    "FormalExperimentCreateRequest",
    "FormalExperimentRevisionRequest",
    "FrozenSampleSpec",
    "IntervalStatus",
    "IsoDateStr",
    "Key",
    "MaxDrawdown",
    "MediumText",
    "MetricVersionSpec",
    "OptionalText",
    "PointInTimeObservation",
    "ReproducibilityStatus",
    "RuleMappingSpec",
    "RuleMappingType",
    "RunLifecycleStatus",
    "SampleMember",
    "Sha256Hex",
    "ShortText",
    "StrategyExperimentError",
    "StrategyExperimentStore",
    "WatchlistExecutionResolver",
    "WatchlistReplayFn",
    "_StrictModel",
    "_build_canonical_manifest",
    "_canonical_json",
    "_check_no_control_chars",
    "_check_revocation",
    "_dedupe_latest_observations",
    "_enforce_tenant_binding",
    "_error_response",
    "_evaluate_manifest",
    "_format_utc",
    "_invoke_watchlist_replay",
    "_market_watchlist_digest",
    "_max_drawdown_implementation_sha256",
    "_parse_iso_date",
    "_parse_market_frozen_at",
    "_parse_numeric_observation",
    "_parse_utc_instant",
    "_positive",
    "_primary_metric_value",
    "_read_tenant_gateway_key_live",
    "_require_user_action",
    "_resolve_store",
    "_resolve_watchlist_replay_fn",
    "_sample_identity_tuple",
    "_sha256_canonical",
    "_sha256_text",
    "_tenant_backend_binding",
    "_utc_now_iso",
    "_validate_json_value",
    "_validate_watchlist_execution_id",
    "_verify_builtin_implementations",
    "_verify_watchlist_sample_against_market",
    "compare_runs",
    "compare_runs_endpoint",
    "compute_sample_membership_sha256",
    "create_draft_endpoint",
    "create_run_endpoint",
    "freeze_watchlist_sample",
    "get_draft_endpoint",
    "get_run_endpoint",
    "list_drafts_endpoint",
    "list_runs_endpoint",
    "rebuild_authoritative_watchlist_sample",
    "replay_experiment",
    "replay_run_endpoint",
    "resolve_authorized_principal",
    "resolve_service_principal",
    "revise_run_endpoint",
    "router",
    "tenant_policy",
    "update_draft_endpoint",
    "verify_experiment_access",
    "verify_experiment_access_endpoint",
]
