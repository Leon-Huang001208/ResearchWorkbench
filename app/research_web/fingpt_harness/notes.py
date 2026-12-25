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


_TODO_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_TODO_ITEM_RE = re.compile(r"^(\s*)[-*+]\s+\[([ xX])\]\s+(.+?)\s*$")
_FIRST_H1_RE = re.compile(r"^#{1,2}\s+(.+?)\s*$", re.MULTILINE)
_TOKEN_SPLIT_RE = re.compile(r"[^\w\u4e00-\u9fff]+")
_SUB_NUMBER_RE = re.compile(r"^(\d+\.\d+)(?:[.、)）\s:：-]+|\s+)(.+)$")
_TOP_NUMBER_RE = re.compile(r"^(\d+)(?:[.、)）:：-]\s*|\s+)(.+)$")


def _split_top_number(text: str) -> tuple[str | None, str]:
    clean = str(text or "").strip()
    m = _TOP_NUMBER_RE.match(clean)
    if m and m.group(2).strip():
        return m.group(1), m.group(2).strip()
    return None, clean


def _split_sub_number(text: str) -> tuple[str | None, str]:
    clean = str(text or "").strip()
    m = _SUB_NUMBER_RE.match(clean)
    if m and m.group(2).strip():
        return m.group(1), m.group(2).strip()
    return None, clean


