"""Factor shelf, SW1 industry cycle matrix, and hard-veto queries for PIT Alpha Cockpit."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ._facade import _facade

log = get_logger(__name__)


def query_pit_cockpit_factors(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    category: str | None,
    audit_status: str | None,
    q: str | None,
    sort_by: str,
    limit: int,
) -> dict[str, Any]:
    """Query PIT quant factor shelf metrics with audit badges and filtering."""
    fac = _facade()
    factors: list[dict[str, Any]] = []
    categories: set[str] = set()
    try:
        with open_ro(db_path) as conn:
            if not fac._table_exists(conn, "quant_factor_catalog"):
                return {"available": True, "factors": [], "categories": [], "total": 0}
            rows = conn.execute("""
                SELECT factor_id, factor_name, category, formula_desc,
                       oos_ic, oos_rank_ic, oos_icir, quant_audit_status, updated_at, metadata_json
                FROM quant_factor_catalog
                """).fetchall()
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_factors_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "factors": [],
            "categories": [],
            "total": 0,
        }

    q_norm = (q or "").strip().lower()
    cat_norm = (category or "").strip().lower()
    audit_norm = (audit_status or "").strip().lower()

    for r in rows:
        cat_val = str(r["category"] or "")
        if cat_val:
            categories.add(cat_val)
        status_val = str(r["quant_audit_status"] or "pending")
        if cat_norm and cat_val.lower() != cat_norm:
            continue
        if audit_norm and status_val.lower() != audit_norm:
            continue
        fid = str(r["factor_id"])
        fname = str(r["factor_name"])
        formula = str(r["formula_desc"] or "")
        if (
            q_norm
            and q_norm not in fid.lower()
            and q_norm not in fname.lower()
            and q_norm not in formula.lower()
        ):
            continue
        meta = fac._safe_json_dict(r["metadata_json"])
        cash_metrics = fac._safe_json_dict(meta.get("long_only_with_cash_switch_metrics"))
        long_metrics = fac._safe_json_dict(meta.get("long_only_metrics"))
        factors.append(
            {
                "factor_id": fid,
                "factor_name": fname,
                "category": cat_val,
                "formula_desc": formula,
                "oos_ic": round(float(r["oos_ic"]), 4) if r["oos_ic"] is not None else None,
                "oos_rank_ic": (
                    round(float(r["oos_rank_ic"]), 4) if r["oos_rank_ic"] is not None else None
                ),
                "oos_icir": round(float(r["oos_icir"]), 3) if r["oos_icir"] is not None else None,
                "neutral_rank_ic": meta.get("neutral_rank_ic_mean"),
                "neutral_icir": meta.get("neutral_icir"),
                "monotonicity_spearman": meta.get("monotonicity_spearman"),
                "annual_turnover": meta.get("annual_turnover"),
                "oos_cagr_pct": cash_metrics.get("cagr_pct"),
                "oos_max_dd_pct": cash_metrics.get("max_dd_pct"),
                "always_in_max_dd_pct": long_metrics.get("max_dd_pct"),
                "quant_audit_status": status_val,
                "updated_at": r["updated_at"],
            }
        )

    if sort_by == "factor_id":
        factors.sort(key=lambda item: item["factor_id"])
    elif sort_by == "oos_cagr":
        factors.sort(key=lambda item: fac._num_sort_key(item.get("oos_cagr_pct")), reverse=True)
    elif sort_by == "oos_ic":
        factors.sort(key=lambda item: fac._num_sort_key(item.get("oos_ic")), reverse=True)
    elif sort_by == "oos_rank_ic":
        factors.sort(key=lambda item: fac._num_sort_key(item.get("oos_rank_ic")), reverse=True)
    else:
        factors.sort(key=lambda item: fac._num_sort_key(item.get("oos_icir")), reverse=True)

    total = len(factors)
    return {
        "available": True,
        "factors": factors[:limit],
        "categories": sorted(categories),
        "total": total,
    }


def query_pit_cockpit_industries(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    sort_by: str,
    limit: int,
) -> dict[str, Any]:
    """Query Shenwan Level-1 31-industry return & drawdown cycle matrix and pulses."""
    fac = _facade()
    industries: list[dict[str, Any]] = []
    divergences: list[dict[str, Any]] = []
    alt_series: list[dict[str, Any]] = []
    as_of_date: str | None = None

    try:
        with open_ro(db_path) as conn:
            rotation_by_code: dict[str, dict[str, Any]] = {}
            rotation_by_name: dict[str, dict[str, Any]] = {}
            if fac._table_exists(conn, "rotation_signals_daily"):
                rot_cols = fac._table_columns(conn, "rotation_signals_daily")
                comp_expr = (
                    "composite_score"
                    if "composite_score" in rot_cols
                    else "NULL AS composite_score"
                )
                extra_expr = "extra_json" if "extra_json" in rot_cols else "NULL AS extra_json"
                type_expr = (
                    "target_type" if "target_type" in rot_cols else "'industry' AS target_type"
                )
                rot_rows = conn.execute(f"""
                    SELECT trade_date, target_code, {type_expr},
                           odds_score, trend_score, crowding_score,
                           {comp_expr}, {extra_expr}
                    FROM rotation_signals_daily
                    ORDER BY trade_date DESC
                    """).fetchall()
                type_priority = {
                    "sw1": 0,
                    "sw1_industry": 1,
                    "industry": 2,
                    "citic_industry": 3,
                }
                latest_date_by_type: dict[str, str] = {}
                for r in rot_rows:
                    tt = str(r["target_type"] or "industry").lower()
                    if tt in {"style", "etf"}:
                        continue
                    dt = str(r["trade_date"])
                    if tt not in latest_date_by_type:
                        latest_date_by_type[tt] = dt
                    elif dt < latest_date_by_type[tt]:
                        continue
                    rec = {
                        "trade_date": dt,
                        "priority": type_priority.get(tt, 4),
                        "odds_score": fac._round_float(r["odds_score"], 2),
                        "trend_score": fac._round_float(r["trend_score"], 2),
                        "crowding_score": fac._round_float(r["crowding_score"], 2),
                        "composite_score": fac._round_float(r["composite_score"], 2),
                    }
                    code = str(r["target_code"] or "").strip()
                    if code:
                        prev_c = rotation_by_code.get(code)
                        if prev_c is None or rec["priority"] < prev_c["priority"]:
                            rotation_by_code[code] = rec
                    ex = fac._safe_json_dict(r["extra_json"])
                    disp_name = str(
                        ex.get("display_name")
                        or ex.get("industry_name")
                        or ex.get("sector_name")
                        or ex.get("name")
                        or ""
                    ).strip()
                    if disp_name:
                        prev_n = rotation_by_name.get(disp_name)
                        if prev_n is None or rec["priority"] < prev_n["priority"]:
                            rotation_by_name[disp_name] = rec

            sw1_name_by_code: dict[str, str] = {}
            if fac._table_exists(conn, "index_daily_bars"):
                rows = conn.execute("""
                    SELECT symbol, name, trade_date, close
                    FROM index_daily_bars
                    WHERE kind = 'sw1'
                    ORDER BY symbol ASC, trade_date DESC
                    """).fetchall()
                by_sym: dict[str, list[sqlite3.Row]] = {}
                for r in rows:
                    lst = by_sym.setdefault(str(r["symbol"]), [])
                    if len(lst) < 65:
                        lst.append(r)

                for sym, lst in by_sym.items():
                    closes = [float(x["close"]) for x in lst if x["close"] is not None]
                    if not closes:
                        continue
                    latest_dt = str(lst[0]["trade_date"])
                    if as_of_date is None or latest_dt > as_of_date:
                        as_of_date = latest_dt
                    ind_name = str(lst[0]["name"] or sym)
                    sw1_name_by_code[sym] = ind_name
                    c0 = closes[0]
                    ret_5d = (
                        round((c0 / closes[5] - 1.0) * 100.0, 2)
                        if len(closes) > 5 and closes[5] > 0
                        else None
                    )
                    ret_20d = (
                        round((c0 / closes[20] - 1.0) * 100.0, 2)
                        if len(closes) > 20 and closes[20] > 0
                        else None
                    )
                    ret_60d = (
                        round((c0 / closes[60] - 1.0) * 100.0, 2)
                        if len(closes) > 60 and closes[60] > 0
                        else None
                    )
                    window = list(reversed(closes[:60]))
                    peak = window[0]
                    max_dd = 0.0
                    for px in window:
                        peak = max(peak, px)
                        dd = (px / peak - 1.0) * 100.0 if peak > 0 else 0.0
                        max_dd = min(max_dd, dd)

                    rot = (
                        rotation_by_code.get(sym)
                        or rotation_by_name.get(ind_name)
                        or rotation_by_name.get(fac._SW1_TO_CITIC_NAME.get(ind_name, ""))
                    )
                    industries.append(
                        {
                            "symbol": sym,
                            "name": ind_name,
                            "trade_date": latest_dt,
                            "latest_close": round(c0, 2),
                            "ret_5d_pct": ret_5d,
                            "ret_20d_pct": ret_20d,
                            "ret_60d_pct": ret_60d,
                            "max_dd_60d_pct": round(max_dd, 2),
                            "odds_score": rot["odds_score"] if rot else None,
                            "trend_score": rot["trend_score"] if rot else None,
                            "crowding_score": rot["crowding_score"] if rot else None,
                            "composite_score": rot["composite_score"] if rot else None,
                            "rotation_trade_date": rot["trade_date"] if rot else None,
                            "quadrant": fac._compute_industry_quadrant(ret_20d, ret_60d),
                        }
                    )

            if fac._table_exists(conn, "sector_divergence_events"):
                div_cols = fac._table_columns(conn, "sector_divergence_events")
                has_dim = fac._table_exists(conn, "dim_assets")
                det_expr = (
                    "e.details_json" if "details_json" in div_cols else "NULL AS details_json"
                )
                if has_dim:
                    div_rows = conn.execute(f"""
                        SELECT e.event_id, e.sector_code, e.trade_date,
                               e.leader_symbol, e.laggard_symbol, e.spread_20d,
                               {det_expr},
                               COALESCE(dl.name, e.leader_symbol) AS leader_name,
                               COALESCE(dg.name, e.laggard_symbol) AS laggard_name
                        FROM sector_divergence_events e
                        LEFT JOIN dim_assets dl ON dl.symbol = e.leader_symbol AND dl.asset_type = 'stock'
                        LEFT JOIN dim_assets dg ON dg.symbol = e.laggard_symbol AND dg.asset_type = 'stock'
                        ORDER BY e.trade_date DESC, ABS(COALESCE(e.spread_20d, 0.0)) DESC
                        LIMIT 20
                        """).fetchall()
                else:
                    div_rows = conn.execute(f"""
                        SELECT e.event_id, e.sector_code, e.trade_date,
                               e.leader_symbol, e.laggard_symbol, e.spread_20d,
                               {det_expr},
                               e.leader_symbol AS leader_name,
                               e.laggard_symbol AS laggard_name
                        FROM sector_divergence_events e
                        ORDER BY e.trade_date DESC, ABS(COALESCE(e.spread_20d, 0.0)) DESC
                        LIMIT 20
                        """).fetchall()
                for r in div_rows:
                    det = fac._safe_json_dict(r["details_json"])
                    sec_code = str(r["sector_code"] or "")
                    sec_name = str(
                        det.get("sector_name") or sw1_name_by_code.get(sec_code) or sec_code
                    )
                    sp20 = fac._to_float(r["spread_20d"])
                    sp20_pct = (
                        round(sp20 * 100.0, 2)
                        if (sp20 is not None and abs(sp20) <= 5.0)
                        else (round(sp20, 2) if sp20 is not None else None)
                    )
                    sp60 = fac._to_float(det.get("spread_60d"))
                    sp60_pct = (
                        round(sp60 * 100.0, 2)
                        if (sp60 is not None and abs(sp60) <= 5.0)
                        else (round(sp60, 2) if sp60 is not None else None)
                    )
                    divergences.append(
                        {
                            "event_id": str(r["event_id"]),
                            "sector_code": sec_code,
                            "sector_name": sec_name,
                            "trade_date": str(r["trade_date"]),
                            "leader_symbol": str(r["leader_symbol"] or ""),
                            "leader_name": str(r["leader_name"] or r["leader_symbol"] or ""),
                            "laggard_symbol": str(r["laggard_symbol"] or ""),
                            "laggard_name": str(r["laggard_name"] or r["laggard_symbol"] or ""),
                            "spread_20d": round(sp20, 4) if sp20 is not None else None,
                            "spread_20d_pct": sp20_pct,
                            "spread_60d_pct": sp60_pct,
                            "laggard_vetoed": (
                                bool(det.get("laggard_vetoed"))
                                if det.get("laggard_vetoed") is not None
                                else None
                            ),
                        }
                    )

            if fac._table_exists(conn, "industry_alt_series_pit"):
                alt_rows = conn.execute("""
                    SELECT series_id, domain_tag, business_date, value, unit
                    FROM industry_alt_series_pit
                    WHERE (series_id, business_date) IN (
                        SELECT series_id, MAX(business_date)
                        FROM industry_alt_series_pit
                        GROUP BY series_id
                    )
                    ORDER BY domain_tag ASC, series_id ASC
                    LIMIT 20
                    """).fetchall()
                for r in alt_rows:
                    alt_series.append(
                        {
                            "series_id": str(r["series_id"]),
                            "domain_tag": str(r["domain_tag"]),
                            "business_date": str(r["business_date"]),
                            "value": r["value"],
                            "unit": str(r["unit"] or ""),
                        }
                    )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_industries_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "industries": [],
            "divergences": [],
            "alt_series": [],
            "total": 0,
        }

    if sort_by == "name":
        industries.sort(key=lambda x: x["name"])
    elif sort_by == "ret_5d":
        industries.sort(key=lambda x: fac._num_sort_key(x.get("ret_5d_pct")), reverse=True)
    elif sort_by == "ret_60d":
        industries.sort(key=lambda x: fac._num_sort_key(x.get("ret_60d_pct")), reverse=True)
    elif sort_by == "max_dd_60d":
        industries.sort(key=lambda x: fac._num_sort_key(x.get("max_dd_60d_pct")), reverse=True)
    elif sort_by == "odds_score":
        industries.sort(key=lambda x: fac._num_sort_key(x.get("odds_score")), reverse=True)
    elif sort_by == "trend_score":
        industries.sort(key=lambda x: fac._num_sort_key(x.get("trend_score")), reverse=True)
    elif sort_by == "crowding_score":
        industries.sort(key=lambda x: fac._num_sort_key(x.get("crowding_score")), reverse=True)
    else:
        industries.sort(key=lambda x: fac._num_sort_key(x.get("ret_20d_pct")), reverse=True)

    total = len(industries)
    return {
        "available": True,
        "as_of_date": as_of_date,
        "industries": industries[:limit],
        "divergences": divergences,
        "alt_series": alt_series,
        "total": total,
    }


def query_pit_cockpit_vetoes(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    q: str | None,
    reason: str | None,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    """Query latest-date hard-veto radar with search, reason counts, and pagination."""
    fac = _facade()
    latest_dt: str | None = None
    all_items: list[dict[str, Any]] = []
    reason_counts: dict[str, int] = {}
    open_journal_symbols: set[str] = set()

    try:
        with open_ro(db_path) as conn:
            if not fac._table_exists(conn, "veto_flags_daily"):
                return {
                    "available": True,
                    "trade_date": None,
                    "total": 0,
                    "all_vetoed_count": 0,
                    "limit": limit,
                    "offset": offset,
                    "reason_counts": {},
                    "journal_overlap_symbols": [],
                    "items": [],
                }
            dt_row = conn.execute("SELECT MAX(trade_date) AS dt FROM veto_flags_daily").fetchone()
            latest_dt = str(dt_row["dt"]) if dt_row and dt_row["dt"] else None

            if fac._table_exists(conn, "trade_decision_journal"):
                j_rows = conn.execute(
                    "SELECT symbol, snapshot_7d_json FROM trade_decision_journal"
                ).fetchall()
                for jr in j_rows:
                    env = fac._safe_json_dict(jr["snapshot_7d_json"])
                    st = str(
                        env.get("status")
                        or ("CLOSED" if env.get("exit_price") is not None else "OPEN")
                    ).upper()
                    if st != "CLOSED":
                        open_journal_symbols.add(str(jr["symbol"]))

            if latest_dt:
                dim_cols = fac._table_columns(conn, "dim_assets")
                has_dim = bool(dim_cols)
                has_sw1 = "sector_sw1" in dim_cols
                if has_dim:
                    sw1_expr = "d.sector_sw1" if has_sw1 else "NULL AS sector_sw1"
                    rows = conn.execute(
                        f"""
                        SELECT v.symbol, COALESCE(d.name, v.symbol) AS name,
                               v.trade_date, v.veto_reasons_json, {sw1_expr}
                        FROM veto_flags_daily v
                        LEFT JOIN dim_assets d ON d.symbol = v.symbol AND d.asset_type = 'stock'
                        WHERE v.trade_date = ? AND v.is_vetoed = 1
                        ORDER BY v.symbol ASC
                        """,
                        (latest_dt,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT symbol, symbol AS name, trade_date,
                               veto_reasons_json, NULL AS sector_sw1
                        FROM veto_flags_daily
                        WHERE trade_date = ? AND is_vetoed = 1
                        ORDER BY symbol ASC
                        """,
                        (latest_dt,),
                    ).fetchall()

                for r in rows:
                    sym = str(r["symbol"])
                    parsed_reasons = fac._safe_json_loads(r["veto_reasons_json"], [])
                    reasons_list = (
                        [str(x) for x in parsed_reasons if x is not None and str(x).strip()]
                        if isinstance(parsed_reasons, list)
                        else ([str(parsed_reasons)] if parsed_reasons else [])
                    )
                    for rsn in reasons_list:
                        reason_counts[rsn] = reason_counts.get(rsn, 0) + 1
                    sw1_val = str(r["sector_sw1"]).strip() if r["sector_sw1"] else None
                    all_items.append(
                        {
                            "symbol": sym,
                            "name": str(r["name"] or sym),
                            "trade_date": str(r["trade_date"]),
                            "reasons": reasons_list,
                            "sw1_industry": sw1_val,
                            "in_open_journal": sym in open_journal_symbols,
                        }
                    )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_vetoes_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "trade_date": None,
            "total": 0,
            "all_vetoed_count": 0,
            "limit": limit,
            "offset": offset,
            "reason_counts": {},
            "journal_overlap_symbols": [],
            "items": [],
        }

    vetoed_symbol_set = {item["symbol"] for item in all_items}
    journal_overlap_symbols = sorted(vetoed_symbol_set & open_journal_symbols)

    q_norm = (q or "").strip().lower()
    reason_norm = (reason or "").strip().lower()
    filtered = [
        item
        for item in all_items
        if (not q_norm or q_norm in item["symbol"].lower() or q_norm in item["name"].lower())
        and (not reason_norm or any(r.lower() == reason_norm for r in item["reasons"]))
    ]

    return {
        "available": True,
        "trade_date": latest_dt,
        "total": len(filtered),
        "all_vetoed_count": len(all_items),
        "limit": limit,
        "offset": offset,
        "reason_counts": reason_counts,
        "journal_overlap_symbols": journal_overlap_symbols,
        "items": filtered[offset : offset + limit],
    }


