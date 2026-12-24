"""Prevent lookahead across irregularly spaced research partitions."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.research_web.analytics_splits import ExperimentSample, split_experiment

START = datetime(2026, 1, 1, tzinfo=UTC)


def day(n):
    return START + timedelta(days=n)


def row(ref, signal, end, known):
    return ExperimentSample(ref, day(signal), day(signal), day(end), day(known))


def split(rows):
    return split_experiment(rows, validation_at=day(10), holdout_at=day(20), as_of=day(30))


class AnalyticsSplitsCases:
    def test_irregular_labels_cannot_cross_partitions_or_be_reassigned(self):
        rows = [
            row("a", 0, 2, 9),
            row("b", 1, 10, 11),
            row("c", 2, 4, 10),
            row("d", 10, 15, 19),
            row("e", 11, 20, 20),
            row("f", 12, 15, 21),
            row("g", 20, 25, 30),
        ]
        result = split(rows)
        assert result == split(reversed(rows))
        assert (result.train, result.validation, result.holdout) == (("a",), ("d",), ("g",))
        assert result.excluded == (
            ("b", "outcome_overlap"),
            ("c", "late_outcome"),
            ("e", "outcome_overlap"),
            ("f", "late_outcome"),
        )

    def test_missing_and_future_information_cannot_enter_samples(self):
        rows = [
            replace(row("a", 1, 3, 4), latest_input_at=day(2)),
            replace(row("b", 1, 3, 4), outcome_known_at=None),
            row("c", 2, 5, 4),
            row("d", 21, 29, 31),
            row("e", 31, 40, 40),
        ]
        result = split(rows)
        assert result.train == result.validation == result.holdout == ()
        assert result.excluded == (
            ("a", "future_input"),
            ("b", "missing_evidence"),
            ("c", "outcome_clock_invalid"),
            ("d", "outcome_unavailable"),
            ("e", "signal_unavailable"),
        )

    def test_boundary_is_an_instant_not_local_calendar_day(self):
        local = day(10).astimezone(timezone(timedelta(hours=-8)))
        before = local - timedelta(microseconds=1)
        early = replace(row("a", 0, 1, 2), outcome_known_at=before)
        assert split([early]).train == ("a",)
        assert split([replace(early, outcome_known_at=local)]).excluded == (("a", "late_outcome"),)

    def test_ambiguous_identity_or_time_fails_closed(self):
        a = row("a", 0, 1, 2)
        for rows in (
            [a, a],
            [replace(a, reference=" ")],
            [replace(a, signal_at=START.replace(tzinfo=None))],
        ):
            with pytest.raises(ValueError):
                split(rows)
        with pytest.raises(ValueError, match="boundaries_invalid"):
            split_experiment([a], validation_at=day(10), holdout_at=day(10), as_of=day(30))
