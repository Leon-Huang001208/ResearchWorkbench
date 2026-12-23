"""Freeze authorized NAV inputs for deterministic, request-local drawdown replay."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import astuple, dataclass
from datetime import UTC, datetime
from pathlib import Path

from core.observability import get_logger

from . import analytics_drawdown
from .analytics_drawdown import MAX_DRAWDOWN, DrawdownResult

log = get_logger(__name__)


@dataclass(frozen=True)
class NavSeries:
    scope: str
    subject: str
    source: str
    basis: str
    currency: str


@dataclass(frozen=True)
class NavPoint:
    series: NavSeries
    observed_at: datetime
    value: str
    revision: str
    published_at: datetime
    known_at: datetime


@dataclass(frozen=True)
class DrawdownTrace:
    points: tuple[NavPoint, ...]
    prior: NavPoint | None
    as_of: datetime
    calculated_at: datetime
    implementation: str
    input_id: str
    result: DrawdownResult

    @property
    def peak(self) -> NavPoint | None:
        if not self.result.loss_ratio:
            return None
        index = self.result.peak_index
        return self.prior if index is None else self.points[index]

    @property
    def trough(self) -> NavPoint | None:
        return self.points[self.result.trough_index] if self.result.loss_ratio else None

    def replay(self, *, scope: str) -> DrawdownResult:
        """Caller must reauthorize the scope before passing it to this comparison."""
        if not self.points or self.points[0].series.scope != scope:
            log.warning("analytics_replay_scope_mismatch")
            raise PermissionError("replay_scope_mismatch")
        fresh = trace_drawdown(
            self.points, prior=self.prior, as_of=self.as_of, version=self.result.version
        )
        if (fresh.implementation, fresh.input_id, fresh.result) != (
            self.implementation,
            self.input_id,
            self.result,
        ):
            log.warning("analytics_replay_mismatch")
            raise ValueError("drawdown_replay_mismatch")
        return fresh.result


def _instant(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("nav_timezone_required")
    return value.astimezone(UTC)


def _label(value: str) -> bool:
    return isinstance(value, str) and bool(value) and value.strip() == value


def trace_drawdown(
    points: Sequence[NavPoint], *, prior: NavPoint | None, as_of: datetime, version: str
) -> DrawdownTrace:
    """Require one preauthorized series, ordered and available at the query instant."""
    try:
        cutoff = _instant(as_of)
        window = tuple(points)
        if not window:
            raise ValueError("drawdown_window_invalid")
        series = window[0].series
        if not isinstance(series, NavSeries) or not all(map(_label, astuple(series))):
            raise ValueError("nav_series_invalid")
        rows = (prior, *window) if prior is not None else window
        records = []
        previous = None
        for row in rows:
            if row.series != series:
                raise ValueError("nav_series_mismatch")
            if not _label(row.revision) or not _label(row.value):
                raise ValueError("nav_input_invalid")
            observed, published, known = map(
                _instant, (row.observed_at, row.published_at, row.known_at)
            )
            if previous is not None and observed <= previous:
                raise ValueError("nav_order_invalid")
            if max(observed, published, known) > cutoff:
                raise ValueError("nav_unavailable")
            previous = observed
            records.append(
                (
                    observed.isoformat(),
                    row.value,
                    row.revision,
                    published.isoformat(),
                    known.isoformat(),
                )
            )
        result = MAX_DRAWDOWN.calculate(
            [row.value for row in window],
            initial_nav=prior.value if prior is not None else None,
            version=version,
        )
        implementation = hashlib.sha256(Path(analytics_drawdown.__file__).read_bytes()).hexdigest()
        identity = (
            result.metric_id,
            result.version,
            implementation,
            result.baseline,
            astuple(series),
            cutoff.isoformat(),
            records,
        )
        input_id = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
        return DrawdownTrace(
            window, prior, cutoff, datetime.now(UTC), implementation, input_id, result
        )
    except OSError as exc:
        log.error("drawdown_source_unavailable")
        raise RuntimeError("drawdown_source_unavailable") from exc
    except ValueError:
        log.warning("analytics_drawdown_trace_rejected")
        raise
