"""Shared structured logging must accept the tracer and metric event fields."""

import logging

from core.observability.metrics import MetricsCollector
from core.observability.tracer import Tracer


def test_tracer_events_work_with_debug_logging_enabled(caplog):
    with caplog.at_level(logging.DEBUG):
        tracer = Tracer()
        identifier = tracer.start_span("type-contract")
        tracer.end_span(identifier)
    span = tracer.get_span(identifier)
    assert span is not None and span.end_time is not None and span.status == "ok"


def test_metric_events_work_with_debug_logging_enabled(caplog):
    collector = MetricsCollector()
    before = collector.get_counter("type-contract-count")
    with caplog.at_level(logging.DEBUG):
        collector.increment("type-contract-count", tags={"kind": "synthetic"})
        collector.record("type-contract-value", 2.5, tags={"kind": "synthetic"})
    assert collector.get_counter("type-contract-count") == before + 1
    assert collector.get_histogram_stats("type-contract-value")["max"] == 2.5


def test_span_and_metric_timestamps_preserve_naive_utc_contract():
    from datetime import UTC, datetime

    from core.observability.metrics import Metric

    before = datetime.now(UTC).replace(tzinfo=None)
    tracer = Tracer()
    identifier = tracer.start_span("naive-utc-contract")
    tracer.end_span(identifier)
    metric = Metric("naive-utc-contract", 1)
    after = datetime.now(UTC).replace(tzinfo=None)
    span = tracer.get_span(identifier)
    assert span.start_time.tzinfo is None and span.end_time.tzinfo is None
    assert metric.timestamp.tzinfo is None
    assert before <= span.start_time <= span.end_time <= after
    assert before <= metric.timestamp <= after


def test_fallback_explicit_no_traceback_keeps_synthetic_secret_out_of_logs(caplog):
    from core.observability.logger import _SimpleLoggerWrapper

    fallback = _SimpleLoggerWrapper(logging.getLogger("synthetic-private-fallback"))
    with caplog.at_level(logging.ERROR):
        try:
            raise RuntimeError("synthetic-credential-must-not-be-logged")
        except RuntimeError as error:
            fallback.exception(
                "private_operation_failed", error_type=type(error).__name__, exc_info=False
            )
    event = next(record for record in caplog.records if record.name == "synthetic-private-fallback")
    assert event.exc_info is False
    assert "private_operation_failed" in event.getMessage()
    assert "RuntimeError" in event.getMessage()
    assert "synthetic-credential-must-not-be-logged" not in caplog.text


def test_fallback_exception_preserves_default_traceback_semantics(caplog):
    from core.observability.logger import _SimpleLoggerWrapper

    fallback = _SimpleLoggerWrapper(logging.getLogger("synthetic-default-traceback"))
    with caplog.at_level(logging.ERROR):
        try:
            raise ValueError("synthetic-default-error")
        except ValueError:
            fallback.exception("default_traceback_preserved")
    event = next(
        record for record in caplog.records if record.name == "synthetic-default-traceback"
    )
    assert event.exc_info is not None and event.exc_info[0] is ValueError


def test_apply_deprecation_headers_and_counter():
    import pytest
    from fastapi.responses import JSONResponse

    from app.research_web.runtime_telemetry import (
        RuntimeTelemetry,
        apply_deprecation_headers,
    )

    telemetry = RuntimeTelemetry()
    resp = JSONResponse({"ok": True})
    apply_deprecation_headers(
        resp,
        "2026-12-31",
        successor_url="/api/research/v2/catalog",
        route_key="GET /api/research/v1/catalog",
        telemetry=telemetry,
    )
    assert resp.headers["Deprecation"] == "true"
    assert resp.headers["Sunset"] == "Thu, 31 Dec 2026 23:59:59 GMT"
    assert resp.headers["Link"] == '</api/research/v2/catalog>; rel="successor-version"'

    # Preserves existing Link headers and increments deprecation hit counter
    resp2 = JSONResponse({"ok": True}, headers={"Link": '</docs>; rel="describedby"'})
    apply_deprecation_headers(
        resp2,
        "2027-01-15T12:00:00Z",
        successor_url="/api/research/v2/catalog",
        route_key="GET /api/research/v1/catalog",
        telemetry=telemetry,
    )
    assert resp2.headers["Sunset"] == "Fri, 15 Jan 2027 12:00:00 GMT"
    assert '</docs>; rel="describedby"' in resp2.headers["Link"]
    assert '</api/research/v2/catalog>; rel="successor-version"' in resp2.headers["Link"]
    assert telemetry.snapshot()["deprecations"]["GET /api/research/v1/catalog"] == 2

    with pytest.raises(ValueError):
        apply_deprecation_headers(resp, "not-a-date", telemetry=telemetry)
    with pytest.raises(ValueError):
        apply_deprecation_headers(
            resp, "2026-12-31", successor_url="/bad\r\nheader", telemetry=telemetry
        )


