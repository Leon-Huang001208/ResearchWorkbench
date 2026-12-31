"""Local Skills, Knowledge Base, and Report Library tool handlers for /mcp/harness."""

from __future__ import annotations

import hashlib
import io
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from ...store import StoreError
from ..events import HarnessRuntimeError
from ..library_picker import FinGPTLibraryPicker
from .constants import (
    _CONTROL_CHAR_RE,
    _SKILL_ID_RE,
    MCPToolError,
    validate_skill_asset_path,
)


def _decode_skill_file_bytes(entry: dict[str, Any]) -> bytes | None:
    if isinstance(entry.get("content"), str):
        return entry["content"].encode("utf-8")
    if isinstance(entry.get("base64"), str):
        from ...capabilities.packages import decode_file

        try:
            return decode_file(entry)
        except (ValueError, OSError):
            return None
    return None


def _collect_skill_companion_files(
    capabilities: Any,
    skill_id: str,
    item: dict[str, Any],
) -> list[dict[str, Any]]:
    """Collect all non-SKILL.md companion files from a skill's published version (or draft fallback)."""
    raw_files: list[Any] = []
    if callable(getattr(capabilities, "row", None)):
        try:
            row = capabilities.row(skill_id)
            if isinstance(row, dict):
                ver = row.get("version")
                raw_versions = row.get("versions")
                versions: dict[str, Any] = raw_versions if isinstance(raw_versions, dict) else {}
                ver_rec = versions.get(str(ver)) if ver else None
                if isinstance(ver_rec, dict) and isinstance(ver_rec.get("files"), list):
                    raw_files = list(ver_rec["files"])
                elif isinstance(row.get("draft"), dict) and isinstance(
                    row["draft"].get("files"), list
                ):
                    raw_files = list(row["draft"]["files"])
        except (StoreError, KeyError, AttributeError, ValueError):
            raw_files = []
    if not raw_files:
        cur = item.get("current_version")
        if isinstance(cur, dict) and isinstance(cur.get("files"), list):
            raw_files = list(cur["files"])
        elif isinstance(item.get("draft"), dict) and isinstance(item["draft"].get("files"), list):
            raw_files = list(item["draft"]["files"])

    collected: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for entry in raw_files:
        if not isinstance(entry, dict):
            continue
        raw_path = str(entry.get("path") or "").strip().lstrip("./")
        if not raw_path or raw_path.lower() == "skill.md" or raw_path in seen_paths:
            continue
        raw_bytes = _decode_skill_file_bytes(entry)
        size = len(raw_bytes) if raw_bytes is not None else int(entry.get("size") or 0)
        seen_paths.add(raw_path)
        collected.append({"path": raw_path, "size": size, "raw_bytes": raw_bytes})
    return collected


