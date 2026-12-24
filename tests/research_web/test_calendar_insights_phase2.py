"""Offline deterministic tests for Intel Module Phase 2 Financial Calendar backend."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import fastapi
import pytest
from fastapi.testclient import TestClient

from app.research_web.calendar_insights import (
    CalendarInsightsService,
    _load_active_holding_sets,
    _load_logic_event_window_items,
    build_calendar_feed_response,
    build_calendar_push_brief,
    get_calendar_related_news,
    get_macro_historical_trend,
    list_delivery_channels_safe,
)
from app.research_web.calendar_sources import (
    _normalize_treasury_auctions,
    central_bank_and_china_macro_items,
    market_mechanics_event_items,
)
from app.research_web.event_timeline.routes import router as events_router
from app.research_web.store import StoreError


def _create_pit_db(path: Path) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            name TEXT
        );
        CREATE TABLE trade_decision_journal (
            id TEXT PRIMARY KEY,
            symbol TEXT NOT NULL,
            action TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            created_at TEXT NOT NULL,
            snapshot_7d_json TEXT
        );
        CREATE TABLE macro_series_pit (
            series_id TEXT NOT NULL,
            business_date TEXT NOT NULL,
            available_at TEXT NOT NULL,
            pit_basis TEXT NOT NULL DEFAULT 'official_release',
            value REAL,
            frequency TEXT,
            release_lag_days INTEGER,
            extra_json TEXT,
            source TEXT NOT NULL,
            PRIMARY KEY (series_id, business_date)
        );
        """)
    conn.execute("INSERT INTO dim_assets (symbol, name) VALUES ('600519.SH', '贵州茅台')")
    conn.execute("INSERT INTO dim_assets (symbol, name) VALUES ('300750.SZ', '宁德时代')")
    conn.execute("""
        INSERT INTO trade_decision_journal VALUES
        ('j1', '600519.SH', 'BUY', '2026-12-01', '2026-12-01T09:30:00Z', '{"status": "OPEN", "name": "贵州茅台"}'),
        ('j2', '300750.SZ', 'SELL', '2026-12-05', '2026-12-05T14:00:00Z', '{"status": "CLOSED", "name": "宁德时代"}')
        """)
    for idx, (dt, val) in enumerate(
        [
            ("2026-04-28", 0.1),
            ("2026-05-28", 0.3),
            ("2026-06-28", 0.2),
            ("2026-07-28", 0.5),
            ("2026-08-28", 0.6),
            ("2026-09-28", 0.4),
            ("2026-10-28", 0.7),
        ]
    ):
        conn.execute(
            "INSERT INTO macro_series_pit VALUES (?, ?, ?, 'official_release', ?, 'monthly', 10, NULL, 'akshare_macro')",
            ("CN_CPI_YOY", dt, dt, val),
        )
    for dt, val in [
        ("2026-06-28", 158100.0),
        ("2026-07-28", 158250.0),
        ("2026-08-28", 158400.0),
        ("2026-09-28", 158620.0),
        ("2026-10-28", 158800.0),
        ("2026-11-28", 159050.0),
    ]:
        conn.execute(
            "INSERT INTO macro_series_pit VALUES (?, ?, ?, 'official_release', ?, 'monthly', 5, NULL, 'fred:PAYEMS')",
            ("US_NONFARM_PAYROLLS", dt, dt, val),
        )
    conn.commit()
    conn.close()
    return path


