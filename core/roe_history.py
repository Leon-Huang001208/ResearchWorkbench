"""ROE definitions shared by the Web reader and the offline factor engine."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

log = logging.getLogger(__name__)

ROE_TTM_DEFINITION = "parent_net_profit_ttm_over_mean_parent_equity.v1"
_PERCENT = ("pct", "percent", "%")
_AMOUNT_SCALE = {"yuan": 1, "wan_yuan": 10_000, "yi_yuan": 100_000_000}
_PROFIT = "parent_net_profit_ytd"
_EQUITY = "parent_equity"
_QUARTERS = ("03-31", "06-30", "09-30", "12-31")


def disclosed_roe_ratio(value: Any, unit_scale: str | None) -> float | None:
    """Legacy roe_avg is a ratio even when the row's amount is denominated in yuan."""
    if value is None:
        return None
    try:
        ratio = float(value)
    except (TypeError, ValueError, OverflowError):
        log.warning("invalid_disclosed_roe")
        return None
    if not math.isfinite(ratio):
        return None
    return ratio / 100 if str(unit_scale).strip().lower() in _PERCENT else ratio


def calculate_roe(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Consume one symbol's already selected revisions. Never infer parent data from summary."""
    result: dict[str, Any] = {
        "definition_id": ROE_TTM_DEFINITION,
        "ratio": None,
        "percent": None,
        "gap": None,
        "version_ids": [],
        "business_date": None,
    }

    def gap(reason: str) -> dict[str, Any]:
        result["gap"] = reason
        log.debug("roe_ttm_unavailable reason=%s", reason)
        return result

    by_period: dict[tuple[str, int], Mapping[str, Any]] = {}
    for row in rows:
        if row.get("report_type") in ("forecast", "dividend"):
            continue
        period_end = str(row.get("business_date") or "")
        if period_end > (result["business_date"] or ""):
            result["business_date"] = period_end
        key = str(row.get("metric_key"))
        if key not in (_PROFIT, _EQUITY):
            continue
        try:
            period = date.fromisoformat(period_end)
            quarter = period.year * 4 + _QUARTERS.index(period.isoformat()[5:])
        except ValueError:
            return gap("invalid_quarter_end")
        if (key, quarter) in by_period:
            return gap("ambiguous_revision")
        by_period[key, quarter] = row
    if not by_period:
        return gap("missing_parent_metrics")

    end = max(q for _, q in by_period)
    if result["business_date"] != f"{end // 4:04d}-{_QUARTERS[end % 4]}":
        return gap("missing_parent_metrics")
    # For the first rolling quarter, a non-Q1 needs its preceding YTD as well.
    first = end - 3
    # December YTD already spans exactly four quarters, even for annual-only filings.
    full_year = end % 4 == 3
    inputs = [(_PROFIT, q) for q in range(end if full_year else first - 1, end + 1)]
    inputs.extend([(_EQUITY, end - 4), (_EQUITY, end)])
    amounts = {}
    for key, q in inputs:
        row = by_period.get((key, q))
        if row is None:
            return gap("missing_quarter" if key == _PROFIT else "missing_equity")
        version = row.get("version_id")
        if not version or not row.get("source"):
            return gap("missing_version")
        if version not in result["version_ids"]:
            result["version_ids"].append(version)
        scale = _AMOUNT_SCALE.get(str(row.get("unit_scale")))
        if scale is None or row.get("currency") != "CNY":
            return gap("unsupported_amount_unit")
        try:
            amount = Decimal(str(row.get("value_num")))
        except InvalidOperation:
            return gap("invalid_amount")
        if not amount.is_finite() or abs(amount.adjusted()) > 324:
            return gap("invalid_amount")
        amounts[key, q] = amount * scale

    start_equity, end_equity = amounts[_EQUITY, end - 4], amounts[_EQUITY, end]
    average = (start_equity + end_equity) / 2
    if not average:
        return gap("zero_average_equity")
    if min(start_equity, end_equity) < 0:
        return gap("negative_equity")
    profit = (
        amounts[_PROFIT, end]
        if full_year
        else sum(
            amounts[_PROFIT, q] - (amounts[_PROFIT, q - 1] if q % 4 else 0)
            for q in range(first, end + 1)
        )
    )
    ratio = profit / average
    if not math.isfinite(float(ratio * 100)):
        return gap("invalid_amount")
    result.update(ratio=float(ratio), percent=float(ratio * 100))
    return result
