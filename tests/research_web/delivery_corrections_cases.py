from copy import deepcopy

import pytest

from app.research_web.report_workflows.delivery_corrections import correction_plan
from app.research_web.report_workflows.delivery_tracking import approve
from app.research_web.report_workflows.models import WorkflowError

OLD = {
    "account": "a",
    "workflow": "weekly",
    "period": "2026-12",
    "run_id": "old",
    "approval_digest": "a" * 64,
    "blocks": {"market": "1" * 64, "drop": "0" * 64},
    "original": "expired",
}
NEW = {
    **OLD,
    "run_id": "new",
    "approval_digest": "b" * 64,
    "blocks": {"market": "2" * 64, "new": "3" * 64},
    "original": "available",
}
ROW = {
    "account": "a",
    "target_id": "client",
    "run_id": "old",
    "approval_digest": "a" * 64,
    "medium": "attachment",
    "evidence": "delivered",
}
CHECK = {
    "account": "a",
    "target_id": "client",
    "run_id": "new",
    "approval_digest": "b" * 64,
    "review": "unchanged",
    "automatic": True,
}


class DeliveryCorrectionsCases:
    def test_revision_diff_and_independent_targets(self):
        history = [
            ROW,
            {
                **ROW,
                "target_id": "web",
                "medium": "link",
                "link": "revoked",
                "downloaded": True,
            },
            {**ROW, "target_id": "internal", "evidence": "registered"},
        ]
        original = deepcopy(history)
        plan = correction_plan(
            OLD,
            NEW,
            history,
            {"client": CHECK, "web": {**CHECK, "target_id": "web", "review": "blocked"}},
        )
        assert (
            plan["changed"] == ["market"]
            and plan["added"] == ["new"]
            and plan["removed"] == ["drop"]
        )
        assert plan["original"] == "expired" and plan["outstanding"] == ["client", "web"]
        mail, web = plan["targets"]
        assert mail["action"] == "eligible" and mail["copy"] == "外部副本无法确认撤回"
        assert web["link"] == "revoked" and web["action"] == "blocked" and "无法确认" in web["copy"]
        assert history == original

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            ({"automatic": False}, "manual"),
            ({"target_id": "other"}, "reapproval"),
            ({"account": "other"}, "reapproval"),
            ({"completed": True}, "completed"),
            ({"review": "blocked"}, "blocked"),
            ({"review": "reapproval"}, "reapproval"),
            ({"run_id": "old", "completed": True}, "reapproval"),
            ({"approval_digest": "c" * 64}, "reapproval"),
        ],
    )
    def test_only_current_approval_can_enable_new_version(self, changes, expected):
        plan = correction_plan(OLD, NEW, [ROW], {"client": {**CHECK, **changes}})
        assert plan["targets"][0]["action"] == expected
        assert bool(plan["outstanding"]) == (expected != "completed")

    def test_unknown_pauses_group_but_not_independent_targets(self):
        rows = [
            {**ROW, "group_id": "g"},
            {**ROW, "target_id": "second", "group_id": "g", "evidence": "unknown"},
            {**ROW, "target_id": "third"},
        ]
        plan = correction_plan(
            OLD, NEW, rows, {r["target_id"]: {**CHECK, "target_id": r["target_id"]} for r in rows}
        )
        assert [r["action"] for r in plan["targets"]] == ["paused", "verify", "eligible"]
        assert (
            correction_plan(OLD, {**NEW, "original": "expired"}, [ROW], {"client": CHECK})[
                "targets"
            ][0]["action"]
            == "unavailable"
        )

    def test_recall_is_not_proof_of_erasure(self):
        for recall, marker in [
            ("requested", "已请求"),
            ("confirmed", "离线副本"),
            ("failed", "无法确认"),
        ]:
            row = correction_plan(OLD, NEW, [{**ROW, "recall": recall}], {})["targets"][0]
            assert marker in row["copy"] and row["action"] == "reapproval"

    def test_different_series_duplicate_targets_and_wrong_history_rejected(self):
        for change in (
            {"account": "other"},
            {"period": "other"},
            {"workflow": "other"},
            {"run_id": "old"},
        ):
            with pytest.raises(WorkflowError):
                correction_plan(OLD, {**NEW, **change}, [ROW], {})
        for rows in (
            [{**ROW, "account": "other"}],
            [ROW, ROW],
            [{**ROW, "approval_digest": "d" * 64}],
        ):
            with pytest.raises(WorkflowError):
                correction_plan(OLD, NEW, rows, {})

    def test_replacement_evidence_threshold_and_retry(self):
        for status in ("accepted", "sending", "unknown"):
            assert _action(_replacement(status)) == "verify"
        assert _action(_replacement("accepted", required="accepted")) == "completed"
        assert _action(_replacement("delivered", required="signed")) == "verify"
        assert _action(_replacement("signed", required="signed")) == "completed"
        for status in ("not_sent", "not_delivered"):
            item = _replacement(status)
            assert _action(item) == "retry_original"
            assert _action({**item, "automatic": False}) == "manual"

    def test_replacement_binding_and_revocation(self):
        assert _action(_replacement("delivered", "other")) == "blocked"
        for key, value in (
            ("approval_digest", OLD["approval_digest"]),
            ("run_id", "old"),
            ("period", "other"),
        ):
            item = _replacement("delivered")
            item["scope"]["manifest"][key] = value
            if key == "run_id":
                item["execution"]["report_run_id"] = value
            item["approval"] = approve(item["scope"], 1)
            assert _action(item) == "blocked"
        item = _replacement("delivered")
        assert _action(item) == "completed"
        item["execution"]["report_run_id"] = "old"
        assert _action(item) == "verify"
        item["scope"]["members"] = ["changed"]
        assert _action(item) == "reapproval"
        item["scope"]["sources"] = {}
        assert _action(item) == "blocked"

    def test_missing_evidence_pauses_only_its_group(self):
        history = [
            {**ROW, "group_id": "g"},
            {**ROW, "group_id": "g", "target_id": "missing"},
            {**ROW, "target_id": "solo"},
        ]
        records = {k: _replacement("not_sent", k) for k in ("client", "solo")}
        plan = correction_plan(
            OLD,
            NEW,
            history,
            {},
            executions=records,
            execution_ids={k: f"job-{k}" for k in records},
            now=5,
        )
        assert [t["action"] for t in plan["targets"]] == ["paused", "verify", "retry_original"]
        with pytest.raises(WorkflowError):
            correction_plan(
                OLD,
                NEW,
                history,
                {"client": {**CHECK, "completed": True}},
                executions=records,
                execution_ids={k: f"job-{k}" for k in records},
                now=5,
            )

    def test_stale_execution_bundle_cannot_complete_or_retry(self):
        for state in ("delivered", "not_sent"):
            item = _replacement(state)
            item["execution"]["id"] = "previous-job"
            item["scope"]["execution_id"] = "previous-job"
            item["approval"] = approve(item["scope"], 1)
            assert _action(item) == "verify"
            with pytest.raises(WorkflowError):
                correction_plan(OLD, NEW, [ROW], {}, executions={"client": item}, now=5)

    def test_group_uses_latest_matching_evidence_only(self):
        rows = [{**ROW, "group_id": "g", "target_id": k} for k in ("client", "peer")]
        ids = {"client": "job-client", "peer": "job-peer"}
        peer = _replacement("delivered", "peer")
        records = {"client": _replacement("not_sent"), "peer": peer}

        def actions():
            plan = correction_plan(OLD, NEW, rows, {}, executions=records, execution_ids=ids, now=5)
            return [t["action"] for t in plan["targets"]]

        assert actions() == ["retry_original", "completed"]
        peer["scope"]["revision"] = "v2"
        assert actions() == ["paused", "reapproval"]
        peer["scope"]["sources"] = {}
        assert actions() == ["paused", "blocked"]

    def test_stale_id_and_success_followed_by_failure_need_verification(self):
        item = _replacement("delivered")
        item["execution"]["id"] = "different"
        assert _action(item) == "verify"
        item = _replacement("not_sent")
        target = item["execution"]["delivery_targets"]["mail"]
        target["attempts"].insert(
            0,
            {
                "id": "first",
                "started_at": 1,
                "finished_at": 1.5,
                "receipt_at": 1.8,
                "status": "delivered",
            },
        )
        assert _action(item) == "verify"


