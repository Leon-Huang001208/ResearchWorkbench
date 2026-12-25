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


def _history_readers():
    from datetime import UTC, datetime, timedelta

    body = ScorePreview.model_validate(score_preview_request())
    trace = replay.trace_score(body, scope="desk")
    cutoff = datetime(2026, 7, 1, tzinfo=UTC)
    record = replay.HistoricalScore(trace, cutoff + timedelta(minutes=1), cutoff)
    inputs = {}
    for snapshot in (body.current, body.previous):
        for obs in snapshot.observations:
            key = replay.ScoreInputKey(
                "desk",
                body.subject_type,
                body.subject,
                snapshot.period,
                obs.metric_id,
                obs.metric_version,
                obs.source_ref,
                obs.input_version,
                obs.unit,
            )
            known = cutoff if obs.metric_id == "growth" else cutoff - timedelta(seconds=1)
            inputs[key] = replay.ScoreEvidence(key, obs.value, cutoff - timedelta(days=1), known)
    grants = {("desk", trace.digest)}
    kwargs = {
        "scope": "desk",
        "digest": trace.digest,
        "authorize": lambda s, d: (s, d) in grants,
        "read_record": lambda s, d: record,
        "read_input": inputs.get,
    }
    return record, inputs, grants, kwargs


def test_historical_score_rechecks_access_before_read_and_release(monkeypatch):
    from unittest.mock import Mock

    record, inputs, grants, kwargs = _history_readers()
    read = Mock(wraps=kwargs["read_record"])
    kwargs["read_record"] = read
    result = replay.replay_historical_score(**kwargs)
    assert result == json.loads(record.trace.result)
    assert result["current"]["score"] == 65 and result["period_change"]["score_delta"] == 15
    assert result["historical_eligibility"] == result["research_validity"] == "unverified"
    grants.clear()
    with pytest.raises(PermissionError):
        replay.replay_historical_score(**kwargs)
    assert read.call_count == 1
    grants.add(("desk", record.trace.digest))
    allowed_inputs = set(inputs)
    previous = next(k for k in allowed_inputs if k.period == "2026Q1")
    kwargs["authorize"] = lambda s, d: (s, d) in grants and allowed_inputs.issuperset(inputs)
    preview = replay.analytics_scores.preview_score

    def revoke(body):
        allowed_inputs.remove(previous)
        return preview(body)

    monkeypatch.setattr(replay.analytics_scores, "preview_score", revoke)
    with pytest.raises(PermissionError):
        replay.replay_historical_score(**kwargs)
    assert ("desk", record.trace.digest) in grants and previous not in allowed_inputs


def test_historical_score_rejects_late_replaced_or_revoked_previous_input(monkeypatch):
    from datetime import timedelta
    from unittest.mock import Mock

    record, inputs, grants, kwargs = _history_readers()
    preview = Mock(side_effect=AssertionError("must not compute"))
    monkeypatch.setattr(replay.analytics_scores, "preview_score", preview)
    key = next(k for k in inputs if k.period == "2026Q1" and k.metric_id == "risk")
    original = inputs[key]
    for wrong in (
        None,
        replace(original, value=0),
        *(replace(original, key=replace(key, **{field: "other"})) for field in vars(key)),
    ):
        inputs[key] = wrong
        with pytest.raises(ValueError, match="input_mismatch"):
            replay.replay_historical_score(**kwargs)
    for late in (
        None,
        record.latest_input_at + timedelta(microseconds=1),
        original.published_at - timedelta(seconds=1),
    ):
        inputs[key] = replace(original, known_at=late)
        with pytest.raises(ValueError, match="time_invalid"):
            replay.replay_historical_score(**kwargs)
    inputs[key] = original

    def denied(k):
        if k == key:
            raise PermissionError("revoked")
        return inputs[k]

    with pytest.raises(PermissionError):
        replay.replay_historical_score(**{**kwargs, "read_input": denied})
    for field in ("scope", "digest"):
        grants.add(("other", record.trace.digest) if field == "scope" else ("desk", "other"))
        with pytest.raises(ValueError, match="unavailable"):
            replay.replay_historical_score(**{**kwargs, field: "other"})
    preview.assert_not_called()


