"""Dual work notes storage, excerpt appending, AI process notes projection, and MD/DOCX export."""

from __future__ import annotations

import copy
import io
import json
import os
import re
import tempfile
import threading
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import escape

from core.observability import get_logger

from .events import HarnessRuntimeError

log = get_logger(__name__)

NOTES_FILENAME = "fingpt_notes.json"
MAX_NOTES_BYTES = 1024 * 1024  # 1 MiB
MAX_USER_NOTES_CHARS = 200_000
MAX_AI_NOTES_COUNT = 30
MAX_AI_NOTE_FILE_BYTES = 128 * 1024

MD_MEDIA_TYPE = "text/markdown; charset=utf-8"
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def empty_user_notes() -> dict[str, Any]:
    return {
        "content": "",
        "inject_to_context": False,
        "updated_at": 0.0,
    }


class SessionNotesStore:
    """Atomic, RLock-protected per-session personal research notes under <session_root>/.control/."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, dict[str, Any]] = {}

    def _path(self, session_root: Path) -> Path:
        return session_root / ".control" / NOTES_FILENAME

    def load(self, sid: str, session_root: Path) -> dict[str, Any]:
        with self._lock:
            cached = self._cache.get(sid)
            if cached is not None:
                return copy.deepcopy(cached)
            path = self._path(session_root)
            if not path.is_file():
                fresh = empty_user_notes()
                self._cache[sid] = copy.deepcopy(fresh)
                return fresh
            try:
                raw = path.read_bytes()
                if len(raw) > MAX_NOTES_BYTES:
                    raise HarnessRuntimeError("研究笔记超出容量限制", "notes_size_limit", 409)
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise TypeError("notes_not_dict")
            except HarnessRuntimeError:
                raise
            except (OSError, ValueError, TypeError) as exc:
                log.warning(
                    "fingpt_notes_unreadable",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                fresh = empty_user_notes()
                self._cache[sid] = copy.deepcopy(fresh)
                return fresh
            normalized = {
                "content": str(parsed.get("content") or "")[:MAX_USER_NOTES_CHARS],
                "inject_to_context": bool(parsed.get("inject_to_context", False)),
                "updated_at": float(parsed.get("updated_at") or 0.0),
            }
            self._cache[sid] = copy.deepcopy(normalized)
            return normalized

    def save(
        self,
        sid: str,
        session_root: Path,
        *,
        content: str | None = None,
        inject_to_context: bool | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            current = self.load(sid, session_root)
            if content is not None:
                if len(content) > MAX_USER_NOTES_CHARS:
                    raise HarnessRuntimeError("研究笔记超过最大长度限制", "notes_size_limit", 422)
                current["content"] = content
            if inject_to_context is not None:
                current["inject_to_context"] = bool(inject_to_context)
            current["updated_at"] = time.time()

            encoded = json.dumps(current, ensure_ascii=False).encode("utf-8")
            if len(encoded) > MAX_NOTES_BYTES:
                raise HarnessRuntimeError("研究笔记超出容量限制", "notes_size_limit", 409)

            control_dir = session_root / ".control"
            control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self._path(session_root)
            fd, tmp_name = tempfile.mkstemp(prefix=".notes-", dir=control_dir)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(tmp_name, 0o600)
                os.replace(tmp_name, target)
                self._cache[sid] = copy.deepcopy(current)
                return copy.deepcopy(current)
            except OSError as exc:
                log.error(
                    "fingpt_notes_save_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError("保存研究笔记失败", "notes_save_failed", 500) from exc
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

    def append_excerpt(
        self,
        sid: str,
        session_root: Path,
        *,
        text: str,
        source_label: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        clean_text = str(text or "").strip()
        if not clean_text:
            raise HarnessRuntimeError("摘录内容不能为空", "empty_excerpt", 422)

        quote_lines = "\n".join(
            f"> {line}" if line.strip() else ">" for line in clean_text.splitlines()
        )
        cite_parts: list[str] = []
        if source_id and str(source_id).strip():
            sid_tag = str(source_id).strip()
            if not sid_tag.startswith("["):
                sid_tag = f"[{sid_tag}]"
            cite_parts.append(sid_tag)
        if source_label and str(source_label).strip():
            cite_parts.append(str(source_label).strip()[:200])
        stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        if cite_parts:
            block = f"{quote_lines}\n>\n> — 出处：{' '.join(cite_parts)} · {stamp}"
        else:
            block = f"{quote_lines}\n>\n> — 摘录时间：{stamp}"

        with self._lock:
            current = self.load(sid, session_root)
            existing = current["content"].rstrip()
            combined = f"{existing}\n\n{block}\n" if existing else f"{block}\n"
            return self.save(sid, session_root, content=combined)


def project_ai_notes(
    ledger: dict[str, Any],
    workspace: Any = None,
    *,
    artifact_files: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Project read-only AI process notes from workspace markdown drafts and turn thinking/research steps."""
    notes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    turns_by_id = {
        t["turn_id"]: t for t in ledger.get("turns", []) if isinstance(t, dict) and t.get("turn_id")
    }
    msg_created_by_turn = {
        m.get("turn_id"): float(m.get("created_at") or 0.0)
        for m in ledger.get("messages", [])
        if isinstance(m, dict) and m.get("role") == "assistant" and m.get("turn_id")
    }

    # 1) Markdown artifacts generated in workspace/artifacts/
    if workspace is not None and (
        artifact_files is not None or callable(getattr(workspace, "list_artifact_files", None))
    ):
        resolved_artifacts = (
            artifact_files if artifact_files is not None else workspace.list_artifact_files()
        )
        for item in resolved_artifacts:
            rel = str(item.get("path") or "")
            if not rel.lower().endswith((".md", ".markdown")):
                continue
            note_id = f"artifact:{rel}"
            if note_id in seen_ids:
                continue
            try:
                target = workspace.resolve_safe_path(rel, must_exist=True)
                raw = target.read_bytes()[:MAX_AI_NOTE_FILE_BYTES]
                body = raw.decode("utf-8", errors="replace").strip()
            except (HarnessRuntimeError, OSError) as exc:
                log.debug(
                    "fingpt_ai_note_file_skipped",
                    rel_path=rel,
                    error_type=type(exc).__name__,
                )
                continue
            if not body:
                continue
            seen_ids.add(note_id)
            notes.append(
                {
                    "id": note_id,
                    "turn_id": "",
                    "title": str(item.get("name") or rel),
                    "content": body,
                    "created_at": float(item.get("modified_at") or 0.0),
                    "harness_name": "工作区草稿",
                }
            )
            if len(notes) >= MAX_AI_NOTES_COUNT:
                return notes

    # 2) Substantive thinking/reasoning steps recorded per turn in the ledger
    for step in ledger.get("steps", []):
        if not isinstance(step, dict):
            continue
        if step.get("kind") != "thinking":
            continue
        body = str(step.get("summary") or "").strip()
        if not body:
            continue
        tid = str(step.get("turn_id") or "")
        step_id = str(step.get("id") or f"thinking-{tid}")
        note_id = f"step:{tid}:{step_id}"
        if note_id in seen_ids:
            continue
        seen_ids.add(note_id)
        tmeta = turns_by_id.get(tid) or {}
        harness_name = str(tmeta.get("harness_name") or tmeta.get("harness_id") or "外置 Harness")
        notes.append(
            {
                "id": note_id,
                "turn_id": tid,
                "title": str(step.get("title") or "研究过程思考"),
                "content": body,
                "created_at": msg_created_by_turn.get(tid, 0.0),
                "harness_name": harness_name,
            }
        )
        if len(notes) >= MAX_AI_NOTES_COUNT:
            break

    return notes


