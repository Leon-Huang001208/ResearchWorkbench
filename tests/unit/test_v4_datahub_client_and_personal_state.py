"""Unit tests for Phase 1 DataHub client, personal SQLite state, and DataHub provider gaps."""

from __future__ import annotations

import ast
import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.research_web.datahub import providers_global_indices
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers_global_indices import (
    EXTENDED_TENCENT_SYMBOLS,
    parse_sina_macro_quotes,
    parse_tencent_chart,
    resolve_global_index_id,
)
from app.research_web.datahub.providers_market_calendar import (
    CHINA_CALENDAR_SOURCES,
    OFFICIAL_SOURCES,
    fetch_china_calendar,
    parse_china_macro_calendar,
    parse_cls_summit_calendar,
    parse_eastmoney_ipo_schedule,
    parse_midday_sina_sectors,
    parse_tencent_index_turnover,
)
from research_engine.backtest.trade_journal import TradeDecisionJournal, TradeDecisionRecord
from research_engine.ingest.lake_store import connect_research, ensure_databases
from research_engine.ops.datahub_client import (
    DEFAULT_DATAHUB_HTTP_URL,
    DataHubClientConfig,
    DataHubToolClient,
    load_datahub_client_config,
    load_lake_calendar_fallback,
    load_lake_stock_quotes_fallback,
)
from research_engine.ops.personal_state import (
    DEFAULT_PREFERENCES,
    aggregate_journal_positions,
    compute_mandate_rebalance_diff,
    ensure_personal_state_tables,
    filter_intraday_alerts_with_cooldown,
    get_all_preferences,
    get_default_mandate,
    get_latest_mandate_snapshot,
    get_pinned_mandates,
    is_1430_push_enabled,
    is_in_watchlist,
    list_mandate_snapshots,
    list_watchlist,
    parse_position_size_token,
    remove_watchlist_item,
    reset_intraday_alert_cooldown,
    save_mandate_snapshot,
    set_1430_push_enabled,
    set_default_mandate,
    set_pinned_mandates,
    should_emit_intraday_alert,
    toggle_watchlist_item,
    upsert_watchlist_item,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Layer Boundary Compliance Tests (ZERO imports of app.research_web)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rel_path",
    [
        "research_engine/ops/datahub_client.py",
        "research_engine/ops/personal_state.py",
    ],
)
def test_zero_app_research_web_imports(rel_path: str):
    source = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=rel_path)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    forbidden = [
        m for m in imported if m == "app.research_web" or m.startswith("app.research_web.")
    ]
    assert forbidden == [], f"Forbidden imports in {rel_path}: {forbidden}"


# ---------------------------------------------------------------------------
# DataHubToolClient Tests
# ---------------------------------------------------------------------------


def test_load_datahub_client_config_secret_hygiene(tmp_path: Path):
    secret_file = tmp_path / "datahub_client.json"
    secret_file.write_text(
        json.dumps(
            {
                "base_url": "http://127.0.0.1:8088",
                "bearer_token": "secret-pat-xyz-999",
                "session_cookie": "sess-cookie-abc",
                "page_user": "usr-001",
                "timeout_seconds": 4.5,
                "max_concurrency": 4,
            }
        ),
        encoding="utf-8",
    )

    # Loose permissions (0644) must be rejected
    os.chmod(secret_file, 0o644)
    with pytest.raises(PermissionError, match="requires_0600_mode"):
        load_datahub_client_config(secret_file, env={})

    # Symlink must be rejected
    link = tmp_path / "link_secret.json"
    link.symlink_to(secret_file)
    with pytest.raises(PermissionError, match="must_be_regular_file"):
        load_datahub_client_config(link, env={})

    # Proper 0600 regular file succeeds and env overrides file
    os.chmod(secret_file, 0o600)
    cfg = load_datahub_client_config(
        secret_file,
        env={"RWB_DATAHUB_HTTP_URL": "http://127.0.0.1:18088"},
    )
    assert cfg.base_url == "http://127.0.0.1:18088"
    assert cfg.origin == "http://127.0.0.1:18088"
    assert cfg.bearer_token == "secret-pat-xyz-999"
    assert cfg.session_cookie == "sess-cookie-abc"
    assert cfg.page_user == "usr-001"
    assert cfg.timeout_seconds == 4.5
    assert cfg.max_concurrency == 4
    summary_text = json.dumps(cfg.sanitized_summary())
    assert "secret-pat-xyz-999" not in summary_text
    assert "sess-cookie-abc" not in summary_text


