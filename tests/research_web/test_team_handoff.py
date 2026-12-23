"""Isolated Host and project directory; no account or channel changes."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest

from app.research_web.multiuser.team_handoff import TeamHandoff
from app.research_web.store import StoreError

KEY = {
    "team_id": "t",
    "project_id": "p",
    "kind": "knowledge_evidence",
    "object_id": "ref",
    "version": "v1",
}
SCOPE = {"team_id": "t", "project_id": "p"}


class Host:
    def __init__(self, path):
        self.path = path
        self.items = [
            {
                **KEY,
                "visibility": "team",
                "author_id": "departed",
                "owner_id": None,
                "plan_ids": ["first", "second"],
                "sources": [{"document_id": "private-source"}],
            }
        ]
        self.marks = []
        self.denied = set()
        self.visible = True
        self.hook = None
        self.reads = []

    def permission(self, actor_id, action, **key):
        roles = {
            "view": {"lead", "a", "b"},
            "offer": {"lead"},
            "accept": {"a", "b"},
            "decline": {"a", "b"},
            "execute": {"a", "b"},
            "approve": {"reviewer"},
        }
        return actor_id in roles[action] and (actor_id, action) not in self.denied and key == KEY

    def directory(self, **scope):
        return {
            **scope,
            **SCOPE,
            "origin": "site",
            "user_id": "user-" + scope["actor_id"],
            "workspace_id": "w",
            "items": deepcopy(self.items),
        }

    def knowledge(self, index):
        host = self

        class Reader:
            async def list_team_items(self, **scope):
                rows = index(**scope)["items"]
                host.reads.append([r["object_id"] for r in rows])
                if host.hook:
                    host.hook()
                return (
                    [
                        {k: v for k, v in r.items() if k not in ("sources", "visibility")}
                        for r in rows
                    ]
                    if host.visible
                    else []
                )

        return Reader()

    def mark(self, plan_id):
        self.marks.append(plan_id)

    def open(self, actor):
        return TeamHandoff(
            self.path,
            current_actor=lambda: actor,
            directory=self.directory,
            permission=self.permission,
            mark_handoff=self.mark,
            knowledge=self.knowledge,
        )

    def act(self, actor, decision, revision, **kwargs):
        return asyncio.run(
            self.open(actor).decide(
                actor_id=actor, decision=decision, revision=revision, **KEY, **kwargs
            )
        )


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path / "handoff.db")


def test_departed_author_and_reassignment(host):
    lead = host.open("lead")
    (row,) = asyncio.run(lead.inventory(actor_id="lead", **SCOPE))
    assert row["author_id"] == "departed" and "sources" not in row and "plan_ids" not in row
    host.act("lead", "offer", 0, candidate_id="a")
    with pytest.raises(StoreError):
        host.act("b", "accept", 1)
    assert host.act("a", "decline", 1)["state"] == "unassigned"
    host.act("lead", "offer", 2, candidate_id="b")
    host.act("b", "accept", 3)
    assert host.open("lead").read_assignment(actor_id="lead", **KEY) == {
        "state": "accepted",
        "assignee_id": "b",
        "revision": 4,
    }
    assert host.items[0]["author_id"] == "departed"
    assert host.marks == ["first", "second"] * 3


def test_no_delegated_or_cross_project_claim(host):
    with pytest.raises(StoreError):
        host.act("a", "offer", 0)
    host.act("lead", "offer", 0)
    with pytest.raises(StoreError):
        asyncio.run(host.open("a").decide(actor_id="b", decision="accept", revision=1, **KEY))
    with pytest.raises(StoreError):
        asyncio.run(host.open("a").inventory(actor_id="a", team_id="t", project_id="other"))
    with pytest.raises(StoreError):
        host.act("a", "accept", 1, candidate_id="b")


def test_parallel_claim_and_reopen(host):
    host.act("lead", "offer", 0)
    barrier = Barrier(2)
    host.hook = lambda: barrier.wait(timeout=5)

    def claim(actor):
        try:
            return host.act(actor, "accept", 1)["assignee_id"]
        except StoreError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ["a", "b"]))
    assert results.count(409) == 1
    winner = host.open("lead").read_assignment(actor_id="lead", **KEY)
    assert winner["revision"] == 2 and winner["assignee_id"] in results


def test_review_authority(host):
    host.act("lead", "offer", 0)
    host.act("a", "accept", 1)
    service = host.open("a")
    args = dict(actor_id="a", approver_id="reviewer", revision=2, **KEY)
    assert service.approval_current(**args)
    assert not service.approval_current(**{**args, "revision": 1})
    host.denied.add(("reviewer", "approve"))
    assert not service.approval_current(**args)
    host.denied.add(("a", "execute"))
    with pytest.raises(StoreError):
        service.read_assignment(actor_id="a", **KEY)


def test_partial_marker_failure_aborts(host):
    host.act("lead", "offer", 0)

    def fail(plan_id):
        if plan_id == "second":
            raise OSError("private detail")

    host.mark = fail
    with pytest.raises(StoreError) as error:
        host.act("a", "accept", 1)
    assert error.value.status == 503 and "private" not in str(error.value)
    assert host.open("lead").read_assignment(actor_id="lead", **KEY)["revision"] == 1


@pytest.mark.parametrize(
    "change", ["hidden", "revoked", "version", "source", "late", "private", "missing"]
)
def test_decision_rechecks_single_target(host, change):
    host.items.append({**host.items[0], "object_id": "later"})
    host.act("lead", "offer", 0)

    def mutate():
        if change == "hidden":
            host.visible = False
        if change == "revoked":
            host.denied.add(("a", "execute"))
        if change == "version":
            host.items[0]["version"] = "v2"
        if change == "source":
            host.items[0]["sources"] = []
        if change == "private":
            host.items[0]["visibility"] = "personal"
        if change == "missing":
            host.items.clear()

    host.hook = mutate
    if change == "late":
        host.mark = lambda plan_id: host.denied.add(("a", "execute"))
    with pytest.raises(StoreError):
        host.act("a", "accept", 1)
    assert host.reads == [["ref"], ["ref"]]


def test_unavailable_is_not_empty(host):
    service = host.open("lead")
    service.directory = None
    with pytest.raises(StoreError) as error:
        asyncio.run(service.inventory(actor_id="lead", **SCOPE))
    assert error.value.status == 503
    host.visible = False
    assert asyncio.run(host.open("lead").inventory(actor_id="lead", **SCOPE)) == []


def test_denied_before_knowledge_and_non_boolean_grant(host):
    host.permission = lambda **kwargs: 1
    with pytest.raises(StoreError):
        host.act("a", "accept", 0)
    assert not host.reads
    assert host.open("a").index(actor_id="a", **SCOPE)["items"] == []


def test_reassignment_during_approval(host):
    host.act("lead", "offer", 0)
    host.act("a", "accept", 1)
    service = host.open("a")

    def changed(**query):
        if query["action"] == "approve":
            host.act("lead", "offer", 2)
        return host.permission(**query)

    service.permission = changed
    assert not service.approval_current(actor_id="a", approver_id="reviewer", revision=2, **KEY)
