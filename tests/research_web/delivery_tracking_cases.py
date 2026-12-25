from copy import deepcopy

import pytest

from app.research_web.report_workflows.delivery_tracking import approve, assess, track
from app.research_web.report_workflows.models import WorkflowError


def context():
    return {
        "account": "a",
        "execution_id": "task",
        "target_id": "t",
        "channel_id": "email",
        "revision": "v1",
        "members": ["person-1", "person-2"],
        "sources": {"src": "allow"},
        "license_digest": "d" * 64,
        "event_sha256": "e" * 64,
        "required": "delivered",
        "expires_at": 50,
        "manifest": {
            "run_id": "report",
            "principal": "owner",
            "finalized": True,
            "scope_digest": "a" * 64,
            "approval_digest": "b" * 64,
            "files": [{"name": "report.pdf", "sha256": "c" * 64}],
        },
    }


def run(state):
    attempt = {"id": "last", "started_at": 2, "finished_at": 3, "status": state}
    if state == "sending":
        attempt.pop("finished_at")
    if state in {"signed", "delivered", "not_delivered"}:
        attempt["receipt_at"] = 4
    return {
        "id": "task",
        "report_run_id": "report",
        "delivery_event_sha256": "e" * 64,
        "delivery_targets": {
            "email": {
                "account": "a",
                "target_id": "t",
                "revision": "v1",
                "status": state,
                "attempts": [attempt],
            }
        },
    }


def report(state, **changes):
    current = context()
    current.update(changes)
    return track(approve(context(), 1), current, run(state), "task", 5)


class DeliveryTrackingCases:
    @pytest.mark.parametrize(
        ("state", "complete", "action"),
        [
            ("accepted", False, "verify"),
            ("delivered", True, "none"),
            ("signed", True, "none"),
            ("not_sent", False, "retry_original"),
            ("not_delivered", False, "retry_original"),
            ("unknown", False, "verify"),
            ("sending", False, "wait"),
        ],
    )
    def test_required_evidence(self, state, complete, action):
        decision = report(state)
        assert decision["complete"] is complete and decision["action"] == action
        assert decision["attempt_id"] == "last"

    def test_scope_and_files_are_rechecked_without_exposing_members(self):
        current = context()
        approval = approve(current, 1)
        prior = deepcopy(approval)
        current["members"].reverse()
        assert assess(approval, current, 2)["state"] == "unchanged"
        current["members"].append("person-3")
        current["manifest"]["files"][0]["sha256"] = "f" * 64
        result = assess(approval, current, 2)
        assert result["state"] == "reapproval" and set(result["changes"]) == {
            "members",
            "files",
        }
        assert "person-" not in str((result, approval)) and approval == prior
        assert report("not_sent", members=["other"])["action"] == "reapproval"

    def test_denied_unknown_and_expired_cannot_be_overridden(self):
        for changes in (
            {"sources": {"s": "deny"}},
            {"sources": {}},
            {"sources": {"s": "unknown"}},
            {"members": []},
            {"expires_at": 1},
            {"manifest": {}},
            {"manifest": {**context()["manifest"], "missing_formats": ["pdf"]}},
        ):
            with pytest.raises(WorkflowError):
                approve({**context(), **changes}, 1)
            assert report("not_sent", **changes)["action"] == "blocked"
        assert (
            assess(approve(context(), 1), {**context(), "expires_at": 90}, 50)["state"] == "blocked"
        )

    def test_binding_and_required_evidence(self):
        for key, value in [
            ("license_digest", "1" * 64),
            ("revision", "new"),
            ("required", "accepted"),
            ("event_sha256", "f" * 64),
            ("target_id", "another"),
        ]:
            assert report("not_delivered", **{key: value})["action"] == "reapproval"
        assert report("accepted", required="accepted")["complete"] is False
        current = {**context(), "required": "accepted"}
        assert track(approve(current, 1), current, run("accepted"), "task", 5)["complete"]

    def test_inconsistent_or_stale_receipts_never_complete_or_retry(self):
        for key, value in [
            ("id", "other"),
            ("report_run_id", "different"),
            ("delivery_event_sha256", "0" * 64),
            ("delivery_targets", {}),
        ]:
            row = run("signed")
            row[key] = value
            assert track(approve(context(), 1), context(), row, "task", 5)["action"] == "verify"
        for change in (
            {"status": "unknown"},
            {"receipt_at": None},
            {"receipt_at": 1},
            {"receipt_at": float("nan")},
            {"id": ""},
        ):
            row = run("not_delivered")
            row["delivery_targets"]["email"]["attempts"][-1].update(change)
            assert track(approve(context(), 1), context(), row, "task", 5)["action"] == "verify"

    def test_history_and_attempt_binding(self):
        row = run("not_sent")
        attempts = row["delivery_targets"]["email"]["attempts"]
        attempts.insert(0, {**attempts[-1], "id": "prior", "status": "unknown"})
        original = deepcopy(row)
        assert track(approve(context(), 1), context(), row, "task", 5)["action"] == "verify"
        assert row == original
        assert report("signed", account="other")["action"] == "blocked"

    def test_receipt_before_approval_is_not_current(self):
        assert (
            track(approve(context(), 3), context(), run("signed"), "task", 5)["action"] == "verify"
        )

    def test_receipt_requires_unambiguous_target(self):
        for field in ("account", "target_id"):
            for value in (None, "other"):
                row = run("signed")
                row["delivery_targets"]["email"][field] = value
                assert track(approve(context(), 1), context(), row, "task", 5)["action"] == "verify"