@pytest.mark.asyncio
async def test_datahub_http_execute_headers_body_and_envelope():
    seen: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            {
                "method": request.method,
                "url": str(request.url),
                "headers": dict(request.headers),
                "body": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(
            200,
            json={
                "tool_name": "get_index_quote",
                "status": "complete",
                "data_success": True,
                "source": "global_indices",
                "provider": "tencent",
                "as_of": "2026-12-19T15:00:00+08:00",
                "rows": [{"index_id": "SSE", "price": 3400.12, "change_pct": 0.85}],
            },
        )

    client = DataHubToolClient(
        DataHubClientConfig(
            base_url=DEFAULT_DATAHUB_HTTP_URL,
            origin=DEFAULT_DATAHUB_HTTP_URL,
            bearer_token="tok-123",
            session_cookie="sid-456",
            page_user="u-789",
            tenant_gateway_key="tkey-000",
        ),
        async_transport=httpx.MockTransport(handler),
    )
    env = await client.get_index_quote(index_set="global-v1", refresh=True)
    assert env["ok"] is True
    assert env["degraded"] is False
    assert env["source_tool"] == "get_index_quote"
    assert env["error"] is None
    assert env["provider"] == "tencent"
    assert len(env["rows"]) == 1
    assert env["rows"][0]["index_id"] == "SSE"

    assert len(seen) == 1
    req = seen[0]
    assert req["method"] == "POST"
    assert req["url"] == "http://127.0.0.1:8088/api/research/data/tools/get_index_quote/execute"
    assert req["headers"]["origin"] == "http://127.0.0.1:8088"
    assert req["headers"]["content-type"] == "application/json"
    assert req["headers"]["authorization"] == "Bearer tok-123"
    assert req["headers"]["cookie"] == "rwb_session=sid-456"
    assert req["headers"]["x-rwb-page-user"] == "u-789"
    assert req["headers"]["x-rwb-tenant-gateway-key"] == "tkey-000"
    assert req["body"] == {
        "arguments": {"index_set": "global-v1", "refresh": True},
        "refresh": True,
        "scope": "market",
    }


@pytest.mark.asyncio
async def test_datahub_mcp_harness_mode_with_async_poll():
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer pat-mcp-1"
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        calls.append(method)
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "mcp-sid-01"},
                json={"jsonrpc": "2.0", "id": body["id"], "result": {"serverInfo": {}}},
            )
        assert request.headers.get("mcp-session-id") == "mcp-sid-01"
        tool = body["params"]["name"]
        if tool == "rwb_datahub_execute_tool":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "structuredContent": {"id": "job-42", "status": "running"},
                    },
                },
            )
        assert tool == "rwb_datahub_status"
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "structuredContent": {
                        "id": "job-42",
                        "status": "completed",
                        "data_success": True,
                        "provider": "eastmoney",
                        "as_of": "2026-12-19",
                        "result": {"items": [{"symbol": "600519.SH", "price": 1520.0}]},
                    }
                },
            },
        )

    client = DataHubToolClient(
        base_url="http://127.0.0.1:3081/mcp/harness",
        bearer_token="pat-mcp-1",
        timeout_seconds=3.0,
        async_transport=httpx.MockTransport(handler),
    )
    env = await client.execute_tool("get_stock_quote", {"assets": ["600519.SH"]})
    assert env["ok"] is True
    assert env["degraded"] is False
    assert env["rows"] == [{"symbol": "600519.SH", "price": 1520.0}]
    assert calls == ["initialize", "tools/call", "tools/call"]


@pytest.mark.asyncio
async def test_datahub_concurrent_timeout_isolation_and_lake_fallback(tmp_path: Path):
    db_path = tmp_path / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, create_legacy_views=False)
    with connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute("""
            INSERT INTO bars_daily_raw (
                symbol, trade_date, asset_type, open, high, low, close, preclose,
                pct_chg, available_at, pit_basis, source
            ) VALUES
                ('600519.SH', '2026-12-18', 'stock', 1500, 1530, 1495, 1520, 1500, 1.33,
                 '2026-12-18T15:00:00+08:00', 'vendor_native', 'baostock')
            """)
        conn.execute("""
            INSERT INTO economic_calendar_pit (
                event_id, country, indicator, business_date, available_at, pit_basis,
                importance, source
            ) VALUES
                ('ev1', 'CN', '中国 LPR 报价', '2026-12-20', '2026-12-18T00:00:00Z',
                 'official_release', 'high', 'official')
            """)
        conn.commit()

    active = 0
    max_active = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        try:
            url = str(request.url)
            if "slow_tool" in url:
                await asyncio.sleep(0.5)
                return httpx.Response(200, json={"data_success": True, "rows": []})
            if "down_tool" in url:
                return httpx.Response(503, json={"error": {"code": "datahub_busy"}})
            await asyncio.sleep(0.02)
            return httpx.Response(
                200,
                json={
                    "data_success": True,
                    "provider": "tencent",
                    "as_of": "2026-12-19",
                    "rows": [{"symbol": "000001.SH", "price": 3400.0}],
                },
            )
        finally:
            active -= 1

    client = DataHubToolClient(
        base_url="http://127.0.0.1:8088",
        timeout_seconds=0.15,
        max_concurrency=2,
        async_transport=httpx.MockTransport(handler),
    )

    batch = await client.execute_many(
        [
            {
                "key": "fast_1",
                "tool_name": "get_index_quote",
                "arguments": {"index_set": "global-v1"},
            },
            {
                "key": "slow",
                "tool_name": "slow_tool",
                "arguments": {},
                "timeout": 0.12,
                "fallback_fn": lambda: load_lake_stock_quotes_fallback(
                    ["600519.SH"], db_path=db_path
                ),
            },
            {
                "key": "down",
                "tool_name": "down_tool",
                "arguments": {},
                "fallback_fn": lambda: load_lake_calendar_fallback(
                    start_date="2026-12-19", end_date="2026-12-25", db_path=db_path
                ),
            },
            {
                "key": "fast_2",
                "tool_name": "get_index_quote",
                "arguments": {"index_set": "global-v1"},
            },
        ],
        max_concurrency=2,
    )

    assert max_active <= 2
    assert batch["fast_1"]["ok"] is True and batch["fast_1"]["degraded"] is False
    assert batch["fast_2"]["ok"] is True and batch["fast_2"]["degraded"] is False

    # Slow tool timed out and cleanly degraded to local lake snapshot
    assert batch["slow"]["ok"] is False
    assert batch["slow"]["degraded"] is True
    assert batch["slow"]["error"] == "timeout"
    assert batch["slow"]["fallback_used"] is True
    assert batch["slow"]["provider"] == "local_lake_snapshot"
    assert batch["slow"]["rows"][0]["symbol"] == "600519.SH"
    assert batch["slow"]["rows"][0]["price"] == 1520.0

    # 503 tool cleanly degraded to local calendar fallback
    assert batch["down"]["ok"] is False
    assert batch["down"]["degraded"] is True
    assert batch["down"]["error"] == "http_503:datahub_busy"
    assert batch["down"]["fallback_used"] is True
    assert batch["down"]["rows"][0]["title"] == "中国 LPR 报价"


