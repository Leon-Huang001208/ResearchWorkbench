"""Centralized IDOR (`User -> Workspace -> Resource`) & optimistic-lock guard for the gateway.

Provides fail-closed authorization and version-conflict primitives shared across multiuser
gateway routes:
- Verifies the 3-hop ``User -> Workspace -> Resource`` ownership & RBAC (``Owner`` /
  ``Editor`` / ``Viewer``) chain, rejecting cross-user or cross-workspace object access
  with structured HTTP 403 errors.
- Parses HTTP ``If-Match`` headers and/or body ``version`` expectations and produces
  structured HTTP ``409 Conflict`` responses containing authoritative server version metadata.
- Maintains a thread-safe monotonic resource version registry for stores that do not yet
  persist a dedicated integer lock column.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..accounts import Account
from ..collaboration_policy import (
    OptimisticLockConflictError,
    WorkspaceRole,
    assert_optimistic_version,
    can_admin,
    can_edit,
    can_read,
    next_optimistic_version,
    normalize_role,
)

log = get_logger(__name__)

_IF_MATCH_VERSION_RE = re.compile(r'^(?:W/)?"?(?:v)?([0-9]+)"?$', re.ASCII)

_READ_ACTIONS = frozenset({"read", "view", "list", "export", "audit"})
_EDIT_ACTIONS = frozenset(
    {"edit", "write", "create", "update", "share", "comment", "notify", "accept", "decline"}
)
_OWNER_ACTIONS = frozenset(
    {"delete", "revoke", "admin", "transfer", "manage_members", "offboard", "approve", "restore"}
)


class IdorAccessError(Exception):
    """Structured fail-closed authorization error for IDOR and RBAC violations."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "idor_forbidden",
        status: int = 403,
        resource: str | None = None,
        workspace_id: str | None = None,
        required_action: str | None = None,
        effective_role: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.resource = resource
        self.workspace_id = workspace_id
        self.required_action = required_action
        self.effective_role = effective_role

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
        }
        if self.resource:
            payload["resource"] = self.resource
        if self.workspace_id:
            payload["workspace_id"] = self.workspace_id
        if self.required_action:
            payload["required_action"] = self.required_action
        if self.effective_role:
            payload["effective_role"] = self.effective_role
        return payload


@dataclass(frozen=True)
class ResourceDescriptor:
    """Normalized identity and ownership metadata for a workspace-scoped resource."""

    resource_kind: str
    resource_id: str
    workspace_id: str
    owner_id: str | None = None
    allowed_groups: tuple[str, ...] = ()
    version: int | None = None

    @property
    def qualified_name(self) -> str:
        return f"{self.resource_kind}:{self.resource_id}"


@dataclass(frozen=True)
class WorkspaceMembership:
    """Resolved membership binding a user to a workspace with a canonical RBAC role."""

    user_id: str
    workspace_id: str
    role: WorkspaceRole
    user_group: str | None = None


@dataclass(frozen=True)
class IdorDecision:
    """Auditable decision produced by ``IdorGuard.authorize``."""

    allowed: bool
    user_id: str
    workspace_id: str
    resource_kind: str
    resource_id: str
    effective_role: WorkspaceRole
    action: str
    reason: str


def _action_allowed(role: WorkspaceRole | None, action: str) -> bool:
    if role is None or not isinstance(action, str):
        return False
    clean_action = action.strip().lower()
    if clean_action in _READ_ACTIONS:
        return can_read(role)
    if clean_action in _EDIT_ACTIONS:
        return can_edit(role)
    if clean_action in _OWNER_ACTIONS:
        return can_admin(role)
    return False


