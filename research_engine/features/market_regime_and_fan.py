"""Strictly PIT V3 multi-broad-index hysteresis market regime, electric-fan speed, bubble thermometer & style seesaw.

V3-B.1 upgrades over V2:
- Replaces single-index binary step `trend_score` (0->20->0 jitter) with a continuous multi-broad-index
  composite across HS300 (`000300.SH`), CSI500 (`000905.SH`), CSI1000 (`000852.SH`), and ChiNext (`399006.SZ`),
  gracefully re-weighting early years before ChiNext launch or synthetic single-index test fixtures.
- Combines multi-index trend structure, full-market breadth (`pct_above_ma20`/`pct_above_ma60`/`breadth_up_ratio`),
  money-making effect (`limit_up_count`, `limit_down_count`, consecutive limit-up & broken-board heat),
  and market volume expansion (`amount_5d / amount_20d`).
- Applies strictly causal 3-day EMA smoothing and a strictly causal 3–5 trading-day hysteresis filter
  (zero future-day data) to classify five market soil regimes:
    - `bull_main_wave`    (右侧主升浪)
    - `rebound_rotation`  (结构反弹轮动)
    - `range_chop`        (箱体震荡)
    - `bubble_overheat`   (泡沫过热警戒)
    - `bear_defensive`    (熊市主跌防御)
- Reads real `CN_BOND_10Y` yield from `bond_daily_raw` (falling back to `macro_series_pit`) for true ERP spread.
- Uses DuckDB over Parquet for fast full-market breadth computation when available, with automatic SQLite fallback.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research, lake_write_lock, upsert_many

log = logging.getLogger(__name__)

# Canonical 5-state soil labels and legacy 3-state aliases for full backward compatibility
CANONICAL_REGIMES_V3: tuple[str, ...] = (
    "bull_main_wave",
    "rebound_rotation",
    "range_chop",
    "bubble_overheat",
    "bear_defensive",
)

REGIME_TO_LEGACY_3STATE: dict[str, str] = {
    "bull_main_wave": "bull",
    "rebound_rotation": "range",
    "range_chop": "range",
    "bubble_overheat": "bear",
    "bear_defensive": "bear",
    "bull": "bull",
    "range": "range",
    "bear": "bear",
}

LEGACY_TO_CANONICAL_5STATE: dict[str, str] = {
    "bull": "bull_main_wave",
    "range": "range_chop",
    "bear": "bear_defensive",
    "bull_main_wave": "bull_main_wave",
    "rebound_rotation": "rebound_rotation",
    "range_chop": "range_chop",
    "bubble_overheat": "bubble_overheat",
    "bear_defensive": "bear_defensive",
}

MULTI_INDEX_WEIGHTS: tuple[tuple[str, float], ...] = (
    ("000300.SH", 0.30),
    ("000905.SH", 0.25),
    ("000852.SH", 0.25),
    ("399006.SZ", 0.20),
)


def normalize_regime_5state(label: str | None) -> str:
    """Normalize either V3 5-state or legacy 3-state regime label into canonical 5-state."""
    key = str(label or "range_chop").strip().lower()
    return LEGACY_TO_CANONICAL_5STATE.get(key, "range_chop")


def regime_to_legacy_3state(label: str | None) -> str:
    """Project V3 5-state regime label onto legacy 3-state (`bull`/`range`/`bear`) for compat callers."""
    key = str(label or "range_chop").strip().lower()
    return REGIME_TO_LEGACY_3STATE.get(key, "range")


def is_defensive_regime(label: str | None, bubble_temp: float | None = None) -> bool:
    """Return True when market soil demands defensive Kill-Switch protection."""
    canon = normalize_regime_5state(label)
    if canon in {"bear_defensive", "bubble_overheat"}:
        return True
    return bool(bubble_temp is not None and np.isfinite(bubble_temp) and float(bubble_temp) >= 85.0)


def _smooth_ratio_score(ratio_series: pd.Series, scale: float) -> pd.Series:
    """Map continuous relative distance `(x / ref - 1)` smoothly into [0, 100] via tanh (zero step jitter)."""
    z = (ratio_series.astype(float) / max(scale, 1e-6)).clip(-4.0, 4.0)
    return 50.0 + 50.0 * np.tanh(z)


def _compute_single_index_continuous_trend(
    close: pd.Series,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Return strictly causal (continuous_trend_score_0_100, above_ma20_float, above_ma60_float)."""
    c = close.astype(float)
    ma20 = c.rolling(20, min_periods=10).mean()
    ma60 = c.rolling(60, min_periods=20).mean()
    ma120 = c.rolling(120, min_periods=40).mean()
    ma250 = c.rolling(250, min_periods=60).mean()
    ret20 = c.pct_change(20)
    ret60 = c.pct_change(60)

    s_ma20 = _smooth_ratio_score(c / ma20 - 1.0, scale=0.04)
    s_ma60 = _smooth_ratio_score(c / ma60 - 1.0, scale=0.07)
    s_ma_cross = _smooth_ratio_score(ma20 / ma60 - 1.0, scale=0.05)
    s_ma120 = _smooth_ratio_score(c / ma120 - 1.0, scale=0.10)
    s_ma250 = _smooth_ratio_score(c / ma250 - 1.0, scale=0.14)
    s_ret20 = _smooth_ratio_score(ret20, scale=0.06)
    s_ret60 = _smooth_ratio_score(ret60, scale=0.12)

    score = (
        0.22 * s_ma20.fillna(50.0)
        + 0.22 * s_ma60.fillna(50.0)
        + 0.14 * s_ma_cross.fillna(50.0)
        + 0.14 * s_ma120.fillna(50.0)
        + 0.10 * s_ma250.fillna(50.0)
        + 0.10 * s_ret20.fillna(50.0)
        + 0.08 * s_ret60.fillna(50.0)
    ).clip(0.0, 100.0)
    # Keep NaN where index itself has no price yet so composite re-weights only active indices
    score = score.where(c.notna(), np.nan)
    ab20 = (c > ma20).astype(float).where(ma20.notna(), np.nan)
    ab60 = (c > ma60).astype(float).where(ma60.notna(), np.nan)
    return score, ab20, ab60


