"""Diagnose signal-time evidence without granting historical or trading eligibility."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class Observation:
    """One source revision, with separate disclosure and system availability clocks."""

    revision: str
    published_at: datetime | None
    known_at: datetime | None


@dataclass(frozen=True)
class Calculation:
    """Latest information used, including fitted parameters and preprocessing."""

    operation: str
    latest_input_at: datetime | None
    input_revisions: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Execution:
    order_at: datetime | None
    fill_at: datetime | None
    tradable: bool | None
    costs_included: bool | None
    slippage_included: bool | None


@dataclass(frozen=True)
class Finding:
    stage: Literal["data", "calculation", "execution"]
    reference: str
    field: str
    reason: str
    observed_at: datetime | None = None
    input_revision: str | None = None


@dataclass(frozen=True)
class HistoryReview:
    signal_at: datetime
    findings: tuple[Finding, ...]

    @property
    def status(self) -> str:
        if any(item.reason == "future_information" for item in self.findings):
            return "future_information"
        return "unverified"

    @property
    def formal_backtest_eligible(self) -> bool:
        # Timestamps alone cannot certify source entitlement, universe or fills.
        return False


def _utc(value: datetime | None) -> datetime | None:
    if value is None or value.utcoffset() is None:
        return None
    # Compare instants even during a repeated hour in the same local time zone.
    return value.astimezone(UTC)


def review_history(
    signal_at: datetime,
    observations: Sequence[Observation],
    calculations: Sequence[Calculation],
    execution: Execution | None = None,
) -> HistoryReview:
    """Review a system replay. Inputs must be supplied by the authorized caller."""
    signal = _utc(signal_at)
    if signal is None:
        log.warning("analytics_history_rejected", reason="signal_timezone_required")
        raise ValueError("signal_timezone_required")
    issues: list[Finding] = []

    def check_input(
        stage: Literal["data", "calculation"], ref: str, field: str, value: datetime | None
    ) -> datetime | None:
        instant = _utc(value)
        if instant is None:
            issues.append(Finding(stage, ref, field, "unknown_time"))
        elif instant > signal:
            issues.append(Finding(stage, ref, field, "future_information", instant))

        return instant

    clocks: dict[str, set[tuple[datetime | None, datetime | None]]] = {}
    if not observations:
        issues.append(Finding("data", "", "observations", "no_evidence"))
    for row in observations:
        if not row.revision.strip():
            issues.append(Finding("data", "", "revision", "no_evidence"))
        published = check_input("data", row.revision, "published_at", row.published_at)
        known = check_input("data", row.revision, "known_at", row.known_at)
        if published is not None and known is not None and known < published:
            issues.append(Finding("data", row.revision, "known_at", "before_publication", known))
        if row.revision.strip():
            clocks.setdefault(row.revision, set()).add((published, known))
    if not calculations:
        issues.append(Finding("calculation", "", "calculations", "no_evidence"))
    for step in calculations:
        if not step.operation.strip():
            issues.append(Finding("calculation", "", "operation", "no_evidence"))
        latest = check_input("calculation", step.operation, "latest_input_at", step.latest_input_at)
        if step.input_revisions is None:
            continue
        if not isinstance(step.input_revisions, tuple) or not step.input_revisions:
            issues.append(Finding("calculation", step.operation, "input_revisions", "no_evidence"))
            continue
        for revision in step.input_revisions:
            matches = clocks.get(revision) if isinstance(revision, str) else None
            if not matches:
                reason = "revision_missing"
            elif len(matches) != 1:
                reason = "ambiguous_revision"
            else:
                published, known = next(iter(matches))
                if published is None or known is None or known < published:
                    reason = "invalid_input_clock"
                elif latest is not None and known > latest:
                    reason = "after_latest_input"
                else:
                    continue
            issues.append(
                Finding(
                    "calculation",
                    step.operation,
                    "input_revisions",
                    reason,
                    input_revision=revision if isinstance(revision, str) else None,
                )
            )

    if execution is None:
        issues.append(Finding("execution", "", "execution", "no_evidence"))
    else:
        order = _utc(execution.order_at)
        fill = _utc(execution.fill_at)
        if order is None:
            issues.append(Finding("execution", "", "order_at", "unknown_time"))
        elif order < signal:
            issues.append(Finding("execution", "", "order_at", "before_signal", order))
        if fill is None:
            issues.append(Finding("execution", "", "fill_at", "unknown_time"))
        elif fill < signal:
            issues.append(Finding("execution", "", "fill_at", "before_signal", fill))
        elif order is not None and fill < order:
            issues.append(Finding("execution", "", "fill_at", "before_order", fill))
        for field in ("tradable", "costs_included", "slippage_included"):
            flag = getattr(execution, field)
            if flag is not True:
                reason = "not_satisfied" if flag is False else "no_evidence"
                issues.append(Finding("execution", "", field, reason))
    return HistoryReview(signal, tuple(issues))
