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

import contextlib
import hashlib
import hmac
import inspect
import json
import math
import os
import re
import stat
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from core.observability import get_logger

from . import tenant_policy
from .analytics_drawdown import MAX_DRAWDOWN, DrawdownResult, MaxDrawdown, _positive

log = get_logger(__name__)

router = APIRouter(prefix="/api/research/strategy-experiments", tags=["strategy-experiments"])
_STORE_CACHE_LOCK = threading.Lock()
_STORE_CACHE: dict[Path, StrategyExperimentStore] = {}

SCHEMA_VERSION = 1
DEFAULT_WORKSPACE_ID = "research"
TENANT_USER_ENV = "RWB_TENANT_USER"
TENANT_GENERATION_ENV = "RWB_TENANT_GENERATION"
TENANT_WORKSPACE_ENV = "RWB_TENANT_WORKSPACE"
MAX_DRAFTS = 200
MAX_RUNS = 500
MAX_IDEMPOTENCY_KEYS = 1000
MAX_CLAIMS_PER_RUN = 64
MAX_RULES_PER_RUN = 64
MAX_SAMPLE_MEMBERS = 500
MAX_METRICS_PER_RUN = 32
MAX_INTERVALS_PER_RUN = 200
MAX_OBSERVATIONS_PER_INTERVAL = 500
MAX_PARAM_DEPTH = 6
MAX_PARAM_KEYS = 128

_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,95}$")
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_PRINCIPAL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,127}$")
_FROZEN_VERSION_RE = re.compile(r"^v[1-9][0-9]{0,8}:[a-f0-9]{64}$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Match Market `multiuser.watchlist_runs.RunKey.execution_id` without importing optional gateway.
WATCHLIST_EXECUTION_PARAM = "watchlist_execution_id"
WATCHLIST_EXECUTION_PURPOSE: Literal["experiment"] = "experiment"
_WATCHLIST_EXECUTION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")

WatchlistReplayFn = Callable[..., Mapping[str, Any]]
WatchlistExecutionResolver = Callable[..., Mapping[str, Any]]

Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,95}$")]
Sha256Hex = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
MediumText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
OptionalText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
IsoDateStr = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]

ClaimStance = Literal["bullish", "neutral", "bearish"]
ClaimStatus = Literal["open", "overdue", "supported", "refuted", "dismissed"]
ClaimReviewState = Literal["clean", "needs_review"]
RuleMappingType = Literal["entry", "exit", "position_sizing", "risk_filter", "allocation"]
ReproducibilityStatus = Literal["reproducible", "partially_reproducible", "irreproducible"]
IntervalStatus = Literal["reproducible", "irreproducible"]
RunLifecycleStatus = Literal["active", "archived", "revoked"]


class StrategyExperimentError(Exception):
    """API-safe domain error for strategy experiment operations."""

    def __init__(self, code: str, status: int = 422, message: str | None = None):
        super().__init__(message or code)
        self.code = code
        self.status = status
        self.message = message or code


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_canonical(value: Any) -> str:
    return _sha256_text(_canonical_json(value))


def _max_drawdown_implementation_sha256() -> str:
    """Deterministic digest of the active `MaxDrawdown` formula and helper implementations."""
    combined = "\n".join(inspect.getsource(obj) for obj in (_positive, DrawdownResult, MaxDrawdown))
    return _sha256_text(combined)


def _utc_now_iso(clock: Callable[[], float] = time.time) -> str:
    return datetime.fromtimestamp(float(clock()), tz=UTC).isoformat().replace("+00:00", "Z")


def _parse_utc_instant(value: datetime | str, *, field_name: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise ValueError(f"{field_name}_timezone_required")
        normalized = f"{raw[:-1]}+00:00" if raw.endswith(("Z", "z")) else raw
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ValueError(f"{field_name}_invalid_timestamp") from exc
    else:
        raise TypeError(f"{field_name}_invalid_timestamp")
    if parsed.utcoffset() is None:
        raise ValueError(f"{field_name}_timezone_required")
    return parsed.astimezone(UTC)


def _format_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_iso_date(raw: str, *, field_name: str) -> date:
    if not isinstance(raw, str) or not _ISO_DATE_RE.fullmatch(raw):
        raise ValueError(f"{field_name}_invalid_date")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"{field_name}_invalid_date") from exc


def _check_no_control_chars(text: str, *, field_name: str) -> str:
    if any(ord(ch) < 32 and ch not in {"\n", "\t"} for ch in text):
        raise ValueError(f"{field_name}_control_chars_forbidden")
    return text


def _validate_json_value(value: Any, *, field_name: str, depth: int = 0) -> Any:
    if depth > MAX_PARAM_DEPTH:
        raise ValueError(f"{field_name}_nesting_too_deep")
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field_name}_non_finite_number")
        return value
    if isinstance(value, str):
        if len(value) > 2000:
            raise ValueError(f"{field_name}_string_too_long")
        return _check_no_control_chars(value, field_name=field_name)
    if isinstance(value, list):
        if len(value) > 200:
            raise ValueError(f"{field_name}_list_too_large")
        return [
            _validate_json_value(item, field_name=field_name, depth=depth + 1) for item in value
        ]
    if isinstance(value, dict):
        if len(value) > MAX_PARAM_KEYS:
            raise ValueError(f"{field_name}_too_many_keys")
        out: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str) or not k.strip() or len(k) > 96:
                raise ValueError(f"{field_name}_invalid_key")
            _check_no_control_chars(k, field_name=field_name)
            out[k] = _validate_json_value(v, field_name=field_name, depth=depth + 1)
        return out
    raise ValueError(f"{field_name}_unsupported_type")


def _parse_numeric_observation(raw: float | str) -> tuple[float, str]:
    if isinstance(raw, bool):
        raise TypeError("observation_value_invalid")
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > 64:
            raise ValueError("observation_value_invalid")
        try:
            dec = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError("observation_value_invalid") from exc
        if not dec.is_finite():
            raise ValueError("observation_value_invalid")
        num = float(dec)
        if not math.isfinite(num):
            raise ValueError("observation_value_invalid")
        return num, text
    if isinstance(raw, (int, float)):
        num = float(raw)
        if not math.isfinite(num):
            raise ValueError("observation_value_invalid")
        return num, str(raw)
    raise ValueError("observation_value_invalid")


# ---------------------------------------------------------------------------
# Server-injected authorization principal & Harness R29.8 access contract
# ---------------------------------------------------------------------------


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


def _read_tenant_gateway_key_live() -> str:
    """Read the tenant backend's gateway key live from its protected 0600 file."""
    try:
        key = tenant_policy._gateway_key()
    except (OSError, ValueError, UnicodeError, TypeError) as exc:
        log.warning(
            "strategy_experiment_tenant_key_unavailable",
            error_type=type(exc).__name__,
        )
        raise StrategyExperimentError(
            "tenant_binding_revoked",
            403,
            "Tenant backend gateway binding is missing or revoked",
        ) from exc
    if not key:
        raise StrategyExperimentError(
            "tenant_binding_revoked",
            403,
            "Tenant backend gateway binding is missing or revoked",
        )
    return key


def _tenant_backend_binding() -> tuple[str, str, str | None]:
    """Return `(tenant_user, workspace_id, generation)` from process-level tenant env.

    Fails closed when `RWB_TENANT_MODE=1` is active and any mandatory binding is missing
    or malformed, or when the protected gateway key file has been revoked/removed.
    """
    _read_tenant_gateway_key_live()
    tenant_user = os.environ.get(TENANT_USER_ENV, "").strip()
    if not tenant_user or not _PRINCIPAL_ID_RE.fullmatch(tenant_user):
        log.warning("strategy_experiment_tenant_subject_missing")
        raise StrategyExperimentError(
            "tenant_subject_missing",
            403,
            "Tenant backend subject binding is missing",
        )
    raw_ws = os.environ.get(TENANT_WORKSPACE_ENV, "").strip()
    workspace_id = raw_ws if raw_ws else DEFAULT_WORKSPACE_ID
    if not _PRINCIPAL_ID_RE.fullmatch(workspace_id):
        log.warning("strategy_experiment_tenant_workspace_invalid")
        raise StrategyExperimentError(
            "tenant_workspace_mismatch",
            403,
            "Tenant backend workspace binding is invalid",
        )
    raw_gen = os.environ.get(TENANT_GENERATION_ENV, "").strip()
    generation = raw_gen if raw_gen else None
    if generation is not None and not _PRINCIPAL_ID_RE.fullmatch(generation):
        log.warning("strategy_experiment_tenant_generation_invalid")
        raise StrategyExperimentError(
            "tenant_generation_mismatch",
            403,
            "Tenant backend generation binding is invalid",
        )
    return tenant_user, workspace_id, generation


def _enforce_tenant_binding(principal: AuthorizedPrincipal) -> None:
    """Verify `principal` matches live tenant-backend process bindings when tenant mode is on."""
    if not tenant_policy.enabled():
        return
    tenant_user, expected_workspace, expected_generation = _tenant_backend_binding()
    if not hmac.compare_digest(principal.subject, tenant_user):
        log.warning("strategy_experiment_tenant_principal_mismatch")
        raise StrategyExperimentError(
            "tenant_principal_mismatch",
            403,
            "Principal subject does not match tenant backend binding",
        )
    if not hmac.compare_digest(principal.workspace_id, expected_workspace):
        log.warning("strategy_experiment_tenant_workspace_mismatch")
        raise StrategyExperimentError(
            "tenant_workspace_mismatch",
            403,
            "Principal workspace does not match tenant backend binding",
        )
    if expected_generation is not None and (
        principal.generation is None
        or not hmac.compare_digest(principal.generation, expected_generation)
    ):
        log.warning("strategy_experiment_tenant_generation_mismatch")
        raise StrategyExperimentError(
            "tenant_generation_mismatch",
            403,
            "Principal generation does not match active tenant backend",
        )


def resolve_service_principal(
    *,
    local_subject: str | None = None,
    workspace_id: str = DEFAULT_WORKSPACE_ID,
    gateway_key: str | None = None,
) -> AuthorizedPrincipal:
    """Construct a verified server-side `AuthorizedPrincipal` for in-process callers (e.g. Harness R29.8).

    - In tenant mode (`RWB_TENANT_MODE=1`): requires live gateway key match (`gateway_key`),
      reads the authoritative subject/workspace/generation from tenant backend bindings, and
      rejects any attempt to supply a differing `local_subject` or `workspace_id` (no delegation).
    - Outside tenant mode (single-user local process): requires an explicit non-empty
      `local_subject` supplied by the local server context.
    """
    if tenant_policy.enabled():
        expected_key = _read_tenant_gateway_key_live()
        if (
            not isinstance(gateway_key, str)
            or not gateway_key
            or len(gateway_key) > 128
            or not hmac.compare_digest(gateway_key, expected_key)
        ):
            log.warning("strategy_experiment_service_gateway_key_denied")
            raise StrategyExperimentError(
                "tenant_backend_auth_denied",
                403,
                "Valid tenant gateway key is required",
            )
        tenant_user, expected_workspace, expected_generation = _tenant_backend_binding()
        if local_subject is not None and not hmac.compare_digest(local_subject, tenant_user):
            log.warning("strategy_experiment_delegation_denied")
            raise StrategyExperimentError(
                "tenant_principal_mismatch",
                403,
                "Subject override or sponsor delegation is forbidden in tenant mode",
            )
        if not hmac.compare_digest(workspace_id, expected_workspace):
            log.warning("strategy_experiment_workspace_override_denied")
            raise StrategyExperimentError(
                "tenant_workspace_mismatch",
                403,
                "Workspace does not match tenant backend binding",
            )
        return AuthorizedPrincipal(
            subject=tenant_user,
            workspace_id=expected_workspace,
            granted_by="tenant_backend",
            generation=expected_generation,
        )

    if not isinstance(local_subject, str) or not local_subject.strip():
        raise StrategyExperimentError(
            "principal_unauthenticated",
            403,
            "Server-side local subject binding is required",
        )
    return AuthorizedPrincipal(
        subject=local_subject.strip(),
        workspace_id=workspace_id,
        granted_by="service_local",
    )


