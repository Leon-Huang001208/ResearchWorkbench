"""Resolve authorized historical NAV revisions before freezing a drawdown trace."""

import json
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise

from core.observability import get_logger

from .analytics_drawdown import MAX_DRAWDOWN
from .analytics_lineage import DrawdownTrace, NavPoint, NavSeries, trace_drawdown
from .analytics_revisions import SeriesKey, Vintage, select_vintages

log = get_logger(__name__)


def _instant(observed_at: datetime) -> datetime:
    if not isinstance(observed_at, datetime) or observed_at.utcoffset() is None:
        raise ValueError("nav_timezone_required")
    return observed_at.astimezone(UTC)


def nav_period(observed_at: datetime) -> str:
    """Canonical instant used as the period of a NAV vintage."""
    return _instant(observed_at).isoformat()


def _nav_value(value: Decimal) -> str:
    """Drop insignificant zeros without rounding to the active Decimal context."""
    if not value.is_finite() or value <= 0:
        raise ValueError("drawdown_nav_invalid")
    digits = "".join(map(str, value.as_tuple().digits)).rstrip("0")
    exponent = value.adjusted() - len(digits) + 1
    return f"{digits}E{exponent}"


def historical_drawdown(
    rows: Iterable[Vintage],
    *,
    scope: str,
    key: SeriesKey,
    basis: str,
    currency: str,
    window: Sequence[datetime],
    prior: datetime | None,
    as_of: datetime,
    version: str,
) -> DrawdownTrace:
    """Resolve a complete caller-specified window on the system clock, including prior NAV."""
    try:
        if scope != key.scope:
            raise PermissionError("nav_scope_mismatch")
        if key.metric != "nav" or not window:
            raise ValueError("nav_window_invalid")
        if version != MAX_DRAWDOWN.version:
            raise ValueError("drawdown_version_unsupported")
        instants = tuple(_instant(t) for t in window)
        if prior is not None:
            instants = (_instant(prior), *instants)
        if any(a >= b for a, b in pairwise(instants)):
            raise ValueError("nav_order_invalid")
        selected = select_vintages(
            rows,
            key=key,
            periods=(t.isoformat() for t in instants),
            definition=basis,
            unit=currency,
            as_of=as_of,
            clock="system",
        )
        # Preserve source kind and upstream formula even if two feeds reuse a revision ID.
        source = json.dumps(
            [key.source_kind, key.source, key.formula_version], separators=(",", ":")
        )
        series = NavSeries(scope, key.subject, source, basis, currency)
        points = []
        for observed, choice in zip(instants, selected.points, strict=True):
            row = choice.selected
            if row is None:
                raise ValueError(choice.reason)
            evidence = row.evidence
            published, known = evidence.published_at, evidence.known_at
            if published is None or known is None or observed > published:
                raise ValueError("nav_clock_invalid")
            points.append(
                NavPoint(
                    series, observed, _nav_value(row.value), evidence.revision, published, known
                )
            )
        return trace_drawdown(
            points if prior is None else points[1:],
            prior=None if prior is None else points[0],
            as_of=selected.as_of,
            version=version,
        )
    except (PermissionError, ValueError):
        log.warning("analytics_nav_history_rejected")
        raise
