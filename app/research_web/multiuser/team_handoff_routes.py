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
from .team_handoff import EVIDENCE, TeamHandoff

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


class OfferItemRequest(_StrictModel):
    version: _Id
    revision: int = Field(ge=0)
    candidate_id: _Id | None = None


class DecisionRequest(_StrictModel):
    version: _Id
    revision: int = Field(ge=0)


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
                PRIMARY KEY (team_id, project_id, kind, object_id)
            )""")
        db.execute("""CREATE TABLE IF NOT EXISTS marked_plans (
                plan_id TEXT PRIMARY KEY
            )""")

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

    def _load_items(self, team_id: str, project_id: str) -> list[dict[str, Any]]:
        if not self.directory_path.exists():
            return []
        with self._dir_db() as db:
            rows = db.execute(
                """SELECT team_id, project_id, kind, object_id, version, author_id, owner_id, plan_ids
                   FROM project_items
                   WHERE team_id = ? AND project_id = ?
                   ORDER BY kind, object_id""",
                (team_id, project_id),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            items.append(
                {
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
            )
        return items

    def _can_initiate(self, actor: Account, team_id: str, project_id: str) -> bool:
        if actor.role == "admin":
            return True
        if not self._in_team(actor, team_id):
            return False
        existing = self._load_items(team_id, project_id)
        return bool(existing) and all(item["owner_id"] == actor.id for item in existing)

    def _engine_for(self, actor: Account) -> TeamHandoff:
        def directory(*, actor_id: str, team_id: str, project_id: str) -> dict[str, Any]:
            if actor_id != actor.id or not self._in_team(actor, team_id):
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
            if target_user is None or not self._in_team(target_user, team_id):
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
            if action in {"view", "accept", "decline", "execute"}:
                return True
            if action == "offer":
                return matched["owner_id"] == target_user.id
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
        with self._dir_db(write=True) as db:
            for item in team_items:
                db.execute(
                    """INSERT OR REPLACE INTO project_items
                       (team_id, project_id, kind, object_id, version, author_id, owner_id, plan_ids)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        team_id,
                        project_id,
                        item.kind,
                        item.object_id,
                        item.version,
                        item.author_id,
                        item.owner_id,
                        json.dumps(item.plan_ids),
                    ),
                )
        items = await self.inventory(actor, team_id, project_id)
        log.info(
            "team_handoff_checklist_saved",
            team_id=team_id,
            project_id=project_id,
            team_items=len(team_items),
            excluded_private=excluded_private_count,
        )
        return {
            "team_id": team_id,
            "project_id": project_id,
            "items": items,
            "excluded_private_count": excluded_private_count,
        }

    async def inventory(
        self, actor: Account, team_id: str, project_id: str
    ) -> list[dict[str, Any]]:
        if not self._in_team(actor, team_id):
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
    ) -> dict[str, Any]:
        if not self._in_team(actor, team_id):
            raise StoreError("无权操作该团队交接项", "handoff_denied", 403)
        if not self.directory_path.exists():
            raise StoreError("请刷新交接清单", "handoff_changed", 409)
        engine = self._engine_for(actor)
        result = await engine.decide(
            actor_id=actor.id,
            decision=decision,
            revision=revision,
            candidate_id=candidate_id,
            team_id=team_id,
            project_id=project_id,
            kind=kind,
            object_id=object_id,
            version=version,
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
        if not self._in_team(actor, team_id):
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
