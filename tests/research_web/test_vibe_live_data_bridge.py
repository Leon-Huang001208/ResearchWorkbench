"""Unit & HTTP integration tests for Track V3 Local Real Data Bridge (`rsi_live_bridge`)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.research_rsi import forecast_ledger
from app.research_web.rsi_deep_research import company_valuation
from app.research_web.rsi_live_bridge import pit_adapters, routes
from app.research_web.store import Store, StoreError

API = "/api/research/rsi-live-bridge"


def _isolate_pit_env(monkeypatch, tmp_path: Path) -> None:
    """Point PIT lake env vars to an isolated empty temp directory."""
    isolated_lake = tmp_path / "isolated_empty_lake"
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(isolated_lake))
    monkeypatch.setenv("RESEARCH_DATA_HOME", str(tmp_path / "isolated_data_home"))
    monkeypatch.delenv("RWB_RESEARCH_LAKE_ROOT", raising=False)
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)


def _build_client(
    store: Store,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    app = FastAPI()
    app.include_router(routes.router)
    app.state.research = SimpleNamespace(store=store)
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return TestClient(app)


def _seed_local_pit_lake(store_root: Path) -> Path:
    db_path = store_root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript("""
            CREATE TABLE dim_assets (
                symbol TEXT PRIMARY KEY,
                name TEXT NOT NULL
            );
            CREATE TABLE bars_daily_raw (
                symbol TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                close REAL NOT NULL,
                pe_ttm REAL,
                pb_mrq REAL,
                available_at TEXT,
                source TEXT
            );
            CREATE TABLE financial_records_pit (
                symbol TEXT NOT NULL,
                business_date TEXT NOT NULL,
                available_at TEXT NOT NULL,
                report_type TEXT NOT NULL,
                roe_avg REAL,
                net_profit REAL,
                np_margin REAL,
                gp_margin REAL,
                eps_ttm REAL,
                cash_div_ps REAL,
                raw_json TEXT,
                source TEXT
            );
            CREATE TABLE sector_monthly_panel (
                period TEXT NOT NULL,
                sector_code TEXT NOT NULL,
                sector_name TEXT NOT NULL,
                prosperity REAL NOT NULL,
                earnings_revision REAL NOT NULL,
                valuation_pct REAL NOT NULL,
                momentum REAL NOT NULL,
                period_return REAL NOT NULL,
                available_at TEXT
            );
            """)
        conn.execute("INSERT INTO dim_assets VALUES ('600519.SH', '贵州茅台')")
        conn.execute("""
            INSERT INTO bars_daily_raw
            (symbol, trade_date, close, pe_ttm, pb_mrq, available_at, source)
            VALUES
            ('600519.SH', '2026-06-30', 1520.5, 22.4, 7.1, '2026-06-30', 'baostock'),
            ('600519.SH', '2026-09-15', 1688.0, 24.1, 7.6, '2026-09-15', 'baostock')
            """)
        conn.execute(
            """
            INSERT INTO financial_records_pit
            (symbol, business_date, available_at, report_type, roe_avg, net_profit,
             np_margin, gp_margin, eps_ttm, cash_div_ps, raw_json, source)
            VALUES
            (?, ?, ?, 'profit', 0.31, 420.0, 0.51, 0.915, 33.4, 25.0, ?, 'eastmoney_pit_cpd'),
            (?, ?, ?, 'profit', 0.32, 460.0, 0.52, 0.92, 36.6, 26.0, ?, 'eastmoney_pit_cpd')
            """,
            (
                "600519.SH",
                "2026-03-31",
                "2026-04-28",
                json.dumps(
                    {
                        "revenue": 820.0,
                        "gross_margin_pct": 91.5,
                        "diluted_shares": 12.56,
                        "operating_cashflow": 395.0,
                        "opening_cash": 610.0,
                        "opening_debt": 50.0,
                    }
                ),
                "600519.SH",
                "2026-06-30",
                "2026-08-20",
                json.dumps(
                    {
                        "revenue": 900.0,
                        "gross_margin_pct": 92.0,
                        "diluted_shares": 12.56,
                        "operating_cashflow": 440.0,
                        "opening_cash": 640.0,
                        "opening_debt": 45.0,
                    }
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


def _seed_monthly_facts(store_root: Path, *, batch_count: int = 3, receipt_count: int = 5) -> Path:
    db_path = store_root / "rsi_monthly_facts.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript("""
            CREATE TABLE monthly_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                market TEXT NOT NULL,
                field TEXT NOT NULL,
                batch_json TEXT NOT NULL
            );
            CREATE TABLE monthly_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target_period TEXT NOT NULL
            );
            """)
        for i in range(batch_count):
            conn.execute(
                "INSERT INTO monthly_batches (market, field, batch_json) VALUES (?, ?, ?)",
                (f"IDX_{i}", "dividend_yield", json.dumps({"facts": []})),
            )
        for i in range(receipt_count):
            conn.execute(
                "INSERT INTO monthly_receipts (target_period) VALUES (?)",
                (f"2026-0{(i % 9) + 1}",),
            )
        conn.commit()
    finally:
        conn.close()
    return db_path


def _make_sector_panels(
    months: int = 12, sectors: tuple[str, ...] = ("SW_A", "SW_B", "SW_C", "SW_D")
) -> list[dict]:
    rows: list[dict] = []
    for m in range(months):
        year = 2024 + (m // 12)
        month = (m % 12) + 1
        period = f"{year:04d}-{month:02d}"
        for idx, code in enumerate(sectors):
            rows.append(
                {
                    "period": period,
                    "sector_code": code,
                    "sector_name": f"行业_{code}",
                    "prosperity": 0.4 + 0.1 * ((m + idx) % 4),
                    "earnings_revision": 0.02 * (idx - 1),
                    "valuation_pct": 0.25 + 0.15 * idx,
                    "momentum": 0.03 * ((idx + 1) - (m % 2)),
                    "period_return": 0.01 * (idx + 1) - 0.005 * (m % 3),
                    "available_at": f"{period}-28",
                }
            )
    return rows


def test_probe_live_data_sources_empty_monthly_and_pit_lake(tmp_path: Path, monkeypatch) -> None:
    _isolate_pit_env(monkeypatch, tmp_path)
    store = Store(tmp_path / "store")

    # 1. Clean empty store: honest unavailable & creates ZERO extra DB files
    empty_probe = pit_adapters.probe_live_data_sources(store)
    assert empty_probe["status"] == "unavailable"
    assert empty_probe["primary_origin"] == "unavailable"
    assert empty_probe["pit_lake_ready"] is False
    assert empty_probe["monthly_batch_count"] == 0
    assert empty_probe["read_only"] is True
    assert not (store.root / "rsi_monthly_facts.sqlite3").exists()
    assert not (store.root / "rsi_forecast_ledger.sqlite3").exists()

    # 2. Monthly store populated -> partial / workdisk_monthly
    _seed_monthly_facts(store.root, batch_count=24, receipt_count=30)
    monthly_probe = pit_adapters.probe_live_data_sources(store)
    assert monthly_probe["status"] == "partial"
    assert monthly_probe["primary_origin"] == "workdisk_monthly"
    assert monthly_probe["monthly_batch_count"] == 24
    assert monthly_probe["monthly_receipt_count"] == 30
    assert monthly_probe["readiness"]["workdisk_monthly"] is True
    assert monthly_probe["readiness"]["local_pit_lake"] is False

    # 3. Local PIT lake populated -> ready / local_pit_lake
    _seed_local_pit_lake(store.root)
    full_probe = pit_adapters.probe_live_data_sources(store)
    assert full_probe["status"] == "ready"
    assert full_probe["primary_origin"] == "local_pit_lake"
    assert full_probe["pit_lake_ready"] is True
    assert full_probe["pit_lake_latest_trade_date"] == "2026-09-15"
    assert full_probe["readiness"]["company_prefill"] is True


def test_prefill_company_valuation_complete_partial_missing_and_pit_as_of(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate_pit_env(monkeypatch, tmp_path)
    store = Store(tmp_path / "store")

    # 1. Missing real data -> found=False, explicit missing_fields, NEVER invents fake prices
    missing = pit_adapters.prefill_company_valuation_from_local(
        store,
        symbol="999999.sh",
        pit_lookup=lambda symbol, as_of: None,
    )
    assert missing["symbol"] == "999999.SH"
    assert missing["found"] is False
    assert missing["complete"] is False
    assert missing["data_origin"] == "unavailable"
    assert missing["model_inputs"] == {}
    assert set(missing["missing_fields"]) == set(pit_adapters.REQUIRED_COMPANY_FIELDS)

    # 2. Partial real data -> lists missing_fields honestly without fabricating defaults
    partial = pit_adapters.prefill_company_valuation_from_local(
        store,
        symbol="600519.SH",
        as_of="2026-07-01",
        pit_lookup=lambda symbol, as_of: {
            "close": 1520.5,
            "revenue": 820.0,
            "gross_margin_pct": 91.5,
            "data_origin": "local_pit_lake",
        },
    )
    assert partial["found"] is True
    assert partial["complete"] is False
    assert partial["data_origin"] == "local_pit_lake"
    assert partial["model_inputs"]["current_price"] == 1520.5
    assert partial["model_inputs"]["gross_margin"] == 0.915
    assert "diluted_shares" not in partial["model_inputs"]
    assert "net_debt" not in partial["model_inputs"]
    assert partial["missing_fields"] == ["diluted_shares", "operating_cashflow", "net_debt"]

    # 3. Real local PIT SQLite with strict as_of zero-lookahead check
    _seed_local_pit_lake(store.root)
    pit_early = pit_adapters.prefill_company_valuation_from_local(
        store, symbol="600519.SH", as_of="2026-07-01"
    )
    assert pit_early["found"] is True
    assert pit_early["complete"] is True
    assert pit_early["missing_fields"] == []
    assert pit_early["data_origin"] == "local_pit_lake"
    # Must see 2026-06-30 bar (1520.5) & 2026-04-28 financial (revenue=820), NOT 2026-08-20/09-15!
    assert pit_early["model_inputs"]["current_price"] == 1520.5
    assert pit_early["model_inputs"]["revenue"] == 820.0
    assert pit_early["model_inputs"]["net_debt"] == -560.0
    assert pit_early["model_inputs"]["company_name"] == "贵州茅台"
    assert len(pit_early["provenance"]) >= 6

    # Verify model_inputs integrate cleanly with P6 company_valuation engine
    eval_res = company_valuation.evaluate_company_valuation(
        {
            "symbol": pit_early["symbol"],
            "company_name": pit_early["model_inputs"]["company_name"],
            "current_price": pit_early["model_inputs"]["current_price"],
            "diluted_shares": pit_early["model_inputs"]["diluted_shares"],
            "gross_margin": pit_early["model_inputs"]["gross_margin"],
            "opening_cash": pit_early["model_inputs"]["opening_cash"],
            "opening_debt": pit_early["model_inputs"]["opening_debt"],
        }
    )
    assert eval_res["balance_check_ok"] is True
    assert eval_res["three_statement_model"]["balance_check_ok"] is True


def test_load_live_sector_rotation_panel_success_lookahead_and_insufficient(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate_pit_env(monkeypatch, tmp_path)
    store = Store(tmp_path / "store")

    # 1. Sufficient real panel -> validates T-1 and feeds run_sector_rotation_backtest
    panels_12m = _make_sector_panels(months=12)
    live = pit_adapters.load_live_sector_rotation_panel(
        store,
        months=12,
        panel_loader=lambda store, months: {
            "data_origin": "local_pit_lake",
            "panels": panels_12m,
        },
        top_k=2,
    )
    assert live["status"] == "ok"
    assert live["data_origin"] == "local_pit_lake"
    assert live["pit_alignment"] == "strict_t_minus_1"
    assert live["available_months"] == 12
    assert live["sector_count"] == 4
    assert live["synthetic_fallback_used"] is False
    assert live["backtest"] is not None
    assert live["backtest"]["status"] == "ok"
    assert live["backtest"]["trade_periods"] == 11
    assert live["backtest"]["mode"] == "live_local_pit"

    # 2. Lookahead violation rows are rejected cleanly
    leaked_panels = _make_sector_panels(months=6)
    leaked_panels[0]["available_at"] = "2026-12-31"  # strictly after period 2024-01
    leaked_res = pit_adapters.load_live_sector_rotation_panel(
        store,
        months=6,
        panel_loader=lambda store, months: leaked_panels,
    )
    assert leaked_res["lookahead_rejected_rows"] == 1
    assert "SW_A" in leaked_res["missing_sectors"]

    # 3. Insufficient history -> honest insufficient_local_data, NEVER substitutes demo data
    short_panels = _make_sector_panels(months=5)
    insuff = pit_adapters.load_live_sector_rotation_panel(
        store,
        months=24,
        panel_loader=lambda store, months: {
            "data_origin": "local_pit_lake",
            "panels": short_panels,
            "expected_sectors": ["SW_A", "SW_B", "SW_C", "SW_D", "SW_MISSING"],
        },
    )
    assert insuff["status"] == "insufficient_local_data"
    assert insuff["available_months"] == 5
    assert insuff["required_months"] == 24
    assert "SW_MISSING" in insuff["missing_sectors"]
    assert insuff["backtest"] is None
    assert insuff["synthetic_fallback_used"] is False

    # 4. Completely empty disk -> unavailable + default missing_sectors
    empty_res = pit_adapters.load_live_sector_rotation_panel(store, months=24)
    assert empty_res["status"] == "insufficient_local_data"
    assert empty_res["data_origin"] == "unavailable"
    assert empty_res["available_months"] == 0
    assert len(empty_res["missing_sectors"]) > 0
    assert empty_res["backtest"] is None

    with pytest.raises(ValueError, match="months"):
        pit_adapters.load_live_sector_rotation_panel(store, months=True)  # type: ignore[arg-type]


def test_scan_forecast_settlement_hints_tenant_isolated_readonly_and_post_creation(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate_pit_env(monkeypatch, tmp_path)
    store = Store(tmp_path / "store")

    # 0. When forecast ledger DB does not exist, scanning does NOT create it
    no_db = pit_adapters.scan_forecast_settlement_hints(store, owner="alice", as_of="2026-10-01")
    assert no_db["open_forecast_count"] == 0
    assert no_db["auto_settled"] is False
    assert no_db["requires_human_confirm"] is True
    assert not (store.root / "rsi_forecast_ledger.sqlite3").exists()

    # Seed forecasts for alice (1 open overdue, 1 settled) and bob (1 open)
    fc_alice_open = forecast_ledger.create_forecast(
        store,
        owner="alice",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="target_price",
        unit="CNY",
        horizon_date="2026-08-31",
        base_value=1600.0,
        bull_value=1800.0,
        bear_value=1400.0,
        thesis="需求韧性",
    )
    fc_alice_settled = forecast_ledger.create_forecast(
        store,
        owner="alice",
        symbol="000858.SZ",
        entity_name="五粮液",
        metric="revenue",
        unit="亿元",
        horizon_date="2026-06-30",
        base_value=500.0,
        thesis="已核销预测",
    )
    forecast_ledger.settle_forecast(
        store,
        owner="alice",
        forecast_id=fc_alice_settled["id"],
        actual_value=510.0,
        observed_at="2026-07-01",
        attribution="thesis_confirmed",
        settlement_note="人工已核销",
    )
    fc_bob_open = forecast_ledger.create_forecast(
        store,
        owner="bob",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="revenue",
        unit="亿元",
        horizon_date="2026-08-31",
        base_value=850.0,
        thesis="Bob 私有预测",
    )

    # Backdate created_at via test-only ledger copy? No—table has immutable trigger!
    # Instead use an as_of strictly after today (or far future date in 2099) so
    # post-creation observations are naturally > created_at!
    future_obs_date = "2099-03-15"
    future_as_of = "2099-04-01"

    def _lookup(symbol: str, metric: str, after_date: str, as_of: str):
        if symbol == "600519.SH" and metric == "target_price":
            return {
                "suggested_actual": 1712.5,
                "observed_at": future_obs_date,
                "source_ref": "local_pit_lake:bars_daily_raw:600519.SH:2099-03-15",
                "data_origin": "local_pit_lake",
            }
        return None

    hints_alice = pit_adapters.scan_forecast_settlement_hints(
        store,
        owner="alice",
        as_of=future_as_of,
        metric_lookup=_lookup,
    )
    # Strictly tenant-isolated: only alice's open forecast (excludes settled & bob's)
    assert hints_alice["open_forecast_count"] == 1
    assert hints_alice["overdue_count"] == 1
    assert hints_alice["hint_ready_count"] == 1
    assert hints_alice["auto_settled"] is False
    assert hints_alice["requires_human_confirm"] is True
    assert len(hints_alice["hints"]) == 1

    hint = hints_alice["hints"][0]
    assert hint["forecast_id"] == fc_alice_open["id"]
    assert hint["forecast_id"] != fc_bob_open["id"]
    assert hint["symbol"] == "600519.SH"
    assert hint["metric"] == "target_price"
    assert hint["overdue"] is True
    assert hint["suggested_actual"] == 1712.5
    assert hint["observed_at"] == future_obs_date
    assert hint["auto_settled"] is False
    assert hint["requires_human_confirm"] is True

    # Observation BEFORE creation date must be rejected (no lookahead / stale leakage)
    stale_hints = pit_adapters.scan_forecast_settlement_hints(
        store,
        owner="alice",
        as_of=future_as_of,
        metric_lookup=lambda **kwargs: {
            "suggested_actual": 1200.0,
            "observed_at": "2020-01-01",
            "source_ref": "stale_bar",
        },
    )
    assert stale_hints["hint_ready_count"] == 0
    assert stale_hints["hints"][0]["suggested_actual"] is None
    assert stale_hints["hints"][0]["reason"] == "no_post_creation_observation"

    # Verify ledger was NEVER mutated (alice's open forecast is still open!)
    after_state = forecast_ledger.get_forecast(
        store, owner="alice", forecast_id=fc_alice_open["id"]
    )
    assert after_state["status"] == "open"
    assert after_state["settlement"] is None


def test_http_routes_auth_cache_control_and_endpoints(tmp_path: Path, monkeypatch) -> None:
    _isolate_pit_env(monkeypatch, tmp_path)
    store = Store(tmp_path / "store")
    _seed_local_pit_lake(store.root)
    _seed_monthly_facts(store.root, batch_count=12, receipt_count=12)

    # 1. Fail-closed 403 when principal cannot be resolved
    unauth_client = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)
    res_403 = unauth_client.get(f"{API}/status")
    assert res_403.status_code == 403
    assert res_403.json()["code"] == "live_bridge_identity_required"

    # 2. Authenticated principal gets 200 + Cache-Control: private, no-store on all 4 endpoints
    client = _build_client(store, monkeypatch, principal_id="alice", tenant_mode=False)

    st = client.get(f"{API}/status")
    assert st.status_code == 200
    assert st.headers.get("cache-control") == "private, no-store"
    st_json = st.json()
    assert st_json["pit_lake_ready"] is True
    assert st_json["monthly_batch_count"] == 12

    prefill = client.post(
        f"{API}/company/prefill",
        json={"symbol": "600519.sh", "as_of": "2026-07-01"},
    )
    assert prefill.status_code == 200
    assert prefill.headers.get("cache-control") == "private, no-store"
    prefill_json = prefill.json()
    assert prefill_json["found"] is True
    assert prefill_json["data_origin"] == "local_pit_lake"
    assert prefill_json["model_inputs"]["current_price"] == 1520.5

    # Invalid as_of -> 400
    bad_date = client.post(
        f"{API}/company/prefill",
        json={"symbol": "600519.SH", "as_of": "not-a-date"},
    )
    assert bad_date.status_code == 400

    # Sector rotation live -> insufficient_local_data when table empty
    sec = client.post(f"{API}/sector-rotation/live", json={"months": 24, "top_k": 3})
    assert sec.status_code == 200
    assert sec.headers.get("cache-control") == "private, no-store"
    assert sec.json()["status"] == "insufficient_local_data"
    assert sec.json()["synthetic_fallback_used"] is False

    # Reject bool for integer field
    bad_bool = client.post(f"{API}/sector-rotation/live", json={"months": True})
    assert bad_bool.status_code == 422

    # Forecast settlement hints
    hints = client.get(f"{API}/forecasts/settlement-hints")
    assert hints.status_code == 200
    assert hints.headers.get("cache-control") == "private, no-store"
    hints_json = hints.json()
    assert hints_json["owner"] == "alice"
    assert hints_json["auto_settled"] is False
    assert hints_json["requires_human_confirm"] is True


def test_real_pit_sqlite_sector_panel_and_forecast_hints_without_injectables(
    tmp_path: Path, monkeypatch
) -> None:
    _isolate_pit_env(monkeypatch, tmp_path)
    store = Store(tmp_path / "store")
    db_path = _seed_local_pit_lake(store.root)

    # Insert 6 months x 3 sectors into local PIT sector_monthly_panel + future bar/financial
    panels = _make_sector_panels(months=6, sectors=("SW_POWER", "SW_BANK", "SW_COAL"))
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executemany(
            """
            INSERT INTO sector_monthly_panel (
                period, sector_code, sector_name, prosperity,
                earnings_revision, valuation_pct, momentum,
                period_return, available_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    p["period"],
                    p["sector_code"],
                    p["sector_name"],
                    p["prosperity"],
                    p["earnings_revision"],
                    p["valuation_pct"],
                    p["momentum"],
                    p["period_return"],
                    p["available_at"],
                )
                for p in panels
            ],
        )
        conn.execute("""
            INSERT INTO bars_daily_raw
            (symbol, trade_date, close, pe_ttm, pb_mrq, available_at, source)
            VALUES ('600519.SH', '2099-03-10', 1950.0, 25.0, 8.0, '2099-03-10', 'baostock')
            """)
        conn.execute(
            """
            INSERT INTO financial_records_pit
            (symbol, business_date, available_at, report_type, roe_avg, net_profit,
             np_margin, gp_margin, eps_ttm, cash_div_ps, raw_json, source)
            VALUES ('600519.SH', '2099-03-31', '2099-04-20', 'profit', 0.33, 520.0,
                    0.53, 0.925, 41.0, 28.0, ?, 'eastmoney_pit_cpd')
            """,
            (json.dumps({"revenue": 1050.0, "gross_margin_pct": 92.5}),),
        )
        conn.commit()
    finally:
        conn.close()

    # 1. Production local PIT sector panel loader -> backtest runs directly
    sec_res = pit_adapters.load_live_sector_rotation_panel(store, months=6, top_k=2)
    assert sec_res["status"] == "ok"
    assert sec_res["data_origin"] == "local_pit_lake"
    assert sec_res["available_months"] == 6
    assert sec_res["sector_count"] == 3
    assert sec_res["backtest"] is not None
    assert sec_res["backtest"]["trade_periods"] == 5

    # 2. Production local PIT forecast hints scanner (target_price & revenue)
    forecast_ledger.create_forecast(
        store,
        owner="alice",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="target_price",
        unit="CNY",
        horizon_date="2099-04-01",
        base_value=1800.0,
        thesis="目标价跟踪",
    )
    forecast_ledger.create_forecast(
        store,
        owner="alice",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="revenue",
        unit="亿元",
        horizon_date="2099-04-30",
        base_value=1000.0,
        thesis="营收跟踪",
    )

    hints_res = pit_adapters.scan_forecast_settlement_hints(
        store, owner="alice", as_of="2099-05-01"
    )
    assert hints_res["open_forecast_count"] == 2
    assert hints_res["hint_ready_count"] == 2
    assert hints_res["data_origin"] == "local_pit_lake"
    assert hints_res["auto_settled"] is False
    assert hints_res["requires_human_confirm"] is True
    by_metric = {h["metric"]: h for h in hints_res["hints"]}
    assert by_metric["target_price"]["suggested_actual"] == 1950.0
    assert by_metric["target_price"]["observed_at"] == "2099-03-10"
    assert by_metric["revenue"]["suggested_actual"] == 1050.0
    assert by_metric["revenue"]["observed_at"] == "2099-04-20"


