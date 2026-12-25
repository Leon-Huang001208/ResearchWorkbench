"""Frozen validation family, overlapping episodes and matched-control regressions."""

import unittest
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

import pytest

from app.research_web.analytics_comparison import compare_values, series_changes
from app.research_web.analytics_factors import FactorPair, review_factor
from app.research_web.analytics_history import Calculation, Execution, Observation, review_history
from app.research_web.analytics_impact import (
    CalculationContext,
    CalculationKey,
    Dependency,
    revision_impact,
)
from app.research_web.analytics_revisions import SeriesKey, Vintage, select_vintages
from app.research_web.event_studies.contracts import Calendar, Session, StudyError
from app.research_web.event_studies.research import (
    independent_episodes,
    matched_controls,
    window_returns,
)
from app.research_web.event_studies.validation import assess, bootstrap_family, sample_gaps
from core.contracts.factors import FactorDefinition
from tests.research_web.test_event_studies import calendar


class ValidationTests(unittest.TestCase):
    def days(self, years=4):
        first = date(2020, 1, 1)
        return [
            (first + timedelta(days=i)).isoformat()
            for i in range(years * 366)
            if (first + timedelta(days=i)).weekday() < 5
        ]

    def test_sample_statuses_are_distinct_and_missing_data_precedes_statistics(self):
        days = self.days()
        result = assess(
            {
                "no_data": {"days": [], "data_gaps": ["no_pit"]},
                "small": {"days": days[:40], "data_gaps": []},
            }
        )
        self.assertEqual(result["no_data"]["status"], "DATA_INELIGIBLE")
        self.assertEqual(result["small"]["status"], "INSUFFICIENT_SAMPLE")

    def test_event_requires_independent_episodes_in_five_years(self):
        days = self.days(6)
        episodes = [{"id": f"event-{i}", "year": 2020 + i % 5} for i in range(20)]
        self.assertEqual(sample_gaps(days, event_episodes=episodes, event=True), [])
        self.assertTrue(
            sample_gaps(days, event_episodes=[{"id": "one", "year": 2020}] * 20, event=True)
        )

    def test_holm_counts_failed_candidates_and_stress_vetoes(self):
        good = {"sharpe": 1.0, "cagr": 0.1, "max_drawdown": 0.1}
        base = {"sharpe": 0.5, "cagr": 0.09, "max_drawdown": 0.2}
        trial = {
            "days": self.days(),
            "data_gaps": [],
            "bootstrap": {"p_value": 0.02},
            "normal": {"strategy": good, "comparator": base},
            "stress": {"strategy": good, "comparator": base},
        }
        self.assertEqual(assess({"x": trial})["x"]["status"], "VALIDATED")
        family = {
            "x": trial,
            "failed1": {"data_gaps": ["missing"]},
            "failed2": {"data_gaps": ["missing"]},
        }
        self.assertEqual(assess(family)["x"]["status"], "VALIDATION_FAILED")
        trial["stress"]["strategy"] = {**good, "max_drawdown": 0.3}
        self.assertIn("stress_drawdown_worse", assess({"x": trial})["x"]["reasons"])

    def test_overlaps_are_single_statistical_episode(self):
        windows = [
            {"start": "2024-01-01", "end": "2024-01-10", "episode": "war"},
            {"start": "2024-01-09", "end": "2024-01-20", "episode": "policy"},
            {"start": "2024-02-01", "end": "2024-02-02", "episode": "other"},
        ]
        groups = independent_episodes(windows)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["id"], "policy|war")

    def test_reopening_gap_uses_open_not_close(self):
        result = window_returns(
            [
                {
                    "rule": "reopening_gap",
                    "start": "2024-01-01",
                    "end": "2024-01-03",
                    "start_price": "close",
                    "end_price": "open",
                }
            ],
            [
                {"day": "2024-01-01", "close": "100"},
                {"day": "2024-01-03", "open": "105", "close": "90"},
            ],
        )
        self.assertEqual(result[0]["return"], "0.05")

    def test_control_selection_never_ranks_future_return(self):
        days = self.days(1)[:120]
        rows = [{"day": day, "close": str(100 + i)} for i, day in enumerate(days)]
        window = {"rule": "event_post_5", "start": days[70], "end": days[75], "episode": "e"}
        a = matched_controls([window], rows)
        chosen = days.index(a[0]["control_start"])
        self.assertLessEqual(chosen, len(days) - 6)
        # Changing only the matched future endpoint must not change matching.
        rows[chosen + 5]["close"] = "100000"
        b = matched_controls([window], rows)
        # An earlier candidate's future may enter a later candidate's past.
        # Freeze the candidate universe to earlier windows for a decisive check.
        self.assertEqual(a[0]["control_start"], b[0]["control_start"])

    def test_bootstrap_rejects_nonfinite_data(self):
        with self.assertRaisesRegex(StudyError, "nonfinite"):
            bootstrap_family(
                {"x": {"days": ["2024-01-01"], "strategy": [float("nan")], "comparator": [0.0]}}
            )

    def test_paired_identical_strategies_cannot_be_significant(self):
        days = self.days(1)[:80]
        values = [0.001 if i % 3 else -0.001 for i in range(len(days))]
        result = bootstrap_family(
            {
                "a": {"days": days, "strategy": values, "comparator": values},
                "b": {"days": days, "strategy": values, "comparator": values},
            }
        )
        self.assertIsNone(result["a"]["p_value"])
        self.assertEqual(result["a"]["difference"], 0.0)
        self.assertEqual(result["a"], result["b"])

    def test_capture_timestamp_never_supplies_calendar_announcement(self):
        cal = calendar(80)
        self.assertIsNone(cal.sessions[0].known_at)
        self.assertIsNone(cal.announcement_known_at)
        with self.assertRaises(ValueError):
            Session(**{**cal.sessions[0].model_dump(), "known_at": "2020-01-01T00:00:00Z"})
        with self.assertRaises(ValueError):
            Calendar(**{**cal.model_dump(), "announcement_known_at": "2020-01-01T00:00:00Z"})


