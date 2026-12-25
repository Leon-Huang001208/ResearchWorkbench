"""Offline unit tests for the DataHub-backed News Center aggregator (Phase 1)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.datahub.external_sources import EXTERNAL_SOURCES
from app.research_web.discovery import news_center
from app.research_web.discovery.news_center import (
    CATS,
    EXTRA_CATS,
    MEDIA_FEED_SPECS,
    _AccountNewsCenter,
    _load_active_holdings,
    _load_active_logic_themes,
    _load_dim_asset_names,
    _load_watchlist_items,
    build_events,
    build_snapshot,
    parse_rss_xml,
    registered_media_sources,
    translate_event_body,
)
from app.research_web.discovery.routes import router as discovery_router
from app.research_web.store import StoreError


def test_all_media_feeds_resolve_from_registered_datahub_sources_and_drop_dead_sources():
    specs = registered_media_sources()
    assert len(specs) == 27
    assert len(MEDIA_FEED_SPECS) == 27
    ids = {spec["id"] for spec in specs}
    # Removed noisy / dead / captcha sources
    for removed in ("coindesk", "cointelegraph", "wx", "bls", "eia"):
        assert removed not in ids
    # Live-verified Phase 1 additions
    for added in (
        "glh",
        "wscn-articles",
        "gov-policy",
        "gov-news",
        "hkex",
        "fed-speeches",
        "fed-monetary",
    ):
        assert added in ids
    assert "加密" not in CATS
    assert "公众号" not in CATS
    assert EXTRA_CATS == ("海外",)
    for spec in specs:
        assert spec["datahub_source"] in EXTERNAL_SOURCES
        parsed = urlsplit(spec["url"])
        assert parsed.scheme == "https"
        assert parsed.netloc != "api-one.wallstcn.com"


def test_parse_rss_xml_extracts_safe_items_and_rejects_doctype():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Fed holds rates steady amid inflation watch</title>
        <link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261222a.htm</link>
        <description>&lt;p&gt;FOMC statement summary.&lt;/p&gt;</description>
        <pubDate>Tue, 22 Dec 2026 06:00:00 GMT</pubDate>
      </item>
      <item>
        <title>Unsafe javascript url</title>
        <link>javascript:alert(1)</link>
        <description>ignored url</description>
        <pubDate>Tue, 22 Dec 2026 06:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    items = parse_rss_xml(xml, "fed", flag=2, flag_note="美联储官方发布")
    assert len(items) == 2
    assert items[0]["url"].startswith("https://www.federalreserve.gov/")
    assert items[0]["text"] == "FOMC statement summary."
    assert items[0]["flag"] == 2
    assert items[0]["flagNote"] == "美联储官方发布"
    assert items[0]["lang"] == "en"
    assert items[1]["url"] == ""

    zh_items = parse_rss_xml(xml, "hkex", flag=1, flag_note="港交所官方", lang="zh")
    assert zh_items[0]["lang"] == "zh"

    assert parse_rss_xml("<!DOCTYPE foo><rss></rss>", "fed") == []


@pytest.mark.asyncio
async def test_new_source_parsers_gelonghui_wscn_articles_gov_cn_and_hkex(tmp_path: Path):
    now_sec = int(time.time()) - 60
    today_str = time.strftime("%Y-%m-%d")

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path
        if host == "www.gelonghui.com":
            return httpx.Response(
                200,
                json={
                    "statusCode": 200,
                    "result": [
                        {
                            "id": 2826968,
                            "title": "港股科技股集体走强",
                            "content": "格隆汇12月24日｜腾讯控股涨超3%。",
                            "createTimestamp": now_sec,
                            "level": 2,
                            "route": "https://www.gelonghui.com/live/2826968",
                        }
                    ],
                },
            )
        if (
            host == "api-one-wscn.awtmt.com"
            and "information-flow" in path
            and "channel=global" in str(request.url)
        ):
            return httpx.Response(
                200,
                json={
                    "code": 20000,
                    "data": {
                        "items": [
                            {
                                "resource_type": "live",
                                "resource": {"id": 999, "title": "skip live"},
                            },
                            {
                                "resource_type": "article",
                                "resource": {
                                    "id": 3788825,
                                    "title": "全球电网投资加速",
                                    "content_short": "变压器与储能需求旺盛。",
                                    "display_time": now_sec,
                                    "uri": "https://wallstreetcn.com/articles/3788825",
                                },
                            },
                        ]
                    },
                },
            )
        if host == "www.gov.cn":
            return httpx.Response(
                200,
                json=[
                    {
                        "TITLE": "国务院关于促进资本市场高质量发展的意见",
                        "SUB_TITLE": "优化中长期资金入市环境",
                        "URL": "https://www.gov.cn/zhengce/content/202612/content_1.htm",
                        "DOCRELPUBTIME": today_str,
                    }
                ],
            )
        if host == "www.hkex.com.hk":
            xml = f"""<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0"><channel><item>
              <title>香港交易所推出先進製造指數</title>
              <link>https://www.hkex.com.hk/News/News-Release/2026/261222news?sc_lang=zh-HK</link>
              <description>港交所官方新闻稿</description>
              <pubDate>{time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime(now_sec))}</pubDate>
            </item></channel></rss>"""
            return httpx.Response(200, text=xml)
        return httpx.Response(503, text="offline")

    nc = _AccountNewsCenter(tmp_path / "cache.json", transport=httpx.MockTransport(handler))
    snap = await nc.get_feed(refresh=True)
    by_src = {s["id"]: s for s in snap["sources"]}
    assert by_src["glh"]["ok"] is True and by_src["glh"]["count"] == 1
    assert by_src["wscn-articles"]["ok"] is True and by_src["wscn-articles"]["count"] == 1
    assert by_src["gov-policy"]["ok"] is True and by_src["gov-policy"]["count"] == 1
    assert by_src["hkex"]["ok"] is True and by_src["hkex"]["count"] == 1

    titles = {ev["title"] for ev in snap["events"]}
    assert "港股科技股集体走强" in titles
    assert "全球电网投资加速" in titles
    assert "国务院关于促进资本市场高质量发展的意见" in titles
    assert "香港交易所推出先進製造指數" in titles
    hkex_ev = next(ev for ev in snap["events"] if ev["title"] == "香港交易所推出先進製造指數")
    assert "港股" in hkex_ev["cats"]
    assert hkex_ev["titleEn"] == ""


def test_clustering_half_life_heat_and_snapshot_projection():
    from datetime import UTC, datetime

    # Pin midday Asia/Shanghai (14:30 CST) so 3-10 minute offsets never cross 00:00 CST.
    now_ms = int(datetime(2026, 12, 24, 6, 30, tzinfo=UTC).timestamp() * 1000)
    raw = [
        {
            "id": "cls:1",
            "ts": now_ms - 5 * 60_000,
            "title": "央行宣布降准0.5个百分点释放长期流动性",
            "text": "央行公告下调金融机构存款准备金率0.5个百分点。",
            "url": "https://www.cls.cn/detail/1",
            "src": "cls",
            "srcName": "财联社",
            "datahubSource": "ext_cls",
            "tier": 2,
            "flag": 2,
            "flagNote": "财联社A级",
            "cats": ["央行与利率"],
            "score": 11,
        },
        {
            "id": "wscn:2",
            "ts": now_ms - 3 * 60_000,
            "title": "央行宣布降准0.5个百分点释放长期流动性约1万亿",
            "text": "华尔街见闻消息，央行下调存款准备金率0.5个百分点。",
            "url": "https://wallstreetcn.com/livenews/2",
            "src": "wscn",
            "srcName": "华尔街见闻",
            "datahubSource": "ext_wallstreetcn",
            "tier": 2,
            "flag": 2,
            "flagNote": "见闻加红",
            "cats": ["央行与利率"],
            "score": 11,
        },
        {
            "id": "em:3",
            "ts": now_ms - 10 * 60_000,
            "title": "某半导体芯片公司发布年度业绩预增公告",
            "text": "算力芯片需求旺盛带动营收增长。",
            "url": "https://kuaixun.eastmoney.com/3",
            "src": "em",
            "srcName": "东方财富",
            "datahubSource": "ext_eastmoney",
            "tier": 2,
            "flag": 0,
            "flagNote": "",
            "cats": ["半导体", "公司·财报"],
            "score": 0,
        },
    ]

    events = build_events(raw, now_ms=now_ms)
    assert len(events) == 2
    top = next(ev for ev in events if "降准" in ev["title"])
    assert set(top["sources"]) == {"财联社", "华尔街见闻"}
    assert top["n"] == 2
    assert len(top["reports"]) == 1
    assert top["important"] is True
    assert top["rising"] is True
    assert top["isNew"] is True
    assert top["heat"] >= 1.95
    assert top["matched_holdings"] == []
    assert top["matched_watchlist"] == []
    assert top["matched_assets"] == []
    assert top["matched_logic_themes"] == []

    snap = build_snapshot(raw, {"cls": {"ok": True, "count": 1, "error": ""}}, now_ms=now_ms)
    assert snap["total"] == 2
    assert snap["raw"] == 3
    assert snap["hot"][0]["id"] == top["id"]
    assert "央行与利率" in snap["digest"]
    assert any(w["w"] == "央行" for w in snap["words"])
    assert len(snap["sources"]) == 27
    assert snap["holdings_stats"] == []
    assert snap["watchlist_stats"] == []


def test_deterministic_holding_watchlist_asset_and_anti_false_positive_matching():
    now_ms = int(time.time() * 1000)
    holdings = [
        {"symbol": "600519.SH", "name": "贵州茅台"},
        {"symbol": "00700.HK", "name": "腾讯控股"},
        {"symbol": "601988.SH", "name": "中国银行"},
    ]
    watchlist = [
        {"symbol": "600519.SH", "name": "贵州茅台"},  # overlap -> holding takes priority
        {"symbol": "NVDA.US", "name": "英伟达"},
        {"symbol": "300750.SZ", "name": "宁德时代"},
    ]
    raw = [
        {
            "id": "cls:10",
            "ts": now_ms - 1000,
            "title": "贵州茅台宣布回购股份，腾讯发布新版混元大模型",
            "text": "两家核心标的均有催化，宁德时代(300750)同步扩产。",
            "src": "cls",
            "srcName": "财联社",
            "cats": ["公司·公告"],
            "score": 5,
        },
        {
            "id": "cls:11",
            "ts": now_ms - 2000,
            "title": "中国经济稳中向好，银行板块与科技能源走强，成交额达700亿元",
            "text": "AI is at an ALL time high with US CPI and GDP in focus, ETF inflows rise.",
            "src": "cls",
            "srcName": "财联社",
            "cats": ["宏观·数据"],
            "score": 3,
        },
        {
            "id": "cnbc:12",
            "ts": now_ms - 3000,
            "title": "NVIDIA unveils Blackwell Ultra rack as $NVDA and NASDAQ:MSFT surge",
            "text": "Strong datacenter demand.",
            "src": "cnbc",
            "srcName": "海外·CNBC",
            "overseas": True,
            "lang": "en",
            "cats": ["海外"],
            "score": 4,
        },
        {
            "id": "cls:13",
            "ts": now_ms - 4000,
            "title": "中国银行发布年度分红方案",
            "text": "601988.SH拟派发中期现金红利。",
            "src": "cls",
            "srcName": "财联社",
            "cats": ["金融业"],
            "score": 2,
        },
    ]

    snap = build_snapshot(raw, {}, now_ms=now_ms, holdings=holdings, watchlist=watchlist)
    by_id = {ev["id"]: ev for ev in snap["events"]}

    # Event 10: matches 贵州茅台 + 腾讯 (unambiguous stripped short name) as holdings, 宁德时代 as watchlist
    ev10 = by_id["cls:10"]
    assert {h["symbol"] for h in ev10["matched_holdings"]} == {"600519.SH", "00700.HK"}
    assert [w["symbol"] for w in ev10["matched_watchlist"]] == [
        "300750.SZ"
    ]  # 600519 not duplicated
    assert set(ev10["matched_assets"]) == {"600519.SH", "00700.HK", "300750.SZ"}

    # Event 11: anti-false-positive check — NO generic 2-char zh ("中国"/"银行"/"科技"/"能源"),
    # NO bare "700" matching 00700.HK, NO "AI"/"ALL"/"US"/"CPI"/"GDP"/"ETF" matching US tickers!
    ev11 = by_id["cls:11"]
    assert ev11["matched_holdings"] == []
    assert ev11["matched_watchlist"] == []
    assert ev11["matched_assets"] == []

    # Event 12: matches NVDA.US (watchlist) + MSFT.US (explicit NASDAQ:MSFT)
    ev12 = by_id["cnbc:12"]
    assert ev12["matched_holdings"] == []
    assert ev12["matched_watchlist"] == [{"symbol": "NVDA.US", "name": "英伟达"}]
    assert ev12["matched_assets"] == ["NVDA.US", "MSFT.US"]
    assert ev12["matched_asset_names"] == {"NVDA.US": "英伟达", "MSFT.US": "微软"}

    # Event 13: exact 4-char full name "中国银行" + explicit code 601988.SH matches holding
    ev13 = by_id["cls:13"]
    assert ev13["matched_holdings"] == [{"symbol": "601988.SH", "name": "中国银行"}]

    # Top-level stats sorted by hits desc
    assert {s["symbol"]: s["hits"] for s in snap["holdings_stats"]} == {
        "600519.SH": 1,
        "00700.HK": 1,
        "601988.SH": 1,
    }
    assert {s["symbol"]: s["hits"] for s in snap["watchlist_stats"]} == {
        "300750.SZ": 1,
        "NVDA.US": 1,
    }


def test_readonly_sqlite_loaders_for_holdings_watchlist_and_logic_os(tmp_path: Path):
    # 1. Missing DBs degrade gracefully to []
    assert _load_active_holdings(db_path=tmp_path / "missing.sqlite3") == []
    empty_research = SimpleNamespace(store=SimpleNamespace(root=tmp_path, data={}))
    assert _load_watchlist_items(empty_research) == []
    assert _load_active_logic_themes(empty_research) == []

    # 2. Populate PIT lake SQLite with OPEN & CLOSED journal entries + dim_assets
    pit_db = tmp_path / "research.sqlite3"
    with sqlite3.connect(pit_db) as conn:
        conn.execute("CREATE TABLE dim_assets (symbol TEXT PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO dim_assets VALUES ('600519.SH', '贵州茅台')")
        conn.execute("INSERT INTO dim_assets VALUES ('000858.SZ', '五粮液')")
        conn.execute("""
            CREATE TABLE trade_decision_journal (
                entry_id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                action TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                snapshot_7d_json TEXT,
                created_at TEXT
            )
            """)
        conn.execute(
            "INSERT INTO trade_decision_journal VALUES (?, ?, ?, ?, ?, ?)",
            (
                "j1",
                "600519.SH",
                "buy",
                "2026-12-20",
                json.dumps({"status": "OPEN"}),
                "2026-12-20T09:00:00Z",
            ),
        )
        conn.execute(
            "INSERT INTO trade_decision_journal VALUES (?, ?, ?, ?, ?, ?)",
            (
                "j2",
                "000858.SZ",
                "buy",
                "2026-12-10",
                json.dumps({"status": "CLOSED", "exit_price": 150.0}),
                "2026-12-10T09:00:00Z",
            ),
        )
    loaded_holdings = _load_active_holdings(db_path=pit_db)
    assert loaded_holdings == [{"symbol": "600519.SH", "name": "贵州茅台"}]

    # 3. Populate Logic OS SQLite with 1 active theme + 1 archived theme + 1 entity
    logic_dir = tmp_path / "logic"
    logic_dir.mkdir(parents=True)
    logic_db = logic_dir / "logic.sqlite3"
    with sqlite3.connect(logic_db) as conn:
        conn.execute("""
            CREATE TABLE logic_themes (
                slug TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                domain TEXT NOT NULL,
                global_anchors_json TEXT NOT NULL DEFAULT '[]',
                sw1_industries_json TEXT NOT NULL DEFAULT '[]',
                chain_json TEXT NOT NULL DEFAULT '[]',
                nodes_json TEXT NOT NULL DEFAULT '[]',
                archived INTEGER NOT NULL DEFAULT 0
            )
            """)
        conn.execute("""
            CREATE TABLE logic_entities (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                name TEXT NOT NULL,
                primary_theme_slug TEXT,
                secondary_themes_json TEXT NOT NULL DEFAULT '[]',
                archived INTEGER NOT NULL DEFAULT 0
            )
            """)
        conn.execute(
            "INSERT INTO logic_themes VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "memory-chips-60",
                "存储芯片",
                "tech",
                json.dumps([{"symbol": "MU.US", "name": "美光科技"}]),
                json.dumps(["半导体"]),
                "[]",
                json.dumps([{"name": "HBM高带宽内存"}]),
                0,
            ),
        )
        conn.execute(
            "INSERT INTO logic_themes VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("old-archived", "历史归档主线", "tech", "[]", "[]", "[]", "[]", 1),
        )
        conn.execute(
            "INSERT INTO logic_entities VALUES (?, ?, ?, ?, ?, ?)",
            ("ent_1", "688008.SH", "澜起科技", "memory-chips-60", "[]", 0),
        )

    research = SimpleNamespace(
        store=SimpleNamespace(
            root=tmp_path,
            data={
                "watchlists": {
                    "wl1": {
                        "items": [
                            {"asset": "700.HK", "name": "腾讯控股"},
                            {"code": "688008", "label": "澜起科技"},
                        ]
                    }
                }
            },
        )
    )
    wl = _load_watchlist_items(research)
    assert {item["symbol"]: item["name"] for item in wl} == {
        "00700.HK": "腾讯控股",
        "688008.SH": "澜起科技",
    }

    themes = _load_active_logic_themes(research)
    assert [t["slug"] for t in themes] == ["memory-chips-60"]

    now_ms = int(time.time() * 1000)
    raw = [
        {
            "id": "cls:100",
            "ts": now_ms - 5000,
            "title": "澜起科技与美光科技均受益于存储芯片周期上行",
            "text": "HBM需求爆发。",
            "src": "cls",
            "srcName": "财联社",
            "cats": ["半导体"],
            "score": 5,
        },
        {
            "id": "cls:101",
            "ts": now_ms - 6000,
            "title": "历史归档主线不应被匹配",
            "text": "归档主线已停用。",
            "src": "cls",
            "srcName": "财联社",
            "cats": [],
            "score": 1,
        },
    ]
    snap = build_snapshot(raw, {}, now_ms=now_ms, watchlist=wl, logic_themes=themes)
    by_id = {ev["id"]: ev for ev in snap["events"]}
    assert by_id["cls:100"]["matched_logic_themes"] == [
        {"slug": "memory-chips-60", "name": "存储芯片"}
    ]
    assert by_id["cls:101"]["matched_logic_themes"] == []


@pytest.mark.asyncio
async def test_nonblocking_headline_translation_cache_dedup_and_fallback(tmp_path: Path):
    now_ms = int(time.time() * 1000)
    gate = asyncio.Event()
    calls: list[dict[str, str]] = []

    async def slow_translator(_research, batch: dict[str, str]) -> dict[str, str]:
        calls.append(dict(batch))
        await gate.wait()
        return {k: "美联储维持基准利率不变" for k in batch}

    cache_file = tmp_path / "cache.json"
    nc = _AccountNewsCenter(cache_file, headline_translator=slow_translator)
    nc._store["fed:1"] = {
        "id": "fed:1",
        "ts": now_ms - 10_000,
        "title": "Federal Reserve holds interest rates steady",
        "titleEn": "Federal Reserve holds interest rates steady",
        "text": "FOMC leaves target range unchanged.",
        "src": "fed",
        "srcName": "海外·美联储",
        "datahubSource": "ext_fed",
        "overseas": True,
        "lang": "en",
        "cats": ["海外"],
        "score": 6,
    }
    nc._schedule_background_refresh = lambda **kwargs: None  # type: ignore[method-assign]

    # 1. get_feed MUST return immediately without awaiting slow_translator!
    first = await asyncio.wait_for(nc.get_feed(), timeout=1.0)
    assert first["events"][0]["title"] == "Federal Reserve holds interest rates steady"
    assert first["events"][0]["titleEn"] == "Federal Reserve holds interest rates steady"
    assert nc._translate_task is not None and not nc._translate_task.done()

    # 2. Release background translation and wait for completion
    gate.set()
    await nc._translate_task
    assert len(calls) == 1

    # 3. Subsequent get_feed reflects Chinese title while preserving titleEn
    second = await nc.get_feed()
    assert second["events"][0]["title"] == "美联储维持基准利率不变"
    assert second["events"][0]["titleEn"] == "Federal Reserve holds interest rates steady"
    assert "央行与利率" in second["events"][0]["cats"]

    # 4. Reload from disk cache -> MUST NOT re-translate cached item ID!
    saved = json.loads(cache_file.read_text(encoding="utf-8"))
    assert saved["translations"]["fed:1"] == "美联储维持基准利率不变"

    reloaded_calls: list[dict[str, str]] = []

    async def should_not_be_called(_research, batch: dict[str, str]) -> dict[str, str]:
        reloaded_calls.append(batch)
        return {}

    nc2 = _AccountNewsCenter(cache_file, headline_translator=should_not_be_called)
    nc2._schedule_background_refresh = lambda **kwargs: None  # type: ignore[method-assign]
    reloaded_snap = await nc2.get_feed()
    assert reloaded_snap["events"][0]["title"] == "美联储维持基准利率不变"
    assert reloaded_snap["events"][0]["titleEn"] == "Federal Reserve holds interest rates steady"
    assert nc2._translate_task is None
    assert reloaded_calls == []

    # 5. Graceful fallback when translator fails / rate-limits (keeps English title, no crash)
    async def failing_translator(_research, _batch: dict[str, str]) -> dict[str, str]:
        req = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
        resp = httpx.Response(429, request=req)
        raise httpx.HTTPStatusError("rate limited", request=req, response=resp)

    nc3 = _AccountNewsCenter(tmp_path / "cache3.json", headline_translator=failing_translator)
    nc3._store["cnbc:9"] = {
        "id": "cnbc:9",
        "ts": now_ms - 5000,
        "title": "Treasury yields rise after payrolls report",
        "titleEn": "Treasury yields rise after payrolls report",
        "text": "Bond yields climbed.",
        "src": "cnbc",
        "srcName": "海外·CNBC",
        "overseas": True,
        "lang": "en",
        "cats": ["海外"],
        "score": 2,
    }
    nc3._schedule_background_refresh = lambda **kwargs: None  # type: ignore[method-assign]
    snap3 = await nc3.get_feed()
    assert snap3["events"][0]["title"] == "Treasury yields rise after payrolls report"
    if nc3._translate_task is not None:
        await nc3._translate_task
    assert "cnbc:9" in nc3._translate_cooldown
    assert (await nc3.get_feed())["events"][0][
        "title"
    ] == "Treasury yields rise after payrolls report"


@pytest.mark.asyncio
async def test_translate_event_body_and_route_contract(tmp_path: Path, monkeypatch):
    news_center._BODY_TRANSLATE_CACHE.clear()

    # 1. Unconfigured model returns graceful status="unconfigured"
    unconfigured = SimpleNamespace(
        store=SimpleNamespace(root=tmp_path, data={}),
        default_model=None,
    )
    res_unconf = await translate_event_body(
        unconfigured, "Fed holds rates", "FOMC left rates unchanged."
    )
    assert res_unconf == {
        "translated_title": "Fed holds rates",
        "translated_text": "FOMC left rates unchanged.",
        "status": "unconfigured",
    }

    # 2. Configured openai-compatible (credential_mode=none) succeeds & caches
    compat_research = SimpleNamespace(
        store=SimpleNamespace(root=tmp_path, data={}),
        default_model={"provider": "openai-compatible", "model": "qwen-fast"},
        compatible_connection=lambda: {
            "provider": "openai-compatible",
            "protocol": "openai-completions",
            "model": "qwen-fast",
            "base_url": "https://llm.local.test/v1",
            "credential_mode": "none",
        },
    )
    llm_hits = 0

    def llm_handler(request: httpx.Request) -> httpx.Response:
        nonlocal llm_hits
        llm_hits += 1
        assert str(request.url) == "https://llm.local.test/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "translated_title": "美联储维持利率不变",
                                    "translated_text": "联邦公开市场委员会维持目标区间不变。",
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            },
        )

    res_ok = await translate_event_body(
        compat_research,
        "Fed holds rates",
        "FOMC left target range unchanged.",
        transport=httpx.MockTransport(llm_handler),
    )
    assert res_ok == {
        "translated_title": "美联储维持利率不变",
        "translated_text": "联邦公开市场委员会维持目标区间不变。",
        "status": "ok",
    }
    assert llm_hits == 1

    # Second identical call hits in-memory cache
    res_cached = await translate_event_body(
        compat_research,
        "Fed holds rates",
        "FOMC left target range unchanged.",
        transport=httpx.MockTransport(lambda _r: pytest.fail("should hit cache")),
    )
    assert res_cached == res_ok

    # 3. Rate-limit HTTP 429 returns status="rate_limited"
    res_429 = await translate_event_body(
        compat_research,
        "Oil jumps 4%",
        "Crude futures rose sharply.",
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, text="slow down")),
    )
    assert res_429["status"] == "rate_limited"
    assert res_429["translated_title"] == "Oil jumps 4%"

    # 4. FastAPI route tests: X-Research-User-Action required, strict extra=forbid, empty rejected
    app = FastAPI()

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "detail": str(exc)})

    app.state.research = unconfigured
    app.include_router(discovery_router)
    client = TestClient(app)

    r_no_action = client.post(
        "/api/research/discovery/news-center/translate",
        json={"title": "Fed holds rates", "text": "Summary"},
    )
    assert r_no_action.status_code == 403

    r_extra = client.post(
        "/api/research/discovery/news-center/translate",
        headers={"X-Research-User-Action": "?1"},
        json={"title": "Fed holds rates", "text": "Summary", "extra_field": 1},
    )
    assert r_extra.status_code == 422

    r_empty = client.post(
        "/api/research/discovery/news-center/translate",
        headers={"X-Research-User-Action": "?1"},
        json={"title": "   ", "text": ""},
    )
    assert r_empty.status_code == 422

    r_ok = client.post(
        "/api/research/discovery/news-center/translate",
        headers={"X-Research-User-Action": "?1"},
        json={"title": "Fed holds rates", "text": "Summary"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json() == {
        "translated_title": "Fed holds rates",
        "translated_text": "Summary",
        "status": "unconfigured",
    }


@pytest.mark.asyncio
async def test_source_failure_without_new_items_updates_snapshot(tmp_path, monkeypatch):
    center = _AccountNewsCenter(tmp_path / "cache.json")
    failed = False

    async def poll(client, spec):
        if failed:
            raise ValueError("offline")
        return []

    monkeypatch.setattr(center, "_fetch_feed", poll)
    first = await center.get_feed(refresh=True)
    assert first["sources"][0]["ok"] is True
    failed = True
    center._schedule_background_refresh(force=True)
    await asyncio.gather(*center._background_tasks)
    source = (await center.get_feed())["sources"][0]
    assert source["ok"] is False
    assert source["error"] == "offline"


@pytest.mark.asyncio
async def test_midnight_rebuild_without_store_change(tmp_path, monkeypatch):
    center = _AccountNewsCenter(tmp_path / "cache.json")
    now = 20000 * 86400 + 16 * 3600 - 15
    monkeypatch.setattr(time, "time", lambda: now)
    monkeypatch.setattr(center, "_schedule_background_refresh", lambda **kwargs: None)
    center._store["a"] = {"id": "a", "ts": now * 1000, "title": "央行宣布降准", "src": "cls"}
    assert (await center.get_feed())["today"] == 1
    now += 31
    assert (await center.get_feed())["today"] == 0


@pytest.mark.asyncio
async def test_feed_stops_reading_at_byte_limit(monkeypatch):
    monkeypatch.setattr(news_center, "MAX_RESPONSE_BYTES", 4)

    class Feed(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"ab"
            yield b"cdef"
            raise AssertionError("read beyond limit")

    transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=Feed()))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await news_center._fetch_text(client, "https://example.test") == "abcd"


def test_news_cache_keeps_newest_items_in_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(news_center, "MAX_STORE_ITEMS", 2)
    now = int(time.time() * 1000)
    cache = tmp_path / "cache.json"
    items = [{"id": str(n), "ts": now - n} for n in (1, 3, 2)]
    cache.write_text(json.dumps({"items": items}), encoding="utf-8")
    center = _AccountNewsCenter(cache)
    assert set(center._store) == {"1", "2"}
    center._store["0"] = {"id": "0", "ts": now}
    assert center._trim_store()
    assert set(center._store) == {"0", "1"}


def test_matched_asset_names_priority_inline_dim_assets_and_theme_stopwords(tmp_path: Path):
    news_center._DIM_ASSET_NAMES_CACHE.clear()
    # Graceful empty fallback when PIT lake DB is missing
    assert _load_dim_asset_names(db_path=tmp_path / "missing.sqlite3") == {}

    pit_db = tmp_path / "research.sqlite3"
    with sqlite3.connect(pit_db) as conn:
        conn.execute("CREATE TABLE dim_assets (symbol TEXT PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO dim_assets VALUES ('603568.SH', '伟明环保-湖内全称')")
        conn.execute("INSERT INTO dim_assets VALUES ('601899.SH', '紫金矿业')")
        conn.execute("INSERT INTO dim_assets VALUES ('600519.SH', '茅台-湖内')")

    dim_names = _load_dim_asset_names(db_path=pit_db)
    assert dim_names == {
        "603568.SH": "伟明环保-湖内全称",
        "601899.SH": "紫金矿业",
        "600519.SH": "茅台-湖内",
    }
    # Second call hits mtime cache cleanly
    assert _load_dim_asset_names(db_path=pit_db) is dim_names

    now_ms = int(time.time() * 1000)
    holdings = [{"symbol": "600519.SH", "name": "贵州茅台"}]
    watchlist = [{"symbol": "000333.SZ", "name": "美的集团"}]
    # Logic OS theme whose name contains generic 2-char stopwords
    logic_themes = [
        {"slug": "cn-market-dev", "name": "中国·市场·全球·行业·公司·问题·发展"},
        {"slug": "solid-battery", "name": "固态电池"},
    ]
    raw = [
        {
            "id": "cls:201",
            "ts": now_ms - 1000,
            "title": "公告伟明环保(603568.SH)签约新项目，证券：中信证券(600030.SH)点评",
            "text": "同时涉及 601899.SH 与 600519.SH、000333.SZ 以及未知代码 603999.SH。",
            "src": "cls",
            "srcName": "财联社",
            "cats": ["公司·公告"],
            "score": 4,
        },
        {
            "id": "cls:202",
            "ts": now_ms - 2000,
            "title": "中国市场在全球行业竞争中解决公司发展问题",
            "text": "宏观趋势与周期变化影响板块情绪。",
            "src": "cls",
            "srcName": "财联社",
            "cats": ["宏观·数据"],
            "score": 2,
        },
        {
            "id": "cls:203",
            "ts": now_ms - 3000,
            "title": "固态电池产业化提速，公司伟明环保（603568）布局材料环节",
            "text": "机构关注硫化物路线。",
            "src": "cls",
            "srcName": "财联社",
            "cats": ["新能源"],
            "score": 3,
        },
    ]

    snap = build_snapshot(
        raw,
        {},
        now_ms=now_ms,
        holdings=holdings,
        watchlist=watchlist,
        logic_themes=logic_themes,
        asset_names=dim_names,
    )
    by_id = {ev["id"]: ev for ev in snap["events"]}

    ev201 = by_id["cls:201"]
    assert ev201["matched_asset_names"] == {
        "600519.SH": "贵州茅台",  # Priority 1: holding name beats dim_assets
        "000333.SZ": "美的集团",  # Priority 1: watchlist name
        "603568.SH": "伟明环保",  # Priority 2: inline name (prefix "公告" stripped) beats dim_assets
        "600030.SH": "中信证券",  # Priority 2: inline name preserves trailing "证券"
        "601899.SH": "紫金矿业",  # Priority 3: dim_assets fallback when no inline name
    }
    assert "603999.SH" in ev201["matched_assets"]
    assert "603999.SH" not in ev201["matched_asset_names"]

    # Generic 2-char stopwords ("中国"/"市场"/"全球"/"行业"/"公司"/"问题"/"发展") MUST NOT trigger theme match
    ev202 = by_id["cls:202"]
    assert ev202["matched_logic_themes"] == []

    # Specific theme ("固态电池") matches & inline "公司伟明环保（603568）" strips leading "公司"
    ev203 = by_id["cls:203"]
    assert ev203["matched_logic_themes"] == [{"slug": "solid-battery", "name": "固态电池"}]
    assert ev203["matched_asset_names"] == {"603568.SH": "伟明环保"}
