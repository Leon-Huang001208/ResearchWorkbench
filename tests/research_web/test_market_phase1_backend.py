"""Offline deterministic backend tests for Market Module Phase 1.

Covers:
1. DataHub get_index_quote wiring for `global-extended-v1` (STAR_ALL + HXC) and
   `macro-tape-v1` (FTSE_A50, USDCNH, COMEXGC, DXY) without regressing frozen
   `global-v1` / `core-v1` / `terminal-v2` contracts.
2. Read-only PIT lake anchor endpoint `GET /api/research/market/lake-anchors`
   (mounted mock SQLite, `before_date` filtering, unmounted fallback, non-primary
   tenant isolation, zero `research_engine` imports).
3. Post-market brief push endpoint `POST /api/research/market/brief/push`
   (X-Research-User-Action: ?1 403 enforcement, dry_run preview, unconfigured
   channel handling, mocked DeliveryTransport success/error, and strict
   no-secret / no-monetary-holding-amount leakage guarantees).
"""

from __future__ import annotations

import ast
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web import market_brief, market_routes
from app.research_web.automation.models import AutomationError
from app.research_web.datahub import broker, providers
from app.research_web.datahub.providers_global_indices import (
    ALL_TENCENT_SYMBOLS,
    SINA_MACRO_TAPE_SYMBOLS,
    parse_sina_macro_quotes,
)
from app.research_web.datahub.task_contracts import business_query

SINA_SAMPLE_TEXT = (
    'var hq_str_hf_CHA50CFD="12679.400,,12683.000,12684.000,12778.000,12647.000,'
    '14:50:41,12732.000,12734.000,630978,25,26,2026-12-24,富时中国A50期货,272494";\n'
    'var hq_str_hf_GC="3674.530,,3674.100,3674.400,3676.600,3621.400,'
    '14:50:41,3618.600,3641.600,0,1,1,2026-12-24,纽约黄金,0";\n'
    'var hq_str_fx_susdcnh="14:50:35,6.686100,6.686700,6.708000,275,6.709200,6.710400,'
    '6.682900,6.686100,离岸人民币（香港）,-0.330000,-0.021900,0.004099,,6.995700,6.642700,,2026-12-24";\n'
    'var hq_str_DINIW="14:50:37,106.2524,106.2524,106.3305,1961,106.3278,106.3661,'
    '106.1700,106.2524,美元指数,2026-12-24";\n'
)


def _mock_tencent_payload(symbol: str, market: str = "CN") -> dict:
    qt = [""] * 33
    qt[2:5] = [symbol[2:], "1455.64", "1436.38"]
    qt[30] = {
        "CN": "20261224145039",
        "US": "2026-12-23 17:15:59",
        "HK": "2026/12/24 14:50:00",
    }[market]
    qt[31:33] = ["19.26", "1.34"]
    bars = [[f"2026-11-{day:02d}", "1400", "1410", "1420", "1390", "1000"] for day in range(1, 22)]
    bars.append(["2026-12-22", "1425", "1436.38", "1440", "1420", "1200"])
    bars.append(["2026-12-23", "1425", "1436.38", "1440", "1420", "1200"])
    return {"code": 0, "data": {symbol: {"qt": {symbol: qt}, "day": bars}}}


