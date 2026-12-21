"""Versioned working copies for the existing fixed-report review and delivery flow."""

from __future__ import annotations

import copy
import hashlib
import html
import io
import json
import re
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from docx import Document as DocxDocument
from fastapi import Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..store import StoreError
from ..strategy_validation.storage import StrategyStore
from .external_harness import (
    MAX_ARTIFACT_BYTES,
    _atomic_write,
    _safe_filename,
    _validate_webhook_url,
)
from .models import WorkflowError
from .office_edits import EDITABLE_SUFFIXES, OFFICE, OfficeDocument

log = get_logger(__name__)


class StartDraft(BaseModel):
    period: str = Field(min_length=1, max_length=80)
    source: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class ResearchSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal["observation", "dossier", "strategy_run", "framework"]
    id: str = Field(min_length=1, max_length=160)


class CreateDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["scratch", "template", "research", "history"]
    workflow_id: str | None = Field(
        default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80
    )
    title: str = Field(default="", max_length=160)
    period: str = Field(min_length=1, max_length=80)
    source: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    prompt: str = Field(default="", max_length=4000)
    audience: str = Field(default="", max_length=120)
    delivery_note: str = Field(default="", max_length=1000)
    sections: list[str] = Field(default_factory=list, max_length=32)
    template_id: str | None = Field(default=None, max_length=120)
    template_title: str = Field(default="", max_length=160)
    template_content: str = Field(default="", max_length=32000)
    research_sources: list[ResearchSourceRef] = Field(default_factory=list, max_length=20)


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


SOURCE_KIND_LABELS = {
    "observation": "资产观察",
    "dossier": "研究档案",
    "strategy_run": "策略回测",
    "framework": "研究框架",
}


def _collect_research_sources(request: Request) -> list[dict[str, Any]]:
    service = request.app.state.research
    items: list[dict[str, Any]] = []
    try:
        for row in service.asset_workspace.list_observations()[:40]:
            obs_id = str(row.get("id") or "").strip()
            if not obs_id:
                continue
            symbol = str(row.get("asset") or row.get("symbol") or "").strip()
            name = str(
                row.get("display_name")
                or row.get("asset_name")
                or row.get("name")
                or symbol
                or obs_id
            ).strip()
            title = f"{name}（{symbol}）" if symbol and symbol not in name else name
            blocks = row.get("blocks") or {}
            ready_blocks = [
                key
                for key, val in blocks.items()
                if isinstance(val, dict) and val.get("status") in {"ready", "complete", "ok"}
            ]
            summary_parts = [
                str(row.get("asset_type") or "").strip(),
                f"已就绪模块：{len(ready_blocks)} 项" if ready_blocks else "",
                str(row.get("notes") or "").strip()[:180],
            ]
            items.append(
                {
                    "kind": "observation",
                    "kind_label": SOURCE_KIND_LABELS["observation"],
                    "id": obs_id,
                    "title": title,
                    "summary": " · ".join(part for part in summary_parts if part) or "资产观察记录",
                    "updated_at": row.get("updated_at") or 0,
                }
            )
    except (
        StoreError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RuntimeError,
    ) as exc:
        log.warning("report_sources_observations_unavailable", error_type=type(exc).__name__)

    try:
        dossiers_result = service.dossiers.list(include_archived=False, limit=40)
        for row in dossiers_result.get("items") or []:
            did = str(row.get("id") or "").strip()
            if not did:
                continue
            title = str(row.get("title") or row.get("name") or did).strip()
            summary = str(row.get("summary") or row.get("thesis") or "").strip()[:240]
            status = str(row.get("status") or "").strip()
            meta = " · ".join(part for part in (status, summary) if part)
            items.append(
                {
                    "kind": "dossier",
                    "kind_label": SOURCE_KIND_LABELS["dossier"],
                    "id": did,
                    "title": title,
                    "summary": meta or "研究档案记录",
                    "updated_at": row.get("updated_at") or 0,
                }
            )
    except (
        StoreError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RuntimeError,
    ) as exc:
        log.warning("report_sources_dossiers_unavailable", error_type=type(exc).__name__)

    try:
        strategy_listing = StrategyStore(service.store.root).list()
        for row in (strategy_listing.get("runs") or [])[:40]:
            rid = str(row.get("id") or "").strip()
            if not rid:
                continue
            title = str(
                row.get("name") or row.get("strategy_name") or f"策略验证 {rid[:8]}"
            ).strip()
            metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
            parts = [
                str(row.get("status") or "").strip(),
                (
                    f"区间 {row.get('start_date')} 至 {row.get('end_date')}"
                    if row.get("start_date") and row.get("end_date")
                    else ""
                ),
                (
                    f"年化 {metrics.get('annual_return')}"
                    if metrics.get("annual_return") is not None
                    else ""
                ),
            ]
            items.append(
                {
                    "kind": "strategy_run",
                    "kind_label": SOURCE_KIND_LABELS["strategy_run"],
                    "id": rid,
                    "title": title,
                    "summary": " · ".join(part for part in parts if part) or "策略验证回测记录",
                    "updated_at": row.get("updated_at") or row.get("created_at") or 0,
                }
            )
    except (
        StoreError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RuntimeError,
    ) as exc:
        log.warning("report_sources_strategy_unavailable", error_type=type(exc).__name__)

    try:
        catalog = service.frameworks.catalog()
        for row in (catalog.get("items") or [])[:40]:
            slug = str(row.get("slug") or row.get("id") or "").strip()
            if not slug:
                continue
            title = str(row.get("title") or row.get("name") or slug).strip()
            summary = str(row.get("summary") or row.get("description") or "").strip()[:240]
            items.append(
                {
                    "kind": "framework",
                    "kind_label": SOURCE_KIND_LABELS["framework"],
                    "id": slug,
                    "title": title,
                    "summary": summary or "研究框架快照",
                    "updated_at": row.get("updated_at") or 0,
                }
            )
    except (
        StoreError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RuntimeError,
    ) as exc:
        log.warning("report_sources_frameworks_unavailable", error_type=type(exc).__name__)

    return items


