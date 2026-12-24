"""Actual Host/ASGI boundaries, without vendor, keychain or model calls."""

import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.research_web import analytics_score_replay as replay
from app.research_web.analytics_scores import ScorePreview
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store
from tests.research_web.test_api import NativeFixture


@pytest.fixture
def event_api(tmp_path, monkeypatch):
    import keyring

    monkeypatch.setenv("RESEARCH_MCP_RUNTIME_ENABLED", "0")
    monkeypatch.setenv("RESEARCH_FRAMEWORK_COLLECTORS_ENABLED", "0")
    secrets = {}
    monkeypatch.setattr(
        keyring, "get_password", lambda service, account: secrets.get((service, account))
    )
    monkeypatch.setattr(
        keyring,
        "set_password",
        lambda service, account, value: secrets.__setitem__((service, account), value),
    )
    monkeypatch.setattr(
        keyring, "delete_password", lambda service, account: secrets.pop((service, account), None)
    )
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path / "owner"))
    with TestClient(create_app(service)) as client:
        yield client, service, native


def draft(key="event-api-create-01"):
    return {
        "title": "合成测试事件",
        "category": "policy",
        "occurrence_start": "2026-12-01",
        "date_precision": "day",
        "markets": ["CN"],
        "lifecycle": "announced",
        "idempotency_key": key,
    }


def test_cold_read_does_not_initialize_events_or_call_model(event_api):
    client, service, native = event_api
    assert client.get("/api/research/events").status_code == 200
    assert client.get("/api/research/event-studies").status_code == 200
    assert client.get("/api/research/market-scores?index_id=SP500").json()["total_score"] is None
    assert not service.event_timeline.records.marker.exists()
    assert not any(call[0] == "session.prompt" for call in native.calls)


def test_explicit_action_size_and_origin_guards_precede_storage(event_api):
    client, service, _ = event_api
    assert client.post("/api/research/events", json=draft()).status_code == 403
    assert (
        client.post(
            "/api/research/events",
            json=draft(),
            headers={"X-Research-User-Action": "?1", "Origin": "https://example.test"},
        ).status_code
        == 403
    )
    oversized = client.post(
        "/api/research/events",
        content=b"x" * 65537,
        headers={"X-Research-User-Action": "?1", "Content-Type": "application/json"},
    )
    assert oversized.status_code == 413
    assert not service.event_timeline.records.marker.exists()


