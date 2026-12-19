"""Versioned working copies for the existing fixed-report review and delivery flow."""

from __future__ import annotations

import copy
import hashlib
import html
import json
import re
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from .external_harness import (
    MAX_ARTIFACT_BYTES,
    _atomic_write,
    _safe_filename,
    _validate_webhook_url,
)
from .models import WorkflowError
from .office_edits import OFFICE, OfficeDocument

log = get_logger(__name__)


class StartDraft(BaseModel):
    period: str = Field(min_length=1, max_length=80)
    source: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=512)
    value: str = Field(max_length=50000)
    bold: bool | None = None
    size: float | None = Field(default=None, ge=6, le=96, multiple_of=0.5)
    after: float | None = Field(default=None, ge=0, le=120, multiple_of=0.5)
    align: Literal["left", "center", "right"] | None = None


class Changes(BaseModel):
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    edits: list[Edit] = Field(default_factory=list, max_length=1000)
    workbook: str | None = None
    workbook_revision: str | None = None
    origin: Literal["web", "agent"] = "web"


class AgentAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    object_id: str = Field(min_length=1, max_length=512)
    instruction: str = Field(min_length=1, max_length=4000)
    grant_id: str = Field(pattern=r"^(?:webhook|[a-f0-9-]{36})$")
    webhook_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class AgentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grant_id: str = Field(pattern=r"^(?:webhook|[a-f0-9-]{36})$")
    task_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    value: str | None = Field(default=None, min_length=1, max_length=24000)


def _manager(request):
    return request.app.state.research.report_workflows


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _checked(raw, expected=None):
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise WorkflowError("文件超过 32 MiB", "artifact_too_large", 413)
    if expected and _digest(raw) != expected:
        raise WorkflowError("文件版本已变动，请重新核对", "report_revision_conflict", 409)
    return raw


def _source_files(manager, workflow_id, source):
    catalog = manager.catalog
    version = catalog._row(workflow_id)["current_version"]
    if not version:
        raise WorkflowError("请先发布项目版本", "version_required", 409)
    files = {}
    if source:
        previous = manager.runtime._run(source)
        if previous["workflow_id"] != workflow_id:
            raise WorkflowError("来源期次与项目不匹配", "run_not_found", 404)
        if manager.runtime.public_run(previous).get("finalization_status") == "invalidated":
            raise WorkflowError("来源定稿完整性校验失败", "report_invalidated", 409)
        for item in previous.get("artifacts", []):
            name = item["name"]
            if Path(name).suffix.lower() not in OFFICE or not item.get("valid", True):
                continue
            if previous.get("execution_mode") == "external_harness":
                path, _ = manager.harness.artifact_file(source, name)
            else:
                path = manager.service.store.file_path(previous["session_id"], item["id"])
            files[name] = _checked(path.read_bytes(), item.get("sha256"))
        if not files:
            raise WorkflowError("该期没有可续写的 Office 原稿", "report_source_empty", 409)
    manifest = catalog.manifest(workflow_id, version)
    for resource in manifest.resources:
        path = Path(resource.path)
        if path.suffix.lower() not in OFFICE or ".before_" in path.name:
            continue
        if resource.path in manifest.excluded_workbooks:
            continue
        if path.parent.name == "templates" and not source:
            name = "report" + path.suffix if path.stem == "report_template" else path.name
        elif path.parent.name == "workbooks":
            name = path.name
        else:
            continue
        if (
            resource.path == manifest.delivery.primary_workbook
            and "report.xlsx" in manifest.delivery.required_artifacts
        ):
            name = "report.xlsx"
        if name not in files:
            files[name] = _checked(
                catalog.resource_path(workflow_id, version, resource.path).read_bytes()
            )
    if not files:
        raise WorkflowError("请先在项目中上传 Office 模板或底稿", "report_template_required", 409)
    for filename, raw in files.items():
        OfficeDocument(filename, raw)
    return files


def _run(manager, run_id):
    row = manager.catalog.data["runs"].get(run_id)
    if not row or not row.get("editor"):
        raise WorkflowError("未找到本期编辑稿", "run_not_found", 404)
    return row


def _writable(row):
    if row["status"] == "cancelled":
        raise WorkflowError("本期已取消，请另建期次", "report_run_cancelled", 409)
    if row.get("finalization_status") == "finalized":
        raise WorkflowError("已定稿，请从此版本创建新一期", "run_already_finalized", 409)