def apply_causal_hysteresis_regime(
    raw_states: list[str],
    soil_scores: np.ndarray,
    bubble_temps: np.ndarray,
    *,
    pct_above_ma20: np.ndarray | None = None,
    confirm_days: int = 3,
    exit_bull_confirm_days: int = 4,
    urgent_risk_off_days: int = 2,
) -> list[str]:
    """Strictly causal 3–5 day hysteresis filter eliminating single-day regime whipsaw.

    Guarantees:
    - Output at index `t` depends ONLY on inputs `[0..t]` (100% prefix-causal, zero future leakage).
    - Requires `confirm_days` (default 3) consecutive days in a new raw state before switching,
      `exit_bull_confirm_days` (default 4) to downgrade `bull_main_wave -> range_chop`, and
      `urgent_risk_off_days` (default 2) for urgent risk-off (`bubble_overheat` or deep crash
      `bear_defensive` with `soil_score <= 28`) or strong breadth-thrust entry into `rebound_rotation`
      (`pct_above_ma20 >= 0.58`).
    """
    n = len(raw_states)
    if n == 0:
        return []
    out: list[str] = [raw_states[0]]
    current = raw_states[0]
    pending_state: str | None = None
    pending_streak = 0

    for i in range(1, n):
        cand = raw_states[i]
        score = float(soil_scores[i]) if np.isfinite(soil_scores[i]) else 50.0
        bub = float(bubble_temps[i]) if np.isfinite(bubble_temps[i]) else 50.0
        b20 = (
            float(pct_above_ma20[i])
            if pct_above_ma20 is not None and np.isfinite(pct_above_ma20[i])
            else 0.5
        )

        if cand == current:
            pending_state = None
            pending_streak = 0
            out.append(current)
            continue

        if cand == pending_state:
            pending_streak += 1
        else:
            pending_state = cand
            pending_streak = 1

        # Determine causal confirmation window (3–5 days standard, 2 days for acute crash/overheat or strong breadth thrust)
        if (
            (cand == "bubble_overheat" and bub >= 86.0)
            or (cand == "bear_defensive" and score <= 28.0)
            or (cand == "rebound_rotation" and b20 >= 0.58)
        ):
            needed = urgent_risk_off_days
        elif (current == "bull_main_wave" and cand == "range_chop") or (
            current == "bear_defensive" and cand == "bull_main_wave"
        ):
            needed = max(confirm_days, exit_bull_confirm_days)
        else:
            needed = confirm_days

        if pending_streak >= needed:
            current = cand
            pending_state = None
            pending_streak = 0
        out.append(current)

    return out


