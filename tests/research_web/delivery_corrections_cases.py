from copy import deepcopy

import pytest

from app.research_web.report_workflows.delivery_corrections import correction_plan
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
