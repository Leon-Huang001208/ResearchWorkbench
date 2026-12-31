"""Non-bar Option-A unified lake read-through query planners (calendar, financials, derivatives, bonds, funds)."""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any

from core.observability import get_logger

from ...datahub import providers
from ...datahub.contracts import BusinessQuery
from ...datahub.providers_akshare import SINA_FINANCIAL_SCHEMA
from ...datahub.providers_baostock import FINANCIAL_SCHEMA as BAOSTOCK_FINANCIAL_SCHEMA
from ...datahub.providers_baostock_cashflow import CASH_FLOW_SCHEMA
from ..models import canonical_json_bytes, normalize_date_str, parse_utc_datetime
from .helpers import (
    _SHANGHAI_TZ,
    LocalReadThroughPlan,
    _deduplicate_rows_by_date,
    _lake_window_has_coverage_gap,
    _map_lake_source,
    _resolve_global_commodity_lake_candidates,
)

log = get_logger(__name__)


def _opt_finite_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _pct_or_ratio(pct_val: Any, ratio_val: Any) -> float | None:
    pv = _opt_finite_float(pct_val)
    if pv is not None:
        return round(pv, 4)
    rv = _opt_finite_float(ratio_val)
    return round(rv * 100.0, 4) if rv is not None else None


def _plan_trading_calendar(
    conn: sqlite3.Connection,
    params: dict[str, Any],
    *,
    exact_source: str | None,
    allowed_sources: set[str] | None,
) -> LocalReadThroughPlan | None:
    market = str(params.get("market", "CN")).strip().upper() or "CN"
    start_d = normalize_date_str(params.get("start_date")) if params.get("start_date") else None
    end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
    clauses = ["market = ?"]
    sql_params: list[Any] = [market]
    if start_d:
        clauses.append("trade_date >= ?")
        sql_params.append(start_d)
    if end_d:
        clauses.append("trade_date <= ?")
        sql_params.append(end_d)
    rows_db = conn.execute(
        f"SELECT market, trade_date, is_trading_day, source FROM trading_calendar WHERE {' AND '.join(clauses)} ORDER BY trade_date ASC",
        sql_params,
    ).fetchall()
    if not rows_db:
        return None
    # This result carries one authorization fingerprint. Never relabel a calendar.
    if any(not str(row["source"] or "").strip() for row in rows_db):
        return None
    sources = {_map_lake_source(row["source"]) for row in rows_db}
    if len(sources) != 1 or "" in sources:
        return None
    mapped_source = sources.pop()
    if exact_source is not None and mapped_source != exact_source:
        return None
    if allowed_sources is not None and mapped_source not in allowed_sources:
        return None
    out_rows = [
        {
            "market": str(r["market"]),
            "date": str(r["trade_date"]),
            "is_trading_day": bool(int(r["is_trading_day"])),
        }
        for r in rows_db
    ]
    raw_bytes = [canonical_json_bytes(out_rows)]
    res = providers.Result(
        rows=out_rows,
        raw=raw_bytes,
        source_url=f"unified-lake://trading_calendar/{mapped_source}",
        status="complete",
        pages_fetched=1,
        provider_total=len(out_rows),
        pagination_complete=True,
        fields={"is_trading_day": {"unit": "boolean", "currency": None}},
        as_of=max((str(r["trade_date"]) for r in rows_db), default=None),
        raw_bytes=sum(len(b) for b in raw_bytes),
        provider_id=mapped_source,
        metadata={
            "local_store_hit": True,
            "unified_lake_hit": True,
            "local_store_sources": [mapped_source],
            "local_store_dataset_id": "unified_lake.trading_calendar",
            "availability_basis": "official_release",
            "historical_point_in_time": True,
            "quality_accepted": True,
        },
    )
    return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)