def _conclusion_case():
    from app.research_web.analytics_impact import (
        BoundInput,
        CalculationContext,
        CalculationKey,
        Dependency,
        InputProof,
    )

    record, inputs, grants, kwargs = _history_readers()
    ctx = CalculationContext("desk", record.signal_at, "sample", "approval-1")

    def node(operation, version, kind="analytics"):
        key = CalculationKey("sample", "2026Q2", operation, "v2", "pct")
        return BoundInput(Dependency(ctx, key), (kind, operation, version))

    root = node("conclusion", "approved")
    rank = node("rank", "rank-1")
    score = node("quality", record.trace.digest)
    raw = node("profit", "raw-1", "data")
    graph = {
        root: InputProof((rank,), True),
        rank: InputProof((score,), True),
        raw: InputProof((), True, True),
    }

    def proof(item):
        assert item != score
        if item.source[:2] == ("formula", "2026Q1/growth"):
            if item.source[2] != "2026Q1":
                return None
            return InputProof((raw,), True)
        if item.source[0] == "formula":
            return InputProof((), True, True)
        return graph.get(item)

    kwargs.pop("scope")
    kwargs.pop("digest")
    kwargs.update(
        root=root,
        score=score,
        context=ctx,
        read_proof=proof,
        source_for=lambda k: ("formula", f"{k.period}/{k.metric_id}"),
    )
    return kwargs, record, inputs, grants, graph, raw


def test_conclusion_uses_frozen_formula_inputs_even_when_new_version_exists():
    from app.research_web.analytics_impact import InputProof

    args, record, inputs, _, graph, raw = _conclusion_case()
    baseline = replay.score_conclusion_lineage(**args)
    old = ("formula", "2026Q1/growth", "2026Q1")
    assert baseline.complete and old in baseline.upstream and raw.source in baseline.upstream
    assert len(baseline.upstream) == 7
    newer = replace(raw, source=(*raw.source[:2], "raw-2"))
    graph[newer] = InputProof((), True, True)
    graph[args["score"]] = InputProof((newer,), True)
    assert replay.score_conclusion_lineage(**args) == baseline
    del graph[raw]
    partial = replay.score_conclusion_lineage(**args)
    assert (
        not partial.complete
        and raw.source in partial.upstream
        and newer.source not in partial.upstream
    )
    graph[raw] = InputProof((), True, True)
    assert replay.score_conclusion_lineage(**args) == baseline
    assert record.trace.replay(scope="desk")["current"]["score"] == 65 and len(inputs) == 4


def test_conclusion_missing_clock_or_proof_preserves_only_known_hits():
    from datetime import timedelta

    args, record, inputs, _, graph, raw = _conclusion_case()
    key = next(k for k in inputs if k.period == "2026Q1" and k.metric_id == "growth")
    evidence = inputs.pop(key)
    for value in (
        None,
        replace(evidence, known_at=None),
        replace(evidence, known_at=record.latest_input_at + timedelta(microseconds=1)),
        replace(evidence, key=replace(key, input_version="new")),
    ):
        inputs[key] = value
        partial = replay.score_conclusion_lineage(**args)
        assert not partial.complete and raw.source in partial.upstream
    inputs[key] = evidence
    for changes in (
        {"read_record": lambda *_: None},
        {"source_for": lambda _: None},
        {"source_for": lambda _: ("formula", "duplicate")},
    ):
        assert not replay.score_conclusion_lineage(**{**args, **changes}).complete
    with pytest.raises(PermissionError):
        replay.score_conclusion_lineage(
            **{**args, "score": replace(args["score"], source=("analytics", "quality", "wrong"))}
        )
    del graph[args["root"]]
    assert replay.score_conclusion_lineage(**args).upstream is None


