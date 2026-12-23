"""Reconcile authorized experiment attempts against a frozen family manifest."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class TrialRecord:
    scope: str
    family: str
    reference: str
    parameters: tuple[tuple[str, str], ...]
    benchmark: str
    cost_model: str
    outcome: Literal["selected", "eliminated", "failed"]
    summary: str
    reason: str
    holdout_uses: tuple[str, ...] | None


@dataclass(frozen=True)
class TrialAudit:
    records: tuple[TrialRecord, ...]
    missing: tuple[str, ...]
    unplanned: tuple[str, ...]
    unknown_usage: tuple[str, ...]
    observed_uses: tuple[tuple[str, int], ...]

    @property
    def reused(self) -> tuple[str, ...]:
        return tuple(key for key, count in self.observed_uses if count > 1)

    @property
    def selected(self) -> tuple[str, ...]:
        return tuple(row.reference for row in self.records if row.outcome == "selected")


def _label(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value.strip() == value


def audit_trials(
    records: Iterable[TrialRecord], *, scope: str, family: str, expected: Iterable[str]
) -> TrialAudit:
    """Keep failures and off-plan attempts. Counts are lower bounds, never proof of independence."""
    try:
        if isinstance(expected, str) or not _label(scope) or not _label(family):
            raise ValueError("trial_context_invalid")
        plan = tuple(expected)
        if not plan or not all(map(_label, plan)) or len(set(plan)) != len(plan):
            raise ValueError("trial_plan_invalid")
        planned = set(plan)
        indexed: dict[str, TrialRecord] = {}
        uses: Counter[str] = Counter()
        for row in records:
            if not isinstance(row, TrialRecord):
                raise TypeError("trial_record_invalid")
            if row.scope != scope or row.family != family:
                raise PermissionError("trial_context_mismatch")
            if (
                not all(
                    map(
                        _label,
                        (row.reference, row.benchmark, row.cost_model, row.summary, row.reason),
                    )
                )
                or row.outcome not in ("selected", "eliminated", "failed")
                or not isinstance(row.parameters, tuple)
                or not all(
                    isinstance(pair, tuple) and len(pair) == 2 and all(map(_label, pair))
                    for pair in row.parameters
                )
                or len(dict(row.parameters)) != len(row.parameters)
            ):
                raise ValueError("trial_record_invalid")
            if row.reference in indexed:
                raise ValueError("trial_duplicate")
            indexed[row.reference] = row
            if row.holdout_uses is not None:
                if not isinstance(row.holdout_uses, tuple) or not all(
                    map(_label, row.holdout_uses)
                ):
                    raise ValueError("trial_usage_invalid")
                uses.update(row.holdout_uses)
        extra = tuple(sorted(indexed.keys() - planned))
        ordered = tuple(indexed[key] for key in (*plan, *extra) if key in indexed)
        return TrialAudit(
            ordered,
            tuple(key for key in plan if key not in indexed),
            extra,
            tuple(row.reference for row in ordered if row.holdout_uses is None),
            tuple(sorted(uses.items())),
        )
    except (TypeError, ValueError, PermissionError):
        log.warning("analytics_trial_audit_rejected")
        raise