def _compute_breadth_duckdb(lake_dir: Path, dates: list[str]) -> pd.DataFrame | None:
    """Fast 8-core DuckDB full-market breadth, money-making effect & volume expansion over Parquet."""
    bars_pq = lake_dir / "bronze" / "bars_daily_raw.parquet"
    adj_pq = lake_dir / "bronze" / "adjustment_factors.parquet"
    if not (
        bars_pq.is_file() and adj_pq.is_file() and importlib.util.find_spec("duckdb") is not None
    ):
        return None

    import duckdb

    con = duckdb.connect(":memory:")
    try:
        con.execute("PRAGMA threads=8;")
        query = f"""
        WITH factor_bounds AS (
            SELECT symbol,
                   arg_min(cum_factor, trade_date) AS first_cf,
                   arg_max(cum_factor, trade_date) AS last_cf
            FROM read_parquet('{adj_pq.as_posix()}')
            GROUP BY symbol
        ),
        stock_px AS (
            SELECT
                b.symbol,
                b.trade_date,
                b.close * COALESCE(COALESCE(a.cum_factor, f.first_cf) / NULLIF(f.last_cf, 0.0), 1.0) AS close_qfq,
                b.high,
                b.close,
                b.preclose,
                COALESCE(b.amount, 0.0) AS amount,
                b.pct_chg,
                b.pe_ttm,
                COALESCE(b.is_st, 0) AS is_st
            FROM read_parquet('{bars_pq.as_posix()}') b
            ASOF LEFT JOIN read_parquet('{adj_pq.as_posix()}') a
                ON b.symbol = a.symbol AND b.trade_date >= a.trade_date
            LEFT JOIN factor_bounds f ON b.symbol = f.symbol
            WHERE b.asset_type = 'stock' AND b.close > 0 AND b.volume > 0
        ),
        win AS (
            SELECT
                symbol,
                trade_date,
                close_qfq,
                amount,
                pct_chg,
                pe_ttm,
                is_st,
                CASE WHEN pct_chg >= 9.7 OR (is_st = 1 AND pct_chg >= 4.8) THEN 1 ELSE 0 END AS is_lu,
                CASE WHEN pct_chg <= -9.7 OR (is_st = 1 AND pct_chg <= -4.8) THEN 1 ELSE 0 END AS is_ld,
                CASE WHEN preclose > 0 AND (high / preclose - 1.0) * 100.0 >= (CASE WHEN is_st = 1 THEN 4.8 ELSE 9.7 END)
                          AND NOT (pct_chg >= 9.7 OR (is_st = 1 AND pct_chg >= 4.8))
                     THEN 1 ELSE 0 END AS is_broken_lu,
                AVG(close_qfq) OVER (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS ma20,
                COUNT(close_qfq) OVER (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS cnt20,
                AVG(close_qfq) OVER (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) AS ma60,
                COUNT(close_qfq) OVER (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) AS cnt60,
                LAG(CASE WHEN pct_chg >= 9.7 OR (is_st = 1 AND pct_chg >= 4.8) THEN 1 ELSE 0 END, 1)
                    OVER (PARTITION BY symbol ORDER BY trade_date) AS prev_lu
            FROM stock_px
        )
        SELECT
            trade_date,
            COUNT(*) AS cnt_all,
            SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS cnt_up,
            SUM(CASE WHEN cnt20 >= 20 AND close_qfq > ma20 THEN 1 ELSE 0 END) AS cnt_ab20,
            SUM(CASE WHEN cnt20 >= 20 THEN 1 ELSE 0 END) AS cnt_m20_v,
            SUM(CASE WHEN cnt60 >= 60 AND close_qfq > ma60 THEN 1 ELSE 0 END) AS cnt_ab60,
            SUM(CASE WHEN cnt60 >= 60 THEN 1 ELSE 0 END) AS cnt_m60_v,
            SUM(is_lu) AS limit_up_count,
            SUM(is_ld) AS limit_down_count,
            SUM(CASE WHEN is_lu = 1 AND prev_lu = 1 THEN 1 ELSE 0 END) AS consec_limit_up_count,
            SUM(is_broken_lu) AS broken_limit_up_count,
            SUM(amount) AS total_market_amount,
            MEDIAN(CASE WHEN pe_ttm > 0 AND pe_ttm < 300 THEN pe_ttm ELSE NULL END) AS median_pe
        FROM win
        GROUP BY trade_date
        ORDER BY trade_date ASC
        """
        bdf = con.execute(query).df()
        if bdf.empty:
            return None
        bdf = bdf.set_index("trade_date").reindex(dates)
        out = pd.DataFrame(index=dates)
        cnt_all = bdf["cnt_all"].fillna(0).to_numpy(dtype=np.float64)
        out["breadth_up_ratio"] = np.divide(
            bdf["cnt_up"].fillna(0).to_numpy(dtype=np.float64),
            cnt_all,
            out=np.full(len(dates), np.nan),
            where=cnt_all > 0,
        )
        m20_v = bdf["cnt_m20_v"].fillna(0).to_numpy(dtype=np.float64)
        out["pct_above_ma20"] = np.divide(
            bdf["cnt_ab20"].fillna(0).to_numpy(dtype=np.float64),
            m20_v,
            out=np.full(len(dates), np.nan),
            where=m20_v > 0,
        )
        m60_v = bdf["cnt_m60_v"].fillna(0).to_numpy(dtype=np.float64)
        out["pct_above_ma60"] = np.divide(
            bdf["cnt_ab60"].fillna(0).to_numpy(dtype=np.float64),
            m60_v,
            out=np.full(len(dates), np.nan),
            where=m60_v > 0,
        )
        out["limit_up_count"] = bdf["limit_up_count"].fillna(0).astype(int)
        out["limit_down_count"] = bdf["limit_down_count"].fillna(0).astype(int)
        out["consec_limit_up_count"] = bdf["consec_limit_up_count"].fillna(0).astype(int)
        out["broken_limit_up_count"] = bdf["broken_limit_up_count"].fillna(0).astype(int)
        out["total_market_amount"] = bdf["total_market_amount"].fillna(0.0).astype(float)
        out["median_pe"] = bdf["median_pe"].astype(float)
        return out
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
    ) as exc:  # pragma: no cover - graceful fallback to SQLite
        log.warning("market_regime_duckdb_breadth_fallback error=%s", exc)
        return None
    finally:
        con.close()


