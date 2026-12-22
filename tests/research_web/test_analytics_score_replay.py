"""Replay the same synthetic observations as the score preview route."""

import json
from dataclasses import replace

import pytest

from app.research_web import analytics_score_replay as replay
from app.research_web.analytics_scores import ScorePreview
from tests.research_web.test_event_api import score_preview_request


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
