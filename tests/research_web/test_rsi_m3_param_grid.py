"""Tests for Wave 10 Track 1: M3 2D Parameter Grid Sensitivity Matrix (Window x Threshold)."""

from __future__ import annotations

import ast
import copy
import math
from contextlib import nullcontext
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.datahub.rsi_monthly_store import RsiMonthlyStore, calendar_month_end
from app.research_web.research_rsi import (
    coverage,
    data_adapter,
    param_sensitivity,
    reproduction,
    sources,
    strategy_templates,
)
from app.research_web.store import Store, StoreError

DRAFTS = "/api/research/research-drafts"

GF_SUBSET_FIELDS = ("pb", "volatility", "market_return", "mfi_14")
GF_SUBSET_DIMS = ["valuation", "volatility", "price_volume"]


def _periods(start_year: int, start_month: int, count: int) -> list[str]:
    base = start_year * 12 + (start_month - 1)
    return [f"{(base + i) // 12:04d}-{(base + i) % 12 + 1:02d}" for i in range(count)]


def _last_weekday(period: str) -> date:
    end = calendar_month_end(period)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def _make_pdf_bytes(*pages_text: str) -> bytes:
    from reportlab.pdfgen.canvas import Canvas

    buf = BytesIO()
    pdf = Canvas(buf)
    for text in pages_text:
        y = 750
        for line in text.splitlines() or [""]:
            pdf.drawString(50, y, line)
            y -= 16
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _build_test_app(
    store: Store,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
) -> TestClient:
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(research_draft_routes.router)
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    sources.bind_request(SimpleNamespace(app=app))
    return TestClient(app)


