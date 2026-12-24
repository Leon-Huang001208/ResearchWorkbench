"""Host-only admission for a complete set of authorized data dependencies."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import research_admission

from ..maintenance import task_admission
from ..market_store.models import canonical, digest, hash_value, instant
from .service import AutomationService, _canonical_sha

log = get_logger(__name__)


class Dependency(Protocol):
    """Trusted Automation check_readiness result, never a public request body."""

    @property
    def status(self) -> str: ...
    @property
    def reason(self) -> str: ...
    @property
    def fact_id(self) -> str | None: ...
    def request_id(self, definition_version: int) -> str: ...


@dataclass(frozen=True)
class Admission:
    status: Literal["pending", "blocked", "submitted", "existing"]
    reason: str
    run_id: str | None = None


def _combine(
    required: tuple[str, ...], checks: Mapping[str, Dependency], version: int
) -> str | Admission:
    if set(checks).difference(required):
        return Admission("blocked", "unexpected_dependency")
    pending = None
    keys = []
    for name in sorted(required):
        check = checks.get(name)
        if check is None or check.status == "pending":
            pending = pending or (check.reason if check else None) or "missing_dependency"
        elif check.status == "blocked":
            return Admission("blocked", check.reason)
        elif check.status != "ready" or not check.fact_id:
            return Admission("blocked", "invalid_dependency")
        else:
            hash_value(check.fact_id)
            key = check.request_id(version)
            hash_value(key)
            keys.append((name, key))
    if pending is not None:
        return Admission("pending", pending)
    # Preserve the single-dependency key used by AutomationService.run.
    return keys[0][1] if len(keys) == 1 else digest(canonical(["all", version, keys]))


@research_admission
@task_admission()
async def admit_when_ready(
    self: AutomationService,
    automation_id: str,
    *,
    expected_version: int,
    required: tuple[str, ...],
    scheduled_for: datetime,
    deadline: datetime,
    evaluate: Callable[[datetime], Mapping[str, Dependency]],
) -> Admission:
    """Host binds actor, scope, period and readers to a fresh, synchronous check.

    Retry pending decisions on a later tick. Never consume a revision by writing
    a skipped-overlap run. No await occurs between final checks and admission.
    """
    instant(scheduled_for)
    instant(deadline)
    if (
        not isinstance(required, tuple)
        or not required
        or not all(isinstance(k, str) and k.strip() for k in required)
        or len(set(required)) != len(required)
        or type(expected_version) is not int
        or expected_version < 1
    ):
        raise ValueError("invalid_condition_definition")
    due, limit = scheduled_for.astimezone(UTC), deadline.astimezone(UTC)
    if due > limit:
        raise ValueError("invalid_wait_window")

    def eligible():
        plan = self.get(automation_id)
        self._require_eligible(plan)
        return plan["enabled"] and plan["definition_version"] == expected_version

    def now():
        value = self.now()
        instant(value)
        return value.astimezone(UTC)

    async with self.lock:
        if not eligible():
            return Admission("blocked", "inactive_definition")
        cutoff = now()
        if cutoff < due:
            return Admission("pending", "not_due")
        if cutoff > limit:
            return Admission("blocked", "deadline_exceeded")
        request = _combine(required, evaluate(cutoff), expected_version)
        if isinstance(request, Admission) and request.status == "blocked":
            return request
        with self.definition_lock:
            if not eligible():
                return Admission("blocked", "inactive_definition")
            current = now()
            if current < cutoff or current > limit:
                return Admission(
                    "blocked", "clock_regressed" if current < cutoff else "deadline_exceeded"
                )
            if isinstance(request, Admission):
                return request if current < limit else Admission("blocked", "deadline_exceeded")
            run_id = "automation-run-" + _canonical_sha({"bot": automation_id, "request": request})
            original = self.store.data["automation_runs"].get(run_id)
            if original is not None:
                if (
                    original["definition_version"] != expected_version
                    or original["research_status"] == "skipped_overlap"
                ):
                    return Admission("blocked", "conflicting_run", run_id)
                return Admission("existing", original["research_status"], run_id)
            if self._active_run(automation_id):
                log.debug("automation_dependency_deferred")
                return (
                    Admission("pending", "run_active")
                    if current < limit
                    else Admission("blocked", "deadline_exceeded")
                )
            row = self._admit_run(
                automation_id,
                trigger="schedule",
                scheduled_for=due.isoformat(),
                retry_of=None,
                expected_version=expected_version,
                run_id=run_id,
            )
            if row["research_status"] != "queued":
                return Admission("blocked", row["research_status"], run_id)
            self._queue_run(row)
            return Admission("submitted", "queued", run_id)