def test_datahub_sync_wrapper():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data_success": True, "rows": [{"symbol": "300308.SZ", "price": 128.5}]},
        )

    client = DataHubToolClient(
        base_url="http://127.0.0.1:8088",
        sync_transport=httpx.MockTransport(handler),
    )
    res = client.execute_tool_sync("get_stock_quote", {"assets": ["300308.SZ"]})
    assert res["ok"] is True
    assert res["degraded"] is False
    assert res["rows"][0]["price"] == 128.5


# ---------------------------------------------------------------------------
# Personal SQLite State Tests (3 tables + positions + cooldown)
# ---------------------------------------------------------------------------


def test_personal_watchlist_crud_and_asset_types(tmp_path: Path):
    db_path = tmp_path / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, create_legacy_views=False)
    init = ensure_personal_state_tables(db_path=db_path)
    assert init["ok"] is True
    assert (tmp_path / ".lake.lock").exists()

    # All 4 supported asset types
    w_stock = upsert_watchlist_item(
        "600519",
        name="贵州茅台",
        asset_type="stock",
        target_buy_price=1450.0,
        alert_price=1420.0,
        note="核心消费白马",
        db_path=db_path,
    )
    assert w_stock["symbol"] == "600519.SH"
    assert w_stock["target_buy_price"] == 1450.0

    upsert_watchlist_item("000680.SH", name="科创综指", asset_type="index", db_path=db_path)
    upsert_watchlist_item("COMEXGC", name="COMEX黄金", asset_type="benchmark", db_path=db_path)
    upsert_watchlist_item("通信", name="申万通信", asset_type="sector", db_path=db_path)

    with pytest.raises(ValueError, match="invalid_watchlist_asset_type"):
        upsert_watchlist_item("BTC", asset_type="crypto", db_path=db_path)

    all_items = list_watchlist(db_path=db_path)
    assert len(all_items) == 4
    assert len(list_watchlist(asset_type="index", db_path=db_path)) == 1
    assert is_in_watchlist("600519", db_path=db_path) is True

    # Toggle removes existing, then re-adds
    t1 = toggle_watchlist_item("600519", db_path=db_path)
    assert t1["action"] == "removed" and t1["in_watchlist"] is False
    assert is_in_watchlist("600519.SH", db_path=db_path) is False

    t2 = toggle_watchlist_item("600519", name="贵州茅台", asset_type="stock", db_path=db_path)
    assert t2["action"] == "added" and t2["in_watchlist"] is True

    rem = remove_watchlist_item("COMEXGC", asset_type="benchmark", db_path=db_path)
    assert rem["removed"] is True and rem["deleted_count"] == 1


