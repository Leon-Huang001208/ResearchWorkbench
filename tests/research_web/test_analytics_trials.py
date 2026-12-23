"""Experiment-family diagnostics on synthetic immutable references."""

from dataclasses import replace

import pytest

from app.research_web.analytics_trials import TrialRecord, audit_trials

winner = TrialRecord(
    "desk",
    "factor.v1",
    "a",
    (("window", "5"),),
    "index.v1",
    "fees.v2",
    "selected",
    "rank 1",
    "met target",
    ("2025.v1",),
)


def audit(*rows, expected=("a", "b", "c")):
    return audit_trials(iter(rows), scope="desk", family="factor.v1", expected=expected)


def test_all_attempts_count_even_when_failed_or_unplanned():
    failed = replace(
        winner,
        reference="b",
        outcome="failed",
        summary="timeout",
        reason="budget",
        holdout_uses=("2025.v1", "2025.v1"),
    )
    removed = replace(
        winner, reference="d", outcome="eliminated", reason="turnover", holdout_uses=("2025.v2",)
    )
    report = audit(removed, failed, winner)
    assert report == audit(winner, removed, failed)
    assert report.records == (winner, failed, removed)
    assert report.selected == ("a",) and report.missing == ("c",) and report.unplanned == ("d",)
    assert report.observed_uses == (("2025.v1", 3), ("2025.v2", 1)) and report.reused == (
        "2025.v1",
    )


def test_absent_unknown_and_unused_are_distinct():
    assert audit().missing == ("a", "b", "c")
    result = audit(
        replace(winner, holdout_uses=None), replace(winner, reference="b", holdout_uses=())
    )
    assert result.missing == ("c",) and result.unknown_usage == ("a",) and not result.observed_uses


def test_reject_context_mix_and_duplicate_references():
    for row in (replace(winner, scope="other"), replace(winner, family="factor.v2")):
        with pytest.raises(PermissionError):
            audit(winner, row)
    with pytest.raises(ValueError, match="duplicate"):
        audit(winner, winner)


def test_reject_ambiguous_or_incomplete_evidence():
    with pytest.raises(TypeError):
        audit(None)
    for plan in ((), ("a", "a"), (" a",), "abc"):
        with pytest.raises(ValueError):
            audit(expected=plan)
    for changes in [
        {"outcome": "unknown"},
        {"benchmark": ""},
        {"cost_model": " "},
        {"reason": ""},
        {"summary": ""},
        {"parameters": (("x", "1"), ("x", "2"))},
        {"holdout_uses": "2025"},
        {"holdout_uses": ("",)},
    ]:
        with pytest.raises(ValueError):
            audit(replace(winner, **changes))