class IdorGuard:
    """Centralized `User -> Workspace -> Resource` ownership and RBAC verifier."""

    @staticmethod
    def resolve_effective_role(
        *,
        user: Account | None,
        resource: ResourceDescriptor,
        expected_workspace_id: str | None = None,
        user_group: str | None = None,
        explicit_role: WorkspaceRole | str | None = None,
        workspace_memberships: Mapping[str, WorkspaceRole | str] | None = None,
        group_default_role: WorkspaceRole = WorkspaceRole.VIEWER,
    ) -> WorkspaceRole:
        """Resolve a user's effective role on ``resource`` fail-closed across the 3-hop chain."""
        if user is None or not isinstance(user, Account) or not user.id.strip():
            raise IdorAccessError(
                "请先登录再访问该资源",
                code="login_required",
                status=401,
                resource=resource.qualified_name,
                workspace_id=resource.workspace_id,
            )
        if not user.enabled:
            raise IdorAccessError(
                "账号已停用，拒绝访问",
                code="account_disabled",
                status=403,
                resource=resource.qualified_name,
                workspace_id=resource.workspace_id,
            )

        if expected_workspace_id is not None and resource.workspace_id != expected_workspace_id:
            log.warning(
                "idor_workspace_mismatch",
                user_id=user.id,
                resource_kind=resource.resource_kind,
                resource_id=resource.resource_id,
            )
            raise IdorAccessError(
                "目标资源不属于当前工作区，拒绝跨区访问",
                code="workspace_resource_mismatch",
                status=403,
                resource=resource.qualified_name,
                workspace_id=resource.workspace_id,
            )

        if user.role == "admin":
            return WorkspaceRole.OWNER

        if explicit_role is not None:
            resolved_explicit = normalize_role(explicit_role)
            if resolved_explicit is None:
                raise IdorAccessError(
                    "工作区角色无效，拒绝访问",
                    code="rbac_invalid_role",
                    status=403,
                    resource=resource.qualified_name,
                    workspace_id=resource.workspace_id,
                )
            # An explicit non-owner role must still respect personal resource ownership isolation
            # when another user explicitly owns the personal workspace.
            if (
                resource.workspace_id.startswith("personal:")
                and resource.workspace_id != f"personal:{user.id}"
                and resource.owner_id
                and resource.owner_id != user.id
                and resolved_explicit is WorkspaceRole.OWNER
            ):
                raise IdorAccessError(
                    "无权冒用他人个人工作区所有者权限",
                    code="idor_forbidden",
                    status=403,
                    resource=resource.qualified_name,
                    workspace_id=resource.workspace_id,
                )
            return resolved_explicit

        if workspace_memberships and resource.workspace_id in workspace_memberships:
            member_role = normalize_role(workspace_memberships[resource.workspace_id])
            if member_role is not None:
                return member_role

        if resource.owner_id is not None and resource.owner_id == user.id:
            return WorkspaceRole.OWNER

        if resource.workspace_id == f"personal:{user.id}" and resource.owner_id is None:
            return WorkspaceRole.OWNER

        if resource.workspace_id.startswith("personal:") or resource.owner_id is not None:
            log.warning(
                "idor_cross_user_denied",
                user_id=user.id,
                resource_kind=resource.resource_kind,
                resource_id=resource.resource_id,
            )
            raise IdorAccessError(
                "无权访问其他用户的私有资源",
                code="idor_forbidden",
                status=403,
                resource=resource.qualified_name,
                workspace_id=resource.workspace_id,
            )

        if resource.allowed_groups:
            clean_group = (user_group or "").strip()
            if not clean_group or clean_group not in resource.allowed_groups:
                log.warning(
                    "idor_group_denied",
                    user_id=user.id,
                    resource_kind=resource.resource_kind,
                    resource_id=resource.resource_id,
                )
                raise IdorAccessError(
                    "当前账号不在该资源授权工作组内",
                    code="workspace_access_denied",
                    status=403,
                    resource=resource.qualified_name,
                    workspace_id=resource.workspace_id,
                )
            return group_default_role

        if resource.workspace_id.startswith(("team:", "shared:")):
            return group_default_role

        raise IdorAccessError(
            "未授予该工作区访问权限",
            code="workspace_access_denied",
            status=403,
            resource=resource.qualified_name,
            workspace_id=resource.workspace_id,
        )

    @classmethod
    def authorize(
        cls,
        *,
        user: Account | None,
        resource: ResourceDescriptor,
        action: str,
        expected_workspace_id: str | None = None,
        user_group: str | None = None,
        explicit_role: WorkspaceRole | str | None = None,
        workspace_memberships: Mapping[str, WorkspaceRole | str] | None = None,
        group_default_role: WorkspaceRole = WorkspaceRole.VIEWER,
    ) -> IdorDecision:
        """Verify `User -> Workspace -> Resource` ownership and RBAC permission for ``action``."""
        effective_role = cls.resolve_effective_role(
            user=user,
            resource=resource,
            expected_workspace_id=expected_workspace_id,
            user_group=user_group,
            explicit_role=explicit_role,
            workspace_memberships=workspace_memberships,
            group_default_role=group_default_role,
        )
        assert user is not None
        if not _action_allowed(effective_role, action):
            log.warning(
                "idor_rbac_action_denied",
                user_id=user.id,
                action=action,
                effective_role=effective_role.value,
                resource_kind=resource.resource_kind,
                resource_id=resource.resource_id,
            )
            raise IdorAccessError(
                f"当前角色 ({effective_role.value}) 无权执行 {action} 操作",
                code="rbac_forbidden",
                status=403,
                resource=resource.qualified_name,
                workspace_id=resource.workspace_id,
                required_action=action,
                effective_role=effective_role.value,
            )
        return IdorDecision(
            allowed=True,
            user_id=user.id,
            workspace_id=resource.workspace_id,
            resource_kind=resource.resource_kind,
            resource_id=resource.resource_id,
            effective_role=effective_role,
            action=action.strip().lower(),
            reason="authorized",
        )


