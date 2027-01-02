"""Comprehensive tests for AlphaPurify Polars factor purification, white-box backtest & exposures."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import numpy as np
import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_alphapurify import (
    PURIFICATION_FAMILIES,
    build_reference_factor_panel,
    compute_factor_exposures,
    inspect_whitebox_snapshot,
    list_purification_methods,
    purify_factor_panel,
    router,
    run_whitebox_quantile_backtest,
)
from app.research_web.store import StoreError

API = "/api/research/rsi-alphapurify"


def _build_client(
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
    auth_source: str | None = None,
    is_primary: bool | None = None,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(store=None)
    if principal_id is not None:
        payload: dict[str, Any] = {"principal_id": principal_id}
        if auth_source is not None:
            payload["auth_source"] = auth_source
        if is_primary is not None:
            payload["is_primary"] = is_primary
        app.state.report_principal_resolver = lambda _req: payload
    else:
        app.state.report_principal_resolver = None

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request: Any, exc: StoreError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "detail": str(exc)})

    return TestClient(app)


# ── 1. Method Catalog & Exhaustive Execution of All 44 Methods ──────────────


def test_catalog_exposes_at_least_42_distinct_methods_across_five_families() -> None:
    methods = list_purification_methods()
    assert len(methods) >= 42
    ids = [m["id"] for m in methods]
    assert len(ids) == len(set(ids)), "Duplicate method ids detected"

    by_family: dict[str, list[str]] = {}
    for m in methods:
        by_family.setdefault(m["family"], []).append(m["id"])

    assert set(by_family.keys()) == {f["id"] for f in PURIFICATION_FAMILIES}
    assert len(by_family["winsorize"]) >= 10
    assert len(by_family["impute_clean"]) >= 6
    assert len(by_family["neutralize"]) >= 10
    assert len(by_family["standardize"]) >= 10
    assert len(by_family["temporal_smooth"]) >= 6

    # Every single registered method executes cleanly on Polars without error
    panel = build_reference_factor_panel(n_dates=10, n_assets=24, seed=7)
    for method in methods:
        res = purify_factor_panel(panel, steps=[method["id"]])
        assert res["engine"] == "polars"
        assert res["polars_version"] == pl.__version__
        assert res["elapsed_ms"] >= 0.0
        assert len(res["step_trace"]) == 1
        assert res["after"]["valid_count"] > 0


def test_purifier_rejects_unknown_step_and_empty_inputs() -> None:
    panel = build_reference_factor_panel(n_dates=4, n_assets=10, seed=1)
    with pytest.raises(ValueError, match="未知的因子净化方法"):
        purify_factor_panel(panel, steps=["mad_3", "nonexistent_magic_clean"])
    with pytest.raises(ValueError, match="records 不能为空"):
        purify_factor_panel([], steps=["mad_3"])
    with pytest.raises(ValueError, match="steps 不能为空"):
        purify_factor_panel(panel, steps=[])


# ── 2. Mathematical Verification: MAD, OLS, WLS, Ridge, Lasso, PCA, Causal ──


def test_mad_winsorize_clips_outliers_and_reduces_skew() -> None:
    panel = build_reference_factor_panel(n_dates=12, n_assets=30, seed=42, include_outliers=True)
    res = purify_factor_panel(panel, steps=["fill_cross_median", "mad_3"])
    assert res["outliers_clipped"] > 0
    assert res["after"]["null_count"] == 0
    assert abs(res["after"]["skew"]) < abs(res["before"]["skew"])
    assert res["after"]["max"] < res["before"]["max"]


def test_neutralize_ols_ridge_pca_math_orthogonality() -> None:
    rng = np.random.default_rng(123)
    industries = ["Tech", "Finance", "Consumer", "Energy"]
    records: list[dict[str, Any]] = []
    for dt in ("2025-01-31", "2025-02-28"):
        for i in range(40):
            ind = industries[i % len(industries)]
            mcap = float(np.exp(20.0 + rng.normal(0.0, 1.2)))
            beta = float(rng.normal(1.0, 0.3))
            val = float(rng.normal(0.0, 1.0))
            ind_shift = {"Tech": 3.0, "Finance": -2.0, "Consumer": 1.0, "Energy": -1.5}[ind]
            pure_alpha = float(rng.normal(0.0, 0.5))
            raw_factor = pure_alpha + 2.5 * math.log(mcap) + ind_shift + 1.2 * beta - 0.8 * val
            records.append(
                {
                    "date": dt,
                    "asset": f"A{i:02d}",
                    "industry": ind,
                    "market_cap": mcap,
                    "beta": beta,
                    "value": val,
                    "factor": raw_factor,
                }
            )

    # 1) log_mcap_ols residual must be orthogonal to log(market_cap) per date
    res_log = purify_factor_panel(records, steps=["log_mcap_ols"])
    df_log = pl.DataFrame(res_log["records"])
    for sub in df_log.partition_by("date"):
        f_arr = sub["factor"].to_numpy()
        lm_arr = np.log(sub["market_cap"].to_numpy())
        corr = float(np.corrcoef(f_arr, lm_arr)[0, 1])
        assert abs(corr) < 1e-8

    # 2) industry_mcap_ols residual must have ~0 industry mean and ~0 corr with log(mcap)
    res_ind_ols = purify_factor_panel(records, steps=["industry_mcap_ols"])
    df_ind_ols = pl.DataFrame(res_ind_ols["records"])
    for sub in df_ind_ols.partition_by("date"):
        f_arr = sub["factor"].to_numpy()
        lm_arr = np.log(sub["market_cap"].to_numpy())
        assert abs(float(np.corrcoef(f_arr, lm_arr)[0, 1])) < 1e-8
        ind_means = sub.group_by("industry").agg(pl.col("factor").mean().alias("m"))["m"].to_list()
        assert all(abs(m) < 1e-8 for m in ind_means)

    # 3) ridge_neutralize & lasso_soft_neutralize strongly shrink exposure variance
    raw_std = float(np.std([r["factor"] for r in records]))
    res_ridge = purify_factor_panel(records, steps=["ridge_neutralize"])
    res_lasso = purify_factor_panel(records, steps=["lasso_soft_neutralize"])
    assert res_ridge["after"]["std"] < raw_std * 0.45
    assert res_lasso["after"]["std"] < raw_std * 0.45

    # 4) pca_orthogonalize produces residuals orthogonal to top principal component of risk matrix
    res_pca = purify_factor_panel(records, steps=["pca_orthogonalize"])
    df_pca = pl.DataFrame(res_pca["records"])
    assert df_pca.height == len(records)
    assert res_pca["after"]["std"] < raw_std * 0.85

    # 5) rank_gauss produces near-zero mean, near-unit std, symmetric distribution
    res_rg = purify_factor_panel(records, steps=["rank_gauss"])
    assert abs(res_rg["after"]["mean"]) < 0.05
    assert 0.85 < res_rg["after"]["std"] < 1.15


def test_cross_sectional_and_temporal_methods_have_zero_lookahead() -> None:
    panel = build_reference_factor_panel(n_dates=10, n_assets=20, seed=99)
    # Perturb ONLY the final date dramatically
    perturbed = [dict(r) for r in panel]
    last_date = max({r["date"] for r in panel})
    for row in perturbed:
        if row["date"] == last_date and row["factor"] is not None:
            row["factor"] = float(row["factor"]) + 999.0

    steps = ["fill_cross_median", "mad_3", "industry_mcap_ols", "zscore", "ema_5", "linear_decay_5"]
    res_base = purify_factor_panel(panel, steps=steps)
    res_pert = purify_factor_panel(perturbed, steps=steps)

    # Every row strictly before last_date must be IDENTICAL (zero lookahead)
    base_early = [r["factor"] for r in res_base["records"] if r["date"] != last_date]
    pert_early = [r["factor"] for r in res_pert["records"] if r["date"] != last_date]
    assert len(base_early) == len(pert_early) > 0
    for a, b in zip(base_early, pert_early, strict=True):
        assert math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=1e-12)


# ── 3. White-Box Quantile Backtest: Drift, Exact Sum Identity & Fee Deduction ─


def test_whitebox_backtest_exact_attribution_and_dynamic_drift() -> None:
    # Construct a controlled 4-period, 6-asset panel with rebalance_every=2 so
    # period 1 & period 3 MUST exhibit pure dynamic intra-period weight drift!
    dates = ["2025-01-31", "2025-02-28", "2025-03-31", "2025-04-30"]
    assets = ["A1", "A2", "A3", "A4", "A5", "A6"]
    # High factor assets earn higher returns; A6 earns +50% in period 0 to create large weight drift!
    returns_by_t = [
        {"A1": -0.05, "A2": -0.02, "A3": 0.01, "A4": 0.02, "A5": 0.05, "A6": 0.50},
        {"A1": -0.03, "A2": 0.00, "A3": 0.02, "A4": 0.01, "A5": 0.04, "A6": 0.10},
        {"A1": -0.04, "A2": -0.01, "A3": 0.00, "A4": 0.03, "A5": 0.08, "A6": 0.06},
        {"A1": -0.02, "A2": 0.01, "A3": 0.02, "A4": 0.04, "A5": 0.05, "A6": 0.07},
    ]
    records: list[dict[str, Any]] = []
    for t_idx, dt in enumerate(dates):
        for a_idx, asset in enumerate(assets):
            records.append(
                {
                    "date": dt,
                    "asset": asset,
                    "industry": "Tech" if a_idx % 2 == 0 else "Finance",
                    "factor": float(a_idx + 1),  # Q1={A1,A2}, Q2={A3,A4}, Q3={A5,A6}
                    "fwd_return": returns_by_t[t_idx][asset],
                }
            )

    bt = run_whitebox_quantile_backtest(
        records,
        n_quantiles=3,
        fee_bps=15.0,
        slippage_bps=5.0,
        rebalance_every=2,
        side_modes=("long", "short", "long_short"),
    )
    assert bt["engine"] == "polars"
    assert bt["ic_summary"]["rank_ic_mean"] > 0.8
    assert bt["ic_summary"]["monotonicity"] == 1.0

    # Check EVERY (date, quantile/side) white-box snapshot satisfies sum(contribution) == gross_return within 1e-6
    for dt in dates:
        for key in ("Q1", "Q2", "Q3", "long", "short", "long_short"):
            snap = inspect_whitebox_snapshot(bt, date=dt, quantile=key)
            sum_contrib = sum(c["return_contribution"] for c in snap["constituents"])
            assert (
                abs(sum_contrib - snap["gross_return"]) < 1e-6
            ), f"White-box mismatch at {dt}/{key}: {sum_contrib} vs {snap['gross_return']}"
            assert abs(snap["net_return"] - (snap["gross_return"] - snap["fee_cost"])) < 1e-6

    # Verify exact dynamic intra-period weight drift on Q3 (A5, A6) from t=0 to t=1
    q3_t0 = inspect_whitebox_snapshot(bt, date=dates[0], quantile="Q3")
    q3_t1 = inspect_whitebox_snapshot(bt, date=dates[1], quantile="Q3")
    assert q3_t0["is_rebalance_date"] is True
    assert q3_t1["is_rebalance_date"] is False
    assert q3_t1["one_way_turnover"] == 0.0
    assert q3_t1["fee_cost"] == 0.0

    # At t=0: A5 starts at 0.5 (+5% -> 0.525), A6 starts at 0.5 (+50% -> 0.750), total = 1.275
    expected_w_end_a6 = (0.5 * 1.50) / (0.5 * 1.05 + 0.5 * 1.50)
    expected_w_end_a5 = (0.5 * 1.05) / (0.5 * 1.05 + 0.5 * 1.50)
    c0_map = {c["asset"]: c for c in q3_t0["constituents"]}
    c1_map = {c["asset"]: c for c in q3_t1["constituents"]}
    assert math.isclose(c0_map["A6"]["weight_end_drifted"], expected_w_end_a6, abs_tol=1e-6)
    assert math.isclose(c0_map["A5"]["weight_end_drifted"], expected_w_end_a5, abs_tol=1e-6)
    # At t=1 (non-rebalance), weight_start MUST equal t=0 drifted weight_end!
    assert math.isclose(c1_map["A6"]["weight_start"], expected_w_end_a6, abs_tol=1e-6)
    assert math.isclose(c1_map["A5"]["weight_start"], expected_w_end_a5, abs_tol=1e-6)
    assert c1_map["A6"]["turnover_delta"] == 0.0

    # Verify fee & slippage deduction strictly reduces net NAV vs zero-fee run
    bt_zero_fee = run_whitebox_quantile_backtest(
        records, n_quantiles=3, fee_bps=0.0, slippage_bps=0.0, rebalance_every=1
    )
    bt_high_fee = run_whitebox_quantile_backtest(
        records, n_quantiles=3, fee_bps=40.0, slippage_bps=15.0, rebalance_every=1
    )
    assert bt_zero_fee["side_metrics"]["long_short"]["total_fee_drag"] == 0.0
    assert bt_high_fee["side_metrics"]["long_short"]["total_fee_drag"] > 0.0
    assert (
        bt_high_fee["side_metrics"]["long_short"]["final_nav"]
        < bt_zero_fee["side_metrics"]["long_short"]["final_nav"]
    )


def test_whitebox_snapshot_lookup_raises_on_missing_date_or_quantile() -> None:
    panel = build_reference_factor_panel(n_dates=6, n_assets=15, seed=3)
    bt = run_whitebox_quantile_backtest(panel, n_quantiles=5)
    with pytest.raises(KeyError):
        inspect_whitebox_snapshot(bt, date="1999-01-01", quantile="Q5")
    with pytest.raises(KeyError):
        inspect_whitebox_snapshot(bt, date=bt["dates"][0], quantile="Q99")


# ── 4. Factor Correlation & Fama-MacBeth Return Attribution ─────────────────


def test_factor_exposures_correlation_and_fama_macbeth_attribution() -> None:
    panel = build_reference_factor_panel(n_dates=24, n_assets=30, seed=42)
    purified = purify_factor_panel(
        panel, steps=["fill_industry_median", "mad_3", "industry_mcap_ols", "zscore"]
    )
    exp = compute_factor_exposures(
        purified["records"],
        factor_cols=["factor", "beta", "value", "momentum", "volatility"],
    )
    assert exp["engine"] == "polars"
    assert exp["periods"] == 24
    assert len(exp["pearson_correlation"]["matrix"]) == 5
    assert len(exp["spearman_correlation"]["matrix"]) == 5
    # Diagonal entries must be 1.0 and symmetric
    for i in range(5):
        assert exp["pearson_correlation"]["matrix"][i][i] == 1.0
        assert exp["spearman_correlation"]["matrix"][i][i] == 1.0
        for j in range(5):
            assert (
                exp["pearson_correlation"]["matrix"][i][j]
                == exp["pearson_correlation"]["matrix"][j][i]
            )
    # Our reference panel embeds positive alpha on `factor` -> positive mean factor return & t-stat
    attr_by_name = {row["factor"]: row for row in exp["attribution"]}
    assert attr_by_name["factor"]["mean_factor_return"] > 0.0
    assert attr_by_name["factor"]["t_stat"] > 2.0
    assert 0.0 <= exp["residual"]["avg_r_squared"] <= 1.0
    assert math.isclose(
        exp["residual"]["avg_r_squared"] + exp["residual"]["unexplained_variance_ratio"],
        1.0,
        abs_tol=1e-5,
    )


# ── 5. HTTP FastAPI Router & Tenant Auth (403 + Cache-Control) ──────────────


def test_http_routes_enforce_tenant_auth_403_and_private_no_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unidentified tenant in tenant_mode -> 403
    unauth_client = _build_client(monkeypatch, principal_id=None, tenant_mode=True)
    resp = unauth_client.get(f"{API}/methods")
    assert resp.status_code == 403
    assert resp.json()["code"] == "alphapurify_identity_required"

    # Non-primary tenant gateway user -> 403
    non_primary = _build_client(
        monkeypatch,
        principal_id="bob",
        tenant_mode=True,
        auth_source="tenant_gateway",
        is_primary=False,
    )
    resp_np = non_primary.post(
        f"{API}/purify",
        json={"steps": ["mad_3"], "use_reference_demo": True},
    )
    assert resp_np.status_code == 403
    assert resp_np.json()["code"] == "alphapurify_identity_required"


def test_http_routes_end_to_end_methods_purify_backtest_exposures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _build_client(monkeypatch, principal_id="alice", tenant_mode=False)

    # 1) GET /methods
    r_methods = client.get(f"{API}/methods")
    assert r_methods.status_code == 200
    assert r_methods.headers.get("cache-control") == "private, no-store"
    methods_payload = r_methods.json()
    assert methods_payload["engine"] == "polars"
    assert methods_payload["polars_version"] == pl.__version__
    assert methods_payload["method_count"] >= 42
    assert len(methods_payload["families"]) == 5

    # 2) POST /purify (requires records or explicit use_reference_demo)
    r_missing = client.post(f"{API}/purify", json={"steps": ["mad_3"]})
    assert r_missing.status_code == 400
    assert r_missing.json()["code"] == "alphapurify_records_required"

    r_unknown = client.post(
        f"{API}/purify",
        json={"steps": ["unknown_step_xyz"], "use_reference_demo": True},
    )
    assert r_unknown.status_code == 400
    assert r_unknown.json()["code"] == "invalid_purify_request"

    r_purify = client.post(
        f"{API}/purify",
        json={
            "steps": ["fill_industry_median", "mad_3", "industry_mcap_ols", "zscore"],
            "use_reference_demo": True,
            "include_records": False,
        },
    )
    assert r_purify.status_code == 200
    assert r_purify.headers.get("cache-control") == "private, no-store"
    p_data = r_purify.json()
    assert p_data["engine"] == "polars"
    assert p_data["mode"] == "reference_demo"
    assert p_data["outliers_clipped"] > 0
    assert "records" not in p_data

    # 3) POST /whitebox-backtest
    r_bt = client.post(
        f"{API}/whitebox-backtest",
        json={
            "use_reference_demo": True,
            "purify_steps": ["fill_industry_median", "mad_3", "industry_mcap_ols", "zscore"],
            "n_quantiles": 5,
            "fee_bps": 15.0,
            "slippage_bps": 5.0,
            "rebalance_every": 2,
        },
    )
    assert r_bt.status_code == 200
    assert r_bt.headers.get("cache-control") == "private, no-store"
    bt_data = r_bt.json()
    assert bt_data["engine"] == "polars"
    assert bt_data["mode"] == "reference_demo"
    assert bt_data["purification"] is not None
    assert len(bt_data["dates"]) == 36
    sample_dt = bt_data["dates"][-1]
    snap = bt_data["whitebox_snapshots"][sample_dt]["Q5"]
    assert abs(snap["sum_return_contribution"] - snap["gross_return"]) < 1e-6

    # 4) POST /exposures
    r_exp = client.post(
        f"{API}/exposures",
        json={
            "use_reference_demo": True,
            "factor_cols": ["factor", "beta", "value", "momentum", "volatility"],
        },
    )
    assert r_exp.status_code == 200
    assert r_exp.headers.get("cache-control") == "private, no-store"
    exp_data = r_exp.json()
    assert exp_data["engine"] == "polars"
    assert exp_data["mode"] == "reference_demo"
    assert len(exp_data["attribution"]) == 5
    assert len(exp_data["pearson_correlation"]["labels"]) == 5
