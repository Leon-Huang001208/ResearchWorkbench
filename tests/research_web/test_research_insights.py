"""Unit tests for Page 3 Research Insights aggregator and on-demand reader."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.research_web.research_insights import (
    ResearchInsightsService,
    build_research_docs_response,
    normalize_lookup_asset,
)


def test_normalize_lookup_asset_handles_cn_us_and_invalid():
    assert normalize_lookup_asset("600519") == "600519.SH"
    assert normalize_lookup_asset("000858") == "000858.SZ"
    assert normalize_lookup_asset("300750") == "300750.SZ"
    assert normalize_lookup_asset("688981.sh") == "688981.SH"
    assert normalize_lookup_asset("nvda") == "NVDA.US"
    assert normalize_lookup_asset("NVDA.US") == "NVDA.US"
    assert normalize_lookup_asset("  ") == ""
    assert normalize_lookup_asset("光模块产业链") == ""


def test_build_research_docs_response_tags_watchlists_and_ranks_featured():
    reports = [
        {
            "id": "rep:1",
            "doc_type": "卖方研报",
            "tab_key": "report",
            "title": "贵州茅台渠道跟踪深度报告",
            "source": "某券商研究所",
            "stock_code": "",
            "stock_name": "",
            "published_at": "2026-12-07T08:00:00+00:00",
            "pages": 24,
            "is_deep": True,
            "is_watchlist": False,
            "status_label": "已解析",
            "summary": "批价企稳，渠道库存良性。",
            "url": None,
            "detail_kind": "golddata_report",
            "detail_id": "1",
        },
        {
            "id": "rep:2",
            "doc_type": "卖方研报",
            "tab_key": "report",
            "title": "海外算力光模块周报",
            "source": "机构研报归档",
            "stock_code": "",
            "stock_name": "",
            "published_at": "2026-12-07T09:00:00+00:00",
            "pages": 8,
            "is_deep": False,
            "is_watchlist": False,
            "status_label": "原文归档",
            "summary": "800G/1.6T 需求持续验证。",
            "url": None,
            "detail_kind": "golddata_report",
            "detail_id": "2",
        },
    ]
    announcements = [
        {
            "id": "ann:A1",
            "doc_type": "公司公告",
            "tab_key": "announcement",
            "title": "关于2026年中期分红实施公告",
            "source": "东方财富公告 · 分配预案",
            "stock_code": "600519.SH",
            "stock_name": "贵州茅台",
            "published_at": "2026-12-07T10:00:00+00:00",
            "pages": None,
            "is_deep": True,
            "is_watchlist": True,
            "status_label": "官方公告",
            "summary": "官方分红公告。",
            "url": "https://data.eastmoney.com/notices/detail/600519/A1.html",
            "detail_kind": "eastmoney_announcement",
            "detail_id": "A1",
        }
    ]
    out = build_research_docs_response(
        reports=reports,
        announcements=announcements,
        transcripts=[],
        local_docs=[],
        watchlist_pairs=[("600519.SH", "贵州茅台")],
        sources_status=[{"id": "reports", "label": "卖方研报", "status": "ready", "count": 2}],
        knowledge_status={"configured": False, "enabled": False},
        retrieved_at="2026-12-07T12:00:00+00:00",
    )
    assert out["counts"] == {
        "all": 3,
        "holding": 0,
        "watchlist": 2,
        "portfolio": 2,
        "report": 2,
        "announcement": 1,
        "transcript": 0,
        "local": 0,
        "brief": 0,
        "wechat": 0,
        "overseas": 0,
        "quant": 0,
    }
    rep1 = next(x for x in out["items"] if x["id"] == "rep:1")
    assert rep1["is_watchlist"] is True
    assert out["featured"][0]["id"] == "ann:A1"
    assert out["featured"][1]["id"] == "rep:1"


@pytest.mark.asyncio
async def test_research_insights_service_aggregates_and_reads_detail():
    calls: list[tuple[str, str]] = []

    async def fake_reader(path: str, params: dict | None = None):
        calls.append(("reader", path))
        if path == "/report-records":
            return {
                "items": [
                    {
                        "id": "r-100",
                        "title": "NVDA 光模块行业深度",
                        "source": "C:\\raw\\path\\report.pdf",
                        "published_at": "2026-12-07T07:00:00Z",
                        "processing": {"status": "complete", "total": 20},
                        "summary": "NVDA 算力需求推动高速光模块放量。",
                    }
                ]
            }
        if path == "/report-records/r-100":
            return {
                "title": "光模块行业深度",
                "summary": "总结内容",
                "processing": {
                    "sections": [
                        {"title": "一、行业格局", "analysis": {"summary": "头部厂商份额稳固"}}
                    ]
                },
            }
        raise RuntimeError("unexpected path")

    class FakeDataHub:
        async def query_system(self, scope: str, tool: str, args: dict, *, refresh: bool = False):
            calls.append(
                (tool, str(args.get("view") or args.get("dataset") or args.get("asset") or ""))
            )
            if tool == "search_announcements" and args.get("view") == "disclosure_list":
                return {
                    "data_success": True,
                    "dataset_id": "ds-ann-list",
                }
            if tool == "search_announcements" and args.get("view") == "disclosure_body":
                return {
                    "data_success": True,
                    "dataset_id": "ds-ann-body",
                }
            if tool == "get_earnings_transcript":
                return {
                    "data_success": True,
                    "dataset_id": "ds-trn",
                }
            return {"data_success": False}

        def rows(self, scope: str, dataset_id: str, offset: int = 0, limit: int = 20):
            if dataset_id == "ds-ann-list":
                return {
                    "items": [
                        {
                            "art_code": "AN123",
                            "title": "2026年三季度报告",
                            "codes": [{"short_name": "贵州茅台"}],
                            "columns": [{"column_name": "定期报告"}],
                            "display_time": "2026-12-07 08:30:00",
                        }
                    ]
                }
            if dataset_id == "ds-ann-body":
                return {
                    "items": [
                        {
                            "notice_title": "2026年三季度报告",
                            "notice_content": "前三季度营业收入同比增长。",
                        }
                    ]
                }
            if dataset_id == "ds-trn":
                return {
                    "items": [
                        {
                            "title": "NVDA Q3 FY26 Earnings Call",
                            "excerpt": "Blackwell demand remains strong.",
                            "published_at": "2026-12-06T22:00:00Z",
                            "url": "https://example.com/nvda-q3",
                        }
                    ]
                }
            return {"items": []}

    class FakeDossiers:
        def list(self, limit: int = 20):
            return {
                "items": [
                    {
                        "id": "dos-1",
                        "title": "茅台长期跟踪",
                        "revision": 3,
                        "subject": {"kind": "stock", "key": "600519.SH", "label": "贵州茅台"},
                        "updated_at": "2026-12-07T06:00:00Z",
                    }
                ]
            }

        def get(self, did: str):
            return {
                "id": did,
                "title": "茅台长期跟踪",
                "records": [{"kind": "opinion", "title": "渠道稳健", "body": "动销平稳"}],
            }

    research = SimpleNamespace(
        discovery=SimpleNamespace(reader=fake_reader),
        datahub=FakeDataHub(),
        dossiers=FakeDossiers(),
        store=SimpleNamespace(
            data={"watchlists": {"w1": {"items": [{"asset": "600519.SH", "name": "贵州茅台"}]}}}
        ),
        knowledge=SimpleNamespace(status=lambda: {"configured": False, "enabled": False}),
    )

    svc = ResearchInsightsService()
    res = await svc.list_docs(research, asset="NVDA.US")
    assert res["counts"]["report"] == 1
    assert res["counts"]["announcement"] == 1
    assert res["counts"]["transcript"] == 1
    assert res["counts"]["local"] == 1
    assert res["knowledge_status"] == {"configured": False, "enabled": False}
    rep = next(x for x in res["items"] if x["tab_key"] == "report")
    assert rep["source"] == "机构研报归档"

    ann_detail = await svc.read_detail(research, kind="eastmoney_announcement", doc_id="AN123")
    assert ann_detail["status"] == "ready"
    assert "营业收入" in ann_detail["body"]

    # Second read hits memory cache without extra DataHub call
    calls_before = len(calls)
    ann_detail_cached = await svc.read_detail(
        research, kind="eastmoney_announcement", doc_id="AN123"
    )
    assert ann_detail_cached["body"] == ann_detail["body"]
    assert len(calls) == calls_before

    rep_detail = await svc.read_detail(research, kind="golddata_report", doc_id="r-100")
    assert rep_detail["status"] == "ready"
    assert rep_detail["sections"][0]["title"] == "一、行业格局"

    loc_detail = await svc.read_detail(research, kind="local_dossier", doc_id="dos-1")
    assert loc_detail["status"] == "ready"
    assert "渠道稳健" in loc_detail["sections"][0]["title"]


@pytest.mark.asyncio
async def test_zhiqiu_report_and_meeting_detail_pass_contract_args():
    recorded: list[tuple[str, dict]] = []

    class FakeZhiqiuHub:
        async def query_system(self, scope: str, tool: str, args: dict, *, refresh: bool = False):
            recorded.append((tool, dict(args)))
            if tool == "read_research_report":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "title": "加息落地，利率中枢再度上修",
                            "attachments": [
                                {
                                    "filename": "report.pdf",
                                    "url": "https://example.com/report.pdf",
                                    "size_bytes": 102400,
                                }
                            ],
                        }
                    ],
                }
            if tool == "get_earnings_transcript":
                return {
                    "data_success": True,
                    "rows": [
                        {
                            "title": "有色金属行业年度策略电话会",
                            "content": "会议核心纪要正文",
                            "qa": "**问题1：**行业估值水平？",
                        }
                    ],
                }
            return {"data_success": False}

    research = SimpleNamespace(datahub=FakeZhiqiuHub())
    svc = ResearchInsightsService()

    rep = await svc.read_detail(research, kind="zhiqiu_report", doc_id="rep-42")
    assert rep["status"] == "ready"
    assert rep["attachments"][0]["filename"] == "report.pdf"
    assert rep["pdf_url"] == "https://example.com/report.pdf"

    mtg = await svc.read_detail(research, kind="zhiqiu_meeting", doc_id="mtg-99")
    assert mtg["status"] == "ready"
    assert "会议核心纪要正文" in mtg["body"]
    assert mtg["sections"][0]["title"] == "问答记录"

    assert recorded == [
        ("read_research_report", {"source": "zhiqiu", "view": "detail", "report_id": "rep-42"}),
        (
            "get_earnings_transcript",
            {"source": "zhiqiu", "view": "meeting_detail", "report_id": "mtg-99"},
        ),
    ]