def resolve_authorized_principal(request: Request) -> AuthorizedPrincipal:
    """Resolve the verified server-side principal for HTTP requests; never trusts clients.

    Important multi-process boundary:
    - Gateway `request.state.user` does NOT cross processes into tenant backends and is
      intentionally NOT trusted here.
    - When `RWB_TENANT_MODE=1`: authenticates `X-RWB-Tenant-Gateway-Key` against the live
      `RWB_TENANT_GATEWAY_KEY_FILE` and binds strictly to process-level `RWB_TENANT_USER`,
      `RWB_TENANT_WORKSPACE` (default `"research"`), and `RWB_TENANT_GENERATION`. If
      `request.state.strategy_principal` is also set in-process, it must match identically.
    - Outside tenant mode: accepts only an in-process server-injected
      `request.state.strategy_principal` (`AuthorizedPrincipal`). Missing or malformed state
      fails closed with 403.
    - Client query params, JSON bodies, `X-RWB-Page-User`, `X-RWB-Tenant-User`,
      `X-Workspace-Id`, or delegation headers are never trusted.
    """
    injected = getattr(request.state, "strategy_principal", None)
    if injected is not None and not isinstance(injected, AuthorizedPrincipal):
        log.warning("strategy_experiment_principal_malformed")
        raise StrategyExperimentError("principal_unauthenticated", 403, "Authentication required")

    if tenant_policy.enabled():
        expected_key = _read_tenant_gateway_key_live()
        provided_key = request.headers.get(tenant_policy.GATEWAY_HEADER, "")
        if len(provided_key) > 128 or not hmac.compare_digest(provided_key, expected_key):
            log.warning("strategy_experiment_gateway_key_denied")
            raise StrategyExperimentError(
                "tenant_backend_auth_denied",
                403,
                "Tenant backend gateway authentication failed",
            )
        tenant_user, expected_workspace, expected_generation = _tenant_backend_binding()
        resolved = AuthorizedPrincipal(
            subject=tenant_user,
            workspace_id=expected_workspace,
            granted_by="tenant_backend",
            generation=expected_generation,
        )
        if injected is not None:
            _enforce_tenant_binding(injected)
        return resolved

    if isinstance(injected, AuthorizedPrincipal):
        return injected

    log.warning("strategy_experiment_principal_missing")
    raise StrategyExperimentError("principal_unauthenticated", 403, "Authentication required")


@dataclass(frozen=True)
class ExperimentAccessVerdict:
    """Server-side visibility & validity verdict returned to Harness R29.8 and API callers."""

    visible: bool
    valid: bool
    integrity_ok: bool
    reason: str
    experiment_id: str
    frozen_version: str
    reproducibility_status: ReproducibilityStatus | None = None
    input_manifest_sha256: str | None = None
    result_sha256: str | None = None
    known_as_of: str | None = None
    owner_subject: str | None = None
    workspace_id: str | None = None
    research_only: bool = True
    trading_authorized: bool = False
    checked_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "visible": self.visible,
            "valid": self.valid,
            "integrity_ok": self.integrity_ok,
            "reason": self.reason,
            "experiment_id": self.experiment_id,
            "frozen_version": self.frozen_version,
            "reproducibility_status": self.reproducibility_status,
            "input_manifest_sha256": self.input_manifest_sha256,
            "result_sha256": self.result_sha256,
            "known_as_of": self.known_as_of,
            "owner_subject": self.owner_subject,
            "workspace_id": self.workspace_id,
            "research_only": self.research_only,
            "trading_authorized": self.trading_authorized,
            "checked_at": self.checked_at,
        }


# ---------------------------------------------------------------------------
# Strict Pydantic v2 contracts for the 6 locked inputs & drafts
# ---------------------------------------------------------------------------


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class ClaimVersionRef(_StrictModel):
    """Locked Logic OS claim version (Input #1)."""

    claim_id: Key = Field(description="Logic OS claim identifier.")
    claim_version: Key = Field(description="Immutable claim revision/version identifier.")
    content_sha256: Sha256Hex = Field(description="SHA-256 digest of the claim version content.")
    target_kind: Literal["theme", "entity"] = Field(
        default="entity", description="Target kind in Logic OS (`theme` or `entity`)."
    )
    target_id: Key = Field(description="Target theme slug or normalized entity symbol.")
    stance: ClaimStance = Field(description="Claim stance (`bullish`, `neutral`, `bearish`).")
    status: ClaimStatus = Field(description="Claim lifecycle status.")
    review_state: ClaimReviewState = Field(
        default="clean",
        description="Upstream review flag (`clean` or `needs_review`); preserved without mutating claim judgment.",
    )
    known_at: str = Field(
        description="Timezone-aware UTC timestamp when this claim version became known."
    )

    @field_validator("known_at")
    @classmethod
    def normalize_known_at(cls, value: str) -> str:
        return _format_utc(_parse_utc_instant(value, field_name="claim_known_at"))


class RuleMappingSpec(_StrictModel):
    """Locked mapping from claim to executable research rule (Input #2)."""

    rule_id: Key = Field(description="Deterministic rule identifier.")
    rule_version: Key = Field(description="Rule definition version.")
    claim_id: Key = Field(description="Referenced locked claim identifier.")
    mapping_type: RuleMappingType = Field(description="Role of this rule in the strategy.")
    expression: MediumText = Field(description="Human/machine-readable deterministic rule logic.")
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="Rule-scoped deterministic parameters."
    )

    @field_validator("expression")
    @classmethod
    def clean_expression(cls, value: str) -> str:
        return _check_no_control_chars(value, field_name="rule_expression")

    @field_validator("parameters")
    @classmethod
    def validate_rule_params(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_json_value(value, field_name="rule_parameters")


class SampleMember(_StrictModel):
    """One member inside a frozen Market watchlist sample."""

    symbol: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)
    ] = Field(description="Normalized instrument symbol (uppercase).")
    name: OptionalText = Field(default="", description="Optional display name at freeze time.")
    note: OptionalText = Field(default="", description="Optional research note at freeze time.")
    weight: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Optional fixed target weight in [0, 1]."
    )

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        cleaned = _check_no_control_chars(value.strip().upper(), field_name="sample_symbol")
        if not _KEY_RE.fullmatch(cleaned):
            raise ValueError("sample_symbol_invalid")
        return cleaned

    @field_validator("name", "note")
    @classmethod
    def clean_optional(cls, value: str) -> str:
        return _check_no_control_chars(value, field_name="sample_member_text")


def compute_sample_membership_sha256(members: list[dict[str, Any]] | list[SampleMember]) -> str:
    """Compute canonical SHA-256 over sorted frozen sample members."""
    rows: list[dict[str, Any]] = []
    for item in members:
        if isinstance(item, SampleMember):
            row = item.model_dump()
        else:
            row = {
                "symbol": str(item["symbol"]).strip().upper(),
                "name": str(item.get("name", "")).strip(),
                "note": str(item.get("note", "")).strip(),
                "weight": item.get("weight"),
            }
        rows.append(row)
    rows.sort(key=lambda r: r["symbol"])
    return _sha256_canonical(rows)


class FrozenSampleSpec(_StrictModel):
    """Locked Market watchlist/sample snapshot (Input #3)."""

    source_pool_id: Key = Field(description="Source Market watchlist or pool identifier.")
    pool_name: ShortText = Field(description="Watchlist/pool display name at freeze time.")
    pool_version: Key = Field(description="Source pool version or revision tag at freeze time.")
    frozen_at: str = Field(description="Timezone-aware UTC timestamp when the sample was frozen.")
    members: list[SampleMember] = Field(
        min_length=1, max_length=MAX_SAMPLE_MEMBERS, description="Immutable ordered sample members."
    )
    membership_sha256: Sha256Hex | None = Field(
        default=None,
        description="Optional expected canonical SHA-256 digest of `members`; computed/verified server-side.",
    )

    @field_validator("pool_name")
    @classmethod
    def clean_pool_name(cls, value: str) -> str:
        return _check_no_control_chars(value, field_name="pool_name")

    @field_validator("frozen_at")
    @classmethod
    def normalize_frozen_at(cls, value: str) -> str:
        return _format_utc(_parse_utc_instant(value, field_name="sample_frozen_at"))

    @model_validator(mode="after")
    def verify_members_and_digest(self) -> Self:
        symbols = [m.symbol for m in self.members]
        if len(symbols) != len(set(symbols)):
            raise ValueError("sample_member_duplicate")
        self.members = sorted(self.members, key=lambda m: m.symbol)
        computed = compute_sample_membership_sha256(self.members)
        if self.membership_sha256 is not None and not hmac.compare_digest(
            self.membership_sha256, computed
        ):
            raise ValueError("sample_membership_digest_mismatch")
        self.membership_sha256 = computed
        return self


def freeze_watchlist_sample(
    pool: Mapping[str, Any],
    *,
    pool_version: str,
    frozen_at: datetime | str,
) -> FrozenSampleSpec:
    """Freeze a Market `SharedWatchlistsStore` pool dict into an immutable `FrozenSampleSpec`."""
    raw_symbols = pool.get("symbols")
    if not isinstance(raw_symbols, list) or not raw_symbols:
        raise StrategyExperimentError(
            "sample_empty", 422, "Watchlist pool has no symbols to freeze"
        )
    members = [
        SampleMember(
            symbol=str(entry.get("symbol") or entry.get("code") or "").strip().upper(),
            name=str(entry.get("name") or "").strip(),
            note=str(entry.get("note") or "").strip(),
            weight=entry.get("weight"),
        )
        for entry in raw_symbols
        if isinstance(entry, Mapping)
    ]
    frozen_iso = _format_utc(_parse_utc_instant(frozen_at, field_name="sample_frozen_at"))
    return FrozenSampleSpec(
        source_pool_id=str(pool.get("id") or "").strip(),
        pool_name=str(pool.get("name") or "").strip(),
        pool_version=pool_version.strip(),
        frozen_at=frozen_iso,
        members=members,
    )


