"""End-to-end tests for Wave 6 live platform routes, main.py thinning, and telemetry collector."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.research_web.main as main_mod
from app.research_web.domain_events import KNOWN_DOMAIN_EVENTS
from app.research_web.llm_privacy_guard import LlmPrivacyGuard
from app.research_web.main import create_app
from app.research_web.task_backpressure import BackpressureRejectedError
from app.research_web.wave6_platform_routes import backpressure_503_response


def _build_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[TestClient, object]:
    monkeypatch.setenv("RESEARCH_DATA_HOME", str(tmp_path))
    app = create_app()
    client = TestClient(app)
    return client, app


def _business_dates(start: date, count: int) -> list[str]:
    out: list[str] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# 1. FinOps: semantic cache + model tier router + budget guardrail
# ---------------------------------------------------------------------------


def test_finops_route_cache_budget_and_summary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, _app = _build_client(monkeypatch, tmp_path)

    # Fast tier classification + cache miss -> populate cache
    r1 = client.post(
        "/api/research/platform/finops/route",
        json={
            "task_kind": "classification",
            "context_chars": 400,
            "expected_completion_tokens": 200,
            "workspace_id": "ws-finops",
            "symbol": "600519.SH",
            "prompt": "Classify sentiment for 600519.SH earnings",
            "cache_value": {"sentiment": "positive"},
            "record_usage": True,
        },
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["decision"]["selected_tier"] == "fast"
    assert body1["decision"]["estimated_savings_usd"] > 0
    assert body1["cache"]["checked"] is True
    assert body1["cache"]["hit"] is False
    assert body1["cache"]["stored"] is True
    assert body1["usage_recorded"]["ledger_recorded"] is True

    # Identical semantic prompt (different whitespace) hits cache and saves USD
    r2 = client.post(
        "/api/research/platform/finops/route",
        json={
            "task_kind": "classification",
            "context_chars": 400,
            "expected_completion_tokens": 200,
            "workspace_id": "ws-finops",
            "symbol": "600519.SH",
            "prompt": "  Classify   sentiment for   600519.SH earnings ",
            "record_usage": True,
        },
    )
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["cache"]["hit"] is True
    assert body2["cache"]["value"] == {"sentiment": "positive"}
    assert body2["cache"]["estimated_usd_saved"] > 0
    assert body2["usage_recorded"]["cache_hit"] is True
    assert body2["usage_recorded"]["charged_usd"] == 0.0

    # Budget guardrail downgrades flagship task ($0.06) -> standard ($0.00988) at $0.01 cap
    r3 = client.post(
        "/api/research/platform/finops/route",
        json={
            "task_kind": "deep_research",
            "context_tokens": 10000,
            "expected_completion_tokens": 2000,
            "workspace_id": "ws-tight",
            "workspace_budget_usd": 0.01,
        },
    )
    assert r3.status_code == 200
    body3 = r3.json()
    assert body3["decision"]["classified_tier"] == "flagship"
    assert body3["decision"]["budget_downgraded"] is True
    assert body3["decision"]["selected_tier"] == "standard"
    assert body3["decision"]["budget_allowed"] is True

    # Tighter $0.005 cap downgrades flagship -> fast ($0.0027)
    r3b = client.post(
        "/api/research/platform/finops/route",
        json={
            "task_kind": "deep_research",
            "context_tokens": 10000,
            "expected_completion_tokens": 2000,
            "workspace_id": "ws-tighter",
            "workspace_budget_usd": 0.005,
        },
    )
    assert r3b.status_code == 200
    body3b = r3b.json()
    assert body3b["decision"]["classified_tier"] == "flagship"
    assert body3b["decision"]["budget_downgraded"] is True
    assert body3b["decision"]["selected_tier"] == "fast"
    assert body3b["decision"]["budget_allowed"] is True

    # Summary reflects semantic cache hits, ledger totals, tiers, and budget guardrail
    summary = client.get("/api/research/platform/finops/summary?workspace_id=ws-finops")
    assert summary.status_code == 200
    s_data = summary.json()
    assert s_data["semantic_cache"]["cache_hits"] == 1
    assert s_data["semantic_cache"]["cache_misses"] == 1
    assert s_data["semantic_cache"]["estimated_usd_saved"] > 0
    assert s_data["ledger"]["workspace_id"] == "ws-finops"
    assert s_data["ledger"]["calls"] == 1
    assert set(s_data["tiers"].keys()) == {"fast", "standard", "flagship"}
    assert s_data["budget_guardrail"]["workspace_id"] == "ws-finops"


# ---------------------------------------------------------------------------
# 2. Local Product Analytics: zero-PII local SQLite funnel
# ---------------------------------------------------------------------------


def test_product_analytics_zero_pii_event_and_funnel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    client, _app = _build_client(monkeypatch, tmp_path)

    # Record a full funnel journey with sensitive PII that must be stripped/redacted
    for stage, extra in (
        (
            "search",
            {
                "query": "Contact alice@example.com 13800138000 sk-secret1234567890",
                "result_count": 3,
                "metadata": {
                    "email": "alice@example.com",
                    "phone": "13800138000",
                    "token": "sk-secret1234567890",
                    "surface": "command_palette",
                },
            },
        ),
        ("view_asset", {"metadata": {"symbol": "600519.SH"}}),
        ("run_fingpt", {"tool_name": "get_stock_financials", "success": True, "duration_ms": 85.2}),
        ("export_report", {"metadata": {"format": "pdf"}}),
    ):
        resp = client.post(
            "/api/research/platform/analytics/event",
            json={"stage": stage, "session_id": "raw-user-session-42", **extra},
        )
        assert resp.status_code == 200
        ev = resp.json()["event"]
        assert ev["anon_session"].startswith("anon:")
        assert "raw-user-session-42" not in ev["anon_session"]
        if stage == "search":
            assert "alice@example.com" not in (ev["query"] or "")
            assert "13800138000" not in (ev["query"] or "")
            assert "sk-secret1234567890" not in (ev["query"] or "")
            assert "email" not in ev["metadata"]
            assert "phone" not in ev["metadata"]
            assert "token" not in ev["metadata"]
            assert ev["metadata"]["surface"] == "command_palette"

    # Record a second session with zero-result search and a failing tool
    assert (
        client.post(
            "/api/research/platform/analytics/event",
            json={
                "stage": "search",
                "session_id": "sess-2",
                "query": "obscure_factor_xyz",
                "result_count": 0,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/research/platform/analytics/event",
            json={
                "stage": "run_fingpt",
                "session_id": "sess-2",
                "tool_name": "get_bond_market_data",
                "success": False,
                "error_code": "provider_timeout",
            },
        ).status_code
        == 200
    )

    funnel_resp = client.get("/api/research/platform/analytics/funnel?limit=5")
    assert funnel_resp.status_code == 200
    funnel = funnel_resp.json()
    assert funnel["privacy_mode"] == "local_only_no_pii"
    assert funnel["total_events"] == 6
    assert funnel["conversion_rates"]["overall_search_to_export"] == pytest.approx(0.5)
    assert funnel["top_zero_result_queries"][0]["query"] == "obscure_factor_xyz"
    assert funnel["top_failed_tools"][0]["tool_name"] == "get_bond_market_data"
    assert funnel["top_failed_tools"][0]["failure_count"] == 1


# ---------------------------------------------------------------------------
# 3. PIT Decision Attribution BI (1W / 1M / 3M)
# ---------------------------------------------------------------------------


def test_decision_attribution_pit_1w_1m_3m(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, _app = _build_client(monkeypatch, tmp_path)
    dates = _business_dates(date(2025, 1, 2), 70)
    stock_bars = {d: round(100.0 + i * 0.5, 4) for i, d in enumerate(dates)}
    bench_bars = {d: round(100.0 + i * 0.2, 4) for i, d in enumerate(dates)}

    # Full window evaluates 1W (5d), 1M (21d), and 3M (63d)
    r_full = client.post(
        "/api/research/platform/attribution/evaluate",
        json={
            "decisions": [
                {
                    "entry_id": "dec-1",
                    "symbol": "600519.SH",
                    "action": "buy",
                    "trade_date": dates[0],
                    "weight": 1.0,
                    "framework_id": "quality_compounder",
                }
            ],
            "price_series_by_symbol": {"600519.SH": stock_bars},
            "benchmark_series": bench_bars,
            "as_of_date": dates[-1],
        },
    )
    assert r_full.status_code == 200
    full_data = r_full.json()
    assert full_data["total_decisions"] == 1
    h_map = full_data["decisions"][0]["horizons"]
    assert h_map["1W"]["status"] == "evaluated"
    assert h_map["1M"]["status"] == "evaluated"
    assert h_map["3M"]["status"] == "evaluated"
    assert h_map["1W"]["excess_return"] > 0
    assert full_data["summary_by_horizon"]["1M"]["hit_rate"] == 1.0
    assert "quality_compounder" in full_data["equity_attribution"]["by_framework"]

    # Strict PIT cutoff after 10 trading days: 1W evaluated, 1M and 3M must stay pending
    r_pit = client.post(
        "/api/research/platform/attribution/evaluate",
        json={
            "decisions": [
                {
                    "entry_id": "dec-1",
                    "symbol": "600519.SH",
                    "action": "buy",
                    "trade_date": dates[0],
                }
            ],
            "price_series_by_symbol": {"600519.SH": stock_bars},
            "as_of_date": dates[10],
        },
    )
    assert r_pit.status_code == 200
    pit_h = r_pit.json()["decisions"][0]["horizons"]
    assert pit_h["1W"]["status"] == "evaluated"
    assert pit_h["1M"]["status"] == "pending"
    assert pit_h["3M"]["status"] == "pending"

    # Invalid action returns 422 cleanly
    r_bad = client.post(
        "/api/research/platform/attribution/evaluate",
        json={
            "decisions": [
                {"symbol": "600519.SH", "action": "unknown_action", "trade_date": dates[0]}
            ],
            "price_series_by_symbol": {},
        },
    )
    assert r_bad.status_code == 422


# ---------------------------------------------------------------------------
# 4. AI-Native Copilot: NL parse + multi-doc comparison matrix + memory recall
# ---------------------------------------------------------------------------


def test_copilot_parse_compare_and_recall(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, _app = _build_client(monkeypatch, tmp_path)

    memory_cards = [
        {
            "card_id": "mem-600519",
            "symbol": "600519.SH",
            "title": "600519 毛利率与批价跟踪",
            "thesis": "高端白酒直营占比提升支撑毛利率高于 90%",
            "assumptions": [{"metric": "gross_margin_pct", "operator": ">=", "threshold": 90.0}],
            "falsification_triggers": [
                {"metric": "wholesale_price", "operator": "<", "threshold": 2200.0}
            ],
        }
    ]

    # NL automation parse + integrated memory recall with drift/falsification alert
    r_parse = client.post(
        "/api/research/platform/copilot/parse",
        json={
            "prompt": "每周一 09:30 检查 600519.SH 估值低于 25 倍并推送飞书",
            "memory_cards": memory_cards,
            "current_facts": {"gross_margin_pct": 88.5, "wholesale_price": 2150.0},
        },
    )
    assert r_parse.status_code == 200
    parse_data = r_parse.json()
    draft = parse_data["draft"]
    assert draft["requires_human_confirmation"] is True
    assert draft["auto_armed"] is False
    assert "600519.SH" in draft["symbols"]
    assert draft["delivery_channel"] == "feishu"
    assert draft["schedule_cron"] == "30 9 * * 1"
    alerts = parse_data["memory_recall"]["drift_alerts"]
    alert_kinds = {a["kind"] for a in alerts}
    assert "assumption_drift" in alert_kinds
    assert "falsification_triggered" in alert_kinds

    # Multi-doc comparison matrix with exact page citations + memory recall
    r_cmp = client.post(
        "/api/research/platform/copilot/compare",
        json={
            "documents": [
                {
                    "doc_id": "2024-annual",
                    "title": "2024 Annual Report",
                    "pages": [{"page_number": 12, "text": "营业收入: 1500亿元，毛利率: 91.5%"}],
                },
                {
                    "doc_id": "2025-annual",
                    "title": "2025 Annual Report",
                    "pages": [{"page_number": 15, "text": "营业收入: 1680亿元，毛利率: 92.1%"}],
                },
            ],
            "metrics": ["营业收入", "毛利率"],
            "symbol": "600519.SH",
            "memory_cards": memory_cards,
            "current_facts": {"gross_margin_pct": 92.1},
        },
    )
    assert r_cmp.status_code == 200
    cmp_data = r_cmp.json()
    assert cmp_data["summary"]["citation_coverage_ratio"] == 1.0
    assert cmp_data["summary"]["populated_cells"] == 4
    rev_row = cmp_data["rows"][0]
    assert rev_row["cells_by_doc"]["2024-annual"]["citation"]["page_number"] == 12
    assert rev_row["cells_by_doc"]["2025-annual"]["citation"]["page_number"] == 15
    assert rev_row["numeric_spread"]["delta"] == pytest.approx(180.0)
    assert cmp_data["memory_recall"]["returned_count"] == 1

    # Standalone memory recall endpoint
    r_recall = client.post(
        "/api/research/platform/copilot/recall",
        json={
            "symbol": "600519.SH",
            "query": "毛利率 证伪",
            "memory_cards": memory_cards,
            "current_facts": {"gross_margin_pct": 87.0},
        },
    )
    assert r_recall.status_code == 200
    assert len(r_recall.json()["drift_alerts"]) >= 1


# ---------------------------------------------------------------------------
# 5. Domain Event Bus: stats + live cross-engine subscriber hooks
# ---------------------------------------------------------------------------


def test_domain_events_stats_and_live_hooks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, app = _build_client(monkeypatch, tmp_path)

    # Seed FinOps cache for two symbols and initialize local product analytics
    app.state.finops_cache.put("summary_short", "600519.SH", "prompt-a", {"ok": 1})
    app.state.finops_cache.put("summary_short", "000001.SZ", "prompt-b", {"ok": 2})
    assert (
        client.post(
            "/api/research/platform/analytics/event",
            json={"stage": "search", "session_id": "hook-sess"},
        ).status_code
        == 200
    )

    # Publish domain events on live app bus
    pub_sync = app.state.domain_event_bus.publish(
        "lake.sync.completed",
        {"symbol": "600519.SH"},
        source="pit_lake",
    )
    assert pub_sync.ok is True
    assert pub_sync.delivered_count >= 2

    # 600519.SH was invalidated by live hook, 000001.SZ remains cached
    assert app.state.finops_cache.get("summary_short", "600519.SH", "prompt-a") is None
    assert app.state.finops_cache.get("summary_short", "000001.SZ", "prompt-b") == {"ok": 2}

    pub_rep = app.state.domain_event_bus.publish(
        "report.published",
        {"session_id": "hook-sess", "report_id": "rep-1"},
        source="report_studio",
    )
    assert pub_rep.ok is True

    # Verify stats endpoint reports live hooks, counters, and filtered recent events
    stats_all = client.get("/api/research/platform/events/stats?limit=10")
    assert stats_all.status_code == 200
    s_all = stats_all.json()
    assert s_all["subscriber_count"] >= 3
    assert s_all["total_published"] == 2
    assert set(s_all["known_event_types"]) == set(KNOWN_DOMAIN_EVENTS)
    assert s_all["live_hooks"]["cache_invalidations_triggered"] == 1
    assert s_all["live_hooks"]["analytics_exports_recorded"] == 1
    assert len(s_all["recent_events"]) == 2

    stats_filtered = client.get(
        "/api/research/platform/events/stats?event_type=lake.sync.completed&limit=5"
    )
    assert stats_filtered.status_code == 200
    assert len(stats_filtered.json()["recent_events"]) == 1
    assert stats_filtered.json()["recent_events"][0]["event_type"] == "lake.sync.completed"


# ---------------------------------------------------------------------------
# 6. Task Backpressure: live status + 503 Retry-After helper & handler
# ---------------------------------------------------------------------------


def test_backpressure_status_and_503_retry_after(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, app = _build_client(monkeypatch, tmp_path)

    # All-lanes snapshot
    r_all = client.get("/api/research/platform/backpressure/status")
    assert r_all.status_code == 200
    all_data = r_all.json()
    assert set(all_data["available_lanes"]) == {"backtest", "export", "probe"}
    assert all_data["http_rejection_status"] == 503
    assert all_data["total_active"] == 0

    # Hold one slot in export lane and verify live status reflects active=1
    with app.state.backpressure_registry.acquire("export"):
        r_export = client.get("/api/research/platform/backpressure/status?lane=export")
        assert r_export.status_code == 200
        assert r_export.json()["status"]["active"] == 1
        assert r_export.json()["status"]["utilization"] > 0.0

    # Unknown lane returns 404
    r_missing = client.get("/api/research/platform/backpressure/status?lane=nonexistent")
    assert r_missing.status_code == 404

    # Direct helper returns 503 + Retry-After
    exc = BackpressureRejectedError("export", retry_after_seconds=3.2, active=2, queued=4)
    resp_503 = backpressure_503_response(exc)
    assert resp_503.status_code == 503
    assert resp_503.headers["Retry-After"] == "4"

    # Global FastAPI exception handler translates BackpressureRejectedError into 503 + Retry-After
    @app.get("/api/research/platform/_test-bp-503", include_in_schema=False)
    async def _trigger_bp():
        raise BackpressureRejectedError("backtest", retry_after_seconds=5.0, active=2, queued=4)

    r_503 = client.get("/api/research/platform/_test-bp-503")
    assert r_503.status_code == 503
    assert r_503.headers["Retry-After"] == "5"
    err_body = r_503.json()["error"]
    assert err_body["code"] == "backpressure_rejected"
    assert err_body["details"]["lane"] == "backtest"


# ---------------------------------------------------------------------------
# 7. Outbound LLM Privacy Guard: redact-preview + app.state global guard
# ---------------------------------------------------------------------------


def test_privacy_redact_preview_and_global_guard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client, app = _build_client(monkeypatch, tmp_path)
    assert isinstance(app.state.llm_privacy_guard, LlmPrivacyGuard)

    raw_secret = "sk-proj-VerySecretKeyValue9876543210"
    raw_phone = "13912345678"
    raw_email = "analyst@fund.example.com"

    r1 = client.post(
        "/api/research/platform/privacy/redact-preview",
        json={
            "text": f"Bearer {raw_secret} 联系 {raw_email} 手机 {raw_phone} 持仓 500万元",
            "payload": {"api_key": raw_secret, "note": "资金账号: 8800123456 持有 $250,000"},
            "redact_amounts": True,
            "redact_account_ids": True,
        },
    )
    assert r1.status_code == 200
    body = r1.json()
    assert raw_secret not in body["redacted_text"]
    assert raw_phone not in body["redacted_text"]
    assert raw_email not in body["redacted_text"]
    assert "500万元" not in body["redacted_text"]
    assert raw_secret not in str(body["redacted_payload"])
    assert "8800123456" not in str(body["redacted_payload"])
    assert "$250,000" not in str(body["redacted_payload"])

    # Zero raw secret leakage into report or audit_stats
    serialized_meta = f"{body['report']} {body['audit_stats']}"
    assert raw_secret not in serialized_meta
    assert raw_phone not in serialized_meta
    assert raw_email not in serialized_meta
    assert body["report"]["redacted"] is True
    assert body["audit_stats"]["total_calls"] == 2
    assert body["audit_stats"]["redacted_calls"] == 2
    assert body["audit_stats"]["total_redactions"] >= 6

    # Missing both text and payload returns 422
    r_empty = client.post("/api/research/platform/privacy/redact-preview", json={})
    assert r_empty.status_code == 422


# ---------------------------------------------------------------------------
# 8. main.py thinning + public symbol preservation + RSS/FD/loop-lag collector
# ---------------------------------------------------------------------------


def test_main_py_thinned_and_telemetry_collector_wired(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    main_path = Path(main_mod.__file__)
    line_count = len(main_path.read_text(encoding="utf-8").splitlines())
    assert line_count < 1200, f"main.py should be <1200 lines, got {line_count}"

    # Verify preserved public & tested symbols on app.research_web.main
    for symbol in (
        "app",
        "create_app",
        "UI",
        "ROOT",
        "UPLOAD_EXTENSIONS",
        "NewSession",
        "Prompt",
        "ModelConfig",
        "ModelProfileConfig",
        "AppearanceUpdate",
        "_service_only_route_allowed",
        "_preview_report_activity",
    ):
        assert hasattr(main_mod, symbol), f"missing symbol on main.py: {symbol}"

    client, app = _build_client(monkeypatch, tmp_path)

    # Trigger one async collector sample and verify it feeds RuntimeTelemetry
    sample = asyncio.run(app.state.runtime_telemetry_collector.sample_once(0.01))
    assert sample["rss_bytes"] >= 0
    assert sample["active_threads"] >= 1
    assert sample["event_loop_lag_ms"] is not None

    resp = client.get("/api/research/runtime/telemetry")
    assert resp.status_code == 200
    snap = resp.json()
    assert snap["schema"] == "runtime-telemetry-v1"
    assert snap["event_loop_lag_ms"]["samples"] >= 1
    proc = snap["process_resources"]
    assert proc["rss_bytes"] >= 0
    assert proc["collector_samples"] >= 1
    assert proc["active_threads"] >= 1
    # On POSIX macOS/Linux, open_fds and fd_soft_limit should be populated ints
    if proc["platform"] in {"darwin", "linux"}:
        assert isinstance(proc["open_fds"], int) and proc["open_fds"] >= 0
        assert isinstance(proc["fd_soft_limit"], int) and proc["fd_soft_limit"] > 0
