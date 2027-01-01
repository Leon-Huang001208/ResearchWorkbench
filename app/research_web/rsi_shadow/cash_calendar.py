"""30 / 90-Day Cash Liquidity & Settlement Calendar.

Pure Python standard library engine tracking day-by-day:
- Available cash & frozen cash
- Pending T+1 / T+2 settlement inflows
- Expected dividend inflows
- Planned withdrawal outflows
- Net available cash after obligations & shortfall alerts
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta
from typing import Any

from .csv_importer import LIVE_EXECUTION_ENABLED, ShadowAccountError

log = logging.getLogger(__name__)

_EPS = 1e-9
MIN_HORIZON_DAYS = 7
MAX_HORIZON_DAYS = 180


def _parse_iso_date(raw: Any, field: str) -> date:
    text = str(raw or "").strip().split()[0].split("T")[0]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ShadowAccountError(
            f"{field} 必须是合法 YYYY-MM-DD 日期: {raw!r}",
            "invalid_date",
            422,
        ) from exc


def _add_business_days(base: date, days: int) -> date:
    cur = base
    added = 0
    while added < days:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            added += 1
    return cur


def _require_non_negative_float(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ShadowAccountError(f"{field} 不能为布尔值", "invalid_numeric", 422)
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ShadowAccountError(f"{field} 必须是有效数字", "invalid_numeric", 422) from exc
    if not math.isfinite(parsed) or parsed < 0.0:
        raise ShadowAccountError(f"{field} 必须为非负有限数字", "invalid_numeric", 422)
    return parsed


def _require_positive_float(value: Any, field: str) -> float:
    val = _require_non_negative_float(value, field)
    if val <= 0.0:
        raise ShadowAccountError(f"{field} 必须大于 0", "invalid_numeric", 422)
    return val


def _resolve_event_date(item: dict[str, Any], idx: int, kind: str) -> date:
    for key in ("date", "settle_date", "pay_date", "withdrawal_date"):
        if item.get(key):
            return _parse_iso_date(item[key], f"{kind}[{idx}].{key}")
    if kind == "pending_settlements" and item.get("trade_date"):
        base = _parse_iso_date(item["trade_date"], f"{kind}[{idx}].trade_date")
        t_plus = item.get("t_plus", 1)
        if isinstance(t_plus, bool) or not isinstance(t_plus, int) or t_plus < 0 or t_plus > 10:
            raise ShadowAccountError(
                f"{kind}[{idx}].t_plus 必须为 0..10 的整数",
                "invalid_settlement_offset",
                422,
            )
        return _add_business_days(base, t_plus)
    raise ShadowAccountError(f"{kind}[{idx}] 缺少有效日期字段", "missing_event_date", 422)


def _normalize_cash_events(
    items: list[dict[str, Any]] | None,
    *,
    kind: str,
) -> list[dict[str, Any]]:
    if items is None:
        return []
    if not isinstance(items, list):
        raise ShadowAccountError(f"{kind} 必须是列表", "invalid_events", 422)
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ShadowAccountError(f"{kind}[{idx}] 必须是对象", "invalid_events", 422)
        ev_date = _resolve_event_date(item, idx, kind)
        amount = _require_positive_float(item.get("amount"), f"{kind}[{idx}].amount")
        label = str(item.get("label") or item.get("note") or item.get("purpose") or "").strip()
        symbol = str(item.get("symbol") or "").strip().upper()
        settlement_type = str(item.get("settlement_type") or "").strip()
        if kind == "pending_settlements" and not settlement_type:
            t_plus = item.get("t_plus")
            if isinstance(t_plus, int) and not isinstance(t_plus, bool):
                settlement_type = f"T+{t_plus}"
        out.append(
            {
                "kind": kind,
                "date": ev_date.isoformat(),
                "amount": amount,
                "symbol": symbol,
                "label": label,
                "settlement_type": settlement_type,
            }
        )
    return out


def build_cash_calendar(
    *,
    start_date: str,
    horizon_days: int = 30,
    available_cash: float,
    frozen_cash: float = 0.0,
    pending_settlements: list[dict[str, Any]] | None = None,
    expected_dividends: list[dict[str, Any]] | None = None,
    planned_withdrawals: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a day-by-day 7..180 day cash liquidity calendar with shortfall alerts."""
    if isinstance(horizon_days, bool) or not isinstance(horizon_days, int):
        raise ShadowAccountError("horizon_days 必须是整数", "invalid_horizon_days", 422)
    if horizon_days < MIN_HORIZON_DAYS or horizon_days > MAX_HORIZON_DAYS:
        raise ShadowAccountError(
            f"horizon_days 必须在 {MIN_HORIZON_DAYS}..{MAX_HORIZON_DAYS} 之间",
            "invalid_horizon_days",
            422,
        )

    start_dt = _parse_iso_date(start_date, "start_date")
    end_dt = start_dt + timedelta(days=horizon_days - 1)
    avail0 = _require_non_negative_float(available_cash, "available_cash")
    frozen0 = _require_non_negative_float(frozen_cash, "frozen_cash")

    settlements = _normalize_cash_events(pending_settlements, kind="pending_settlements")
    dividends = _normalize_cash_events(expected_dividends, kind="expected_dividends")
    withdrawals = _normalize_cash_events(planned_withdrawals, kind="planned_withdrawals")

    start_iso = start_dt.isoformat()
    end_iso = end_dt.isoformat()

    by_date_pending: dict[str, list[dict[str, Any]]] = {}
    by_date_dividends: dict[str, list[dict[str, Any]]] = {}
    by_date_withdrawals: dict[str, list[dict[str, Any]]] = {}
    out_of_horizon_events: list[dict[str, Any]] = []

    for ev in settlements:
        if start_iso <= ev["date"] <= end_iso:
            by_date_pending.setdefault(ev["date"], []).append(ev)
        else:
            out_of_horizon_events.append(ev)

    for ev in dividends:
        if start_iso <= ev["date"] <= end_iso:
            by_date_dividends.setdefault(ev["date"], []).append(ev)
        else:
            out_of_horizon_events.append(ev)

    for ev in withdrawals:
        if start_iso <= ev["date"] <= end_iso:
            by_date_withdrawals.setdefault(ev["date"], []).append(ev)
        else:
            out_of_horizon_events.append(ev)

    timeline: list[dict[str, Any]] = []
    running_available = avail0
    shortfall_dates: list[str] = []
    min_available_cash = avail0
    min_available_date = start_iso
    max_shortfall_amount = 0.0
    total_pending = 0.0
    total_dividends = 0.0
    total_withdrawals = 0.0

    for offset in range(horizon_days):
        cur_dt = start_dt + timedelta(days=offset)
        d_iso = cur_dt.isoformat()
        day_pending = by_date_pending.get(d_iso, [])
        day_divs = by_date_dividends.get(d_iso, [])
        day_wds = by_date_withdrawals.get(d_iso, [])

        pending_inflow = sum(e["amount"] for e in day_pending)
        dividend_inflow = sum(e["amount"] for e in day_divs)
        withdrawal_outflow = sum(e["amount"] for e in day_wds)

        total_pending += pending_inflow
        total_dividends += dividend_inflow
        total_withdrawals += withdrawal_outflow

        available_before_obligations = running_available + pending_inflow + dividend_inflow
        net_after_obligations = available_before_obligations - withdrawal_outflow
        shortfall = net_after_obligations < -_EPS
        shortfall_amount = abs(net_after_obligations) if shortfall else 0.0

        if shortfall:
            shortfall_dates.append(d_iso)
            max_shortfall_amount = max(max_shortfall_amount, shortfall_amount)

        if offset == 0 or net_after_obligations < min_available_cash:
            min_available_cash = net_after_obligations
            min_available_date = d_iso

        running_available = net_after_obligations

        day_events = [
            {
                "kind": e["kind"],
                "symbol": e["symbol"],
                "label": e["label"],
                "settlement_type": e["settlement_type"],
                "amount": round(e["amount"], 2),
            }
            for e in (*day_pending, *day_divs, *day_wds)
        ]

        timeline.append(
            {
                "date": d_iso,
                "available_cash": round(available_before_obligations, 2),
                "frozen_cash": round(frozen0, 2),
                "pending_inflow": round(pending_inflow, 2),
                "dividend_inflow": round(dividend_inflow, 2),
                "withdrawal_outflow": round(withdrawal_outflow, 2),
                "net_available_after_obligations": round(net_after_obligations, 2),
                "shortfall": shortfall,
                "shortfall_amount": round(shortfall_amount, 2),
                "events": day_events,
            }
        )

    log.info(
        "shadow_cash_calendar_built",
        extra={
            "start_date": start_iso,
            "horizon_days": horizon_days,
            "shortfall_count": len(shortfall_dates),
        },
    )

    return {
        "start_date": start_iso,
        "end_date": end_iso,
        "horizon_days": horizon_days,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "initial_available_cash": round(avail0, 2),
        "initial_frozen_cash": round(frozen0, 2),
        "timeline": timeline,
        "summary": {
            "min_available_cash": round(min_available_cash, 2),
            "min_available_date": min_available_date,
            "ending_available_cash": timeline[-1]["net_available_after_obligations"],
            "shortfall_dates": shortfall_dates,
            "shortfall_count": len(shortfall_dates),
            "max_shortfall_amount": round(max_shortfall_amount, 2),
            "total_pending_settlement": round(total_pending, 2),
            "total_expected_dividends": round(total_dividends, 2),
            "total_planned_withdrawals": round(total_withdrawals, 2),
            "withdrawal_covered": len(shortfall_dates) == 0,
        },
        "out_of_horizon_events": out_of_horizon_events,
    }
