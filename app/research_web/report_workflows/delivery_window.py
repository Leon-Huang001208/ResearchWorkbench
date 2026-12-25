"""Account-local correction decisions for pinned report PDFs. Host use only."""

import hashlib
import json
import time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from .models import WorkflowError

log = get_logger(__name__)
_TEXT = Annotated[str, Field(pattern=r"\S", max_length=512)]
_KEY = "delivery_windows"
NOTICE = "此版本存在已复核的轻微更正，不影响核心数字和结论。请留意更正说明。"


class _Decision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    run_id: str = Field(pattern="^[a-f0-9]{32}$")
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    binding: str = Field(pattern="^[a-f0-9]{64}$")
    event_id: _TEXT
    impact: Literal["unknown", "core_numbers", "conclusion", "minor"]
    actor_id: _TEXT
    basis: _TEXT
    at: float = Field(gt=0)
    sequence: int = Field(gt=0)


def _conflict():
    return WorkflowError("更正记录需要重新核验", "delivery_window_conflict", 409)


def protection_record(row, filename, revision, session_id):
    archive = (row.get("finalization_binding") or {}).get("archive") or {}
    return {
        "run_id": row["id"],
        "binding": _binding(row),
        "session_id": session_id,
        "filename": filename,
        "revision": revision,
        "parent": (row.get("editor") or {}).get("source"),
        "revision_of": row.get("revision_of"),
        "version": archive.get("version_id"),
        "archives": [
            {k: f.get(k) for k in ("id", "path", "sha256")} for f in archive.get("files", [])
        ],
    }


def protection_id(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _binding(row):
    key = (
        "external_finalization_binding"
        if row.get("execution_mode") == "external_harness"
        else "finalization_binding"
    )
    return protection_id(
        {k: row.get(k) for k in ("workflow_id", "execution_mode", "session_id", "artifacts", key)}
    )


def _history(catalog, run_id, revision):
    windows = catalog.data.get(_KEY, {})
    if not isinstance(windows, dict):
        raise _conflict()
    key = f"{run_id}:{revision}"
    if key not in windows:
        return []
    raw = windows[key]
    if not isinstance(raw, list) or not raw:
        raise _conflict()
    try:
        rows = [_Decision.model_validate(item) for item in raw]
    except ValidationError:
        log.warning("delivery_window_invalid")
        raise _conflict() from None
    seen = set()
    for n, row in enumerate(rows, 1):
        if (row.run_id, row.revision, row.sequence) != (run_id, revision, n):
            raise _conflict()
        if row.event_id not in seen and row.impact != "unknown":
            raise _conflict()
        seen.add(row.event_id)
    return rows


def window_state(catalog, run_id, revision):
    """Read under the caller's catalog lock. Do not expose the audit details to readers."""
    windows = catalog.data.get(_KEY, {})
    if not isinstance(windows, dict):
        raise _conflict()
    # All customer PDFs of a single finalized run share the correction hold.
    histories = [
        _history(catalog, run_id, key.split(":", 1)[1])
        for key in windows
        if key.startswith(run_id + ":")
    ]
    sequence = sum(map(len, histories))
    run = catalog.data["runs"].get(run_id) or {}
    binding = _binding(run)
    # Protection outlives both the link and any individual correction event.
    records = catalog.data.get("delivery_protections", {})
    if not isinstance(records, dict):
        raise _conflict()
    for key, record in records.items():
        if not isinstance(record, dict) or protection_id(record) != key:
            raise _conflict()
        if record.get("run_id") == run_id and record.get("binding") != binding:
            return "sealed", sequence
    if not histories:
        return "clear", 0
    if not any(a.get("sha256") == revision for a in run.get("artifacts", [])):
        return "sealed", sequence
    for rows in histories:
        latest = {row.event_id: row.impact for row in rows}
        if any(row.binding != binding for row in rows) or any(
            value != "minor" for value in latest.values()
        ):
            return "sealed", sequence
    return "notice", sequence


class CorrectionWindows:
    """The Host resolves the actor and checks current report and source rights under lock."""

    def __init__(self, manager, authorize):
        self.catalog = manager.catalog
        self.authorize = authorize

    def open_window(self, run_id, revision, event_id, *, basis):
        return self._record(run_id, revision, event_id, "unknown", basis, None)

    def review_window(self, run_id, revision, event_id, *, impact, basis, expected_sequence):
        if type(expected_sequence) is not int or expected_sequence < 1:
            raise _conflict()
        return self._record(run_id, revision, event_id, impact, basis, expected_sequence)

    def _record(self, run_id, revision, event_id, impact, basis, expected):
        with self.catalog._exclusive():
            action = "open" if expected is None else "review"
            actor = self.authorize(run_id, revision, event_id, action)
            if not isinstance(actor, str) or not actor.strip():
                raise WorkflowError("无权处理更正", "delivery_window_denied", 403)
            run = self.catalog.data["runs"].get(run_id) or {}
            if run.get("id") != run_id or not any(
                item.get("sha256") == revision and item.get("name", "").lower().endswith(".pdf")
                for item in run.get("artifacts", [])
            ):
                raise _conflict()
            rows = _history(self.catalog, run_id, revision)
            exists = any(row.event_id == event_id for row in rows)
            if expected is None and exists:
                return window_state(self.catalog, run_id, revision)
            if expected is not None and (
                not exists
                or expected != window_state(self.catalog, run_id, revision)[1]
                or any(row.binding != _binding(run) for row in rows)
            ):
                raise _conflict()
            try:
                decision = _Decision(
                    run_id=run_id,
                    revision=revision,
                    binding=_binding(run),
                    event_id=event_id,
                    impact=impact,
                    basis=basis,
                    actor_id=actor,
                    at=time.time(),
                    sequence=len(rows) + 1,
                )
            except ValidationError:
                raise _conflict() from None
            previous = self.catalog.data.get(_KEY)
            key = f"{run_id}:{revision}"
            had_protections = "delivery_protections" in self.catalog.data
            protections = self.catalog.data.get("delivery_protections", {})
            if not isinstance(protections, dict):
                raise _conflict()
            records = {}
            for item in run["artifacts"]:
                if item.get("sha256") == revision and item["name"].lower().endswith(".pdf"):
                    record = protection_record(
                        run,
                        item["name"],
                        revision,
                        (
                            None
                            if run.get("execution_mode") == "external_harness"
                            else run.get("session_id")
                        ),
                    )
                    records[protection_id(record)] = record
            self.catalog.data["delivery_protections"] = {**protections, **records}
            self.catalog.data[_KEY] = {
                **(previous or {}),
                key: [r.model_dump() for r in [*rows, decision]],
            }
            try:
                result = window_state(self.catalog, run_id, revision)
                self.catalog._save()
            except Exception:
                if had_protections:
                    self.catalog.data["delivery_protections"] = protections
                else:
                    self.catalog.data.pop("delivery_protections", None)
                if previous is None:
                    self.catalog.data.pop(_KEY, None)
                else:
                    self.catalog.data[_KEY] = previous
                log.error("delivery_window_save_failed")
                raise
            return result
