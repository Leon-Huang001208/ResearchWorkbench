"""Track A / M3 · V2-1.5: Strictly PIT Hard Veto Gate (`veto_flags_daily`) & Risk-Event Guard.

Hard Veto rules (any single hit forces `is_vetoed = 1` and recommended position weight = `0.0`,
regardless of technical patterns or 7-dim resonance scores):
1. `FACE_VALUE_DELIST_RISK` — Raw unadjusted close < 1.00 CNY, or 5-day max raw close < 1.10 CNY,
   or >= 10 days in trailing 20 trading days with raw close < 1.05 CNY (A-share face-value delisting rule).
2. `INVESTIGATION_OR_DELIST_WARNING` — Active PIT regulatory investigation / fraud / delisting warning
   event (`event_timeline_pit`, `available_at <= trade_date`), OR historical `is_st == 1` paired with
   PIT negative earnings (`net_profit < 0` with `available_at <= trade_date`).
3. `HIGH_PLEDGE_LIQUIDATION_RISK` — Latest PIT equity pledge ratio >= 50%, OR pledge ratio >= 35%
   combined with trailing 60-day drawdown <= -30%.
4. `NON_STANDARD_AUDIT_OPINION` — Active PIT non-standard audit opinion (保留意见 / 无法表示意见 /
   否定意见) in `event_timeline_pit` with `available_at <= trade_date` (valid until superseded by a
   newer clean annual audit or after 400 calendar days).
5. `LIQUIDITY_DROUGHT` — Trailing 20-day mean daily amount below liquidity floor (10M CNY since 2015;
   3M CNY pre-2015) OR >= 3 consecutive one-word limit-down lockups (`high == low` and `pct_chg <= -4.5%`).

Strict PIT invariance guarantee:
- Verified by `verify_veto_pit_invariance()`: truncating all inputs at any `cutoff_date` produces
  bit-for-bit identical `is_vetoed` and `veto_reasons` for every `trade_date <= cutoff_date`.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import time
import uuid
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.ingest.backfill_financials_pit import fetch_eastmoney_report_pages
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

log = logging.getLogger(__name__)

VETO_COLS: list[str] = [
    "symbol",
    "trade_date",
    "available_at",
    "pit_basis",
    "is_vetoed",
    "veto_reasons_json",
    "source",
]

EVENT_COLS: list[str] = [
    "event_id",
    "symbol",
    "event_type",
    "business_date",
    "available_at",
    "pit_basis",
    "title",
    "impact_direction",
    "severity",
    "metadata_json",
    "source",
]

HARD_VETO_RULES: tuple[str, ...] = (
    "FACE_VALUE_DELIST_RISK",
    "INVESTIGATION_OR_DELIST_WARNING",
    "HIGH_PLEDGE_LIQUIDATION_RISK",
    "NON_STANDARD_AUDIT_OPINION",
    "LIQUIDITY_DROUGHT",
)


def apply_hard_veto_position(proposed_weight: float, is_vetoed: int | bool) -> float:
    """Enforce mandatory 0% position weight when Hard Veto is triggered."""
    if bool(is_vetoed):
        return 0.0
    return max(0.0, float(proposed_weight))


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _iso_date(val: Any) -> str | None:
    if not val:
        return None
    text = str(val).strip()[:10]
    if len(text) != 10:
        return None
    try:
        date.fromisoformat(text)
        return text
    except ValueError:
        return None


def sync_pledge_and_unlock_risk_events(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    pledge_min_ratio: float = 35.0,
    unlock_start_date: str = "2020-01-01",
    pledge_start_date: str = "2020-01-01",
    polite_delay: float = 0.04,
    today: date | None = None,
) -> dict[str, Any]:
    """Ingest real PIT high-pledge (`RPT_CSDC_LIST`) and restricted-unlock (`RPT_LIFT_STAGE`) events."""
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    ensure_databases(db_path=db_path)

    with connect_research(db_path=db_path, readonly=True) as ro:
        valid_symbols = {
            str(r[0])
            for r in ro.execute(
                "SELECT symbol FROM dim_assets WHERE asset_type = 'stock'"
            ).fetchall()
        }
    if not valid_symbols:
        valid_symbols = None

    event_rows: list[tuple[Any, ...]] = []
    pledge_count = 0
    unlock_count = 0

    # 1. High-pledge snapshots from CSDC (`RPT_CSDC_LIST`, filtered by PLEDGE_RATIO>=threshold & date)
    try:
        raw_pledge = fetch_eastmoney_report_pages(
            "RPT_CSDC_LIST",
            filter_expr=f"(PLEDGE_RATIO>={pledge_min_ratio})(TRADE_DATE>='{pledge_start_date}')",
            page_size=500,
            polite_delay=polite_delay,
            columns="SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_DATE,PLEDGE_RATIO,PLEDGE_DEAL_NUM,PLEDGE_MARKET_CAP",
        )
        seen_ev: set[str] = set()
        for r in raw_pledge:
            cand = str(r.get("SECUCODE") or r.get("SECURITY_CODE") or "").strip()
            if not cand:
                continue
            try:
                sym = normalize_canonical_symbol(cand)
            except ValueError:
                continue
            if valid_symbols is not None and sym not in valid_symbols:
                continue
            dt = _iso_date(r.get("TRADE_DATE"))
            ratio = _f(r.get("PLEDGE_RATIO"))
            if not dt or ratio is None or dt > ref_today:
                continue
            # CSDC weekly pledge statistics are disclosed after Friday close -> available_at = dt
            ev_id = f"pledge:{sym}:{dt}"
            if ev_id in seen_ev:
                continue
            seen_ev.add(ev_id)
            sev = "critical" if ratio >= 50.0 else "high"
            meta = {
                "pledge_ratio_pct": round(ratio, 2),
                "pledge_deal_num": _f(r.get("PLEDGE_DEAL_NUM")),
                "pledge_market_cap": _f(r.get("PLEDGE_MARKET_CAP")),
            }
            event_rows.append(
                (
                    ev_id,
                    sym,
                    "high_pledge",
                    dt,
                    dt,
                    "official_release",
                    f"高比例股权质押({ratio:.1f}%)",
                    "negative",
                    sev,
                    json.dumps(meta, ensure_ascii=False),
                    "eastmoney_csdc_pledge",
                )
            )
            pledge_count += 1
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        log.warning("pledge_event_sync_failed err=%s", exc)

    # 2. Restricted share unlocks (`RPT_LIFT_STAGE`)
    try:
        raw_unlock = fetch_eastmoney_report_pages(
            "RPT_LIFT_STAGE",
            filter_expr=f"(FREE_DATE>='{unlock_start_date}')",
            page_size=500,
            polite_delay=polite_delay,
            columns="SECUCODE,SECURITY_CODE,FREE_DATE,FREE_SHARES,LIFT_MARKET_CAP,FREE_SHARES_TYPE,BATCH_HOLDER_NUM",
        )
        seen_u: set[str] = set()
        for r in raw_unlock:
            cand = str(r.get("SECUCODE") or r.get("SECURITY_CODE") or "").strip()
            if not cand:
                continue
            try:
                sym = normalize_canonical_symbol(cand)
            except ValueError:
                continue
            if valid_symbols is not None and sym not in valid_symbols:
                continue
            fdt = _iso_date(r.get("FREE_DATE"))
            if not fdt:
                continue
            # Restricted share unlock schedule is publicly known at least 3 trading days ahead (conservative: min(fdt, ref_today))
            if fdt > ref_today:
                continue
            ev_id = f"unlock:{sym}:{fdt}"
            if ev_id in seen_u:
                continue
            seen_u.add(ev_id)
            lcap = _f(r.get("LIFT_MARKET_CAP"))
            sev = "high" if (lcap is not None and lcap >= 1e9) else "medium"
            meta = {
                "free_shares": _f(r.get("FREE_SHARES")),
                "lift_market_cap": lcap,
                "free_shares_type": str(r.get("FREE_SHARES_TYPE") or ""),
                "batch_holder_num": _f(r.get("BATCH_HOLDER_NUM")),
            }
            event_rows.append(
                (
                    ev_id,
                    sym,
                    "unlock",
                    fdt,
                    fdt,
                    "official_release",
                    f"限售股解禁({r.get('FREE_SHARES_TYPE') or '解禁'!s})",
                    "negative",
                    sev,
                    json.dumps(meta, ensure_ascii=False),
                    "eastmoney_lift_stage",
                )
            )
            unlock_count += 1
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        log.warning("unlock_event_sync_failed err=%s", exc)

    if event_rows:
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            upsert_many(conn, "event_timeline_pit", EVENT_COLS, event_rows)
            refresh_data_catalog_stats(conn, tables=["event_timeline_pit"])

    return {
        "pledge_events": pledge_count,
        "unlock_events": unlock_count,
        "total_events_written": len(event_rows),
    }


def evaluate_stock_veto_series(
    bars_df: pd.DataFrame,
    *,
    symbol: str,
    events_df: pd.DataFrame | None = None,
    fin_df: pd.DataFrame | None = None,
    pledge_max_age_days: int = 21,
    min_amount_modern: float = 10_000_000.0,
    min_amount_legacy: float = 3_000_000.0,
    as_of: str | None = None,
) -> pd.DataFrame:
    """Compute strictly PIT daily Hard Veto flags for a single stock.

    Every single feature at day `t` uses ONLY data with `available_at <= t` (and `<= as_of` if set).
    """
    if bars_df.empty:
        return pd.DataFrame(columns=VETO_COLS)

    df = bars_df.sort_values("trade_date").reset_index(drop=True)
    if as_of is not None:
        df = df[df["trade_date"].astype(str) <= str(as_of)].reset_index(drop=True)
    if df.empty:
        return pd.DataFrame(columns=VETO_COLS)

    n = len(df)
    dates = df["trade_date"].astype(str).to_numpy()
    raw_close = pd.to_numeric(df["close"], errors="coerce").to_numpy(dtype=np.float64)
    raw_high = pd.to_numeric(df["high"], errors="coerce").to_numpy(dtype=np.float64)
    raw_low = pd.to_numeric(df["low"], errors="coerce").to_numpy(dtype=np.float64)
    c_qfq = (
        pd.to_numeric(df["close_qfq"], errors="coerce").to_numpy(dtype=np.float64)
        if "close_qfq" in df.columns
        else raw_close
    )
    amount = pd.to_numeric(df["amount"], errors="coerce").to_numpy(dtype=np.float64)
    pct_chg = pd.to_numeric(df["pct_chg"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    is_st_arr = (
        pd.to_numeric(df["is_st"], errors="coerce").fillna(0).to_numpy(dtype=np.int64)
        if "is_st" in df.columns
        else np.zeros(n, dtype=np.int64)
    )

    # 1. FACE_VALUE_DELIST_RISK (strictly raw unadjusted close!)
    c_s = pd.Series(raw_close)
    max_5d = c_s.rolling(5, min_periods=5).max().to_numpy()
    below_105_cnt20 = (c_s < 1.05).rolling(20, min_periods=10).sum().to_numpy()
    rule_face_val = (
        (np.isfinite(raw_close) & (raw_close < 1.00))
        | (np.isfinite(max_5d) & (max_5d < 1.10))
        | (np.isfinite(below_105_cnt20) & (below_105_cnt20 >= 10.0))
    )

    # 2. LIQUIDITY_DROUGHT (trailing 20d avg amount < floor, OR >=3 consecutive one-word limit-downs)
    amt_s = pd.Series(amount)
    avg_amt_20 = amt_s.rolling(20, min_periods=5).mean().to_numpy()
    amt_floor = np.where(dates >= "2015-01-01", min_amount_modern, min_amount_legacy)
    one_word_down = (
        np.isfinite(raw_high)
        & np.isfinite(raw_low)
        & (np.abs(raw_high - raw_low) <= 1e-6)
        & (pct_chg <= -4.5)
    )
    consec_down_3 = (
        pd.Series(one_word_down.astype(np.int64)).rolling(3, min_periods=3).sum().to_numpy() >= 3
    )
    rule_liquidity = (np.isfinite(avg_amt_20) & (avg_amt_20 < amt_floor)) | consec_down_3

    # Trailing 60d drawdown on QFQ close for pledge liquidation trigger
    q_s = pd.Series(c_qfq)
    peak_60 = q_s.rolling(60, min_periods=20).max().to_numpy()
    dd_60 = (
        np.divide(c_qfq, peak_60, out=np.ones(n), where=(np.isfinite(peak_60) & (peak_60 > 0)))
        - 1.0
    )

    # Prepare PIT financial negative-earnings timeline (latest available_at <= trade_date)
    neg_fin_active = np.zeros(n, dtype=bool)
    if fin_df is not None and not fin_df.empty:
        fsub = fin_df.copy()
        if as_of is not None:
            fsub = fsub[fsub["available_at"].astype(str) <= str(as_of)]
        fsub = fsub[fsub["report_type"] == "profit"].dropna(subset=["net_profit"])
        if not fsub.empty:
            fsub = fsub.sort_values(["available_at", "business_date"])
            f_avail = fsub["available_at"].astype(str).to_numpy()
            f_np = pd.to_numeric(fsub["net_profit"], errors="coerce").to_numpy(dtype=np.float64)
            idx = np.searchsorted(f_avail, dates, side="right") - 1
            valid = idx >= 0
            neg_fin_active[valid] = f_np[idx[valid]] < 0.0

    # Prepare PIT risk events timeline (`investigation`/`fraud`/`delist_warning`, `high_pledge`, `non_standard_audit`)
    rule_invest = np.zeros(n, dtype=bool)
    rule_pledge = np.zeros(n, dtype=bool)
    rule_audit = np.zeros(n, dtype=bool)

    if events_df is not None and not events_df.empty:
        esub = events_df.copy()
        if as_of is not None:
            esub = esub[esub["available_at"].astype(str) <= str(as_of)]
        sort_cols = (
            ["available_at", "business_date"]
            if "business_date" in esub.columns
            else ["available_at"]
        )
        esub = esub.sort_values(sort_cols)
        date_objs = [date.fromisoformat(d) for d in dates]

        # 2a. Investigation / fraud / delist_warning active for 365 days from available_at
        inv_ev = esub[
            esub["event_type"].isin(["investigation", "fraud", "delist_warning", "punishment"])
        ]
        for _, er in inv_ev.iterrows():
            av = _iso_date(er.get("available_at"))
            if not av:
                continue
            av_end = (date.fromisoformat(av) + timedelta(days=365)).isoformat()
            rule_invest |= (dates >= av) & (dates <= av_end)

        # 3. High pledge: forward-fill latest weekly CSDC snapshot up to `pledge_max_age_days` (default 21d)
        #    so stocks whose pledge ratio drops below 35% clear promptly once absent from weekly CSDC releases.
        pl_ev = esub[esub["event_type"] == "high_pledge"]
        if not pl_ev.empty:
            pl_avail: list[str] = []
            pl_ratio: list[float] = []
            for _, er in pl_ev.iterrows():
                av = _iso_date(er.get("available_at"))
                if not av:
                    continue
                meta = {}
                if er.get("metadata_json"):
                    try:
                        meta = json.loads(str(er["metadata_json"]))
                    except (ValueError, TypeError):
                        meta = {}
                rat = _f(meta.get("pledge_ratio_pct"))
                if rat is not None:
                    pl_avail.append(av)
                    pl_ratio.append(rat)
            if pl_avail:
                pl_avail_arr = np.array(pl_avail, dtype=object)
                pl_ratio_arr = np.array(pl_ratio, dtype=np.float64)
                pidx = np.searchsorted(pl_avail_arr, dates, side="right") - 1
                for i in range(n):
                    j = int(pidx[i])
                    if j < 0:
                        continue
                    age_days = (date_objs[i] - date.fromisoformat(str(pl_avail_arr[j]))).days
                    if age_days > pledge_max_age_days:
                        continue
                    rat = pl_ratio_arr[j]
                    if rat >= 50.0 or (rat >= 35.0 and dd_60[i] <= -0.30):
                        rule_pledge[i] = True

        # 4. Non-standard audit opinion active for 400 days from available_at (or cleared by clean_audit)
        aud_ev = esub[esub["event_type"].isin(["non_standard_audit", "clean_audit"])]
        if not aud_ev.empty:
            aud_avail = aud_ev["available_at"].astype(str).to_numpy()
            aud_types = aud_ev["event_type"].astype(str).to_numpy()
            aidx = np.searchsorted(aud_avail, dates, side="right") - 1
            for i in range(n):
                j = int(aidx[i])
                if j >= 0 and aud_types[j] == "non_standard_audit":
                    age_days = (date_objs[i] - date.fromisoformat(str(aud_avail[j]))).days
                    if age_days <= 400:
                        rule_audit[i] = True

    # Combine historical ST + negative PIT earnings into INVESTIGATION_OR_DELIST_WARNING
    rule_invest = rule_invest | ((is_st_arr == 1) & neg_fin_active)

    rows: list[dict[str, Any]] = []
    for i in range(n):
        reasons: list[str] = []
        if rule_face_val[i]:
            reasons.append("FACE_VALUE_DELIST_RISK")
        if rule_invest[i]:
            reasons.append("INVESTIGATION_OR_DELIST_WARNING")
        if rule_pledge[i]:
            reasons.append("HIGH_PLEDGE_LIQUIDATION_RISK")
        if rule_audit[i]:
            reasons.append("NON_STANDARD_AUDIT_OPINION")
        if rule_liquidity[i]:
            reasons.append("LIQUIDITY_DROUGHT")
        is_v = 1 if reasons else 0
        rows.append(
            {
                "symbol": symbol,
                "trade_date": str(dates[i]),
                "available_at": str(dates[i]),
                "pit_basis": "derived_reference",
                "is_vetoed": is_v,
                "veto_reasons_json": json.dumps(reasons, ensure_ascii=False),
                "source": "hard_veto_gate_v2",
            }
        )
    return pd.DataFrame(rows)


def verify_veto_pit_invariance(
    bars_df: pd.DataFrame,
    *,
    symbol: str,
    cutoff_dates: Sequence[str],
    events_df: pd.DataFrame | None = None,
    fin_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """PIT truncation invariance gate: full-history vs truncated-at-T veto flags must match 100%."""
    full_df = evaluate_stock_veto_series(bars_df, symbol=symbol, events_df=events_df, fin_df=fin_df)
    mismatches: list[dict[str, Any]] = []
    checked = 0
    for cut in cutoff_dates:
        trunc_bars = bars_df[bars_df["trade_date"].astype(str) <= cut].copy()
        trunc_ev = (
            events_df[events_df["available_at"].astype(str) <= cut].copy()
            if (events_df is not None and not events_df.empty)
            else None
        )
        trunc_fin = (
            fin_df[fin_df["available_at"].astype(str) <= cut].copy()
            if (fin_df is not None and not fin_df.empty)
            else None
        )
        trunc_df = evaluate_stock_veto_series(
            trunc_bars, symbol=symbol, events_df=trunc_ev, fin_df=trunc_fin, as_of=cut
        )
        ref_df = full_df[full_df["trade_date"] <= cut].reset_index(drop=True)
        trunc_df = trunc_df.reset_index(drop=True)
        checked += len(ref_df)
        if len(ref_df) != len(trunc_df):
            mismatches.append(
                {"cutoff": cut, "reason": f"len_mismatch:{len(ref_df)}!={len(trunc_df)}"}
            )
            continue
        diff_mask = (ref_df["is_vetoed"] != trunc_df["is_vetoed"]) | (
            ref_df["veto_reasons_json"] != trunc_df["veto_reasons_json"]
        )
        if diff_mask.any():
            bad_dates = ref_df.loc[diff_mask, "trade_date"].tolist()[:5]
            mismatches.append({"cutoff": cut, "bad_dates": bad_dates})

    return {
        "symbol": symbol,
        "cutoffs_tested": list(cutoff_dates),
        "rows_compared": checked,
        "passed": len(mismatches) == 0,
        "mismatches": mismatches,
    }


_VETO_WORKER_DB: Path | None = None


def _init_veto_worker(db_str: str) -> None:
    global _VETO_WORKER_DB
    _VETO_WORKER_DB = Path(db_str)


def _compute_veto_shard(symbols: list[str]) -> tuple[list[tuple[Any, ...]], dict[str, int]]:
    assert _VETO_WORKER_DB is not None
    db_path = _VETO_WORKER_DB
    placeholders = ",".join(["?"] * len(symbols))
    with connect_research(db_path=db_path, readonly=True) as conn:
        ev_df = pd.read_sql_query(
            f"""
            SELECT symbol, event_type, business_date, available_at, metadata_json
            FROM event_timeline_pit
            WHERE symbol IN ({placeholders})
              AND event_type IN ('investigation', 'fraud', 'delist_warning', 'punishment', 'high_pledge', 'non_standard_audit', 'clean_audit')
            ORDER BY available_at ASC
            """,
            conn,
            params=symbols,
        )
        fin_df = pd.read_sql_query(
            f"""
            SELECT symbol, business_date, available_at, report_type, net_profit
            FROM financial_records_pit
            WHERE symbol IN ({placeholders}) AND report_type = 'profit' AND net_profit IS NOT NULL
            ORDER BY available_at ASC
            """,
            conn,
            params=symbols,
        )

    ev_by_sym = {s: g for s, g in ev_df.groupby("symbol")} if not ev_df.empty else {}
    fin_by_sym = {s: g for s, g in fin_df.groupby("symbol")} if not fin_df.empty else {}

    out_rows: list[tuple[Any, ...]] = []
    rule_counts: dict[str, int] = {r: 0 for r in HARD_VETO_RULES}
    rule_counts["vetoed_rows"] = 0
    rule_counts["latest_rows"] = 0

    for sym in symbols:
        bars = read_stock_bars(sym, db_path=db_path)
        if bars.empty:
            continue
        vdf = evaluate_stock_veto_series(
            bars,
            symbol=sym,
            events_df=ev_by_sym.get(sym),
            fin_df=fin_by_sym.get(sym),
        )
        if vdf.empty:
            continue
        # Persist ALL veto-triggered historical rows + the latest trade_date row for every stock
        last_idx = len(vdf) - 1
        keep_mask = (vdf["is_vetoed"] == 1) | (vdf.index == last_idx)
        sub = vdf.loc[keep_mask]
        rule_counts["latest_rows"] += 1
        for _, r in sub.iterrows():
            if int(r["is_vetoed"]) == 1:
                rule_counts["vetoed_rows"] += 1
                for rr in json.loads(str(r["veto_reasons_json"])):
                    if rr in rule_counts:
                        rule_counts[rr] += 1
            out_rows.append(
                (
                    str(r["symbol"]),
                    str(r["trade_date"]),
                    str(r["available_at"]),
                    str(r["pit_basis"]),
                    int(r["is_vetoed"]),
                    str(r["veto_reasons_json"]),
                    str(r["source"]),
                )
            )
    return out_rows, rule_counts


def run_full_market_veto_gate(
    *,
    symbols: list[str] | None = None,
    workers: int = 8,
    sync_risk_events: bool = True,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
) -> dict[str, Any]:
    """Compute and persist full-market strictly PIT `veto_flags_daily` across all listed A-shares."""
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)
    run_id = f"m3_veto_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()

    risk_sync_res = (
        sync_pledge_and_unlock_risk_events(db_path=db_path, lake_root=lake_root)
        if sync_risk_events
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
    shard_size = max(1, min(200, math.ceil(len(symbols) / max(1, n_workers * 2))))
    shards = [symbols[i : i + shard_size] for i in range(0, len(symbols), shard_size)]

    all_rows: list[tuple[Any, ...]] = []
    agg_counts: dict[str, int] = {r: 0 for r in HARD_VETO_RULES}
    agg_counts["vetoed_rows"] = 0
    agg_counts["latest_rows"] = 0

    if n_workers == 1 or len(shards) <= 1:
        _init_veto_worker(str(db_path))
        for sh in shards:
            rows, cnts = _compute_veto_shard(sh)
            all_rows.extend(rows)
            for k, v in cnts.items():
                agg_counts[k] = agg_counts.get(k, 0) + v
    else:
        with ProcessPoolExecutor(
            max_workers=n_workers,
            initializer=_init_veto_worker,
            initargs=(str(db_path),),
        ) as ex:
            futs = [ex.submit(_compute_veto_shard, sh) for sh in shards]
            for fut in as_completed(futs):
                rows, cnts = fut.result()
                all_rows.extend(rows)
                for k, v in cnts.items():
                    agg_counts[k] = agg_counts.get(k, 0) + v

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        if is_full_run:
            conn.execute("DELETE FROM veto_flags_daily")
        else:
            for i in range(0, len(symbols), 900):
                chunk = symbols[i : i + 900]
                ph = ",".join(["?"] * len(chunk))
                conn.execute(f"DELETE FROM veto_flags_daily WHERE symbol IN ({ph})", chunk)
        written = upsert_many(conn, "veto_flags_daily", VETO_COLS, all_rows)
        latest_vetoed_syms = int(conn.execute("""
                SELECT COUNT(*) FROM (
                    SELECT symbol, MAX(trade_date) AS mx FROM veto_flags_daily GROUP BY symbol
                ) l
                JOIN veto_flags_daily v ON v.symbol = l.symbol AND v.trade_date = l.mx
                WHERE v.is_vetoed = 1
                """).fetchone()[0])
        distinct_syms = int(
            conn.execute("SELECT COUNT(DISTINCT symbol) FROM veto_flags_daily").fetchone()[0]
        )
        max_dt = conn.execute("SELECT MAX(trade_date) FROM veto_flags_daily").fetchone()[0]

        summary = {
            "run_id": run_id,
            "status": "succeeded",
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "risk_events_sync": risk_sync_res,
            "symbols_evaluated": len(symbols),
            "symbols_persisted": distinct_syms,
            "rows_written": written,
            "latest_day_vetoed_stocks": latest_vetoed_syms,
            "rule_hit_counts": agg_counts,
            "max_trade_date": max_dt,
        }
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v2_1_5_hard_veto_gate",
            mode="backfill",
            status="succeeded",
            started_at=started_at,
            finished_at=utc_now_iso(),
            rows_written=written,
            detail=summary,
        )
        update_watermark(
            conn,
            "veto_flags_daily:full_market",
            max_dt,
            written,
            "ok",
            f"symbols={distinct_syms} latest_vetoed={latest_vetoed_syms}",
        )
        refresh_data_catalog_stats(conn, tables=["veto_flags_daily", "event_timeline_pit"])

    return summary


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--skip-risk-events-sync", action="store_true")
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args(argv)

    summary = run_full_market_veto_gate(
        workers=args.workers,
        sync_risk_events=not args.skip_risk_events_sync,
    )
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
