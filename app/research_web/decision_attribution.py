"""Decision Journal 1W / 1M / 3M forward outcome attribution BI (strict PIT).

Pure standard-library computation engine evaluating historical investment decisions
against daily trading-bar series and optional benchmark series. Strictly respects
point-in-time entry dates and never peeks past available bars or `as_of_date`.
"""

from __future__ import annotations

import bisect
import math
import statistics
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

DEFAULT_HORIZONS: dict[str, int] = {
    "1W": 5,
    "1M": 21,
    "3M": 63,
}

_LONG_ACTIONS: frozenset[str] = frozenset({"buy", "long", "add", "overweight", "open_long", "hold"})
_SHORT_ACTIONS: frozenset[str] = frozenset(
    {"sell", "short", "reduce", "underweight", "avoid", "veto", "trim", "close_long"}
)


def _parse_iso_date(raw: Any) -> str:
    if isinstance(raw, date):
        return raw.isoformat()
    text = str(raw or "").strip()
    if len(text) >= 10:
        text = text[:10]
    parsed = date.fromisoformat(text)
    return parsed.isoformat()


def _normalize_price_series(
    raw_series: Sequence[Any] | Mapping[str, Any] | None,
    *,
    as_of_date: str | None = None,
) -> tuple[list[str], list[float]]:
    """Normalize a price series into strictly ascending `(dates, closes)` capped at `as_of_date`."""
    if not raw_series:
        return ([], [])

    by_date: dict[str, float] = {}
    if isinstance(raw_series, Mapping):
        items = list(raw_series.items())
        for raw_dt, raw_px in items:
            dt = _parse_iso_date(raw_dt)
            if as_of_date is not None and dt > as_of_date:
                continue
            px = float(raw_px)
            if not math.isfinite(px) or px <= 0.0:
                continue
            by_date[dt] = px
    else:
        for row in raw_series:
            if isinstance(row, Mapping):
                raw_dt = row.get("trade_date") or row.get("date")
                raw_px = row.get("close") if "close" in row else row.get("price")
            elif isinstance(row, (tuple, list)) and len(row) >= 2:
                raw_dt, raw_px = row[0], row[1]
            else:
                raise ValueError("price bar must be a (date, close) tuple or mapping")
            if raw_dt is None or raw_px is None:
                continue
            dt = _parse_iso_date(raw_dt)
            if as_of_date is not None and dt > as_of_date:
                continue
            px = float(raw_px)
            if not math.isfinite(px) or px <= 0.0:
                continue
            by_date[dt] = px

    sorted_dates = sorted(by_date.keys())
    sorted_closes = [by_date[d] for d in sorted_dates]
    return (sorted_dates, sorted_closes)


def _action_direction(action: str) -> int:
    norm = str(action or "").strip().lower()
    if norm in _SHORT_ACTIONS:
        return -1
    if norm in _LONG_ACTIONS:
        return 1
    raise ValueError(f"unsupported decision action: {action!r}")


def _pit_price_on_or_before(
    dates: list[str],
    closes: list[float],
    target_date: str,
) -> tuple[str, float] | None:
    """Strict PIT lookup: latest available bar with `bar_date <= target_date`."""
    if not dates:
        return None
    pos = bisect.bisect_right(dates, target_date) - 1
    if pos < 0:
        return None
    return (dates[pos], closes[pos])


def _aggregate_returns(
    items: list[dict[str, Any]],
    horizon_label: str,
) -> dict[str, Any]:
    evaluated: list[float] = []
    excess_vals: list[float] = []
    weighted_num = 0.0
    weighted_den = 0.0
    pending_count = 0

    for item in items:
        h_rec = item["horizons"].get(horizon_label)
        if not h_rec or h_rec.get("status") != "evaluated":
            pending_count += 1
            continue
        ret = float(h_rec["directional_return"])
        weight = float(item["weight"])
        evaluated.append(ret)
        weighted_num += weight * ret
        weighted_den += weight
        if h_rec.get("excess_return") is not None:
            excess_vals.append(float(h_rec["excess_return"]))

    eval_n = len(evaluated)
    if eval_n == 0:
        return {
            "evaluated_count": 0,
            "pending_count": pending_count,
            "hit_rate": None,
            "excess_hit_rate": None,
            "avg_return": None,
            "median_return": None,
            "avg_excess_return": None,
            "avg_win": None,
            "avg_loss": None,
            "payoff_ratio": None,
            "profit_factor": None,
            "weighted_contribution": None,
        }

    wins = [r for r in evaluated if r > 0.0]
    losses = [r for r in evaluated if r < 0.0]
    hit_rate = len(wins) / eval_n
    avg_win = (sum(wins) / len(wins)) if wins else None
    avg_loss = (sum(losses) / len(losses)) if losses else None
    payoff_ratio = (
        (avg_win / abs(avg_loss))
        if (avg_win is not None and avg_loss is not None and avg_loss < 0.0)
        else None
    )
    profit_factor = (
        (sum(wins) / abs(sum(losses))) if (wins and losses and sum(losses) < 0.0) else None
    )
    excess_hit_rate = (
        (sum(1 for x in excess_vals if x > 0.0) / len(excess_vals)) if excess_vals else None
    )
    avg_excess = (sum(excess_vals) / len(excess_vals)) if excess_vals else None
    weighted_contrib = (weighted_num / weighted_den) if weighted_den > 0.0 else None

    return {
        "evaluated_count": eval_n,
        "pending_count": pending_count,
        "hit_rate": round(hit_rate, 6),
        "excess_hit_rate": round(excess_hit_rate, 6) if excess_hit_rate is not None else None,
        "avg_return": round(sum(evaluated) / eval_n, 6),
        "median_return": round(statistics.median(evaluated), 6),
        "avg_excess_return": round(avg_excess, 6) if avg_excess is not None else None,
        "avg_win": round(avg_win, 6) if avg_win is not None else None,
        "avg_loss": round(avg_loss, 6) if avg_loss is not None else None,
        "payoff_ratio": round(payoff_ratio, 6) if payoff_ratio is not None else None,
        "profit_factor": round(profit_factor, 6) if profit_factor is not None else None,
        "weighted_contribution": (
            round(weighted_contrib, 6) if weighted_contrib is not None else None
        ),
    }


