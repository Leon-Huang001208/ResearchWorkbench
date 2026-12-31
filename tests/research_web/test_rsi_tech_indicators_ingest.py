"""Wave 9 Track 2 tests: Pure-Python daily technical indicators & 12-field WorkDisk ingest."""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import math
import plistlib
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.research_web.datahub.monthly_facts import read_monthly_fact
from app.research_web.datahub.rsi_monthly_store import RsiMonthlyStore, calendar_month_end
from app.research_web.research_rsi import (
    coverage,
    data_adapter,
    reproduction,
    review,
)
from app.research_web.research_rsi.tech_indicators import (
    compute_ma_spread_by_day,
    compute_macd_hist_by_day,
    compute_mfi14_by_day,
    compute_rsi14_by_day,
)
from scripts import rsi_monthly_ingest

ALL_12_FIELDS = (
    "cpi_yoy",
    "cgb_1y_ytm",
    "pb",
    "dividend_fund_aum",
    "dividend_fund_share",
    "volatility",
    "market_return",
    "mfi_14",
    "rsi_14",
    "macd_hist",
    "ma_spread",
    "index_return",
)


def _trading_days(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _periods(start_year: int, start_month: int, count: int) -> list[str]:
    base = start_year * 12 + (start_month - 1)
    return [f"{(base + i) // 12:04d}-{(base + i) % 12 + 1:02d}" for i in range(count)]


def _last_weekday(period: str) -> date:
    end = calendar_month_end(period)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def _make_synthetic_ohlcv(start: date, count: int) -> list[tuple[date, float, float, float, float]]:
    """Deterministic multi-regime daily OHLCV series (oscillating trends + pullback)."""
    days = _trading_days(start, count)
    bars: list[tuple[date, float, float, float, float]] = []
    price = 4000.0
    for i, d in enumerate(days):
        wave = 18.0 * math.sin(i / 7.0) + 6.0 * math.cos(i / 19.0)
        drift = 4.5 if (i // 35) % 2 == 0 else -3.8
        price = max(500.0, price + wave + drift)
        high = round(price + 12.0 + (i % 5), 4)
        low = round(max(100.0, price - 11.0 - (i % 4)), 4)
        close = round(price, 4)
        vol = round(10_000_000.0 + (i % 13) * 750_000.0, 2)
        bars.append((d, high, low, close, vol))
    return bars


# ---------------------------------------------------------------------------
# 1. Exact mathematical & edge-case tests for all 4 technical indicators
# ---------------------------------------------------------------------------


def test_mfi14_exact_math_bit_identical_and_edge_cases():
    bars = _make_synthetic_ohlcv(date(2024, 1, 2), 40)
    res = compute_mfi14_by_day(bars)
    alias_res = rsi_monthly_ingest._compute_mfi14_by_day(bars)
    assert res == alias_res
    assert len(res) == 40 - 14

    # Independent hand-computed MFI(14) at index 14, 25, and 35 (verifying both pos>0 and neg>0).
    saw_mixed_flow = False
    for idx in (14, 25, 35):
        pos, neg = 0.0, 0.0
        for k in range(idx - 13, idx + 1):
            tp_cur = (bars[k][1] + bars[k][2] + bars[k][3]) / 3.0
            tp_prev = (bars[k - 1][1] + bars[k - 1][2] + bars[k - 1][3]) / 3.0
            rmf = tp_cur * bars[k][4]
            if tp_cur > tp_prev:
                pos += rmf
            elif tp_cur < tp_prev:
                neg += rmf
        if pos == 0.0 and neg == 0.0:
            expected = 50.0
        elif neg == 0.0:
            expected = 100.0
        else:
            saw_mixed_flow = True
            expected = round(100.0 - 100.0 / (1.0 + pos / neg), 8)
        assert res[bars[idx][0]] == expected
    assert saw_mixed_flow is True

    # Edge cases: insufficient bars, flat -> 50.0, pure up -> 100.0, pure down -> 0.0.
    assert compute_mfi14_by_day(bars[:14]) == {}
    days = _trading_days(date(2025, 1, 2), 20)
    flat = [(d, 100.0, 100.0, 100.0, 1000.0) for d in days]
    assert all(v == 50.0 for v in compute_mfi14_by_day(flat).values())
    up = [(d, 100.0 + i, 99.0 + i, 99.5 + i, 1000.0) for i, d in enumerate(days)]
    assert all(v == 100.0 for v in compute_mfi14_by_day(up).values())
    down = [(d, 200.0 - i, 199.0 - i, 199.5 - i, 1000.0) for i, d in enumerate(days)]
    assert all(v == 0.0 for v in compute_mfi14_by_day(down).values())

    # Unsorted input produces identical result.
    assert compute_mfi14_by_day(list(reversed(bars))) == res

    # Fail-closed validation.
    with pytest.raises(ValueError, match="invalid_mfi_period"):
        compute_mfi14_by_day(bars, period=0)
    with pytest.raises(ValueError, match="negative_volume"):
        compute_mfi14_by_day([(days[0], 10.0, 9.0, 9.5, -1.0)])
    with pytest.raises(ValueError, match="non_finite_ohlcv_bar"):
        compute_mfi14_by_day([(days[0], math.nan, 9.0, 9.5, 10.0)])


def test_rsi14_exact_wilder_math_and_edge_cases():
    # Exact textbook Wilder RSI(3) hand calculation:
    # closes = [100, 102, 101, 104, 103, 106]
    # deltas = [+2, -1, +3, -1, +3]
    # Seed (first 3 deltas: +2, -1, +3): avg_gain = 5/3, avg_loss = 1/3 -> RS = 5 -> RSI = 100 - 100/6 = 83.333333
    # Next (delta = -1): avg_gain = (5/3*2 + 0)/3 = 10/9, avg_loss = (1/3*2 + 1)/3 = 5/9 -> RS = 2 -> RSI = 66.666667
    # Next (delta = +3): avg_gain = (10/9*2 + 3)/3 = 47/27, avg_loss = (5/9*2 + 0)/3 = 10/27 -> RS = 4.7 -> RSI = 100 - 100/5.7 = 82.45614
    days = _trading_days(date(2025, 1, 2), 6)
    closes = [(days[i], v) for i, v in enumerate([100.0, 102.0, 101.0, 104.0, 103.0, 106.0])]
    rsi3 = compute_rsi14_by_day(closes, period=3)
    assert list(rsi3.keys()) == days[3:]
    assert rsi3[days[3]] == round(100.0 - 100.0 / 6.0, 6)
    assert rsi3[days[4]] == round(100.0 - 100.0 / 3.0, 6)
    assert rsi3[days[5]] == round(100.0 - 100.0 / 5.7, 6)

    # Edge cases for default period=14.
    days20 = _trading_days(date(2025, 1, 2), 20)
    assert compute_rsi14_by_day([(d, 100.0 + i) for i, d in enumerate(days20[:14])]) == {}
    flat = [(d, 100.0) for d in days20]
    assert all(v == 50.0 for v in compute_rsi14_by_day(flat).values())
    rising = [(d, 100.0 + i) for i, d in enumerate(days20)]
    assert all(v == 100.0 for v in compute_rsi14_by_day(rising).values())
    falling = [(d, 200.0 - i) for i, d in enumerate(days20)]
    assert all(v == 0.0 for v in compute_rsi14_by_day(falling).values())

    with pytest.raises(ValueError, match="invalid_rsi_period"):
        compute_rsi14_by_day(closes, period=0)
    with pytest.raises(ValueError, match="non_finite_close_bar"):
        compute_rsi14_by_day([(days[0], math.inf)])


def test_macd_hist_exact_ema_math_and_edge_cases():
    # Exact hand-checked MACD(fast=2, slow=4, signal=3): min_bars = 4 + 3 - 1 = 6
    vals = [10.0, 12.0, 11.0, 13.0, 15.0, 14.0, 16.0]
    days = _trading_days(date(2025, 1, 2), len(vals))
    bars = list(zip(days, vals, strict=True))
    res = compute_macd_hist_by_day(bars, fast=2, slow=4, signal=3)
    assert len(res) == 2
    assert list(res.keys()) == [days[5], days[6]]

    af, as_, asig = 2.0 / 3.0, 2.0 / 5.0, 2.0 / 4.0
    ef = (10.0 + 12.0) / 2.0  # idx 1
    ef = af * 11.0 + (1.0 - af) * ef  # idx 2
    ef = af * 13.0 + (1.0 - af) * ef  # idx 3
    es = (10.0 + 12.0 + 11.0 + 13.0) / 4.0  # idx 3
    dif3 = ef - es

    ef = af * 15.0 + (1.0 - af) * ef  # idx 4
    es = as_ * 15.0 + (1.0 - as_) * es
    dif4 = ef - es

    ef = af * 14.0 + (1.0 - af) * ef  # idx 5
    es = as_ * 14.0 + (1.0 - as_) * es
    dif5 = ef - es
    dea5 = (dif3 + dif4 + dif5) / 3.0
    hist5 = round(dif5 - dea5, 6)

    ef = af * 16.0 + (1.0 - af) * ef  # idx 6
    es = as_ * 16.0 + (1.0 - as_) * es
    dif6 = ef - es
    dea6 = asig * dif6 + (1.0 - asig) * dea5
    hist6 = round(dif6 - dea6, 6)

    assert res[days[5]] == hist5
    assert res[days[6]] == hist6

    # Default (12, 26, 9): needs 34 bars, first output at index 33.
    days40 = _trading_days(date(2025, 1, 2), 40)
    assert compute_macd_hist_by_day([(d, 100.0) for d in days40[:33]]) == {}
    const_macd = compute_macd_hist_by_day([(d, 100.0) for d in days40])
    assert len(const_macd) == 40 - 33
    assert next(iter(const_macd.keys())) == days40[33]
    assert all(v == 0.0 for v in const_macd.values())

    with pytest.raises(ValueError, match="invalid_macd_periods"):
        compute_macd_hist_by_day(bars, fast=12, slow=12, signal=9)


def test_ma_spread_exact_math_and_edge_cases():
    # Small exact check (short=2, long=4):
    vals = [100.0, 100.0, 110.0, 130.0, 90.0]
    days = _trading_days(date(2025, 1, 2), len(vals))
    bars = list(zip(days, vals, strict=True))
    spread = compute_ma_spread_by_day(bars, short=2, long=4)
    # idx 3: sma2 = (110+130)/2 = 120, sma4 = (100+100+110+130)/4 = 110 -> 120/110 - 1
    # idx 4: sma2 = (130+90)/2 = 110, sma4 = (100+110+130+90)/4 = 107.5 -> 110/107.5 - 1
    assert spread == {
        days[3]: round(120.0 / 110.0 - 1.0, 6),
        days[4]: round(110.0 / 107.5 - 1.0, 6),
    }

    # Default (20, 60): needs 60 bars; constant price -> 0.0; non-positive SMA60 skipped safely.
    days65 = _trading_days(date(2025, 1, 2), 65)
    assert compute_ma_spread_by_day([(d, 50.0) for d in days65[:59]]) == {}
    const_sp = compute_ma_spread_by_day([(d, 50.0) for d in days65])
    assert len(const_sp) == 6
    assert next(iter(const_sp.keys())) == days65[59]
    assert all(v == 0.0 for v in const_sp.values())
    zero_sp = compute_ma_spread_by_day([(d, 0.0) for d in days65])
    assert zero_sp == {}

    with pytest.raises(ValueError, match="invalid_ma_spread_periods"):
        compute_ma_spread_by_day(bars, short=60, long=20)


def test_strict_zero_lookahead_perturbation_across_all_four_indicators():
    """Mutating or dropping bars after date T MUST produce 0 change at every date <= T."""
    ohlcv = _make_synthetic_ohlcv(date(2024, 1, 2), 140)
    closes = [(d, c) for d, _, _, c, _ in ohlcv]
    cutoff_idx = 90
    cutoff_date = ohlcv[cutoff_idx][0]

    base_mfi = compute_mfi14_by_day(ohlcv)
    base_rsi = compute_rsi14_by_day(closes)
    base_macd = compute_macd_hist_by_day(closes)
    base_ma = compute_ma_spread_by_day(closes)

    # 1. Wildly perturb all bars strictly after cutoff_date.
    mutated_ohlcv = [
        (d, h * 9.5, l * 0.2, c * 7.3, v * 50.0) if d > cutoff_date else (d, h, l, c, v)
        for d, h, l, c, v in ohlcv
    ]
    mutated_closes = [(d, c) for d, _, _, c, _ in mutated_ohlcv]

    mut_mfi = compute_mfi14_by_day(mutated_ohlcv)
    mut_rsi = compute_rsi14_by_day(mutated_closes)
    mut_macd = compute_macd_hist_by_day(mutated_closes)
    mut_ma = compute_ma_spread_by_day(mutated_closes)

    # 2. Truncate series strictly at cutoff_date (remove all future bars).
    trunc_ohlcv = [b for b in ohlcv if b[0] <= cutoff_date]
    trunc_closes = [b for b in closes if b[0] <= cutoff_date]
    tr_mfi = compute_mfi14_by_day(trunc_ohlcv)
    tr_rsi = compute_rsi14_by_day(trunc_closes)
    tr_macd = compute_macd_hist_by_day(trunc_closes)
    tr_ma = compute_ma_spread_by_day(trunc_closes)

    for name, base, mut, trunc in (
        ("mfi_14", base_mfi, mut_mfi, tr_mfi),
        ("rsi_14", base_rsi, mut_rsi, tr_rsi),
        ("macd_hist", base_macd, mut_macd, tr_macd),
        ("ma_spread", base_ma, mut_ma, tr_ma),
    ):
        before_base = {d: v for d, v in base.items() if d <= cutoff_date}
        before_mut = {d: v for d, v in mut.items() if d <= cutoff_date}
        assert len(before_base) >= 30, f"{name} should have >=30 observations before cutoff"
        assert before_base == before_mut, f"{name} leaked future perturbation!"
        assert before_base == trunc, f"{name} changed when future bars were dropped!"
        # Sanity: future values DID change after wild perturbation.
        after_base = {d: v for d, v in base.items() if d > cutoff_date}
        after_mut = {d: v for d, v in mut.items() if d > cutoff_date}
        assert after_base != after_mut, f"{name} should reflect future perturbation after cutoff"


# ---------------------------------------------------------------------------
# 2. Synthetic CSV roundtrip tests for 12-field GF & HSSCSOY WorkDisk ingest
# ---------------------------------------------------------------------------


def _build_synthetic_gf_dir(
    root: Path,
    *,
    start_year: int = 2024,
    start_month: int = 1,
    num_months: int = 16,
    include_incomplete_tail: bool = True,
) -> tuple[Path, list[str], list[tuple[date, float, float, float, float]]]:
    root.mkdir(parents=True, exist_ok=True)
    periods = _periods(start_year, start_month, num_months)
    first_day = date.fromisoformat(f"{periods[0]}-01")
    last_day = _last_weekday(periods[-1])
    if include_incomplete_tail:
        tail_period = _periods(start_year, start_month, num_months + 1)[-1]
        tail_day = date.fromisoformat(f"{tail_period}-06")
        while tail_day.weekday() >= 5:
            tail_day += timedelta(days=1)
        end_scan = tail_day
    else:
        end_scan = last_day

    all_days: list[date] = []
    cur = first_day
    while cur <= end_scan:
        if cur.weekday() < 5:
            all_days.append(cur)
        cur += timedelta(days=1)

    daily_bars = _make_synthetic_ohlcv(all_days[0], len(all_days))
    # Re-align dates exactly to all_days so month-ends match calendar weekdays.
    daily_bars = [
        (all_days[i], b[1], b[2], b[3], b[4]) for i, b in enumerate(daily_bars[: len(all_days)])
    ]

    with (root / "csi_dividend_daily.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "date",
                "csi_div_close",
                "open",
                "high",
                "low",
                "volume",
                "csi_div_tri",
                "csi_all",
                "pb_lf",
                "dividend_yield_pct",
            ]
        )
        for d, h, l, c, v in daily_bars:
            w.writerow([d.isoformat(), c, c, h, l, v, round(c * 2.1, 4), 4500.0, 0.85, 4.5])

    last_by_period: dict[str, tuple[date, float]] = {}
    for d, _, _, c, _ in daily_bars:
        last_by_period[d.isoformat()[:7]] = (d, c)

    with (root / "csi_dividend_monthly.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "date",
                "csi_div_close",
                "csi_div_tri",
                "pb_lf",
                "market_return_pct",
                "tri_vol60d_pct",
                "cpi_release",
                "cpi_yoy_pct",
                "cgb_1y_pct_date",
                "cgb_1y_pct",
                "available",
                "cn_dividend_nav_cny",
                "cn_dividend_pct",
            ]
        )
        for idx, period in enumerate(periods):
            obs_date, close_val = last_by_period[period]
            tri_val = round(close_val * (2.0 + idx * 0.015), 4)
            cpi_rel = obs_date.replace(day=min(10, obs_date.day))
            cgb_dt = obs_date - timedelta(days=1)
            w.writerow(
                [
                    obs_date.isoformat(),
                    close_val,
                    tri_val,
                    round(0.75 + 0.02 * (idx % 6), 4),
                    round(1.5 if idx % 3 != 0 else -2.2, 4),
                    round(0.95 + 0.05 * (idx % 4), 4),
                    cpi_rel.isoformat(),
                    round(0.4 + 0.1 * (idx % 5), 2),
                    cgb_dt.isoformat(),
                    round(1.45 + 0.03 * (idx % 4), 4),
                    obs_date.isoformat(),
                    round(210_000_000_000.0 + idx * 1_500_000_000.0, 2),
                    round(2.6 + idx * 0.04, 4),
                ]
            )
    return root, periods, daily_bars