def test_mandate_snapshots_and_real_rebalance_diff(tmp_path: Path):
    db_path = tmp_path / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, create_legacy_views=False)

    save_mandate_snapshot(
        "macro_tactical",
        "2026-12-12",
        {"A股宽基": 0.40, "10Y国债": 0.30, "COMEX黄金": 0.20, "现金": 0.10},
        regime="range_chop",
        db_path=db_path,
    )
    save_mandate_snapshot(
        "macro_tactical",
        "2026-12-19",
        {"A股宽基": 0.55, "10Y国债": 0.20, "COMEX黄金": 0.20, "港股科技": 0.05},
        regime="bull_main_wave",
        db_path=db_path,
    )

    snaps = list_mandate_snapshots("macro_tactical", db_path=db_path)
    assert [s["as_of_date"] for s in snaps] == ["2026-12-19", "2026-12-12"]

    prior = get_latest_mandate_snapshot("macro_tactical", before_date="2026-12-19", db_path=db_path)
    assert prior is not None and prior["as_of_date"] == "2026-12-12"

    diff = compute_mandate_rebalance_diff(
        "macro_tactical",
        {"A股宽基": 0.55, "10Y国债": 0.20, "COMEX黄金": 0.20, "港股科技": 0.05},
        as_of_date="2026-12-19",
        db_path=db_path,
    )
    assert diff["has_previous_snapshot"] is True
    assert diff["prev_as_of_date"] == "2026-12-12"
    by_asset = {item["asset"]: item for item in diff["items"]}
    assert by_asset["A股宽基"]["delta_pct"] == 15.0 and by_asset["A股宽基"]["action"] == "加仓"
    assert by_asset["10Y国债"]["delta_pct"] == -10.0 and by_asset["10Y国债"]["action"] == "减仓"
    assert by_asset["COMEX黄金"]["delta_pct"] == 0.0 and by_asset["COMEX黄金"]["action"] == "维持"
    assert by_asset["港股科技"]["action"] == "新建"
    assert by_asset["现金"]["action"] == "清仓"
    assert diff["one_way_turnover_pct"] == 20.0


def test_personal_preferences_defaults_and_validation(tmp_path: Path):
    db_path = tmp_path / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, create_legacy_views=False)

    assert get_default_mandate(db_path=db_path) == DEFAULT_PREFERENCES["default_mandate"]
    assert get_pinned_mandates(db_path=db_path) == DEFAULT_PREFERENCES["pinned_mandates"]
    assert is_1430_push_enabled(db_path=db_path) is True

    set_default_mandate("dividend_barbell", db_path=db_path)
    set_pinned_mandates(
        ["dividend_barbell", "all_weather", "fixed_income_plus", "equity_mixed"],
        db_path=db_path,
    )
    set_1430_push_enabled(False, db_path=db_path)

    prefs = get_all_preferences(db_path=db_path)
    assert prefs["default_mandate"] == "dividend_barbell"
    assert prefs["pinned_mandates"] == [
        "dividend_barbell",
        "all_weather",
        "fixed_income_plus",
        "equity_mixed",
    ]
    assert prefs["enable_1430_push"] is False

    with pytest.raises(ValueError, match="invalid_mandate_id"):
        set_default_mandate("unknown_mandate", db_path=db_path)


