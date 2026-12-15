"""Canonical financial unit-scale normalization (pure standard library).

Conversions strictly honor declared `unit_scale` metadata and never guess scale
from numeric magnitude.
"""

from __future__ import annotations

import logging
import math
from decimal import Decimal, InvalidOperation
from typing import Any

log = logging.getLogger(__name__)

PERCENT_SCALES = ("pct", "percent", "%")
RATIO_SCALES = ("ratio", "fraction", "decimal", "unit", "1")
AMOUNT_SCALES: dict[str, int] = {
    "yuan": 1,
    "wan_yuan": 10_000,
    "yi_yuan": 100_000_000,
}


def disclosed_ratio(value: Any, unit_scale: str | None) -> float | None:
    """Convert a disclosed ratio/percent field into a decimal ratio by explicit `unit_scale`."""
    if value is None:
        return None
    try:
        ratio = float(value)
    except (TypeError, ValueError, OverflowError):
        log.warning("invalid_disclosed_ratio")
        return None
    if not math.isfinite(ratio):
        return None
    return ratio / 100.0 if str(unit_scale or "").strip().lower() in PERCENT_SCALES else ratio


def to_percent_by_unit_scale(
    value: float,
    unit_scale: str | None,
    *,
    digits: int = 4,
) -> float:
    """Convert ratio to percentage strictly by declared `unit_scale`, never by magnitude guessing."""
    scale = str(unit_scale or "").strip().lower()
    if scale in RATIO_SCALES:
        return round(float(value) * 100.0, digits)
    return round(float(value), digits)


def scale_amount_decimal(
    value: Any,
    unit_scale: str | None,
    *,
    max_exponent: int = 324,
) -> Decimal | None:
    """Scale a monetary amount to base yuan as `Decimal`, or return `None` if unsupported/invalid."""
    scale = AMOUNT_SCALES.get(str(unit_scale))
    if scale is None:
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    if not amount.is_finite() or abs(amount.adjusted()) > max_exponent:
        return None
    return amount * scale