def _build_synthetic_hsscsoy_dir(
    root: Path,
    *,
    num_months: int = 12,
    inject_lookahead_month: str | None = None,
) -> tuple[
    Path, list[str], list[tuple[date, float, float, float, float]], list[tuple[date, float]]
]:
    root.mkdir(parents=True, exist_ok=True)
    periods = _periods(2024, 1, num_months)
    tail_period = _periods(2024, 1, num_months + 1)[-1]
    tail_day = date.fromisoformat(f"{tail_period}-06")
    while tail_day.weekday() >= 5:
        tail_day += timedelta(days=1)

    all_days: list[date] = []
    cur = date(2024, 1, 2)
    while cur <= tail_day:
        if cur.weekday() < 5:
            all_days.append(cur)
        cur += timedelta(days=1)

    raw_bars = _make_synthetic_ohlcv(all_days[0], len(all_days))
    full_bars = [(all_days[i], b[1], b[2], b[3], b[4]) for i, b in enumerate(raw_bars)]

    # Mirror real hsscsoy_daily.csv: close exists from month 1, OHLCV starts at month 4!
    ohlcv_start_month = periods[3]
    ohlcv_subset: list[tuple[date, float, float, float, float]] = []
    close_series: list[tuple[date, float]] = []
    with (root / "hsscsoy_daily.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "close", "open", "high", "low", "volume", "tri", "pb_lf"])
        for d, h, l, c, v in full_bars:
            close_series.append((d, c))
            if d.isoformat()[:7] >= ohlcv_start_month:
                ohlcv_subset.append((d, h, l, c, v))
                w.writerow([d.isoformat(), c, c, h, l, v, round(c * 1.5, 4), 0.58])
            else:
                w.writerow([d.isoformat(), c, "", "", "", "", "", ""])

    last_by_period: dict[str, tuple[date, float]] = {}
    for d, _, _, c, _ in full_bars:
        last_by_period[d.isoformat()[:7]] = (d, c)

    with (root / "hsscsoy_monthly.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "date",
                "close",
                "tri",
                "hsci",
                "pb_lf",
                "market_return_pct",
                "price_vol60d_pct",
                "tri_vol60d_pct",
                "cpi_release",
                "cpi_yoy_pct",
                "cgb_1y_pct_date",
                "cgb_1y_pct",
                "available",
                "hk_named_dividend_nav_cny",
                "hk_named_dividend_pct",
            ]
        )
        for idx, period in enumerate(periods):
            obs_date, close_val = last_by_period[period]
            # Mirror real HSSCSOY: tri/tri_vol60d_pct start at month 3, pb_lf starts at month 5.
            tri_str = str(round(close_val * (1.5 + idx * 0.01), 4)) if idx >= 2 else ""
            tvol_str = str(round(1.1 + 0.05 * (idx % 4), 4)) if idx >= 3 else ""
            pb_str = str(round(0.55 + 0.01 * (idx % 5), 4)) if idx >= 4 else ""
            if inject_lookahead_month == period:
                cpi_rel = obs_date + timedelta(days=5)  # Deliberate lookahead -> MUST skip!
            else:
                cpi_rel = obs_date.replace(day=min(10, obs_date.day))
            cgb_dt = obs_date - timedelta(days=1)
            w.writerow(
                [
                    obs_date.isoformat(),
                    close_val,
                    tri_str,
                    round(3500.0 + idx * 25.0, 2),
                    pb_str,
                    round(2.0 if idx % 2 == 0 else -1.5, 4),
                    round(1.05 + 0.04 * (idx % 3), 4),
                    tvol_str,
                    cpi_rel.isoformat(),
                    round(0.8 + 0.1 * (idx % 3), 2),
                    cgb_dt.isoformat(),
                    round(1.35 + 0.02 * (idx % 4), 4),
                    obs_date.isoformat(),
                    round(55_000_000_000.0 + idx * 500_000_000.0, 2),
                    round(12.0 + idx * 0.25, 4),
                ]
            )
    return root, periods, ohlcv_subset, close_series