def _plan_financials(
    conn: sqlite3.Connection,
    params: dict[str, Any],
    *,
    as_of_day: str | None,
    exact_source: str | None,
    allowed_sources: set[str] | None,
) -> LocalReadThroughPlan | None:
    asset = str(params.get("asset", "")).strip().upper()
    if not asset:
        return None

    raw_stmts = params.get("statements")
    req_stmts: set[str] = set()
    if isinstance(raw_stmts, str) and raw_stmts.strip():
        req_stmts.add(raw_stmts.strip())
    elif isinstance(raw_stmts, (list, tuple, set)):
        req_stmts = {str(s).strip() for s in raw_stmts if str(s).strip()}
    ds_param = str(params.get("dataset") or "").strip()
    if ds_param:
        req_stmts.add(ds_param)

    raw_periods = params.get("periods")
    req_periods: set[str] = set()
    period_limit: int | None = None
    if isinstance(raw_periods, int) and not isinstance(raw_periods, bool):
        if raw_periods > 0:
            period_limit = raw_periods
    elif isinstance(raw_periods, str) and raw_periods.strip():
        req_periods.add(normalize_date_str(raw_periods.strip()))
    elif isinstance(raw_periods, (list, tuple, set)):
        req_periods = {normalize_date_str(str(p).strip()) for p in raw_periods if str(p).strip()}

    req_schema = str(params.get("schema_version") or "").strip() or None

    # CN A-share `indicators` / `metrics` read-through from WorkDisk `financial_records_pit`
    # (`eastmoney_pit_cpd` rows carry ROE, gross/net margin, revenue, net profit, YoY, BPS, OCF/share).
    if (
        req_stmts in ({"indicators"}, {"metrics"})
        and req_schema is None
        and asset.endswith((".SH", ".SZ", ".BJ"))
        and exact_source in (None, "akshare")
        and (allowed_sources is None or "akshare" in allowed_sources)
    ):
        ind_clauses = [
            "symbol = ?",
            "report_type = 'profit'",
            "source = 'eastmoney_pit_cpd'",
        ]
        ind_params: list[Any] = [asset]
        if as_of_day is not None:
            ind_clauses.append("available_at <= ?")
            ind_clauses.append("business_date <= ?")
            ind_params.extend([as_of_day, as_of_day])
        if req_periods:
            ordered_p = sorted(req_periods)
            ind_clauses.append(f"business_date IN ({','.join(['?'] * len(ordered_p))})")
            ind_params.extend(ordered_p)

        ind_rows_db = conn.execute(
            f"""
            SELECT symbol, business_date, available_at, pit_basis,
                   roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
                   yoy_ni, raw_json, source
            FROM financial_records_pit
            WHERE {' AND '.join(ind_clauses)}
            ORDER BY business_date DESC, available_at DESC
            """,
            ind_params,
        ).fetchall()
        if ind_rows_db:
            dedup_rows: list[Any] = []
            seen_dates: set[str] = set()
            for row in ind_rows_db:
                bdate = str(row["business_date"])
                if bdate in seen_dates:
                    continue
                seen_dates.add(bdate)
                dedup_rows.append(row)
                if period_limit is not None and len(dedup_rows) >= period_limit:
                    break
            if not req_periods or req_periods.issubset(seen_dates):
                ind_out: list[dict[str, Any]] = []
                for r in dedup_rows:
                    rj: dict[str, Any] = {}
                    raw_txt = r["raw_json"]
                    if isinstance(raw_txt, str) and raw_txt.strip():
                        try:
                            parsed_rj = json.loads(raw_txt)
                            if isinstance(parsed_rj, dict):
                                rj = parsed_rj
                        except ValueError:
                            rj = {}
                    np_m = _opt_finite_float(r["np_margin"])
                    ind_out.append(
                        {
                            "asset": str(r["symbol"]),
                            "report_period": str(r["business_date"]),
                            "pub_date": str(r["available_at"]),
                            "statement": "indicators",
                            "revenue": _opt_finite_float(rj.get("revenue")),
                            "net_profit": (
                                _opt_finite_float(rj.get("parent_netprofit"))
                                if _opt_finite_float(rj.get("parent_netprofit")) is not None
                                else _opt_finite_float(r["net_profit"])
                            ),
                            "roe": _pct_or_ratio(rj.get("weightavg_roe_pct"), r["roe_avg"]),
                            "gross_profit_margin": _pct_or_ratio(
                                rj.get("gross_margin_pct"), r["gp_margin"]
                            ),
                            "net_profit_margin": (
                                round(np_m * 100.0, 4) if np_m is not None else None
                            ),
                            "revenue_yoy": _opt_finite_float(rj.get("yoy_rev_pct")),
                            "net_profit_yoy": _pct_or_ratio(rj.get("yoy_ni_pct"), r["yoy_ni"]),
                            "eps": _opt_finite_float(rj.get("basic_eps")),
                            "eps_ttm": _opt_finite_float(r["eps_ttm"]),
                            "bps": _opt_finite_float(rj.get("bps")),
                            "ocf_per_share": _opt_finite_float(rj.get("ocf_ps")),
                            "debt_to_assets": None,
                        }
                    )
                raw_bytes = [canonical_json_bytes(ind_out)]
                ind_res = providers.Result(
                    rows=ind_out,
                    raw=raw_bytes,
                    source_url="unified-lake://financial_records_pit/eastmoney_pit_cpd",
                    status="complete",
                    pages_fetched=1,
                    provider_total=len(ind_out),
                    pagination_complete=True,
                    fields={},
                    as_of=max((str(r["business_date"]) for r in dedup_rows), default=None),
                    raw_bytes=sum(len(b) for b in raw_bytes),
                    provider_id="akshare",
                    metadata={
                        "local_store_hit": True,
                        "unified_lake_hit": True,
                        "local_store_sources": ["akshare"],
                        "local_store_dataset_id": "unified_lake.financial_records_pit.indicators",
                        "lake_raw_source": "eastmoney_pit_cpd",
                        "availability_basis": str(dedup_rows[0]["pit_basis"] or "official_release"),
                        "historical_point_in_time": True,
                        "quality_accepted": True,
                    },
                )
                return LocalReadThroughPlan(
                    status="complete", local_result=ind_res, source="akshare"
                )

    clauses = ["symbol = ?"]
    sql_params: list[Any] = [asset]
    if as_of_day is not None:
        clauses.append("available_at <= ?")
        sql_params.append(as_of_day)
    if req_stmts:
        ordered_stmts = sorted(req_stmts)
        clauses.append(f"report_type IN ({','.join(['?'] * len(ordered_stmts))})")
        sql_params.extend(ordered_stmts)
    if req_periods:
        ordered_periods = sorted(req_periods)
        clauses.append(f"business_date IN ({','.join(['?'] * len(ordered_periods))})")
        sql_params.extend(ordered_periods)

    rows_db = conn.execute(
        f"""
        SELECT symbol, business_date, available_at, pit_basis, report_type,
               roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
               yoy_ni, yoy_equity, cash_div_ps, forecast_type,
               forecast_chg_up, forecast_chg_down, source
        FROM financial_records_pit
        WHERE {' AND '.join(clauses)}
        ORDER BY business_date ASC, available_at ASC
        """,
        sql_params,
    ).fetchall()
    if not rows_db:
        return None

    row_sources = {_map_lake_source(r["source"]) for r in rows_db}
    if "" in row_sources:
        return None
    if exact_source is not None and row_sources != {exact_source}:
        return None
    if allowed_sources is not None and not row_sources.issubset(allowed_sources):
        return None
    mapped_source = (
        exact_source if exact_source is not None else _map_lake_source(str(rows_db[-1]["source"]))
    )

    found_stmts = {str(r["report_type"]) for r in rows_db}
    found_periods = {str(r["business_date"]) for r in rows_db}
    found_pairs = {(str(r["report_type"]), str(r["business_date"])) for r in rows_db}
    if req_stmts and not req_stmts.issubset(found_stmts):
        return None
    if req_periods and not req_periods.issubset(found_periods):
        return None
    if req_stmts and req_periods:
        required_pairs = {(s, p) for s in req_stmts for p in req_periods}
        if not required_pairs.issubset(found_pairs):
            return None

    schema_version: str | None = None
    if mapped_source == "baostock":
        if found_stmts == {"cash_flow"}:
            schema_version = CASH_FLOW_SCHEMA
        elif found_stmts.issubset({"profit", "profitability", "growth", "dividend"}):
            schema_version = BAOSTOCK_FINANCIAL_SCHEMA
    elif mapped_source == "akshare" and found_stmts == {"income_statement"}:
        schema_version = SINA_FINANCIAL_SCHEMA
    if req_schema is not None and schema_version != req_schema:
        return None

    out_rows = [
        {
            "asset": str(r["symbol"]),
            "report_period": str(r["business_date"]),
            "pub_date": str(r["available_at"]),
            "statement": str(r["report_type"]),
            "roe_avg": r["roe_avg"],
            "net_profit": r["net_profit"],
            "np_margin": r["np_margin"],
            "gp_margin": r["gp_margin"],
            "eps_ttm": r["eps_ttm"],
            "yoy_ni": r["yoy_ni"],
            "yoy_equity": r["yoy_equity"],
            "cash_div_ps": r["cash_div_ps"],
        }
        for r in rows_db
    ]
    raw_bytes = [canonical_json_bytes(out_rows)]
    metadata: dict[str, Any] = {
        "local_store_hit": True,
        "unified_lake_hit": True,
        "local_store_sources": sorted(row_sources),
        "local_store_dataset_id": "unified_lake.financial_records_pit",
        "availability_basis": str(rows_db[0]["pit_basis"] or "official_release"),
        "historical_point_in_time": True,
        "quality_accepted": True,
    }
    if schema_version is not None:
        metadata["schema_version"] = schema_version
    res = providers.Result(
        rows=out_rows,
        raw=raw_bytes,
        source_url=f"unified-lake://financial_records_pit/{mapped_source}",
        status="complete",
        pages_fetched=1,
        provider_total=len(out_rows),
        pagination_complete=True,
        fields={},
        as_of=max((str(r["business_date"]) for r in rows_db), default=None),
        raw_bytes=sum(len(b) for b in raw_bytes),
        provider_id=mapped_source,
        metadata=metadata,
    )
    return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)