def _list_local_skills(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    capabilities = getattr(research, "capabilities", None)
    if capabilities is None:
        return {"total": 0, "skills": []}

    raw_items: list[Any] = []
    if (
        callable(getattr(capabilities, "assert_consistent", None))
        and callable(getattr(capabilities, "row", None))
        and getattr(research, "plugins", None) is not None
        and getattr(research, "datahub", None) is not None
    ):
        from ...capabilities.discovery import published_skills

        try:
            listed = published_skills(research)
            raw_items = listed.get("items") if isinstance(listed, dict) else []
        except (StoreError, AttributeError, ValueError):
            raw_items = []
    if not raw_items and callable(getattr(capabilities, "list", None)):
        listed = capabilities.list(kind="skill")
        raw_items = listed.get("items") if isinstance(listed, dict) else []

    q_low = str(arguments.get("query") or "").strip().lower()
    group_low = str(arguments.get("institute_group") or "").strip().lower()
    skills: list[dict[str, Any]] = []
    for item in raw_items or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        if item.get("enabled") is False:
            continue
        if item.get("catalog_visibility") == "internal":
            continue
        grp = str(item.get("institute_group") or "")
        if group_low and grp.lower() != group_low:
            continue
        hay = f"{item.get('id', '')} {item.get('name', '')} {item.get('description', '')}".lower()
        if q_low and q_low not in hay:
            continue
        sid = str(item["id"])
        sname = str(item.get("name") or sid)
        skills.append(
            {
                "id": sid,
                "skill_id": sid,
                "name": sname,
                "skill_name": sname,
                "description": str(item.get("description") or ""),
                "institute_group": grp,
                "version": item.get("version"),
            }
        )
    return {"total": len(skills), "skills": skills}


def _resolve_local_skill_item(research: Any, skill_id: str) -> dict[str, Any]:
    capabilities = getattr(research, "capabilities", None)
    if capabilities is None:
        raise StoreError("技能目录未就绪", "skill_not_found", 404)
    if (
        callable(getattr(capabilities, "assert_consistent", None))
        and callable(getattr(capabilities, "row", None))
        and getattr(research, "plugins", None) is not None
        and getattr(research, "datahub", None) is not None
    ):
        from ...capabilities.discovery import published_skills

        try:
            return published_skills(research, skill_id, include_references=False)
        except StoreError:
            raise
        except (AttributeError, ValueError):
            pass
    if not callable(getattr(capabilities, "detail", None)):
        raise StoreError("技能目录未就绪", "skill_not_found", 404)
    item = capabilities.detail(skill_id)
    if not isinstance(item, dict) or item.get("enabled") is False:
        raise StoreError("技能不存在或已停用", "skill_not_found", 404)
    if item.get("catalog_visibility") == "internal":
        raise StoreError("技能未公开", "skill_not_found", 404)
    return item


def _get_local_skill_guide(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    skill_id = str(arguments.get("skill_id") or "").strip()
    if not skill_id or not _SKILL_ID_RE.fullmatch(skill_id):
        raise MCPToolError("skill_id 格式无效", "invalid_skill_id", 422)
    include_references = bool(arguments.get("include_references", False))
    item = _resolve_local_skill_item(research, skill_id)
    raw_current_ver = item.get("current_version")
    current_ver: dict[str, Any] = raw_current_ver if isinstance(raw_current_ver, dict) else {}
    raw_draft_ver = item.get("draft")
    draft_ver: dict[str, Any] = raw_draft_ver if isinstance(raw_draft_ver, dict) else {}
    instructions = str(current_ver.get("instructions") or draft_ver.get("instructions") or "")
    companion_files = _collect_skill_companion_files(
        getattr(research, "capabilities", None),
        skill_id,
        item,
    )
    references: list[dict[str, Any]] = []
    assets: list[dict[str, Any]] = []
    for fobj in companion_files:
        fpath = fobj["path"]
        fsize = fobj["size"]
        assets.append({"path": fpath, "size": fsize})
        if fpath.startswith("references/"):
            ref_entry: dict[str, Any] = {"path": fpath, "size": fsize}
            if include_references and isinstance(fobj["raw_bytes"], bytes):
                try:
                    ref_entry["content"] = fobj["raw_bytes"].decode("utf-8")
                except UnicodeDecodeError:
                    ref_entry["binary"] = True
            references.append(ref_entry)

    skill_name = str(item.get("name") or skill_id)
    return {
        "id": skill_id,
        "skill_id": skill_id,
        "name": skill_name,
        "skill_name": skill_name,
        "version": item.get("version"),
        "description": str(item.get("description") or ""),
        "instructions": instructions,
        "references": references,
        "assets": assets,
    }


def _read_local_skill_asset(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    skill_id = str(arguments.get("skill_id") or "").strip()
    if not skill_id or not _SKILL_ID_RE.fullmatch(skill_id):
        raise MCPToolError("skill_id 格式无效", "invalid_skill_id", 422)
    asset_path = validate_skill_asset_path(arguments.get("asset_path"))
    raw_max = arguments.get("max_chars", 24000)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int):
        raise MCPToolError("max_chars 必须是整数", "invalid_max_chars", 422)
    max_chars = max(256, min(64000, raw_max))

    item = _resolve_local_skill_item(research, skill_id)
    companion_files = _collect_skill_companion_files(
        getattr(research, "capabilities", None),
        skill_id,
        item,
    )
    matched = next((fobj for fobj in companion_files if fobj["path"] == asset_path), None)
    if matched is None:
        raise MCPToolError(
            f"技能 `{skill_id}` 不存在配套文件 `{asset_path}`，请先调用 get_skill_guide 查看 assets 列表。",
            "skill_asset_not_found",
            404,
            details={"skill_id": skill_id, "asset_path": asset_path},
        )
    raw_bytes = matched.get("raw_bytes")
    if not isinstance(raw_bytes, bytes):
        raise MCPToolError("技能配套文件无法解码", "skill_asset_unreadable", 422)
    try:
        full_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MCPToolError(
            f"技能配套文件 `{asset_path}` 为二进制文件（{len(raw_bytes)} 字节），不支持文本直读。",
            "skill_asset_binary",
            422,
        ) from exc
    truncated = len(full_text) > max_chars
    skill_name = str(item.get("name") or skill_id)
    return {
        "skill_id": skill_id,
        "skill_name": skill_name,
        "asset_path": asset_path,
        "size": len(raw_bytes),
        "total_chars": len(full_text),
        "truncated": truncated,
        "content": full_text[:max_chars],
    }


def _extract_bounded_text_from_bytes(
    raw: bytes,
    filename: str,
    max_chars: int,
) -> tuple[str, bool]:
    """Decode bounded UTF-8 text from document bytes (supporting .docx XML cleanly)."""
    bounded = max(256, min(64000, int(max_chars)))
    ext = Path(filename).suffix.lower()
    text = ""
    if ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paragraphs: list[str] = []
            for p_elem in root.iter():
                if p_elem.tag.endswith("}p") or p_elem.tag == "p":
                    runs = [
                        t.text
                        for t in p_elem.iter()
                        if (t.tag.endswith("}t") or t.tag == "t") and t.text
                    ]
                    if runs:
                        paragraphs.append("".join(runs))
            text = "\n".join(paragraphs).strip()
        except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError):
            text = ""
    elif ext == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw))
            pages = [(page.extract_text() or "").strip() for page in reader.pages[:40]]
            text = "\n\n".join(p for p in pages if p).strip()
        except Exception:  # noqa: BLE001 - optional PDF parser fallback
            text = ""
        if not text:
            text = (
                f"[PDF 二进制文档 `{filename}`，共 {len(raw)} 字节；"
                "未能直接抽取纯文本，建议在工作台下载或引用后查看。]"
            )
    if not text:
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = raw.decode("utf-8", errors="replace")
        # Guard against returning garbled binary content (e.g. xlsx/pptx/images)
        sample = decoded[:2048]
        non_printable = sum(
            1 for ch in sample if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\n\r\t")
        )
        if sample and (non_printable / len(sample)) > 0.15:
            text = (
                f"[二进制文档 `{filename}`，共 {len(raw)} 字节；"
                "不支持直接纯文本展开，请参考其摘要元数据或在工作台查看原文。]"
            )
        else:
            text = decoded.replace("\x00", "")
    truncated = len(text) > bounded
    return text[:bounded], truncated


