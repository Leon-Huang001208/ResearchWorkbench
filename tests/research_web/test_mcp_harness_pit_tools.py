"""Contract tests for PIT Research Lake tools mounted on /mcp/harness and /api/research/assets/pit-insights."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import httpx
from starlette.testclient import TestClient

from app.research_web.mcp_facade.harness import HARNESS_TOOL_NAMES
from app.research_web.mcp_facade.pit_research_bridge import (
    pit_allocate,
    pit_diagnose_stock,
    pit_industry_cycles,
    pit_pattern_probabilities,
    pit_query_stock_waves,
    pit_wisdom_audit,
)
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import Backend

ORIGIN = "http://localhost"


class _StubPool:
    def __init__(self, running: dict[str, Backend]):
        self.running = running

    async def backend_for(self, user_id: str) -> Backend:
        return self.running[user_id]

    async def backend_for_readonly(self, user_id: str) -> Backend:
        return self.running[user_id]

    async def stop(self, user_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


def _seed_mini_lake(root: Path) -> None:
    (root / "lake").mkdir(parents=True, exist_ok=True)
    (root / "knowledge").mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "lake" / "research.sqlite3")
    db.executescript("""
        CREATE TABLE stock_universe (symbol TEXT PRIMARY KEY, code TEXT, name TEXT, exchange TEXT, board_type TEXT, sector_sw1 TEXT, tag TEXT, is_golden_50 INT, as_of_date TEXT, source TEXT);
        CREATE TABLE stock_daily_bars (symbol TEXT, trade_date TEXT, available_at TEXT, open REAL, high REAL, low REAL, close REAL, preclose REAL, volume REAL, amount REAL, turnover_rate_pct REAL, pct_chg REAL, pe_ttm REAL, pb_mrq REAL, ps_ttm REAL, is_st INT, adj_factor REAL, close_qfq REAL, source TEXT);
        CREATE TABLE index_daily_bars (symbol TEXT, name TEXT, kind TEXT, trade_date TEXT, available_at TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL, pct_chg REAL, source TEXT);
        CREATE TABLE market_regime_daily (trade_date TEXT PRIMARY KEY, available_at TEXT, regime_label TEXT, trend_score REAL, sentiment_phase TEXT, fan_rotation_speed REAL, bubble_temp_score REAL, erp_spread REAL, growth_vs_value_20d REAL);
        CREATE TABLE financials_pit (symbol TEXT, stat_date TEXT, available_at TEXT, report_type TEXT, roe_avg REAL, yoy_ni REAL, eps_ttm REAL, cash_div_ps REAL, forecast_type TEXT, forecast_chg_up REAL);
        CREATE TABLE holder_count_pit (symbol TEXT, stat_date TEXT, available_at TEXT, holder_count REAL, holder_chg_pct REAL, avg_shares REAL);
        CREATE TABLE dragon_tiger_pit (symbol TEXT, trade_date TEXT, available_at TEXT, net_buy REAL, turnover_pct REAL, reason TEXT, interpretation TEXT);
        CREATE TABLE pattern_probability_cards (pattern_id TEXT PRIMARY KEY, pattern_name TEXT, category TEXT, direction TEXT, sample_count INT, stock_count INT, era_span TEXT, win_rate_20d REAL, win_rate_60d REAL, avg_ret_60d REAL, barrier_success_prob REAL, barrier_fail_prob REAL, barrier_dissipation_prob REAL, payoff_ratio REAL, oos_stability_pass INT, regime_matrix_json TEXT, seven_dim_lift_json TEXT);
        CREATE TABLE pattern_events_pit (event_id TEXT PRIMARY KEY, symbol TEXT, board_type TEXT, trade_date TEXT, available_at TEXT, pattern_id TEXT, category TEXT, direction TEXT, chip_profit_frac REAL, chip_conc90 REAL, details_json TEXT);
        CREATE TABLE waves_dual_level (wave_id TEXT PRIMARY KEY, symbol TEXT, board_type TEXT, level TEXT, direction TEXT, t_start TEXT, t_end TEXT, trading_days INT, start_price REAL, end_price REAL, ret_total REAL, ret_market_beta REAL, ret_industry_beta REAL, ret_alpha REAL, regime_at_start TEXT, era_id TEXT, dominant_drivers_json TEXT, capital_type TEXT, is_signal_led INT, confidence REAL);

        INSERT INTO stock_universe VALUES ('300308.SZ','300308','中际旭创','SZ','CHINEXT','通信','AI光模块',1,'2026-12-11','test');
        INSERT INTO market_regime_daily VALUES ('2026-12-11','2026-12-11','range',55.0,'ferment',62.0,40.0,3.1,4.5);
        INSERT INTO financials_pit VALUES ('300308.SZ','2026-09-30','2026-10-25','profit',0.35,NULL,4.0,NULL,NULL,NULL);
        INSERT INTO financials_pit VALUES ('300308.SZ','2026-09-30','2026-10-25','growth',NULL,1.80,NULL,NULL,NULL,NULL);
        INSERT INTO holder_count_pit VALUES ('300308.SZ','2026-09-30','2026-10-25',85000,-6.2,12000);
        INSERT INTO pattern_probability_cards VALUES ('vcp_contraction','VCP波动率收敛突破','bottom','bullish',5000,150,'2005..2026',0.52,0.55,0.06,0.34,0.48,0.18,1.85,1,'{}','{}');
        INSERT INTO pattern_events_pit VALUES ('300308.SZ:2026-12-11:vcp_contraction','300308.SZ','CHINEXT','2026-12-11','2026-12-11','vcp_contraction','bottom','bullish',0.72,0.12,'{"chip_overhead":0.18}');
        INSERT INTO waves_dual_level VALUES ('300308.SZ:trend:up:2026-01-05:2026-12-11','300308.SZ','CHINEXT','trend','up','2026-01-05','2026-12-11',180,100.0,220.0,1.2,0.1,0.3,0.9,'bull','2024_2026','["戴维斯双击"]','institution_trend',1,0.85);
        """)
    for idx in range(65):
        day = (
            f"2026-10-{(idx % 28) + 1:02d}"
            if idx < 28
            else (f"2026-11-{(idx % 28) + 1:02d}" if idx < 56 else f"2026-12-{idx - 53:02d}")
        )
        px = 150.0 + idx * 1.1
        db.execute(
            "INSERT INTO stock_daily_bars VALUES ('300308.SZ',?,?,?,?,?,?,?,100000,1e8,2.1,0.5,22.0,5.2,6.1,0,1.0,?,'test')",
            (day, day, px, px + 1, px - 1, px, px - 0.5, px),
        )
        db.execute(
            "INSERT INTO index_daily_bars VALUES ('518880.SH','黄金ETF','etf',?,?,5.0,5.1,4.9,?,1000,5000,0.1,'test')",
            (day, day, 5.0 + idx * 0.01),
        )
        db.execute(
            "INSERT INTO index_daily_bars VALUES ('801770.SI','通信','sw1',?,?,2000,2010,1990,?,1000,5000,0.2,'test')",
            (day, day, 2000.0 + idx * 5.0),
        )
    db.commit()
    db.close()

    kdb = sqlite3.connect(root / "knowledge" / "knowledge.sqlite3")
    kdb.executescript("""
        CREATE TABLE wisdom_verification_cards (card_id TEXT PRIMARY KEY, source_type TEXT, source_id TEXT, title TEXT, author_or_broker TEXT, published_at TEXT, sector_or_topic TEXT, logic_chain TEXT, chart_metrics_json TEXT, testable_rules_json TEXT, pit_test_result_json TEXT, framework_grade TEXT, conclusion_grade TEXT, updated_at TEXT);
        INSERT INTO wisdom_verification_cards VALUES ('master:william-oneil','master','william-oneil','威廉·欧奈尔','威廉·欧奈尔','historical','CANSLIM','新高+高增','[]','[]','{"win_60d_pct":58.3}','核心大师','✅','2026-12-12');
        """)
    kdb.commit()
    kdb.close()


def test_pit_tools_exposed_and_callable_via_mcp_harness(tmp_path, monkeypatch):
    lake = tmp_path / "mini_lake"
    _seed_mini_lake(lake)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake))

    for expected in (
        "rwb_pit_allocate",
        "rwb_pit_diagnose_stock",
        "rwb_pit_query_stock_waves",
        "rwb_pit_pattern_probabilities",
        "rwb_pit_industry_cycles",
        "rwb_pit_wisdom_audit",
    ):
        assert expected in HARNESS_TOOL_NAMES

    store = AccountStore(tmp_path / "accounts", clock=lambda: 1000.0)
    admin = store.create_user("admin", "a safe admin password", "admin")
    pool = _StubPool({admin.id: Backend("http://primary.local", "primary-key")})
    upstream = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={}))
    )
    app = create_gateway(store, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=True)
    client = TestClient(app, base_url=ORIGIN)

    with client:
        assert (
            client.post(
                "/api/server/login",
                json={"username": "admin", "password": "a safe admin password"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        tok = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "pit-test", "ttl_days": 7},
            headers={"Origin": ORIGIN},
        ).json()["token"]
        auth = {"Authorization": f"Bearer {tok}"}

        # 1. rwb_pit_allocate
        r1 = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "rwb_pit_allocate", "arguments": {}},
            },
            headers=auth,
        )
        assert r1.status_code == 200
        d1 = r1.json()["result"]["structuredContent"]
        assert d1["available"] is True
        assert d1["market_state"]["regime"] == "range"

        # 2. rwb_pit_diagnose_stock
        r2 = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "rwb_pit_diagnose_stock", "arguments": {"symbol": "300308"}},
            },
            headers=auth,
        )
        assert r2.status_code == 200
        d2 = r2.json()["result"]["structuredContent"]
        assert d2["found"] is True
        assert d2["symbol"] == "300308.SZ"
        assert d2["key_pit_metrics"]["latest_pit_roe_pct"] == 35.0
        assert len(d2["recent_patterns"]) == 1

        # 3. rwb_pit_query_stock_waves
        r3 = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "rwb_pit_query_stock_waves",
                    "arguments": {"symbol": "300308.SZ"},
                },
            },
            headers=auth,
        )
        assert r3.json()["result"]["structuredContent"]["total_waves"] == 1

        # 4. rwb_pit_pattern_probabilities
        r4 = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "rwb_pit_pattern_probabilities",
                    "arguments": {"category": "bottom"},
                },
            },
            headers=auth,
        )
        assert r4.json()["result"]["structuredContent"]["total"] == 1

        # 5. rwb_pit_industry_cycles
        r5 = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "rwb_pit_industry_cycles", "arguments": {}},
            },
            headers=auth,
        )
        assert r5.json()["result"]["structuredContent"]["sw1_count"] == 1

        # 6. rwb_pit_wisdom_audit
        r6 = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "rwb_pit_wisdom_audit", "arguments": {"source_type": "master"}},
            },
            headers=auth,
        )
        assert r6.json()["result"]["structuredContent"]["total_matching"] == 1


def test_pit_bridge_fails_closed_when_lake_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(tmp_path / "missing_dir"))
    assert pit_allocate()["available"] is False
    assert pit_diagnose_stock("300308.SZ")["available"] is False
    assert pit_query_stock_waves("300308.SZ")["available"] is False
    assert pit_pattern_probabilities()["available"] is False
    assert pit_industry_cycles()["available"] is False
    assert pit_wisdom_audit()["available"] is False


def test_asset_pit_insights_http_route_and_commercial_adapter_fail_closed(tmp_path, monkeypatch):
    from fastapi import FastAPI

    from app.research_web.asset_routes import router
    from research_engine.ingest.rwb_commercial_adapter import probe_rwb_commercial_readiness

    lake = tmp_path / "mini_lake_http"
    _seed_mini_lake(lake)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake))
    monkeypatch.delenv("RWB_HARNESS_PAT", raising=False)

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    resp = client.get("/api/research/assets/pit-insights?asset=300308.SZ")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True and body["found"] is True
    assert body["key_pit_metrics"]["latest_pit_roe_pct"] == 35.0
    assert body["waves"]["total_waves"] == 1

    # Commercial adapter strictly fails closed when no PAT is set (never bypasses Keychain)
    probe = probe_rwb_commercial_readiness()
    assert probe["authorized"] is False
    assert probe["reason"] == "RWB_HARNESS_PAT_NOT_SET"