def sources(request: Request) -> dict[str, Any]:
    items = _collect_research_sources(request)
    counts = {kind: 0 for kind in SOURCE_KIND_LABELS}
    for item in items:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    return {"items": items, "counts": counts}


def _slugify_project_id(manager, title: str) -> str:
    ascii_slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40]
    base = ascii_slug if len(ascii_slug) >= 2 else "report"
    existing = set(manager.catalog.data["workflows"].keys())
    candidate = f"{base}-{uuid.uuid4().hex[:6]}"
    while candidate in existing:
        candidate = f"{base}-{uuid.uuid4().hex[:6]}"
    return candidate


def _ensure_project(
    manager,
    *,
    workflow_id: str | None,
    title: str,
    delivery_formats: list[str],
    instructions: str = "",
) -> str:
    if workflow_id:
        row = manager.catalog._row(workflow_id)
        if not row.get("current_version"):
            raise WorkflowError("请先发布项目版本", "version_required", 409)
        return workflow_id
    clean_title = title.strip()
    if not clean_title:
        raise WorkflowError("请输入报告名称或选择已有项目", "report_title_required", 422)
    new_id = _slugify_project_id(manager, clean_title)
    manager.harness.quick_create_workflow(
        workflow_id=new_id,
        name=clean_title,
        description=instructions.strip()[:400],
        instructions=instructions.strip()[:16000],
        delivery_formats=delivery_formats,
        publish=True,
        manager=manager,
    )
    return new_id


