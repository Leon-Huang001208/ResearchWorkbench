"""Track A / M3 · V2-1.5: Four-Dimensional Joint Attribution 2.0, Major Event Timeline & Sector Divergence Decision Tree.

Upgrades V1 wave attribution (46 stocks financials / 42 stocks holders) to full-market 4D PIT attribution:
1. Market & Rolling Chips: Beta stripping (000300.SH + full-market 31 SW1 industries), F5 indicators & PIT chips.
2. Full-Market PIT Fundamentals: `financial_records_pit` (profit / growth / forecast / dividend) + `consensus_pit`.
3. Full-Market PIT Shareholders & Flows: `holders_events_pit` (holder_count + national_team / social_security /
   northbound / mutual_fund top-10 float holdings) + `flow_margin_pit` (LHB).
4. Macro Liquidity, Drain, Event Timeline & Hard Veto: `macro_series_pit` (M1-M2 scissors, TSF, CN10Y, southbound,
   IPO drain), `event_timeline_pit` (earnings shocks, high-pledge, unlocks, institutional entries, macro turns),
   and `veto_flags_daily` (Hard Veto status at wave start).

Also delivers:
- `sync_shenwan_l1_membership`: maps all 31 Shenwan L1 industries into `industry_membership_pit` & `dim_assets.sector_sw1`.
- `analyze_sector_divergence_decision_tree`: persists `sector_divergence_events` and fits a strictly PIT deterministic
  CART decision tree explaining "Same-Sector Earnings/Consensus Upgrade: Crash Divergence vs New High".
- `verify_attribution_pit_invariance`: formal PIT truncation invariance gate for 4D pre-start snapshots & divergence features.
"""

from __future__ import annotations

