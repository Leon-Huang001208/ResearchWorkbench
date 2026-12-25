"""FinGPT M3 cross-module linkages: Knowledge Base save, Delivery send, Report Project handoff, and Automation prefill."""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

from ..automation.models import AutomationError
from ..automation.transport import DeliveryTransport
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .events import HarnessRuntimeError
from .workspace import SessionWorkspace

log = get_logger(__name__)

SETTINGS_KNOWLEDGE_ROUTE = "#/settings/knowledge"
AUTOMATION_ROUTE = "#/automations"
AUTOMATION_PREFILL_ROUTE = "#/automations?from=fingpt"
AUTOMATION_PREFILL_STORAGE_KEY = "rwb.automation.fingpt_prefill.v1"
REPORT_DRAFT_STORAGE_KEY = "rwb.reports.logic_draft_handoff.v1"
REPORT_DRAFT_ROUTE = "#/reports?from=fingpt"

MAX_LINKAGE_MARKDOWN_BYTES = 2 * 1024 * 1024
MAX_LINKAGE_CHARTS = 10
MAX_CHART_BYTES = 8 * 1024 * 1024
CHART_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})

_EXPLICIT_SYMBOL_RE = re.compile(
    r"\b(\d{6}\.(?:SH|SZ|BJ)|0?\d{4,5}\.HK|[A-Z]{1,5}\.(?:US|HI|GI))\b"
)
_HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*$", re.MULTILINE)
_SLUG_UNSAFE_RE = re.compile(r"[^A-Za-z0-9\u4e00-\u9fff._-]+")
_WHITESPACE_RE = re.compile(r"\s+")

__all__ = [
    "AUTOMATION_PREFILL_ROUTE",
    "AUTOMATION_PREFILL_STORAGE_KEY",
    "AUTOMATION_ROUTE",
    "REPORT_DRAFT_ROUTE",
    "REPORT_DRAFT_STORAGE_KEY",
    "SETTINGS_KNOWLEDGE_ROUTE",
    "FinGPTLinkageService",
    "dispatch_completion_notification",
    "has_configured_delivery_channels",
]


def _resolve_delivery_channel_store(research_service: Any) -> Any:
    """Resolve the active DeliveryChannelStore with fallback to `research_service.delivery_channels`."""
    if research_service is None:
        return None
    automations = getattr(research_service, "automations", None)
    if automations is not None:
        store = getattr(automations, "channels", None) or getattr(
            automations, "channel_store", None
        )
        if store is not None:
            return store
    return getattr(research_service, "delivery_channels", None)


def has_configured_delivery_channels(research_service: Any) -> bool:
    """Return True iff at least one enabled & configured external delivery channel exists (fast, fail-safe)."""
    channel_store = _resolve_delivery_channel_store(research_service)
    if channel_store is None or not callable(getattr(channel_store, "list", None)):
        return False
    try:
        listed = channel_store.list()
        raw_items = listed.get("items") if isinstance(listed, dict) else []
        for row in raw_items or []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            if row.get("enabled", True) is not False and bool(row.get("configured", False)):
                return True
    except Exception as exc:  # noqa: BLE001 - fail-safe for session detail projection
        log.debug("fingpt_delivery_channels_check_failed", error_type=type(exc).__name__)
    return False


def _utc_iso(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=UTC) if ts is not None else datetime.now(UTC)
    return dt.isoformat(timespec="seconds")


def _safe_slug(text: str, *, fallback: str = "report", max_len: int = 48) -> str:
    cleaned = _SLUG_UNSAFE_RE.sub("_", str(text or "").strip()).strip("._-")
    if not cleaned:
        return fallback
    return cleaned[:max_len].strip("._-") or fallback


