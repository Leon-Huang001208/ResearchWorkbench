"""Native proposals cannot arm schedules; explicit confirmation is replay-safe."""

from types import SimpleNamespace

import pytest

from app.research_web.automation.drafts import AutomationDrafts
from app.research_web.automation.models import AutomationCreate
from app.research_web.automation.service import AutomationService
from app.research_web.store import Store, StoreError


def setup(tmp_path):
    store = Store(tmp_path)
    service = SimpleNamespace(store=store)
    service.automations = AutomationService(
        store, target_resolver=lambda *args: {"version": args[2], "sha256": "a" * 64}
    )
    sid = store.create("claw", "计划研究")["id"]
    body = AutomationCreate(
        name="每日研究",
        target_kind="skill",
        target_id="company-research",
        target_version=1,
        input_template="研究目标",
        schedule={"kind": "daily", "timezone": "Asia/Shanghai", "hour": 9, "minute": 0},
    )
    return store, AutomationDrafts(service), sid, body


def test_prepare_never_creates_or_enables_and_confirmation_is_idempotent(tmp_path):
    store, drafts, sid, body = setup(tmp_path)
    draft = drafts.prepare(sid, body)
    assert store.data["automations"] == {}
    result = drafts.confirm(sid, draft["id"], AutomationCreate.model_validate(draft["body"]))
    assert result["enabled"] is False
    assert (
        drafts.confirm(sid, draft["id"], AutomationCreate.model_validate(draft["body"]))["id"]
        == result["id"]
    )
    assert len(store.data["automations"]) == 1
    assert drafts.list(sid)["items"][0]["status"] == "confirmed"


def test_cancel_and_cross_session_confirmation_are_rejected(tmp_path):
    store, drafts, sid, body = setup(tmp_path)
    draft = drafts.prepare(sid, body)
    other = store.create("claw", "另一会话")["id"]
    with pytest.raises(StoreError):
        drafts.confirm(other, draft["id"], body)
    drafts.dismiss(sid, draft["id"])
    with pytest.raises(StoreError):
        drafts.confirm(sid, draft["id"], body)
    assert store.data["automations"] == {}


def test_confirmed_draft_never_resurrects_a_deleted_automation(tmp_path):
    store, drafts, sid, body = setup(tmp_path)
    draft = drafts.prepare(sid, body)
    locked = AutomationCreate.model_validate(draft["body"])
    saved = drafts.confirm(sid, draft["id"], locked)
    drafts.research.automations.delete(saved["id"])
    with pytest.raises(StoreError, match="删除"):
        drafts.confirm(sid, draft["id"], locked)
    assert store.data["automations"] == {}


def test_stale_target_fails_and_interrupted_confirmation_does_not_duplicate(tmp_path, monkeypatch):
    store, drafts, sid, body = setup(tmp_path)
    draft = drafts.prepare(sid, body)
    locked = AutomationCreate.model_validate(draft["body"])
    drafts.research.automations.target_resolver = lambda *args: {"version": 1, "sha256": "b" * 64}
    with pytest.raises(StoreError):
        drafts.confirm(sid, draft["id"], locked)
    drafts.research.automations.target_resolver = lambda *args: {"version": 1, "sha256": "a" * 64}
    save = store.save
    counter = 0

    def crash():
        nonlocal counter
        counter += 1
        if counter == 2:
            raise StoreError("confirmation checkpoint failed")
        save()

    monkeypatch.setattr(store, "save", crash)
    with pytest.raises(StoreError):
        drafts.confirm(sid, draft["id"], locked)
    monkeypatch.setattr(store, "save", save)
    reloaded = Store(store.root)
    drafts.research.store = reloaded
    drafts.research.automations.store = reloaded
    recovered = AutomationDrafts(drafts.research)
    result = recovered.confirm(sid, draft["id"], locked)
    assert len(reloaded.data["automations"]) == 1
    assert result["enabled"] is False


# ---------------------------------------------------------------------------
# Wave 5 Track H: Privacy-First Product Analytics & AI-Native Copilot
# ---------------------------------------------------------------------------


