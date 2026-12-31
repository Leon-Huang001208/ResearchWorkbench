"""Durable idempotency ledger, payload fingerprinting, period labeling, and response formatting."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..models import WorkflowError
from .schemas import DraftHandoffPayload

log = get_logger(__name__)


def _ledger_path(manager) -> Path:
    return Path(manager.catalog.root).parent / "report-handoffs" / "draft-index.json"


def _load_ledger(
    manager,
    *,
    request_key: str | None = None,
    save_ledger_fn: Callable[[Any, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    # The catalog may have committed a draft just before the ledger replacement.
    ledger = _read_ledger(manager)
    repaired = False
    for run_id, row in manager.catalog.data["runs"].items():
        meta = row.get("source_handoff")
        if not meta:
            if row.get("trigger") == "handoff" and request_key is not None:
                pending = row.get("handoff_pending")
                if not pending or pending == request_key:
                    log.warning("report_handoff_dispatch_incomplete", run_id=run_id)
                    raise WorkflowError(
                        "交接写入中断，需核对原草稿", "handoff_dispatch_incomplete", 503
                    )
            continue
        key = _account_request_key(meta["account_id"], meta["request_id"])
        entry = ledger["entries"].get(key)
        if entry is not None:
            if (
                entry.get("run_id") != run_id
                or entry.get("payload_sha256") != meta["payload_sha256"]
            ):
                raise WorkflowError("草稿交接账本与目录不一致", "handoff_ledger_unavailable", 503)
            continue
        ledger["entries"][key] = {
            "ledger_key": key,
            "run_id": run_id,
            **{
                field: meta[field]
                for field in (
                    "account_id",
                    "request_id",
                    "source_kind",
                    "source_run_id",
                    "source_version",
                    "workflow_id",
                    "save_as_new",
                    "payload_sha256",
                    "created_at",
                )
            },
        }
        repaired = True
    if repaired:
        (save_ledger_fn or _save_ledger)(manager, ledger)
        log.info("report_handoff_ledger_repaired")
    return ledger


def _read_ledger(manager) -> dict[str, Any]:
    path = _ledger_path(manager)
    if not path.is_file():
        return {"schema_version": 1, "entries": {}}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        log.error("report_handoff_ledger_corrupt", error_type=type(exc).__name__)
        raise WorkflowError(
            "草稿交接幂等账本不可读取，已拒绝操作以防止重复创建草稿",
            "handoff_ledger_unavailable",
            503,
        ) from exc
    if (
        not isinstance(loaded, dict)
        or loaded.get("schema_version") != 1
        or not isinstance(loaded.get("entries"), dict)
    ):
        log.error("report_handoff_ledger_invalid_schema")
        raise WorkflowError(
            "草稿交接幂等账本结构异常，已拒绝操作以防止重复创建草稿",
            "handoff_ledger_unavailable",
            503,
        )
    return loaded


def _save_ledger(manager, payload: dict[str, Any]) -> None:
    path = _ledger_path(manager)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".handoff-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        with suppress(OSError):
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)


def _account_request_key(account_id: str, request_id: str) -> str:
    canonical = json.dumps([account_id, request_id], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _payload_fingerprint(payload: DraftHandoffPayload) -> str:
    canonical_obj = {
        "source_kind": payload.source_kind,
        "source_run_id": payload.source_run_id,
        "source_version": payload.source_version,
        "source_snapshot_ref": payload.source_snapshot_ref,
        "source_title": payload.source_title,
        "source_route": payload.source_route,
        "save_as_new": payload.save_as_new,
        "workflow_id": payload.workflow_id or "",
        "space_type": payload.space_type,
        "title": payload.title,
        "period": payload.period,
        "summary": payload.summary,
        "markdown": payload.markdown,
        "sections": [sec.model_dump(mode="json") for sec in payload.sections],
        "citations": [cit.model_dump(mode="json") for cit in payload.citations],
        "universe_version": payload.universe_version,
        "frozen_pool_snapshot": (
            payload.frozen_pool_snapshot.model_dump(mode="json")
            if payload.frozen_pool_snapshot is not None
            else None
        ),
        "evidence_refs": [ev.model_dump(mode="json") for ev in payload.evidence_refs],
        "declared_gaps": [g.model_dump(mode="json") for g in payload.declared_gaps],
        "claim_versions": list(payload.claim_versions),
        "data_as_of": payload.data_as_of,
    }
    if payload.attachments:
        canonical_obj["attachments"] = [
            {
                "filename": att.filename,
                "kind": att.kind,
                "source_rel_path": att.source_rel_path,
                "title": att.title,
                "content_sha256": (
                    hashlib.sha256(
                        (att.content_text or att.content_base64).encode("utf-8")
                    ).hexdigest()
                    if (att.content_text or att.content_base64)
                    else ""
                ),
            }
            for att in payload.attachments
        ]
    if payload.auto_attach_session_artifacts:
        canonical_obj["auto_attach_session_artifacts"] = True
    encoded = json.dumps(canonical_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _unique_period_label(manager, workflow_id: str, base_period: str) -> str:
    existing = {
        str(r.get("period_label") or "")
        for r in manager.catalog.data["runs"].values()
        if r.get("workflow_id") == workflow_id
    }
    if base_period not in existing:
        return base_period
    idx = 2
    while True:
        candidate = f"{base_period} #{idx}"
        if candidate not in existing:
            return candidate
        idx += 1


def _format_handoff_response(
    manager,
    row: dict[str, Any],
    *,
    created: bool,
    idempotent_replay: bool,
) -> dict[str, Any]:
    public = manager.runtime.public_run(row)
    handoff = copy.deepcopy(row.get("source_handoff") or {})
    run_id = str(row["id"])
    workflow_id = str(row["workflow_id"])
    final_status = str(public.get("finalization_status") or "pending")
    delivery_status = str(public.get("delivery_status") or "pending")
    return {
        "draft_id": run_id,
        "run_id": run_id,
        "workflow_id": workflow_id,
        "period": str(public.get("period_label") or ""),
        "title": str(handoff.get("title") or ""),
        "status": str(public.get("status") or "editing"),
        "finalization_status": final_status,
        "delivery_status": delivery_status,
        "approved": final_status == "finalized",
        "sent": delivery_status in {"delivered", "sent"},
        "auto_delivery_triggered": False,
        "persisted": True,
        "in_formal_report_list": True,
        "created": created,
        "idempotent_replay": idempotent_replay,
        "editor_url": f"#/reports?run={run_id}&workflow={workflow_id}",
        "studio_url": f"#/reports/{workflow_id}?tab=production&view=edit&run={run_id}",
        "attached_artifacts": list(handoff.get("attached_artifacts") or []),
        "source_handoff": handoff,
        "has_gaps": bool(handoff.get("has_gaps", False)),
        "gaps": list(handoff.get("gaps") or []),
        "citations_count": len(row.get("source_citations") or []),
        "updated_at": public.get("updated_at"),
    }