def _finalize_todo_tree(raw_topics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tree: list[dict[str, Any]] = []
    for t_idx, raw in enumerate(raw_topics, start=1):
        number = str(raw.get("number") or t_idx).strip() or str(t_idx)
        title = str(raw.get("title") or f"专题 {number}").strip()[:200]
        raw_children = raw.get("children") or []
        children: list[dict[str, Any]] = []
        for c_idx, child in enumerate(raw_children, start=1):
            c_num = str(child.get("number") or f"{number}.{c_idx}").strip()
            c_slug = re.sub(r"[^0-9A-Za-z]+", "-", c_num).strip("-") or f"{t_idx}-{c_idx}"
            children.append(
                {
                    "id": f"topic-{c_slug}",
                    "number": c_num,
                    "title": str(child.get("title") or "").strip()[:300],
                    "done": bool(child.get("done", False)),
                    "note_path": child.get("note_path"),
                }
            )
        if children:
            total_count = len(children)
            completed_count = sum(1 for c in children if c["done"])
            done = completed_count == total_count
        else:
            total_count = 1
            done = bool(raw.get("done", False))
            completed_count = 1 if done else 0
        t_slug = re.sub(r"[^0-9A-Za-z]+", "-", number).strip("-") or str(t_idx)
        tree.append(
            {
                "id": f"topic-{t_slug}",
                "number": number,
                "title": title,
                "done": done,
                "completed_count": completed_count,
                "total_count": total_count,
                "children": children,
            }
        )
    return tree


def parse_todo_tree(content: str) -> list[dict[str, Any]]:
    """Parse 2-level hierarchical todo.md (Level-1 topics x Level-2 sub-questions) with parent rollup."""
    entries: list[dict[str, Any]] = []
    current_section_heading: str | None = None

    for raw_line in str(content or "").splitlines():
        heading_match = _TODO_HEADING_RE.match(raw_line.strip())
        if heading_match:
            h_level = len(heading_match.group(1))
            h_text = heading_match.group(2).strip(" #*")
            if h_text and h_level >= 2:
                current_section_heading = h_text[:120]
            continue
        item_match = _TODO_ITEM_RE.match(raw_line)
        if not item_match:
            continue
        indent = len(item_match.group(1).replace("\t", "  "))
        checked = item_match.group(2).lower() == "x"
        text = item_match.group(3).strip()[:300]
        if not text:
            continue
        entries.append(
            {
                "indent": indent,
                "checked": checked,
                "text": text,
                "heading": current_section_heading,
            }
        )
        if len(entries) >= 200:
            break

    if not entries:
        return []

    min_indent = min(e["indent"] for e in entries)
    has_indented = any(e["indent"] > min_indent for e in entries)
    has_sub_numbers = any(_split_sub_number(e["text"])[0] is not None for e in entries)

    raw_topics: list[dict[str, Any]] = []

    if has_indented or has_sub_numbers:
        current_topic: dict[str, Any] | None = None
        topic_by_num: dict[str, dict[str, Any]] = {}
        heading_topic_map: dict[str, dict[str, Any]] = {}

        for entry in entries:
            sub_num, sub_title = _split_sub_number(entry["text"])
            is_child = entry["indent"] > min_indent or sub_num is not None
            if not is_child:
                top_num, top_title = _split_top_number(entry["text"])
                resolved_num = top_num or str(len(raw_topics) + 1)
                current_topic = {
                    "number": resolved_num,
                    "title": top_title,
                    "done": entry["checked"],
                    "children": [],
                }
                raw_topics.append(current_topic)
                topic_by_num[resolved_num] = current_topic
                continue

            # Child entry: attach to explicit parent prefix, current_topic, or heading topic
            parent: dict[str, Any] | None = None
            if sub_num:
                parent_prefix = sub_num.split(".", 1)[0]
                parent = topic_by_num.get(parent_prefix)
            if parent is None:
                parent = current_topic
            if parent is None and entry["heading"]:
                h_key = entry["heading"]
                parent = heading_topic_map.get(h_key)
                if parent is None:
                    h_num, h_title = _split_top_number(h_key)
                    resolved_num = (
                        h_num
                        or (sub_num.split(".", 1)[0] if sub_num else None)
                        or str(len(raw_topics) + 1)
                    )
                    parent = {
                        "number": resolved_num,
                        "title": h_title,
                        "done": False,
                        "children": [],
                    }
                    raw_topics.append(parent)
                    topic_by_num[resolved_num] = parent
                    heading_topic_map[h_key] = parent
            if parent is None:
                resolved_num = str(len(raw_topics) + 1)
                parent = {
                    "number": resolved_num,
                    "title": "研究任务",
                    "done": False,
                    "children": [],
                }
                raw_topics.append(parent)
                topic_by_num[resolved_num] = parent

            child_num = sub_num or f"{parent['number']}.{len(parent['children']) + 1}"
            child_title = sub_title if sub_num else entry["text"]
            parent["children"].append(
                {
                    "number": child_num,
                    "title": child_title,
                    "done": entry["checked"],
                    "note_path": None,
                }
            )
    else:
        # Flat checkboxes: group by `##` section headings if present, else standalone Level-1 topics
        has_headings = any(e["heading"] for e in entries)
        if has_headings:
            heading_topics: dict[str, dict[str, Any]] = {}
            for entry in entries:
                h_key = entry["heading"]
                if h_key:
                    topic = heading_topics.get(h_key)
                    if topic is None:
                        h_num, h_title = _split_top_number(h_key)
                        resolved_num = h_num or str(len(raw_topics) + 1)
                        topic = {
                            "number": resolved_num,
                            "title": h_title,
                            "done": False,
                            "children": [],
                        }
                        raw_topics.append(topic)
                        heading_topics[h_key] = topic
                    child_num = f"{topic['number']}.{len(topic['children']) + 1}"
                    topic["children"].append(
                        {
                            "number": child_num,
                            "title": entry["text"],
                            "done": entry["checked"],
                            "note_path": None,
                        }
                    )
                else:
                    top_num, top_title = _split_top_number(entry["text"])
                    resolved_num = top_num or str(len(raw_topics) + 1)
                    raw_topics.append(
                        {
                            "number": resolved_num,
                            "title": top_title,
                            "done": entry["checked"],
                            "children": [],
                        }
                    )
        else:
            for entry in entries:
                top_num, top_title = _split_top_number(entry["text"])
                resolved_num = top_num or str(len(raw_topics) + 1)
                raw_topics.append(
                    {
                        "number": resolved_num,
                        "title": top_title,
                        "done": entry["checked"],
                        "children": [],
                    }
                )

    return _finalize_todo_tree(raw_topics)


def _match_number_in_filename(number: str, rel_path: str) -> bool:
    if not number or not rel_path:
        return False
    stem = Path(rel_path).stem
    parts = number.split(".")
    if len(parts) == 2:
        pat = rf"(?<!\d){re.escape(parts[0])}[._-]{re.escape(parts[1])}(?!\d)"
        return bool(re.search(pat, stem))
    pat = rf"(?:^|[^0-9]){re.escape(number)}(?:[._-]|$)"
    return bool(re.search(pat, stem))


def attach_notes_to_todo_tree(
    todo_tree: list[dict[str, Any]],
    workspace: Any = None,
    *,
    artifact_files: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Link workspace markdown process notes to matching Level-2 sub-questions (`note_path`)."""
    if not todo_tree:
        return []
    tree = copy.deepcopy(todo_tree)
    resolved_artifacts: list[dict[str, Any]] = []
    if artifact_files is not None:
        resolved_artifacts = [f for f in artifact_files if isinstance(f, dict)]
    elif workspace is not None and callable(getattr(workspace, "list_artifact_files", None)):
        resolved_artifacts = workspace.list_artifact_files()

    md_candidates: list[tuple[str, str, set[str]]] = []
    for item in resolved_artifacts:
        rel = str(item.get("path") or "")
        name = str(item.get("name") or Path(rel).name)
        if not rel.lower().endswith((".md", ".markdown")) or name.lower() == "todo.md":
            continue
        title = _extract_markdown_title(workspace, rel, name) if workspace is not None else name
        kw = _note_keywords(f"{Path(name).stem} {title}")
        md_candidates.append((rel, title, kw))

    if not md_candidates:
        return tree

    used_paths: set[str] = set()
    # Pass 1: exact sub-question number match in filename (e.g. 1.1_market.md)
    for topic in tree:
        for child in topic.get("children") or []:
            c_num = str(child.get("number") or "")
            for rel, _, _ in md_candidates:
                if rel in used_paths:
                    continue
                if _match_number_in_filename(c_num, rel):
                    child["note_path"] = rel
                    used_paths.add(rel)
                    break

    # Pass 2: keyword overlap fallback for remaining children without note_path
    for topic in tree:
        for child in topic.get("children") or []:
            if child.get("note_path"):
                continue
            c_kw = _note_keywords(str(child.get("title") or ""))
            if not c_kw:
                continue
            best_rel: str | None = None
            best_score = 0
            for rel, _, f_kw in md_candidates:
                if rel in used_paths:
                    continue
                overlap = len(c_kw & f_kw)
                if overlap > best_score:
                    best_score = overlap
                    best_rel = rel
            if best_rel is not None and best_score >= 2:
                child["note_path"] = best_rel
                used_paths.add(best_rel)

    return tree


def parse_todo_markdown(
    content: str,
    *,
    path: str = "artifacts/todo.md",
    workspace: Any = None,
    artifact_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Parse Markdown checkbox tasks from todo.md into backward-compatible todo_progress + 2-level tree."""
    current_group = "研究任务"
    items: list[dict[str, Any]] = []
    for raw_line in str(content or "").splitlines():
        heading_match = _TODO_HEADING_RE.match(raw_line.strip())
        if heading_match:
            heading_text = heading_match.group(2).strip(" #*")
            if heading_text:
                current_group = heading_text[:120]
            continue
        item_match = _TODO_ITEM_RE.match(raw_line)
        if not item_match:
            continue
        indent = len(item_match.group(1).replace("\t", "  "))
        level = min(3, indent // 2)
        checked = item_match.group(2).lower() == "x"
        text = item_match.group(3).strip()[:300]
        if not text:
            continue
        items.append(
            {
                "id": f"todo-{len(items) + 1}",
                "text": text,
                "checked": checked,
                "level": level,
                "group": current_group,
            }
        )
        if len(items) >= 200:
            break

    tree = parse_todo_tree(content)
    if tree and (workspace is not None or artifact_files is not None):
        tree = attach_notes_to_todo_tree(tree, workspace, artifact_files=artifact_files)

    # Keep todo_progress.{path,total,completed,items} strictly backward-compatible with V2-M2.
    total = len(items)
    completed = sum(1 for item in items if item["checked"])

    return {
        "path": path,
        "total": total,
        "completed": completed,
        "items": items,
        "tree": tree,
    }


def parse_workspace_todo(
    workspace: Any,
    *,
    all_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Locate artifacts/todo.md (or root todo.md) in the session workspace and parse checklist progress."""
    if workspace is None:
        return None
    candidates: list[str] = []
    artifact_files: list[dict[str, Any]] | None = None
    if all_files is not None:
        by_lower = {
            str(f.get("path") or "").lower(): str(f.get("path") or "")
            for f in all_files
            if isinstance(f, dict) and f.get("path")
        }
        for preferred in ("artifacts/todo.md", "todo.md"):
            if preferred in by_lower:
                candidates.append(by_lower[preferred])
        artifact_files = [
            f for f in all_files if isinstance(f, dict) and f.get("category") == "artifacts"
        ]
    else:
        candidates = ["artifacts/todo.md", "todo.md"]

    for rel in candidates:
        try:
            target = workspace.resolve_safe_path(rel, must_exist=True)
            raw = target.read_bytes()[:MAX_AI_NOTE_FILE_BYTES]
            text = raw.decode("utf-8", errors="replace")
            return parse_todo_markdown(
                text,
                path=rel,
                workspace=workspace,
                artifact_files=artifact_files,
            )
        except (HarnessRuntimeError, OSError):
            continue
    return None


def _note_keywords(text: str) -> set[str]:
    cleaned = str(text or "").lower()
    raw_tokens = [tok for tok in _TOKEN_SPLIT_RE.split(cleaned) if len(tok) >= 2]
    tokens: set[str] = set(raw_tokens)
    for tok in raw_tokens:
        # Include 2-char CJK bi-grams so Chinese topic titles match filenames/headings reliably.
        cjk = "".join(ch for ch in tok if "\u4e00" <= ch <= "\u9fff")
        for idx in range(max(0, len(cjk) - 1)):
            tokens.add(cjk[idx : idx + 2])
    return tokens


def _extract_markdown_title(workspace: Any, rel: str, fallback_name: str) -> str:
    try:
        target = workspace.resolve_safe_path(rel, must_exist=True)
        raw = target.read_bytes()[:4096]
        text = raw.decode("utf-8", errors="replace")
        m = _FIRST_H1_RE.search(text)
        if m:
            title = m.group(1).strip(" #*")
            if title:
                return title[:120]
    except (HarnessRuntimeError, OSError):
        pass
    return fallback_name


def project_ai_note_groups(
    ledger: dict[str, Any],
    workspace: Any = None,
    *,
    artifact_files: list[dict[str, Any]] | None = None,
    todo_progress: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Group workspace .md process notes and todo.md items under Level-1 todo_tree topics."""
    groups: list[dict[str, Any]] = []
    group_by_title: dict[str, dict[str, Any]] = {}
    note_path_to_group: dict[str, dict[str, Any]] = {}
    topic_num_to_group: dict[str, dict[str, Any]] = {}

    def _ensure_group(
        title: str,
        *,
        group_id: str | None = None,
        number: str = "",
        done: bool = False,
        completed_count: int = 0,
        total_count: int = 0,
    ) -> dict[str, Any]:
        clean = str(title or "专题过程笔记").strip()[:120] or "专题过程笔记"
        existing = group_by_title.get(clean)
        if existing is not None:
            return existing
        entry: dict[str, Any] = {
            "id": group_id or f"group-{len(groups) + 1}",
            "number": number,
            "title": clean,
            "done": bool(done),
            "completed_count": int(completed_count),
            "total_count": int(total_count),
            "todo_items": [],
            "notes": [],
        }
        groups.append(entry)
        group_by_title[clean] = entry
        if number:
            topic_num_to_group[number] = entry
        return entry

    todo_tree = (
        todo_progress.get("tree")
        if isinstance(todo_progress, dict) and isinstance(todo_progress.get("tree"), list)
        else []
    )
    if todo_tree:
        for topic in todo_tree:
            if not isinstance(topic, dict):
                continue
            grp = _ensure_group(
                str(topic.get("title") or "研究任务"),
                group_id=str(topic.get("id") or "") or None,
                number=str(topic.get("number") or ""),
                done=bool(topic.get("done", False)),
                completed_count=int(topic.get("completed_count") or 0),
                total_count=int(topic.get("total_count") or 0),
            )
            children = topic.get("children") or []
            if children:
                for child in children:
                    if not isinstance(child, dict):
                        continue
                    c_note = child.get("note_path")
                    grp["todo_items"].append(
                        {
                            "id": str(child.get("id") or ""),
                            "number": str(child.get("number") or ""),
                            "text": str(child.get("title") or ""),
                            "checked": bool(child.get("done", False)),
                            "level": 1,
                            "group": grp["title"],
                            "note_path": c_note,
                        }
                    )
                    if isinstance(c_note, str) and c_note.strip():
                        note_path_to_group[c_note.strip()] = grp
            else:
                grp["todo_items"].append(
                    {
                        "id": str(topic.get("id") or ""),
                        "number": str(topic.get("number") or ""),
                        "text": str(topic.get("title") or ""),
                        "checked": bool(topic.get("done", False)),
                        "level": 0,
                        "group": grp["title"],
                        "note_path": None,
                    }
                )
    elif isinstance(todo_progress, dict) and isinstance(todo_progress.get("items"), list):
        for item in todo_progress["items"]:
            if not isinstance(item, dict):
                continue
            grp = _ensure_group(str(item.get("group") or "研究任务"))
            grp["todo_items"].append(copy.deepcopy(item))
        for grp in groups:
            grp["total_count"] = len(grp["todo_items"])
            grp["completed_count"] = sum(1 for ti in grp["todo_items"] if ti.get("checked"))
            grp["done"] = grp["total_count"] > 0 and grp["completed_count"] == grp["total_count"]

    if not groups:
        for plan_item in ledger.get("plan", []):
            if isinstance(plan_item, dict) and str(plan_item.get("title") or "").strip():
                _ensure_group(str(plan_item["title"]))

    resolved_artifacts: list[dict[str, Any]] = []
    if artifact_files is not None:
        resolved_artifacts = [f for f in artifact_files if isinstance(f, dict)]
    elif workspace is not None and callable(getattr(workspace, "list_artifact_files", None)):
        resolved_artifacts = workspace.list_artifact_files()

    md_files = [
        item
        for item in resolved_artifacts
        if str(item.get("path") or "").lower().endswith((".md", ".markdown"))
    ][:MAX_AI_NOTES_COUNT]

    group_tokens = [
        (
            grp,
            _note_keywords(
                grp["title"] + " " + " ".join(str(ti.get("text") or "") for ti in grp["todo_items"])
            ),
        )
        for grp in groups
    ]

    for item in md_files:
        rel = str(item.get("path") or "")
        name = str(item.get("name") or Path(rel).name)
        note_title = (
            _extract_markdown_title(workspace, rel, name) if workspace is not None else name
        )
        note_entry = {
            "path": rel,
            "name": name,
            "title": note_title,
            "preview_url": str(item.get("preview_url") or ""),
            "size_bytes": max(0, int(item.get("size_bytes") or 0)),
        }

        if name.lower() == "todo.md":
            target_grp = groups[0] if groups else _ensure_group("研究计划与进度")
            target_grp["notes"].insert(0, note_entry)
            continue

        # 1. Exact child note_path binding from todo_tree
        direct_grp = note_path_to_group.get(rel)
        if direct_grp is not None:
            direct_grp["notes"].append(note_entry)
            continue

        # 2. Topic number prefix match in filename (e.g. 1.2_xxx.md or topic_2_xxx.md)
        num_matched_grp: dict[str, Any] | None = None
        stem = Path(name).stem
        sub_m = re.match(r"^(?:note[_-]?)?(\d+)[._-]\d+", stem, flags=re.IGNORECASE)
        if sub_m and sub_m.group(1) in topic_num_to_group:
            num_matched_grp = topic_num_to_group[sub_m.group(1)]
        else:
            top_m = re.match(r"^(?:topic|note)?[_-]?(\d+)(?:[._-]|$)", stem, flags=re.IGNORECASE)
            if top_m and top_m.group(1) in topic_num_to_group:
                num_matched_grp = topic_num_to_group[top_m.group(1)]
        if num_matched_grp is not None:
            num_matched_grp["notes"].append(note_entry)
            continue

        # 3. Keyword overlap fallback
        file_kw = _note_keywords(f"{stem} {note_title}")
        best_grp: dict[str, Any] | None = None
        best_score = 0
        for grp, g_kw in group_tokens:
            overlap = len(file_kw & g_kw)
            if overlap > best_score:
                best_score = overlap
                best_grp = grp

        if best_grp is not None and best_score > 0:
            best_grp["notes"].append(note_entry)
        else:
            fallback_grp = _ensure_group("专题过程笔记")
            fallback_grp["notes"].append(note_entry)

    # Drop empty plan-only groups that have neither todo_items nor notes.
    return [g for g in groups if g["todo_items"] or g["notes"]]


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