def test_weighted_average_cost_partial_close_and_equal_weight(tmp_path: Path):
    assert parse_position_size_token("100股") == (100.0, None)
    assert parse_position_size_token("5万") == (None, 50000.0)
    assert parse_position_size_token("2.5万元") == (None, 25000.0)
    assert parse_position_size_token("12000元") == (None, 12000.0)

    db_path = tmp_path / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, create_legacy_views=False)
    with connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute("""
            INSERT INTO dim_assets (
                symbol, code, name, asset_type, exchange, board_type,
                sector_sw1, as_of_date, source
            ) VALUES
                ('300308.SZ', '300308', '中际旭创', 'stock', 'SZ', 'CHINEXT', '通信', '2026-12-18', 'test'),
                ('600519.SH', '600519', '贵州茅台', 'stock', 'SH', 'MAIN', '食品饮料', '2026-12-18', 'test'),
                ('000063.SZ', '000063', '中兴通讯', 'stock', 'SZ', 'MAIN', '通信', '2026-12-18', 'test')
            """)
        conn.commit()

    journal = TradeDecisionJournal(db_path=db_path, lake_root=tmp_path)
    # 1. Sized position with two buys + partial close:
    # Buy 100 @ 100 + Buy 200 @ 130 -> avg cost = 120.0, qty = 300
    journal.record_decision(
        TradeDecisionRecord(
            symbol="300308.SZ",
            action="buy",
            trade_date="2026-12-01",
            framework_id="fw_26",
            stop_loss_price=92.0,
            fill_price=100.0,
            snapshot_7d={"shares": 100},
            entry_id="e1",
        )
    )
    # Persist shares inside envelope explicitly (matching snapshot_7d_json top-level fields)
    with connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute(
            "UPDATE trade_decision_journal SET snapshot_7d_json = ? WHERE entry_id = 'e1'",
            (json.dumps({"fill_price": 100.0, "shares": 100}),),
        )
        conn.execute(
            """
            INSERT INTO trade_decision_journal (
                entry_id, symbol, action, trade_date, framework_id,
                stop_loss_price, snapshot_7d_json, notes, created_at
            ) VALUES
                ('e2', '300308.SZ', 'buy', '2026-12-05', 'fw_26', 110.0,
                 ?, '加仓', '2026-12-05T02:00:00Z'),
                ('e3', '300308.SZ', 'sell', '2026-12-10', 'fw_26', NULL,
                 ?, '部分止盈', '2026-12-10T02:00:00Z'),
                ('e4', '600519.SH', 'buy', '2026-12-02', 'fw_01', 1420.0,
                 ?, '底仓', '2026-12-02T01:00:00Z'),
                ('e5', '600519.SH', 'sell', '2026-12-15', 'fw_01', NULL,
                 ?, '全平', '2026-12-15T01:00:00Z'),
                ('e6', '000063.SZ', 'buy', '2026-12-12', 'fw_26', 32.0,
                 ?, '未填股数等权', '2026-12-12T01:00:00Z')
            """,
            (
                json.dumps({"fill_price": 130.0, "shares": 200}),
                json.dumps({"fill_price": 150.0, "shares": 100}),
                json.dumps({"fill_price": 1500.0, "shares": 10}),
                json.dumps({"fill_price": 1650.0}),  # No qty => full close
                json.dumps({"fill_price": 34.0}),  # No qty => equal_weight
            ),
        )
        conn.commit()

    agg = aggregate_journal_positions(
        db_path=db_path,
        live_quotes={
            "300308.SZ": {"price": 132.0, "change_pct": 2.5, "as_of": "2026-12-19 11:30"},
            "000063.SZ": {"price": 31.5, "change_pct": -4.2, "as_of": "2026-12-19 11:30"},
        },
    )

    assert agg["summary"]["open_count"] == 2
    assert agg["summary"]["closed_count"] == 2
    assert agg["summary"]["equal_weight_mode"] is True
    assert agg["summary"]["worst_risk_light"] == "red"
    assert any("通信" in w for w in agg["summary"]["concentration_warnings"])

    by_sym = {p["symbol"]: p for p in agg["open_positions"]}
    p_300308 = by_sym["300308.SZ"]
    assert p_300308["avg_cost"] == 120.0
    assert p_300308["remaining_shares"] == 200.0
    assert p_300308["remaining_amount"] == 24000.0
    assert p_300308["market_value"] == 26400.0
    assert p_300308["equal_weight"] is False
    assert p_300308["sizing_label"] == "实盘股数"
    assert p_300308["unrealized_pnl_pct"] == 10.0
    assert p_300308["stop_loss_price"] == 110.0
    assert p_300308["stop_cushion_pct"] == 20.0
    assert p_300308["risk_light"] == "green"
    assert p_300308["partial_sells"] == 1

    p_000063 = by_sym["000063.SZ"]
    assert p_000063["equal_weight"] is True
    assert p_000063["sizing_label"] == "等权"
    assert p_000063["remaining_shares"] is None
    assert p_000063["risk_light"] == "red"
    # Red-light position sorted first!
    assert agg["open_positions"][0]["symbol"] == "000063.SZ"

    # Closed trades contain both full close of 600519.SH (+10%) and partial close of 300308.SZ (+25%)
    closed_by_entry = {c["entry_id"]: c for c in agg["closed_trades"]}
    assert closed_by_entry["e5"]["symbol"] == "600519.SH"
    assert closed_by_entry["e5"]["partial_close"] is False
    assert closed_by_entry["e5"]["realized_pnl_pct"] == 10.0
    assert closed_by_entry["e3"]["symbol"] == "300308.SZ"
    assert closed_by_entry["e3"]["partial_close"] is True
    assert closed_by_entry["e3"]["realized_pnl_pct"] == 25.0
    assert closed_by_entry["e3"]["realized_pnl_amount"] == 3000.0


