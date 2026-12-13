"""Unified Option-A local lake + DataHub + research-wiki read-only adapter.

Bridges all refactored GJ vertical skills, report skills, finboard dashboards,
framework evolution, model updater, and quant_audit onto:
1. Option-A unified local SQLite lake (bars_daily_raw + adjustment_factors,
   financial_records_pit, flow_margin_pit, macro_series_pit, dim_assets,
   holders_events_pit, market_regime_daily, waves_dual_level, doc_metadata_index,
   event_timeline_pit, fund_records_pit, pattern_events_pit).
2. Optional DataHub executor fallback (strictly PIT-filtered when `as_of` is set).
3. research-wiki V2 dual-track SQLite index (wiki_index.sqlite).
"""

from __future__ import annotations

import bisect
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..llm_wiki.graph_schema import (
    ACTIVE_THESIS_HEADER,
    EVOLUTION_LEDGER_HEADER,
    split_frontmatter,
)
from ..llm_wiki.wiki_index import DEFAULT_INDEX_FILENAME, search_wiki_index

log = get_logger(__name__)

DEFAULT_UNIFIED_LAKE_DB = Path(
    "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3"
)
DEFAULT_RESEARCH_WIKI_ROOT = Path("/Volumes/WorkDisk/Data/RWB/research-wiki")


def normalize_a_share_symbol(raw: str) -> str:
    """Normalize stock/index symbol to canonical 6-digit.EX form (e.g. 600519.SH)."""
    cleaned = str(raw or "").strip().upper()
    if not cleaned:
        return ""
    if "." in cleaned:
        left, right = cleaned.split(".", 1)
        if right in {"SH", "SZ", "BJ", "HK", "US"}:
            return f"{left}.{right}"
        if left in {"SH", "SZ", "BJ"} and right.isdigit():
            return f"{right}.{left}"
    if cleaned[:2] in {"SH", "SZ", "BJ"} and cleaned[2:].isdigit():
        return f"{cleaned[2:]}.{cleaned[:2]}"
    if cleaned.isdigit() and len(cleaned) == 6:
        if cleaned.startswith(("6", "9", "5")):
            return f"{cleaned}.SH"
        if cleaned.startswith(("4", "8", "92")):
            return f"{cleaned}.BJ"
        return f"{cleaned}.SZ"
    return cleaned


def _dynamic_adjust_bars(
    bars: list[dict[str, Any]],
    factors: list[tuple[str, float, float]],
    *,
    adjust: str = "qfq",
    as_of: str | None = None,
) -> list[dict[str, Any]]:
    """Apply pure-stdlib PIT dynamic QFQ/HFQ adjustment on raw daily bars.

    Strictly avoids lookahead prior to the first recorded adjustment date:
    when `trade_date < factors[0].trade_date`, step factors remain `1.0`.
    """
    if not bars:
        return []
    mode = str(adjust or "none").strip().lower()
    if mode not in {"qfq", "hfq", "none"}:
        raise ValueError(f"unsupported_adjust_mode:{adjust}")

    f_dates = [f[0] for f in factors]
    f_adj = [f[1] for f in factors]
    f_cum = [f[2] for f in factors]

    step_adj: list[float] = []
    step_cum: list[float] = []
    for bar in bars:
        dt = str(bar["trade_date"])
        if not f_dates:
            step_adj.append(1.0)
            step_cum.append(1.0)
        else:
            pos = bisect.bisect_right(f_dates, dt) - 1
            if pos < 0:
                step_adj.append(1.0)
                step_cum.append(1.0)
            else:
                step_adj.append(f_adj[pos])
                step_cum.append(f_cum[pos])

    has_non_unit_tail = bool(step_adj and abs(step_adj[-1] - 1.0) > 1e-9)
    if as_of is not None:
        as_of_day = str(as_of)[:10]
        anchor_idx = -1
        for i, bar in enumerate(bars):
            if str(bar["trade_date"]) <= as_of_day:
                anchor_idx = i
        if anchor_idx < 0:
            return []
        anchor_cum = step_cum[anchor_idx] or 1.0
        qfq_mults = [c / anchor_cum for c in step_cum]
    elif has_non_unit_tail:
        qfq_mults = list(step_adj)
    else:
        tail_cum = step_cum[-1] or 1.0
        qfq_mults = [c / tail_cum for c in step_cum]

    mults = qfq_mults if mode == "qfq" else (step_cum if mode == "hfq" else [1.0] * len(bars))
    out: list[dict[str, Any]] = []
    for bar, mult in zip(bars, mults, strict=True):
        row = dict(bar)
        if mode in {"qfq", "hfq"}:
            for col in ("open", "high", "low", "close", "preclose"):
                val = row.get(col)
                if val is not None:
                    row[col] = round(float(val) * mult, 6)
        row["adjustment"] = mode
        row["date"] = row["trade_date"]
        out.append(row)
    return out


