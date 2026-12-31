"""Artifact ingestion, preview resolution, finalization integrity checks, and run review."""

from __future__ import annotations

import base64
import copy
import json
import mimetypes
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from core.observability import get_logger

from ..models import WorkflowError
from .constants import (
    INLINE_PREVIEW_EXTENSIONS,
    MAX_ARTIFACT_BYTES,
    _atomic_write,
    _canonical_format,
    _safe_filename,
    _sha256_bytes,
)

log = get_logger(__name__)


def ingest_artifact_impl(
    coordinator,
    run_id: str,
    *,
    grant_id: str | None = None,
    submission_id: str | None = None,
    filename: str,
    content_bytes: bytes,
    format_hint: str | None = None,
    append: bool = False,
    mark_ready_for_review: bool = False,
    source_label: str = "external_harness",
    editor_write: bool = False,
    atomic_write: Callable[[Path, bytes], None] = _atomic_write,
) -> dict[str, Any]:
    safe_name, ext = _safe_filename(filename)
    if len(content_bytes) > MAX_ARTIFACT_BYTES:
        raise WorkflowError("单个报告产物不能超过 32 MiB", "artifact_too_large", 413)

    with coordinator.catalog._exclusive():
        row = coordinator.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        if row.get("editor") and not editor_write:
            raise WorkflowError("请通过本期编辑器保存修订", "editor_revision_required", 409)
        coordinator._check_claim(row, grant_id)
        fingerprint = None
        if submission_id:
            fingerprint = _sha256_bytes(
                json.dumps(
                    [
                        safe_name,
                        _sha256_bytes(content_bytes),
                        format_hint,
                        append,
                        mark_ready_for_review,
                    ]
                ).encode()
            )
            receipts = row.get("submission_receipts", {})
            if submission_id in receipts:
                previous = receipts[submission_id]
                if previous["fingerprint"] != fingerprint:
                    raise WorkflowError("提交标识已用于其他内容", "submission_conflict", 409)
                return {
                    "artifact": copy.deepcopy(previous["artifact"]),
                    "run": coordinator.runtime.public_run(row),
                    "receipt": {
                        "status": "received",
                        "submission_id": submission_id,
                        "replayed": True,
                    },
                }
        if grant_id and row.get("status") not in {"running", "awaiting_review"}:
            raise WorkflowError("任务已结束或待重新领取", "run_not_claimed", 409)
        if row.get("finalization_status") == "finalized":
            raise WorkflowError(
                "已正式定稿的运行不能再追加或覆盖产物", "run_already_finalized", 409
            )
        workflow_id = row["workflow_id"]
        version = int(row.get("version") or 1)
        manifest = coordinator.catalog.manifest(workflow_id, version)

        run_root = coordinator.catalog.run_path(run_id)
        outputs_dir = (run_root / "outputs").resolve()
        outputs_dir.mkdir(parents=True, exist_ok=True)
        dest = (outputs_dir / safe_name).resolve()
        if not dest.is_relative_to(outputs_dir) or dest.is_symlink():
            raise WorkflowError("产物保存路径无效", "invalid_artifact_path", 422)

        pending = row.get("pending_submission")
        if pending and (pending["id"] != submission_id or pending["fingerprint"] != fingerprint):
            raise WorkflowError("请先重试未完成的提交", "submission_pending", 409)
        current = dest.read_bytes() if dest.exists() and (append or submission_id) else None
        before = _sha256_bytes(current) if current is not None else None
        recovered = pending is not None and before == pending["after"]
        if recovered and current is not None:
            final_bytes = current
        else:
            if pending and before != pending["before"]:
                raise WorkflowError("未完成提交的产物已变化", "submission_diverged", 409)
            final_bytes = (current or b"") + content_bytes if append else content_bytes
            if len(final_bytes) > MAX_ARTIFACT_BYTES:
                raise WorkflowError("追加后的产物超过 32 MiB 上限", "artifact_too_large", 413)
        digest = _sha256_bytes(final_bytes)
        if submission_id and not pending:
            # Persist intent before replacing bytes. A retry can finish either side of the rename.
            row["pending_submission"] = {
                "id": submission_id,
                "fingerprint": fingerprint,
                "before": before,
                "after": digest,
            }
            coordinator.catalog._save()
        if not recovered:
            atomic_write(dest, final_bytes)
        else:
            log.info("report_submission_recovered", run_id=run_id)
        row.pop("pending_submission", None)
        canonical_fmt = _canonical_format(ext, format_hint)
        encoded_name = quote(safe_name, safe="")
        artifact_url = (
            f"/api/research/report-runs/{quote(run_id, safe='')}/artifacts/{encoded_name}"
        )
        preview_url = f"{artifact_url}/preview" if ext in INLINE_PREVIEW_EXTENSIONS else None

        artifact_entry = {
            "name": safe_name,
            "format": canonical_fmt,
            "size": len(final_bytes),
            "sha256": digest,
            "url": artifact_url,
            "preview_url": preview_url,
            "valid": True,
            "source": source_label,
            "uploaded_at": time.time(),
        }

        required_formats = [fmt.value for fmt in manifest.delivery.formats]

        existing_list = [item for item in row.get("artifacts", []) if item.get("name") != safe_name]
        existing_list.append(artifact_entry)
        row["artifacts"] = existing_list
        present_formats = {
            _canonical_format(Path(item.get("name", "")).suffix.lstrip("."), item.get("format"))
            for item in existing_list
            if item.get("valid", True)
        }
        missing_formats = [fmt for fmt in required_formats if fmt not in present_formats]
        row["missing"] = [f"缺少交付格式：{fmt.upper()}" for fmt in missing_formats]
        row["delivery_status"] = "complete" if not missing_formats else "incomplete"
        if row.get("execution_mode") == "external_harness":
            if mark_ready_for_review:
                row["status"] = "awaiting_review"
                if row.get("data_status") == "pending":
                    row["data_status"] = "passed"
                if row.get("quality_status") == "pending":
                    row["quality_status"] = "passed" if not missing_formats else "incomplete"
            elif row.get("status") == "dispatched":
                row["status"] = "running"
        if submission_id:
            row.setdefault("submission_receipts", {})[submission_id] = {
                "fingerprint": fingerprint,
                "artifact": copy.deepcopy(artifact_entry),
            }
        row["updated_at"] = time.time()
        coordinator.catalog._save()
        updated = copy.deepcopy(row)

    log.info(
        "report_workflow_artifact_ingested",
        run_id=run_id,
        artifact_name=safe_name,
        artifact_format=canonical_fmt,
        byte_size=len(final_bytes),
        delivery_status=updated.get("delivery_status"),
    )
    return {
        "artifact": artifact_entry,
        "receipt": {"status": "received", "submission_id": submission_id, "replayed": False},
        "run": coordinator.runtime.public_run(updated),
    }


