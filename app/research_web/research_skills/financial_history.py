"""Financial metrics for the read-only unified store, with explicit replay scope."""

from __future__ import annotations

import sqlite3
from typing import Any

from core import roe_history
from core.financial_history import select_financial_rows, shanghai_cutoff
from core.observability import get_logger

from .unified_store_adapter import (
    UnifiedStoreAdapter,
    _to_percent_by_unit_scale,
    normalize_a_share_symbol,
)

log = get_logger(__name__)


def _apply_statement(metrics: dict[str, Any], row: dict[str, Any]) -> None:
    scale = row["unit_scale"]
    if row["roe_avg"] is not None:
        ratio = roe_history.disclosed_roe_ratio(row["roe_avg"], scale)
        metrics["roe"] = round(ratio * 100, 4) if ratio is not None else None
    for key in ("yoy_ni", "np_margin", "gp_margin"):
        if row[key] is not None:
            metrics[key] = _to_percent_by_unit_scale(float(row[key]), scale or "ratio")
    key = str(row["metric_key"]).strip().lower()
    value = row["value_num"]
    if value is None:
        return
    if key in {"rev_growth", "revenue_yoy", "yoy_rev"}:
        metrics["rev_growth"] = _to_percent_by_unit_scale(float(value), scale)
    elif key in {"debt_to_equity", "debt_equity_ratio"}:
        metrics["debt_to_equity"] = float(value)
    elif key in {"fcf_margin", "free_cash_flow_margin"}:
        metrics["fcf_margin"] = _to_percent_by_unit_scale(float(value), scale)


def _statement_ref(row: dict[str, Any]) -> dict[str, Any]:
    return {key: row[key] for key in ("source", "version_id", "business_date", "available_at")}


def _summarize_period(metrics: dict[str, Any], rows: list[dict[str, Any]]) -> str | None:
    """Summarize one actual reporting period, never a forecast or a mix of periods."""
    metrics["net_profit_ref"] = None
    # Annual EPS and dividends have independent release schedules.
    for row in rows:
        if row["report_type"] == "forecast":
            continue
        for field in ("eps_ttm", "cash_div_ps"):
            if row[field] is not None:
                metrics[field] = float(row[field])
                metrics[f"{field}_ref"] = _statement_ref(row)
    statements = [row for row in rows if row["report_type"] not in {"forecast", "dividend"}]
    if not statements:
        return "no_visible_statement"
    # The selector sorts by reporting period and then disclosure time.
    period = statements[-1]["business_date"]
    metrics["latest_business_date"] = period
    metrics["latest_available_at"] = statements[-1]["available_at"]
    for row in statements:
        if row["business_date"] != period:
            continue
        _apply_statement(metrics, row)
        if row["net_profit"] is not None:
            metrics["net_profit"] = float(row["net_profit"])
            metrics["latest_available_at"] = row["available_at"]
            metrics["net_profit_ref"] = _statement_ref(row)
    return "missing_period_net_profit" if metrics["net_profit"] is None else None


def _add_public_valuation(
    conn: sqlite3.Connection, metrics: dict[str, Any], as_of: str | None
) -> None:
    cutoff = shanghai_cutoff(as_of) if as_of is not None else None
    sql = "SELECT trade_date, available_at, close, pe_ttm, pb_mrq, ps_ttm FROM bars_daily_raw WHERE symbol = ?"
    params = [metrics["symbol"]]
    if cutoff:
        sql += " AND trade_date <= ?"
        params.append(cutoff.date().isoformat())
    for bar in conn.execute(sql + " ORDER BY trade_date DESC", params):
        if cutoff:
            try:
                if shanghai_cutoff(bar["available_at"]) > cutoff:
                    continue
            except (TypeError, ValueError, OverflowError):
                continue
        metrics.update(
            latest_trade_date=bar["trade_date"],
            latest_close=bar["close"],
            pe_ttm=bar["pe_ttm"],
            pb=bar["pb_mrq"],
            ps_ttm=bar["ps_ttm"],
        )
        break


def read_financials(
    store: UnifiedStoreAdapter, symbol: str, *, as_of: str | None, visibility: str
) -> dict[str, Any]:
    canonical = normalize_a_share_symbol(symbol)
    metrics: dict[str, Any] = dict.fromkeys(
        (
            "roe",
            "pe_ttm",
            "pb",
            "ps_ttm",
            "rev_growth",
            "yoy_ni",
            "debt_to_equity",
            "fcf_margin",
            "np_margin",
            "gp_margin",
            "eps_ttm",
            "cash_div_ps",
            "net_profit",
            "latest_business_date",
            "latest_available_at",
        )
    )
    metrics.update(symbol=canonical, visibility=visibility)
    rows: list[dict[str, Any]] = []
    gap: str | None = "missing_financial_lake"
    if store.lake_available:
        with store._connect_ro() as conn:
            rows, gap = select_financial_rows(conn, canonical, as_of=as_of, visibility=visibility)
            if visibility == "public" and store._table_exists(conn, "bars_daily_raw"):
                _add_public_valuation(conn, metrics, as_of)
    period_gap = _summarize_period(metrics, rows)
    gap = gap or period_gap
    if gap:
        log.debug("financial_history_gap", reason=gap)
    refs = {}
    for row in rows:
        ref = {k: row[k] for k in ("source", "version_id", "business_date")}
        refs[tuple(ref.values())] = ref
    metrics.update(
        records=rows[-20:],
        financial_refs=list(refs.values()),
        history_gap=gap,
        roe_ttm=roe_history.calculate_roe(rows),
    )
    # Vendor snapshots carry no proof of receipt or historical revisions.
    if (
        not rows
        and as_of is None
        and visibility == "public"
        and store._datahub_executor is not None
    ):
        fallback = store._fallback_datahub("get_stock_financials", {"asset": canonical})
        if fallback:
            metrics["records"] = fallback[:20]
            for key in ("roe", "pe_ttm", "pb", "rev_growth", "debt_to_equity", "fcf_margin"):
                if metrics[key] is None and fallback[-1].get(key) is not None:
                    metrics[key] = float(fallback[-1][key])
    return metrics