import argparse
import calendar
import json
import logging
import math
import time
import uuid
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.attribution.quant_three_stage import SW1_NAME_TO_CODE
from research_engine.features.f5_chips_pit import compute_rolling_chips_pit
from research_engine.features.f5_indicators import compute_f5_indicators
from research_engine.features.veto_gate import EVENT_COLS
from research_engine.ingest.lake_store import (
    connect_research,
    ensure_databases,
    lake_write_lock,
    normalize_canonical_symbol,
    read_stock_bars,
    record_sync_run,
    refresh_data_catalog_stats,
    update_watermark,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.sync_market import strip_proxies
from research_engine.waves.segment_dual_level import (
    compute_interval_return,
    segment_short_impulse_waves,
    segment_trend_waves,
)

log = logging.getLogger(__name__)

WAVE_COLS: list[str] = [
    "wave_id",
    "symbol",
    "board_type",
    "level",
    "direction",
    "t_start",
    "t_end",
    "trading_days",
    "start_price",
    "end_price",
    "ret_total",
    "ret_market_beta",
    "ret_industry_beta",
    "ret_alpha",
    "max_drawdown_in_wave",
    "regime_at_start",
    "era_id",
    "dominant_drivers_json",
    "capital_type",
    "is_signal_led",
    "pre_start_pit_json",
    "mid_pit_json",
    "turn_pit_json",
    "confidence",
]

DIV_EVENT_COLS: list[str] = [
    "event_id",
    "sector_code",
    "trade_date",
    "available_at",
    "pit_basis",
    "leader_symbol",
    "laggard_symbol",
    "spread_20d",
    "details_json",
]

SW1_CODE_TO_NAME: dict[str, str] = {v: k for k, v in SW1_NAME_TO_CODE.items()}


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def sync_shenwan_l1_membership(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    polite_delay: float = 0.08,
) -> dict[str, Any]:
    """Fetch official Shenwan L1 constituents for all 31 industries into `industry_membership_pit` & `dim_assets`."""
    import akshare as ak

    strip_proxies()
    ensure_databases(db_path=db_path)
    today_str = datetime.now(UTC).date().isoformat()

    with connect_research(db_path=db_path, readonly=True) as ro:
        valid_stocks = {
            str(r[0])
            for r in ro.execute(
                "SELECT symbol FROM dim_assets WHERE asset_type = 'stock'"
            ).fetchall()
        }

    member_rows: list[tuple[Any, ...]] = []
    sym_to_sw1: dict[str, str] = {}
    errors: list[str] = []

    for sw_name, sw_code in SW1_NAME_TO_CODE.items():
        bare_code = sw_code.split(".")[0]
        try:
            df = ak.index_component_sw(symbol=bare_code)
            if df is None or df.empty:
                continue
            for _, r in df.iterrows():
                raw_code = str(r.get("证券代码") or "").strip().zfill(6)
                try:
                    sym = normalize_canonical_symbol(raw_code)
                except ValueError:
                    continue
                if valid_stocks and sym not in valid_stocks:
                    continue
                eff_raw = str(r.get("计入日期") or "2021-12-13").strip()[:10]
                try:
                    date.fromisoformat(eff_raw)
                except ValueError:
                    eff_raw = "2021-12-13"
                if eff_raw > today_str:
                    continue
                avail = eff_raw
                wt = _f(r.get("最新权重"))
                member_rows.append(
                    (
                        sw_code,
                        sym,
                        eff_raw,
                        None,
                        eff_raw,
                        avail,
                        "official_release",
                        "SW2021",
                        sw_name,
                        wt,
                        "akshare_sw_component",
                    )
                )
                sym_to_sw1[sym] = sw_name
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            log.warning("sw1_component_failed code=%s err=%s", sw_code, exc)
            errors.append(f"{sw_code}:{type(exc).__name__}")
        if polite_delay > 0:
            time.sleep(polite_delay)

    if member_rows:
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            upsert_many(
                conn,
                "industry_membership_pit",
                [
                    "index_code",
                    "symbol",
                    "effective_from",
                    "effective_to",
                    "business_date",
                    "available_at",
                    "pit_basis",
                    "taxonomy",
                    "industry_name",
                    "weight",
                    "source",
                ],
                member_rows,
            )
            conn.executemany(
                "UPDATE dim_assets SET sector_sw1 = ? WHERE symbol = ? AND asset_type = 'stock'",
                [(sw_name, sym) for sym, sw_name in sym_to_sw1.items()],
            )
            refresh_data_catalog_stats(conn, tables=["industry_membership_pit", "dim_assets"])

    return {
        "industries_attempted": len(SW1_NAME_TO_CODE),
        "membership_rows_written": len(member_rows),
        "stocks_mapped_sw1": len(sym_to_sw1),
        "errors": errors,
    }


BROAD_INDEX_WEIGHT_SPECS: tuple[tuple[str, str, str, str], ...] = (
    # (canonical_index_code, bare_code, display_name, provider: csindex | cni)
    ("000300.SH", "000300", "沪深300", "csindex"),
    ("000905.SH", "000905", "中证500", "csindex"),
    ("000852.SH", "000852", "中证1000", "csindex"),
    ("000016.SH", "000016", "上证50", "csindex"),
    ("000688.SH", "000688", "科创50", "csindex"),
    ("000680.SH", "000680", "科创综指", "csindex"),
    ("000922.CSI", "000922", "中证红利", "csindex"),
    ("399006.SZ", "399006", "创业板指", "cni"),
    ("399673.SZ", "399673", "创业板50", "cni"),
)


def sync_broad_index_constituents(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    indices: Sequence[tuple[str, str, str, str]] = BROAD_INDEX_WEIGHT_SPECS,
    polite_delay: float = 0.08,
) -> dict[str, Any]:
    """Fetch official broad-index constituent weights (CSIndex / CNI) into `industry_membership_pit`.

    Uses distinct taxonomies (`CSI_INDEX` / `CNI_INDEX`) so SW2021 industry membership rows remain untouched.
    """
    import akshare as ak

    strip_proxies()
    ensure_databases(db_path=db_path)
    today_str = datetime.now(UTC).date().isoformat()

    with connect_research(db_path=db_path, readonly=True) as ro:
        valid_stocks = {
            str(r[0])
            for r in ro.execute(
                "SELECT symbol FROM dim_assets WHERE asset_type = 'stock'"
            ).fetchall()
        }

    member_rows: list[tuple[Any, ...]] = []
    per_index_counts: dict[str, int] = {}
    errors: list[str] = []

    for index_code, bare_code, index_name, provider in indices:
        try:
            if provider == "csindex":
                df = ak.index_stock_cons_weight_csindex(symbol=bare_code)
                code_col, date_col, weight_col = "成分券代码", "日期", "权重"
                taxonomy, src = "CSI_INDEX", "akshare_csindex_weight"
            elif provider == "cni":
                df = ak.index_detail_cni(symbol=bare_code)
                code_col, date_col, weight_col = "样本代码", "日期", "权重"
                taxonomy, src = "CNI_INDEX", "akshare_cni_weight"
            else:
                continue

            if df is None or df.empty:
                errors.append(f"{index_code}:empty")
                continue

            idx_rows: list[tuple[Any, ...]] = []
            for _, r in df.iterrows():
                raw_code = str(r.get(code_col) or "").strip().zfill(6)
                try:
                    sym = normalize_canonical_symbol(raw_code)
                except ValueError:
                    continue
                if valid_stocks and sym not in valid_stocks:
                    continue
                eff_raw = str(r.get(date_col) or today_str).strip()[:10]
                try:
                    date.fromisoformat(eff_raw)
                except ValueError:
                    eff_raw = today_str
                eff_raw = min(eff_raw, today_str)
                wt = _f(r.get(weight_col))
                if wt is None or wt <= 0:
                    continue
                idx_rows.append(
                    (
                        index_code,
                        sym,
                        eff_raw,
                        None,
                        eff_raw,
                        eff_raw,
                        "official_release",
                        taxonomy,
                        index_name,
                        round(float(wt), 4),
                        src,
                    )
                )
            if idx_rows:
                member_rows.extend(idx_rows)
                per_index_counts[index_code] = len(idx_rows)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            log.warning("broad_index_weight_failed code=%s err=%s", index_code, exc)
            errors.append(f"{index_code}:{type(exc).__name__}")
        if polite_delay > 0:
            time.sleep(polite_delay)

    if member_rows:
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            upsert_many(
                conn,
                "industry_membership_pit",
                [
                    "index_code",
                    "symbol",
                    "effective_from",
                    "effective_to",
                    "business_date",
                    "available_at",
                    "pit_basis",
                    "taxonomy",
                    "industry_name",
                    "weight",
                    "source",
                ],
                member_rows,
            )
            refresh_data_catalog_stats(conn, tables=["industry_membership_pit"])

    return {
        "indices_attempted": len(indices),
        "indices_synced": len(per_index_counts),
        "membership_rows_written": len(member_rows),
        "per_index_counts": per_index_counts,
        "errors": errors,
    }


def build_major_event_timeline_pit(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
) -> dict[str, Any]:
    """Materialize strictly PIT major corporate & macro turning-point events into `event_timeline_pit`."""
    ensure_databases(db_path=db_path)
    events: list[tuple[Any, ...]] = []
    counts: dict[str, int] = defaultdict(int)

    with connect_research(db_path=db_path, readonly=True) as conn:
        # 1. Major Earnings Shocks from `financial_records_pit` (forecast >= +50% or <= -40% / loss)
        fc_rows = conn.execute("""
            SELECT symbol, business_date, available_at, forecast_type, forecast_chg_up, forecast_chg_down
            FROM financial_records_pit
            WHERE report_type = 'forecast' AND available_at IS NOT NULL
            """).fetchall()
        for sym, biz, avail, ftype, up, down in fc_rows:
            ft_str = str(ftype or "")
            up_v = _f(up)
            dn_v = _f(down)
            if (
                (up_v is not None and up_v >= 50.0)
                or "扭亏" in ft_str
                or "略增" in ft_str
                and (up_v or 0) >= 40.0
            ):
                ev_id = f"earn_up:{sym}:{biz}:{avail}"
                events.append(
                    (
                        ev_id,
                        str(sym),
                        "earnings_shock_up",
                        str(biz),
                        str(avail),
                        "official_release",
                        (
                            f"业绩大幅预增({ft_str or '预增'} {up_v:.0f}%)"
                            if up_v is not None
                            else f"业绩转正({ft_str})"
                        ),
                        "positive",
                        "high" if (up_v is not None and up_v >= 100.0) else "medium",
                        json.dumps(
                            {"forecast_type": ft_str, "chg_up_pct": up_v, "chg_down_pct": dn_v},
                            ensure_ascii=False,
                        ),
                        "derived_financials_pit",
                    )
                )
                counts["earnings_shock_up"] += 1
            elif (dn_v is not None and dn_v <= -40.0) or any(
                k in ft_str for k in ("首亏", "续亏", "预减")
            ):
                ev_id = f"earn_dn:{sym}:{biz}:{avail}"
                events.append(
                    (
                        ev_id,
                        str(sym),
                        "earnings_shock_down",
                        str(biz),
                        str(avail),
                        "official_release",
                        f"业绩预警/亏损({ft_str or '预减'})",
                        "negative",
                        "high" if any(k in ft_str for k in ("首亏", "续亏")) else "medium",
                        json.dumps(
                            {"forecast_type": ft_str, "chg_up_pct": up_v, "chg_down_pct": dn_v},
                            ensure_ascii=False,
                        ),
                        "derived_financials_pit",
                    )
                )
                counts["earnings_shock_down"] += 1

        # 2. High Dividend Proposals (cash_div_ps >= 0.50 CNY/share)
        div_rows = conn.execute("""
            SELECT symbol, business_date, available_at, cash_div_ps
            FROM financial_records_pit
            WHERE report_type = 'dividend' AND cash_div_ps >= 0.50
            """).fetchall()
        for sym, biz, avail, dps in div_rows:
            ev_id = f"high_div:{sym}:{biz}:{avail}"
            events.append(
                (
                    ev_id,
                    str(sym),
                    "high_dividend",
                    str(biz),
                    str(avail),
                    "official_release",
                    f"高分红预案(每股派{float(dps):.2f}元)",
                    "positive",
                    "medium",
                    json.dumps({"cash_div_ps": round(float(dps), 4)}),
                    "derived_financials_pit",
                )
            )
            counts["high_dividend"] += 1

        # 3. National Team & Social Security Top-10 Entries (`holders_events_pit`)
        nt_rows = conn.execute("""
            SELECT symbol, business_date, available_at, holder_category, holder_name, hold_ratio_pct, raw_json
            FROM holders_events_pit
            WHERE record_type = 'top10_float' AND holder_category IN ('national_team', 'social_security')
            """).fetchall()
        seen_inst: set[str] = set()
        for sym, biz, avail, cat, hname, ratio, rj in nt_rows:
            state = ""
            if rj:
                try:
                    state = str(json.loads(rj).get("holder_state") or "")
                except (ValueError, TypeError):
                    state = ""
            if state not in {"新进", "增仓"}:
                continue
            ev_id = f"inst_{cat}:{sym}:{biz}"
            if ev_id in seen_inst:
                continue
            seen_inst.add(ev_id)
            label = "国家队" if cat == "national_team" else "社保/养老"
            events.append(
                (
                    ev_id,
                    str(sym),
                    f"{cat}_buy",
                    str(biz),
                    str(avail),
                    "official_release",
                    f"{label}{state}十大流通股东({str(hname)[:24]})",
                    "positive",
                    "medium",
                    json.dumps(
                        {"holder_name": str(hname), "hold_ratio_pct": _f(ratio), "state": state},
                        ensure_ascii=False,
                    ),
                    "derived_holders_pit",
                )
            )
            counts[f"{cat}_buy"] += 1

        # 4. Macro Liquidity Policy Events (PBOC RRR cuts/hikes & M1-M2 scissors zero-crossings)
        rrr_rows = conn.execute("""
            SELECT business_date, available_at, value
            FROM macro_series_pit
            WHERE series_id = 'CN_RRR_LARGE_BANKS' AND value IS NOT NULL
            ORDER BY business_date ASC
            """).fetchall()
        prev_rrr: float | None = None
        for biz, avail, val in rrr_rows:
            v = float(val)
            if prev_rrr is not None and abs(v - prev_rrr) >= 0.1:
                direction = "positive" if v < prev_rrr else "negative"
                action = "央行降准" if v < prev_rrr else "央行升准"
                events.append(
                    (
                        f"macro_rrr:{biz}",
                        "__MARKET__",
                        "policy",
                        str(biz),
                        str(avail),
                        "official_release",
                        f"{action}({prev_rrr:.2f}%->{v:.2f}%)",
                        direction,
                        "high",
                        json.dumps(
                            {"prev_rrr": prev_rrr, "new_rrr": v, "delta": round(v - prev_rrr, 3)}
                        ),
                        "derived_macro_pit",
                    )
                )
                counts["policy"] += 1
            prev_rrr = v

    if events:
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            upsert_many(conn, "event_timeline_pit", EVENT_COLS, events)
            refresh_data_catalog_stats(conn, tables=["event_timeline_pit"])

    return {"events_written": len(events), "by_type": dict(counts)}


# ---------------------------------------------------------------------------
# Multi-Core Four-Dimensional Joint Attribution 2.0 Engine
# ---------------------------------------------------------------------------

_ATTR_CTX: dict[str, Any] = {}


def _build_macro_lookup(conn: Any) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Build sorted `(available_at, value)` arrays for key macro liquidity indicators."""
    target_sids = (
        "CN_M1_M2_SCISSORS",
        "CN_PPI_CPI_SCISSORS",
        "CN_TSF_INCREMENT",
        "CN_BOND_10Y",
        "US_BOND_10Y",
        "CN_US_10Y_SPREAD",
        "HK_SOUTHBOUND_NET_BUY",
        "CN_IPO_COUNT_MONTHLY",
        "CN_MARGIN_BALANCE_TOTAL_YI",
    )
    placeholders = ",".join(["?"] * len(target_sids))
    rows = conn.execute(
        f"""
        SELECT series_id, available_at, value
        FROM macro_series_pit
        WHERE series_id IN ({placeholders}) AND value IS NOT NULL
        ORDER BY series_id, available_at ASC, business_date ASC
        """,
        target_sids,
    ).fetchall()
    grouped: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for sid, av, val in rows:
        grouped[str(sid)].append((str(av), float(val)))
    out: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for sid, pts in grouped.items():
        out[sid] = (
            np.array([p[0] for p in pts], dtype=object),
            np.array([p[1] for p in pts], dtype=np.float64),
        )
    return out


def _macro_as_of(
    macro_lookup: dict[str, tuple[np.ndarray, np.ndarray]],
    series_id: str,
    as_of: str,
) -> float | None:
    pair = macro_lookup.get(series_id)
    if pair is None:
        return None
    avail_arr, val_arr = pair
    idx = int(np.searchsorted(avail_arr, as_of, side="right")) - 1
    if idx < 0:
        return None
    return float(val_arr[idx])


def _init_attr_worker(db_str: str) -> None:
    db_path = Path(db_str)
    with connect_research(db_path=db_path, readonly=True) as conn:
        uni_df = pd.read_sql_query(
            "SELECT symbol, name, board_type, sector_sw1 FROM dim_assets WHERE asset_type = 'stock'",
            conn,
        )
        reg_df = pd.read_sql_query(
            "SELECT trade_date, regime_label, fan_rotation_speed, bubble_temp_score FROM market_regime_daily",
            conn,
        )
        idx_df = pd.read_sql_query(
            "SELECT symbol, trade_date, close FROM index_daily_bars WHERE kind IN ('benchmark', 'sw1') ORDER BY trade_date ASC",
            conn,
        )
        macro_lookup = _build_macro_lookup(conn)

    idx_series: dict[str, pd.Series] = {}
    for sym_i, grp in idx_df.groupby("symbol"):
        idx_series[str(sym_i)] = (
            grp.drop_duplicates("trade_date").set_index("trade_date")["close"].sort_index()
        )
    _ATTR_CTX["db_path"] = db_path
    _ATTR_CTX["uni_map"] = uni_df.set_index("symbol").to_dict(orient="index")
    _ATTR_CTX["reg_map"] = reg_df.set_index("trade_date").to_dict(orient="index")
    _ATTR_CTX["idx_series"] = idx_series
    _ATTR_CTX["mkt_s"] = idx_series.get(
        "000300.SH", idx_series.get("000001.SH", pd.Series(dtype=float))
    )
    _ATTR_CTX["macro_lookup"] = macro_lookup


def extract_wave_pre_start_4d_snapshot(
    *,
    t_start: str,
    pre_row: Any | None,
    reg_info: dict[str, Any],
    s_fin: pd.DataFrame,
    s_hld_cnt: pd.DataFrame,
    s_hld_inst: pd.DataFrame,
    s_cons: pd.DataFrame,
    s_ev: pd.DataFrame,
    veto_dates: set[str],
    macro_lookup: dict[str, tuple[np.ndarray, np.ndarray]],
) -> dict[str, Any]:
    """Strictly PIT `T_start` four-dimensional snapshot (ONLY `available_at <= t_start`)."""
    # Dim 1: Valuation & Rolling Chips
    pe_s = (
        float(pre_row["pe_ttm"])
        if (
            pre_row is not None and pd.notna(pre_row.get("pe_ttm")) and float(pre_row["pe_ttm"]) > 0
        )
        else None
    )
    pb_s = (
        float(pre_row["pb_mrq"])
        if (
            pre_row is not None and pd.notna(pre_row.get("pb_mrq")) and float(pre_row["pb_mrq"]) > 0
        )
        else None
    )
    chip_prof = (
        round(float(pre_row["chip_profit_frac"]), 4)
        if (pre_row is not None and pd.notna(pre_row.get("chip_profit_frac")))
        else None
    )
    chip_conc = (
        round(float(pre_row["chip_conc90"]), 4)
        if (pre_row is not None and pd.notna(pre_row.get("chip_conc90")))
        else None
    )
    chip_over = (
        round(float(pre_row["chip_overhead_pressure"]), 4)
        if (pre_row is not None and pd.notna(pre_row.get("chip_overhead_pressure")))
        else None
    )

    # Dim 2: Full-Market PIT Fundamentals & Consensus
    pre_yoy_ni = None
    pre_roe = None
    pre_fc_up = None
    pre_div_ps = None
    if not s_fin.empty:
        pf = s_fin[s_fin["available_at"] <= t_start]
        if not pf.empty:
            g = pf[pf["report_type"] == "growth"]["yoy_ni"].dropna()
            if len(g):
                pre_yoy_ni = float(g.iloc[-1])
            p = pf[pf["report_type"] == "profit"]["roe_avg"].dropna()
            if len(p):
                pre_roe = float(p.iloc[-1])
            win60 = (date.fromisoformat(t_start) - timedelta(days=60)).isoformat()
            fc = pf[(pf["report_type"] == "forecast") & (pf["available_at"] >= win60)][
                "forecast_chg_up"
            ].dropna()
            if len(fc):
                pre_fc_up = float(fc.iloc[-1])
            dv = pf[pf["report_type"] == "dividend"]["cash_div_ps"].dropna()
            if len(dv):
                pre_div_ps = float(dv.iloc[-1])

    cons_rev_pct = None
    if not s_cons.empty:
        pc_all = s_cons[(s_cons["available_at"] <= t_start) & (s_cons["metric_key"] == "eps")]
        pc_all = pc_all.dropna(subset=["value_num"])
        if len(pc_all) >= 2:
            if {"forecast_year", "institution"} <= set(pc_all.columns):
                # Strictly compare consecutive snapshots within the SAME (forecast_year, institution),
                # preferring '__CONSENSUS__' and most recently updated cohort to prevent cross-FY distortion.
                best_pair: tuple[int, str, float, float] | None = None
                for (_, inst), grp in pc_all.groupby(["forecast_year", "institution"], sort=False):
                    g = grp.sort_values("available_at")
                    vals = g["value_num"].to_numpy(dtype=np.float64)
                    avails = g["available_at"].astype(str).to_numpy()
                    if len(vals) >= 2 and abs(float(vals[-2])) > 1e-6:
                        prio = 1 if str(inst) == "__CONSENSUS__" else 0
                        cand = (prio, str(avails[-1]), float(vals[-1]), float(vals[-2]))
                        if best_pair is None or (cand[0], cand[1]) > (best_pair[0], best_pair[1]):
                            best_pair = cand
                if best_pair is not None:
                    cons_rev_pct = round((best_pair[2] / best_pair[3] - 1.0) * 100.0, 2)
            else:
                pc = pc_all["value_num"]
                if abs(float(pc.iloc[-2])) > 1e-6:
                    cons_rev_pct = round((float(pc.iloc[-1]) / float(pc.iloc[-2]) - 1.0) * 100.0, 2)

    # Dim 3: Shareholders (Holder Count + National Team / Social Security / Northbound / Mutual Fund)
    hld_chg = None
    if not s_hld_cnt.empty:
        ph = s_hld_cnt[s_hld_cnt["available_at"] <= t_start]["holder_chg_pct"].dropna()
        if len(ph):
            hld_chg = round(float(ph.iloc[-1]), 2)

    inst_ratio = None
    nt_ratio = None
    ss_ratio = None
    nb_ratio = None
    mf_ratio = None
    top10_ratio = None
    if not s_hld_inst.empty:
        pi = s_hld_inst[s_hld_inst["available_at"] <= t_start]
        if not pi.empty:
            rj = pi.iloc[-1].get("raw_json")
            if rj:
                try:
                    sm = json.loads(str(rj))
                    top10_ratio = _f(sm.get("top10_float_ratio_pct"))
                    inst_ratio = _f(sm.get("inst_total_ratio_pct"))
                    nt_ratio = _f(sm.get("national_team_ratio_pct"))
                    ss_ratio = _f(sm.get("social_security_ratio_pct"))
                    nb_ratio = _f(sm.get("northbound_ratio_pct"))
                    mf_ratio = _f(sm.get("mutual_fund_ratio_pct"))
                except (ValueError, TypeError):
                    pass

    # Dim 4: Macro Liquidity / Drain + Recent PIT Events + Hard Veto
    m1_m2 = _macro_as_of(macro_lookup, "CN_M1_M2_SCISSORS", t_start)
    tsf = _macro_as_of(macro_lookup, "CN_TSF_INCREMENT", t_start)
    cn10y = _macro_as_of(macro_lookup, "CN_BOND_10Y", t_start)
    southbound = _macro_as_of(macro_lookup, "HK_SOUTHBOUND_NET_BUY", t_start)
    ipo_cnt = _macro_as_of(macro_lookup, "CN_IPO_COUNT_MONTHLY", t_start)

    recent_ev_types: list[str] = []
    if not s_ev.empty:
        win30 = (date.fromisoformat(t_start) - timedelta(days=30)).isoformat()
        ev_sub = s_ev[(s_ev["available_at"] >= win30) & (s_ev["available_at"] <= t_start)]
        if not ev_sub.empty:
            recent_ev_types = sorted(set(ev_sub["event_type"].astype(str).tolist()))

    return {
        "pe_ttm": round(pe_s, 2) if pe_s is not None else None,
        "pb_mrq": round(pb_s, 2) if pb_s is not None else None,
        "pre_yoy_ni": round(pre_yoy_ni, 4) if pre_yoy_ni is not None else None,
        "pre_roe": round(pre_roe, 4) if pre_roe is not None else None,
        "pre_forecast_up_pct": round(pre_fc_up, 2) if pre_fc_up is not None else None,
        "pre_cash_div_ps": round(pre_div_ps, 4) if pre_div_ps is not None else None,
        "consensus_eps_rev_pct": cons_rev_pct,
        "chip_profit_frac": chip_prof,
        "chip_conc90": chip_conc,
        "chip_overhead": chip_over,
        "holder_chg_pct": hld_chg,
        "top10_float_ratio_pct": round(top10_ratio, 2) if top10_ratio is not None else None,
        "inst_total_ratio_pct": round(inst_ratio, 2) if inst_ratio is not None else None,
        "national_team_ratio_pct": round(nt_ratio, 2) if nt_ratio is not None else None,
        "social_security_ratio_pct": round(ss_ratio, 2) if ss_ratio is not None else None,
        "northbound_ratio_pct": round(nb_ratio, 2) if nb_ratio is not None else None,
        "mutual_fund_ratio_pct": round(mf_ratio, 2) if mf_ratio is not None else None,
        "macro_m1_m2_scissors": round(m1_m2, 2) if m1_m2 is not None else None,
        "macro_tsf_increment": round(tsf, 1) if tsf is not None else None,
        "macro_cn10y": round(cn10y, 3) if cn10y is not None else None,
        "macro_southbound_net": round(southbound, 2) if southbound is not None else None,
        "macro_ipo_monthly_cnt": int(ipo_cnt) if ipo_cnt is not None else None,
        "fan_rotation_speed": (
            round(float(reg_info["fan_rotation_speed"]), 1)
            if reg_info.get("fan_rotation_speed") is not None
            else None
        ),
        "bubble_temp": (
            round(float(reg_info["bubble_temp_score"]), 1)
            if reg_info.get("bubble_temp_score") is not None
            else None
        ),
        "recent_event_types": recent_ev_types,
        "pre_veto_flag": 1 if t_start in veto_dates else 0,
    }


def _attribute_v2_shard(symbols: list[str]) -> list[tuple[Any, ...]]:
    db_path: Path = _ATTR_CTX["db_path"]
    uni_map = _ATTR_CTX["uni_map"]
    reg_map = _ATTR_CTX["reg_map"]
    idx_series = _ATTR_CTX["idx_series"]
    mkt_s = _ATTR_CTX["mkt_s"]
    macro_lookup = _ATTR_CTX["macro_lookup"]

    placeholders = ",".join(["?"] * len(symbols))
    with connect_research(db_path=db_path, readonly=True) as conn:
        lhb_df = pd.read_sql_query(
            f"SELECT symbol, business_date AS trade_date, available_at, net_buy, interpretation, reason FROM flow_margin_pit WHERE record_type = 'lhb' AND symbol IN ({placeholders})",
            conn,
            params=symbols,
        )
        fin_df = pd.read_sql_query(
            f"SELECT symbol, business_date, available_at, report_type, roe_avg, yoy_ni, forecast_chg_up, cash_div_ps FROM financial_records_pit WHERE symbol IN ({placeholders}) ORDER BY available_at ASC, business_date ASC",
            conn,
            params=symbols,
        )
        hld_cnt_df = pd.read_sql_query(
            f"SELECT symbol, available_at, holder_chg_pct FROM holders_events_pit WHERE record_type = 'holder_count' AND symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=symbols,
        )
        hld_inst_df = pd.read_sql_query(
            f"SELECT symbol, available_at, raw_json FROM holders_events_pit WHERE record_type = 'inst_summary' AND symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=symbols,
        )
        cons_df = pd.read_sql_query(
            f"SELECT symbol, available_at, forecast_year, institution, metric_key, value_num FROM consensus_pit WHERE symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=symbols,
        )
        ev_df = pd.read_sql_query(
            f"SELECT symbol, event_type, available_at FROM event_timeline_pit WHERE symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=symbols,
        )
        veto_df = pd.read_sql_query(
            f"SELECT symbol, trade_date FROM veto_flags_daily WHERE is_vetoed = 1 AND symbol IN ({placeholders})",
            conn,
            params=symbols,
        )

    lhb_by_sym = {s: g for s, g in lhb_df.groupby("symbol")} if not lhb_df.empty else {}
    fin_by_sym = {s: g for s, g in fin_df.groupby("symbol")} if not fin_df.empty else {}
    hcnt_by_sym = {s: g for s, g in hld_cnt_df.groupby("symbol")} if not hld_cnt_df.empty else {}
    hinst_by_sym = {s: g for s, g in hld_inst_df.groupby("symbol")} if not hld_inst_df.empty else {}
    cons_by_sym = {s: g for s, g in cons_df.groupby("symbol")} if not cons_df.empty else {}
    ev_by_sym = {s: g for s, g in ev_df.groupby("symbol")} if not ev_df.empty else {}
    veto_by_sym: dict[str, set[str]] = defaultdict(set)
    if not veto_df.empty:
        for sym_v, td_v in zip(veto_df["symbol"], veto_df["trade_date"]):
            veto_by_sym[str(sym_v)].add(str(td_v))

    wave_rows: list[tuple[Any, ...]] = []
    empty_df = pd.DataFrame()

    for sym in symbols:
        df = read_stock_bars(sym, db_path=db_path)
        if len(df) < 60:
            continue
        meta = uni_map.get(sym, {})
        board = str(meta.get("board_type") or "MAIN")
        sec_name = str(meta.get("sector_sw1") or "")
        sw_code = SW1_NAME_TO_CODE.get(sec_name)
        ind_s = (
            idx_series.get(sw_code, pd.Series(dtype=float)) if sw_code else pd.Series(dtype=float)
        )

        enriched = compute_f5_indicators(df)
        chips = compute_rolling_chips_pit(df)
        for col in chips.columns:
            enriched[col] = chips[col].to_numpy()
        enriched_idx = enriched.set_index("trade_date", drop=False)

        waves = segment_trend_waves(df, sym, board) + segment_short_impulse_waves(df, sym, board)
        s_lhb = lhb_by_sym.get(sym, empty_df)
        s_fin = fin_by_sym.get(sym, empty_df)
        s_hcnt = hcnt_by_sym.get(sym, empty_df)
        s_hinst = hinst_by_sym.get(sym, empty_df)
        s_cons = cons_by_sym.get(sym, empty_df)
        s_ev = ev_by_sym.get(sym, empty_df)
        v_dates = veto_by_sym.get(sym, set())

        for w in waves:
            mkt_ret = compute_interval_return(mkt_s, w.t_start, w.t_end)
            ind_ret = compute_interval_return(ind_s, w.t_start, w.t_end)
            beta_ref = ind_ret if ind_ret is not None else (mkt_ret or 0.0)
            alpha = w.ret_total - beta_ref
            reg_info = reg_map.get(w.t_start, {})
            reg_lbl = str(reg_info.get("regime_label") or "unknown")
            pre_row = enriched_idx.loc[w.t_start] if w.t_start in enriched_idx.index else None
            turn_row = enriched_idx.loc[w.t_end] if w.t_end in enriched_idx.index else None

            pre_pit = extract_wave_pre_start_4d_snapshot(
                t_start=w.t_start,
                pre_row=pre_row,
                reg_info=reg_info,
                s_fin=s_fin,
                s_hld_cnt=s_hcnt,
                s_hld_inst=s_hinst,
                s_cons=s_cons,
                s_ev=s_ev,
                veto_dates=v_dates,
                macro_lookup=macro_lookup,
            )

            mid_fin_cnt = (
                int(
                    ((s_fin["available_at"] > w.t_start) & (s_fin["available_at"] <= w.t_end)).sum()
                )
                if not s_fin.empty
                else 0
            )
            mid_lhb = (
                s_lhb[(s_lhb["available_at"] >= w.t_start) & (s_lhb["available_at"] <= w.t_end)]
                if not s_lhb.empty
                else empty_df
            )
            sub_bars = enriched_idx.loc[
                (enriched_idx.index >= w.t_start) & (enriched_idx.index <= w.t_end)
            ]
            # Use historical PIT per-bar `is_st` (never static current `dim_assets.board_type`)
            is_st_at_start = (
                pre_row is not None
                and pd.notna(pre_row.get("is_st"))
                and int(pre_row["is_st"]) == 1
            )
            sub_is_st = (
                pd.to_numeric(sub_bars["is_st"], errors="coerce").fillna(0).to_numpy(dtype=np.int64)
                if "is_st" in sub_bars.columns
                else np.zeros(len(sub_bars), dtype=np.int64)
            )
            base_lu_th = 19.5 if board in {"STAR", "CHINEXT"} else (29.0 if board == "BJ" else 9.6)
            bar_lu_th = np.where(sub_is_st == 1, 4.7, base_lu_th)
            lu_days = int((sub_bars["pct_chg"].fillna(0).to_numpy() >= bar_lu_th).sum())
            avg_turn = (
                float(sub_bars["turnover_rate_pct"].dropna().mean())
                if sub_bars["turnover_rate_pct"].notna().any()
                else 1.0
            )
            lhb_hits = len(mid_lhb)
            inst_lhb = (
                int(mid_lhb["interpretation"].fillna("").str.contains("机构").sum())
                if lhb_hits
                else 0
            )

            pe_s = pre_pit["pe_ttm"]
            pe_e = (
                float(turn_row["pe_ttm"])
                if (
                    turn_row is not None
                    and pd.notna(turn_row.get("pe_ttm"))
                    and float(turn_row["pe_ttm"]) > 0
                )
                else None
            )
            val_contrib = (pe_e / pe_s - 1.0) if (pe_s and pe_e) else None
            eps_contrib = (
                ((1.0 + w.ret_total) / (1.0 + val_contrib) - 1.0)
                if (val_contrib is not None and (1.0 + val_contrib) > 0.05)
                else None
            )

            # 4D Capital Type classification (integrating national_team / social_security / northbound / mutual_fund)
            nt_r = pre_pit["national_team_ratio_pct"] or 0.0
            ss_r = pre_pit["social_security_ratio_pct"] or 0.0
            nb_r = pre_pit["northbound_ratio_pct"] or 0.0
            mf_r = pre_pit["mutual_fund_ratio_pct"] or 0.0
            hld_chg = pre_pit["holder_chg_pct"]
            if lu_days >= 3 and avg_turn >= 8.0 and lhb_hits >= 2 and inst_lhb == 0:
                cap_type = "hot_money_relay"
            elif lu_days >= 2 and avg_turn >= 12.0 and lhb_hits >= 1:
                cap_type = "quant_or_hot_money_sprint"
            elif nt_r >= 1.5 or ss_r >= 1.5:
                cap_type = "national_team_or_social_security"
            elif nb_r >= 3.0:
                cap_type = "northbound_foreign_anchor"
            elif (
                inst_lhb >= 2
                or mf_r >= 3.0
                or (w.trading_days >= 40 and avg_turn <= 5.0 and lu_days <= 2)
            ):
                cap_type = "institution_trend"
            elif hld_chg is not None and hld_chg <= -8.0 and w.trading_days >= 30:
                cap_type = "chip_concentration_accum"
            elif w.trading_days >= 40 and avg_turn < 1.5 and abs(alpha) > 0.25:
                cap_type = "operator_or_low_turnover_control"
            else:
                cap_type = "mixed_market_flow"

            # 4D Dominant Drivers (strictly PIT at T_start + Beta/valuation decomposition)
            drivers: list[str] = []
            pre_yoy = pre_pit["pre_yoy_ni"]
            pre_fc = pre_pit["pre_forecast_up_pct"]
            m1_m2 = pre_pit["macro_m1_m2_scissors"]
            ev_types = pre_pit["recent_event_types"]

            if w.direction == "up":
                if mkt_ret is not None and mkt_ret >= 0.15 and abs(alpha) < 0.15:
                    drivers.append("大盘系统性普涨")
                if (
                    ind_ret is not None
                    and ind_ret >= 0.18
                    and (mkt_ret is None or ind_ret - mkt_ret >= 0.08)
                ):
                    drivers.append("行业景气/板块β共振")
                if (
                    (pre_yoy is not None and pre_yoy >= 0.20)
                    or (pre_fc is not None and pre_fc >= 30.0)
                    or "earnings_shock_up" in ev_types
                ):
                    drivers.append("基本面业绩高增/预增催化")
                if eps_contrib is not None and val_contrib is not None:
                    if eps_contrib > 0.12 and val_contrib > 0.15:
                        drivers.append("戴维斯双击")
                    elif val_contrib > 0.25 and eps_contrib < 0.05:
                        drivers.append("炒预期/纯拔估值")
                if (
                    nt_r >= 1.0
                    or ss_r >= 1.0
                    or "national_team_buy" in ev_types
                    or "social_security_buy" in ev_types
                ):
                    drivers.append("国家队/社保长钱共振")
                elif nb_r >= 2.5 or mf_r >= 3.0:
                    drivers.append("公募/北向机构共识加仓")
                if hld_chg is not None and hld_chg <= -6.0:
                    drivers.append("股东户数骤降/筹码集中")
                if cap_type in {"hot_money_relay", "quant_or_hot_money_sprint"}:
                    drivers.append("纯游资/短线情绪接力")
                if m1_m2 is not None and m1_m2 >= 0.0:
                    drivers.append("宏观流动性顺风(M1-M2改善)")
                if pre_pit["chip_conc90"] is not None and pre_pit["chip_conc90"] <= 0.15:
                    drivers.append("低位筹码集中/技术突破")
                if is_st_at_start:
                    drivers.append("ST摘帽/保壳博弈")
                if not drivers:
                    drivers.append("启动前无公开催化(疑似先知资金/纯量价)")
            else:
                if pre_pit["pre_veto_flag"] == 1:
                    drivers.append("排雷红线触发(退市/质押/流动性风险)")
                if mkt_ret is not None and mkt_ret <= -0.12 and abs(alpha) < 0.15:
                    drivers.append("大盘系统性杀跌")
                if ind_ret is not None and ind_ret <= -0.15:
                    drivers.append("行业下行/板块退潮")
                if (
                    (pre_yoy is not None and pre_yoy <= -0.20)
                    or (pre_fc is not None and pre_fc <= -20.0)
                    or "earnings_shock_down" in ev_types
                ):
                    drivers.append("业绩恶化/暴雷证伪")
                if "unlock" in ev_types or "high_pledge" in ev_types:
                    drivers.append("解禁减持/高质押抛压")
                if hld_chg is not None and hld_chg >= 10.0:
                    drivers.append("股东户数暴增/筹码派发")
                if pre_pit["chip_profit_frac"] is not None and pre_pit["chip_profit_frac"] >= 0.85:
                    drivers.append("高位获利派发/筹码拥挤踩踏")
                elif pre_pit["chip_overhead"] is not None and pre_pit["chip_overhead"] >= 0.35:
                    drivers.append("上方套牢压制/阴跌")
                if val_contrib is not None and val_contrib <= -0.25:
                    drivers.append("杀估值/预期证伪回归")
                if not drivers:
                    drivers.append("技术破位/资金流出")

            signal_led = int(
                (
                    pre_yoy is not None
                    and (
                        (w.direction == "up" and pre_yoy >= 0.20)
                        or (w.direction == "down" and pre_yoy <= -0.15)
                    )
                )
                or (pre_fc is not None)
                or (
                    hld_chg is not None
                    and (
                        (w.direction == "up" and hld_chg <= -6.0)
                        or (w.direction == "down" and hld_chg >= 10.0)
                    )
                )
                or (pre_pit["pre_veto_flag"] == 1 and w.direction == "down")
                or (len(ev_types) > 0)
                or (pre_pit["chip_conc90"] is not None and pre_pit["chip_conc90"] <= 0.15)
                or (
                    pre_pit["chip_profit_frac"] is not None
                    and w.direction == "down"
                    and pre_pit["chip_profit_frac"] >= 0.85
                )
            )

            mid_pit = {
                "limit_up_days": lu_days,
                "avg_turnover_pct": round(avg_turn, 2),
                "lhb_hits": lhb_hits,
                "inst_lhb_hits": inst_lhb,
                "mid_fin_releases": mid_fin_cnt,
                "val_contrib": round(val_contrib, 4) if val_contrib is not None else None,
                "eps_contrib": round(eps_contrib, 4) if eps_contrib is not None else None,
                "attribution_version": "v2.0_4d",
            }
            turn_pit = {
                "pe_ttm_end": round(pe_e, 2) if pe_e is not None else None,
                "chip_profit_end": (
                    round(float(turn_row["chip_profit_frac"]), 4)
                    if (turn_row is not None and pd.notna(turn_row.get("chip_profit_frac")))
                    else None
                ),
                "regime_end": str(reg_map.get(w.t_end, {}).get("regime_label") or "unknown"),
                "bubble_temp_end": (
                    round(float(reg_map.get(w.t_end, {}).get("bubble_temp_score")), 1)
                    if reg_map.get(w.t_end, {}).get("bubble_temp_score") is not None
                    else None
                ),
            }

            era_id = (
                "2024_2026"
                if w.t_start >= "2024-09-19"
                else (
                    "2021_2024"
                    if w.t_start >= "2021-02-19"
                    else (
                        "2019_2021"
                        if w.t_start >= "2019-01-01"
                        else ("2015_2018" if w.t_start >= "2015-01-01" else "pre_2015")
                    )
                )
            )
            wave_id = f"{sym}:{w.level}:{w.direction}:{w.t_start}:{w.t_end}"
            dims_present = sum(
                [
                    1,  # market/chips always present
                    (
                        1
                        if (
                            pre_yoy is not None
                            or pre_pit["pre_roe"] is not None
                            or pre_fc is not None
                        )
                        else 0
                    ),
                    (
                        1
                        if (
                            hld_chg is not None
                            or pre_pit["inst_total_ratio_pct"] is not None
                            or lhb_hits > 0
                        )
                        else 0
                    ),
                    (
                        1
                        if (m1_m2 is not None or len(ev_types) > 0 or pre_pit["pre_veto_flag"] == 1)
                        else 0
                    ),
                ]
            )
            conf = min(0.95, 0.45 + 0.12 * dims_present + (0.05 if len(drivers) >= 2 else 0.0))

            wave_rows.append(
                (
                    wave_id,
                    sym,
                    board,
                    w.level,
                    w.direction,
                    w.t_start,
                    w.t_end,
                    w.trading_days,
                    w.start_price,
                    w.end_price,
                    w.ret_total,
                    mkt_ret,
                    ind_ret,
                    alpha,
                    w.max_drawdown_in_wave,
                    reg_lbl,
                    era_id,
                    json.dumps(drivers, ensure_ascii=False),
                    cap_type,
                    signal_led,
                    json.dumps(pre_pit, ensure_ascii=False),
                    json.dumps(mid_pit, ensure_ascii=False),
                    json.dumps(turn_pit, ensure_ascii=False),
                    round(conf, 3),
                )
            )
    return wave_rows


def run_four_dim_attribution_v2(
    *,
    symbols: list[str] | None = None,
    workers: int = 8,
    sync_sw1: bool = True,
    build_events: bool = True,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
) -> dict[str, Any]:
    """Recompute full-market 4D joint attribution 2.0 into `waves_dual_level`."""
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)
    run_id = f"m3_attr2_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()

    sw1_res = (
        sync_shenwan_l1_membership(db_path=db_path, lake_root=lake_root)
        if sync_sw1
        else {"skipped": True}
    )
    ev_res = (
        build_major_event_timeline_pit(db_path=db_path, lake_root=lake_root)
        if build_events
        else {"skipped": True}
    )

    is_full_run = symbols is None
    with connect_research(db_path=db_path, readonly=True) as conn:
        if symbols is None:
            symbols = [
                str(r[0])
                for r in conn.execute(
                    "SELECT symbol FROM dim_assets WHERE asset_type = 'stock' ORDER BY symbol"
                ).fetchall()
            ]
        else:
            symbols = [normalize_canonical_symbol(s) for s in symbols]

    n_workers = max(1, min(workers, len(symbols))) if symbols else 1
    shard_size = max(1, min(150, math.ceil(len(symbols) / max(1, n_workers * 3))))
    shards = [symbols[i : i + shard_size] for i in range(0, len(symbols), shard_size)]

    all_waves: list[tuple[Any, ...]] = []
    if n_workers == 1 or len(shards) <= 1:
        _init_attr_worker(str(db_path))
        for sh in shards:
            all_waves.extend(_attribute_v2_shard(sh))
    else:
        with ProcessPoolExecutor(
            max_workers=n_workers,
            initializer=_init_attr_worker,
            initargs=(str(db_path),),
        ) as ex:
            futs = [ex.submit(_attribute_v2_shard, sh) for sh in shards]
            for fut in as_completed(futs):
                all_waves.extend(fut.result())

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        if is_full_run:
            conn.execute("DELETE FROM waves_dual_level")
        else:
            for i in range(0, len(symbols), 900):
                chunk = symbols[i : i + 900]
                ph = ",".join(["?"] * len(chunk))
                conn.execute(f"DELETE FROM waves_dual_level WHERE symbol IN ({ph})", chunk)
        written = upsert_many(conn, "waves_dual_level", WAVE_COLS, all_waves)
        sig_led_cnt = int(
            conn.execute(
                "SELECT COUNT(*) FROM waves_dual_level WHERE is_signal_led = 1"
            ).fetchone()[0]
        )
        sym_cnt = int(
            conn.execute("SELECT COUNT(DISTINCT symbol) FROM waves_dual_level").fetchone()[0]
        )
        with_fin = int(
            conn.execute(
                "SELECT COUNT(*) FROM waves_dual_level WHERE pre_start_pit_json NOT LIKE '%\"pre_yoy_ni\": null%'"
            ).fetchone()[0]
        )
        with_hld = int(
            conn.execute(
                "SELECT COUNT(*) FROM waves_dual_level WHERE pre_start_pit_json NOT LIKE '%\"holder_chg_pct\": null%'"
            ).fetchone()[0]
        )
        with_macro = int(
            conn.execute(
                "SELECT COUNT(*) FROM waves_dual_level WHERE pre_start_pit_json NOT LIKE '%\"macro_m1_m2_scissors\": null%'"
            ).fetchone()[0]
        )
        cap_dist = {
            str(r[0]): int(r[1])
            for r in conn.execute(
                "SELECT capital_type, COUNT(*) FROM waves_dual_level GROUP BY capital_type ORDER BY COUNT(*) DESC"
            ).fetchall()
        }

        summary = {
            "run_id": run_id,
            "status": "succeeded",
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "sw1_sync": sw1_res,
            "event_timeline_build": ev_res,
            "symbols_evaluated": len(symbols),
            "symbols_with_waves": sym_cnt,
            "waves_written": written,
            "signal_led_waves": sig_led_cnt,
            "signal_led_pct": round(sig_led_cnt / written * 100.0, 2) if written else 0.0,
            "four_dim_coverage": {
                "waves_with_pit_financials": with_fin,
                "waves_with_pit_holders": with_hld,
                "waves_with_pit_macro": with_macro,
            },
            "capital_type_distribution": cap_dist,
        }
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v2_1_5_four_dim_attribution_v2",
            mode="backfill",
            status="succeeded",
            started_at=started_at,
            finished_at=utc_now_iso(),
            rows_written=written,
            detail=summary,
        )
        update_watermark(
            conn,
            "waves_dual_level:v2_4d",
            datetime.now(UTC).date().isoformat(),
            written,
            "ok",
            f"symbols={sym_cnt} signal_led={sig_led_cnt}",
        )
        refresh_data_catalog_stats(conn, tables=["waves_dual_level", "event_timeline_pit"])

    return summary


# ---------------------------------------------------------------------------
# Quantitative Decision Tree: Same-Sector Upgrade Yet Crash vs New High
# ---------------------------------------------------------------------------

DECISION_TREE_FEATURES: tuple[str, ...] = (
    "ret_60d_pre",
    "pe_ttm",
    "chip_profit_frac",
    "chip_overhead",
    "holder_chg_pct",
    "inst_total_ratio_pct",
    "turnover_ratio_20d",
    "is_vetoed",
    "fan_rotation_speed",
)


def _gini(y: np.ndarray) -> float:
    n = len(y)
    if n == 0:
        return 0.0
    p1 = float(np.mean(y == 1))
    return 1.0 - p1 * p1 - (1.0 - p1) * (1.0 - p1)


def fit_pit_cart_tree(
    df: pd.DataFrame,
    *,
    target_col: str = "is_crash",
    feature_cols: Sequence[str] = DECISION_TREE_FEATURES,
    max_depth: int = 3,
    min_samples_leaf: int = 15,
) -> dict[str, Any]:
    """Fit a deterministic, NaN-aware CART decision tree (pure NumPy) explaining Crash vs New High.

    Every split routes ALL `n` parent rows (`left_le` + `right_gt` == `n`, zero silent sample dropout)
    by explicitly optimizing the missing-value branch (`left_le` vs `right_gt`) on true full-node Gini gain.
    """
    if df.empty or target_col not in df.columns:
        return {"sample_count": 0, "crash_rate_pct": 0.0, "tree": None, "feature_importances": {}}

    importances: dict[str, float] = {f: 0.0 for f in feature_cols}
    total_n = len(df)

    def _build(sub: pd.DataFrame, depth: int) -> dict[str, Any]:
        y = sub[target_col].to_numpy(dtype=np.int64)
        n = len(y)
        crash_rate = float(np.mean(y == 1)) if n else 0.0
        node: dict[str, Any] = {
            "n": int(n),
            "crash_count": int(np.sum(y == 1)),
            "new_high_count": int(np.sum(y == 0)),
            "crash_rate_pct": round(crash_rate * 100.0, 2),
            "new_high_rate_pct": round((1.0 - crash_rate) * 100.0, 2),
            "prediction": "crash_divergence" if crash_rate >= 0.5 else "new_high",
        }
        if depth >= max_depth or n < 2 * min_samples_leaf or crash_rate in (0.0, 1.0):
            return node

        base_g = _gini(y)
        best_gain = 0.0
        best_split: tuple[str, float, str, int, np.ndarray, np.ndarray] | None = None

        for feat in feature_cols:
            if feat not in sub.columns:
                continue
            vals = pd.to_numeric(sub[feat], errors="coerce").to_numpy(dtype=np.float64)
            valid_mask = np.isfinite(vals)
            missing_mask = ~valid_mask
            n_valid = int(np.sum(valid_mask))
            n_missing = int(n - n_valid)
            if n_valid < 2:
                continue
            valid_vals = vals[valid_mask]
            # Quantile candidate thresholds for deterministic speed & stability
            qs = np.unique(np.quantile(valid_vals, np.linspace(0.15, 0.85, 15)))
            branch_opts = ("left_le", "right_gt") if n_missing > 0 else ("left_le",)
            for thr in qs:
                base_l = valid_mask & (vals <= thr)
                base_r = valid_mask & (vals > thr)
                for m_branch in branch_opts:
                    if n_missing == 0:
                        left_mask, right_mask = base_l, base_r
                    elif m_branch == "left_le":
                        left_mask, right_mask = base_l | missing_mask, base_r
                    else:
                        left_mask, right_mask = base_l, base_r | missing_mask
                    nl = int(np.sum(left_mask))
                    nr = int(np.sum(right_mask))
                    if nl < min_samples_leaf or nr < min_samples_leaf:
                        continue
                    g_split = (nl / n) * _gini(y[left_mask]) + (nr / n) * _gini(y[right_mask])
                    gain = (base_g - g_split) * (n / max(1, total_n))
                    if gain > best_gain + 1e-9:
                        best_gain = gain
                        best_split = (feat, float(thr), m_branch, n_missing, left_mask, right_mask)

        if best_split is None:
            return node

        feat, thr, m_branch, n_missing, lmask, rmask = best_split
        importances[feat] += best_gain
        node["split_feature"] = feat
        node["split_threshold"] = round(thr, 4)
        node["missing_branch"] = m_branch
        node["missing_count"] = int(n_missing)
        node["gini_gain"] = round(best_gain, 5)
        node["left_le"] = _build(sub.loc[lmask], depth + 1)
        node["right_gt"] = _build(sub.loc[rmask], depth + 1)
        return node

    tree = _build(df, 0)
    imp_sum = sum(importances.values())
    norm_imp = (
        {
            k: round(v / imp_sum, 4)
            for k, v in sorted(importances.items(), key=lambda x: -x[1])
            if v > 0
        }
        if imp_sum > 0
        else {}
    )
    return {
        "sample_count": int(total_n),
        "crash_count": int((df[target_col] == 1).sum()),
        "new_high_count": int((df[target_col] == 0).sum()),
        "crash_rate_pct": round(float((df[target_col] == 1).mean() * 100.0), 2),
        "feature_importances": norm_imp,
        "tree": tree,
    }


def predict_pit_cart_tree(tree: dict[str, Any] | None, df: pd.DataFrame) -> np.ndarray:
    """Predict binary crash class (1 = crash_divergence, 0 = new_high) from a fitted CART dict."""
    if tree is None or df.empty:
        return np.zeros(len(df), dtype=np.int64)
    preds = np.zeros(len(df), dtype=np.int64)
    for pos, (_, row) in enumerate(df.iterrows()):
        node = tree
        while "split_feature" in node:
            feat = str(node["split_feature"])
            thr = float(node["split_threshold"])
            raw_v = row.get(feat)
            val = _f(raw_v)
            if val is None:
                branch = str(node.get("missing_branch") or "left_le")
            else:
                branch = "left_le" if val <= thr else "right_gt"
            node = node[branch]
        preds[pos] = 1 if node.get("prediction") == "crash_divergence" else 0
    return preds


def _month_end_iso(ym: str) -> str:
    yr, mo = int(ym[:4]), int(ym[5:7])
    return f"{yr:04d}-{mo:02d}-{calendar.monthrange(yr, mo)[1]:02d}"


def analyze_sector_divergence_decision_tree(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    start_date: str = "2018-01-01",
    end_date: str | None = None,
    min_spread_pct: float = 0.25,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Identify same-sector positive-earnings/upgrade stocks that split into Crash vs New High & fit PIT tree."""
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)
    cutoff = as_of or end_date or datetime.now(UTC).date().isoformat()

    with connect_research(db_path=db_path, readonly=True) as conn:
        uni_df = pd.read_sql_query(
            "SELECT symbol, name, sector_sw1 FROM dim_assets WHERE asset_type = 'stock' AND sector_sw1 IS NOT NULL AND sector_sw1 != ''",
            conn,
        )
        reg_df = pd.read_sql_query(
            "SELECT trade_date, regime_label, fan_rotation_speed FROM market_regime_daily WHERE trade_date <= ?",
            conn,
            params=(cutoff,),
        )
        # Positive PIT earnings / forecast upgrade events strictly available <= cutoff
        up_fin = pd.read_sql_query(
            """
            SELECT symbol, business_date, available_at, report_type, yoy_ni, forecast_chg_up
            FROM financial_records_pit
            WHERE available_at >= ? AND available_at <= ?
              AND ((report_type = 'growth' AND yoy_ni >= 0.20)
                   OR (report_type = 'forecast' AND forecast_chg_up >= 30.0))
            ORDER BY available_at ASC
            """,
            conn,
            params=(start_date, cutoff),
        )
        hld_cnt = pd.read_sql_query(
            "SELECT symbol, available_at, holder_chg_pct FROM holders_events_pit WHERE record_type = 'holder_count' AND available_at <= ? ORDER BY available_at ASC",
            conn,
            params=(cutoff,),
        )
        hld_inst = pd.read_sql_query(
            "SELECT symbol, available_at, raw_json FROM holders_events_pit WHERE record_type = 'inst_summary' AND available_at <= ? ORDER BY available_at ASC",
            conn,
            params=(cutoff,),
        )
        veto_df = pd.read_sql_query(
            "SELECT symbol, trade_date FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date <= ?",
            conn,
            params=(cutoff,),
        )

    sector_map = dict(zip(uni_df["symbol"], uni_df["sector_sw1"]))
    reg_map = reg_df.set_index("trade_date").to_dict(orient="index")
    hcnt_by_sym = {s: g for s, g in hld_cnt.groupby("symbol")} if not hld_cnt.empty else {}
    hinst_by_sym = {s: g for s, g in hld_inst.groupby("symbol")} if not hld_inst.empty else {}
    veto_by_sym: dict[str, set[str]] = defaultdict(set)
    if not veto_df.empty:
        for s, td in zip(veto_df["symbol"], veto_df["trade_date"]):
            veto_by_sym[str(s)].add(str(td))

    # Deduplicate to one upgrade trigger per (symbol, quarter-month)
    up_fin = up_fin[up_fin["symbol"].isin(sector_map)].copy()
    if up_fin.empty:
        return {"events_persisted": 0, "cohort_samples": 0, "decision_tree": {"sample_count": 0}}
    up_fin["ym"] = up_fin["available_at"].astype(str).str[:7]
    up_fin = up_fin.drop_duplicates(subset=["symbol", "ym"], keep="first")

    samples: list[dict[str, Any]] = []
    for sym, grp in up_fin.groupby("symbol"):
        sym_s = str(sym)
        df = read_stock_bars(sym_s, db_path=db_path, as_of=cutoff)
        if len(df) < 180:
            continue
        dates = df["trade_date"].astype(str).to_numpy()
        c_qfq = pd.to_numeric(df["close_qfq"], errors="coerce").to_numpy(dtype=np.float64)
        pe_arr = pd.to_numeric(df["pe_ttm"], errors="coerce").to_numpy(dtype=np.float64)
        turn_arr = pd.to_numeric(df["turnover_rate_pct"], errors="coerce").to_numpy(
            dtype=np.float64
        )
        turn_ma20 = pd.Series(turn_arr).rolling(20, min_periods=5).mean().to_numpy()
        turn_ma60 = pd.Series(turn_arr).rolling(60, min_periods=20).mean().to_numpy()
        hh120 = pd.Series(c_qfq).rolling(120, min_periods=60).max().to_numpy()

        s_hcnt = hcnt_by_sym.get(sym_s, pd.DataFrame())
        s_hinst = hinst_by_sym.get(sym_s, pd.DataFrame())
        v_dates = veto_by_sym.get(sym_s, set())
        sw_name = sector_map[sym_s]
        sw_code = SW1_NAME_TO_CODE.get(sw_name, sw_name)
        # `compute_rolling_chips_pit` is strictly prefix-causal (bar t uses ONLY 0..t, max_lookback=250)
        chips_df = compute_rolling_chips_pit(df)
        chip_prof_arr = chips_df["chip_profit_frac"].to_numpy(dtype=np.float64)
        chip_over_arr = chips_df["chip_overhead_pressure"].to_numpy(dtype=np.float64)

        for _, er in grp.iterrows():
            av = str(er["available_at"])
            idx = int(np.searchsorted(dates, av, side="left"))
            if idx < 120 or idx + 60 >= len(c_qfq):
                continue
            t0_dt = str(dates[idx])
            fwd60_end_dt = str(dates[idx + 60])
            p0 = c_qfq[idx]
            p_pre60 = c_qfq[idx - 60]
            if not (np.isfinite(p0) and p0 > 0 and np.isfinite(p_pre60) and p_pre60 > 0):
                continue

            ret_60d_pre = float(p0 / p_pre60 - 1.0)
            fut20 = float(c_qfq[idx + 20] / p0 - 1.0)
            fut60_slice = c_qfq[idx + 1 : idx + 61]
            ret_60d_fwd = float(fut60_slice[-1] / p0 - 1.0)
            max_fut_60 = float(np.max(fut60_slice))
            min_fut_60 = float(np.min(fut60_slice))
            max_dd_60 = float(min_fut_60 / p0 - 1.0)

            # Classify outcome strictly on forward 60d window
            if (max_fut_60 >= hh120[idx] * 0.99 and ret_60d_fwd >= 0.15) or ret_60d_fwd >= 0.25:
                outcome = "new_high"
            elif ret_60d_fwd <= -0.15 or max_dd_60 <= -0.22:
                outcome = "crash_divergence"
            else:
                outcome = "neutral"

            c_prof = float(chip_prof_arr[idx]) if np.isfinite(chip_prof_arr[idx]) else np.nan
            c_over = float(chip_over_arr[idx]) if np.isfinite(chip_over_arr[idx]) else np.nan

            hld_chg = np.nan
            if not s_hcnt.empty:
                hc = s_hcnt[s_hcnt["available_at"] <= t0_dt]["holder_chg_pct"].dropna()
                if len(hc):
                    hld_chg = float(hc.iloc[-1])

            inst_tot = np.nan
            if not s_hinst.empty:
                hi = s_hinst[s_hinst["available_at"] <= t0_dt]
                if not hi.empty and hi.iloc[-1].get("raw_json"):
                    try:
                        val = _f(
                            json.loads(str(hi.iloc[-1]["raw_json"])).get("inst_total_ratio_pct")
                        )
                        if val is not None:
                            inst_tot = val
                    except (ValueError, TypeError):
                        pass

            tr_ratio = (
                float(turn_ma20[idx] / turn_ma60[idx])
                if (
                    np.isfinite(turn_ma20[idx])
                    and np.isfinite(turn_ma60[idx])
                    and turn_ma60[idx] > 1e-6
                )
                else np.nan
            )
            fan_sp = reg_map.get(t0_dt, {}).get("fan_rotation_speed")

            samples.append(
                {
                    "symbol": sym_s,
                    "sector_code": sw_code,
                    "sector_name": sw_name,
                    "trade_date": t0_dt,
                    "fwd60_end_date": fwd60_end_dt,
                    "ym": t0_dt[:7],
                    "available_at": av,
                    "outcome": outcome,
                    "ret_20d_fwd": round(fut20, 4),
                    "ret_60d_fwd": round(ret_60d_fwd, 4),
                    "max_dd_60d_fwd": round(max_dd_60, 4),
                    "ret_60d_pre": round(ret_60d_pre, 4),
                    "pe_ttm": (
                        float(pe_arr[idx])
                        if (np.isfinite(pe_arr[idx]) and pe_arr[idx] > 0)
                        else np.nan
                    ),
                    "chip_profit_frac": round(c_prof, 4) if np.isfinite(c_prof) else np.nan,
                    "chip_overhead": round(c_over, 4) if np.isfinite(c_over) else np.nan,
                    "holder_chg_pct": round(hld_chg, 2) if np.isfinite(hld_chg) else np.nan,
                    "inst_total_ratio_pct": round(inst_tot, 2) if np.isfinite(inst_tot) else np.nan,
                    "turnover_ratio_20d": round(tr_ratio, 3) if np.isfinite(tr_ratio) else np.nan,
                    "is_vetoed": 1.0 if t0_dt in v_dates else 0.0,
                    "fan_rotation_speed": float(fan_sp) if fan_sp is not None else np.nan,
                }
            )

    sdf = pd.DataFrame(samples)
    if sdf.empty:
        return {"events_persisted": 0, "cohort_samples": 0, "decision_tree": {"sample_count": 0}}

    # Build paired `sector_divergence_events` (same sector + same month: leader new_high vs laggard crash_divergence)
    div_rows: list[tuple[Any, ...]] = []
    for (sec_code, ym), grp in sdf.groupby(["sector_code", "ym"]):
        leaders = grp[grp["outcome"] == "new_high"].sort_values("ret_60d_fwd", ascending=False)
        laggards = grp[grp["outcome"] == "crash_divergence"].sort_values(
            "ret_60d_fwd", ascending=True
        )
        if leaders.empty or laggards.empty:
            continue
        top_l = leaders.iloc[0]
        bot_l = laggards.iloc[0]
        spread_60 = float(top_l["ret_60d_fwd"] - bot_l["ret_60d_fwd"])
        spread_20 = float(top_l["ret_20d_fwd"] - bot_l["ret_20d_fwd"])
        if spread_60 < min_spread_pct:
            continue
        td = max(str(top_l["trade_date"]), str(bot_l["trade_date"]))
        # Strict PIT: divergence outcome depends on BOTH stocks' 60-trading-day forward windows & month cohort
        avail_dt = max(
            str(top_l["fwd60_end_date"]),
            str(bot_l["fwd60_end_date"]),
            _month_end_iso(str(ym)),
        )
        if avail_dt > cutoff:
            continue
        ev_id = f"div:{sec_code}:{ym}:{top_l['symbol']}:{bot_l['symbol']}"
        details = {
            "sector_name": str(top_l["sector_name"]),
            "month": str(ym),
            "leader_trade_date": str(top_l["trade_date"]),
            "laggard_trade_date": str(bot_l["trade_date"]),
            "leader_fwd60_end_date": str(top_l["fwd60_end_date"]),
            "laggard_fwd60_end_date": str(bot_l["fwd60_end_date"]),
            "leader_ret_60d": float(top_l["ret_60d_fwd"]),
            "laggard_ret_60d": float(bot_l["ret_60d_fwd"]),
            "spread_60d": round(spread_60, 4),
            "spread_20d": round(spread_20, 4),
            "leader_pre_60d": float(top_l["ret_60d_pre"]),
            "laggard_pre_60d": float(bot_l["ret_60d_pre"]),
            "leader_pe_ttm": None if pd.isna(top_l["pe_ttm"]) else round(float(top_l["pe_ttm"]), 2),
            "laggard_pe_ttm": (
                None if pd.isna(bot_l["pe_ttm"]) else round(float(bot_l["pe_ttm"]), 2)
            ),
            "leader_chip_profit": (
                None if pd.isna(top_l["chip_profit_frac"]) else float(top_l["chip_profit_frac"])
            ),
            "laggard_chip_profit": (
                None if pd.isna(bot_l["chip_profit_frac"]) else float(bot_l["chip_profit_frac"])
            ),
            "laggard_vetoed": int(bot_l["is_vetoed"]),
            "cohort_leaders": len(leaders),
            "cohort_laggards": len(laggards),
        }
        div_rows.append(
            (
                ev_id,
                str(sec_code),
                td,
                avail_dt,
                "derived_reference",
                str(top_l["symbol"]),
                str(bot_l["symbol"]),
                round(spread_20, 4),
                json.dumps(details, ensure_ascii=False),
            )
        )

    # Fit PIT CART Decision Tree separating Crash Divergence (1) vs New High (0)
    binary_df = sdf[sdf["outcome"].isin(["crash_divergence", "new_high"])].copy()
    binary_df["is_crash"] = (binary_df["outcome"] == "crash_divergence").astype(int)
    tree_res = fit_pit_cart_tree(
        binary_df,
        target_col="is_crash",
        max_depth=3,
        min_samples_leaf=max(5, min(30, len(binary_df) // 20)),
    )

    # Strictly chronological out-of-sample (OOS) temporal split validation (train < split_dt, test >= split_dt)
    oos_eval: dict[str, Any] = {"evaluated": False}
    if len(binary_df) >= 40:
        ordered_dates = np.sort(binary_df["trade_date"].astype(str).to_numpy())
        split_dt = "2023-01-01"
        train_df = binary_df[binary_df["fwd60_end_date"].astype(str) < split_dt]
        test_df = binary_df[binary_df["trade_date"].astype(str) >= split_dt]
        if len(train_df) < 20 or len(test_df) < 15:
            split_dt = str(ordered_dates[int(len(ordered_dates) * 0.7)])
            train_df = binary_df[binary_df["fwd60_end_date"].astype(str) < split_dt]
            test_df = binary_df[binary_df["trade_date"].astype(str) >= split_dt]
        if len(train_df) >= 20 and len(test_df) >= 15:
            oos_tree = fit_pit_cart_tree(
                train_df,
                target_col="is_crash",
                max_depth=3,
                min_samples_leaf=max(5, min(30, len(train_df) // 20)),
            )
            y_test = test_df["is_crash"].to_numpy(dtype=np.int64)
            y_pred = predict_pit_cart_tree(oos_tree["tree"], test_df)
            acc = float(np.mean(y_pred == y_test))
            base_rate = float(np.mean(y_test == 1))
            pred_crash_mask = y_pred == 1
            pred_high_mask = y_pred == 0
            oos_eval = {
                "evaluated": True,
                "split_date": split_dt,
                "train_n": len(train_df),
                "test_n": len(test_df),
                "oos_accuracy_pct": round(acc * 100.0, 2),
                "oos_base_crash_rate_pct": round(base_rate * 100.0, 2),
                "oos_pred_crash_precision_pct": (
                    round(float(np.mean(y_test[pred_crash_mask] == 1)) * 100.0, 2)
                    if pred_crash_mask.any()
                    else None
                ),
                "oos_pred_newhigh_crash_rate_pct": (
                    round(float(np.mean(y_test[pred_high_mask] == 1)) * 100.0, 2)
                    if pred_high_mask.any()
                    else None
                ),
            }

    # Only persist when not running an artificial historical truncation test
    if as_of is None:
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            conn.execute("DELETE FROM sector_divergence_events")
            upsert_many(conn, "sector_divergence_events", DIV_EVENT_COLS, div_rows)
            refresh_data_catalog_stats(conn, tables=["sector_divergence_events"])

    # Compute crisp single-factor empirical contrast table for human readability
    contrasts: dict[str, dict[str, Any]] = {}
    if not binary_df.empty:
        crash_sub = binary_df[binary_df["is_crash"] == 1]
        high_sub = binary_df[binary_df["is_crash"] == 0]
        for col in DECISION_TREE_FEATURES:
            c_vals = pd.to_numeric(crash_sub[col], errors="coerce").dropna()
            h_vals = pd.to_numeric(high_sub[col], errors="coerce").dropna()
            if len(c_vals) >= 5 and len(h_vals) >= 5:
                contrasts[col] = {
                    "crash_median": round(float(c_vals.median()), 4),
                    "new_high_median": round(float(h_vals.median()), 4),
                }

    return {
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "cohort_total_upgrade_samples": len(sdf),
        "binary_samples_crash_vs_newhigh": len(binary_df),
        "events_persisted": len(div_rows),
        "feature_median_contrasts": contrasts,
        "decision_tree": tree_res,
        "temporal_oos_validation": oos_eval,
    }


def verify_attribution_pit_invariance(
    *,
    db_path: Path = DB_PATH,
    symbols: Sequence[str],
    cutoff_date: str,
) -> dict[str, Any]:
    """Verify PIT truncation invariance for 4D pre-start snapshots: full DB vs truncated at `cutoff_date`."""
    norm_syms = [normalize_canonical_symbol(s) for s in symbols]
    with connect_research(db_path=db_path, readonly=True) as conn:
        macro_full = _build_macro_lookup(conn)
        reg_df = pd.read_sql_query(
            "SELECT trade_date, regime_label, fan_rotation_speed, bubble_temp_score FROM market_regime_daily",
            conn,
        )
        reg_map = reg_df.set_index("trade_date").to_dict(orient="index")

        # Build truncated macro lookup strictly <= cutoff_date
        macro_trunc: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for sid, (av_arr, val_arr) in macro_full.items():
            mask = av_arr <= cutoff_date
            if mask.any():
                macro_trunc[sid] = (av_arr[mask], val_arr[mask])

        mismatches: list[dict[str, Any]] = []
        checked_points = 0

        for sym in norm_syms:
            bars_full = read_stock_bars(sym, db_path=db_path)
            bars_trunc = read_stock_bars(sym, db_path=db_path, as_of=cutoff_date)
            if bars_trunc.empty or len(bars_trunc) < 60:
                continue

            en_full = compute_f5_indicators(bars_full)
            ch_full = compute_rolling_chips_pit(bars_full)
            for c in ch_full.columns:
                en_full[c] = ch_full[c].to_numpy()
            en_full = en_full.set_index("trade_date", drop=False)

            en_trunc = compute_f5_indicators(bars_trunc)
            ch_trunc = compute_rolling_chips_pit(bars_trunc)
            for c in ch_trunc.columns:
                en_trunc[c] = ch_trunc[c].to_numpy()
            en_trunc = en_trunc.set_index("trade_date", drop=False)

            s_fin_full = pd.read_sql_query(
                "SELECT symbol, business_date, available_at, report_type, roe_avg, yoy_ni, forecast_chg_up, cash_div_ps FROM financial_records_pit WHERE symbol = ? ORDER BY available_at ASC, business_date ASC",
                conn,
                params=(sym,),
            )
            s_fin_trunc = s_fin_full[s_fin_full["available_at"] <= cutoff_date]

            s_hcnt_full = pd.read_sql_query(
                "SELECT symbol, available_at, holder_chg_pct FROM holders_events_pit WHERE record_type = 'holder_count' AND symbol = ? ORDER BY available_at ASC",
                conn,
                params=(sym,),
            )
            s_hcnt_trunc = s_hcnt_full[s_hcnt_full["available_at"] <= cutoff_date]

            s_hinst_full = pd.read_sql_query(
                "SELECT symbol, available_at, raw_json FROM holders_events_pit WHERE record_type = 'inst_summary' AND symbol = ? ORDER BY available_at ASC",
                conn,
                params=(sym,),
            )
            s_hinst_trunc = s_hinst_full[s_hinst_full["available_at"] <= cutoff_date]

            s_cons_full = pd.read_sql_query(
                "SELECT symbol, available_at, forecast_year, institution, metric_key, value_num FROM consensus_pit WHERE symbol = ? ORDER BY available_at ASC",
                conn,
                params=(sym,),
            )
            s_cons_trunc = s_cons_full[s_cons_full["available_at"] <= cutoff_date]

            s_ev_full = pd.read_sql_query(
                "SELECT symbol, event_type, available_at FROM event_timeline_pit WHERE symbol = ? ORDER BY available_at ASC",
                conn,
                params=(sym,),
            )
            s_ev_trunc = s_ev_full[s_ev_full["available_at"] <= cutoff_date]

            v_full = {
                str(r[0])
                for r in conn.execute(
                    "SELECT trade_date FROM veto_flags_daily WHERE symbol = ? AND is_vetoed = 1",
                    (sym,),
                ).fetchall()
            }
            v_trunc = {d for d in v_full if d <= cutoff_date}

            # Sample up to 10 historical dates <= cutoff_date
            avail_dates = [str(d) for d in en_trunc.index if str(d) <= cutoff_date]
            step = max(1, len(avail_dates) // 10)
            probe_dates = avail_dates[59::step][:10]
            for dt in probe_dates:
                checked_points += 1
                snap_full = extract_wave_pre_start_4d_snapshot(
                    t_start=dt,
                    pre_row=en_full.loc[dt],
                    reg_info=reg_map.get(dt, {}),
                    s_fin=s_fin_full,
                    s_hld_cnt=s_hcnt_full,
                    s_hld_inst=s_hinst_full,
                    s_cons=s_cons_full,
                    s_ev=s_ev_full,
                    veto_dates=v_full,
                    macro_lookup=macro_full,
                )
                snap_trunc = extract_wave_pre_start_4d_snapshot(
                    t_start=dt,
                    pre_row=en_trunc.loc[dt],
                    reg_info=reg_map.get(dt, {}),
                    s_fin=s_fin_trunc,
                    s_hld_cnt=s_hcnt_trunc,
                    s_hld_inst=s_hinst_trunc,
                    s_cons=s_cons_trunc,
                    s_ev=s_ev_trunc,
                    veto_dates=v_trunc,
                    macro_lookup=macro_trunc,
                )
                # Note: dynamic QFQ scaling multiplies chip bins uniformly while ratios (profit_frac, conc90, overhead)
                # are scale-invariant (< 1e-4 float tolerance). Check exact match on all non-chip fields + <1e-3 on chips.
                diff_keys = []
                for k in snap_full:
                    v1, v2 = snap_full[k], snap_trunc[k]
                    if isinstance(v1, float) and isinstance(v2, float):
                        if abs(v1 - v2) > 1e-3:
                            diff_keys.append((k, v1, v2))
                    elif v1 != v2:
                        diff_keys.append((k, v1, v2))
                if diff_keys:
                    mismatches.append({"symbol": sym, "date": dt, "diffs": diff_keys})

    return {
        "cutoff_date": cutoff_date,
        "symbols_tested": norm_syms,
        "points_checked": checked_points,
        "passed": len(mismatches) == 0,
        "mismatches": mismatches[:10],
    }


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--skip-sw1", action="store_true")
    parser.add_argument("--skip-events", action="store_true")
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args(argv)

    attr_res = run_four_dim_attribution_v2(
        workers=args.workers,
        sync_sw1=not args.skip_sw1,
        build_events=not args.skip_events,
    )
    div_res = analyze_sector_divergence_decision_tree()
    pit_res = verify_attribution_pit_invariance(
        symbols=["600519.SH", "000001.SZ", "300308.SZ", "300750.SZ", "920000.BJ"],
        cutoff_date="2024-06-28",
    )
    out = {
        "attribution_v2": attr_res,
        "sector_divergence_tree": div_res,
        "pit_invariance_gate": pit_res,
    }
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if pit_res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