def _knowledge_is_configured(research: Any) -> bool:
    knowledge = getattr(research, "knowledge", None)
    if knowledge is None:
        return False
    store = getattr(knowledge, "store", None)
    if store is not None and callable(getattr(store, "binding", None)):
        try:
            if store.binding():
                return True
        except (StoreError, OSError, ValueError):
            pass
    return callable(getattr(knowledge, "_authorized", None))


async def _search_local_knowledge(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    query = str(arguments.get("query") or "").strip()
    raw_lim = arguments.get("limit", 10)
    if isinstance(raw_lim, bool) or not isinstance(raw_lim, int):
        raise MCPToolError("limit 必须是整数", "invalid_limit", 422)
    lim = max(1, min(50, raw_lim))

    knowledge = getattr(research, "knowledge", None)
    if knowledge is None:
        return {
            "available": False,
            "status": "unconfigured",
            "message": "知识库服务未配置（WeKnora/本地同步未启用），请改用 DataHub、内部研报库或联网搜索。",
            "total": 0,
            "items": [],
        }

    picker = FinGPTLibraryPicker(research_service=research)
    result = await picker.search_knowledge(query, limit=lim)
    items = [x for x in (result.get("items") or []) if isinstance(x, dict)]
    if not items:
        store = getattr(knowledge, "store", None)
        binding = None
        if store is not None and callable(getattr(store, "binding", None)):
            try:
                binding = store.binding()
            except (StoreError, OSError, ValueError):
                binding = None
        if binding is None and not _knowledge_is_configured(research):
            return {
                "available": False,
                "status": "unconfigured",
                "message": "知识库当前未绑定或不可用，请改用 DataHub、内部研报库或联网搜索。",
                "total": 0,
                "items": [],
            }
        # Distinguish unbound knowledge store (binding is None) from empty query hits
        if store is not None and callable(getattr(store, "binding", None)) and not binding:
            return {
                "available": False,
                "status": "unconfigured",
                "message": "知识库当前未绑定（WeKnora 未配置），请改用 DataHub、内部研报库或联网搜索。",
                "total": 0,
                "items": [],
            }
    return {
        "available": True,
        "status": "ok",
        "total": len(items),
        "items": items,
    }


async def _read_local_knowledge_doc(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    doc_id = str(arguments.get("doc_id") or "").strip()
    if not doc_id or _CONTROL_CHAR_RE.search(doc_id):
        raise MCPToolError("doc_id 不能为空或包含控制字符", "invalid_doc_id", 422)
    version = arguments.get("version")
    raw_max = arguments.get("max_chars", 16000)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int):
        raise MCPToolError("max_chars 必须是整数", "invalid_max_chars", 422)
    max_chars = max(256, min(64000, raw_max))

    if getattr(research, "knowledge", None) is None:
        return {
            "available": False,
            "status": "unconfigured",
            "doc_id": doc_id,
            "message": "知识库服务未配置，无法读取文档。",
            "content": "",
        }

    picker = FinGPTLibraryPicker(research_service=research)
    try:
        raw, desired_name, doc_title, resolved_version = await picker._read_knowledge_source(
            source_id=doc_id,
            version=str(version).strip() if isinstance(version, str) and version.strip() else None,
        )
    except HarnessRuntimeError as exc:
        if exc.code == "knowledge_access_denied":
            return {
                "available": False,
                "status": "unconfigured",
                "doc_id": doc_id,
                "message": str(exc),
                "content": "",
            }
        raise MCPToolError(str(exc), exc.code, exc.status) from exc

    content, truncated = _extract_bounded_text_from_bytes(raw, desired_name, max_chars)
    return {
        "available": True,
        "status": "ok",
        "doc_id": doc_id,
        "title": doc_title,
        "filename": desired_name,
        "version": resolved_version,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "total_chars": len(content),
        "truncated": truncated,
        "content": content,
    }


def _search_local_report_library(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    query = str(arguments.get("query") or "").strip()
    raw_lim = arguments.get("limit", 10)
    if isinstance(raw_lim, bool) or not isinstance(raw_lim, int):
        raise MCPToolError("limit 必须是整数", "invalid_limit", 422)
    lim = max(1, min(50, raw_lim))

    picker = FinGPTLibraryPicker(research_service=research)
    result = picker.search_reports(query, limit=lim)
    items = [x for x in (result.get("items") or []) if isinstance(x, dict)]
    return {
        "available": True,
        "status": "ok",
        "total": len(items),
        "items": items,
    }


def _read_local_report_artifact(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    run_id = str(arguments.get("run_id") or "").strip()
    if not run_id or _CONTROL_CHAR_RE.search(run_id) or "/" in run_id or "\\" in run_id:
        raise MCPToolError("run_id 格式无效", "invalid_run_id", 422)
    filename = arguments.get("filename")
    clean_file = ""
    if filename is not None:
        if not isinstance(filename, str):
            raise MCPToolError("filename 必须是字符串", "invalid_filename", 422)
        clean_file = filename.strip()
        if clean_file and (
            ".." in clean_file
            or "/" in clean_file
            or "\\" in clean_file
            or _CONTROL_CHAR_RE.search(clean_file)
        ):
            raise MCPToolError("filename 包含非法路径字符", "invalid_filename", 422)
    raw_max = arguments.get("max_chars", 16000)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int):
        raise MCPToolError("max_chars 必须是整数", "invalid_max_chars", 422)
    max_chars = max(256, min(64000, raw_max))

    picker = FinGPTLibraryPicker(research_service=research)
    source_id = f"{run_id}::{clean_file}" if clean_file else run_id
    try:
        raw, desired_name, resolved_title, resolved_version = picker._read_report_source(
            source_id=source_id,
        )
    except HarnessRuntimeError as exc:
        raise MCPToolError(str(exc), exc.code, exc.status) from exc

    content, truncated = _extract_bounded_text_from_bytes(raw, desired_name, max_chars)
    return {
        "available": True,
        "status": "ok",
        "run_id": run_id,
        "title": resolved_title,
        "filename": desired_name,
        "version": resolved_version,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "total_chars": len(content),
        "truncated": truncated,
        "content": content,
    }
