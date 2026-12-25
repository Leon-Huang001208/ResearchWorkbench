import hashlib
import json
from dataclasses import replace

import pytest

from app.research_web.report_workflows.delivery_presend import LiveDelivery, check_pdf


class DeliveryPresendCases:
    @pytest.fixture
    def case(self):
        data = b"%PDF-1.7\nfixture"
        files = [{"name": "approved.pdf", "sha256": hashlib.sha256(data).hexdigest()}]
        binding = {"artifacts": files}
        report = {
            "execution_mode": "external_harness",
            "id": "R",
            "external_finalization_binding": binding,
            "artifacts": files,
            "status": "completed",
            "finalization_status": "finalized",
        }
        plan = {
            "channel": "email",
            "content_profile": "customer_final_pdf",
            "formats": ["pdf"],
            "version_mode": "pinned_version",
            "require_finalized": True,
            "id": "T",
        }
        manifest = {
            "scope_digest": hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest(),
            "run_id": "R",
            "files": files,
            "finalized": True,
            "approval_digest": hashlib.sha256(
                json.dumps(binding, sort_keys=True).encode()
            ).hexdigest(),
        }
        event = {"event_id": "automation-event-E"}
        digest = hashlib.sha256(json.dumps(event, separators=(",", ":")).encode()).hexdigest()
        dest = {"account": "A", "target_id": "T", "revision": "1"}
        scope = {
            **dest,
            "execution_id": "E",
            "manifest": manifest,
            "channel_id": "mail",
            "event_sha256": digest,
        }
        dest.update(status="pending", attempts=[])
        execution = {
            "id": "E",
            "research_status": "completed",
            "report_run_id": "R",
            "delivery_event_sha256": digest,
            "delivery_targets": {"mail": dest},
        }
        live = LiveDelivery(scope, execution, report, True, True, plan)

        def run(attempt=None, action="verify", state="unchanged", **kwargs):
            def track(*args):
                return {"state": state, "action": action, "attempt_id": "latest"}

            options = {"resolve": lambda: live, "read": lambda: data, "track": track, **kwargs}
            return check_pdf({}, event, "approved.pdf", attempt_id=attempt, **options)

        return run, live, dest, event

    def test_first_requires_exact_binding(self, case):
        run, live, dest, event = case
        assert run() == "ready"
        assert run(read=lambda: b"%PDF-changed") == "blocked"
        assert run(state="reapproval") == "reapproval"
        assert run(state="blocked") == "blocked"
        assert run(resolve=lambda: replace(live, group_ready=False)) == "blocked"
        event["summary"] = "changed"
        assert run() == "blocked"
        del event["summary"]
        del dest["account"]
        assert run() == "blocked"

    def test_recheck_after_read(self, case):
        run, live, dest, _ = case
        snapshots = iter([live, replace(live, authorized=False)])
        assert run(resolve=lambda: next(snapshots)) == "blocked"

        def race():
            dest["status"] = "unknown"
            return b"%PDF-1.7\nfixture"

        assert run(read=race) == "blocked"
        dest["status"] = "pending"
        live.report["external_finalization_binding"]["changed"] = True
        assert run() == "blocked"

    def test_retry_requires_latest_conclusive_attempt(self, case):
        run, _, dest, _ = case
        for status in (
            "unknown",
            "accepted",
            "sending",
            "delivered",
            "signed",
            "not_sent",
            "not_delivered",
        ):
            dest.update(status=status, attempts=[{"id": "latest", "status": status}])
            assert run() != "ready"
            assert run("old", "retry_original") != "ready"
            assert (run("latest", "retry_original") == "ready") == (
                status in ("not_sent", "not_delivered")
            )
        dest["attempts"].insert(0, {"id": "previous", "status": "unknown"})
        assert run("latest", "retry_original") != "ready"

    def test_missing_or_ambiguous_artifact(self, case):
        run, live, _, _ = case

        def unavailable():
            raise OSError("unavailable")

        assert run(read=unavailable) == "blocked"
        live.report["artifacts"] = live.report["artifacts"] * 2
        assert run() == "blocked"

    def test_native_and_extra_attachments(self, case):
        run, live, _, event = case
        report = live.report
        report.pop("execution_mode")
        report["finalization_binding"] = report.pop("external_finalization_binding")
        assert run() == "blocked"
        report["session_id"] = "session"
        assert run() == "ready"
        report["execution_purpose"] = "historical_acceptance"
        assert run() == "blocked"
        report["execution_purpose"] = "formal"
        event["attachments"] = report["artifacts"] * 2
        digest = hashlib.sha256(
            json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        live.scope["event_sha256"] = live.execution["delivery_event_sha256"] = digest
        assert run() == "blocked"

    def test_target_replaced_or_expired(self, case):
        run, live, _, _ = case
        live.plan_target["recipient"] = "different"
        assert run() == "blocked"
        live.plan_target["expires_at"] = 1
        live.scope["manifest"]["scope_digest"] = hashlib.sha256(
            json.dumps(live.plan_target, sort_keys=True).encode()
        ).hexdigest()
        assert run() == "blocked"

    def test_prepared_bytes_and_original_receipt(self, case, tmp_path):
        import time
        from types import SimpleNamespace

        from app.research_web.report_workflows import ReportWorkflowService
        from app.research_web.report_workflows.delivery_presend import prepare_pdf
        from app.research_web.report_workflows.delivery_tracking import approve, track

        _, live, dest, event = case
        now = time.time()
        live.scope.update(
            members=["recipient"],
            sources={"source": "allow"},
            license_digest="f" * 64,
            required="delivered",
            expires_at=now + 3600,
        )
        live.scope["manifest"].update(principal="sender", approved_at=now - 2)
        approval = approve(live.scope, now - 1)
        manager = SimpleNamespace(catalog=ReportWorkflowService(tmp_path))
        original = b"%PDF-1.7\nfixture"

        def prepare(read, resolve=lambda: live, attempt_id=None):
            return prepare_pdf(
                manager,
                approval,
                event,
                "approved.pdf",
                attempt_id=attempt_id,
                resolve=resolve,
                read=read,
            )

        copies = iter([original, bytes(bytearray(original))])
        state, data = prepare(lambda: next(copies))
        assert state == "ready" and data is original and next(copies, None) is None
        copies = iter([original, b"%PDF-new"])
        assert prepare(lambda: next(copies)) == ("blocked", None)
        snapshots = iter([live, live, replace(live, authorized=False)])
        assert prepare(lambda: original, lambda: next(snapshots)) == ("blocked", None)
        dest.update(
            status="accepted",
            attempts=[{"id": "old", "status": "accepted", "started_at": now, "finished_at": now}],
        )
        result = track(approval, live.scope, live.execution, "E", time.time())
        assert result["evidence"] == "accepted" and not result["complete"]
        assert prepare(lambda: original, attempt_id="old") == ("verify", None)
