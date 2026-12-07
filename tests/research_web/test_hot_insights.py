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