def _market_watchlist_digest(value: Any) -> str:
    """Match `multiuser.watchlist_runs._digest` without importing the optional gateway."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _validate_watchlist_execution_id(raw: Any) -> str:
    if (
        not isinstance(raw, str)
        or not raw.isascii()
        or not _WATCHLIST_EXECUTION_ID_RE.fullmatch(raw)
    ):
        log.warning("strategy_experiment_watchlist_execution_id_invalid")
        raise StrategyExperimentError(
            "watchlist_execution_id_invalid",
            422,
            "parameters.watchlist_execution_id must match Market RunKey execution_id format",
        )
    return raw


def _parse_market_frozen_at(raw: Any) -> str:
    if isinstance(raw, bool):
        raise StrategyExperimentError(
            "watchlist_execution_mismatch", 409, "Invalid market frozen_at timestamp"
        )
    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val) or val < 0:
            raise StrategyExperimentError(
                "watchlist_execution_mismatch", 409, "Invalid market frozen_at timestamp"
            )
        return _format_utc(datetime.fromtimestamp(val, tz=UTC))
    if isinstance(raw, (str, datetime)):
        try:
            return _format_utc(_parse_utc_instant(raw, field_name="market_frozen_at"))
        except (TypeError, ValueError) as exc:
            raise StrategyExperimentError(
                "watchlist_execution_mismatch", 409, "Invalid market frozen_at timestamp"
            ) from exc
    raise StrategyExperimentError(
        "watchlist_execution_mismatch", 409, "Invalid market frozen_at timestamp"
    )


def rebuild_authoritative_watchlist_sample(
    record: Mapping[str, Any],
    *,
    principal: AuthorizedPrincipal,
    expected_pool_id: str,
    expected_execution_id: str,
    fallback_pool_name: str,
) -> FrozenSampleSpec:
    """Validate an authoritative Market `experiment` watchlist replay record and rebuild `FrozenSampleSpec`."""
    if not isinstance(record, Mapping):
        raise StrategyExperimentError(
            "watchlist_execution_mismatch", 409, "Invalid market watchlist execution payload"
        )

    purpose = record.get("purpose")
    if purpose != WATCHLIST_EXECUTION_PURPOSE:
        log.warning("strategy_experiment_watchlist_purpose_mismatch")
        raise StrategyExperimentError(
            "watchlist_execution_mismatch",
            409,
            "Market watchlist execution purpose must be 'experiment'",
        )

    rec_exec_id = record.get("execution_id")
    if (
        not isinstance(rec_exec_id, str)
        or not rec_exec_id.isascii()
        or not hmac.compare_digest(rec_exec_id, expected_execution_id)
    ):
        log.warning("strategy_experiment_watchlist_execution_id_mismatch")
        raise StrategyExperimentError(
            "watchlist_execution_mismatch",
            409,
            "Market watchlist execution_id does not match requested watchlist_execution_id",
        )

    rec_actor = record.get("actor_id")
    if (
        not isinstance(rec_actor, str)
        or not rec_actor.isascii()
        or not principal.subject.isascii()
        or not hmac.compare_digest(rec_actor, principal.subject)
    ):
        log.warning("strategy_experiment_watchlist_actor_mismatch")
        raise StrategyExperimentError(
            "watchlist_authorization_revoked",
            403,
            "Market watchlist execution actor does not match authorized principal",
        )

    rec_pool_id = record.get("pool_id")
    if not isinstance(rec_pool_id, str) or rec_pool_id != expected_pool_id:
        log.warning("strategy_experiment_watchlist_pool_mismatch")
        raise StrategyExperimentError(
            "watchlist_pool_mismatch",
            409,
            "Market watchlist execution pool_id does not match sample.source_pool_id",
        )

    raw_symbols = record.get("symbols")
    if not isinstance(raw_symbols, list) or not raw_symbols:
        raise StrategyExperimentError(
            "watchlist_execution_mismatch", 409, "Market watchlist execution has no symbols"
        )

    canonical_market_symbols: list[dict[str, str]] = []
    rebuilt_members: list[SampleMember] = []
    seen_symbols: set[str] = set()
    for entry in raw_symbols:
        if not isinstance(entry, Mapping):
            raise StrategyExperimentError(
                "watchlist_execution_mismatch", 409, "Invalid symbol entry in market execution"
            )
        raw_sym = entry.get("symbol")
        raw_name = entry.get("name", "")
        raw_note = entry.get("note", "")
        if (
            not isinstance(raw_sym, str)
            or not isinstance(raw_name, str)
            or not isinstance(raw_note, str)
        ):
            raise StrategyExperimentError(
                "watchlist_execution_mismatch", 409, "Invalid symbol metadata in market execution"
            )
        sym = raw_sym.strip().upper()
        name = raw_name.strip()
        note = raw_note.strip()
        if not sym or sym in seen_symbols:
            raise StrategyExperimentError(
                "watchlist_execution_mismatch", 409, "Duplicate or empty symbol in market execution"
            )
        seen_symbols.add(sym)
        canonical_market_symbols.append({"symbol": sym, "name": name, "note": note})
        try:
            rebuilt_members.append(SampleMember(symbol=sym, name=name, note=note, weight=None))
        except Exception as exc:
            raise StrategyExperimentError(
                "watchlist_execution_mismatch", 409, "Invalid symbol in market execution"
            ) from exc

    rec_member_version = record.get("member_version")
    expected_member_version = _market_watchlist_digest(canonical_market_symbols)
    if (
        not isinstance(rec_member_version, str)
        or not _SHA256_RE.fullmatch(rec_member_version)
        or not hmac.compare_digest(rec_member_version, expected_member_version)
    ):
        log.warning("strategy_experiment_watchlist_member_version_mismatch")
        raise StrategyExperimentError(
            "watchlist_execution_mismatch",
            409,
            "Market watchlist execution member_version digest verification failed",
        )

    frozen_iso = _parse_market_frozen_at(record.get("frozen_at"))
    raw_pool_name = record.get("pool_name")
    pool_name = (
        raw_pool_name.strip()
        if isinstance(raw_pool_name, str) and raw_pool_name.strip()
        else fallback_pool_name
    )
    try:
        return FrozenSampleSpec(
            source_pool_id=rec_pool_id,
            pool_name=pool_name,
            pool_version=rec_member_version,
            frozen_at=frozen_iso,
            members=rebuilt_members,
        )
    except Exception as exc:
        raise StrategyExperimentError(
            "watchlist_execution_mismatch", 409, "Failed to rebuild authoritative watchlist sample"
        ) from exc


def _invoke_watchlist_replay(
    watchlist_resolver: WatchlistReplayFn | None,
    *,
    principal: AuthorizedPrincipal,
    pool_id: str,
    execution_id: str,
) -> Mapping[str, Any]:
    if watchlist_resolver is None:
        log.warning("strategy_experiment_watchlist_resolver_unavailable")
        raise StrategyExperimentError(
            "watchlist_resolver_unavailable",
            503,
            "Authorized market watchlist execution resolver is not configured",
        )
    try:
        return watchlist_resolver(
            principal=principal,
            pool_id=pool_id,
            purpose=WATCHLIST_EXECUTION_PURPOSE,
            execution_id=execution_id,
        )
    except StrategyExperimentError:
        raise
    except Exception as exc:
        status = getattr(exc, "status", None)
        code = str(getattr(exc, "code", "") or "")
        if status in {401, 403} or code in {
            "login_required",
            "principal_revoked",
            "watchlist_authorization_revoked",
            "watchlist_access_denied",
        }:
            log.warning(
                "strategy_experiment_watchlist_authorization_revoked",
                code=code or type(exc).__name__,
            )
            raise StrategyExperimentError(
                "watchlist_authorization_revoked",
                403,
                "Market watchlist execution authorization denied or revoked",
            ) from exc
        if status == 404 or code in {"watchlist_run_not_found", "shared_watchlist_not_found"}:
            log.warning(
                "strategy_experiment_watchlist_execution_not_found",
                code=code or type(exc).__name__,
            )
            raise StrategyExperimentError(
                "watchlist_execution_not_found",
                404,
                "Market watchlist execution was not found",
            ) from exc
        if status == 409:
            raise StrategyExperimentError(
                "watchlist_execution_mismatch",
                409,
                "Market watchlist execution conflict",
            ) from exc
        if status == 422:
            raise StrategyExperimentError(
                "watchlist_execution_id_invalid",
                422,
                "Invalid market watchlist execution reference",
            ) from exc
        log.error(
            "strategy_experiment_watchlist_replay_failed",
            error_type=type(exc).__name__,
        )
        raise StrategyExperimentError(
            "watchlist_replay_unavailable",
            503,
            "Market watchlist replay is unavailable",
        ) from exc


def _verify_watchlist_sample_against_market(
    *,
    principal: AuthorizedPrincipal,
    sample: FrozenSampleSpec,
    execution_id: str,
    watchlist_resolver: WatchlistReplayFn | None,
) -> FrozenSampleSpec:
    record = _invoke_watchlist_replay(
        watchlist_resolver,
        principal=principal,
        pool_id=sample.source_pool_id,
        execution_id=execution_id,
    )
    authoritative = rebuild_authoritative_watchlist_sample(
        record,
        principal=principal,
        expected_pool_id=sample.source_pool_id,
        expected_execution_id=execution_id,
        fallback_pool_name=sample.pool_name,
    )
    if authoritative.source_pool_id != sample.source_pool_id:
        raise StrategyExperimentError(
            "watchlist_pool_mismatch",
            409,
            "Sample source_pool_id does not match authoritative market execution",
        )
    if (
        authoritative.pool_version != sample.pool_version
        or authoritative.frozen_at != sample.frozen_at
        or authoritative.membership_sha256 != sample.membership_sha256
        or authoritative.members != sample.members
    ):
        log.warning("strategy_experiment_watchlist_sample_mismatch")
        raise StrategyExperimentError(
            "watchlist_sample_mismatch",
            409,
            "Submitted sample does not match authoritative replayed market watchlist snapshot",
        )
    return authoritative


def _sample_identity_tuple(sample_dict: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(sample_dict.get("source_pool_id") or ""),
        str(sample_dict.get("pool_version") or ""),
        str(sample_dict.get("frozen_at") or ""),
        str(sample_dict.get("membership_sha256") or ""),
    )


class MetricVersionSpec(_StrictModel):
    """Locked Analytics metric version & implementation digest (Input #4)."""

    metric_id: Key = Field(description="Canonical metric identifier (e.g. `risk.max_drawdown`).")
    metric_version: Key = Field(description="Explicit semantic/catalog metric version.")
    unit: Key = Field(description="Canonical unit (e.g. `signed_ratio`, `decimal_return`).")
    implementation_sha256: Sha256Hex | None = Field(
        default=None,
        description="Formula implementation SHA-256 (auto-populated & verified for built-in metrics; required for custom metrics).",
    )

    @model_validator(mode="after")
    def verify_metric_binding(self) -> Self:
        if self.metric_id == MAX_DRAWDOWN.metric_id:
            if self.metric_version != MAX_DRAWDOWN.version or self.unit != MAX_DRAWDOWN.unit:
                raise ValueError("builtin_metric_version_unsupported")
            expected_impl = _max_drawdown_implementation_sha256()
            if self.implementation_sha256 is not None and not hmac.compare_digest(
                self.implementation_sha256, expected_impl
            ):
                raise ValueError("builtin_metric_implementation_mismatch")
            self.implementation_sha256 = expected_impl
        else:
            if self.implementation_sha256 is None:
                raise ValueError("metric_implementation_digest_required")
        return self


class PointInTimeObservation(_StrictModel):
    """One timestamped observation aligned with Analytics `Observation` / lineage clocks."""

    observation_id: Key = Field(description="Unique observation identifier within the interval.")
    revision: Key = Field(description="Source data revision identifier.")
    metric_id: Key = Field(
        description="Metric identifier produced or consumed by this observation."
    )
    metric_version: Key = Field(description="Metric version tag attached to this observation.")
    unit: Key = Field(description="Unit of `value`.")
    value: float | int | str = Field(description="Finite numeric value (or decimal text).")
    observed_at: str | None = Field(
        default=None,
        description="Optional timezone-aware UTC timestamp when market/fundamental event was observed.",
    )
    published_at: str | None = Field(
        default=None,
        description="Timezone-aware UTC timestamp when source disclosed/published this revision.",
    )
    known_at: str | None = Field(
        default=None,
        description="Timezone-aware UTC timestamp when local system knew this revision.",
    )

    @field_validator("observed_at", "published_at", "known_at")
    @classmethod
    def normalize_optional_timestamp(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _format_utc(_parse_utc_instant(value, field_name="observation_timestamp"))

    @field_validator("value")
    @classmethod
    def validate_numeric(cls, value: float | str) -> float | str:
        _parse_numeric_observation(value)
        return value


class EvidenceInterval(_StrictModel):
    """One historical evaluation window with explicit point-in-time observations."""

    interval_id: Key = Field(description="Unique evaluation interval identifier.")
    symbol: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)
    ] = Field(description="Instrument symbol belonging to the locked frozen sample.")
    start_date: IsoDateStr = Field(description="Interval start date (`YYYY-MM-DD`).")
    end_date: IsoDateStr = Field(description="Interval end date (`YYYY-MM-DD`).")
    observations: list[PointInTimeObservation] = Field(
        default_factory=list,
        max_length=MAX_OBSERVATIONS_PER_INTERVAL,
        description="Candidate observations; strictly filtered by `known_as_of` without current-data backfill.",
    )

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not _KEY_RE.fullmatch(cleaned):
            raise ValueError("interval_symbol_invalid")
        return cleaned

    @model_validator(mode="after")
    def validate_interval_window(self) -> Self:
        start = _parse_iso_date(self.start_date, field_name="interval_start_date")
        end = _parse_iso_date(self.end_date, field_name="interval_end_date")
        if start > end:
            raise ValueError("interval_date_order_invalid")
        obs_ids = [o.observation_id for o in self.observations]
        if len(obs_ids) != len(set(obs_ids)):
            raise ValueError("interval_observation_id_duplicate")
        return self


