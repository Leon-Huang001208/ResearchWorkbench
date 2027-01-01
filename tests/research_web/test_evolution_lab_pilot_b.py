"""Tests for Pilot B: National-Team Broad-ETF Net Flow PIT Self-Evolution Proof.

Verifies:
1. Full schema completeness, unit conventions, payload budget (<180 KB), and <1s speed
   on real WorkDisk data (with deterministic parquet fixture fallback when WorkDisk is
   absent in CI).
2. Strict zero-lookahead invariance: wildly mutating all 2026 prices, shares, flows,
   and ERP leaves every signal, position, NAV, and Train/Val metric for <= 2025-12-31
   bit-for-bit identical.
3. Exact T-1 `.shift(1)` lag: a shock injected on day T cannot alter day T's position.
4. Interactive re-run parameters (`entry_score`, `exit_score`, `horizon_days`).
5. Explicit error handling on missing parquet inputs.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from app.research_web.rsi_evolution_lab.pilot_b_national_etf import (
    CORE_BROAD_ETFS,
    DEFAULT_ETF_SHARES_PATH,
    DEFAULT_REGIME_PATH,
    PILOT_ID,
    PilotBDataError,
    _load_panel_arrays,
    compute_pilot_b_signals,
    run_pilot_b,
)


def _make_ci_fixture_parquets(tmp_path: Path) -> tuple[Path, Path]:
    """Build deterministic multi-year broad-ETF & regime parquets for CI without WorkDisk."""
    rng = np.random.default_rng(20260408)
    start = date(2017, 1, 3)
    end = date(2026, 12, 31)
    trading_dates: list[str] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            trading_dates.append(cur.isoformat())
        cur += timedelta(days=1)

    n = len(trading_dates)
    base_ret = rng.normal(0.0002, 0.011, size=n)
    base_px = 3.2 * np.cumprod(1.0 + base_ret)

    etf_rows: list[dict[str, object]] = []
    for s_idx, sym in enumerate(CORE_BROAD_ETFS):
        shares = np.full(n, 2.0e10 + s_idx * 3.0e9, dtype=np.float64)
        delta_sh = rng.normal(0.0, 2.5e8, size=n)
        # Inject realistic inflow/outflow waves in 2024 and 2025-2026
        for i, d in enumerate(trading_dates):
            if "2024-01-18" <= d <= "2024-02-08":
                delta_sh[i] += 1.2e9
            elif "2024-07-17" <= d <= "2024-08-05":
                delta_sh[i] += 8.0e8
            elif "2024-09-23" <= d <= "2024-10-08":
                delta_sh[i] += 1.5e9
            elif "2024-10-14" <= d <= "2024-10-24":
                delta_sh[i] -= 1.0e9
            elif "2025-04-07" <= d <= "2025-04-10":
                delta_sh[i] += 1.8e9
            elif "2026-01-15" <= d <= "2026-01-29":
                delta_sh[i] -= 1.6e9
        shares = np.maximum(shares + np.cumsum(delta_sh), 1.0e9)
        nav = base_px * (0.8 + 0.1 * s_idx)
        prev_sh = np.roll(shares, 1)
        prev_sh[0] = shares[0]
        net_flow = (shares - prev_sh) * nav
        for i, d in enumerate(trading_dates):
            etf_rows.append(
                {
                    "symbol": sym,
                    "trade_date": d,
                    "shares": float(shares[i]),
                    "nav_or_close": float(nav[i]),
                    "adj_nav": float(nav[i]),
                    "aum_cny": float(shares[i] * nav[i]),
                    "est_net_flow_cny": float(net_flow[i]),
                    "open": float(nav[i]),
                    "high": float(nav[i] * 1.01),
                    "low": float(nav[i] * 0.99),
                    "close": float(nav[i]),
                    "volume": 1.0e8,
                    "amount": float(1.0e8 * nav[i]),
                    "change_reason": "SGSH",
                    "is_split_event": False,
                    "available_at": d,
                    "source": "ci_fixture_broad_etf",
                }
            )

    etf_path = tmp_path / "etf_shares_pit.parquet"
    pl.DataFrame(etf_rows).write_parquet(etf_path)

    erp_series = 1.2 + 0.6 * np.sin(np.linspace(0.0, 12.0, n))
    reg_df = pl.DataFrame(
        {
            "trade_date": trading_dates,
            "available_at": trading_dates,
            "erp_spread": erp_series.tolist(),
            "trend_score": (50.0 + 20.0 * np.cos(np.linspace(0.0, 10.0, n))).tolist(),
            "bubble_temp_score": np.full(n, 24.0).tolist(),
        }
    )
    reg_path = tmp_path / "market_regime_daily.parquet"
    reg_df.write_parquet(reg_path)
    return etf_path, reg_path


def _resolve_test_paths(tmp_path: Path) -> tuple[Path, Path, bool]:
    """Use real WorkDisk data when mounted; otherwise fall back to deterministic CI fixture."""
    if DEFAULT_ETF_SHARES_PATH.exists() and DEFAULT_REGIME_PATH.exists():
        return DEFAULT_ETF_SHARES_PATH, DEFAULT_REGIME_PATH, True
    etf_p, reg_p = _make_ci_fixture_parquets(tmp_path)
    return etf_p, reg_p, False


def test_pilot_b_schema_completeness_and_real_or_fixture_run(tmp_path: Path) -> None:
    etf_p, reg_p, is_real = _resolve_test_paths(tmp_path)

    res = run_pilot_b(etf_shares_path=etf_p, regime_path=reg_p)

    # Top-level contract
    assert res["pilot_id"] == PILOT_ID
    assert res["best_id"] in {"v1", "v2", "v3"}
    assert res["overall_verdict"] in {"promoted_candidate", "rejected_overfit", "observe"}
    assert "2023-2026" in res["era_note"]
    assert res["params"] == {"entry_score": 65.0, "exit_score": 45.0, "horizon_days": 20}

    # Chronological splits & Vault lock
    assert set(res["splits"].keys()) == {"train", "val", "vault"}
    assert res["splits"]["train"]["locked"] is False
    assert res["splits"]["val"]["locked"] is False
    assert res["splits"]["vault"]["locked"] is True
    assert res["splits"]["train"]["end"] < res["splits"]["val"]["start"]
    assert res["splits"]["val"]["end"] < res["splits"]["vault"]["start"]
    assert res["splits"]["vault"]["rows"] > 200

    # Versions BH / V1 / V2 / V3 and strict unit convention
    assert [v["id"] for v in res["versions"]] == ["bh", "v1", "v2", "v3"]
    for v in res["versions"]:
        assert v["verdict"] in {
            "benchmark",
            "champion",
            "promoted_candidate",
            "rejected_overfit",
            "observe",
        }
        for sp in ("train", "val", "vault"):
            m = v[sp]
            assert math.isclose(m["ann_return_pct"], m["ann_return"] * 100.0, abs_tol=0.05)
            assert math.isclose(m["cum_return_pct"], m["cum_return"] * 100.0, abs_tol=0.05)
            assert math.isclose(m["max_drawdown_pct"], m["max_drawdown"] * 100.0, abs_tol=0.05)
            assert m["max_drawdown"] <= 0.0
            assert 0.0 <= m["exposure_pct"] <= 100.0
            assert isinstance(m["decision_count"], int)

    # Red-Team critiques on 2024 Validation
    assert len(res["redteam_critiques"]) >= 2
    for rt in res["redteam_critiques"]:
        assert "2024-" in rt["start_date"]
        assert len(rt["pit_evidence"]) >= 3
        assert rt["addressed_by"]

    # 4-panel proof
    fp = res["four_panel"]
    assert [t["tier"] for t in fp["tier_bars"]] == ["<60", "60-79", "80+"]
    assert len(fp["return_hist"]["bins"]) >= 5
    assert len(fp["yearly_stability"]) >= 7
    assert len(fp["case_cards"]) == 6
    for card in fp["case_cards"]:
        assert card["outcome"] in {"win", "loss", "avoided"}
        assert len(card["sparkline"]) >= 3

    # Curves & timing waves
    assert len(res["kline_series"]) == len(res["equity_curves"])
    assert 100 <= len(res["kline_series"]) <= 500
    assert len(res["timing_waves"]) >= 5
    for w in res["timing_waves"]:
        assert len(w["pit_factors"]) >= 3

    # Honest metadata & payload/latency budgets
    meta = res["honest_meta"]
    assert meta["cost_bps"] == 0
    assert meta["pit_lag_days"] == 1
    assert meta["vault_locked"] is True
    assert meta["token_cost_cny"] == 0.0
    assert meta["rows_used"] >= 2000
    assert meta["elapsed_ms"] < 1000.0
    assert meta["share_coverage"]

    payload_bytes = len(json.dumps(res, ensure_ascii=False).encode("utf-8"))
    assert payload_bytes < 180_000

    # Extra sanity assertions when running against real WorkDisk lake
    if is_real:
        assert meta["date_range"] == "2018-01-02 .. 2026-12-31"
        assert "510300.SH" in meta["share_coverage"]
        vmap = {v["id"]: v for v in res["versions"]}
        assert vmap["v2"]["verdict"] == "rejected_overfit"
        assert vmap["v3"]["verdict"] == "promoted_candidate"
        assert vmap["v3"]["vault"]["ann_return"] > vmap["v1"]["vault"]["ann_return"]
        assert vmap["v3"]["vault"]["max_drawdown"] > vmap["bh"]["vault"]["max_drawdown"]


def test_pilot_b_zero_lookahead_future_vault_mutation(tmp_path: Path) -> None:
    """Wildly mutating all 2026 data must NOT alter any signal or NAV <= 2025-12-31."""
    etf_p, reg_p, _ = _resolve_test_paths(tmp_path)

    etf_df = pl.read_parquet(etf_p)
    reg_df = pl.read_parquet(reg_p)

    # Mutate EVERY numeric column on trade_date >= 2026-01-01
    etf_mut = etf_df.with_columns(
        [
            pl.when(pl.col("trade_date") >= "2026-01-01")
            .then(pl.col("close") * 4.5 + 1.23)
            .otherwise(pl.col("close"))
            .alias("close"),
            pl.when(pl.col("trade_date") >= "2026-01-01")
            .then(pl.col("adj_nav") * 4.5 + 1.23)
            .otherwise(pl.col("adj_nav"))
            .alias("adj_nav"),
            pl.when(pl.col("trade_date") >= "2026-01-01")
            .then(pl.col("nav_or_close") * 4.5 + 1.23)
            .otherwise(pl.col("nav_or_close"))
            .alias("nav_or_close"),
            pl.when(pl.col("trade_date") >= "2026-01-01")
            .then(pl.col("shares") * 3.0)
            .otherwise(pl.col("shares"))
            .alias("shares"),
            pl.when(pl.col("trade_date") >= "2026-01-01")
            .then(pl.col("aum_cny") * 9.0)
            .otherwise(pl.col("aum_cny"))
            .alias("aum_cny"),
            pl.when(pl.col("trade_date") >= "2026-01-01")
            .then(-pl.col("est_net_flow_cny") * 8.0 + 5.0e11)
            .otherwise(pl.col("est_net_flow_cny"))
            .alias("est_net_flow_cny"),
        ]
    )
    reg_mut = reg_df.with_columns(
        pl.when(pl.col("trade_date") >= "2026-01-01")
        .then(pl.lit(99.0))
        .otherwise(pl.col("erp_spread"))
        .alias("erp_spread")
    )

    mut_etf_p = tmp_path / "etf_mut.parquet"
    mut_reg_p = tmp_path / "reg_mut.parquet"
    etf_mut.write_parquet(mut_etf_p)
    reg_mut.write_parquet(mut_reg_p)

    # 1) Daily signal & position arrays bit-for-bit equality <= 2025-12-31
    panel_orig = _load_panel_arrays(etf_p, reg_p)
    panel_mut = _load_panel_arrays(mut_etf_p, mut_reg_p)
    sig_orig = compute_pilot_b_signals(panel_orig)
    sig_mut = compute_pilot_b_signals(panel_mut)

    pre2026 = np.array(panel_orig["dates"]) <= "2025-12-31"
    assert int(np.sum(pre2026)) > 1500
    for key in ("v1_score", "v2_score", "v3_score", "v1_pos", "v2_pos", "v3_pos"):
        np.testing.assert_array_equal(sig_orig[key][pre2026], sig_mut[key][pre2026])

    # 2) End-to-end payload Train/Val metrics, Red-Team critiques, and <=2025 curves identical
    res_orig = run_pilot_b(etf_shares_path=etf_p, regime_path=reg_p)
    res_mut = run_pilot_b(etf_shares_path=mut_etf_p, regime_path=mut_reg_p)

    for v_o, v_m in zip(res_orig["versions"], res_mut["versions"], strict=True):
        assert v_o["train"] == v_m["train"]
        assert v_o["val"] == v_m["val"]

    assert res_orig["redteam_critiques"] == res_mut["redteam_critiques"]

    eq_orig_pre = [p for p in res_orig["equity_curves"] if p["date"] <= "2025-12-31"]
    eq_mut_pre = [p for p in res_mut["equity_curves"] if p["date"] <= "2025-12-31"]
    assert len(eq_orig_pre) == len(eq_mut_pre)
    for p_o, p_m in zip(eq_orig_pre, eq_mut_pre, strict=True):
        assert p_o["date"] == p_m["date"]
        assert p_o["bh_nav"] == p_m["bh_nav"]
        assert p_o["v1_nav"] == p_m["v1_nav"]
        assert p_o["v2_nav"] == p_m["v2_nav"]
        assert p_o["v3_nav"] == p_m["v3_nav"]


def test_pilot_b_strict_t_minus_1_lag_on_single_day_shock(tmp_path: Path) -> None:
    """Injecting a massive flow shock on day T must NOT change day T's trading position."""
    etf_p, reg_p = _make_ci_fixture_parquets(tmp_path)
    panel_base = _load_panel_arrays(etf_p, reg_p)
    sig_base = compute_pilot_b_signals(panel_base)

    # Pick a quiet day T in 2024 where base v1_pos[T] == 0
    target_idx = next(
        i
        for i, d in enumerate(panel_base["dates"])
        if d >= "2024-04-15" and sig_base["v1_pos"][i] == 0.0 and sig_base["v1_score"][i] < 60.0
    )
    target_date = panel_base["dates"][target_idx]

    etf_shock = pl.read_parquet(etf_p).with_columns(
        pl.when(pl.col("trade_date") == target_date)
        .then(pl.lit(5.0e11))
        .otherwise(pl.col("est_net_flow_cny"))
        .alias("est_net_flow_cny")
    )
    shock_p = tmp_path / "etf_shock.parquet"
    etf_shock.write_parquet(shock_p)

    panel_shock = _load_panel_arrays(shock_p, reg_p)
    sig_shock = compute_pilot_b_signals(panel_shock)

    # Score at end of day T jumps sharply, YET position on day T is strictly unchanged!
    assert sig_shock["v1_score"][target_idx] > sig_base["v1_score"][target_idx] + 20.0
    assert sig_shock["v1_pos"][target_idx] == sig_base["v1_pos"][target_idx]
    assert sig_shock["v2_pos"][target_idx] == sig_base["v2_pos"][target_idx]
    assert sig_shock["v3_pos"][target_idx] == sig_base["v3_pos"][target_idx]
    # Next trading day T+1 responds to day T's shock
    assert sig_shock["v1_pos"][target_idx + 1] == 1.0


