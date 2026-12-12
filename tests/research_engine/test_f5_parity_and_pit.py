"""Automated Gate 1 (F5 Frontend 1:1 Parity) & Gate 2 (PIT Truncation Invariance) tests."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

from research_engine.features.f5_chips_pit import compute_rolling_chips_pit, estimate_chips_exact
from research_engine.features.f5_indicators import compute_f5_indicators

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_synthetic_ohlcv(n: int = 120, seed: int = 42) -> list[dict]:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2025-01-02", periods=n)
    price = 20.0
    rows = []
    for dt in dates:
        ret = rng.normal(0.001, 0.025)
        o = round(price * (1.0 + rng.normal(0.0, 0.006)), 3)
        c = round(max(1.0, price * (1.0 + ret)), 3)
        h = round(max(o, c) * (1.0 + abs(rng.normal(0.005, 0.008))), 3)
        lo = round(min(o, c) * (1.0 - abs(rng.normal(0.005, 0.008))), 3)
        vwap = round(lo + (h - lo) * float(rng.uniform(0.25, 0.75)), 3)
        vol = float(int(rng.integers(500_000, 8_000_000)))
        turn = round(float(rng.uniform(0.8, 8.5)), 4)
        rows.append(
            {
                "asset": "002242.SZ",
                "date": dt.strftime("%Y-%m-%d"),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "vwap": vwap,
                "volume": vol,
                "amount": round(vol * vwap, 2),
                "turnover_rate_pct": turn,
            }
        )
        price = c
    return rows


def test_f5_indicators_exact_parity_with_node_js():
    """Gate 1A: Python F5 15 indicators must match RWB JS (`asset-indicator-library.mjs`) < 1e-8."""
    rows = _make_synthetic_ohlcv(120, seed=7)
    js_script = f"""
import {{ enrichMarketBars }} from '{REPO_ROOT.as_posix()}/app/research_web/ui/asset-indicators.mjs';
import {{ calculatePanelIndicators }} from '{REPO_ROOT.as_posix()}/app/research_web/ui/asset-indicator-library.mjs';
import {{ estimateChips }} from '{REPO_ROOT.as_posix()}/app/research_web/ui/asset-chips.mjs';
import fs from 'node:fs';
const rows = JSON.parse(fs.readFileSync(0, 'utf8'));
const enriched = enrichMarketBars(rows);
const paneled = calculatePanelIndicators(enriched);
const chips = estimateChips(enriched);
console.log(JSON.stringify({{ paneled, chips }}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_script],
        input=json.dumps(rows),
        text=True,
        capture_output=True,
        check=True,
    )
    js_out = json.loads(proc.stdout)
    js_rows = js_out["paneled"]
    js_chips = js_out["chips"]

    py_df = compute_f5_indicators(pd.DataFrame(rows))

    check_fields = [
        "ma5", "ma10", "ma20", "ma60",
        "panel_volume_volShort", "panel_volume_volLong",
        "panel_macd_dif", "panel_macd_dea", "panel_macd_hist",
        "panel_kdj_k", "panel_kdj_d", "panel_kdj_j",
        "panel_rsi_rsi1", "panel_rsi_rsi2", "panel_rsi_rsi3", "panel_rsi_rsi",
        "panel_boll_middle", "panel_boll_upper", "panel_boll_lower",
        "panel_wr_wr1", "panel_wr_wr2",
        "panel_sar_sar",
        "panel_dmi_pdi", "panel_dmi_mdi", "panel_dmi_adx", "panel_dmi_adxr",
        "panel_cci_cci",
        "panel_bias_b1", "panel_bias_b2", "panel_bias_b3",
        "panel_roc_roc", "panel_roc_average",
        "panel_obv_obv", "panel_obv_average",
        "panel_vr_vr", "panel_vr_average",
        "panel_emv_emv", "panel_emv_average",
        "panel_atr_atr",
    ]
    for field in check_fields:
        for i in range(len(rows)):
            jv = js_rows[i].get(field)
            pv = py_df.loc[i, field]
            if jv is None:
                assert pd.isna(pv), f"Mismatch null at {field}[{i}]: js=None py={pv}"
            else:
                assert not pd.isna(pv), f"Mismatch non-null at {field}[{i}]: js={jv} py=NaN"
                tol = max(1e-8, abs(jv) * 1e-8)
                assert abs(float(pv) - float(jv)) <= tol, f"Mismatch {field}[{i}]: js={jv} py={pv}"

    # Gate 1B: Exact 1:1 parity on rwb-chip-turnover-1
    py_chips = estimate_chips_exact(rows)
    assert py_chips["status"] == "ready" and js_chips["status"] == "ready"
    for k in ("averageCost", "peak", "profitFraction", "lockedFraction", "concentration90", "concentration70", "peakFraction", "meanAge"):
        jv = float(js_chips[k])
        pv = float(py_chips[k])
        tol = max(1e-8, abs(jv) * 1e-8)
        assert abs(pv - jv) <= tol, f"Chip parity mismatch on {k}: js={jv} py={pv}"


def test_pit_truncation_invariance_indicators_and_chips():
    """Gate 2: Deleting all rows > T_cut must produce bit-identical outputs for all rows <= T_cut."""
    rows = _make_synthetic_ohlcv(160, seed=99)
    full_df = pd.DataFrame(rows)
    full_ind = compute_f5_indicators(full_df)
    full_chips = compute_rolling_chips_pit(full_df)

    for cut in (40, 80, 120):
        trunc_df = full_df.iloc[:cut].copy()
        trunc_ind = compute_f5_indicators(trunc_df)
        trunc_chips = compute_rolling_chips_pit(trunc_df)

        for col in trunc_ind.columns:
            if col not in full_df.columns:
                a = full_ind[col].iloc[:cut].to_numpy(dtype=np.float64)
                b = trunc_ind[col].to_numpy(dtype=np.float64)
                both_nan = np.isnan(a) & np.isnan(b)
                diff = np.where(both_nan, 0.0, np.abs(a - b))
                assert float(np.nanmax(diff)) < 1e-12, f"PIT leak in indicator {col} at cut={cut}"

        for col in trunc_chips.columns:
            a = full_chips[col].iloc[:cut].to_numpy(dtype=np.float64)
            b = trunc_chips[col].to_numpy(dtype=np.float64)
            both_nan = np.isnan(a) & np.isnan(b)
            diff = np.where(both_nan, 0.0, np.abs(a - b))
            assert float(np.nanmax(diff)) < 1e-12, f"PIT leak in chip {col} at cut={cut}"
