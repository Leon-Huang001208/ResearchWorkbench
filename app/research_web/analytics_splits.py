"""Partition preauthorized, versioned research samples using actual outcome clocks."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class ExperimentSample:
    reference: str
    signal_at: datetime
    latest_input_at: datetime | None
    outcome_end: datetime | None
    outcome_known_at: datetime | None


@dataclass(frozen=True)
class ExperimentSplit:
    validation_at: datetime
    holdout_at: datetime
    as_of: datetime
    train: tuple[str, ...]
    validation: tuple[str, ...]
    holdout: tuple[str, ...]
    excluded: tuple[tuple[str, str], ...]


def _utc(t: datetime) -> datetime:
    if not isinstance(t, datetime) or t.utcoffset() is None:
        raise ValueError("split_timezone_required")
    return t.astimezone(UTC)


def _reason(
    row: ExperimentSample, signal: datetime, boundary: datetime | None, cutoff: datetime
) -> str | None:
    if signal > cutoff:
        return "signal_unavailable"
    if row.latest_input_at is None or row.outcome_end is None or row.outcome_known_at is None:
        return "missing_evidence"
    if _utc(row.latest_input_at) > signal:
        return "future_input"
    end, known = _utc(row.outcome_end), _utc(row.outcome_known_at)
    if not signal < end <= known:
        return "outcome_clock_invalid"
    if boundary is not None:
        if end >= boundary:
            return "outcome_overlap"
        if known >= boundary:
            return "late_outcome"
    if known > cutoff:
        return "outcome_unavailable"
    return None


def split_experiment(
    rows: Iterable[ExperimentSample],
    *,
    validation_at: datetime,
    holdout_at: datetime,
    as_of: datetime,
) -> ExperimentSplit:
    """Assign by signal time. Never move a late training label into a later partition."""
    try:
        validation, holdout, cutoff = map(_utc, (validation_at, holdout_at, as_of))
        if not validation < holdout <= cutoff:
            raise ValueError("split_boundaries_invalid")
        seen = set()
        ordered = []
        for row in rows:
            ref = row.reference
            if not isinstance(ref, str) or not ref or ref.strip() != ref or ref in seen:
                raise ValueError("split_reference_invalid")
            seen.add(ref)
            ordered.append((_utc(row.signal_at), ref, row))
        groups: list[list[str]] = [[], [], []]
        excluded = []
        for signal, ref, row in sorted(ordered):
            index = 0 if signal < validation else 1 if signal < holdout else 2
            reason = _reason(row, signal, (validation, holdout, None)[index], cutoff)
            if reason:
                excluded.append((ref, reason))
            else:
                groups[index].append(ref)
        return ExperimentSplit(
            validation,
            holdout,
            cutoff,
            tuple(groups[0]),
            tuple(groups[1]),
            tuple(groups[2]),
            tuple(excluded),
        )
    except ValueError:
        log.warning("analytics_split_rejected")
        raise
