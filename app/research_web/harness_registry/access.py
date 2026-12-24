"""Fail-closed primary/trusted account access guard for External Harnesses."""

from __future__ import annotations

import os
from typing import Any

from core.observability import get_logger

from .models import HarnessAccessDenied

log = get_logger(__name__)


def external_harness_access_status(service: Any = None) -> dict[str, Any]:
    """Evaluate whether the current backend process is authorized to expose external harnesses.

    Hard Gate (Spec Section 5.1):
    - Allowed ONLY for local single-user hosts (`RWB_TENANT_MODE != "1"`) or the
      explicit multi-user primary admin backend (`RWB_TENANT_MODE == "1"` AND
      `RWB_TENANT_PRIMARY == "1"`).
    - Fail-closed for all non-primary multi-user tenants to prevent leaking host CLI
      installations or personal subscriptions across tenants.
    - Explicit kill-switch env vars (`RWB_EXTERNAL_HARNESS_DISABLED=1` or
      `RWB_EXTERNAL_HARNESS_ENABLED=0`) also deny access.
    """
    _ = service  # Reserved for future per-service policy hooks.
    if (
        os.environ.get("RWB_EXTERNAL_HARNESS_DISABLED") == "1"
        or os.environ.get("RWB_EXTERNAL_HARNESS_ENABLED") == "0"
    ):
        return {
            "allowed": False,
            "access_allowed": False,
            "reason": "disabled_by_policy",
            "message": "当前环境已通过策略禁用外置 Harness",
        }
    tenant_mode = os.environ.get("RWB_TENANT_MODE") == "1"
    is_primary = os.environ.get("RWB_TENANT_PRIMARY") == "1"
    if tenant_mode and not is_primary:
        return {
            "allowed": False,
            "access_allowed": False,
            "reason": "non_primary_tenant",
            "message": "仅主管理员或本机受信账户可使用外置 Harness",
        }
    return {
        "allowed": True,
        "access_allowed": True,
        "reason": "primary_tenant" if tenant_mode else "local_single_user",
        "message": "",
    }


def is_external_harness_allowed(service: Any = None) -> bool:
    """Return True only for primary/trusted single-user or admin accounts."""
    return bool(external_harness_access_status(service)["allowed"])


def require_external_harness_access(service: Any = None) -> None:
    """Raise HarnessAccessDenied (HTTP 403) when external harness access is not permitted."""
    status = external_harness_access_status(service)
    if not status["allowed"]:
        log.warning("external_harness_access_denied", reason=status["reason"])
        raise HarnessAccessDenied(
            message=status["message"] or "仅主管理员或本机受信账户可使用外置 Harness",
            code="external_harness_forbidden",
            status=403,
        )
