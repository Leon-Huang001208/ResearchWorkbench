"""Delivery dispatching, receipts, attempts, handoff reconciliation, and recovery mixin."""

from __future__ import annotations

import asyncio
import copy
import time
from uuid import uuid4

from research_workbench_entrypoint.resident.admission import research_admission

from ...maintenance import task_admission
from ...store import StoreError
from ..models import AutomationError
from ._common import _canonical_sha, _CorrectionBlocked, _facade, _id_digest


class DeliveryMixin:
    """Guarded/ordinary delivery execution, receipt confirmation, retries, and recovery."""

    def _delivery_channel(self, channel_id):
        channel = self.channel_store.get(channel_id)
        if (
            channel.get("id") != channel_id
            or not channel.get("enabled")
            or not channel.get("configured")
        ):
            raise AutomationError("交付渠道不可用", "delivery_channel_unavailable", 409)
        return channel

    def _confirm_delivery(self, run, channel_id, receipt):
        # Only an authoritative server-side receipt for this exact attempt is useful.
        svc = _facade()
        result = None
        original = receipt.get("attempt_id"), receipt.get("status")
        if self.delivery_lookup is not None and receipt.get("attempt_id"):
            try:
                if svc.handoff.affected(self, run):
                    result = svc.handoff.lookup(self, run, channel_id, receipt["attempt_id"])
                else:
                    result = self.delivery_lookup(run["id"], channel_id, receipt["attempt_id"])
                    if svc.handoff.affected(self, run):
                        # A legacy lookup cannot attest for the new operator.
                        result = None
            except svc.MarketStoreCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - never infer non-delivery.
                svc.log.warning("automation_receipt_unavailable", error_type=type(exc).__name__)
        if original != (receipt.get("attempt_id"), receipt.get("status")):
            return
        receipt["manual_required"] = result not in ("accepted", "delivered", "not_delivered")
        if result in ("accepted", "delivered"):
            receipt.update(status="delivered", failure_code=None)
        elif result == "not_delivered":
            receipt.update(status="not_delivered", failure_code="delivery_not_delivered")
        else:
            receipt.update(status="unknown", failure_code="delivery_unconfirmed")
        self.store.save()

    def _needs_window(self, run):
        report = run.get("report_run_id")
        definition = run.get("definition_snapshot") or self.store.data["automations"].get(
            run.get("automation_id"), {}
        )
        target = definition.get("target", {})
        if self.require_report_window and (report or target.get("kind") == "report_workflow"):
            return True
        return run.get("correction_required") or bool(
            report
            and (
                self.correction_window is not None
                or report in self.store.data.get("automation_correction_evidence", {})
            )
        )

    async def _deliver_target(self, automation, run, event, channel_id, *, retry=False):
        svc = _facade()
        window = self.correction_window
        original_report = run.get("report_run_id")
        window_pinned = []

        def check_report(attempt=None, *, resume=False):
            if original_report != run.get("report_run_id") or window is not self.correction_window:
                raise _CorrectionBlocked("原报告已变更", "correction_verify", 409)
            if not window_pinned and not self._needs_window(run):
                return False
            if (
                window is None
                or window.store is not self.store
                or self._run_row(run["id"]) is not run
            ):
                raise _CorrectionBlocked("缺少原报告取证服务", "correction_verify", 409)
            decision = window.check_attempt(run["id"], channel_id, window_pinned, attempt)
            if (
                resume
                and self.require_report_window
                and decision["action"] == "recorded"
                and decision["complete"]
            ):
                return True
            expected = "eligible" if attempt is None else "content_clear"
            if decision["action"] != expected:
                raise _CorrectionBlocked("原报告需要复核", "correction_" + decision["action"], 409)
            if not callable(
                getattr(getattr(self.dispatcher, "transport", None), "deliver_guarded", None)
            ):
                raise _CorrectionBlocked("缺少发前检查", "correction_verify", 409)
            return False

        if check_report(resume=True):
            return run["delivery_receipts"][channel_id]
        receipts = run["delivery_receipts"]
        receipt = receipts.get(channel_id)
        if receipt and svc.handoff.affected(self, run):
            svc.handoff.restore_paused_retry(receipt)
        pinned = None
        if retry and receipt:
            receipt["retry_requires_action"] = True
            try:
                pinned = svc.handoff.send_authority(self, run, channel_id, receipt)
            except AutomationError as exc:
                if exc.code != "delivery_review_required":
                    raise
                return receipt
        if receipt and not (
            receipt["status"] == "paused"
            and (
                (receipt.get("unsent") is True and receipt.get("retry_requires_action") is False)
                or (
                    svc.handoff.affected(self, run)
                    and (not receipt.get("attempt_id") or receipt.get("unsent") is True)
                )
            )
        ):
            if svc.handoff.needs_lookup(receipt) or (
                retry and receipt["status"] == "not_delivered"
            ):
                # A negative lookup may have been superseded since the intent was saved.
                self._confirm_delivery(run, channel_id, receipt)
            fresh = bool(window_pinned) and receipt["status"] == "pending" and not retry
            if not fresh and (not retry or receipt["status"] != "not_delivered"):
                return receipt
        elif retry:
            raise AutomationError("目标没有原始回执", "delivery_unconfirmed", 409)
        else:
            receipt = receipt or {"status": "pending", "attempts": 0, "failure_code": None}
            receipts[channel_id] = receipt
        initial = receipt["attempts"]
        original = copy.deepcopy(receipt) if retry else None

        rejected = None

        def validate_target():
            svc._market_store_checkpoint()
            self._recheck_run(automation, run)
            channel = self._delivery_channel(channel_id)
            if _canonical_sha(channel) != run["delivery_targets"].get(channel_id):
                receipt["manual_required"] = True
                raise AutomationError("交付目标版本已变更", "delivery_target_changed", 409)
            return channel

        live_attempt = None

        def final_check():
            nonlocal rejected, live_attempt
            try:
                current = validate_target()
                svc.handoff.review_send(self, run, channel_id, receipt, retry=retry, pinned=pinned)
                active, live_attempt = live_attempt, None
                if not active:
                    raise AutomationError("缺少现场发送尝试", "correction_verify", 409)
                check_report(active)
                return current
            except (AutomationError, svc.MarketStoreCancelled) as exc:
                rejected = exc
                raise

        checkpoint_error = None

        def before(attempt):
            nonlocal checkpoint_error, live_attempt
            channel = validate_target()
            if attempt > 1 or self._needs_window(run) or window_pinned:
                check_report()
            if retry and attempt > 1 and pinned is not None:
                self._confirm_delivery(run, channel_id, receipt)
                if receipt["status"] != "not_delivered":
                    raise svc.handoff.Paused
                channel = validate_target()
            previous = copy.deepcopy(receipt)
            previous_count = run["delivery_attempts"]
            previous_intent = run.get("delivery_retry_target")
            prior = {k: receipt[k] for k in ("actor", "approval") if k in receipt}
            svc.handoff.review_send(
                self, run, channel_id, receipt, starting=True, retry=retry, pinned=pinned
            )
            if receipt.get("attempt_id"):
                receipt.setdefault("previous_attempts", []).append(
                    {
                        **prior,
                        "attempt_id": receipt["attempt_id"],
                        "status": "not_delivered" if attempt > 1 else receipt["status"],
                    }
                )
            receipt.pop("unsent", None)
            receipt.pop("retry_requires_action", None)
            receipt.update(
                status="sending",
                attempts=initial + attempt,
                attempt_id=uuid4().hex,
                failure_code=None,
            )
            if window_pinned:
                from ..correction_window import binding_digest

                receipt["binding_digest"] = binding_digest(window_pinned[0])
                receipt["intent_at"] = time.time()
            # Scope survives a crash until the round ends. Only the authorization
            # for the prior attempt is consumed with this new sending receipt.
            if retry:
                run["delivery_retry_target"] = {"channel_id": channel_id}
            run["delivery_attempts"] = max(run["delivery_attempts"], receipt["attempts"])
            try:
                self.store.save()
            except (StoreError, OSError) as exc:
                # Nothing was dispatched for this attempt. Keep any earlier one.
                checkpoint_error = exc
                if previous["attempts"]:
                    receipts[channel_id] = previous
                else:
                    del receipts[channel_id]
                run["delivery_attempts"] = previous_count
                if retry:
                    run["delivery_retry_target"] = previous_intent
                raise
            svc._market_store_checkpoint()
            live_attempt = receipt["attempt_id"]
            return channel

        def on_unsent(exhausted):
            nonlocal original
            # Only a definite pre-write failure can restore the original receipt.
            if exhausted and not retry:
                return  # Initial delivery retains its bounded failure policy.
            receipt.update(status="paused", unsent=True, retry_requires_action=retry)
            if retry:
                svc.handoff.restore_paused_retry(receipt, original)
                original = copy.deepcopy(receipt)
            self.store.save()
            if exhausted:
                # Keep the original lookup identity instead of a generic failure.
                raise svc.handoff.Paused

        try:
            result = await self.dispatcher.deliver(
                run,
                {"id": channel_id},
                event,
                before_attempt=before,
                before_business=final_check,
                on_unsent=on_unsent,
            )
        except svc.handoff.Paused:
            return receipt
        except svc.MarketStoreCancelled:
            receipt.update(
                status=(
                    "unknown" if receipt["status"] == "sending" and rejected is None else "failed"
                ),
                failure_code="readiness_cancelled",
            )
            raise
        except Exception as exc:
            if exc is checkpoint_error:
                raise
            if getattr(exc, "code", None) == "delivery_review_required":
                if not receipt.get("attempt_id"):
                    receipt.update(status="paused", failure_code=exc.code)
            else:
                receipt.update(
                    status="failed", failure_code=getattr(exc, "code", "delivery_failed")
                )
        else:
            if getattr(rejected, "code", None) == "delivery_review_required":
                receipt.update(
                    status="paused",
                    failure_code=rejected.code,
                    unsent=True,
                    retry_requires_action=retry,
                )
                if original is not None:
                    svc.handoff.restore_paused_retry(receipt, original)
            elif rejected is not None:
                receipt.update(status="failed", failure_code=rejected.code)
            else:
                receipt.update(status=result["status"], failure_code=result["failure_code"])
                if receipt["failure_code"] == "smtp_partial_refusal":
                    receipt["manual_required"] = True
            if (
                self.require_report_window
                and window_pinned
                and receipt["status"] in {"unknown", "delivered"}
            ):
                # Transport completion cannot certify a delivery grade. Keep the saved
                # attempt pending until the receipt authority proves the required level.
                receipt.update(status="unknown", failure_code="delivery_unconfirmed")
                self.store.save()
                decision = window.check_attempt(run["id"], channel_id, window_pinned)
                if decision["action"] == "recorded" and decision["complete"]:
                    return receipt
                raise _CorrectionBlocked("原尝试待核实", "correction_" + decision["action"], 409)
            if receipt["status"] == "unknown":
                self._confirm_delivery(run, channel_id, receipt)
        finally:
            live_attempt = None
        self.store.save()
        return receipt

    @research_admission
    @task_admission()
    async def retry_delivery_target(self, run_id, channel_id):
        """Explicit Host action. Never restart research or retry any other target."""
        svc = _facade()
        async with self.lock:
            row = self._run_row(run_id)
            automation = row["definition_snapshot"]
            active = self.tasks.get(run_id)
            if (
                (active is not None and not active.done())
                or (
                    "readiness_wait_minutes" not in automation
                    and not svc.handoff.affected(self, row)
                )
                or (
                    svc.handoff.affected(self, row)
                    and row.get("delivery_receipts", {}).get(channel_id, {}).get("status")
                    != "not_delivered"
                )
                or row["research_status"] != "completed"
                or (
                    row["delivery_status"] != "failed"
                    and not (
                        svc.handoff.affected(self, row) and row["delivery_status"] == "pending"
                    )
                )
                or svc.history_kind(row, allow_handoff=svc.handoff.affected(self, row))
                != "receipts"
                or channel_id not in row.get("delivery_receipts", {})
            ):
                raise AutomationError("交付不可重试", "delivery_retry_denied", 409)
            try:
                self._recheck_run(automation, row)
            except svc.MarketStoreCancelled:
                self._cancel_readiness_run(row)
                raise
            owner = asyncio.current_task()
            assert owner is not None
            self.tasks[run_id] = owner
        # Publish ownership before yielding, without holding the lock during I/O.
        try:
            await self._deliver(automation, row, retry_target=channel_id)
        except svc.MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except asyncio.CancelledError:
            row.update(delivery_status="failed", delivery_failure_code="service_stopped")
            self.store.save()
            raise
        finally:
            if self.tasks.get(run_id) is owner:
                self.tasks.pop(run_id)
        return self._public(row)

    async def _deliver(self, automation: dict, run: dict, *, retry_target=None) -> None:
        svc = _facade()
        channels = automation.get("delivery", {}).get("channel_ids", [])
        if not channels:
            run["delivery_status"] = "not_requested"
            self.store.save()
            return
        transferring = svc.handoff.affected(self, run)
        guarded = "readiness_wait_minutes" in automation or transferring
        if self._needs_window(run):
            if (
                "readiness_wait_minutes" not in automation
                or retry_target is not None
                or run.get("delivery_retry_target") is not None
            ):
                raise _CorrectionBlocked("需要核实原执行", "correction_verify", 409)
            run["correction_required"] = True
        if guarded and ("delivery_receipts" not in run or "delivery_targets" not in run):
            raise AutomationError("缺少原始交付回执", "delivery_unconfirmed", 409)
        retry_attempt = None
        previous_status = run["delivery_status"]
        previous_intent = run.get("delivery_retry_target")
        if guarded:
            if retry_target is not None:
                retry_attempt = run["delivery_receipts"][retry_target].get("attempt_id")
                if not retry_attempt:
                    raise AutomationError("缺少原始交付回执", "delivery_unconfirmed", 409)
                run["delivery_retry_target"] = {
                    "channel_id": retry_target,
                    "attempt_id": retry_attempt,
                }
            else:
                intent = run.get("delivery_retry_target")
                if isinstance(intent, dict):
                    retry_target = intent.get("channel_id")
                    # A previous operator's unconsumed retry is not a new operator's request.
                    retry_attempt = None if transferring else intent.get("attempt_id")
                elif isinstance(intent, str):
                    # Legacy target-only intents cannot authorize a new send.
                    retry_target = intent
        run["delivery_status"] = "pending"
        try:
            self.store.save()
        except (StoreError, OSError):
            run["delivery_status"] = previous_status
            if previous_intent is None:
                run.pop("delivery_retry_target", None)
            else:
                run["delivery_retry_target"] = previous_intent
            raise
        results = []
        event_id = f"automation-event-{run['id']}"
        event = {
            "event_id": event_id,
            "status": run["research_status"],
            "summary": run.get("summary") or "",
            "session_url": (
                f"/#/claw?session={run['session_id']}" if run.get("session_id") else None
            ),
        }
        if automation.get("delivery", {}).get("include_attachments"):
            event["attachments"] = run.get("artifacts", [])
        for channel_id in channels:
            # A transfer can begin during connection setup, after this loop starts.
            if (
                guarded
                or svc.handoff.affected(self, run)
                or (
                    svc.handoff.can_guard(self)
                    and "delivery_targets" in run
                    and "delivery_receipts" in run
                )
            ):
                if retry_target and (
                    channel_id != retry_target or not run["delivery_receipts"].get(channel_id)
                ):
                    results.append(
                        run["delivery_receipts"].get(
                            channel_id,
                            {
                                "status": "unknown",
                                "attempts": 0,
                                "failure_code": "delivery_unconfirmed",
                            },
                        )
                    )
                else:
                    results.append(
                        await self._deliver_target(
                            automation,
                            run,
                            event,
                            channel_id,
                            retry=bool(
                                retry_target
                                and retry_attempt
                                and run["delivery_receipts"].get(channel_id, {}).get("attempt_id")
                                == retry_attempt
                            ),
                        )
                    )
                continue
            # Ordinary plans retain their dispatcher contract. A persisted send
            # without a final receipt is ambiguous, even after a second restart.
            receipts = run.setdefault("delivery_receipts", {})
            receipt = receipts.get(channel_id)
            if receipt is not None:
                if receipt["status"] in {"sending", "unknown"}:
                    self._confirm_delivery(run, channel_id, receipt)
                results.append(receipt)
                continue
            receipt = {"status": "sending", "attempts": 1, "attempt_id": uuid4().hex}
            receipts[channel_id] = receipt
            try:
                self.store.save()
            except (StoreError, OSError):
                # The dispatcher has not run. Do not checkpoint a phantom attempt.
                del receipts[channel_id]
                raise
            try:
                channel = self._delivery_channel(channel_id)
                expected = run.get("delivery_targets", {}).get(channel_id)
                if not expected or expected != _canonical_sha(channel):
                    receipt["manual_required"] = True
                    raise AutomationError("交付目标版本无法确认", "delivery_target_changed", 409)
                receipt.update(await self.dispatcher.deliver(run, channel, event))
                if receipt.get("failure_code") == "smtp_partial_refusal":
                    receipt["manual_required"] = True
            except svc.MarketStoreCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate each configured channel.
                receipt.update(
                    status="failed", failure_code=getattr(exc, "code", "delivery_failed")
                )
            if receipt["status"] == "unknown":
                self._confirm_delivery(run, channel_id, receipt)
            else:
                self.store.save()
            results.append(receipt)
        if (
            self.require_report_window
            and self._needs_window(run)
            and any(item["status"] in {"sending", "unknown"} for item in results)
        ):
            return
        failed = [item for item in results if item["status"] != "delivered"]
        run.pop("delivery_retry_target", None)
        run["delivery_status"] = "failed" if failed else "delivered"
        if any(item["status"] == "paused" for item in results):
            run["delivery_status"] = "pending"
        run["delivery_failure_code"] = (
            (failed[0].get("failure_code") or "delivery_failed") if failed else None
        )
        run["delivery_attempts"] = max((item["attempts"] for item in results), default=0)
        self.store.save()

    @research_admission
    @task_admission()
    async def retry_delivery(self, run_id: str, channel_id: str, attempt_id: str) -> dict:
        """Recover one confirmed failure, keeping the original event and research."""
        svc = _facade()
        run = self._run_row(run_id)
        self._require_eligible(self._row(run["automation_id"]))
        if svc.history_kind(run) != "attempts" or self.attempts_dispatcher is None:
            raise AutomationError("该尝试不能重发", "delivery_retry_blocked", 409)
        target = run.get("delivery_targets", {}).get(channel_id, {})
        if (
            run_id in self.tasks
            or run_id in self.delivery_retries
            or run["research_status"] != "completed"
            or run["delivery_status"] == "pending"
            or any(
                t.get("status") in {"pending", "sending"}
                for t in run.get("delivery_targets", {}).values()
            )
            or target.get("status") not in {"not_sent", "not_delivered"}
            or not target.get("attempts")
            or target["attempts"][-1]["id"] != attempt_id
            or not run.get("delivery_event_sha256")
        ):
            raise AutomationError("该尝试不能重发", "delivery_retry_blocked", 409)
        self.delivery_retries.add(run_id)
        try:
            await self._deliver_attempts(run["definition_snapshot"], run, retry_channel=channel_id)
            return self._public(run)
        finally:
            self.delivery_retries.discard(run_id)

    async def _deliver_attempts(self, automation: dict, run: dict, *, retry_channel=None) -> None:
        svc = _facade()
        channels = automation.get("delivery", {}).get("channel_ids", [])
        if not channels:
            run["delivery_status"] = "not_requested"
            self.store.save()
            return
        targets = run.get("delivery_targets")
        if not targets or set(targets) != set(channels):
            run.update(delivery_status="unknown", delivery_failure_code="delivery_history_missing")
            self.store.save()
            return
        event_id = f"automation-event-{run['id']}"
        event = {
            "event_id": event_id,
            "status": run["research_status"],
            "summary": run.get("summary") or "",
            "session_url": (
                f"/#/claw?session={run['session_id']}" if run.get("session_id") else None
            ),
        }
        if automation.get("delivery", {}).get("include_attachments"):
            event["attachments"] = run.get("artifacts", [])
        digest = _canonical_sha(event)
        if run.get("delivery_event_sha256") != digest:
            raise AutomationError("投递事件已变化", "delivery_reapproval", 409)
        self._recover_delivery(run)
        for channel_id in channels:
            target = targets[channel_id]
            if retry_channel is not None:
                if channel_id != retry_channel:
                    continue
            elif target["status"] != "pending":
                continue
            try:
                channel = self._delivery_channel(channel_id)

                def checkpoint(status: str, key=channel_id, item=target, channel=channel) -> None:
                    if status == "sending":
                        current = self._delivery_channel(key)
                        live = self._row(run["automation_id"])
                        self._require_eligible(live)
                        self._validate_lock(live)
                        if not current.get("enabled") or not current.get("configured"):
                            raise AutomationError(
                                "交付渠道已停用", "delivery_channel_unavailable", 409
                            )
                        if (
                            "readiness_wait_minutes" in live
                            or not item.get("revision")
                            or current.get("revision") != item["revision"]
                            or channel.get("revision") != item["revision"]
                            or "configuration_revision" in current
                            or run["delivery_event_sha256"] != _canonical_sha(event)
                            or live.get("definition_version", 1) != run["definition_version"]
                            or live.get("delivery") != automation.get("delivery")
                        ):
                            raise AutomationError("交付范围已变化", "delivery_reapproval", 409)
                        item["attempts"].append(
                            {"id": uuid4().hex, "started_at": time.time(), "status": status}
                        )
                    else:
                        item["attempts"][-1].update(status=status, finished_at=time.time())
                    item.update(
                        status=status,
                        failure_code={
                            "unknown": "delivery_unknown",
                            "not_sent": "delivery_failed",
                        }.get(status),
                    )
                    svc.summarize_delivery(run)
                    self.store.save()

                await self.attempts_dispatcher.deliver(run, channel, event, checkpoint=checkpoint)
            except AutomationError as exc:
                if not target["attempts"]:
                    target.update(status="failed", failure_code=exc.code)
                else:
                    target["failure_code"] = exc.code
                svc.log.warning("automation_delivery_blocked", code=exc.code)
            except asyncio.CancelledError:
                self._recover_delivery(run)
                raise
            svc.summarize_delivery(run)
            self.store.save()

    def _recover_delivery(self, run: dict) -> None:
        for target in run["delivery_targets"].values():
            if target["status"] == "sending":
                target["attempts"][-1].update(status="unknown", finished_at=time.time())
                target.update(status="unknown", failure_code="delivery_unknown")
        _facade().summarize_delivery(run)
        self.store.save()

    def record_delivery_receipt(
        self, run_id: str, channel_id: str, attempt_id: str, status: str
    ) -> bool:
        """For authenticated provider adapters only. Never accept browser claims."""
        svc = _facade()
        run = self._run_row(run_id)
        if svc.history_kind(run) != "attempts":
            return False
        target = run.get("delivery_targets", {}).get(channel_id, {})
        attempts = target.get("attempts", [])
        if not attempts or attempts[-1]["id"] != attempt_id:
            return False
        transitions = {
            "unknown": {"accepted", "delivered", "signed", "not_delivered"},
            "accepted": {"delivered", "signed", "not_delivered"},
            "delivered": {"signed"},
        }
        if status not in transitions.get(target["status"], set()):
            return False
        previous_attempt = attempts[-1].copy()
        previous_status = target["status"]
        previous_failure = target.get("failure_code")
        attempts[-1].update(status=status, receipt_at=time.time())
        target.update(
            status=status, failure_code="not_delivered" if status == "not_delivered" else None
        )
        svc.summarize_delivery(run)
        try:
            self.store.save()
        except Exception:
            # A concurrent dispatch still holds references to the other targets.
            attempts[-1].clear()
            attempts[-1].update(previous_attempt)
            target.update(status=previous_status, failure_code=previous_failure)
            svc.summarize_delivery(run)
            svc.log.error("automation_receipt_save_failed")
            raise
        return True

    def reconcile_handoff(self, run_id, channel_id):
        """Read-only provider lookup. This action can never dispatch a retry."""
        svc = _facade()
        row = self._run_row(run_id)
        active = self.tasks.get(run_id)
        self._require_eligible(self._row(row["automation_id"]))
        receipt = row.get("delivery_receipts", {}).get(channel_id)
        if not svc.handoff.affected(self, row) or not receipt or (active and not active.done()):
            raise AutomationError("交接回执不可核实", "delivery_unconfirmed", 409)
        if svc.handoff.needs_lookup(receipt):
            self._confirm_delivery(row, channel_id, receipt)
        targets = row.get("definition_snapshot", {}).get("delivery", {}).get("channel_ids", [])
        if targets and all(
            row["delivery_receipts"].get(cid, {}).get("status") == "delivered" for cid in targets
        ):
            row.update(delivery_status="delivered", delivery_failure_code=None)
            self.store.save()
        return self._public(receipt)

    async def _resume_delivery(self, run_id: str) -> None:
        row = self._run_row(run_id)
        automation = row.get("definition_snapshot") or self._row(row["automation_id"])
        try:
            await self._deliver_completed(automation, row, recovering=True)
        finally:
            self.tasks.pop(run_id, None)
            self._notify_research()

    async def _deliver_completed(self, automation: dict, row: dict, *, recovering=False) -> None:
        """Commit the result and delivery obligation before any external side effect."""
        svc = _facade()
        if not recovering and row.get("delivery_status") == "pending":
            # Retry only the same Store snapshot. A second failure must propagate
            # without changing the research outcome or entering the dispatcher.
            try:
                self.store.save()
            except StoreError as exc:
                svc.log.warning("automation_completion_save_retry", error_type=type(exc).__name__)
                self.store.save()
        try:
            self._recheck_run(automation, row)
            if automation.get("delivery", {}).get("channel_ids"):
                kind = svc.history_kind(row, allow_handoff=svc.handoff.affected(self, row))
                if kind == "attempts" and self.attempts_dispatcher is not None:
                    if "readiness_wait_minutes" in self._row(row["automation_id"]):
                        raise AutomationError("任务已转为受控调度", "delivery_reapproval", 409)
                    await self._deliver_attempts(automation, row)
                    return
                if kind != "receipts":
                    raise AutomationError(
                        "投递历史或适配器不可用，需人工核实", "delivery_unconfirmed", 409
                    )
            try:
                await self._deliver(automation, row)
            except _CorrectionBlocked as exc:
                svc.log.warning("automation_correction_blocked", reason=exc.code)
            except (StoreError, OSError) as exc:
                # Completion and the pending obligation are durable before dispatch. Keep
                # known receipts if possible, otherwise restart from the last saved attempt.
                svc.log.warning(
                    "automation_delivery_save_failed",
                    automation_id_digest=_id_digest(automation["id"]),
                    error_type=type(exc).__name__,
                )
                try:
                    self.store.save()
                except (StoreError, OSError) as retry_error:
                    svc.log.error(
                        "automation_delivery_checkpoint_unavailable",
                        automation_id_digest=_id_digest(automation["id"]),
                        error_type=type(retry_error).__name__,
                    )
        except asyncio.CancelledError:
            # Only an initial attempt proven unsent keeps the delivery obligation.
            # Recovery still checks each target and never inherits retry authority.
            resumable_paused = not row.get("delivery_retry_target") and any(
                receipt.get("status") == "paused"
                and receipt.get("unsent") is True
                and receipt.get("retry_requires_action") is False
                for receipt in row.get("delivery_receipts", {}).values()
            )
            row.update(
                delivery_status="pending" if resumable_paused else "failed",
                delivery_failure_code="service_stopped",
                updated_at=time.time(),
            )
            self._save_cancellation()
            raise
        except svc.MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except Exception as exc:  # noqa: BLE001 - persist delivery recovery failure.
            row.update(
                delivery_status="failed",
                delivery_failure_code=getattr(exc, "code", "delivery_failed"),
                updated_at=time.time(),
            )
            if isinstance(exc, (StoreError, OSError)) and svc.history_kind(row) == "attempts":
                svc.summarize_delivery(row)
            svc.log.warning(
                "automation_delivery_resume_failed" if recovering else "automation_delivery_failed",
                automation_id_digest=_id_digest(automation["id"]),
                error_type=type(exc).__name__,
            )
            self.store.save()