def test_runtime_telemetry_ring_buffer_rss_and_event_loop_lag():
    import asyncio

    from app.research_web.runtime_telemetry import RuntimeTelemetry, normalize_route_path

    assert (
        normalize_route_path("/api/research/sessions/123e4567-e89b-12d3-a456-426614174000/files/42")
        == "/api/research/sessions/{id}/files/{id}"
    )

    telemetry = RuntimeTelemetry(max_routes=8, window_size=16)
    for idx in range(1, 21):
        telemetry.record_route_latency(
            "GET",
            f"/api/research/sessions/{idx}",
            float(idx * 5),
            500 if idx == 20 else 200,
        )
    # Fill beyond max_routes=8 to verify bounded route cardinality
    for r_idx in range(12):
        telemetry.record_route_latency("GET", f"/api/research/route_{r_idx}", 2.0, 200)

    async def _probe() -> float:
        telemetry.start_loop_probe(interval_seconds=0.05)
        sample = await telemetry.measure_event_loop_lag_once(interval_seconds=0.02)
        await asyncio.sleep(0.06)
        await telemetry.stop_loop_probe()
        return sample

    lag_ms = asyncio.run(_probe())
    assert lag_ms >= 0.0

    snap = telemetry.snapshot()
    assert snap["schema"] == "runtime-telemetry-v1"
    assert len(snap["routes"]) <= 8
    assert snap["memory"]["rss_bytes"] >= 0
    assert snap["memory"]["rss_mb"] >= 0.0
    assert snap["event_loop_lag_ms"]["samples"] >= 1
    assert snap["event_loop_lag_ms"]["p50_ms"] is not None
    assert snap["event_loop_lag_ms"]["p95_ms"] is not None


def test_llm_cost_ledger_tracking_budget_and_workspace_rollup():
    import pytest

    from app.research_web.runtime_telemetry import LlmCostLedger

    ledger = LlmCostLedger(default_budget_usd=1.0, max_records=16)
    ledger.set_workspace_budget("ws-alpha", 0.50)

    r1 = ledger.record("ws-alpha", "deepseek-chat", 1000, 500, estimated_cost_usd=0.15)
    r2 = ledger.record("ws-alpha", "deepseek-reasoner", 2000, 1000, estimated_cost_usd=0.25)
    r3 = ledger.record("ws-beta", "gpt-4o-mini", 100_000, 50_000)  # uses built-in fallback rate

    assert r1.estimated_cost_usd == 0.15
    assert r2.estimated_cost_usd == 0.25
    assert r3.estimated_cost_usd > 0.0

    # Budget checks
    ok_check = ledger.check_budget("ws-alpha", additional_cost_usd=0.10)
    assert ok_check.allowed is True
    assert ok_check.reason == "within_budget"
    assert ok_check.spent_usd == pytest.approx(0.40)
    assert ok_check.remaining_usd == pytest.approx(0.0)

    over_check = ledger.check_budget("ws-alpha", additional_cost_usd=0.11)
    assert over_check.allowed is False
    assert over_check.reason == "budget_exceeded"
    assert over_check.projected_usd == pytest.approx(0.51)

    no_limit_ledger = LlmCostLedger()
    unbounded = no_limit_ledger.check_budget("ws-free", additional_cost_usd=10.0)
    assert unbounded.allowed is True
    assert unbounded.reason == "no_budget_limit"

    # Per-workspace and grand rollups
    alpha = ledger.workspace_rollup("ws-alpha")
    assert alpha["calls"] == 2
    assert alpha["prompt_tokens"] == 3000
    assert alpha["completion_tokens"] == 1500
    assert alpha["total_tokens"] == 4500
    assert alpha["estimated_cost_usd"] == pytest.approx(0.40)
    assert set(alpha["by_model"].keys()) == {"deepseek-chat", "deepseek-reasoner"}

    grand = ledger.workspace_rollup()
    assert grand["total_calls"] == 3
    assert set(grand["workspaces"].keys()) == {"ws-alpha", "ws-beta"}

    with pytest.raises(ValueError):
        ledger.record("ws-alpha", "deepseek-chat", -1, 10, 0.01)
    with pytest.raises(ValueError):
        ledger.record("ws-alpha", "deepseek-chat", 10, 10, -0.5)