def _plan_ext_eastmoney_highlights(
    conn: sqlite3.Connection,
    params: dict[str, Any],
    *,
    as_of_day: str | None,
) -> LocalReadThroughPlan | None:
    args_raw = params.get("arguments_json")
    code6 = ""
    page_num = 1
    if isinstance(args_raw, str) and args_raw.strip():
        try:
            parsed_args = json.loads(args_raw)
            inner = parsed_args.get("params") if isinstance(parsed_args, dict) else None
            if isinstance(inner, dict):
                code6 = str(inner.get("code") or "").strip().upper().split(".")[0]
                page_num = int(inner.get("page") or 1)
        except (ValueError, TypeError):
            code6 = ""
    if not (len(code6) == 6 and code6.isdigit() and page_num == 1):
        return None

    hl_clauses = [
        "symbol IN (?, ?, ?)",
        "report_type = 'profit'",
        "source = 'eastmoney_pit_cpd'",
    ]
    hl_params: list[Any] = [f"{code6}.SH", f"{code6}.SZ", f"{code6}.BJ"]
    if as_of_day is not None:
        hl_clauses.append("available_at <= ?")
        hl_clauses.append("business_date <= ?")
        hl_params.extend([as_of_day, as_of_day])
    hl_rows_db = conn.execute(
        f"""
        SELECT symbol, business_date, available_at, pit_basis,
               roe_avg, net_profit, np_margin, gp_margin, yoy_ni, raw_json
        FROM financial_records_pit
        WHERE {' AND '.join(hl_clauses)}
        ORDER BY business_date DESC, available_at DESC
        """,
        hl_params,
    ).fetchall()
    if not hl_rows_db:
        return None

    dedup_hl: list[Any] = []
    seen_hl_dates: set[str] = set()
    for row in hl_rows_db:
        sym_str = str(row["symbol"]).upper()
        if not sym_str.endswith((".SH", ".SZ", ".BJ")):
            continue
        bdate = str(row["business_date"])
        if bdate in seen_hl_dates:
            continue
        seen_hl_dates.add(bdate)
        dedup_hl.append(row)
        if len(dedup_hl) >= 20:
            break
    if not dedup_hl:
        return None

    hl_out: list[dict[str, Any]] = []
    for r in dedup_hl:
        rj: dict[str, Any] = {}
        raw_txt = r["raw_json"]
        if isinstance(raw_txt, str) and raw_txt.strip():
            try:
                parsed_rj = json.loads(raw_txt)
                if isinstance(parsed_rj, dict):
                    rj = parsed_rj
            except ValueError:
                rj = {}
        np_m = _opt_finite_float(r["np_margin"])
        hl_out.append(
            {
                "SECURITY_CODE": code6,
                "REPORTDATE": f"{r['business_date']} 00:00:00",
                "NOTICE_DATE": str(r["available_at"]),
                "TOTAL_OPERATE_INCOME": _opt_finite_float(rj.get("revenue")),
                "PARENT_NETPROFIT": (
                    _opt_finite_float(rj.get("parent_netprofit"))
                    if _opt_finite_float(rj.get("parent_netprofit")) is not None
                    else _opt_finite_float(r["net_profit"])
                ),
                "WEIGHTAVG_ROE": _pct_or_ratio(rj.get("weightavg_roe_pct"), r["roe_avg"]),
                "XSMLL": _pct_or_ratio(rj.get("gross_margin_pct"), r["gp_margin"]),
                "XSJLL": round(np_m * 100.0, 4) if np_m is not None else None,
                "TOTALOPERATEREVETZ": _opt_finite_float(rj.get("yoy_rev_pct")),
                "PARENTNETPROFITTZ": _pct_or_ratio(rj.get("yoy_ni_pct"), r["yoy_ni"]),
                "BPS": _opt_finite_float(rj.get("bps")),
                "MGJYXJJE": _opt_finite_float(rj.get("ocf_ps")),
            }
        )
    raw_bytes = [canonical_json_bytes(hl_out)]
    hl_res = providers.Result(
        rows=hl_out,
        raw=raw_bytes,
        source_url="unified-lake://financial_records_pit/eastmoney_pit_cpd",
        status="complete",
        pages_fetched=1,
        provider_total=len(hl_out),
        pagination_complete=True,
        fields={},
        as_of=max((str(r["business_date"]) for r in dedup_hl), default=None),
        raw_bytes=sum(len(b) for b in raw_bytes),
        provider_id="ext_eastmoney",
        metadata={
            "local_store_hit": True,
            "unified_lake_hit": True,
            "local_store_sources": ["ext_eastmoney"],
            "local_store_dataset_id": "unified_lake.financial_records_pit.highlights",
            "lake_raw_source": "eastmoney_pit_cpd",
            "availability_basis": str(dedup_hl[0]["pit_basis"] or "official_release"),
            "historical_point_in_time": True,
            "quality_accepted": True,
        },
    )
    return LocalReadThroughPlan(status="complete", local_result=hl_res, source="ext_eastmoney")