def _current(manager, row, name, revision=None):
    if name not in row["editor"]["versions"]:
        raise WorkflowError("文件不属于本期", "artifact_not_found", 404)
    path, _ = manager.harness.artifact_file(row["id"], name)
    expected = row["editor"]["versions"][name][-1]["sha"]
    return _checked(_checked(path.read_bytes(), expected), revision)


def _summary(row):
    return {
        "id": row["id"],
        "workflow": row["workflow_id"],
        "period": row.get("period_label") or "",
        "status": row["status"],
        "updated": row["updated_at"],
        "notes": row.get("review_notes", ""),
        "final": row.get("finalization_status"),
        "editor": row.get("editor"),
        "artifacts": [a["name"] for a in row.get("artifacts", []) if a.get("valid", True)],
        "missing": row.get("missing", []),
    }


def _save(manager, row, name, raw, origin, **details):
    run_id = row["id"]
    _checked(raw)
    sha = _digest(raw)
    versions = row["editor"]["versions"].setdefault(name, [])
    if versions and versions[-1]["sha"] == sha:
        return
    path = manager.catalog.run_path(run_id)
    _atomic_write(path / "revisions" / sha, raw)
    prior = copy.deepcopy(row)
    try:
        if row["editor"].get("assignment", {}).get("filename") == name:
            row["editor"].pop("assignment")
        versions.append(dict(sha=sha, origin=origin, at=time.time(), **details))
        row.update(status="editing", quality_status="pending", finalization_status="pending")
        manager.harness.ingest_artifact(
            run_id,
            filename=name,
            content_bytes=raw,
            source_label="report_editor",
            editor_write=True,
        )
    except Exception:
        row.clear()
        row.update(prior)
        history = row["editor"]["versions"].get(name)
        if history:
            _atomic_write(
                path / "outputs" / name, (path / "revisions" / history[-1]["sha"]).read_bytes()
            )
        log.exception("report_draft_save_failed", run_id=run_id)
        raise


