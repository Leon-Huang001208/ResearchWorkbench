"""Web Reader inline Track Changes write-back and macOS native Office launcher."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import Request

from core.observability import get_logger

from .. import editor
from ..models import WorkflowError
from ..office_edits import OFFICE, OfficeDocument
from ._facade import _facade
from .models import (
    _OFFICE_APPS_BY_SUFFIX,
    ApplyWebOperationsRequest,
    OpenInOfficeRequest,
    require_user_action,
)

log = get_logger(__name__)


def apply_web_operations(
    run_id: str,
    body: ApplyWebOperationsRequest,
    request: Request,
) -> dict[str, Any]:
    """Apply accepted Word operations to a run's .docx via office_edits.py with SHA-256 snapshot."""
    require_user_action(request)
    manager = editor._manager(request)

    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)

        target_name = (body.filename or "").strip()
        if not target_name:
            for ext in (".docx", ".pptx", ".md"):
                for art in row.get("artifacts") or []:
                    aname = str(art.get("name") or "")
                    if art.get("valid", True) and Path(aname).suffix.lower() == ext:
                        target_name = aname
                        break
                if target_name:
                    break
        if not target_name:
            raise WorkflowError(
                "本期没有可写回的 Word / PPT / Markdown 稿件", "docx_artifact_not_found", 404
            )

        raw = editor._current(manager, row, target_name, body.expected_revision)
        doc = OfficeDocument(target_name, raw)
        text_ids = [
            item["id"] for item in doc.items.values() if item.get("kind") in {"text", "chart_text"}
        ]

        applied_ids: list[str] = []
        for op in body.operations:
            obj_id = (op.object_id or "").strip()
            if not obj_id and op.target_index is not None and 0 <= op.target_index < len(text_ids):
                obj_id = text_ids[op.target_index]
            if not obj_id or obj_id not in doc.items:
                raise WorkflowError(
                    f"未找到修订对应的目标段落（{op.op_id}），请刷新后重试",
                    "target_paragraph_not_found",
                    404,
                )
            if op.kind in {"word_replace_paragraph", "ppt_replace_text"}:
                doc.change(obj_id, op.new_text)
            elif op.kind == "word_insert_after":
                existing = str(doc.items[obj_id].get("value") or "")
                combined = f"{existing}\n{op.new_text}" if existing else op.new_text
                doc.change(obj_id, combined)
            applied_ids.append(op.op_id)

        rendered = doc.render()
        editor._save(
            manager,
            row,
            target_name,
            rendered,
            "companion",
            applied_op_ids=applied_ids,
        )
        new_rev = editor._digest(rendered)
        run_summary = editor._summary(manager.runtime.public_run(row))

    log.info(
        "office_companion_web_ops_applied",
        run_id=run_id,
        artifact_name=target_name,
        applied_count=len(applied_ids),
        revision=new_rev[:12],
    )
    return {
        "run_id": run_id,
        "filename": target_name,
        "revision": new_rev,
        "applied_op_ids": applied_ids,
        "applied_count": len(applied_ids),
        "run": run_summary,
    }


def _launch_macos_office_app(app_name: str, file_path: Path) -> None:
    subprocess.Popen(
        ["/usr/bin/open", "-a", app_name, str(file_path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        shell=False,
    )


def open_in_office(
    run_id: str,
    body: OpenInOfficeRequest,
    request: Request,
) -> dict[str, Any]:
    """Safely launch the run's Office file in native Microsoft Word / Excel / PowerPoint on macOS."""
    require_user_action(request)
    if sys.platform != "darwin":
        raise WorkflowError(
            "当前宿主非 macOS，暂不支持一键唤起本机 Microsoft Office",
            "unsupported_platform",
            409,
        )
    manager = editor._manager(request)
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        target_name = (body.filename or "").strip()
        if not target_name:
            for art in row.get("artifacts") or []:
                aname = str(art.get("name") or "")
                if art.get("valid", True) and Path(aname).suffix.lower() in OFFICE:
                    target_name = aname
                    break
        if not target_name:
            raise WorkflowError("本期没有可打开的 Office 文件", "office_artifact_not_found", 404)

        if "/" in target_name or "\\" in target_name or ".." in target_name:
            raise WorkflowError("文件名包含非法路径字符", "invalid_artifact_filename", 400)
        suffix = Path(target_name).suffix.lower()
        app_name = _OFFICE_APPS_BY_SUFFIX.get(suffix)
        if not app_name:
            raise WorkflowError(
                "仅支持使用本机 Office 打开 .docx / .xlsx / .pptx 文件",
                "unsupported_office_file",
                422,
            )
        file_path, _ = manager.harness.artifact_file(run_id, target_name)
        outputs_root = (manager.catalog.run_path(run_id) / "outputs").resolve()
        resolved = file_path.resolve()
        if not resolved.is_relative_to(outputs_root) or file_path.is_symlink():
            raise WorkflowError("文件路径超出本期产物目录边界", "unsafe_artifact_path", 403)

    launcher = (
        getattr(request.app.state, "office_app_launcher", None)
        or _facade()._launch_macos_office_app
    )
    try:
        launcher(app_name, resolved)
    except OSError as exc:
        log.warning(
            "office_open_launch_failed",
            run_id=run_id,
            artifact_name=target_name,
            error_type=type(exc).__name__,
        )
        raise WorkflowError(
            f"无法启动本机 {app_name}，请确认已安装 Microsoft Office",
            "office_launch_failed",
            500,
        ) from exc

    log.info(
        "office_open_launched",
        run_id=run_id,
        app_name=app_name,
        artifact_name=target_name,
    )
    return {
        "ok": True,
        "app": app_name,
        "filename": target_name,
        "launched": True,
    }