def query_pit_cockpit_veto_check(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    sym: str,
) -> dict[str, Any]:
    """Query single-symbol hard-veto status, latest close, and SW1 industry."""
    fac = _facade()
    name = sym
    is_vetoed = False
    veto_reasons: list[str] = []
    veto_trade_date: str | None = None
    latest_close: float | None = None
    latest_trade_date: str | None = None
    sw1_industry: str | None = None

    try:
        with open_ro(db_path) as conn:
            dim_cols = fac._table_columns(conn, "dim_assets")
            if dim_cols:
                drow = conn.execute(
                    "SELECT name FROM dim_assets WHERE symbol = ? ORDER BY CASE WHEN asset_type = 'stock' THEN 0 ELSE 1 END LIMIT 1",
                    (sym,),
                ).fetchone()
                if drow and drow["name"]:
                    name = str(drow["name"])

            if fac._table_exists(conn, "veto_flags_daily"):
                vrow = conn.execute(
                    """
                    SELECT trade_date, is_vetoed, veto_reasons_json
                    FROM veto_flags_daily
                    WHERE symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
                if vrow is not None:
                    veto_trade_date = str(vrow["trade_date"])
                    is_vetoed = int(vrow["is_vetoed"] or 0) == 1
                    if is_vetoed:
                        parsed = fac._safe_json_loads(vrow["veto_reasons_json"], [])
                        veto_reasons = (
                            [str(x) for x in parsed if x is not None and str(x).strip()]
                            if isinstance(parsed, list)
                            else ([str(parsed)] if parsed else [])
                        )

            if fac._table_exists(conn, "bars_daily_raw"):
                brow = conn.execute(
                    """
                    SELECT trade_date, close
                    FROM bars_daily_raw
                    WHERE symbol = ? AND asset_type = 'stock'
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
                if brow is None:
                    brow = conn.execute(
                        """
                        SELECT trade_date, close
                        FROM bars_daily_raw
                        WHERE symbol = ?
                        ORDER BY trade_date DESC
                        LIMIT 1
                        """,
                        (sym,),
                    ).fetchone()
                if brow is not None:
                    latest_trade_date = str(brow["trade_date"])
                    latest_close = fac._round_float(brow["close"], 4)

            sw1_industry = fac._resolve_stock_sw1_industry(
                conn,
                sym,
                has_ind_member=fac._table_exists(conn, "industry_membership_pit"),
                has_dim_sector_sw1="sector_sw1" in dim_cols,
            )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_veto_check_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "symbol": sym,
            "name": sym,
            "is_vetoed": False,
            "veto_reasons": [],
            "veto_trade_date": None,
            "latest_close": None,
            "latest_trade_date": None,
            "sw1_industry": None,
        }

    return {
        "available": True,
        "symbol": sym,
        "name": name,
        "is_vetoed": is_vetoed,
        "veto_reasons": veto_reasons,
        "veto_trade_date": veto_trade_date,
        "latest_close": latest_close,
        "latest_trade_date": latest_trade_date,
        "sw1_industry": sw1_industry,
    }