class HistoryReviewTests(unittest.TestCase):
    signal = datetime.fromisoformat("2021-04-01T09:30:00+08:00")
    prior = Observation("annual@1", signal - timedelta(days=1), signal)
    rolling = Calculation("rolling", signal.astimezone(UTC))

    def test_late_disclosure_and_fitted_parameters_are_independent(self):
        late = Observation("annual@2", self.signal.replace(day=25), None)
        fitted = Calculation("normalization", datetime(2025, 12, 31, tzinfo=UTC))
        for rows, steps, stage, ref in (
            ([late], [self.rolling], "data", "annual@2"),
            ([self.prior], [fitted], "calculation", "normalization"),
        ):
            result = review_history(self.signal, rows, steps)
            self.assertEqual(result.status, "future_information")
            self.assertEqual((result.findings[0].stage, result.findings[0].reference), (stage, ref))
            self.assertFalse(result.formal_backtest_eligible)
        both = review_history(self.signal, [late], [fitted])
        self.assertEqual(
            [i.field for i in both.findings],
            ["published_at", "known_at", "latest_input_at", "execution"],
        )

    def test_system_clock_is_checked_even_for_published_revisions(self):
        latest = self.signal + timedelta(microseconds=1)
        row = Observation("annual@3", self.signal, latest)
        result = review_history(self.signal, [self.prior, row], [self.rolling])
        self.assertEqual(result.findings[0].field, "known_at")
        self.assertEqual(result.findings[0].observed_at, latest.astimezone(UTC))
        self.assertEqual(result.status, "future_information")

    def test_version_binding_uses_only_named_inputs_and_absolute_instants(self):
        earlier = self.signal - timedelta(seconds=1)
        row = Observation("annual@0", earlier, earlier.astimezone(UTC))
        step = Calculation("fit", earlier, ("annual@0",))
        trade = Execution(self.signal, self.signal, True, True, True)
        result = review_history(self.signal, [row, self.prior, row], [step], trade)
        self.assertEqual(result.findings, ())
        self.assertFalse(result.formal_backtest_eligible)
        bound = replace(step, input_revisions=("annual@1", "annual@2"))
        issues = review_history(self.signal, [row, self.prior], [bound], trade).findings
        self.assertEqual(
            [(i.reference, i.input_revision, i.reason) for i in issues],
            [("fit", "annual@1", "after_latest_input"), ("fit", "annual@2", "revision_missing")],
        )

    def test_inverted_clock_and_conflicting_versions_cannot_hide_future_inputs(self):
        later = self.signal + timedelta(microseconds=1)
        row = Observation("annual@2", later, self.signal)
        step = Calculation("normalize", self.signal, ("annual@2",))
        result = review_history(self.signal, [row], [step])
        self.assertEqual(result.status, "future_information")
        self.assertEqual(
            [i.reason for i in result.findings[:-1]],
            ["future_information", "before_publication", "invalid_input_clock"],
        )
        inverted = replace(row, published_at=self.signal, known_at=self.prior.published_at)
        self.assertEqual(
            review_history(self.signal, [inverted], [self.rolling]).findings[0].reason,
            "before_publication",
        )
        for rows, refs, reason in (
            (
                [self.prior, replace(self.prior, known_at=self.prior.published_at)],
                (self.prior.revision,),
                "ambiguous_revision",
            ),
            ([row, inverted], (row.revision,), "ambiguous_revision"),
            ([inverted, row], (row.revision,), "ambiguous_revision"),
            ([replace(row, known_at=None)], (row.revision,), "invalid_input_clock"),
            ([row], (), "no_evidence"),
        ):
            result = review_history(self.signal, rows, [replace(step, input_revisions=refs)])
            self.assertEqual(
                [i.reason for i in result.findings if i.stage == "calculation"], [reason]
            )

    def test_missing_or_naive_evidence_never_certifies_history(self):
        naive = self.signal.replace(tzinfo=None)
        with self.assertRaisesRegex(ValueError, "signal_timezone_required"):
            review_history(naive, [], [])
        empty = review_history(self.signal, [], [])
        self.assertEqual([i.stage for i in empty.findings], ["data", "calculation", "execution"])
        result = review_history(
            self.signal, [Observation(" ", None, naive)], [Calculation("", None)]
        )
        self.assertEqual(result.status, "unverified")
        self.assertEqual([i.reason for i in result.findings].count("unknown_time"), 3)
        self.assertEqual([i.reason for i in result.findings].count("no_evidence"), 3)

    def test_repeated_wall_clock_hour_uses_absolute_instants(self):
        first = datetime(2021, 11, 7, 1, 30, tzinfo=ZoneInfo("America/New_York"))
        later = first.replace(fold=1)
        result = review_history(first, [self.prior], [Calculation("fit", later)])
        self.assertEqual(result.status, "future_information")

    def test_execution_is_ordered_separately_from_signal_inputs(self):
        order = self.signal + timedelta(minutes=1)
        valid = Execution(order, order + timedelta(minutes=1), True, True, True)
        result = review_history(self.signal, [self.prior], [self.rolling], valid)
        self.assertEqual(result.findings, ())
        self.assertEqual(result.status, "unverified")
        self.assertFalse(result.formal_backtest_eligible)
        invalid = Execution(order, self.signal, False, None, False)
        blocked = review_history(self.signal, [self.prior], [self.rolling], invalid)
        self.assertEqual(
            [(i.field, i.reason) for i in blocked.findings],
            [
                ("fill_at", "before_order"),
                ("tradable", "not_satisfied"),
                ("costs_included", "no_evidence"),
                ("slippage_included", "not_satisfied"),
            ],
        )
        early = Execution(self.signal - timedelta(seconds=1), None, True, True, True)
        findings = review_history(self.signal, [], [], early).findings
        self.assertEqual([i.reason for i in findings[-2:]], ["before_signal", "unknown_time"])