def test_local_product_analytics_funnel_zero_results_failed_tools_and_no_pii(tmp_path):
    import sqlite3

    from app.research_web.product_analytics import LocalProductAnalytics

    with LocalProductAnalytics(tmp_path / "analytics") as analytics:
        # Session 1 completes full funnel: search -> view_asset -> run_fingpt -> export_report
        analytics.record_event(
            "search",
            session_id="alice-raw-session-1",
            query="600519.SH alice@example.com",
            result_count=5,
            metadata={"email": "alice@example.com", "phone": "13800138000", "surface": "market"},
            timestamp_utc="2026-12-20T09:00:00Z",
        )
        analytics.record_event(
            "view_asset",
            session_id="alice-raw-session-1",
            timestamp_utc="2026-12-20T09:01:00Z",
        )
        analytics.record_event(
            "run_fingpt",
            session_id="alice-raw-session-1",
            tool_name="stock_kline_query",
            success=True,
            timestamp_utc="2026-12-20T09:02:00Z",
        )
        analytics.record_event(
            "export_report",
            session_id="alice-raw-session-1",
            timestamp_utc="2026-12-20T09:05:00Z",
        )

        # Session 2 drops off after view_asset and logs zero-result queries + failed tools
        analytics.record_event(
            "search",
            session_id="bob-session-2",
            query="未知概念股XYZ",
            result_count=0,
            timestamp_utc="2026-12-20T10:00:00Z",
        )
        analytics.record_event(
            "search",
            session_id="bob-session-2",
            query="  未知概念股xyz  ",
            result_count=0,
            timestamp_utc="2026-12-20T10:00:30Z",
        )
        analytics.record_event(
            "view_asset",
            session_id="bob-session-2",
            timestamp_utc="2026-12-20T10:01:00Z",
        )
        analytics.record_event(
            "tool_call",
            session_id="bob-session-2",
            tool_name="wind_financials",
            success=False,
            error_code="timeout_504",
            timestamp_utc="2026-12-20T10:02:00Z",
        )
        analytics.record_event(
            "tool_call",
            session_id="bob-session-2",
            tool_name="wind_financials",
            success=False,
            error_code="timeout_504",
            timestamp_utc="2026-12-20T10:03:00Z",
        )
        analytics.record_event(
            "tool_call",
            session_id="bob-session-2",
            tool_name="wind_financials",
            success=True,
            timestamp_utc="2026-12-20T10:04:00Z",
        )

        # Session 3 only searches (zero-result query)
        analytics.record_event(
            "search",
            session_id="carol-session-3",
            query="港股红利低波",
            result_count=0,
            timestamp_utc="2026-12-20T11:00:00Z",
        )

        # Session 4 jumps straight to export_report without search -> must not inflate funnel
        analytics.record_event(
            "export_report",
            session_id="direct-export-4",
            timestamp_utc="2026-12-20T12:00:00Z",
        )

        summary = analytics.funnel_summary()
        assert summary["privacy_mode"] == "local_only_no_pii"
        stages = {row["stage"]: row for row in summary["stages"]}
        assert stages["search"]["funnel_sessions"] == 3
        assert stages["view_asset"]["funnel_sessions"] == 2
        assert stages["run_fingpt"]["funnel_sessions"] == 1
        assert stages["export_report"]["funnel_sessions"] == 1
        assert summary["conversion_rates"]["search_to_view_asset"] == round(2 / 3, 6)
        assert summary["conversion_rates"]["view_asset_to_run_fingpt"] == 0.5
        assert summary["conversion_rates"]["run_fingpt_to_export_report"] == 1.0
        assert summary["conversion_rates"]["overall_search_to_export"] == round(1 / 3, 6)

        zero_qs = analytics.top_zero_result_queries(limit=5)
        assert [q["query"] for q in zero_qs] == ["未知概念股xyz", "港股红利低波"]
        assert zero_qs[0]["count"] == 2

        failed = analytics.top_failed_tools(limit=5)
        assert len(failed) == 1
        assert failed[0]["tool_name"] == "wind_financials"
        assert failed[0]["failure_count"] == 2
        assert failed[0]["total_calls"] == 3
        assert failed[0]["top_error_codes"][0]["error_code"] == "timeout_504"

        # Verify ZERO PII persisted in raw SQLite rows
        conn = sqlite3.connect(analytics.db_path)
        raw_dump = "\n".join(str(row) for row in conn.execute("SELECT * FROM product_events"))
        conn.close()
        assert "alice-raw-session-1" not in raw_dump
        assert "alice@example.com" not in raw_dump
        assert "13800138000" not in raw_dump


def test_ai_native_copilot_nl_automation_draft_cn_and_en():
    from app.research_web.ai_native_copilot import parse_nl_automation_draft

    cn_plan = parse_nl_automation_draft("每周五收盘后检查H00922.CSI动量并推送飞书")
    assert cn_plan.schedule_cron == "15 15 * * 5"
    assert cn_plan.schedule_spec["kind"] == "weekly"
    assert cn_plan.schedule_spec["weekday"] == 5
    assert cn_plan.symbols == ["H00922.CSI"]
    assert cn_plan.condition["metric"] == "momentum"
    assert cn_plan.delivery_channel == "feishu"
    assert cn_plan.confidence == 1.0
    assert cn_plan.warnings == []
    assert cn_plan.requires_human_confirmation is True
    assert cn_plan.auto_armed is False

    en_plan = parse_nl_automation_draft(
        "Every Monday at 08:30 check 600519.SH and AAPL.US valuation below 20 and send email"
    )
    assert en_plan.schedule_cron == "30 8 * * 1"
    assert en_plan.symbols == ["600519.SH", "AAPL.US"]
    assert en_plan.condition["metric"] == "valuation"
    assert en_plan.condition["operator"] == "<"
    assert en_plan.condition["threshold"] == 20.0
    assert en_plan.delivery_channel == "email"

    vague_plan = parse_nl_automation_draft("帮我关注一下市场动态")
    assert "no_symbols_detected" in vague_plan.warnings
    assert "delivery_channel_unspecified" in vague_plan.warnings
    assert vague_plan.confidence < 0.5

    with pytest.raises(ValueError):
        parse_nl_automation_draft("   ")


