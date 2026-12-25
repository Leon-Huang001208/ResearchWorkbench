"""Account-local correction holds. Only the delivery owner records attempts and sends."""

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from core.observability import get_logger

from .models import DIGEST_PATTERN, AutomationError, StrictModel

log = get_logger(__name__)
_KEY = "automation_correction_evidence"
Text = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"\S")]
Digest = Annotated[str, Field(pattern=DIGEST_PATTERN)]
Instant = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Report(StrictModel):
    model_config = ConfigDict(frozen=True, revalidate_instances="always")
    principal_id: Text
    run_id: Text
    version_sha256: Digest
    approval_digest: Digest


class Binding(Report):
    account: Text
    execution_id: Text
    target_id: Text
    channel_id: Text
    revision: Text
    opens_at: Instant
    closes_at: Instant
    expires_at: Instant
    grace_until: Instant | None = None
    required: Literal["accepted", "delivered", "signed"]

    @model_validator(mode="after")
    def ordered(self):
        if self.opens_at >= self.closes_at or (
            self.grace_until is not None and self.grace_until < self.closes_at
        ):
            raise ValueError("无效的预设窗口")
        return self


class AttemptProof(StrictModel):
    """Only the receipt authority may attest an original attempt."""

    model_config = ConfigDict(frozen=True, revalidate_instances="always")
    binding: Binding
    attempt_id: Text
    evidence_id: Text
    status: Literal["accepted", "delivered", "signed"]
    started_at: Instant
    received_at: Instant


@dataclass(frozen=True)
class ReportAuthority:
    """Account-scoped server readers. Nothing here comes from a request body."""

    store: object
    account: str
    actor: str
    frozen: Callable
    corrections: Callable
    load: Callable
    authorize: Callable
    receipt: Callable