def test_pilot_b_interactive_rerun_params_and_clamping(tmp_path: Path) -> None:
    etf_p, reg_p, _ = _resolve_test_paths(tmp_path)

    res_default = run_pilot_b(
        entry_score=65.0, exit_score=45.0, horizon_days=20, etf_shares_path=etf_p, regime_path=reg_p
    )
    res_strict = run_pilot_b(
        entry_score=80.0, exit_score=35.0, horizon_days=60, etf_shares_path=etf_p, regime_path=reg_p
    )

    assert res_strict["params"] == {"entry_score": 80.0, "exit_score": 35.0, "horizon_days": 60}
    assert res_strict["honest_meta"]["elapsed_ms"] < 1000.0
    v1_def = next(v for v in res_default["versions"] if v["id"] == "v1")
    v1_str = next(v for v in res_strict["versions"] if v["id"] == "v1")
    assert v1_def["train"]["exposure_pct"] != v1_str["train"]["exposure_pct"]

    # Out-of-bounds exit_score >= entry_score gets safely clamped below entry_score
    res_clamped = run_pilot_b(
        entry_score=50.0, exit_score=70.0, horizon_days=5, etf_shares_path=etf_p, regime_path=reg_p
    )
    assert res_clamped["params"]["exit_score"] < res_clamped["params"]["entry_score"]


def test_pilot_b_ci_fixture_fallback_runs_cleanly(tmp_path: Path) -> None:
    """Ensure the CI fixture path works cleanly even without WorkDisk mounted."""
    etf_p, reg_p = _make_ci_fixture_parquets(tmp_path)
    res = run_pilot_b(etf_shares_path=etf_p, regime_path=reg_p)
    assert res["pilot_id"] == PILOT_ID
    assert len(res["versions"]) == 4
    assert len(res["four_panel"]["case_cards"]) == 6
    assert res["honest_meta"]["cost_bps"] == 0
    assert res["honest_meta"]["vault_locked"] is True


def test_pilot_b_missing_parquet_raises_clean_error(tmp_path: Path) -> None:
    with pytest.raises(PilotBDataError, match="not found"):
        run_pilot_b(etf_shares_path=tmp_path / "does_not_exist.parquet")