def _group_attribution(
    evaluated_decisions: list[dict[str, Any]],
    group_key: str,
    horizon_labels: list[str],
) -> dict[str, dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    for dec in evaluated_decisions:
        key = str(dec.get(group_key) or "unclassified")
        buckets.setdefault(key, []).append(dec)

    out: dict[str, dict[str, Any]] = {}
    for key in sorted(buckets):
        members = buckets[key]
        out[key] = {
            "decision_count": len(members),
            "total_weight": round(sum(float(m["weight"]) for m in members), 6),
            "horizons": {h: _aggregate_returns(members, h) for h in horizon_labels},
        }
    return out


def evaluate_decision_outcomes(
    decisions: Sequence[Mapping[str, Any]],
    price_series_by_symbol: Mapping[str, Sequence[Any] | Mapping[str, Any]],
    benchmark_series: Sequence[Any] | Mapping[str, Any] | None = None,
    *,
    horizons: Mapping[str, int] | None = None,
    as_of_date: str | date | None = None,
) -> dict[str, Any]:
    """Evaluate 1W/1M/3M forward outcomes and equity attribution strictly respecting PIT bars.

    Args:
        decisions: Sequence of decision mappings containing `symbol`, `action`, `trade_date`,
            and optional `entry_id`, `entry_price`, `weight`, `framework_id`, `sector`.
        price_series_by_symbol: Mapping `symbol -> daily close series`.
        benchmark_series: Optional benchmark daily close series for excess-return attribution.
        horizons: Optional override for trading-day offsets (default `{"1W": 5, "1M": 21, "3M": 63}`).
        as_of_date: Optional PIT cutoff date; bars strictly after `as_of_date` are ignored.
    """
    cutoff = _parse_iso_date(as_of_date) if as_of_date is not None else None
    resolved_horizons: dict[str, int] = (
        {str(k): int(v) for k, v in horizons.items()}
        if horizons is not None
        else dict(DEFAULT_HORIZONS)
    )
    for label, offset in resolved_horizons.items():
        if offset <= 0:
            raise ValueError(f"horizon {label!r} offset must be > 0")

    norm_prices: dict[str, tuple[list[str], list[float]]] = {}
    for sym, series in price_series_by_symbol.items():
        norm_sym = str(sym or "").strip().upper()
        if norm_sym:
            norm_prices[norm_sym] = _normalize_price_series(series, as_of_date=cutoff)

    bench_dates, bench_closes = _normalize_price_series(benchmark_series, as_of_date=cutoff)
    horizon_labels = list(resolved_horizons.keys())

    evaluated_rows: list[dict[str, Any]] = []
    for idx_dec, raw_dec in enumerate(decisions):
        symbol = str(raw_dec.get("symbol") or "").strip().upper()
        if not symbol:
            raise ValueError(f"decision at index {idx_dec} missing symbol")
        action = str(raw_dec.get("action") or "").strip().lower()
        direction = _action_direction(action)
        trade_date = _parse_iso_date(raw_dec.get("trade_date") or raw_dec.get("date"))
        entry_id = str(raw_dec.get("entry_id") or f"dec-{idx_dec + 1}")
        framework_id = str(raw_dec.get("framework_id") or "unassigned").strip() or "unassigned"
        sector = str(raw_dec.get("sector") or "unclassified").strip() or "unclassified"
        weight = float(raw_dec.get("weight", 1.0))
        if not math.isfinite(weight) or weight <= 0.0:
            raise ValueError(f"decision {entry_id!r} weight must be positive and finite")

        explicit_entry_px: float | None = None
        if raw_dec.get("entry_price") is not None:
            explicit_entry_px = float(raw_dec["entry_price"])
            if not math.isfinite(explicit_entry_px) or explicit_entry_px <= 0.0:
                raise ValueError(f"decision {entry_id!r} entry_price must be positive")

        dates, closes = norm_prices.get(symbol, ([], []))

        # PIT entry alignment: never look backward to a pre-decision bar and never
        # fabricate an entry if the decision occurs after all available bars.
        entry_idx = bisect.bisect_left(dates, trade_date) if dates else -1
        horizon_results: dict[str, dict[str, Any]]
        if entry_idx < 0 or entry_idx >= len(dates):
            horizon_results = {
                label: {
                    "trading_days": offset,
                    "status": "pending_entry",
                    "exit_date": None,
                    "exit_price": None,
                    "raw_return": None,
                    "directional_return": None,
                    "benchmark_return": None,
                    "excess_return": None,
                    "available_bars_ahead": 0,
                }
                for label, offset in resolved_horizons.items()
            }
            evaluated_rows.append(
                {
                    "entry_id": entry_id,
                    "symbol": symbol,
                    "action": action,
                    "direction": direction,
                    "trade_date": trade_date,
                    "entry_bar_date": None,
                    "entry_price": explicit_entry_px,
                    "weight": round(weight, 6),
                    "framework_id": framework_id,
                    "sector": sector,
                    "horizons": horizon_results,
                }
            )
            continue

        entry_bar_date = dates[entry_idx]
        entry_price = explicit_entry_px if explicit_entry_px is not None else closes[entry_idx]
        bench_entry = _pit_price_on_or_before(bench_dates, bench_closes, entry_bar_date)
        available_ahead = (len(dates) - 1) - entry_idx

        horizon_results = {}
        for label, offset in resolved_horizons.items():
            target_idx = entry_idx + offset
            if target_idx >= len(dates):
                horizon_results[label] = {
                    "trading_days": offset,
                    "status": "pending",
                    "exit_date": None,
                    "exit_price": None,
                    "raw_return": None,
                    "directional_return": None,
                    "benchmark_return": None,
                    "excess_return": None,
                    "available_bars_ahead": available_ahead,
                }
                continue

            exit_date = dates[target_idx]
            exit_price = closes[target_idx]
            raw_ret = (exit_price / entry_price) - 1.0
            dir_ret = direction * raw_ret

            bench_ret: float | None = None
            excess_ret: float | None = None
            if bench_entry is not None:
                bench_exit = _pit_price_on_or_before(bench_dates, bench_closes, exit_date)
                if bench_exit is not None and bench_exit[0] >= bench_entry[0]:
                    bench_ret = (bench_exit[1] / bench_entry[1]) - 1.0
                    excess_ret = dir_ret - (direction * bench_ret)

            horizon_results[label] = {
                "trading_days": offset,
                "status": "evaluated",
                "exit_date": exit_date,
                "exit_price": round(exit_price, 6),
                "raw_return": round(raw_ret, 6),
                "directional_return": round(dir_ret, 6),
                "benchmark_return": round(bench_ret, 6) if bench_ret is not None else None,
                "excess_return": round(excess_ret, 6) if excess_ret is not None else None,
                "available_bars_ahead": available_ahead,
            }

        evaluated_rows.append(
            {
                "entry_id": entry_id,
                "symbol": symbol,
                "action": action,
                "direction": direction,
                "trade_date": trade_date,
                "entry_bar_date": entry_bar_date,
                "entry_price": round(entry_price, 6),
                "weight": round(weight, 6),
                "framework_id": framework_id,
                "sector": sector,
                "horizons": horizon_results,
            }
        )

    summary_by_horizon = {
        label: _aggregate_returns(evaluated_rows, label) for label in horizon_labels
    }
    equity_attribution = {
        "by_symbol": _group_attribution(evaluated_rows, "symbol", horizon_labels),
        "by_framework": _group_attribution(evaluated_rows, "framework_id", horizon_labels),
        "by_action": _group_attribution(evaluated_rows, "action", horizon_labels),
        "total_weighted_contribution": {
            label: summary_by_horizon[label]["weighted_contribution"] for label in horizon_labels
        },
    }

    log.debug(
        "decision_outcomes_evaluated",
        total_decisions=len(evaluated_rows),
        as_of_date=cutoff,
        has_benchmark=bool(bench_dates),
    )
    return {
        "as_of_date": cutoff,
        "total_decisions": len(evaluated_rows),
        "horizons": resolved_horizons,
        "decisions": evaluated_rows,
        "summary_by_horizon": summary_by_horizon,
        "equity_attribution": equity_attribution,
    }


__all__ = [
    "DEFAULT_HORIZONS",
    "evaluate_decision_outcomes",
]
