"""Comprehensive tests for RSI 600 Pillar 4: Strategy Studio, Factor Factory, ML Bench & Sector Rotation."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_strategy_studio import (
    BUILTIN_STRATEGY_PRESETS,
    FactorCatalogStore,
    StrategyStudioStore,
    apply_strategy_patch,
    build_reference_factor_panel,
    build_reference_ml_samples,
    build_reference_sector_panels,
    diff_strategy_versions,
    evaluate_factor_panel,
    project_five_views,
    router,
    run_sector_rotation_backtest,
    run_walkforward_benchmark,
    validate_strategy_dag,
)
from app.research_web.store import Store, StoreError

API = "/api/research/rsi-studio"


def _build_client(
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(store=store)
    app.state.report_principal_resolver = (
        (lambda _req: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "detail": str(exc)})

    return TestClient(app)


# ── 1. Strategy IR, DAG Validation, 5-View Projection & Versioning ────────────


def test_builtin_presets_validate_and_project_five_views() -> None:
    for key in ("dividend_five_dim_v1", "sector_rotation_four_dim_v1"):
        ir = deepcopy(BUILTIN_STRATEGY_PRESETS[key])
        ir["strategy_id"] = key
        val = validate_strategy_dag(ir)
        assert val["valid"] is True, f"{key} validation failed: {val['errors']}"
        assert len(val["topological_order"]) == len(ir["nodes"])

        views = project_five_views(ir)
        assert set(views.keys()) == {"natural_language", "canvas", "form", "code", "results"}
        assert ir["title"] in views["natural_language"]["summary"]
        assert len(views["natural_language"]["ambiguity_checklist"]) >= 4
        assert len(views["canvas"]["nodes"]) == len(ir["nodes"])
        assert len(views["canvas"]["edges"]) == len(ir["edges"])
        assert views["code"]["readonly"] is True
        assert "eval" in views["code"]["execution_notice"]
        assert "def evaluate_pipeline" in views["code"]["source"]

    # Verify Q19/Q584 explicit reuse provenance on sector rotation preset
    sr_ir = BUILTIN_STRATEGY_PRESETS["sector_rotation_four_dim_v1"]
    prov = sr_ir["reuse_provenance"]
    assert prov is not None
    assert prov["base_preset_id"] == "dividend_five_dim_v1"
    assert len(prov["shared_components"]) >= 4
    assert len(prov["sector_specific_differences"]) >= 3


def test_dag_validator_rejects_cycles_lookahead_and_frequency_mismatch() -> None:
    # Cycle detection
    cyclic_ir = {
        "nodes": [
            {
                "id": "n1",
                "type": "factor",
                "label": "F1",
                "frequency": "monthly",
                "available_lag": 1,
            },
            {
                "id": "n2",
                "type": "signal",
                "label": "S1",
                "frequency": "monthly",
                "available_lag": 1,
            },
        ],
        "edges": [
            {"id": "e1", "source": "n1", "target": "n2", "lag_offset": 0},
            {"id": "e2", "source": "n2", "target": "n1", "lag_offset": 0},
        ],
    }
    res_cycle = validate_strategy_dag(cyclic_ir)
    assert res_cycle["valid"] is False
    assert any(e["code"] == "dag_cycle_detected" for e in res_cycle["errors"])

    # Point-in-time lookahead violation: source known at T+2, consumer trades at T+1 with lag_offset=0
    lookahead_ir = {
        "nodes": [
            {
                "id": "ds_fin",
                "type": "data_source",
                "label": "财报",
                "frequency": "monthly",
                "available_lag": 2,
            },
            {
                "id": "sig_now",
                "type": "signal",
                "label": "当期信号",
                "frequency": "monthly",
                "available_lag": 1,
            },
        ],
        "edges": [
            {"id": "e1", "source": "ds_fin", "target": "sig_now", "lag_offset": 0},
        ],
    }
    res_lookahead = validate_strategy_dag(lookahead_ir)
    assert res_lookahead["valid"] is False
    assert any(e["code"] == "lookahead_violation" for e in res_lookahead["errors"])

    # Adding explicit lag_offset=1 fixes the lookahead violation!
    fixed_ir = deepcopy(lookahead_ir)
    fixed_ir["edges"][0]["lag_offset"] = 1
    res_fixed = validate_strategy_dag(fixed_ir)
    assert res_fixed["valid"] is True

    # Frequency mismatch: quarterly -> daily without pit_ffill must be rejected
    freq_bad = {
        "nodes": [
            {
                "id": "ds_q",
                "type": "data_source",
                "label": "季报",
                "frequency": "quarterly",
                "available_lag": 1,
            },
            {
                "id": "sig_d",
                "type": "signal",
                "label": "日频信号",
                "frequency": "daily",
                "available_lag": 1,
            },
        ],
        "edges": [
            {"id": "e1", "source": "ds_q", "target": "sig_d", "lag_offset": 0, "resample": "none"},
        ],
    }
    res_freq_bad = validate_strategy_dag(freq_bad)
    assert res_freq_bad["valid"] is False
    assert any(e["code"] == "frequency_incompatible" for e in res_freq_bad["errors"])

    # With resample="pit_ffill" and positive lag, quarterly -> daily is allowed
    freq_ok = deepcopy(freq_bad)
    freq_ok["edges"][0]["resample"] = "pit_ffill"
    assert validate_strategy_dag(freq_ok)["valid"] is True


def test_bidirectional_patches_create_immutable_versions_and_preserve_custom_code(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    studio = StrategyStudioStore(store)

    v1 = studio.get_strategy("alice", "dividend_five_dim_v1")
    assert v1["ir"]["version"] == 1
    assert v1["ir"]["parent_version"] is None

    # 1) Patch from form view
    v2 = studio.patch_strategy(
        "alice",
        "dividend_five_dim_v1",
        {
            "source_view": "form",
            "params": {"fee_bps": 20.0},
            "risk_guards": {"max_drawdown_stop": 0.12},
        },
    )
    assert v2["ir"]["version"] == 2
    assert v2["ir"]["parent_version"] == 1
    assert v2["ir"]["params"]["fee_bps"] == 20.0
    assert v2["views"]["results"]["version_diff"]["has_changes"] is True
    assert any(
        "fee_bps" in line for line in v2["views"]["results"]["version_diff"]["summary_lines"]
    )

    # Historical v1 stays completely immutable
    v1_again = studio.get_strategy("alice", "dividend_five_dim_v1", version=1)
    assert v1_again["ir"]["params"]["fee_bps"] == 10.0

    # 2) Patch from natural language view
    v3 = studio.patch_strategy(
        "alice",
        "dividend_five_dim_v1",
        {
            "source_view": "natural_language",
            "nl_instruction": "调仓频率改为周频，最大单资产权重改为0.35，生命周期推进到R5",
        },
    )
    assert v3["ir"]["version"] == 3
    assert v3["ir"]["rebalance_freq"] == "weekly"
    assert v3["ir"]["risk_guards"]["max_single_weight"] == 0.35
    assert v3["ir"]["lifecycle_stage"] == "R5"

    # 3) Patch custom code snippet via canvas view -> preserved verbatim, NEVER eval'd
    sentinel_snippet = "raise RuntimeError('MUST_NEVER_BE_EVALED')"
    v4 = studio.patch_strategy(
        "alice",
        "dividend_five_dim_v1",
        {
            "source_view": "canvas",
            "update_nodes": [
                {
                    "id": "fac_five_dim_score",
                    "code_snippet": sentinel_snippet,
                }
            ],
        },
    )
    assert v4["ir"]["version"] == 4
    assert sentinel_snippet in v4["views"]["code"]["source"]
    assert v4["views"]["code"]["custom_snippets"][0]["code_snippet"] == sentinel_snippet

    diff_3_4 = diff_strategy_versions(v3["ir"], v4["ir"])
    assert diff_3_4["has_changes"] is True
    assert any(m["id"] == "fac_five_dim_score" for m in diff_3_4["nodes_modified"])

    # Attempting to introduce a lookahead bug via patch fails closed without bumping version
    with pytest.raises(ValueError, match="lookahead_violation"):
        apply_strategy_patch(
            v4["ir"],
            {
                "source_view": "canvas",
                "update_nodes": [{"id": "sig_regime_timing", "available_lag": 0}],
            },
        )


# ── 2. Factor Factory & Cross-Sectional Evaluator ─────────────────────────────


def test_factor_evaluator_rank_ic_spread_monotonicity_and_sparse_honesty() -> None:
    # Perfect positive monotonic cross-section across 6 periods x 6 assets
    records = []
    for m in range(1, 7):
        dt = f"2026-{m:02d}"
        for idx in range(1, 7):
            records.append(
                {
                    "date": dt,
                    "asset": f"A{idx}",
                    "factor_value": float(idx),
                    "forward_return": float(idx) * 0.01,
                }
            )
    res_zero_fee = evaluate_factor_panel(records, fee_bps=0.0, n_quantiles=3)
    res_high_fee = evaluate_factor_panel(records, fee_bps=50.0, n_quantiles=3)
    assert res_zero_fee["status"] == "ok"
    assert res_zero_fee["summary"]["mean_rank_ic"] == pytest.approx(1.0, abs=1e-6)
    assert res_zero_fee["summary"]["mean_pearson_ic"] == pytest.approx(1.0, abs=1e-6)
    assert res_zero_fee["summary"]["quantile_monotonicity"] == pytest.approx(1.0, abs=1e-6)
    assert res_zero_fee["summary"]["gross_spread_mean"] > 0
    assert res_high_fee["summary"]["net_spread_mean"] < res_zero_fee["summary"]["net_spread_mean"]

    # Sparse panel (< 4 assets per date) -> honest insufficient_cross_section with None metrics
    sparse = [
        {"date": "2026-01", "asset": "A1", "factor_value": 1.0, "forward_return": 0.02},
        {"date": "2026-01", "asset": "A2", "factor_value": 2.0, "forward_return": 0.04},
    ]
    res_sparse = evaluate_factor_panel(sparse, fee_bps=15.0)
    assert res_sparse["status"] == "insufficient_cross_section"
    assert res_sparse["summary"]["mean_rank_ic"] is None
    assert any("insufficient_cross_section" in w for w in res_sparse["warnings"])

    # Reference demo panel works cleanly
    ref_eval = evaluate_factor_panel(build_reference_factor_panel(), mode="reference_demo")
    assert ref_eval["status"] == "ok"
    assert ref_eval["mode"] == "reference_demo"
    assert ref_eval["valid_periods"] == 18


def test_factor_catalog_tenant_isolation(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    catalog = FactorCatalogStore(store)
    created = catalog.create_factor(
        "alice",
        {
            "code": "alice_alpha_1",
            "name": "Alice 私有因子",
            "library_scope": "draft",
            "lifecycle_stage": "R2",
            "formula": "rank(roe_ttm)",
        },
    )
    alice_codes = {f["code"] for f in catalog.list_factors("alice")["items"]}
    bob_codes = {f["code"] for f in catalog.list_factors("bob")["items"]}
    assert "alice_alpha_1" in alice_codes
    assert "alice_alpha_1" not in bob_codes

    with pytest.raises(KeyError):
        catalog.save_evaluation("bob", created["factor_id"], evaluate_factor_panel([]))


# ── 3. ML Walk-Forward Benchmark Evaluator ────────────────────────────────────


def test_ml_walkforward_groups_by_period_isolates_holdout_and_fails_closed() -> None:
    samples = build_reference_ml_samples()
    result = run_walkforward_benchmark(
        samples,
        train_periods=12,
        test_periods=3,
        holdout_periods=6,
        ridge_alpha=1.0,
        model_type="ridge_logistic",
        mode="reference_demo",
    )
    assert result["status"] == "ok"
    assert result["leakage_checks"]["grouped_by_period"] is True
    assert result["leakage_checks"]["cross_boundary_overlap"] == 0
    assert result["leakage_checks"]["holdout_overlap"] == 0
    assert result["leakage_checks"]["passed"] is True
    assert len(result["holdout_isolation"]["holdout_periods"]) == 6
    assert result["config"]["fold_count"] >= 3
    assert result["walkforward_oos"]["ml_model"]["brier_score"] is not None
    assert result["walkforward_oos"]["baseline"]["brier_score"] is not None
    assert len(result["walkforward_oos"]["ml_model"]["calibration_bins"]) == 5
    assert result["holdout_summary"]["ml_model"]["n_samples"] == 6 * 8

    # Ridge linear variant also runs cleanly
    lin = run_walkforward_benchmark(
        samples, train_periods=12, test_periods=3, holdout_periods=6, model_type="ridge_linear"
    )
    assert lin["status"] == "ok"
    assert lin["walkforward_oos"]["ml_model"]["rank_ic"] is not None

    # Fail-closed when sample periods cannot support train + test + holdout
    tiny = [s for s in samples if s["period"] <= "2024-08"]
    with pytest.raises(ValueError, match="insufficient_walkforward_samples"):
        run_walkforward_benchmark(tiny, train_periods=12, test_periods=3, holdout_periods=6)


# ── 4. Sector Rotation Backtest (Zero-Lookahead Proof & Fee Sensitivity) ──────


def test_sector_rotation_strict_t_minus_1_zero_lookahead_and_fee_deduction() -> None:
    panels = build_reference_sector_panels()
    res_low_fee = run_sector_rotation_backtest(panels, top_k=3, fee_bps=5.0, mode="reference_demo")
    res_high_fee = run_sector_rotation_backtest(
        panels, top_k=3, fee_bps=40.0, mode="reference_demo"
    )

    assert res_low_fee["status"] == "ok"
    assert res_low_fee["pit_alignment"] == "strict_t_minus_1"
    assert res_low_fee["trade_periods"] == 24
    assert len(res_low_fee["nav_series"]) == 24
    assert len(res_low_fee["holdings_log"]) == 24
    assert res_low_fee["reuse_provenance"]["source_strategy_id"] == "dividend_five_dim_v1"

    # Higher transaction fees must strictly reduce cumulative return
    assert (
        res_high_fee["strategy_metrics"]["cumulative_return"]
        < res_low_fee["strategy_metrics"]["cumulative_return"]
    )
    assert (
        res_high_fee["strategy_metrics"]["total_fee_drag"]
        > res_low_fee["strategy_metrics"]["total_fee_drag"]
    )

    # Zero-lookahead proof: mutating factors on the FINAL period (t_last) must NOT change
    # holdings or returns of t_last because t_last is decided strictly by t_last - 1!
    mutated = deepcopy(panels)
    last_period = max(row["period"] for row in mutated)
    for row in mutated:
        if row["period"] == last_period:
            row["prosperity"] = -999.0 if row["sector_code"] == "SW_POWER" else 999.0
            row["earnings_revision"] = -99.0
            row["valuation_pct"] = 0.99
            row["momentum"] = -99.0
    res_mutated = run_sector_rotation_backtest(mutated, top_k=3, fee_bps=5.0)
    assert res_mutated["holdings_log"][-1] == res_low_fee["holdings_log"][-1]
    assert res_mutated["nav_series"][-1] == res_low_fee["nav_series"][-1]


# ── 5. Full FastAPI HTTP Integration & Auth / Tenant Isolation ────────────────


def test_http_routes_auth_isolation_and_end_to_end_flows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)
    for method, path, body in (
        ("GET", f"{API}/strategies", None),
        ("POST", f"{API}/strategies", {"fork_from_id": "dividend_five_dim_v1", "title": "X"}),
        ("GET", f"{API}/factors", None),
        ("POST", f"{API}/ml/walkforward", {"use_reference_demo": True}),
        ("POST", f"{API}/sector-rotation/backtest", {"top_k": 3}),
    ):
        r = anon.request(method, path, json=body)
        assert r.status_code == 403, f"{method} {path} returned {r.status_code}"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # List strategies returns both built-in presets
    r_list = alice.get(f"{API}/strategies")
    assert r_list.status_code == 200
    ids = {item["strategy_id"] for item in r_list.json()["items"]}
    assert {"dividend_five_dim_v1", "sector_rotation_four_dim_v1"} <= ids

    # Create forked strategy for Alice -> invisible to Bob
    r_create = alice.post(
        f"{API}/strategies",
        json={"fork_from_id": "sector_rotation_four_dim_v1", "title": "Alice 行业轮动实验"},
    )
    assert r_create.status_code == 201
    new_sid = r_create.json()["strategy"]["strategy_id"]
    assert bob.get(f"{API}/strategies/{new_sid}").status_code == 404

    # PATCH valid edit -> v2; PATCH invalid cycle -> 400
    r_patch = alice.patch(
        f"{API}/strategies/{new_sid}",
        json={"source_view": "form", "params": {"top_k": 4}},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["ir"]["version"] == 2
    assert r_patch.json()["ir"]["params"]["top_k"] == 4

    r_bad = alice.patch(
        f"{API}/strategies/{new_sid}",
        json={
            "source_view": "canvas",
            "add_edges": [
                {"id": "e_cycle", "source": "sig_top_k_rank", "target": "fac_sector_four_dim"}
            ],
        },
    )
    assert r_bad.status_code == 400
    assert "dag_cycle_detected" in r_bad.json()["detail"]

    # Factors create & evaluate
    r_fcreate = alice.post(
        f"{API}/factors",
        json={"code": "roe_mom_1q", "name": "ROE 边际改善", "library_scope": "shared"},
    )
    assert r_fcreate.status_code == 201
    fid = r_fcreate.json()["factor_id"]
    r_feval = alice.post(
        f"{API}/factors/evaluate",
        json={"factor_id": fid, "factor_code": "roe_mom_1q", "use_reference_demo": True},
    )
    assert r_feval.status_code == 200
    assert r_feval.json()["mode"] == "reference_demo"
    assert r_feval.json()["factor"]["latest_eval"] is not None

    # ML walkforward reference_demo + fail-closed custom tiny panel
    r_ml = alice.post(f"{API}/ml/walkforward", json={"use_reference_demo": True})
    assert r_ml.status_code == 200
    assert r_ml.json()["leakage_checks"]["passed"] is True

    r_ml_fail = alice.post(
        f"{API}/ml/walkforward",
        json={
            "samples": [
                {"period": "2026-01", "asset": "A", "features": {"x": 1.0}, "target_return": 0.01}
            ],
            "train_periods": 6,
            "test_periods": 2,
            "holdout_periods": 2,
        },
    )
    assert r_ml_fail.status_code == 400
    assert r_ml_fail.json()["code"] == "insufficient_walkforward_samples"

    # Sector rotation backtest attaches experiment snapshot to strategy
    r_sr = alice.post(
        f"{API}/sector-rotation/backtest",
        json={"top_k": 3, "fee_bps": 15.0, "strategy_id": new_sid},
    )
    assert r_sr.status_code == 200
    body_sr = r_sr.json()
    assert body_sr["mode"] == "reference_demo"
    assert body_sr["experiment"] is not None
    r_detail_after = alice.get(f"{API}/strategies/{new_sid}")
    assert len(r_detail_after.json()["experiments"]) == 1