def _extract_symbols(*texts: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for text in texts:
        if not text:
            continue
        for match in _EXPLICIT_SYMBOL_RE.findall(text):
            sym = str(match).strip().upper()
            if sym and sym not in seen:
                seen.add(sym)
                found.append(sym)
                if len(found) >= 20:
                    return found
    return found


def _extract_headings(markdown: str) -> list[str]:
    headings: list[str] = []
    seen: set[str] = set()
    for raw in _HEADING_RE.findall(markdown or ""):
        clean = _WHITESPACE_RE.sub(" ", raw).strip(" #*")
        if clean and clean not in seen:
            seen.add(clean)
            headings.append(clean[:120])
            if len(headings) >= 12:
                break
    return headings


def _build_summary(markdown: str, *, max_len: int = 400) -> str:
    lines: list[str] = []
    for raw_line in (markdown or "").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(("```", "---", "|")):
            continue
        cleaned = stripped.lstrip("#>* -").strip()
        if cleaned:
            lines.append(cleaned)
        if sum(len(x) for x in lines) >= max_len:
            break
    joined = _WHITESPACE_RE.sub(" ", " ".join(lines)).strip()
    if len(joined) <= max_len:
        return joined
    return joined[: max_len - 1].rstrip() + "…"


def _format_knowledge_markdown(
    *,
    title: str,
    body: str,
    scope: str,
    session_id: str,
    turn_id: str | None,
    harness_name: str,
    model: str,
    as_of: str | None,
    sources: list[dict[str, Any]],
    saved_at_iso: str,
) -> str:
    scope_label = "研究笔记" if scope == "notes" else "FinGPT 研究报告"
    meta_lines = [
        f"# {title}",
        "",
        f"- 来源模块：FinGPT 外置研究终端（{scope_label}）",
        f"- 会话 ID：`{session_id}`",
    ]
    if turn_id:
        meta_lines.append(f"- 轮次 ID：`{turn_id}`")
    if harness_name or model:
        meta_lines.append(
            f"- 执行底座：{harness_name or 'External Harness'} / {model or 'default'}"
        )
    if as_of:
        meta_lines.append(f"- 研究时点（PIT as_of）：{as_of}")
    meta_lines.append(f"- 沉淀时间：{saved_at_iso}")
    meta_lines.append("")
    meta_lines.append("---")
    meta_lines.append("")
    sections = ["\n".join(meta_lines), body.strip()]

    if scope == "report" and sources:
        src_lines = ["", "## 参考来源索引", ""]
        for idx, src in enumerate(sources[:50], start=1):
            if not isinstance(src, dict):
                continue
            sid_tag = str(src.get("id") or f"S{idx}")
            stitle = str(src.get("title") or src.get("dataset_id") or src.get("url") or "参考资料")
            kind = str(src.get("source_kind") or "document")
            detail_bits = [kind]
            if src.get("provider"):
                detail_bits.append(str(src["provider"]))
            if src.get("dataset_id"):
                detail_bits.append(f"dataset={src['dataset_id']}")
            if src.get("url"):
                detail_bits.append(str(src["url"]))
            src_lines.append(f"- [{sid_tag}] {stitle} ({' | '.join(detail_bits)})")
        sections.append("\n".join(src_lines))

    return "\n\n".join(s for s in sections if s).strip() + "\n"


def _resolve_session_snapshot(
    orchestrator: Any,
    sid: str,
    *,
    scope: Literal["report", "notes"] = "report",
    turn_id: str | None = None,
    title: str | None = None,
    markdown: str | None = None,
) -> dict[str, Any]:
    detail = orchestrator.detail(sid)
    session_title = str(title or detail.get("title") or "FinGPT 研究报告").strip()[:120]
    messages = [m for m in (detail.get("messages") or []) if isinstance(m, dict)]
    turns = [t for t in (detail.get("turns") or []) if isinstance(t, dict)]
    sources = [s for s in (detail.get("sources") or []) if isinstance(s, dict)]

    resolved_turn_id: str | None = str(turn_id).strip() if turn_id else None
    target_turn: dict[str, Any] | None = None
    target_assistant: dict[str, Any] | None = None
    target_user: dict[str, Any] | None = None

    if resolved_turn_id:
        for t in turns:
            if t.get("turn_id") == resolved_turn_id:
                target_turn = t
                break
        for m in messages:
            if m.get("turn_id") == resolved_turn_id:
                if m.get("role") == "assistant":
                    target_assistant = m
                elif m.get("role") == "user":
                    target_user = m
        if target_assistant is None and markdown is None and scope == "report":
            raise HarnessRuntimeError(
                f"未找到指定研究轮次：{resolved_turn_id}", "turn_not_found", 404
            )
    else:
        for m in reversed(messages):
            if (
                m.get("role") == "assistant"
                and str(m.get("text") or m.get("content") or "").strip()
            ):
                target_assistant = m
                resolved_turn_id = (
                    str(m.get("turn_id")).strip() if m.get("turn_id") is not None else None
                )
                break
        for m in reversed(messages):
            if (
                m.get("role") == "user"
                and str(m.get("text") or m.get("content") or "").strip()
                and (resolved_turn_id is None or m.get("turn_id") == resolved_turn_id)
            ):
                target_user = m
                break
        if target_user is None:
            for m in reversed(messages):
                if m.get("role") == "user" and str(m.get("text") or m.get("content") or "").strip():
                    target_user = m
                    break
        if resolved_turn_id:
            for t in turns:
                if t.get("turn_id") == resolved_turn_id:
                    target_turn = t
                    break

    if scope == "notes":
        if markdown is not None and markdown.strip():
            body = markdown.strip()
        else:
            user_notes = detail.get("user_notes") or {}
            body = str(user_notes.get("content") or "").strip()
    else:
        if markdown is not None and markdown.strip():
            body = markdown.strip()
        elif target_assistant is not None:
            body = str(
                target_assistant.get("text") or target_assistant.get("content") or ""
            ).strip()
        else:
            body = ""

    turn_meta = (
        target_assistant.get("turn_meta")
        if isinstance(target_assistant, dict)
        and isinstance(target_assistant.get("turn_meta"), dict)
        else (target_turn or {})
    )
    harness_id = str(turn_meta.get("harness_id") or detail.get("harness_id") or "")
    harness_name = str(
        turn_meta.get("harness_name") or detail.get("harness_name") or harness_id or ""
    )
    model = str(turn_meta.get("model") or detail.get("model") or "")
    question = (
        str(target_user.get("text") or target_user.get("content") or "").strip()
        if isinstance(target_user, dict)
        else ""
    )
    source_text = " ".join(
        f"{s.get('title') or ''} {s.get('dataset_id') or ''} {s.get('excerpt') or ''}"
        for s in sources
    )
    symbols = _extract_symbols(session_title, question, body, source_text)

    return {
        "session_id": sid,
        "title": session_title,
        "scope": scope,
        "turn_id": resolved_turn_id,
        "body": body,
        "question": question,
        "harness_id": harness_id,
        "harness_name": harness_name,
        "model": model,
        "mode": str(detail.get("mode") or "quick"),
        "as_of": detail.get("as_of"),
        "sources": sources,
        "symbols": symbols,
        "workspace_files": list(detail.get("workspace_files") or []),
        "artifact_files": list(detail.get("artifact_files") or []),
    }


class FinGPTLinkageService:
    """Service layer for M3 FinGPT cross-module linkages (Knowledge, Delivery, Reports, Automation)."""

    def __init__(
        self,
        *,
        transport_factory: Callable[[Any], Any] | None = None,
    ) -> None:
        self._transport_factory = transport_factory

    def list_targets(self, research_service: Any) -> dict[str, Any]:
        """Inspect available cross-module targets without leaking credentials or secrets."""
        knowledge_info: dict[str, Any] = {
            "enabled": False,
            "configured": False,
            "kb_id": None,
            "settings_route": SETTINGS_KNOWLEDGE_ROUTE,
        }
        knowledge = getattr(research_service, "knowledge", None) if research_service else None
        if knowledge is not None and callable(getattr(knowledge, "status", None)):
            try:
                status = knowledge.status()
                if isinstance(status, dict):
                    sync_info = status.get("sync") if isinstance(status.get("sync"), dict) else {}
                    knowledge_info["enabled"] = bool(status.get("enabled", False))
                    knowledge_info["configured"] = bool(status.get("configured", False))
                    kb_id = sync_info.get("knowledge_base_id") or sync_info.get("kb_id")
                    knowledge_info["kb_id"] = str(kb_id) if kb_id else None
            except (StoreError, AttributeError, OSError, ValueError) as exc:
                log.debug("fingpt_linkage_targets_knowledge_failed", error_type=type(exc).__name__)

        delivery_channels: list[dict[str, Any]] = []
        channel_store = _resolve_delivery_channel_store(research_service)
        if channel_store is not None and callable(getattr(channel_store, "list", None)):
            try:
                listed = channel_store.list()
                raw_items = listed.get("items") if isinstance(listed, dict) else []
                for row in raw_items or []:
                    if not isinstance(row, dict) or not row.get("id"):
                        continue
                    delivery_channels.append(
                        {
                            "id": str(row["id"]),
                            "name": str(row.get("name") or row["id"]),
                            "kind": str(row.get("kind") or ""),
                            "enabled": bool(row.get("enabled", True)),
                            "configured": bool(row.get("configured", False)),
                        }
                    )
            except (StoreError, AutomationError, AttributeError, OSError, ValueError) as exc:
                log.debug("fingpt_linkage_targets_delivery_failed", error_type=type(exc).__name__)

        report_projects: list[dict[str, Any]] = []
        wf_manager = (
            getattr(research_service, "report_workflows", None) if research_service else None
        )
        catalog = getattr(wf_manager, "catalog", None) if wf_manager is not None else None
        if catalog is not None and isinstance(getattr(catalog, "data", None), dict):
            try:
                lock_ctx = getattr(catalog, "_exclusive", None)
                if callable(lock_ctx):
                    with lock_ctx():
                        wf_rows = dict(catalog.data.get("workflows", {}))
                else:
                    wf_rows = dict(catalog.data.get("workflows", {}))
                for wid, row in wf_rows.items():
                    if not isinstance(row, dict):
                        continue
                    draft = (
                        row.get("draft_manifest")
                        if isinstance(row.get("draft_manifest"), dict)
                        else {}
                    )
                    title = str(
                        row.get("display_name") or row.get("name") or draft.get("name") or wid
                    ).strip()
                    report_projects.append(
                        {
                            "id": str(wid),
                            "title": title,
                            "status": str(row.get("status") or "draft"),
                        }
                    )
                report_projects.sort(key=lambda item: (item["title"].casefold(), item["id"]))
            except (WorkflowError, StoreError, AttributeError, OSError, ValueError) as exc:
                log.debug("fingpt_linkage_targets_reports_failed", error_type=type(exc).__name__)

        return {
            "knowledge": knowledge_info,
            "delivery_channels": delivery_channels,
            "report_projects": report_projects,
            "automation_route": AUTOMATION_ROUTE,
        }

    async def save_to_knowledge(
        self,
        orchestrator: Any,
        research_service: Any,
        sid: str,
        *,
        scope: Literal["report", "notes"] = "report",
        turn_id: str | None = None,
        kb_id: str | None = None,
        title: str | None = None,
        markdown: str | None = None,
    ) -> dict[str, Any]:
        """Save FinGPT report or personal user_notes into user's authorized Knowledge Base."""
        snap = _resolve_session_snapshot(
            orchestrator,
            sid,
            scope=scope,
            turn_id=turn_id,
            title=title,
            markdown=markdown,
        )
        if not snap["body"]:
            if scope == "notes":
                raise HarnessRuntimeError(
                    "当前研究笔记为空，无法保存到知识库", "empty_notes_content", 422
                )
            raise HarnessRuntimeError(
                "当前会话暂无可沉淀的研究报告正文", "empty_report_content", 422
            )

        knowledge = getattr(research_service, "knowledge", None) if research_service else None
        if knowledge is None:
            raise HarnessRuntimeError(
                "知识库服务未启用，请前往知识库设置完成配置",
                "knowledge_backend_disabled",
                409,
            )

        status = knowledge.status() if callable(getattr(knowledge, "status", None)) else {}
        if isinstance(status, dict):
            if status.get("enabled") is False:
                raise HarnessRuntimeError(
                    "知识库后端未启用，请前往知识库设置开启",
                    "knowledge_backend_disabled",
                    409,
                )
            if status.get("configured") is False:
                raise HarnessRuntimeError(
                    "尚未绑定知识库账户，请先前往知识库设置完成登录绑定",
                    "knowledge_binding_required",
                    401,
                )

        try:
            client, binding = await knowledge._authorized()
        except StoreError as exc:
            raise HarnessRuntimeError(
                "知识库授权未就绪，请前往知识库设置重新验证",
                exc.code or "knowledge_binding_required",
                exc.status if exc.status in {401, 403, 409, 503} else 401,
            ) from exc

        try:
            bases = await client.knowledge_bases()
        except StoreError as exc:
            raise HarnessRuntimeError(
                "无法读取已授权知识库列表，请检查知识库连接状态",
                exc.code or "knowledge_unavailable",
                exc.status if exc.status in {401, 403, 502, 503, 504} else 503,
            ) from exc

        allowed_bases = [b for b in bases if isinstance(b, dict) and b.get("id")]
        allowed_ids = {str(b["id"]) for b in allowed_bases}
        requested_kb = str(kb_id).strip() if isinstance(kb_id, str) and kb_id.strip() else None
        if requested_kb:
            if requested_kb not in allowed_ids:
                raise HarnessRuntimeError(
                    "当前账户无权写入指定的知识库",
                    "knowledge_library_access_denied",
                    403,
                )
            target_kb_id = requested_kb
        else:
            sync_info = (status.get("sync") or {}) if isinstance(status, dict) else {}
            sync_kb = str(sync_info.get("knowledge_base_id") or sync_info.get("kb_id") or "")
            if sync_kb and sync_kb in allowed_ids:
                target_kb_id = sync_kb
            else:
                owned_base = next((b for b in allowed_bases if not b.get("source_tenant_id")), None)
                chosen = owned_base or (allowed_bases[0] if allowed_bases else None)
                if chosen is None:
                    raise HarnessRuntimeError(
                        "当前账户暂无可写入的知识库，请先在知识库设置中创建目标知识库",
                        "knowledge_base_required",
                        409,
                    )
                target_kb_id = str(chosen["id"])

        now = time.time()
        saved_at_iso = _utc_iso(now)
        doc_title = (
            snap["title"]
            if scope == "report"
            else (
                str(title).strip()[:120]
                if title and str(title).strip()
                else f"{snap['title']} - 研究笔记"
            )
        )
        full_md = _format_knowledge_markdown(
            title=doc_title,
            body=snap["body"],
            scope=scope,
            session_id=sid,
            turn_id=snap["turn_id"],
            harness_name=snap["harness_name"],
            model=snap["model"],
            as_of=snap["as_of"],
            sources=snap["sources"],
            saved_at_iso=saved_at_iso,
        )
        raw_bytes = full_md.encode("utf-8")
        if len(raw_bytes) > MAX_LINKAGE_MARKDOWN_BYTES:
            raise HarnessRuntimeError(
                "文档体积超过 2MB 上限，请精简后再保存到知识库",
                "knowledge_document_too_large",
                413,
            )

        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        slug = _safe_slug(doc_title, fallback=scope)
        filename = f"fingpt-{scope}-{slug}-{sha256[:8]}.md"
        # WeKnoraClient.upload requires all metadata keys and values to be str.
        metadata: dict[str, str] = {
            "source": "fingpt_harness",
            "scope": str(scope),
            "session_id": str(sid),
            "turn_id": str(snap["turn_id"] or ""),
            "harness_id": str(snap["harness_id"]),
            "harness_name": str(snap["harness_name"]),
            "model": str(snap["model"]),
            "version": sha256[:12],
            "sha256": sha256,
            "source_count": str(len(snap["sources"])),
            "as_of": str(snap["as_of"] or ""),
            "saved_at": saved_at_iso,
        }

        try:
            uploaded = await client.upload(target_kb_id, filename, raw_bytes, metadata)
        except StoreError as exc:
            raise HarnessRuntimeError(
                "保存到知识库失败，请稍后重试或检查知识库连接",
                exc.code or "knowledge_upload_failed",
                exc.status if exc.status in {401, 403, 409, 413, 422, 502, 503, 504} else 502,
            ) from exc

        still_authorized = getattr(knowledge, "_still_authorized", None)
        if callable(still_authorized):
            try:
                await still_authorized(binding)
            except StoreError as exc:
                raise HarnessRuntimeError(
                    "知识库授权状态已变更，请重新验证后确认",
                    exc.code or "knowledge_binding_changed",
                    409,
                ) from exc

        doc_id = str(uploaded.get("id") or "") if isinstance(uploaded, dict) else ""
        log.info(
            "fingpt_linkage_saved_to_knowledge",
            session_id=sid,
            scope=scope,
            kb_id=target_kb_id,
            document_id=doc_id,
            sha256_prefix=sha256[:12],
        )
        return {
            "ok": True,
            "scope": scope,
            "session_id": sid,
            "turn_id": snap["turn_id"],
            "kb_id": target_kb_id,
            "document_id": doc_id,
            "title": doc_title,
            "filename": filename,
            "version": sha256[:12],
            "sha256": sha256,
            "size_bytes": len(raw_bytes),
            "saved_at": now,
            "settings_route": SETTINGS_KNOWLEDGE_ROUTE,
        }

    async def send_to_delivery(
        self,
        orchestrator: Any,
        research_service: Any,
        sid: str,
        *,
        channel_ids: list[str],
        turn_id: str | None = None,
        title: str | None = None,
        summary: str | None = None,
        attachment_format: Literal["none", "md", "docx", "pdf", "zip"] = "none",
    ) -> dict[str, Any]:
        """Dispatch FinGPT research report summary & artifact metadata to configured Delivery channels."""
        unique_ids = list(
            dict.fromkeys(str(cid).strip() for cid in channel_ids if str(cid).strip())
        )
        if not unique_ids or len(unique_ids) > 10:
            raise HarnessRuntimeError("请选择 1 至 10 个有效交付渠道", "invalid_channel_ids", 422)

        snap = _resolve_session_snapshot(
            orchestrator,
            sid,
            scope="report",
            turn_id=turn_id,
            title=title,
            markdown=summary if summary and summary.strip() else None,
        )
        final_summary = (
            str(summary).strip()[:2000]
            if summary and str(summary).strip()
            else _build_summary(snap["body"], max_len=1200)
        )
        if not final_summary:
            raise HarnessRuntimeError(
                "当前会话暂无可投递的研究摘要内容", "empty_delivery_summary", 422
            )

        channel_store = _resolve_delivery_channel_store(research_service)
        if channel_store is None:
            raise HarnessRuntimeError(
                "交付中心渠道服务未就绪", "delivery_channels_unavailable", 503
            )

        transport = (
            self._transport_factory(channel_store)
            if self._transport_factory is not None
            else DeliveryTransport(channel_store)
        )
        now = time.time()
        sent_at_iso = _utc_iso(now)
        artifact_meta = [
            {
                "name": str(f.get("name") or ""),
                "path": str(f.get("path") or ""),
                "size_bytes": int(f.get("size_bytes") or 0),
                "mime_type": str(f.get("mime_type") or ""),
            }
            for f in snap["artifact_files"][:20]
            if isinstance(f, dict) and f.get("path")
        ]

        event: dict[str, Any] = {
            "event_id": f"fingpt-deliv-{uuid.uuid4().hex}",
            "event_type": "fingpt.report.delivered",
            "status": "completed",
            "source": "fingpt_harness",
            "session_id": sid,
            "turn_id": snap["turn_id"],
            "title": snap["title"],
            "summary": f"【{snap['title']}】\n{final_summary}",
            "session_url": f"#/fingpt?view=ask&session={sid}&harness=1",
            "harness_id": snap["harness_id"],
            "harness_name": snap["harness_name"],
            "model": snap["model"],
            "source_count": len(snap["sources"]),
            "attachment_format": attachment_format,
            "attachment_export_path": (
                f"/api/research/fingpt-harness/sessions/{sid}/export"
                if attachment_format != "none"
                else None
            ),
            "artifacts": artifact_meta,
            "sent_at": sent_at_iso,
        }

        results: list[dict[str, Any]] = []
        for cid in unique_ids:
            try:
                channel = channel_store.get(cid)
            except (StoreError, AutomationError) as exc:
                results.append(
                    {
                        "channel_id": cid,
                        "channel_name": "",
                        "kind": "",
                        "status": "failed",
                        "error_code": exc.code or "delivery_channel_not_found",
                    }
                )
                continue

            ch_name = str(channel.get("name") or cid)
            ch_kind = str(channel.get("kind") or "")
            if not channel.get("enabled", True):
                results.append(
                    {
                        "channel_id": cid,
                        "channel_name": ch_name,
                        "kind": ch_kind,
                        "status": "failed",
                        "error_code": "delivery_channel_disabled",
                    }
                )
                continue

            try:
                await transport(channel, event)
                results.append(
                    {
                        "channel_id": cid,
                        "channel_name": ch_name,
                        "kind": ch_kind,
                        "status": "sent",
                        "error_code": None,
                    }
                )
            except (StoreError, AutomationError) as exc:
                log.warning(
                    "fingpt_linkage_delivery_channel_failed",
                    session_id=sid,
                    channel_kind=ch_kind,
                    error_code=exc.code,
                )
                results.append(
                    {
                        "channel_id": cid,
                        "channel_name": ch_name,
                        "kind": ch_kind,
                        "status": "failed",
                        "error_code": exc.code or "delivery_failed",
                    }
                )
            except Exception as exc:  # noqa: BLE001 - redact transport errors
                log.warning(
                    "fingpt_linkage_delivery_channel_failed",
                    session_id=sid,
                    channel_kind=ch_kind,
                    error_type=type(exc).__name__,
                )
                results.append(
                    {
                        "channel_id": cid,
                        "channel_name": ch_name,
                        "kind": ch_kind,
                        "status": "failed",
                        "error_code": "delivery_failed",
                    }
                )

        all_ok = bool(results) and all(item["status"] == "sent" for item in results)
        log.info(
            "fingpt_linkage_delivery_completed",
            session_id=sid,
            ok=all_ok,
            total=len(results),
            sent=sum(1 for item in results if item["status"] == "sent"),
            attachment_format=attachment_format,
        )
        return {
            "ok": all_ok,
            "results": results,
            "sent_at": now,
            "attachment_format": attachment_format,
        }

    def handoff_report_project(
        self,
        orchestrator: Any,
        research_service: Any,
        sid: str,
        *,
        workflow_id: str | None = None,
        turn_id: str | None = None,
        title: str | None = None,
        markdown: str | None = None,
        attach_workspace_charts: bool = False,
    ) -> dict[str, Any]:
        """Upload report resource to an existing Report Project or produce a draft handoff payload."""
        snap = _resolve_session_snapshot(
            orchestrator,
            sid,
            scope="report",
            turn_id=turn_id,
            title=title,
            markdown=markdown,
        )
        if not snap["body"]:
            raise HarnessRuntimeError(
                "当前会话暂无可关联到报告项目的研究正文", "empty_report_content", 422
            )

        now = time.time()
        now_iso = _utc_iso(now)
        raw_bytes = snap["body"].encode("utf-8")
        if len(raw_bytes) > MAX_LINKAGE_MARKDOWN_BYTES:
            raise HarnessRuntimeError("报告正文超过 2MB 上限", "report_handoff_too_large", 413)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        clean_wf_id = str(workflow_id).strip() if isinstance(workflow_id, str) else ""
        if clean_wf_id:
            manager = (
                getattr(research_service, "report_workflows", None) if research_service else None
            )
            if manager is None or not callable(getattr(manager, "upload_resource", None)):
                raise HarnessRuntimeError(
                    "报告项目工作流服务未就绪", "report_workflows_unavailable", 503
                )
            slug = _safe_slug(snap["title"], fallback="fingpt-report")
            rel_path = f"assets/fingpt-{slug}-{sha256[:8]}.md"
            try:
                uploaded_report = manager.upload_resource(clean_wf_id, rel_path, raw_bytes)
            except (WorkflowError, StoreError) as exc:
                raise HarnessRuntimeError(str(exc), exc.code, exc.status) from exc

            attached_charts: list[dict[str, Any]] = []
            if attach_workspace_charts:
                ws = SessionWorkspace(sid, orchestrator.store.directory(sid))
                for file_item in ws.list_files():
                    if len(attached_charts) >= MAX_LINKAGE_CHARTS:
                        break
                    rel = str(file_item.get("path") or "")
                    name = str(file_item.get("name") or "")
                    ext = Path(name).suffix.lower()
                    if not rel or ext not in CHART_EXTENSIONS:
                        continue
                    try:
                        safe_target = ws.resolve_safe_path(rel, must_exist=True)
                        chart_bytes = safe_target.read_bytes()
                    except (HarnessRuntimeError, OSError):
                        continue
                    if not chart_bytes or len(chart_bytes) > MAX_CHART_BYTES:
                        continue
                    chart_sha = hashlib.sha256(chart_bytes).hexdigest()[:8]
                    chart_slug = _safe_slug(Path(name).stem, fallback="chart", max_len=40)
                    chart_rel = f"assets/fingpt-charts/{chart_slug}-{chart_sha}{ext}"
                    try:
                        res = manager.upload_resource(clean_wf_id, chart_rel, chart_bytes)
                        attached_charts.append(res)
                    except (WorkflowError, StoreError) as exc:
                        log.warning(
                            "fingpt_linkage_report_chart_upload_skipped",
                            session_id=sid,
                            workflow_id=clean_wf_id,
                            error_code=exc.code,
                        )

            log.info(
                "fingpt_linkage_report_resource_uploaded",
                session_id=sid,
                workflow_id=clean_wf_id,
                charts_count=len(attached_charts),
            )
            return {
                "ok": True,
                "mode": "resource",
                "workflow_id": clean_wf_id,
                "target_route": f"#/reports/{clean_wf_id}",
                "resource": uploaded_report,
                "attached_charts": attached_charts,
                "sha256": sha256,
                "session_id": sid,
                "turn_id": snap["turn_id"],
            }

        draft_handoff = {
            "draft_id": f"fingpt-{sid[:8]}-{sha256[:8]}",
            "source": "fingpt_harness",
            "title": snap["title"],
            "target_kind": "fingpt_session",
            "target_id": sid,
            "symbol": snap["symbols"][0] if snap["symbols"] else None,
            "symbols": snap["symbols"],
            "markdown": snap["body"],
            "summary": _build_summary(snap["body"], max_len=360),
            "sections": _extract_headings(snap["body"]),
            "as_of_date": snap["as_of"],
            "generated_at": now_iso,
            "created_at": now_iso,
            "harness_id": snap["harness_id"],
            "harness_name": snap["harness_name"],
            "model": snap["model"],
            "source_count": len(snap["sources"]),
        }
        log.info("fingpt_linkage_report_draft_prepared", session_id=sid)
        return {
            "ok": True,
            "mode": "draft",
            "storage_key": REPORT_DRAFT_STORAGE_KEY,
            "target_route": REPORT_DRAFT_ROUTE,
            "draft_handoff": draft_handoff,
            "session_id": sid,
            "turn_id": snap["turn_id"],
        }

    def build_automation_prefill(
        self,
        orchestrator: Any,
        sid: str,
        *,
        turn_id: str | None = None,
        title: str | None = None,
        prompt: str | None = None,
        schedule_kind: Literal["daily", "weekly", "monthly", "once"] = "weekly",
    ) -> dict[str, Any]:
        """Strictly read-only Automation prefill payload; NEVER creates or mutates any schedule."""
        snap = _resolve_session_snapshot(
            orchestrator,
            sid,
            scope="report",
            turn_id=turn_id,
            title=title,
            markdown=prompt if prompt and prompt.strip() else None,
        )
        base_prompt = (
            str(prompt).strip()[:8000]
            if prompt and str(prompt).strip()
            else (snap["question"] or f"请继续跟踪研究「{snap['title']}」并汇总最新变化与风险。")
        )
        prefill_title = (
            str(title).strip()[:120]
            if title and str(title).strip()
            else f"定期跟踪：{snap['title']}"[:120]
        )
        symbols = _extract_symbols(prefill_title, base_prompt, *snap["symbols"])
        log.info(
            "fingpt_linkage_automation_prefill_built",
            session_id=sid,
            schedule_kind=schedule_kind,
            symbol_count=len(symbols),
        )
        return {
            "read_only": True,
            "created": False,
            "source_session_id": sid,
            "title": prefill_title,
            "prompt": base_prompt,
            "symbols": symbols,
            "schedule_hint": {
                "schedule_kind": schedule_kind,
                "timezone": "Asia/Shanghai",
                "time": "09:00",
                "weekday": 0,
            },
            "storage_key": AUTOMATION_PREFILL_STORAGE_KEY,
            "target_route": AUTOMATION_PREFILL_ROUTE,
        }

    @staticmethod
    async def dispatch_completion_notification(
        research_service: Any,
        *,
        session_id: str,
        title: str,
        summary: str = "",
        status: str = "completed",
        channel_ids: list[str] | tuple[str, ...] = (),
        harness_name: str = "",
        model: str = "",
        transport_factory: Callable[[Any], Any] | None = None,
    ) -> dict[str, Any]:
        """Explicit opt-in session completion notification delegating to module-level dispatcher."""
        return await dispatch_completion_notification(
            research_service,
            session_id=session_id,
            title=title,
            summary=summary,
            status=status,
            channel_ids=channel_ids,
            harness_name=harness_name,
            model=model,
            transport_factory=transport_factory,
        )


_COMPLETION_STATUS_LABELS: dict[str, str] = {
    "completed": "已完成",
    "failed": "执行失败",
    "error": "执行失败",
    "stopped": "已中断",
    "interrupted": "已中断",
}


async def dispatch_completion_notification(
    research_service: Any,
    *,
    session_id: str,
    title: str,
    summary: str = "",
    status: str = "completed",
    channel_ids: list[str] | tuple[str, ...] = (),
    harness_name: str = "",
    model: str = "",
    transport_factory: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """Dispatch explicit opt-in completion notification to Delivery channels without ever raising."""
    unique_ids = list(
        dict.fromkeys(str(cid).strip() for cid in (channel_ids or ()) if str(cid).strip())
    )[:10]
    clean_sid = str(session_id or "").strip()
    session_url = f"#/fingpt?view=ask&session={clean_sid}&harness=1"
    if not unique_ids:
        return {
            "ok": False,
            "skipped": True,
            "reason": "no_channels",
            "session_id": clean_sid,
            "session_url": session_url,
            "sent": 0,
            "total": 0,
            "results": [],
        }

    channel_store = _resolve_delivery_channel_store(research_service)
    if channel_store is None:
        log.warning(
            "fingpt_completion_notify_channels_unavailable",
            session_id=clean_sid,
            channel_count=len(unique_ids),
        )
        return {
            "ok": False,
            "skipped": True,
            "reason": "delivery_channels_unavailable",
            "session_id": clean_sid,
            "session_url": session_url,
            "sent": 0,
            "total": 0,
            "results": [],
        }

    try:
        transport = (
            transport_factory(channel_store)
            if transport_factory is not None
            else DeliveryTransport(channel_store)
        )
    except Exception as exc:  # noqa: BLE001 - never raise into turn runner
        log.warning(
            "fingpt_completion_notify_transport_init_failed",
            session_id=clean_sid,
            error_type=type(exc).__name__,
        )
        return {
            "ok": False,
            "skipped": True,
            "reason": "delivery_transport_unavailable",
            "session_id": clean_sid,
            "session_url": session_url,
            "sent": 0,
            "total": 0,
            "results": [],
        }

    now = time.time()
    sent_at_iso = _utc_iso(now)
    clean_title = str(title or "FinGPT 研究任务").strip()[:120] or "FinGPT 研究任务"
    norm_status = str(status or "completed").strip().lower() or "completed"
    status_label = _COMPLETION_STATUS_LABELS.get(norm_status, "已结束")
    concise_summary = (
        _build_summary(summary, max_len=600) or f"研究任务「{clean_title}」{status_label}。"
    )
    clean_harness = str(harness_name or "").strip()[:80]
    clean_model = str(model or "").strip()[:120]
    engine_line = (
        f"\n底座：{clean_harness}" + (f" / {clean_model}" if clean_model else "")
        if clean_harness or clean_model
        else ""
    )

    event: dict[str, Any] = {
        "event_id": f"fingpt-done-{uuid.uuid4().hex}",
        "event_type": (
            "fingpt.session.completed" if norm_status == "completed" else "fingpt.session.finished"
        ),
        "status": norm_status,
        "source": "fingpt_harness",
        "session_id": clean_sid,
        "title": clean_title,
        "summary": (
            f"【FinGPT 研究{status_label}】{clean_title}\n"
            f"{concise_summary}{engine_line}\n"
            f"查看详情：{session_url}"
        ),
        "session_url": session_url,
        "harness_name": clean_harness,
        "model": clean_model,
        "sent_at": sent_at_iso,
    }

    results: list[dict[str, Any]] = []
    for cid in unique_ids:
        try:
            channel = channel_store.get(cid)
        except (StoreError, AutomationError) as exc:
            results.append(
                {
                    "channel_id": cid,
                    "channel_name": "",
                    "kind": "",
                    "status": "failed",
                    "error_code": exc.code or "delivery_channel_not_found",
                }
            )
            continue
        except Exception as exc:  # noqa: BLE001 - never raise into turn runner
            log.warning(
                "fingpt_completion_notify_channel_lookup_failed",
                session_id=clean_sid,
                error_type=type(exc).__name__,
            )
            results.append(
                {
                    "channel_id": cid,
                    "channel_name": "",
                    "kind": "",
                    "status": "failed",
                    "error_code": "delivery_channel_lookup_failed",
                }
            )
            continue

        ch_name = str(channel.get("name") or cid)
        ch_kind = str(channel.get("kind") or "")
        if not channel.get("enabled", True):
            results.append(
                {
                    "channel_id": cid,
                    "channel_name": ch_name,
                    "kind": ch_kind,
                    "status": "failed",
                    "error_code": "delivery_channel_disabled",
                }
            )
            continue

        try:
            await transport(channel, event)
            results.append(
                {
                    "channel_id": cid,
                    "channel_name": ch_name,
                    "kind": ch_kind,
                    "status": "sent",
                    "error_code": None,
                }
            )
        except (StoreError, AutomationError) as exc:
            log.warning(
                "fingpt_completion_notify_channel_failed",
                session_id=clean_sid,
                channel_kind=ch_kind,
                error_code=exc.code,
            )
            results.append(
                {
                    "channel_id": cid,
                    "channel_name": ch_name,
                    "kind": ch_kind,
                    "status": "failed",
                    "error_code": exc.code or "delivery_failed",
                }
            )
        except Exception as exc:  # noqa: BLE001 - redact raw transport details & never raise
            log.warning(
                "fingpt_completion_notify_channel_failed",
                session_id=clean_sid,
                channel_kind=ch_kind,
                error_type=type(exc).__name__,
            )
            results.append(
                {
                    "channel_id": cid,
                    "channel_name": ch_name,
                    "kind": ch_kind,
                    "status": "failed",
                    "error_code": "delivery_failed",
                }
            )

    sent_count = sum(1 for item in results if item["status"] == "sent")
    all_ok = bool(results) and sent_count == len(results)
    log.info(
        "fingpt_completion_notify_finished",
        session_id=clean_sid,
        status=norm_status,
        ok=all_ok,
        sent=sent_count,
        total=len(results),
    )
    return {
        "ok": all_ok,
        "skipped": False,
        "session_id": clean_sid,
        "session_url": session_url,
        "sent": sent_count,
        "total": len(results),
        "results": results,
        "sent_at": now,
    }
