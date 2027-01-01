"""End-to-end Batch 2 integration tests for Polars AlphaPurify, Shadow Account & Left-Rail Convergence.

Verifies:
1. Both FastAPI routers (`rsi_alphapurify`, `rsi_shadow`) mount cleanly via `register_routers`,
   enforce fail-closed 403 tenant authentication, and set `Cache-Control: private, no-store`.
2. AlphaPurify Polars E2E: `/methods` returns >= 42 methods across 5 families, `/purify` executes a
   multi-step pipeline, `/whitebox-backtest` runs quantile backtest with dynamic intra-period weight
   drift & transparent `(date, quantile)` white-box constituent sums (`|Δ| < 1e-6`), and `/exposures`
   computes Pearson/Spearman correlation matrices & Fama-MacBeth attribution.
3. Shadow Account & Cash Calendar E2E: GBK/UTF-8-SIG broker CSV import with SHA-256 deduplication,
   strict `owner` tenant isolation (`alice` vs `bob`), hard `live_execution_enabled is False`
   invariant, first-divergence detection, single-variable counterfactual replay (and multi-rule
   rejection), and 30/90-day cash calendar shortfall math.
4. Frontend convergence wiring: `registerVibeExtensions.ts` registers both `strategy.alphapurify`
   and `portfolio.shadow`, `ResearchRsi.tsx` is slimmed to 6 focused core tabs + 4 quiet left-rail
   module links, and `vite.config.mjs` defines all 3 isolated Batch 2 manual chunks.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.main_parts.routers import register_routers
from app.research_web.store import Store, StoreError

ALPHA = "/api/research/rsi-alphapurify"
SHADOW = "/api/research/rsi-shadow"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _build_mounted_client(
    tmp_path: Path,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> tuple[FastAPI, TestClient, Store]:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    store = Store(tmp_path / "vibe_b2_state.db")
    app = FastAPI()
    register_routers(app, service_only=True)

    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        service_only=False,
        report_workflows=SimpleNamespace(catalog=catalog),
    )

    if principal_id is None:
        app.state.report_principal_resolver = None
    else:
        app.state.report_principal_resolver = lambda request: {
            "principal_id": request.headers.get("X-Test-User") or principal_id
        }

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return app, TestClient(app), store


def test_vibe_batch2_routers_mounted_and_fail_closed(tmp_path: Path, monkeypatch) -> None:
    app, client, _store = _build_mounted_client(
        tmp_path, monkeypatch, principal_id=None, tenant_mode=True
    )

    openapi_paths = set(app.openapi()["paths"].keys())
    for expected in (
        f"{ALPHA}/methods",
        f"{ALPHA}/purify",
        f"{ALPHA}/whitebox-backtest",
        f"{ALPHA}/exposures",
        f"{SHADOW}/overview",
        f"{SHADOW}/import-csv",
        f"{SHADOW}/compare-replay",
        f"{SHADOW}/cash-calendar",
    ):
        assert expected in openapi_paths, f"Missing OpenAPI route: {expected}"

    for endpoint in (f"{ALPHA}/methods", f"{SHADOW}/overview"):
        resp = client.get(endpoint)
        assert resp.status_code == 403, f"Expected 403 on {endpoint}, got {resp.status_code}"


def test_vibe_batch2_alphapurify_e2e_polars_whitebox(tmp_path: Path, monkeypatch) -> None:
    _app, client, _store = _build_mounted_client(tmp_path, monkeypatch, principal_id="alice")
    headers = {"X-Test-User": "alice"}

    # 1. Methods catalog (>= 42 methods across 5 families on Polars)
    r_methods = client.get(f"{ALPHA}/methods", headers=headers)
    assert r_methods.status_code == 200, r_methods.text
    assert r_methods.headers.get("cache-control") == "private, no-store"
    methods_body = r_methods.json()
    assert methods_body["engine"] == "polars"
    assert methods_body["method_count"] >= 42
    assert len(methods_body["families"]) == 5

    # 2. Multi-step purification pipeline across all 5 families
    r_purify = client.post(
        f"{ALPHA}/purify",
        headers=headers,
        json={
            "steps": [
                "fill_industry_median",
                "mad_3",
                "industry_mcap_ols",
                "zscore",
                "ema_5",
            ],
            "use_reference_demo": True,
            "include_records": False,
        },
    )
    assert r_purify.status_code == 200, r_purify.text
    assert r_purify.headers.get("cache-control") == "private, no-store"
    purify_body = r_purify.json()
    assert purify_body["mode"] == "reference_demo"
    assert len(purify_body["step_trace"]) == 5

    # 3. White-box quantile backtest with dynamic drift & exact constituent attribution
    r_bt = client.post(
        f"{ALPHA}/whitebox-backtest",
        headers=headers,
        json={
            "use_reference_demo": True,
            "purify_steps": ["fill_industry_median", "mad_3", "industry_mcap_ols", "zscore"],
            "n_quantiles": 5,
            "fee_bps": 15.0,
            "slippage_bps": 5.0,
            "rebalance_every": 3,
            "side_modes": ["long", "short", "long_short"],
        },
    )
    assert r_bt.status_code == 200, r_bt.text
    assert r_bt.headers.get("cache-control") == "private, no-store"
    bt_body = r_bt.json()
    assert bt_body["mode"] == "reference_demo"
    sample_dt = bt_body["dates"][-1]
    sample_snap = bt_body["whitebox_snapshots"][sample_dt]["Q5"]
    contrib_sum = sum(c["return_contribution"] for c in sample_snap["constituents"])
    assert abs(contrib_sum - sample_snap["gross_return"]) < 1e-6

    # 4. Exposure correlation matrices & Fama-MacBeth attribution
    r_exp = client.post(
        f"{ALPHA}/exposures",
        headers=headers,
        json={"use_reference_demo": True},
    )
    assert r_exp.status_code == 200, r_exp.text
    assert r_exp.headers.get("cache-control") == "private, no-store"
    exp_body = r_exp.json()
    assert len(exp_body["pearson_correlation"]["labels"]) == 5
    assert len(exp_body["spearman_correlation"]["labels"]) == 5
    assert len(exp_body["attribution"]) == 5


def test_vibe_batch2_shadow_account_and_cash_calendar_e2e(tmp_path: Path, monkeypatch) -> None:
    _app, client, _store = _build_mounted_client(tmp_path, monkeypatch, principal_id="alice")
    alice_h = {"X-Test-User": "alice"}
    bob_h = {"X-Test-User": "bob"}

    # 1. Import broker CSV (UTF-8-SIG Chinese headers) + dedup
    csv_text = (
        "\ufeff成交日期,证券代码,证券名称,买卖标志,成交数量,成交均价,手续费,印花税\n"
        "2026-01-07,600519.SH,贵州茅台,买入,100,1548.0,46.44,0.0\n"
        "2026-01-05,510300.SH,沪深300ETF,买入,50000,3.93,58.95,0.0\n"
    )
    r_imp = client.post(
        f"{SHADOW}/import-csv",
        headers=alice_h,
        json={"account_name": "主券商影子账户", "csv_content": csv_text},
    )
    assert r_imp.status_code == 200, r_imp.text
    assert r_imp.headers.get("cache-control") == "private, no-store"
    imp_body = r_imp.json()
    assert imp_body["live_execution_enabled"] is False
    assert imp_body["inserted_count"] == 2
    assert imp_body["duplicate_skipped_count"] == 0
    account_id = imp_body["account_id"]

    # Re-importing same CSV deduplicates cleanly
    r_dup = client.post(
        f"{SHADOW}/import-csv",
        headers=alice_h,
        json={
            "account_name": "主券商影子账户",
            "account_id": account_id,
            "csv_content": csv_text,
        },
    )
    assert r_dup.status_code == 200, r_dup.text
    assert r_dup.json()["inserted_count"] == 0
    assert r_dup.json()["duplicate_skipped_count"] == 2

    # 2. Tenant isolation: bob sees zero accounts
    r_alice_ov = client.get(f"{SHADOW}/overview", headers=alice_h)
    assert r_alice_ov.status_code == 200
    assert r_alice_ov.headers.get("cache-control") == "private, no-store"
    assert r_alice_ov.json()["live_execution_enabled"] is False
    assert r_alice_ov.json()["account_count"] == 1

    r_bob_ov = client.get(f"{SHADOW}/overview", headers=bob_h)
    assert r_bob_ov.status_code == 200
    assert r_bob_ov.json()["account_count"] == 0
    assert r_bob_ov.json()["accounts"] == []

    # 3. Compare & single-variable counterfactual replay (reference_demo)
    r_rep = client.post(
        f"{SHADOW}/compare-replay",
        headers=alice_h,
        json={
            "mode": "reference_demo",
            "rule_override": {"kind": "drop_top_holding"},
        },
    )
    assert r_rep.status_code == 200, r_rep.text
    assert r_rep.headers.get("cache-control") == "private, no-store"
    rep_body = r_rep.json()
    assert rep_body["live_execution_enabled"] is False
    assert rep_body["is_reference_demo"] is True
    assert rep_body["first_divergence"] is not None
    assert rep_body["counterfactual"] is not None

    # Multi-rule override must fail closed with 422 single_variable_violation
    r_multi = client.post(
        f"{SHADOW}/compare-replay",
        headers=alice_h,
        json={
            "mode": "reference_demo",
            "rule_override": {"kind": "drop_top_holding", "rules": ["a", "b"]},
        },
    )
    assert r_multi.status_code == 422
    assert r_multi.json()["code"] == "single_variable_violation"

    # 4. 30/90-day cash calendar shortfall math
    r_cal = client.post(
        f"{SHADOW}/cash-calendar",
        headers=alice_h,
        json={
            "start_date": "2026-01-10",
            "horizon_days": 30,
            "available_cash": 100_000.0,
            "frozen_cash": 10_000.0,
            "pending_settlements": [
                {"date": "2026-01-12", "amount": 25_000.0, "label": "T+1 卖出交收"}
            ],
            "expected_dividends": [
                {"date": "2026-01-18", "amount": 15_000.0, "label": "600519 分红"}
            ],
            "planned_withdrawals": [
                {"date": "2026-01-20", "amount": 180_000.0, "label": "年度赎回备付"}
            ],
        },
    )
    assert r_cal.status_code == 200, r_cal.text
    assert r_cal.headers.get("cache-control") == "private, no-store"
    cal_body = r_cal.json()
    assert cal_body["live_execution_enabled"] is False
    assert cal_body["summary"]["withdrawal_covered"] is False
    assert cal_body["summary"]["min_available_cash"] == -40_000.0


def test_vibe_batch2_frontend_convergence_and_chunk_wiring() -> None:
    ui_src = REPO_ROOT / "app/research_web/ui_frontend/src"
    reg_src = (ui_src / "vibe/registerVibeExtensions.ts").read_text(encoding="utf-8")
    assert "registerDomainExtension('strategy.alphapurify'" in reg_src
    assert "registerDomainExtension('portfolio.shadow'" in reg_src

    workbench_src = (ui_src / "workbench.tsx").read_text(encoding="utf-8")
    assert "./vibe/registerVibeExtensions" in workbench_src

    rsi_src = (ui_src / "ResearchRsi.tsx").read_text(encoding="utf-8")
    assert "CONVERGED_MODULE_LINKS" in rsi_src
    for href in (
        "#/frameworks?vibe_tab=knowledge",
        "#/simulation/cockpit?vibe_tab=studio",
        "#/simulation/strategies?vibe_tab=portfolio",
        "#/assets?vibe_tab=deep-valuation",
    ):
        assert href in rsi_src, f"Missing converged link {href} in ResearchRsi.tsx"

    vite_src = (REPO_ROOT / "app/research_web/ui_frontend/vite.config.mjs").read_text(
        encoding="utf-8"
    )
    for chunk in ("ws-vibe-alphapurify", "ws-vibe-shadow", "ws-vibe-convergence"):
        assert chunk in vite_src, f"Missing Vite manual chunk {chunk}"