def _plan_derivatives(
    conn: sqlite3.Connection,
    query: BusinessQuery,
    *,
    as_of_day: str | None,
    exact_source: str | None,
    allowed_sources: set[str] | None,
) -> LocalReadThroughPlan | None:
    params = query.parameters
    raw_asset = str(params.get("asset") or params.get("symbol") or "").strip().upper()
    if not raw_asset:
        return None
    start_d = normalize_date_str(params.get("start_date")) if params.get("start_date") else None
    end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None

    commodity_match = _resolve_global_commodity_lake_candidates(raw_asset)
    if commodity_match is not None:
        canonical_sym, cand_symbols = commodity_match
        placeholders = ",".join("?" for _ in cand_symbols)
        c_clauses = [f"symbol IN ({placeholders})", "+asset_type = 'commodity'"]
        c_params: list[Any] = list(cand_symbols)
        if start_d:
            c_clauses.append("trade_date >= ?")
            c_params.append(start_d)
        if end_d:
            c_clauses.append("trade_date <= ?")
            c_params.append(end_d)
        if as_of_day is not None:
            c_clauses.append("available_at <= ?")
            c_params.append(as_of_day)
        try:
            c_rows = conn.execute(
                f"""
                SELECT symbol, trade_date, open, high, low, close, volume, amount,
                       pct_chg, available_at, pit_basis, source
                FROM bars_daily_raw
                WHERE {' AND '.join(c_clauses)}
                ORDER BY trade_date ASC
                """,
                c_params,
            ).fetchall()
        except sqlite3.Error as exc:
            log.debug(
                "unified_lake_commodity_query_failed",
                symbol=canonical_sym,
                error=str(exc),
            )
            return None
        if not c_rows:
            return None
        c_dates = {str(r["trade_date"]) for r in c_rows}
        if _lake_window_has_coverage_gap(
            c_dates,
            start_d=start_d,
            end_d=end_d,
            as_of=query.as_of,
            min_unbounded_rows=5,
        ):
            return None
        c_sources = {_map_lake_source(r["source"]) for r in c_rows}
        if "" in c_sources:
            return None
        if exact_source is not None and c_sources != {exact_source}:
            return None
        if allowed_sources is not None and not c_sources.issubset(allowed_sources):
            return None
        mapped_source = (
            exact_source
            if exact_source is not None
            else _map_lake_source(str(c_rows[-1]["source"]))
        )
        c_out_rows = [
            {
                "asset": canonical_sym,
                "date": str(r["trade_date"]),
                "open": r["open"],
                "high": r["high"],
                "low": r["low"],
                "close": r["close"],
                "volume": r["volume"],
                "turnover": r["amount"],
                "pct_chg": r["pct_chg"],
            }
            for r in c_rows
        ]
        c_raw_bytes = [canonical_json_bytes(c_out_rows)]
        c_res = providers.Result(
            rows=c_out_rows,
            raw=c_raw_bytes,
            source_url=f"unified-lake://bars_daily_raw/{mapped_source}",
            status="complete",
            pages_fetched=1,
            provider_total=len(c_out_rows),
            pagination_complete=True,
            fields={
                "open": {"unit": "currency", "currency": "USD"},
                "high": {"unit": "currency", "currency": "USD"},
                "low": {"unit": "currency", "currency": "USD"},
                "close": {"unit": "currency", "currency": "USD"},
            },
            as_of=max((str(r["trade_date"]) for r in c_rows), default=None),
            raw_bytes=sum(len(b) for b in c_raw_bytes),
            provider_id=mapped_source,
            metadata={
                "local_store_hit": True,
                "unified_lake_hit": True,
                "local_store_sources": sorted(c_sources),
                "local_store_dataset_id": "unified_lake.bars_daily_raw.commodity",
                "availability_basis": str(c_rows[0]["pit_basis"] or "exchange_close"),
                "historical_point_in_time": True,
                "quality_accepted": True,
            },
        )
        return LocalReadThroughPlan(status="complete", local_result=c_res, source=mapped_source)

    sym = raw_asset if "." in raw_asset else f"{raw_asset}.FUT"
    clauses = ["symbol = ?"]
    sql_params: list[Any] = [sym]
    if start_d:
        clauses.append("trade_date >= ?")
        sql_params.append(start_d)
    if end_d:
        clauses.append("trade_date <= ?")
        sql_params.append(end_d)
    if as_of_day is not None:
        clauses.append("available_at <= ?")
        sql_params.append(as_of_day)
    try:
        rows_db = conn.execute(
            f"""
            SELECT symbol, trade_date, contract_type, open, high, low, close, settle,
                   volume, open_interest, amount, pct_chg, available_at, pit_basis, source
            FROM derivatives_daily_raw
            WHERE {' AND '.join(clauses)}
            ORDER BY trade_date ASC
            """,
            sql_params,
        ).fetchall()
    except sqlite3.Error as exc:
        log.debug("unified_lake_derivatives_query_failed", symbol=sym, error=str(exc))
        return None
    if not rows_db:
        return None
    fut_dates = {str(r["trade_date"]) for r in rows_db}
    if _lake_window_has_coverage_gap(
        fut_dates,
        start_d=start_d,
        end_d=end_d,
        as_of=query.as_of,
        min_unbounded_rows=5,
    ):
        return None
    row_sources = {_map_lake_source(r["source"]) for r in rows_db}
    if "" in row_sources:
        return None
    if exact_source is not None and row_sources != {exact_source}:
        return None
    if allowed_sources is not None and not row_sources.issubset(allowed_sources):
        return None
    mapped_source = (
        exact_source if exact_source is not None else _map_lake_source(str(rows_db[-1]["source"]))
    )
    out_rows = [
        {
            "asset": str(r["symbol"]),
            "date": str(r["trade_date"]),
            "contract_type": str(r["contract_type"]),
            "open": r["open"],
            "high": r["high"],
            "low": r["low"],
            "close": r["close"],
            "settle": r["settle"],
            "volume": r["volume"],
            "open_interest": r["open_interest"],
            "turnover": r["amount"],
            "pct_chg": r["pct_chg"],
        }
        for r in rows_db
    ]
    raw_bytes = [canonical_json_bytes(out_rows)]
    res = providers.Result(
        rows=out_rows,
        raw=raw_bytes,
        source_url=f"unified-lake://derivatives_daily_raw/{mapped_source}",
        status="complete",
        pages_fetched=1,
        provider_total=len(out_rows),
        pagination_complete=True,
        fields={},
        as_of=max((str(r["trade_date"]) for r in rows_db), default=None),
        raw_bytes=sum(len(b) for b in raw_bytes),
        provider_id=mapped_source,
        metadata={
            "local_store_hit": True,
            "unified_lake_hit": True,
            "local_store_sources": sorted(row_sources),
            "local_store_dataset_id": "unified_lake.derivatives_daily_raw",
            "availability_basis": str(rows_db[0]["pit_basis"] or "exchange_close"),
            "historical_point_in_time": True,
            "quality_accepted": True,
        },
    )
    return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)


