"""Host-local subscription prerequisites. No real workers or notifications."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from app.research_web.automation.events import BusinessEvent, EventJournal
from app.research_web.automation.models import AutomationError
from app.research_web.store import Store, StoreError


def event(revision, **options):
    return BusinessEvent(
        kind="data_update",
        source="fixture",
        object_id="item",
        revision=revision,
        subscribers=["archive", "analysis", "notify"],
        **options,
    )


def ref(name, source=None):
    return {"subscriber": name, "event_id": source}


def waiting(journal, key):
    with pytest.raises(AutomationError) as exc:
        journal.transition(key, "notify", "claim", 0)
    assert (exc.value.code, exc.value.status) == ("dependency_pending", 409)
    row = next(r for r in journal.list(0, 10)["items"] if r["id"] == key)
    assert row["subscriptions"]["notify"] == {"status": "pending", "attempt": 0}


def test_restart_retry_and_single_claim(tmp_path):
    j = EventJournal(Store(tmp_path))
    first = j.publish(event("1"))["event"]
    assert "dependencies" not in first
    source = first["id"]
    deps = {"notify": [ref("analysis"), ref("archive", source)]}
    key = j.publish(event("2", dependencies=deps))["event"]["id"]
    waiting(j, key)
    j.transition(key, "analysis", "claim", 0)
    j.transition(key, "analysis", "succeed", 1)
    waiting(j, key)
    j.transition(source, "archive", "claim", 0)
    waiting(j, key)
    j.transition(source, "archive", "fail", 1)
    waiting(j, key)
    j = EventJournal(Store(tmp_path))
    j.transition(source, "archive", "retry", 1)
    waiting(j, key)
    j.transition(source, "archive", "claim", 1)
    with pytest.raises(AutomationError):
        j.transition(source, "archive", "succeed", 1)
    waiting(j, key)
    j.transition(source, "archive", "succeed", 2)
    j = EventJournal(Store(tmp_path))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(j.transition, key, "notify", "claim", 0) for _ in range(2)]
    errors = [f.exception() for f in futures if f.exception()]
    assert (
        len(errors) == 1
        and isinstance(errors[0], AutomationError)
        and errors[0].code == "subscription_conflict"
    )
    j.transition(key, "notify", "succeed", 1)
    replay = EventJournal(Store(tmp_path)).publish(event("2", dependencies=deps))
    assert replay["duplicate"] and replay["event"]["subscriptions"]["notify"]["attempt"] == 1


def test_dependency_identity(tmp_path):
    j = EventJournal(Store(tmp_path))
    deps = [ref("archive"), ref("analysis")]
    row = j.publish(event("a", dependencies={"notify": deps}))["event"]
    assert j.publish(event("a", dependencies={"notify": deps[::-1]})) == {
        "duplicate": True,
        "event": row,
    }
    for changed in ({}, {"notify": deps[:1]}, {"analysis": [ref("archive")]}):
        with pytest.raises(AutomationError) as exc:
            j.publish(event("a", dependencies=changed))
        assert (exc.value.code, exc.value.status) == ("dependency_conflict", 409)
    assert j.list(0, 5)["items"] == [row]
    assert not j.publish(event("b"))["duplicate"]
    with pytest.raises(AutomationError):
        j.publish(event("b", dependencies={"notify": deps}))


@pytest.mark.parametrize(
    "deps",
    [
        {"notify": [ref("notify")]},
        {"notify": [ref("analysis")], "analysis": [ref("notify")]},
        {"notify": [ref("archive"), ref("archive")]},
        {"notify": [ref("unknown")]},
        {"analysis": [ref("archive")]},
        {"notify": [ref("analysis")]},
    ],
)
def test_invalid_graph(deps):
    names = ["archive", "notify"] if len(deps) == 1 else ["archive", "analysis", "notify"]
    with pytest.raises(ValidationError):
        BusinessEvent(
            kind="announcement",
            source="fixture",
            object_id="item",
            revision="1",
            subscribers=names,
            dependencies=deps,
        )


def test_foreign_missing_and_blocked(tmp_path):
    other = EventJournal(Store(tmp_path / "other"))
    foreign = other.publish(event("secret"))["event"]["id"]
    j = EventJournal(Store(tmp_path / "own"))
    root = j.publish(event("1"))["event"]["id"]
    child = j.publish(event("2", parent_id=root, rule_id="rule"))["event"]["id"]
    blocked = j.publish(event("3", parent_id=child, rule_id="rule"))["event"]["id"]
    local = j.publish(
        BusinessEvent(
            kind="announcement",
            source="fixture",
            object_id="item",
            revision="4",
            subscribers=["analysis"],
        )
    )["event"]["id"]
    for key, code in [
        (foreign, "event_missing"),
        ("f" * 64, "event_missing"),
        (blocked, "dependency_unavailable"),
        (local, "dependency_unavailable"),
    ]:
        with pytest.raises(AutomationError) as exc:
            j.publish(event("5", dependencies={"notify": [ref("archive", key)]}))
        assert exc.value.code == code
    assert j.list(0, 10)["total"] == 4


def test_failure_does_not_unblock(tmp_path, monkeypatch):
    j = EventJournal(Store(tmp_path))
    key = j.publish(event("1", dependencies={"notify": [ref("archive")]}))["event"]["id"]
    j.transition(key, "archive", "claim", 0)

    def fail():
        raise StoreError("save")

    monkeypatch.setattr(j.store, "save", fail)
    with pytest.raises(StoreError):
        j.transition(key, "archive", "succeed", 1)
    waiting(j, key)
    waiting(EventJournal(Store(tmp_path)), key)


def test_revalidate_mutated_graph(tmp_path):
    j = EventJournal(Store(tmp_path))
    value = event("1", dependencies={"notify": [ref("archive")]})
    value.dependencies["archive"] = value.dependencies["notify"]
    with pytest.raises(ValidationError):
        j.publish(value)
    assert j.list(0, 10)["total"] == 0