def _create_logic_db(root: Path) -> Path:
    logic_dir = root / "logic"
    logic_dir.mkdir(parents=True, exist_ok=True)
    db_path = logic_dir / "logic.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE logic_themes (
            slug TEXT PRIMARY KEY,
            name TEXT NOT NULL
        );
        CREATE TABLE logic_event_windows (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            event_date TEXT NOT NULL,
            theme_slug TEXT,
            symbol TEXT,
            severity TEXT NOT NULL DEFAULT 'medium',
            category TEXT NOT NULL DEFAULT 'catalyst',
            summary TEXT NOT NULL DEFAULT '',
            source_batch_id TEXT,
            status TEXT NOT NULL DEFAULT 'upcoming',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """)
    conn.execute("INSERT INTO logic_themes VALUES ('semi-memory', 'AI存储周期')")
    conn.execute("""
        INSERT INTO logic_event_windows VALUES
        ('evt_1', '存储模组厂库存去化验证', '2026-12-26', 'semi-memory', '600519.SH', 'high', 'catalyst', '核验库存去化节奏', NULL, 'upcoming', '2026-12-20', '2026-12-20'),
        ('evt_2', '已归档历史验证', '2026-12-27', 'semi-memory', NULL, 'low', 'milestone', '不应投影', NULL, 'archived', '2026-12-20', '2026-12-20')
        """)
    conn.commit()
    conn.close()
    return db_path


def test_market_mechanics_rules_expiry_witching_rebalance_and_southbound():
    # Dec 2026:
    # - 3rd Friday = 2026-12-18 (A-share index futures expiry & US Quadruple Witching)
    # - 4th Wednesday = 2026-12-23 (A-share ETF options expiry)
    # - 2nd Friday = 2026-12-11 -> next business day 2026-12-14 (CSI semi-annual rebalance)
    # - 1st Friday = 2026-12-04 -> next business day 2026-12-07 (HSI quarterly rebalance)
    # - HK holiday 2026-12-25 (Friday), CN open -> Southbound Stock Connect closure!
    items = market_mechanics_event_items(
        "2026-12-01",
        "2026-12-31",
        cn_holidays={"2026-12-18"},  # force CN futures rollover to Monday 2026-12-21
        hk_holidays={"2026-12-25", "2026-12-26"},  # 25 is Fri (open CN), 26 is Sat (weekend)
        us_holidays={"2026-12-25"},
    )
    by_id = {it["id"]: it for it in items}

    # CN futures rolled forward from holiday Fri 12-18 -> Mon 12-21
    assert by_id["mech:cn_if_expiry:2026-12"]["date"] == "2026-12-21"
    assert by_id["mech:cn_if_expiry:2026-12"]["sub_category"] == "交易机制"
    # CN ETF options on 4th Wednesday 2026-12-23
    assert by_id["mech:cn_etf_opt_expiry:2026-12"]["date"] == "2026-12-23"
    # US Quadruple Witching on 2026-12-18
    assert by_id["mech:us_quad_witching:2026-12"]["date"] == "2026-12-18"
    assert by_id["mech:us_quad_witching:2026-12"]["kind_badge"] == "四巫日"
    # CSI & HSI rebalances
    assert by_id["mech:csi_rebalance:2026-12"]["date"] == "2026-12-14"
    assert by_id["mech:hsi_rebalance:2026-12"]["date"] == "2026-12-07"
    # Southbound closure ONLY on weekday HK holiday (2026-12-25), NOT Saturday 2026-12-26
    assert "mech:southbound_closed:2026-12-25" in by_id
    assert by_id["mech:southbound_closed:2026-12-25"]["sub_category"] == "南向休市"
    assert by_id["mech:southbound_closed:2026-12-25"]["category"] == "holidays"
    assert "mech:southbound_closed:2026-12-26" not in by_id

    # MSCI rebalance in Nov 2026 (last business day = 2026-11-30)
    nov_items = market_mechanics_event_items("2026-11-01", "2026-11-30")
    assert any(
        it["id"] == "mech:msci_rebalance:2026-11" and it["date"] == "2026-11-30" for it in nov_items
    )


def test_central_bank_china_macro_and_treasury_auctions():
    # Dec 2026: 20th is Sunday -> LPR rolls to Monday 2026-12-21; ECB on 2026-12-17; BoJ on 2026-12-18
    items = central_bank_and_china_macro_items("2026-12-01", "2026-12-31")
    by_id = {it["id"]: it for it in items}
    assert by_id["cb:cn_lpr:2026-12"]["date"] == "2026-12-21"
    assert by_id["cb:cn_lpr:2026-12"]["sub_category"] == "央行与流动性"
    assert by_id["cb:cn_nbs_pmi:2026-12"]["date"] == "2026-12-31"
    assert by_id["cb:ecb:2026-12-17"]["region"] == "EU"
    assert by_id["cb:boj:2026-12-18"]["region"] == "JP"

    auctions = _normalize_treasury_auctions(
        [
            {
                "cusip": "91282CSC6",
                "securityType": "Note",
                "securityTerm": "2-Year",
                "issueDate": "2026-12-31T00:00:00",
                "offeringAmount": "69000000000",
            },
            {
                "cusip": "912797WR4",
                "securityType": "Bill",
                "securityTerm": "4-Week",
                "issueDate": "2026-12-29T00:00:00",
                "offeringAmount": "90000000000",
            },
        ]
    )
    assert len(auctions) == 2
    assert auctions[0]["importance"] == "high"
    assert auctions[0]["kind_badge"] == "美债拍卖"
    assert "$69B" in auctions[0]["title"]
    assert auctions[1]["importance"] == "medium"


def test_holdings_and_logic_event_windows_readonly_projection(tmp_path: Path):
    pit_db = _create_pit_db(tmp_path / "pit.sqlite3")
    full_h, bare_h, names = _load_active_holding_sets(db_path=pit_db)
    assert full_h == {"600519.SH"}
    assert bare_h == {"600519"}
    assert names["600519.SH"] == "贵州茅台"

    # Graceful empty fallback when DB missing
    assert _load_active_holding_sets(db_path=tmp_path / "missing.sqlite3") == (set(), set(), {})

    # Logic OS event windows projection
    _create_logic_db(tmp_path)
    research = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    logic_items, status = _load_logic_event_window_items(
        research,
        full_hold=full_h,
        bare_hold=bare_h,
        full_wl=set(),
        bare_wl=set(),
    )
    assert status["status"] == "ready"
    assert len(logic_items) == 1
    node = logic_items[0]
    assert node["is_logic_node"] is True
    assert node["kind_badge"] == "逻辑节点"
    assert node["logic_theme_slug"] == "semi-memory"
    assert node["logic_theme_name"] == "AI存储周期"
    assert node["logic_entity_symbol"] == "600519.SH"
    assert node["is_holding"] is True

    # Holding countdown priority and week_holding count
    feed = build_calendar_feed_response(
        all_items=logic_items,
        anchor=date(2026, 12, 24),
        today=date(2026, 12, 24),
        sources_status=[status],
        delivery_channels=[{"id": "ch1", "name": "飞书群", "kind": "feishu", "enabled": True}],
    )
    assert feed["summary"]["week_holding"] == 1
    assert feed["delivery_channels"] == [
        {"id": "ch1", "name": "飞书群", "kind": "feishu", "enabled": True}
    ]
    assert feed["upcoming_highlights"][0]["is_holding"] is True


def test_macro_historical_trend_and_graceful_fallback(tmp_path: Path):
    pit_db = _create_pit_db(tmp_path / "pit.sqlite3")

    cn_cpi = get_macro_historical_trend("中国 CPI / PPI 通胀数据发布窗口", "CN", db_path=pit_db)
    assert cn_cpi["available"] is True
    assert cn_cpi["series_key"] == "CN_CPI_YOY"
    assert cn_cpi["unit"] == "%"
    assert len(cn_cpi["points"]) == 6
    assert cn_cpi["points"][0]["date"] == "2026-05-28"
    assert cn_cpi["points"][-1] == {"date": "2026-10-28", "value": 0.7}
    assert cn_cpi["latest_value"] == 0.7
    assert cn_cpi["previous_value"] == 0.4
    assert cn_cpi["delta"] == 0.3

    us_nfp = get_macro_historical_trend("美国非农就业报告发布", "US", db_path=pit_db)
    assert us_nfp["available"] is True
    assert us_nfp["series_key"] == "US_NONFARM_PAYROLLS"
    assert len(us_nfp["points"]) == 6

    unmapped = get_macro_historical_trend("某未知小众指标", "GLOBAL", db_path=pit_db)
    assert unmapped["available"] is False
    assert unmapped["points"] == []

    missing = get_macro_historical_trend("中国 CPI 同比", "CN", db_path=tmp_path / "nope.sqlite3")
    assert missing["available"] is False


def test_related_48h_news_local_cache_lookup(tmp_path: Path):
    now_ms = int(time.time() * 1000)
    stale_ms = int((time.time() - 72 * 3600) * 1000)
    discovery_dir = tmp_path / "discovery"
    discovery_dir.mkdir(parents=True, exist_ok=True)
    cache_file = discovery_dir / "news-center-cache.json"
    cache_file.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "items": [
                    {
                        "id": "n1",
                        "title": "贵州茅台(600519.SH)发布年度分红预案",
                        "text": "贵州茅台拟每10股派发现金红利。",
                        "ts": now_ms - 60_000,
                        "src": "财联社",
                        "url": "https://example.com/n1",
                    },
                    {
                        "id": "n2",
                        "title": "US CPI Preview",
                        "text": "Markets await US CPI inflation report.",
                        "ts": now_ms - 120_000,
                        "src": "Reuters",
                        "url": "https://example.com/n2",
                    },
                    {
                        "id": "n3-stale",
                        "title": "贵州茅台 72 小时前旧闻",
                        "text": "600519.SH",
                        "ts": stale_ms,
                        "src": "财联社",
                        "url": "https://example.com/n3",
                    },
                ],
                "translations": {"n2": "市场聚焦美国 CPI 通胀数据前瞻"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    research = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))

    stock_hits = get_calendar_related_news(research, q="贵州茅台分红", stock_code="600519.SH")
    assert len(stock_hits["items"]) == 1
    assert stock_hits["items"][0]["id"] == "n1"

    macro_hits = get_calendar_related_news(research, q="美国 CPI 通胀数据发布")
    assert len(macro_hits["items"]) == 1
    assert macro_hits["items"][0]["title"] == "市场聚焦美国 CPI 通胀数据前瞻"

    # Graceful empty when cache missing
    empty_research = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path / "empty"))
    assert get_calendar_related_news(empty_research, q="CPI")["items"] == []


def test_calendar_push_routes_user_action_dry_run_and_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from app.research_web import calendar_insights as ci_mod
    from app.research_web.event_timeline import routes as routes_mod

    pit_db = _create_pit_db(tmp_path / "pit.sqlite3")
    monkeypatch.setattr(
        ci_mod, "_load_active_holding_sets", lambda: _load_active_holding_sets(db_path=pit_db)
    )
    monkeypatch.setattr(
        ci_mod,
        "get_macro_historical_trend",
        lambda title="", region="", limit=6: get_macro_historical_trend(
            title, region, db_path=pit_db, limit=limit
        ),
    )
    monkeypatch.setattr(
        routes_mod,
        "get_macro_historical_trend",
        lambda title="", region="", limit=6: get_macro_historical_trend(
            title, region, db_path=pit_db, limit=limit
        ),
    )

    sent_events: list[tuple[dict, dict]] = []

    class FakeChannelStore:
        def list(self):
            return {
                "items": [
                    {
                        "id": "feishu-1",
                        "name": "买方投研群",
                        "kind": "feishu",
                        "enabled": True,
                        "webhook_secret": "TOP_SECRET_MUST_NOT_LEAK",
                    }
                ]
            }

        def get(self, cid: str):
            return self.list()["items"][0] if cid == "feishu-1" else None

    async def fake_transport(channel: dict, event: dict):
        sent_events.append((channel, event))

    svc = CalendarInsightsService()
    monkeypatch.setattr(routes_mod, "_calendar_insights", svc)

    async def fake_get_feed(research, *, anchor_date=None, view="week", refresh=False):
        today_iso = ci_mod.beijing_today().isoformat()
        return {
            "items": [
                {
                    "id": "h1",
                    "date": today_iso,
                    "time_label": "盘后",
                    "title": "贵州茅台 · 财报发布",
                    "category": "company",
                    "kind_badge": "财报",
                    "importance": "high",
                    "is_holding": True,
                    "stock_code": "600519.SH",
                },
                {
                    "id": "m1",
                    "date": today_iso,
                    "time_label": "09:15",
                    "title": "中国 LPR 报价公布",
                    "category": "macro",
                    "kind_badge": "央行",
                    "importance": "high",
                    "is_holding": False,
                },
            ],
            "upcoming_highlights": [],
            "upcoming_holidays": [],
        }

    monkeypatch.setattr(svc, "get_feed", fake_get_feed)

    research = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        delivery_channels=FakeChannelStore(),
        automations=SimpleNamespace(dispatcher=SimpleNamespace(transport=fake_transport)),
    )

    # Delivery channels metadata must never leak secrets
    safe_channels = list_delivery_channels_safe(research)
    assert safe_channels == [
        {"id": "feishu-1", "name": "买方投研群", "kind": "feishu", "enabled": True}
    ]
    assert "TOP_SECRET" not in json.dumps(safe_channels)

    app = fastapi.FastAPI()

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return fastapi.responses.JSONResponse(
            status_code=exc.status, content={"code": exc.code, "message": str(exc)}
        )

    app.state.research = research
    app.include_router(events_router)
    client = TestClient(app)

    # Missing X-Research-User-Action header -> 403
    r_forbidden = client.post(
        "/api/research/events/calendar-push", json={"dry_run": True, "days": 7}
    )
    assert r_forbidden.status_code == 403

    # Unknown extra field -> 422
    r_extra = client.post(
        "/api/research/events/calendar-push",
        headers={"X-Research-User-Action": "?1"},
        json={"dry_run": True, "days": 7, "unknown_key": 1},
    )
    assert r_extra.status_code == 422

    # Dry-run preview succeeds without invoking transport
    r_preview = client.post(
        "/api/research/events/calendar-push",
        headers={"X-Research-User-Action": "?1"},
        json={"dry_run": True, "days": 7},
    )
    assert r_preview.status_code == 200
    body = r_preview.json()
    assert body["dry_run"] is True
    assert body["pushed"] is False
    assert body["item_count"] == 2
    assert "贵州茅台" in body["markdown"]
    assert "TOP_SECRET" not in json.dumps(body)
    assert len(sent_events) == 0

    # Real push invokes transport cleanly
    r_push = client.post(
        "/api/research/events/calendar-push",
        headers={"X-Research-User-Action": "?1"},
        json={"dry_run": False, "days": 7, "channel_id": "feishu-1"},
    )
    assert r_push.status_code == 200
    push_body = r_push.json()
    assert push_body["pushed"] is True
    assert push_body["channel_id"] == "feishu-1"
    assert len(sent_events) == 1
    assert "贵州茅台" in sent_events[0][1]["summary"]

    # Macro trend & related news HTTP endpoints resolve cleanly (not swallowed by /{identifier})
    r_trend = client.get(
        "/api/research/events/calendar-macro-trend",
        params={"title": "中国 CPI 同比", "region": "CN"},
    )
    assert r_trend.status_code == 200
    assert r_trend.json()["available"] is True
    assert len(r_trend.json()["points"]) == 6

    r_news = client.get("/api/research/events/calendar-related-news", params={"q": "CPI"})
    assert r_news.status_code == 200
    assert r_news.json()["items"] == []


def test_build_calendar_push_brief_orders_holdings_logic_watchlist_macro():
    title, md, count = build_calendar_push_brief(
        [
            {
                "id": "1",
                "date": "2026-12-24",
                "time_label": "09:15",
                "title": "LPR 公布",
                "category": "macro",
                "kind_badge": "央行",
                "importance": "high",
            },
            {
                "id": "2",
                "date": "2026-12-25",
                "time_label": "逻辑节点",
                "title": "存储验证",
                "category": "events",
                "kind_badge": "逻辑节点",
                "is_logic_node": True,
                "logic_theme_name": "AI存储",
            },
            {
                "id": "3",
                "date": "2026-12-26",
                "time_label": "盘后",
                "title": "茅台公告",
                "category": "company",
                "kind_badge": "财报",
                "is_holding": True,
                "stock_code": "600519.SH",
            },
        ],
        today=date(2026, 12, 24),
        days=7,
    )
    assert count == 3
    assert "未来 7 天" in title
    assert md.index("持仓防踩雷提醒") < md.index("Logic OS 逻辑验证节点") < md.index("重磅宏观")
