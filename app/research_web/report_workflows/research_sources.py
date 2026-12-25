"""Cross-module read-only research source aggregation for report creation."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import Request

from core.observability import get_logger

from ..datahub import pit_facade
from ..logic.storage import LogicStore
from ..store import StoreError
from ..strategy_validation.storage import StrategyStore
from .models import WorkflowError

log = get_logger(__name__)

ResearchSourceKind = Literal[
    "fingpt",
    "logic",
    "market",
    "intel",
    "strategy",
    "observation",
    "dossier",
    "strategy_run",
    "framework",
]

ALL_SOURCE_KINDS: tuple[ResearchSourceKind, ...] = (
    "fingpt",
    "logic",
    "market",
    "intel",
    "strategy",
    "observation",
    "dossier",
    "strategy_run",
    "framework",
)

SOURCE_KIND_LABELS: dict[str, str] = {
    "fingpt": "FinGPT 研究",
    "logic": "逻辑主线与标的",
    "market": "市场快照",
    "intel": "情报与日历",
    "strategy": "策略与土壤",
    "observation": "资产观察",
    "dossier": "研究档案",
    "strategy_run": "策略回测",
    "framework": "研究框架",
}

SOURCE_MODULES: dict[str, str] = {
    "fingpt": "fingpt",
    "logic": "logic",
    "market": "market",
    "intel": "intel",
    "strategy": "strategy",
    "observation": "asset_workspace",
    "dossier": "dossiers",
    "strategy_run": "strategy_validation",
    "framework": "frameworks",
}

_REGIME_LABELS: dict[str, str] = {
    "bull_main_wave": "主升浪（牛市）",
    "bubble_overheat": "泡沫过热",
    "rebound_rotation": "反弹轮动",
    "range_chop": "震荡整理",
    "sideways_rotation": "箱体轮动",
    "bear_defensive": "熊市防御",
    "bull": "牛市",
    "range": "震荡",
    "bear": "熊市防御",
}

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?i)\b(?:bearer|token|api[_-]?key|secret|password|passwd|cookie|authorization)\s*[:=]\s*[^\s,;\"']+"
    ),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"),
)

_SENSITIVE_KEY_WORDS: tuple[str, ...] = (
    "secret",
    "token",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "credential",
    "authorization",
    "cookie",
    "private_key",
)

_TEXT_ARTIFACT_SUFFIXES: frozenset[str] = frozenset({".md", ".txt", ".csv", ".json"})
_MAX_NEWS_CACHE_BYTES = 16 * 1024 * 1024
_MAX_ARTIFACT_PREVIEW_BYTES = 24 * 1024
_MAX_ARTIFACT_PREVIEW_CHARS = 4000


def _scrub_text(value: Any, *, max_len: int = 0) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    for pat in _SECRET_PATTERNS:
        text = pat.sub("[REDACTED]", text)
    if max_len > 0 and len(text) > max_len:
        return text[:max_len].rstrip() + "…"
    return text


def _sanitize_meta(value: Any, *, depth: int = 0) -> Any:
    if depth > 4:
        return None
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            lower = key.lower()
            if any(word in lower for word in _SENSITIVE_KEY_WORDS):
                continue
            sanitized = _sanitize_meta(v, depth=depth + 1)
            if sanitized is not None:
                out[key] = sanitized
        return out
    if isinstance(value, list):
        return [_sanitize_meta(item, depth=depth + 1) for item in value[:30]]
    if isinstance(value, str):
        return _scrub_text(value, max_len=300)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _scrub_text(value, max_len=200)


def _to_epoch(value: Any) -> float:
    if value is None or isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)) or value <= 0:
            return 0.0
        val = float(value)
        return val / 1000.0 if val > 1e12 else val
    text = str(value).strip()
    if not text:
        return 0.0
    try:
        num = float(text)
        if math.isfinite(num) and num > 0:
            return num / 1000.0 if num > 1e12 else num
    except ValueError:
        pass
    try:
        iso = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return max(0.0, dt.timestamp())
    except ValueError:
        return 0.0


def _to_float(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _build_item(
    *,
    kind: ResearchSourceKind,
    item_id: str,
    title: str,
    summary: str,
    updated_at: Any = 0,
    meta: dict[str, Any] | None = None,
    citation_hint: str = "",
    content_markdown: str | None = None,
) -> dict[str, Any]:
    clean_title = _scrub_text(title, max_len=180) or item_id
    clean_summary = _scrub_text(summary, max_len=320) or SOURCE_KIND_LABELS[kind]
    clean_hint = _scrub_text(citation_hint, max_len=200) or (
        f"{SOURCE_KIND_LABELS[kind]} · {clean_title}"
    )
    record: dict[str, Any] = {
        "kind": kind,
        "kind_label": SOURCE_KIND_LABELS[kind],
        "id": item_id,
        "title": clean_title,
        "summary": clean_summary,
        "updated_at": _to_epoch(updated_at),
        "source_module": SOURCE_MODULES[kind],
        "meta": _sanitize_meta(meta or {}),
        "citation_hint": clean_hint,
    }
    if content_markdown is not None:
        record["content_markdown"] = _scrub_text(content_markdown, max_len=12000)
    return record


def _safe_read_text(path: Path, *, max_bytes: int = _MAX_ARTIFACT_PREVIEW_BYTES) -> str:
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        with path.open("rb") as fh:
            raw = fh.read(max_bytes)
        return raw.decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def _collect_legacy_observations(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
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
            notes = str(row.get("notes") or "").strip()
            summary_parts = [
                str(row.get("asset_type") or "").strip(),
                f"已就绪模块：{len(ready_blocks)} 项" if ready_blocks else "",
                notes[:180],
            ]
            summary = " · ".join(part for part in summary_parts if part) or "资产观察记录"
            content_md: str | None = None
            if include_content:
                lines = [f"- 标的：{title}"]
                if row.get("asset_type"):
                    lines.append(f"- 资产类别：{row.get('asset_type')}")
                if ready_blocks:
                    lines.append(f"- 已就绪分析模块：{', '.join(ready_blocks[:12])}")
                if notes:
                    lines.append(f"- 观察笔记：{notes[:2000]}")
                content_md = "\n".join(lines)
            items.append(
                _build_item(
                    kind="observation",
                    item_id=obs_id,
                    title=title,
                    summary=summary,
                    updated_at=row.get("updated_at") or 0,
                    meta={
                        "symbol": symbol,
                        "asset_type": str(row.get("asset_type") or ""),
                        "ready_block_count": len(ready_blocks),
                    },
                    citation_hint=f"资产观察 · {title}",
                    content_markdown=content_md,
                )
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
    return items


def _collect_legacy_dossiers(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        dossiers_result = service.dossiers.list(include_archived=False, limit=40)
        for row in dossiers_result.get("items") or []:
            did = str(row.get("id") or "").strip()
            if not did:
                continue
            title = str(row.get("title") or row.get("name") or did).strip()
            summary_text = str(row.get("summary") or row.get("thesis") or "").strip()[:240]
            status = str(row.get("status") or "").strip()
            summary = " · ".join(part for part in (status, summary_text) if part) or "研究档案记录"
            subject = row.get("subject") if isinstance(row.get("subject"), dict) else {}
            content_md: str | None = None
            if include_content:
                lines = [f"- 档案标题：{title}", f"- 摘要：{summary}"]
                try:
                    detail = service.dossiers.get(did) if hasattr(service.dossiers, "get") else None
                    if isinstance(detail, dict):
                        records = detail.get("records") or []
                        for rec in records[:8]:
                            if not isinstance(rec, dict):
                                continue
                            rec_title = str(rec.get("title") or rec.get("kind") or "记录").strip()
                            rec_body = str(rec.get("body") or "").strip()[:600]
                            if rec_body:
                                lines.append(f"- {rec_title}：{rec_body}")
                except (
                    StoreError,
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    RuntimeError,
                ):
                    pass
                content_md = "\n".join(lines)
            items.append(
                _build_item(
                    kind="dossier",
                    item_id=did,
                    title=title,
                    summary=summary,
                    updated_at=row.get("updated_at") or 0,
                    meta={
                        "status": status,
                        "subject_key": str(subject.get("key") or ""),
                        "subject_label": str(subject.get("label") or ""),
                    },
                    citation_hint=f"研究档案 · {title}",
                    content_markdown=content_md,
                )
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
    return items


def _collect_legacy_strategy_runs(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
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
            summary = " · ".join(part for part in parts if part) or "策略验证回测记录"
            content_md: str | None = None
            if include_content:
                lines = [f"- 回测名称：{title}", f"- 概览：{summary}"]
                for mk in ("annual_return", "sharpe", "max_drawdown", "win_rate"):
                    if metrics.get(mk) is not None:
                        lines.append(f"- {mk}：{metrics.get(mk)}")
                content_md = "\n".join(lines)
            items.append(
                _build_item(
                    kind="strategy_run",
                    item_id=rid,
                    title=title,
                    summary=summary,
                    updated_at=row.get("updated_at") or row.get("created_at") or 0,
                    meta={
                        "status": str(row.get("status") or ""),
                        "start_date": str(row.get("start_date") or ""),
                        "end_date": str(row.get("end_date") or ""),
                    },
                    citation_hint=f"策略回测 · {title}",
                    content_markdown=content_md,
                )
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
    return items


def _collect_legacy_frameworks(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        catalog = service.frameworks.catalog()
        for row in (catalog.get("items") or [])[:40]:
            slug = str(row.get("slug") or row.get("id") or "").strip()
            if not slug:
                continue
            title = str(row.get("title") or row.get("name") or slug).strip()
            summary = str(row.get("summary") or row.get("description") or "").strip()[:240]
            content_md: str | None = None
            if include_content:
                content_md = f"- 研究框架：{title}\n- 说明：{summary or '研究框架快照'}"
            items.append(
                _build_item(
                    kind="framework",
                    item_id=slug,
                    title=title,
                    summary=summary or "研究框架快照",
                    updated_at=row.get("updated_at") or 0,
                    meta={"slug": slug},
                    citation_hint=f"研究框架 · {title}",
                    content_markdown=content_md,
                )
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


def _collect_fingpt_sources(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
    """Collect read-only FinGPT sessions, conclusions, workspace artifacts, and personal notes."""
    items: list[dict[str, Any]] = []
    store = getattr(service, "store", None)
    data = getattr(store, "data", None)
    if store is None or not isinstance(data, dict):
        return items

    try:
        raw_sessions = data.get("sessions")
        if isinstance(raw_sessions, dict):
            active_sessions = [
                row
                for row in raw_sessions.values()
                if isinstance(row, dict)
                and row.get("deleted_at") is None
                and not row.get("data_only")
                and not row.get("mcp_data_grant_id")
                and str(row.get("id") or "").strip()
            ]
            active_sessions.sort(key=lambda r: _to_epoch(r.get("updated_at")), reverse=True)
            artifact_count = 0
            for row in active_sessions[:25]:
                sid = str(row["id"]).strip()
                title = str(row.get("title") or f"研究会话 {sid[:8]}").strip()
                mode = str(row.get("mode") or "fingpt").strip()
                status = str(row.get("status") or "idle").strip()
                research_mode = str(row.get("research_mode") or "").strip()
                conclusion = str(
                    row.get("final_conclusion")
                    or row.get("conclusion")
                    or row.get("summary")
                    or row.get("last_answer")
                    or ""
                ).strip()

                output_files: list[dict[str, Any]] = []
                try:
                    if hasattr(store, "files"):
                        all_files = store.files(sid, read_only=True)
                        output_files = [
                            f
                            for f in all_files
                            if isinstance(f, dict) and f.get("kind") == "outputs"
                        ]
                except (StoreError, OSError, ValueError, TypeError):
                    output_files = []

                if not conclusion and output_files:
                    for ofile in output_files:
                        name_lower = str(ofile.get("name") or "").lower()
                        if Path(name_lower).suffix in {".md", ".txt"} and any(
                            k in name_lower for k in ("conclusion", "summary", "report", "note")
                        ):
                            try:
                                fpath = store.file_path(sid, str(ofile["id"]))
                                preview = _safe_read_text(fpath)
                                if preview:
                                    conclusion = preview[:2000]
                                    break
                            except (StoreError, OSError):
                                pass

                summary_parts = [
                    f"模式：{mode}" + (f"/{research_mode}" if research_mode else ""),
                    f"状态：{status}",
                    f"产出文件：{len(output_files)} 个" if output_files else "",
                    _scrub_text(conclusion, max_len=160) if conclusion else "",
                ]
                summary = " · ".join(p for p in summary_parts if p) or "FinGPT 研究会话"
                content_md: str | None = None
                if include_content:
                    lines = [
                        f"- 会话标题：{title}",
                        f"- 研究模式：{mode}" + (f" ({research_mode})" if research_mode else ""),
                        f"- 会话状态：{status}",
                    ]
                    if conclusion:
                        lines.append("#### 会话核心结论")
                        lines.append(_scrub_text(conclusion, max_len=_MAX_ARTIFACT_PREVIEW_CHARS))
                    if output_files:
                        names = ", ".join(str(f.get("name") or "") for f in output_files[:10])
                        lines.append(f"- 工作区产物：{names}")
                    content_md = "\n".join(lines)

                items.append(
                    _build_item(
                        kind="fingpt",
                        item_id=f"session:{sid}",
                        title=title,
                        summary=summary,
                        updated_at=row.get("updated_at") or 0,
                        meta={
                            "subkind": "session",
                            "session_id": sid,
                            "mode": mode,
                            "research_mode": research_mode,
                            "status": status,
                            "output_count": len(output_files),
                        },
                        citation_hint=f"FinGPT 会话 · {title}",
                        content_markdown=content_md,
                    )
                )

                for ofile in output_files:
                    if artifact_count >= 20:
                        break
                    fid = str(ofile.get("id") or "").strip()
                    fname = str(ofile.get("name") or "").strip()
                    if not fid or not fname:
                        continue
                    artifact_count += 1
                    mime = str(ofile.get("mime") or "application/octet-stream")
                    size = int(ofile.get("size") or 0)
                    art_content: str | None = None
                    if include_content:
                        suffix = Path(fname).suffix.lower()
                        if suffix in _TEXT_ARTIFACT_SUFFIXES:
                            try:
                                fpath = store.file_path(sid, fid)
                                preview = _safe_read_text(fpath)
                                art_content = (
                                    f"- 所属会话：{title}\n"
                                    f"- 工作区文件：{fname} ({mime}, {size} bytes)\n\n"
                                    f"{_scrub_text(preview, max_len=_MAX_ARTIFACT_PREVIEW_CHARS)}"
                                    if preview
                                    else f"- 工作区文件：{fname}（内容为空或不可预览）"
                                )
                            except (StoreError, OSError):
                                art_content = f"- 所属会话：{title}\n- 工作区文件：{fname}"
                        else:
                            art_content = (
                                f"- 所属会话：{title}\n"
                                f"- 工作区图表/附件：{fname} ({mime}, {size} bytes)"
                            )
                    items.append(
                        _build_item(
                            kind="fingpt",
                            item_id=f"artifact:{sid}:{fid}",
                            title=f"{title} / {fname}",
                            summary=f"FinGPT 工作区产物 · {fname} ({mime}, {size} B)",
                            updated_at=row.get("updated_at") or 0,
                            meta={
                                "subkind": "workspace_artifact",
                                "session_id": sid,
                                "file_id": fid,
                                "filename": fname,
                                "mime": mime,
                                "size": size,
                            },
                            citation_hint=f"FinGPT 工作区产物 · {fname}",
                            content_markdown=art_content,
                        )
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
        log.warning("report_sources_fingpt_sessions_unavailable", error_type=type(exc).__name__)

    try:
        raw_notes = data.get("asset_notes")
        if isinstance(raw_notes, dict):
            notes_list = [row for row in raw_notes.values() if isinstance(row, dict)]
            notes_list.sort(key=lambda r: _to_epoch(r.get("updated_at")), reverse=True)
            for note in notes_list[:20]:
                nid = str(note.get("id") or "").strip()
                text = _scrub_text(note.get("text") or "")
                if not nid or not text:
                    continue
                asset = str(note.get("asset") or "").strip()
                scope = str(note.get("scope") or "").strip()
                title = f"研究笔记 · {asset}" if asset else f"研究笔记 {nid[:8]}"
                content_md = (
                    f"- 关联标的：{asset or '通用'}\n"
                    + (f"- 范围：{scope}\n" if scope else "")
                    + f"- 笔记内容：\n{text[:_MAX_ARTIFACT_PREVIEW_CHARS]}"
                    if include_content
                    else None
                )
                items.append(
                    _build_item(
                        kind="fingpt",
                        item_id=f"note:{nid}",
                        title=title,
                        summary=text[:240],
                        updated_at=note.get("updated_at") or note.get("created_at") or 0,
                        meta={
                            "subkind": "work_note",
                            "note_id": nid,
                            "asset": asset,
                            "scope": scope,
                        },
                        citation_hint=f"个人研究笔记 · {asset or nid[:8]}",
                        content_markdown=content_md,
                    )
                )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        log.warning("report_sources_fingpt_notes_unavailable", error_type=type(exc).__name__)

    return items


def _collect_logic_sources(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
    """Collect read-only Logic OS active themes and target dossiers."""
    items: list[dict[str, Any]] = []
    storage: LogicStore | None = None
    logic_svc = getattr(service, "logic", None)
    if logic_svc is not None:
        candidate = getattr(logic_svc, "store", None) or getattr(logic_svc, "storage", None)
        if candidate is not None:
            db_path = getattr(candidate, "db_path", None)
            if db_path is None or Path(db_path).is_file():
                storage = candidate
    if storage is None:
        store = getattr(service, "store", None)
        root = getattr(store, "root", None)
        if root is not None:
            candidate_dir = Path(root) / "logic"
            if (candidate_dir / "logic.sqlite3").is_file():
                storage = LogicStore(candidate_dir)
    if storage is None:
        return items

    try:
        themes = storage.list_themes(include_archived=False)[:25]
        for theme in themes:
            slug = str(theme.get("slug") or "").strip()
            if not slug:
                continue
            name = str(theme.get("name") or slug).strip()
            domain = str(theme.get("domain") or "").strip()
            beta_stage = str(theme.get("beta_stage") or "").strip()
            pricing_stage = str(theme.get("pricing_power_stage") or "").strip()
            question = str(theme.get("question") or "").strip()
            val_anchor = str(theme.get("valuation_anchor") or "").strip()
            forb_anchor = str(theme.get("forbidden_anchor") or "").strip()
            sw1_list = [str(s) for s in (theme.get("sw1_industries") or []) if str(s).strip()]

            summary_parts = [
                domain,
                f"Beta阶段：{beta_stage}" if beta_stage else "",
                f"定价权：{pricing_stage}" if pricing_stage and pricing_stage != "unknown" else "",
                question[:140] if question else "",
            ]
            summary = " · ".join(p for p in summary_parts if p) or "Logic OS 活跃主线"

            content_md: str | None = None
            if include_content:
                lines = [
                    f"- 主线名称：{name}（{slug}）",
                    f"- 所属领域：{domain or '未分类'} ｜ Beta阶段：{beta_stage or '观察'}",
                ]
                if question:
                    lines.append(f"- 核心问题：{question}")
                if theme.get("beta_note"):
                    lines.append(f"- 周期备注：{theme.get('beta_note')}")
                if val_anchor:
                    lines.append(f"- 估值锚：{val_anchor}")
                if forb_anchor:
                    lines.append(f"- 禁用估值锚：{forb_anchor}")
                if sw1_list:
                    lines.append(f"- 关联申万一级行业：{', '.join(sw1_list[:10])}")
                try:
                    claims = storage.list_claims(
                        target_kind="theme",
                        target_id=slug,
                        status_in=("open", "overdue"),
                    )[:8]
                    if claims:
                        lines.append("#### 活跃论点与证伪点")
                        for cl in claims:
                            ck = str(cl.get("claim_kind") or "thesis")
                            ctitle = str(cl.get("title") or "").strip()
                            cbody = str(cl.get("body") or "").strip()[:300]
                            metric = str(cl.get("verify_metric") or "").strip()
                            bullet = f"- [{ck}] {ctitle}"
                            if cbody:
                                bullet += f"：{cbody}"
                            if metric:
                                bullet += f"（验证指标：{metric}）"
                            lines.append(bullet)
                except (StoreError, sqlite3.Error, OSError, ValueError, TypeError):
                    pass
                content_md = "\n".join(lines)

            items.append(
                _build_item(
                    kind="logic",
                    item_id=f"theme:{slug}",
                    title=f"主线：{name}",
                    summary=summary,
                    updated_at=theme.get("updated_at") or theme.get("created_at") or 0,
                    meta={
                        "subkind": "theme",
                        "slug": slug,
                        "domain": domain,
                        "beta_stage": beta_stage,
                        "pricing_power_stage": pricing_stage,
                        "sw1_industries": sw1_list[:10],
                        "revision": int(theme.get("revision") or 1),
                    },
                    citation_hint=f"Logic OS 活跃主线 · {name}",
                    content_markdown=content_md,
                )
            )
    except (StoreError, sqlite3.Error, OSError, ValueError, TypeError, AttributeError) as exc:
        log.warning("report_sources_logic_themes_unavailable", error_type=type(exc).__name__)

    try:
        entities = storage.list_entities(include_archived=False)[:25]
        for ent in entities:
            eid = str(ent.get("id") or "").strip()
            if not eid:
                continue
            symbol = str(ent.get("symbol") or "").strip()
            name = str(ent.get("name") or symbol or eid).strip()
            title = f"{name}（{symbol}）" if symbol and symbol not in name else name
            stage = str(ent.get("lifecycle_stage") or "").strip()
            verdict = str(ent.get("verdict_tier") or "").strip()
            theme_slug = str(ent.get("primary_theme_slug") or "").strip()
            summary_parts = [
                f"阶段：{stage}" if stage else "",
                f"结论层级：{verdict}" if verdict else "",
                f"主线：{theme_slug}" if theme_slug else "",
            ]
            summary = " · ".join(p for p in summary_parts if p) or "Logic OS 标的逻辑档案"

            content_md = None
            if include_content:
                lines = [f"- 标的：{title}"]
                if theme_slug:
                    lines.append(f"- 主归属主线：{theme_slug}")
                if stage or verdict:
                    lines.append(f"- 生命周期：{stage or '-'} ｜ 结论分级：{verdict or '-'}")
                red_team = ent.get("red_team_questions") or []
                if isinstance(red_team, list) and red_team:
                    lines.append("#### 红队质询与证伪清单")
                    for rq in red_team[:6]:
                        if isinstance(rq, dict):
                            qtext = str(rq.get("question") or rq.get("title") or "").strip()
                        else:
                            qtext = str(rq).strip()
                        if qtext:
                            lines.append(f"- {qtext}")
                try:
                    claims = storage.list_claims(
                        target_kind="entity",
                        target_id=eid,
                        status_in=("open", "overdue"),
                    )[:8]
                    if claims:
                        lines.append("#### 标的活跃逻辑记录")
                        for cl in claims:
                            ck = str(cl.get("claim_kind") or "thesis")
                            ctitle = str(cl.get("title") or "").strip()
                            cbody = str(cl.get("body") or "").strip()[:300]
                            lines.append(f"- [{ck}] {ctitle}" + (f"：{cbody}" if cbody else ""))
                except (StoreError, sqlite3.Error, OSError, ValueError, TypeError):
                    pass
                content_md = "\n".join(lines)

            items.append(
                _build_item(
                    kind="logic",
                    item_id=f"entity:{eid}",
                    title=title,
                    summary=summary,
                    updated_at=ent.get("updated_at") or ent.get("created_at") or 0,
                    meta={
                        "subkind": "entity_dossier",
                        "entity_id": eid,
                        "symbol": symbol,
                        "primary_theme_slug": theme_slug,
                        "lifecycle_stage": stage,
                        "verdict_tier": verdict,
                        "revision": int(ent.get("revision") or 1),
                    },
                    citation_hint=f"Logic OS 标的档案 · {title}",
                    content_markdown=content_md,
                )
            )
    except (StoreError, sqlite3.Error, OSError, ValueError, TypeError, AttributeError) as exc:
        log.warning("report_sources_logic_entities_unavailable", error_type=type(exc).__name__)

    return items


def _collect_market_sources(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
    """Collect read-only cached market snapshot, breadth, and cross-asset summaries."""
    items: list[dict[str, Any]] = []
    market_svc = getattr(service, "market", None)
    if market_svc is None or not hasattr(market_svc, "overview"):
        return items

    try:
        overview = market_svc.overview()
        if not isinstance(overview, dict):
            return items
        sections = overview.get("sections") or {}
        if not isinstance(sections, dict):
            return items
        mstate = overview.get("market_state") or {}
        ready_sections = {
            key: sec
            for key, sec in sections.items()
            if isinstance(sec, dict)
            and sec.get("status") in {"ready", "stale", "partial"}
            and (int(sec.get("row_count") or 0) > 0 or bool(sec.get("summary")))
        }
        if not ready_sections:
            return items

        trade_date = str(
            mstate.get("quote_trade_date") or mstate.get("trade_date") or "latest"
        ).strip()
        state_label = str(mstate.get("state") or "unknown").strip()
        quotes_sec = ready_sections.get("quotes") or {}
        quotes_summary = (
            quotes_sec.get("summary") if isinstance(quotes_sec.get("summary"), dict) else {}
        )
        indices_sec = (
            ready_sections.get("indices:terminal-v2") or ready_sections.get("indices") or {}
        )
        index_rows = [r for r in (indices_sec.get("rows") or []) if isinstance(r, dict)][:8]

        updated_ts = 0.0
        for sec in ready_sections.values():
            updated_ts = max(
                updated_ts,
                _to_epoch(sec.get("retrieved_at")),
                _to_epoch(sec.get("as_of")),
            )

        any_stale = any(bool(sec.get("stale")) for sec in ready_sections.values())

        breadth_parts: list[str] = []
        up_cnt = quotes_summary.get("up_count") or quotes_summary.get("advancing")
        down_cnt = quotes_summary.get("down_count") or quotes_summary.get("declining")
        if up_cnt is not None and down_cnt is not None:
            breadth_parts.append(f"上涨 {up_cnt} / 下跌 {down_cnt}")
        total_amt = _to_float(quotes_summary.get("total_amount") or quotes_summary.get("amount"))
        if total_amt is not None and total_amt > 0:
            amt_yi = total_amt / 1e8 if total_amt > 1e6 else total_amt
            breadth_parts.append(f"两市成交约 {amt_yi:.1f} 亿元")
        idx_snippets: list[str] = []
        for row in index_rows[:4]:
            iname = str(row.get("name") or row.get("symbol") or "").strip()
            chg = _to_float(row.get("change_pct") or row.get("pct_chg"))
            if iname and chg is not None:
                idx_snippets.append(f"{iname} {chg:+.2f}%")
            elif iname:
                idx_snippets.append(iname)

        summary_parts = [
            f"交易日：{trade_date}",
            f"市场状态：{state_label}",
            *breadth_parts,
            "、".join(idx_snippets) if idx_snippets else "",
        ]
        summary = " · ".join(p for p in summary_parts if p) or "最新市场盘面与广度快照"

        content_md: str | None = None
        if include_content:
            lines = [
                f"- 交易日期：{trade_date} ｜ 市场状态：{state_label}",
                f"- 已缓存行情分区：{', '.join(sorted(ready_sections.keys()))}",
            ]
            if breadth_parts:
                lines.append(f"- 市场广度与成交：{'；'.join(breadth_parts)}")
            if index_rows:
                lines.append("#### 主要指数表现")
                for row in index_rows:
                    iname = str(row.get("name") or row.get("symbol") or "").strip()
                    close = _to_float(row.get("close") or row.get("price") or row.get("last"))
                    chg = _to_float(row.get("change_pct") or row.get("pct_chg"))
                    parts = [iname]
                    if close is not None:
                        parts.append(f"点位 {close:.2f}")
                    if chg is not None:
                        parts.append(f"涨跌幅 {chg:+.2f}%")
                    lines.append("- " + " ｜ ".join(parts))
            content_md = "\n".join(lines)

        items.append(
            _build_item(
                kind="market",
                item_id=f"snapshot:overview:{trade_date}",
                title=f"市场盘面与广度快照（{trade_date}）",
                summary=summary,
                updated_at=updated_ts,
                meta={
                    "subkind": "market_snapshot",
                    "trade_date": trade_date,
                    "market_state": state_label,
                    "sections": sorted(ready_sections.keys()),
                    "stale": any_stale,
                },
                citation_hint=f"市场模块快照 · {trade_date}",
                content_markdown=content_md,
            )
        )

        # Cross-asset / industry / breadth analysis summary (bounded cache only)
        global_sec = ready_sections.get("indices:global-v1") or {}
        global_rows = [r for r in (global_sec.get("rows") or []) if isinstance(r, dict)][:10]
        ind_sec = ready_sections.get("industry") or {}
        ind_rows = [r for r in (ind_sec.get("rows") or []) if isinstance(r, dict)][:10]
        analysis_data: dict[str, Any] = {}
        if hasattr(market_svc, "analysis"):
            try:
                raw_analysis = market_svc.analysis(horizon="swing")
                if isinstance(raw_analysis, dict):
                    analysis_data = raw_analysis
            except Exception as exc:  # noqa: BLE001
                log.debug("report_sources_market_analysis_skipped", error_type=type(exc).__name__)

        axes = analysis_data.get("axes") if isinstance(analysis_data.get("axes"), dict) else {}
        if global_rows or ind_rows or axes:
            cross_parts: list[str] = []
            if global_rows:
                top_global = [
                    (
                        f"{r.get('name') or r.get('symbol')} {_to_float(r.get('change_pct') or r.get('pct_chg')):+.2f}%"
                        if _to_float(r.get("change_pct") or r.get("pct_chg")) is not None
                        else str(r.get("name") or r.get("symbol"))
                    )
                    for r in global_rows[:3]
                ]
                cross_parts.append("跨资产：" + "、".join(top_global))
            if ind_rows:
                top_ind = [
                    str(r.get("name") or r.get("sector") or "")
                    for r in ind_rows[:3]
                    if r.get("name") or r.get("sector")
                ]
                if top_ind:
                    cross_parts.append("板块：" + "、".join(top_ind))
            breadth_axis = axes.get("breadth") if isinstance(axes.get("breadth"), dict) else {}
            if breadth_axis.get("score") is not None:
                cross_parts.append(f"广度评分 {breadth_axis.get('score')}")

            cross_md: str | None = None
            if include_content:
                lines = [f"- 快照交易日：{trade_date}"]
                if global_rows:
                    lines.append("#### 跨资产锚点")
                    for row in global_rows[:8]:
                        gname = str(row.get("name") or row.get("symbol") or "").strip()
                        chg = _to_float(row.get("change_pct") or row.get("pct_chg"))
                        lines.append(f"- {gname}：{chg:+.2f}%" if chg is not None else f"- {gname}")
                if ind_rows:
                    lines.append("#### 行业板块快照")
                    for row in ind_rows[:8]:
                        sname = str(row.get("name") or row.get("sector") or "").strip()
                        chg = _to_float(row.get("change_pct") or row.get("pct_chg"))
                        lines.append(f"- {sname}：{chg:+.2f}%" if chg is not None else f"- {sname}")
                if axes:
                    lines.append("#### 市场广度与情绪诊断")
                    for ax_key, ax_val in list(axes.items())[:6]:
                        if isinstance(ax_val, dict) and ax_val.get("score") is not None:
                            lines.append(
                                f"- {ax_key}：score={ax_val.get('score')} ({ax_val.get('status') or 'ok'})"
                            )
                cross_md = "\n".join(lines)

            items.append(
                _build_item(
                    kind="market",
                    item_id=f"snapshot:cross_asset:{trade_date}",
                    title=f"跨资产与板块广度汇总（{trade_date}）",
                    summary=" · ".join(cross_parts) or "跨资产锚点与板块轮动缓存摘要",
                    updated_at=updated_ts,
                    meta={
                        "subkind": "cross_asset_summary",
                        "trade_date": trade_date,
                        "horizon": "swing",
                        "global_count": len(global_rows),
                        "industry_count": len(ind_rows),
                        "stale": any_stale,
                    },
                    citation_hint=f"市场跨资产汇总 · {trade_date}",
                    content_markdown=cross_md,
                )
            )
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        log.warning("report_sources_market_unavailable", error_type=type(exc).__name__)

    return items


def _collect_intel_sources(service: Any, *, include_content: bool) -> list[dict[str, Any]]:
    """Collect read-only saved/recent insights, news items, and calendar events.

    Every item explicitly tags ``meta["source_kind"]`` as either
    ``"knowledge_original"`` or ``"capture_snapshot"``.
    """
    items: list[dict[str, Any]] = []
    store = getattr(service, "store", None)
    root = getattr(store, "root", None)

    # 1. Knowledge originals (local content-addressed evidence store)
    knowledge = getattr(service, "knowledge", None)
    kstore = getattr(knowledge, "store", None)
    if kstore is not None and hasattr(kstore, "records"):
        try:
            for idx, rec in enumerate(kstore.records("evidence")):
                if idx >= 15:
                    break
                if not isinstance(rec, dict):
                    continue
                rec_id = str(rec.get("id") or rec.get("manifest_sha256") or "").strip()
                if not rec_id:
                    continue
                docs = rec.get("documents") if isinstance(rec.get("documents"), list) else []
                first_doc = docs[0] if docs and isinstance(docs[0], dict) else {}
                title = str(
                    rec.get("title")
                    or first_doc.get("title")
                    or first_doc.get("filename")
                    or rec.get("query")
                    or f"知识库原件 {rec_id[:10]}"
                ).strip()
                excerpt = str(
                    rec.get("summary") or rec.get("excerpt") or first_doc.get("excerpt") or ""
                ).strip()
                summary = (
                    f"[知识库原件] {excerpt[:200]}"
                    if excerpt
                    else f"[知识库原件] 共 {len(docs) or 1} 份归档原件"
                )
                content_md: str | None = None
                if include_content:
                    lines = [
                        "- 来源类型：知识库原件（knowledge_original）",
                        f"- 标题：{title}",
                        f"- 清单校验摘要：{rec_id[:16]}",
                    ]
                    if excerpt:
                        lines.append(f"- 摘录：{excerpt[:2000]}")
                    for doc in docs[:5]:
                        if isinstance(doc, dict):
                            dtitle = str(doc.get("title") or doc.get("filename") or "").strip()
                            if dtitle:
                                lines.append(f"- 原件文档：{dtitle}")
                    content_md = "\n".join(lines)
                items.append(
                    _build_item(
                        kind="intel",
                        item_id=f"knowledge:{rec_id}",
                        title=title,
                        summary=summary,
                        updated_at=rec.get("updated_at") or rec.get("created_at") or 0,
                        meta={
                            "subkind": "knowledge_evidence",
                            "source_kind": "knowledge_original",
                            "document_count": len(docs),
                            "manifest_sha256": rec_id,
                        },
                        citation_hint=f"知识库原件 · {title}",
                        content_markdown=content_md,
                    )
                )
        except (StoreError, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            log.warning("report_sources_intel_knowledge_unavailable", error_type=type(exc).__name__)

    # 2. Recent News Center cached items (capture_snapshot)
    if root is not None:
        cache_path = Path(root) / "discovery" / "news-center-cache.json"
        try:
            if (
                cache_path.is_file()
                and not cache_path.is_symlink()
                and cache_path.stat().st_size <= _MAX_NEWS_CACHE_BYTES
            ):
                payload = json.loads(cache_path.read_text(encoding="utf-8"))
                raw_news = payload.get("items") if isinstance(payload, dict) else []
                if isinstance(raw_news, list):
                    news_rows = [r for r in raw_news if isinstance(r, dict) and r.get("id")]
                    news_rows.sort(
                        key=lambda r: _to_epoch(r.get("ts") or r.get("published_at")), reverse=True
                    )
                    for row in news_rows[:15]:
                        nid = str(row["id"]).strip()
                        title = str(row.get("title") or row.get("headline") or nid).strip()
                        channel = str(
                            row.get("source_label")
                            or row.get("source")
                            or row.get("channel")
                            or "情报快讯"
                        ).strip()
                        category = str(row.get("category") or "").strip()
                        body = str(
                            row.get("summary") or row.get("content") or row.get("snippet") or ""
                        ).strip()
                        summary = " · ".join(
                            p
                            for p in (
                                "[抓取快照]",
                                channel,
                                category,
                                body[:160] if body else "",
                            )
                            if p
                        )
                        content_md = None
                        if include_content:
                            lines = [
                                "- 来源类型：资讯抓取快照（capture_snapshot）",
                                f"- 来源渠道：{channel}"
                                + (f" ｜ 分类：{category}" if category else ""),
                                f"- 标题：{title}",
                            ]
                            if body:
                                lines.append(f"- 正文摘要：{body[:2000]}")
                            content_md = "\n".join(lines)
                        items.append(
                            _build_item(
                                kind="intel",
                                item_id=f"news:{nid}",
                                title=title,
                                summary=summary,
                                updated_at=row.get("ts") or row.get("published_at") or 0,
                                meta={
                                    "subkind": "news",
                                    "source_kind": "capture_snapshot",
                                    "channel": channel,
                                    "category": category,
                                },
                                citation_hint=f"情报快讯（抓取快照） · {channel}",
                                content_markdown=content_md,
                            )
                        )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning("report_sources_intel_news_unavailable", error_type=type(exc).__name__)

    # 3. Cached DataHub discovery insights & calendar snapshots (capture_snapshot)
    datahub = getattr(service, "datahub", None)
    snapshots = getattr(datahub, "snapshots", None)
    if snapshots is not None and hasattr(snapshots, "ids") and hasattr(snapshots, "read"):
        # 3a. Saved/cached discovery research insights
        try:
            disc_ids = list(snapshots.ids("discovery"))
            insight_added = 0
            for did in reversed(disc_ids[-20:]):
                if insight_added >= 10:
                    break
                try:
                    manifest = json.loads(snapshots.read("discovery", did, "manifest.json"))
                    if not isinstance(manifest, dict):
                        continue
                    if manifest.get("status") not in {"snapshot", "complete", "partial"}:
                        continue
                    rows = json.loads(snapshots.read("discovery", did, "rows.json"))
                    if not isinstance(rows, list):
                        continue
                except (StoreError, OSError, ValueError, TypeError):
                    continue
                retrieved_at = manifest.get("retrieved_at") or 0
                tool_name = str((manifest.get("query") or {}).get("tool") or "discovery")
                for row_idx, row in enumerate(rows[:3]):
                    if insight_added >= 10 or not isinstance(row, dict):
                        break
                    rtitle = str(
                        row.get("title")
                        or row.get("report_title")
                        or row.get("headline")
                        or row.get("name")
                        or ""
                    ).strip()
                    if not rtitle:
                        continue
                    insight_added += 1
                    rsource = str(
                        row.get("source")
                        or row.get("org_name")
                        or row.get("institution")
                        or tool_name
                    ).strip()
                    rbody = str(
                        row.get("summary") or row.get("abstract") or row.get("content") or ""
                    ).strip()
                    pub_at = row.get("published_at") or row.get("publish_date") or retrieved_at
                    content_md = None
                    if include_content:
                        lines = [
                            "- 来源类型：研究洞察抓取快照（capture_snapshot）",
                            f"- 机构/工具：{rsource}",
                            f"- 标题：{rtitle}",
                        ]
                        if rbody:
                            lines.append(f"- 内容摘录：{rbody[:2000]}")
                        content_md = "\n".join(lines)
                    items.append(
                        _build_item(
                            kind="intel",
                            item_id=f"insight:{did}:{row_idx}",
                            title=rtitle,
                            summary=f"[抓取快照] {rsource}"
                            + (f" · {rbody[:160]}" if rbody else ""),
                            updated_at=pub_at,
                            meta={
                                "subkind": "research_insight",
                                "source_kind": "capture_snapshot",
                                "dataset_id": str(did),
                                "source": rsource,
                            },
                            citation_hint=f"情报研报（抓取快照） · {rsource}",
                            content_markdown=content_md,
                        )
                    )
        except (StoreError, OSError, ValueError, TypeError, AttributeError) as exc:
            log.warning("report_sources_intel_insights_unavailable", error_type=type(exc).__name__)

        # 3b. Cached calendar events
        try:
            cal_ids = list(snapshots.ids("calendar"))
            cal_added = 0
            for did in reversed(cal_ids[-10:]):
                if cal_added >= 12:
                    break
                try:
                    manifest = json.loads(snapshots.read("calendar", did, "manifest.json"))
                    if not isinstance(manifest, dict):
                        continue
                    if manifest.get("status") not in {"snapshot", "complete", "partial"}:
                        continue
                    rows = json.loads(snapshots.read("calendar", did, "rows.json"))
                    if not isinstance(rows, list):
                        continue
                except (StoreError, OSError, ValueError, TypeError):
                    continue
                retrieved_at = manifest.get("retrieved_at") or 0
                for row_idx, row in enumerate(rows[:6]):
                    if cal_added >= 12 or not isinstance(row, dict):
                        break
                    etitle = str(
                        row.get("title") or row.get("event") or row.get("indicator") or ""
                    ).strip()
                    if not etitle:
                        continue
                    cal_added += 1
                    edate = str(
                        row.get("event_date") or row.get("date") or row.get("time") or ""
                    ).strip()
                    country = str(row.get("country") or row.get("region") or "").strip()
                    importance = str(row.get("importance") or row.get("impact") or "").strip()
                    actual = row.get("actual")
                    forecast = row.get("forecast")
                    previous = row.get("previous")
                    vals = [
                        f"实际 {actual}" if actual not in (None, "") else "",
                        f"预期 {forecast}" if forecast not in (None, "") else "",
                        f"前值 {previous}" if previous not in (None, "") else "",
                    ]
                    val_str = " / ".join(v for v in vals if v)
                    summary = " · ".join(
                        p for p in ("[抓取快照]", edate, country, importance, val_str) if p
                    )
                    content_md = None
                    if include_content:
                        lines = [
                            "- 来源类型：财经日历抓取快照（capture_snapshot）",
                            f"- 事件：{etitle}",
                            f"- 时间：{edate or '-'} ｜ 地区：{country or '-'} ｜ 重要度：{importance or '-'}",
                        ]
                        if val_str:
                            lines.append(f"- 指标数值：{val_str}")
                        content_md = "\n".join(lines)
                    items.append(
                        _build_item(
                            kind="intel",
                            item_id=f"calendar:{did}:{row_idx}",
                            title=f"{edate} {etitle}".strip() if edate else etitle,
                            summary=summary or "[抓取快照] 财经日历事件",
                            updated_at=edate or retrieved_at,
                            meta={
                                "subkind": "calendar_event",
                                "source_kind": "capture_snapshot",
                                "dataset_id": str(did),
                                "event_date": edate,
                                "country": country,
                                "importance": importance,
                            },
                            citation_hint=f"财经日历（抓取快照） · {edate or etitle}",
                            content_markdown=content_md,
                        )
                    )
        except (StoreError, OSError, ValueError, TypeError, AttributeError) as exc:
            log.warning("report_sources_intel_calendar_unavailable", error_type=type(exc).__name__)

    return items


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {str(c["name"]) for c in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _normalize_holding_direction(action: Any) -> str:
    raw = str(action or "").strip().lower()
    if raw in {"sell", "short", "reduce", "trim", "hedge"}:
        return "short"
    if raw in {"watch", "skip", "observe", "hold_watch"}:
        return "watch"
    return "long"


def _direction_label(direction: str) -> str:
    if direction == "short":
        return "减仓/防御"
    if direction == "watch":
        return "观察"
    return "多头"


def _collect_strategy_pit_sources(*, include_content: bool) -> list[dict[str, Any]]:
    """Read-only PIT cockpit soil, SW 31 rotation, and desensitized active holdings.

    Strictly uses ``pit_lake.open_readonly`` (``sqlite3 mode=ro``), zero
    ``research_engine`` imports, and silently degrades to ``[]`` whenever
    WorkDisk / the PIT lake is unmounted, denied, or unreadable.
    """
    items: list[dict[str, Any]] = []
    try:
        lake_root = pit_facade.select_root()
        db_path = lake_root / pit_facade.DB
        if not db_path.is_file():
            return []
    except (pit_facade.LakeDenied, OSError, ValueError) as exc:
        log.debug("report_sources_strategy_pit_unavailable", error_type=type(exc).__name__)
        return []

    try:
        with pit_facade.open_readonly(db_path) as conn:
            # 1. PIT Cockpit Overview (Five-State Soil + Allocation Weights %)
            if _table_exists(conn, "market_regime_daily"):
                reg = conn.execute(
                    "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if reg is not None:
                    reg_cols = set(reg.keys())
                    as_of = str(reg["trade_date"])
                    regime_raw = str(reg["regime_label"] or "unknown")
                    regime_cn = _REGIME_LABELS.get(regime_raw, regime_raw)
                    trend_score = (
                        _to_float(reg["trend_score"]) if "trend_score" in reg_cols else None
                    )
                    bubble_score = (
                        _to_float(reg["bubble_temp_score"])
                        if "bubble_temp_score" in reg_cols
                        else None
                    )
                    breadth_score = (
                        _to_float(reg["breadth_score"]) if "breadth_score" in reg_cols else None
                    )
                    sentiment_phase = (
                        str(reg["sentiment_phase"] or "").strip()
                        if "sentiment_phase" in reg_cols
                        else ""
                    )

                    weights_pct: dict[str, float] = {}
                    if _table_exists(conn, "macro_allocation_signals"):
                        sig_cols = _table_columns(conn, "macro_allocation_signals")
                        wcols = [
                            c
                            for c in ("equity_weight", "bond_weight", "gold_weight", "cash_weight")
                            if c in sig_cols
                        ]
                        if wcols:
                            sig = conn.execute(
                                f"SELECT trade_date, {', '.join(wcols)} FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
                            ).fetchone()
                            if sig is not None:
                                for c in wcols:
                                    val = _to_float(sig[c])
                                    if val is not None:
                                        pct = round(val * 100.0, 1) if val <= 1.0 else round(val, 1)
                                        weights_pct[c] = pct

                    parts = [
                        f"五态土壤：{regime_cn}",
                        f"趋势分 {trend_score:.1f}" if trend_score is not None else "",
                        f"广度分 {breadth_score:.1f}" if breadth_score is not None else "",
                        f"泡沫温度 {bubble_score:.1f}" if bubble_score is not None else "",
                        f"情绪阶段：{sentiment_phase}" if sentiment_phase else "",
                    ]
                    if weights_pct:
                        wstr = " / ".join(
                            f"{label} {weights_pct[col]}%"
                            for col, label in (
                                ("equity_weight", "权益"),
                                ("bond_weight", "债券"),
                                ("gold_weight", "黄金"),
                                ("cash_weight", "现金"),
                            )
                            if col in weights_pct
                        )
                        if wstr:
                            parts.append(f"配置比例：{wstr}")

                    content_md: str | None = None
                    if include_content:
                        lines = [
                            f"- 截至日期：{as_of}",
                            f"- 市场土壤状态：{regime_cn}（{regime_raw}）",
                        ]
                        if trend_score is not None:
                            lines.append(f"- 趋势得分：{trend_score:.2f}")
                        if breadth_score is not None:
                            lines.append(f"- 市场广度得分：{breadth_score:.2f}")
                        if bubble_score is not None:
                            lines.append(f"- 泡沫温度得分：{bubble_score:.2f}")
                        if sentiment_phase:
                            lines.append(f"- 情绪周期：{sentiment_phase}")
                        if weights_pct:
                            lines.append("#### 宏观大类配置建议（比例，不含金额）")
                            for col, label in (
                                ("equity_weight", "权益"),
                                ("bond_weight", "债券"),
                                ("gold_weight", "黄金"),
                                ("cash_weight", "现金"),
                            ):
                                if col in weights_pct:
                                    lines.append(f"- {label}：{weights_pct[col]}%")
                        content_md = "\n".join(lines)

                    items.append(
                        _build_item(
                            kind="strategy",
                            item_id=f"pit:soil:{as_of}",
                            title=f"PIT 市场土壤与宏观配置（{as_of}）",
                            summary=" · ".join(p for p in parts if p),
                            updated_at=as_of,
                            meta={
                                "subkind": "pit_soil",
                                "as_of_date": as_of,
                                "regime_label": regime_raw,
                                "regime_label_cn": regime_cn,
                                "sentiment_phase": sentiment_phase,
                                "allocation_weights_pct": weights_pct,
                            },
                            citation_hint=f"策略 PIT 驾驶舱（五态土壤） · {as_of}",
                            content_markdown=content_md,
                        )
                    )

            # 2. SW 31 Industries Rotation Summary
            if _table_exists(conn, "index_daily_bars"):
                bar_rows = conn.execute("""
                    SELECT symbol, name, trade_date, close
                    FROM index_daily_bars
                    WHERE kind = 'sw1'
                    ORDER BY symbol ASC, trade_date DESC
                    """).fetchall()
                by_sym: dict[str, list[sqlite3.Row]] = {}
                for r in bar_rows:
                    lst = by_sym.setdefault(str(r["symbol"]), [])
                    if len(lst) < 25:
                        lst.append(r)

                rot_scores: dict[str, dict[str, float | None]] = {}
                if _table_exists(conn, "rotation_signals_daily"):
                    rcols = _table_columns(conn, "rotation_signals_daily")
                    comp_expr = (
                        "composite_score"
                        if "composite_score" in rcols
                        else "NULL AS composite_score"
                    )
                    rot_rows = conn.execute(f"""
                        SELECT trade_date, target_code, odds_score, trend_score, crowding_score, {comp_expr}
                        FROM rotation_signals_daily
                        ORDER BY trade_date DESC
                        LIMIT 200
                        """).fetchall()
                    for rr in rot_rows:
                        code = str(rr["target_code"] or "").strip()
                        if code and code not in rot_scores:
                            rot_scores[code] = {
                                "odds_score": _to_float(rr["odds_score"]),
                                "trend_score": _to_float(rr["trend_score"]),
                                "crowding_score": _to_float(rr["crowding_score"]),
                                "composite_score": _to_float(rr["composite_score"]),
                            }

                sw_stats: list[dict[str, Any]] = []
                sw_as_of = ""
                for sym, lst in by_sym.items():
                    closes = [_to_float(x["close"]) for x in lst]
                    valid_closes = [c for c in closes if c is not None and c > 0]
                    if not valid_closes:
                        continue
                    dt = str(lst[0]["trade_date"])
                    sw_as_of = max(sw_as_of, dt)
                    c0 = valid_closes[0]
                    ret_5d = (
                        round((c0 / valid_closes[5] - 1.0) * 100.0, 2)
                        if len(valid_closes) > 5
                        else None
                    )
                    ret_20d = (
                        round((c0 / valid_closes[20] - 1.0) * 100.0, 2)
                        if len(valid_closes) > 20
                        else None
                    )
                    sc = rot_scores.get(sym) or {}
                    sw_stats.append(
                        {
                            "symbol": sym,
                            "name": str(lst[0]["name"] or sym),
                            "ret_5d": ret_5d,
                            "ret_20d": ret_20d,
                            "composite_score": sc.get("composite_score"),
                        }
                    )

                if sw_stats:
                    sw_stats.sort(
                        key=lambda x: (
                            x["ret_20d"] is None,
                            -(x["ret_20d"] or 0.0),
                            x["name"],
                        )
                    )
                    leaders = sw_stats[:5]
                    laggards = list(reversed(sw_stats[-5:])) if len(sw_stats) >= 5 else []
                    lead_str = "、".join(
                        (
                            f"{x['name']}({x['ret_20d']:+.1f}%)"
                            if x["ret_20d"] is not None
                            else x["name"]
                        )
                        for x in leaders[:3]
                    )
                    lag_str = "、".join(
                        (
                            f"{x['name']}({x['ret_20d']:+.1f}%)"
                            if x["ret_20d"] is not None
                            else x["name"]
                        )
                        for x in laggards[:3]
                    )
                    summary = f"覆盖 {len(sw_stats)} 个申万一级行业 · 20日领涨：{lead_str}" + (
                        f" · 靠后：{lag_str}" if lag_str else ""
                    )
                    content_md = None
                    if include_content:
                        lines = [
                            f"- 截至日期：{sw_as_of} ｜ 覆盖行业数：{len(sw_stats)}",
                            "#### 20日领涨行业（Top 5）",
                        ]
                        for row in leaders:
                            r5 = f"{row['ret_5d']:+.2f}%" if row["ret_5d"] is not None else "-"
                            r20 = f"{row['ret_20d']:+.2f}%" if row["ret_20d"] is not None else "-"
                            lines.append(
                                f"- {row['name']}（{row['symbol']}）：5日 {r5} ｜ 20日 {r20}"
                            )
                        if laggards:
                            lines.append("#### 20日靠后行业（Bottom 5）")
                            for row in laggards:
                                r5 = f"{row['ret_5d']:+.2f}%" if row["ret_5d"] is not None else "-"
                                r20 = (
                                    f"{row['ret_20d']:+.2f}%" if row["ret_20d"] is not None else "-"
                                )
                                lines.append(
                                    f"- {row['name']}（{row['symbol']}）：5日 {r5} ｜ 20日 {r20}"
                                )
                        content_md = "\n".join(lines)
                    items.append(
                        _build_item(
                            kind="strategy",
                            item_id=f"pit:sw31:{sw_as_of or 'latest'}",
                            title=f"申万 31 行业轮动摘要（{sw_as_of or '最新'}）",
                            summary=summary,
                            updated_at=sw_as_of,
                            meta={
                                "subkind": "sw31_rotation",
                                "as_of_date": sw_as_of,
                                "industry_count": len(sw_stats),
                                "leaders": [
                                    {
                                        "symbol": x["symbol"],
                                        "name": x["name"],
                                        "ret_20d": x["ret_20d"],
                                    }
                                    for x in leaders
                                ],
                                "laggards": [
                                    {
                                        "symbol": x["symbol"],
                                        "name": x["name"],
                                        "ret_20d": x["ret_20d"],
                                    }
                                    for x in laggards
                                ],
                            },
                            citation_hint=f"策略申万行业轮动 · {sw_as_of or '最新'}",
                            content_markdown=content_md,
                        )
                    )

            # 3. DESENSITIZED Active Holdings Summary (symbol / name / direction ONLY)
            if _table_exists(conn, "trade_decision_journal"):
                has_dim = _table_exists(conn, "dim_assets")
                if has_dim:
                    j_rows = conn.execute("""
                        SELECT j.symbol, COALESCE(d.name, j.symbol) AS name,
                               j.action, j.trade_date, j.snapshot_7d_json
                        FROM trade_decision_journal j
                        LEFT JOIN dim_assets d ON d.symbol = j.symbol AND d.asset_type = 'stock'
                        ORDER BY j.trade_date DESC, j.created_at DESC
                        LIMIT 100
                        """).fetchall()
                else:
                    j_rows = conn.execute("""
                        SELECT symbol, symbol AS name, action, trade_date, snapshot_7d_json
                        FROM trade_decision_journal
                        ORDER BY trade_date DESC, created_at DESC
                        LIMIT 100
                        """).fetchall()

                active_holdings: list[dict[str, str]] = []
                seen_symbols: set[str] = set()
                latest_dt = ""
                for r in j_rows:
                    snap_raw = r["snapshot_7d_json"]
                    status_val = "OPEN"
                    if snap_raw:
                        try:
                            snap = json.loads(str(snap_raw))
                            if isinstance(snap, dict) and snap.get("status"):
                                status_val = str(snap["status"]).upper()
                        except (ValueError, TypeError):
                            pass
                    if status_val == "CLOSED":
                        continue
                    sym = str(r["symbol"] or "").strip()
                    if not sym or sym in seen_symbols:
                        continue
                    seen_symbols.add(sym)
                    name = str(r["name"] or sym).strip()
                    direction = _normalize_holding_direction(r["action"])
                    td = str(r["trade_date"] or "").strip()
                    latest_dt = max(latest_dt, td)
                    active_holdings.append(
                        {
                            "symbol": sym,
                            "name": name,
                            "direction": direction,
                        }
                    )

                if active_holdings:
                    preview_str = "、".join(
                        f"{h['name']}({h['symbol']}/{_direction_label(h['direction'])})"
                        for h in active_holdings[:5]
                    )
                    summary = f"当前活跃持仓 {len(active_holdings)} 只（已脱敏，仅代码/名称/方向）：{preview_str}"
                    content_md = None
                    if include_content:
                        lines = [
                            f"- 截至日期：{latest_dt or '最新'} ｜ 活跃标的数：{len(active_holdings)}",
                            "- 脱敏声明：仅包含标的代码、名称与方向，不含绝对持仓金额、股数、成本价或账户余额。",
                            "| 代码 | 名称 | 方向 |",
                            "| --- | --- | --- |",
                        ]
                        for h in active_holdings[:30]:
                            lines.append(
                                f"| {h['symbol']} | {h['name']} | {_direction_label(h['direction'])} |"
                            )
                        content_md = "\n".join(lines)
                    items.append(
                        _build_item(
                            kind="strategy",
                            item_id=f"pit:holdings:{latest_dt or 'active'}",
                            title=f"策略活跃持仓概览（已脱敏 · {len(active_holdings)} 只）",
                            summary=summary,
                            updated_at=latest_dt,
                            meta={
                                "subkind": "active_holdings_desensitized",
                                "desensitized": True,
                                "as_of_date": latest_dt,
                                "holding_count": len(active_holdings),
                                "holdings": active_holdings[:30],
                            },
                            citation_hint=f"策略持仓概览（已脱敏） · {latest_dt or '最新'}",
                            content_markdown=content_md,
                        )
                    )
    except (pit_facade.LakeDenied, sqlite3.Error, OSError, ValueError, TypeError) as exc:
        log.warning("report_sources_strategy_pit_read_failed", error_type=type(exc).__name__)
        return []

    return items


def collect_research_sources(
    request: Request,
    *,
    include_content: bool = False,
) -> list[dict[str, Any]]:
    """Aggregate read-only research sources across all workbench modules."""
    service = request.app.state.research
    items: list[dict[str, Any]] = []
    items.extend(_collect_fingpt_sources(service, include_content=include_content))
    items.extend(_collect_logic_sources(service, include_content=include_content))
    items.extend(_collect_market_sources(service, include_content=include_content))
    items.extend(_collect_intel_sources(service, include_content=include_content))
    items.extend(_collect_strategy_pit_sources(include_content=include_content))
    items.extend(_collect_legacy_observations(service, include_content=include_content))
    items.extend(_collect_legacy_dossiers(service, include_content=include_content))
    items.extend(_collect_legacy_strategy_runs(service, include_content=include_content))
    items.extend(_collect_legacy_frameworks(service, include_content=include_content))
    return items


def _matches_query(item: dict[str, Any], needle: str) -> bool:
    if not needle:
        return True
    haystacks = [
        str(item.get("title") or ""),
        str(item.get("summary") or ""),
        str(item.get("id") or ""),
        str(item.get("kind") or ""),
        str(item.get("kind_label") or ""),
        str(item.get("source_module") or ""),
        str(item.get("citation_hint") or ""),
    ]
    meta = item.get("meta")
    if isinstance(meta, dict):
        haystacks.append(json.dumps(meta, ensure_ascii=False))
    return any(needle in text.lower() for text in haystacks)


def _parse_kind_filter(kind: str | None) -> set[str] | None:
    if not kind:
        return None
    tokens = [tok.strip().lower() for tok in kind.split(",") if tok.strip()]
    if not tokens or "all" in tokens:
        return None
    valid = {tok for tok in tokens if tok in SOURCE_KIND_LABELS}
    return valid


def list_research_sources(
    request: Request,
    *,
    kind: str | None = None,
    q: str = "",
) -> dict[str, Any]:
    """Return filtered cross-module research sources and per-kind counts."""
    all_items = collect_research_sources(request, include_content=False)
    clean_q = q.strip()
    needle = clean_q.lower()
    if needle:
        searched = [item for item in all_items if _matches_query(item, needle)]
    else:
        searched = all_items

    counts: dict[str, int] = {k: 0 for k in ALL_SOURCE_KINDS}
    for item in searched:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1

    allowed_kinds = _parse_kind_filter(kind)
    if allowed_kinds is not None:
        filtered = [item for item in searched if item["kind"] in allowed_kinds]
    else:
        filtered = searched

    return {
        "items": filtered,
        "counts": counts,
        "total": len(filtered),
        "filters": {
            "kind": kind.strip() if isinstance(kind, str) and kind.strip() else None,
            "q": clean_q,
        },
    }


def resolve_research_sources(
    request: Request,
    refs: list[Any],
) -> list[dict[str, Any]]:
    """Resolve selected source references into full records with content_markdown."""
    available = {
        (item["kind"], item["id"]): item
        for item in collect_research_sources(request, include_content=True)
    }
    resolved: list[dict[str, Any]] = []
    for ref in refs:
        ref_kind = getattr(ref, "kind", None) if not isinstance(ref, dict) else ref.get("kind")
        ref_id = getattr(ref, "id", None) if not isinstance(ref, dict) else ref.get("id")
        matched = available.get((ref_kind, ref_id))
        if not matched:
            raise WorkflowError(
                "所选研究成果不存在或无权访问，请刷新后重试",
                "research_source_not_found",
                404,
            )
        resolved.append(matched)
    return resolved