def authorize_resource_access(
    *,
    user: Account | None,
    resource_kind: str,
    resource_id: str,
    workspace_id: str,
    action: str,
    owner_id: str | None = None,
    allowed_groups: tuple[str, ...] | list[str] = (),
    expected_workspace_id: str | None = None,
    user_group: str | None = None,
    explicit_role: WorkspaceRole | str | None = None,
    workspace_memberships: Mapping[str, WorkspaceRole | str] | None = None,
    group_default_role: WorkspaceRole = WorkspaceRole.VIEWER,
) -> IdorDecision:
    """Convenience wrapper executing ``IdorGuard.authorize`` on inline parameters."""
    descriptor = ResourceDescriptor(
        resource_kind=resource_kind,
        resource_id=resource_id,
        workspace_id=workspace_id,
        owner_id=owner_id,
        allowed_groups=tuple(allowed_groups),
    )
    return IdorGuard.authorize(
        user=user,
        resource=descriptor,
        action=action,
        expected_workspace_id=expected_workspace_id,
        user_group=user_group,
        explicit_role=explicit_role,
        workspace_memberships=workspace_memberships,
        group_default_role=group_default_role,
    )


def format_version_etag(version: int) -> str:
    """Format an integer optimistic-lock version as a strong HTTP ETag string."""
    if type(version) is not int or version < 0:
        raise ValueError("version must be a non-negative integer")
    return f'"{version}"'


def parse_if_match_version(
    header_value: str | None,
    *,
    current_version: int = 0,
    resource: str | None = None,
) -> int | None:
    """Parse an HTTP ``If-Match`` header into an integer version expectation.

    Accepts ``"3"``, ``3``, ``W/"3"``, ``"v3"``, or wildcard ``*`` (returns ``None``).
    Malformed values raise ``OptimisticLockConflictError`` (HTTP 409) so callers get a
    deterministic structured conflict payload.
    """
    if header_value is None:
        return None
    cleaned = header_value.strip()
    if not cleaned or cleaned == "*":
        return None
    match = _IF_MATCH_VERSION_RE.fullmatch(cleaned)
    if match is None:
        raise OptimisticLockConflictError(
            current_version=current_version,
            expected_version=-1,
            resource=resource,
            message=f"If-Match 版本标识格式无效，当前服务端版本为 {current_version}。",
        )
    return int(match.group(1))