def test_ingest_workdisk_gf_full_12_fields_roundtrip_and_flags(tmp_path):
    """12-field GF ingest computes exact month-end mfi_14/rsi_14/macd_hist/ma_spread & respects flags."""
    src_dir, periods, daily_bars = _build_synthetic_gf_dir(tmp_path / "gf12_src", num_months=10)
    daily_sha = hashlib.sha256((src_dir / "csi_dividend_daily.csv").read_bytes()).hexdigest()
    monthly_sha = hashlib.sha256((src_dir / "csi_dividend_monthly.csv").read_bytes()).hexdigest()
    store_root = tmp_path / "gf12_store"

    # 1. --dry-run reports all 12 fields without writing SQLite.
    dry_buf = io.StringIO()
    with contextlib.redirect_stdout(dry_buf):
        rc_dry = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(store_root),
                "--source-dir",
                str(src_dir),
                "--dry-run",
                "--json",
            ]
        )
    assert rc_dry == 0
    dry_rep = json.loads(dry_buf.getvalue())
    assert dry_rep["ok"] is True
    assert set(dry_rep["fields"]) == set(ALL_12_FIELDS)
    assert all(dry_rep["fields"][f]["count"] > 0 for f in ALL_12_FIELDS)
    assert dry_rep["fields"]["rsi_14"]["end_month"] == periods[-1]  # incomplete tail skipped!
    assert not (store_root / "rsi_monthly_facts.sqlite3").exists()

    # 2. Real ingest writes all 12 fields & verifies exact daily-to-monthly indicator values.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(store_root),
                "--source-dir",
                str(src_dir),
                "--json",
            ]
        )
    assert rc == 0
    rep = json.loads(buf.getvalue())
    assert set(rep["ingested_fields"]) == set(ALL_12_FIELDS)
    assert (
        hashlib.sha256((src_dir / "csi_dividend_daily.csv").read_bytes()).hexdigest() == daily_sha
    )
    assert (
        hashlib.sha256((src_dir / "csi_dividend_monthly.csv").read_bytes()).hexdigest()
        == monthly_sha
    )

    store = RsiMonthlyStore(store_root)
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="workdisk_gf_full",
        fields=ALL_12_FIELDS,
        provenance_mode="historical_vintage",
    )

    close_bars = [(d, c) for d, _, _, c, _ in daily_bars]
    expected_maps = {
        "mfi_14": compute_mfi14_by_day(daily_bars),
        "rsi_14": compute_rsi14_by_day(close_bars),
        "macd_hist": compute_macd_hist_by_day(close_bars),
        "ma_spread": compute_ma_spread_by_day(close_bars),
    }
    check_month = periods[-1]
    check_obs = _last_weekday(check_month)
    cutoff = datetime.combine(calendar_month_end(check_month), datetime.max.time(), UTC)
    for field_name, exp_map in expected_maps.items():
        fact = read_monthly_fact(
            lambda f=field_name: store.resolve_binding("alice", f),
            "alice",
            field_name,
            calendar_month_end(check_month),
            cutoff,
        )
        assert fact["status"] == "ready"
        assert fact["value"] == exp_map[check_obs]
        assert fact["observed_trading_date"] == check_obs.isoformat()
        assert fact["provenance_mode"] == "historical_vintage"

    # 3. --start-month / --end-month / --include-incomplete-last-month flags work cleanly.
    inc_buf = io.StringIO()
    with contextlib.redirect_stdout(inc_buf):
        rc_inc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(tmp_path / "gf_range"),
                "--source-dir",
                str(src_dir),
                "--start-month",
                "2024-06",
                "--end-month",
                "2024-11",
                "--include-incomplete-last-month",
                "--dry-run",
                "--json",
            ]
        )
    assert rc_inc == 0
    inc_rep = json.loads(inc_buf.getvalue())
    assert inc_rep["fields"]["rsi_14"]["start_month"] == "2024-06"
    assert inc_rep["fields"]["rsi_14"]["end_month"] == "2024-11"  # tail month included!