def ingest_artifact_encoded_impl(
    coordinator,
    run_id: str,
    *,
    grant_id: str | None = None,
    submission_id: str | None = None,
    filename: str,
    content: str,
    encoding: str = "utf-8",
    format_hint: str | None = None,
    append: bool = False,
    mark_ready_for_review: bool = False,
    source_label: str = "mcp_harness",
) -> dict[str, Any]:
    if encoding == "utf-8":
        raw = content.encode("utf-8")
    elif encoding == "base64":
        try:
            raw = base64.b64decode(content, validate=True)
        except Exception as exc:
            raise WorkflowError(
                "base64 产物内容解码失败", "invalid_artifact_encoding", 422
            ) from exc
    else:
        raise WorkflowError("encoding 仅支持 utf-8 或 base64", "invalid_artifact_encoding", 422)
    return coordinator.ingest_artifact(
        run_id,
        filename=filename,
        content_bytes=raw,
        grant_id=grant_id,
        submission_id=submission_id,
        format_hint=format_hint,
        append=append,
        mark_ready_for_review=mark_ready_for_review,
        source_label=source_label,
    )


def artifact_file_impl(coordinator, run_id: str, filename: str) -> tuple[Path, str]:
    safe_name, ext = _safe_filename(filename)
    run_root = coordinator.catalog.run_path(run_id)
    outputs_dir = (run_root / "outputs").resolve()
    candidate = (outputs_dir / safe_name).resolve()
    if (
        not candidate.is_relative_to(outputs_dir)
        or candidate.is_symlink()
        or not candidate.is_file()
    ):
        raise WorkflowError("报告产物文件不存在", "artifact_not_found", 404)
    media_type = mimetypes.guess_type(safe_name)[0] or (
        "text/markdown; charset=utf-8" if ext == "md" else "application/octet-stream"
    )
    if ext in {"md", "txt"}:
        media_type = "text/plain; charset=utf-8"
    elif ext in {"html", "htm"}:
        media_type = "text/html; charset=utf-8"
    return candidate, media_type


def verify_external_finalization_impl(coordinator, row: dict[str, Any]) -> bool:
    """Verify stored artifact sha256 digests for finalized external-harness runs."""
    binding = row.get("external_finalization_binding")
    if not isinstance(binding, dict):
        return False
    expected = binding.get("artifacts")
    if not isinstance(expected, list) or not expected:
        return False
    try:
        run_root = coordinator.catalog.run_path(row["id"])
        outputs_dir = (run_root / "outputs").resolve()
        for item in expected:
            name = item.get("name")
            sha = item.get("sha256")
            if not name or not sha:
                return False
            fpath = (outputs_dir / name).resolve()
            if not fpath.is_relative_to(outputs_dir) or fpath.is_symlink() or not fpath.is_file():
                return False
            if _sha256_bytes(fpath.read_bytes()) != sha:
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError, WorkflowError):
        return False


