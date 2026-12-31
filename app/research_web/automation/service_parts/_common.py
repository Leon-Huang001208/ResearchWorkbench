"""Shared facade lookup, decorators, and helpers for automation service_parts."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from functools import wraps
from typing import Any

from ..models import AutomationError

_FACADE_MODULE_NAME = "app.research_web.automation.service"
ACTIVE_RESEARCH = {"queued", "running"}


def _facade() -> Any:
    """Return the automation.service facade module so monkeypatching always works."""
    return sys.modules[_FACADE_MODULE_NAME]


def _definition_transaction(method):
    """Serialize synchronous definition CAS and snapshots, never native awaits."""

    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.definition_lock:
            return method(self, *args, **kwargs)

    return locked


def automation_feature_enabled() -> bool:
    return os.environ.get("RESEARCH_AUTOMATIONS_ENABLED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _is_research_bot(value: dict) -> bool:
    return (value.get("research_task") or {}).get("bot") is not None


def _require_automation_family(value: dict, research_bot: bool) -> None:
    if _is_research_bot(value) != research_bot:
        raise AutomationError("该任务须通过对应管理入口操作", "automation_family_mismatch", 404)


def _canonical_sha(value: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _id_digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


class _CorrectionBlocked(AutomationError):
    """Keep the original obligation pending for authoritative reconciliation."""
