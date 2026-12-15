"""Contract tests for PIT Research Lake tools mounted on /mcp/harness and /api/research/assets/pit-insights."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import httpx
from fastapi import FastAPI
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
from app.research_web.mcp_facade.pit_routes import router as pit_router
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import Backend

ORIGIN = "http://localhost"


def _pit_upstream():
    app = FastAPI()
    app.include_router(pit_router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app))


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


def test_pit_tools_exposed_and_callable_via_mcp_harness(tmp_path, monkeypatch, pit_offline):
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
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    monkeypatch.setenv("RWB_TENANT_USER", admin.id)
    upstream = _pit_upstream()
    app = create_gateway(store, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=True)
    app.state.mcp_facade.harness.datahub.client = upstream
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

        assert (
            client.post(
                "/api/research/internal/pit/read",
                headers={"Origin": ORIGIN},
                json={"user_id": admin.id, "name": "rwb_pit_allocate", "arguments": {}},
            ).status_code
            == 403
        )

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


def test_pit_invalid_receipt_keeps_database_result(tmp_path, monkeypatch):
    lake = tmp_path / "lake_root"
    _seed_mini_lake(lake)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake))
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    receipt = lake / "runs" / "latest_pipeline_receipt.json"
    receipt.parent.mkdir(exist_ok=True)
    receipt.write_text("[]", encoding="utf-8")
    result = pit_allocate()
    assert result["market_state"]["regime"] == "range"
    assert result["decay_monitor"] is None and result["tiers_backtest_summary"] is None


def test_pit_bridge_fails_closed_when_lake_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(tmp_path / "missing_dir"))
    assert pit_allocate()["available"] is False
    assert pit_diagnose_stock("300308.SZ")["available"] is False
    assert pit_query_stock_waves("300308.SZ")["available"] is False
    assert pit_pattern_probabilities()["available"] is False
    assert pit_industry_cycles()["available"] is False
    assert pit_wisdom_audit()["available"] is False


def test_asset_pit_insights_http_route_and_commercial_adapter_fail_closed(tmp_path, monkeypatch):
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


def test_pit_seven_dim_resonance_wiki_slot_and_five_stock_classes(tmp_path, monkeypatch):
    from app.research_web.asset_routes import router

    lake = tmp_path / "mini_lake_5classes"
    _seed_mini_lake(lake)
    db = sqlite3.connect(lake / "lake" / "research.sqlite3")
    extra_stocks = [
        ("600519.SH", "600519", "贵州茅台", "SH", "MAIN", "食品饮料", "白酒", 0, 1500.0, 22.0),
        ("920185.BJ", "920185", "贝特瑞", "BJ", "BJ", "电力设备", "北交", 0, 28.0, 18.0),
        ("600608.SH", "600608", "ST沪科", "SH", "ST", "商贸零售", "ST股", 1, 4.5, -15.0),
    ]
    for sym, code, name, ex, board, sector, tag, is_st, base_px, pe in extra_stocks:
        db.execute(
            "INSERT INTO stock_universe VALUES (?,?,?,?,?,?,?,0,'2026-12-11','test')",
            (sym, code, name, ex, board, sector, tag),
        )
        for idx in range(25):
            day = f"2026-11-{idx + 1:02d}"
            px = base_px + idx * 0.05
            db.execute(
                "INSERT INTO stock_daily_bars VALUES (?,?,?,?,?,?,?,?,10000,1e7,1.2,0.1,?,2.1,3.0,?,1.0,?,'test')",
                (sym, day, day, px, px + 0.2, px - 0.2, px, px, pe, is_st, px),
            )
    db.commit()
    db.close()

    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    # 1. MAIN board
    r_main = client.get("/api/research/assets/pit-insights?asset=600519.SH").json()
    assert r_main["available"] is True and r_main["found"] is True
    assert r_main["board"] == "MAIN" and r_main["is_st"] is False
    assert r_main["seven_dim_resonance"]["total_count"] == 7
    assert r_main["wiki_era_slot"]["status"] == "reserved"
    assert r_main["specialist_committee"]["industry_group"] == "consumer"

    # 2. CHINEXT board
    r_cy = client.get("/api/research/assets/pit-insights?asset=300308.SZ").json()
    assert r_cy["board"] == "CHINEXT"
    assert r_cy["seven_dim_resonance"]["scored_count"] == 7
    assert r_cy["wiki_era_slot"]["era_id"] == "2024_2026"
    assert r_cy["specialist_committee"]["industry_group"] == "tech"

    # 3. BJ 920xxx board (电力设备 routes to manufacturing, not shadowed by 电力)
    r_bj = client.get("/api/research/assets/pit-insights?asset=920185.BJ").json()
    assert r_bj["board"] == "BJ"
    assert r_bj["specialist_committee"]["industry_group"] == "manufacturing"
    assert "北交所" in r_bj["seven_dim_resonance"]["dimensions"]["macro_risk"]["evidence"]

    # 4. ST stock warning
    r_st = client.get("/api/research/assets/pit-insights?asset=600608.SH").json()
    assert r_st["is_st"] is True
    assert "ST" in r_st["seven_dim_resonance"]["dimensions"]["fundamental"]["evidence"]
    assert "ST" in r_st["seven_dim_resonance"]["dimensions"]["macro_risk"]["evidence"]

    # 5. Missing stock graceful degradation
    r_miss = client.get("/api/research/assets/pit-insights?asset=999999.SH").json()
    assert r_miss["available"] is True and r_miss["found"] is False


def test_mcp_harness_pit_auth_boundaries_and_e2e_verifier_script(
    tmp_path, monkeypatch, pit_offline
):
    from scripts.verify_mcp_harness_pit_e2e import run_verification

    lake = tmp_path / "mini_lake_e2e"
    _seed_mini_lake(lake)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake))

    # Without PAT -> honest MANUAL_REQUIRED (never fabricates or reads Keychain)
    manual = run_verification(url="http://localhost/mcp/harness", pat="")
    assert manual["status"] == "MANUAL_REQUIRED"
    assert manual["reason"] == "RWB_HARNESS_PAT_NOT_SET"

    store = AccountStore(tmp_path / "accounts_e2e", clock=lambda: 1000.0)
    admin = store.create_user("admin", "a safe admin password", "admin")
    pool = _StubPool({admin.id: Backend("http://primary.local", "primary-key")})
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    monkeypatch.setenv("RWB_TENANT_USER", admin.id)
    upstream = _pit_upstream()
    app = create_gateway(store, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=True)
    app.state.mcp_facade.harness.datahub.client = upstream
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
        created = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "pit-e2e-check", "ttl_days": 1},
            headers={"Origin": ORIGIN},
        ).json()
        raw_pat = created["token"]
        token_id = created["item"]["id"]

        # Forged PAT must be rejected with 401
        forged = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            headers={"Authorization": "Bearer rwb_pat_" + ("a" * 43)},
        )
        assert forged.status_code == 401

        def _testclient_poster(url, payload, *, headers, timeout=20.0):
            resp = client.post("/mcp/harness", json=payload, headers=headers)
            return resp.status_code, dict(resp.headers), resp.json()

        receipt = run_verification(
            url="http://localhost/mcp/harness",
            pat=raw_pat,
            symbol="300308.SZ",
            poster=_testclient_poster,
        )
        assert receipt["status"] == "PASS", receipt
        assert receipt["passed"] == receipt["total"]
        # Strict sanitization: raw PAT and its secret suffix must NEVER appear anywhere in the receipt
        import json as _json

        receipt_str = _json.dumps(receipt, ensure_ascii=False)
        assert raw_pat not in receipt_str
        assert raw_pat[8:16] not in receipt_str
        assert receipt["pat_prefix"].startswith("rwb_pat_***")

        # When PIT lake is absent/unmounted, verifier MUST return FAIL (never false PASS)
        monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(tmp_path / "missing_lake_e2e"))
        failed_receipt = run_verification(
            url="http://localhost/mcp/harness",
            pat=raw_pat,
            symbol="300308.SZ",
            poster=_testclient_poster,
        )
        assert failed_receipt["status"] == "FAIL"
        monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake))

        # Revoking the PAT immediately blocks subsequent calls
        assert (
            client.delete(
                f"/api/server/me/mcp-tokens/{token_id}",
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        revoked_resp = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            headers={"Authorization": f"Bearer {raw_pat}"},
        )
        assert revoked_resp.status_code == 401


def test_pit_harness_routes_only_to_token_owner(tmp_path, monkeypatch, pit_offline):
    from app.research_web.mcp_facade.harness import HarnessTokenStore
    from app.research_web.multiuser.runtime import RuntimeErrorSafe

    store = AccountStore(tmp_path / "accounts", clock=lambda: 1000.0)
    alice = store.create_user("alice", "a safe admin password", "admin")
    bob = store.create_user("bob", "a safe user password", "user")
    pool = _StubPool({bob.id: Backend("http://bob.local", "bob-key")})
    home = tmp_path / "bob"
    restricted = tmp_path / "alice"
    _seed_mini_lake(restricted)
    _seed_mini_lake(home / "a_share_research_lake")
    monkeypatch.setenv("RESEARCH_DATA_HOME", str(home))
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.setenv("RWB_TENANT_USER", bob.id)
    monkeypatch.delenv("RWB_RESEARCH_LAKE_ROOT", raising=False)
    monkeypatch.delenv("RWB_PIT_LAKE_ROOT", raising=False)
    tokens = HarnessTokenStore(store)
    pat = tokens.create_token(bob.id, label="pit-owner")[0]
    upstream = _pit_upstream()
    gateway = create_gateway(store, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=True)
    gateway.state.mcp_facade.harness.datahub.client = upstream
    connect = sqlite3.connect
    opened = []

    def audit(database, *args, **kwargs):
        if str(database).endswith((".sqlite3?mode=ro", "research.sqlite3", "knowledge.sqlite3")):
            opened.append(str(database))
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", audit)
    with TestClient(gateway, base_url=ORIGIN) as client:

        def call(arguments=None):
            reply = client.post(
                "/mcp/harness",
                headers={"Authorization": f"Bearer {pat}"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "rwb_pit_allocate", "arguments": arguments or {}},
                },
            )
            assert str(tmp_path) not in reply.text
            return reply.json()["result"]

        assert call()["structuredContent"]["market_state"]["regime"] == "range"
        assert opened and all(home.as_uri() in path and "mode=ro" in path for path in opened)
        opened.clear()
        assert call({"user_id": alice.id})["isError"]
        pool.running[bob.id] = Backend("http://127.0.0.1:8088", "")
        assert call()["isError"]
        pool.running[bob.id] = Backend("http://bob.local", "bob-key", service_only=True)
        assert call()["isError"]
        pool.running[bob.id] = Backend("http://bob.local", "bob-key")
        monkeypatch.setenv("RWB_TENANT_USER", alice.id)
        assert call()["isError"]
        monkeypatch.setenv("RWB_TENANT_USER", bob.id)
        monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(restricted))
        assert call()["structuredContent"]["reason"] == "pit_lake_forbidden"
        assert pit_wisdom_audit()["reason"] == "pit_lake_forbidden"
        (home / "linked").symlink_to(restricted, target_is_directory=True)
        monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(home / "linked"))
        assert call()["structuredContent"]["reason"] == "pit_lake_forbidden"

        monkeypatch.delenv("RWB_PIT_LAKE_ROOT")
        sidecar = home / "a_share_research_lake/lake/research.sqlite3-journal"
        sidecar.symlink_to(restricted / "lake/research.sqlite3")
        assert call()["structuredContent"]["reason"] == "pit_lake_forbidden"

        async def unavailable(user_id):
            assert user_id == bob.id
            raise RuntimeErrorSafe("runtime_not_running")

        monkeypatch.setattr(pool, "backend_for_readonly", unavailable)
        assert call()["isError"]
        assert not opened
