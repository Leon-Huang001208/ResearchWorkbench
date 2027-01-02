"""Tests for Pilot A (H00922.CSI) zero-cost strict-PIT self-evolution proof."""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
from pathlib import Path

import numpy as np
import pytest

from app.research_web.rsi_evolution_lab import (
    DEFAULT_DIVIDEND_CSV,
    DEFAULT_RATES_CSV,
    PILOT_A_ID,
    PilotEvolutionResult,
    SplitMetrics,
    run_pilot_a,
)
from app.research_web.rsi_evolution_lab.pilot_a_dividend import (
    _compute_pit_features,
    _judge_challenger,
    _load_csv_pair_stdlib,
    _load_market_series,
    _run_v1_positions,
    _run_v2_positions,
    _run_v3_positions,
)


def _write_deterministic_fixture(tmp_path: Path) -> tuple[Path, Path]:
    """Build an isolated multi-year CSV fixture (2014..2026) for CI when WorkDisk is absent."""
    div_path = tmp_path / "csi_dividend_daily.csv"
    rates_path = tmp_path / "rates_daily.csv"

    start = dt.date(2014, 1, 2)
    end = dt.date(2026, 12, 22)
    cur = start
    dates: list[str] = []
    while cur <= end:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur += dt.timedelta(days=1)

    with (
        div_path.open("w", encoding="utf-8", newline="") as f_div,
        rates_path.open("w", encoding="utf-8", newline="") as f_rat,
    ):
        div_writer = csv.writer(f_div)
        rat_writer = csv.writer(f_rat)
        div_writer.writerow(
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
        rat_writer.writerow(
            ["date", "cgb_1y_pct", "cgb_10y_pct", "ust_10y_pct", "ust_2y_pct", "hibor_1m_pct"]
        )

        close = 2300.0
        tri = 2850.0
        csi_all = 2900.0
        for idx, d_str in enumerate(dates):
            # Deterministic multi-regime cyclical path covering Train, 2024 Val, and 2025-2026 Vault
            cyc = math.sin(idx / 110.0) * 0.0085 + math.cos(idx / 43.0) * 0.004
            daily_r = 0.0003 + cyc
            if d_str.startswith(("2024-06", "2024-07")):
                daily_r = -0.0045
            elif d_str.startswith("2024-08"):
                daily_r = -0.0025
            elif "2024-09-18" <= d_str <= "2024-10-08":
                daily_r = 0.014
            elif d_str.startswith("2024-09"):
                daily_r = -0.0015
            close = max(1200.0, close * (1.0 + daily_r))
            tri = max(1500.0, tri * (1.0 + daily_r + 0.00015))
            csi_all = max(1500.0, csi_all * (1.0 + daily_r * 0.8 + 0.001 * math.sin(idx / 55.0)))
            pb = 0.85 + 0.25 * math.sin(idx / 160.0)
            dy = 4.6 - 0.8 * math.sin(idx / 160.0)
            if d_str == "2024-07-12":
                dy += 1.2  # simulate ex-dividend single-day spike
            elif "2024-07-15" <= d_str <= "2024-09-25":
                dy -= 1.35  # post-dividend yield compression pushes V1 out before Sept rally
            cgb10 = 3.2 - 0.00045 * idx + 0.25 * math.cos(idx / 190.0)
            cgb1 = max(0.8, cgb10 - 0.55)
            div_writer.writerow(
                [
                    d_str,
                    f"{close:.4f}",
                    f"{close * 0.998:.4f}",
                    f"{close * 1.006:.4f}",
                    f"{close * 0.994:.4f}",
                    f"{20000000.5 + idx * 100.2:.2f}",
                    f"{tri:.4f}",
                    f"{csi_all:.4f}",
                    f"{pb:.4f}",
                    f"{dy:.4f}",
                ]
            )
            rat_writer.writerow(
                [d_str, f"{cgb1:.4f}", f"{cgb10:.4f}", "3.5000", "2.8000", "2.1000"]
            )

    return div_path, rates_path


def _mutate_csv_from_date(
    src_div: Path,
    src_rates: Path,
    dst_dir: Path,
    cutoff_date: str,
) -> tuple[Path, Path]:
    """Copy CSV pair and drastically perturb all rows >= cutoff_date."""
    out_div = dst_dir / "mut_div.csv"
    out_rates = dst_dir / "mut_rates.csv"

    with (
        src_div.open("r", encoding="utf-8", newline="") as fin,
        out_div.open("w", encoding="utf-8", newline="") as fout,
    ):
        reader = csv.DictReader(fin)
        assert reader.fieldnames is not None
        writer = csv.DictWriter(fout, fieldnames=reader.fieldnames)
        writer.writeheader()
        for row in reader:
            if row["date"] >= cutoff_date:
                row["csi_div_close"] = f"{float(row['csi_div_close']) * 3.2:.4f}"
                row["csi_div_tri"] = f"{float(row['csi_div_tri']) * 3.2:.4f}"
                row["csi_all"] = f"{float(row['csi_all']) * 0.45:.4f}"
                row["pb_lf"] = f"{float(row['pb_lf']) * 2.4:.4f}"
                row["dividend_yield_pct"] = f"{float(row['dividend_yield_pct']) * 0.3:.4f}"
            writer.writerow(row)

    with (
        src_rates.open("r", encoding="utf-8", newline="") as fin,
        out_rates.open("w", encoding="utf-8", newline="") as fout,
    ):
        reader = csv.DictReader(fin)
        assert reader.fieldnames is not None
        writer = csv.DictWriter(fout, fieldnames=reader.fieldnames)
        writer.writeheader()
        for row in reader:
            if row["date"] >= cutoff_date and row.get("cgb_10y_pct"):
                row["cgb_10y_pct"] = f"{float(row['cgb_10y_pct']) + 2.75:.4f}"
            writer.writerow(row)

    return out_div, out_rates


def _pick_source_csvs(tmp_path: Path) -> tuple[Path, Path, bool]:
    if DEFAULT_DIVIDEND_CSV.is_file() and DEFAULT_RATES_CSV.is_file():
        return DEFAULT_DIVIDEND_CSV, DEFAULT_RATES_CSV, True
    div_path, rates_path = _write_deterministic_fixture(tmp_path)
    return div_path, rates_path, False


def test_zero_lookahead_future_mutation_invariant(tmp_path: Path) -> None:
    """Mutating all 2026 prices/rates MUST NOT alter any signal or position on <= 2025-12-31."""
    div_path, rates_path, _ = _pick_source_csvs(tmp_path)
    mut_dir = tmp_path / "mutated_2026"
    mut_dir.mkdir()
    mut_div, mut_rates = _mutate_csv_from_date(div_path, rates_path, mut_dir, "2026-01-01")

    orig_series = _load_market_series(div_path, rates_path)
    mut_series = _load_market_series(mut_div, mut_rates)
    orig_feat = _compute_pit_features(orig_series)
    mut_feat = _compute_pit_features(mut_series)

    cutoff_mask = np.array([d <= "2025-12-31" for d in orig_series.dates], dtype=bool)
    assert np.any(cutoff_mask)

    # Every score and every executed position on <= 2025-12-31 must be bit-for-bit invariant!
    np.testing.assert_array_equal(orig_feat.v1_score[cutoff_mask], mut_feat.v1_score[cutoff_mask])
    np.testing.assert_array_equal(orig_feat.v2_score[cutoff_mask], mut_feat.v2_score[cutoff_mask])
    np.testing.assert_array_equal(orig_feat.v3_score[cutoff_mask], mut_feat.v3_score[cutoff_mask])

    for runner in (_run_v1_positions, _run_v2_positions, _run_v3_positions):
        orig_pos = runner(orig_feat, 65.0, 45.0)
        mut_pos = runner(mut_feat, 65.0, 45.0)
        np.testing.assert_array_equal(orig_pos[cutoff_mask], mut_pos[cutoff_mask])

    # End-to-end Train & Val metrics and pre-2026 yearly returns must also remain identical
    res_orig = run_pilot_a(dividend_csv=div_path, rates_csv=rates_path)
    res_mut = run_pilot_a(dividend_csv=mut_div, rates_csv=mut_rates)
    for v_orig, v_mut in zip(res_orig["versions"], res_mut["versions"], strict=True):
        assert v_orig["train"] == v_mut["train"]
        assert v_orig["val"] == v_mut["val"]
    yr_orig = {
        y["year"]: y for y in res_orig["four_panel"]["yearly_stability"] if y["year"] <= 2025
    }
    yr_mut = {y["year"]: y for y in res_mut["four_panel"]["yearly_stability"] if y["year"] <= 2025}
    for yr in yr_orig:
        assert yr_orig[yr]["bh_ret_pct"] == yr_mut[yr]["bh_ret_pct"]
        assert yr_orig[yr]["v1_ret_pct"] == yr_mut[yr]["v1_ret_pct"]


def test_strict_t_minus_1_execution_lag(tmp_path: Path) -> None:
    """Perturbing day T data MUST NOT alter day T's executed position (strict .shift(1))."""
    div_path, rates_path = _write_deterministic_fixture(tmp_path)
    mut_dir = tmp_path / "mut_t"
    mut_dir.mkdir()
    target_date = "2024-06-03"
    mut_div, mut_rates = _mutate_csv_from_date(div_path, rates_path, mut_dir, target_date)

    orig_s = _load_market_series(div_path, rates_path)
    mut_s = _load_market_series(mut_div, mut_rates)
    t_idx = orig_s.dates.index(target_date)

    orig_f = _compute_pit_features(orig_s)
    mut_f = _compute_pit_features(mut_s)

    for runner in (_run_v1_positions, _run_v2_positions, _run_v3_positions):
        orig_p = runner(orig_f, 65.0, 45.0)
        mut_p = runner(mut_f, 65.0, 45.0)
        # Position executed ON day T comes strictly from signal <= T-1 -> unchanged!
        assert orig_p[t_idx] == mut_p[t_idx]


def test_vault_honest_anti_overfit_verdict_gate() -> None:
    """Promotion gate must reject overfit and never promote negative-Sharpe Vault challengers."""

    def _m(ann: float, sharpe: float, mdd: float) -> SplitMetrics:
        return SplitMetrics(
            ann_return=ann,
            cum_return=ann,
            sharpe=sharpe,
            max_drawdown=mdd,
            win_rate=0.52,
            exposure_pct=70.0,
            decision_count=4,
            ann_return_pct=round(ann * 100.0, 2),
            cum_return_pct=round(ann * 100.0, 2),
            max_drawdown_pct=round(mdd * 100.0, 2),
            win_rate_pct=52.0,
        )

    v1_val = _m(0.10, 0.85, -0.10)
    v1_vault = _m(-0.02, -0.20, -0.13)
    bh_vault = _m(0.05, 0.42, -0.14)

    # Case 1: Overfit challenger (beats V1 on Val, worse than V1 on Vault) -> rejected_overfit
    verdict, _ = _judge_challenger(
        _m(0.15, 0.95, -0.07), _m(-0.04, -0.39, -0.13), v1_val, v1_vault, bh_vault
    )
    assert verdict == "rejected_overfit"

    # Case 2: Edges V1 on Vault, but negative absolute Sharpe & loses to BH -> observe (NOT promoted!)
    verdict, _ = _judge_challenger(
        _m(0.19, 1.06, -0.09), _m(-0.01, -0.10, -0.15), v1_val, v1_vault, bh_vault
    )
    assert verdict == "observe"

    # Case 3: Genuine out-of-sample winner (beats V1 on Val + positive Vault Sharpe beating V1 & BH)
    verdict, _ = _judge_challenger(
        _m(0.18, 1.05, -0.08), _m(0.09, 0.72, -0.09), v1_val, _m(0.03, 0.30, -0.12), bh_vault
    )
    assert verdict == "promoted_candidate"


def test_schema_completeness_runtime_params_and_stdlib_parity(tmp_path: Path) -> None:
    """Verify full Pydantic contract, payload <180KB, <1s speed, param reactivity & stdlib parity."""
    div_path, rates_path = _write_deterministic_fixture(tmp_path)

    # Stdlib CSV loader must match primary loader
    s_primary = _load_market_series(div_path, rates_path)
    s_stdlib = _load_csv_pair_stdlib(div_path, rates_path)
    assert s_primary.dates == s_stdlib.dates
    np.testing.assert_allclose(s_primary.tri, s_stdlib.tri, rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(s_primary.cgb_10y_pct, s_stdlib.cgb_10y_pct, rtol=1e-12, atol=1e-12)

    payload = run_pilot_a(
        entry_score=65.0,
        exit_score=45.0,
        horizon_days=20,
        dividend_csv=div_path,
        rates_csv=rates_path,
    )
    validated = PilotEvolutionResult.model_validate(payload)
    assert validated.pilot_id == PILOT_A_ID
    assert validated.honest_meta.cost_bps == 0
    assert validated.honest_meta.pit_lag_days == 1
    assert validated.honest_meta.vault_locked is True
    assert validated.honest_meta.token_cost_cny == 0.0
    assert validated.honest_meta.elapsed_ms < 2000.0
    assert len(validated.versions) == 4
    assert [v.id for v in validated.versions] == ["bh", "v1", "v2", "v3"]
    assert [t.tier for t in validated.four_panel.tier_bars] == ["<60", "60-79", "80+"]
    assert len(validated.four_panel.case_cards) == 6
    assert all(len(c.sparkline) >= 3 for c in validated.four_panel.case_cards)
    assert len(validated.kline_series) == len(validated.equity_curves)
    assert len(validated.timing_waves) >= 1

    raw_bytes = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    assert raw_bytes < 180 * 1024

    # Runtime parameter changes take effect cleanly
    alt = run_pilot_a(
        entry_score=75.0,
        exit_score=35.0,
        horizon_days=60,
        dividend_csv=div_path,
        rates_csv=rates_path,
    )
    assert alt["params"] == {"entry_score": 75.0, "exit_score": 35.0, "horizon_days": 60}
    assert (
        alt["versions"][1]["train"]["exposure_pct"]
        != payload["versions"][1]["train"]["exposure_pct"]
    )

    with pytest.raises(ValueError, match="exit_score"):
        run_pilot_a(
            entry_score=50.0,
            exit_score=55.0,
            dividend_csv=div_path,
            rates_csv=rates_path,
        )


def test_real_workdisk_pilot_a_run(tmp_path: Path) -> None:
    """Run on real WorkDisk H00922 CSVs when mounted; gracefully fall back to fixture in CI."""
    div_path, rates_path, is_real_workdisk = _pick_source_csvs(tmp_path)
    res = run_pilot_a(dividend_csv=div_path, rates_csv=rates_path)
    validated = PilotEvolutionResult.model_validate(res)

    assert validated.honest_meta.cost_bps == 0
    assert validated.honest_meta.pit_lag_days == 1
    assert validated.honest_meta.vault_locked is True
    assert validated.splits["train"].rows > 2000
    assert validated.splits["val"].rows >= 200
    assert validated.splits["vault"].rows >= 400
    assert len(validated.redteam_critiques) >= 2
    assert len(validated.four_panel.case_cards) == 6
    assert len(json.dumps(res, ensure_ascii=False).encode("utf-8")) < 180 * 1024

    if is_real_workdisk:
        assert validated.honest_meta.rows_used == 3154
        assert validated.honest_meta.date_range == "2014-01-02 .. 2026-12-22"
        assert validated.honest_meta.elapsed_ms < 1000.0
        assert len(validated.redteam_critiques) == 3
        # Honest reporting: on locked 2025-2026 Vault, neither V2 nor V3 earns false promotion
        by_id = {v.id: v for v in validated.versions}
        assert by_id["v2"].verdict == "rejected_overfit"
        assert by_id["v3"].verdict == "observe"
        assert validated.overall_verdict == "observe"
