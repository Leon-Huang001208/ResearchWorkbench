"""Evaluate one authorized cross-section of preprocessed, versioned factor values."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import StatisticsError, correlation
from typing import Literal

import pandas as pd

from core.contracts.factors import FactorDefinition, FactorDirection
from core.observability import get_logger

log = get_logger(__name__)
Purpose = Literal["forward_return", "risk_exposure"]


@dataclass(frozen=True)
class FactorPair:
    subject: str
    value: float | None
    available_at: datetime | None
    target: float | None
    target_start: datetime | None
    target_end: datetime | None
    target_known_at: datetime | None


@dataclass(frozen=True)
class FactorReview:
    factor_id: str
    version: str
    direction: FactorDirection
    purpose: Purpose
    sample_version: str
    signal_at: datetime
    evaluated_at: datetime
    horizon_days: int | None
    sample_size: int
    coverage: float
    excluded: tuple[tuple[str, str], ...]
    reason: str | None
    ic: float | None
    rank_ic: float | None
    exposure_correlation: float | None


def _utc(t: datetime) -> datetime:
    if not isinstance(t, datetime) or t.utcoffset() is None:
        raise ValueError("factor_timezone_required")
    return t.astimezone(UTC)


def _reason(row: FactorPair, signal: datetime, cutoff: datetime, purpose: Purpose) -> str | None:
    for v in (row.value, row.target):
        if type(v) is int and float(v) != v:
            raise ValueError("factor_integer_precision")
        if v is not None and (type(v) not in (int, float) or not math.isfinite(v)):
            raise ValueError("factor_nonfinite")
    if row.value is None or row.available_at is None:
        return "factor_missing"
    if _utc(row.available_at) > signal:
        return "factor_late"
    if (
        row.target is None
        or row.target_known_at is None
        or row.target_start is None
        or row.target_end is None
    ):
        return "target_missing"
    known = _utc(row.target_known_at)
    if known > cutoff:
        return "target_unavailable"
    start, end = _utc(row.target_start), _utc(row.target_end)
    if purpose == "forward_return":
        if not signal <= start < end <= known:
            return "target_clock_mismatch"
    elif not start == end <= known <= signal:
        return "target_clock_mismatch"
    return None


def _scaled(values: list[float]) -> list[float]:
    # Keep the product of sums of squares in range without shifting ranks.
    exponent = math.frexp(max(map(abs, values)))[1]
    scaled = [math.ldexp(v, -exponent) for v in values]
    # Remove a common offset before the mean rounds away small deviations.
    low, high = min(scaled), max(scaled)
    origin = low if low > 0 else min(high, 0.0)
    return [v - origin for v in scaled]


def _ranks(values: list[float]) -> list[float]:
    return pd.Series(values, dtype="float64").rank(method="average").tolist()


def review_factor(
    definition: FactorDefinition,
    rows: Sequence[FactorPair],
    *,
    purpose: Purpose,
    sample_version: str,
    signal_at: datetime,
    evaluated_at: datetime,
) -> FactorReview:
    """Report raw signed associations. Caller supplies the full universe and aligned targets."""
    try:
        definition = FactorDefinition.model_validate(vars(definition), strict=True)
        signal, cutoff = _utc(signal_at), _utc(evaluated_at)
        if purpose not in ("risk_exposure", "forward_return") or cutoff < signal:
            raise ValueError("factor_review_invalid")
        forward = purpose == "forward_return"
        if forward and not definition.horizon_days:
            raise ValueError("factor_horizon_missing")
        subjects = [row.subject for row in rows]
        if (
            not subjects
            or any(
                not isinstance(s, str) or not s or s.strip() != s
                for s in [definition.factor_id, definition.version, sample_version, *subjects]
            )
            or len(set(subjects)) != len(subjects)
        ):
            raise ValueError("factor_sample_invalid")
        excluded = []
        x: list[float] = []
        y: list[float] = []
        for row in sorted(rows, key=lambda r: r.subject):
            problem = _reason(row, signal, cutoff, purpose)
            if problem:
                excluded.append((row.subject, problem))
            elif row.value is not None and row.target is not None:
                x.append(row.value)
                y.append(row.target)
        reason = None
        raw = rank = None
        if len(x) < 3:
            reason = "insufficient_pairs"
        elif len(set(x)) == 1 or len(set(y)) == 1:
            reason = "constant_series"
        else:
            raw = correlation(_scaled(x), _scaled(y))
            if not math.isfinite(raw) or abs(raw) > 1 + 1e-12:
                raise ValueError("factor_numeric_range")
            raw = max(-1.0, min(1.0, raw))
            if forward:
                rank = correlation(_ranks(x), _ranks(y))
        return FactorReview(
            definition.factor_id,
            definition.version,
            definition.direction,
            purpose,
            sample_version,
            signal,
            cutoff,
            definition.horizon_days if forward else None,
            len(x),
            len(x) / len(rows),
            tuple(excluded),
            reason,
            raw if forward else None,
            rank,
            None if forward else raw,
        )
    except (StatisticsError, OverflowError) as exc:
        log.warning("analytics_factor_numeric_range")
        raise ValueError("factor_numeric_range") from exc
    except ValueError:
        log.warning("analytics_factor_review_rejected")
        raise
