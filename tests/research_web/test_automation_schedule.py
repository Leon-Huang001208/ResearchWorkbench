from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.research_web.automation.correction_window import (
    Binding,
    CorrectionWindow,
    Impact,
    Report,
)
from app.research_web.automation.models import AutomationError, AutomationSchedule
from app.research_web.automation.schedule import next_occurrence
from app.research_web.store import Store


def test_monthly_schedule_uses_last_day_when_requested_day_is_missing():
    schedule = AutomationSchedule(
        kind="monthly",
        timezone="Asia/Shanghai",
        day=31,
        hour=9,
        minute=30,
    )

    assert next_occurrence(schedule, datetime(2028, 2, 1, tzinfo=UTC)) == datetime(
        2028, 2, 29, 1, 30, tzinfo=UTC
    )


def test_nonexistent_dst_time_moves_to_first_valid_minute():
    schedule = AutomationSchedule(
        kind="daily",
        timezone="America/New_York",
        hour=2,
        minute=30,
    )

    assert next_occurrence(schedule, datetime(2026, 3, 8, 5, tzinfo=UTC)) == datetime(
        2026, 3, 8, 7, tzinfo=UTC
    )


def test_repeated_dst_time_uses_first_occurrence_only():
    schedule = AutomationSchedule(
        kind="daily",
        timezone="America/New_York",
        hour=1,
        minute=30,
    )

    assert next_occurrence(schedule, datetime(2026, 11, 1, 4, tzinfo=UTC)) == datetime(
        2026, 11, 1, 5, 30, tzinfo=UTC
    )
    assert next_occurrence(schedule, datetime(2026, 11, 1, 5, 31, tzinfo=UTC)) == datetime(
        2026, 11, 2, 6, 30, tzinfo=UTC
    )


def test_once_schedule_rejects_naive_timestamp():
    try:
        AutomationSchedule(kind="once", timezone="Asia/Shanghai", once_at="2026-09-11T09:00:00")
    except ValueError as exc:
        assert "once_at" in str(exc)
    else:
        raise AssertionError("naive once_at must be rejected")


# Offline host fixtures. No transport, production channel or external provider.
ORIGIN = {"source_kind": "data", "source_id": "margin", "old_version": "v1"}
REPORT = Report(
    principal_id="owner",
    run_id="report",
    version_sha256="a" * 64,
    approval_digest="b" * 64,
)
B = Binding(
    **REPORT.model_dump(),
    account="team",
    execution_id="run",
    target_id="client",
    channel_id="mail",
    revision="c" * 64,
    opens_at=820,
    closes_at=830,
    expires_at=930,
    required="delivered",
)


def proof(key="c1", **changes):
    fields = dict(
        **REPORT.model_dump(),
        **ORIGIN,
        correction_id=key,
        reason="different period",
        citation_ids=("ref1",),
        evidence_id="ev",
        complete=True,
        result="excluded",
    )
    return Impact(**{**fields, **changes})


@pytest.fixture
def host(tmp_path):
    h = SimpleNamespace(
        now=829, rows=[B], proofs={}, review=False, valid=True, queries=[], reply=None
    )

    def lookup(*args):
        h.queries.append(args)
        return h.reply

    def restart():
        store = Store(tmp_path)
        h.run = store.data["automation_runs"].setdefault(
            "run",
            {
                "id": "run",
                "report_run_id": "report",
                "delivery_targets": {"mail": B.revision},
                "delivery_receipts": {},
            },
        )
        h.window = CorrectionWindow(
            store,
            account="team",
            bindings=lambda *_: h.rows,
            resolve=lambda _, k: h.proofs.get(k),
            authorize=lambda action, actor, _: (
                h.valid if action == "deliver" else h.review and actor == "current"
            ),
            lookup=lookup,
            clock=lambda: h.now,
        )

    h.restart = restart
    restart()
    h.observe = lambda key="c1": h.window.observe("report", key, **ORIGIN)
    h.check = lambda **kwargs: h.window.check("run", "mail", **kwargs)
    return h


def test_prequeue_multiple_and_restart(host):
    h = host
    for key in ["c1", "c2", "c1"]:
        h.observe(key)
    h.proofs["c1"] = proof()
    assert h.check()["action"] == "hold"
    h.restart()
    for reason in ["direct", "derived"]:
        h.proofs["c2"] = proof("c2", result="hit", reason=reason)
        assert h.check()["action"] == "hold"
    h.proofs["c2"] = proof("c2")
    assert h.check()["action"] == "eligible"
    h.observe()
    assert h.check()["action"] == "eligible"


def test_filtered_or_incomplete_never_excludes(host):
    host.observe()
    for value in [
        None,
        [],
        {},
        proof().model_dump(),
        proof(result="unknown"),
        proof(complete=False),
        proof().model_copy(update={"old_version": ""}),
        proof(old_version="other"),
        proof(source_id="other"),
        proof("c2"),
        proof(principal_id="actor"),
        proof(run_id="other"),
        proof(version_sha256="e" * 64),
    ]:
        host.proofs["c1"] = value
        assert host.check()["action"] == "hold"