def _seed_store_with_coverage(
    tmp_path: Path,
    monkeypatch,
    *,
    owner: str = "alice",
    draft_id: str = "draft-w10-grid",
    market: str = "H00922.CSI",
    rule: dict,
    period_values: list[tuple[str, dict[str, float | None]]],
    bound_fields: tuple[str, ...] | None = None,
    source_id: str = "w10_grid_src",
    as_of: str = "2026-12-30",
    add_repro_run: bool = True,
) -> tuple[Store, TestClient, dict]:
    store = Store(tmp_path)
    store.save()
    client = _build_test_app(store, monkeypatch, principal_id=owner)

    monthly = RsiMonthlyStore(tmp_path)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)

    observations = []
    for period, values in period_values:
        obs_date = _last_weekday(period)
        observations.append(
            {
                "period": period,
                "observed_trading_date": obs_date,
                "available_at": datetime.combine(obs_date, time(7, 0, 0), UTC),
                "values": values,
            }
        )
    monthly.ingest_monthly_observations(
        market=market,
        source_id=source_id,
        source_origin="w10_param_grid_test",
        observations=observations,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    monthly.grant_binding(
        owner,
        market,
        role="original",
        source_id=source_id,
        fields=bound_fields or tuple(sorted({k for _, v in period_values for k in v})),
        provenance_mode="historical_vintage",
    )

    raw_pdf = _make_pdf_bytes("广发红利择时专题", "2D 参数敏感性矩阵测试")
    saved = sources.save_upload(store, owner, "gf-w10.pdf", raw_pdf)
    sha = saved["upload"]["sha256"]
    source_ref = {"source_id": f"upload:{sha}", "version": sha}

    verified = {
        **source_ref,
        "status": "complete",
        "items": [{"verification": {"decision": "confirmed"}}],
        "data_rule": rule,
    }
    cov_ctx = {
        "owner": owner,
        "actor": owner,
        "mode": "real",
        "draft": {"source": source_ref, "as_of": as_of},
        "records": [{"action": "verify", "mode": "real", "id": "v1", "result": verified}],
        "now": f"{as_of}T10:00:00+00:00",
        "readiness": lambda field, period, cutoff, target_market=None: data_adapter.readiness(
            store, owner, field, period, cutoff, target_market=target_market
        ),
    }
    cov_result = coverage.apply(
        "check_data",
        {
            "extract_id": "v1",
            "fields": list(rule["fields"]),
            "end_month": rule["end_month"],
            "months": rule["months"],
        },
        cov_ctx,
    )
    assert cov_result["status"] == "complete", f"Expected complete coverage, got {cov_result}"

    records = [
        {
            "id": "ext1",
            "action": "extract",
            "actor": owner,
            "created_at": f"{as_of}T08:50:00+00:00",
            "mode": "real",
            "generation": 0,
            "inputs": [],
            "as_of": as_of,
            "question": "红利策略参数敏感性检验",
            "result": verified,
        },
        {
            "id": "v1",
            "action": "verify",
            "actor": owner,
            "created_at": f"{as_of}T09:00:00+00:00",
            "mode": "real",
            "generation": 0,
            "inputs": ["ext1"],
            "as_of": as_of,
            "question": "红利策略参数敏感性检验",
            "result": verified,
        },
        {
            "id": "cov1",
            "action": "check_data",
            "actor": owner,
            "created_at": f"{as_of}T10:00:00+00:00",
            "mode": "real",
            "generation": 0,
            "inputs": ["v1"],
            "as_of": as_of,
            "question": "红利策略参数敏感性检验",
            "result": cov_result,
        },
        {
            "id": "asgn1",
            "action": "assign_review",
            "actor": owner,
            "created_at": f"{as_of}T10:05:00+00:00",
            "mode": "real",
            "generation": 0,
            "inputs": [],
            "as_of": as_of,
            "question": "红利策略参数敏感性检验",
            "result": {
                "status": "complete",
                "gaps": [],
                "reviewer_id": "bob",
                "expires_at": "2027-12-31T00:00:00+00:00",
            },
        },
    ]

    if add_repro_run:
        repro_ctx = {
            "owner": owner,
            "actor": owner,
            "mode": "real",
            "draft": {"source": source_ref, "as_of": as_of},
            "records": records,
            "now": f"{as_of}T10:10:00+00:00",
            "readiness": lambda field, period, cutoff, target_market=None: data_adapter.readiness(
                store, owner, field, period, cutoff, target_market=target_market
            ),
        }
        run_res = reproduction.apply(
            "reproduce",
            {
                "coverage_id": "cov1",
                "variant": "original",
                "parameters": {},
                "tolerance": {"absolute": 0.0, "relative": 0.0},
                "sample_use": "development",
                "assignment_id": "asgn1",
            },
            repro_ctx,
        )
        assert run_res["status"] == "complete", f"Expected complete reproduction, got {run_res}"
        records.append(
            {
                "id": "run1",
                "action": "reproduce",
                "actor": owner,
                "created_at": f"{as_of}T10:10:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": ["cov1", "asgn1"],
                "as_of": as_of,
                "question": "红利策略参数敏感性检验",
                "result": run_res,
            }
        )

    with store.write_lock:
        store.data.setdefault("research_drafts", {}).setdefault(
            owner, {"items": {}, "requests": {}}
        )["items"][draft_id] = {
            "id": draft_id,
            "source_id": f"upload:{sha}",
            "version": sha,
            "generation": 0,
            "question": "红利策略参数敏感性检验",
            "as_of": as_of,
        }
        store.data.setdefault("research_rsi", {}).setdefault(owner, {})[draft_id] = {
            "records": records,
            "requests": {},
            "bytes": 0,
        }
        store.save()
    return store, client, cov_result


def _gf_period_series(count: int = 68, *, include_returns: bool = True) -> list[tuple[str, dict]]:
    months = _periods(2020, 1, count)
    series: list[tuple[str, dict[str, float | None]]] = []
    for i, period in enumerate(months):
        cycle = math.sin(i * 0.45)
        pb = 0.75 + 0.30 * ((i % 18) / 17.0) + 0.05 * cycle
        vol = 0.12 + 0.15 * ((i % 10) / 9.0)
        mkt_ret = -0.04 if (i % 7 == 0) else 0.025
        mfi = 15.0 if (i % 11 == 0) else (55.0 + (i % 5) * 6.0)
        row: dict[str, float | None] = {
            "pb": round(pb, 4),
            "volatility": round(vol, 4),
            "market_return": round(mkt_ret, 4),
            "mfi_14": round(mfi, 4),
        }
        if include_returns:
            row["index_return"] = round(-0.05 if (i % 6 == 0) else 0.024 + 0.01 * math.cos(i), 6)
        series.append((period, row))
    return series


def test_grid_validation_bounded_dedup_sorted_and_fail_closed(tmp_path: Path, monkeypatch):
    """Reject empty, oversized (>5), bool, non-int, NaN, out-of-range grid inputs with 422."""
    series = _gf_period_series(68)
    rule = {
        "strategy": strategy_templates.RULE_GF_FIVE_DIM,
        "market": "H00922.CSI",
        "frequency": "monthly",
        "decision": "month_end_utc",
        "fields": list(GF_SUBSET_FIELDS),
        "months": 68,
        "end_month": series[-1][0],
        "strategy_params": {
            "enabled_dimensions": GF_SUBSET_DIMS,
            "window_months": 48,
            "pct_threshold": 0.8,
        },
    }
    store, _, _ = _seed_store_with_coverage(tmp_path, monkeypatch, rule=rule, period_values=series)

    bad_cases = [
        {"windows": []},
        {"windows": [12, 24, 36, 48, 60, 72]},  # >5
        {"windows": [1]},  # <2
        {"windows": [241]},  # >240
        {"windows": [True]},  # bool
        {"windows": [36.5]},  # float
        {"thresholds": []},
        {"thresholds": [60, 65, 70, 75, 80, 85]},  # >5
        {"thresholds": [0]},  # <1
        {"thresholds": [-5]},
        {"thresholds": [101]},  # >100
        {"thresholds": [float("nan")]},
        {"thresholds": [True]},
        {"variant": "bogus"},
        {"strategy_template": "nonexistent_template"},
        {"start_month": "2024-13"},
        {"end_month": "bad"},
        {"start_month": "2025-05", "end_month": "2024-01"},
        {"base_params": "not-a-dict"},
    ]
    for kwargs in bad_cases:
        with pytest.raises(StoreError) as exc_info:
            param_sensitivity.run_parameter_sensitivity(
                store, "draft-w10-grid", owner="alice", **kwargs
            )
        assert exc_info.value.code == "invalid_sensitivity_grid"
        assert exc_info.value.status == 422

    # Deduplication & ascending sorting work cleanly
    res = param_sensitivity.run_parameter_sensitivity(
        store,
        "draft-w10-grid",
        owner="alice",
        windows=[48, 36, 48],
        thresholds=[85, 75, 85, 80],
    )
    assert res["windows"] == [36, 48]
    assert res["thresholds"] == [75, 80, 85]
    assert len(res["cells"]) == 6
    assert [(c["window"], c["threshold"]) for c in res["cells"]] == [
        (36, 75),
        (36, 80),
        (36, 85),
        (48, 75),
        (48, 80),
        (48, 85),
    ]


def test_gf_five_dim_sensitivity_exact_match_readonly_and_partial_eligibility(
    tmp_path: Path, monkeypatch
):
    """GF 5-dim baseline cell matches reproduction.compute_performance; read-only & no window shrinking."""
    series = _gf_period_series(68)
    rule = {
        "strategy": strategy_templates.RULE_GF_FIVE_DIM,
        "market": "H00922.CSI",
        "frequency": "monthly",
        "decision": "month_end_utc",
        "fields": list(GF_SUBSET_FIELDS),
        "months": 68,
        "end_month": series[-1][0],
        "strategy_params": {
            "enabled_dimensions": GF_SUBSET_DIMS,
            "window_months": 60,
            "pct_threshold": 0.8,
        },
    }
    store, _, _ = _seed_store_with_coverage(tmp_path, monkeypatch, rule=rule, period_values=series)
    before_store_data = copy.deepcopy(store.data)

    res = param_sensitivity.run_parameter_sensitivity(
        store,
        "draft-w10-grid",
        owner="alice",
        windows=(36, 48, 60, 72),
        thresholds=(70, 75, 80, 85, 90),
    )

    # Strictly read-only: store.data completely unchanged!
    assert store.data == before_store_data

    assert res["strategy_template"] == strategy_templates.RULE_GF_FIVE_DIM
    assert res["market"] == "H00922.CSI"
    assert res["baseline"] == {"window": 60, "threshold": 80}
    assert len(res["cells"]) == 20

    # Window 72 > 68 months -> honestly ineligible (zero window shrinking)
    w72_cells = [c for c in res["cells"] if c["window"] == 72]
    assert len(w72_cells) == 5
    for c in w72_cells:
        assert c["eligible"] is False
        assert c["return_periods"] == 0
        assert c["cagr_pct"] is None
        assert c["excess_cagr_pct"] is None
        assert c["error"] and "72" in c["error"]

    # Window 36/48/60 cells are eligible and finite
    eligible_cells = [c for c in res["cells"] if c["eligible"]]
    assert len(eligible_cells) == 15
    for c in eligible_cells:
        assert c["return_periods"] >= 2
        assert c["cagr_pct"] is not None
        assert c["benchmark_cagr_pct"] is not None
        assert c["excess_cagr_pct"] == pytest.approx(
            c["cagr_pct"] - c["benchmark_cagr_pct"], abs=1e-3
        )
        assert c["max_drawdown_pct"] is not None and c["max_drawdown_pct"] <= 0.0
        assert c["avg_weight_pct"] is not None and 0.0 <= c["avg_weight_pct"] <= 100.0
        assert c["error"] is None

    # Baseline cell (60, 80) matches stored reproduction run's compute_performance exactly!
    run1_perf = store.data["research_rsi"]["alice"]["draft-w10-grid"]["records"][-1]["result"][
        "performance"
    ]
    assert run1_perf is not None
    base_cell = next(c for c in res["cells"] if c["window"] == 60 and c["threshold"] == 80)
    assert base_cell["return_periods"] == run1_perf["return_periods"]
    assert base_cell["cagr_pct"] == pytest.approx(run1_perf["cagr"] * 100.0, abs=1e-4)
    assert base_cell["benchmark_cagr_pct"] == pytest.approx(
        run1_perf["benchmark_cagr"] * 100.0, abs=1e-4
    )
    assert base_cell["cumulative_return_pct"] == pytest.approx(
        run1_perf["cumulative_return"] * 100.0, abs=1e-4
    )
    assert base_cell["max_drawdown_pct"] == pytest.approx(
        run1_perf["max_drawdown"] * 100.0, abs=1e-4
    )
    assert base_cell["sharpe_zero_rf"] == pytest.approx(run1_perf["sharpe_zero_rf"], abs=1e-4)

    # Best cell selectors match true maxima
    assert res["best_excess_cell"] is not None
    assert res["best_excess_cell"]["excess_cagr_pct"] == max(
        c["excess_cagr_pct"] for c in eligible_cells if c["excess_cagr_pct"] is not None
    )
    assert res["best_sharpe_cell"] is not None
    assert res["best_sharpe_cell"]["sharpe_zero_rf"] == max(
        c["sharpe_zero_rf"] for c in eligible_cells if c["sharpe_zero_rf"] is not None
    )
    assert res["best_drawdown_cell"] is not None
    assert res["best_drawdown_cell"]["max_drawdown_pct"] == max(
        c["max_drawdown_pct"] for c in eligible_cells if c["max_drawdown_pct"] is not None
    )


def test_zero_lookahead_end_month_invariance_and_pb_alias(tmp_path: Path, monkeypatch):
    """Mutating data after end_month MUST NOT change any cell; pb_percentile_timing alias works."""
    months = _periods(2019, 1, 72)
    base_series: list[tuple[str, dict[str, float | None]]] = []
    perturbed_series: list[tuple[str, dict[str, float | None]]] = []
    cutoff_month = "2023-12"

    for i, period in enumerate(months):
        pb = round(0.80 + 0.35 * ((i % 15) / 14.0), 4)
        ret = round(-0.06 if (i % 5 == 0) else 0.028, 6)
        base_series.append((period, {"pb": pb, "index_return": ret}))
        if period > cutoff_month:
            # Extreme future values that must never leak into <= 2023-12 evaluation!
            perturbed_series.append((period, {"pb": 99.0, "index_return": -0.95}))
        else:
            perturbed_series.append((period, {"pb": pb, "index_return": ret}))

    rule = {
        "strategy": strategy_templates.RULE_PB_LF_60,
        "market": "H00922.CSI",
        "frequency": "monthly",
        "decision": "month_end_utc",
        "fields": ["pb"],
        "months": 72,
        "end_month": months[-1],
        "strategy_params": {"reduction": 0.5},
    }
    store_a, _, _ = _seed_store_with_coverage(
        tmp_path / "a", monkeypatch, rule=rule, period_values=base_series, add_repro_run=False
    )
    res_a = param_sensitivity.run_parameter_sensitivity(
        store_a,
        "draft-w10-grid",
        owner="alice",
        windows=(24, 36, 48),
        thresholds=(70, 80, 90),
        strategy_template="pb_percentile_timing",
        end_month=cutoff_month,
    )

    store_b, _, _ = _seed_store_with_coverage(
        tmp_path / "b", monkeypatch, rule=rule, period_values=perturbed_series, add_repro_run=False
    )
    res_b = param_sensitivity.run_parameter_sensitivity(
        store_b,
        "draft-w10-grid",
        owner="alice",
        windows=(24, 36, 48),
        thresholds=(70, 80, 90),
        strategy_template="pb_percentile_timing",
        end_month=cutoff_month,
    )

    assert res_a["strategy_template"] == strategy_templates.RULE_PB_LF_60
    assert res_a == res_b
    assert all(c["eligible"] for c in res_a["cells"])


def test_technical_indicator_template_and_missing_returns_fail_closed(tmp_path: Path, monkeypatch):
    """technical_indicator_timing honors upper_threshold; missing index_return fails closed honestly."""
    months = _periods(2021, 1, 48)
    tech_series = [
        (
            period,
            {
                "mfi_14": round(15.0 + (i % 9) * 10.0, 2),
                "index_return": round(-0.03 if (i % 4 == 0) else 0.022, 6),
            },
        )
        for i, period in enumerate(months)
    ]
    rule = {
        "strategy": strategy_templates.RULE_TECH_INDICATOR,
        "market": "H00922.CSI",
        "frequency": "monthly",
        "decision": "month_end_utc",
        "fields": ["mfi_14"],
        "months": 48,
        "end_month": months[-1],
        "strategy_params": {
            "indicator": "mfi_14",
            "signal_mode": "threshold",
            "lower_threshold": 20.0,
            "upper_threshold": 80.0,
        },
    }
    store, _, _ = _seed_store_with_coverage(
        tmp_path / "tech", monkeypatch, rule=rule, period_values=tech_series, add_repro_run=True
    )
    res = param_sensitivity.run_parameter_sensitivity(
        store,
        "draft-w10-grid",
        owner="alice",
        windows=(12, 24),
        thresholds=(70, 80, 90),
    )
    assert res["strategy_template"] == strategy_templates.RULE_TECH_INDICATOR
    assert res["baseline"] == {"window": 60, "threshold": 80}
    assert all(c["eligible"] for c in res["cells"])

    # Missing index_return -> all cells honestly ineligible, zero fabricated returns
    no_ret_series = _gf_period_series(60, include_returns=False)
    gf_rule = {
        "strategy": strategy_templates.RULE_GF_FIVE_DIM,
        "market": "H00922.CSI",
        "frequency": "monthly",
        "decision": "month_end_utc",
        "fields": list(GF_SUBSET_FIELDS),
        "months": 60,
        "end_month": no_ret_series[-1][0],
        "strategy_params": {"enabled_dimensions": GF_SUBSET_DIMS},
    }
    store_no_ret, _, _ = _seed_store_with_coverage(
        tmp_path / "noret",
        monkeypatch,
        rule=gf_rule,
        period_values=no_ret_series,
        add_repro_run=False,
    )
    res_no_ret = param_sensitivity.run_parameter_sensitivity(
        store_no_ret,
        "draft-w10-grid",
        owner="alice",
        windows=(36, 48),
        thresholds=(75, 80),
    )
    assert all(not c["eligible"] for c in res_no_ret["cells"])
    assert all("index_return" in (c["error"] or "") for c in res_no_ret["cells"])
    assert res_no_ret["best_excess_cell"] is None
    assert res_no_ret["best_sharpe_cell"] is None
    assert res_no_ret["best_drawdown_cell"] is None


def test_http_route_auth_validation_and_readonly(tmp_path: Path, monkeypatch):
    """POST /{draft_id}/rsi/reproduction/sensitivity enforces auth, grid bounds, and read-only."""
    series = _gf_period_series(68)
    rule = {
        "strategy": strategy_templates.RULE_GF_FIVE_DIM,
        "market": "H00922.CSI",
        "frequency": "monthly",
        "decision": "month_end_utc",
        "fields": list(GF_SUBSET_FIELDS),
        "months": 68,
        "end_month": series[-1][0],
        "strategy_params": {"enabled_dimensions": GF_SUBSET_DIMS},
    }
    store, client_alice, _ = _seed_store_with_coverage(
        tmp_path, monkeypatch, rule=rule, period_values=series
    )
    snapshot_before = copy.deepcopy(store.data)

    # 1. Owner succeeds with custom bounded grid
    resp = client_alice.post(
        f"{DRAFTS}/draft-w10-grid/rsi/reproduction/sensitivity",
        json={"windows": [36, 48], "thresholds": [75, 80, 85]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["strategy_template"] == strategy_templates.RULE_GF_FIVE_DIM
    assert body["windows"] == [36, 48]
    assert body["thresholds"] == [75, 80, 85]
    assert len(body["cells"]) == 6
    assert body["best_excess_cell"] is not None
    assert store.data == snapshot_before

    # 2. Invalid grid returns 422 invalid_sensitivity_grid
    bad_resp = client_alice.post(
        f"{DRAFTS}/draft-w10-grid/rsi/reproduction/sensitivity",
        json={"windows": [12, 24, 36, 48, 60, 72], "thresholds": [80]},
    )
    assert bad_resp.status_code == 422
    assert bad_resp.json()["code"] == "invalid_sensitivity_grid"

    # 3. Different account cannot access alice's draft (fail-closed 404)
    client_bob = _build_test_app(store, monkeypatch, principal_id="bob")
    denied_resp = client_bob.post(
        f"{DRAFTS}/draft-w10-grid/rsi/reproduction/sensitivity",
        json={},
    )
    assert denied_resp.status_code == 404

    # 4. Unidentified account fails closed (403)
    client_anon = _build_test_app(store, monkeypatch, principal_id="__unidentified_tenant__")
    anon_resp = client_anon.post(
        f"{DRAFTS}/draft-w10-grid/rsi/reproduction/sensitivity",
        json={},
    )
    assert anon_resp.status_code == 403


def test_param_sensitivity_module_has_zero_forbidden_layer_imports():
    """Verify param_sensitivity.py has zero pit_lake / market_store / research_engine imports."""
    module_path = Path(param_sensitivity.__file__)
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    forbidden = ("pit_lake", "market_store", "research_engine")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not any(
                    alias.name == f or alias.name.startswith(f"{f}.") for f in forbidden
                ), f"Forbidden import: {alias.name}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not any(
                node.module == f or node.module.startswith(f"{f}.") for f in forbidden
            ), f"Forbidden import from: {node.module}"