def review_run_impl(
    coordinator,
    run_id: str,
    *,
    decision: str,
    notes: str = "",
    redispatch: bool = False,
    expected_updated_at: float | None = None,
) -> dict[str, Any]:
    if decision not in {"approve", "reject"}:
        raise WorkflowError("审阅决定仅支持 approve 或 reject", "invalid_review_decision", 422)
    clean_notes = (notes or "").strip()[:4000]

    with coordinator.catalog._exclusive():
        row = coordinator.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        if row.get("execution_mode") != "external_harness":
            raise WorkflowError("仅支持审阅外部 Harness 生产单", "invalid_execution_mode", 409)
        workflow_id = row["workflow_id"]
        period_label = row.get("period_label") or ""
        if row.get("pending_submission"):
            raise WorkflowError("请先重试未完成的提交", "submission_pending", 409)

        if row.get("editor"):
            if row["updated_at"] != expected_updated_at:
                raise WorkflowError("送审版本已变化，请重新核对", "report_revision_conflict", 409)
            if row.get("status") != "awaiting_review":
                raise WorkflowError("请先提交当前版本审阅", "review_required", 409)
            if decision == "approve" and (
                row.get("missing") or row.get("data_status") == "blocked_data"
            ):
                raise WorkflowError("请先补齐交付文件和数据缺口", "report_incomplete", 409)
            review = {
                "at": time.time(),
                "decision": decision,
                "notes": clean_notes,
                "versions": {k: v[-1]["sha"] for k, v in row["editor"]["versions"].items()},
            }
            redispatch = False

        if decision == "approve":
            from .. import quality_gates as _quality_gates

            _quality_gates.assert_can_finalize(row)
            artifacts = [item for item in row.get("artifacts", []) if item.get("valid", True)]
            if not artifacts:
                raise WorkflowError("尚无已回传的报告产物，不能正式定稿", "artifacts_required", 409)
            # Verify files on disk and lock their sha256 digests.
            run_root = coordinator.catalog.run_path(run_id)
            outputs_dir = (run_root / "outputs").resolve()
            locked = []
            for art in artifacts:
                fpath = (outputs_dir / art["name"]).resolve()
                if not fpath.is_file() or not fpath.is_relative_to(outputs_dir):
                    raise WorkflowError(f"产物文件丢失：{art['name']}", "artifact_missing", 409)
                digest = _sha256_bytes(fpath.read_bytes())
                if row.get("editor") and art.get("sha256") != digest:
                    raise WorkflowError("送审后文件已变化，请复核", "report_revision_conflict", 409)
                art["sha256"] = digest
                locked.append({"name": art["name"], "sha256": digest, "size": fpath.stat().st_size})
            ts = time.time()
            if row.get("editor"):
                row["editor"]["reviews"].append(review)
            else:
                if row.get("data_status") != "blocked_data":
                    row["data_status"] = "passed"
                row["quality_status"] = "passed"
            row.update(
                status="completed",
                finalization_status="finalized",
                review_notes=clean_notes,
                reviewed_at=ts,
                external_finalization_binding={"finalized_at": ts, "artifacts": locked},
                updated_at=ts,
            )
            coordinator.catalog._save()
            approved = copy.deepcopy(row)
            log.info(
                "report_workflow_external_run_finalized", run_id=run_id, workflow_id=workflow_id
            )
            return {"run": coordinator.runtime.public_run(approved), "redispatched": None}

        # Reject path
        if row.get("editor"):
            row["editor"]["reviews"].append(review)
        ts = time.time()
        row.update(
            status="revision_requested",
            quality_status="incomplete",
            finalization_status="rejected",
            review_notes=clean_notes,
            reviewed_at=ts,
            updated_at=ts,
        )
        coordinator.catalog._save()
        rejected = copy.deepcopy(row)

    redispatched = None
    if redispatch:
        redispatched = coordinator.create_dispatched_run(
            workflow_id,
            trigger="revision",
            period_label=period_label,
            revision_of=run_id,
            revision_notes=clean_notes or "审阅退回，请修订后重新回传。",
            auto_claim=False,
        )
    log.info(
        "report_workflow_external_run_rejected",
        run_id=run_id,
        workflow_id=workflow_id,
        redispatch=redispatch,
    )
    return {"run": coordinator.runtime.public_run(rejected), "redispatched": redispatched}