def test_zero_financial_values_preserved_in_prefill_and_pit_queries(
    tmp_path: Path, monkeypatch
) -> None:
    """Debt-free companies (opening_debt=0.0) and zero OCF/cash/net_profit must NOT be dropped."""
    _isolate_pit_env(monkeypatch, tmp_path)
    store = Store(tmp_path / "store")

    # 1. Injectable pit_lookup with opening_debt=0.0 and operating_cashflow=0.0
    res_lookup = pit_adapters.prefill_company_valuation_from_local(
        store,
        symbol="300750.SZ",
        as_of="2026-07-01",
        pit_lookup=lambda symbol, as_of: {
            "close": 210.0,
            "diluted_shares": 44.0,
            "revenue": 1200.0,
            "gross_margin": 0.25,
            "operating_cashflow": 0.0,
            "opening_cash": 500.0,
            "opening_debt": 0.0,
            "data_origin": "local_pit_lake",
        },
    )
    assert res_lookup["found"] is True
    assert res_lookup["complete"] is True
    assert res_lookup["missing_fields"] == []
    assert res_lookup["model_inputs"]["operating_cashflow"] == 0.0
    assert res_lookup["model_inputs"]["opening_debt"] == 0.0
    assert res_lookup["model_inputs"]["opening_cash"] == 500.0
    assert res_lookup["model_inputs"]["net_debt"] == -500.0

    # 2. Local PIT SQLite with opening_debt=0.0, operating_cashflow=0.0, and net_profit=0.0
    db_path = _seed_local_pit_lake(store.root)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("""
            INSERT INTO bars_daily_raw
            (symbol, trade_date, close, pe_ttm, pb_mrq, available_at, source)
            VALUES ('000001.SZ', '2026-06-30', 12.5, 6.0, 0.7, '2026-06-30', 'baostock')
            """)
        conn.execute(
            """
            INSERT INTO financial_records_pit
            (symbol, business_date, available_at, report_type, roe_avg, net_profit,
             np_margin, gp_margin, eps_ttm, cash_div_ps, raw_json, source)
            VALUES ('000001.SZ', '2099-03-31', '2099-04-15', 'profit', 0.0, 0.0,
                    0.0, 0.30, 0.0, 0.0, ?, 'eastmoney_pit_cpd')
            """,
            (
                json.dumps(
                    {
                        "revenue": 300.0,
                        "gross_margin_pct": 30.0,
                        "diluted_shares": 100.0,
                        "operating_cashflow": 0.0,
                        "opening_cash": 0.0,
                        "opening_debt": 0.0,
                        "parent_netprofit": 0.0,
                    }
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    res_sqlite = pit_adapters.prefill_company_valuation_from_local(
        store, symbol="000001.SZ", as_of="2099-05-01"
    )
    assert res_sqlite["found"] is True
    assert res_sqlite["complete"] is True
    assert res_sqlite["missing_fields"] == []
    assert res_sqlite["model_inputs"]["operating_cashflow"] == 0.0
    assert res_sqlite["model_inputs"]["opening_cash"] == 0.0
    assert res_sqlite["model_inputs"]["opening_debt"] == 0.0
    assert res_sqlite["model_inputs"]["net_debt"] == 0.0

    # 3. Forecast settlement hint also preserves 0.0 actual net_profit & operating_cashflow
    forecast_ledger.create_forecast(
        store,
        owner="alice",
        symbol="000001.SZ",
        entity_name="零负债示例",
        metric="net_profit",
        unit="亿元",
        horizon_date="2099-04-30",
        base_value=10.0,
        thesis="盈利持平测试",
    )
    hints_zero = pit_adapters.scan_forecast_settlement_hints(
        store, owner="alice", as_of="2099-05-01"
    )
    assert hints_zero["hint_ready_count"] == 1
    assert hints_zero["hints"][0]["suggested_actual"] == 0.0
    assert hints_zero["hints"][0]["auto_settled"] is False
    assert hints_zero["hints"][0]["requires_human_confirm"] is True
