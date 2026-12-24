"""FinGPT M2 session history organization: topic folders, pin/archive, and full-text search."""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..store import Store
from .events import (
    LEDGER_FILENAME,
    SESSION_FAMILY_BUILTIN,
    SESSION_FAMILY_EXTERNAL,
    HarnessRuntimeError,
)
from .workspace import IGNORED_NAMES, WORKSPACE_SUBDIRS

log = get_logger(__name__)

ORGANIZATION_FILENAME = "organization.json"
VALID_SEARCH_STATUSES = ("active", "running", "archived", "all")
VALID_SEARCH_MODES = ("all", "quick", "deep", "agent")
MAX_FOLDERS = 200
MAX_FOLDER_NAME_LEN = 64
MAX_SESSION_TITLE_LEN = 120
MAX_SEARCH_LIMIT = 200
_SNIPPET_RADIUS = 72
_SNIPPET_MAX_LEN = 180
_UNSET: Any = object()
_WHITESPACE_RE = re.compile(r"\s+")

__all__ = [
    "ORGANIZATION_FILENAME",
    "VALID_SEARCH_MODES",
    "VALID_SEARCH_STATUSES",
    "FinGPTHistoryStore",
]


def _empty_state() -> dict[str, Any]:
    return {
        "version": 1,
        "folders": {},
        "sessions": {},
    }


def _is_fingpt_session_row(row: Any) -> bool:
    if not isinstance(row, dict) or row.get("deleted_at") is not None:
        return False
    if row.get("session_family") == SESSION_FAMILY_EXTERNAL:
        return True
    if row.get("fingpt_terminal") is True:
        return True
    return row.get("mode") == "fingpt"


def _effective_session_mode(row: dict[str, Any]) -> str:
    raw = str(row.get("research_mode") or row.get("harness_mode") or "").strip().lower()
    if raw in {"quick", "deep", "agent"}:
        return raw
    return "quick"


def _effective_session_family(row: dict[str, Any]) -> str:
    family = str(row.get("session_family") or "").strip()
    if family:
        return family
    return SESSION_FAMILY_BUILTIN


