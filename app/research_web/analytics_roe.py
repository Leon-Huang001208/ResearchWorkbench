"""Run the existing consolidated parent-profit TTM definition on pinned filings."""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_EVEN, Context, localcontext
from pathlib import Path
from zoneinfo import ZoneInfo

from core import roe_history, units
from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class FilingAmount:
    scope: str
    subject: str
    source: str
    version_id: str
    business_date: date
    metric_key: str
    value_num: str
    currency: str
    unit_scale: str
    statement_basis: str
    published_at: datetime
    known_at: datetime


@dataclass(frozen=True)
class RollingROE:
    definition: str
    period: date
    as_of: datetime
    inputs: tuple[FilingAmount, ...]
    input_id: str
    implementation: str
    calculated_at: datetime
    ratio: float

    def replay(self, *, scope: str) -> float:
        if not self.inputs or scope != self.inputs[0].scope:
            log.warning("analytics_roe_scope_mismatch")
            raise PermissionError("roe_scope_mismatch")
        fresh = trace_roe(
            self.inputs, definition=self.definition, period=self.period, as_of=self.as_of
        )
        if replace(fresh, calculated_at=self.calculated_at) != self:
            log.warning("analytics_roe_replay_mismatch")
            raise ValueError("roe_replay_mismatch")
        return fresh.ratio


def _utc(t: datetime) -> datetime:
    if not isinstance(t, datetime) or t.utcoffset() is None:
        raise ValueError("roe_timezone_required")
    return t.astimezone(UTC)


def trace_roe(
    rows: Iterable[FilingAmount], *, definition: str, period: date, as_of: datetime
) -> RollingROE:
    """Accept only the exact window of authorized, previously selected consolidated revisions."""
    try:
        cutoff = _utc(as_of)
        if definition != roe_history.ROE_TTM_DEFINITION:
            raise ValueError("roe_definition_unknown")
        if (
            type(period) is not date
            or period.year < 2
            or (period.month, period.day) not in ((3, 31), (6, 30), (9, 30), (12, 31))
        ):
            raise ValueError("roe_period_invalid")
        start = period.replace(year=period.year - 1)
        frozen = []
        for row in rows:
            labels = (
                row.scope,
                row.subject,
                row.source,
                row.version_id,
                row.value_num,
                row.unit_scale,
                row.currency,
            )
            if (
                not all(isinstance(s, str) and s and s.strip() == s for s in labels)
                or row.statement_basis != "consolidated"
            ):
                raise ValueError("roe_filing_invalid")
            if frozen and (row.scope, row.subject, row.source) != (
                frozen[0].scope,
                frozen[0].subject,
                frozen[0].source,
            ):
                raise ValueError("roe_series_mismatch")
            published, known = _utc(row.published_at), _utc(row.known_at)
            if (
                type(row.business_date) is not date
                or not start <= row.business_date <= period
                or row.business_date > published.astimezone(ZoneInfo("Asia/Shanghai")).date()
                or not published <= known <= cutoff
            ):
                raise ValueError("roe_filing_unavailable")
            if row.metric_key == "parent_equity":
                required = row.business_date in (start, period)
            else:
                required = row.metric_key == "parent_net_profit_ytd" and (
                    period.month != 12 or row.business_date == period
                )
            if not required or len(frozen) >= 7:
                raise ValueError("roe_unexpected_input")
            frozen.append(replace(row, published_at=published, known_at=known))
        frozen.sort(key=lambda r: (r.business_date, r.metric_key))
        records = [
            asdict(r)
            | {
                "business_date": r.business_date.isoformat(),
                "published_at": r.published_at.isoformat(),
                "known_at": r.known_at.isoformat(),
            }
            for r in frozen
        ]
        with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
            result = roe_history.calculate_roe(records)
        if result["gap"]:
            raise ValueError(result["gap"])
        if result["business_date"] != period.isoformat():
            raise ValueError("roe_period_mismatch")
        data = json.dumps(
            [definition, period.isoformat(), cutoff.isoformat(), records], sort_keys=True
        ).encode()
        implementation = hashlib.sha256()
        for path in (__file__, roe_history.__file__, units.__file__):
            implementation.update(hashlib.sha256(Path(path).read_bytes()).digest())
        return RollingROE(
            definition,
            period,
            cutoff,
            tuple(frozen),
            hashlib.sha256(data).hexdigest(),
            implementation.hexdigest(),
            datetime.now(UTC),
            result["ratio"],
        )
    except (ValueError, OSError) as exc:
        log.warning("analytics_roe_rejected", error=type(exc).__name__)
        raise