@dataclass(frozen=True)
class Key:
    scope: str = "desk"
    subject: str = "ABC"
    metric: str = "roe"
    source_kind: str = "computed"
    source: str = "local"
    formula_version: str | None = "v1"


NOW = datetime(2025, 5, 1, tzinfo=UTC)
ORIGINAL = Observation("r1", NOW, NOW)


@dataclass(frozen=True)
class Value:
    key: Key = Key()
    period: str = "2024"
    definition: str = "simple_parent_equity"
    unit: str = "ratio"
    value: Decimal = Decimal("0.3448")
    evidence: Observation = ORIGINAL
    historical_vintage: bool = True


def test_different_sources_retain_original_evidence_and_delta_direction():
    a = Value()
    b = replace(
        a,
        key=Key(source_kind="vendor", source="V", formula_version="release3"),
        value=Decimal("0.3452"),
        evidence=Observation("r2", NOW, NOW),
    )
    with localcontext() as ctx:
        ctx.prec = 1
        result = compare_values(a, b, scope="desk")
    assert result.left is a and result.right is b
    assert result.delta == Decimal("0.0004")
    assert compare_values(b, a, scope="desk").delta == Decimal("-0.0004")


def test_semantics_precede_numbers():
    a = Value()
    b = replace(
        a,
        key=Key(source_kind="disclosed", source="issuer", formula_version=None),
        definition="weighted",
        unit="pct",
        value=Decimal("NaN"),
    )
    result = compare_values(a, b, scope="desk")
    assert result.incompatible == ("definition", "unit") and result.delta is None
    for row, reason in [
        (replace(a, key=Key(formula_version="v2")), "formula_version"),
        (replace(a, period="2023"), "period"),
        (replace(a, historical_vintage=False), "historical_vintage"),
        (replace(a, key=Key(subject="DEF")), "subject"),
    ]:
        assert compare_values(a, row, scope="desk").incompatible == (reason,)


