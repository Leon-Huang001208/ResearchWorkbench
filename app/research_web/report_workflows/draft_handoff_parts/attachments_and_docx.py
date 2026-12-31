"""Attachment resolution, section normalization, and DOCX/citation rendering for draft handoff."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import re
import uuid
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument

from core.observability import get_logger

from ..models import WorkflowError
from ..office_edits import OfficeDocument
from .schemas import (
    _MAX_HANDOFF_ATTACHMENT_BYTES,
    _MAX_HANDOFF_ATTACHMENTS,
    SOURCE_KIND_LABELS,
    DraftHandoffPayload,
)

log = get_logger(__name__)


def _classify_attachment_kind(filename: str, declared_kind: str = "artifact") -> str:
    lower = filename.lower()
    if lower.endswith(".chart.json"):
        return "chart_json"
    if lower.endswith((".xlsx", ".xls", ".xlsm")):
        return "excel"
    if lower.endswith((".csv", ".tsv")):
        return "csv"
    if lower.endswith((".png", ".svg", ".jpg", ".jpeg")):
        return "image"
    return declared_kind or "artifact"


def _resolve_handoff_attachments(
    manager,
    payload: DraftHandoffPayload,
) -> list[dict[str, Any]]:
    """Resolve explicit & FinGPT workspace (.chart.json / .xlsx) attachments safely."""
    resolved: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    service = getattr(manager, "service", None)
    orch = getattr(service, "fingpt_harness", None) if service is not None else None
    ws = None
    if (
        payload.source_kind in {"fingpt_session", "fingpt"}
        and orch is not None
        and payload.source_run_id
    ):
        try:
            from ...fingpt_harness.workspace import SessionWorkspace

            sdir = orch.store.directory(payload.source_run_id)
            if sdir and Path(sdir).is_dir():
                ws = SessionWorkspace(payload.source_run_id, sdir)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "report_handoff_fingpt_workspace_unavailable",
                source_run_id=payload.source_run_id,
                error_type=type(exc).__name__,
            )

    def _dedupe_name(raw_name: str) -> str:
        base_name = Path(raw_name).name.strip()
        if base_name.lower() == "report.docx":
            base_name = f"attached-{base_name}"
        candidate = base_name
        idx = 2
        while candidate in seen_names:
            if base_name.lower().endswith(".chart.json"):
                stem = base_name[: -len(".chart.json")]
                candidate = f"{stem}-{idx}.chart.json"
            else:
                p = Path(base_name)
                candidate = f"{p.stem}-{idx}{p.suffix}"
            idx += 1
        seen_names.add(candidate)
        return candidate

    def _add_attachment(
        filename: str,
        raw_bytes: bytes,
        *,
        kind: str = "artifact",
        title: str = "",
        source_rel_path: str = "",
    ) -> None:
        if len(resolved) >= _MAX_HANDOFF_ATTACHMENTS:
            return
        if not raw_bytes or len(raw_bytes) > _MAX_HANDOFF_ATTACHMENT_BYTES:
            return
        final_name = _dedupe_name(filename)
        final_kind = _classify_attachment_kind(final_name, kind)
        if final_kind == "chart_json":
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise TypeError("chart spec must be a JSON object")
            except (UnicodeDecodeError, ValueError, TypeError) as exc:
                raise WorkflowError(
                    f"交互图表附件 {final_name} 不是合法的 JSON 规格",
                    "invalid_chart_attachment",
                    422,
                ) from exc
        resolved.append(
            {
                "filename": final_name,
                "kind": final_kind,
                "title": title or final_name,
                "source_rel_path": source_rel_path,
                "size_bytes": len(raw_bytes),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "bytes": raw_bytes,
            }
        )

    for att in payload.attachments:
        raw_bytes = b""
        if att.content_base64:
            try:
                raw_bytes = base64.b64decode(att.content_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise WorkflowError(
                    f"附件 {att.filename} 的 Base64 编码无效",
                    "invalid_attachment_encoding",
                    422,
                ) from exc
        elif att.content_text:
            raw_bytes = att.content_text.encode("utf-8")
        elif att.source_rel_path and ws is not None:
            try:
                target = ws.resolve_safe_path(att.source_rel_path, must_exist=True)
                raw_bytes = target.read_bytes()
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "report_handoff_attachment_read_skipped",
                    source_run_id=payload.source_run_id,
                    rel_path=att.source_rel_path,
                    error_type=type(exc).__name__,
                )
                continue
        if raw_bytes:
            _add_attachment(
                att.filename,
                raw_bytes,
                kind=att.kind,
                title=att.title,
                source_rel_path=att.source_rel_path,
            )

    if payload.auto_attach_session_artifacts and ws is not None:
        existing_rel = {item["source_rel_path"] for item in resolved if item.get("source_rel_path")}
        try:
            ws_files = ws.list_files()
        except Exception:  # noqa: BLE001
            ws_files = []
        for file_item in ws_files:
            if len(resolved) >= _MAX_HANDOFF_ATTACHMENTS:
                break
            rel = str(file_item.get("path") or "")
            name = str(file_item.get("name") or "")
            lower = name.lower()
            if not rel or rel in existing_rel:
                continue
            if not lower.endswith((".chart.json", ".xlsx")):
                continue
            try:
                target = ws.resolve_safe_path(rel, must_exist=True)
                raw_bytes = target.read_bytes()
            except Exception as exc:  # noqa: BLE001
                log.debug(
                    "report_handoff_auto_attachment_skipped",
                    source_run_id=payload.source_run_id,
                    rel_path=rel,
                    error_type=type(exc).__name__,
                )
                continue
            _add_attachment(
                name,
                raw_bytes,
                kind="chart_json" if lower.endswith(".chart.json") else "excel",
                title=str(file_item.get("title") or name),
                source_rel_path=rel,
            )

    return resolved


def _normalize_sections(payload: DraftHandoffPayload) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    if payload.sections:
        for idx, sec in enumerate(payload.sections):
            normalized.append(
                {
                    "id": sec.id or f"sec_{idx + 1}",
                    "heading": sec.heading,
                    "text": sec.effective_text or f"围绕「{sec.heading}」补充分析与结论。",
                    "citations": [c.model_dump(mode="json") for c in sec.citations],
                }
            )
    elif payload.markdown.strip():
        # Split markdown by top-level headings when sections are not pre-structured
        current_heading = "核心结论与策略摘要"
        current_lines: list[str] = []
        idx = 0
        for raw_line in payload.markdown.splitlines():
            heading_match = re.match(r"^(#{1,4})\s+(.+)$", raw_line.strip())
            if heading_match:
                if current_lines:
                    idx += 1
                    normalized.append(
                        {
                            "id": f"sec_{idx}",
                            "heading": current_heading,
                            "text": "\n".join(current_lines).strip(),
                            "citations": [],
                        }
                    )
                    current_lines = []
                current_heading = heading_match.group(2).strip()
            else:
                current_lines.append(raw_line)
        if current_lines or not normalized:
            idx += 1
            normalized.append(
                {
                    "id": f"sec_{idx}",
                    "heading": current_heading,
                    "text": "\n".join(current_lines).strip() or payload.summary.strip(),
                    "citations": [],
                }
            )
    else:
        normalized.append(
            {
                "id": "sec_1",
                "heading": "核心结论",
                "text": payload.summary.strip(),
                "citations": [],
            }
        )
    return normalized


def _build_handoff_docx_and_citations(
    payload: DraftHandoffPayload,
    *,
    title: str,
    period: str,
    sections: list[dict[str, Any]],
) -> tuple[bytes, list[dict[str, Any]]]:
    document = DocxDocument()
    document.add_heading(title, level=1)

    source_label = SOURCE_KIND_LABELS.get(payload.source_kind, payload.source_kind)
    meta_parts = [
        f"报告期：{period}",
        f"来源：{source_label}（{payload.source_run_id}）",
    ]
    if payload.source_version:
        meta_parts.append(f"来源版本：{payload.source_version}")
    if payload.data_as_of:
        meta_parts.append(f"数据截止：{payload.data_as_of}")
    if payload.universe_version:
        meta_parts.append(f"观察池版本：{payload.universe_version}")
    document.add_paragraph(" ｜ ".join(meta_parts))

    if payload.summary.strip():
        document.add_heading("执行摘要", level=2)
        document.add_paragraph(payload.summary.strip())

    # Track paragraph text per section to map object_ids deterministically after render
    section_para_texts: list[tuple[dict[str, Any], list[str]]] = []
    for sec in sections:
        document.add_heading(sec["heading"], level=2)
        para_lines = [line.strip() for line in sec["text"].splitlines() if line.strip()]
        if not para_lines:
            para_lines = [f"围绕「{sec['heading']}」展开分析。"]
        for line in para_lines:
            document.add_paragraph(line)
        section_para_texts.append((sec, para_lines))

    buffer = io.BytesIO()
    document.save(buffer)
    raw_docx = buffer.getvalue()
    parsed = OfficeDocument("report.docx", raw_docx)

    # Map structured citations to real OfficeDocument object_ids, skipping title/meta/summary header paragraphs
    header_para_count = 2 + (2 if payload.summary.strip() else 0)
    citations: list[dict[str, Any]] = []
    text_items = [
        (oid, str(item.get("value") or "").strip())
        for oid, item in parsed.items.items()
        if item.get("kind") == "text"
    ]
    used_cursor = min(header_para_count, len(text_items))
    for sec, para_lines in section_para_texts:
        matched_oid = ""
        first_para = para_lines[0] if para_lines else ""
        for idx in range(used_cursor, len(text_items)):
            oid, val = text_items[idx]
            if first_para and val == first_para:
                matched_oid = oid
                used_cursor = idx + 1
                break
        for cit in sec.get("citations") or []:
            citations.append(
                {
                    "citation_id": f"cit_{uuid.uuid4().hex[:10]}",
                    "filename": "report.docx",
                    "object_id": matched_oid,
                    "target_kind": cit.get("target_kind")
                    or ("paragraph" if matched_oid else "report_level"),
                    "section_label": sec["heading"],
                    "source_kind": cit.get("source_kind") or payload.source_kind,
                    "source_id": cit.get("source_id") or payload.source_run_id,
                    "source_version": cit.get("source_version") or payload.source_version,
                    "source_label": cit.get("source_label")
                    or payload.source_title
                    or sec["heading"],
                    "metric_key": cit.get("metric_key") or "",
                    "captured_value": cit.get("captured_value") or "",
                    "captured_unit": cit.get("captured_unit") or "",
                    "captured_at": cit.get("captured_at") or payload.data_as_of,
                    "status": "active",
                }
            )

    for top_cit in payload.citations:
        citations.append(
            {
                "citation_id": f"cit_{uuid.uuid4().hex[:10]}",
                "filename": "report.docx",
                "object_id": "",
                "target_kind": "report_level",
                "section_label": "整份报告",
                "source_kind": top_cit.source_kind,
                "source_id": top_cit.source_id,
                "source_version": top_cit.source_version or payload.source_version,
                "source_label": top_cit.source_label or payload.source_title,
                "metric_key": top_cit.metric_key,
                "captured_value": top_cit.captured_value,
                "captured_unit": top_cit.captured_unit,
                "captured_at": top_cit.captured_at or payload.data_as_of,
                "status": "active",
            }
        )

    return raw_docx, citations