def test_reapproval_cannot_reuse_old_proof(host):
    host.observe()
    host.proofs["c1"] = proof()
    assert host.check()["action"] == "eligible"
    host.rows = [B.model_copy(update={"approval_digest": "d" * 64})]
    assert host.check()["action"] == "hold"


def test_dispute_current_actor_and_evidence(host):
    h = host
    h.observe()
    h.proofs["c1"] = proof(disputed=True)
    assert h.check()["action"] == "hold"

    def sign(actor="current", reason="checked period"):
        h.window.sign(REPORT, "c1", "ev", actor, reason)

    with pytest.raises(AutomationError):
        sign()
    h.review = True
    with pytest.raises(AutomationError):
        sign("owner")
    with pytest.raises(AutomationError):
        sign(reason=" ")
    sign()
    h.restart()
    assert h.check()["action"] == "eligible"
    h.review = False
    assert h.check()["action"] == "hold"
    h.review = True
    h.proofs["c1"] = proof(disputed=True, evidence_id="new")
    assert h.check()["action"] == "hold"
    h.proofs["c1"] = proof(disputed=True, result="hit")
    with pytest.raises(AutomationError):
        sign()


def test_windows_and_grace(host):
    host.observe()
    host.proofs["c1"] = proof()
    assert host.check()["action"] == "eligible"
    for host.now in [819, 830, 915]:
        assert host.check()["action"] == "manual"
    host.rows = [B.model_copy(update={"grace_until": 950})]
    assert host.check()["action"] == "eligible"
    host.now = 930
    assert host.check()["action"] == "manual"
    host.now = 829
    host.valid = False
    assert host.check()["action"] == "manual"


def test_connection_and_restart_never_reclaim(host):
    h = host
    assert h.check()["action"] == "eligible"
    h.run["delivery_receipts"]["mail"] = {"attempt_id": "first", "status": "sending"}
    assert h.check(active_attempt="wrong")["action"] == "verify"
    assert h.check(active_attempt="first")["action"] == "content_clear"
    h.observe()
    assert h.check(active_attempt="first")["action"] == "hold"
    h.restart()
    h.proofs["c1"] = proof()
    assert h.check()["action"] == "verify"
    assert h.queries == [("run", "mail", "first")]
    assert h.run["delivery_receipts"]["mail"]["status"] == "sending"


def test_legacy_accepted_is_not_delivered(host):
    h = host
    h.run["delivery_receipts"]["mail"] = {"attempt_id": "first", "status": "delivered"}
    h.observe()
    for h.reply in [None, "accepted", "delivered", "signed", "not_delivered"]:
        h.restart()
        result = h.check()
        assert h.queries[-1] == ("run", "mail", "first")
        if h.reply in (None, "not_delivered"):
            assert result["action"] == "verify"
        else:
            assert result == {
                "action": "recorded",
                "attempt_id": "first",
                "evidence": h.reply,
                "complete": h.reply != "accepted",
            }


def test_operations_original_attempt(host):
    target = {
        "account": "team",
        "target_id": "client",
        "revision": B.revision,
        "status": "accepted",
        "attempts": [{"id": "orig", "status": "accepted"}],
    }
    host.run["delivery_targets"]["mail"] = target
    host.observe()
    assert host.check()["action"] == "verify"
    host.reply = "accepted"
    assert host.check() == {
        "action": "recorded",
        "attempt_id": "orig",
        "evidence": "accepted",
        "complete": False,
    }
    host.rows = [B.model_copy(update={"required": "accepted"})]
    assert host.check()["complete"]
    target["status"] = target["attempts"][0]["status"] = "unknown"
    host.reply = "delivered"
    assert host.check()["evidence"] == "delivered"
    assert host.queries == [("run", "mail", "orig")] * 4
    target["status"] = target["attempts"][0]["status"] = "signed"
    assert host.check()["action"] == "verify"
    host.run["delivery_receipts"]["mail"] = {
        "status": "delivered",
        "attempt_id": "second",
    }
    assert host.check()["action"] == "verify"


def test_no_request_fallback(host):
    for rows in [
        [],
        None,
        [B, B.model_copy(update={"target_id": "other"})],
        [B.model_copy(update={"account": "other"})],
        [B.model_copy(update={"revision": "other"})],
        [B.model_copy(update={"execution_id": "other"})],
    ]:
        host.rows = rows
        assert host.check()["action"] == "verify"
    host.rows = [B]
    del host.run["report_run_id"]
    assert host.check()["action"] == "verify"


def test_conflicting_correction_stays_closed(host):
    host.observe()
    with pytest.raises(AutomationError):
        host.window.observe("report", "c1", **{**ORIGIN, "source_id": "other"})
    host.restart()
    host.proofs["c1"] = proof()
    assert host.check()["action"] == "hold"