def _compute_breadth_sqlite(db_path: Path, dates: list[str], all_syms: list[str]) -> pd.DataFrame:
    """Memory-bounded SQLite fallback for isolated unit tests and lakes without Parquet."""
    date_to_pos = {d: i for i, d in enumerate(dates)}
    nd = len(dates)
    cnt_all = np.zeros(nd, dtype=np.int64)
    cnt_up = np.zeros(nd, dtype=np.int64)
    cnt_m20_v = np.zeros(nd, dtype=np.int64)
    cnt_ab20 = np.zeros(nd, dtype=np.int64)
    cnt_m60_v = np.zeros(nd, dtype=np.int64)
    cnt_ab60 = np.zeros(nd, dtype=np.int64)
    lu_cnt = np.zeros(nd, dtype=np.int64)
    ld_cnt = np.zeros(nd, dtype=np.int64)
    consec_lu_cnt = np.zeros(nd, dtype=np.int64)
    broken_lu_cnt = np.zeros(nd, dtype=np.int64)
    tot_amt = np.zeros(nd, dtype=np.float64)
    pe_buckets: list[list[float]] = [[] for _ in range(nd)]

    with connect_research(db_path=db_path, readonly=True) as conn:
        for s_idx, sym in enumerate(all_syms):
            rows = conn.execute(
                """
                SELECT trade_date, close_qfq, high, preclose, amount, pct_chg, pe_ttm, is_st
                FROM stock_daily_bars
                WHERE symbol = ?
                ORDER BY trade_date ASC
                """,
                (sym,),
            ).fetchall()
            m = len(rows)
            if m < 5:
                continue
            c = np.array([float(r[1] or 0.0) for r in rows], dtype=np.float64)
            hi = np.array([float(r[2] or 0.0) for r in rows], dtype=np.float64)
            pre = np.array([float(r[3] or 0.0) for r in rows], dtype=np.float64)
            amt = np.array([float(r[4] or 0.0) for r in rows], dtype=np.float64)
            pct = np.array(
                [float(r[5]) if r[5] is not None else np.nan for r in rows], dtype=np.float64
            )
            is_st = np.array([int(r[7] or 0) for r in rows], dtype=np.int8)
            cs = np.cumsum(c)
            m20 = np.full(m, np.nan)
            if m >= 20:
                m20[19:] = (cs[19:] - np.r_[0.0, cs[:-20]]) / 20.0
            m60 = np.full(m, np.nan)
            if m >= 60:
                m60[59:] = (cs[59:] - np.r_[0.0, cs[:-60]]) / 60.0
            keep_pe = (len(all_syms) <= 200) or (s_idx % 5 == 0)
            prev_is_lu = False
            for j, r in enumerate(rows):
                pos = date_to_pos.get(r[0])
                pj = pct[j]
                lim_th = 4.8 if is_st[j] == 1 else 9.7
                is_lu_now = bool(np.isfinite(pj) and pj >= lim_th)
                is_ld_now = bool(np.isfinite(pj) and pj <= -lim_th)
                hit_high_lu = bool(pre[j] > 0 and ((hi[j] / pre[j] - 1.0) * 100.0 >= lim_th))
                if pos is not None:
                    cnt_all[pos] += 1
                    tot_amt[pos] += max(0.0, amt[j])
                    if np.isfinite(pj):
                        if pj > 0:
                            cnt_up[pos] += 1
                        if is_lu_now:
                            lu_cnt[pos] += 1
                            if prev_is_lu:
                                consec_lu_cnt[pos] += 1
                        elif is_ld_now:
                            ld_cnt[pos] += 1
                        if hit_high_lu and not is_lu_now:
                            broken_lu_cnt[pos] += 1
                    if np.isfinite(m20[j]):
                        cnt_m20_v[pos] += 1
                        if c[j] > m20[j]:
                            cnt_ab20[pos] += 1
                    if np.isfinite(m60[j]):
                        cnt_m60_v[pos] += 1
                        if c[j] > m60[j]:
                            cnt_ab60[pos] += 1
                    if keep_pe and r[6] is not None:
                        pev = float(r[6])
                        if 0 < pev < 300:
                            pe_buckets[pos].append(pev)
                prev_is_lu = is_lu_now

    out = pd.DataFrame(index=dates)
    out["breadth_up_ratio"] = np.divide(cnt_up, cnt_all, out=np.full(nd, np.nan), where=cnt_all > 0)
    out["pct_above_ma20"] = np.divide(
        cnt_ab20, cnt_m20_v, out=np.full(nd, np.nan), where=cnt_m20_v > 0
    )
    out["pct_above_ma60"] = np.divide(
        cnt_ab60, cnt_m60_v, out=np.full(nd, np.nan), where=cnt_m60_v > 0
    )
    out["limit_up_count"] = lu_cnt
    out["limit_down_count"] = ld_cnt
    out["consec_limit_up_count"] = consec_lu_cnt
    out["broken_limit_up_count"] = broken_lu_cnt
    out["total_market_amount"] = tot_amt
    out["median_pe"] = [float(np.median(b)) if b else np.nan for b in pe_buckets]
    return out


