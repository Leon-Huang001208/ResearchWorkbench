"""Shared constants, types, errors, hashing, and validation primitives for strategy experiments."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import re
import time
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from ..analytics_drawdown import MAX_DRAWDOWN, DrawdownResult, MaxDrawdown, _positive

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
    "_WATCHLIST_EXECUTION_ID_RE",
    "ClaimReviewState",
    "ClaimStance",
    "ClaimStatus",
    "DrawdownResult",
    "IntervalStatus",
    "IsoDateStr",
    "Key",
    "MaxDrawdown",
    "MediumText",
    "OptionalText",
    "ReproducibilityStatus",
    "RuleMappingType",
    "RunLifecycleStatus",
    "Sha256Hex",
    "ShortText",
    "StrategyExperimentError",
    "WatchlistExecutionResolver",
    "WatchlistReplayFn",
    "_canonical_json",
    "_check_no_control_chars",
    "_format_utc",
    "_max_drawdown_implementation_sha256",
    "_parse_iso_date",
    "_parse_numeric_observation",
    "_parse_utc_instant",
    "_positive",
    "_sha256_canonical",
    "_sha256_text",
    "_utc_now_iso",
    "_validate_json_value",
]