def test_sse_keepalive_heartbeat_emits_ping_without_dropping_events(monkeypatch):
    import asyncio

    import pytest

    from app.research_web.fingpt_harness.routes import _format_sse_stream_with_keepalive
    from app.research_web.runtime_telemetry import (
        SSE_HEARTBEAT_FRAME,
        SSE_HEARTBEAT_INTERVAL_SECONDS,
        resolve_sse_heartbeat_seconds,
    )

    assert SSE_HEARTBEAT_INTERVAL_SECONDS == 15.0
    assert SSE_HEARTBEAT_FRAME == ": ping\n\n"
    monkeypatch.setenv("RWB_SSE_HEARTBEAT_SECONDS", "0.03")
    assert resolve_sse_heartbeat_seconds() == pytest.approx(0.03)

    async def _slow_source():
        yield ("delta", {"seq": 1, "text": "hello"})
        await asyncio.sleep(0.08)  # longer than 0.03s -> must emit at least one `: ping\n\n`
        yield ("heartbeat", None)
        yield ("done", {"seq": 2, "status": "completed"})

    async def _never_disconnected() -> bool:
        return False

    async def _collect() -> list[str]:
        frames: list[str] = []
        async for chunk in _format_sse_stream_with_keepalive(
            _slow_source(),
            is_disconnected=_never_disconnected,
            error_event_name="test_sse_err",
            session_id="sid-1",
        ):
            frames.append(chunk)
        return frames

    frames = asyncio.run(_collect())
    assert SSE_HEARTBEAT_FRAME in frames
    assert frames.count(SSE_HEARTBEAT_FRAME) >= 2
    assert any("event: delta" in f and '"hello"' in f for f in frames)
    assert any("event: done" in f and '"completed"' in f for f in frames)


def test_runtime_telemetry_endpoint_exposes_latencies_rss_lag_finops_and_deprecations():
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from app.research_web.main import create_app
    from app.research_web.runtime_telemetry import apply_deprecation_headers

    app = create_app()
    telemetry = app.state.runtime_telemetry
    telemetry.llm_ledger.record("ws-finops", "deepseek-chat", 2000, 1000, estimated_cost_usd=0.05)
    apply_deprecation_headers(
        JSONResponse({"ok": True}),
        "2026-12-31",
        successor_url="/api/research/v2/items",
        route_key="GET /api/research/v1/items",
        telemetry=telemetry,
    )
    client = TestClient(app)

    # Hit a normal read route so route latency stats populate
    reg = client.get("/api/research/data/registry")
    assert reg.status_code == 200

    resp = client.get("/api/research/runtime/telemetry")
    assert resp.status_code == 200
    data = resp.json()
    assert data["schema"] == "runtime-telemetry-v1"
    assert isinstance(data["uptime_seconds"], (int, float))
    assert data["memory"]["rss_bytes"] >= 0
    assert data["memory"]["rss_mb"] >= 0.0
    assert "event_loop_lag_ms" in data
    assert "GET /api/research/data/registry" in data["routes"]
    route_stats = data["routes"]["GET /api/research/data/registry"]
    assert route_stats["count"] >= 1
    assert {"p50_ms", "p95_ms", "max_ms"}.issubset(route_stats.keys())
    assert data["deprecations"]["GET /api/research/v1/items"] == 1
    assert data["llm_costs"]["total_calls"] == 1
    assert data["llm_costs"]["workspaces"]["ws-finops"]["estimated_cost_usd"] == 0.05
    # Verify zero secret keys leaked in telemetry payload
    serialized = str(data).lower()
    for secret_marker in ("api_key", "password", "secret", "token_value", "authorization"):
        assert secret_marker not in serialized