def test_confirm_freeze_and_idempotency_are_real_host_operations(event_api):
    client, _, native = event_api
    headers = {"X-Research-User-Action": "?1"}
    created = client.post("/api/research/events", json=draft(), headers=headers)
    assert created.status_code == 200, created.text
    record = created.json()
    assert client.post("/api/research/events", json=draft(), headers=headers).json() == record
    stale = client.post(
        "/api/research/events/decisions",
        headers=headers,
        json={
            "events": [{"id": record["id"], "revision": 9}],
            "decision": "confirmed",
            "reason": "测试",
            "idempotency_key": "stale-event-api-01",
        },
    )
    assert stale.status_code == 409
    decision = client.post(
        "/api/research/events/decisions",
        headers=headers,
        json={
            "events": [{"id": record["id"], "revision": 1}],
            "decision": "confirmed",
            "reason": "明确确认合成事件",
            "idempotency_key": "confirm-event-api-01",
        },
    )
    assert decision.status_code == 200, decision.text
    confirmed = decision.json()["items"][0]
    frozen = client.post(
        "/api/research/events/freeze",
        headers=headers,
        json={
            "events": [{"id": confirmed["id"], "revision": confirmed["revision"]}],
            "label": "合成冻结",
            "idempotency_key": "freeze-event-api-01",
        },
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["payload"]["formal_backtest_eligible"] is False
    assert not any(call[0] == "session.prompt" for call in native.calls)


def test_client_cannot_post_trust_flags_or_enable_production_score(event_api):
    client, _, _ = event_api
    body = {**draft(), "formal_backtest_eligible": True}
    assert (
        client.post(
            "/api/research/events", json=body, headers={"X-Research-User-Action": "?1"}
        ).status_code
        == 422
    )
    for index in ("SSE", "CSI300", "CHINEXT", "SP500", "NASDAQ", "DJI", "HSI", "HSCEI", "HSTECH"):
        response = client.get("/api/research/market-scores", params={"index_id": index})
        assert response.status_code == 200, response.text
        assert response.json()["production_enabled"] is False
        assert response.json()["total_score"] is None


def test_collection_plan_arms_existing_scheduler_and_disable_removes_only_its_job(event_api):
    client, service, native = event_api
    headers = {"X-Research-User-Action": "?1"}
    enabled = client.post(
        "/api/research/events/sources/fed_fomc/schedule",
        headers=headers,
        json={
            "expected_revision": 1,
            "enabled": True,
            "interval_hours": 24,
            "idempotency_key": "enable-collection-api",
        },
    )
    assert enabled.status_code == 200, enabled.text
    job = service.automations.scheduler.get_job("event-source-collection-heartbeat")
    assert job is not None and job.trigger.interval.total_seconds() == 60
    assert service.event_timeline.records.list("source_job")["items"] == []
    disabled = client.post(
        "/api/research/events/sources/fed_fomc/schedule",
        headers=headers,
        json={
            "expected_revision": enabled.json()["revision"],
            "enabled": False,
            "interval_hours": 24,
            "idempotency_key": "disable-collection-api",
        },
    )
    assert disabled.status_code == 200, disabled.text
    assert service.automations.scheduler.get_job("event-source-collection-heartbeat") is None
    assert not any(call[0] == "session.prompt" for call in native.calls)


def test_disabled_host_collection_is_not_enabled_by_source_consent(event_api, monkeypatch):
    client, service, _ = event_api
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    response = client.post(
        "/api/research/events/sources/fed_fomc/schedule",
        headers={"X-Research-User-Action": "?1"},
        json={
            "expected_revision": 1,
            "enabled": True,
            "interval_hours": 24,
            "idempotency_key": "host-disabled-api",
        },
    )
    assert response.status_code == 403
    assert service.event_timeline.records.list("source_schedule")["items"] == []


def score_preview_request():
    specs = [
        {
            "metric_id": k,
            "metric_version": "v1",
            "unit": "pct",
            "lower": 0,
            "upper": 100,
            "weight": w,
            "direction": d,
        }
        for k, w, d in [("growth", 3, "higher"), ("risk", 1, "lower")]
    ]
    method = {
        "method_id": "quality",
        "dimension": "质量",
        "applies_to": "company",
        "missing": "require_all",
        "limitations": "仅用于合成测试",
        "components": specs,
    }

    def snapshot(period, value):
        return {
            "period": period,
            "observations": [
                {
                    "metric_id": k,
                    "metric_version": "v1",
                    "unit": "pct",
                    "value": v,
                    "source_ref": "synthetic",
                    "input_version": period,
                }
                for k, v in [("growth", value), ("risk", 80)]
            ],
        }

    return {
        "subject": "sample",
        "subject_type": "company",
        "methods": [dict(method, version="v1", missing="renormalize"), dict(method, version="v2")],
        "method_id": "quality",
        "version": "v2",
        "current": snapshot("2026Q2", 80),
        "previous": snapshot("2026Q1", 60),
        "alternative_weights": {"growth": 1, "risk": 1},
    }


_PREVIEW = "/api/research/analytics/scores/preview"
_ACTION = {"X-Research-User-Action": "?1"}


def test_analytics_score_explains_changes_without_certifying_inputs(event_api):
    client, service, native = event_api
    body = score_preview_request()
    assert client.post(_PREVIEW, json=body).status_code == 403
    assert client.post(_PREVIEW, content=b"x" * 65537, headers=_ACTION).status_code == 413
    response = client.post(_PREVIEW, json=body, headers=_ACTION)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["method"]["version"] == "v2"
    assert result["current"]["score"] == 65
    assert [row["contribution"] for row in result["current"]["components"]] == [60, 5]
    assert result["current"]["components"][0]["input"]["source_ref"] == "synthetic"
    assert result["period_change"]["score_delta"] == 15
    assert result["period_change"]["contribution_delta"] == {"growth": 15, "risk": 0}
    assert result["weight_sensitivity"]["score_delta"] == -15
    assert result["alternative"]["score"] == 50
    assert result["scope"] == "request_only"
    assert result["research_validity"] == result["historical_eligibility"] == "unverified"
    assert not service.event_timeline.records.marker.exists()
    assert not any(call[0] == "session.prompt" for call in native.calls)


def test_analytics_score_missing_zero_and_clipping(event_api):
    client, _, _ = event_api
    body = score_preview_request()

    def preview():
        return client.post(_PREVIEW, json=body, headers=_ACTION).json()

    obs = body["current"]["observations"]
    obs.pop()
    strict = preview()
    assert strict["current"]["score"] is None
    assert strict["current"]["coverage"] == 0.75
    assert strict["period_change"]["score_delta"] is None
    body["version"] = "v1"
    partial = preview()
    assert partial["definition_digest"] != strict["definition_digest"]
    assert partial["current"]["score"] == 80
    assert partial["current"]["components"][1]["reason"] == "observation_missing"
    change = partial["period_change"]
    assert change["observation_set_changed"] and change["no_longer_observed"] == ["risk"]
    assert change["contribution_delta"]["risk"] is None
    assert partial["previous"]["score"] == 50
    for value, expected in [(0, 0), (-10, 0), (110, 100)]:
        obs[0]["value"] = value
        assert preview()["current"]["score"] == expected
    obs.clear()
    empty = preview()["current"]
    assert empty["score"] is None and empty["coverage"] == 0


def test_analytics_score_rejects_ambiguous_or_untrusted_inputs(event_api):
    client, _, _ = event_api

    def reject(body):
        response = client.post(_PREVIEW, json=body, headers=_ACTION)
        assert response.status_code == 422, response.text

    for key, value in [
        ("version", "v3"),
        ("subject_type", "index"),
        ("certified", True),
        ("alternative_weights", {"risk": 1}),
        ("alternative_weights", {"growth": 1, " growth ": 3, "risk": 1}),
        ("alternative_weights", {" growth ": 3, "growth": 1, "risk": 1}),
    ]:
        reject({**score_preview_request(), key: value})
    for key, value in [
        ("value", True),
        ("value", "NaN"),
        ("unit", "USD"),
        ("metric_version", "v2"),
    ]:
        body = score_preview_request()
        body["current"]["observations"][0][key] = value
        reject(body)
    for key, value in [("lower", 100), ("weight", 0)]:
        body = score_preview_request()
        body["methods"][1]["components"][0][key] = value
        reject(body)
    body = score_preview_request()
    for items in [
        body["methods"],
        body["methods"][1]["components"],
        body["previous"]["observations"],
    ]:
        items.append(items[0])
        reject(body)
        items.pop()


def test_selected_method_and_inputs_survive_later_edits():
    body = ScorePreview.model_validate(score_preview_request())
    trace = replay.trace_score(body, scope="desk")
    assert [m["version"] for m in json.loads(trace.request)["methods"]] == ["v2"]
    body.current.observations[0].value = 0
    body.methods[1].components[0].weight = 1
    body.alternative_weights = None
    result = trace.replay(scope="desk")
    assert result == json.loads(trace.result)
    assert result["current"]["score"] == 65
    assert result["period_change"]["score_delta"] == 15
    assert result["weight_sensitivity"]["score_delta"] == -15
    assert result["historical_eligibility"] == result["research_validity"] == "unverified"
    result["current"].clear()
    assert trace.replay(scope="desk")["current"]["score"] == 65


def test_missing_evidence_and_version_drift():
    body = ScorePreview.model_validate(score_preview_request())
    body.current.observations.pop()
    trace = replay.trace_score(body, scope="desk")
    assert trace.replay(scope="desk")["current"]["score"] is None
    body.current.observations[0].metric_version = "wrong"
    with pytest.raises(ValueError, match="score_input_mismatch"):
        replay.trace_score(body, scope="desk")


def test_scope_input_and_implementation_must_match(monkeypatch):
    body = ScorePreview.model_validate(score_preview_request())
    with pytest.raises(ValueError, match="scope_invalid"):
        replay.trace_score(body, scope=" ")
    trace = replay.trace_score(body, scope="desk")
    with pytest.raises(PermissionError):
        trace.replay(scope="other")
    for changed in (
        replace(trace, scope="other"),
        replace(trace, request=trace.request.replace("synthetic", "revised")),
        replace(trace, result="{}"),
    ):
        with pytest.raises(ValueError, match="trace_changed"):
            changed.replay(scope=changed.scope)
    monkeypatch.setattr(replay, "_implementation", lambda: "different")
    with pytest.raises(ValueError, match="trace_changed"):
        trace.replay(scope="desk")


def test_replay_recomputes_contributions(monkeypatch):
    trace = replay.trace_score(ScorePreview.model_validate(score_preview_request()), scope="desk")
    preview = replay.analytics_scores.preview_score

    def drift(body):
        result = preview(body)
        result["current"]["components"][0]["contribution"] = 0
        return result

    monkeypatch.setattr(replay.analytics_scores, "preview_score", drift)
    with pytest.raises(ValueError, match="replay_mismatch"):
        trace.replay(scope="desk")


def test_replay_uses_selected_missing_policy_without_reference_or_scenario():
    body = ScorePreview.model_validate(score_preview_request())
    body.previous = None
    body.alternative_weights = None
    body.current.observations.pop()
    strict = replay.trace_score(body, scope="desk")
    body.version = "v1"
    partial = replay.trace_score(body, scope="desk")
    body.current.observations.clear()
    empty = replay.trace_score(body, scope="desk")
    for trace, score in ((strict, None), (partial, 80), (empty, None)):
        result = trace.replay(scope="desk")
        assert result["current"]["score"] == score
        assert result["period_change"] is result["weight_sensitivity"] is None
