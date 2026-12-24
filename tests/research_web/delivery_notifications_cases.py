import pytest

from app.research_web.report_workflows.delivery_notifications import notification_groups
from app.research_web.report_workflows.models import WorkflowError

MATCH = {
    "event_id": "event",
    "revision": "1",
    "topic": "news",
    "urgency": "urgent",
    "rule_id": "r",
    "task_id": "t",
    "status": "pending",
}
PREF = {"mode": "immediate", "primary": "chat", "fallback": "mail"}
BATCH = {
    "account": "a",
    "recipient": "u",
    "scope_digest": "a" * 64,
    "window_id": "20261223-am",
    "quiet": False,
    "channels": {"chat": "available"},
    "preferences": {"news": {"urgent": PREF}},
    "matches": [MATCH],
}


class DeliveryNotificationsCases:
    def test_one_alert_keeps_all_matches_and_separates_revision(self):
        rows = [{**MATCH, "rule_id": str(i), "task_id": str(i), "status": str(i)} for i in range(4)]
        groups = notification_groups(
            {**BATCH, "matches": [*rows, {**MATCH, "revision": "2", "changes": ["title"]}]}
        )
        assert len(groups) == 2
        assert [m["status"] for m in groups[0]["matches"]] == list("0123")
        assert groups[1]["matches"][0]["changes"] == ["title"]
        with pytest.raises(WorkflowError):
            notification_groups({**BATCH, "matches": [MATCH, {**MATCH, "scope_digest": "b" * 64}]})

    def test_fallback_requires_permission_and_known_non_dispatch(self):
        for channels, expected in [
            ({"chat": "failed_before_send"}, None),
            ({"chat": "unknown", "mail": "available"}, None),
            ({"mail": "available"}, None),
            ({"chat": "failed_before_send", "mail": "available"}, "mail"),
        ]:
            group = notification_groups({**BATCH, "channels": channels})[0]
            assert group["channel"] == expected and group["matches"][0]["issue"]
            assert group["mode"] == ("immediate" if expected else "inbox")

    def test_quiet_period_and_digest_are_explicit(self):
        for pref, mode in [
            ({}, "inbox"),
            (PREF, "deferred"),
            ({**PREF, "interrupt_quiet": True}, "immediate"),
            ({**PREF, "mode": "evening"}, "evening"),
        ]:
            prefs = {"news": {"urgent": pref}} if pref else {}
            assert (
                notification_groups({**BATCH, "quiet": True, "preferences": prefs})[0]["mode"]
                == mode
            )

    def test_unknown_fallback_requires_verification(self):
        channels = {"chat": "failed_before_send", "mail": "unknown"}
        group = notification_groups({**BATCH, "channels": channels})[0]
        assert group["channel"] is None and group["mode"] == "inbox"
        assert group["matches"][0]["issue"] == "verify"
