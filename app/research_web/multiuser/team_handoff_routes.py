"""Production RBAC HTTP routes for R33.1 project team handoff checklists & decisions."""

from __future__ import annotations

import json
import pathlib
import sqlite3
from contextlib import closing, contextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..store import StoreError
from .accounts import Account, AccountError, AccountStore
from .collaboration_policy import (
    OptimisticLockConflictError,
    WorkspaceRole,
    assert_optimistic_version,
    build_audit_entry,
    can_admin,
    can_edit,
    can_read,
    next_optimistic_version,
    normalize_role,
    resolve_workspace_role,
    utc_now_iso,
)
from .team_handoff import EVIDENCE, HandoffConflictError, TeamHandoff

log = get_logger(__name__)
router = APIRouter(prefix="/api/server/team-handoff", tags=["team-handoff"])

_Id = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
]
_TeamIdPath = Annotated[str, Path(min_length=1, max_length=128, description="团队或用户组标识")]
_ProjectIdPath = Annotated[str, Path(min_length=1, max_length=128, description="团队项目标识")]
_KindPath = Annotated[str, Path(min_length=1, max_length=64, description="交接对象类型")]
_ObjectIdPath = Annotated[str, Path(min_length=1, max_length=128, description="交接对象标识")]

_PRIVATE_KINDS = frozenset(
    {"private_note", "personal_note", "personal_credential", "private_draft"}
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ChecklistItemInput(_StrictModel):
    kind: _Id
    object_id: _Id
    version: _Id
    author_id: _Id
    owner_id: _Id | None = None
    visibility: Literal["team", "private", "personal"] = "team"
    plan_ids: list[_Id] = Field(default_factory=list, max_length=32)


class CreateChecklistRequest(_StrictModel):
    items: list[ChecklistItemInput] = Field(min_length=1, max_length=128)
    expected_version: int | None = Field(default=None, ge=0)


class OfferItemRequest(_StrictModel):
    version: _Id
    revision: int = Field(ge=0)
    candidate_id: _Id | None = None
    expected_version: int | None = Field(default=None, ge=0)


class DecisionRequest(_StrictModel):
    version: _Id
    revision: int = Field(ge=0)
    expected_version: int | None = Field(default=None, ge=0)


class SetMemberRoleRequest(_StrictModel):
    role: Literal["owner", "editor", "viewer"]


class RestoreItemRequest(_StrictModel):
    expected_version: int | None = Field(default=None, ge=0)


def _no_store(payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers={"Cache-Control": "no-store"})


def _authenticated_user(request: Request) -> Account | None:
    account = getattr(request.state, "user", None)
    if (
        not isinstance(account, Account)
        or not account.enabled
        or not account.id.strip()
        or request.headers.getlist("X-RWB-Page-User") != [account.id]
        or any(value != account.id for value in request.query_params.getlist("rwb_user"))
    ):
        return None
    return account


class TeamHandoffService:
    """Server-side project handoff store + RBAC binding wrapping `TeamHandoff`."""

    def __init__(self, accounts: AccountStore, root: pathlib.Path | None = None):
        self.accounts = accounts
        # Keep construction side-effect free: never touch `accounts.root / "shared"` until needed.
        self.shared_root = pathlib.Path(root) if root is not None else (accounts.root / "shared")
        self.directory_path = self.shared_root / "team-handoff-projects.sqlite3"
        self.decisions_path = self.shared_root / "team-handoff-decisions.sqlite3"

    @staticmethod
    def _ensure_dir_schema(db: sqlite3.Connection) -> None:
        db.execute("""CREATE TABLE IF NOT EXISTS project_items (
                team_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                object_id TEXT NOT NULL,
                version TEXT NOT NULL,
                author_id TEXT NOT NULL,
                owner_id TEXT,
                plan_ids TEXT NOT NULL,
                lock_version INTEGER NOT NULL DEFAULT 1,
                deleted_at TEXT DEFAULT NULL,
                deleted_by TEXT DEFAULT NULL,
                PRIMARY KEY (team_id, project_id, kind, object_id)
            )""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(project_items)").fetchall()}
        if "lock_version" not in columns:
            db.execute(
                "ALTER TABLE project_items ADD COLUMN lock_version INTEGER NOT NULL DEFAULT 1"
            )
        if "deleted_at" not in columns:
            db.execute("ALTER TABLE project_items ADD COLUMN deleted_at TEXT DEFAULT NULL")
        if "deleted_by" not in columns:
            db.execute("ALTER TABLE project_items ADD COLUMN deleted_by TEXT DEFAULT NULL")
        db.execute("""CREATE TABLE IF NOT EXISTS project_meta (
                team_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (team_id, project_id)
            )""")
        db.execute("""CREATE TABLE IF NOT EXISTS project_member_roles (
                team_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                workspace_role TEXT NOT NULL CHECK(workspace_role IN ('owner', 'editor', 'viewer')),
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (team_id, project_id, user_id)
            )""")
        db.execute("""CREATE TABLE IF NOT EXISTS handoff_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                team_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                resource TEXT NOT NULL,
                action TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                detail TEXT
            )""")
        db.execute("""CREATE TABLE IF NOT EXISTS marked_plans (
                plan_id TEXT PRIMARY KEY
            )""")

    @staticmethod
    def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
        return (
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
                (table_name,),
            ).fetchone()
            is not None
        )

    @staticmethod
    def _record_audit(
        db: sqlite3.Connection,
        *,
        team_id: str,
        project_id: str,
        actor_id: str,
        resource: str,
        action: str,
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entry = build_audit_entry(
            actor_id=actor_id,
            resource=resource,
            action=action,
            detail=detail,
        )
        db.execute(
            """INSERT INTO handoff_audit_log
               (team_id, project_id, actor_id, resource, action, timestamp, detail)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                team_id,
                project_id,
                entry["actor_id"],
                entry["resource"],
                entry["action"],
                entry["timestamp"],
                json.dumps(entry.get("detail") or {}),
            ),
        )
        return entry

    @contextmanager
    def _dir_db(self, *, write: bool = False):
        try:
            if write:
                self.shared_root.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.directory_path)) as db, db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if write:
                    self._ensure_dir_schema(db)
                yield db
        except (sqlite3.Error, OSError, json.JSONDecodeError) as exc:
            log.error("team_handoff_directory_failed", error_type=type(exc).__name__)
            raise StoreError("交接清单存储不可用", "handoff_unavailable", 503) from exc

    def _user_or_none(self, user_id: str) -> Account | None:
        try:
            user = self.accounts.get_user(user_id)
        except AccountError:
            return None
        return user if user.enabled else None

    def _in_team(self, user: Account, team_id: str) -> bool:
        if user.role == "admin":
            return True
        try:
            gov = self.accounts.get_user_governance(user.id)
        except AccountError:
            return False
        return gov.get("user_group") == team_id

    def _load_items(
        self, team_id: str, project_id: str, *, include_deleted: bool = False
    ) -> list[dict[str, Any]]:
        if not self.directory_path.exists():
            return []
        with self._dir_db() as db:
            if not self._table_exists(db, "project_items"):
                return []
            columns = {row[1] for row in db.execute("PRAGMA table_info(project_items)").fetchall()}
            has_soft_delete = "deleted_at" in columns and "lock_version" in columns
            if has_soft_delete:
                where_deleted = "" if include_deleted else "AND deleted_at IS NULL"
                rows = db.execute(
                    f"""SELECT team_id, project_id, kind, object_id, version, author_id,
                               owner_id, plan_ids, lock_version, deleted_at, deleted_by
                        FROM project_items
                        WHERE team_id = ? AND project_id = ? {where_deleted}
                        ORDER BY kind, object_id""",
                    (team_id, project_id),
                ).fetchall()
            else:
                rows = db.execute(
                    """SELECT team_id, project_id, kind, object_id, version, author_id,
                              owner_id, plan_ids
                       FROM project_items
                       WHERE team_id = ? AND project_id = ?
                       ORDER BY kind, object_id""",
                    (team_id, project_id),
                ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item: dict[str, Any] = {
                "team_id": row[0],
                "project_id": row[1],
                "kind": row[2],
                "object_id": row[3],
                "version": row[4],
                "author_id": row[5],
                "owner_id": row[6],
                "visibility": "team",
                "plan_ids": json.loads(row[7]),
            }
            if include_deleted:
                item["lock_version"] = int(row[8]) if len(row) > 8 and row[8] is not None else 1
                item["deleted_at"] = row[9] if len(row) > 9 else None
                item["deleted_by"] = row[10] if len(row) > 10 else None
            items.append(item)
        return items

    def _explicit_role(self, user_id: str, team_id: str, project_id: str) -> WorkspaceRole | None:
        if not self.directory_path.exists():
            return None
        with self._dir_db() as db:
            if not self._table_exists(db, "project_member_roles"):
                return None
            row = db.execute(
                """SELECT workspace_role FROM project_member_roles
                   WHERE team_id = ? AND project_id = ? AND user_id = ?""",
                (team_id, project_id, user_id),
            ).fetchone()
        return normalize_role(row[0]) if row is not None else None

    def resolve_role(self, user: Account, team_id: str, project_id: str) -> WorkspaceRole | None:
        if not user.enabled:
            return None
        if user.role == "admin":
            return WorkspaceRole.OWNER
        if not self._in_team(user, team_id):
            return None
        explicit = self._explicit_role(user.id, team_id, project_id)
        if explicit is not None:
            return explicit
        existing = self._load_items(team_id, project_id)
        is_owner = bool(existing) and all(item["owner_id"] == user.id for item in existing)
        return resolve_workspace_role(
            account_role=user.role,
            is_owner=is_owner,
            is_member=True,
        )

    def _can_initiate(self, actor: Account, team_id: str, project_id: str) -> bool:
        return can_admin(self.resolve_role(actor, team_id, project_id))

    def set_member_role(
        self,
        actor: Account,
        team_id: str,
        project_id: str,
        target_user_id: str,
        role: WorkspaceRole | str,
    ) -> dict[str, Any]:
        if not can_admin(self.resolve_role(actor, team_id, project_id)):
            log.warning(
                "team_handoff_role_update_denied",
                team_id=team_id,
                project_id=project_id,
                actor_id=actor.id,
            )
            raise StoreError("仅团队管理员或项目所有者可调整成员角色", "handoff_denied", 403)
        normalized = normalize_role(role)
        if normalized is None:
            raise StoreError("无效的协作角色", "invalid_role", 422)
        target_user = self._user_or_none(target_user_id)
        if target_user is None or not self._in_team(target_user, team_id):
            raise StoreError("目标成员不存在或不属于当前团队", "handoff_denied", 403)
        now_iso = utc_now_iso()
        with self._dir_db(write=True) as db:
            db.execute(
                """INSERT INTO project_member_roles
                   (team_id, project_id, user_id, workspace_role, updated_by, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(team_id, project_id, user_id)
                   DO UPDATE SET workspace_role=excluded.workspace_role,
                                 updated_by=excluded.updated_by,
                                 updated_at=excluded.updated_at""",
                (team_id, project_id, target_user.id, normalized.value, actor.id, now_iso),
            )
            self._record_audit(
                db,
                team_id=team_id,
                project_id=project_id,
                actor_id=actor.id,
                resource=f"role:{team_id}/{project_id}/{target_user.id}",
                action="role.update",
                detail={"target_user_id": target_user.id, "role": normalized.value},
            )
        log.info(
            "team_handoff_role_updated",
            team_id=team_id,
            project_id=project_id,
            target_user_id=target_user.id,
            role=normalized.value,
        )
        return {
            "team_id": team_id,
            "project_id": project_id,
            "user_id": target_user.id,
            "role": normalized.value,
            "updated_at": now_iso,
        }

    def _engine_for(self, actor: Account) -> TeamHandoff:
        def directory(*, actor_id: str, team_id: str, project_id: str) -> dict[str, Any]:
            if actor_id != actor.id or not can_read(self.resolve_role(actor, team_id, project_id)):
                raise StoreError("无权访问团队项目交接清单", "handoff_denied", 403)
            return {
                "actor_id": actor_id,
                "team_id": team_id,
                "project_id": project_id,
                "items": self._load_items(team_id, project_id),
            }

        def permission(
            *,
            actor_id: str,
            action: str,
            team_id: str,
            project_id: str,
            kind: str,
            object_id: str,
            version: str,
        ) -> bool:
            target_user = self._user_or_none(actor_id)
            if target_user is None:
                return False
            role = self.resolve_role(target_user, team_id, project_id)
            if role is None:
                return False
            if target_user.role == "admin":
                return action in {"view", "offer", "accept", "decline", "execute", "approve"}
            items = self._load_items(team_id, project_id)
            matched = next(
                (
                    row
                    for row in items
                    if row["kind"] == kind
                    and row["object_id"] == object_id
                    and row["version"] == version
                ),
                None,
            )
            if matched is None:
                return False
            if action == "view":
                return can_read(role)
            if action in {"accept", "decline", "execute"}:
                return can_edit(role)
            if action == "offer":
                return can_admin(role) or (can_edit(role) and matched["owner_id"] == target_user.id)
            if action == "approve":
                return can_admin(role)
            return False

        def mark_handoff(*, plan_id: str) -> None:
            with self._dir_db(write=True) as db:
                db.execute("INSERT OR IGNORE INTO marked_plans(plan_id) VALUES (?)", (plan_id,))

        return TeamHandoff(
            self.decisions_path,
            current_actor=lambda: actor.id,
            directory=directory,
            permission=permission,
            mark_handoff=mark_handoff,
        )

    async def create_checklist(
        self,
        actor: Account,
        team_id: str,
        project_id: str,
        payload: CreateChecklistRequest,
    ) -> dict[str, Any]:
        if not self._can_initiate(actor, team_id, project_id):
            log.warning("team_handoff_initiate_denied", team_id=team_id, project_id=project_id)
            raise StoreError("仅团队管理员或项目负责人可发起交接清单", "handoff_denied", 403)
        team_items: list[ChecklistItemInput] = []
        excluded_private_count = 0
        seen: set[tuple[str, str]] = set()
        for item in payload.items:
            if item.visibility != "team" or item.kind in _PRIVATE_KINDS or item.kind == EVIDENCE:
                excluded_private_count += 1
                continue
            identity = (item.kind, item.object_id)
            if identity in seen:
                raise StoreError("交接清单中存在重复对象", "handoff_changed", 409)
            seen.add(identity)
            team_items.append(item)
        now_iso = utc_now_iso()
        with self._dir_db(write=True) as db:
            meta_row = db.execute(
                "SELECT version FROM project_meta WHERE team_id = ? AND project_id = ?",
                (team_id, project_id),
            ).fetchone()
            current_version = int(meta_row[0]) if meta_row is not None else 0
            try:
                assert_optimistic_version(
                    current_version,
                    payload.expected_version,
                    resource=f"checklist:{team_id}/{project_id}",
                )
            except OptimisticLockConflictError as exc:
                raise HandoffConflictError(
                    current_version=exc.current_version,
                    expected_version=exc.expected_version,
                    resource=exc.resource,
                    message=exc.message,
                ) from exc
            new_version = next_optimistic_version(current_version)
            db.execute(
                """INSERT INTO project_meta (team_id, project_id, version, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(team_id, project_id)
                   DO UPDATE SET version=excluded.version, updated_at=excluded.updated_at""",
                (team_id, project_id, new_version, now_iso),
            )
            for item in team_items:
                existing_row = db.execute(
                    """SELECT lock_version FROM project_items
                       WHERE team_id = ? AND project_id = ? AND kind = ? AND object_id = ?""",
                    (team_id, project_id, item.kind, item.object_id),
                ).fetchone()
                item_lock_version = (
                    next_optimistic_version(int(existing_row[0])) if existing_row is not None else 1
                )
                db.execute(
                    """INSERT INTO project_items
                       (team_id, project_id, kind, object_id, version, author_id, owner_id,
                        plan_ids, lock_version, deleted_at, deleted_by)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
                       ON CONFLICT(team_id, project_id, kind, object_id)
                       DO UPDATE SET version=excluded.version,
                                     author_id=excluded.author_id,
                                     owner_id=excluded.owner_id,
                                     plan_ids=excluded.plan_ids,
                                     lock_version=excluded.lock_version,
                                     deleted_at=NULL,
                                     deleted_by=NULL""",
                    (
                        team_id,
                        project_id,
                        item.kind,
                        item.object_id,
                        item.version,
                        item.author_id,
                        item.owner_id,
                        json.dumps(item.plan_ids),
                        item_lock_version,
                    ),
                )
            self._record_audit(
                db,
                team_id=team_id,
                project_id=project_id,
                actor_id=actor.id,
                resource=f"checklist:{team_id}/{project_id}",
                action="checklist.save",
                detail={
                    "version": new_version,
                    "team_items": len(team_items),
                    "excluded_private": excluded_private_count,
                },
            )
        items = await self.inventory(actor, team_id, project_id)
        log.info(
            "team_handoff_checklist_saved",
            team_id=team_id,
            project_id=project_id,
            version=new_version,
            team_items=len(team_items),
            excluded_private=excluded_private_count,
        )
        return {
            "team_id": team_id,
            "project_id": project_id,
            "version": new_version,
            "items": items,
            "excluded_private_count": excluded_private_count,
        }

    async def inventory(
        self, actor: Account, team_id: str, project_id: str
    ) -> list[dict[str, Any]]:
        if not can_read(self.resolve_role(actor, team_id, project_id)):
            raise StoreError("无权查看该团队项目的交接清单", "handoff_denied", 403)
        if not self.directory_path.exists():
            return []
        engine = self._engine_for(actor)
        return await engine.inventory(actor_id=actor.id, team_id=team_id, project_id=project_id)

    async def pending(
        self,
        actor: Account,
        team_id: str,
        project_id: str,
        *,
        state: Literal["all", "unassigned", "offered"] = "all",
        mine_only: bool = False,
    ) -> list[dict[str, Any]]:
        rows = await self.inventory(actor, team_id, project_id)
        allowed_states = {"unassigned", "offered"} if state == "all" else {state}
        filtered = [row for row in rows if row["state"] in allowed_states]
        if mine_only:
            filtered = [row for row in filtered if row.get("candidate_id") == actor.id]
        return filtered

    async def decide(
        self,
        actor: Account,
        *,
        team_id: str,
        project_id: str,
        kind: str,
        object_id: str,
        version: str,
        decision: Literal["offer", "accept", "decline"],
        revision: int,
        candidate_id: str | None = None,
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        role = self.resolve_role(actor, team_id, project_id)
        if not can_edit(role):
            raise StoreError("无权操作该团队交接项", "handoff_denied", 403)
        if not self.directory_path.exists():
            raise StoreError("请刷新交接清单", "handoff_changed", 409)
        engine = self._engine_for(actor)
        result = await engine.decide(
            actor_id=actor.id,
            decision=decision,
            revision=revision,
            candidate_id=candidate_id,
            expected_version=expected_version,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            version=version,
        )
        with self._dir_db(write=True) as db:
            self._record_audit(
                db,
                team_id=team_id,
                project_id=project_id,
                actor_id=actor.id,
                resource=f"item:{team_id}/{project_id}/{kind}/{object_id}",
                action=f"item.{decision}",
                detail={
                    "state": result["state"],
                    "revision": result["revision"],
                    "candidate_id": candidate_id,
                },
            )
        log.info(
            "team_handoff_decision_recorded",
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            decision=decision,
            state=result["state"],
        )
        return result

    def read_assignment(
        self,
        actor: Account,
        *,
        team_id: str,
        project_id: str,
        kind: str,
        object_id: str,
        version: str,
    ) -> dict[str, Any]:
        if not can_read(self.resolve_role(actor, team_id, project_id)):
            raise StoreError("无权查看该团队交接归属", "handoff_denied", 403)
        if not self.directory_path.exists():
            raise StoreError("请刷新交接清单", "handoff_changed", 409)
        engine = self._engine_for(actor)
        return engine.read_assignment(
            actor_id=actor.id,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            version=version,
        )

    def soft_delete_item(
        self,
        actor: Account,
        *,
        team_id: str,
        project_id: str,
        kind: str,
        object_id: str,
        expected_version: int | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        if not can_admin(self.resolve_role(actor, team_id, project_id)):
            raise StoreError("仅团队管理员或项目所有者可删除交接项", "handoff_denied", 403)
        if not self.directory_path.exists():
            raise StoreError("交接项不存在", "handoff_not_found", 404)
        clean_reason = "".join(ch for ch in reason.strip() if ord(ch) >= 32 and ord(ch) != 127)[
            :200
        ]
        now_iso = utc_now_iso()
        resource_ref = f"item:{team_id}/{project_id}/{kind}/{object_id}"
        with self._dir_db(write=True) as db:
            row = db.execute(
                """SELECT lock_version, deleted_at FROM project_items
                   WHERE team_id = ? AND project_id = ? AND kind = ? AND object_id = ?""",
                (team_id, project_id, kind, object_id),
            ).fetchone()
            if row is None:
                raise StoreError("交接项不存在", "handoff_not_found", 404)
            if row[1] is not None:
                raise StoreError("交接项已处于软删除状态", "handoff_already_deleted", 409)
            current_lock = int(row[0]) if row[0] is not None else 1
            try:
                assert_optimistic_version(current_lock, expected_version, resource=resource_ref)
            except OptimisticLockConflictError as exc:
                raise HandoffConflictError(
                    current_version=exc.current_version,
                    expected_version=exc.expected_version,
                    resource=exc.resource,
                    message=exc.message,
                ) from exc
            new_lock = next_optimistic_version(current_lock)
            db.execute(
                """UPDATE project_items
                   SET deleted_at = ?, deleted_by = ?, lock_version = ?
                   WHERE team_id = ? AND project_id = ? AND kind = ? AND object_id = ?""",
                (now_iso, actor.id, new_lock, team_id, project_id, kind, object_id),
            )
            self._record_audit(
                db,
                team_id=team_id,
                project_id=project_id,
                actor_id=actor.id,
                resource=resource_ref,
                action="item.soft_delete",
                detail={"version": new_lock, "reason": clean_reason},
            )
        log.info(
            "team_handoff_item_soft_deleted",
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            actor_id=actor.id,
        )
        return {
            "team_id": team_id,
            "project_id": project_id,
            "kind": kind,
            "object_id": object_id,
            "deleted_at": now_iso,
            "deleted_by": actor.id,
            "version": new_lock,
        }

    def restore_item(
        self,
        actor: Account,
        *,
        team_id: str,
        project_id: str,
        kind: str,
        object_id: str,
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        if not can_admin(self.resolve_role(actor, team_id, project_id)):
            raise StoreError("仅团队管理员或项目所有者可恢复交接项", "handoff_denied", 403)
        if not self.directory_path.exists():
            raise StoreError("交接项不存在", "handoff_not_found", 404)
        resource_ref = f"item:{team_id}/{project_id}/{kind}/{object_id}"
        with self._dir_db(write=True) as db:
            row = db.execute(
                """SELECT lock_version, deleted_at FROM project_items
                   WHERE team_id = ? AND project_id = ? AND kind = ? AND object_id = ?""",
                (team_id, project_id, kind, object_id),
            ).fetchone()
            if row is None:
                raise StoreError("交接项不存在", "handoff_not_found", 404)
            if row[1] is None:
                raise StoreError("交接项未被删除，无需恢复", "handoff_not_deleted", 409)
            current_lock = int(row[0]) if row[0] is not None else 1
            try:
                assert_optimistic_version(current_lock, expected_version, resource=resource_ref)
            except OptimisticLockConflictError as exc:
                raise HandoffConflictError(
                    current_version=exc.current_version,
                    expected_version=exc.expected_version,
                    resource=exc.resource,
                    message=exc.message,
                ) from exc
            new_lock = next_optimistic_version(current_lock)
            db.execute(
                """UPDATE project_items
                   SET deleted_at = NULL, deleted_by = NULL, lock_version = ?
                   WHERE team_id = ? AND project_id = ? AND kind = ? AND object_id = ?""",
                (new_lock, team_id, project_id, kind, object_id),
            )
            self._record_audit(
                db,
                team_id=team_id,
                project_id=project_id,
                actor_id=actor.id,
                resource=resource_ref,
                action="item.restore",
                detail={"version": new_lock},
            )
        log.info(
            "team_handoff_item_restored",
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            actor_id=actor.id,
        )
        return {
            "team_id": team_id,
            "project_id": project_id,
            "kind": kind,
            "object_id": object_id,
            "deleted_at": None,
            "restored_by": actor.id,
            "version": new_lock,
        }

    def list_deleted_items(
        self, actor: Account, team_id: str, project_id: str
    ) -> list[dict[str, Any]]:
        if not can_read(self.resolve_role(actor, team_id, project_id)):
            raise StoreError("无权查看该团队项目的已删除交接项", "handoff_denied", 403)
        all_items = self._load_items(team_id, project_id, include_deleted=True)
        return [item for item in all_items if item.get("deleted_at") is not None]

    def list_audit_log(
        self, actor: Account, team_id: str, project_id: str, *, limit: int = 100
    ) -> list[dict[str, Any]]:
        if not can_read(self.resolve_role(actor, team_id, project_id)):
            raise StoreError("无权查看该团队项目的审计日志", "handoff_denied", 403)
        if not self.directory_path.exists():
            return []
        bounded = max(1, min(int(limit), 500))
        with self._dir_db() as db:
            if not self._table_exists(db, "handoff_audit_log"):
                return []
            rows = db.execute(
                """SELECT actor_id, resource, action, timestamp, detail
                   FROM handoff_audit_log
                   WHERE team_id = ? AND project_id = ?
                   ORDER BY id DESC LIMIT ?""",
                (team_id, project_id, bounded),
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

    def reassign_owner(self, *, from_user_id: str, to_user_id: str, actor_id: str) -> int:
        if not self.directory_path.exists():
            return 0
        with self._dir_db(write=True) as db:
            rows = db.execute(
                """SELECT team_id, project_id, kind, object_id, lock_version
                   FROM project_items
                   WHERE owner_id = ? AND deleted_at IS NULL""",
                (from_user_id,),
            ).fetchall()
            for row in rows:
                new_lock = next_optimistic_version(int(row[4]) if row[4] is not None else 1)
                db.execute(
                    """UPDATE project_items
                       SET owner_id = ?, lock_version = ?
                       WHERE team_id = ? AND project_id = ? AND kind = ? AND object_id = ?""",
                    (to_user_id, new_lock, row[0], row[1], row[2], row[3]),
                )
                self._record_audit(
                    db,
                    team_id=row[0],
                    project_id=row[1],
                    actor_id=actor_id,
                    resource=f"item:{row[0]}/{row[1]}/{row[2]}/{row[3]}",
                    action="owner.handover",
                    detail={
                        "from_user_id": from_user_id,
                        "to_user_id": to_user_id,
                        "version": new_lock,
                    },
                )
        return len(rows)


def configure(app: Any, accounts: AccountStore) -> TeamHandoffService:
    service = TeamHandoffService(accounts)
    app.state.team_handoff_service = service
    return service


def _service(request: Request) -> TeamHandoffService:
    svc = getattr(request.app.state, "team_handoff_service", None)
    if not isinstance(svc, TeamHandoffService):
        raise StoreError("团队交接服务未配置", "handoff_unavailable", 503)
    return svc


def _store_error_response(exc: StoreError) -> JSONResponse:
    if isinstance(exc, HandoffConflictError):
        return _no_store(exc.to_payload(), status_code=exc.status)
    return _no_store({"code": exc.code, "message": str(exc)}, status_code=exc.status)


@router.post("/projects/{team_id}/{project_id}/checklist", status_code=201)
async def create_handoff_checklist(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    body: CreateChecklistRequest,
    request: Request,
) -> JSONResponse:
    """创建或更新团队项目交接清单（仅团队管理员或项目负责人可发起，自动剔除私人笔记）。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        result = await _service(request).create_checklist(user, team_id, project_id, body)
        return _no_store(result, status_code=201)
    except StoreError as exc:
        return _store_error_response(exc)


@router.get("/projects/{team_id}/{project_id}/inventory")
async def get_handoff_inventory(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    request: Request,
) -> JSONResponse:
    """查询团队项目全部可见交接项及最新状态，绝不暴露私人材料。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        items = await _service(request).inventory(user, team_id, project_id)
        return _no_store({"team_id": team_id, "project_id": project_id, "items": items})
    except StoreError as exc:
        return _store_error_response(exc)


@router.get("/projects/{team_id}/{project_id}/pending")
async def list_pending_handoff_items(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    request: Request,
    state: Literal["all", "unassigned", "offered"] = Query(
        default="all", description="筛选待分配或已指派待确认的交接项"
    ),
    mine_only: bool = Query(default=False, description="仅显示指派给当前登录用户的交接项"),
) -> JSONResponse:
    """列出未认领、已拒接或待当前接收人确认的交接事项。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        items = await _service(request).pending(
            user, team_id, project_id, state=state, mine_only=mine_only
        )
        return _no_store({"team_id": team_id, "project_id": project_id, "items": items})
    except StoreError as exc:
        return _store_error_response(exc)


@router.post("/projects/{team_id}/{project_id}/items/{kind}/{object_id}/offer")
async def offer_handoff_item(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    kind: _KindPath,
    object_id: _ObjectIdPath,
    body: OfferItemRequest,
    request: Request,
) -> JSONResponse:
    """将指定团队交接项指派给具备执行权限的接收人。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        result = await _service(request).decide(
            user,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            version=body.version,
            decision="offer",
            revision=body.revision,
            candidate_id=body.candidate_id,
            expected_version=body.expected_version,
        )
        return _no_store(result)
    except StoreError as exc:
        return _store_error_response(exc)


@router.post("/projects/{team_id}/{project_id}/items/{kind}/{object_id}/accept")
async def accept_handoff_item(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    kind: _KindPath,
    object_id: _ObjectIdPath,
    body: DecisionRequest,
    request: Request,
) -> JSONResponse:
    """由指定接收人逐项确认接手交接项；无权人员或非指定接收人一律拒绝。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        result = await _service(request).decide(
            user,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            version=body.version,
            decision="accept",
            revision=body.revision,
            expected_version=body.expected_version,
        )
        return _no_store(result)
    except StoreError as exc:
        return _store_error_response(exc)


@router.post("/projects/{team_id}/{project_id}/items/{kind}/{object_id}/decline")
async def decline_handoff_item(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    kind: _KindPath,
    object_id: _ObjectIdPath,
    body: DecisionRequest,
    request: Request,
) -> JSONResponse:
    """由指定接收人拒绝接手交接项，事项明确保留在待分配清单中。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        result = await _service(request).decide(
            user,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            version=body.version,
            decision="decline",
            revision=body.revision,
            expected_version=body.expected_version,
        )
        return _no_store(result)
    except StoreError as exc:
        return _store_error_response(exc)


@router.get("/projects/{team_id}/{project_id}/items/{kind}/{object_id}/assignment")
async def read_handoff_assignment(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    kind: _KindPath,
    object_id: _ObjectIdPath,
    request: Request,
    version: str = Query(min_length=1, max_length=128, description="交接对象版本号"),
) -> JSONResponse:
    """实时核验并返回单项交接归属状态及修订号。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        result = _service(request).read_assignment(
            user,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            version=version,
        )
        return _no_store(result)
    except StoreError as exc:
        return _store_error_response(exc)


@router.put("/projects/{team_id}/{project_id}/roles/{user_id}")
async def update_handoff_member_role(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    user_id: _Id,
    body: SetMemberRoleRequest,
    request: Request,
) -> JSONResponse:
    """设置团队成员在该项目中的 Owner/Editor/Viewer 协作角色。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        result = _service(request).set_member_role(user, team_id, project_id, user_id, body.role)
        return _no_store(result)
    except StoreError as exc:
        return _store_error_response(exc)


@router.delete("/projects/{team_id}/{project_id}/items/{kind}/{object_id}")
async def soft_delete_handoff_item(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    kind: _KindPath,
    object_id: _ObjectIdPath,
    request: Request,
    expected_version: int | None = Query(default=None, ge=0, description="乐观锁期望版本号"),
    reason: str = Query(default="", max_length=200, description="软删除原因"),
) -> JSONResponse:
    """软删除团队交接项（标记 deleted_at 并写入审计日志，支持后续恢复）。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        result = _service(request).soft_delete_item(
            user,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            expected_version=expected_version,
            reason=reason,
        )
        return _no_store(result)
    except StoreError as exc:
        return _store_error_response(exc)


@router.post("/projects/{team_id}/{project_id}/items/{kind}/{object_id}/restore")
async def restore_handoff_item(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    kind: _KindPath,
    object_id: _ObjectIdPath,
    request: Request,
    body: RestoreItemRequest | None = None,
) -> JSONResponse:
    """恢复已软删除的团队交接项，并写入结构化审计记录。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        expected = body.expected_version if body is not None else None
        result = _service(request).restore_item(
            user,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            expected_version=expected,
        )
        return _no_store(result)
    except StoreError as exc:
        return _store_error_response(exc)


@router.get("/projects/{team_id}/{project_id}/deleted")
async def list_deleted_handoff_items(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    request: Request,
) -> JSONResponse:
    """列出已软删除但尚未清理的团队项目交接项。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        items = _service(request).list_deleted_items(user, team_id, project_id)
        return _no_store({"team_id": team_id, "project_id": project_id, "items": items})
    except StoreError as exc:
        return _store_error_response(exc)


@router.get("/projects/{team_id}/{project_id}/audit")
async def get_handoff_audit_log(
    team_id: _TeamIdPath,
    project_id: _ProjectIdPath,
    request: Request,
    limit: int = Query(default=100, ge=1, le=500, description="返回最新审计条数上限"),
) -> JSONResponse:
    """查询团队项目交接协作的结构化审计轨迹。"""
    user = _authenticated_user(request)
    if user is None:
        return _no_store({"code": "login_required"}, status_code=401)
    try:
        entries = _service(request).list_audit_log(user, team_id, project_id, limit=limit)
        return _no_store({"team_id": team_id, "project_id": project_id, "entries": entries})
    except StoreError as exc:
        return _store_error_response(exc)
