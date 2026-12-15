"""Read official filings from the existing financial_records_pit schema.

available_at is the announcement, not a vendor or local ingestion timestamp.
Optional raw_json.pit evidence is interpreted only for the selected visibility.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

_SHANGHAI = ZoneInfo("Asia/Shanghai")
_FIELDS = (
    "business_date",
    "available_at",
    "pit_basis",
    "report_type",
    "metric_key",
    "value_num",
    "currency",
    "unit_scale",
    "roe_avg",
    "net_profit",
    "np_margin",
    "gp_margin",
    "eps_ttm",
    "yoy_ni",
    "yoy_equity",
    "cash_div_ps",
    "forecast_type",
    "forecast_chg_up",
    "forecast_chg_down",
    "source",
    "raw_json",
)


def shanghai_cutoff(value: str) -> datetime:
    """A date is inclusive through local day end. Never infer midnight disclosure."""
    if not isinstance(value, str):
        raise TypeError("invalid_pit_time")
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), time.max, _SHANGHAI)
    if len(value) < 16 or value[10] not in (" ", "T"):
        raise ValueError("invalid_pit_time")
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=_SHANGHAI)
    return moment.astimezone(_SHANGHAI)


def _visible_disclosure(
    row: dict[str, Any], cutoff: datetime | None, visibility: str
) -> datetime | None:
    disclosure = shanghai_cutoff(row["available_at"])
    if cutoff and disclosure > cutoff:
        return None
    if row["pit_basis"] not in ("official_release", "official_filing") or not row["source"]:
        raise ValueError("missing_disclosure_evidence")
    period = date.fromisoformat(row["business_date"])
    if row["report_type"] != "forecast" and period > disclosure.date():
        raise ValueError("invalid_reporting_period")
    raw = json.loads(row.pop("raw_json") or "{}")
    pit = raw.get("pit", {}) if isinstance(raw, dict) else {}
    if not isinstance(pit, dict) or pit.get("valid", True) is not True:
        return None
    version = pit.get("version_id")
    if (pit or visibility != "public") and (not isinstance(version, str) or not version.strip()):
        raise ValueError("missing_version_id")
    row.update(version_id=version, source_available_at=None, received_at=None)
    # A public replay must not expose later receipt timestamps, even as metadata.
    for key in _CLOCKS[visibility]:
        stamp = pit.get(key)
        if not isinstance(stamp, str):
            raise TypeError("missing_visibility_time")
        if cutoff and shanghai_cutoff(stamp) > cutoff:
            return None
        row[key] = stamp
    return disclosure


_CLOCKS = {
    "public": (),
    "source": ("source_available_at",),
    "personal": ("source_available_at", "received_at"),
}


def select_financial_rows(
    conn: sqlite3.Connection, symbol: str, *, as_of: str | None, visibility: str = "public"
) -> tuple[list[dict[str, Any]], str | None]:
    """Filter by actual visibility, then retain one revision per statement metric."""
    if visibility not in _CLOCKS or (as_of is None and visibility != "public"):
        raise ValueError("invalid_financial_visibility_or_cutoff")
    cutoff = shanghai_cutoff(as_of) if as_of is not None else None
    columns = {col[1] for col in conn.execute("PRAGMA table_info(financial_records_pit)")}
    if (
        not {
            "symbol",
            "business_date",
            "report_type",
            "metric_key",
            "available_at",
            "pit_basis",
            "source",
        }
        <= columns
    ):
        return [], "missing_financial_schema"
    projection = ", ".join(key if key in columns else "NULL" for key in _FIELDS)
    cursor = conn.execute(
        f"SELECT {projection} FROM financial_records_pit WHERE symbol = ?", (symbol,)
    )
    latest: dict[tuple[str, str, str], tuple[datetime, dict[str, Any] | None]] = {}
    gap = None
    for values in cursor:
        row = dict(zip(_FIELDS, values, strict=True))
        try:
            disclosed = _visible_disclosure(row, cutoff, visibility)
        except (TypeError, ValueError, OverflowError):
            gap = "incomplete_financial_evidence"
            continue
        if disclosed is None:
            continue
        key = row["business_date"], row["report_type"], row["metric_key"]
        previous = latest.get(key)
        if previous is None or disclosed > previous[0]:
            latest[key] = disclosed, row
        elif disclosed == previous[0] and row != previous[1]:
            latest[key] = disclosed, None  # Same instant, no reliable revision order.
    selected = []
    for _, row in sorted(latest.values(), key=lambda pair: pair[0]):
        if row is None:
            gap = "ambiguous_financial_revision"
        else:
            selected.append(row)
    # Corrections of older periods cannot displace a more recent reporting period.
    selected.sort(key=lambda row: row["business_date"])
    return selected, gap or (None if selected else "no_visible_financial_revision")