def test_intraday_alert_60min_cooldown_and_bypass_rules(tmp_path: Path):
    db_path = tmp_path / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, create_legacy_views=False)

    t0 = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    # 1. First warning alert allowed
    d1 = should_emit_intraday_alert(
        "300308.SZ", "warning", drawdown_pct=-3.0, now=t0, db_path=db_path
    )
    assert d1["should_send"] is True and d1["reason"] == "new_alert"

    # 2. Within 60m, minor worsening (-3.0 -> -4.5, only 1.5% worse) => suppressed
    d2 = should_emit_intraday_alert(
        "300308.SZ",
        "warning",
        drawdown_pct=-4.5,
        now=t0 + timedelta(minutes=25),
        db_path=db_path,
    )
    assert d2["should_send"] is False
    assert d2["suppressed"] is True
    assert d2["reason"] == "cooldown_active"
    assert d2["cooldown_remaining_seconds"] == pytest.approx(35 * 60, abs=1.0)

    # 3. Within 60m, drawdown worsens >= 2.0% (-3.0 -> -5.2) => bypasses cooldown!
    d3 = should_emit_intraday_alert(
        "300308.SZ",
        "warning",
        drawdown_pct=-5.2,
        now=t0 + timedelta(minutes=30),
        db_path=db_path,
    )
    assert d3["should_send"] is True
    assert d3["bypassed_cooldown"] is True
    assert d3["reason"] == "drawdown_worsened_ge_2pct"

    # 4. Within 60m of d3, escalating warning -> hard_stop => bypasses cooldown!
    d4 = should_emit_intraday_alert(
        "300308.SZ",
        "STOP_LOSS_BREACHED",
        drawdown_pct=-5.5,
        now=t0 + timedelta(minutes=40),
        db_path=db_path,
    )
    assert d4["should_send"] is True
    assert d4["bypassed_cooldown"] is True
    assert d4["reason"] == "escalated_to_hard_stop"

    # 5. Repeat hard_stop within 60m without >=2% worsening => suppressed
    d5 = should_emit_intraday_alert(
        "300308.SZ",
        "hard_stop",
        drawdown_pct=-6.0,
        now=t0 + timedelta(minutes=55),
        db_path=db_path,
    )
    assert d5["should_send"] is False and d5["reason"] == "cooldown_active"

    # 6. After 60m expires => allowed
    d6 = should_emit_intraday_alert(
        "300308.SZ",
        "hard_stop",
        drawdown_pct=-6.0,
        now=t0 + timedelta(minutes=101),
        db_path=db_path,
    )
    assert d6["should_send"] is True and d6["reason"] == "cooldown_expired"

    # Batch filter & reset
    batch = filter_intraday_alerts_with_cooldown(
        [
            {"symbol": "300308.SZ", "severity": "HIGH", "drawdown_pct": -6.2},
            {"symbol": "600519.SH", "severity": "MEDIUM", "drawdown_pct": -2.1},
        ],
        now=t0 + timedelta(minutes=110),
        db_path=db_path,
    )
    assert [x["symbol"] for x in batch["emit"]] == ["600519.SH"]
    assert [x["symbol"] for x in batch["suppressed"]] == ["300308.SZ"]

    reset = reset_intraday_alert_cooldown("300308.SZ", db_path=db_path)
    assert reset["cleared"] == 1


# ---------------------------------------------------------------------------
# DataHub Provider Gap Tests (providers_global_indices & providers_market_calendar)
# ---------------------------------------------------------------------------


def _make_tencent_payload(symbol: str, market: str, price: str = "1120.5", prev: str = "1100.0"):
    px_f = float(price)
    prev_f = float(prev)
    hi_f = max(px_f, prev_f) * 1.02
    lo_f = min(px_f, prev_f) * 0.98
    qt = [""] * 40
    qt[2] = symbol[2:]
    qt[3] = price
    qt[4] = prev
    qt[30] = {
        "CN": "20261218150000",
        "US": "2026-12-18 16:00:00",
        "HK": "2026/12/18 16:00:00",
    }[market]
    qt[31] = str(round(px_f - prev_f, 2))
    qt[32] = str(round((px_f / prev_f - 1.0) * 100.0, 2))
    bars = [
        [
            (datetime(2026, 11, 27) + timedelta(days=i)).date().isoformat(),
            f"{prev_f:.2f}",
            f"{prev_f:.2f}" if i < 21 else f"{px_f:.2f}",
            f"{hi_f:.2f}",
            f"{lo_f:.2f}",
            "100000",
        ]
        for i in range(22)
    ]
    return {"code": 0, "data": {symbol: {"qt": {symbol: qt}, "day": bars}}}


@pytest.mark.asyncio
async def test_global_indices_extended_star_all_and_hxc_preserve_global_v1():
    assert EXTENDED_TENCENT_SYMBOLS == {"STAR_ALL": "sh000680", "HXC": "us.HXC"}
    assert resolve_global_index_id("000680.SH") == "STAR_ALL"
    assert resolve_global_index_id("sh000680") == "STAR_ALL"
    assert resolve_global_index_id("usHXC") == "HXC"
    assert resolve_global_index_id("us.HXC") == "HXC"

    star_row = parse_tencent_chart(
        _make_tencent_payload("sh000680", "CN", "1250.0", "1200.0"),
        "STAR_ALL",
        now=datetime.fromisoformat("2026-12-19T10:00:00+08:00"),
    )
    assert star_row["index_id"] == "STAR_ALL"
    assert star_row["code"] == "000680.SH"
    assert star_row["price"] == 1250.0
    assert star_row["gaps"] == []

    hxc_row = parse_tencent_chart(
        _make_tencent_payload("us.HXC", "US", "7200.0", "7000.0"),
        "HXC",
        now=datetime.fromisoformat("2026-12-19T10:00:00-05:00"),
    )
    assert hxc_row["index_id"] == "HXC"
    assert hxc_row["price"] == 7200.0
    assert hxc_row["gaps"] == []

    # Fetch extended index via BusinessQuery without affecting global-v1
    requested_symbols: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sym = request.url.params["param"].split(",")[0]
        requested_symbols.append(sym)
        market = "CN" if sym.startswith(("sh", "sz")) else ("HK" if sym.startswith("hk") else "US")
        return httpx.Response(200, json=_make_tencent_payload(sym, market))

    q_star = BusinessQuery(
        capability="index_data",
        source="global_indices",
        parameters={"index": "STAR_ALL"},
    )
    res_star = await providers_global_indices.fetch(q_star, transport=httpx.MockTransport(handler))
    assert res_star.status == "complete"
    assert len(res_star.rows) == 1 and res_star.rows[0]["index_id"] == "STAR_ALL"
    assert requested_symbols == ["sh000680"]

    # Parse Sina FTSE A50 / COMEX Gold / USDCNH
    sina_raw = (
        'var hq_str_hf_CHA50CFD="13250.0,0,13240,13260,13300,13180,09:00:00,13100.0,13150,0,0,0,2026-12-19,FTSE";\n'
        'var hq_str_hf_GC="2680.5,0,2679,2681,2690,2660,09:00:00,2650.0,2660,0,0,0,2026-12-19,GOLD";\n'
        'var hq_str_fx_susdcnh="09:00:00,7.2850,7.2840,7.2900,100,7.2890,7.2950,7.2800,7.2850,USD/CNH,-0.07,0,0,0,0,0,0,2026-12-19";'
    )
    macros = parse_sina_macro_quotes(sina_raw)
    by_id = {m["index_id"]: m for m in macros}
    assert by_id["FTSE_A50"]["symbol"] == "CHA50.SGX" and by_id["FTSE_A50"]["price"] == 13250.0
    assert by_id["COMEXGC"]["price"] == 2680.5
    assert by_id["USDCNH"]["price"] == 7.285 and by_id["USDCNH"]["is_fx"] is True