def _extract_active_thesis_summary(markdown_text: str) -> str:
    """Extract concise active thesis section text from a V2 wiki node."""
    _, body = split_frontmatter(markdown_text)
    start = body.find(ACTIVE_THESIS_HEADER)
    if start < 0:
        return body.strip()[:600]
    end = body.find(EVOLUTION_LEDGER_HEADER, start)
    chunk = body[start:end] if end > start else body[start:]
    return chunk.strip()[:1200]


def _filter_rows_pit(rows: list[dict[str, Any]], as_of: str | None) -> list[dict[str, Any]]:
    """Enforce strict PIT date cutoff on DataHub fallback rows when `as_of` is provided."""
    if not as_of:
        return rows
    cutoff = str(as_of)[:10]
    kept: list[dict[str, Any]] = []
    for row in rows:
        avail = row.get("available_at")
        if avail is not None and str(avail).strip() and str(avail)[:10] > cutoff:
            continue
        for key in ("trade_date", "date", "business_date", "pub_date"):
            val = row.get(key)
            if val is not None and str(val).strip() and str(val)[:10] > cutoff:
                break
        else:
            kept.append(row)
    return kept


def _to_percent_by_unit_scale(val: float, unit_scale: str | None) -> float:
    """Convert ratio to percentage strictly by declared `unit_scale`, never by magnitude guessing."""
    scale = str(unit_scale or "").strip().lower()
    if scale in {"ratio", "fraction", "decimal", "unit", "1"}:
        return round(val * 100.0, 4)
    return round(val, 4)


@dataclass(frozen=True)
class WikiContextHit:
    node_id: str
    title: str
    domain: str
    node_type: str
    sw1: str
    active_era: str
    status: str
    rel_path: str
    active_thesis_excerpt: str = ""
    snippet: str = ""


@dataclass(frozen=True)
class LakePitHealth:
    available: bool
    db_path: str
    catalog_tables: int = 0
    quarantine_rows: int = 0
    bars_rows: int = 0
    pit_verified: bool = False
    issues: list[str] = field(default_factory=list)


