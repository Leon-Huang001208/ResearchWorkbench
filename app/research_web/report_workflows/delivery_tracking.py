"""Host-only evidence checks. Never authorize or execute a transport here."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from .models import WorkflowError

log = get_logger(__name__)
Text = Annotated[str, Field(min_length=1, max_length=512, pattern=r"\S")]
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
_LEVEL = {"accepted": 1, "delivered": 2, "signed": 3}


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _File(_Record):
    name: Text
    sha256: Digest


class _Manifest(_Record):
    principal: Text
    run_id: Text
    period: str | None = None
    finalized: bool
    approved_at: float | str | None = None
    scope_digest: Digest
    approval_digest: Digest
    files: list[_File] = Field(min_length=1)


class _Scope(_Record):
    account: Text
    execution_id: Text
    target_id: Text
    channel_id: Text
    revision: Text
    members: list[Text] = Field(min_length=1)
    sources: dict[Text, Literal["allow"]] = Field(min_length=1)
    license_digest: Digest
    event_sha256: Digest
    required: Literal["accepted", "delivered", "signed"]
    expires_at: float = Field(gt=0)
    manifest: _Manifest


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _time(value):
    return type(value) in (int, float) and 0 < value < math.inf


def approve(current: dict, now: float) -> dict:
    """Freeze a server-resolved scope after a separate authenticated approval."""
    try:
        scope = _Scope.model_validate(current)
    except ValidationError:
        log.warning("delivery_scope_unverified")
        raise WorkflowError(
            "收件范围、来源许可或批准材料无法确认", "delivery_scope_invalid", 409
        ) from None
    files = scope.manifest.files
    if (
        not _time(now)
        or now >= scope.expires_at
        or not scope.manifest.finalized
        or len({f.name for f in files}) != len(files)
        or len(set(scope.members)) != len(scope.members)
    ):
        raise WorkflowError("审批过期、未定稿或目标存在歧义", "delivery_scope_invalid", 409)
    data = scope.model_dump()
    data.update(data.pop("manifest"))
    data["members"] = sorted(data["members"])
    data["files"] = sorted(data["files"], key=lambda f: f["name"])
    return {
        "since": now,
        "until": scope.expires_at,
        "fields": {key: _digest(value) for key, value in data.items()},
    }


def assess(approval: dict, current: dict, now: float) -> dict:
    """Report changed fields without disclosing recipients or source identifiers."""
    blocked = {"state": "blocked", "changes": []}
    try:
        live = approve(current, now)["fields"]
    except WorkflowError:
        return blocked
    if (
        not isinstance(approval, dict)
        or not _time(approval.get("since"))
        or now < approval["since"]
        or not _time(approval.get("until"))
        or now >= approval["until"]
    ):
        return blocked
    old = approval.get("fields")
    if (
        not isinstance(old, dict)
        or old.keys() != live.keys()
        or any(old[k] != live[k] for k in ("account", "principal"))
    ):
        return blocked
    changes = sorted(k for k in live if old[k] != live[k])
    return {"state": "reapproval" if changes else "unchanged", "changes": changes}


def _evidence(target, since, now):
    attempts = target.get("attempts")
    if not isinstance(attempts, list) or not attempts:
        return None
    ids = set()
    previous = since
    for index, item in enumerate(attempts):
        if not isinstance(item, dict):
            return None
        key = item.get("id")
        start = item.get("started_at")
        state = item.get("status")
        if (
            not isinstance(state, str)
            or not isinstance(key, str)
            or not key.strip()
            or key in ids
            or not _time(start)
            or not previous <= start <= now
        ):
            return None
        ids.add(key)
        if index < len(attempts) - 1 and state not in ("not_sent", "not_delivered"):
            return None
        if state == "sending":
            if "receipt_at" in item or "finished_at" in item:
                return None
            continue
        end = item.get("finished_at")
        if not _time(end) or not start <= end <= now:
            return None
        previous = end
        if state in ("signed", "delivered", "not_delivered") or "receipt_at" in item:
            receipt = item.get("receipt_at")
            if (
                state not in ("accepted", "signed", "delivered", "not_delivered")
                or not _time(receipt)
                or not end <= receipt <= now
            ):
                return None
            previous = receipt
    latest = attempts[-1]
    return latest if latest["status"] == target.get("status") else None


def track(approval: dict, current: dict, run: dict, run_id: str, now: float) -> dict:
    """Read one trusted channel in an already authorized account. Return advice only."""
    review = assess(approval, current, now)
    result = {
        **review,
        "evidence": "unknown",
        "complete": False,
        "action": "verify",
        "attempt_id": None,
    }
    if review["state"] != "unchanged":
        return {**result, "action": review["state"]}
    if not isinstance(run, dict):
        return result
    targets = run.get("delivery_targets")
    if (
        not run_id
        or run_id != current["execution_id"]
        or run.get("id") != run_id
        or run.get("report_run_id") != current["manifest"]["run_id"]
        or run.get("delivery_event_sha256") != current["event_sha256"]
        or not isinstance(targets, dict)
    ):
        return result
    target = targets.get(current["channel_id"])
    if (
        not isinstance(target, dict)
        or target.get("target_id") != current["target_id"]
        or target.get("account") != current["account"]
        or target.get("revision") != current["revision"]
    ):
        return result
    latest = _evidence(target, approval["since"], now)
    if latest is None:
        return result
    state = latest["status"]
    if not isinstance(state, str) or state not in (
        *_LEVEL,
        "not_sent",
        "not_delivered",
        "sending",
        "unknown",
    ):
        return result
    result.update(attempt_id=latest["id"], evidence=state)
    if _LEVEL.get(state, 0) >= _LEVEL[current["required"]]:
        result.update(complete=True, action="none")
    elif state in ("not_sent", "not_delivered"):
        result["action"] = "retry_original"
    elif state == "sending":
        result["action"] = "wait"
    return result