def test_invalid_identity_and_nonfinite_values():
    a = Value()
    with pytest.raises(PermissionError):
        compare_values(a, replace(a, key=Key(scope="private")), scope="desk")
    for bad in (
        replace(a, key=Key(formula_version=None)),
        replace(a, evidence=Observation("", NOW, NOW)),
        replace(a, key=Key(source_kind="unknown")),
    ):
        with pytest.raises(ValueError, match="identity_invalid"):
            compare_values(a, bad, scope="desk")
    for raw in ("sNaN", "Infinity", "1e9999"):
        with pytest.raises(ValueError, match="value_invalid"):
            compare_values(a, replace(a, value=Decimal(raw)), scope="desk")


def test_series_reports_changes_across_gaps_without_treating_new_revisions_as_definition_changes():
    a = Value()
    b = replace(a, period="2025", evidence=Observation("r2", NOW, NOW))
    c = replace(
        b,
        period="2027",
        key=Key(source_kind="vendor", source="V", formula_version=None),
        definition="weighted",
    )
    (change,) = series_changes(iter([a, b, c]), scope="desk")
    assert (change.previous_period, change.period) == ("2025", "2027")
    assert change.fields == ("source_kind", "source", "definition", "formula_version")
    for invalid in (a, replace(b, key=Key(metric="roa"))):
        with pytest.raises(ValueError, match="series_invalid"):
            series_changes([a, invalid], scope="desk")


CTX = CalculationContext("desk", datetime(2026, 6, 30, tzinfo=UTC), "A+B")


def key(subject, year, operation, context=CTX):
    parameters = (("window", "3"),) if operation == "rolling" else ()
    return Dependency(
        context, CalculationKey(subject, str(year), operation, "v1", "consolidated", parameters)
    )


