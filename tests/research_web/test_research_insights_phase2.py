"""Phase 2 offline tests for opinions.py contract fix and research_insights.py upgrades."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.research_web import research_insights
from app.research_web.datahub.task_contracts import business_query
from app.research_web.discovery.opinions import DiscoveryOpinionsCache
from app.research_web.research_insights import (
    ResearchInsightsService,
    build_research_docs_response,
    normalize_lookup_asset,
)

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
_TEST_REQ_ID = "00000000-0000-4000-8000-000000000042"


def _recent_iso(hours_ago: float = 1.0) -> str:
    return (datetime.now(SHANGHAI_TZ) - timedelta(hours=hours_ago)).isoformat()


def _assert_valid_contract_call(tool: str, args: dict) -> None:
    """Validate every DataHub tool invocation against the real task_contracts Pydantic schemas."""
    _req_id, query = business_query(tool, {"request_id": _TEST_REQ_ID, **args})
    assert query.capability
    assert query.source


@pytest.mark.asyncio
async def test_opinions_all_calls_pass_real_task_contracts_validation():
    validated_calls: list[tuple[str, dict]] = []

    class ContractValidatingHub:
        async def query_system(self, scope: str, tool: str, args: dict, *, refresh: bool = False):
            _assert_valid_contract_call(tool, args)
            validated_calls.append((tool, dict(args)))
            if tool == "query_external_dataset" and args.get("source") == "zhiqiu_wechat":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "8614409",
                            "title": "投研公众号：算力景气度追踪",
                            "org": "通信深研",
                            "published_at": _recent_iso(0.5),
                        }
                    ],
                }
            if tool == "query_external_dataset" and args.get("source") == "zhiqiu_transcript":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "71933",
                            "title": "头部光模块电话会纪要",
                            "summary": "1.6T 订单饱满",
                            "published_at": _recent_iso(1.0),
                        }
                    ],
                }
            if tool == "query_external_dataset" and args.get("source") == "zhiqiu_reports":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "64887046",
                            "title": "卖方深度研报：电网设备出海",
                            "org": "中信证券",
                            "published_at": _recent_iso(1.5),
                        }
                    ],
                }
            if tool == "search_wechat_articles" and args.get("view") == "focus":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "8614410",
                            "title": "每日精选观点：高股息配置",
                            "org": "知丘精选",
                            "published_at": _recent_iso(0.3),
                        }
                    ],
                }
            if tool == "search_wechat_articles" and args.get("view") == "news_detail":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "8614409",
                            "title": "投研公众号：算力景气度追踪",
                            "content": "完整公众号正文内容。",
                            "published_at": _recent_iso(0.5),
                        }
                    ],
                }
            return {"data_success": True, "rows": []}

    cache = DiscoveryOpinionsCache()
    research = SimpleNamespace(datahub=ContractValidatingHub())
    out = await cache.get(research, refresh=True)
    assert out["status"] == "ready"
    assert out["counts"] == {"all": 4, "wechat": 2, "meeting": 1, "report": 1}

    detail = await cache.get_detail(research, kind="wechat", doc_id="8614409")
    assert detail["status"] == "ready"
    assert "完整公众号正文内容" in detail["content"]
    assert len(validated_calls) == 5


@pytest.mark.asyncio
async def test_research_insights_phase2_wechat_holdings_and_contract_validation(monkeypatch):
    validated_calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        research_insights,
        "_load_active_holdings",
        lambda: [
            {"symbol": "600519.SH", "name": "贵州茅台"},
            {"symbol": "00700.HK", "name": "腾讯控股"},
        ],
    )

    async def fake_reader(path: str, params: dict | None = None):
        return {"items": []}

    class ContractValidatingResearchHub:
        async def query_system(self, scope: str, tool: str, args: dict, *, refresh: bool = False):
            _assert_valid_contract_call(tool, args)
            validated_calls.append((tool, dict(args)))
            if tool == "query_external_dataset" and args.get("source") == "zhiqiu_wechat":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "880011",
                            "title": "贵州茅台春季渠道调研随笔",
                            "org": "消费洞察号",
                            "broker": "招商证券",
                            "industry": "食品饮料",
                            "stock_code": "600519",
                            "stock_name": "贵州茅台",
                            "summary": "渠道库存去化良性，批价稳健。",
                            "published_at": _recent_iso(2.0),
                            "url": "https://mp.weixin.qq.com/s/maotai",
                        },
                        {
                            "doc_id": "880012",
                            "title": "非持仓医药行业周报随笔",
                            "org": "医药前瞻",
                            "summary": "创新药出海加速。",
                            "published_at": _recent_iso(0.5),
                        },
                    ],
                }
            if tool == "search_wechat_articles" and args.get("view") == "focus":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "880013",
                            "title": "腾讯控股混元大模型跟踪",
                            "org": "港股科技号",
                            "stock_code": "700.HK",
                            "stock_name": "腾讯控股",
                            "summary": "港股核心持仓跟踪。",
                            "published_at": _recent_iso(0.4),
                        }
                    ],
                }
            if tool == "search_wechat_articles" and args.get("view") == "news_detail":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "880011",
                            "title": "贵州茅台春季渠道调研随笔",
                            "org": "消费洞察号",
                            "content": "一、渠道批价表现稳健。\n二、直营占比持续提升。",
                            "published_at": _recent_iso(2.0),
                            "url": "https://mp.weixin.qq.com/s/maotai",
                        }
                    ],
                }
            if tool == "query_external_dataset" and args.get("source") == "zhiqiu_reports":
                if args.get("dataset") == "report":
                    return {
                        "data_success": True,
                        "rows": [
                            {
                                "doc_id": "99001",
                                "title": "宁德时代海外产能深度研报",
                                "org": "中信建投",
                                "stock_code": "300750.SZ",
                                "stock_name": "宁德时代",
                                "summary": "自选股深度研报。",
                                "published_at": _recent_iso(0.2),
                            }
                        ],
                    }
                if args.get("dataset") == "comment":
                    return {
                        "data_success": True,
                        "rows": [
                            {
                                "doc_id": "cm-1",
                                "title": "盘前点评：关注内需消费修复",
                                "org": "华泰证券",
                                "summary": "点评摘要。",
                                "published_at": _recent_iso(0.6),
                            }
                        ],
                    }
            if tool == "get_intel_feed" and args.get("feed") == "zhiqiu_morning":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "morn-1",
                            "title": "每日晨会集萃",
                            "published_at": _recent_iso(1.0),
                        }
                    ],
                }
            if tool == "query_external_dataset" and args.get("source") == "zhiqiu_transcript":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "doc_id": "mt-55",
                            "title": "白酒行业电话会纪要",
                            "summary": "行业交流纪要。",
                            "published_at": _recent_iso(3.0),
                        }
                    ],
                }
            return {"data_success": False, "rows": []}

    research = SimpleNamespace(
        discovery=SimpleNamespace(reader=fake_reader),
        datahub=ContractValidatingResearchHub(),
        dossiers=SimpleNamespace(list=lambda limit=20: {"items": []}),
        store=SimpleNamespace(
            data={
                "watchlists": {
                    "wl1": {
                        "items": [
                            {"asset": "300750.SZ", "name": "宁德时代"},
                        ]
                    }
                }
            }
        ),
        knowledge=SimpleNamespace(status=lambda: {"configured": False, "enabled": False}),
    )

    svc = ResearchInsightsService()

    # 1. Default tab="all" returns wechat, reports, briefs (morning/comment), transcripts & holding tags
    res_all = await svc.list_docs(research, tab="all")
    assert res_all["counts"]["wechat"] == 2
    assert res_all["counts"]["report"] == 1
    assert res_all["counts"]["brief"] == 2
    assert res_all["counts"]["holding"] == 1
    assert res_all["counts"]["watchlist"] == 1
    assert res_all["counts"]["portfolio"] == 2
    assert res_all["holding_assets"] == [
        {"asset": "600519.SH", "name": "贵州茅台"},
        {"asset": "00700.HK", "name": "腾讯控股"},
    ]
    assert all(isinstance(doc["is_holding"], bool) for doc in res_all["items"])
    morn_doc = next(d for d in res_all["items"] if d["id"] == "zqmorn:morn-1")
    assert morn_doc["tab_key"] == "brief"
    assert morn_doc["sub_type"] == "morning"
    wx_doc = next(d for d in res_all["items"] if d["id"] == "zqwx:880011")
    assert wx_doc["tab_key"] == "wechat"
    assert wx_doc["detail_kind"] == "wechat"
    assert wx_doc["detail_id"] == "880011"
    assert wx_doc["is_holding"] is True

    # 2. tab="wechat" includes focus supplement & HK stock normalization
    res_wx = await svc.list_docs(research, tab="wechat")
    wx_ids = {d["id"] for d in res_wx["items"] if d["tab_key"] == "wechat"}
    assert {"zqwx:880011", "zqwx:880012", "zqwx:880013"} <= wx_ids
    hk_doc = next(d for d in res_wx["items"] if d["id"] == "zqwx:880013")
    assert hk_doc["stock_code"] == "00700.HK"
    assert hk_doc["is_holding"] is True

    # 3. tab="watchlist" pins is_holding docs ABOVE newer watchlist-only docs
    res_wl = await svc.list_docs(research, tab="watchlist")
    portfolio_items = [d for d in res_wl["items"] if d["is_holding"] or d["is_watchlist"]]
    assert portfolio_items[0]["id"] == "zqwx:880011"
    assert portfolio_items[0]["is_holding"] is True
    assert portfolio_items[1]["id"] == "zqrep:99001"
    assert portfolio_items[1]["is_holding"] is False
    assert portfolio_items[1]["is_watchlist"] is True

    # 4. read_detail(kind="wechat") fetches full article body & caches
    wx_detail = await svc.read_detail(research, kind="wechat", doc_id="880011")
    assert wx_detail["status"] == "ready"
    assert "渠道批价表现稳健" in wx_detail["body"]
    assert wx_detail["author"] == "消费洞察号"
    assert wx_detail["url"] == "https://mp.weixin.qq.com/s/maotai"

    # Invalid wechat detail id fails cleanly without hitting DataHub
    bad_detail = await svc.read_detail(research, kind="wechat", doc_id="../bad/id")
    assert bad_detail["status"] == "empty"

    # 5. negative_only=True without query/asset still passes task_contracts via query_external_dataset
    res_neg = await svc.list_docs(research, negative_only=True)
    assert res_neg["counts"]["all"] >= 0
    assert len(validated_calls) >= 10


def test_holding_priority_sorting_hk_normalization_and_generic_name_guard():
    assert normalize_lookup_asset("700.HK") == "00700.HK"
    assert normalize_lookup_asset("00700.hk") == "00700.HK"

    docs = [
        {
            "id": "rep:wl-newer",
            "doc_type": "卖方研报",
            "tab_key": "report",
            "title": "宁德时代最新点评",
            "source": "券商A",
            "stock_code": "300750.SZ",
            "stock_name": "宁德时代",
            "published_at": "2026-12-24T10:00:00+08:00",
            "is_deep": True,
            "is_watchlist": False,
            "summary": "自选股更新",
            "detail_kind": "inline",
            "detail_id": "rep:wl-newer",
        },
        {
            "id": "rep:hold-older",
            "doc_type": "卖方研报",
            "tab_key": "report",
            "title": "贵州茅台跟踪报告",
            "source": "券商B",
            "stock_code": "600519.SH",
            "stock_name": "贵州茅台",
            "published_at": "2026-12-23T08:00:00+08:00",
            "is_deep": False,
            "is_watchlist": False,
            "summary": "持仓股跟踪",
            "detail_kind": "inline",
            "detail_id": "rep:hold-older",
        },
        {
            "id": "rep:generic-false-positive",
            "doc_type": "卖方研报",
            "tab_key": "report",
            "title": "中国市场与行业发展趋势报告",
            "source": "券商C",
            "stock_code": "",
            "stock_name": "",
            "published_at": "2026-12-24T11:00:00+08:00",
            "is_deep": False,
            "is_watchlist": False,
            "summary": "宏观经济展望",
            "detail_kind": "inline",
            "detail_id": "rep:generic-false-positive",
        },
    ]

    out = build_research_docs_response(
        reports=docs,
        announcements=[],
        transcripts=[],
        local_docs=[],
        watchlist_pairs=[("300750.SZ", "宁德时代")],
        holdings=[
            {"symbol": "600519.SH", "name": "贵州茅台"},
            {"symbol": "600000.SH", "name": "中国"},  # generic 2-char name must not false-match
        ],
        active_tab="portfolio",
        sources_status=[],
        knowledge_status={"configured": False, "enabled": False},
    )

    assert out["counts"]["holding"] == 1
    assert out["counts"]["watchlist"] == 1
    assert out["counts"]["portfolio"] == 2
    assert out["items"][0]["id"] == "rep:hold-older"
    assert out["items"][0]["is_holding"] is True
    assert out["featured"][0]["id"] == "rep:hold-older"
    generic = next(d for d in out["items"] if d["id"] == "rep:generic-false-positive")
    assert generic["is_holding"] is False


def test_featured_diversity_caps_freshness_and_fair_same_day_sorting():
    # Build 6 announcements for one holding stock (including stale >30d filings) + fresh reports,
    # transcript, and same-day HH:mm WeChat articles.
    announcements = [
        {
            "id": f"ann:mt-fresh-{i}",
            "doc_type": "公司公告",
            "tab_key": "announcement",
            "title": f"贵州茅台近期公告 {i}",
            "source": "东方财富公告",
            "stock_code": "600519.SH",
            "stock_name": "贵州茅台",
            "published_at": f"2026-12-2{4 - i}T09:00:00+08:00",
            "is_deep": True,
            "is_watchlist": True,
            "summary": "持仓近期公告",
            "detail_kind": "inline",
            "detail_id": f"ann:mt-fresh-{i}",
        }
        for i in range(4)
    ] + [
        {
            "id": "ann:mt-stale-q2",
            "doc_type": "公司公告",
            "tab_key": "announcement",
            "title": "贵州茅台2026年半年度报告",
            "source": "东方财富公告",
            "stock_code": "600519.SH",
            "stock_name": "贵州茅台",
            "published_at": "2026-08-20T09:00:00+08:00",
            "is_deep": True,
            "is_watchlist": True,
            "summary": "历史中报",
            "detail_kind": "inline",
            "detail_id": "ann:mt-stale-q2",
        },
        {
            "id": "ann:other-fresh",
            "doc_type": "公司公告",
            "tab_key": "announcement",
            "title": "紫金矿业海外矿山投产公告",
            "source": "东方财富公告",
            "stock_code": "601899.SH",
            "stock_name": "紫金矿业",
            "published_at": "2026-12-24",
            "is_deep": True,
            "is_watchlist": False,
            "summary": "其他公司公告",
            "detail_kind": "inline",
            "detail_id": "ann:other-fresh",
        },
    ]

    reports = [
        {
            "id": "rep:today-date-only-1",
            "doc_type": "卖方研报",
            "tab_key": "report",
            "title": "AI算力产业链深度跟踪报告",
            "source": "中信证券",
            "stock_code": "300308.SZ",
            "stock_name": "中际旭创",
            "published_at": "2026-12-24",  # date-only (no HH:MM:SS)
            "is_deep": True,
            "is_watchlist": False,
            "summary": "光模块需求超预期",
            "detail_kind": "inline",
            "detail_id": "rep:today-date-only-1",
        },
        {
            "id": "rep:today-date-only-2",
            "doc_type": "卖方研报",
            "tab_key": "report",
            "title": "电网设备出海年度策略",
            "source": "华泰证券",
            "stock_code": "600406.SH",
            "stock_name": "国电南瑞",
            "published_at": "2026-12-24",
            "is_deep": True,
            "is_watchlist": False,
            "summary": "海外变压器需求强劲",
            "detail_kind": "inline",
            "detail_id": "rep:today-date-only-2",
        },
    ]

    transcripts = [
        {
            "id": "trn:today-1",
            "doc_type": "业绩纪要",
            "tab_key": "transcript",
            "title": "宁德时代年度交流会纪要",
            "source": "机构路演",
            "stock_code": "300750.SZ",
            "stock_name": "宁德时代",
            "published_at": "2026-12-24",
            "is_deep": True,
            "is_watchlist": False,
            "summary": "储能排产指引上调",
            "detail_kind": "inline",
            "detail_id": "trn:today-1",
        }
    ]

    wechat = [
        {
            "id": f"zqwx:today-{i}",
            "doc_type": "投研公众号",
            "tab_key": "wechat",
            "title": f"投研公众号午间随笔 {i}",
            "source": "策略观察号",
            "stock_code": "",
            "stock_name": "",
            "published_at": f"2026-12-24T18:{40 - i:02d}:00+08:00",
            "is_deep": False,
            "is_watchlist": False,
            "summary": "盘面随笔",
            "detail_kind": "inline",
            "detail_id": f"zqwx:today-{i}",
        }
        for i in range(6)
    ]

    out = build_research_docs_response(
        reports=reports,
        announcements=announcements,
        transcripts=transcripts,
        wechat=wechat,
        local_docs=[],
        watchlist_pairs=[("300750.SZ", "宁德时代")],
        holdings=[{"symbol": "600519.SH", "name": "贵州茅台"}],
        active_tab="all",
        sources_status=[],
        knowledge_status={"configured": False, "enabled": False},
        retrieved_at="2026-12-24T19:00:00+08:00",
    )

    # 1. Featured diversity caps: <= 2 per stock_code, <= 2 announcements, stale >30d excluded by fresh docs
    featured = out["featured"]
    assert len(featured) == 6
    per_stock: dict[str, int] = {}
    for doc in featured:
        code = doc.get("stock_code") or ""
        if code:
            per_stock[code] = per_stock.get(code, 0) + 1
    assert max(per_stock.values()) <= 2
    assert sum(1 for doc in featured if doc["tab_key"] == "announcement") <= 2
    assert all(doc["id"] != "ann:mt-stale-q2" for doc in featured)
    featured_tabs = {doc["tab_key"] for doc in featured}
    assert {"announcement", "report", "transcript"} <= featured_tabs

    # 2. Fair same-day sorting in "all": date-only 2026-12-24 sell-side reports MUST rank above
    #    same-day 18:40 WeChat articles instead of being buried at the bottom!
    item_ids = [doc["id"] for doc in out["items"]]
    rep_pos = item_ids.index("rep:today-date-only-1")
    first_wx_pos = item_ids.index("zqwx:today-0")
    assert rep_pos < first_wx_pos

    # 3. Freshness check even when only stale holding vs fresh non-holding compete for featured
    stale_only = build_research_docs_response(
        reports=[reports[0]],
        announcements=[announcements[4]],  # ann:mt-stale-q2 (holding, 126 days old)
        transcripts=[],
        local_docs=[],
        watchlist_pairs=[],
        holdings=[{"symbol": "600519.SH", "name": "贵州茅台"}],
        active_tab="all",
        sources_status=[],
        knowledge_status={"configured": False, "enabled": False},
        retrieved_at="2026-12-24T19:00:00+08:00",
    )
    assert stale_only["featured"][0]["id"] == "rep:today-date-only-1"