def _plan_bond_data(
    conn: sqlite3.Connection,
    query: BusinessQuery,
    *,
    as_of_day: str | None,
    exact_source: str | None,
    allowed_sources: set[str] | None,
) -> LocalReadThroughPlan | None:
    params = query.parameters
    raw_asset = str(params.get("asset") or params.get("code") or "").strip().upper()
    if not raw_asset:
        return None
    candidates = [raw_asset]
    if "." not in raw_asset and len(raw_asset) == 6 and raw_asset.isdigit():
        candidates.extend([f"{raw_asset}.SH", f"{raw_asset}.SZ", f"{raw_asset}.BJ"])
    start_d = normalize_date_str(params.get("start_date")) if params.get("start_date") else None
    end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
    placeholders = ",".join("?" for _ in candidates)
    clauses = [f"symbol IN ({placeholders})"]
    sql_params: list[Any] = list(candidates)
    if start_d:
        clauses.append("trade_date >= ?")
        sql_params.append(start_d)
    if end_d:
        clauses.append("trade_date <= ?")
        sql_params.append(end_d)
    if as_of_day is not None:
        clauses.append("available_at <= ?")
        sql_params.append(as_of_day)
    try:
        rows_db = conn.execute(
            f"""
            SELECT symbol, trade_date, bond_type, open, high, low, close,
                   clean_price, dirty_price, ytm, volume, amount,
                   conv_premium_pct, available_at, pit_basis, source
            FROM bond_daily_raw
            WHERE {' AND '.join(clauses)}
            ORDER BY trade_date ASC
            """,
            sql_params,
        ).fetchall()
    except sqlite3.Error as exc:
        log.debug("unified_lake_bond_query_failed", symbol=raw_asset, error=str(exc))
        return None
    if not rows_db:
        return None
    if len(candidates) > 1:
        rows_db = _deduplicate_rows_by_date(rows_db, date_col="trade_date", symbol_order=candidates)
    bond_dates = {str(r["trade_date"]) for r in rows_db}
    if _lake_window_has_coverage_gap(
        bond_dates,
        start_d=start_d,
        end_d=end_d,
        as_of=query.as_of,
        min_unbounded_rows=5,
    ):
        return None
    row_sources = {_map_lake_source(r["source"]) for r in rows_db}
    if "" in row_sources:
        return None
    if exact_source is not None and row_sources != {exact_source}:
        return None
    if allowed_sources is not None and not row_sources.issubset(allowed_sources):
        return None
    mapped_source = (
        exact_source if exact_source is not None else _map_lake_source(str(rows_db[-1]["source"]))
    )
    out_rows = [
        {
            "asset": str(r["symbol"]),
            "date": str(r["trade_date"]),
            "bond_type": str(r["bond_type"]),
            "open": r["open"],
            "high": r["high"],
            "low": r["low"],
            "close": r["close"],
            "clean_price": r["clean_price"],
            "dirty_price": r["dirty_price"],
            "ytm": r["ytm"],
            "volume": r["volume"],
            "turnover": r["amount"],
            "conv_premium_pct": r["conv_premium_pct"],
        }
        for r in rows_db
    ]
    raw_bytes = [canonical_json_bytes(out_rows)]
    res = providers.Result(
        rows=out_rows,
        raw=raw_bytes,
        source_url=f"unified-lake://bond_daily_raw/{mapped_source}",
        status="complete",
        pages_fetched=1,
        provider_total=len(out_rows),
        pagination_complete=True,
        fields={},
        as_of=max((str(r["trade_date"]) for r in rows_db), default=None),
        raw_bytes=sum(len(b) for b in raw_bytes),
        provider_id=mapped_source,
        metadata={
            "local_store_hit": True,
            "unified_lake_hit": True,
            "local_store_sources": sorted(row_sources),
            "local_store_dataset_id": "unified_lake.bond_daily_raw",
            "availability_basis": str(rows_db[0]["pit_basis"] or "exchange_close"),
            "historical_point_in_time": True,
            "quality_accepted": True,
        },
    )
    return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)


