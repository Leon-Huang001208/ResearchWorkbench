"""Frozen validation family, overlapping episodes and matched-control regressions."""

import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.research_web.analytics_history import Calculation, Execution, Observation, review_history
from app.research_web.analytics_revisions import SeriesKey, Vintage, select_vintages
from app.research_web.event_studies.contracts import Calendar, Session, StudyError
from app.research_web.event_studies.research import (
    independent_episodes,
    matched_controls,
    window_returns,
)
from app.research_web.event_studies.validation import assess, bootstrap_family, sample_gaps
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