def test_ingest_workdisk_hsscsoy_full_roundtrip_pit_and_uuid_guard(tmp_path):
    """HSSCSOY ingest extracts real monthly + daily tech fields, skips lookahead, & enforces UUID guard."""
    src_dir, _hsscsoy_periods, ohlcv_bars, close_bars = _build_synthetic_hsscsoy_dir(
        tmp_path / "hsscsoy_src",
        num_months=12,
        inject_lookahead_month="2024-05",
    )
    monthly_sha = hashlib.sha256((src_dir / "hsscsoy_monthly.csv").read_bytes()).hexdigest()
    daily_sha = hashlib.sha256((src_dir / "hsscsoy_daily.csv").read_bytes()).hexdigest()
    store_root = tmp_path / "hsscsoy_store"

    # 1. Real ingest via ingest-workdisk-hsscsoy-full.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-hsscsoy-full",
                "--store-root",
                str(store_root),
                "--source-dir",
                str(src_dir),
                "--json",
            ]
        )
    assert rc == 0
    rep = json.loads(buf.getvalue())
    assert rep["ok"] is True
    assert rep["market"] == "HSSCSOY"
    assert rep["source_id"] == "workdisk_hsscsoy_full"
    assert rep["provenance_mode"] == "historical_vintage"
    assert rep["vintage_grade"] == "official_vintage_archive"
    assert rep["lookahead_skipped"] == {"cpi_yoy": 1}
    assert set(rep["ingested_fields"]) == set(ALL_12_FIELDS)

    # Source CSVs strictly read-only.
    assert hashlib.sha256((src_dir / "hsscsoy_monthly.csv").read_bytes()).hexdigest() == monthly_sha
    assert hashlib.sha256((src_dir / "hsscsoy_daily.csv").read_bytes()).hexdigest() == daily_sha

    # Verify honest partial histories (never fabricated early values!):
    assert rep["fields"]["pb"]["start_month"] == "2024-05"
    assert rep["fields"]["volatility"]["start_month"] == "2024-04"
    # index_return strictly from consecutive TRI (tri starts 2024-03 -> first return 2024-04).
    assert rep["fields"]["index_return"]["start_month"] == "2024-04"
    # mfi_14 only where OHLCV exists (starts 2024-04 -> first month-end 2024-04).
    assert rep["fields"]["mfi_14"]["start_month"] == "2024-04"
    # rsi_14 starts earlier from close-only history (2024-01).
    assert rep["fields"]["rsi_14"]["start_month"] == "2024-01"
    assert rep["fields"]["cpi_yoy"]["count"] == 11  # 12 - 1 lookahead month

    # Verify exact stored values via RsiMonthlyStore.
    store = RsiMonthlyStore(store_root)
    store.grant_binding(
        "alice",
        "HSSCSOY",
        role="original",
        source_id="workdisk_hsscsoy_full",
        fields=ALL_12_FIELDS,
        provenance_mode="historical_vintage",
    )
    dec_end = calendar_month_end("2024-12")
    dec_obs = _last_weekday("2024-12")
    cutoff_dec = datetime.combine(dec_end, datetime.max.time(), UTC)
    expected_maps = {
        "mfi_14": compute_mfi14_by_day(ohlcv_bars),
        "rsi_14": compute_rsi14_by_day(close_bars),
        "macd_hist": compute_macd_hist_by_day(close_bars),
        "ma_spread": compute_ma_spread_by_day(close_bars),
    }
    for field_name, exp_map in expected_maps.items():
        fact = read_monthly_fact(
            lambda f=field_name: store.resolve_binding("alice", f),
            "alice",
            field_name,
            dec_end,
            cutoff_dec,
        )
        assert fact["status"] == "ready"
        assert fact["value"] == exp_map[dec_obs]

    # 2. APFS VolumeUUID guard fails closed when WorkDisk UUID mismatches.
    fake_plist = plistlib.dumps(
        {"VolumeUUID": "00000000-0000-0000-0000-000000000000", "FilesystemType": "apfs"}
    )
    fake_proc = SimpleNamespace(stdout=fake_plist, returncode=0)
    with (
        patch.object(Path, "exists", return_value=True),
        patch.object(rsi_monthly_ingest.subprocess, "run", return_value=fake_proc),
    ):
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(err_buf):
            rc_err = rsi_monthly_ingest.main(
                [
                    "ingest-workdisk-hsscsoy-full",
                    "--store-root",
                    str(tmp_path / "unused"),
                    "--source-dir",
                    "/Volumes/WorkDisk/Data/RWB/hsscsoy-timing/20261223",
                    "--dry-run",
                    "--json",
                ]
            )
        assert rc_err == 1
        err_payload = json.loads(err_buf.getvalue())
        assert err_payload["ok"] is False
        assert "workdisk_identity_mismatch" in err_payload["error"]


