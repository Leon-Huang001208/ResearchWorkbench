"""Unit tests for Hot Insights aggregator and cache fallback."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.research_web.hot_insights import HotInsightsCache, build_hot_insights


def _sample_payload() -> dict:
    return {
        "as_of": "2026-12-07T08:00:00Z",
        "cache_stale": False,
        "reading": [
            {
                "id": "ev-1",
                "title": "头部云厂上调 2027 AI 算力资本开支指引",
                "first_public_at": "2026-12-07T07:00:00Z",
                "impact": "high",
                "last_change": "1.6T 光模块排产延至明年 Q3",
            },
            {
                "id": "ev-2",
                "title": "关税扰动引发海外产能节奏分歧",
                "first_public_at": "2026-12-07T06:00:00Z",
                "impact": "medium",
                "last_change": "关注海外基地爬坡进度",
            },
        ],
        "daily_reading": {
            "items": [
                {
                    "event_id": "ev-1",
                    "quote": "云厂资本开支指引上调 18%",
                    "reason": "直接证伪算力见顶担忧",
                }
            ]
        },
        "challenges": [{"id": "ev-2", "title": "关税扰动", "last_change": "短期情绪波动"}],
        "potential": [
            {"id": "ev-3", "title": "全固态中试线良率突破", "last_change": "设备招标提速"}
        ],
        "trading": [
            {
                "id": "optics",
                "group": "optics",
                "name": "光模块与光互联",
                "status": "验证中",
                "support_level": "高",
                "reason": "1.6T 放量带动单机柜光互联价值量跃升",
                "recent_change": "北美云厂上修明年 CapEx",
                "chain": "云厂上修CapEx→1.6T放量→光模块盈利上修",
                "next_check": "明年 Q1 出货排期与良率",
                "observations": ["泰国三期产能爬坡", "上游 EML 芯片供应"],
                "support_ids": ["ev-1"],
                "counter_ids": ["ev-2"],
                "event_fingerprints": {"ev-1": "a", "ev-2": "b"},
                "activity": {"active": True, "label": "A股走强", "summary": "5日超额 +4.2%"},
                "explanations": [
                    {
                        "explanation": "1.6T 渗透率提速确立业绩锚",
                        "verify": "跟踪 Q1 交付量",
                        "support_ids": ["ev-1"],
                        "counter_ids": [],
                    },
                    {
                        "explanation": "关税与硅光替代节奏存分歧",
                        "verify": "核对海外基地交付占比",
                        "support_ids": [],
                        "counter_ids": ["ev-2"],
                    },
                ],
                "market": {
                    "as_of": "2026-12-07",
                    "benchmark": "000300.SH",
                    "horizons": {
                        "1": {"return_pct": 2.4, "market_excess_pp": 1.8},
                        "5": {"return_pct": 5.6, "market_excess_pp": 4.2},
                    },
                    "members": [
                        {
                            "code": "300308",
                            "name": "中际旭创",
                            "returns": {"1": 3.16, "5": 6.4},
                            "source": "行情快照",
                        }
                    ],
                    "leaders": {"NVDA": "英伟达"},
                    "live_quotes": [
                        {"symbol": "NVDA", "pct": 2.35, "price": 145.2, "currency": "USD"}
                    ],
                },
            }
        ],
    }


def test_build_hot_insights_projects_channels_briefings_and_3col_cluster():
    res = build_hot_insights(_sample_payload())
    assert len(res["clusters"]) == 1
    c = res["clusters"][0]
    assert c["rank"] == "01"
    assert c["name"] == "光模块与光互联"
    assert "大科技" in c["channel_buckets"]
    assert len(c["chain_steps"]) == 3
    assert len(c["beneficiaries"]) == 2
    assert any(b["symbol"] == "300308.SZ" and b["pct_1d"] == 3.16 for b in c["beneficiaries"])
    assert any(b["symbol"] == "NVDA.US" and b["pct_1d"] == 2.35 for b in c["beneficiaries"])
    assert len(c["divergences"]) == 2
    assert {d["kind"] for d in c["divergences"]} == {"support", "counter"}
    assert len(c["milestones"]) >= 3
    assert len(c["related_events"]) == 2
    assert {ev["kind"] for ev in c["related_events"]} == {"支撑", "反证"}
    assert len(res["briefings"]) == 3
    assert res["briefings"][0]["items"][0]["event_id"] == "ev-1"


@pytest.mark.asyncio
async def test_hot_insights_cache_graceful_fallback():
    calls = 0

    async def reader(path, params=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            return _sample_payload()
        raise RuntimeError("upstream_rate_limited")

    research = SimpleNamespace(discovery=SimpleNamespace(reader=reader), datahub=None, ai_news=None)
    cache = HotInsightsCache()
    first = await cache.get(research, refresh=False)
    assert len(first["clusters"]) == 1
    assert first["cache_stale"] is False

    # Cached read hits memory without another reader call
    second = await cache.get(research, refresh=False)
    assert calls == 1
    assert len(second["clusters"]) == 1

    # Failed forced refresh falls back cleanly to last valid cache marked stale
    stale = await cache.get(research, refresh=True)
    assert calls == 2
    assert len(stale["clusters"]) == 1
    assert stale["cache_stale"] is True


def test_trading_stage_and_bidirectional_flash_matching():
    payload = _sample_payload()
    # Add a second low-return catalyst-start theme and a crowded theme
    payload["trading"].append(
        {
            "id": "solid_state",
            "group": "solid_state",
            "name": "全固态电池",
            "support_level": "高",
            "reason": "头部车企中试线良率突破 90%",
            "chain": "全固态电池→硫化物电解质→干法电极设备",
            "activity": {"active": True, "label": "催化启动"},
            "market": {
                "horizons": {
                    "1": {"return_pct": 0.9},
                    "5": {"return_pct": 1.8, "market_excess_pp": 1.2},
                },
                "members": [
                    {"code": "300750", "name": "宁德时代", "returns": {"1": 1.2, "5": 2.0}}
                ],
            },
        }
    )
    quant_map = {
        "通信": {
            "display_name": "通信",
            "crowd_norm": 0.86,
            "is_crowded": 1.0,
            "trend_norm": 0.82,
            "pe": 28.5,
            "prosperity_score": 4.2,
            "latest_date": "2026-12-09",
        },
        "电力设备及新能源": {
            "display_name": "电力设备及新能源",
            "crowd_norm": 0.25,
            "is_crowded": 0.0,
            "trend_norm": 0.65,
            "pe": 21.0,
            "prosperity_score": 3.5,
            "latest_date": "2026-12-09",
        },
    }
    recent_news = [
        {
            "id": "news-cls-1",
            "title": "财联社：全固态电池中试线设备招标提速，宁德时代领衔扩产",
            "description": "硫化物路线进度超预期",
            "published_at": "2026-12-09T14:00:00Z",
            "source_channel": "cls",
            "assets": ["300750.SZ"],
        }
    ]
    res = build_hot_insights(payload, quant_industries=quant_map, recent_news=recent_news)
    by_id = {c["id"]: c for c in res["clusters"]}
    assert by_id["optics"]["trading_stage"]["code"] == "high_divergence"
    assert by_id["optics"]["trading_stage"]["crowding_label"] == "高拥挤"
    assert by_id["solid_state"]["trading_stage"]["code"] == "catalyst_start"
    assert by_id["solid_state"]["trading_stage"]["crowding_label"] == "低拥挤"
    assert by_id["solid_state"]["recent_flash_count"] == 1
    assert by_id["solid_state"]["recent_flashes"][0]["source"] == "财联社电报"

    # Discovery -> Hot matching
    from app.research_web.hot_insights import match_themes_for_news

    matched = match_themes_for_news(recent_news[0], res["clusters"])
    assert len(matched) == 1
    assert matched[0]["id"] == "solid_state"
    assert matched[0]["stage_code"] == "catalyst_start"


@pytest.mark.asyncio
async def test_aihot_remote_client_sse_and_stale_fallback():
    import json

    import httpx

    from app.research_web.aihot_remote import AihotRemoteClient

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        body = json.loads(request.content.decode())
        tool = body["params"]["name"]
        if calls["n"] > 2:
            return httpx.Response(503, text="upstream down")
        if tool == "aihot_get_hot_topics":
            sc = {
                "items": [
                    {
                        "rank": 1,
                        "id": "i1",
                        "storyPublicId": "16dd47d6-f3a4-4a35-8b23-0b879de7295f",
                        "title": "模型新品发布",
                        "source": {"name": "DeepMind Blog"},
                        "sourceCount": 9,
                        "signalCount": 42,
                        "links": {"aihot": "https://aihot.news/items/i1"},
                    }
                ]
            }
        else:
            sc = {
                "report": {
                    "date": "2026-12-09",
                    "lead": {"title": "今日 AI 头条", "leadParagraph": "摘要正文"},
                    "sections": [],
                    "flashes": [],
                }
            }
        sse = f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {'structuredContent': sc}})}\n\n"
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    client = AihotRemoteClient(ttl_seconds=600, transport=httpx.MockTransport(handler))
    summary = await client.summary()
    assert summary["available"] is True
    assert summary["mode"] == "remote_mcp"
    assert summary["daily_date"] == "2026-12-09"
    assert len(summary["hot_topics"]) == 1
    assert summary["stale"] is False

    # Forced refresh hitting 503 falls back cleanly to stale cache
    stale = await client.summary(refresh=True)
    assert stale["available"] is True
    assert stale["stale"] is True
    assert len(stale["hot_topics"]) == 1


@pytest.mark.asyncio
async def test_aihot_summary_keeps_successful_side(monkeypatch):
    from unittest.mock import AsyncMock

    from app.research_web.aihot_remote import AihotRemoteClient, _normalize_hot_topics

    client = AihotRemoteClient()
    topics = _normalize_hot_topics({"items": [{"title": "专题"}]}, "topics-time")
    daily = {"lead": {"title": "日报"}, "retrieved_at": "daily-time", "stale": True}
    monkeypatch.setattr(
        client, "get_hot_topics", AsyncMock(side_effect=[topics, TimeoutError(), {}])
    )
    monkeypatch.setattr(
        client, "get_digest", AsyncMock(side_effect=[TimeoutError(), daily, TimeoutError()])
    )

    topics_only = await client.summary()
    assert topics_only["summary"] == "专题"
    assert topics_only["retrieved_at"] == "topics-time"
    assert topics_only["stale"] is False
    assert topics_only["daily_lead"] == {}

    daily_only = await client.summary()
    assert daily_only["summary"] == "日报"
    assert daily_only["retrieved_at"] == "daily-time"
    assert daily_only["stale"] is True
    assert daily_only["hot_topics"] == []

    empty = await client.summary()
    assert empty["available"] is True
    assert empty["retrieved_at"] is None
    assert empty["stale"] is False


@pytest.mark.asyncio
async def test_aihot_summary_double_failure_prefers_topic_error(monkeypatch):
    from unittest.mock import AsyncMock

    from app.research_web.aihot_remote import AihotRemoteClient, AihotRemoteError

    client = AihotRemoteClient()
    topic_error = AihotRemoteError("topics_failed", "专题失败")
    daily_error = AihotRemoteError("daily_failed", "日报失败")
    monkeypatch.setattr(
        client, "get_hot_topics", AsyncMock(side_effect=[topic_error, TimeoutError()])
    )
    monkeypatch.setattr(client, "get_digest", AsyncMock(side_effect=daily_error))
    with pytest.raises(AihotRemoteError) as raised:
        await client.summary()
    assert raised.value is topic_error
    with pytest.raises(AihotRemoteError) as fallback:
        await client.summary()
    assert fallback.value.code == "aihot_remote_unavailable"


@pytest.mark.asyncio
async def test_theme_enrichment_and_opinions_quiet_hours_graceful():
    from app.research_web.discovery.opinions import DiscoveryOpinionsCache
    from app.research_web.hot_insights import (
        HotThemeEnrichmentCache,
        delete_tracked_theme,
        list_tracked_themes,
        save_tracked_theme,
    )

    class QuietHub:
        async def query_system(self, scope, tool, args, refresh=False):
            raise RuntimeError("quiet_hours")

    class FakeStore:
        def __init__(self) -> None:
            self.data: dict = {}

        def save(self) -> None:
            return None

    research = SimpleNamespace(datahub=QuietHub(), store=FakeStore())
    cluster = build_hot_insights(_sample_payload())["clusters"][0]

    enricher = HotThemeEnrichmentCache()
    enriched = await enricher.enrich(research, cluster)
    assert enriched["zhiqiu_status"]["state"] == "quiet_hours"

    opinions = await DiscoveryOpinionsCache().get(research, clusters=[cluster])
    assert opinions["quiet_hours"] is True
    assert opinions["status"] == "quiet_hours"

    # Tracked themes CRUD + delta
    save_tracked_theme(
        research,
        {
            "theme_id": cluster["id"],
            "name": cluster["name"],
            "baseline_return_5d": 2.0,
            "baseline_doc_count": 1,
        },
    )
    listed = list_tracked_themes(research, [cluster])
    assert len(listed) == 1
    assert listed[0]["delta_return_5d"] == 3.6
    assert listed[0]["delta_doc_count"] >= 1
    assert delete_tracked_theme(research, cluster["id"]) is True
    assert list_tracked_themes(research, [cluster]) == []


def test_build_hot_insights_merges_focuses_logics_and_market_full_universe():
    payload = _sample_payload()
    payload["focuses"] = [
        *payload["trading"],
        {
            "id": "gold",
            "group": "gold",
            "name": "黄金",
            "status": "待验证",
            "support_level": "中",
            "reason": "原因未明：无事件证据",
            "chain": "实际利率下行→央行购金→金价中枢上移",
            "activity": {"active": False, "label": ""},
        },
    ]
    payload["logics"] = [
        {
            "id": "gold",
            "name": "黄金",
            "hypothesis": "美债实际利率与央行购金共振推动黄金定价中枢抬升。",
            "aliases": ["现货黄金", "伦敦金", "金价"],
            "assets": {"600547": "山东黄金"},
            "falsifiers": ["美联储重启加息", "央行停止购金"],
            "indicators": ["10年期美债实际利率", "央行月度增持量"],
        }
    ]
    payload["market"] = [
        {
            "id": "gold",
            "name": "黄金",
            "horizons": {
                "1": {"return_pct": 1.1, "market_excess_pp": 0.9},
                "5": {"return_pct": 4.8, "market_excess_pp": 3.5},
            },
        }
    ]
    res = build_hot_insights(payload)
    assert len(res["clusters"]) == 2
    by_id = {c["id"]: c for c in res["clusters"]}
    assert by_id["optics"]["is_trading_active"] is True
    assert by_id["gold"]["is_trading_active"] is False
    assert "能源与基建" in by_id["gold"]["channel_buckets"]
    assert "美债实际利率" in by_id["gold"]["thesis"]
    assert by_id["gold"]["beneficiaries"][0]["symbol"] == "600547.SH"
    assert any("美联储重启加息" in d["thesis"] for d in by_id["gold"]["divergences"])
    assert any("10年期美债实际利率" in m["event"] for m in by_id["gold"]["milestones"])
    assert by_id["gold"]["trading_stage"]["code"] == "main_trend"


def test_build_hot_insights_cleans_question_hypothesis_long_title_and_english_daily_reading():
    payload = _sample_payload()
    payload["focuses"] = [
        {
            "id": "agri",
            "group": "agri",
            "name": "农业",
            "status": "待验证",
            "support_level": "中",
            "reason": "原因未明：无给定事件ID",
            "chain": "农产品售价、养殖成本与粮食供给共同影响农业盈利，待验证",
            "activity": {"active": False, "label": ""},
        },
        {
            "id": "pharma",
            "group": "pharma",
            "name": "创新药",
            "status": "活跃",
            "support_level": "高",
            "reason": "原因未明：无事件证据",
            "chain": "管线进展/授权交易 → 临床终点与审批准入 → BD付款与销售兑现",
            "activity": {"active": True, "label": "活跃"},
        },
    ]
    payload["logics"] = [
        {
            "id": "agri",
            "name": "农业",
            "hypothesis": "农产品售价、养殖成本与粮食供给如何共同改变盈利？",
        },
        {
            "id": "pharma",
            "name": "创新药",
            "hypothesis": "管线进展和授权交易是否真正提高可兑现资产价值？",
        },
    ]
    payload["reading"].append(
        {
            "id": "ev-en-1",
            "title": "The House's annual defense bill includes three bills restricting exports (Bloomberg)",
            "first_public_at": "2026-12-09T09:00:00Z",
            "impact": "high",
        }
    )
    payload["daily_reading"] = {
        "items": [
            {
                "event_id": "ev-en-1",
                "quote": "The House's annual defense bill includes three bills restricting exports",
                "reason": "美众议院年度国防法案打包三项芯片及设备出口限制，覆盖AI与半导体安全，后续立法执行值得跟踪。",
            }
        ]
    }
    res = build_hot_insights(payload)
    by_id = {c["id"]: c for c in res["clusters"]}
    assert "待验证" not in by_id["agri"]["title"]
    assert len(by_id["agri"]["title"]) <= 22
    assert by_id["pharma"]["thesis"].startswith("核心验证：")
    assert "？" not in by_id["pharma"]["thesis"]
    assert "临床终点与审批准入" in by_id["pharma"]["thesis"]

    daily = next(b for b in res["briefings"] if b["id"] == "daily_reading")
    item = daily["items"][0]
    assert item["kind"] == "Bloomberg"
    assert item["title"].startswith("美众议院年度国防法案")
    assert "…" not in item["title"]
    assert "Bloomberg" not in item["quote"]
    assert "defense bill" in item["quote"]
    assert isinstance(by_id["optics"]["market"]["trend_points"], list)
    assert len(by_id["optics"]["market"]["trend_points"]) == 4


def test_sidebar_daily_reading_matches_themes_bidirectionally():
    payload = _sample_payload()
    payload["reading"].append(
        {
            "id": "ev-optics-daily",
            "title": "800G光模块海外需求持续上修",
            "first_public_at": "2026-12-09T10:00:00Z",
            "impact": "high",
        }
    )
    payload["daily_reading"] = {
        "items": [
            {
                "event_id": "ev-optics-daily",
                "quote": "800G光模块海外需求持续上修",
                "reason": "光模块出货指引环比提升，对中际旭创等光互联龙头盈利形成催化。",
            }
        ]
    }
    res = build_hot_insights(payload)
    daily = next(b for b in res["briefings"] if b["id"] == "daily_reading")
    it = daily["items"][0]
    assert it["quote"] == ""
    assert any(mt["id"] == "optics" for mt in it["matched_themes"])
    optics = next(c for c in res["clusters"] if c["id"] == "optics")
    assert any(ev["id"] == "ev-optics-daily" for ev in optics["related_events"])
