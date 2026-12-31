"""Readiness admission, scheduling, tick, and APScheduler lifecycle mixin."""

from __future__ import annotations

import asyncio
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from research_workbench_entrypoint.resident.admission import research_admission

from ...store import StoreError
from ..models import AutomationError
from ._common import (
    ACTIVE_RESEARCH,
    _canonical_sha,
    _definition_transaction,
    _facade,
    _id_digest,
    _is_research_bot,
    _require_automation_family,
)


class SchedulingMixin:
    """Readiness checks, schedule window advancement, APScheduler arming, and lifecycle."""

    scheduler: Any

    def _readiness_key(self, plan: dict) -> tuple[str, str, str | None] | tuple[str, str, str, str]:
        """Resolve (BoundReadiness, target period) from Host, never from a request."""
        svc = _facade()
        self._require_eligible(plan)
        if not svc.automation_feature_enabled() or not plan["enabled"] or not plan["next_run_at"]:
            return "blocked", "inactive_definition", None
        due = datetime.fromisoformat(plan["next_run_at"]).astimezone(UTC)
        limit = (
            datetime.max.replace(tzinfo=UTC)
            if plan.get("_in_flight")
            else due + timedelta(minutes=plan["readiness_wait_minutes"])
        )
        now = self.now()
        if now < due:
            return "pending", "not_due", None
        if now > limit:
            return "blocked", "deadline_exceeded", None
        if self.readiness_provider is None:
            return "blocked", "missing_authority", None
        version = plan["definition_version"]
        try:
            supplied = self.readiness_provider(plan["id"], version, due)
            if supplied is None:
                return "blocked", "missing_authority", None
            reader, period = supplied
            if reader is None or reader.scope.source.lower() == "auto":
                return "blocked", "missing_authority", None
            if isinstance(reader, svc.ScheduledReader):
                if not isinstance(reader.reader, svc.ReadinessReader):
                    return "blocked", "missing_authority", None
                source = reader.reader
            else:
                # The integrated receipt-history provider owns its policy checks.
                from ...datahub.readiness_receipts import BoundReadiness

                if not isinstance(reader, BoundReadiness):
                    return "blocked", "missing_authority", None
                source = reader

            check = svc.check_readiness(
                actor=reader.actor,
                scope=reader.scope,
                source_id=reader.scope.source,
                dataset=reader.dataset,
                target_period=period,
                as_of=now,
                deadline=limit,
                reader=source,
                query_readiness=svc.query_readiness,
            )
            revision = None
            if check.status == "ready" and not isinstance(reader, svc.ScheduledReader):
                from ...datahub.daily_host import DailyReader

                if isinstance(reader, DailyReader):
                    revision = reader.reference_revision(check.evidence_refs[-1])
        except svc.MarketStoreCancelled:
            plan["readiness"] = {"status": "blocked", "reason": "readiness_cancelled"}
            self._save_cancellation()
            raise
        except Exception as exc:  # noqa: BLE001 - authenticated Host failures cannot release work.
            svc.log.warning("automation_readiness_unavailable", error_type=type(exc).__name__)
            return "blocked", "missing_authority", None
        self._require_eligible(plan)
        if (
            not svc.automation_feature_enabled()
            or not plan["enabled"]
            or plan["definition_version"] != version
            or not plan.get("next_run_at")
            or datetime.fromisoformat(plan["next_run_at"]) != due
        ):
            return "blocked", "inactive_definition", None
        current = self.now()
        if current < now or current > limit:
            return "blocked", "clock_regressed" if current < now else "deadline_exceeded", None
        if check.status != "ready":
            return check.status, check.reason, None
        key = _canonical_sha({"bot": plan["id"], "request": check.request_id(version)})
        # Reference changes invalidate in-flight delivery but never fork primary work.
        if revision is not None:
            return "ready", check.reason, "automation-run-" + key, revision
        return "ready", check.reason, "automation-run-" + key

    def _admission(self, plan):
        decision = self._readiness_key(plan)
        return (*decision, None) if len(decision) == 3 else decision

    def _save_cancellation(self) -> None:
        # A persistence failure must not replace the caller's OperationOutcome.
        try:
            self.store.save()
        except Exception as exc:  # noqa: BLE001 - preserve the original cancellation.
            _facade().log.error("automation_cancel_save_failed", error_type=type(exc).__name__)

    def _cancel_readiness_run(self, row: dict) -> None:
        if row["research_status"] == "completed":
            row.update(delivery_status="failed", delivery_failure_code="readiness_cancelled")
        else:
            row.update(research_status="interrupted", failure_code="readiness_cancelled")
        row["updated_at"] = time.time()
        plan = self.store.data["automations"].get(row["automation_id"])
        if (
            plan
            and "readiness_wait_minutes" in plan
            and plan.get("next_run_at") == row["scheduled_for"]
            and plan["definition_version"] == row["definition_version"]
        ):
            plan["readiness"] = {"status": "blocked", "reason": "readiness_cancelled"}
        self._save_cancellation()

    def _recheck_run(self, automation: dict, row: dict) -> None:
        """A persisted admission never substitutes for a current Host decision."""
        if "readiness_wait_minutes" not in automation:
            return
        with self.definition_lock:
            plan = self._row(automation["id"])
            # Once admitted, revalidate the original period, even after rollover.
            if plan["definition_version"] != row["definition_version"] or not (
                plan["enabled"] or plan.get("readiness_exhausted") == row["scheduled_for"]
            ):
                raise AutomationError("日程已改变", "inactive_definition", 409)
            bound = dict(plan, enabled=True, next_run_at=row["scheduled_for"], _in_flight=True)
            status, reason, key, revision = self._admission(bound)
            if plan["definition_version"] != row["definition_version"] or not (
                plan["enabled"] or plan.get("readiness_exhausted") == row["scheduled_for"]
            ):
                raise AutomationError("日程已改变", "inactive_definition", 409)
            if key == row["id"] and revision == row.get("reference_revision"):
                try:
                    self._validate_lock(plan)
                except AutomationError as exc:
                    if plan.get("next_run_at") == row["scheduled_for"]:
                        plan["readiness"] = {"status": "blocked", "reason": exc.code}
                    raise
            else:
                if key:
                    status, reason = "blocked", "revision_changed"
                if plan.get("next_run_at") == row["scheduled_for"]:
                    plan["readiness"] = {"status": status, "reason": reason}
                raise AutomationError("数据准入已变化", "readiness_" + reason, 409)

    def _run_ready(self, plan, trigger, retry_of):
        """Called under the same run and definition locks by tick and run."""
        status, reason, key, revision = self._admission(plan)
        existing = self.store.data["automation_runs"].get(key) if key else None
        if key and not existing and self._active_run(plan["id"]):
            status, reason, key = "pending", "run_active", None
        if existing:
            failure = existing.get("failure_code") or existing.get("delivery_failure_code")
            if (
                existing["research_status"]
                in {"failed", "interrupted", "blocked_version", "skipped_overlap"}
                or existing["delivery_status"] == "failed"
            ):
                status, reason = "blocked", failure or "run_failed"
        if trigger == "retry" and key:
            if (
                not existing
                or existing["id"] != retry_of
                or existing.get("reference_revision") != revision
                or not existing.get("denied_before_execution")
                or existing["research_status"] != "failed"
                or existing["scheduled_for"] != plan["next_run_at"]
                or self._active_run(plan["id"])
            ):
                raise AutomationError("原运行不可重试", "retry_not_admitted", 409)
            self._validate_lock(plan)
            previous_run = existing.copy()
            previous_state = plan.get("readiness")
            existing.update(
                research_status="queued",
                failure_code=None,
                denied_before_execution=False,
                updated_at=time.time(),
                admission_retries=existing.get("admission_retries", 0) + 1,
            )
            plan["readiness"] = {"status": "ready", "reason": "retry_admitted"}
            try:
                self.store.save()
            except Exception:
                existing.clear()
                existing.update(previous_run)
                plan["readiness"] = previous_state
                raise
            self._queue_run(existing)
            return existing
        previous = plan.get("readiness")
        state = {"status": status, "reason": reason}
        plan["readiness"] = state
        try:
            if not key or existing:
                if previous != state:
                    self.store.save()
                return existing
            run = self._admit_run(
                plan["id"],
                trigger=trigger,
                scheduled_for=plan["next_run_at"],
                retry_of=retry_of,
                expected_version=plan["definition_version"],
                run_id=key,
                reference_revision=revision,
            )
        except Exception:
            if previous is None:
                plan.pop("readiness", None)
            else:
                plan["readiness"] = previous
            raise
        self._queue_run(run)
        return run

    def _queue_run(self, row: dict) -> None:
        if row["research_status"] == "queued":
            run_id = row["id"]
            self.tasks[run_id] = asyncio.create_task(
                self._execute(run_id), name=f"automation-{run_id}"
            )

    @_definition_transaction
    def _admit_run(
        self,
        automation_id,
        *,
        trigger,
        scheduled_for,
        retry_of,
        expected_version=None,
        research_bot=False,
        run_id=None,
        reference_revision=None,
    ):
        automation = self._row(automation_id)
        if trigger != "schedule":
            _require_automation_family(automation, research_bot)
        if (
            expected_version is not None
            and automation.get("definition_version", 1) != expected_version
        ):
            raise AutomationError("日程定义版本已变化", "automation_version_conflict", 409)
        self._require_eligible(automation)
        status = "queued"
        if self._active_run(automation_id):
            status = "skipped_overlap"
        else:
            try:
                self._validate_lock(automation)
            except AutomationError:
                status = "blocked_version"
        return self._new_run(
            automation_id,
            trigger=trigger,
            scheduled_for=scheduled_for,
            retry_of=retry_of,
            status=status,
            failure_code="blocked_version" if status == "blocked_version" else None,
            run_id=run_id,
            reference_revision=reference_revision,
        )

    def _window_due(self, schedule, due, now, minutes):
        """Coalesce missed periods to the latest still-open slot on the original grid."""
        if schedule["kind"] == "interval":
            step = timedelta(minutes=schedule["interval_minutes"])
            latest = due + ((now - due) // step) * step
            return latest if now <= latest + timedelta(minutes=minutes) else latest + step
        # The admission window is at most one day. Search only the open window,
        # retaining local calendar/DST rules even after a long outage.
        start = now - timedelta(minutes=minutes, microseconds=1)
        value = self._next_iso(schedule, max(due, start))
        latest = due if now <= due + timedelta(minutes=minutes) else None
        while value:
            candidate = datetime.fromisoformat(value)
            if candidate > now:
                return latest or candidate
            latest = candidate
            value = self._next_iso(schedule, candidate)
        return latest

    def _tick_ready(self, row):
        now = self.now().astimezone(UTC)
        due = datetime.fromisoformat(row["next_run_at"]).astimezone(UTC)
        if now < due:
            return
        minutes = row["readiness_wait_minutes"]
        following = self._window_due(row["schedule"], due, now, minutes)
        if following != due:
            previous = row.copy()
            if following is None:
                row["readiness_exhausted"] = row["next_run_at"]
            if following and following <= now:
                row.pop("readiness", None)
            elif (row.get("readiness") or {}).get("status") != "ready":
                row["readiness"] = {"status": "blocked", "reason": "deadline_exceeded"}
            row.update(
                next_run_at=following.isoformat() if following else None,
                enabled=following is not None,
                updated_at=time.time(),
            )
            try:
                self.store.save()
            except Exception:
                row.clear()
                row.update(previous)
                raise
        if following and following <= now:
            self._run_ready(row, "schedule", None)

    @research_admission
    async def tick(self, now: datetime | None = None) -> None:
        svc = _facade()
        if getattr(getattr(self.research, "maintenance", None), "transaction", None):
            return
        now = now or self.now()
        cancelled = failure = None
        if self.collection_tick is not None:
            try:
                await self.collection_tick(now)
            except svc.MarketStoreCancelled as exc:
                cancelled = exc
            except Exception as exc:  # noqa: BLE001 - surface after independent schedules.
                failure = exc
        async with self.lock:
            with self.definition_lock:
                for row in self.store.data["automations"].values():
                    scheduled_for = row.get("next_run_at")
                    if (
                        not row.get("enabled")
                        or not self._eligible(row)
                        or not scheduled_for
                        or datetime.fromisoformat(scheduled_for) > now
                    ):
                        continue
                    try:
                        self._tick_plan(row, scheduled_for, now)
                    except svc.MarketStoreCancelled as exc:
                        cancelled = cancelled or exc
                    except (OSError, StoreError) as exc:
                        failure = failure or exc
                        svc.log.warning(
                            "automation_schedule_save_failed",
                            automation_id_digest=_id_digest(row["id"]),
                            error_type=type(exc).__name__,
                        )
                        # The new period may already be durable when its readiness write fails.
                        if row.get("next_run_at") != scheduled_for:
                            self._arm(row, retry=True)
                        continue
                    self._arm(row)

        if cancelled is not None:
            raise cancelled

        if failure is not None:
            raise failure

    def _tick_plan(self, row, scheduled_for, now):
        svc = _facade()
        if "readiness_wait_minutes" in row:
            try:
                self._tick_ready(row)
            except AutomationError as exc:
                if exc.code not in {
                    "delivery_channel_unavailable",
                    "delivery_channel_not_found",
                    "delivery_channel_unconfigured",
                }:
                    raise
                row["readiness"] = {"status": "blocked", "reason": exc.code}
                svc.log.warning("automation_delivery_blocked", code=exc.code)
                self.store.save()
            return
        previous_update = row["updated_at"]
        next_run_at = self._next_iso(row["schedule"], now)
        row.update(
            next_run_at=next_run_at,
            enabled=next_run_at is not None,
            updated_at=time.time(),
        )
        try:
            # Save the advanced schedule and its run snapshot together.
            run = self._admit_run(
                row["id"],
                trigger="schedule",
                scheduled_for=scheduled_for,
                retry_of=None,
            )
        except Exception:
            row.update(next_run_at=scheduled_for, enabled=True, updated_at=previous_update)
            raise
        self._queue_run(run)

    async def start(self) -> None:
        svc = _facade()
        for run in list(self.store.data["automation_runs"].values()):
            automation = self.store.data["automations"].get(run.get("automation_id"))
            # Deletion retains historical runs, never their authority to resume.
            if automation is None:
                continue
            active = self.tasks.get(run["id"])
            if (active is not None and not active.done()) or not self._eligible(automation):
                continue
            if (
                run.get("research_status") == "completed"
                and run["id"] not in self.delivery_retries
                and (run.get("delivery_status") == "pending" or svc.resumable(run))
            ):
                task = asyncio.create_task(
                    self._resume_delivery(run["id"]),
                    name=f"automation-delivery-resume-{run['id']}",
                )
                self.tasks[run["id"]] = task
                continue
            if run.get("research_status") == "completed" and svc.handoff.affected(self, run):
                for cid, receipt in run.get("delivery_receipts", {}).items():
                    if svc.handoff.needs_lookup(receipt):
                        self.reconcile_handoff(run["id"], cid)
            if run.get("research_status") not in ACTIVE_RESEARCH:
                continue
            if (
                run["research_status"] == "queued"
                and svc.handoff.affected(self, run)
                and (
                    run.get("handoff_unsent_session")
                    or not (run.get("session_id") or run.get("report_run_id"))
                )
            ):
                self._queue_run(run)
                continue
            if run.get("session_id") or run.get("report_run_id"):
                task = asyncio.create_task(
                    self._resume(run["id"]), name=f"automation-resume-{run['id']}"
                )
                self.tasks[run["id"]] = task
            else:
                run.update(
                    research_status="interrupted",
                    failure_code="service_restarted",
                    updated_at=time.time(),
                )
        self.store.save()
        resident_env = os.environ.get("RESEARCH_RESIDENT_HOME")
        resident: Path | None = Path(resident_env).expanduser() if resident_env else None
        if resident is None:
            data_home_env = os.environ.get("RESEARCH_DATA_HOME")
            if data_home_env:
                data_root = Path(data_home_env).expanduser()
                store_root = getattr(self.store, "root", None)
                matches_store = True
                if store_root is not None:
                    try:
                        matches_store = (
                            Path(store_root).expanduser().resolve() == data_root.resolve()
                        )
                    except OSError:
                        matches_store = False
                if matches_store:
                    candidate = data_root.parent / "resident"
                    if any(
                        os.path.lexists(candidate / marker)
                        for marker in (
                            "service.json",
                            "deploy-journal.json",
                            "transaction.json",
                            "admission.lock",
                        )
                    ):
                        resident = candidate
        fence_active = resident is not None and (
            os.path.lexists(resident / "transaction.json")
            or os.path.lexists(resident / "deploy-journal.json")
        )
        if not fence_active and resident is not None and os.path.lexists(resident):
            try:
                with svc.admission(root=resident):
                    pass
            except svc.MaintenanceBusy:
                fence_active = True
            except (OSError, RuntimeError):
                svc.log.warning("automation_resident_admission_probe_failed", exc_info=True)
                fence_active = True
        startup_error = None
        if fence_active:
            # Candidate startup must become healthy before the updater releases
            # admission. Retain this task so close() cancels it on rollback.
            self.tasks["resident-startup-tick"] = asyncio.create_task(self.tick(self.now()))
        else:
            try:
                await self.tick(self.now())
            except Exception as exc:  # noqa: BLE001 - rethrow after restoring date jobs.
                startup_error = exc
        if self.scheduler is None:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler

            self.scheduler = AsyncIOScheduler(timezone=UTC)
        if self.scheduler is not False:
            for row in self.store.data["automations"].values():
                self._arm(row, retry=startup_error is not None)
            if not self.scheduler.running:
                self.scheduler.start()
            self.arm_collection()
        if startup_error is not None:
            raise startup_error

    def arm_collection(self):
        """Use the existing APScheduler only after a source plan is explicitly enabled."""
        if (
            self.scheduler in (None, False)
            or self.collection_tick is None
            or self.collection_enabled is None
        ):
            return
        identity = "event-source-collection-heartbeat"
        if self.scheduler.get_job(identity) is not None:
            self.scheduler.remove_job(identity)
        if (
            self.collection_tick is not None
            and self.collection_enabled is not None
            and self.collection_enabled()
        ):
            self.scheduler.add_job(
                self._collection_fire,
                "interval",
                seconds=60,
                id=identity,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
            _facade().log.info("event_collection_heartbeat_armed")

    @research_admission
    async def _collection_fire(self):
        if (
            self.collection_tick is not None
            and self.collection_enabled is not None
            and self.collection_enabled()
        ):
            await self.collection_tick(self.now())

    async def close(self) -> None:
        if self.scheduler not in (None, False) and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        for task in list(self.tasks.values()):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    def _arm(self, row: dict, *, retry: bool = False) -> None:
        if self.scheduler in (None, False):
            return
        self._remove_job(row["id"])
        if not self._eligible(row):
            return
        due = row.get("next_run_at")
        if row.get("enabled") and due:
            fire = datetime.fromisoformat(due)
            if "readiness_wait_minutes" in row:
                now = self.now().astimezone(UTC)
                if fire <= now:
                    limit = fire.astimezone(UTC) + timedelta(minutes=row["readiness_wait_minutes"])
                    fire = (
                        min(now + timedelta(minutes=1), limit)
                        if now < limit
                        else now + timedelta(seconds=1)
                    )
            if retry and fire <= self.now():
                fire = self.now() + timedelta(seconds=5)
            self.scheduler.add_job(
                self._scheduled_fire,
                "date",
                id=f"automation:{row['id']}",
                run_date=fire,
                args=[row["id"], due],
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                **(
                    {"misfire_grace_time": None}
                    if _is_research_bot(row) or "readiness_wait_minutes" in row
                    else {}
                ),
            )

    def _remove_job(self, automation_id: str) -> None:
        if self.scheduler in (None, False):
            return
        try:
            self.scheduler.remove_job(f"automation:{automation_id}")
        except Exception as exc:  # noqa: BLE001 - APScheduler owns the exception.
            if type(exc).__name__ != "JobLookupError":
                _facade().log.warning(
                    "automation_schedule_remove_failed",
                    automation_id_digest=_id_digest(automation_id),
                    error_type=type(exc).__name__,
                )

    async def _scheduled_fire(self, automation_id: str, scheduled_for: str) -> None:
        row = self.store.data["automations"].get(automation_id)
        if row and row.get("next_run_at") == scheduled_for and self._eligible(row):
            try:
                await self.tick()
            finally:
                # A date job has already left APScheduler, even on maintenance early return.
                current = self.store.data["automations"].get(automation_id)
                if (
                    current is row
                    and current.get("enabled")
                    and current.get("next_run_at") == scheduled_for
                    and self.scheduler not in (None, False)
                    and self.scheduler.get_job(f"automation:{automation_id}") is None
                ):
                    self._arm(current, retry=True)

    @staticmethod
    def _next_iso(schedule: dict, after: datetime) -> str | None:
        from ..models import AutomationSchedule

        value = _facade().next_occurrence(AutomationSchedule.model_validate(schedule), after)
        return value.isoformat() if value else None