def _citation_inputs():
    from app.research_web.analytics_impact import BoundInput, InputProof

    ctx = replace(CTX, snapshot="approved-7")
    score = BoundInput(key("B", 2025, "score", ctx), ("analytics", "score-B", "s1"))
    rank = BoundInput(key("sector", 2025, "rank", ctx), ("analytics", "rank", "r1"))
    old = BoundInput(key("A", 2025, "profit", ctx), ("data", "issuer/A/2025/profit", "v1"))
    return (
        ctx,
        score,
        rank,
        old,
        {
            score: InputProof((rank,), True),
            rank: InputProof((old,), True),
            old: InputProof((), True, leaf=True),
        },
    )


def test_citation_lineage_tracks_source_version_through_peer_ranking():
    from app.research_web.analytics_impact import InputProof, citation_lineage

    ctx, score, rank, old, graph = _citation_inputs()
    trace = citation_lineage(score, graph, context=ctx)
    assert trace.complete and trace.upstream == (rank.source, old.source)
    assert citation_lineage(old, graph, context=ctx).upstream == ()
    new = replace(old, source=(*old.source[:2], "v2"))
    revised = replace(rank, source=(*rank.source[:2], "r2"))
    latest = replace(score, source=(*score.source[:2], "s2"))
    graph.update(
        {latest: InputProof((revised,), True), revised: InputProof((new,), True), new: graph[old]}
    )
    current = citation_lineage(latest, graph, context=ctx)
    assert current.complete and current.upstream == (revised.source, new.source)
    assert citation_lineage(score, graph, context=ctx) == trace
    del graph[rank]
    broken = citation_lineage(score, graph, context=ctx)
    assert not broken.complete and broken.upstream == (rank.source,)


def test_citation_lineage_never_excludes_on_partial_or_foreign_evidence():
    from app.research_web.analytics_impact import InputProof, citation_lineage

    ctx, score, rank, old, graph = _citation_inputs()
    other = replace(ctx, scope="other")
    foreign = replace(
        old, dependency=replace(old.dependency, context=other), source=("data", "private", "v1")
    )
    blank = replace(old, source=(*old.source[:2], ""))
    for proof in (
        InputProof((), True),
        InputProof((score,), True),
        InputProof((old,), False),
        InputProof((foreign,), True),
        InputProof((blank,), True),
        InputProof((old,), True, leaf=True),
    ):
        result = citation_lineage(score, {**graph, rank: proof}, context=ctx)
        assert not result.complete and foreign.source not in result.upstream
    partial = citation_lineage(
        score, {**graph, rank: InputProof((old, foreign), True)}, context=ctx
    )
    assert not partial.complete and partial.upstream == (rank.source, old.source)
    for context in (other, replace(ctx, snapshot=None), replace(ctx, snapshot="approved-8")):
        result = citation_lineage(score, graph, context=context)
        assert not result.complete and result.upstream is None
    assert citation_lineage(score, {}, context=ctx).upstream is None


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


SIGNAL = datetime(2026, 1, 1, tzinfo=UTC)
END = SIGNAL + timedelta(days=5)
DEF = FactorDefinition(factor_id="quality", name="quality", category="quality", horizon_days=5)
ROWS = tuple(
    FactorPair(str(i), v, SIGNAL, i / 100, SIGNAL, END, END) for i, v in enumerate([1, 1, 2, 3])
)


def review(rows, purpose="forward_return", definition=DEF):
    return review_factor(
        definition, rows, purpose=purpose, signal_at=SIGNAL, evaluated_at=END, sample_version="u1"
    )


def test_forward_ties_use_average_rank_and_preserve_raw_sign():
    result = review(ROWS)
    assert result == review(ROWS[::-1])
    assert result.rank_ic == pytest.approx(0.9**0.5)
    assert result.ic == pytest.approx(3.5 / (2.75 * 5) ** 0.5)
    assert result.horizon_days == 5 and result.exposure_correlation is None
    assert review([replace(r, value=-r.value) for r in ROWS]).ic == pytest.approx(-result.ic)


def test_exposure_is_contemporaneous_and_not_a_return_ic():
    rows = [replace(r, target_end=SIGNAL, target_known_at=SIGNAL, target=r.value) for r in ROWS]
    result = review(rows, "risk_exposure")
    assert result.exposure_correlation == pytest.approx(1)
    assert result.ic is result.rank_ic is result.horizon_days is None
    assert review(rows).coverage == review(ROWS, "risk_exposure").coverage == 0