def test_failed_save_cannot_release(host, monkeypatch):
    host.observe()
    host.proofs["c1"] = proof()

    def fail():
        raise OSError

    monkeypatch.setattr(host.window.store, "save", fail)
    with pytest.raises(OSError):
        host.check()
    host.restart()
    host.proofs.clear()
    assert host.check()["action"] == "hold"


def test_report_hold_spans_channels(host):
    host.run["delivery_targets"]["chat"] = B.revision
    other = B.model_copy(update={"target_id": "other", "channel_id": "chat"})
    host.window.bindings = lambda _, cid: [B if cid == "mail" else other]
    host.observe()
    host.proofs["c1"] = proof(result="hit")
    for cid in ["mail", "chat"]:
        assert host.window.check("run", cid)["action"] == "hold"
    host.proofs["c1"] = proof()
    assert host.window.check("run", "chat")["action"] == "eligible"


def test_wrong_account_and_provider_failure(host):
    host.observe()
    host.proofs["c1"] = proof()
    host.window.account = "different"
    host.rows = [B.model_copy(update={"account": "different"})]
    assert host.check()["action"] == "hold"
    host.restart()
    host.rows = [B]

    def unavailable(*args):
        raise TimeoutError

    host.window.resolve = unavailable
    assert host.check()["action"] == "hold"
    host.run["delivery_receipts"]["mail"] = {"attempt_id": "orig", "status": "unknown"}
    host.window.lookup = unavailable
    assert host.check() == {"action": "verify", "attempt_id": "orig"}


def test_offline_owner_does_not_repeat_after_timeout(host):
    sent = []

    def owner():
        if host.check()["action"] != "eligible":
            return
        host.run["delivery_receipts"]["mail"] = {"attempt_id": "orig", "status": "sending"}
        host.window.store.save()
        if host.check(active_attempt="orig")["action"] == "content_clear":
            sent.append((B.target_id, B.version_sha256))

    host.observe()
    owner()
    assert sent == []
    host.proofs["c1"] = proof()
    owner()
    host.observe("second")
    host.proofs["second"] = proof("second")
    for host.reply in [None, "accepted", "delivered"]:
        host.restart()
        host.observe("second")
        owner()
    assert sent == [("client", B.version_sha256)]
    assert host.queries == [("run", "mail", "orig")] * 3


def test_report_resolver_rechecks_live_evidence_before_send(host):
    from dataclasses import replace

    from app.research_web.report_workflows import correction_scope as scope

    original = scope.Report(**REPORT.model_dump())
    old = scope.Source("data", "margin", "v1")
    other = scope.Source("data", "margin", "v2")
    leaf = scope.Citation("ref", other, ())
    clean = scope.CorrectionEvidence(original, "current", "c1", old, (leaf,), "clean", True, True)
    snapshots = {"c1": clean}
    calls = []

    def load(actor, report, key):
        calls.append((actor, report, key))
        return snapshots.get(key)

    resolver = scope.CorrectionResolver("current", load)

    def resolve(report, key):
        result = resolver.resolve(scope.Report(**report.model_dump()), key)
        if result.result == "unknown":
            return None
        fields = vars(result).copy()
        binding = fields.pop("report")
        return Impact(**vars(binding), **fields)

    host.window.resolve = resolve
    host.observe()
    assert host.check()["action"] == "eligible"
    assert calls == [("current", original, "c1")]
    host.run["delivery_receipts"]["mail"] = {"status": "sending", "attempt_id": "a"}
    for snapshot in (
        replace(clean, citations=(replace(leaf, source=old),)),
        replace(clean, citations=(replace(leaf, upstream=(old,)),)),
        replace(clean, citations=(replace(leaf, upstream=None),)),
        replace(clean, citations=()),
        replace(clean, authorized=False),
        replace(clean, report=replace(original, approval_digest="d" * 64)),
        replace(clean, corrected=replace(old, source_version="v0")),
    ):
        snapshots["c1"] = replace(snapshot, evidence_id=f"changed-{len(calls)}")
        assert host.check(active_attempt="a")["action"] == "hold"
    snapshots["c1"] = clean
    host.observe("c2")
    assert host.check(active_attempt="a")["action"] == "hold"
    snapshots["c2"] = replace(clean, correction_id="c2", disputed=True, evidence_id="second")
    assert host.check(active_attempt="a")["action"] == "hold"
    host.review = True
    host.window.sign(REPORT, "c2", "second", "current", "Verified the original period")
    host.restart()
    host.window.resolve = resolve
    assert host.check(active_attempt="a")["action"] == "content_clear"
    snapshots["c2"] = replace(snapshots["c2"], authorized=False)
    assert host.check(active_attempt="a")["action"] == "hold"
    assert not host.queries