def test_ai_native_copilot_multidoc_matrix_and_research_memory_recall():
    from app.research_web.ai_native_copilot import (
        build_multidoc_comparison_matrix,
        recall_research_memory,
    )

    docs = [
        {
            "doc_id": "filing-2025-q4",
            "title": "2025年报",
            "as_of_date": "2026-03-30",
            "pages": [
                {
                    "page_number": 12,
                    "text": "报告期内，公司实现营业收入：1250.5亿元，同比增长12.4%。",
                },
                {"page_number": 18, "text": "综合毛利率：42.8%，加权平均ROE：21.5%。"},
            ],
        },
        {
            "doc_id": "filing-2026-q3",
            "title": "2026三季报",
            "as_of_date": "2026-10-28",
            "pages": [
                {"page_number": 5, "text": "前三季度营业收入: 980.0亿元，毛利率: 38.2%。"},
            ],
            "extracted_metrics": {
                "roe": {
                    "value": "18.0%",
                    "unit": "%",
                    "page_number": 7,
                    "excerpt": "加权平均ROE为18.0%，同比小幅回落",
                }
            },
        },
    ]
    matrix = build_multidoc_comparison_matrix(
        docs,
        [
            {"name": "revenue", "label": "营业收入", "aliases": ["营业收入"]},
            {"name": "gross_margin", "label": "毛利率", "aliases": ["毛利率"]},
            {"name": "roe", "label": "ROE", "aliases": ["ROE"]},
            {"name": "capex", "label": "资本开支", "aliases": ["资本开支"]},
        ],
    )
    assert matrix["summary"]["document_count"] == 2
    assert matrix["summary"]["metric_count"] == 4
    assert matrix["summary"]["populated_cells"] == 6
    assert matrix["summary"]["missing_cells"] == 2
    assert matrix["summary"]["citation_coverage_ratio"] == 1.0

    rows_by_metric = {r["metric"]: r for r in matrix["rows"]}
    gm_q4 = rows_by_metric["gross_margin"]["cells_by_doc"]["filing-2025-q4"]
    assert gm_q4["numeric_value"] == 42.8
    assert gm_q4["citation"]["doc_id"] == "filing-2025-q4"
    assert gm_q4["citation"]["page_number"] == 18
    assert "42.8%" in gm_q4["citation"]["excerpt"]
    assert rows_by_metric["gross_margin"]["numeric_spread"]["delta"] == round(42.8 - 38.2, 6)
    assert rows_by_metric["capex"]["cells_by_doc"]["filing-2025-q4"]["status"] == "missing"

    # Research memory recall with assumption drift & falsification alerts
    memory_cards = [
        {
            "card_id": "mem-600519-core",
            "symbol": "600519.SH",
            "title": "茅台高端提价与毛利率护城河",
            "thesis": "高端白酒直营占比提升支撑毛利率稳定与高ROE",
            "stance": "bullish",
            "status": "open",
            "assumptions": [{"metric": "roe", "operator": ">=", "threshold": 20.0}],
            "falsification_triggers": [
                {"metric": "gross_margin", "operator": "<", "threshold": 40.0},
                "批价持续跌破关键支撑位",
            ],
            "updated_at": "2026-12-01",
        },
        {
            "card_id": "mem-other-stock",
            "symbol": "300750.SZ",
            "title": "动力电池海外产能扩张",
            "thesis": "欧洲市场市占率提升",
            "stance": "bullish",
            "status": "open",
            "updated_at": "2026-11-15",
        },
    ]
    recalled = recall_research_memory(
        "600519.SH",
        "毛利率变化与批价跌破风险复核",
        memory_cards,
        limit=5,
        current_facts={"roe": 18.0, "gross_margin": 38.2},
    )
    assert recalled["returned_count"] >= 1
    top_card = recalled["recalled_cards"][0]
    assert top_card["card_id"] == "mem-600519-core"
    alert_kinds = {a["kind"] for a in recalled["drift_alerts"]}
    assert "assumption_drift" in alert_kinds
    assert "falsification_triggered" in alert_kinds
    assert "potential_falsification_signal" in alert_kinds