def periods(request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        rows = manager.catalog.data["runs"].values()
        return {
            "items": [
                _summary(manager.runtime.public_run(r))
                for r in sorted(rows, key=lambda r: r.get("updated_at", 0), reverse=True)
                if r.get("id") and r.get("workflow_id") in manager.catalog.data["workflows"]
            ]
        }


def begin(workflow_id: str, body: StartDraft, request: Request):
    manager = _manager(request)
    period = body.period.strip()
    if not period:
        raise WorkflowError("请输入报告期")
    with manager.catalog._exclusive():
        catalog = manager.catalog
        for row in catalog.data["runs"].values():
            if (
                row["workflow_id"] == workflow_id
                and row.get("editor")
                and row.get("period_label") == period
            ):
                if (
                    row["editor"]["source"] == body.source
                    and row.get("finalization_status") != "finalized"
                ):
                    return _summary(row)
                raise WorkflowError("已有同名期次，请更换报告期或打开原稿", "duplicate_period", 409)
        files = _source_files(manager, workflow_id, body.source)
        previous = copy.deepcopy(catalog._row(workflow_id))
        result = manager.harness.create_dispatched_run(
            workflow_id, trigger="editor", period_label=period
        )
        run_id = result["run"]["id"]
        row = catalog.data["runs"][run_id]
        row["editor"] = {"source": body.source, "versions": {}, "reviews": []}
        try:
            for name, raw in files.items():
                _save(manager, row, name, raw, "history" if body.source else "template")
        except Exception:
            catalog.data["runs"].pop(run_id)
            catalog.data["workflows"][workflow_id] = previous
            catalog._save()
            manager._remove_tree_safe(catalog.root / "runs" / run_id, catalog.root / "runs")
            raise
        return _summary(row)


def document(run_id: str, name: str, request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        raw = _current(manager, row, name)
        summary = _summary(manager.runtime.public_run(row))
        target = _project_webhook(manager, row)
    model = OfficeDocument(name, raw)
    return {
        "run": summary,
        "webhook": (
            {"host": urlsplit(target).netloc, "id": _digest(target.encode())} if target else None
        ),
        "revision": _digest(raw),
        "items": list(model.items.values()),
        "hasFormulas": model.has_formulas,
    }


def version(run_id: str, name: str, revision: str, request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        versions = row["editor"]["versions"].get(name, [])
        if not any(v["sha"] == revision for v in versions):
            raise WorkflowError("历史版本不存在", "revision_not_found", 404)
        raw = (manager.catalog.run_path(run_id) / "revisions" / revision).read_bytes()
        return Response(
            _checked(raw, revision),
            media_type="application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff"},
        )


def save_edits(run_id: str, name: str, body: Changes, request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        _writable(row)
        doc = OfficeDocument(name, _current(manager, row, name, body.revision))
        stats = {}
        if body.workbook:
            if not body.workbook.lower().endswith(".xlsx") or not body.workbook_revision:
                raise WorkflowError("请选择明确版本的 Excel 底稿")
            book = OfficeDocument(
                body.workbook, _current(manager, row, body.workbook, body.workbook_revision)
            )
            stats = doc.refresh(book)
        for edit in body.edits:
            doc.change(edit.id, edit.value, edit.bold, edit.align, edit.size, edit.after)
        if doc.dirty:
            _save(
                manager,
                row,
                name,
                doc.render(),
                body.origin,
                objects=[e.id for e in body.edits],
                workbook=body.workbook,
                workbook_revision=body.workbook_revision,
                **stats,
            )
        return {"run": _summary(row), **stats}


def _editable(row):
    return row["status"] in {"editing", "revision_requested"} and row.get(
        "finalization_status"
    ) in {"pending", "rejected"}


def _draft_only(row):
    if not _editable(row):
        raise WorkflowError("请先退回草稿再改稿", "report_draft_required", 409)


def _project_webhook(manager, row):
    schedule = manager.runtime.schedule(row["workflow_id"])
    if schedule.get("dispatch_mode") != "webhook":
        return None
    url = (schedule.get("webhook_url") or "").strip()
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"https", "http"} and parsed.hostname and parsed.username is None:
            return _validate_webhook_url(url)
    except ValueError:
        log.warning("report_agent_invalid_endpoint", run_id=row["id"])
    return None


def _checked_target(manager, row, expected):
    target = _project_webhook(manager, row)
    if not target or _digest(target.encode()) != expected:
        raise WorkflowError("项目 Webhook 已变化，请重新选择", "report_webhook_changed", 409)
    return target


def _paragraph(doc, key):
    item = doc.items.get(key)
    if not item or item["kind"] != "text" or not item["value"].strip():
        raise WorkflowError("请选择有正文的段落", "report_text_required")
    if len(item["value"]) > 24000:
        raise WorkflowError("段落超过 24000 字，请分段改稿", "report_text_too_long")
    return item["value"]


def assign_agent(run_id: str, name: str, body: AgentAssignment, request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        _draft_only(row)
        if row["editor"].get("assignment"):
            raise WorkflowError("本期已有改稿任务，请刷新查看", "report_task_pending", 409)
        doc = OfficeDocument(name, _current(manager, row, name, body.revision))
        _paragraph(doc, body.object_id)
        if body.grant_id == "webhook":
            _checked_target(manager, row, body.webhook_id)
        task = dict(body.model_dump(exclude_none=True), task_id=uuid.uuid4().hex, filename=name)
        row["editor"]["assignment"] = task
        manager.catalog._save()
        log.info("report_agent_assigned", run_id=run_id, task_id=task["task_id"])
        return task


def cancel_agent(run_id: str, task_id: str, request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        if row["editor"].get("assignment", {}).get("task_id") != task_id:
            raise WorkflowError("改稿任务已结束，请查看最新版本", "report_task_closed", 409)
        del row["editor"]["assignment"]
        manager.catalog._save()
        log.info("report_agent_cancelled", run_id=run_id, task_id=task_id)
        return {"cancelled": True}


def _require_harness_grant(request: Request, grant_id: str):
    # Only the authenticated MCP adapter sets this header on the attached loopback
    # backend. The web gateway's request header allowlist excludes it.
    if (
        grant_id == "webhook"
        or not request.client
        or request.client.host != "127.0.0.1"
        or request.url.hostname != "127.0.0.1"
        or "sec-fetch-mode" in request.headers
        or request.headers.get("origin") != f"http://127.0.0.1:{request.url.port}"
        or request.headers.getlist("X-RWB-Report-Grant") != [grant_id]
    ):
        log.warning("report_agent_grant_denied")
        raise WorkflowError("请由指定的 Harness 连接取稿和写回", "report_grant_denied", 403)


def next_agent_task(grant_id: str, request: Request):
    _require_harness_grant(request, grant_id)
    manager = _manager(request)
    with manager.catalog._exclusive():
        for row in manager.catalog.data["runs"].values():
            task = (row.get("editor") or {}).get("assignment")
            if not task or task["grant_id"] != grant_id or not _editable(row):
                continue
            name = task["filename"]
            doc = OfficeDocument(name, _current(manager, row, name, task["revision"]))
            return {
                "task": {
                    "run_id": row["id"],
                    "period": row.get("period_label"),
                    "workflow": row["workflow_id"],
                    "original": _paragraph(doc, task["object_id"]),
                    **{key: value for key, value in task.items() if key != "grant_id"},
                }
            }
        return {"task": None}


def _assigned_task(row, body):
    task = row["editor"].get("assignment")
    if not task or task["task_id"] != body.task_id or task["grant_id"] != body.grant_id:
        raise WorkflowError("任务已结束或版本已变化，请核对最新稿", "report_task_closed", 409)
    _draft_only(row)
    return task


def _apply_webhook(manager, run_id, body):
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        task = _assigned_task(row, body)
        target = _checked_target(manager, row, task["webhook_id"])
        if task.get("sent"):
            raise WorkflowError("任务已经发送", "report_task_sent", 409)
        name = task["filename"]
        doc = OfficeDocument(name, _current(manager, row, name, task["revision"]))
        payload = {
            key: task[key]
            for key in ("task_id", "revision", "object_id", "filename", "instruction")
        }
        payload.update(
            run_id=run_id,
            period=row.get("period_label"),
            original=_paragraph(doc, task["object_id"]),
        )
        task["sent"] = True
        manager.catalog._save()

    # Release the catalog lock during the network call so cancellation can win.
    try:
        value = _request_webhook(target, payload)
        return _write_agent_result(manager, run_id, body, value)
    except Exception:
        # The tab may have closed. Only retire the task claimed by this request.
        with manager.catalog._exclusive():
            editor = _run(manager, run_id)["editor"]
            if editor.get("assignment", {}).get("task_id") == body.task_id:
                del editor["assignment"]
                manager.catalog._save()
                log.warning("report_webhook_task_failed", run_id=run_id, task_id=body.task_id)
        raise


def _request_webhook(target, payload):
    try:
        # A single transport request keeps private webhook URLs out of client request logs.
        request = httpx.Request(
            "POST",
            target,
            json={"event": "rwb.report.edit", "report_edit": payload},
            extensions={"timeout": httpx.Timeout(90).as_dict()},
        )
        with (
            httpx.HTTPTransport(trust_env=False) as transport,
            closing(transport.handle_request(request)) as response,
        ):
            if not response.is_success:
                raise ValueError("webhook_failed")
            raw = bytearray()
            for part in response.iter_bytes(chunk_size=8192):
                raw.extend(part)
                if len(raw) > 128 * 1024:
                    raise ValueError("response_too_large")
            result = json.loads(raw)
            if isinstance(result, dict) and result.get("task_id") == payload["task_id"]:
                value = result.get("value")
                if isinstance(value, str) and 0 < len(value) <= 24000:
                    return value
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError) as exc:
        log.warning(
            "report_agent_webhook_failed", run_id=payload["run_id"], error_type=type(exc).__name__
        )
    raise WorkflowError(
        "Webhook 未返回匹配的任务 ID 和正文，请核对接口", "report_webhook_failed", 502
    )


def apply_agent(run_id: str, body: AgentResult, request: Request):
    manager = _manager(request)
    if body.grant_id == "webhook":
        return _apply_webhook(manager, run_id, body)
    _require_harness_grant(request, body.grant_id)
    return _write_agent_result(manager, run_id, body, body.value)


def _write_agent_result(manager, run_id, body, value):
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        task = _assigned_task(row, body)
        name, key = task["filename"], task["object_id"]
        doc = OfficeDocument(name, _current(manager, row, name, task["revision"]))
        original = _paragraph(doc, key)
        value = (value or "").strip()
        if not value or value == original:
            raise WorkflowError("请返回修改后的正文", "report_text_unchanged")
        numbers = re.compile(
            r"(?:[+＋﹢−－﹣-][ \t\u00a0\u3000]*)?\d+(?:[,，]\d{3})*(?:[.．]\d+)?[%％]?"
        )
        if numbers.findall(original) != numbers.findall(value):
            raise WorkflowError(
                "改稿中的数字与原文不一致，请保留数字和顺序", "report_numbers_changed"
            )
        doc.change(key, value)
        _save(manager, row, name, doc.render(), "harness", objects=[key], task_id=body.task_id)
        log.info("report_agent_applied", run_id=run_id, task_id=body.task_id)
        return {"task_id": body.task_id, "revision": row["editor"]["versions"][name][-1]["sha"]}


def upload_office(
    run_id: str,
    name: str,
    request: Request,
    file: UploadFile,
    revision: str,
    base: str,
    resolutions: str = "{}",
):
    manager = _manager(request)
    raw = _checked(file.file.read(MAX_ARTIFACT_BYTES + 1))
    try:
        choices = json.loads(resolutions)
        if not isinstance(choices, dict):
            raise TypeError
    except (ValueError, TypeError) as exc:
        raise WorkflowError("请选择冲突处理方式") from exc
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        _writable(row)
        if name not in row["editor"]["versions"] and base == revision == "new":
            safe_name, ext = _safe_filename(name)
            if (
                safe_name != name
                or ext != "xlsx"
                or any(
                    existing.casefold() == name.casefold() for existing in row["editor"]["versions"]
                )
            ):
                raise WorkflowError("请选择新的 Excel 底稿", "invalid_workbook", 409)
            OfficeDocument(name, raw)
            _save(manager, row, name, raw, "office")
            return {"run": _summary(row)}
        current = _current(manager, row, name, revision)
        versions = row["editor"]["versions"][name]
        if not any(v["sha"] == base for v in versions):
            raise WorkflowError("未找到本机文件的来源版本", "revision_not_found", 409)
        incoming = OfficeDocument(name, raw)
        latest = OfficeDocument(name, current)
        if base != revision and _digest(raw) != revision:
            # Native saves can change formulas, embedded objects and master layouts that
            # are absent from the web model. Never replay them as value-only edits.
            base_index = max(i for i, v in enumerate(versions) if v["sha"] == base)
            if any(v["origin"] == "office" for v in versions[base_index + 1 :]):
                raise WorkflowError(
                    "已有另一份 Office 回传，请下载最新版，核对公式和版式后重新关联",
                    "office_native_conflict",
                    409,
                )
            original = OfficeDocument(
                name,
                _checked(
                    (manager.catalog.run_path(run_id) / "revisions" / base).read_bytes(), base
                ),
            )
            conflicts = incoming.merge_web(original, latest, choices)
            if conflicts:
                return {"conflicts": conflicts}
            if incoming.dirty:
                raw = incoming.render()
        affected = [
            key
            for key in latest.items.keys() | incoming.items.keys()
            if latest.items.get(key) != incoming.items.get(key)
        ]
        _save(
            manager,
            row,
            name,
            raw,
            "office",
            base=base,
            affected=len(affected),
            objects=sorted(affected)[:50],
            resolutions={
                key: value
                for key, value in choices.items()
                if value in ("office", "web") and len(key) <= 512
            },
        )
        return {"run": _summary(row)}


def submit(run_id: str, body: dict[str, str], request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = _run(manager, run_id)
        _writable(row)
        versions = row["editor"]["versions"]
        if body != {name: edits[-1]["sha"] for name, edits in versions.items()}:
            raise WorkflowError("送审前稿件已变更，请重新核对", "report_revision_conflict", 409)
        manifest = manager.catalog.manifest(row["workflow_id"], row["version"])
        required = set(manifest.delivery.required_artifacts) - {"report.html"}
        missing = required.difference(versions)
        if missing:
            raise WorkflowError(
                "缺少交付文件 " + "、".join(sorted(missing)), "report_incomplete", 409
            )
        for name in versions:
            raw = _current(manager, row, name)
            items = OfficeDocument(name, raw).items.values()
            fields = [
                i
                for i in items
                if i["kind"] in {"text", "chart_text", "string"}
                and re.search(r"\{\{[^}]+\}\}", i["value"])
            ]
            if fields:
                raise WorkflowError(
                    f"{name} 还有 {len(fields)} 处模板内容待填写，请搜索「{{{{」",
                    "report_unfilled",
                    409,
                )
        if "html" in [fmt.value for fmt in manifest.delivery.formats] and "report.docx" in versions:
            doc = OfficeDocument("report.docx", _current(manager, row, "report.docx"))
            paragraphs = [
                html.escape(i["value"]) for i in doc.items.values() if i["kind"] == "text"
            ]
            page = (
                '<!doctype html><meta charset="utf-8"><article>'
                + "".join(f"<p>{text}</p>" for text in paragraphs)
                + "</article>"
            )
            manager.harness.ingest_artifact(
                run_id,
                filename="report.html",
                content_bytes=page.encode(),
                source_label="report_editor",
                editor_write=True,
            )
        if row.get("missing") or row.get("data_status") == "blocked_data":
            raise WorkflowError("请先补齐交付文件和数据缺口", "report_incomplete", 409)
        row["editor"].pop("assignment", None)
        row.update(status="awaiting_review", updated_at=time.time())
        manager.catalog._save()
        return _summary(row)