def test_late_or_missing_data_stays_in_denominator():
    bad = [
        replace(ROWS[0], subject="A", available_at=END),
        replace(ROWS[0], subject="B", value=None),
        replace(ROWS[0], subject="C", target_known_at=END + timedelta(microseconds=1)),
        replace(ROWS[0], subject="D", target=None),
    ]
    result = review([*ROWS, *bad])
    assert result.coverage == 0.5 and result.sample_size == 4
    assert result.excluded == (
        ("A", "factor_late"),
        ("B", "factor_missing"),
        ("C", "target_unavailable"),
        ("D", "target_missing"),
    )
    assert result.ic == review(ROWS).ic


def test_zero_is_distinct_from_unknown():
    assert review(ROWS[:2]).reason == "insufficient_pairs"
    flat = review([replace(r, value=0) for r in ROWS])
    assert flat.reason == "constant_series" and flat.ic is flat.rank_ic is None
    zero = review(
        [
            replace(r, value=x, target=y)
            for r, x, y in zip(ROWS, [-1, 1, 1, -1], [-1, -1, 1, 1], strict=True)
        ]
    )
    assert zero.ic == zero.rank_ic == 0 and zero.reason is None


def test_bad_universe_clock_and_invalid_values_fail_closed():
    for rows in (
        [],
        [*ROWS, ROWS[0]],
        [replace(ROWS[0], available_at=SIGNAL.replace(tzinfo=None))],
        [replace(ROWS[0], target=float("inf"))],
    ):
        with pytest.raises(ValueError):
            review(rows)
    with pytest.raises(ValueError, match="horizon_missing"):
        review(ROWS, definition=DEF.model_copy(update={"horizon_days": None}))


def test_scale_cannot_turn_correlation_into_a_false_zero():
    for scale in (1e-200, 1e-100, 1e100, 1e200):
        rows = [replace(r, value=r.value * scale, target=r.target * scale) for r in ROWS]
        assert review(rows).ic == pytest.approx(3.5 / (2.75 * 5) ** 0.5)


def test_delayed_history_and_overlapping_returns_are_not_forward_returns():
    before = SIGNAL - timedelta(microseconds=1)
    for row in (
        replace(ROWS[0], target_start=before, target_end=SIGNAL),
        replace(ROWS[0], target_start=before),
        replace(ROWS[0], target_known_at=SIGNAL),
        replace(ROWS[0], target_start=END),
    ):
        assert review([row]).excluded == (("0", "target_clock_mismatch"),)
    assert review([replace(ROWS[0], target_start=None)]).excluded == (("0", "target_missing"),)


def test_factor_nearly_constant_series_preserves_offset():
    for sign in (1, -1):
        rows = [replace(r, value=sign, target=sign) for r in ROWS[:3]]
        neighbor = sign * 1.0000000000000002
        rows[1] = replace(rows[1], target=neighbor)
        rows[2] = replace(rows[2], value=neighbor)
        result = review(rows)
        assert result.ic == pytest.approx(-0.5)
        assert result.rank_ic == pytest.approx(-0.5)


def test_factor_rejects_lossy_integer_ranks():
    for field in ("value", "target"):
        with pytest.raises(ValueError, match="factor_integer_precision"):
            review([replace(r, **{field: 2**53 + i}) for i, r in enumerate(ROWS)])


def test_factor_revalidates_copied_definition():
    with pytest.raises(ValueError, match="horizon_days"):
        review(ROWS, definition=DEF.model_copy(update={"horizon_days": -1}))


