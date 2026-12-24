"""Regression and contract tests for Discovery Institutional Opinions (Zhiqiu)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from test_api import api, isolated_keyring

from app.research_web.discovery import routes as discovery_routes
from app.research_web.discovery.opinions import (
    DiscoveryOpinionsCache,
    _normalize_opinion,
    _shanghai_stamp,
)
from app.research_web.store import Store

__all__ = ["api", "isolated_keyring"]

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _recent_iso(hours_ago: float = 1.0) -> str:
    return (datetime.now(SHANGHAI_TZ) - timedelta(hours=hours_ago)).isoformat()


def _old_iso(days_ago: int) -> str:
    return (datetime.now(SHANGHAI_TZ) - timedelta(days=days_ago)).isoformat()


def test_shanghai_stamp_normalizes_utc_unix_naive_and_date_only():
    # UTC ISO-8601 -> Asia/Shanghai (+08:00)
    assert _shanghai_stamp("2026-11-10T16:00:00+00:00") == "2026-11-11T00:00:00+08:00"
    assert _shanghai_stamp("2026-12-10T01:35:00Z") == "2026-12-10T09:35:00+08:00"
    assert _shanghai_stamp("2026-12-10T09:35:00+08:00") == "2026-12-10T09:35:00+08:00"

    # Unix ms, Unix s, and numeric string
    expected_dt = datetime.fromtimestamp(1796866541, tz=SHANGHAI_TZ).isoformat()
    assert _shanghai_stamp(1796866541000) == expected_dt
    assert _shanghai_stamp(1796866541) == expected_dt
    assert _shanghai_stamp("1796866541000") == expected_dt

    # Naive datetime strings -> assume Asia/Shanghai
    assert _shanghai_stamp("2026-12-09 08:04") == "2026-12-09T08:04:00+08:00"
    assert _shanghai_stamp("2026-12-09 08:04:15") == "2026-12-09T08:04:15+08:00"
    assert _shanghai_stamp("2026-12-09T08:04:15") == "2026-12-09T08:04:15+08:00"

    # Date-only string preserved
    assert _shanghai_stamp("2026-12-10") == "2026-12-10"

    # Invalid inputs fail cleanly to None
    for bad in (None, "", "unknown", True, float("nan"), float("inf"), "not-a-date"):
        assert _shanghai_stamp(bad) is None


def test_normalize_opinion_maps_zhiqiu_schemas_and_gates_detail_id():
    # 1. NEWS (wechat) from normalized Zhiqiu row + raw field fallbacks
    wx = _normalize_opinion(
        {
            "doc_id": "8614409",
            "title": "AI算力需求持续超预期",
            "org": "酒营销",
            "broker": "招商证券",
            "source_tag": "卖方研究",
            "industry": "通信",
            "stock_code": "600519",
            "stock_name": "贵州茅台",
            "tags": ["算力", "光模块", "CPO", "液冷", "多余标签"],
            "published_at": "2026-12-10T01:35:00Z",
            "url": "https://mp.weixin.qq.com/s/sample",
            "sentiment": "1",
        },
        "wechat",
    )
    assert wx is not None
    assert wx["id"] == "8614409"
    assert wx["kind"] == "wechat"
    assert wx["kind_label"] == "投研公众号"
    assert wx["author"] == "酒营销"
    assert wx["broker"] == "招商证券"
    assert wx["source_tag"] == "卖方研究"
    assert wx["industry"] == "通信"
    assert wx["stock_code"] == "600519"
    assert wx["stock_name"] == "贵州茅台"
    assert wx["tags"] == ["算力", "光模块", "CPO", "液冷"]
    assert wx["published_at"] == "2026-12-10T09:35:00+08:00"
    assert wx["url"] == "https://mp.weixin.qq.com/s/sample"
    assert wx["sentiment"] == "1"
    assert "600519.SH" in wx["asset_codes"]
    assert wx["detail_kind"] == "news_detail"
    assert wx["detail_id"] == "8614409"
    assert wx["has_detail"] is True

    # Raw upstream WeChat schema (openName, brokerName, remark, cj_industry, createat)
    wx_raw = _normalize_opinion(
        {
            "id": "991234",
            "title": "储能招标跟踪",
            "openName": "知叨精选",
            "brokerName": "东吴证券",
            "remark": "行业研究及资讯",
            "cj_industry": "电力设备",
            "createat": 1796866541000,
            "url": "javascript:alert(1)",
        },
        "wechat",
    )
    assert wx_raw is not None
    assert wx_raw["author"] == "知叨精选"
    assert wx_raw["broker"] == "东吴证券"
    assert wx_raw["source_tag"] == "行业研究及资讯"
    assert wx_raw["industry"] == "电力设备"
    assert wx_raw["published_at"].endswith("+08:00")
    assert wx_raw["url"] is None
    assert wx_raw["detail_kind"] == "news_detail"
    assert wx_raw["detail_id"] == "991234"
    assert wx_raw["has_detail"] is True

    # 2. ZQMEETING (meeting)
    mt = _normalize_opinion(
        {
            "doc_id": "71933",
            "title": "中际旭创2026年经营交流纪要",
            "hit": "1.6T光模块排产饱满，管理层重申海外扩产节奏。",
            "source_tag": "路演会议",
            "stock_code": "300308",
            "stock_name": "中际旭创",
            "published_at": "2026-12-10 02:47:10",
        },
        "meeting",
    )
    assert mt is not None
    assert mt["kind"] == "meeting"
    assert mt["kind_label"] == "路演与纪要"
    assert "1.6T光模块" in mt["summary"]
    assert mt["author"] == "知丘路演纪要"
    assert mt["published_at"] == "2026-12-10T02:47:10+08:00"
    assert "300308.SZ" in mt["asset_codes"]
    assert mt["detail_kind"] == "meeting_detail"
    assert mt["detail_id"] == "71933"
    assert mt["has_detail"] is True

    # 3. REPORT (report)
    rp = _normalize_opinion(
        {
            "doc_id": "64887046",
            "title": "东吴证券晨会纪要：关注AI算力与电网设备",
            "org": "东吴证券",
            "authors": "陈李",
            "doc_category": "晨会报告",
            "pages": 18,
            "has_pdf": True,
            "attach_obj_id": "43425882",
            "stock_code": "[]",  # legacy bug payload must never leak into output
            "published_at": "2026-12-10T09:21:44+08:00",
        },
        "report",
    )
    assert rp is not None
    assert rp["kind"] == "report"
    assert rp["kind_label"] == "卖方晨会/研报"
    assert rp["author"] == "东吴证券"
    assert rp["source_tag"] == "晨会报告"
    assert rp["pages"] == 18
    assert rp["has_pdf"] is True
    assert rp["attach_obj_id"] == "43425882"
    assert rp["stock_code"] is None
    assert rp["detail_kind"] == "report_detail"
    assert rp["detail_id"] == "64887046"
    assert rp["has_detail"] is True

    # 4. Synthetic fallback ID and invalid raw IDs NEVER expose detail_id/has_detail
    synthetic = _normalize_opinion({"title": "无上游ID的观点条目"}, "wechat")
    assert synthetic is not None
    assert synthetic["id"].startswith("wechat-")
    assert synthetic["detail_kind"] is None
    assert synthetic["detail_id"] is None
    assert synthetic["has_detail"] is False

    bad_id = _normalize_opinion({"doc_id": "bad/id with spaces", "title": "非法ID条目"}, "report")
    assert bad_id is not None
    assert bad_id["detail_kind"] is None
    assert bad_id["detail_id"] is None
    assert bad_id["has_detail"] is False

    # 5. Backward-compatible briefing subtype
    brief = _normalize_opinion({"doc_id": "5601", "title": "机构早报测试"}, "briefing")
    assert brief is not None
    assert brief["kind_label"] == "机构早报/观点"
    assert brief["detail_kind"] is None
    assert brief["has_detail"] is False


@pytest.mark.asyncio
async def test_opinions_cache_sequential_fetch_conditional_focus_and_partial_degradation():
    calls: list[tuple[str, dict]] = []
    in_flight = 0
    max_in_flight = 0

    class SequentialHub:
        async def query_system(self, scope, tool, args, refresh=False):
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            try:
                await asyncio.sleep(0.01)
                calls.append((tool, dict(args)))
                if (
                    tool == "query_external_dataset"
                    and args.get("source") == "zhiqiu_wechat"
                    and args.get("dataset") == "news"
                ):
                    return {
                        "data_success": True,
                        "rows": [
                            {
                                "doc_id": f"wx-{i}",
                                "title": f"公众号深度追踪 {i}",
                                "org": "投研笔记",
                                "published_at": _recent_iso(i),
                            }
                            for i in range(1, 4)  # < 8 triggers focus supplement
                        ],
                    }
                if tool == "query_external_dataset" and args.get("source") == "zhiqiu_transcript":
                    raise RuntimeError("meeting_timeout")  # single-source failure
                if tool == "query_external_dataset" and args.get("source") == "zhiqiu_reports":
                    return {
                        "data_success": True,
                        "rows": [
                            {
                                "doc_id": "rp-1",
                                "title": "中信建投AI算力深度报告",
                                "org": "中信建投",
                                "published_at": _recent_iso(0.5),
                            }
                        ],
                    }
                if tool == "search_wechat_articles" and args.get("view") == "focus":
                    return {
                        "data_success": True,
                        "rows": [
                            {
                                "doc_id": "wx-1",  # duplicate of news row
                                "title": "公众号深度追踪 1",
                                "org": "投研笔记",
                                "published_at": _recent_iso(1),
                            },
                            {
                                "doc_id": "wx-focus-2",
                                "title": "精选投研观点补充",
                                "org": "知叨精选",
                                "published_at": _recent_iso(0.2),
                            },
                        ],
                    }
                raise AssertionError(f"Unexpected tool call: {tool} {args}")
            finally:
                in_flight -= 1

    research = SimpleNamespace(datahub=SequentialHub())
    result = await DiscoveryOpinionsCache().get(research)

    assert max_in_flight == 1, "Zhiqiu calls must execute sequentially without op_lock contention"
    assert [c[0] for c in calls] == [
        "query_external_dataset",
        "query_external_dataset",
        "query_external_dataset",
        "search_wechat_articles",
    ]
    assert calls[0][1] == {
        "source": "zhiqiu_wechat",
        "dataset": "news",
        "arguments_json": {"limit": 24},
    }
    assert calls[1][1] == {
        "source": "zhiqiu_transcript",
        "dataset": "meeting",
        "arguments_json": {"limit": 15},
    }
    assert calls[2][1] == {
        "source": "zhiqiu_reports",
        "dataset": "report",
        "arguments_json": {"limit": 12},
    }
    assert calls[3][1] == {"view": "focus", "limit": 8}
    assert all(tool != "get_intel_feed" for tool, _ in calls)

    assert result["status"] == "ready"
    assert result["stale"] is False
    assert result["retrieved_at"].endswith("+08:00")
    assert result["count"] == len(result["items"]) == 5
    assert result["counts"] == {"all": 5, "wechat": 4, "meeting": 0, "report": 1}

    # When news returns >= 8 rows, focus supplement must NOT be called
    calls.clear()

    class RichNewsHub:
        async def query_system(self, scope, tool, args, refresh=False):
            calls.append((tool, dict(args)))
            if (
                tool == "query_external_dataset"
                and args.get("source") == "zhiqiu_wechat"
                and args.get("dataset") == "news"
            ):
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": f"wx-{i}",
                            "title": f"公众号最新观点 {i}",
                            "org": "卖方研究号",
                            "published_at": _recent_iso(i * 0.2),
                        }
                        for i in range(8)
                    ],
                }
            return {"data_success": True, "rows": []}

    rich_res = await DiscoveryOpinionsCache().get(SimpleNamespace(datahub=RichNewsHub()))
    assert len(calls) == 3
    assert all(c[1].get("view") != "focus" for c in calls)
    assert rich_res["counts"]["wechat"] == 8


@pytest.mark.asyncio
async def test_staleness_filtering_date_only_strings_and_all_stale_fallback():
    today_sh = datetime.now(SHANGHAI_TZ).date().isoformat()

    class MixedAgeHub:
        async def query_system(self, scope, tool, args, refresh=False):
            if (
                tool == "query_external_dataset"
                and args.get("source") == "zhiqiu_wechat"
                and args.get("dataset") == "news"
            ):
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "fresh-date-only",
                            "title": "今日日期字符串条目（不应触发 TypeError）",
                            "org": "知丘研究",
                            "published_at": today_sh,
                        },
                        {
                            "doc_id": "stale-empty-8d",
                            "title": "8天前无摘要旧公众号",
                            "org": "旧号",
                            "published_at": _old_iso(8),
                            "summary": "",
                        },
                        {
                            "doc_id": "stale-summary-16d",
                            "title": "16天前即使有摘要也过期",
                            "org": "旧号",
                            "published_at": _old_iso(16),
                            "summary": "历史观点摘要",
                        },
                        {
                            "doc_id": "stale-viewpoint",
                            "title": "2026-08-12 停更观点",
                            "published_at": "2026-08-12 08:04",
                        },
                        {
                            "doc_id": "stale-morning",
                            "title": "《今日晨会集萃8点档》",
                            "doc_type": "morning",
                            "published_at": _old_iso(5),
                        },
                    ],
                }
            return {"data_success": True, "rows": []}

    fresh_out = await DiscoveryOpinionsCache().get(SimpleNamespace(datahub=MixedAgeHub()))
    assert fresh_out["stale"] is False
    assert [it["id"] for it in fresh_out["items"]] == ["fresh-date-only"]

    # When ALL items are stale, retain up to 10 newest and mark stale=True
    class AllStaleHub:
        async def query_system(self, scope, tool, args, refresh=False):
            if (
                tool == "query_external_dataset"
                and args.get("source") == "zhiqiu_wechat"
                and args.get("dataset") == "news"
            ):
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": f"old-{i}",
                            "title": f"陈旧观点 {i}",
                            "org": "机构号",
                            "published_at": _old_iso(20 + i),
                            "summary": "历史摘要",
                        }
                        for i in range(14)
                    ],
                }
            return {"data_success": True, "rows": []}

    stale_out = await DiscoveryOpinionsCache().get(SimpleNamespace(datahub=AllStaleHub()))
    assert stale_out["stale"] is True
    assert len(stale_out["items"]) == 10
    assert stale_out["items"][0]["id"] == "old-0"


@pytest.mark.asyncio
async def test_disk_snapshot_fallback_skips_morning_and_maps_transcript_and_report(
    tmp_path, monkeypatch
):
    from app.research_web.datahub import BusinessQuery, DataHub
    from app.research_web.datahub.providers import Result

    store = Store(tmp_path)
    hub = DataHub(store)
    sid = "discovery"

    def publish(source, capability, dataset, rows):
        q = BusinessQuery(
            capability=capability,
            source=source,
            parameters={"dataset": dataset},
        )
        return hub.snapshots.publish(
            sid,
            q,
            Result(provider_id=source, status="complete", rows=rows, raw=[b"{}"]),
            request_query=q,
        )

    publish(
        "zhiqiu_reports",
        "search_research",
        "morning",
        [{"doc_id": "m-1", "title": "《今日晨会集萃8点档》", "doc_type": "morning"}],
    )
    publish(
        "zhiqiu_transcript",
        "search_research",
        "meeting",
        [
            {
                "doc_id": "mt-1",
                "title": "半导体设备调研纪要",
                "summary": "订单同比高增",
                "published_at": _recent_iso(1),
            }
        ],
    )
    publish(
        "zhiqiu_reports",
        "search_research",
        "report",
        [
            {
                "doc_id": "rp-1",
                "title": "东吴证券策略晨会",
                "org": "东吴证券",
                "published_at": _recent_iso(2),
            }
        ],
    )
    publish(
        "zhiqiu_wechat",
        "search_news",
        "news",
        [
            {
                "doc_id": "wx-1",
                "title": "公众号快评",
                "org": "行业洞察",
                "published_at": _recent_iso(0.5),
            }
        ],
    )

    async def empty_query_system(scope, tool, args, refresh=False):
        return {"data_success": True, "rows": []}

    monkeypatch.setattr(hub, "query_system", empty_query_system)

    try:
        out = await DiscoveryOpinionsCache().get(SimpleNamespace(datahub=hub))
        assert out["stale"] is True
        kinds = {it["kind"] for it in out["items"]}
        assert kinds == {"wechat", "meeting", "report"}
        assert all("晨会集萃" not in it["title"] for it in out["items"])
    finally:
        await hub.close()


def test_opinions_and_detail_routes_validation_sanitization_and_no_poison_cache(api, monkeypatch):
    client, _native, service = api
    monkeypatch.setattr(discovery_routes, "_OPINIONS_CACHE", DiscoveryOpinionsCache())

    detail_calls: list[tuple[str, dict]] = []
    detail_mode = {"state": "empty"}

    async def fake_query_system(scope, tool, args, refresh=False):
        view = args.get("view")
        if (
            tool == "query_external_dataset"
            and args.get("source") == "zhiqiu_wechat"
            and args.get("dataset") == "news"
        ):
            return {
                "data_success": True,
                "rows": [
                    {
                        "doc_id": "8614409",
                        "title": "光模块渠道跟踪",
                        "org": "通信研究号",
                        "published_at": _recent_iso(1),
                        "url": "https://mp.weixin.qq.com/s/test",
                    }
                ],
            }
        if (
            tool == "query_external_dataset"
            and args.get("source") == "zhiqiu_transcript"
            and args.get("dataset") == "meeting"
        ):
            return {
                "data_success": True,
                "rows": [
                    {
                        "doc_id": "71933",
                        "title": "业绩会路演纪要",
                        "summary": "问答核心结论",
                        "published_at": _recent_iso(2),
                    }
                ],
            }
        if (
            tool == "query_external_dataset"
            and args.get("source") == "zhiqiu_reports"
            and args.get("dataset") == "report"
        ):
            return {
                "data_success": True,
                "rows": [
                    {
                        "doc_id": "64887046",
                        "title": "东吴证券深度研报",
                        "org": "东吴证券",
                        "published_at": _recent_iso(3),
                    }
                ],
            }
        if view in {"news_detail", "meeting_detail", "detail"}:
            detail_calls.append((tool, dict(args)))
            if detail_mode["state"] == "empty":
                return {"data_success": True, "rows": []}
            if detail_mode["state"] == "quiet_hours":
                raise RuntimeError("quiet_hours")
            if detail_mode["state"] == "unavailable":
                return {"data_success": False, "rows": []}
            if view == "news_detail":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "8614409",
                            "title": "光模块渠道跟踪",
                            "org": "通信研究号",
                            "summary": "摘要内容",
                            "content": "第一段正文\n\n第二段正文",
                            "url": "javascript:alert(1)",
                            "published_at": "2026-12-10T01:30:00Z",
                        }
                    ],
                }
            if view == "detail":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "64887046",
                            "title": "高盛中国白酒跟踪",
                            "original_title": "China Spirits Update",
                            "org": "高盛证券",
                            "industry": "食品饮料",
                            "stock_code": "600519",
                            "stock_name": "贵州茅台",
                            "rating": "买入",
                            "has_read_right": True,
                            "has_download_right": True,
                            "published_at": "2026-12-10 09:00",
                            "summary": "渠道去库符合预期",
                            "attach_obj_id": "43425882",
                            "attachments": [
                                {"attach_obj_id": "43425882", "filename": "gs.pdf", "pages": 15}
                            ],
                            "analysts": [{"name": "范益民", "broker": "华创证券"}],
                        }
                    ],
                }
        return {"data_success": True, "rows": []}

    monkeypatch.setattr(service.datahub, "query_system", fake_query_system)

    # 1. List route
    res = client.get("/api/research/discovery/opinions")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "ready"
    assert body["retrieved_at"].endswith("+08:00")
    assert body["counts"] == {"all": 3, "wechat": 1, "meeting": 1, "report": 1}

    # 2. Detail route validation (422)
    assert (
        client.get(
            "/api/research/discovery/opinions/detail",
            params={"kind": "briefing", "id": "8614409"},
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/research/discovery/opinions/detail",
            params={"kind": "wechat", "id": "../secret"},
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/research/discovery/opinions/detail",
            params={"kind": "wechat", "id": "a" * 65},
        ).status_code
        == 422
    )

    # 3. Non-ready statuses must NOT poison _detail_cache
    for transient in ("empty", "quiet_hours", "unavailable"):
        detail_mode["state"] = transient
        r = client.get(
            "/api/research/discovery/opinions/detail",
            params={"kind": "wechat", "id": "8614409"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == transient

    # Because none of empty/quiet_hours/unavailable were cached, the 4th call hits FakeHub again
    detail_mode["state"] = "ready"
    r_ready = client.get(
        "/api/research/discovery/opinions/detail",
        params={"kind": "wechat", "id": "8614409"},
    )
    assert r_ready.status_code == 200
    wx_detail = r_ready.json()
    assert wx_detail["status"] == "ready"
    assert wx_detail["url"] is None  # javascript: sanitized by safe_url
    assert wx_detail["published_at"] == "2026-12-10T09:30:00+08:00"
    assert "第一段正文" in wx_detail["content"]
    assert len(detail_calls) == 4

    # Subsequent call hits _detail_cache without calling FakeHub
    r_cached = client.get(
        "/api/research/discovery/opinions/detail",
        params={"kind": "wechat", "id": "8614409"},
    )
    assert r_cached.status_code == 200
    assert r_cached.json()["content"] == wx_detail["content"]
    assert len(detail_calls) == 4

    # 4. Report detail exposes full metadata fields
    r_rep = client.get(
        "/api/research/discovery/opinions/detail",
        params={"kind": "report", "id": "64887046"},
    )
    assert r_rep.status_code == 200
    rep = r_rep.json()
    assert rep["status"] == "ready"
    assert rep["rating"] == "买入"
    assert rep["has_read_right"] is True
    assert rep["has_download_right"] is True
    assert rep["has_pdf"] is True
    assert rep["attach_obj_id"] == "43425882"
    assert rep["analysts"][0]["name"] == "范益民"
    assert rep["attachments"][0]["filename"] == "gs.pdf"
    assert rep["published_at"] == "2026-12-10T09:00:00+08:00"


@pytest.mark.asyncio
async def test_partial_quiet_hours_does_not_cache_quiet_status_and_recovers_on_next_read():
    cache = DiscoveryOpinionsCache()
    state = {"in_quiet": True}

    class PartialQuietHub:
        async def query_system(self, scope, tool, args, refresh=False):
            if (
                tool == "query_external_dataset"
                and args.get("source") == "zhiqiu_wechat"
                and args.get("dataset") == "news"
            ):
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "wx-q1",
                            "title": "静默临界窗口前返回的公众号文章",
                            "org": "投研研究",
                            "published_at": _recent_iso(0.2),
                        }
                    ],
                }
            if (
                tool == "query_external_dataset"
                and args.get("source") == "zhiqiu_transcript"
                and state["in_quiet"]
            ):
                return {"data_success": False, "error_code": "quiet_hours", "error": "quiet_hours"}
            if tool == "query_external_dataset" and args.get("source") == "zhiqiu_transcript":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "mt-q1",
                            "title": "静默窗口结束后的路演纪要",
                            "summary": "纪要摘要",
                            "published_at": _recent_iso(0.1),
                        }
                    ],
                }
            return {"data_success": True, "rows": []}

    research = SimpleNamespace(datahub=PartialQuietHub())
    first = await cache.get(research)
    assert first["quiet_hours"] is True
    assert first["status"] == "quiet_hours"

    # Once quiet hours end, non-refresh reads must not serve a 15-minute cached quiet_hours status
    state["in_quiet"] = False
    second = await cache.get(research, refresh=False)
    assert second["status"] == "ready"
    assert second["quiet_hours"] is False
    assert any(it["id"] == "mt-q1" for it in second["items"])


def test_normalize_opinion_handles_string_asset_codes_and_bj_hk_us_codes():
    bj = _normalize_opinion(
        {"doc_id": "bj1", "title": "北交所新股追踪", "stock_code": "430047"}, "report"
    )
    assert bj is not None and "430047.BJ" in bj["asset_codes"]

    hk = _normalize_opinion(
        {"doc_id": "hk1", "title": "港股科技追踪", "stock_code": "0700"}, "wechat"
    )
    assert hk is not None and "00700.HK" in hk["asset_codes"]

    str_codes = _normalize_opinion(
        {
            "doc_id": "sc1",
            "title": "字符串 asset_codes 防御",
            "asset_codes": "600519.SH",
        },
        "wechat",
    )
    assert str_codes is not None
    assert str_codes["asset_codes"] == ["600519.SH"]