def _plan_fund_data(
    conn: sqlite3.Connection,
    query: BusinessQuery,
    *,
    as_of_day: str | None,
    exact_source: str | None,
    allowed_sources: set[str] | None,
) -> LocalReadThroughPlan | None:
    params = query.parameters
    raw_code = str(params.get("code") or params.get("asset") or "").strip().upper()
    if not raw_code:
        return None
    candidates = [raw_code]
    if "." not in raw_code and len(raw_code) == 6 and raw_code.isdigit():
        candidates.extend([f"{raw_code}.SH", f"{raw_code}.SZ"])
    elif "." in raw_code:
        candidates.append(raw_code.split(".", 1)[0])
    start_d = normalize_date_str(params.get("start_date")) if params.get("start_date") else None
    end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
    placeholders = ",".join("?" for _ in candidates)
    clauses = [f"symbol IN ({placeholders})", "record_type = 'nav'"]
    sql_params: list[Any] = list(candidates)
    if start_d:
        clauses.append("business_date >= ?")
        sql_params.append(start_d)
    if end_d:
        clauses.append("business_date <= ?")
        sql_params.append(end_d)
    if as_of_day is not None:
        clauses.append("available_at <= ?")
        sql_params.append(as_of_day)
    try:
        rows_db = conn.execute(
            f"""
            SELECT symbol, business_date, available_at, pit_basis,
                   unit_nav, acc_nav, shares, source
            FROM fund_records_pit
            WHERE {' AND '.join(clauses)}
            ORDER BY business_date ASC
            """,
            sql_params,
        ).fetchall()
    except sqlite3.Error as exc:
        log.debug("unified_lake_fund_query_failed", code=raw_code, error=str(exc))
        return None
    if not rows_db:
        return None
    if len(candidates) > 1:
        rows_db = _deduplicate_rows_by_date(
            rows_db, date_col="business_date", symbol_order=candidates
        )
    nav_dates = {str(r["business_date"]) for r in rows_db}
    if (start_d is not None or end_d is not None) and _lake_window_has_coverage_gap(
        nav_dates,
        start_d=start_d,
        end_d=end_d,
        as_of=query.as_of,
        min_unbounded_rows=1,
    ):
        return None
    row_sources = {_map_lake_source(r["source"]) for r in rows_db}
    if "" in row_sources:
        return None
    if exact_source is not None and row_sources != {exact_source}:
        return None
    if allowed_sources is not None and not row_sources.issubset(allowed_sources):
        return None
    mapped_source = (
        exact_source if exact_source is not None else _map_lake_source(str(rows_db[-1]["source"]))
    )
    out_rows = [
        {
            "code": str(r["symbol"]).split(".", 1)[0],
            "asset": str(r["symbol"]),
            "date": str(r["business_date"]),
            "unit_nav": r["unit_nav"],
            "acc_nav": r["acc_nav"],
            "shares": r["shares"],
        }
        for r in rows_db
    ]
    raw_bytes = [canonical_json_bytes(out_rows)]
    res = providers.Result(
        rows=out_rows,
        raw=raw_bytes,
        source_url=f"unified-lake://fund_records_pit/{mapped_source}",
        status="complete",
        pages_fetched=1,
        provider_total=len(out_rows),
        pagination_complete=True,
        fields={
            "unit_nav": {"unit": "currency/share", "currency": "CNY"},
            "acc_nav": {"unit": "currency/share", "currency": "CNY"},
        },
        as_of=max((str(r["business_date"]) for r in rows_db), default=None),
        raw_bytes=sum(len(b) for b in raw_bytes),
        provider_id=mapped_source,
        metadata={
            "local_store_hit": True,
            "unified_lake_hit": True,
            "local_store_sources": sorted(row_sources),
            "local_store_dataset_id": "unified_lake.fund_records_pit",
            "availability_basis": str(rows_db[0]["pit_basis"] or "official_release"),
            "historical_point_in_time": True,
            "quality_accepted": True,
        },
    )
    return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)


