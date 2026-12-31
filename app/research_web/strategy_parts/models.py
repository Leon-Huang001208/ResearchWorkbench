"""Strict Pydantic v2 request/snapshot models and authoritative watchlist verification."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from core.observability import get_logger

from .common import (
    _KEY_RE,
    _SHA256_RE,
    _WATCHLIST_EXECUTION_ID_RE,
    MAX_CLAIMS_PER_RUN,
    MAX_INTERVALS_PER_RUN,
    MAX_METRICS_PER_RUN,
    MAX_OBSERVATIONS_PER_INTERVAL,
    MAX_RULES_PER_RUN,
    MAX_SAMPLE_MEMBERS,
    WATCHLIST_EXECUTION_PURPOSE,
    ClaimReviewState,
    ClaimStance,
    ClaimStatus,
    IsoDateStr,
    Key,
    MediumText,
    OptionalText,
    RuleMappingType,
    Sha256Hex,
    ShortText,
    StrategyExperimentError,
    WatchlistReplayFn,
    _check_no_control_chars,
    _format_utc,
    _parse_iso_date,
    _parse_numeric_observation,
    _parse_utc_instant,
    _sha256_canonical,
    _validate_json_value,
)

if TYPE_CHECKING:
    from ..strategy_experiments import AuthorizedPrincipal

log = get_logger(__name__)


def _facade() -> Any:
    from .. import strategy_experiments

    return strategy_experiments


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
        se = _facade()
        max_dd = se.MAX_DRAWDOWN
        if self.metric_id == max_dd.metric_id:
            if self.metric_version != max_dd.version or self.unit != max_dd.unit:
                raise ValueError("builtin_metric_version_unsupported")
            expected_impl = se._max_drawdown_implementation_sha256()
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