# ---------------------------------------------------------------------------
# 3. End-to-end integration: 12-field ingest -> technical_indicator_timing -> performance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("indicator", ("mfi_14", "rsi_14", "macd_hist", "ma_spread"))
def test_e2e_tech_indicator_template_reproduction_with_honest_performance(tmp_path, indicator):
    """Ingested daily tech indicators + index_return drive Wave 8 template with honest CAGR/DD/annuals."""
    # 18 months (2024-01 .. 2025-06) -> after 3-month MA60 warmup, 15 full months spanning 2024 & 2025.
    src_dir, _periods_all, _ = _build_synthetic_gf_dir(
        tmp_path / f"src_{indicator}",
        start_year=2024,
        start_month=1,
        num_months=18,
        include_incomplete_tail=False,
    )
    store_root = tmp_path / f"store_{indicator}"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-full",
                "--store-root",
                str(store_root),
                "--source-dir",
                str(src_dir),
                "--json",
            ]
        )
    assert rc == 0

    store = RsiMonthlyStore(store_root)
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="workdisk_gf_full",
        fields=(indicator, "index_return"),
        provenance_mode="historical_vintage",
    )

    # Evaluate 14 months (2024-04 .. 2025-05) so decision month t earns index_return_{t+1} through 2025-06.
    rule = {
        "strategy": "technical_indicator_timing",
        "strategy_params": {"indicator": indicator},
        "market": "H00922.CSI",
        "fields": [indicator],
        "end_month": "2025-05",
        "months": 14,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    source = {"source_id": "upload:" + "f" * 64, "version": "f" * 64}
    verified = {
        **source,
        "status": "complete",
        "items": [{"verification": {"decision": "confirmed"}}],
        "data_rule": rule,
    }
    readiness_fn = partial(data_adapter.readiness, SimpleNamespace(root=store_root), "alice")
    post_ingest_now = datetime.now(UTC) + timedelta(minutes=5)
    post_ingest_iso = post_ingest_now.isoformat()
    post_ingest_date = post_ingest_now.date().isoformat()
    expires_iso = (post_ingest_now + timedelta(days=30)).isoformat()
    cov_ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": source, "as_of": post_ingest_date},
        "records": [{"action": "verify", "mode": "real", "id": "v1", "result": verified}],
        "now": post_ingest_iso,
        "readiness": readiness_fn,
    }
    cov = coverage.apply(
        "check_data",
        {
            "extract_id": "v1",
            "fields": [indicator],
            "end_month": "2025-05",
            "months": 14,
        },
        cov_ctx,
    )
    assert cov["status"] == "complete"

    repro_ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": source, "as_of": post_ingest_date},
        "records": [
            {
                "id": "cov1",
                "action": "check_data",
                "mode": "real",
                "actor": "alice",
                "result": cov,
            },
            {
                "id": "asgn1",
                "action": "assign_review",
                "mode": "real",
                "actor": "alice",
                "result": {
                    "status": "complete",
                    "reviewer_id": "bob",
                    "expires_at": expires_iso,
                },
            },
        ],
        "now": post_ingest_iso,
        "readiness": readiness_fn,
    }
    run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        repro_ctx,
    )
    assert run["status"] == "complete"
    assert run["strategy_template"] == "technical_indicator_timing"
    assert run["parameters"]["indicator"] == indicator
    assert len(run["periods"]) == 14

    # Honest zero-lookahead performance computed from real ingested index_return_{t+1}!
    perf = run["performance"]
    assert isinstance(perf, dict)
    assert perf["return_periods"] == 14
    assert perf["start_period"] == "2024-05"
    assert perf["end_period"] == "2025-06"
    assert perf["cagr"] is not None and math.isfinite(perf["cagr"])
    assert math.isfinite(perf["max_drawdown"]) and perf["max_drawdown"] <= 0.0
    assert [row["year"] for row in perf["annual_returns"]] == ["2024", "2025"]
    assert len(perf["theory_curve"]) == 15  # initial anchor + 14 return months

    # Independent audit replays bit-for-bit identically.
    audit_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": f"run_{indicator}",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": run,
            },
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True and audited["run_id"] == f"run_{indicator}"
