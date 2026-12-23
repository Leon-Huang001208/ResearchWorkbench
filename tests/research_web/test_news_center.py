"""Offline unit tests for the 25-source DataHub-backed News Center aggregator."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

from app.research_web.datahub.external_sources import EXTERNAL_SOURCES
from app.research_web.discovery import news_center
from app.research_web.discovery.news_center import (
    MEDIA_FEED_SPECS,
    _AccountNewsCenter,
    build_events,
    build_snapshot,
    parse_rss_xml,
    registered_media_sources,
)


def test_all_25_media_feeds_resolve_from_registered_datahub_sources():
    specs = registered_media_sources()
    assert len(specs) == 25
    assert len(MEDIA_FEED_SPECS) == 25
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
    assert items[1]["url"] == ""

    assert parse_rss_xml("<!DOCTYPE foo><rss></rss>", "fed") == []


def test_clustering_half_life_heat_and_snapshot_projection():
    now_ms = int(time.time() * 1000)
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

    snap = build_snapshot(raw, {"cls": {"ok": True, "count": 1, "error": ""}}, now_ms=now_ms)
    assert snap["total"] == 2
    assert snap["raw"] == 3
    assert snap["hot"][0]["id"] == top["id"]
    assert "央行与利率" in snap["digest"]
    assert any(w["w"] == "央行" for w in snap["words"])
    assert len(snap["sources"]) == 25


@pytest.mark.asyncio
async def test_sogou_captcha_triggers_circuit_breaker_without_bypass(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "weixin.sogou.com":
            return httpx.Response(200, text="<html><body>请输入验证码 antispider</body></html>")
        return httpx.Response(503, text="offline")

    nc = _AccountNewsCenter(tmp_path / "cache.json", transport=httpx.MockTransport(handler))
    snap = await nc.get_feed(refresh=True)
    assert snap["wx"]["blocked"] is True
    assert "验证码" in snap["wx"]["status"]
    wx_src = next(s for s in snap["sources"] if s["id"] == "wx")
    assert wx_src["ok"] is False
    assert "验证码" in wx_src["error"]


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