def extract_expected_version(
    request: Request | None = None,
    *,
    body_version: int | None = None,
    if_match: str | None = None,
    current_version: int = 0,
    resource: str | None = None,
) -> int | None:
    """Extract optimistic-lock expectation from HTTP ``If-Match`` and/or body ``version``."""
    raw_if_match = if_match
    if raw_if_match is None and request is not None:
        raw_if_match = request.headers.get("if-match")
    header_version = parse_if_match_version(
        raw_if_match,
        current_version=current_version,
        resource=resource,
    )
    if (
        header_version is not None
        and body_version is not None
        and (type(body_version) is not int or header_version != body_version)
    ):
        raise OptimisticLockConflictError(
            current_version=current_version,
            expected_version=header_version,
            resource=resource,
            message="请求头 If-Match 与请求体 version 不一致，请刷新后重试。",
        )
    if header_version is not None:
        return header_version
    return body_version


def verify_optimistic_lock(
    *,
    current_version: int,
    request: Request | None = None,
    expected_version: int | None = None,
    if_match: str | None = None,
    resource: str | None = None,
) -> int:
    """Assert that supplied ``If-Match`` / ``expected_version`` matches ``current_version``."""
    resolved = extract_expected_version(
        request,
        body_version=expected_version,
        if_match=if_match,
        current_version=current_version,
        resource=resource,
    )
    return assert_optimistic_version(current_version, resolved, resource=resource)


def optimistic_conflict_response(
    exc: OptimisticLockConflictError,
    *,
    server_updated_at: float | str | None = None,
) -> JSONResponse:
    """Build a structured HTTP 409 Conflict response with server version metadata and ETag."""
    etag = format_version_etag(exc.current_version)
    detail: dict[str, Any] = {
        **exc.to_payload(),
        "server_version": exc.current_version,
        "server_etag": etag,
    }
    if server_updated_at is not None:
        detail["server_updated_at"] = server_updated_at
    return JSONResponse(
        {"error": detail},
        status_code=409,
        headers={
            "Cache-Control": "no-store",
            "ETag": etag,
        },
    )


class ResourceVersionRegistry:
    """Thread-safe monotonic optimistic-lock version tracker keyed by `(kind, resource_id)`."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._versions: dict[tuple[str, str], int] = {}

    def get_version(self, resource_kind: str, resource_id: str, *, default: int = 1) -> int:
        key = (resource_kind, resource_id)
        with self._lock:
            if key not in self._versions:
                self._versions[key] = max(1, int(default))
            return self._versions[key]

    def set_version(self, resource_kind: str, resource_id: str, version: int) -> int:
        if type(version) is not int or version < 1:
            raise ValueError("version must be a positive integer")
        key = (resource_kind, resource_id)
        with self._lock:
            self._versions[key] = version
            return version

    def check_and_bump(
        self,
        resource_kind: str,
        resource_id: str,
        *,
        request: Request | None = None,
        expected_version: int | None = None,
        if_match: str | None = None,
    ) -> int:
        key = (resource_kind, resource_id)
        qualified = f"{resource_kind}:{resource_id}"
        with self._lock:
            current = self._versions.get(key, 1)
            verify_optimistic_lock(
                current_version=current,
                request=request,
                expected_version=expected_version,
                if_match=if_match,
                resource=qualified,
            )
            nxt = next_optimistic_version(current)
            self._versions[key] = nxt
            return nxt

    def delete(self, resource_kind: str, resource_id: str) -> None:
        with self._lock:
            self._versions.pop((resource_kind, resource_id), None)


__all__ = [
    "IdorAccessError",
    "IdorDecision",
    "IdorGuard",
    "OptimisticLockConflictError",
    "ResourceDescriptor",
    "ResourceVersionRegistry",
    "WorkspaceMembership",
    "WorkspaceRole",
    "authorize_resource_access",
    "extract_expected_version",
    "format_version_etag",
    "optimistic_conflict_response",
    "parse_if_match_version",
    "verify_optimistic_lock",
]