def test_conclusion_revocation_never_returns_partial_sources():
    from unittest.mock import Mock

    args, _, _, grants, _, raw = _conclusion_case()
    read = Mock(wraps=args["read_proof"])

    def revoke(node):
        if node == raw:
            grants.clear()
        return read(node)

    with pytest.raises(PermissionError):
        replay.score_conclusion_lineage(**{**args, "read_proof": revoke})
    read.reset_mock()
    with pytest.raises(PermissionError):
        replay.score_conclusion_lineage(**{**args, "read_proof": read})
    read.assert_not_called()


def test_unified_analytics_production_http_routes(tmp_path):
    from datetime import UTC, date, datetime

    from fastapi.testclient import TestClient

    from app.research_web.analytics_drawdown import MAX_DRAWDOWN
    from app.research_web.main import create_app
    from core.roe_history import ROE_TTM_DEFINITION

    client = TestClient(create_app())
    act = {"X-Research-User-Action": "?1"}

    # 1. Exact metric version resolution
    ok_metric = client.get(
        f"/api/research/analytics/metrics/{MAX_DRAWDOWN.metric_id}",
        params={"version": MAX_DRAWDOWN.version},
    )
    assert ok_metric.status_code == 200, ok_metric.text
    assert ok_metric.json()["metric_id"] == MAX_DRAWDOWN.metric_id
    missing_metric = client.get(
        f"/api/research/analytics/metrics/{MAX_DRAWDOWN.metric_id}",
        params={"version": "9.9.9"},
    )
    assert missing_metric.status_code == 404

    # 2. Missing explicit user action header is rejected by main middleware
    no_act = client.post(
        "/api/research/analytics/splits",
        json={
            "validation_at": "2026-02-01T00:00:00Z",
            "holdout_at": "2026-03-01T00:00:00Z",
            "as_of": "2026-04-01T00:00:00Z",
            "rows": [{"reference": "s1", "signal_at": "2026-01-10T00:00:00Z"}],
        },
    )
    assert no_act.status_code == 403
    assert no_act.json()["error"]["code"] == "explicit_user_action_required"

    # 3. Splits endpoint partitions train/validation/holdout and excludes leaks
    split_resp = client.post(
        "/api/research/analytics/splits",
        headers=act,
        json={
            "validation_at": "2026-02-01T00:00:00Z",
            "holdout_at": "2026-03-01T00:00:00Z",
            "as_of": "2026-04-01T00:00:00Z",
            "rows": [
                {
                    "reference": "tr_ok",
                    "signal_at": "2026-01-05T00:00:00Z",
                    "latest_input_at": "2026-01-04T00:00:00Z",
                    "outcome_end": "2026-01-20T00:00:00Z",
                    "outcome_known_at": "2026-01-21T00:00:00Z",
                },
                {
                    "reference": "tr_leak",
                    "signal_at": "2026-01-06T00:00:00Z",
                    "latest_input_at": "2026-01-07T00:00:00Z",
                    "outcome_end": "2026-01-20T00:00:00Z",
                    "outcome_known_at": "2026-01-21T00:00:00Z",
                },
                {
                    "reference": "val_ok",
                    "signal_at": "2026-02-05T00:00:00Z",
                    "latest_input_at": "2026-02-04T00:00:00Z",
                    "outcome_end": "2026-02-20T00:00:00Z",
                    "outcome_known_at": "2026-02-21T00:00:00Z",
                },
                {
                    "reference": "ho_ok",
                    "signal_at": "2026-03-05T00:00:00Z",
                    "latest_input_at": "2026-03-04T00:00:00Z",
                    "outcome_end": "2026-03-20T00:00:00Z",
                    "outcome_known_at": "2026-03-21T00:00:00Z",
                },
            ],
        },
    )
    assert split_resp.status_code == 200, split_resp.text
    split_data = split_resp.json()
    assert split_data["train"] == ["tr_ok"]
    assert split_data["validation"] == ["val_ok"]
    assert split_data["holdout"] == ["ho_ok"]
    assert split_data["excluded"] == [{"reference": "tr_leak", "reason": "future_input"}]

    # 4. Compare & series-changes endpoints (including scope mismatch 403)
    obs_left = {
        "key": {
            "scope": "acct-a",
            "subject": "600519.SH",
            "metric": "roe",
            "source_kind": "disclosed",
            "source": "cninfo",
        },
        "period": "2025-12-31",
        "definition": "roe.ttm.v1",
        "unit": "ratio",
        "value": "0.30",
        "evidence": {
            "revision": "r1",
            "published_at": "2026-03-20T00:00:00Z",
            "known_at": "2026-03-20T01:00:00Z",
        },
        "historical_vintage": True,
    }
    obs_right = {
        **obs_left,
        "key": {**obs_left["key"], "source_kind": "vendor", "source": "wind"},
        "value": "0.32",
    }
    cmp_ok = client.post(
        "/api/research/analytics/compare",
        headers=act,
        json={"scope": "acct-a", "left": obs_left, "right": obs_right},
    )
    assert cmp_ok.status_code == 200, cmp_ok.text
    assert cmp_ok.json()["compatible"] is True
    assert cmp_ok.json()["delta"] == "0.02"

    cmp_denied = client.post(
        "/api/research/analytics/compare",
        headers=act,
        json={"scope": "acct-b", "left": obs_left, "right": obs_right},
    )
    assert cmp_denied.status_code == 403

    obs_next = {**obs_right, "period": "2026-03-31", "definition": "roe.weighted.v2"}
    series_resp = client.post(
        "/api/research/analytics/series-changes",
        headers=act,
        json={"scope": "acct-a", "rows": [obs_left, obs_next]},
    )
    assert series_resp.status_code == 200, series_resp.text
    assert series_resp.json()["count"] == 1
    assert "definition" in series_resp.json()["changes"][0]["fields"]

    # 5. Cross-sectional factor review endpoint
    factor_resp = client.post(
        "/api/research/analytics/factors/review",
        headers=act,
        json={
            "definition": {
                "factor_id": "mom_20d",
                "name": "20日动量",
                "category": "momentum",
                "direction": "positive",
                "version": "v1",
                "horizon_days": 20,
            },
            "purpose": "forward_return",
            "sample_version": "univ-2026-01",
            "signal_at": "2026-01-10T00:00:00Z",
            "evaluated_at": "2026-02-10T00:00:00Z",
            "rows": [
                {
                    "subject": "000001.SZ",
                    "value": 1.0,
                    "available_at": "2026-01-09T00:00:00Z",
                    "target": 0.01,
                    "target_start": "2026-01-10T00:00:00Z",
                    "target_end": "2026-01-30T00:00:00Z",
                    "target_known_at": "2026-01-31T00:00:00Z",
                },
                {
                    "subject": "000002.SZ",
                    "value": 2.0,
                    "available_at": "2026-01-09T00:00:00Z",
                    "target": 0.02,
                    "target_start": "2026-01-10T00:00:00Z",
                    "target_end": "2026-01-30T00:00:00Z",
                    "target_known_at": "2026-01-31T00:00:00Z",
                },
                {
                    "subject": "000003.SZ",
                    "value": 3.0,
                    "available_at": "2026-01-09T00:00:00Z",
                    "target": 0.03,
                    "target_start": "2026-01-10T00:00:00Z",
                    "target_end": "2026-01-30T00:00:00Z",
                    "target_known_at": "2026-01-31T00:00:00Z",
                },
                {
                    "subject": "000004.SZ",
                    "value": 4.0,
                    "available_at": "2026-01-11T00:00:00Z",
                    "target": 0.04,
                    "target_start": "2026-01-10T00:00:00Z",
                    "target_end": "2026-01-30T00:00:00Z",
                    "target_known_at": "2026-01-31T00:00:00Z",
                },
            ],
        },
    )
    assert factor_resp.status_code == 200, factor_resp.text
    fdata = factor_resp.json()
    assert fdata["sample_size"] == 3
    assert abs(fdata["ic"] - 1.0) < 1e-9
    assert fdata["excluded"] == [{"subject": "000004.SZ", "reason": "factor_late"}]

    # 6. Revision impact DAG planning endpoint
    ctx = {"scope": "acct-a", "as_of": "2026-05-01T00:00:00Z", "universe": "csi300"}
    n_profit = {
        "context": ctx,
        "key": {
            "subject": "600519.SH",
            "period": "2025-12-31",
            "operation": "net_profit",
            "version": "1.0.0",
            "basis": "consolidated",
        },
    }
    n_roe = {
        "context": ctx,
        "key": {
            "subject": "600519.SH",
            "period": "2025-12-31",
            "operation": "roe_ttm",
            "version": "1.0.0",
            "basis": "consolidated",
        },
    }
    impact_resp = client.post(
        "/api/research/analytics/impact",
        headers=act,
        json={
            "context": ctx,
            "graph": [
                {"node": n_profit, "depends_on": []},
                {"node": n_roe, "depends_on": [n_profit]},
            ],
            "changed": [n_profit],
        },
    )
    assert impact_resp.status_code == 200, impact_resp.text
    assert [row["target"]["operation"] for row in impact_resp.json()["affected"]] == [
        "net_profit",
        "roe_ttm",
    ]

    # 7. Score trace & replay endpoints (plus tamper 409 and scope mismatch 403)
    preview_body = {
        "subject": "600519.SH",
        "subject_type": "company",
        "method_id": "quality_v1",
        "version": "1.0.0",
        "methods": [
            {
                "method_id": "quality_v1",
                "version": "1.0.0",
                "dimension": "盈利质量",
                "applies_to": "company",
                "missing": "require_all",
                "limitations": "仅研究试算",
                "components": [
                    {
                        "metric_id": "roic",
                        "metric_version": "1.0.0",
                        "unit": "ratio",
                        "weight": 1.0,
                        "lower": 0.0,
                        "upper": 0.5,
                        "direction": "higher",
                    }
                ],
            }
        ],
        "current": {
            "period": "2025-12-31",
            "observations": [
                {
                    "metric_id": "roic",
                    "metric_version": "1.0.0",
                    "unit": "ratio",
                    "value": 0.25,
                    "source_ref": "cninfo:2025",
                    "input_version": "v1",
                }
            ],
        },
    }
    trace_resp = client.post(
        "/api/research/analytics/scores/trace",
        headers=act,
        json={"scope": "acct-a", "preview": preview_body},
    )
    assert trace_resp.status_code == 200, trace_resp.text
    tr = trace_resp.json()
    replay_ok = client.post(
        "/api/research/analytics/scores/replay",
        headers=act,
        json={
            "scope": "acct-a",
            "trace_scope": tr["scope"],
            "request": tr["request"],
            "result": tr["result"],
            "implementation": tr["implementation"],
            "digest": tr["digest"],
        },
    )
    assert replay_ok.status_code == 200, replay_ok.text
    assert replay_ok.json()["verified"] is True
    assert replay_ok.json()["result"]["current"]["score"] == 50.0

    replay_denied = client.post(
        "/api/research/analytics/scores/replay",
        headers=act,
        json={
            "scope": "acct-other",
            "trace_scope": tr["scope"],
            "request": tr["request"],
            "result": tr["result"],
            "implementation": tr["implementation"],
            "digest": tr["digest"],
        },
    )
    assert replay_denied.status_code == 403

    # 8. Historical NAV drawdown endpoint
    nav_key = {
        "scope": "acct-a",
        "subject": "fund-1",
        "metric": "nav",
        "source_kind": "vendor",
        "source": "wind",
    }
    t0 = "2026-01-01T00:00:00+00:00"
    t1 = "2026-01-02T00:00:00+00:00"
    t2 = "2026-01-03T00:00:00+00:00"
    nav_resp = client.post(
        "/api/research/analytics/nav-history/drawdown",
        headers=act,
        json={
            "scope": "acct-a",
            "key": nav_key,
            "basis": "unit_nav",
            "currency": "CNY",
            "prior": t0,
            "window": [t1, t2],
            "as_of": "2026-01-05T00:00:00Z",
            "version": "1.0.0",
            "rows": [
                {
                    "key": nav_key,
                    "period": t0,
                    "definition": "unit_nav",
                    "unit": "CNY",
                    "value": "100",
                    "evidence": {"revision": "n0", "published_at": t0, "known_at": t0},
                    "historical_vintage": True,
                },
                {
                    "key": nav_key,
                    "period": t1,
                    "definition": "unit_nav",
                    "unit": "CNY",
                    "value": "80",
                    "evidence": {"revision": "n1", "published_at": t1, "known_at": t1},
                    "historical_vintage": True,
                },
                {
                    "key": nav_key,
                    "period": t2,
                    "definition": "unit_nav",
                    "unit": "CNY",
                    "value": "90",
                    "evidence": {"revision": "n2", "published_at": t2, "known_at": t2},
                    "historical_vintage": True,
                },
            ],
        },
    )
    assert nav_resp.status_code == 200, nav_resp.text
    assert abs(nav_resp.json()["loss_ratio"] - 0.2) < 1e-12

    # 9. Trial family audit endpoint
    trials_resp = client.post(
        "/api/research/analytics/trials/audit",
        headers=act,
        json={
            "scope": "acct-a",
            "family": "mom-grid",
            "expected": ["t1", "t2"],
            "records": [
                {
                    "scope": "acct-a",
                    "family": "mom-grid",
                    "reference": "t1",
                    "parameters": {"window": "20"},
                    "benchmark": "csi300",
                    "cost_model": "cn_15bps",
                    "outcome": "selected",
                    "summary": "pass",
                    "reason": "best_sharpe",
                    "holdout_uses": ["ho-2025"],
                },
                {
                    "scope": "acct-a",
                    "family": "mom-grid",
                    "reference": "t_extra",
                    "parameters": {"window": "30"},
                    "benchmark": "csi300",
                    "cost_model": "cn_15bps",
                    "outcome": "eliminated",
                    "summary": "reused",
                    "reason": "overfit",
                    "holdout_uses": ["ho-2025"],
                },
            ],
        },
    )
    assert trials_resp.status_code == 200, trials_resp.text
    tdata = trials_resp.json()
    assert tdata["selected"] == ["t1"]
    assert tdata["missing"] == ["t2"]
    assert tdata["unplanned"] == ["t_extra"]
    assert tdata["reused"] == ["ho-2025"]

    # 10. Consolidated TTM ROE trace endpoint
    pub = datetime(2026, 4, 20, 8, 0, tzinfo=UTC).isoformat()
    known = datetime(2026, 4, 20, 9, 0, tzinfo=UTC).isoformat()
    roe_resp = client.post(
        "/api/research/analytics/roe/trace",
        headers=act,
        json={
            "definition": ROE_TTM_DEFINITION,
            "period": date(2025, 12, 31).isoformat(),
            "as_of": datetime(2026, 5, 1, 0, 0, tzinfo=UTC).isoformat(),
            "rows": [
                {
                    "scope": "acct-a",
                    "subject": "600519.SH",
                    "source": "cninfo",
                    "version_id": "v1",
                    "business_date": "2024-12-31",
                    "metric_key": "parent_equity",
                    "value_num": "100",
                    "currency": "CNY",
                    "unit_scale": "yuan",
                    "statement_basis": "consolidated",
                    "published_at": pub,
                    "known_at": known,
                },
                {
                    "scope": "acct-a",
                    "subject": "600519.SH",
                    "source": "cninfo",
                    "version_id": "v2",
                    "business_date": "2025-12-31",
                    "metric_key": "parent_equity",
                    "value_num": "100",
                    "currency": "CNY",
                    "unit_scale": "yuan",
                    "statement_basis": "consolidated",
                    "published_at": pub,
                    "known_at": known,
                },
                {
                    "scope": "acct-a",
                    "subject": "600519.SH",
                    "source": "cninfo",
                    "version_id": "v3",
                    "business_date": "2025-12-31",
                    "metric_key": "parent_net_profit_ytd",
                    "value_num": "25",
                    "currency": "CNY",
                    "unit_scale": "yuan",
                    "statement_basis": "consolidated",
                    "published_at": pub,
                    "known_at": known,
                },
            ],
        },
    )
    assert roe_resp.status_code == 200, roe_resp.text
    assert abs(roe_resp.json()["ratio"] - 0.25) < 1e-12
    assert roe_resp.json()["input_count"] == 3