class VintageSelectionTests(unittest.TestCase):
    def setUp(self):
        self.key = SeriesKey("desk", "ABC", "roe", "computed", "local", "1")
        self.original = Vintage(
            self.key,
            "FY",
            "simple",
            "ratio",
            Decimal("0.1"),
            Observation("a", self.at(3), self.at(4)),
            True,
        )
        self.revised = replace(
            self.original, value=Decimal("0.2"), evidence=Observation("b", self.at(5), self.at(7))
        )

    @staticmethod
    def at(month):
        return datetime(2025, month, 1, tzinfo=UTC)

    def query(self, *rows, **kwargs):
        params = {
            "key": self.key,
            "periods": ["FY"],
            "definition": "simple",
            "unit": "ratio",
            "as_of": self.at(6),
            "clock": "system",
        }
        return select_vintages(iter(rows), **(params | kwargs))

    def test_clock_controls_revision_visibility_and_hides_future_receipt(self):
        a, b = self.original, self.revised
        self.assertEqual(self.query(b, a).points[0].selected, a)
        public = self.query(a, b, clock="publication", as_of=self.at(5))
        self.assertEqual(public.points[0].selected.evidence, Observation("b", self.at(5), None))
        self.assertFalse(public.formal_backtest_eligible)
        self.assertEqual(self.query(b, a, as_of=self.at(7)).points[0].selected, b)
        self.assertEqual(self.query(a, as_of=self.at(3)).coverage, (0, 1))
        late = replace(a, evidence=Observation("late", self.at(3), self.at(8)))
        self.assertEqual(self.query(late, b, as_of=self.at(8)).points[0].selected, b)
        april = replace(a, evidence=Observation("first", self.at(4).replace(day=25), self.at(5)))
        self.assertEqual(self.query(april, clock="publication", as_of=self.at(4)).coverage, (0, 1))

    def test_exact_identity_and_gaps_in_requested_order(self):
        a = self.original
        for change in (
            {"scope": "other"},
            {"subject": "XYZ"},
            {"source_kind": "vendor"},
            {"source": "another"},
            {"formula_version": "2"},
            {"metric": "roa"},
        ):
            self.assertEqual(
                self.query(replace(a, key=replace(self.key, **change))).coverage, (0, 1)
            )
        out = self.query(
            a, a, replace(a, period="Q1", historical_vintage=False), periods=iter(["Q1", "FY"])
        )
        self.assertEqual(out.coverage, (1, 2))
        self.assertEqual([(p.period, p.selected) for p in out.points], [("Q1", None), ("FY", a)])

    def test_latest_invalid_revision_never_restores_earlier_value(self):
        a, b = self.original, self.revised
        for row, reason in [
            (replace(b, definition="weighted"), "definition_changed"),
            (replace(b, unit="percent"), "definition_changed"),
            (replace(b, value=Decimal("sNaN")), "invalid_value"),
            (replace(b, evidence=replace(b.evidence, revision="")), "revision_missing"),
        ]:
            self.assertEqual(self.query(row, a, as_of=self.at(7)).points[0].reason, reason)
        conflict = replace(b, value=Decimal("0.4"))
        for rows in [(b, conflict), (conflict, b)]:
            self.assertEqual(
                self.query(*rows, as_of=self.at(7)).points[0].reason, "ambiguous_revision"
            )

    def test_unknown_times_and_invalid_queries(self):
        for t in (None, datetime(2025, 3, 1), self.at(2)):
            row = replace(self.original, evidence=Observation("x", self.at(3), t))
            self.assertEqual(self.query(row).coverage, (0, 1))
        for kw in (
            {"clock": "first_observed"},
            {"as_of": datetime(2025, 6, 1)},
            {"periods": ["FY", "FY"]},
            {"key": replace(self.key, formula_version=None)},
        ):
            with self.assertRaisesRegex(ValueError, "vintage_query_invalid"):
                self.query(**kw)

    def test_repeated_hour_compares_real_instants(self):
        first = datetime(2025, 11, 2, 1, 30, tzinfo=ZoneInfo("America/New_York"))
        second = first.replace(fold=1)
        row = replace(self.original, evidence=Observation("z", first, second))
        self.assertEqual(self.query(row, as_of=first).coverage, (0, 1))
        self.assertEqual(self.query(row, as_of=second).coverage, (1, 1))