def _build_docx_bytes(
    *,
    title: str,
    period: str,
    mode: str,
    prompt: str = "",
    audience: str = "",
    delivery_note: str = "",
    sections: list[str] | None = None,
    template_title: str = "",
    template_content: str = "",
    research_items: list[dict[str, Any]] | None = None,
) -> bytes:
    document = DocxDocument()
    document.add_heading(title.strip() or "未命名研究报告", level=1)
    meta_parts = [f"报告期：{period}"]
    if audience.strip():
        meta_parts.append(f"目标读者：{audience.strip()}")
    if template_title.strip():
        meta_parts.append(f"来源模板：{template_title.strip()}")
    if delivery_note.strip():
        meta_parts.append(f"交付要求：{delivery_note.strip()}")
    document.add_paragraph(" ｜ ".join(meta_parts))

    if prompt.strip():
        document.add_heading("研究问题与写作要求", level=2)
        document.add_paragraph(prompt.strip())

    if mode == "template" and template_content.strip():
        for raw_line in template_content.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            heading_match = re.match(r"^(#{1,4})\s+(.+)$", line)
            if heading_match:
                level = min(4, max(2, len(heading_match.group(1)) + 1))
                document.add_heading(heading_match.group(2).strip(), level=level)
            else:
                document.add_paragraph(line)
    elif mode == "research":
        document.add_heading("核心结论", level=2)
        document.add_paragraph("待基于以下研究成果提炼本期核心判断与结论。")
        document.add_heading("引用研究成果与依据", level=2)
        for item in research_items or []:
            document.add_heading(f"[{item['kind_label']}] {item['title']}", level=3)
            document.add_paragraph(item.get("summary") or "已关联来源记录，待补充详细数据与解读。")
        for heading in sections or ["综合分析与推演", "风险提示与后续跟踪"]:
            clean_heading = heading.strip()
            if clean_heading:
                document.add_heading(clean_heading, level=2)
                document.add_paragraph(f"围绕「{clean_heading}」结合已选研究成果展开分析。")
    else:
        default_sections = [s.strip() for s in (sections or []) if s.strip()] or [
            "核心结论",
            "研究背景与问题界定",
            "核心数据与分析",
            "风险提示与待补证据",
        ]
        for heading in default_sections:
            document.add_heading(heading, level=2)
            document.add_paragraph(
                f"请在此撰写「{heading}」正文，或选中段落交由外部 Harness Agent 改稿。"
            )

    buffer = io.BytesIO()
    document.save(buffer)
    raw = buffer.getvalue()
    OfficeDocument("report.docx", raw)
    return raw


def _inspect_office_summary(
    name: str, raw: bytes, workbook_name: str | None = None
) -> dict[str, Any]:
    doc = OfficeDocument(name, raw)
    groups = list(dict.fromkeys(item["group"] for item in doc.items.values()))
    text_count = sum(1 for item in doc.items.values() if item["kind"] == "text")
    chart_count = sum(
        1
        for item in doc.items.values()
        if item["kind"] in {"chart_text", "chart_num"} or item.get("source")
    )
    table_count = sum(
        1 for item in doc.items.values() if item["kind"] in {"number", "string", "formula"}
    )
    return {
        "filename": name,
        "format": Path(name).suffix.lower().lstrip("."),
        "groups": groups[:20],
        "group_count": len(groups),
        "text_count": text_count,
        "table_count": table_count,
        "chart_count": chart_count,
        "has_formulas": doc.has_formulas,
        "workbook": workbook_name,
    }


def _create_editor_run(
    manager,
    *,
    workflow_id: str,
    period: str,
    source: str | None,
    files: dict[str, bytes],
    origin: str,
    creation: dict[str, Any],
) -> dict[str, Any]:
    catalog = manager.catalog
    for row in catalog.data["runs"].values():
        if (
            row["workflow_id"] == workflow_id
            and row.get("editor")
            and row.get("period_label") == period
        ):
            if (
                source is not None
                and row["editor"].get("source") == source
                and row.get("finalization_status") != "finalized"
            ):
                return _summary(row)
            raise WorkflowError("已有同名期次，请更换报告期或打开原稿", "duplicate_period", 409)
    previous = copy.deepcopy(catalog._row(workflow_id))
    result = manager.harness.create_dispatched_run(
        workflow_id, trigger="editor", period_label=period
    )
    run_id = result["run"]["id"]
    row = catalog.data["runs"][run_id]
    row["editor"] = {
        "source": source,
        "creation": creation,
        "versions": {},
        "reviews": [],
    }
    try:
        for name, raw in files.items():
            _save(manager, row, name, raw, origin)
    except Exception:
        catalog.data["runs"].pop(run_id, None)
        catalog.data["workflows"][workflow_id] = previous
        catalog._save()
        manager._remove_tree_safe(catalog.root / "runs" / run_id, catalog.root / "runs")
        raise
    log.info(
        "report_editor_draft_created",
        run_id=run_id,
        workflow_id=workflow_id,
        mode=creation.get("mode"),
    )
    return _summary(row)