def compute_and_store_market_regime(
    db_path: Path = DB_PATH,
    *,
    export_parquet: bool = False,
    confirm_days: int = 3,
) -> pd.DataFrame:
    """Compute strictly prefix-causal V3 multi-broad-index hysteresis market regime & store into SQLite/Parquet."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        idx_df = pd.read_sql_query(
            "SELECT symbol, name, kind, trade_date, close, volume, amount, pct_chg FROM index_daily_bars ORDER BY trade_date ASC",
            conn,
        )
        # Prefer real bond_daily_raw CN_BOND_10Y when available, fallback to macro_series_pit
        bond_df = pd.DataFrame()
        try:
            bond_df = pd.read_sql_query(
                "SELECT trade_date AS available_at, COALESCE(ytm, close) AS value FROM bond_daily_raw WHERE symbol = 'CN_BOND_10Y' AND COALESCE(ytm, close) IS NOT NULL ORDER BY trade_date ASC",
                conn,
            )
        except (sqlite3.Error, ValueError, KeyError):
            bond_df = pd.DataFrame()
        if bond_df.empty:
            try:
                bond_df = pd.read_sql_query(
                    "SELECT available_at, value FROM macro_series_pit WHERE series_id = 'CN_BOND_10Y' ORDER BY available_at ASC",
                    conn,
                )
            except (sqlite3.Error, ValueError, KeyError):
                bond_df = pd.DataFrame()
        all_syms = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT symbol FROM stock_daily_bars ORDER BY symbol"
            ).fetchall()
        ]

    def _series(sym: str) -> pd.Series:
        sub = idx_df[idx_df["symbol"] == sym]
        if sub.empty:
            return pd.Series(dtype=float)
        return (
            sub.drop_duplicates("trade_date", keep="last")
            .set_index("trade_date")["close"]
            .sort_index()
        )

    hs300 = _series("000300.SH")
    zz500 = _series("000905.SH")
    zz1000 = _series("000852.SH")
    cyb = _series("399006.SZ")
    sh = _series("000001.SH")
    div_etf = _series("510880.SH")

    base = hs300 if len(hs300) >= 20 else (sh if len(sh) >= 20 else zz500)
    if base.empty:
        log.warning("market_regime_empty_benchmarks db_path=%s", db_path)
        return pd.DataFrame()

    dates = base.index.tolist()
    df = pd.DataFrame(index=dates)
    df["base_close"] = base
    df["hs300_close"] = hs300.reindex(dates)
    df["zz500_close"] = zz500.reindex(dates)
    df["zz1000_close"] = zz1000.reindex(dates)
    df["cyb_close"] = cyb.reindex(dates)
    df["sh_close"] = sh.reindex(dates)
    df["div_close"] = div_etf.reindex(dates)

    # Layer 1: Continuous multi-broad-index trend structure (HS300 + CSI500 + CSI1000 + ChiNext)
    idx_series_map = {
        "000300.SH": df["hs300_close"],
        "000905.SH": df["zz500_close"],
        "000852.SH": df["zz1000_close"],
        "399006.SZ": df["cyb_close"],
    }
    weighted_trend_num = pd.Series(0.0, index=dates)
    weighted_trend_den = pd.Series(0.0, index=dates)
    ab20_num = pd.Series(0.0, index=dates)
    ab20_den = pd.Series(0.0, index=dates)
    ab60_num = pd.Series(0.0, index=dates)
    ab60_den = pd.Series(0.0, index=dates)
    per_idx_scores: dict[str, pd.Series] = {}

    for sym, w in MULTI_INDEX_WEIGHTS:
        ser = idx_series_map[sym]
        if ser.notna().sum() >= 10:
            sc, ab20, ab60 = _compute_single_index_continuous_trend(ser)
            per_idx_scores[sym] = sc
            valid_sc = sc.notna()
            weighted_trend_num = weighted_trend_num + sc.fillna(0.0) * w
            weighted_trend_den = weighted_trend_den + valid_sc.astype(float) * w
            ab20_num = ab20_num + ab20.fillna(0.0) * w
            ab20_den = ab20_den + ab20.notna().astype(float) * w
            ab60_num = ab60_num + ab60.fillna(0.0) * w
            ab60_den = ab60_den + ab60.notna().astype(float) * w

    # Fallback to base_close if none of the 4 canonical symbols were populated
    if float(weighted_trend_den.max()) <= 0.0:
        sc, ab20, ab60 = _compute_single_index_continuous_trend(df["base_close"])
        multi_idx_trend_raw = sc.fillna(50.0)
        multi_idx_ab20 = ab20.fillna(0.5)
        multi_idx_ab60 = ab60.fillna(0.5)
    else:
        multi_idx_trend_raw = (weighted_trend_num / weighted_trend_den.replace(0.0, np.nan)).fillna(
            50.0
        )
        multi_idx_ab20 = (ab20_num / ab20_den.replace(0.0, np.nan)).fillna(0.5)
        multi_idx_ab60 = (ab60_num / ab60_den.replace(0.0, np.nan)).fillna(0.5)

    # Layer 2 & 3: Full-market breadth, money-making effect & volume expansion
    lake_dir = db_path.parent
    breadth_df = _compute_breadth_duckdb(lake_dir, dates)
    if breadth_df is None:
        if all_syms:
            breadth_df = _compute_breadth_sqlite(db_path, dates, all_syms)
        else:
            breadth_df = pd.DataFrame(index=dates)
            for col in (
                "breadth_up_ratio",
                "pct_above_ma20",
                "pct_above_ma60",
                "limit_up_count",
                "limit_down_count",
                "consec_limit_up_count",
                "broken_limit_up_count",
                "total_market_amount",
                "median_pe",
            ):
                breadth_df[col] = np.nan

    for col in breadth_df.columns:
        df[col] = breadth_df[col]

    # Volume expansion ratio (5d vs 20d market turnover) — strictly causal
    mkt_amt = df["total_market_amount"].replace(0.0, np.nan)
    if mkt_amt.notna().sum() < 20:
        # Fallback to benchmark index amount when stock panel is absent
        hs_amt = (
            idx_df[idx_df["symbol"] == "000300.SH"]
            .drop_duplicates("trade_date", keep="last")
            .set_index("trade_date")["amount"]
            .reindex(dates)
            .replace(0.0, np.nan)
        )
        mkt_amt = hs_amt
    amt_ma5 = mkt_amt.rolling(5, min_periods=3).mean()
    amt_ma20 = mkt_amt.rolling(20, min_periods=10).mean()
    vol_expansion = (amt_ma5 / amt_ma20.replace(0.0, np.nan)).clip(0.5, 2.5).fillna(1.0)
    vol_exp_score = _smooth_ratio_score(vol_expansion - 1.0, scale=0.25).fillna(50.0)

    # Money-making effect score (0..100, strictly causal): limit-up/down balance + broken-board penalty + consecutive board heat
    lu = df["limit_up_count"].fillna(0.0).astype(float)
    ld = df["limit_down_count"].fillna(0.0).astype(float)
    consec_lu = df["consec_limit_up_count"].fillna(0.0).astype(float)
    broken_lu = df["broken_limit_up_count"].fillna(0.0).astype(float)
    lu_net_ratio = (lu - ld) / (lu + ld + 15.0)  # in (-1, 1), damped on tiny counts
    broken_rate = broken_lu / (lu + broken_lu + 10.0)
    # 3-day causal smoothing of money-making effect so a single volatile session doesn't whipsaw
    money_effect_raw = (
        50.0
        + 38.0 * lu_net_ratio
        + 12.0 * np.tanh(consec_lu / 12.0)
        - 15.0 * (broken_rate - 0.30).clip(0.0, 0.70)
    ).clip(0.0, 100.0)
    money_effect_smooth = money_effect_raw.ewm(span=3, adjust=False).mean()

    # Breadth composite score (0..100, strictly causal)
    b20_s = df["pct_above_ma20"].fillna(multi_idx_ab20).clip(0.0, 1.0)
    b60_s = df["pct_above_ma60"].fillna(multi_idx_ab60).clip(0.0, 1.0)
    b_up_s = df["breadth_up_ratio"].fillna(0.5).clip(0.0, 1.0)
    breadth_score_raw = (0.50 * b20_s + 0.35 * b60_s + 0.15 * b_up_s) * 100.0
    breadth_score_smooth = breadth_score_raw.ewm(span=3, adjust=False).mean()

    # Multi-broad-index trend score smoothed with 3-day causal EMA (eliminates single-day 0->20->0 jitter!)
    multi_idx_trend_smooth = multi_idx_trend_raw.ewm(span=3, adjust=False).mean()

    # Unified V3 Market Soil Score (0..100, strictly causal)
    # 45% multi-broad-index structure + 30% full-market breadth + 15% money-making effect + 10% volume expansion
    soil_score = (
        0.45 * multi_idx_trend_smooth
        + 0.30 * breadth_score_smooth
        + 0.15 * money_effect_smooth
        + 0.10 * vol_exp_score
    ).clip(0.0, 100.0)
    # Expose smooth composite as `trend_score` for full backward compatibility with dashboards & APIs
    df["trend_score"] = soil_score.round(2)
    df["multi_index_trend_score"] = multi_idx_trend_smooth.round(2)
    df["breadth_score"] = breadth_score_smooth.round(2)
    df["money_effect_score"] = money_effect_smooth.round(2)
    df["volume_expansion_ratio"] = vol_expansion.round(3)
    df["broken_board_rate"] = broken_rate.round(3)
    df["multi_idx_ab20"] = multi_idx_ab20.round(3)
    df["multi_idx_ab60"] = multi_idx_ab60.round(3)

    # Electric-Fan Rotation Speed Index (0..100) from 31 SW L1 daily top-5 leadership turnover
    sw = (
        idx_df[idx_df["kind"] == "sw1"]
        .pivot(index="trade_date", columns="symbol", values="pct_chg")
        .sort_index()
    )
    fan_speed = pd.Series(index=dates, dtype=float)
    if len(sw) > 20 and sw.shape[1] >= 10:
        sw_dates = sw.index.tolist()
        top5_sets: list[set[str]] = []
        for dt in sw_dates:
            row = sw.loc[dt].dropna()
            if len(row) >= 5:
                top5_sets.append(set(row.nlargest(5).index.tolist()))
            else:
                top5_sets.append(set())
        daily_turnover = [np.nan] * len(sw_dates)
        for i in range(1, len(sw_dates)):
            if top5_sets[i] and top5_sets[i - 1]:
                overlap = len(top5_sets[i] & top5_sets[i - 1])
                daily_turnover[i] = (1.0 - overlap / 5.0) * 100.0
        fan_s = pd.Series(daily_turnover, index=sw_dates).rolling(10, min_periods=5).mean()
        fan_speed = fan_s.reindex(dates)
    df["fan_rotation_speed"] = fan_speed

    # Style Seesaws (strictly rolling 20d)
    cyb_20 = df["cyb_close"].pct_change(20)
    div_20 = df["div_close"].pct_change(20)
    hs_20 = df["base_close"].pct_change(20)
    z1000_20 = df["zz1000_close"].pct_change(20)
    df["growth_vs_value_20d"] = (cyb_20 - div_20.fillna(hs_20)) * 100.0
    df["large_vs_small_20d"] = (hs_20 - z1000_20) * 100.0

    # ERP Spread = (100 / median_pe) - CN_BOND_10Y (strictly PIT forward-filled from bond_daily_raw)
    if not bond_df.empty:
        bond10 = (
            bond_df.drop_duplicates("available_at", keep="last")
            .set_index("available_at")["value"]
            .sort_index()
        )
        bond10_aligned = (
            bond10.reindex(sorted(set(dates) | set(bond10.index))).ffill().reindex(dates)
        )
    else:
        bond10_aligned = pd.Series(2.8, index=dates)
    ep = np.where(df["median_pe"] > 0, 100.0 / df["median_pe"], np.nan)
    df["erp_spread"] = ep - bond10_aligned
    df["cn_bond_10y"] = bond10_aligned

    # Bubble Thermometer (0..100, strictly expanding historical percentile <= t)
    ret250 = df["base_close"].pct_change(250)
    pe_rank = df["median_pe"].expanding(min_periods=60).rank(pct=True) * 100.0
    ret_rank = ret250.expanding(min_periods=60).rank(pct=True) * 100.0
    breadth_60_pct = b60_s * 100.0
    df["bubble_temp_score"] = (
        0.40 * pe_rank.fillna(50.0) + 0.35 * ret_rank.fillna(50.0) + 0.25 * breadth_60_pct
    ).clip(0.0, 100.0)

    # Raw 5-state classification (strictly using values at <= t)
    raw_states: list[str] = []
    soil_arr = soil_score.to_numpy(dtype=np.float64)
    idx_trend_arr = multi_idx_trend_smooth.to_numpy(dtype=np.float64)
    b20_arr = b20_s.to_numpy(dtype=np.float64)
    b60_arr = b60_s.to_numpy(dtype=np.float64)
    ab20_arr = multi_idx_ab20.to_numpy(dtype=np.float64)
    ab60_arr = multi_idx_ab60.to_numpy(dtype=np.float64)
    bub_arr = df["bubble_temp_score"].to_numpy(dtype=np.float64)
    lu_arr = lu.to_numpy(dtype=np.float64)
    ld_arr = ld.to_numpy(dtype=np.float64)
    me_arr = money_effect_smooth.to_numpy(dtype=np.float64)

    for i in range(len(df)):
        sc = float(soil_arr[i])
        it = float(idx_trend_arr[i])
        b20_v = float(b20_arr[i])
        b60_v = float(b60_arr[i])
        a20_v = float(ab20_arr[i])
        a60_v = float(ab60_arr[i])
        bub_v = float(bub_arr[i])
        lu_v = float(lu_arr[i])
        ld_v = float(ld_arr[i])
        me_v = float(me_arr[i])

        if bub_v >= 85.0:
            raw_states.append("bubble_overheat")
        elif sc >= 58.0 and it >= 54.0 and b20_v >= 0.55 and (a60_v >= 0.50 or b60_v >= 0.50):
            raw_states.append("bull_main_wave")
        elif (
            (b20_v >= 0.52 and (me_v >= 55.0 or (lu_v >= 45.0 and lu_v >= 1.6 * max(ld_v, 1.0))))
            or (a20_v >= 0.45 and b20_v >= 0.50 and sc >= 44.0)
            or (sc >= 52.0 and b20_v >= 0.48)
        ):
            raw_states.append("rebound_rotation")
        elif a60_v <= 0.25 and b60_v < 0.36 and sc <= 39.0 and b20_v < 0.45:
            raw_states.append("bear_defensive")
        else:
            raw_states.append("range_chop")

    # Apply strictly causal 3–5 day hysteresis filter
    hysteresis_states = apply_causal_hysteresis_regime(
        raw_states,
        soil_arr,
        bub_arr,
        pct_above_ma20=b20_arr,
        confirm_days=confirm_days,
        exit_bull_confirm_days=max(confirm_days + 1, 4),
        urgent_risk_off_days=2,
    )
    df["raw_regime_label"] = raw_states
    df["regime_label"] = hysteresis_states
    df["legacy_regime_label"] = [regime_to_legacy_3state(s) for s in hysteresis_states]

    # Sentiment phase (5-stage, strictly causal)
    b20_chg = b20_s.diff(5).fillna(0.0)
    phases = []
    for i in range(len(df)):
        v = float(b20_s.iloc[i])
        dc = float(b20_chg.iloc[i])
        if v <= 0.20:
            phases.append("ice")
        elif v >= 0.80 and dc >= 0:
            phases.append("climax")
        elif v >= 0.65 and dc < -0.05:
            phases.append("ebb")
        elif dc > 0.05 and v < 0.65:
            phases.append("start")
        elif v >= 0.50:
            phases.append("ferment")
        else:
            phases.append("ebb")
    df["sentiment_phase"] = phases

    cols = [
        "trade_date",
        "available_at",
        "regime_label",
        "trend_score",
        "breadth_up_ratio",
        "pct_above_ma20",
        "pct_above_ma60",
        "limit_up_count",
        "limit_down_count",
        "sentiment_phase",
        "fan_rotation_speed",
        "bubble_temp_score",
        "erp_spread",
        "growth_vs_value_20d",
        "large_vs_small_20d",
        "details_json",
    ]
    rows = []
    for dt, r in df.iterrows():
        idx_scores_dt = {
            sym: round(float(ser.loc[dt]), 2)
            for sym, ser in per_idx_scores.items()
            if dt in ser.index and pd.notna(ser.loc[dt])
        }
        details = {
            "model_version": "v3_multi_index_hysteresis",
            "legacy_regime": str(r["legacy_regime_label"]),
            "raw_regime": str(r["raw_regime_label"]),
            "hysteresis_confirm_days": int(confirm_days),
            "soil_score": None if pd.isna(r["trend_score"]) else round(float(r["trend_score"]), 2),
            "multi_index_trend_score": (
                None
                if pd.isna(r["multi_index_trend_score"])
                else round(float(r["multi_index_trend_score"]), 2)
            ),
            "breadth_score": (
                None if pd.isna(r["breadth_score"]) else round(float(r["breadth_score"]), 2)
            ),
            "money_effect_score": (
                None
                if pd.isna(r["money_effect_score"])
                else round(float(r["money_effect_score"]), 2)
            ),
            "volume_expansion_ratio": (
                None
                if pd.isna(r["volume_expansion_ratio"])
                else round(float(r["volume_expansion_ratio"]), 3)
            ),
            "consec_limit_up_count": (
                0 if pd.isna(r["consec_limit_up_count"]) else int(r["consec_limit_up_count"])
            ),
            "broken_limit_up_count": (
                0 if pd.isna(r["broken_limit_up_count"]) else int(r["broken_limit_up_count"])
            ),
            "broken_board_rate": (
                None if pd.isna(r["broken_board_rate"]) else round(float(r["broken_board_rate"]), 3)
            ),
            "multi_idx_above_ma20_ratio": (
                None if pd.isna(r["multi_idx_ab20"]) else round(float(r["multi_idx_ab20"]), 3)
            ),
            "multi_idx_above_ma60_ratio": (
                None if pd.isna(r["multi_idx_ab60"]) else round(float(r["multi_idx_ab60"]), 3)
            ),
            "index_trend_scores": idx_scores_dt,
            "cn_bond_10y": (
                None if pd.isna(r["cn_bond_10y"]) else round(float(r["cn_bond_10y"]), 3)
            ),
            "median_pe": None if pd.isna(r["median_pe"]) else round(float(r["median_pe"]), 2),
        }
        rows.append(
            (
                dt,
                dt,
                str(r["regime_label"]),
                None if pd.isna(r["trend_score"]) else float(r["trend_score"]),
                None if pd.isna(r["breadth_up_ratio"]) else float(r["breadth_up_ratio"]),
                None if pd.isna(r["pct_above_ma20"]) else float(r["pct_above_ma20"]),
                None if pd.isna(r["pct_above_ma60"]) else float(r["pct_above_ma60"]),
                0 if pd.isna(r["limit_up_count"]) else int(r["limit_up_count"]),
                0 if pd.isna(r["limit_down_count"]) else int(r["limit_down_count"]),
                str(r["sentiment_phase"]),
                None if pd.isna(r["fan_rotation_speed"]) else float(r["fan_rotation_speed"]),
                None if pd.isna(r["bubble_temp_score"]) else float(r["bubble_temp_score"]),
                None if pd.isna(r["erp_spread"]) else float(r["erp_spread"]),
                None if pd.isna(r["growth_vs_value_20d"]) else float(r["growth_vs_value_20d"]),
                None if pd.isna(r["large_vs_small_20d"]) else float(r["large_vs_small_20d"]),
                json.dumps(details, ensure_ascii=False),
            )
        )

    lake_root = db_path.parent.parent
    with lake_write_lock(lake_root):
        with connect_research(db_path=db_path) as conn:
            upsert_many(conn, "market_regime_daily", cols, rows)
        if export_parquet:
            from research_engine.ingest.export_duckdb_parquet import (
                export_lake_to_parquet_and_duckdb,
            )

            export_lake_to_parquet_and_duckdb(
                db_path=db_path,
                lake_root=lake_root,
                tables=["market_regime_daily"],
            )

    log.info(
        "market_regime_v3_computed rows=%d latest_date=%s latest_regime=%s counts=%s",
        len(df),
        dates[-1],
        df["regime_label"].iloc[-1],
        df["regime_label"].value_counts().to_dict(),
    )
    return df