def binding_digest(binding):
    return hashlib.sha256(
        json.dumps(
            binding.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


def production_window(store, manager, authority):
    """Resolve the actual account, native report and original channel on each use."""
    if (
        not isinstance(authority, ReportAuthority)
        or authority.store is not store
        or not all(isinstance(x, str) and x.strip() for x in (authority.account, authority.actor))
        or not all(
            callable(x)
            for x in (
                authority.frozen,
                authority.corrections,
                authority.load,
                authority.authorize,
                authority.receipt,
            )
        )
    ):
        log.warning("automation_report_authority_unavailable")
        return None

    def bindings(execution, channel):
        run = store.data["automation_runs"][execution]
        target = run["definition_snapshot"]["target"]
        report = manager.runtime._run(run["report_run_id"])
        if (
            run["id"] != execution
            or run["research_status"] != "completed"
            or target["kind"] != "report_workflow"
            or report["id"] != run["report_run_id"]
            or report["trigger"] != "automation"
            or report["workflow_id"] != target["id"]
            or report["version"] != target["version"]
            or not run["session_id"]
            or report["session_id"] != run["session_id"]
        ):
            return []
        owner = manager.require_weekly_owner(expected_owner_id=report["owner_id"])["id"]
        rows = authority.frozen(authority.account, execution, channel)
        if not isinstance(rows, (tuple, list)) or len(rows) != 1:
            return []
        b = Binding.model_validate(rows[0])
        if (
            b.account != authority.account
            or b.principal_id != owner
            or owner != report["owner_id"]
            or b.run_id != report["id"]
            or b.execution_id != execution
            or b.channel_id != channel
            or b.revision != run["delivery_targets"][channel]
        ):
            return []
        saved = run["delivery_receipts"].get(channel, {})
        if saved.get("attempt_id") and saved.get("binding_digest") != binding_digest(b):
            return []
        return [b]

    def lookup(execution, channel, attempt):
        (binding,) = bindings(execution, channel)
        row = store.data["automation_runs"][execution]["delivery_receipts"][channel]
        if row.get("attempt_id") != attempt or row.get("binding_digest") != binding_digest(binding):
            return None
        proof = AttemptProof.model_validate(authority.receipt(binding, attempt))
        if (
            proof.binding != binding
            or proof.attempt_id != attempt
            or not binding.opens_at
            <= proof.started_at
            < min(binding.expires_at, binding.grace_until or binding.closes_at)
            or not row["intent_at"] <= proof.started_at <= proof.received_at <= time.time()
        ):
            return None
        return proof.status

    def authorize(action, reviewer, value):
        if action == "deliver":
            ids = authority.corrections(value)
            if (
                not isinstance(ids, (tuple, list))
                or len(set(ids)) != len(ids)
                or set(ids) != set(store.data.get(_KEY, {}).get(value.run_id, {}))
            ):
                return False
        return authority.authorize(action, reviewer, value)

    return report_window(
        store,
        runtime=manager.runtime,
        account=authority.account,
        actor=authority.actor,
        bindings=bindings,
        load=authority.load,
        authorize=authorize,
        lookup=lookup,
        clock=time.time,
    )


class Impact(Report):
    correction_id: Text
    source_kind: Text
    source_id: Text
    old_version: Text
    reason: Text
    citation_ids: tuple[Text, ...]
    disputed: bool = False
    evidence_id: Text
    complete: bool
    result: Literal["hit", "excluded", "unknown"]


def _read(provider, *args):
    try:
        return provider(*args)
    except Exception:  # noqa: BLE001 - Host providers may be unavailable during recovery.
        log.warning("automation_correction_provider_unavailable")
        return None


def _receipt(run, binding, lookup, active_attempt):
    """Advice for an existing attempt, never permission to retry."""
    verify = {"action": "verify"}
    channel = binding.channel_id
    targets = run.get("delivery_targets")
    receipts = run.get("delivery_receipts", {})
    if not isinstance(targets, dict) or not isinstance(receipts, dict):
        return verify
    target = targets.get(channel)
    if isinstance(target, dict):
        if channel in receipts or any(
            target.get(k) != getattr(binding, k) for k in ("account", "target_id", "revision")
        ):
            return verify
        attempts = target.get("attempts")
        if active_attempt is None and attempts == [] and target.get("status") == "pending":
            return None
        if not isinstance(attempts, list) or not attempts or not isinstance(attempts[-1], dict):
            return verify
        attempt = attempts[-1].get("id")
        state = attempts[-1].get("status")
        previous = attempts[:-1]
        if any(
            not isinstance(item, dict) or item.get("status") not in ("not_sent", "not_delivered")
            for item in previous
        ):
            return verify
        ids = [item.get("id") for item in attempts]
        if not all(isinstance(i, str) and i.strip() for i in ids) or len(set(ids)) != len(ids):
            return verify
        if state != target.get("status"):
            return verify
    else:
        if target != binding.revision or "delivery_receipts" not in run:
            return verify
        if channel not in receipts:
            return None if active_attempt is None else verify
        row = receipts[channel]
        if not isinstance(row, dict):
            return verify
        attempt = row.get("attempt_id")
        state = row.get("status")
        if (
            active_attempt is None
            and state == "pending"
            and type(row.get("attempts")) is int
            and row["attempts"] == 0
            and not row.get("previous_attempts")
            and "attempt_id" not in row
        ):
            return None
        # Legacy delivered includes mere acceptance. Never upgrade it from the summary.
        if state == "delivered":
            state = "unknown"
    if not isinstance(attempt, str) or not attempt.strip():
        return verify
    if active_attempt is not None:
        return None if state == "sending" and attempt == active_attempt else verify
    levels = ("accepted", "delivered", "signed")
    if state not in (*levels, "unknown", "sending"):
        return {**verify, "attempt_id": attempt}
    # Only the owner can verify the original scope, timing and receipt history.
    confirmed = _read(lookup, binding.execution_id, channel, attempt)
    if confirmed not in levels or (
        state in levels and levels.index(confirmed) < levels.index(state)
    ):
        return {**verify, "attempt_id": attempt}
    return {
        "action": "recorded",
        "attempt_id": attempt,
        "evidence": confirmed,
        "complete": levels.index(confirmed) >= levels.index(binding.required),
    }


def report_window(store, *, runtime, account, actor, bindings, load, authorize, lookup, clock):
    """Bind trusted execution records and unfiltered evidence to this account's native report."""
    from ..report_workflows import correction_scope as scope
    from ..report_workflows.weekly_quality import _CANONICAL
    from ..report_workflows.weekly_quality import _read as read_report

    if runtime.catalog.root != store.root / "report-workflows":
        raise AutomationError("报告目录与账号不一致", "correction_account_mismatch", 409)
    resolver = scope.CorrectionResolver(actor, load)

    def resolve(report, key):
        result = resolver.resolve(scope.Report(**report.model_dump()), key)
        if result.result == "unknown":
            return None
        fields = vars(result).copy()
        original = fields.pop("report")
        return Impact(**vars(original), **fields)

    def current(action, reviewer, value):
        if authorize(action, reviewer, value) is not True:
            return False
        report = runtime._run(value.run_id)
        approved = report["finalization_binding"]
        # Match Delivery's frozen finalization digest, not the channel revision.
        digest = hashlib.sha256(
            json.dumps(approved, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
        ).hexdigest()
        if (
            report["id"] != value.run_id
            or report["status"] != "completed"
            or report.get("execution_mode", "native") != "native"
            or report.get("execution_purpose", "formal") != "formal"
            or report["finalization_status"] != "finalized"
            or digest != value.approval_digest
            or approved["canonical_sha256"] != value.version_sha256
        ):
            return False
        raw = read_report(store.directory(report["session_id"]), _CANONICAL, limit=2_000_000)
        return hashlib.sha256(raw).hexdigest() == value.version_sha256

    return CorrectionWindow(
        store,
        account=account,
        bindings=bindings,
        resolve=resolve,
        authorize=current,
        lookup=lookup,
        clock=clock,
    )


class CorrectionWindow:
    """Trusted Host callbacks only. No user analysis, sender or receipt persistence."""

    def __init__(self, store, *, account, bindings, resolve, authorize, lookup, clock):
        self.store = store
        self.account = account
        self.bindings = bindings
        self.resolve = resolve
        self.authorize = authorize
        self.lookup = lookup
        self.clock = clock

    def _save(self, report_id, key, history):
        previous = self.store.data.get(_KEY)
        rows = previous or {}
        self.store.data[_KEY] = {
            **rows,
            report_id: {**rows.get(report_id, {}), key: history},
        }
        try:
            self.store.save()
        except Exception:
            if previous is None:
                del self.store.data[_KEY]
            else:
                self.store.data[_KEY] = previous
            log.error("automation_correction_save_failed")
            raise

    def observe(
        self,
        report_run_id: str,
        correction_id: str,
        *,
        source_kind: str,
        source_id: str,
        old_version: str,
    ):
        """Trusted event intake, even before a target has entered the queue."""
        if not all(isinstance(x, str) and x.strip() for x in (report_run_id, correction_id)):
            raise AutomationError("缺更正或报告编号", "correction_invalid", 409)
        with self.store.write_lock:
            origin = {
                "source_kind": source_kind,
                "source_id": source_id,
                "old_version": old_version,
            }
            history = self.store.data.get(_KEY, {}).get(report_run_id, {}).get(correction_id)
            if not history:
                self._save(
                    report_run_id,
                    correction_id,
                    [
                        {
                            "at": self.clock(),
                            "action": "hold",
                            "origin": origin,
                            "account": self.account,
                        }
                    ],
                )
            elif history[0]["origin"] != origin or history[0].get("account") != self.account:
                if history[-1]["action"] != "conflict":
                    self._save(
                        report_run_id,
                        correction_id,
                        [*history, {"at": self.clock(), "action": "conflict"}],
                    )
                raise AutomationError("更正来源冲突", "correction_conflict", 409)

    def _impact(self, report, key):
        value = _read(self.resolve, report, key)
        if not isinstance(value, Impact):
            return None
        try:
            value = Impact.model_validate(value)
        except ValueError:
            return None
        if value.correction_id != key or any(
            getattr(value, k) != v for k, v in report.model_dump().items()
        ):
            return None
        history = self.store.data[_KEY][report.run_id][key]
        if (
            history[0].get("account") != self.account
            or any(row["action"] == "conflict" for row in history)
            or any(getattr(value, k) != v for k, v in history[0]["origin"].items())
        ):
            return None
        return value

    def sign(self, report: Report, key: str, evidence_id: str, actor: str, reason: str):
        with self.store.write_lock:
            history = self.store.data.get(_KEY, {}).get(report.run_id, {}).get(key)
            if (
                type(report) is not Report
                or not history
                or not actor.strip()
                or not reason.strip()
                or len(reason) > 512
            ):
                raise AutomationError("复核依据缺失", "review_invalid", 409)
            impact = self._impact(report, key)
            if (
                not impact
                or not impact.complete
                or impact.result != "excluded"
                or not impact.disputed
                or impact.evidence_id != evidence_id
                or _read(self.authorize, "review", actor, impact) is not True
            ):
                raise AutomationError("无法确认复核授权或依据", "review_denied", 403)
            self._save(
                report.run_id,
                key,
                [
                    *history,
                    {
                        "action": "sign",
                        "actor": actor,
                        "reason": reason,
                        "impact": impact.model_dump(mode="json"),
                        "at": self.clock(),
                    },
                ],
            )

    def _clear(self, report):
        clear = True
        for key, history in self.store.data.get(_KEY, {}).get(report.run_id, {}).items():
            impact = self._impact(report, key)
            fact = impact.model_dump(mode="json") if impact else None
            allowed = False
            if impact and impact.complete:
                if impact.result == "excluded" and not impact.disputed:
                    allowed = True
                elif impact.result == "excluded" and impact.disputed:
                    signature = next(
                        (
                            row
                            for row in reversed(history)
                            if row["action"] == "sign" and row["impact"] == fact
                        ),
                        None,
                    )
                    allowed = bool(
                        signature
                        and _read(self.authorize, "review", signature["actor"], impact) is True
                    )
            decision = {
                "action": "exclude" if allowed else "hold",
                "impact": fact,
                "approval_digest": report.approval_digest,
            }
            if any(history[-1].get(k) != v for k, v in decision.items()):
                self._save(report.run_id, key, [*history, {**decision, "at": self.clock()}])
            clear &= allowed
        return clear

    def check(self, execution_id: str, channel_id: str, *, active_attempt: str | None = None):
        return self.check_attempt(execution_id, channel_id, [], active_attempt)

    def check_attempt(self, execution_id, channel_id, pinned, active_attempt=None):
        """The caller owns the binding snapshot for one dispatch only."""
        with self.store.write_lock:
            rows = _read(self.bindings, execution_id, channel_id)
            run = self.store.data["automation_runs"].get(execution_id)
            if (
                not isinstance(rows, (list, tuple))
                or len(rows) != 1
                or not isinstance(rows[0], Binding)
                or not isinstance(run, dict)
            ):
                return {"action": "verify"}
            try:
                b = Binding.model_validate(rows[0])
            except ValueError:
                return {"action": "verify"}
            if (b.execution_id, b.channel_id, b.account, b.run_id) != (
                run.get("id"),
                channel_id,
                self.account,
                run.get("report_run_id"),
            ) or b.execution_id != execution_id:
                return {"action": "verify"}
            if pinned and pinned != [b]:
                return {"action": "verify"}
            if not pinned:
                pinned.append(b)
            advice = _receipt(run, b, self.lookup, active_attempt)
            if advice:
                return advice
            report = Report(**{k: getattr(b, k) for k in Report.model_fields})
            clear = self._clear(report)
            valid = _read(self.authorize, "deliver", None, b) is True
            now = self.clock()
            if not valid or not b.opens_at <= now < min(b.expires_at, b.grace_until or b.closes_at):
                return {"action": "manual"}
            return {
                "action": (
                    ("content_clear" if active_attempt is not None else "eligible")
                    if clear
                    else "hold"
                )
            }
