"""Compare authorized versions and project correction work without dispatching."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from .models import WorkflowError

log = get_logger(__name__)
Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$")]
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Version(_Row):
    account: Id
    workflow: Id
    period: str = Field(min_length=1)
    run_id: Id
    approval_digest: Digest
    blocks: dict[Id, Digest] = Field(min_length=1)
    original: Literal["available", "expired", "unavailable"]


class Exposure(_Row):
    account: Id
    target_id: Id
    run_id: Id
    approval_digest: Digest
    medium: Literal["link", "attachment"]
    evidence: Literal[
        "registered",
        "not_sent",
        "not_delivered",
        "unknown",
        "sending",
        "accepted",
        "delivered",
        "signed",
    ]
    link: Literal["active", "revoked", "expired", "unknown"] = "unknown"
    downloaded: bool | None = None
    recall: Literal["unsupported", "requested", "confirmed", "failed", "unknown"] = "unknown"
    group_id: Id | None = None


class Replacement(_Row):
    account: Id
    target_id: Id
    run_id: Id
    approval_digest: Digest
    review: Literal["blocked", "unchanged", "reapproval"]
    automatic: bool = False
    completed: bool = False


def _copy_state(row):
    if row.medium == "link" and row.downloaded is False:
        return "未记录下载，其他副本无法核实"
    if row.recall == "confirmed":
        return "渠道已确认撤回，离线副本仍无法核实"
    if row.recall == "requested":
        return "已请求撤回，尚无成功证据"
    return "外部副本无法确认撤回"


def correction_plan(before: dict, after: dict, history: list[dict], decisions: dict) -> dict:
    """Inputs must be server-filtered to one current principal and one report series."""
    if not isinstance(history, list) or not isinstance(decisions, dict):
        raise WorkflowError("更正记录无法核验", "correction_invalid", 409)
    try:
        old = Version.model_validate(before)
        new = Version.model_validate(after)
        rows = [Exposure.model_validate(row) for row in history]
        checks = {k: Replacement.model_validate(v) for k, v in decisions.items()}
    except ValidationError:
        log.warning("delivery_correction_invalid")
        raise WorkflowError("更正记录无法核验", "correction_invalid", 409) from None
    if (
        (old.account, old.workflow, old.period) != (new.account, new.workflow, new.period)
        or old.run_id == new.run_id
        or old.approval_digest == new.approval_digest
        or len({r.target_id for r in rows}) != len(rows)
        or any(
            (r.account, r.run_id, r.approval_digest)
            != (old.account, old.run_id, old.approval_digest)
            for r in rows
        )
    ):
        raise WorkflowError("更正来源或目标不唯一", "correction_mismatch", 409)
    affected = []
    paused = set()
    for row in rows:
        if (
            row.evidence in ("registered", "not_sent", "not_delivered")
            and row.downloaded is not True
            and row.link not in ("active", "expired", "revoked")
        ):
            continue
        check = checks.get(row.target_id)
        action = "reapproval"
        if check and (check.account, check.target_id, check.run_id, check.approval_digest) == (
            new.account,
            row.target_id,
            new.run_id,
            new.approval_digest,
        ):
            if check.completed:
                action = "completed"
            elif check.review == "blocked":
                action = "blocked"
            elif check.review == "unchanged" and new.original == "available":
                action = "eligible" if check.automatic else "manual"
        if action not in ("completed", "blocked"):
            if new.original != "available":
                action = "unavailable"
            elif row.evidence in ("unknown", "sending") and row.downloaded is not True:
                action = "verify"
        if row.group_id and action not in ("completed", "eligible"):
            paused.add(row.group_id)
        affected.append(
            {
                "target_id": row.target_id,
                "group_id": row.group_id,
                "evidence": row.evidence,
                "link": row.link if row.medium == "link" else None,
                "copy": _copy_state(row),
                "action": action,
            }
        )
    for item in affected:
        if item["action"] == "eligible" and item["group_id"] in paused:
            item["action"] = "paused"
    return {
        "before": old.run_id,
        "after": new.run_id,
        "original": old.original,
        "added": sorted(new.blocks.keys() - old.blocks.keys()),
        "removed": sorted(old.blocks.keys() - new.blocks.keys()),
        "changed": sorted(
            k for k in old.blocks.keys() & new.blocks.keys() if old.blocks[k] != new.blocks[k]
        ),
        "targets": affected,
        "outstanding": [t["target_id"] for t in affected if t["action"] != "completed"],
    }
