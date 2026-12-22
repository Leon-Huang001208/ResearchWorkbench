"""Revision propagation through rolling windows and cross-sectional scores."""

from dataclasses import replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.research_web.analytics_impact import (
    CalculationContext,
    CalculationKey,
    Dependency,
    revision_impact,
)

CTX = CalculationContext("desk", datetime(2026, 6, 30, tzinfo=UTC), "A+B")


def key(subject, year, operation, context=CTX):
    parameters = (("window", "3"),) if operation == "rolling" else ()
    return Dependency(
        context, CalculationKey(subject, str(year), operation, "v1", "consolidated", parameters)
    )


def test_profit_revision_affects_three_windows_and_both_companies_scores():
    graph = {}
    for year in range(2019, 2026):
        for company in "AB":
            graph[key(company, year, "profit")] = []
            if year >= 2021:
                graph[key(company, year, "rolling")] = [
                    key(company, y, "profit") for y in range(year - 2, year + 1)
                ]
        if year >= 2021:
            rank = key("sector", year, "rank")
            graph[rank] = [key(company, year, "rolling") for company in "AB"]
            for company in "AB":
                graph[key(company, year, "score")] = [rank, key(company, year, "rolling")]
    root = key("A", 2022, "profit")
    plan = revision_impact(graph, [root, root], context=CTX)
    assert revision_impact(dict(reversed(list(graph.items()))), [root], context=CTX) == plan
    expected = {root}
    for year in (2022, 2023, 2024):
        expected.update(
            [
                key("A", year, "rolling"),
                key("sector", year, "rank"),
                key("A", year, "score"),
                key("B", year, "score"),
            ]
        )
    assert len(plan) == len(expected) == 13
    assert {step.target for step in plan} == expected
    seen = set()
    for step in plan:
        assert set(step.causes) == set(graph[step.target]) & expected
        assert set(step.causes) <= seen
        seen.add(step.target)


def test_frozen_snapshots_and_other_contexts_are_isolated():
    root = key("A", 2022, "profit")
    for other in (
        replace(CTX, scope="other"),
        replace(CTX, universe="A"),
        replace(CTX, snapshot="frozen"),
        replace(CTX, as_of=CTX.as_of.replace(year=2027)),
    ):
        foreign = replace(root, context=other)
        assert not revision_impact({foreign: []}, [], context=CTX)
        with pytest.raises(ValueError, match="context_mismatch"):
            revision_impact({root: [foreign], foreign: []}, [root], context=CTX)
        with pytest.raises(ValueError, match="context_mismatch"):
            revision_impact({foreign: []}, [foreign], context=CTX)
    frozen = replace(CTX, snapshot="saved")
    with pytest.raises(ValueError, match="snapshot_frozen"):
        revision_impact({}, [], context=frozen)


def test_cycles_unknown_inputs_and_formula_versions_fail_closed():
    a = key("A", 2022, "profit")
    b = replace(a, key=replace(a.key, version="v2"))
    for graph, reason in [
        ({a: [b], b: [a]}, "cycle"),
        ({a: [b]}, "dependency_unknown"),
        ({b: []}, "revision_unknown"),
    ]:
        with pytest.raises(ValueError, match=reason):
            revision_impact(graph, [a], context=CTX)
    assert [s.target for s in revision_impact({a: [], b: []}, [a], context=CTX)] == [a]


def test_parameter_order_and_repeated_wall_clock_hour():
    a = key("A", 2022, "rolling").key
    args = (("window", "3"), ("scale", "ratio"))
    assert replace(a, parameters=args) == replace(a, parameters=args[::-1])
    with pytest.raises(ValueError, match="key_invalid"):
        replace(a, parameters=args + args)
    first = datetime(2025, 11, 2, 1, 30, tzinfo=ZoneInfo("America/New_York"))
    assert replace(CTX, as_of=first) != replace(CTX, as_of=first.replace(fold=1))
    with pytest.raises(ValueError, match="context_invalid"):
        replace(CTX, as_of=first.replace(tzinfo=None))


def test_multiple_revisions_share_one_consumer_and_keep_direct_causes():
    a, b = (key(company, 2022, "profit") for company in "AB")
    rank = key("sector", 2022, "rank")
    score = key("A", 2022, "score")
    graph = {score: [rank], rank: [b, a, b], b: [], a: []}
    plan = revision_impact(graph, [b, a, b], context=CTX)
    assert [(step.target, step.causes) for step in plan] == [
        (a, ()),
        (b, ()),
        (rank, (a, b)),
        (score, (rank,)),
    ]
    assert revision_impact(graph, [], context=CTX) == ()
    with pytest.raises(ValueError, match="context_invalid"):
        replace(CTX, scope=" ")