@pytest.mark.asyncio
async def test_china_calendar_lpr_merge_noise_strip_summit_ipo_and_midday():
    # Official sources remain frozen
    assert OFFICIAL_SOURCES == ("fed_fomc", "bls_cpi", "bls_jobs")
    assert CHINA_CALENDAR_SOURCES == ("cn_macro_lpr", "cn_industry_summit", "cn_ipo_schedule")

    baidu_payload = {
        "Result": [
            {
                "date": "2026-12-20",
                "list": [
                    {"title": "中国一年期贷款市场报价利率(LPR)", "star": 5, "formerVal": "3.10"},
                    {"title": "中国五年期贷款市场报价利率(LPR)", "star": 5, "formerVal": "3.60"},
                    {"title": "美国当周石油钻井总数(口)", "star": 4, "formerVal": "480"},
                    {"title": "美国API原油库存(万桶)", "star": 4, "formerVal": "-200"},
                    {
                        "title": "美国核心PCE物价指数年率(%)",
                        "star": 5,
                        "formerVal": "2.8",
                        "indicateVal": "2.9",
                    },
                ],
            }
        ]
    }
    macro_events = parse_china_macro_calendar(
        baidu_payload, start_date="2026-12-19", end_date="2026-12-26"
    )
    titles = [ev.title for ev in macro_events]
    assert len(macro_events) == 2
    assert any("中国 LPR 报价" in t and "1Y前3.10%" in t and "5Y前3.60%" in t for t in titles)
    assert any("核心PCE" in t for t in titles)
    assert not any("钻井" in t or "API原油" in t for t in titles)

    cls_payload = {
        "data": [
            {
                "calendar_day": "2026-12-21",
                "items": [
                    {"type": 2, "event": {"title": "【大会】2026 中国算力产业发展峰会", "star": 5}},
                    {"type": 2, "event": {"title": "【大会】2026 中国算力产业发展峰会", "star": 5}},
                    {"type": 1, "event": {"title": "普通低优先级公告", "star": 2}},
                ],
            }
        ]
    }
    summit_events = parse_cls_summit_calendar(
        cls_payload, start_date="2026-12-19", end_date="2026-12-26"
    )
    assert len(summit_events) == 1
    assert summit_events[0].title == "2026 中国算力产业发展峰会"

    em_ipo_payload = {
        "result": {
            "data": [
                {
                    "SECURITY_CODE": "688999",
                    "SECURITY_NAME": "星辰半导体",
                    "APPLY_DATE": "2026-12-22 00:00:00",
                },
            ]
        }
    }
    ipo_events = parse_eastmoney_ipo_schedule(
        em_ipo_payload, start_date="2026-12-19", end_date="2026-12-26"
    )
    assert len(ipo_events) == 1
    assert ipo_events[0].title == "新股申购：星辰半导体（688999）"

    # Async fetch_china_calendar with MockTransport
    async def cal_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=baidu_payload)

    capture = await fetch_china_calendar(
        "cn_macro_lpr",
        start_date="2026-12-19",
        end_date="2026-12-26",
        transport=httpx.MockTransport(cal_handler),
    )
    assert capture.source_id == "cn_macro_lpr"
    assert len(capture.items) == 2
    assert capture.raw_sha256 is not None

    # Midday sector & turnover helpers
    sina_sectors = 'var S_Finance_bankuai_sinaindustry = {"s1":"s1,通信,10,1,2,3.45","s2":"s2,煤炭,5,1,2,-1.80","s3":"s3,半导体,8,1,2,2.10"};'
    sec = parse_midday_sina_sectors(sina_sectors, top_n=2)
    assert sec["top_sectors"][0] == {"name": "通信", "pct_chg": 3.45}
    assert sec["bottom_sectors"][0] == {"name": "煤炭", "pct_chg": -1.8}

    qt_turnover = (
        'v_sh000001="1~上证~000001~3400~3380~3390~100~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~20261219~20~0.59~3410~3370~0~100~35000000";\n'
        'v_sz399001="51~深证~399001~10800~10700~10750~100~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~20261219~100~0.93~10850~10680~0~100~45000000";\n'
    )
    turn = parse_tencent_index_turnover(qt_turnover, elapsed_minutes=120)
    assert turn["matched_indices"] == 2
    assert turn["morning_turnover_yi"] == 8000.0
    assert turn["estimated_full_day_turnover_yi"] == 16000.0