def _create_mock_lake(lake_root: Path) -> Path:
    db_path = lake_root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE bars_daily_raw (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            amount REAL
        );
        CREATE TABLE macro_series_pit (
            series_id TEXT NOT NULL,
            business_date TEXT NOT NULL,
            value REAL
        );
        INSERT INTO bars_daily_raw(symbol, trade_date, asset_type, amount) VALUES
            ('600519.SH', '2026-12-23', 'stock', 5200000000.0),
            ('000001.SZ', '2026-12-23', 'stock', 3800000000.0),
            ('510300.SH', '2026-12-23', 'etf', 9900000000.0),
            ('COMEXHG',   '2026-12-24', 'commodity', NULL),
            ('600519.SH', '2026-12-22', 'stock', 4100000000.0),
            ('000001.SZ', '2026-12-22', 'stock', 3900000000.0);
        INSERT INTO macro_series_pit(series_id, business_date, value) VALUES
            ('CN_BOND_10Y', '2026-12-22', 1.5207),
            ('CN_BOND_10Y', '2026-12-21', 1.5150),
            ('US_BOND_10Y', '2026-12-22', 5.0200),
            ('US_BOND_10Y', '2026-12-21', 4.9800);
        """)
    conn.commit()
    conn.close()
    return db_path


class _FakeChannelStore:
    def __init__(self, items: list[dict]):
        self._items = items

    def list(self) -> dict:
        return {"items": list(self._items)}

    def get(self, channel_id: str) -> dict | None:
        for item in self._items:
            if item.get("id") == channel_id:
                return dict(item)
        return None


def _build_test_app(*, channel_store=None, transport=None) -> FastAPI:
    app = FastAPI()
    dispatcher = SimpleNamespace(transport=transport) if transport is not None else None
    automations = SimpleNamespace(dispatcher=dispatcher, channels=channel_store)
    app.state.research = SimpleNamespace(
        delivery_channels=channel_store,
        automations=automations,
    )
    app.include_router(market_routes.router)
    return app


# ---------------------------------------------------------------------------
# 1. DataHub get_index_quote: global-extended-v1 & macro-tape-v1
# ---------------------------------------------------------------------------


def test_parse_sina_macro_quotes_includes_dxy_and_core_cross_assets():
    rows = parse_sina_macro_quotes(
        SINA_SAMPLE_TEXT,
        now=datetime.fromisoformat("2026-12-24T15:00:00+08:00"),
    )
    by_id = {row["index_id"]: row for row in rows}
    assert set(by_id) == {"FTSE_A50", "COMEXGC", "USDCNH", "DXY"}

    assert by_id["FTSE_A50"]["price"] == 12679.4
    assert by_id["FTSE_A50"]["change_pct"] == -0.41
    assert by_id["COMEXGC"]["price"] == 3674.53
    assert by_id["COMEXGC"]["change_pct"] == 1.55
    assert by_id["USDCNH"]["price"] == 6.6861
    assert by_id["USDCNH"]["change_pct"] == -0.33
    assert by_id["DXY"]["symbol"] == "DXY"
    assert by_id["DXY"]["name"] == "美元指数"
    assert by_id["DXY"]["price"] == 106.2524
    assert by_id["DXY"]["previous_close"] == 106.3305
    assert by_id["DXY"]["change_pct"] == -0.07
    assert by_id["DXY"]["as_of"] == "2026-12-24"
    assert by_id["DXY"]["is_fx"] is True


@pytest.mark.asyncio
async def test_get_index_quote_macro_tape_v1_contract_broker_and_fetch():
    _, query = business_query(
        "get_index_quote",
        {"request_id": "req-macro-tape", "index_set": "macro-tape-v1"},
    )
    assert query.capability == "index_data"
    assert query.source == "global_indices"
    assert broker.resolve(query).provider_id == "global_indices"

    requested_urls: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(200, content=SINA_SAMPLE_TEXT.encode("gbk"))

    result = await providers.fetch(query, transport=httpx.MockTransport(handle))
    assert result.status == "complete"
    assert result.metadata["index_set"] == "macro-tape-v1"
    assert result.metadata["provider"] == "sina"
    assert len(requested_urls) == 1
    for sym in SINA_MACRO_TAPE_SYMBOLS:
        assert sym in requested_urls[0]
    ids = {row["index_id"] for row in result.rows}
    assert ids == {"FTSE_A50", "USDCNH", "COMEXGC", "DXY"}


@pytest.mark.asyncio
async def test_get_index_quote_single_dxy_and_comexgc_targets():
    for index_id, expected_sym in (("DXY", "DINIW"), ("COMEXGC", "hf_GC")):
        _, query = business_query(
            "get_index_quote",
            {"request_id": f"req-{index_id}", "index": index_id},
        )
        assert broker.resolve(query).provider_id == "global_indices"
        seen: list[str] = []

        def _make_handler(sink: list[str]):
            async def handle(request: httpx.Request) -> httpx.Response:
                sink.append(str(request.url))
                return httpx.Response(200, content=SINA_SAMPLE_TEXT.encode("gbk"))

            return handle

        result = await providers.fetch(query, transport=httpx.MockTransport(_make_handler(seen)))
        assert result.status == "complete"
        assert len(result.rows) == 1
        assert result.rows[0]["index_id"] == index_id
        assert expected_sym in seen[0]


@pytest.mark.asyncio
async def test_get_index_quote_global_extended_v1_preserves_frozen_sets():
    # Frozen sets remain unaffected.
    _, q_global = business_query(
        "get_index_quote", {"request_id": "r-g1", "index_set": "global-v1"}
    )
    _, q_core = business_query("get_index_quote", {"request_id": "r-c1", "index_set": "core-v1"})
    _, q_term = business_query(
        "get_index_quote", {"request_id": "r-t2", "index_set": "terminal-v2"}
    )
    assert q_global.source == "global_indices"
    assert q_core.source == "eastmoney_market"
    assert q_term.source == "eastmoney_market"

    _, q_ext = business_query(
        "get_index_quote", {"request_id": "r-ext1", "index_set": "global-extended-v1"}
    )
    assert broker.resolve(q_ext).provider_id == "global_indices"

    market_by_sym = {}
    for sym in ALL_TENCENT_SYMBOLS.values():
        if sym.startswith(("sh", "sz")):
            market_by_sym[sym] = "CN"
        elif sym.startswith("hk"):
            market_by_sym[sym] = "HK"
        else:
            market_by_sym[sym] = "US"

    async def handle(request: httpx.Request) -> httpx.Response:
        sym = request.url.params["param"].split(",")[0]
        return httpx.Response(200, json=_mock_tencent_payload(sym, market_by_sym[sym]))

    res = await providers.fetch(q_ext, transport=httpx.MockTransport(handle))
    assert res.status == "complete"
    assert res.metadata["index_set"] == "global-extended-v1"
    ids = {row["index_id"] for row in res.rows}
    assert {"STAR_ALL", "HXC"} <= ids
    assert len(ids) == len(ALL_TENCENT_SYMBOLS)


# ---------------------------------------------------------------------------
# 2. GET /api/research/market/lake-anchors
# ---------------------------------------------------------------------------


def test_lake_anchors_mounted_mock_sqlite_and_before_date(monkeypatch, tmp_path):
    _create_mock_lake(tmp_path)
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(tmp_path))
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    client = TestClient(_build_test_app())
    resp = client.get("/api/research/market/lake-anchors")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert body["as_of"] == "2026-12-23"
    # Only asset_type='stock' is summed (excludes ETF 9.9B and commodity NULL).
    assert body["prev_a_share_turnover"] == {
        "trade_date": "2026-12-23",
        "total_amount": 9000000000.0,
    }
    assert body["yields"]["cn_10y"] == {
        "value": 1.5207,
        "change_bp": 0.57,
        "date": "2026-12-22",
    }
    assert body["yields"]["us_10y"] == {
        "value": 5.02,
        "change_bp": 4.0,
        "date": "2026-12-22",
    }

    # Optional before_date steps back to prior A-share trade date.
    resp_prev = client.get("/api/research/market/lake-anchors?before_date=2026-12-23")
    assert resp_prev.status_code == 200
    prev_body = resp_prev.json()
    assert prev_body["prev_a_share_turnover"] == {
        "trade_date": "2026-12-22",
        "total_amount": 8000000000.0,
    }


def test_lake_anchors_unmounted_and_non_primary_tenant_graceful_fallback(monkeypatch, tmp_path):
    missing = tmp_path / "unmounted_workdisk"
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(missing))
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    client = TestClient(_build_test_app())
    resp = client.get("/api/research/market/lake-anchors")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "available": False,
        "as_of": None,
        "prev_a_share_turnover": {"trade_date": None, "total_amount": None},
        "yields": {
            "cn_10y": {"value": None, "change_bp": None, "date": None},
            "us_10y": {"value": None, "change_bp": None, "date": None},
        },
    }

    # Non-primary tenant pointing at host lake is denied silently (available=False, no 500/leak).
    host_lake = tmp_path / "host_lake"
    _create_mock_lake(host_lake)
    tenant_home = tmp_path / "tenant_home"
    tenant_home.mkdir()
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
    monkeypatch.setenv("RWB_TENANT_USER", "alice")
    monkeypatch.setenv("RESEARCH_DATA_HOME", str(tenant_home))
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(host_lake))

    resp_tenant = client.get("/api/research/market/lake-anchors")
    assert resp_tenant.status_code == 200
    assert resp_tenant.json()["available"] is False


def test_market_brief_and_routes_do_not_import_research_engine():
    for mod in (market_brief, market_routes):
        tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("research_engine")
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("research_engine")


# ---------------------------------------------------------------------------
# 3. POST /api/research/market/brief/push
# ---------------------------------------------------------------------------


def _sample_snapshot() -> dict:
    return {
        "as_of": "2026-12-24",
        "global_indices": [
            {"name": "上证指数", "price": 3380.12, "change_pct": 0.65},
            {"name": "纳斯达克中国金龙指数", "price": 5490.88, "change_pct": -0.02},
        ],
        "cross_asset_items": [
            {"label": "富时A50期指", "price": 12679.4, "change_pct": -0.41},
            {"label": "中债10Y", "price": 1.5207, "unit": "%", "change_bp": 0.57},
        ],
        "breadth": {
            "up": 3120,
            "down": 1850,
            "flat": 140,
            "median_change_pct": 0.42,
            "total_amount": 1.45e12,
        },
        "turnover_comparison": {
            "delta_amount": 1.34e11,
            "delta_pct": 10.18,
            "estimated_full_day_amount": 1.58e12,
            "is_intraday_estimate": True,
        },
        "sentiment": {
            "limit_up_count": 72,
            "limit_down_count": 8,
            "broken_count": 19,
            "seal_rate_pct": 79.1,
            "max_consecutive_boards": 5,
        },
        "sector_flows": [
            {"name": "半导体", "main_net": 6.2e9, "change_pct": 2.85},
            {"name": "消费电子", "main_net": 3.1e9, "change_pct": 1.92},
        ],
        "pit_overview": {
            "regime_label": "range_chop",
            "as_of_date": "2026-12-23",
            "style_hint": "均衡轮动，控制追高",
        },
        "holdings": [
            {
                "symbol": "600519.SH",
                "name": "贵州茅台",
                "change_pct": 1.25,
                # Sensitive fields that MUST NEVER leak into markdown or logs:
                "market_value": 9876543.21,
                "position_amount": 9876543.21,
                "shares": 6000,
                "cost_basis": 1500.0,
                "pnl_amount": 123456.78,
                "webhook_secret": "rwb_pat_super_secret_token_999",
            },
            {
                "symbol": "300750.SZ",
                "name": "宁德时代",
                "change_pct": -0.84,
                "market_value": 5432109.0,
            },
        ],
        "secret_hint": "sk-live-do-not-leak-123456789",
    }


def test_brief_push_requires_user_action_header():
    client = TestClient(_build_test_app())
    for headers in ({}, {"X-Research-User-Action": "1"}, {"X-Research-User-Action": "true"}):
        resp = client.post(
            "/api/research/market/brief/push",
            json={"dry_run": True, "snapshot": _sample_snapshot()},
            headers=headers,
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "explicit_user_action_required"


def test_brief_push_dry_run_preview_and_privacy_scrub():
    store = _FakeChannelStore(
        [
            {
                "id": "ch-feishu",
                "name": "飞书研究群",
                "kind": "feishu",
                "enabled": True,
                "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/secret-hook-xyz",
                "secret": "top-secret-hmac-key",
            },
            {
                "id": "ch-disabled",
                "name": "禁用渠道",
                "kind": "webhook",
                "enabled": False,
            },
        ]
    )
    client = TestClient(_build_test_app(channel_store=store))
    resp = client.post(
        "/api/research/market/brief/push",
        json={"dry_run": True, "snapshot": _sample_snapshot()},
        headers={"X-Research-User-Action": "?1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["pushed"] is False
    assert body["dry_run"] is True
    assert body["channel_id"] == "ch-feishu"
    assert body["channels"] == [
        {"id": "ch-feishu", "name": "飞书研究群", "kind": "feishu", "enabled": True},
        {"id": "ch-disabled", "name": "禁用渠道", "kind": "webhook", "enabled": False},
    ]

    md = body["markdown"]
    for heading in (
        "## 1. 全球核心指数与跨资产",
        "## 2. A股广度与放缩量",
        "## 3. 短线情绪",
        "## 4. 主力资金方向",
        "## 5. PIT 五态土壤",
        "## 6. 活跃持仓当日涨跌概览",
    ):
        assert heading in md
    assert "贵州茅台（600519.SH）：+1.25%" in md
    assert "宁德时代（300750.SZ）：-0.84%" in md
    assert "震荡" in md
    assert "预估全天" in md

    # Zero leakage of monetary holding amounts or secrets anywhere in response.
    raw_resp = json.dumps(body, ensure_ascii=False)
    for forbidden in (
        "9876543",
        "5432109",
        "123456.78",
        "6000",
        "rwb_pat_super_secret",
        "sk-live-do-not-leak",
        "secret-hook-xyz",
        "top-secret-hmac-key",
    ):
        assert forbidden not in raw_resp


def test_brief_push_unconfigured_channel_returns_clean_reason():
    # No channel store attached
    client_no_store = TestClient(_build_test_app(channel_store=None))
    resp = client_no_store.post(
        "/api/research/market/brief/push",
        json={"dry_run": False, "snapshot": _sample_snapshot()},
        headers={"X-Research-User-Action": "?1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["pushed"] is False
    assert body["dry_run"] is False
    assert body["reason"] == "channel_not_configured"
    assert body["channels"] == []

    # Store with only disabled channel
    store = _FakeChannelStore(
        [{"id": "ch-off", "name": "停用", "kind": "feishu", "enabled": False}]
    )
    client_disabled = TestClient(_build_test_app(channel_store=store))
    resp2 = client_disabled.post(
        "/api/research/market/brief/push",
        json={"dry_run": False, "channel_id": "ch-off", "snapshot": _sample_snapshot()},
        headers={"X-Research-User-Action": "?1"},
    )
    assert resp2.status_code == 200
    assert resp2.json()["pushed"] is False
    assert resp2.json()["reason"] == "channel_not_configured"


def test_brief_push_mocked_transport_success_and_errors():
    store = _FakeChannelStore(
        [{"id": "ch-feishu", "name": "飞书研究群", "kind": "feishu", "enabled": True}]
    )
    sent: list[tuple[dict, dict]] = []

    async def ok_transport(channel: dict, event: dict) -> None:
        sent.append((channel, event))

    client = TestClient(_build_test_app(channel_store=store, transport=ok_transport))
    resp = client.post(
        "/api/research/market/brief/push",
        json={"dry_run": False, "channel_id": "ch-feishu", "snapshot": _sample_snapshot()},
        headers={"X-Research-User-Action": "?1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["pushed"] is True
    assert body["dry_run"] is False
    assert body["channel_id"] == "ch-feishu"
    assert len(sent) == 1
    assert sent[0][0]["id"] == "ch-feishu"
    assert sent[0][1]["kind"] == "market_post_close_brief"
    assert "9876543" not in sent[0][1]["summary"]

    # AutomationError unconfigured
    async def unconfigured_transport(_ch: dict, _ev: dict) -> None:
        raise AutomationError("缺少渠道凭据", code="delivery_channel_unconfigured")

    client_unconf = TestClient(
        _build_test_app(channel_store=store, transport=unconfigured_transport)
    )
    r_unconf = client_unconf.post(
        "/api/research/market/brief/push",
        json={"dry_run": False, "snapshot": _sample_snapshot()},
        headers={"X-Research-User-Action": "?1"},
    )
    assert r_unconf.status_code == 200
    assert r_unconf.json()["pushed"] is False
    assert r_unconf.json()["reason"] == "channel_not_configured"

    # Generic transport exception must not leak internal secret message
    async def failing_transport(_ch: dict, _ev: dict) -> None:
        raise RuntimeError("https://hook.example.com/?token=LEAK_ME_NOT")

    client_fail = TestClient(_build_test_app(channel_store=store, transport=failing_transport))
    r_fail = client_fail.post(
        "/api/research/market/brief/push",
        json={"dry_run": False, "snapshot": _sample_snapshot()},
        headers={"X-Research-User-Action": "?1"},
    )
    assert r_fail.status_code == 200
    fail_body = r_fail.json()
    assert fail_body["pushed"] is False
    assert fail_body["reason"] == "delivery_failed"
    assert "LEAK_ME_NOT" not in json.dumps(fail_body, ensure_ascii=False)