def plan_non_bar_query(
    conn: sqlite3.Connection,
    query: BusinessQuery,
    *,
    exact_source: str | None,
    allowed_sources: set[str] | None,
) -> LocalReadThroughPlan | None:
    """Dispatch non-bar DataHub queries against the Option-A unified lake."""
    cap = query.capability
    params = query.parameters
    as_of_dt = parse_utc_datetime(query.as_of)
    as_of_day = as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat() if as_of_dt else None

    if cap == "trading_calendar":
        return _plan_trading_calendar(
            conn, params, exact_source=exact_source, allowed_sources=allowed_sources
        )
    if cap == "financials":
        return _plan_financials(
            conn,
            params,
            as_of_day=as_of_day,
            exact_source=exact_source,
            allowed_sources=allowed_sources,
        )
    if (
        cap == "external_data"
        and query.source == "ext_eastmoney"
        and str(params.get("dataset") or "").strip() == "stock-financial-highlights"
        and exact_source in (None, "ext_eastmoney")
        and (allowed_sources is None or "ext_eastmoney" in allowed_sources)
    ):
        return _plan_ext_eastmoney_highlights(conn, params, as_of_day=as_of_day)
    if cap == "derivatives_data":
        return _plan_derivatives(
            conn,
            query,
            as_of_day=as_of_day,
            exact_source=exact_source,
            allowed_sources=allowed_sources,
        )
    if cap == "bond_data":
        return _plan_bond_data(
            conn,
            query,
            as_of_day=as_of_day,
            exact_source=exact_source,
            allowed_sources=allowed_sources,
        )
    if cap == "fund_data":
        return _plan_fund_data(
            conn,
            query,
            as_of_day=as_of_day,
            exact_source=exact_source,
            allowed_sources=allowed_sources,
        )
    return None