def create_draft(body: CreateDraft, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    period = body.period.strip()
    if not period:
        raise WorkflowError("请输入报告期")
    resolved_sources: list[dict[str, Any]] = []
    if body.mode == "research":
        if not body.research_sources:
            raise WorkflowError("请至少选择一项研究成果", "research_sources_required", 422)
        available = {
            (item["kind"], item["id"]): item for item in _collect_research_sources(request)
        }
        for ref in body.research_sources:
            matched = available.get((ref.kind, ref.id))
            if not matched:
                raise WorkflowError(
                    "所选研究成果不存在或无权访问，请刷新后重试", "research_source_not_found", 404
                )
            resolved_sources.append(matched)

    with manager.catalog._exclusive():
        if body.mode == "history":
            if not body.workflow_id or not body.source:
                raise WorkflowError(
                    "请选择要更新的报告项目和历史期次", "history_source_required", 422
                )
            files = _source_files(manager, body.workflow_id, body.source)
            creation = {
                "mode": "history",
                "source_run_id": body.source,
                "prompt": body.prompt.strip(),
                "audience": body.audience.strip(),
                "delivery_note": body.delivery_note.strip(),
            }
            return _create_editor_run(
                manager,
                workflow_id=body.workflow_id,
                period=period,
                source=body.source,
                files=files,
                origin="history",
                creation=creation,
            )

        if body.mode == "template" and body.workflow_id and not body.template_content.strip():
            files = _source_files(manager, body.workflow_id, None)
            creation = {
                "mode": "template",
                "template_id": body.template_id or body.workflow_id,
                "template_title": body.template_title.strip()
                or manager.catalog._row(body.workflow_id).get("name")
                or body.workflow_id,
                "prompt": body.prompt.strip(),
                "audience": body.audience.strip(),
                "delivery_note": body.delivery_note.strip(),
            }
            return _create_editor_run(
                manager,
                workflow_id=body.workflow_id,
                period=period,
                source=None,
                files=files,
                origin="template",
                creation=creation,
            )

        if body.mode == "template" and not body.template_content.strip():
            raise WorkflowError("请选择项目模板或团队模板", "template_required", 422)

        report_title = (
            body.title.strip()
            or body.template_title.strip()
            or (resolved_sources[0]["title"] + "专题报告" if resolved_sources else "")
            or (
                manager.catalog._row(body.workflow_id).get("name")
                if body.workflow_id and body.workflow_id in manager.catalog.data["workflows"]
                else ""
            )
        )
        target_workflow = _ensure_project(
            manager,
            workflow_id=body.workflow_id,
            title=report_title,
            delivery_formats=["docx"],
            instructions=body.prompt or body.template_content[:4000],
        )
        raw_docx = _build_docx_bytes(
            title=report_title or manager.catalog._row(target_workflow).get("name") or period,
            period=period,
            mode=body.mode,
            prompt=body.prompt,
            audience=body.audience,
            delivery_note=body.delivery_note,
            sections=body.sections,
            template_title=body.template_title,
            template_content=body.template_content,
            research_items=resolved_sources,
        )
        draft_creation: dict[str, Any] = {
            "mode": body.mode,
            "prompt": body.prompt.strip(),
            "audience": body.audience.strip(),
            "delivery_note": body.delivery_note.strip(),
            "template_id": body.template_id,
            "template_title": body.template_title.strip(),
            "research_sources": [
                {
                    "kind": item["kind"],
                    "kind_label": item["kind_label"],
                    "id": item["id"],
                    "title": item["title"],
                }
                for item in resolved_sources
            ],
        }
        return _create_editor_run(
            manager,
            workflow_id=target_workflow,
            period=period,
            source=None,
            files={"report.docx": raw_docx},
            origin=body.mode,
            creation=draft_creation,
        )


def upload_draft(
    request: Request,
    *,
    file: UploadFile,
    period: str,
    workflow_id: str = "",
    title: str = "",
    prompt: str = "",
    workbook: UploadFile | None = None,
) -> dict[str, Any]:
    manager = _manager(request)
    clean_period = period.strip()
    if not clean_period or len(clean_period) > 80:
        raise WorkflowError("请输入 1 至 80 字的报告期", "invalid_period", 422)
    if not file.filename:
        raise WorkflowError("请选择要上传的 Office 报告文件", "report_file_required", 422)
    safe_name, ext = _safe_filename(file.filename)
    if f".{ext}" not in OFFICE:
        raise WorkflowError(
            "仅支持上传 Word (.docx)、PowerPoint (.pptx) 或 Excel (.xlsx) 文件",
            "unsupported_report_file",
            422,
        )
    raw = _checked(file.file.read(MAX_ARTIFACT_BYTES + 1))
    if not raw:
        raise WorkflowError("上传文件不能为空", "empty_report_file", 422)
    files: dict[str, bytes] = {safe_name: raw}
    workbook_name: str | None = None
    if workbook is not None and workbook.filename:
        wb_safe, wb_ext = _safe_filename(workbook.filename)
        if wb_ext != "xlsx":
            raise WorkflowError("配套底稿必须为 Excel (.xlsx) 文件", "invalid_workbook", 422)
        if wb_safe.casefold() == safe_name.casefold():
            raise WorkflowError("配套底稿文件名不能与主报告相同", "duplicate_filename", 409)
        wb_raw = _checked(workbook.file.read(MAX_ARTIFACT_BYTES + 1))
        if not wb_raw:
            raise WorkflowError("配套底稿文件不能为空", "empty_workbook_file", 422)
        OfficeDocument(wb_safe, wb_raw)
        files[wb_safe] = wb_raw
        workbook_name = wb_safe

    detected = _inspect_office_summary(safe_name, raw, workbook_name=workbook_name)
    clean_workflow = workflow_id.strip() or None
    if clean_workflow and not re.fullmatch(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", clean_workflow):
        raise WorkflowError("报告项目标识无效", "project_not_found", 404)
    inferred_title = title.strip() or Path(safe_name).stem
    with manager.catalog._exclusive():
        target_workflow = _ensure_project(
            manager,
            workflow_id=clean_workflow,
            title=inferred_title,
            delivery_formats=[ext],
            instructions=prompt.strip()[:16000],
        )
        creation = {
            "mode": "upload",
            "prompt": prompt.strip()[:4000],
            "uploaded_files": list(files.keys()),
            "detected": detected,
        }
        return _create_editor_run(
            manager,
            workflow_id=target_workflow,
            period=clean_period,
            source=None,
            files=files,
            origin="upload",
            creation=creation,
        )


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


def _read_existing_artifact_bytes(
    manager, row: dict[str, Any], item: dict[str, Any]
) -> bytes | None:
    name = str(item.get("name") or "")
    if not name:
        return None
    try:
        path, _ = manager.harness.artifact_file(row["id"], name)
        return _checked(path.read_bytes())
    except (WorkflowError, OSError):
        pass
    session_id = row.get("session_id")
    item_id = item.get("id")
    if session_id and item_id:
        try:
            path = manager.service.store.file_path(session_id, item_id)
            if path.is_file():
                return _checked(path.read_bytes())
        except (StoreError, WorkflowError, OSError):
            pass
    return None


def _fallback_workflow_files(manager, row: dict[str, Any]) -> tuple[dict[str, bytes], str]:
    """Load the project's template/workbooks or synthesize a starter .docx from its outline."""
    workflow_id = row["workflow_id"]
    files: dict[str, bytes] = {}
    try:
        files = _source_files(manager, workflow_id, None)
        if files:
            return files, "template"
    except (WorkflowError, OSError, KeyError):
        pass

    wf_row = manager.catalog.data["workflows"].get(workflow_id) or {}
    draft_dir = manager.catalog._draft(workflow_id)
    if draft_dir.is_dir():
        for folder, rename_default in (("templates", True), ("workbooks", False)):
            subdir = draft_dir / folder
            if not subdir.is_dir():
                continue
            for path in sorted(subdir.iterdir()):
                if (
                    not path.is_file()
                    or path.is_symlink()
                    or ".before_" in path.name
                    or path.suffix.lower() not in OFFICE
                ):
                    continue
                name = (
                    "report" + path.suffix
                    if rename_default and path.stem == "report_template"
                    else path.name
                )
                if name in files:
                    continue
                try:
                    raw = _checked(path.read_bytes())
                    OfficeDocument(name, raw)
                    files[name] = raw
                except (WorkflowError, OSError):
                    continue
        if files:
            return files, "template"

    manifest_dict = wf_row.get("draft_manifest") or {}
    title = str(manifest_dict.get("name") or workflow_id)
    period = str(row.get("period_label") or time.strftime("%Y-%m-%d"))
    sections = [
        str(b.get("title") or "").strip()
        for b in (manifest_dict.get("blocks") or [])
        if isinstance(b, dict) and str(b.get("title") or "").strip()
    ]
    starter = _build_docx_bytes(
        title=title,
        period=period,
        mode="scratch",
        prompt=str(manifest_dict.get("instructions") or "").strip()[:800],
        sections=sections or ["核心结论", "正文分析", "风险提示"],
    )
    return {"report.docx": starter}, "scratch"


def _attach_existing_run(manager, row: dict[str, Any]) -> dict[str, Any]:
    """Attach an existing report run's artifacts (or project template/outline) into Document Studio."""
    existing_editor = row.get("editor")
    if isinstance(existing_editor, dict) and existing_editor.get("versions"):
        return row
    if row.get("status") == "cancelled":
        raise WorkflowError("本期已取消，无法在文档工作室打开", "report_run_cancelled", 409)
    run_id = row["id"]
    run_root = manager.catalog.run_path(run_id)
    versions: dict[str, list[dict[str, Any]]] = {}
    attach_mode = "attached"
    for item in row.get("artifacts", []):
        if not item.get("valid", True):
            continue
        name = str(item.get("name") or "")
        if Path(name).suffix.lower() not in EDITABLE_SUFFIXES:
            continue
        raw = _read_existing_artifact_bytes(manager, row, item)
        if raw is None:
            continue
        try:
            OfficeDocument(name, raw)
        except WorkflowError as exc:
            log.warning(
                "report_editor_attach_skip_invalid",
                run_id=run_id,
                doc_name=name,
                code=exc.code,
            )
            continue
        sha = _digest(raw)
        output_path = run_root / "outputs" / name
        if not output_path.is_file() or _digest(output_path.read_bytes()) != sha:
            _atomic_write(output_path, raw)
        rev_path = run_root / "revisions" / sha
        if not rev_path.is_file():
            _atomic_write(rev_path, raw)
        versions[name] = [
            {
                "sha": sha,
                "origin": "artifact",
                "at": float(item.get("uploaded_at") or row.get("updated_at") or time.time()),
            }
        ]
    if not versions:
        fallback_files, fallback_origin = _fallback_workflow_files(manager, row)
        attach_mode = fallback_origin
        ts = float(row.get("updated_at") or time.time())
        for name, raw in fallback_files.items():
            sha = _digest(raw)
            output_path = run_root / "outputs" / name
            if not output_path.is_file() or _digest(output_path.read_bytes()) != sha:
                _atomic_write(output_path, raw)
            rev_path = run_root / "revisions" / sha
            if not rev_path.is_file():
                _atomic_write(rev_path, raw)
            versions[name] = [{"sha": sha, "origin": fallback_origin, "at": ts}]
    row["editor"] = {
        "source": None,
        "versions": versions,
        "reviews": list((existing_editor or {}).get("reviews") or []),
        "creation": {"mode": attach_mode},
    }
    manager.catalog._save()
    log.info(
        "report_editor_attached_existing_run",
        run_id=run_id,
        mode=attach_mode,
        files=list(versions.keys()),
    )
    return row


def _run(manager, run_id, *, auto_attach: bool = False):
    row = manager.catalog.data["runs"].get(run_id)
    if not row:
        raise WorkflowError("未找到本期编辑稿", "run_not_found", 404)
    if not row.get("editor"):
        if auto_attach:
            return _attach_existing_run(manager, row)
        raise WorkflowError("未找到本期编辑稿", "run_not_found", 404)
    return row


def open_run(run_id: str, request: Request):
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data["runs"].get(run_id)
        if not row:
            raise WorkflowError("未找到该报告期次", "run_not_found", 404)
        _attach_existing_run(manager, row)
        return _summary(manager.runtime.public_run(row))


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


def _has_readable_artifact(manager, row: dict[str, Any]) -> bool:
    if row.get("status") == "cancelled" or row.get("finalization_status") == "invalidated":
        return False
    return bool(row.get("workflow_id") in manager.catalog.data["workflows"])


def _summary(row, *, editable: bool | None = None):
    artifacts = [a["name"] for a in row.get("artifacts", []) if a.get("valid", True)]
    if editable is None:
        editable = bool(
            row.get("editor")
            or any(Path(name).suffix.lower() in EDITABLE_SUFFIXES for name in artifacts)
        )
    return {
        "id": row["id"],
        "workflow": row["workflow_id"],
        "period": row.get("period_label") or "",
        "status": row["status"],
        "updated": row["updated_at"],
        "notes": row.get("review_notes", ""),
        "final": row.get("finalization_status"),
        "editor": row.get("editor"),
        "editable": editable,
        "artifacts": artifacts,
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
                _summary(
                    manager.runtime.public_run(r),
                    editable=_has_readable_artifact(manager, r),
                )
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
        row = _run(manager, run_id, auto_attach=True)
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
        from . import orchestration as _orchestration
        from . import smart_update as _smart_update

        tpl_id = (row["editor"].get("creation") or {}).get("template_id") or (
            row["editor"].get("smart_update") or {}
        ).get("template_id")
        active_rules = _smart_update.active_rules_for_context(
            request,
            workflow_id=row.get("workflow_id"),
            template_id=str(tpl_id) if tpl_id else None,
        )
        orch_summary = _orchestration.orchestration_summary_for_brief(
            Path(manager.catalog.root).parent,
            row.get("workflow_id") or "",
            run_row=row,
        )
        task = dict(body.model_dump(exclude_none=True), task_id=uuid.uuid4().hex, filename=name)
        if active_rules:
            task["style_rules"] = active_rules
        orch_cfg = orch_summary.get("config") or {}
        if (
            orch_cfg.get("updated_at")
            or orch_cfg.get("capability_constraints")
            or orch_summary.get("collaborations")
        ):
            task["orchestration"] = {
                "default_depth": orch_cfg.get("default_depth", "L3"),
                "gap_policy": orch_cfg.get("gap_policy", "fill_gaps_on_demand"),
                "collaboration_mode": orch_cfg.get("collaboration_mode", "lead_decides"),
                "capability_constraints": list(orch_cfg.get("capability_constraints") or []),
                "elevated_depths": dict(orch_summary.get("elevated_depths") or {}),
            }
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