def _collapse_ws(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _build_snippet(text: str, query_lower: str, tokens: list[str]) -> str:
    cleaned = _collapse_ws(text)
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    pos = lowered.find(query_lower) if query_lower else -1
    match_len = len(query_lower) if pos >= 0 else 0
    if pos < 0:
        for tok in tokens:
            idx = lowered.find(tok)
            if idx >= 0:
                pos = idx
                match_len = len(tok)
                break
    if pos < 0:
        if len(cleaned) <= _SNIPPET_MAX_LEN:
            return cleaned
        return cleaned[: _SNIPPET_MAX_LEN - 1].rstrip() + "…"

    start = max(0, pos - _SNIPPET_RADIUS)
    end = min(len(cleaned), pos + match_len + _SNIPPET_RADIUS)
    if end - start > _SNIPPET_MAX_LEN:
        end = start + _SNIPPET_MAX_LEN
    excerpt = cleaned[start:end].strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(cleaned) else ""
    return f"{prefix}{excerpt}{suffix}"


def _read_json_safe(path: Path, *, max_bytes: int = 8 * 1024 * 1024) -> dict[str, Any] | None:
    try:
        if not path.is_file() or path.is_symlink():
            return None
        if path.stat().st_size > max_bytes:
            return None
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except (OSError, ValueError):
        return None


def _collect_workspace_filenames(session_root: Path) -> list[str]:
    workspace_root = session_root / "workspace"
    if not workspace_root.is_dir() or workspace_root.is_symlink():
        return []
    names: list[str] = []
    seen: set[str] = set()
    for sub in WORKSPACE_SUBDIRS:
        sub_dir = workspace_root / sub
        if not sub_dir.is_dir() or sub_dir.is_symlink():
            continue
        try:
            for root_str, dirnames, filenames in os.walk(sub_dir, followlinks=False):
                dirnames[:] = [
                    d for d in dirnames if d not in IGNORED_NAMES and not d.startswith(".")
                ]
                root_path = Path(root_str)
                for fname in filenames:
                    if fname in IGNORED_NAMES or fname.startswith("."):
                        continue
                    full = root_path / fname
                    if full.is_symlink():
                        continue
                    try:
                        rel = full.relative_to(workspace_root).as_posix()
                    except ValueError:
                        continue
                    for token in (fname, rel):
                        if token not in seen:
                            seen.add(token)
                            names.append(token)
                    if len(names) >= 200:
                        return names
        except OSError:
            continue
    return names


class FinGPTHistoryStore:
    """Atomic, thread-safe organization and full-text search store for FinGPT sessions."""

    def __init__(self, store_root: Path, store: Store) -> None:
        self.store_root = Path(store_root).resolve()
        self.store = store
        self._dir = self.store_root / "fingpt-harness"
        self._path = self._dir / ORGANIZATION_FILENAME
        self._lock = threading.RLock()

    def _load(self) -> dict[str, Any]:
        if not self._path.is_file():
            return _empty_state()
        try:
            parsed = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                raise TypeError("organization_not_dict")
        except (OSError, ValueError, TypeError) as exc:
            log.warning("fingpt_history_org_unreadable", error_type=type(exc).__name__)
            return _empty_state()
        state = _empty_state()
        if isinstance(parsed.get("folders"), dict):
            state["folders"] = parsed["folders"]
        if isinstance(parsed.get("sessions"), dict):
            state["sessions"] = parsed["sessions"]
        return state

    def _save(self, state: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        encoded = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        fd, tmp_name = tempfile.mkstemp(prefix=".org-", suffix=".json", dir=self._dir)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, self._path)
        except OSError as exc:
            log.error("fingpt_history_org_save_failed", error_type=type(exc).__name__)
            raise HarnessRuntimeError(
                "保存会话目录配置失败", "history_organization_save_failed", 500
            ) from exc
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    @staticmethod
    def _validate_folder_name(name: Any) -> str:
        if not isinstance(name, str):
            raise HarnessRuntimeError("目录名称不能为空", "invalid_folder_name", 422)
        cleaned = name.strip()
        if not cleaned:
            raise HarnessRuntimeError("目录名称不能为空", "invalid_folder_name", 422)
        if len(cleaned) > MAX_FOLDER_NAME_LEN:
            raise HarnessRuntimeError(
                f"目录名称不能超过 {MAX_FOLDER_NAME_LEN} 个字符",
                "invalid_folder_name",
                422,
            )
        return cleaned

    def _session_org_from_state(self, state: dict[str, Any], sid: str) -> dict[str, Any]:
        folders = state.get("folders") or {}
        entry = (state.get("sessions") or {}).get(sid)
        if not isinstance(entry, dict):
            row = self.store.data.get("sessions", {}).get(sid)
            row_org = row.get("organization") if isinstance(row, dict) else None
            entry = row_org if isinstance(row_org, dict) else {}
        fid = entry.get("folder_id")
        if not isinstance(fid, str) or fid not in folders:
            fid = None
        return {
            "pinned": bool(entry.get("pinned", False)),
            "archived": bool(entry.get("archived", False)),
            "folder_id": fid,
        }

    def _count_folder_sessions(self, state: dict[str, Any]) -> dict[str, int]:
        counts: dict[str, int] = {fid: 0 for fid in state.get("folders", {})}
        for sid, row in self.store.data.get("sessions", {}).items():
            if not _is_fingpt_session_row(row):
                continue
            org = self._session_org_from_state(state, sid)
            fid = org["folder_id"]
            if fid and fid in counts:
                counts[fid] += 1
        return counts

    def _project_folder(self, folder: dict[str, Any], session_count: int) -> dict[str, Any]:
        return {
            "id": str(folder["id"]),
            "name": str(folder["name"]),
            "created_at": float(folder.get("created_at") or 0.0),
            "updated_at": float(folder.get("updated_at") or folder.get("created_at") or 0.0),
            "session_count": int(session_count),
        }

    def list_folders(self) -> list[dict[str, Any]]:
        with self._lock:
            state = self._load()
            counts = self._count_folder_sessions(state)
            folders = [
                self._project_folder(folder, counts.get(fid, 0))
                for fid, folder in state["folders"].items()
                if isinstance(folder, dict) and folder.get("id")
            ]
        folders.sort(key=lambda item: (item["created_at"], item["name"].lower()))
        return folders

    def create_folder(self, name: str) -> dict[str, Any]:
        cleaned = self._validate_folder_name(name)
        low = cleaned.lower()
        with self._lock:
            state = self._load()
            if len(state["folders"]) >= MAX_FOLDERS:
                raise HarnessRuntimeError(
                    f"主题目录数量已达上限（{MAX_FOLDERS}）",
                    "folder_limit_reached",
                    422,
                )
            for existing in state["folders"].values():
                if (
                    isinstance(existing, dict)
                    and str(existing.get("name") or "").strip().lower() == low
                ):
                    raise HarnessRuntimeError(
                        f"主题目录「{cleaned}」已存在",
                        "folder_name_duplicate",
                        422,
                    )
            now = time.time()
            fid = f"fld_{uuid.uuid4().hex[:12]}"
            record = {
                "id": fid,
                "name": cleaned,
                "created_at": now,
                "updated_at": now,
            }
            state["folders"][fid] = record
            self._save(state)
        log.info("fingpt_history_folder_created", folder_id=fid)
        return self._project_folder(record, 0)

    def rename_folder(self, folder_id: str, name: str) -> dict[str, Any]:
        fid = str(folder_id or "").strip()
        cleaned = self._validate_folder_name(name)
        low = cleaned.lower()
        with self._lock:
            state = self._load()
            folder = state["folders"].get(fid)
            if not isinstance(folder, dict):
                raise HarnessRuntimeError("主题目录不存在", "folder_not_found", 404)
            for other_id, existing in state["folders"].items():
                if (
                    other_id != fid
                    and isinstance(existing, dict)
                    and str(existing.get("name") or "").strip().lower() == low
                ):
                    raise HarnessRuntimeError(
                        f"主题目录「{cleaned}」已存在",
                        "folder_name_duplicate",
                        422,
                    )
            folder["name"] = cleaned
            folder["updated_at"] = time.time()
            self._save(state)
            counts = self._count_folder_sessions(state)
            projected = self._project_folder(folder, counts.get(fid, 0))
        log.info("fingpt_history_folder_renamed", folder_id=fid)
        return projected

    def delete_folder(self, folder_id: str) -> dict[str, Any]:
        """Delete a topic folder and unbind its sessions; NEVER delete any session."""
        fid = str(folder_id or "").strip()
        unbound: list[str] = []
        with self._lock, self.store.write_lock:
            state = self._load()
            if fid not in state["folders"]:
                raise HarnessRuntimeError("主题目录不存在", "folder_not_found", 404)
            del state["folders"][fid]
            now = time.time()
            for sid, entry in state["sessions"].items():
                if isinstance(entry, dict) and entry.get("folder_id") == fid:
                    entry["folder_id"] = None
                    entry["updated_at"] = now
                    unbound.append(sid)

            store_dirty = False
            for sid, row in self.store.data.get("sessions", {}).items():
                if not isinstance(row, dict):
                    continue
                row_org = row.get("organization")
                row_changed = False
                if isinstance(row_org, dict) and row_org.get("folder_id") == fid:
                    row_org["folder_id"] = None
                    row_changed = True
                if row.get("folder_id") == fid:
                    row["folder_id"] = None
                    row_changed = True
                if row_changed:
                    store_dirty = True
                    if sid not in unbound:
                        unbound.append(sid)
            self._save(state)
            if store_dirty:
                self.store.save()
        unbound.sort()
        log.info(
            "fingpt_history_folder_deleted",
            folder_id=fid,
            unbound_count=len(unbound),
        )
        return {
            "deleted": fid,
            "unbound_session_ids": unbound,
        }

    def get_organization(self, sid: str) -> dict[str, Any]:
        with self._lock:
            state = self._load()
            return self._session_org_from_state(state, str(sid or ""))

    def update_organization(
        self,
        sid: str,
        *,
        title: str | None = None,
        pinned: bool | None = None,
        archived: bool | None = None,
        folder_id: str | None = _UNSET,
        clear_folder: bool = False,
    ) -> dict[str, Any]:
        clean_sid = str(sid or "").strip()
        with self._lock, self.store.write_lock:
            row = self.store.data.get("sessions", {}).get(clean_sid)
            if not isinstance(row, dict) or row.get("deleted_at") is not None:
                raise HarnessRuntimeError("研究会话不存在", "session_not_found", 404)

            state = self._load()
            current = self._session_org_from_state(state, clean_sid)
            now = time.time()

            if title is not None:
                if not isinstance(title, str) or not title.strip():
                    raise HarnessRuntimeError("会话标题不能为空", "invalid_session_title", 422)
                row["title"] = title.strip()[:MAX_SESSION_TITLE_LEN]
                row["updated_at"] = now

            if pinned is not None:
                current["pinned"] = bool(pinned)
            if archived is not None:
                current["archived"] = bool(archived)

            if clear_folder:
                current["folder_id"] = None
            elif folder_id is not _UNSET and folder_id is not ...:
                if folder_id is None or (isinstance(folder_id, str) and not folder_id.strip()):
                    current["folder_id"] = None
                else:
                    clean_fid = str(folder_id).strip()
                    if clean_fid not in state["folders"]:
                        raise HarnessRuntimeError("主题目录不存在", "folder_not_found", 404)
                    current["folder_id"] = clean_fid

            state["sessions"][clean_sid] = {
                "pinned": current["pinned"],
                "archived": current["archived"],
                "folder_id": current["folder_id"],
                "updated_at": now,
            }
            row["organization"] = copy.deepcopy(current)
            row["pinned"] = current["pinned"]
            row["archived"] = current["archived"]
            row["folder_id"] = current["folder_id"]
            self._save(state)
            self.store.save()
            effective_title = str(row.get("title") or "新研究会话")

        log.info(
            "fingpt_history_session_organized",
            session_id=clean_sid,
            pinned=current["pinned"],
            archived=current["archived"],
            has_folder=bool(current["folder_id"]),
        )
        return {
            "session_id": clean_sid,
            "title": effective_title,
            "organization": current,
        }

    def _collect_session_search_buckets(
        self, sid: str, row: dict[str, Any]
    ) -> dict[str, list[str]]:
        title_texts = [str(row.get("title") or "").strip()]
        message_texts: list[str] = []
        source_texts: list[str] = []
        file_texts: list[str] = []

        session_root = self.store.directory(sid)
        ledger = _read_json_safe(session_root / ".control" / LEDGER_FILENAME)
        if ledger:
            for msg in ledger.get("messages") or []:
                if not isinstance(msg, dict):
                    continue
                body = str(msg.get("text") or msg.get("content") or "").strip()
                if body:
                    message_texts.append(body)

            for src in ledger.get("sources") or []:
                if not isinstance(src, dict):
                    continue
                parts = [
                    str(src.get("id") or ""),
                    str(src.get("title") or ""),
                    str(src.get("provider") or ""),
                    str(src.get("dataset_id") or ""),
                    str(src.get("url") or ""),
                    str(src.get("excerpt") or ""),
                    str(src.get("as_of") or ""),
                ]
                joined = " ".join(p.strip() for p in parts if p and p.strip())
                if joined:
                    source_texts.append(joined)

            for wf in ledger.get("workspace_files") or []:
                if not isinstance(wf, dict):
                    continue
                for key in ("name", "path", "title"):
                    val = str(wf.get(key) or "").strip()
                    if val:
                        file_texts.append(val)

        # Fallback/additional metadata on session row (helpful for transitional built-in sessions)
        if isinstance(row.get("messages"), list):
            for msg in row["messages"]:
                if isinstance(msg, dict):
                    body = str(msg.get("text") or msg.get("content") or "").strip()
                    if body:
                        message_texts.append(body)
        if isinstance(row.get("preview"), str) and row["preview"].strip():
            message_texts.append(row["preview"].strip())

        for key in ("symbols", "tickers", "assets"):
            vals = row.get(key)
            if isinstance(vals, list):
                joined = " ".join(str(v).strip() for v in vals if str(v).strip())
                if joined:
                    source_texts.append(joined)

        # Workspace files + M2 input metadata (uploads & frozen library references)
        file_texts.extend(_collect_workspace_filenames(session_root))
        for meta_name in (
            "fingpt_inputs.json",
            "inputs_meta.json",
            "input_files.json",
            "references.json",
        ):
            meta = _read_json_safe(session_root / ".control" / meta_name, max_bytes=2 * 1024 * 1024)
            if not meta:
                continue
            entries = meta.values() if isinstance(meta, dict) else []
            for entry in entries:
                if isinstance(entry, dict):
                    has_direct = False
                    for key in ("name", "path", "title", "source_id"):
                        val = str(entry.get(key) or "").strip()
                        if val:
                            file_texts.append(val)
                            has_direct = True
                    if not has_direct:
                        for sub_val in entry.values():
                            if isinstance(sub_val, dict):
                                for key in ("name", "path", "title", "source_id"):
                                    val = str(sub_val.get(key) or "").strip()
                                    if val:
                                        file_texts.append(val)
                elif isinstance(entry, list):
                    for sub_entry in entry:
                        if isinstance(sub_entry, dict):
                            for key in ("name", "path", "title", "source_id"):
                                val = str(sub_entry.get(key) or "").strip()
                                if val:
                                    file_texts.append(val)

        if isinstance(row.get("files"), dict):
            for fname, fmeta in row["files"].items():
                if isinstance(fname, str) and fname.strip():
                    file_texts.append(fname.strip())
                if isinstance(fmeta, dict):
                    for key in ("name", "path", "title"):
                        val = str(fmeta.get(key) or "").strip()
                        if val:
                            file_texts.append(val)

        if isinstance(row.get("input_files"), list):
            for entry in row["input_files"]:
                if isinstance(entry, dict):
                    for key in ("name", "path", "title", "source_id"):
                        val = str(entry.get(key) or "").strip()
                        if val:
                            file_texts.append(val)

        return {
            "title": [t for t in title_texts if t],
            "message": message_texts,
            "source": source_texts,
            "file": file_texts,
        }

    @staticmethod
    def _match_buckets(
        buckets: dict[str, list[str]], query_lower: str, tokens: list[str]
    ) -> tuple[bool, list[str], str, int]:
        if not query_lower:
            return True, [], "", 0

        field_order = ("title", "message", "source", "file")
        combined_lower_by_field = {
            field: "\n".join(buckets[field]).lower() for field in field_order
        }
        all_text_lower = "\n".join(combined_lower_by_field.values())
        if query_lower not in all_text_lower and not all(tok in all_text_lower for tok in tokens):
            return False, [], "", 0

        match_fields: list[str] = []
        for field in field_order:
            hay = combined_lower_by_field[field]
            if query_lower in hay or any(tok in hay for tok in tokens):
                match_fields.append(field)

        # Relevance score: prioritize exact title match, then title token match, then breadth of matches
        score = 0
        if query_lower in combined_lower_by_field["title"]:
            score += 40
        elif "title" in match_fields:
            score += 20
        if query_lower in combined_lower_by_field["message"]:
            score += 18
        if query_lower in combined_lower_by_field["source"]:
            score += 15
        if query_lower in combined_lower_by_field["file"]:
            score += 15
        score += len(match_fields) * 4

        # Prefer snippet from message -> source -> file -> title, choosing highest token-coverage match
        snippet = ""
        best_rank = (-1, -1, -1)
        field_priority = {"message": 4, "source": 3, "file": 2, "title": 1}
        for field in ("message", "source", "file", "title"):
            if field not in match_fields:
                continue
            prio = field_priority[field]
            for candidate in buckets[field]:
                cand_low = candidate.lower()
                exact = 1 if query_lower in cand_low else 0
                tok_hits = sum(1 for tok in tokens if tok in cand_low)
                if exact == 0 and tok_hits == 0:
                    continue
                rank = (exact, tok_hits, prio)
                if rank > best_rank:
                    best_rank = rank
                    snippet = _build_snippet(candidate, query_lower, tokens)

        return True, match_fields, snippet, score

    def search_sessions(
        self,
        query: str = "",
        *,
        status: str = "active",
        mode: str = "all",
        folder_id: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        clean_status = str(status or "active").strip().lower()
        if clean_status not in VALID_SEARCH_STATUSES:
            raise HarnessRuntimeError(
                f"不支持的会话状态筛选：{status}", "invalid_search_status", 422
            )
        clean_mode = str(mode or "all").strip().lower()
        if clean_mode not in VALID_SEARCH_MODES:
            raise HarnessRuntimeError(f"不支持的研究模式筛选：{mode}", "invalid_search_mode", 422)
        if isinstance(limit, bool) or not isinstance(limit, int):
            bounded_limit = 50
        else:
            bounded_limit = max(1, min(MAX_SEARCH_LIMIT, limit))

        clean_query = str(query or "").strip()
        query_lower = clean_query.lower()
        tokens = [tok for tok in query_lower.split() if tok]
        clean_folder = str(folder_id).strip() if isinstance(folder_id, str) else ""

        with self._lock:
            state = self._load()
            sessions_snapshot = [
                (sid, copy.deepcopy(row))
                for sid, row in self.store.data.get("sessions", {}).items()
                if _is_fingpt_session_row(row)
            ]

        scored_hits: list[tuple[int, int, float, dict[str, Any]]] = []
        for sid, row in sessions_snapshot:
            org = self._session_org_from_state(state, sid)
            eff_status = str(row.get("status") or "idle")
            eff_mode = _effective_session_mode(row)

            if clean_status == "active" and org["archived"]:
                continue
            if clean_status == "archived" and not org["archived"]:
                continue
            if clean_status == "running" and eff_status != "running":
                continue

            if clean_mode != "all" and eff_mode != clean_mode:
                continue

            if clean_folder:
                if clean_folder in {"__unfiled__", "__none__"}:
                    if org["folder_id"] is not None:
                        continue
                elif org["folder_id"] != clean_folder:
                    continue

            if query_lower:
                buckets = self._collect_session_search_buckets(sid, row)
                matched, match_fields, snippet, score = self._match_buckets(
                    buckets, query_lower, tokens
                )
                if not matched:
                    continue
            else:
                match_fields = []
                snippet = ""
                score = 0

            updated_at = float(row.get("updated_at") or row.get("created_at") or 0.0)
            hit = {
                "id": sid,
                "title": str(row.get("title") or "新研究会话"),
                "session_family": _effective_session_family(row),
                "harness_id": str(row.get("harness_id") or ""),
                "harness_name": str(row.get("harness_name") or row.get("harness_id") or ""),
                "model": str(row.get("model") or ""),
                "mode": eff_mode,
                "status": eff_status,
                "pinned": bool(org["pinned"]),
                "archived": bool(org["archived"]),
                "folder_id": org["folder_id"],
                "updated_at": updated_at,
                "snippet": snippet,
                "match_fields": match_fields,
            }
            scored_hits.append((1 if org["pinned"] else 0, score, updated_at, hit))

        scored_hits.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        total = len(scored_hits)
        return {
            "items": [item[3] for item in scored_hits[:bounded_limit]],
            "total": total,
        }