class DraftCreateRequest(_StrictModel):
    """Mutable working draft following live upstream objects."""

    title: ShortText = Field(description="Working draft title.")
    description: OptionalText = Field(default="", description="Optional draft notes.")
    watchlist_pool_id: Key | None = Field(
        default=None, description="Optional live Market watchlist pool ID followed by this draft."
    )
    claims: list[ClaimVersionRef] = Field(
        default_factory=list, max_length=MAX_CLAIMS_PER_RUN, description="Current draft claim refs."
    )
    rule_mappings: list[RuleMappingSpec] = Field(
        default_factory=list,
        max_length=MAX_RULES_PER_RUN,
        description="Current draft rule mappings.",
    )
    metrics: list[MetricVersionSpec] = Field(
        default_factory=list,
        max_length=MAX_METRICS_PER_RUN,
        description="Current draft metric specs.",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="Current draft parameters."
    )
    default_known_as_of: str | None = Field(
        default=None, description="Optional default UTC `known_as_of` cutoff for draft."
    )

    @field_validator("title", "description")
    @classmethod
    def clean_texts(cls, value: str) -> str:
        return _check_no_control_chars(value, field_name="draft_text")

    @field_validator("parameters")
    @classmethod
    def validate_params(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_json_value(value, field_name="draft_parameters")

    @field_validator("default_known_as_of")
    @classmethod
    def normalize_cutoff(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _format_utc(_parse_utc_instant(value, field_name="default_known_as_of"))


class DraftUpdateRequest(_StrictModel):
    """Partial update for a mutable working draft (never mutates existing formal runs)."""

    title: ShortText | None = Field(default=None, description="Updated draft title.")
    description: OptionalText | None = Field(default=None, description="Updated draft description.")
    watchlist_pool_id: Key | None = Field(
        default=None, description="Updated live watchlist pool ID."
    )
    claims: list[ClaimVersionRef] | None = Field(
        default=None, max_length=MAX_CLAIMS_PER_RUN, description="Updated draft claim refs."
    )
    rule_mappings: list[RuleMappingSpec] | None = Field(
        default=None, max_length=MAX_RULES_PER_RUN, description="Updated draft rule mappings."
    )
    metrics: list[MetricVersionSpec] | None = Field(
        default=None, max_length=MAX_METRICS_PER_RUN, description="Updated draft metric specs."
    )
    parameters: dict[str, Any] | None = Field(default=None, description="Updated draft parameters.")
    default_known_as_of: str | None = Field(
        default=None, description="Updated default UTC `known_as_of` cutoff."
    )

    @field_validator("title", "description")
    @classmethod
    def clean_texts(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _check_no_control_chars(value, field_name="draft_text")

    @field_validator("parameters")
    @classmethod
    def validate_params(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return _validate_json_value(value, field_name="draft_parameters")

    @field_validator("default_known_as_of")
    @classmethod
    def normalize_cutoff(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _format_utc(_parse_utc_instant(value, field_name="default_known_as_of"))


class FormalExperimentCreateRequest(_StrictModel):
    """Create an immutable formal strategy experiment locking all 6 inputs."""

    title: ShortText = Field(description="Experiment title.")
    draft_id: Key | None = Field(
        default=None, description="Optional source draft identifier (recorded for provenance only)."
    )
    claims: list[ClaimVersionRef] = Field(
        min_length=1, max_length=MAX_CLAIMS_PER_RUN, description="Locked claim versions (Input #1)."
    )
    rule_mappings: list[RuleMappingSpec] = Field(
        min_length=1, max_length=MAX_RULES_PER_RUN, description="Locked rule mappings (Input #2)."
    )
    sample: FrozenSampleSpec = Field(description="Locked frozen sample snapshot (Input #3).")
    metrics: list[MetricVersionSpec] = Field(
        min_length=1,
        max_length=MAX_METRICS_PER_RUN,
        description="Locked metric versions (Input #4).",
    )
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="Locked experiment parameters (Input #5)."
    )
    known_as_of: str = Field(
        description="Timezone-aware UTC point-in-time knowledge cutoff (Input #6)."
    )
    intervals: list[EvidenceInterval] = Field(
        min_length=1,
        max_length=MAX_INTERVALS_PER_RUN,
        description="Historical intervals and candidate PIT observations to evaluate.",
    )

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        return _check_no_control_chars(value, field_name="experiment_title")

    @field_validator("parameters")
    @classmethod
    def validate_params(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_json_value(value, field_name="experiment_parameters")

    @field_validator("known_as_of")
    @classmethod
    def normalize_known_as_of(cls, value: str) -> str:
        return _format_utc(_parse_utc_instant(value, field_name="known_as_of"))

    @model_validator(mode="after")
    def validate_cross_input_integrity(self) -> Self:
        claim_ids = [c.claim_id for c in self.claims]
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("experiment_claim_duplicate")
        claim_set = set(claim_ids)

        rule_ids = [r.rule_id for r in self.rule_mappings]
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("experiment_rule_duplicate")
        for rule in self.rule_mappings:
            if rule.claim_id not in claim_set:
                raise ValueError("experiment_rule_claim_unresolved")

        metric_ids = [m.metric_id for m in self.metrics]
        if len(metric_ids) != len(set(metric_ids)):
            raise ValueError("experiment_metric_duplicate")

        sample_symbols = {m.symbol for m in self.sample.members}
        interval_ids = [it.interval_id for it in self.intervals]
        if len(interval_ids) != len(set(interval_ids)):
            raise ValueError("experiment_interval_duplicate")
        for interval in self.intervals:
            if interval.symbol not in sample_symbols:
                raise ValueError("experiment_interval_symbol_outside_sample")
        return self


class FormalExperimentRevisionRequest(_StrictModel):
    """Revise any subset of the 6 locked inputs and run a brand-new linked experiment."""

    revision_note: ShortText = Field(
        description="Required explanation of why this revision is being run separately."
    )
    title: ShortText | None = Field(default=None, description="Optional updated title for new run.")
    claims: list[ClaimVersionRef] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CLAIMS_PER_RUN,
        description="Revised claim versions.",
    )
    rule_mappings: list[RuleMappingSpec] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_RULES_PER_RUN,
        description="Revised rule mappings.",
    )
    sample: FrozenSampleSpec | None = Field(default=None, description="Revised frozen sample.")
    metrics: list[MetricVersionSpec] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_METRICS_PER_RUN,
        description="Revised metric versions.",
    )
    parameters: dict[str, Any] | None = Field(default=None, description="Revised parameters.")
    known_as_of: str | None = Field(
        default=None, description="Revised timezone-aware UTC `known_as_of` cutoff."
    )
    intervals: list[EvidenceInterval] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_INTERVALS_PER_RUN,
        description="Revised historical intervals and PIT observations.",
    )

    @field_validator("revision_note", "title")
    @classmethod
    def clean_texts(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _check_no_control_chars(value, field_name="revision_text")

    @field_validator("parameters")
    @classmethod
    def validate_params(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return _validate_json_value(value, field_name="revision_parameters")

    @field_validator("known_as_of")
    @classmethod
    def normalize_cutoff(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _format_utc(_parse_utc_instant(value, field_name="known_as_of"))


# ---------------------------------------------------------------------------
# Pure deterministic PIT evaluation, manifest hashing, replay & comparison
# ---------------------------------------------------------------------------


def _build_canonical_manifest(req: FormalExperimentCreateRequest) -> dict[str, Any]:
    """Build deterministic canonical representation of the 6 locked inputs + frozen intervals."""
    claims = sorted(
        (c.model_dump() for c in req.claims),
        key=lambda item: item["claim_id"],
    )
    rule_mappings = sorted(
        (r.model_dump() for r in req.rule_mappings),
        key=lambda item: item["rule_id"],
    )
    sample = req.sample.model_dump()
    metrics = sorted(
        (m.model_dump() for m in req.metrics),
        key=lambda item: item["metric_id"],
    )
    intervals: list[dict[str, Any]] = []
    for interval in sorted(req.intervals, key=lambda it: it.interval_id):
        obs_list: list[dict[str, Any]] = []
        for obs in sorted(interval.observations, key=lambda o: o.observation_id):
            num, raw_text = _parse_numeric_observation(obs.value)
            obs_list.append(
                {
                    "observation_id": obs.observation_id,
                    "revision": obs.revision,
                    "metric_id": obs.metric_id,
                    "metric_version": obs.metric_version,
                    "unit": obs.unit,
                    "value": num,
                    "raw_value": raw_text,
                    "observed_at": obs.observed_at,
                    "published_at": obs.published_at,
                    "known_at": obs.known_at,
                }
            )
        intervals.append(
            {
                "interval_id": interval.interval_id,
                "symbol": interval.symbol,
                "start_date": interval.start_date,
                "end_date": interval.end_date,
                "observations": obs_list,
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "claims": claims,
        "rule_mappings": rule_mappings,
        "sample": sample,
        "metrics": metrics,
        "parameters": req.parameters,
        "known_as_of": req.known_as_of,
        "intervals": intervals,
    }


def _dedupe_latest_observations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select the latest <= cutoff revision per observation instant using UTC datetimes."""
    latest_by_instant: dict[datetime, dict[str, Any]] = {}
    for row in rows:
        instant_dt = _parse_utc_instant(
            row["observed_at"] or row["published_at"], field_name="observed_at"
        )
        known_dt = _parse_utc_instant(row["known_at"], field_name="known_at")
        pub_dt = _parse_utc_instant(row["published_at"], field_name="published_at")
        rank = (known_dt, pub_dt, row["revision"], row["observation_id"])
        prev = latest_by_instant.get(instant_dt)
        if prev is None:
            latest_by_instant[instant_dt] = row
        else:
            prev_rank = (
                _parse_utc_instant(prev["known_at"], field_name="known_at"),
                _parse_utc_instant(prev["published_at"], field_name="published_at"),
                prev["revision"],
                prev["observation_id"],
            )
            if rank > prev_rank:
                latest_by_instant[instant_dt] = row
    return [latest_by_instant[dt] for dt in sorted(latest_by_instant)]


def _evaluate_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Deterministically evaluate frozen inputs under strict `known_as_of` PIT rules."""
    cutoff = _parse_utc_instant(manifest["known_as_of"], field_name="known_as_of")
    metrics_by_id = {m["metric_id"]: m for m in manifest["metrics"]}

    global_irreproducible_reasons: list[str] = []
    claims_after_cutoff: list[str] = []
    for claim in manifest["claims"]:
        claim_known = _parse_utc_instant(claim["known_at"], field_name="claim_known_at")
        if claim_known > cutoff:
            claims_after_cutoff.append(claim["claim_id"])
    if claims_after_cutoff:
        global_irreproducible_reasons.append("claim_known_after_cutoff")

    sample_frozen = _parse_utc_instant(
        manifest["sample"]["frozen_at"], field_name="sample_frozen_at"
    )
    if sample_frozen > cutoff:
        global_irreproducible_reasons.append("sample_frozen_after_cutoff")

    interval_results: list[dict[str, Any]] = []
    reproducible_ids: list[str] = []
    irreproducible_ids: list[str] = []
    summary_by_metric: dict[str, list[float]] = {}

    for interval in manifest["intervals"]:
        reasons: list[str] = list(global_irreproducible_reasons)
        admitted: list[dict[str, Any]] = []
        excluded_future: list[str] = []
        excluded_unknown: list[str] = []
        excluded_version_mismatch: list[str] = []

        for obs in interval["observations"]:
            spec = metrics_by_id.get(obs["metric_id"])
            if (
                spec is None
                or obs["metric_version"] != spec["metric_version"]
                or obs["unit"] != spec["unit"]
            ):
                excluded_version_mismatch.append(obs["observation_id"])
                continue
            if obs["published_at"] is None or obs["known_at"] is None:
                excluded_unknown.append(obs["observation_id"])
                continue
            pub_dt = _parse_utc_instant(obs["published_at"], field_name="published_at")
            known_dt = _parse_utc_instant(obs["known_at"], field_name="known_at")
            clocks = [pub_dt, known_dt]
            if obs["observed_at"] is not None:
                clocks.append(_parse_utc_instant(obs["observed_at"], field_name="observed_at"))
            if max(clocks) > cutoff:
                excluded_future.append(obs["observation_id"])
                continue
            admitted.append(obs)

        if excluded_version_mismatch and "metric_version_mismatch" not in reasons:
            reasons.append("metric_version_mismatch")
        if excluded_unknown and "unknown_availability_time" not in reasons:
            reasons.append("unknown_availability_time")
        if excluded_future and "future_evidence_excluded" not in reasons:
            reasons.append("future_evidence_excluded")

        computed_metrics: dict[str, Any] = {}
        if global_irreproducible_reasons or not admitted:
            if not admitted and "missing_historical_evidence" not in reasons:
                reasons.append("missing_historical_evidence")
            status: IntervalStatus = "irreproducible"
            irreproducible_ids.append(interval["interval_id"])
        else:
            grouped: dict[str, list[dict[str, Any]]] = {}
            for obs in admitted:
                grouped.setdefault(obs["metric_id"], []).append(obs)

            interval_failed = False
            interval_summary: dict[str, float] = {}
            for metric_id in sorted(grouped):
                spec = metrics_by_id[metric_id]
                ordered = _dedupe_latest_observations(grouped[metric_id])
                if metric_id == MAX_DRAWDOWN.metric_id:
                    try:
                        dd = MAX_DRAWDOWN.calculate(
                            [row["raw_value"] for row in ordered],
                            initial_nav=None,
                            version=spec["metric_version"],
                        )
                    except ValueError:
                        interval_failed = True
                        if "invalid_metric_input" not in reasons:
                            reasons.append("invalid_metric_input")
                        break
                    computed_metrics[metric_id] = {
                        "metric_id": dd.metric_id,
                        "metric_version": dd.version,
                        "unit": spec["unit"],
                        "implementation_sha256": spec["implementation_sha256"],
                        "signed_ratio": dd.signed_ratio,
                        "loss_ratio": dd.loss_ratio,
                        "initial_nav": dd.initial_nav,
                        "peak_index": dd.peak_index,
                        "trough_index": dd.trough_index,
                        "observation_count": len(ordered),
                        "revisions_used": [row["revision"] for row in ordered],
                    }
                    interval_summary[metric_id] = dd.signed_ratio
                else:
                    values = [float(r["value"]) for r in ordered]
                    mean_val = math.fsum(values) / len(values)
                    latest_val = values[-1]
                    computed_metrics[metric_id] = {
                        "metric_id": metric_id,
                        "metric_version": spec["metric_version"],
                        "unit": spec["unit"],
                        "implementation_sha256": spec["implementation_sha256"],
                        "count": len(values),
                        "latest_value": latest_val,
                        "mean_value": mean_val,
                        "min_value": min(values),
                        "max_value": max(values),
                        "revisions_used": [row["revision"] for row in ordered],
                    }
                    interval_summary[metric_id] = latest_val

            if interval_failed:
                computed_metrics = {}
                status = "irreproducible"
                irreproducible_ids.append(interval["interval_id"])
            else:
                for mid, summary_val in interval_summary.items():
                    summary_by_metric.setdefault(mid, []).append(summary_val)
                status = "reproducible"
                reproducible_ids.append(interval["interval_id"])

        interval_results.append(
            {
                "interval_id": interval["interval_id"],
                "symbol": interval["symbol"],
                "start_date": interval["start_date"],
                "end_date": interval["end_date"],
                "status": status,
                "backfilled_with_current_data": False,
                "admitted_observation_ids": [o["observation_id"] for o in admitted],
                "excluded_future_observation_ids": excluded_future,
                "excluded_unknown_time_observation_ids": excluded_unknown,
                "excluded_version_mismatch_observation_ids": excluded_version_mismatch,
                "irreproducible_reasons": reasons if status == "irreproducible" else [],
                "audit_warnings": reasons if status == "reproducible" else [],
                "computed_metrics": computed_metrics,
            }
        )

    if global_irreproducible_reasons or not reproducible_ids:
        reproducibility_status: ReproducibilityStatus = "irreproducible"
    elif irreproducible_ids:
        reproducibility_status = "partially_reproducible"
    else:
        reproducibility_status = "reproducible"

    all_reasons: list[str] = []
    for reason in global_irreproducible_reasons:
        if reason not in all_reasons:
            all_reasons.append(reason)
    for item in interval_results:
        for reason in item["irreproducible_reasons"]:
            if reason not in all_reasons:
                all_reasons.append(reason)

    summary_metrics = {
        metric_id: {
            "metric_id": metric_id,
            "metric_version": metrics_by_id[metric_id]["metric_version"],
            "unit": metrics_by_id[metric_id]["unit"],
            "reproducible_intervals": len(vals),
            "mean": math.fsum(vals) / len(vals),
            "min": min(vals),
            "max": max(vals),
        }
        for metric_id, vals in sorted(summary_by_metric.items())
    }

    return {
        "reproducibility_status": reproducibility_status,
        "reproducible_interval_ids": reproducible_ids,
        "irreproducible_interval_ids": irreproducible_ids,
        "irreproducible_reasons": all_reasons,
        "claims_after_cutoff": claims_after_cutoff,
        "interval_results": interval_results,
        "summary_metrics": summary_metrics,
        "backfilled_with_current_data": False,
        "research_only": True,
        "trading_authorized": False,
        "formal_backtest_certified": False,
    }


def _verify_builtin_implementations(manifest: Mapping[str, Any]) -> None:
    for metric in manifest.get("metrics", []):
        if metric.get("metric_id") == MAX_DRAWDOWN.metric_id and (
            metric.get("metric_version") != MAX_DRAWDOWN.version
            or metric.get("unit") != MAX_DRAWDOWN.unit
            or not hmac.compare_digest(
                str(metric.get("implementation_sha256") or ""),
                _max_drawdown_implementation_sha256(),
            )
        ):
            raise StrategyExperimentError(
                "experiment_replay_mismatch",
                409,
                "Built-in metric implementation or version drifted",
            )


def replay_experiment(
    run_record: Mapping[str, Any],
    *,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Deterministically replay a frozen formal experiment and detect any tamper or drift."""
    try:
        manifest = run_record["locked_inputs"]
        expected_manifest_sha = str(run_record["input_manifest_sha256"])
        expected_result_sha = str(run_record["result_sha256"])
        expected_version = str(run_record["frozen_version"])
        sequence = int(run_record["run_sequence"])
    except (KeyError, TypeError, ValueError) as exc:
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Stored experiment record is incomplete"
        ) from exc

    recomputed_manifest_sha = _sha256_canonical(manifest)
    if not hmac.compare_digest(recomputed_manifest_sha, expected_manifest_sha):
        log.warning("strategy_experiment_replay_manifest_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Locked input manifest digest mismatch"
        )

    expected_version_canonical = f"v{sequence}:{recomputed_manifest_sha}"
    if not hmac.compare_digest(expected_version, expected_version_canonical):
        log.warning("strategy_experiment_replay_version_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Frozen version identity mismatch"
        )

    _verify_builtin_implementations(manifest)
    try:
        recomputed_result = _evaluate_manifest(manifest)
    except (KeyError, TypeError, ValueError) as exc:
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Frozen experiment evaluation failed during replay"
        ) from exc

    recomputed_result_sha = _sha256_canonical(recomputed_result)
    if not hmac.compare_digest(recomputed_result_sha, expected_result_sha):
        log.warning("strategy_experiment_replay_result_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Replayed output digest mismatch"
        )

    if (
        run_record.get("result") != recomputed_result
        or run_record.get("reproducibility_status") != recomputed_result["reproducibility_status"]
    ):
        log.warning("strategy_experiment_replay_payload_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Stored result payload differs from replay"
        )

    return {
        "verified": True,
        "run_id": run_record["run_id"],
        "frozen_version": expected_version,
        "input_manifest_sha256": recomputed_manifest_sha,
        "result_sha256": recomputed_result_sha,
        "reproducibility_status": recomputed_result["reproducibility_status"],
        "replayed_at": _utc_now_iso(clock),
        "research_only": True,
        "trading_authorized": False,
    }


def _primary_metric_value(metric_entry: Mapping[str, Any]) -> float | None:
    if "signed_ratio" in metric_entry:
        return float(metric_entry["signed_ratio"])
    if "latest_value" in metric_entry:
        return float(metric_entry["latest_value"])
    return None


def compare_runs(base_run: Mapping[str, Any], target_run: Mapping[str, Any]) -> dict[str, Any]:
    """Compare two immutable formal experiments across all 6 locked inputs and results."""
    base_in = base_run["locked_inputs"]
    target_in = target_run["locked_inputs"]

    # 1. Claims diff
    base_claims = {c["claim_id"]: c for c in base_in["claims"]}
    target_claims = {c["claim_id"]: c for c in target_in["claims"]}
    claims_changed = []
    for cid in sorted(base_claims.keys() & target_claims.keys()):
        if base_claims[cid] != target_claims[cid]:
            claims_changed.append(
                {
                    "claim_id": cid,
                    "base_version": base_claims[cid]["claim_version"],
                    "target_version": target_claims[cid]["claim_version"],
                    "base_review_state": base_claims[cid]["review_state"],
                    "target_review_state": target_claims[cid]["review_state"],
                    "base_stance": base_claims[cid]["stance"],
                    "target_stance": target_claims[cid]["stance"],
                }
            )
    claims_diff = {
        "added": sorted(target_claims.keys() - base_claims.keys()),
        "removed": sorted(base_claims.keys() - target_claims.keys()),
        "changed": claims_changed,
    }

    # 2. Rule mappings diff
    base_rules = {r["rule_id"]: r for r in base_in["rule_mappings"]}
    target_rules = {r["rule_id"]: r for r in target_in["rule_mappings"]}
    rules_changed = [
        {
            "rule_id": rid,
            "base_version": base_rules[rid]["rule_version"],
            "target_version": target_rules[rid]["rule_version"],
            "base_expression": base_rules[rid]["expression"],
            "target_expression": target_rules[rid]["expression"],
        }
        for rid in sorted(base_rules.keys() & target_rules.keys())
        if base_rules[rid] != target_rules[rid]
    ]
    rule_mappings_diff = {
        "added": sorted(target_rules.keys() - base_rules.keys()),
        "removed": sorted(base_rules.keys() - target_rules.keys()),
        "changed": rules_changed,
    }

    # 3. Sample diff
    base_sample = base_in["sample"]
    target_sample = target_in["sample"]
    base_syms = {m["symbol"] for m in base_sample["members"]}
    target_syms = {m["symbol"] for m in target_sample["members"]}
    sample_diff = {
        "source_pool_changed": base_sample["source_pool_id"] != target_sample["source_pool_id"],
        "pool_version_changed": base_sample["pool_version"] != target_sample["pool_version"],
        "membership_changed": base_sample["membership_sha256"]
        != target_sample["membership_sha256"],
        "added_symbols": sorted(target_syms - base_syms),
        "removed_symbols": sorted(base_syms - target_syms),
        "base_pool_version": base_sample["pool_version"],
        "target_pool_version": target_sample["pool_version"],
    }

    # 4. Metrics diff
    base_metrics = {m["metric_id"]: m for m in base_in["metrics"]}
    target_metrics = {m["metric_id"]: m for m in target_in["metrics"]}
    metrics_changed = [
        {
            "metric_id": mid,
            "base_version": base_metrics[mid]["metric_version"],
            "target_version": target_metrics[mid]["metric_version"],
            "implementation_changed": (
                base_metrics[mid]["implementation_sha256"]
                != target_metrics[mid]["implementation_sha256"]
            ),
        }
        for mid in sorted(base_metrics.keys() & target_metrics.keys())
        if base_metrics[mid] != target_metrics[mid]
    ]
    metrics_diff = {
        "added": sorted(target_metrics.keys() - base_metrics.keys()),
        "removed": sorted(base_metrics.keys() - target_metrics.keys()),
        "changed": metrics_changed,
    }

    # 5. Parameters diff
    base_params = base_in["parameters"]
    target_params = target_in["parameters"]
    all_param_keys = sorted(set(base_params) | set(target_params))
    params_changed = {}
    for k in all_param_keys:
        if k in base_params and k in target_params and base_params[k] != target_params[k]:
            params_changed[k] = {"base": base_params[k], "target": target_params[k]}
    parameters_diff = {
        "added": {k: target_params[k] for k in sorted(set(target_params) - set(base_params))},
        "removed": {k: base_params[k] for k in sorted(set(base_params) - set(target_params))},
        "changed": params_changed,
    }

    # 6. Cutoff diff
    known_as_of_diff = {
        "base": base_in["known_as_of"],
        "target": target_in["known_as_of"],
        "changed": base_in["known_as_of"] != target_in["known_as_of"],
    }

    # Reproducibility & interval metric comparison (never fabricate deltas for irreproducible intervals)
    base_intervals = {it["interval_id"]: it for it in base_run["result"]["interval_results"]}
    target_intervals = {it["interval_id"]: it for it in target_run["result"]["interval_results"]}
    interval_comparisons: list[dict[str, Any]] = []
    for iid in sorted(set(base_intervals) | set(target_intervals)):
        b_it = base_intervals.get(iid)
        t_it = target_intervals.get(iid)
        if b_it is None or t_it is None:
            interval_comparisons.append(
                {
                    "interval_id": iid,
                    "comparable": False,
                    "reason": "interval_present_in_only_one_run",
                    "base_status": b_it["status"] if b_it else None,
                    "target_status": t_it["status"] if t_it else None,
                    "metric_deltas": {},
                }
            )
            continue
        if (
            b_it["symbol"] != t_it["symbol"]
            or b_it["start_date"] != t_it["start_date"]
            or b_it["end_date"] != t_it["end_date"]
        ):
            interval_comparisons.append(
                {
                    "interval_id": iid,
                    "comparable": False,
                    "reason": "interval_definition_changed",
                    "base_status": b_it["status"],
                    "target_status": t_it["status"],
                    "base_window": {
                        "symbol": b_it["symbol"],
                        "start_date": b_it["start_date"],
                        "end_date": b_it["end_date"],
                    },
                    "target_window": {
                        "symbol": t_it["symbol"],
                        "start_date": t_it["start_date"],
                        "end_date": t_it["end_date"],
                    },
                    "metric_deltas": {},
                }
            )
            continue
        if b_it["status"] != "reproducible" or t_it["status"] != "reproducible":
            interval_comparisons.append(
                {
                    "interval_id": iid,
                    "comparable": False,
                    "reason": "irreproducible_in_base_or_target",
                    "base_status": b_it["status"],
                    "target_status": t_it["status"],
                    "base_reasons": b_it["irreproducible_reasons"],
                    "target_reasons": t_it["irreproducible_reasons"],
                    "metric_deltas": {},
                }
            )
            continue
        deltas: dict[str, Any] = {}
        shared_metrics = sorted(set(b_it["computed_metrics"]) & set(t_it["computed_metrics"]))
        for mid in shared_metrics:
            b_metric = b_it["computed_metrics"][mid]
            t_metric = t_it["computed_metrics"][mid]
            if b_metric.get("unit") != t_metric.get("unit"):
                deltas[mid] = {
                    "comparable": False,
                    "reason": "metric_unit_changed",
                    "base_unit": b_metric.get("unit"),
                    "target_unit": t_metric.get("unit"),
                }
                continue
            b_val = _primary_metric_value(b_metric)
            t_val = _primary_metric_value(t_metric)
            if b_val is not None and t_val is not None:
                deltas[mid] = {
                    "comparable": True,
                    "unit": b_metric.get("unit"),
                    "base": b_val,
                    "target": t_val,
                    "delta": t_val - b_val,
                }
        interval_comparisons.append(
            {
                "interval_id": iid,
                "comparable": True,
                "reason": "ok",
                "base_status": b_it["status"],
                "target_status": t_it["status"],
                "metric_deltas": deltas,
            }
        )

    return {
        "base_run_id": base_run["run_id"],
        "target_run_id": target_run["run_id"],
        "base_frozen_version": base_run["frozen_version"],
        "target_frozen_version": target_run["frozen_version"],
        "same_lineage": base_run["root_run_id"] == target_run["root_run_id"],
        "input_diffs": {
            "claims": claims_diff,
            "rule_mappings": rule_mappings_diff,
            "sample": sample_diff,
            "metrics": metrics_diff,
            "parameters": parameters_diff,
            "known_as_of": known_as_of_diff,
        },
        "reproducibility_diff": {
            "base_status": base_run["result"]["reproducibility_status"],
            "target_status": target_run["result"]["reproducibility_status"],
            "changed": (
                base_run["result"]["reproducibility_status"]
                != target_run["result"]["reproducibility_status"]
            ),
        },
        "interval_comparisons": interval_comparisons,
        "research_only": True,
        "trading_authorized": False,
    }


# ---------------------------------------------------------------------------
# Thread-safe atomic account-scoped JSON store (zero DB migration)
# ---------------------------------------------------------------------------


class StrategyExperimentStore:
    """Atomic JSON store for drafts and immutable formal strategy experiments."""

    def __init__(self, root: Path, *, clock: Callable[[], float] = time.time):
        self.root = Path(root).absolute()
        self.path = self.root / "strategy_experiments.json"
        self.clock = clock
        self._lock = threading.RLock()

    def _ensure_safe_root(self) -> None:
        if ".." in self.root.parts:
            raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)
        for parent in (*reversed(self.root.parents), self.root):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)

    def _load_locked(self) -> dict[str, Any]:
        self._ensure_safe_root()
        if not self.path.exists() and not self.path.is_symlink():
            return {
                "schema_version": SCHEMA_VERSION,
                "bound_subject": None,
                "drafts": {},
                "runs": {},
                "idempotency": {},
            }
        info = self.path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            log.error("strategy_experiments_read_failed", error_type=type(exc).__name__)
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503) from exc
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("drafts", {}), dict)
            or not isinstance(data.get("runs", {}), dict)
            or not isinstance(data.get("idempotency", {}), dict)
        ):
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503)
        drafts = dict(data.get("drafts", {}))
        runs = dict(data.get("runs", {}))
        idempotency = dict(data.get("idempotency", {}))
        if (
            not all(isinstance(v, dict) for v in drafts.values())
            or not all(isinstance(v, dict) for v in runs.values())
            or not all(isinstance(v, dict) for v in idempotency.values())
        ):
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503)
        bound = data.get("bound_subject")
        if bound is not None and (
            not isinstance(bound, str) or not _PRINCIPAL_ID_RE.fullmatch(bound)
        ):
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503)
        return {
            "schema_version": SCHEMA_VERSION,
            "bound_subject": bound,
            "drafts": drafts,
            "runs": runs,
            "idempotency": idempotency,
        }

    def _enforce_store_tenant_binding(
        self, state: dict[str, Any], principal: AuthorizedPrincipal
    ) -> None:
        if not tenant_policy.enabled():
            return
        bound = state.get("bound_subject")
        if bound is None:
            for collection in (state.get("drafts", {}), state.get("runs", {})):
                for record in collection.values():
                    owner = record.get("owner_subject")
                    if isinstance(owner, str) and not hmac.compare_digest(owner, principal.subject):
                        log.warning("strategy_experiment_store_subject_mismatch")
                        raise StrategyExperimentError(
                            "tenant_store_mismatch",
                            403,
                            "Experiment store contains records belonging to a different tenant subject",
                        )
            state["bound_subject"] = principal.subject
        elif not hmac.compare_digest(bound, principal.subject):
            log.warning("strategy_experiment_store_subject_mismatch")
            raise StrategyExperimentError(
                "tenant_store_mismatch",
                403,
                "Experiment store belongs to a different tenant subject",
            )

    def _save_locked(self, state: dict[str, Any]) -> None:
        self._ensure_safe_root()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.is_symlink():
            raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.path.name}-", dir=self.root)
        descriptor_open = True
        try:
            if os.name == "posix":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                descriptor_open = False
                json.dump(state, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, self.path)
        finally:
            if descriptor_open:
                with contextlib.suppress(OSError):
                    os.close(fd)
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)

    @staticmethod
    def _owns(record: Mapping[str, Any], principal: AuthorizedPrincipal) -> bool:
        return (
            record.get("owner_subject") == principal.subject
            and record.get("workspace_id") == principal.workspace_id
        )

    @staticmethod
    def _check_principal(principal: Any) -> AuthorizedPrincipal:
        if not isinstance(principal, AuthorizedPrincipal):
            log.warning("strategy_experiment_principal_rejected")
            raise StrategyExperimentError(
                "principal_invalid", 403, "Server-injected AuthorizedPrincipal is required"
            )
        _enforce_tenant_binding(principal)
        return principal

    # -- Working drafts (mutable, follow live upstream objects) --

    def create_draft(
        self, principal: AuthorizedPrincipal, payload: DraftCreateRequest
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        now = _utc_now_iso(self.clock)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            if len(state["drafts"]) >= MAX_DRAFTS:
                raise StrategyExperimentError("strategy_draft_limit_reached", 409)
            draft_id = f"drf_{uuid.uuid4().hex[:16]}"
            record = {
                "draft_id": draft_id,
                "owner_subject": principal.subject,
                "workspace_id": principal.workspace_id,
                "title": payload.title,
                "description": payload.description,
                "watchlist_pool_id": payload.watchlist_pool_id,
                "claims": [c.model_dump() for c in payload.claims],
                "rule_mappings": [r.model_dump() for r in payload.rule_mappings],
                "metrics": [m.model_dump() for m in payload.metrics],
                "parameters": payload.parameters,
                "default_known_as_of": payload.default_known_as_of,
                "revision": 1,
                "created_at": now,
                "updated_at": now,
                "research_only": True,
            }
            state["drafts"][draft_id] = record
            self._save_locked(state)
            log.info("strategy_experiment_draft_created", draft_id=draft_id)
            return json.loads(_canonical_json(record))

    def list_drafts(self, principal: AuthorizedPrincipal) -> list[dict[str, Any]]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        items = [
            json.loads(_canonical_json(rec))
            for rec in state["drafts"].values()
            if self._owns(rec, principal)
        ]
        items.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
        return items

    def get_draft(self, principal: AuthorizedPrincipal, draft_id: str) -> dict[str, Any]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        rec = state["drafts"].get(draft_id)
        if not rec or not self._owns(rec, principal):
            raise StrategyExperimentError("strategy_draft_not_found", 404)
        return json.loads(_canonical_json(rec))

    def update_draft(
        self, principal: AuthorizedPrincipal, draft_id: str, patch: DraftUpdateRequest
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        now = _utc_now_iso(self.clock)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            rec = state["drafts"].get(draft_id)
            if not rec or not self._owns(rec, principal):
                raise StrategyExperimentError("strategy_draft_not_found", 404)
            updated = dict(rec)
            if patch.title is not None:
                updated["title"] = patch.title
            if patch.description is not None:
                updated["description"] = patch.description
            if patch.watchlist_pool_id is not None:
                updated["watchlist_pool_id"] = patch.watchlist_pool_id
            if patch.claims is not None:
                updated["claims"] = [c.model_dump() for c in patch.claims]
            if patch.rule_mappings is not None:
                updated["rule_mappings"] = [r.model_dump() for r in patch.rule_mappings]
            if patch.metrics is not None:
                updated["metrics"] = [m.model_dump() for m in patch.metrics]
            if patch.parameters is not None:
                updated["parameters"] = patch.parameters
            if patch.default_known_as_of is not None:
                updated["default_known_as_of"] = patch.default_known_as_of
            updated["revision"] = int(updated.get("revision", 1)) + 1
            updated["updated_at"] = now
            state["drafts"][draft_id] = updated
            self._save_locked(state)
            log.info(
                "strategy_experiment_draft_updated",
                draft_id=draft_id,
                revision=updated["revision"],
            )
            return json.loads(_canonical_json(updated))

    # -- Formal immutable runs (6 locked inputs) --

    def _create_run_locked(
        self,
        state: dict[str, Any],
        *,
        principal: AuthorizedPrincipal,
        request: FormalExperimentCreateRequest,
        parent_run_id: str | None,
        root_run_id: str | None,
        run_sequence: int,
        revision_note: str | None,
        idempotency_scope: str | None,
        idempotency_key: str | None,
        before_persist_check: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        manifest = _build_canonical_manifest(request)
        manifest_sha = _sha256_canonical(manifest)
        req_fingerprint = _sha256_canonical(
            {
                "title": request.title,
                "draft_id": request.draft_id,
                "parent_run_id": parent_run_id,
                "revision_note": revision_note,
                "manifest_sha256": manifest_sha,
            }
        )

        idem_slot: str | None = None
        if idempotency_key is not None:
            clean_key = idempotency_key.strip()
            if not clean_key or len(clean_key) > 128 or any(ord(ch) < 32 for ch in clean_key):
                raise StrategyExperimentError("idempotency_key_invalid", 422)
            idem_slot = _sha256_canonical(
                {
                    "subject": principal.subject,
                    "workspace_id": principal.workspace_id,
                    "scope": idempotency_scope or "create_run",
                    "key": clean_key,
                }
            )
            existing_idem = state["idempotency"].get(idem_slot)
            if existing_idem is not None:
                if existing_idem["fingerprint"] != req_fingerprint:
                    raise StrategyExperimentError("idempotency_key_conflict", 409)
                prior = state["runs"].get(existing_idem["run_id"])
                if prior and self._owns(prior, principal):
                    return json.loads(_canonical_json(prior))
                raise StrategyExperimentError("idempotency_key_conflict", 409)

        if len(state["runs"]) >= MAX_RUNS:
            raise StrategyExperimentError("strategy_run_limit_reached", 409)

        result = _evaluate_manifest(manifest)
        result_sha = _sha256_canonical(result)
        run_id = f"exp_{uuid.uuid4().hex[:16]}"
        frozen_version = f"v{run_sequence}:{manifest_sha}"
        now = _utc_now_iso(self.clock)

        if before_persist_check is not None:
            before_persist_check()

        record = {
            "run_id": run_id,
            "root_run_id": root_run_id or run_id,
            "parent_run_id": parent_run_id,
            "run_sequence": run_sequence,
            "frozen_version": frozen_version,
            "status": "active",
            "title": request.title,
            "draft_id": request.draft_id,
            "revision_note": revision_note,
            "owner_subject": principal.subject,
            "workspace_id": principal.workspace_id,
            "created_at": now,
            "locked_inputs": manifest,
            "input_manifest_sha256": manifest_sha,
            "result": result,
            "result_sha256": result_sha,
            "reproducibility_status": result["reproducibility_status"],
            "research_only": True,
            "trading_authorized": False,
            "formal_backtest_certified": False,
        }
        state["runs"][run_id] = record
        if idem_slot is not None:
            if len(state["idempotency"]) >= MAX_IDEMPOTENCY_KEYS:
                oldest = next(iter(state["idempotency"]))
                state["idempotency"].pop(oldest, None)
            state["idempotency"][idem_slot] = {
                "fingerprint": req_fingerprint,
                "run_id": run_id,
                "created_at": now,
            }
        self._save_locked(state)
        log.info(
            "strategy_experiment_run_created",
            run_id=run_id,
            parent_run_id=parent_run_id,
            run_sequence=run_sequence,
            reproducibility_status=result["reproducibility_status"],
        )
        return json.loads(_canonical_json(record))

    def create_run(
        self,
        principal: AuthorizedPrincipal,
        request: FormalExperimentCreateRequest,
        *,
        idempotency_key: str | None = None,
        watchlist_resolver: WatchlistReplayFn | None = None,
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        effective_request = request
        before_persist_check: Callable[[], None] | None = None
        if WATCHLIST_EXECUTION_PARAM in request.parameters:
            execution_id = _validate_watchlist_execution_id(
                request.parameters[WATCHLIST_EXECUTION_PARAM]
            )
            authoritative = _verify_watchlist_sample_against_market(
                principal=principal,
                sample=request.sample,
                execution_id=execution_id,
                watchlist_resolver=watchlist_resolver,
            )
            effective_request = request.model_copy(update={"sample": authoritative})

            def _recheck_watchlist_before_persist() -> None:
                _verify_watchlist_sample_against_market(
                    principal=principal,
                    sample=authoritative,
                    execution_id=execution_id,
                    watchlist_resolver=watchlist_resolver,
                )

            before_persist_check = _recheck_watchlist_before_persist

        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            if effective_request.draft_id is not None:
                draft = state["drafts"].get(effective_request.draft_id)
                if not draft or not self._owns(draft, principal):
                    raise StrategyExperimentError("strategy_draft_not_found", 404)
            return self._create_run_locked(
                state,
                principal=principal,
                request=effective_request,
                parent_run_id=None,
                root_run_id=None,
                run_sequence=1,
                revision_note=None,
                idempotency_scope="create_run",
                idempotency_key=idempotency_key,
                before_persist_check=before_persist_check,
            )

    def list_runs(
        self, principal: AuthorizedPrincipal, *, root_run_id: str | None = None
    ) -> list[dict[str, Any]]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        items = []
        for rec in state["runs"].values():
            if not self._owns(rec, principal):
                continue
            if root_run_id and rec.get("root_run_id") != root_run_id:
                continue
            items.append(json.loads(_canonical_json(rec)))
        items.sort(key=lambda r: (r.get("created_at", ""), r.get("run_sequence", 0)), reverse=True)
        return items

    def get_run(self, principal: AuthorizedPrincipal, run_id: str) -> dict[str, Any]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        rec = state["runs"].get(run_id)
        if not rec or not self._owns(rec, principal):
            raise StrategyExperimentError("strategy_run_not_found", 404)
        return json.loads(_canonical_json(rec))

    def set_run_status(
        self,
        principal: AuthorizedPrincipal,
        run_id: str,
        status: RunLifecycleStatus,
    ) -> dict[str, Any]:
        """Transition lifecycle status (`active` / `archived` / `revoked`) without altering frozen inputs/results."""
        principal = self._check_principal(principal)
        if status not in {"active", "archived", "revoked"}:
            raise StrategyExperimentError("invalid_run_status", 422)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            rec = state["runs"].get(run_id)
            if not rec or not self._owns(rec, principal):
                raise StrategyExperimentError("strategy_run_not_found", 404)
            updated = dict(rec)
            updated["status"] = status
            state["runs"][run_id] = updated
            self._save_locked(state)
            log.info("strategy_experiment_run_status_updated", run_id=run_id, status=status)
            return json.loads(_canonical_json(updated))

    def replay_run(self, principal: AuthorizedPrincipal, run_id: str) -> dict[str, Any]:
        principal = self._check_principal(principal)
        rec = self.get_run(principal, run_id)
        return replay_experiment(rec, clock=self.clock)

    def revise_and_rerun(
        self,
        principal: AuthorizedPrincipal,
        base_run_id: str,
        revision: FormalExperimentRevisionRequest,
        *,
        idempotency_key: str | None = None,
        watchlist_resolver: WatchlistReplayFn | None = None,
    ) -> dict[str, Any]:
        """Create a brand-new immutable experiment linked to `base_run_id`, leaving `base_run` untouched."""
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            base = state["runs"].get(base_run_id)
            if not base or not self._owns(base, principal):
                raise StrategyExperimentError("strategy_run_not_found", 404)
            base_in = base["locked_inputs"]

            merged_claims = (
                [c.model_dump() for c in revision.claims]
                if revision.claims is not None
                else base_in["claims"]
            )
            merged_rules = (
                [r.model_dump() for r in revision.rule_mappings]
                if revision.rule_mappings is not None
                else base_in["rule_mappings"]
            )
            merged_sample = (
                revision.sample.model_dump() if revision.sample is not None else base_in["sample"]
            )
            merged_metrics = (
                [m.model_dump() for m in revision.metrics]
                if revision.metrics is not None
                else base_in["metrics"]
            )
            merged_params = (
                revision.parameters if revision.parameters is not None else base_in["parameters"]
            )
            merged_cutoff = (
                revision.known_as_of if revision.known_as_of is not None else base_in["known_as_of"]
            )
            if revision.intervals is not None:
                merged_intervals = [it.model_dump() for it in revision.intervals]
            else:
                merged_intervals = [
                    {
                        "interval_id": it["interval_id"],
                        "symbol": it["symbol"],
                        "start_date": it["start_date"],
                        "end_date": it["end_date"],
                        "observations": [
                            {
                                "observation_id": o["observation_id"],
                                "revision": o["revision"],
                                "metric_id": o["metric_id"],
                                "metric_version": o["metric_version"],
                                "unit": o["unit"],
                                "value": o["raw_value"],
                                "observed_at": o["observed_at"],
                                "published_at": o["published_at"],
                                "known_at": o["known_at"],
                            }
                            for o in it["observations"]
                        ],
                    }
                    for it in base_in["intervals"]
                ]

            try:
                new_req = FormalExperimentCreateRequest.model_validate(
                    {
                        "title": revision.title or base["title"],
                        "draft_id": base.get("draft_id"),
                        "claims": merged_claims,
                        "rule_mappings": merged_rules,
                        "sample": merged_sample,
                        "metrics": merged_metrics,
                        "parameters": merged_params,
                        "known_as_of": merged_cutoff,
                        "intervals": merged_intervals,
                    }
                )
            except Exception as exc:
                raise StrategyExperimentError("strategy_revision_invalid", 422, str(exc)) from exc

            base_has_wl = WATCHLIST_EXECUTION_PARAM in base_in["parameters"]
            merged_has_wl = WATCHLIST_EXECUTION_PARAM in new_req.parameters
            before_persist_check: Callable[[], None] | None = None

            if base_has_wl:
                if not merged_has_wl or new_req.parameters.get(WATCHLIST_EXECUTION_PARAM) is None:
                    log.warning(
                        "strategy_experiment_revision_missing_watchlist_execution_id",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_id_required",
                        422,
                        "Revising a watchlist-backed experiment cannot drop watchlist_execution_id",
                    )
                merged_exec_id = _validate_watchlist_execution_id(
                    new_req.parameters[WATCHLIST_EXECUTION_PARAM]
                )
                base_exec_id = _validate_watchlist_execution_id(
                    base_in["parameters"][WATCHLIST_EXECUTION_PARAM]
                )
                switching_execution = not hmac.compare_digest(merged_exec_id, base_exec_id)
                if switching_execution and revision.sample is None:
                    log.warning(
                        "strategy_experiment_revision_impersonation_denied",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_impersonation",
                        409,
                        "Cannot substitute another watchlist_execution_id for the inherited sample",
                    )
                authoritative = _verify_watchlist_sample_against_market(
                    principal=principal,
                    sample=new_req.sample,
                    execution_id=merged_exec_id,
                    watchlist_resolver=watchlist_resolver,
                )
                if switching_execution and _sample_identity_tuple(
                    authoritative.model_dump()
                ) == _sample_identity_tuple(base_in["sample"]):
                    log.warning(
                        "strategy_experiment_revision_impersonation_denied",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_impersonation",
                        409,
                        "Cannot impersonate the original frozen sample with another watchlist_execution_id",
                    )
                new_req = new_req.model_copy(update={"sample": authoritative})

                def _recheck_revised_watchlist() -> None:
                    _verify_watchlist_sample_against_market(
                        principal=principal,
                        sample=authoritative,
                        execution_id=merged_exec_id,
                        watchlist_resolver=watchlist_resolver,
                    )

                before_persist_check = _recheck_revised_watchlist
            elif merged_has_wl:
                merged_exec_id = _validate_watchlist_execution_id(
                    new_req.parameters[WATCHLIST_EXECUTION_PARAM]
                )
                if revision.sample is None:
                    log.warning(
                        "strategy_experiment_revision_impersonation_denied",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_impersonation",
                        409,
                        "Cannot attach a watchlist_execution_id without providing its frozen sample",
                    )
                authoritative = _verify_watchlist_sample_against_market(
                    principal=principal,
                    sample=new_req.sample,
                    execution_id=merged_exec_id,
                    watchlist_resolver=watchlist_resolver,
                )
                new_req = new_req.model_copy(update={"sample": authoritative})

                def _recheck_attached_watchlist() -> None:
                    _verify_watchlist_sample_against_market(
                        principal=principal,
                        sample=authoritative,
                        execution_id=merged_exec_id,
                        watchlist_resolver=watchlist_resolver,
                    )

                before_persist_check = _recheck_attached_watchlist

            lineage_runs = [
                r
                for r in state["runs"].values()
                if self._owns(r, principal) and r.get("root_run_id") == base["root_run_id"]
            ]
            next_seq = max((int(r.get("run_sequence", 1)) for r in lineage_runs), default=1) + 1
            return self._create_run_locked(
                state,
                principal=principal,
                request=new_req,
                parent_run_id=base["run_id"],
                root_run_id=base["root_run_id"],
                run_sequence=next_seq,
                revision_note=revision.revision_note,
                idempotency_scope=f"revise:{base_run_id}",
                idempotency_key=idempotency_key,
                before_persist_check=before_persist_check,
            )

    def compare_runs(
        self, principal: AuthorizedPrincipal, base_run_id: str, target_run_id: str
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        base_run = self.get_run(principal, base_run_id)
        target_run = self.get_run(principal, target_run_id)
        return compare_runs(base_run, target_run)

    def verify_experiment_access(
        self,
        *,
        principal: AuthorizedPrincipal,
        experiment_id: str,
        frozen_version: str,
        require_fully_reproducible: bool = False,
        revocation_check: Callable[[AuthorizedPrincipal], bool] | None = None,
    ) -> ExperimentAccessVerdict:
        """Delegate to the public server-side verification entrypoint."""
        return verify_experiment_access(
            self,
            principal=principal,
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            require_fully_reproducible=require_fully_reproducible,
            revocation_check=revocation_check,
        )


def _check_revocation(
    principal: AuthorizedPrincipal,
    revocation_check: Callable[[AuthorizedPrincipal], bool] | None,
) -> None:
    _enforce_tenant_binding(principal)
    if revocation_check is None:
        return
    try:
        still_authorized = bool(revocation_check(principal))
    except Exception as exc:
        log.warning(
            "strategy_experiment_revocation_check_failed",
            error_type=type(exc).__name__,
        )
        raise StrategyExperimentError(
            "principal_revoked", 403, "Principal authorization could not be confirmed"
        ) from exc
    if not still_authorized:
        log.warning("strategy_experiment_principal_revoked")
        raise StrategyExperimentError(
            "principal_revoked", 403, "Principal authorization has been revoked"
        )


def verify_experiment_access(
    store: StrategyExperimentStore,
    *,
    principal: AuthorizedPrincipal,
    experiment_id: str,
    frozen_version: str,
    require_fully_reproducible: bool = False,
    revocation_check: Callable[[AuthorizedPrincipal], bool] | None = None,
) -> ExperimentAccessVerdict:
    """Public server-side verification entrypoint for Harness R29.8 and downstream services.

    Verifies visibility and validity of a formal strategy experiment for a verified
    server-side `AuthorizedPrincipal` (`subject`, `workspace_id`, optional `generation`),
    `experiment_id`, and exact `frozen_version`.

    Security guarantees (fail-closed):
    - `principal` must be an `AuthorizedPrincipal` constructed from server/tenant-backend
      bindings; client-supplied identity or sponsor/owner delegation is rejected (403).
    - In tenant mode (`RWB_TENANT_MODE=1`), checks live `RWB_TENANT_GATEWAY_KEY_FILE`,
      `RWB_TENANT_USER`, `RWB_TENANT_WORKSPACE` (default `"research"`), `RWB_TENANT_GENERATION`,
      and store `bound_subject` both before lookup and before returning the verdict.
    - Optional `revocation_check(principal)` runs before and after replay to catch mid-flight
      account/grant revocation; returning False or raising fails closed with 403 `principal_revoked`.
    - Non-existent experiments, other-subject experiments, and other-workspace experiments all
      return the identical fail-closed verdict (`visible=False, valid=False,
      reason="experiment_not_visible"`) with zero metadata leakage.
    - For visible records, checks lifecycle status (`active`), constant-time `frozen_version`
      match, full deterministic `replay_experiment()` integrity verification, and reproducibility.
    """
    if not isinstance(principal, AuthorizedPrincipal):
        log.warning("strategy_experiment_verify_principal_invalid")
        raise StrategyExperimentError(
            "principal_invalid", 403, "Server-injected AuthorizedPrincipal is required"
        )
    _check_revocation(principal, revocation_check)
    checked_at = _utc_now_iso(store.clock)

    if (
        not isinstance(experiment_id, str)
        or not _KEY_RE.fullmatch(experiment_id)
        or not isinstance(frozen_version, str)
        or not _FROZEN_VERSION_RE.fullmatch(frozen_version)
    ):
        return ExperimentAccessVerdict(
            visible=False,
            valid=False,
            integrity_ok=False,
            reason="invalid_reference",
            experiment_id=str(experiment_id or ""),
            frozen_version=str(frozen_version or ""),
            checked_at=checked_at,
        )

    with store._lock:
        state = store._load_locked()
        store._enforce_store_tenant_binding(state, principal)
        raw_record = state["runs"].get(experiment_id)
        if not raw_record or not store._owns(raw_record, principal):
            return ExperimentAccessVerdict(
                visible=False,
                valid=False,
                integrity_ok=False,
                reason="experiment_not_visible",
                experiment_id=experiment_id,
                frozen_version=frozen_version,
                checked_at=checked_at,
            )
        record = json.loads(_canonical_json(raw_record))

    if record.get("status", "active") != "active":
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=False,
            reason="experiment_inactive",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=record.get("reproducibility_status"),
            input_manifest_sha256=record.get("input_manifest_sha256"),
            result_sha256=record.get("result_sha256"),
            known_as_of=record.get("locked_inputs", {}).get("known_as_of"),
            owner_subject=record.get("owner_subject"),
            workspace_id=record.get("workspace_id"),
            checked_at=checked_at,
        )

    stored_version = str(record.get("frozen_version") or "")
    if not hmac.compare_digest(stored_version, frozen_version):
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=False,
            reason="frozen_version_mismatch",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=record.get("reproducibility_status"),
            input_manifest_sha256=record.get("input_manifest_sha256"),
            result_sha256=record.get("result_sha256"),
            known_as_of=record.get("locked_inputs", {}).get("known_as_of"),
            owner_subject=record.get("owner_subject"),
            workspace_id=record.get("workspace_id"),
            checked_at=checked_at,
        )

    try:
        replayed = replay_experiment(record, clock=store.clock)
    except StrategyExperimentError:
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=False,
            reason="experiment_integrity_invalid",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=record.get("reproducibility_status"),
            input_manifest_sha256=record.get("input_manifest_sha256"),
            result_sha256=record.get("result_sha256"),
            known_as_of=record.get("locked_inputs", {}).get("known_as_of"),
            owner_subject=record.get("owner_subject"),
            workspace_id=record.get("workspace_id"),
            checked_at=checked_at,
        )

    # Second revocation & tenant-binding check after replay (prevents TOCTOU revocation bypass)
    _check_revocation(principal, revocation_check)

    repro_status: ReproducibilityStatus = replayed["reproducibility_status"]
    if repro_status == "irreproducible":
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=True,
            reason="experiment_irreproducible",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=repro_status,
            input_manifest_sha256=replayed["input_manifest_sha256"],
            result_sha256=replayed["result_sha256"],
            known_as_of=record["locked_inputs"]["known_as_of"],
            owner_subject=record["owner_subject"],
            workspace_id=record["workspace_id"],
            checked_at=checked_at,
        )

    if require_fully_reproducible and repro_status != "reproducible":
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=True,
            reason="experiment_partially_reproducible",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=repro_status,
            input_manifest_sha256=replayed["input_manifest_sha256"],
            result_sha256=replayed["result_sha256"],
            known_as_of=record["locked_inputs"]["known_as_of"],
            owner_subject=record["owner_subject"],
            workspace_id=record["workspace_id"],
            checked_at=checked_at,
        )

    return ExperimentAccessVerdict(
        visible=True,
        valid=True,
        integrity_ok=True,
        reason="ok",
        experiment_id=experiment_id,
        frozen_version=frozen_version,
        reproducibility_status=repro_status,
        input_manifest_sha256=replayed["input_manifest_sha256"],
        result_sha256=replayed["result_sha256"],
        known_as_of=record["locked_inputs"]["known_as_of"],
        owner_subject=record["owner_subject"],
        workspace_id=record["workspace_id"],
        checked_at=checked_at,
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
        verdict = verify_experiment_access(
            store,
            principal=principal,
            experiment_id=run_id,
            frozen_version=frozen_version,
            require_fully_reproducible=require_fully_reproducible,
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
