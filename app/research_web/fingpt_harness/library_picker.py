"""FinGPT M2 read-only library picker & safe reference freezer for Knowledge and Report libraries."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

from core.observability import get_logger

from ..report_workflows import collaboration_acl, knowledge_views
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .events import HarnessRuntimeError
from .workspace import SessionWorkspace

log = get_logger(__name__)

MAX_REFERENCE_BYTES = 30 * 1024 * 1024
MAX_PICKER_LIMIT = 100
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._-]+")
_SOURCE_ID_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_VALID_SOURCE_TYPES = ("knowledge", "report")

__all__ = [
    "MAX_REFERENCE_BYTES",
    "FinGPTLibraryPicker",
]


def _clamp_limit(limit: Any, default: int = 20) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        return default
    return max(1, min(MAX_PICKER_LIMIT, limit))


def _sanitize_filename(
    name: str, *, fallback_stem: str = "reference", default_ext: str = ".md"
) -> str:
    raw = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    raw = _SOURCE_ID_CTRL_RE.sub("", raw)
    # Remove leading dots to prevent hidden files or relative segments
    raw = raw.lstrip(".")
    stem, dot, ext = raw.rpartition(".")
    if not dot or not stem:
        stem = raw
        ext = default_ext.lstrip(".")
    clean_stem = _SAFE_FILENAME_RE.sub("_", stem).strip("._-")[:80]
    if not clean_stem:
        clean_stem = _SAFE_FILENAME_RE.sub("_", fallback_stem).strip("._-")[:40] or "reference"
    clean_ext = re.sub(r"[^A-Za-z0-9]", "", ext.lower())[:12]
    if not clean_ext:
        clean_ext = default_ext.lstrip(".") or "txt"
    return f"{clean_stem}.{clean_ext}"


def _guess_mime(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    overrides = {
        ".md": "text/markdown; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".html": "text/html; charset=utf-8",
    }
    if ext in overrides:
        return overrides[ext]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _extract_principal(request: Any) -> tuple[str, list[str], bool]:
    """Extract optional principal context from a FastAPI Request without failing on mock requests."""
    if request is None:
        return "", [], False
    state = getattr(request, "state", None)
    user = getattr(state, "user", None) if state is not None else None
    principal_id = ""
    groups: list[str] = []
    is_admin = False
    if isinstance(user, dict):
        principal_id = str(
            user.get("id") or user.get("user_id") or user.get("username") or ""
        ).strip()
        raw_groups = user.get("groups") or []
        if isinstance(raw_groups, list):
            groups = [str(g).strip() for g in raw_groups if str(g).strip()]
        role = str(user.get("role") or "").strip().lower()
        is_admin = bool(user.get("is_admin") or role in {"admin", "owner"})
    elif user is not None:
        principal_id = str(
            getattr(user, "id", "") or getattr(user, "user_id", "") or getattr(user, "username", "")
        ).strip()
        raw_groups = getattr(user, "groups", None) or []
        if isinstance(raw_groups, (list, tuple)):
            groups = [str(g).strip() for g in raw_groups if str(g).strip()]
        role = str(getattr(user, "role", "") or "").strip().lower()
        is_admin = bool(getattr(user, "is_admin", False) or role in {"admin", "owner"})

    if not principal_id and state is not None:
        pid = getattr(state, "principal_id", "")
        if isinstance(pid, str) and pid.strip():
            principal_id = pid.strip()
        raw_groups = getattr(state, "principal_groups", None)
        if isinstance(raw_groups, (list, tuple)):
            groups = [str(g).strip() for g in raw_groups if str(g).strip()]
        if getattr(state, "is_admin", False):
            is_admin = True
    return principal_id, groups, is_admin


def _synthesize_report_markdown(
    *,
    run_id: str,
    workflow_name: str,
    period: str,
    kb_record: dict[str, Any],
) -> bytes:
    lines = [
        f"# {workflow_name}",
        "",
        f"- run_id: {run_id}",
        f"- period: {period or 'N/A'}",
    ]
    if kb_record.get("author"):
        lines.append(f"- author: {kb_record['author']}")
    if kb_record.get("sector"):
        lines.append(f"- sector: {kb_record['sector']}")
    if kb_record.get("symbols"):
        lines.append(f"- symbols: {', '.join(str(s) for s in kb_record['symbols'])}")
    lines.append("")
    for sec in kb_record.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        heading = str(sec.get("heading") or "").strip()
        text = str(sec.get("text") or "").strip()
        if heading:
            lines.append(f"## {heading}")
        if text:
            lines.append(text)
            lines.append("")
    return ("\n".join(lines).strip() + "\n").encode("utf-8")


def _select_report_artifact(
    manager: Any,
    run_id: str,
    row: dict[str, Any],
    kb_record: dict[str, Any],
    preferred_filename: str = "",
) -> tuple[str, Path | None]:
    candidates: list[str] = []
    if preferred_filename:
        candidates.append(preferred_filename)
    rec_file = str(kb_record.get("filename") or "").strip()
    if rec_file and rec_file not in candidates:
        candidates.append(rec_file)
    artifacts = [
        str(a.get("name") or "").strip()
        for a in (row.get("artifacts") or [])
        if isinstance(a, dict) and str(a.get("name") or "").strip()
    ]
    # Prefer readable document formats first
    preferred_exts = (".md", ".docx", ".pdf", ".txt", ".xlsx", ".csv", ".html")
    for ext in preferred_exts:
        for name in artifacts:
            if name.lower().endswith(ext) and name not in candidates:
                candidates.append(name)
    for name in artifacts:
        if name not in candidates:
            candidates.append(name)

    try:
        run_root = Path(manager.catalog.run_path(run_id)).resolve()
    except (WorkflowError, OSError, ValueError):
        return (candidates[0] if candidates else ""), None
    for fname in candidates:
        try:
            located = knowledge_views._locate_run_file(manager, run_id, fname)
        except (WorkflowError, OSError):
            continue
        if located is None:
            continue
        if located.is_symlink():
            continue
        try:
            resolved = located.resolve(strict=True)
            resolved.relative_to(run_root)
        except (OSError, ValueError):
            continue
        if resolved.is_file():
            return fname, resolved
    return (candidates[0] if candidates else ""), None


def _write_reference_atomic(
    workspace: SessionWorkspace,
    *,
    desired_name: str,
    raw: bytes,
    sha256_hex: str,
) -> tuple[str, str]:
    """Write bytes read-only into workspace/references/ using SessionWorkspace safety checks."""
    safe_name = _sanitize_filename(desired_name)
    rel_path = f"references/{safe_name}"
    target = workspace.resolve_safe_path(rel_path, must_exist=False)

    # Handle filename collisions without clobbering a different reference
    if target.exists():
        existing_sha = workspace.file_sha256(rel_path)
        if existing_sha == sha256_hex:
            return rel_path, safe_name
        stem, dot, ext = safe_name.rpartition(".")
        if dot and stem:
            safe_name = f"{stem[:68]}-{sha256_hex[:8]}.{ext}"
        else:
            safe_name = f"{safe_name[:68]}-{sha256_hex[:8]}"
        rel_path = f"references/{safe_name}"
        target = workspace.resolve_safe_path(rel_path, must_exist=False)

    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".ref-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except OSError as exc:
        log.error(
            "fingpt_library_reference_write_failed",
            session_id=workspace.session_id,
            error_type=type(exc).__name__,
        )
        raise HarnessRuntimeError(
            "写入会话参考资料快照失败", "reference_write_failed", 500
        ) from exc
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass

    verified_sha = workspace.file_sha256(rel_path)
    if verified_sha != sha256_hex:
        raise HarnessRuntimeError(
            "会话参考资料快照完整性校验失败", "reference_integrity_failed", 500
        )
    return rel_path, safe_name


class FinGPTLibraryPicker:
    """Read-only picker & reference freezer across user-authorized Knowledge and Report libraries."""

    def __init__(self, research_service: Any = None) -> None:
        self.research_service = research_service

    def _knowledge_service(self) -> Any:
        if self.research_service is None:
            return None
        return getattr(self.research_service, "knowledge", None)

    def _request_for_reports(self, request: Any = None) -> Any:
        if request is not None:
            return request
        if self.research_service is None:
            return None
        return SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(research=self.research_service))
        )

    def _report_manager(self, request: Any = None) -> Any:
        req = self._request_for_reports(request)
        if req is None:
            return None
        try:
            return knowledge_views._manager(req)
        except (WorkflowError, AttributeError):
            return None

    async def search_knowledge(self, query: str = "", *, limit: int = 20) -> dict[str, Any]:
        """Search user-authorized knowledge documents (read-only). Gracefully returns empty list if unavailable."""
        bounded_limit = _clamp_limit(limit, default=20)
        q_clean = str(query or "").strip()
        q_low = q_clean.lower()
        knowledge = self._knowledge_service()
        if knowledge is None:
            return {"items": []}

        items: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        # 1. Authorized upstream WeKnora documents (when bound & reachable)
        authorized_client = None
        authorized_binding = None
        kb_names: dict[str, str] = {}
        try:
            authorized_client, authorized_binding = await knowledge._authorized()
            bases = await authorized_client.knowledge_bases()
            for base in bases:
                if isinstance(base, dict) and base.get("id"):
                    kb_names[str(base["id"])] = str(base.get("name") or base["id"])
        except (StoreError, AttributeError, OSError, ValueError) as exc:
            log.debug(
                "fingpt_library_knowledge_remote_unavailable",
                error_type=type(exc).__name__,
            )
            authorized_client = None

        if authorized_client is not None and kb_names:
            excerpts_by_doc: dict[str, str] = {}
            kb_ids = list(kb_names)[:10]
            if q_clean:
                try:
                    hits = await authorized_client.search(
                        q_clean, kb_ids, limit=min(bounded_limit * 2, 50)
                    )
                    for hit in hits:
                        doc_id = str(hit.get("document_id") or "")
                        content = str(hit.get("content") or "").strip()
                        if doc_id and content and doc_id not in excerpts_by_doc:
                            excerpts_by_doc[doc_id] = content[:240]
                except (StoreError, AttributeError, OSError, ValueError) as exc:
                    log.debug(
                        "fingpt_library_knowledge_hybrid_search_skipped",
                        error_type=type(exc).__name__,
                    )

            for kb_id in kb_ids:
                try:
                    docs = await authorized_client.documents_in_base(kb_id)
                except (StoreError, AttributeError, OSError, ValueError):
                    continue
                for doc in docs:
                    if not isinstance(doc, dict):
                        continue
                    doc_id = str(doc.get("id") or "")
                    if not doc_id or doc_id in seen_ids:
                        continue
                    if doc.get("enable_status") not in {"enabled", ""}:
                        continue
                    title = str(doc.get("title") or doc_id).strip()
                    kb_name = kb_names.get(kb_id, kb_id)
                    excerpt = excerpts_by_doc.get(doc_id, "")
                    file_type = str(doc.get("file_type") or "").strip().lower()
                    raw_meta = doc.get("raw") if isinstance(doc.get("raw"), dict) else {}
                    updated_at = raw_meta.get("updated_at") or raw_meta.get("created_at") or None
                    version = str(doc.get("file_hash") or "1")[:12]

                    if q_low:
                        hay = f"{title} {kb_name} {file_type} {excerpt} {doc_id}".lower()
                        if q_low not in hay and doc_id not in excerpts_by_doc:
                            continue

                    seen_ids.add(doc_id)
                    items.append(
                        {
                            "source_type": "knowledge",
                            "source_id": doc_id,
                            "title": title,
                            "version": version,
                            "updated_at": updated_at,
                            "kb_name": kb_name,
                            "excerpt": excerpt,
                            "format": file_type or "document",
                            "available": doc.get("parse_status") in {"completed", ""},
                        }
                    )
                    if len(items) >= bounded_limit:
                        break
                if len(items) >= bounded_limit:
                    break

        # 2. Local synced current documents scoped strictly to current user's verified binding
        sync_service = getattr(knowledge, "sync", None)
        k_store = getattr(knowledge, "store", None)
        if sync_service is not None and k_store is not None and len(items) < bounded_limit:
            try:
                binding = authorized_binding or k_store.binding()
                if binding and sync_service.matches_binding(binding):
                    sync_rows = sync_service.current_documents()
                    for row in sync_rows:
                        doc_id = str(row.get("document_id") or "").strip()
                        rel_path = str(row.get("path") or "").strip()
                        source_id = doc_id or f"sync:{rel_path}"
                        if not source_id or source_id in seen_ids:
                            continue
                        kb_id = str(row.get("kb_id") or "")
                        kb_name = kb_names.get(kb_id, kb_id or "本地同步知识库")
                        title = Path(rel_path).name if rel_path else source_id
                        ext = Path(rel_path).suffix.lstrip(".").lower() or "document"
                        if q_low:
                            hay = f"{title} {rel_path} {kb_name} {ext} {source_id}".lower()
                            if q_low not in hay:
                                continue
                        sha = str(row.get("sha256") or "")
                        has_snapshot = bool(
                            sha and sync_service.store.staged_snapshot(sha) is not None
                        )
                        seen_ids.add(source_id)
                        items.append(
                            {
                                "source_type": "knowledge",
                                "source_id": source_id,
                                "title": title,
                                "version": str(row.get("version") or sha[:12] or "1"),
                                "updated_at": None,
                                "kb_name": kb_name,
                                "excerpt": rel_path,
                                "format": ext,
                                "available": has_snapshot or bool(authorized_client and doc_id),
                            }
                        )
                        if len(items) >= bounded_limit:
                            break
            except (StoreError, AttributeError, OSError, ValueError) as exc:
                log.debug(
                    "fingpt_library_knowledge_sync_list_skipped",
                    error_type=type(exc).__name__,
                )

        return {"items": items[:bounded_limit]}

    def search_reports(
        self, query: str = "", *, limit: int = 20, request: Any = None
    ) -> dict[str, Any]:
        """Search report library via report_workflows/knowledge_views.py::search_report_library (read-only)."""
        bounded_limit = _clamp_limit(limit, default=20)
        req = self._request_for_reports(request)
        if req is None:
            return {"items": []}

        principal_id, principal_groups, is_admin = _extract_principal(request)
        try:
            raw_result = knowledge_views.search_report_library(
                req,
                query=str(query or "").strip(),
                latest_only=True,
                principal_id=principal_id,
                principal_groups=",".join(principal_groups),
                is_admin=is_admin,
            )
        except (WorkflowError, StoreError, AttributeError, OSError, ValueError) as exc:
            log.debug("fingpt_library_reports_unavailable", error_type=type(exc).__name__)
            return {"items": []}

        manager = self._report_manager(request)
        kb_records: dict[str, Any] = {}
        runs_map: dict[str, Any] = {}
        workflows_map: dict[str, Any] = {}
        if manager is not None:
            try:
                with knowledge_views._STORE_LOCK:
                    kb_records = knowledge_views._load_store(manager).get("records", {})
                with manager.catalog._exclusive():
                    runs_map = dict(manager.catalog.data.get("runs", {}))
                    workflows_map = dict(manager.catalog.data.get("workflows", {}))
            except (OSError, ValueError, AttributeError):
                kb_records = {}
                runs_map = {}
                workflows_map = {}

        items: list[dict[str, Any]] = []
        for entry in (raw_result.get("items") or [])[:bounded_limit]:
            if not isinstance(entry, dict):
                continue
            rid = str(entry.get("run_id") or "")
            if not rid:
                continue
            wf_id = str(entry.get("workflow_id") or "")
            rec = kb_records.get(rid) if isinstance(kb_records.get(rid), dict) else {}
            row = runs_map.get(rid) if isinstance(runs_map.get(rid), dict) else {}
            wf_meta = workflows_map.get(wf_id) if isinstance(workflows_map.get(wf_id), dict) else {}
            wf_draft = wf_meta.get("draft_manifest") if isinstance(wf_meta, dict) else None
            entry_wf_name = str(entry.get("workflow_name") or "").strip()
            resolved_wf_name = str(
                (row.get("title") if isinstance(row, dict) else "")
                or (row.get("report_title") if isinstance(row, dict) else "")
                or (wf_meta.get("name") if isinstance(wf_meta, dict) else "")
                or (wf_draft.get("name") if isinstance(wf_draft, dict) else "")
                or ""
            ).strip()
            wf_name = (
                resolved_wf_name
                or (entry_wf_name if entry_wf_name and entry_wf_name != wf_id else "")
                or entry_wf_name
                or wf_id
                or rid
            ).strip()
            period = str(entry.get("period") or "")
            title = wf_name

            artifacts = [str(a) for a in (entry.get("artifacts") or []) if str(a).strip()]
            chosen_name = str(rec.get("filename") or (artifacts[0] if artifacts else ""))
            fmt = Path(chosen_name).suffix.lstrip(".").lower() if chosen_name else "md"

            excerpt = ""
            sections = rec.get("sections") if isinstance(rec.get("sections"), list) else []
            if sections and isinstance(sections[0], dict):
                excerpt = str(sections[0].get("text") or "").strip()[:240]
            if not excerpt:
                meta_bits = [
                    str(entry.get("sector") or "").strip(),
                    " ".join(str(s) for s in (entry.get("symbols") or [])[:5]),
                    " ".join(str(t) for t in (entry.get("tags") or [])[:5]),
                ]
                excerpt = " · ".join(bit for bit in meta_bits if bit)[:240]

            available = False
            if manager is not None and row:
                _, located = _select_report_artifact(manager, rid, row, rec)
                available = located is not None or bool(sections)
            else:
                available = bool(artifacts or sections)

            version = str(entry.get("kb_revision") or entry.get("finalization_status") or "draft")
            items.append(
                {
                    "source_type": "report",
                    "source_id": rid,
                    "title": title,
                    "version": version,
                    "period_label": period,
                    "workflow_id": wf_id,
                    "format": fmt or "md",
                    "updated_at": float(entry.get("updated_at") or 0.0),
                    "excerpt": excerpt,
                    "available": available,
                }
            )

        items.sort(key=lambda item: (1 if item.get("available") else 0), reverse=True)
        return {"items": items}

    async def _read_knowledge_source(
        self,
        *,
        source_id: str,
        version: str | None = None,
        title: str | None = None,
    ) -> tuple[bytes, str, str, str]:
        """Verify current-user authorization and read knowledge document bytes strictly read-only."""
        knowledge = self._knowledge_service()
        if knowledge is None:
            raise HarnessRuntimeError("知识库服务未配置或不可用", "knowledge_access_denied", 403)

        # Path A: local sync snapshot identifier ("sync:<rel_path>")
        if source_id.startswith("sync:"):
            rel_path = source_id[len("sync:") :].strip()
            return self._read_sync_snapshot(
                knowledge,
                rel_path=rel_path,
                document_id=None,
                version=version,
                title=title,
            )

        # Path B: authorized remote WeKnora document
        client = None
        binding = None
        try:
            client, binding = await knowledge._authorized()
        except StoreError as exc:
            # Fallback to bound local sync snapshot if remote is offline but binding matches
            try:
                return self._read_sync_snapshot(
                    knowledge,
                    rel_path=None,
                    document_id=source_id,
                    version=version,
                    title=title,
                )
            except HarnessRuntimeError:
                status = 403 if exc.status in {401, 403, 409} else exc.status
                raise HarnessRuntimeError(
                    "知识库未授权或连接不可用，无法引用文档",
                    "knowledge_access_denied",
                    status,
                ) from exc

        bases = await client.knowledge_bases()
        allowed_kb_ids = {str(b["id"]) for b in bases if isinstance(b, dict) and b.get("id")}
        try:
            meta = await client.document(source_id)
        except StoreError as exc:
            if exc.status == 404:
                raise HarnessRuntimeError(
                    "未找到指定知识库文档", "knowledge_document_not_found", 404
                ) from exc
            if exc.status in {401, 403}:
                raise HarnessRuntimeError(
                    "当前账户无权访问该知识库文档", "knowledge_access_denied", 403
                ) from exc
            raise HarnessRuntimeError(
                "读取知识库文档元数据失败", "knowledge_read_failed", exc.status
            ) from exc

        kb_id = str(meta.get("kb_id") or "")
        if not kb_id or kb_id not in allowed_kb_ids:
            raise HarnessRuntimeError(
                "当前账户无权访问该知识库文档", "knowledge_access_denied", 403
            )
        if meta.get("enable_status") not in {"enabled", ""}:
            raise HarnessRuntimeError(
                "该知识库文档已禁用或不可用", "knowledge_document_unavailable", 409
            )

        raw: bytes | None = None
        try:
            raw = await client.original(source_id)
        except StoreError as exc:
            log.warning(
                "fingpt_library_knowledge_original_unavailable",
                source_id=source_id,
                code=exc.code,
            )
            # Fallback to chunks text snapshot if original download is disabled/unavailable
            try:
                chunks = await client.chunks(source_id)
                if chunks:
                    text = "\n\n".join(
                        str(ch.get("content") or "").strip()
                        for ch in chunks
                        if isinstance(ch, dict) and str(ch.get("content") or "").strip()
                    )
                    if text:
                        raw = f"# {meta.get('title') or source_id}\n\n{text}\n".encode()
            except StoreError:
                raw = None

        if not raw:
            raise HarnessRuntimeError("无法获取知识库文档内容", "knowledge_document_empty", 404)

        still_authorized = getattr(knowledge, "_still_authorized", None)
        if callable(still_authorized):
            try:
                await still_authorized(binding)
            except StoreError as exc:
                raise HarnessRuntimeError(
                    "知识库授权状态已变更，请重新验证后重试",
                    "knowledge_access_denied",
                    403,
                ) from exc

        doc_title = str(title or meta.get("title") or source_id).strip()
        raw_meta = meta.get("raw") if isinstance(meta.get("raw"), dict) else {}
        orig_filename = str(raw_meta.get("file_name") or "").strip()
        file_type = str(meta.get("file_type") or "").strip().lower()
        desired_name = orig_filename or (
            f"{doc_title}.{file_type}"
            if file_type and not doc_title.lower().endswith(f".{file_type}")
            else doc_title
        )
        resolved_version = str(version or meta.get("file_hash") or hashlib.sha256(raw).hexdigest())[
            :12
        ]
        return raw, desired_name, doc_title, resolved_version

    @staticmethod
    def _read_sync_snapshot(
        knowledge: Any,
        *,
        rel_path: str | None,
        document_id: str | None,
        version: str | None,
        title: str | None,
    ) -> tuple[bytes, str, str, str]:
        sync_service = getattr(knowledge, "sync", None)
        k_store = getattr(knowledge, "store", None)
        if sync_service is None or k_store is None:
            raise HarnessRuntimeError("知识库同步存储不可用", "knowledge_access_denied", 403)
        binding = k_store.binding()
        if not binding or not sync_service.matches_binding(binding):
            raise HarnessRuntimeError(
                "当前账户未绑定该本地同步知识库", "knowledge_access_denied", 403
            )

        rows = sync_service.history(path=rel_path) if rel_path else sync_service.current_documents()
        matched_row: dict[str, Any] | None = None
        for row in rows:
            if document_id is not None and row.get("document_id") != document_id:
                continue
            if rel_path is not None and row.get("path") != rel_path:
                continue
            if row.get("tombstone"):
                continue
            if version is not None and str(row.get("version")) == str(version):
                matched_row = row
                break
            if matched_row is None or int(row.get("version") or 0) > int(
                matched_row.get("version") or 0
            ):
                matched_row = row

        if matched_row is None:
            raise HarnessRuntimeError(
                "未找到指定同步知识库文档", "knowledge_document_not_found", 404
            )
        sha = str(matched_row.get("sha256") or "")
        raw = sync_service.store.staged_snapshot(sha) if sha else None
        if raw is None:
            raise HarnessRuntimeError(
                "该同步文档暂无本地只读快照，请先完成同步后重试",
                "knowledge_snapshot_unavailable",
                404,
            )
        row_path = str(matched_row.get("path") or document_id or "document.md")
        desired_name = Path(row_path).name or "document.md"
        doc_title = str(title or desired_name).strip()
        resolved_version = str(matched_row.get("version") or sha[:12])
        return raw, desired_name, doc_title, resolved_version

    def _read_report_source(
        self,
        *,
        source_id: str,
        version: str | None = None,
        title: str | None = None,
        request: Any = None,
    ) -> tuple[bytes, str, str, str]:
        """Verify ACL and read report artifact strictly read-only."""
        manager = self._report_manager(request)
        if manager is None:
            raise HarnessRuntimeError("报告库服务未就绪", "report_library_unavailable", 503)

        run_id, _, preferred_file = source_id.partition("::")
        run_id = run_id.strip()
        preferred_file = preferred_file.strip()
        if not run_id:
            raise HarnessRuntimeError("报告标识不能为空", "invalid_source_id", 422)

        with manager.catalog._exclusive():
            row = manager.catalog.data.get("runs", {}).get(run_id)
            if not isinstance(row, dict):
                raise HarnessRuntimeError("未找到指定研究报告", "report_not_found", 404)
            workflow_id = str(row.get("workflow_id") or "")
            wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
            workflow_name = str(wf_row.get("name") or workflow_id or run_id)
            period = str(row.get("period_label") or "")

            principal_id, principal_groups, is_admin = _extract_principal(request)
            if principal_id:
                acl = collaboration_acl.evaluate_run_access(
                    manager,
                    row,
                    principal_id=principal_id,
                    principal_groups=principal_groups,
                    is_admin=is_admin,
                    action="read",
                    resource_scope="report_body",
                )
                if not acl.get("allowed"):
                    raise HarnessRuntimeError(
                        f"当前账户无权读取该研究报告：{acl.get('reason') or '权限不足'}",
                        "report_access_denied",
                        403,
                    )

            with knowledge_views._STORE_LOCK:
                kb_store = knowledge_views._load_store(manager)
                kb_record = (
                    kb_store.get("records", {}).get(run_id)
                    if isinstance(kb_store.get("records", {}).get(run_id), dict)
                    else {}
                )

            chosen_name, located = _select_report_artifact(
                manager,
                run_id,
                row,
                kb_record,
                preferred_filename=preferred_file,
            )

        default_title = f"{workflow_name} ({period})" if period else workflow_name
        resolved_title = str(title or default_title).strip()

        if located is not None:
            try:
                raw = located.read_bytes()
            except OSError as exc:
                raise HarnessRuntimeError("读取报告文件失败", "report_read_failed", 500) from exc
            desired_name = chosen_name or located.name
        elif kb_record.get("sections"):
            raw = _synthesize_report_markdown(
                run_id=run_id,
                workflow_name=workflow_name,
                period=period,
                kb_record=kb_record,
            )
            desired_name = f"{workflow_name}_{period or run_id}.md"
        else:
            raise HarnessRuntimeError(
                "未找到可读的报告产物或知识库摘要", "report_file_missing", 404
            )

        kb_rev = str(kb_record.get("revision") or "")
        resolved_version = str(
            version or (kb_rev[:12] if kb_rev else hashlib.sha256(raw).hexdigest()[:12])
        )
        return raw, desired_name, resolved_title, resolved_version

    async def freeze_reference_to_workspace(
        self,
        workspace: SessionWorkspace,
        *,
        source_type: Literal["knowledge", "report"],
        source_id: str,
        version: str | None = None,
        title: str | None = None,
        request: Any = None,
    ) -> dict[str, Any]:
        """Verify permission, freeze source_id/version/sha256, and copy read-only into workspace/references/."""
        clean_type = str(source_type or "").strip().lower()
        if clean_type not in _VALID_SOURCE_TYPES:
            raise HarnessRuntimeError(
                f"不支持的参考资料来源类型：{source_type}",
                "invalid_reference_source_type",
                422,
            )
        clean_id = str(source_id or "").strip()
        if (
            not clean_id
            or _SOURCE_ID_CTRL_RE.search(clean_id)
            or ".." in clean_id.split("/")
            or "\\" in clean_id
        ):
            raise HarnessRuntimeError("参考资料标识非法", "invalid_source_id", 422)

        if clean_type == "knowledge":
            raw, desired_name, resolved_title, resolved_version = await self._read_knowledge_source(
                source_id=clean_id,
                version=version,
                title=title,
            )
        else:
            raw, desired_name, resolved_title, resolved_version = self._read_report_source(
                source_id=clean_id,
                version=version,
                title=title,
                request=request,
            )

        if not raw:
            raise HarnessRuntimeError("参考资料内容为空", "reference_empty", 422)
        if len(raw) > MAX_REFERENCE_BYTES:
            raise HarnessRuntimeError("参考资料超过 30MB 体积上限", "reference_too_large", 413)

        sha256_hex = hashlib.sha256(raw).hexdigest()
        rel_path, safe_name = _write_reference_atomic(
            workspace,
            desired_name=desired_name,
            raw=raw,
            sha256_hex=sha256_hex,
        )
        now = time.time()
        mime_type = _guess_mime(safe_name)

        log.info(
            "fingpt_library_reference_frozen",
            session_id=workspace.session_id,
            source_type=clean_type,
            source_id=clean_id,
            version=resolved_version,
            sha256_prefix=sha256_hex[:12],
            size_bytes=len(raw),
        )
        return {
            "path": rel_path,
            "name": safe_name,
            "category": "references",
            "source_type": clean_type,
            "source_id": clean_id,
            "version": resolved_version,
            "sha256": sha256_hex,
            "title": resolved_title,
            "size_bytes": len(raw),
            "mime_type": mime_type,
            "included_in_turn": True,
            "added_at": now,
        }
