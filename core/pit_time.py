"""Point-in-time (PIT) timestamp parsing, ISO date validation, and row cutoff filtering.

Pure standard-library module shared across `core/`, `app/research_web/`, and `research_engine/`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DEFAULT_PIT_DATE_KEYS: tuple[str, ...] = ("trade_date", "date", "business_date", "pub_date")


def shanghai_cutoff(value: str) -> datetime:
    """Parse an ISO date or timestamp into an Asia/Shanghai `datetime`.

    A date-only string (`YYYY-MM-DD`) is inclusive through local day end (`23:59:59.999999`).
    Never infers midnight disclosure for date-only cutoffs.
    """
    if not isinstance(value, str):
        raise TypeError("invalid_pit_time")
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value), time.max, SHANGHAI_TZ)
    if len(value) < 16 or value[10] not in (" ", "T"):
        raise ValueError("invalid_pit_time")
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        return moment.replace(tzinfo=SHANGHAI_TZ)
    return moment.astimezone(SHANGHAI_TZ)


def validate_iso_date(raw: str) -> str:
    """Validate a strict `YYYY-MM-DD` calendar date string."""
    text = str(raw or "").strip()
    if not _ISO_DATE_RE.match(text):
        raise ValueError("invalid_date_format")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("invalid_calendar_date") from exc
    return text


def filter_rows_as_of(
    rows: Sequence[Mapping[str, Any]],
    as_of: str | None,
    *,
    date_keys: Sequence[str] = DEFAULT_PIT_DATE_KEYS,
) -> list[dict[str, Any]]:
    """Enforce strict PIT date cutoff on dict rows when `as_of` is provided."""
    if not as_of:
        return [dict(r) for r in rows]
    cutoff = str(as_of)[:10]
    kept: list[dict[str, Any]] = []
    for row in rows:
        avail = row.get("available_at")
        if avail is not None and str(avail).strip() and str(avail)[:10] > cutoff:
            continue
        for key in date_keys:
            val = row.get(key)
            if val is not None and str(val).strip() and str(val)[:10] > cutoff:
                break
        else:
            kept.append(dict(row))
    return kept