def _replacement(status, target="client", required="delivered"):
    scope = {
        "account": "a",
        "execution_id": f"job-{target}",
        "target_id": target,
        "channel_id": "mail",
        "revision": "v1",
        "members": ["hidden-person"],
        "sources": {"source": "allow"},
        "license_digest": "d" * 64,
        "event_sha256": "e" * 64,
        "required": required,
        "expires_at": 50,
        "manifest": {
            "run_id": "new",
            "period": NEW["period"],
            "principal": "owner",
            "finalized": True,
            "scope_digest": "a" * 64,
            "approval_digest": NEW["approval_digest"],
            "files": [{"name": "report.pdf", "sha256": "c" * 64}],
        },
    }
    attempt = {"id": "last", "started_at": 2, "status": status}
    if status != "sending":
        attempt["finished_at"] = 3
    if status in ("delivered", "signed", "not_delivered"):
        attempt["receipt_at"] = 4
    execution = {
        "id": f"job-{target}",
        "report_run_id": "new",
        "delivery_event_sha256": "e" * 64,
        "delivery_targets": {
            "mail": {
                "account": "a",
                "target_id": target,
                "revision": "v1",
                "status": status,
                "attempts": [attempt],
            }
        },
    }
    return {
        "scope": scope,
        "approval": approve(scope, 1),
        "execution": execution,
        "automatic": True,
    }


def _action(record):
    plan = correction_plan(
        OLD,
        NEW,
        [ROW],
        {},
        executions={"client": record},
        execution_ids={"client": "job-client"},
        now=5,
    )
    action = plan["targets"][0]["action"]
    assert plan["outstanding"] == ([] if action == "completed" else ["client"])
    assert "hidden-person" not in str(plan)
    return action
