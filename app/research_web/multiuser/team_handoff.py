"""Host-only project handoff. A listing or a recorded decision never grants access."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from copy import deepcopy
from typing import Any

from core.observability import get_logger

from ..store import StoreError
from .collaboration_policy import (
    OptimisticLockConflictError,
    assert_optimistic_version,
    build_audit_entry,
)

log = get_logger(__name__)
KEY = ("team_id", "project_id", "kind", "object_id", "version")
PUBLIC = (*KEY, "author_id", "owner_id")
EVIDENCE = "knowledge_evidence"


class HandoffConflictError(StoreError):
    """Structured HTTP 409 optimistic-lock conflict preserving ``StoreError`` compatibility."""

    def __init__(
        self,
        *,
        current_version: int,
        expected_version: int,
        resource: str | None = None,
        message: str | None = None,
    ) -> None:
        self.current_version = current_version
        self.expected_version = expected_version
        self.resource = resource
        msg = (
            message
            or f"版本冲突：当前版本为 {current_version}，期望版本为 {expected_version}，请刷新后重试。"
        )
        super().__init__(msg, "version_conflict", 409)

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": str(self),
            "current_version": self.current_version,
            "expected_version": self.expected_version,
        }
        if self.resource:
            payload["resource"] = self.resource
        return payload


def _require(condition, status=403):
    if not condition:
        code = {403: "handoff_denied", 409: "handoff_changed", 503: "handoff_unavailable"}[status]
        raise StoreError("交接不可用，请重新核对权限与版本", code, status)


def _id(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _call(provider, **kwargs):
    try:
        return provider(**kwargs)
    except Exception as exc:  # noqa: BLE001 - provider details are private
        log.warning("handoff_provider_failed", error_type=type(exc).__name__)
        _require(False, 503)


def _key(item):
    return {name: item[name] for name in KEY}


def _public(item):
    return {name: item[name] for name in PUBLIC}


class TeamHandoff:
    """One trusted actor context per Host. All actors use the same private project journal."""

    def __init__(self, path, *, current_actor, directory, permission, mark_handoff, knowledge=None):
        self.path = path
        self.current_actor = current_actor
        self.directory = directory
        self.permission = permission
        self.mark = mark_handoff
        self.knowledge = knowledge
        with self._db(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS decisions (
                item TEXT NOT NULL, revision INTEGER NOT NULL, event TEXT NOT NULL,
                PRIMARY KEY (item, revision))""")
            db.execute("""CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_id TEXT NOT NULL,
                resource TEXT NOT NULL,
                action TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                detail TEXT)""")

    @contextmanager
    def _db(self, *, write=False):
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        except (sqlite3.Error, OSError, json.JSONDecodeError) as exc:
            log.error("handoff_journal_failed", error_type=type(exc).__name__)
            raise StoreError("交接记录不可用", "handoff_unavailable", 503) from exc

    def _project(self, actor_id, team_id, project_id):
        scope = {"actor_id": actor_id, "team_id": team_id, "project_id": project_id}
        _require(all(map(_id, scope.values())) and _call(self.current_actor) == actor_id)
        project = deepcopy(_call(self.directory, **scope))
        _require(isinstance(project, dict) and isinstance(project.get("items"), list), 503)
        _require(all(project.get(k) == v for k, v in scope.items()))
        seen = set()
        for item in project["items"]:
            _require(isinstance(item, dict) and item.get("visibility") == "team")
            _require(item.get("team_id") == team_id and item.get("project_id") == project_id)
            _require(
                all(_id(item.get(k)) for k in (*KEY, "author_id"))
                and "owner_id" in item
                and (item["owner_id"] is None or _id(item["owner_id"])),
                503,
            )
            identity = (item["kind"], item["object_id"])
            _require(identity not in seen, 409)
            seen.add(identity)
        return project

    @staticmethod
    def _target(project, key):
        _require(set(key) == set(KEY) and all(map(_id, key.values())))
        for item in project["items"]:
            if _key(item) == key:
                return item
        raise StoreError("请刷新交接清单", "handoff_changed", 409)

    def _index(self, project, target=None):
        fields = ("actor_id", "team_id", "project_id", "origin", "user_id", "workspace_id")
        _require(all(_id(project.get(k)) for k in fields), 503)
        items = []
        for item in project["items"]:
            if (
                item["kind"] == EVIDENCE
                and (target is None or _key(item) == target)
                and self.authorized(actor_id=project["actor_id"], action="view", **_key(item))
            ):
                items.append(
                    {**_public(item), "visibility": "team", "sources": item.get("sources")}
                )
        return {**{k: project[k] for k in fields}, "items": items}

    def index(self, *, actor_id, team_id, project_id):
        return self._index(self._project(actor_id, team_id, project_id))

    async def _visible(self, scope, target=None):
        project = self._project(**scope)
        items = project["items"] if target is None else [self._target(project, target)]
        if any(i["kind"] == EVIDENCE for i in items):
            _require(self.knowledge is not None, 503)

            def index(**query):
                _require(query == scope)
                return self._index(self._project(**query), target)

            try:
                rows = await self.knowledge(index).list_team_items(**scope)
            except OSError as exc:
                log.warning("handoff_knowledge_unavailable", error_type=type(exc).__name__)
                raise StoreError("交接资料暂时不可用", "handoff_unavailable", 503) from None
            _require(isinstance(rows, list), 503)
            items = [i for i in items if i["kind"] != EVIDENCE or _public(i) in rows]
            _require(project == self._project(**scope), 409)
        return project, items

    def authorized(self, *, actor_id, action, **key):
        if not (_id(actor_id) and set(key) == set(KEY) and all(map(_id, key.values()))):
            return False
        try:
            return self.permission(actor_id=actor_id, action=action, **key) is True
        except Exception as exc:  # noqa: BLE001 - permission uncertainty must deny
            log.warning("handoff_permission_unavailable", error_type=type(exc).__name__)
            return False

    @staticmethod
    def _identity(key):
        return json.dumps([key[k] for k in KEY])

    def _last(self, db, key):
        row = db.execute(
            "SELECT revision,event FROM decisions WHERE item=? ORDER BY revision DESC LIMIT 1",
            (self._identity(key),),
        ).fetchone()
        if not row:
            return {"state": "unassigned", "assignee_id": None, "candidate_id": None, "revision": 0}
        event = json.loads(row[1])
        return {
            **{k: event[k] for k in ("state", "assignee_id", "candidate_id")},
            "revision": row[0],
        }

    async def inventory(self, *, actor_id, team_id, project_id):
        scope = {"actor_id": actor_id, "team_id": team_id, "project_id": project_id}
        project, items = await self._visible(scope)
        with self._db() as db:
            _require(project == self._project(**scope), 409)
            return [
                {**_public(item), **self._last(db, _key(item))}
                for item in items
                if self.authorized(actor_id=actor_id, action="view", **_key(item))
            ]

    def read_assignment(self, *, actor_id, **key):
        _require(set(key) == set(KEY) and all(map(_id, key.values())))
        with self._db() as db:
            self._target(self._project(actor_id, key["team_id"], key["project_id"]), key)
            _require(self.authorized(actor_id=actor_id, action="view", **key))
            state = self._last(db, key)
            if state["state"] == "accepted":
                _require(self.authorized(actor_id=state["assignee_id"], action="execute", **key))
            return {k: state[k] for k in ("state", "assignee_id", "revision")}

    def approval_current(self, *, actor_id, approver_id, revision, **key):
        """Delivery must separately verify approval scope, inputs, targets and expiry."""
        state = self.read_assignment(actor_id=actor_id, **key)
        return (
            type(revision) is int
            and state == {"state": "accepted", "assignee_id": actor_id, "revision": revision}
            and self.authorized(actor_id=approver_id, action="approve", **key)
            and self.read_assignment(actor_id=actor_id, **key) == state
        )

    def list_audit_log(
        self, *, resource: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        with self._db() as db:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='audit_log' LIMIT 1"
            ).fetchone()
            if exists is None:
                return []
            if resource is not None:
                rows = db.execute(
                    "SELECT actor_id, resource, action, timestamp, detail "
                    "FROM audit_log WHERE resource=? ORDER BY id DESC LIMIT ?",
                    (resource, bounded),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT actor_id, resource, action, timestamp, detail "
                    "FROM audit_log ORDER BY id DESC LIMIT ?",
                    (bounded,),
                ).fetchall()
        entries: list[dict[str, Any]] = []
        for row in rows:
            entry: dict[str, Any] = {
                "actor_id": row[0],
                "resource": row[1],
                "action": row[2],
                "timestamp": row[3],
            }
            if row[4]:
                entry["detail"] = json.loads(row[4])
            entries.append(entry)
        return entries

    async def decide(
        self, *, actor_id, decision, revision, candidate_id=None, expected_version=None, **key
    ):
        _require(decision in ("offer", "accept", "decline") and type(revision) is int)
        _require(candidate_id is None or (decision == "offer" and _id(candidate_id)))
        _require(set(key) == set(KEY) and all(map(_id, key.values())))
        _require(
            _call(self.current_actor) == actor_id
            and self.authorized(actor_id=actor_id, action="view", **key)
            and self.authorized(actor_id=actor_id, action=decision, **key)
        )
        scope = {"actor_id": actor_id, "team_id": key["team_id"], "project_id": key["project_id"]}
        project, items = await self._visible(scope, key)
        _require(len(items) == 1)
        item = items[0]
        resource_ref = f"{key['team_id']}/{key['project_id']}/{key['kind']}/{key['object_id']}"

        def check():
            _require(project == self._project(**scope), 409)
            for action in ("view", decision):
                _require(self.authorized(actor_id=actor_id, action=action, **key))
            receiver = (
                candidate_id if decision == "offer" else actor_id if decision == "accept" else None
            )
            if receiver:
                _require(self.authorized(actor_id=receiver, action="execute", **key))

        with self._db(write=True) as db:
            check()
            old = self._last(db, key)
            if expected_version is not None:
                try:
                    assert_optimistic_version(
                        old["revision"], expected_version, resource=resource_ref
                    )
                except OptimisticLockConflictError as exc:
                    raise HandoffConflictError(
                        current_version=exc.current_version,
                        expected_version=exc.expected_version,
                        resource=exc.resource,
                        message=exc.message,
                    ) from exc
            _require(old["revision"] == revision, 409)
            if decision != "offer":
                _require(old["state"] == "offered", 409)
                _require(old["candidate_id"] in (None, actor_id))
            plans = item.get("plan_ids")
            _require(isinstance(plans, list) and all(map(_id, plans)), 503)
            if decision in ("offer", "accept"):
                for plan_id in plans:
                    _require(_call(self.mark, plan_id=plan_id) is None, 503)
            check()
            event = {
                "state": {"offer": "offered", "accept": "accepted", "decline": "unassigned"}[
                    decision
                ],
                "assignee_id": actor_id if decision == "accept" else None,
                "candidate_id": candidate_id,
                "actor_id": actor_id,
                "author_id": item["author_id"],
                "owner_id": item["owner_id"],
                "decision": decision,
            }
            new_revision = revision + 1
            db.execute(
                "INSERT INTO decisions VALUES (?,?,?)",
                (self._identity(key), new_revision, json.dumps(event)),
            )
            audit_entry = build_audit_entry(
                actor_id=actor_id,
                resource=resource_ref,
                action=f"handoff.{decision}",
                detail={
                    "revision": new_revision,
                    "state": event["state"],
                    "candidate_id": candidate_id,
                },
            )
            db.execute(
                "INSERT INTO audit_log (actor_id, resource, action, timestamp, detail) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    audit_entry["actor_id"],
                    audit_entry["resource"],
                    audit_entry["action"],
                    audit_entry["timestamp"],
                    json.dumps(audit_entry.get("detail") or {}),
                ),
            )
            return self._last(db, key)