@pytest.mark.asyncio
async def test_task_contracts_and_providers_extended_hooks():
    """Verify wired DataHub contracts for global-extended-v1, china_calendar, and FTSE_A50/USDCNH."""
    from app.research_web.datahub.providers import fetch as providers_fetch
    from app.research_web.datahub.task_contracts import business_query

    _, q_ext = business_query(
        "get_index_quote", {"request_id": "r-ext", "index_set": "global-extended-v1"}
    )
    assert q_ext.source == "global_indices"
    assert q_ext.parameters["index_set"] == "global-extended-v1"

    _, q_star = business_query("get_index_quote", {"request_id": "r-star", "index": "STAR_ALL"})
    assert q_star.source == "global_indices"
    assert q_star.parameters["index"] == "STAR_ALL"
    assert q_star.parameters["index_set"] == "global-extended-v1"

    _, q_hxc = business_query("get_index_quote", {"request_id": "r-hxc", "index": "HXC"})
    assert q_hxc.source == "global_indices"
    assert q_hxc.parameters["index"] == "HXC"

    _, q_a50 = business_query("get_index_quote", {"request_id": "r-a50", "index": "FTSE_A50"})
    _, q_cnh = business_query("get_index_quote", {"request_id": "r-cnh", "index": "USDCNH"})
    assert q_a50.source == "global_indices"
    assert q_cnh.source == "global_indices"

    sina_body = (
        'var hq_str_hf_CHA50CFD="13250.0,0,13240,13260,13300,13200,10:00:00,13100.0,13150,0,0,0,2026-12-19,富时A50";\n'
        'var hq_str_fx_susdcnh="10:00:00,7.2850,0,7.2700,0,7.2900,7.2600,0,0,0,0.21,0,0,0,0,0,0,2026-12-19";\n'
    ).encode("gbk")

    async def sina_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sina_body)

    res_a50 = await providers_fetch(q_a50, transport=httpx.MockTransport(sina_handler))
    assert res_a50.status == "complete"
    assert len(res_a50.rows) == 1
    assert res_a50.rows[0]["index_id"] == "FTSE_A50"
    assert res_a50.rows[0]["price"] == 13250.0

    res_cnh = await providers_fetch(q_cnh, transport=httpx.MockTransport(sina_handler))
    assert res_cnh.status == "complete"
    assert len(res_cnh.rows) == 1
    assert res_cnh.rows[0]["index_id"] == "USDCNH"
    assert res_cnh.rows[0]["price"] == 7.285

    _, q_cal = business_query(
        "get_economic_calendar",
        {
            "request_id": "r-cn-cal",
            "scope": "china_calendar",
            "source_id": "cn_macro_lpr",
            "start_date": "2026-12-19",
            "end_date": "2026-12-26",
        },
    )
    assert q_cal.source == "ext_official_schedule"
    assert q_cal.parameters["dataset"] == "cn_macro_lpr"
    assert "2026-12-19" in q_cal.parameters["arguments_json"]

    _, q_cal_all = business_query(
        "get_economic_calendar",
        {
            "request_id": "r-cn-cal-all",
            "scope": "china_calendar",
            "start_date": "2026-12-19",
            "end_date": "2026-12-26",
        },
    )
    assert q_cal_all.source == "ext_official_schedule"
    assert q_cal_all.parameters["dataset"] == "china_calendar"

    baidu_payload = {
        "Result": [
            {
                "date": "2026-12-20",
                "list": [
                    {"title": "中国一年期贷款市场报价利率(LPR)", "formerVal": "3.10", "star": 5},
                    {"title": "中国五年期贷款市场报价利率(LPR)", "formerVal": "3.60", "star": 5},
                ],
            }
        ]
    }

    async def cal_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=baidu_payload)

    res_cal = await providers_fetch(q_cal, transport=httpx.MockTransport(cal_handler))
    assert res_cal.status == "complete"
    assert len(res_cal.rows) == 1
    assert "LPR" in res_cal.rows[0]["title"]
    assert res_cal.rows[0]["source_id"] == "cn_macro_lpr"

    # Regression guard: mysql commodity spot routing still resolves to mysql
    _, q_xau_mysql = business_query(
        "get_commodity_spot",
        {"request_id": "r-xau-mysql", "asset": "XAUUSD", "source": "mysql"},
    )
    assert q_xau_mysql.capability == "derivatives_data"
    assert q_xau_mysql.source == "mysql"