def _safe_export_stem(title: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", str(title or "research_notes")).strip("_")
    return (cleaned[:60] or "research_notes") + "_笔记"


def _build_minimal_docx_stdlib(title: str, lines: list[str]) -> bytes:
    """Pure-stdlib valid OOXML .docx fallback when python-docx is unavailable."""
    paragraphs: list[str] = [
        f'<w:p><w:r><w:rPr><w:b/><w:sz w:val="32"/></w:rPr><w:t>{escape(title)}</w:t></w:r></w:p>'
    ]
    for line in lines:
        paragraphs.append(f'<w:p><w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>')
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(paragraphs)}</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def _build_docx_bytes(title: str, content: str, updated_at: float) -> bytes:
    stamp = (
        datetime.fromtimestamp(updated_at, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
        if updated_at > 0
        else datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    )
    try:
        from docx import Document  # type: ignore[import-untyped]
    except ImportError:
        lines = [f"导出时间：{stamp}", "", *(content.splitlines() or ["（暂无笔记内容）"])]
        return _build_minimal_docx_stdlib(title, lines)

    doc = Document()
    doc.add_heading(title, level=0)
    doc.add_paragraph(f"研究笔记导出 · {stamp}")

    body_lines = content.splitlines()
    if not body_lines:
        doc.add_paragraph("（暂无笔记内容）")
    else:
        for raw_line in body_lines:
            stripped = raw_line.strip()
            if not stripped:
                continue
            heading_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
            if heading_match:
                level = min(4, len(heading_match.group(1)))
                doc.add_heading(heading_match.group(2).strip(), level=level)
            elif stripped.startswith(("- ", "* ", "• ")):
                doc.add_paragraph(stripped[2:].strip(), style="List Bullet")
            elif stripped.startswith("> "):
                p = doc.add_paragraph(stripped[2:].strip())
                p.paragraph_format.left_indent = 360000
            else:
                doc.add_paragraph(stripped)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_user_notes(
    title: str,
    user_notes: dict[str, Any],
    *,
    fmt: Literal["md", "docx"] = "md",
) -> tuple[bytes, str, str]:
    """Export personal research notes as Markdown (.md) or Word (.docx)."""
    clean_title = (title or "研究笔记").strip()[:120] or "研究笔记"
    content = str(user_notes.get("content") or "")
    updated_at = float(user_notes.get("updated_at") or 0.0)
    stem = _safe_export_stem(clean_title)

    if fmt == "md":
        stamp = (
            datetime.fromtimestamp(updated_at, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
            if updated_at > 0
            else datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        )
        md_doc = f"# {clean_title} — 研究笔记\n\n> 导出时间：{stamp}\n\n{content.strip()}\n"
        return md_doc.encode("utf-8"), MD_MEDIA_TYPE, f"{stem}.md"

    if fmt == "docx":
        data = _build_docx_bytes(f"{clean_title} — 研究笔记", content, updated_at)
        return data, DOCX_MEDIA_TYPE, f"{stem}.docx"

    raise HarnessRuntimeError(f"不支持的笔记导出格式：{fmt}", "invalid_export_format", 422)