class UnifiedStoreAdapter:
    """Read-only adapter unifying Option-A SQLite lake, DataHub fallback, and research-wiki."""

    def __init__(
        self,
        *,
        db_path: Path | str | None = None,
        wiki_root: Path | str | None = None,
        datahub_executor: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_UNIFIED_LAKE_DB
        self.wiki_root = Path(wiki_root) if wiki_root is not None else DEFAULT_RESEARCH_WIKI_ROOT
        self._datahub_executor = datahub_executor

    @property
    def lake_available(self) -> bool:
        return self.db_path.is_file()

    @property
    def wiki_available(self) -> bool:
        return (self.wiki_root / DEFAULT_INDEX_FILENAME).is_file()

    def _connect_ro(self) -> sqlite3.Connection:
        if not self.db_path.is_file():
            raise FileNotFoundError(f"unified_lake_db_missing:{self.db_path}")
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=15.0)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
            (table_name,),
        ).fetchone()
        return row is not None

    @staticmethod
    def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
        return {str(r[1]) for r in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()}

    def _fallback_datahub(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        as_of: str | None = None,
    ) -> list[dict[str, Any]]:
        if self._datahub_executor is None:
            return []
        req = dict(arguments)
        if as_of and "as_of" not in req:
            req["as_of"] = str(as_of)[:10]
        try:
            resp = self._datahub_executor(tool_name, req)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            log.warning("unified_adapter_datahub_fallback_failed", tool=tool_name, error=str(exc))
            return []
        if not isinstance(resp, dict):
            return []
        rows = resp.get("rows") or resp.get("sample_rows") or []
        parsed = [dict(item) for item in rows if isinstance(item, dict)]
        return _filter_rows_pit(parsed, as_of)

    def read_asset_profile(self, symbol: str) -> dict[str, Any]:
        """Read normalized asset metadata from dim_assets (or DataHub fallback)."""
        canonical = normalize_a_share_symbol(symbol)
        if self.lake_available:
            with self._connect_ro() as conn:
                if self._table_exists(conn, "dim_assets"):
                    row = conn.execute(
                        "SELECT * FROM dim_assets WHERE symbol = ? OR code = ? LIMIT 1",
                        (canonical, canonical.split(".")[0]),
                    ).fetchone()
                    if row is not None:
                        return dict(row)
        rows = self._fallback_datahub("get_stock_profile", {"asset": canonical})
        return rows[0] if rows else {"symbol": canonical, "name": "", "sector_sw1": ""}

    def read_adjusted_bars(
        self,
        symbol: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        adjust: str = "qfq",
        as_of: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Read daily bars from bars_daily_raw + adjustment_factors with strict PIT cutoff."""
        canonical = normalize_a_share_symbol(symbol)
        effective_end = end_date
        if as_of is not None:
            as_of_day = str(as_of)[:10]
            if effective_end is None or as_of_day < effective_end:
                effective_end = as_of_day

        if self.lake_available:
            with self._connect_ro() as conn:
                if self._table_exists(conn, "bars_daily_raw"):
                    clauses = ["symbol = ?"]
                    params: list[Any] = [canonical]
                    if start_date:
                        clauses.append("trade_date >= ?")
                        params.append(str(start_date)[:10])
                    if effective_end:
                        clauses.append("trade_date <= ?")
                        params.append(str(effective_end)[:10])
                    if as_of:
                        clauses.append("(available_at IS NULL OR substr(available_at, 1, 10) <= ?)")
                        params.append(str(as_of)[:10])
                    sql = (
                        "SELECT symbol, trade_date, asset_type, open, high, low, close, preclose, "
                        "volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm, "
                        "is_st, available_at, pit_basis, source "
                        f"FROM bars_daily_raw WHERE {' AND '.join(clauses)} "
                        "ORDER BY trade_date ASC"
                    )
                    raw_rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
                    if raw_rows:
                        factors: list[tuple[str, float, float]] = []
                        if self._table_exists(conn, "adjustment_factors"):
                            f_cols = self._table_columns(conn, "adjustment_factors")
                            f_clauses = ["symbol = ?"]
                            f_params: list[Any] = [canonical]
                            if as_of:
                                f_clauses.append("trade_date <= ?")
                                f_params.append(str(as_of)[:10])
                                if "available_at" in f_cols:
                                    f_clauses.append(
                                        "(available_at IS NULL OR substr(available_at, 1, 10) <= ?)"
                                    )
                                    f_params.append(str(as_of)[:10])
                            f_sql = (
                                "SELECT trade_date, adj_factor, cum_factor FROM adjustment_factors "
                                f"WHERE {' AND '.join(f_clauses)} ORDER BY trade_date ASC"
                            )
                            factors = [
                                (str(r[0]), float(r[1] or 1.0), float(r[2] or 1.0))
                                for r in conn.execute(f_sql, f_params).fetchall()
                            ]
                        adjusted = _dynamic_adjust_bars(
                            raw_rows, factors, adjust=adjust, as_of=as_of
                        )
                        if limit is not None and limit > 0 and len(adjusted) > limit:
                            adjusted = adjusted[-limit:]
                        log.info(
                            "unified_adapter_bars_read",
                            symbol=canonical,
                            rows=len(adjusted),
                            adjust=adjust,
                            as_of=as_of or "latest",
                        )
                        return adjusted

        fallback = self._fallback_datahub(
            "get_stock_kline",
            {
                "asset": canonical,
                "start_date": start_date,
                "end_date": effective_end,
                "adjust": adjust,
            },
            as_of=as_of,
        )
        if limit is not None and limit > 0 and len(fallback) > limit:
            fallback = fallback[-limit:]
        return fallback

    def read_pit_financials(
        self,
        symbol: str,
        *,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Read PIT-safe financial ratios and latest valuation metrics for a symbol."""
        canonical = normalize_a_share_symbol(symbol)
        metrics: dict[str, Any] = {
            "symbol": canonical,
            "roe": None,
            "pe_ttm": None,
            "pb": None,
            "ps_ttm": None,
            "rev_growth": None,
            "yoy_ni": None,
            "debt_to_equity": None,
            "fcf_margin": None,
            "np_margin": None,
            "gp_margin": None,
            "eps_ttm": None,
            "cash_div_ps": None,
            "net_profit": None,
            "latest_business_date": None,
            "latest_available_at": None,
            "records": [],
        }

        if self.lake_available:
            with self._connect_ro() as conn:
                if self._table_exists(conn, "financial_records_pit"):
                    f_cols = self._table_columns(conn, "financial_records_pit")
                    unit_expr = "unit_scale" if "unit_scale" in f_cols else "NULL AS unit_scale"
                    clauses = ["symbol = ?"]
                    params: list[Any] = [canonical]
                    if as_of:
                        clauses.append("substr(available_at, 1, 10) <= ?")
                        params.append(str(as_of)[:10])
                    rows = [
                        dict(r)
                        for r in conn.execute(
                            f"SELECT business_date, available_at, pit_basis, report_type, metric_key, "
                            f"value_num, {unit_expr}, roe_avg, net_profit, np_margin, gp_margin, eps_ttm, "
                            "yoy_ni, yoy_equity, cash_div_ps, forecast_type, forecast_chg_up, "
                            "forecast_chg_down, source "
                            f"FROM financial_records_pit WHERE {' AND '.join(clauses)} "
                            "ORDER BY available_at ASC, business_date ASC",
                            params,
                        ).fetchall()
                    ]
                    metrics["records"] = rows[-20:]
                    for row in rows:
                        if row.get("business_date"):
                            metrics["latest_business_date"] = str(row["business_date"])
                        if row.get("available_at"):
                            metrics["latest_available_at"] = str(row["available_at"])
                        # BaoStock profit/growth columns (`roe_avg`, `yoy_ni`, `np_margin`, `gp_margin`)
                        # are stored as decimal ratios unless `unit_scale` explicitly declares `pct`.
                        raw_scale = row.get("unit_scale")
                        ratio_scale = raw_scale if raw_scale else "ratio"
                        if row.get("roe_avg") is not None:
                            metrics["roe"] = _to_percent_by_unit_scale(
                                float(row["roe_avg"]), ratio_scale
                            )
                        if row.get("yoy_ni") is not None:
                            metrics["yoy_ni"] = _to_percent_by_unit_scale(
                                float(row["yoy_ni"]), ratio_scale
                            )
                        if row.get("np_margin") is not None:
                            metrics["np_margin"] = _to_percent_by_unit_scale(
                                float(row["np_margin"]), ratio_scale
                            )
                        if row.get("gp_margin") is not None:
                            metrics["gp_margin"] = _to_percent_by_unit_scale(
                                float(row["gp_margin"]), ratio_scale
                            )
                        if row.get("eps_ttm") is not None:
                            metrics["eps_ttm"] = float(row["eps_ttm"])
                        if row.get("cash_div_ps") is not None:
                            metrics["cash_div_ps"] = float(row["cash_div_ps"])
                        if row.get("net_profit") is not None:
                            metrics["net_profit"] = float(row["net_profit"])

                        mkey = str(row.get("metric_key") or "").strip().lower()
                        mval = row.get("value_num")
                        if mval is not None:
                            if mkey in {"rev_growth", "revenue_yoy", "yoy_rev"}:
                                metrics["rev_growth"] = _to_percent_by_unit_scale(
                                    float(mval), raw_scale
                                )
                            elif mkey in {"debt_to_equity", "debt_equity_ratio"}:
                                metrics["debt_to_equity"] = float(mval)
                            elif mkey in {"fcf_margin", "free_cash_flow_margin"}:
                                metrics["fcf_margin"] = _to_percent_by_unit_scale(
                                    float(mval), raw_scale
                                )

                # Supplement latest PIT valuation from bars_daily_raw
                if self._table_exists(conn, "bars_daily_raw"):
                    b_clauses = ["symbol = ?"]
                    b_params: list[Any] = [canonical]
                    if as_of:
                        b_clauses.append("trade_date <= ?")
                        b_params.append(str(as_of)[:10])
                        b_clauses.append(
                            "(available_at IS NULL OR substr(available_at, 1, 10) <= ?)"
                        )
                        b_params.append(str(as_of)[:10])
                    latest_bar = conn.execute(
                        "SELECT trade_date, close, pe_ttm, pb_mrq, ps_ttm "
                        f"FROM bars_daily_raw WHERE {' AND '.join(b_clauses)} "
                        "ORDER BY trade_date DESC LIMIT 1",
                        b_params,
                    ).fetchone()
                    if latest_bar is not None:
                        if latest_bar["pe_ttm"] is not None:
                            metrics["pe_ttm"] = float(latest_bar["pe_ttm"])
                        if latest_bar["pb_mrq"] is not None:
                            metrics["pb"] = float(latest_bar["pb_mrq"])
                        if latest_bar["ps_ttm"] is not None:
                            metrics["ps_ttm"] = float(latest_bar["ps_ttm"])
                        metrics["latest_trade_date"] = str(latest_bar["trade_date"])
                        metrics["latest_close"] = (
                            float(latest_bar["close"]) if latest_bar["close"] is not None else None
                        )

        if not metrics["records"] and self._datahub_executor is not None:
            fb_rows = self._fallback_datahub(
                "get_stock_financials", {"asset": canonical}, as_of=as_of
            )
            if fb_rows:
                metrics["records"] = fb_rows[:20]
                latest = fb_rows[-1]
                for key in ("roe", "pe_ttm", "pb", "rev_growth", "debt_to_equity", "fcf_margin"):
                    if metrics.get(key) is None and latest.get(key) is not None:
                        metrics[key] = float(latest[key])

        return metrics

    def read_lhb_rows(
        self,
        symbol: str | None = None,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        as_of: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Read PIT Dragon-Tiger List (LHB) rows from Option-A flow_margin_pit."""
        canonical = normalize_a_share_symbol(symbol) if symbol else None
        if self.lake_available:
            with self._connect_ro() as conn:
                if self._table_exists(conn, "flow_margin_pit"):
                    clauses = ["record_type IN ('dragon_tiger', 'lhb')"]
                    params: list[Any] = []
                    if canonical:
                        clauses.append("symbol = ?")
                        params.append(canonical)
                    if start_date:
                        clauses.append("business_date >= ?")
                        params.append(str(start_date)[:10])
                    if end_date:
                        clauses.append("business_date <= ?")
                        params.append(str(end_date)[:10])
                    if as_of:
                        clauses.append("substr(available_at, 1, 10) <= ?")
                        params.append(str(as_of)[:10])
                    params.append(max(1, int(limit)))
                    rows = conn.execute(
                        "SELECT symbol, business_date AS trade_date, available_at, pit_basis, "
                        "sub_key AS seat_name, name, close, pct_chg, net_buy, buy_amt, sell_amt, "
                        "lhb_amt, mkt_amt, net_buy_ratio, reason, interpretation, source "
                        f"FROM flow_margin_pit WHERE {' AND '.join(clauses)} "
                        "ORDER BY business_date DESC LIMIT ?",
                        params,
                    ).fetchall()
                    out = [dict(r) for r in rows]
                    log.info(
                        "unified_adapter_lhb_read",
                        symbol=canonical or "ALL",
                        rows=len(out),
                    )
                    return out

        return self._fallback_datahub(
            "get_stock_board",
            {"asset": canonical, "start_date": start_date, "end_date": end_date},
            as_of=as_of,
        )

    def read_announcements_rows(
        self,
        symbol: str | None = None,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        as_of: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Read corporate announcement/event rows aligned to Option-A doc_metadata_index & event_timeline_pit DDL."""
        canonical = normalize_a_share_symbol(symbol) if symbol else None
        results: list[dict[str, Any]] = []
        if self.lake_available:
            with self._connect_ro() as conn:
                if self._table_exists(conn, "doc_metadata_index"):
                    clauses = ["1=1"]
                    params: list[Any] = []
                    if canonical:
                        clauses.append("symbol = ?")
                        params.append(canonical)
                    if start_date:
                        clauses.append("business_date >= ?")
                        params.append(str(start_date)[:10])
                    if end_date:
                        clauses.append("business_date <= ?")
                        params.append(str(end_date)[:10])
                    if as_of:
                        clauses.append("substr(available_at, 1, 10) <= ?")
                        params.append(str(as_of)[:10])
                    params.append(max(1, int(limit)))
                    rows = conn.execute(
                        "SELECT doc_id, doc_type, symbol, business_date, available_at, "
                        "pit_basis, title, publisher, url, source "
                        f"FROM doc_metadata_index WHERE {' AND '.join(clauses)} "
                        "ORDER BY business_date DESC LIMIT ?",
                        params,
                    ).fetchall()
                    results.extend(dict(r) for r in rows)

                if not results and self._table_exists(conn, "event_timeline_pit"):
                    clauses = ["1=1"]
                    params = []
                    if canonical:
                        clauses.append("symbol = ?")
                        params.append(canonical)
                    if start_date:
                        clauses.append("business_date >= ?")
                        params.append(str(start_date)[:10])
                    if end_date:
                        clauses.append("business_date <= ?")
                        params.append(str(end_date)[:10])
                    if as_of:
                        clauses.append("substr(available_at, 1, 10) <= ?")
                        params.append(str(as_of)[:10])
                    params.append(max(1, int(limit)))
                    rows = conn.execute(
                        "SELECT event_id, event_type, symbol, business_date, available_at, "
                        "pit_basis, title, impact_direction, severity, metadata_json, source "
                        f"FROM event_timeline_pit WHERE {' AND '.join(clauses)} "
                        "ORDER BY business_date DESC LIMIT ?",
                        params,
                    ).fetchall()
                    results.extend(dict(r) for r in rows)

        if not results and self._datahub_executor is not None:
            results = self._fallback_datahub(
                "search_announcements",
                {"asset": canonical, "start_date": start_date, "end_date": end_date},
                as_of=as_of,
            )[:limit]
        return results

    def read_macro_series(
        self,
        series_id: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        as_of: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Read PIT macro time series from Option-A macro_series_pit."""
        if self.lake_available:
            with self._connect_ro() as conn:
                if self._table_exists(conn, "macro_series_pit"):
                    clauses = ["series_id = ?"]
                    params: list[Any] = [series_id]
                    if start_date:
                        clauses.append("business_date >= ?")
                        params.append(str(start_date)[:10])
                    if end_date:
                        clauses.append("business_date <= ?")
                        params.append(str(end_date)[:10])
                    if as_of:
                        clauses.append("substr(available_at, 1, 10) <= ?")
                        params.append(str(as_of)[:10])
                    rows = conn.execute(
                        "SELECT series_id, business_date AS date, available_at, pit_basis, "
                        "value, frequency, release_lag_days, source "
                        f"FROM macro_series_pit WHERE {' AND '.join(clauses)} "
                        "ORDER BY business_date ASC",
                        params,
                    ).fetchall()
                    out = [dict(r) for r in rows]
                    if limit > 0 and len(out) > limit:
                        out = out[-limit:]
                    return out
        return self._fallback_datahub(
            "get_economic_series",
            {"series_id": series_id, "start_date": start_date, "end_date": end_date},
            as_of=as_of,
        )[:limit]

    def list_macro_series_ids(self) -> list[str]:
        """List available macro series IDs in the unified lake."""
        if not self.lake_available:
            return []
        with self._connect_ro() as conn:
            if not self._table_exists(conn, "macro_series_pit"):
                return []
            return [
                str(r[0])
                for r in conn.execute(
                    "SELECT DISTINCT series_id FROM macro_series_pit ORDER BY series_id"
                ).fetchall()
            ]

    def read_market_regime(
        self,
        *,
        as_of: str | None = None,
        limit: int = 60,
    ) -> list[dict[str, Any]]:
        """Read market regime / ERP / breadth daily rows with strict PIT `available_at` filtering."""
        if not self.lake_available:
            return []
        with self._connect_ro() as conn:
            if not self._table_exists(conn, "market_regime_daily"):
                return []
            clauses = ["1=1"]
            params: list[Any] = []
            if as_of:
                clauses.append("trade_date <= ?")
                params.append(str(as_of)[:10])
                clauses.append("(available_at IS NULL OR substr(available_at, 1, 10) <= ?)")
                params.append(str(as_of)[:10])
            rows = conn.execute(
                "SELECT trade_date, available_at, regime_label, trend_score, breadth_up_ratio, "
                "pct_above_ma20, pct_above_ma60, limit_up_count, limit_down_count, "
                "sentiment_phase, fan_rotation_speed, bubble_temp_score, erp_spread, "
                "growth_vs_value_20d, large_vs_small_20d "
                f"FROM market_regime_daily WHERE {' AND '.join(clauses)} "
                "ORDER BY trade_date DESC LIMIT ?",
                (*params, max(1, int(limit))),
            ).fetchall()
            out = [dict(r) for r in rows]
            out.reverse()
            return out

    def read_holders_events(
        self,
        symbol: str,
        *,
        as_of: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Read PIT shareholder count / holder events from holders_events_pit."""
        canonical = normalize_a_share_symbol(symbol)
        if not self.lake_available:
            return []
        with self._connect_ro() as conn:
            if not self._table_exists(conn, "holders_events_pit"):
                return []
            clauses = ["symbol = ?"]
            params: list[Any] = [canonical]
            if as_of:
                clauses.append("substr(available_at, 1, 10) <= ?")
                params.append(str(as_of)[:10])
            rows = conn.execute(
                "SELECT * FROM holders_events_pit "
                f"WHERE {' AND '.join(clauses)} ORDER BY business_date DESC LIMIT ?",
                (*params, max(1, int(limit))),
            ).fetchall()
            return [dict(r) for r in rows]

    def read_waves_and_patterns(
        self,
        symbol: str,
        *,
        as_of: str | None = None,
        limit: int = 12,
    ) -> dict[str, list[dict[str, Any]]]:
        """Read recent dual-level waves (real `t_start`/`t_end` DDL) and PIT technical patterns."""
        canonical = normalize_a_share_symbol(symbol)
        waves: list[dict[str, Any]] = []
        patterns: list[dict[str, Any]] = []
        if not self.lake_available:
            return {"waves": waves, "patterns": patterns}
        with self._connect_ro() as conn:
            if self._table_exists(conn, "waves_dual_level"):
                clauses = ["symbol = ?"]
                params: list[Any] = [canonical]
                if as_of:
                    clauses.append("t_end <= ?")
                    params.append(str(as_of)[:10])
                rows = conn.execute(
                    "SELECT wave_id, symbol, board_type, level, direction, t_start, t_end, "
                    "trading_days, start_price, end_price, ret_total, ret_alpha, "
                    "max_drawdown_in_wave, regime_at_start, era_id, confidence "
                    f"FROM waves_dual_level WHERE {' AND '.join(clauses)} "
                    "ORDER BY t_end DESC LIMIT ?",
                    (*params, max(1, int(limit))),
                ).fetchall()
                waves = [{**dict(r), "retrospective_confirmed": True} for r in rows]
            if self._table_exists(conn, "pattern_events_pit"):
                p_cols = self._table_columns(conn, "pattern_events_pit")
                clauses = ["symbol = ?"]
                params = [canonical]
                if as_of:
                    clauses.append("trade_date <= ?")
                    params.append(str(as_of)[:10])
                    if "available_at" in p_cols:
                        clauses.append("(available_at IS NULL OR substr(available_at, 1, 10) <= ?)")
                        params.append(str(as_of)[:10])
                rows = conn.execute(
                    f"SELECT * FROM pattern_events_pit WHERE {' AND '.join(clauses)} "
                    "ORDER BY trade_date DESC LIMIT ?",
                    (*params, max(1, int(limit))),
                ).fetchall()
                patterns = [dict(r) for r in rows]
        return {"waves": waves, "patterns": patterns}

    def read_fund_records(
        self,
        fund_code: str,
        *,
        as_of: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Read PIT fund records aligned to Option-A `fund_records_pit` DDL."""
        cleaned = str(fund_code or "").strip().upper()
        if self.lake_available:
            with self._connect_ro() as conn:
                if self._table_exists(conn, "fund_records_pit"):
                    clauses = ["symbol = ?"]
                    params: list[Any] = [cleaned]
                    if as_of:
                        clauses.append("substr(available_at, 1, 10) <= ?")
                        params.append(str(as_of)[:10])
                    rows = conn.execute(
                        "SELECT symbol, business_date, available_at, pit_basis, record_type, "
                        "item_key, unit_nav, acc_nav, shares, payload_json, source "
                        f"FROM fund_records_pit WHERE {' AND '.join(clauses)} "
                        "ORDER BY business_date DESC LIMIT ?",
                        (*params, max(1, int(limit))),
                    ).fetchall()
                    if rows:
                        return [dict(r) for r in rows]
        return self._fallback_datahub("get_fund_detail", {"asset": cleaned}, as_of=as_of)[:limit]

    def query_wiki_context(
        self,
        query: str,
        *,
        sw1: str | None = None,
        domain: str | None = None,
        limit: int = 5,
    ) -> list[WikiContextHit]:
        """Search research-wiki V2 FTS5 index and attach Current Active Thesis excerpts."""
        if not self.wiki_available:
            return []
        try:
            hits = search_wiki_index(
                self.wiki_root / DEFAULT_INDEX_FILENAME,
                query=query,
                sw1=sw1,
                domain=domain,
                limit=limit,
            )
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            log.warning("unified_adapter_wiki_search_failed", query=query, error=str(exc))
            return []

        enriched: list[WikiContextHit] = []
        for hit in hits:
            excerpt = ""
            node_path = self.wiki_root / hit.rel_path
            if node_path.is_file():
                try:
                    excerpt = _extract_active_thesis_summary(node_path.read_text(encoding="utf-8"))
                except OSError:
                    excerpt = ""
            enriched.append(
                WikiContextHit(
                    node_id=hit.node_id,
                    title=hit.title,
                    domain=hit.domain,
                    node_type=hit.node_type,
                    sw1=hit.sw1,
                    active_era=hit.active_era,
                    status=hit.status,
                    rel_path=hit.rel_path,
                    active_thesis_excerpt=excerpt,
                    snippet=hit.snippet,
                )
            )
        return enriched

    def inspect_lake_pit_health(self) -> LakePitHealth:
        """Inspect Option-A lake data_catalog and dq_quarantine status for quant_audit R9."""
        if not self.lake_available:
            return LakePitHealth(
                available=False,
                db_path=str(self.db_path),
                pit_verified=False,
                issues=["unified_lake_db_missing"],
            )
        issues: list[str] = []
        with self._connect_ro() as conn:
            has_bars = self._table_exists(conn, "bars_daily_raw")
            has_adj = self._table_exists(conn, "adjustment_factors")
            has_catalog = self._table_exists(conn, "data_catalog")
            has_quarantine = self._table_exists(conn, "dq_quarantine")
            if not has_bars:
                issues.append("missing_table:bars_daily_raw")
            if not has_adj:
                issues.append("missing_table:adjustment_factors")
            if not has_catalog:
                issues.append("missing_table:data_catalog")
            catalog_tables = (
                int(conn.execute("SELECT COUNT(*) FROM data_catalog").fetchone()[0])
                if has_catalog
                else 0
            )
            quarantine_rows = (
                int(conn.execute("SELECT COUNT(*) FROM dq_quarantine").fetchone()[0])
                if has_quarantine
                else 0
            )
            bars_rows = (
                int(conn.execute("SELECT COUNT(*) FROM bars_daily_raw").fetchone()[0])
                if has_bars
                else 0
            )
            if bars_rows <= 0:
                issues.append("bars_daily_raw_empty")
            pit_verified = not issues and bars_rows > 0
            return LakePitHealth(
                available=True,
                db_path=str(self.db_path),
                catalog_tables=catalog_tables,
                quarantine_rows=quarantine_rows,
                bars_rows=bars_rows,
                pit_verified=pit_verified,
                issues=issues,
            )


def load_json_safe(raw: str | None) -> dict[str, Any]:
    """Parse optional JSON column safely without throwing on empty strings."""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}
