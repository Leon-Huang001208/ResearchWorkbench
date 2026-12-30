"""Unified FinGPT external harness event, ledger, and 5-artifact projection schema."""

from __future__ import annotations

import ast
import copy
import json
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from core.observability import get_logger

from ..projection import activity_value
from ..store import StoreError

log = get_logger(__name__)

SESSION_FAMILY_EXTERNAL = "external_harness"
SESSION_FAMILY_BUILTIN = "builtin"
BUILTIN_ENGINE_IDS = frozenset({"alphadesk", "dsh", "builtin-alphadesk", "builtin-dsh"})
VALID_MODES = ("quick", "deep", "agent")
VALID_PLAN_STATUSES = ("pending", "in_progress", "completed", "failed")
VALID_SOURCE_KINDS = ("datahub", "web", "document")
VALID_INLINE_TOKEN_KINDS = frozenset(
    {"text", "skill", "ticker", "file", "knowledge", "report", "asof", "plan", "quote"}
)
INVALID_AS_OF_MESSAGE = "请输入有效的历史研究时点（YYYY-MM-DD，不能晚于今天）"
_AS_OF_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
LEDGER_FILENAME = "fingpt_harness_ledger.json"
MAX_LEDGER_BYTES = 8 * 1024 * 1024

SourceKind = Literal["datahub", "web", "document"]
PlanStatus = Literal["pending", "in_progress", "completed", "failed"]


class HarnessRuntimeError(StoreError):
    """Typed FinGPT external harness runtime error compatible with Research Web HTTP handlers."""

    def __init__(self, message: str, code: str = "harness_runtime_error", status: int = 400):
        super().__init__(message, code, status)


def validate_as_of_date(value: Any) -> str | None:
    """Strictly validate historical PIT `as_of` date (YYYY-MM-DD, not in the future). Never silently falls back."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)
    parsed: date
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _AS_OF_ISO_RE.fullmatch(cleaned):
            raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)
        try:
            parsed = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422) from exc
    else:
        raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)

    if parsed > date.today():
        raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)
    return parsed.isoformat()


def resolve_mode_and_deep_research(
    mode: str | None = None,
    deep_research: bool | None = None,
    *,
    default_mode: str = "quick",
    default_deep: bool | None = None,
) -> tuple[str, bool]:
    """Resolve backward-compatible (mode, deep_research) pair per V3-M2 Contract Lock."""
    clean_mode: str | None = None
    if mode is not None:
        clean_mode = str(mode).strip().lower()
        if clean_mode not in VALID_MODES:
            raise HarnessRuntimeError(f"不支持的研究模式：{mode}", "invalid_research_mode", 422)

    if deep_research is True:
        resolved_mode = clean_mode if clean_mode in {"deep", "agent"} else "agent"
        return resolved_mode, True
    if deep_research is False:
        return "quick", False
    if clean_mode is not None:
        return clean_mode, clean_mode in {"deep", "agent"}

    fallback_mode = str(default_mode or "quick").strip().lower()
    if fallback_mode not in VALID_MODES:
        fallback_mode = "quick"
    resolved_deep = (
        bool(default_deep) if isinstance(default_deep, bool) else fallback_mode in {"deep", "agent"}
    )
    if resolved_deep and fallback_mode == "quick":
        fallback_mode = "agent"
    if not resolved_deep:
        fallback_mode = "quick"
    return fallback_mode, resolved_deep


def normalize_referenced_tickers(raw: Any) -> list[dict[str, Any]]:
    """Validate & deduplicate structured `@` ticker anchors (max 20)."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        symbol = str(entry.get("symbol") or "").strip()[:64]
        if not symbol:
            continue
        key = symbol.upper()
        if key in seen:
            continue
        seen.add(key)
        item: dict[str, Any] = {"symbol": symbol}
        if isinstance(entry.get("name"), str) and entry["name"].strip():
            item["name"] = entry["name"].strip()[:120]
        if isinstance(entry.get("market"), str) and entry["market"].strip():
            item["market"] = entry["market"].strip().upper()[:32]
        if isinstance(entry.get("asset_type"), str) and entry["asset_type"].strip():
            item["asset_type"] = entry["asset_type"].strip().lower()[:32]
        out.append(item)
        if len(out) >= 20:
            break
    return out


def normalize_referenced_materials(raw: Any) -> list[dict[str, Any]]:
    """Validate & deduplicate structured `@` material references (max 20)."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        stype = str(entry.get("source_type") or "").strip().lower()
        if stype not in {"session_file", "knowledge", "report"}:
            continue
        mid = str(entry.get("id") or "").strip()[:256]
        mpath = str(entry.get("path") or "").strip()[:500]
        dedup_id = mpath if stype == "session_file" and mpath else mid
        if not dedup_id:
            continue
        key = (stype, dedup_id)
        if key in seen:
            continue
        seen.add(key)
        item: dict[str, Any] = {
            "source_type": stype,
            "id": mid or dedup_id,
        }
        if isinstance(entry.get("title"), str) and entry["title"].strip():
            item["title"] = entry["title"].strip()[:240]
        if mpath:
            item["path"] = mpath
        if isinstance(entry.get("version"), str) and entry["version"].strip():
            item["version"] = entry["version"].strip()[:128]
        out.append(item)
        if len(out) >= 20:
            break
    return out


_INLINE_TOKEN_LIMITS: dict[str, int] = {
    "text": 10000,
    "id": 256,
    "label": 240,
    "note": 2000,
    "heading": 240,
    "turn_id": 120,
    "prefix": 160,
    "suffix": 160,
    "symbol": 64,
    "market": 32,
    "asset_type": 32,
    "path": 500,
    "ext": 32,
    "source_type": 32,
    "date": 32,
    "version": 128,
}


def normalize_inline_tokens(raw: Any) -> list[dict[str, Any]]:
    """Normalize ordered inline composer tokens for user message persistence & restoration (max 120)."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("kind") or "").strip().lower()
        if kind not in VALID_INLINE_TOKEN_KINDS:
            continue
        item: dict[str, Any] = {"kind": kind}
        for field_name, max_len in _INLINE_TOKEN_LIMITS.items():
            val = entry.get(field_name)
            if not isinstance(val, str):
                continue
            if field_name in {"text", "prefix", "suffix"}:
                # Preserve whitespace inside text segments and surrounding quote context
                if val:
                    item[field_name] = val[:max_len]
            elif val.strip():
                item[field_name] = val.strip()[:max_len]
        out.append(item)
        if len(out) >= 120:
            break
    return out


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and value.is_integer():
        return max(0, int(value))
    if isinstance(value, str) and value.strip().isdigit():
        return max(0, int(value.strip()))
    return None


def empty_token_usage() -> dict[str, int | None]:
    """Empty real-only token usage object; UI renders null fields as '--'."""
    return {
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "total_tokens": None,
    }


def normalize_token_usage(raw: Any) -> dict[str, int | None]:
    """Extract strictly real numeric token counts reported by an adapter; never fabricate."""
    out = empty_token_usage()
    if not isinstance(raw, dict):
        return out
    inp = _safe_int(
        raw.get("input_tokens")
        if raw.get("input_tokens") is not None
        else (
            raw.get("inputTokens")
            if raw.get("inputTokens") is not None
            else raw.get("prompt_tokens")
        )
    )
    out_tok = _safe_int(
        raw.get("output_tokens")
        if raw.get("output_tokens") is not None
        else (
            raw.get("outputTokens")
            if raw.get("outputTokens") is not None
            else raw.get("completion_tokens")
        )
    )
    cache_read = _safe_int(
        raw.get("cache_read_tokens")
        if raw.get("cache_read_tokens") is not None
        else (
            raw.get("cache_read_input_tokens")
            if raw.get("cache_read_input_tokens") is not None
            else (
                raw.get("cached_input_tokens")
                if raw.get("cached_input_tokens") is not None
                else raw.get("cacheReadTokens")
            )
        )
    )
    total = _safe_int(
        raw.get("total_tokens") if raw.get("total_tokens") is not None else raw.get("totalTokens")
    )
    if total is None and inp is not None and out_tok is not None:
        total = inp + out_tok
    out["input_tokens"] = inp
    out["output_tokens"] = out_tok
    out["cache_read_tokens"] = cache_read
    out["total_tokens"] = total
    return out


def merge_token_usage(
    base: dict[str, int | None] | None, update: dict[str, int | None] | None
) -> dict[str, int | None]:
    """Merge a newer real usage report onto an existing one without fabricating values."""
    left = normalize_token_usage(base)
    right = normalize_token_usage(update)
    merged = empty_token_usage()
    for key in ("input_tokens", "output_tokens", "cache_read_tokens", "total_tokens"):
        merged[key] = right[key] if right[key] is not None else left[key]
    if (
        merged["total_tokens"] is None
        and merged["input_tokens"] is not None
        and merged["output_tokens"] is not None
    ):
        merged["total_tokens"] = merged["input_tokens"] + merged["output_tokens"]
    return merged


def sum_token_usage(*usages: dict[str, int | None] | None) -> dict[str, int | None]:
    """Sum real token usage dicts across multiple runs (e.g. collaboration stages) without fabricating values."""
    total = empty_token_usage()
    for raw in usages:
        norm = normalize_token_usage(raw)
        for key in ("input_tokens", "output_tokens", "cache_read_tokens", "total_tokens"):
            val = norm[key]
            if val is not None:
                total[key] = (total[key] or 0) + val
    if (
        total["total_tokens"] is None
        and total["input_tokens"] is not None
        and total["output_tokens"] is not None
    ):
        total["total_tokens"] = total["input_tokens"] + total["output_tokens"]
    return total


def normalize_plan_status(raw: Any) -> PlanStatus:
    text = str(raw or "").strip().lower()
    if text in {"completed", "done", "success", "finished"}:
        return "completed"
    if text in {"in_progress", "running", "active", "working"}:
        return "in_progress"
    if text in {"failed", "error", "blocked", "cancelled", "interrupted"}:
        return "failed"
    return "pending"


def normalize_plan_items(raw_items: Any, *, turn_id: str) -> list[dict[str, Any]]:
    if not isinstance(raw_items, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, entry in enumerate(raw_items[:50], start=1):
        if isinstance(entry, str):
            title = entry.strip()
            status: PlanStatus = "pending"
            item_id = f"p{idx}"
        elif isinstance(entry, dict):
            title = str(
                entry.get("title")
                or entry.get("content")
                or entry.get("step")
                or entry.get("subject")
                or entry.get("question")
                or ""
            ).strip()
            status = normalize_plan_status(entry.get("status"))
            item_id = str(entry.get("id") or f"p{idx}").strip()[:64] or f"p{idx}"
        else:
            continue
        if not title:
            continue
        title = title[:500]
        if item_id in seen:
            item_id = f"{item_id}-{idx}"
        seen.add(item_id)
        result.append(
            {
                "id": item_id,
                "title": title,
                "status": status,
                "turn_id": turn_id,
            }
        )
    return result


def normalize_source_kind(
    raw: Any, *, url: str | None = None, dataset_id: str | None = None
) -> SourceKind:
    text = str(raw or "").strip().lower()
    if text in {"datahub", "pit", "rwb_datahub", "institutional"}:
        return "datahub"
    if text in {"web", "internet", "url", "search", "web_search"}:
        return "web"
    if text in {"document", "doc", "file", "upload", "knowledge", "workspace"}:
        return "document"
    if dataset_id:
        return "datahub"
    if url:
        return "web"
    return "document"


_TRACKING_QUERY_PARAMS = frozenset(
    {
        "spm",
        "from",
        "ref",
        "source",
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "vd_source",
        "share_source",
        "s",
    }
)
_MULTI_PART_TLDS = frozenset(
    {"com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn", "co.uk", "co.jp", "com.hk", "com.tw"}
)


def sanitize_url(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if not re.match(r"^https?://", cleaned, flags=re.IGNORECASE):
        return None
    return cleaned[:2000]


def _registrable_domain(host: str) -> str:
    cleaned = host.strip().lower().rstrip(".")
    if not cleaned or cleaned == "localhost" or re.fullmatch(r"[\d.]+", cleaned):
        return cleaned
    parts = [p for p in cleaned.split(".") if p]
    if len(parts) <= 2:
        return cleaned
    tail2 = ".".join(parts[-2:])
    if tail2 in _MULTI_PART_TLDS and len(parts) >= 3:
        return ".".join(parts[-3:])
    return tail2


def normalize_web_url(url: Any) -> str:
    """Canonicalize an HTTP(S) URL for web-source deduplication (drop fragment, tracking params, trailing slash)."""
    clean = sanitize_url(url)
    if not clean:
        return ""
    try:
        parsed = urlsplit(clean)
    except ValueError:
        return clean.lower().rstrip("/")
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host:
        return ""
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{host}:{port}" if port else host
    path = re.sub(r"/{2,}", "/", parsed.path or "").rstrip("/")
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
    ]
    filtered_q.sort(key=lambda kv: (kv[0].lower(), kv[1]))
    query = urlencode(filtered_q, doseq=True)
    return urlunsplit((scheme, netloc, path, query, ""))


def _web_title_domain_key(entry: dict[str, Any]) -> tuple[str, str] | None:
    title = re.sub(r"\s+", " ", str(entry.get("title") or "")).strip().lower()
    if len(title) < 6 or title.startswith(("http://", "https://")):
        return None
    url = sanitize_url(entry.get("url"))
    host = ""
    if url:
        try:
            host = (urlsplit(url).hostname or "").lower()
        except ValueError:
            host = ""
    if not host:
        provider = str(entry.get("provider") or "").strip().lower()
        if "." in provider and " " not in provider:
            host = provider
    domain = _registrable_domain(host) if host else str(entry.get("provider") or "").strip().lower()
    if not domain:
        return None
    return (title, domain)


def _merge_web_source(target: dict[str, Any], incoming: dict[str, Any]) -> None:
    prev_visits = max(1, _safe_int(target.get("visit_count")) or 1)
    add_visits = max(1, _safe_int(incoming.get("visit_count")) or 1)
    target["visit_count"] = prev_visits + add_visits

    # Prefer richer non-empty excerpt/snippet
    old_excerpt = str(target.get("excerpt") or "").strip()
    new_excerpt = str(incoming.get("excerpt") or "").strip()
    if len(new_excerpt) > len(old_excerpt):
        target["excerpt"] = new_excerpt[:600]

    # Prefer cleaner human title over raw URL
    old_title = str(target.get("title") or "").strip()
    new_title = str(incoming.get("title") or "").strip()
    if (
        new_title
        and not new_title.startswith(("http://", "https://"))
        and (not old_title or old_title.startswith(("http://", "https://")))
    ):
        target["title"] = new_title[:240]

    # Keep latest accessed_at timestamp
    old_acc = str(target.get("accessed_at") or "").strip()
    new_acc = str(incoming.get("accessed_at") or "").strip()
    if new_acc and new_acc > old_acc:
        target["accessed_at"] = new_acc[:64]

    # Fill missing URL if the earlier duplicate lacked one, or record distinct alias URLs
    new_url = sanitize_url(incoming.get("url"))
    if not target.get("url") and new_url:
        target["url"] = new_url
    elif new_url:
        norm_new = normalize_web_url(new_url)
        norm_cur = normalize_web_url(target.get("url"))
        if norm_new and norm_new != norm_cur:
            aliases = list(target.get("alias_urls") or [])
            if norm_new not in aliases and len(aliases) < 12:
                aliases.append(norm_new)
                target["alias_urls"] = aliases


def _source_citation_index(src: dict[str, Any], fallback_index: int) -> int:
    sid = str(src.get("id") or "").strip()
    if re.fullmatch(r"S[1-9]\d*", sid):
        return int(sid[1:])
    explicit = _safe_int(src.get("citation_index"))
    if explicit and explicit > 0:
        return explicit
    return fallback_index


META_DISCOVERY_TOOL_NAMES = frozenset(
    {
        "rwb_datahub_browse_domains",
        "rwb_datahub_describe_tool",
        "rwb_datahub_catalog",
        "list_mcp_resources",
        "list_mcp_resource_templates",
        "read_mcp_resource",
        "list_skills",
        "get_skill_guide",
        "read_skill_asset",
        "tool_search",
    }
)

_FRIENDLY_TOOL_LABELS: dict[str, str] = {
    "get_consensus_estimates": "一致预期",
    "search_research_reports": "研报检索",
    "read_research_report": "研报正文",
    "get_stock_quote": "个股行情",
    "get_stock_kline": "个股 K 线",
    "get_stock_financials": "财务报表",
    "get_stock_valuation": "个股估值",
    "get_stock_profile": "公司概况",
    "get_stock_consensus": "一致预期",
    "get_stock_flow_margin": "资金流向",
    "get_stock_holders_events": "股东与事件",
    "get_stock_risk_metrics": "个股风险指标",
    "get_index_quote": "指数行情",
    "get_index_kline": "指数 K 线",
    "get_etf_kline": "ETF K 线",
    "get_etf_quote": "ETF 行情",
    "search_fund_info": "基金检索",
    "get_fund_nav": "基金净值",
    "get_trading_calendar": "交易日历",
    "search_announcements": "公司公告",
    "get_financial_news": "财经资讯",
    "search_assets": "标的检索",
    "get_intel_feed": "情报流",
    "get_economic_calendar": "财经日历",
    "get_economic_series": "宏观经济序列",
    "search_knowledge": "知识库检索",
    "read_knowledge_doc": "知识库文档",
    "search_report_library": "研报库检索",
    "read_report_artifact": "研报库读取",
    "web_search": "联网搜索",
    "tool_search": "检索可用工具",
    "rwb_datahub_status": "数据中心状态",
    "rwb_datahub_describe_tool": "读取接口契约",
    "rwb_datahub_browse_domains": "浏览数据域",
    "list_skills": "检索投研技能",
    "get_skill_guide": "读取技能指南",
    "read_skill_asset": "读取技能资产",
    "update_plan": "更新研究计划",
    "spawn_research_subagent": "派发子智能体",
    "wait_research_subagents": "等待子智能体",
}


def format_subagent_live_action(
    tool_name: str,
    summary_label: str,
    *,
    done: bool = False,
    failed: bool = False,
) -> str:
    """Build a crisp Chinese live-action line for a running subagent row."""
    base = strip_mcp_tool_prefix(tool_name).lower()
    prefix = "调用异常：" if failed else ("已完成 " if done else "正在执行 ")
    if base in {"shell", "exec", "bash", "run_command", "execute_command"}:
        if failed:
            return "脚本执行异常，正在修正…"
        return "已完成数据脚本计算" if done else "正在运行数据计算脚本…"
    friendly = _FRIENDLY_TOOL_LABELS.get(base)
    if friendly:
        # Preserve trailing target/param if present after `·`
        parts = str(summary_label or "").split("·", 1)
        tail = parts[1].strip() if len(parts) == 2 else ""
        if tail and not tail.startswith("/bin/"):
            return f"{prefix}{friendly} · {tail}"[:88]
        return f"{prefix}{friendly}"[:88]
    clean = str(summary_label or base or "研究步骤").strip()
    return f"{prefix}{clean}"[:88]


_ERROR_CODE_ZH: dict[str, str] = {
    "quiet_hours": "数据源处于静默时段",
    "invalid_date_range": "时间范围超出数据源口径",
    "invalid_data_query": "参数校验未通过",
    "invalid_tool_arguments": "工具参数不完整或无效",
    "tool_not_found": "工具不存在",
    "datahub_unavailable": "DataHub 暂不可用",
    "provider_unavailable": "外部数据源暂不可用",
    "provider_timeout": "数据源响应超时",
    "rate_limited": "触发数据源限流",
    "knowledge_not_configured": "知识库尚未配置",
    "knowledge_unauthorized": "知识库未授权",
}

_HARNESS_LABEL_CLEANUP: dict[str, str] = {
    "antigravity (agy)": "Antigravity",
    "deepseek harness (dsh)": "DeepSeek Harness",
    "codex cli": "Codex",
}


def normalize_harness_display_name(name: Any) -> str:
    """Remove legacy '(agy)' / '(dsh)' parenthetical abbreviations from unmodified default labels."""
    text = str(name or "").strip()
    if not text:
        return ""
    mapped = _HARNESS_LABEL_CLEANUP.get(text.lower())
    if mapped is not None:
        return mapped
    return text


def strip_mcp_tool_prefix(tool_name: Any) -> str:
    raw = str(tool_name or "").strip()
    if not raw:
        return ""
    if raw.startswith("mcp__"):
        parts = raw.split("__", 2)
        if len(parts) == 3 and parts[2]:
            return parts[2]
    for prefix in ("rwb-datahub:", "rwb_datahub:", "rwb-datahub/", "rwb_datahub/"):
        if raw.startswith(prefix):
            return raw[len(prefix) :]
    return raw


def is_meta_discovery_tool(tool_name: Any) -> bool:
    base = strip_mcp_tool_prefix(tool_name).lower()
    if not base:
        return False
    return base in META_DISCOVERY_TOOL_NAMES


def unwrap_tool_call(tool_name: Any, arguments: Any = None) -> tuple[str, Any]:
    """Unwrap MCP prefix and `rwb_datahub_execute_tool` wrapper to expose the real inner tool & args."""
    base = strip_mcp_tool_prefix(tool_name)
    args = arguments
    if isinstance(args, str):
        stripped = args.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    args = parsed
            except ValueError:
                pass
    if base == "rwb_datahub_execute_tool" and isinstance(args, dict):
        inner = args.get("tool_name") or args.get("task") or args.get("name")
        if isinstance(inner, str) and inner.strip():
            inner_name = strip_mcp_tool_prefix(inner)
            inner_args = args.get("arguments") or args.get("params") or args.get("payload")
            if isinstance(inner_args, dict):
                return inner_name, inner_args
            return inner_name, args
    return base or str(tool_name or "tool"), args


def format_tool_summary(
    tool_name: str,
    arguments: Any = None,
    *,
    skill_name: str | None = None,
    skill_id: str | None = None,
) -> str:
    """Build a crisp single-line summary like `search_assets · 中际旭创` or `调用技能 · 赛思·克拉曼视角`."""
    if skill_name or skill_id:
        label = str(skill_name or skill_id).strip()
        if skill_id and skill_name and skill_id != skill_name:
            return f"调用技能 · {label}"
        return f"调用技能 · {label}"
    inner_name, inner_args = unwrap_tool_call(tool_name, arguments)
    hint = ""
    if isinstance(inner_args, dict):
        for key in (
            "symbol",
            "symbols",
            "query",
            "q",
            "keyword",
            "asset",
            "code",
            "index",
            "feed",
            "scope",
            "skill_id",
            "path",
            "file_path",
            "rel_path",
            "command",
            "cmd",
            "url",
        ):
            val = inner_args.get(key)
            if isinstance(val, list) and val:
                hint = ", ".join(str(x) for x in val[:3])
                break
            if isinstance(val, str) and val.strip():
                hint = val.strip()
                break
    if hint:
        return f"{inner_name} · {hint[:64]}"
    return inner_name


def extract_skill_identity(
    tool_name: Any,
    arguments: Any = None,
    result: Any = None,
) -> tuple[str | None, str | None]:
    """Extract (skill_id, skill_name) from skill tool invocations or results."""
    inner_name, inner_args = unwrap_tool_call(tool_name, arguments)
    if inner_name not in {"get_skill_guide", "read_skill_asset"}:
        return None, None
    sid: str | None = None
    sname: str | None = None
    if isinstance(inner_args, dict):
        for k in ("skill_id", "capability_id", "id", "name"):
            v = inner_args.get(k)
            if isinstance(v, str) and v.strip():
                sid = v.strip()[:120]
                break
    if isinstance(result, dict):
        if not sid and isinstance(result.get("id"), str) and result["id"].strip():
            sid = result["id"].strip()[:120]
        for k in ("name", "title", "skill_name"):
            v = result.get(k)
            if isinstance(v, str) and v.strip():
                sname = v.strip()[:120]
                break
    return sid, sname


def classify_tool_timeline_kind(tool_name: str) -> str:
    """Map an unwrapped tool name onto the locked V2-M1 timeline `kind` taxonomy."""
    low = strip_mcp_tool_prefix(tool_name).lower()
    if low in {"get_skill_guide", "read_skill_asset"}:
        return "skill"
    if any(
        tok in low for tok in ("web_search", "websearch", "web_fetch", "webfetch", "search_web")
    ):
        return "web_search"
    if low in {
        "bash",
        "shell",
        "exec",
        "exec_command",
        "run_command",
        "command_execution",
        "terminal",
    } or low.endswith("_command"):
        return "command"
    if low in {
        "write",
        "write_file",
        "edit",
        "edit_file",
        "apply_patch",
        "create_file",
        "str_replace_editor",
    }:
        return "file_write"
    if low in {
        "read",
        "read_file",
        "view_file",
        "cat",
        "read_knowledge_doc",
        "read_report_artifact",
    }:
        return "file_read"
    return "tool_call"


def is_meta_or_error_source(src: dict[str, Any]) -> bool:
    """Return True if a source entry came from a meta/discovery tool or failed/error tool response."""
    if not isinstance(src, dict):
        return True
    if src.get("is_error") or src.get("error") or str(src.get("status") or "").lower() == "failed":
        return True

    for field_name in ("tool_name", "inner_tool_name", "dataset_id", "title", "provider"):
        raw = str(src.get(field_name) or "").strip()
        if not raw:
            continue
        low = raw.lower()
        base = strip_mcp_tool_prefix(low)
        if base in META_DISCOVERY_TOOL_NAMES:
            return True
        for meta_name in META_DISCOVERY_TOOL_NAMES:
            if (
                low == meta_name
                or low.startswith((f"{meta_name}:", f"datahub · {meta_name}"))
                or f"· {meta_name}" in low
                or f"__{meta_name}" in low
            ):
                return True

    excerpt = str(src.get("excerpt") or "").strip()
    return bool(
        excerpt
        and (
            "'isError': True" in excerpt
            or '"isError": true' in excerpt
            or '"isError":true' in excerpt
            or ("{'content':" in excerpt and '"error":' in excerpt)
        )
    )


def _format_mcp_error_code_and_message(code: str, msg: str) -> str:
    zh = _ERROR_CODE_ZH.get(code, "")
    clean_msg = " ".join(str(msg or "").split()).strip()
    if clean_msg and clean_msg.lower() not in {
        "invalid_data_query",
        "invalid_tool_arguments",
        code,
    }:
        if not zh or zh in clean_msg or clean_msg.startswith("工具"):
            return clean_msg[:220]
        return f"{zh}：{clean_msg}"[:220]
    if zh:
        return zh
    return code


def unwrap_mcp_error_message(raw_text: Any) -> str:
    """Extract a clean, human-readable Chinese error reason from raw MCP CallToolResult envelopes or dicts."""
    text = str(raw_text or "").strip()
    if not text:
        return ""

    def _from_obj(obj: Any, depth: int = 0) -> str:
        if depth > 4 or obj is None:
            return ""
        if isinstance(obj, str):
            s = obj.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    return _from_obj(json.loads(s), depth + 1)
                except ValueError:
                    pass
            return s
        if isinstance(obj, dict):
            if isinstance(obj.get("error"), dict):
                err = obj["error"]
                code = str(err.get("code") or "").strip().lower()
                msg = str(err.get("message") or "").strip()
                formatted = _format_mcp_error_code_and_message(code, msg)
                if formatted:
                    return formatted
            if isinstance(obj.get("structuredContent"), dict):
                found = _from_obj(obj["structuredContent"], depth + 1)
                if found:
                    return found
            if isinstance(obj.get("content"), list):
                for item in obj["content"]:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        found = _from_obj(item["text"], depth + 1)
                        if found:
                            return found
            code = str(obj.get("code") or "").strip().lower()
            msg = str(obj.get("message") or obj.get("detail") or "").strip()
            formatted = _format_mcp_error_code_and_message(code, msg)
            if formatted:
                return formatted
        return ""

    # 1. Try direct JSON or Python literal dict parsing
    parsed: Any = None
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except ValueError:
            try:
                parsed = ast.literal_eval(text)
            except (ValueError, SyntaxError):
                parsed = None
    if parsed is not None:
        extracted = _from_obj(parsed)
        if extracted:
            return extracted[:220]

    # 2. Truncated MCP CallToolResult dict repr fallback via regex extraction
    if text.startswith(("{'content':", '{"content":')) or '"error":' in text:
        code_m = re.search(r'["\']code["\']\s*:\s*["\']([A-Za-z0-9_.-]+)["\']', text)
        # Match either double-quoted or single-quoted JSON/Python string without chopping on inner opposite quotes
        msg_m = re.search(
            r'["\']message["\']\s*:\s*(?:"((?:\\.|[^"\\]){2,320})"|\'((?:\\.|[^\'\\]){2,320})\')',
            text,
        )
        code_val = code_m.group(1).lower() if code_m else ""
        raw_msg = (msg_m.group(1) or msg_m.group(2)) if msg_m else ""
        msg_val = raw_msg.replace('\\"', '"').replace("\\'", "'").strip()
        formatted = _format_mcp_error_code_and_message(code_val, msg_val)
        if formatted:
            return formatted
        return "工具调用失败"

    # 3. Direct code keyword lookup for plain strings
    low = text.lower()
    for code, zh in _ERROR_CODE_ZH.items():
        if code in low:
            return zh

    first_line = text.splitlines()[0].strip()
    return first_line[:120]


def normalize_focus_selection(raw: Any) -> dict[str, Any] | None:
    """Validate and normalize a partial follow-up focus selection payload."""
    if not isinstance(raw, dict):
        return None
    text = str(raw.get("text") or "").strip()
    if not text:
        return None
    heading_raw = raw.get("heading")
    heading = (
        str(heading_raw).strip()[:240]
        if isinstance(heading_raw, str) and heading_raw.strip()
        else None
    )
    turn_id_raw = raw.get("turn_id")
    turn_id = (
        str(turn_id_raw).strip()[:120]
        if isinstance(turn_id_raw, str) and turn_id_raw.strip()
        else None
    )
    note_raw = raw.get("note")
    note = str(note_raw).strip()[:2000] if isinstance(note_raw, str) and note_raw.strip() else None
    normalized: dict[str, Any] = {
        "text": text[:8000],
        "heading": heading,
        "turn_id": turn_id,
    }
    if note is not None:
        normalized["note"] = note
    return normalized


def normalize_focus_selections(
    raw_list: Any,
    *,
    fallback_single: Any = None,
    max_items: int = 12,
) -> list[dict[str, Any]]:
    """Normalize a list of quoted report excerpts + optional annotations."""
    items: list[dict[str, Any]] = []
    if isinstance(raw_list, list):
        for entry in raw_list:
            norm = normalize_focus_selection(entry)
            if norm is not None:
                items.append(norm)
            if len(items) >= max_items:
                break
    if not items and fallback_single is not None:
        single = normalize_focus_selection(fallback_single)
        if single is not None:
            items.append(single)
    return items


_INSTITUTION_KEYWORD_MAP: tuple[tuple[str, str], ...] = (
    ("知丘", "知丘公众号"),
    ("tinysoft", "天软"),
    ("天软", "天软"),
    ("lixinger", "理杏仁"),
    ("理杏仁", "理杏仁"),
    ("eastmoney", "东方财富"),
    ("东方财富", "东方财富"),
    ("sina.com", "新浪财经"),
    ("finance.sina", "新浪财经"),
    ("新浪财经", "新浪财经"),
    ("新浪", "新浪财经"),
    ("cfi.cn", "中财网"),
    ("中财网", "中财网"),
    ("cls.cn", "财联社"),
    ("财联社", "财联社"),
    ("cnstock", "中证网"),
    ("中证网", "中证网"),
    ("cninfo", "巨潮资讯"),
    ("巨潮", "巨潮资讯"),
    ("mp.weixin.qq.com", "微信公众号"),
    ("wechat", "微信公众号"),
    ("weixin", "微信公众号"),
    ("sse.com.cn", "上交所"),
    ("szse.cn", "深交所"),
    ("wind", "Wind"),
    ("tushare", "Tushare"),
    ("akshare", "AKShare"),
    ("baostock", "BaoStock"),
    ("yfinance", "Yahoo Finance"),
    ("yahoo", "Yahoo Finance"),
    ("bloomberg", "Bloomberg"),
    ("reuters", "Reuters"),
    ("sec.gov", "SEC"),
    ("report_library", "内部研报库"),
    ("研报库", "内部研报库"),
    ("knowledge", "私有知识库"),
    ("知识库", "私有知识库"),
    ("weknora", "私有知识库"),
)

_ISO_DATE_RE = re.compile(r"(?<!\d)(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})(?!\d)")
_COMPACT_DATE_RE = re.compile(r"\b(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\b")
_TOOL_QUERY_HINT_KEYS = (
    "query",
    "q",
    "keyword",
    "symbol",
    "symbols",
    "asset",
    "code",
    "index",
    "feed",
    "scope",
    "topic",
)


def _normalize_institution(src: dict[str, Any]) -> str:
    explicit = str(src.get("institution") or "").strip()
    if explicit:
        return explicit[:80]
    kind = str(src.get("source_kind") or "document").lower()
    provider = str(src.get("provider") or "").strip()
    url = str(src.get("url") or "").strip()
    title = str(src.get("title") or "").strip()
    host = ""
    if url:
        try:
            host = (urlsplit(url).hostname or "").lower()
        except ValueError:
            host = ""
    haystack = f"{provider} {host} {title}".lower()
    for token, label in _INSTITUTION_KEYWORD_MAP:
        if token in haystack:
            return label
    if provider and provider.lower() not in {"web", "datahub", "workspace", "unknown"}:
        return provider[:80]
    if host:
        clean_host = host.removeprefix("www.")
        return clean_host[:80]
    if kind == "datahub":
        return "DataHub"
    if kind == "web":
        return "外部网页"
    return "工作区文档"


def _extract_source_date(src: dict[str, Any]) -> str | None:
    for field_name in (
        "source_date",
        "as_of",
        "published_at",
        "date",
        "title",
        "excerpt",
        "accessed_at",
    ):
        raw = src.get(field_name)
        if not isinstance(raw, str) or not raw.strip():
            continue
        m = _ISO_DATE_RE.search(raw)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        if field_name in {"source_date", "as_of", "published_at", "date"}:
            cm = _COMPACT_DATE_RE.search(raw)
            if cm:
                return f"{cm.group(1)}-{cm.group(2)}-{cm.group(3)}"
    return None


def format_source_query_group(tool_name: str, arguments: Any = None) -> str:
    """Format a concise AlphaEngine query_group label from a tool name and its primary search intent."""
    inner_name, inner_args = unwrap_tool_call(tool_name, arguments)
    base = strip_mcp_tool_prefix(inner_name).lower()
    label = _FRIENDLY_TOOL_LABELS.get(base) or inner_name or "数据检索"
    hint = ""
    if isinstance(inner_args, dict):
        for key in _TOOL_QUERY_HINT_KEYS:
            val = inner_args.get(key)
            if isinstance(val, list) and val:
                hint = "、".join(str(x).strip() for x in val[:2] if str(x).strip())
                break
            if isinstance(val, str) and val.strip():
                hint = val.strip()
                break
    if hint:
        return f"{label} · {hint[:48]}"[:80]
    return label[:80]


def _derive_query_group(src: dict[str, Any]) -> str:
    explicit = str(src.get("query_group") or "").strip()
    if explicit:
        return explicit[:80]
    kind = str(src.get("source_kind") or "document").lower()
    raw_tool = str(src.get("tool_name") or "").strip()
    dataset_id = str(src.get("dataset_id") or "").strip()
    if raw_tool:
        base = strip_mcp_tool_prefix(raw_tool).lower()
        label = _FRIENDLY_TOOL_LABELS.get(base) or raw_tool
        return label[:80]
    if dataset_id and ":" in dataset_id:
        prefix = strip_mcp_tool_prefix(dataset_id.split(":", 1)[0]).lower()
        if prefix in _FRIENDLY_TOOL_LABELS:
            return _FRIENDLY_TOOL_LABELS[prefix][:80]
    title = str(src.get("title") or "").strip()
    if kind == "datahub":
        for tool_key, label in _FRIENDLY_TOOL_LABELS.items():
            if tool_key in title.lower():
                return label[:80]
        return "DataHub 机构数据"
    if kind == "web":
        inst = _normalize_institution(src)
        return f"外部联网检索 · {inst}"[:80] if inst and inst != "外部网页" else "外部联网检索"
    provider = str(src.get("provider") or "").lower()
    if "knowledge" in provider or "知识库" in provider:
        return "私有知识库检索"
    if "report" in provider or "研报" in provider:
        return "内部研报库检索"
    return "会话文档与材料"


def _enrich_source_metadata(item: dict[str, Any]) -> dict[str, Any]:
    """Attach additive AlphaEngine source grouping fields (query_group, institution, source_date)."""
    item["query_group"] = _derive_query_group(item)
    item["institution"] = _normalize_institution(item)
    item["source_date"] = _extract_source_date(item)
    return item


def deduplicate_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Purify meta/error sources and deduplicate web sources by canonical URL or (title, domain)."""
    result: list[dict[str, Any]] = []
    by_norm_url: dict[str, dict[str, Any]] = {}
    by_title_domain: dict[tuple[str, str], dict[str, Any]] = {}

    for raw in sources:
        if not isinstance(raw, dict) or is_meta_or_error_source(raw):
            continue
        item = copy.deepcopy(raw)
        item["visit_count"] = max(1, _safe_int(item.get("visit_count")) or 1)
        if item.get("source_kind") != "web":
            # Never collapse distinct DataHub snapshots or document references.
            result.append(item)
            continue

        norm_url = normalize_web_url(item.get("url"))
        td_key = _web_title_domain_key(item)
        existing: dict[str, Any] | None = None
        if norm_url and norm_url in by_norm_url:
            existing = by_norm_url[norm_url]
        elif td_key and td_key in by_title_domain:
            existing = by_title_domain[td_key]

        if existing is not None:
            _merge_web_source(existing, item)
            if norm_url and norm_url not in by_norm_url:
                by_norm_url[norm_url] = existing
            if td_key and td_key not in by_title_domain:
                by_title_domain[td_key] = existing
            continue

        result.append(item)
        if norm_url:
            by_norm_url[norm_url] = item
        if td_key:
            by_title_domain[td_key] = item

    for idx, entry in enumerate(result, start=1):
        entry["citation_index"] = _source_citation_index(entry, idx)
        _enrich_source_metadata(entry)
    return result


def align_report_citations(
    markdown: str,
    sources: list[dict[str, Any]],
    *,
    ledger: dict[str, Any] | None = None,
    turn_id: str = "",
    workspace_files: list[dict[str, Any]] | None = None,
) -> str:
    """Reconcile local `[S#]` legends, strip dangling out-of-range tags, and attach captured URL tags."""
    from .citations import align_report_citations as _align_report_citations

    return _align_report_citations(
        markdown,
        sources,
        ledger=ledger,
        turn_id=turn_id,
        workspace_files=workspace_files,
    )


@dataclass(frozen=True)
class AdapterEvent:
    """Normalized internal event yielded by any external HarnessAdapter."""

    kind: str
    data: dict[str, Any]
    at: float = 0.0

    def __post_init__(self) -> None:
        if not self.at:
            object.__setattr__(self, "at", time.time())


_REASONING_EFFORT_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}\Z")


def normalize_reasoning_effort(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = raw.strip().lower()
    if not cleaned or not _REASONING_EFFORT_RE.fullmatch(cleaned):
        return ""
    return cleaned


VALID_TURN_KINDS = ("standard", "cross_review", "collaboration")


def _attach_attribution(
    target: dict[str, Any],
    *,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    if collab_branch_id and str(collab_branch_id).strip():
        target["collab_branch_id"] = str(collab_branch_id).strip()[:120]
    if agent_label and str(agent_label).strip():
        target["agent_label"] = str(agent_label).strip()[:160]
    if harness_id and str(harness_id).strip():
        target["harness_id"] = str(harness_id).strip()[:120]
    if model_id and str(model_id).strip():
        target["model_id"] = str(model_id).strip()[:160]
    return target


def apply_file_attributions(
    files: list[dict[str, Any]],
    attributions: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Overlay persisted agent/branch attributions onto workspace file payloads without mutating inputs."""
    if not isinstance(attributions, dict) or not attributions:
        return copy.deepcopy(files)
    result: list[dict[str, Any]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        copied = copy.deepcopy(item)
        rel = str(copied.get("path") or "")
        meta = attributions.get(rel)
        if isinstance(meta, dict):
            _attach_attribution(
                copied,
                collab_branch_id=meta.get("collab_branch_id"),
                agent_label=meta.get("agent_label"),
                harness_id=meta.get("harness_id"),
                model_id=meta.get("model_id"),
            )
        result.append(copied)
    return result


def build_turn_meta(
    *,
    turn_id: str,
    harness_id: str,
    harness_name: str,
    model: str,
    mode: str,
    status: str,
    reasoning_effort: str = "",
    transport_used: str = "",
    resumed_native: bool = False,
    handoff_applied: bool = False,
    duration_ms: int | None = None,
    token_usage: dict[str, int | None] | None = None,
    turn_kind: str = "standard",
    cross_review_meta: dict[str, Any] | None = None,
    collaboration_meta: dict[str, Any] | None = None,
    deep_research: bool | None = None,
    plan_first: bool = False,
    compare_mode: bool = False,
    compare_options: dict[str, Any] | None = None,
    compare_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clean_transport = str(transport_used or "").strip().lower()
    if clean_transport not in {"acp", "cli", "http"}:
        clean_transport = ""
    clean_kind = str(turn_kind or "standard").strip().lower()
    if clean_kind not in VALID_TURN_KINDS:
        clean_kind = "standard"
    resolved_deep = (
        bool(deep_research) if deep_research is not None else str(mode or "") in {"deep", "agent"}
    )
    meta: dict[str, Any] = {
        "turn_id": turn_id,
        "turn_kind": clean_kind,
        "harness_id": harness_id,
        "harness_name": normalize_harness_display_name(harness_name),
        "model": model,
        "reasoning_effort": normalize_reasoning_effort(reasoning_effort),
        "transport_used": clean_transport,
        "mode": mode,
        "deep_research": resolved_deep,
        "plan_first": bool(plan_first),
        "status": status,
        "resumed_native": bool(resumed_native),
        "handoff_applied": bool(handoff_applied),
        "duration_ms": _safe_int(duration_ms),
        "token_usage": normalize_token_usage(token_usage),
    }
    if compare_mode:
        meta["compare_mode"] = True
    if isinstance(compare_options, dict) and compare_options:
        meta["compare_options"] = copy.deepcopy(compare_options)
    if isinstance(compare_bundle, dict) and compare_bundle:
        meta["compare_bundle"] = copy.deepcopy(compare_bundle)
    if isinstance(cross_review_meta, dict):
        meta["cross_review_meta"] = copy.deepcopy(cross_review_meta)
    if isinstance(collaboration_meta, dict):
        meta["collaboration_meta"] = copy.deepcopy(collaboration_meta)
    return meta


def workspace_file_payload(
    sid: str,
    *,
    rel_path: str,
    name: str,
    category: str,
    size_bytes: int,
    mime_type: str,
    modified_at: float,
    op: str | None = None,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    encoded_path = quote(rel_path, safe="/")
    base_url = f"/api/research/fingpt-harness/sessions/{sid}/files/{encoded_path}"
    payload: dict[str, Any] = {
        "path": rel_path,
        "name": name,
        "category": category,
        "size_bytes": max(0, int(size_bytes)),
        "mime_type": mime_type,
        "modified_at": float(modified_at),
        "preview_url": base_url,
        "download_url": f"{base_url}?download=1",
    }
    if rel_path.lower().endswith(".chart.json"):
        payload["kind"] = "chart"
        payload["preview_kind"] = "chart_json"
    if op:
        payload["op"] = op
    _attach_attribution(
        payload,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    return payload


def empty_ledger() -> dict[str, Any]:
    return {
        "version": 2,
        "native_sessions": {},
        "last_executed_harness_id": None,
        "next_source_number": 1,
        "next_timeline_seq": 1,
        "auto_skills": {},
        "file_attributions": {},
        "notify_on_complete": False,
        "notify_channel_ids": [],
        "messages": [],
        "plan": [],
        "sources": [],
        "steps": [],
        "timeline": [],
        "turns": [],
        "workspace_files": [],
    }


class SessionLedgerStore:
    """Atomic, RLock-protected per-session ledger storage under <session_root>/.control/."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, dict[str, Any]] = {}

    def _path(self, session_root: Path) -> Path:
        return session_root / ".control" / LEDGER_FILENAME

    def load(self, sid: str, session_root: Path) -> dict[str, Any]:
        with self._lock:
            cached = self._cache.get(sid)
            if cached is not None:
                return copy.deepcopy(cached)
            path = self._path(session_root)
            if not path.is_file():
                fresh = empty_ledger()
                self._cache[sid] = copy.deepcopy(fresh)
                return fresh
            try:
                raw = path.read_bytes()
                if len(raw) > MAX_LEDGER_BYTES:
                    raise HarnessRuntimeError("会话账本超出容量限制", "harness_ledger_limit", 409)
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise TypeError("ledger_not_dict")
            except HarnessRuntimeError:
                raise
            except (OSError, ValueError, TypeError) as exc:
                log.warning(
                    "fingpt_harness_ledger_unreadable",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError(
                    "外置 Harness 会话账本不可读", "harness_ledger_invalid", 409
                ) from exc
            merged = empty_ledger()
            merged.update(parsed)
            self._cache[sid] = copy.deepcopy(merged)
            return merged

    def save(self, sid: str, session_root: Path, ledger: dict[str, Any]) -> None:
        with self._lock:
            encoded = json.dumps(ledger, ensure_ascii=False).encode("utf-8")
            if len(encoded) > MAX_LEDGER_BYTES:
                raise HarnessRuntimeError(
                    "会话账本容量已满，请新建外置研究会话", "harness_ledger_limit", 409
                )
            control_dir = session_root / ".control"
            control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self._path(session_root)
            fd, tmp_name = tempfile.mkstemp(prefix=".ledger-", dir=control_dir)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(tmp_name, 0o600)
                os.replace(tmp_name, target)
                self._cache[sid] = copy.deepcopy(ledger)
            except OSError as exc:
                log.error(
                    "fingpt_harness_ledger_save_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError(
                    "保存外置 Harness 会话账本失败", "harness_ledger_save_failed", 500
                ) from exc
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

    def invalidate(self, sid: str) -> None:
        with self._lock:
            self._cache.pop(sid, None)


def append_source(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    source_kind: str,
    title: str,
    provider: str = "",
    dataset_id: str | None = None,
    as_of: str | None = None,
    url: str | None = None,
    accessed_at: str | None = None,
    excerpt: str | None = None,
    query_group: str | None = None,
    institution: str | None = None,
    source_date: str | None = None,
    local_lake_hit: bool = False,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Register or deduplicate a numbered [S1]..[Sn] source with strict source_kind separation."""
    clean_url = sanitize_url(url)
    clean_dataset = str(dataset_id).strip() if dataset_id else None
    kind = normalize_source_kind(source_kind, url=clean_url, dataset_id=clean_dataset)
    clean_title = str(title or clean_dataset or clean_url or "参考来源").strip()[:240]
    clean_provider = str(
        provider or ("DataHub" if kind == "datahub" else "Web" if kind == "web" else "Workspace")
    ).strip()[:120]
    clean_asof = str(as_of).strip()[:64] if as_of else None
    clean_accessed = (
        str(accessed_at).strip()[:64] if accessed_at else (utc_now_iso() if kind == "web" else None)
    )
    clean_excerpt = str(excerpt).strip()[:600] if excerpt else None

    norm_url = normalize_web_url(clean_url) if kind == "web" else ""
    probe_item = {
        "title": clean_title,
        "provider": clean_provider,
        "url": clean_url,
        "accessed_at": clean_accessed,
        "excerpt": clean_excerpt,
        "visit_count": 1,
    }
    td_key = _web_title_domain_key(probe_item) if kind == "web" else None

    for existing in ledger["sources"]:
        if existing.get("source_kind") != kind:
            continue
        if kind == "datahub" and clean_dataset and existing.get("dataset_id") == clean_dataset:
            return existing
        if kind == "web":
            existing_norm = normalize_web_url(existing.get("url"))
            existing_td = _web_title_domain_key(existing)
            if (norm_url and existing_norm and existing_norm == norm_url) or (
                td_key and existing_td and existing_td == td_key
            ):
                _merge_web_source(existing, probe_item)
                return existing
        if (
            kind == "document"
            and clean_title
            and existing.get("title") == clean_title
            and existing.get("turn_id") == turn_id
        ):
            return existing

    num = int(ledger.get("next_source_number") or (len(ledger["sources"]) + 1))
    source_id = f"S{num}"
    ledger["next_source_number"] = num + 1
    item = {
        "id": source_id,
        "source_kind": kind,
        "title": clean_title,
        "provider": clean_provider,
        "dataset_id": clean_dataset if kind == "datahub" else None,
        "as_of": clean_asof,
        "url": clean_url if kind == "web" else None,
        "accessed_at": clean_accessed,
        "excerpt": clean_excerpt,
        "turn_id": turn_id,
        "visit_count": 1,
    }
    if query_group and str(query_group).strip():
        item["query_group"] = str(query_group).strip()[:80]
    if institution and str(institution).strip():
        item["institution"] = str(institution).strip()[:80]
    if source_date and str(source_date).strip():
        item["source_date"] = str(source_date).strip()[:32]
    if local_lake_hit:
        item["local_lake_hit"] = True
    _attach_attribution(
        item,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    _enrich_source_metadata(item)
    ledger["sources"].append(item)
    return item


def upsert_step(
    ledger: dict[str, Any],
    *,
    step_id: str,
    turn_id: str,
    kind: Literal["thinking", "tool_call", "step"],
    title: str,
    tool_name: str | None = None,
    status: str = "completed",
    summary: str = "",
    arguments: Any = None,
    result_summary: str | None = None,
    source_ids: list[str] | None = None,
    duration_ms: int | None = None,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Create or update a collapsible step/thinking/tool_call entry in the ledger."""
    safe_args = activity_value(arguments) if arguments is not None else None
    safe_summary = str(summary or "")[:4000]
    safe_result = str(result_summary)[:4000] if result_summary is not None else None
    clean_sids = [str(s) for s in (source_ids or []) if isinstance(s, str) and s.strip()]

    for existing in ledger["steps"]:
        if existing.get("id") == step_id and existing.get("turn_id") == turn_id:
            if title:
                existing["title"] = str(title)[:240]
            if tool_name is not None:
                existing["tool_name"] = str(tool_name)[:120] or None
            if status:
                existing["status"] = str(status)[:40]
            if safe_summary:
                if kind == "thinking" and existing.get("summary") and status == "running":
                    existing["summary"] = (existing["summary"] + safe_summary)[:8000]
                else:
                    existing["summary"] = safe_summary
            if safe_args is not None:
                existing["arguments"] = safe_args
            if safe_result is not None:
                existing["result_summary"] = safe_result
            if clean_sids:
                merged_ids = list(existing.get("source_ids") or [])
                for sid in clean_sids:
                    if sid not in merged_ids:
                        merged_ids.append(sid)
                existing["source_ids"] = merged_ids
            if duration_ms is not None:
                existing["duration_ms"] = _safe_int(duration_ms)
            _attach_attribution(
                existing,
                collab_branch_id=collab_branch_id,
                agent_label=agent_label,
                harness_id=harness_id,
                model_id=model_id,
            )
            return existing

    entry = {
        "id": step_id,
        "turn_id": turn_id,
        "kind": kind,
        "title": str(title or tool_name or kind)[:240],
        "tool_name": str(tool_name)[:120] if tool_name else None,
        "status": str(status or "completed")[:40],
        "summary": safe_summary,
        "arguments": safe_args,
        "result_summary": safe_result,
        "source_ids": clean_sids,
        "duration_ms": _safe_int(duration_ms),
    }
    _attach_attribution(
        entry,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    ledger["steps"].append(entry)
    return entry


def upsert_timeline_item(
    ledger: dict[str, Any],
    *,
    item_id: str,
    turn_id: str,
    item_type: Literal["narration", "action", "system_milestone", "final_answer"],
    kind: str,
    status: Literal["running", "completed", "failed", "info"] = "completed",
    summary: str = "",
    detail: str | None = None,
    tool_name: str | None = None,
    inner_tool_name: str | None = None,
    skill_id: str | None = None,
    skill_name: str | None = None,
    duration_ms: int | None = None,
    append_summary: bool = False,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Create or update an ordered interleaved timeline entry in the session ledger."""
    timeline = ledger.setdefault("timeline", [])
    clean_summary = str(summary or "")[:4000]
    clean_detail = str(detail)[:4000] if detail is not None else None
    clean_tool = strip_mcp_tool_prefix(tool_name)[:120] if tool_name else None
    clean_inner = strip_mcp_tool_prefix(inner_tool_name)[:120] if inner_tool_name else clean_tool
    clean_skill_id = str(skill_id).strip()[:120] if skill_id else None
    clean_skill_name = str(skill_name).strip()[:120] if skill_name else None

    for existing in timeline:
        if existing.get("id") == item_id and existing.get("turn_id") == turn_id:
            if status:
                existing["status"] = status
            if clean_summary:
                if append_summary and existing.get("summary"):
                    existing["summary"] = (str(existing["summary"]) + clean_summary)[:4000]
                else:
                    existing["summary"] = clean_summary
            if clean_detail is not None:
                existing["detail"] = clean_detail
            if clean_tool:
                existing["tool_name"] = clean_tool
            if clean_inner:
                existing["inner_tool_name"] = clean_inner
            if clean_skill_id:
                existing["skill_id"] = clean_skill_id
            if clean_skill_name:
                existing["skill_name"] = clean_skill_name
            if duration_ms is not None:
                existing["duration_ms"] = _safe_int(duration_ms)
            _attach_attribution(
                existing,
                collab_branch_id=collab_branch_id,
                agent_label=agent_label,
                harness_id=harness_id,
                model_id=model_id,
            )
            return existing

    seq = int(ledger.get("next_timeline_seq") or (len(timeline) + 1))
    ledger["next_timeline_seq"] = seq + 1
    entry: dict[str, Any] = {
        "id": item_id,
        "seq": seq,
        "turn_id": turn_id,
        "type": item_type,
        "kind": str(kind or item_type)[:40],
        "tool_name": clean_tool,
        "inner_tool_name": clean_inner,
        "skill_id": clean_skill_id,
        "skill_name": clean_skill_name,
        "status": status,
        "summary": clean_summary,
        "detail": clean_detail,
        "duration_ms": _safe_int(duration_ms),
        "created_at": utc_now_iso(),
    }
    _attach_attribution(
        entry,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    timeline.append(entry)
    return entry


def _synthesize_legacy_timeline_for_turn(
    turn_id: str,
    steps: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Project clean timeline entries from historical turns that only persisted `steps`."""
    out: list[dict[str, Any]] = []
    seq = 1
    for step in steps:
        if not isinstance(step, dict) or step.get("turn_id") != turn_id:
            continue
        skind = str(step.get("kind") or "step")
        raw_tool = step.get("tool_name")
        inner_tool, inner_args = (
            unwrap_tool_call(raw_tool, step.get("arguments")) if raw_tool else ("", None)
        )
        skill_id, skill_name = (
            extract_skill_identity(raw_tool, step.get("arguments")) if raw_tool else (None, None)
        )
        if skind == "steered":
            item_type = "system_milestone"
            t_kind = "steer"
            summary = str(step.get("summary") or step.get("title") or "用户中途纠偏")
        elif skind == "thinking":
            summary = str(step.get("summary") or "").strip()
            if not summary:
                continue
            item_type = "action"
            t_kind = "thinking"
        else:
            item_type = "action"
            t_kind = classify_tool_timeline_kind(inner_tool) if inner_tool else "tool_call"
            summary = (
                format_tool_summary(
                    inner_tool, inner_args, skill_name=skill_name, skill_id=skill_id
                )
                if inner_tool
                else str(step.get("title") or "执行步骤")
            )
        raw_status = str(step.get("status") or "completed").lower()
        t_status = (
            raw_status if raw_status in {"running", "completed", "failed", "info"} else "completed"
        )
        detail = step.get("result_summary") or step.get("summary")
        if t_status == "failed" and detail:
            detail = unwrap_mcp_error_message(detail)
        out.append(
            {
                "id": f"tl-legacy-{step.get('id') or seq}",
                "seq": seq,
                "turn_id": turn_id,
                "type": item_type,
                "kind": t_kind,
                "tool_name": inner_tool or None,
                "inner_tool_name": inner_tool or None,
                "skill_id": skill_id,
                "skill_name": skill_name,
                "status": t_status,
                "summary": summary[:400],
                "detail": str(detail)[:1200] if detail else None,
                "duration_ms": _safe_int(step.get("duration_ms")),
                "created_at": "",
            }
        )
        seq += 1
    return out


def project_session_summary(
    row: dict[str, Any], ledger: dict[str, Any] | None = None
) -> dict[str, Any]:
    turns = ledger.get("turns", []) if isinstance(ledger, dict) else []
    last_turn = copy.deepcopy(turns[-1]) if turns and isinstance(turns[-1], dict) else None
    if last_turn is not None and last_turn.get("harness_name"):
        last_turn["harness_name"] = normalize_harness_display_name(last_turn["harness_name"])
    mode = row.get("research_mode") or row.get("harness_mode") or "quick"
    deep_research = (
        bool(row["deep_research"])
        if isinstance(row.get("deep_research"), bool)
        else mode in {"deep", "agent"}
    )
    return {
        "id": row["id"],
        "title": row.get("title") or "新研究会话",
        "session_family": row.get("session_family") or SESSION_FAMILY_EXTERNAL,
        "harness_id": row.get("harness_id") or "",
        "harness_name": normalize_harness_display_name(
            row.get("harness_name") or row.get("harness_id") or ""
        ),
        "model": row.get("model") or "",
        "reasoning_effort": normalize_reasoning_effort(row.get("reasoning_effort")),
        "mode": mode,
        "deep_research": deep_research,
        "status": row.get("status") or "idle",
        "turn_count": len(turns),
        "last_turn_meta": last_turn,
        "created_at": float(row.get("created_at") or row.get("updated_at") or 0.0),
        "updated_at": float(row.get("updated_at") or 0.0),
    }


_NON_DATA_GAP_TOOLS = frozenset(
    {
        "read",
        "read_file",
        "view_file",
        "cat",
        "open_file",
        "write",
        "write_file",
        "write_to_file",
        "edit",
        "edit_file",
        "replace_file_content",
        "multi_replace_file_content",
        "apply_patch",
        "patch",
        "notebookedit",
        "glob",
        "grep",
        "ripgrep",
        "find_by_name",
        "grep_search",
        "list_dir",
        "ls",
        "find",
        "shell",
        "bash",
        "exec",
        "command",
        "terminal",
        "run_command",
        "run_shell_command",
        "todo",
        "todowrite",
        "todoread",
        "task",
        "agent",
        "reasoning",
        "thought",
        "thinking",
        "plan",
        "命令执行",
        "思考过程",
        "推理思考",
        "读取文件",
        "写入文件",
    }
)


def compute_quality_summary(
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute source caliber breakdown and clean deduplicated Chinese warnings (no raw MCP dict leaks)."""
    sources = deduplicate_sources([s for s in ledger.get("sources", []) if isinstance(s, dict)])
    datahub_count = sum(1 for s in sources if s.get("source_kind") == "datahub")
    web_count = sum(1 for s in sources if s.get("source_kind") == "web")
    doc_sources = sum(1 for s in sources if s.get("source_kind") == "document")
    input_docs = sum(
        1
        for f in (workspace_files or [])
        if isinstance(f, dict) and f.get("category") in {"uploads", "references"}
    )
    document_count = max(doc_sources, input_docs)

    # Group deduplicated tools by normalized Chinese reason to avoid noisy repeat lines.
    grouped_by_reason: dict[str, list[str]] = {}
    for step in ledger.get("steps", []):
        if not isinstance(step, dict) or step.get("status") != "failed":
            continue
        step_kind = str(step.get("kind") or "").strip().lower()
        if step_kind == "thinking":
            continue
        raw_tool = step.get("tool_name")
        inner_tool, _ = (
            unwrap_tool_call(raw_tool, step.get("arguments")) if raw_tool else ("", None)
        )
        tool_low = inner_tool.lower()
        raw_title = str(step.get("title") or inner_tool or "工具调用").strip()
        title_low = raw_title.lower()
        if (
            is_meta_discovery_tool(tool_low)
            or tool_low in _NON_DATA_GAP_TOOLS
            or title_low in _NON_DATA_GAP_TOOLS
            or classify_tool_timeline_kind(inner_tool or raw_title)
            in {"command", "file_read", "file_write", "thinking", "skill"}
        ):
            continue
        raw_detail = str(step.get("result_summary") or step.get("summary") or "").strip()
        if (
            web_count > 0
            and not raw_detail
            and (
                "web_search" in tool_low
                or tool_low in {"web", "search"}
                or raw_title in {"联网搜索", "web_search", "Web Search"}
            )
        ):
            continue
        label = _FRIENDLY_TOOL_LABELS.get(tool_low) or (inner_tool or raw_title)
        reason = unwrap_mcp_error_message(raw_detail) if raw_detail else "未取得结果"
        bucket = grouped_by_reason.setdefault(reason, [])
        if label not in bucket:
            bucket.append(label)

    gaps: list[str] = []
    for reason, labels in grouped_by_reason.items():
        joined_labels = "、".join(labels[:5])
        if len(labels) > 5:
            joined_labels += f" 等 {len(labels)} 项"
        gaps.append(
            f"{joined_labels}（{reason}）"
            if reason != "未取得结果"
            else f"{joined_labels} 未取得结果"
        )
        if len(gaps) >= 10:
            break

    return {
        "source_count": len(sources),
        "datahub_count": datahub_count,
        "web_count": web_count,
        "document_count": document_count,
        "gaps": gaps,
    }


def project_session_detail(
    row: dict[str, Any],
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]],
    *,
    active_turn_id: str | None = None,
    last_event_seq: int = 0,
    input_files: list[dict[str, Any]] | None = None,
    artifact_files: list[dict[str, Any]] | None = None,
    user_notes: dict[str, Any] | None = None,
    ai_notes: list[dict[str, Any]] | None = None,
    todo_progress: dict[str, Any] | None = None,
    todo_tree: list[dict[str, Any]] | None = None,
    ai_note_groups: list[dict[str, Any]] | None = None,
    organization: dict[str, Any] | None = None,
    mounted_capabilities: dict[str, Any] | None = None,
    has_configured_delivery_channels: bool = False,
) -> dict[str, Any]:
    """Project the unified SessionDetail JSON contract across M1-M3 + V2-M1 timeline & capabilities."""
    status = "running" if active_turn_id else (row.get("status") or "idle")
    if status == "running" and active_turn_id is None:
        status = "interrupted"

    deduped_sources = deduplicate_sources(
        [s for s in ledger.get("sources", []) if isinstance(s, dict)]
    )
    raw_steps = [s for s in ledger.get("steps", []) if isinstance(s, dict)]
    raw_timeline = [t for t in ledger.get("timeline", []) if isinstance(t, dict)]

    timeline_by_turn: dict[str, list[dict[str, Any]]] = {}
    for entry in raw_timeline:
        tid = str(entry.get("turn_id") or "")
        timeline_by_turn.setdefault(tid, []).append(copy.deepcopy(entry))
    for entries in timeline_by_turn.values():
        entries.sort(key=lambda item: int(item.get("seq") or 0))

    projected_turns: list[dict[str, Any]] = []
    turns_by_id: dict[str, dict[str, Any]] = {}
    for raw_t in ledger.get("turns", []):
        if not isinstance(raw_t, dict) or not raw_t.get("turn_id"):
            continue
        t_copy = copy.deepcopy(raw_t)
        if t_copy.get("harness_name"):
            t_copy["harness_name"] = normalize_harness_display_name(t_copy["harness_name"])
        raw_tk = str(t_copy.get("turn_kind") or "standard").strip().lower()
        t_copy["turn_kind"] = raw_tk if raw_tk in VALID_TURN_KINDS else "standard"
        if isinstance(t_copy.get("cross_review_meta"), dict):
            crm = t_copy["cross_review_meta"]
            if crm.get("target_harness_name"):
                crm["target_harness_name"] = normalize_harness_display_name(
                    crm["target_harness_name"]
                )
            if crm.get("reviewer_harness_name"):
                crm["reviewer_harness_name"] = normalize_harness_display_name(
                    crm["reviewer_harness_name"]
                )
        if isinstance(t_copy.get("collaboration_meta"), dict):
            cm = t_copy["collaboration_meta"]
            if isinstance(cm.get("lead"), dict) and cm["lead"].get("harness_name"):
                cm["lead"]["harness_name"] = normalize_harness_display_name(
                    cm["lead"]["harness_name"]
                )
            if isinstance(cm.get("branches"), list):
                for br in cm["branches"]:
                    if isinstance(br, dict) and br.get("harness_name"):
                        br["harness_name"] = normalize_harness_display_name(br["harness_name"])
        tid = str(t_copy["turn_id"])
        t_timeline = timeline_by_turn.get(tid)
        if not t_timeline:
            t_timeline = _synthesize_legacy_timeline_for_turn(tid, raw_steps)
        t_copy["timeline"] = t_timeline
        if (
            str(t_copy.get("status") or "") == "failed"
            and not str(t_copy.get("error") or "").strip()
        ):
            for st in reversed(raw_steps):
                if (
                    st.get("turn_id") == tid
                    and st.get("status") == "failed"
                    and str(st.get("summary") or "").strip()
                ):
                    t_copy["error"] = str(st.get("summary") or "").strip()
                    break
        projected_turns.append(t_copy)
        turns_by_id[tid] = t_copy

    all_timeline = (
        sorted(copy.deepcopy(raw_timeline), key=lambda item: int(item.get("seq") or 0))
        if raw_timeline
        else [item for t in projected_turns for item in t.get("timeline", [])]
    )

    file_attributions = (
        ledger.get("file_attributions") if isinstance(ledger.get("file_attributions"), dict) else {}
    )
    attributed_workspace_files = apply_file_attributions(workspace_files, file_attributions)

    from .citations import reconcile_report_citations

    messages: list[dict[str, Any]] = []
    for msg in ledger.get("messages", []):
        if not isinstance(msg, dict):
            continue
        item = copy.deepcopy(msg)
        tid = item.get("turn_id")
        if item.get("role") == "assistant":
            if tid and tid in turns_by_id:
                turn_rec = turns_by_id[tid]
                item["turn_meta"] = copy.deepcopy(turn_rec)
                item["turn_kind"] = turn_rec.get("turn_kind", "standard")
                if isinstance(turn_rec.get("cross_review_meta"), dict):
                    item["cross_review_meta"] = copy.deepcopy(turn_rec["cross_review_meta"])
                if isinstance(turn_rec.get("collaboration_meta"), dict):
                    item["collaboration_meta"] = copy.deepcopy(turn_rec["collaboration_meta"])
            if not item.get("streaming") and deduped_sources and isinstance(item.get("text"), str):
                reconciled = reconcile_report_citations(
                    item["text"],
                    deduped_sources,
                    turn_id=str(tid or ""),
                    workspace_files=attributed_workspace_files,
                    allow_register=True,
                )
                item["text"] = reconciled.text
                deduped_sources = reconciled.sources
        messages.append(item)

    resolved_inputs = (
        copy.deepcopy(input_files)
        if input_files is not None
        else [
            {
                **copy.deepcopy(f),
                "included_in_turn": bool(f.get("included_in_turn", True)),
                "source_type": str(
                    f.get("source_type")
                    or ("upload" if f.get("category") == "uploads" else "knowledge")
                ),
            }
            for f in attributed_workspace_files
            if isinstance(f, dict) and f.get("category") in {"uploads", "references"}
        ]
    )
    resolved_artifacts = apply_file_attributions(
        (
            artifact_files
            if artifact_files is not None
            else [
                f
                for f in attributed_workspace_files
                if isinstance(f, dict) and f.get("category") == "artifacts"
            ]
        ),
        file_attributions,
    )
    resolved_user_notes = (
        copy.deepcopy(user_notes)
        if isinstance(user_notes, dict)
        else {"content": "", "inject_to_context": False, "updated_at": 0.0}
    )
    resolved_ai_notes = copy.deepcopy(ai_notes) if isinstance(ai_notes, list) else []
    resolved_todo_progress = (
        copy.deepcopy(todo_progress) if isinstance(todo_progress, dict) else None
    )
    if isinstance(todo_tree, list):
        resolved_todo_tree = copy.deepcopy(todo_tree)
    elif isinstance(resolved_todo_progress, dict) and isinstance(
        resolved_todo_progress.get("tree"), list
    ):
        resolved_todo_tree = copy.deepcopy(resolved_todo_progress["tree"])
    else:
        resolved_todo_tree = []
    if isinstance(resolved_todo_progress, dict):
        resolved_todo_progress["tree"] = copy.deepcopy(resolved_todo_tree)
    resolved_ai_note_groups = (
        copy.deepcopy(ai_note_groups) if isinstance(ai_note_groups, list) else []
    )
    resolved_notify_channels = [
        str(c).strip()
        for c in (ledger.get("notify_channel_ids") or [])
        if isinstance(c, str) and str(c).strip()
    ][:10]
    resolved_notify_on_complete = bool(ledger.get("notify_on_complete", False))
    resolved_org = (
        copy.deepcopy(organization)
        if isinstance(organization, dict)
        else {
            "pinned": bool(row.get("pinned", False)),
            "archived": bool(row.get("archived", False)),
            "folder_id": row.get("folder_id"),
        }
    )
    resolved_caps = (
        copy.deepcopy(mounted_capabilities)
        if isinstance(mounted_capabilities, dict)
        else {
            "mcp_modules": [
                {"id": "datahub", "label": "DataHub", "enabled": True},
                {"id": "pit", "label": "PIT", "enabled": True},
                {"id": "knowledge", "label": "知识库", "enabled": False},
                {"id": "reports", "label": "研报库", "enabled": True},
                {"id": "intel", "label": "情报日历", "enabled": True},
                {"id": "skills", "label": "Skills", "enabled": True},
            ],
            "active_skills": [],
            "pinned_skills": [],
            "as_of": row.get("as_of"),
        }
    )

    mode = row.get("research_mode") or row.get("harness_mode") or "quick"
    deep_research = (
        bool(row["deep_research"])
        if isinstance(row.get("deep_research"), bool)
        else mode in {"deep", "agent"}
    )

    session_error: str | None = None
    if status == "failed" and active_turn_id is None:
        latest_turn = projected_turns[-1] if projected_turns else None
        if isinstance(latest_turn, dict):
            turn_err = str(latest_turn.get("error") or "").strip()
            if turn_err:
                session_error = turn_err
            else:
                latest_tid = str(latest_turn.get("turn_id") or "")
                for st in reversed(raw_steps):
                    if (
                        st.get("turn_id") == latest_tid
                        and st.get("status") == "failed"
                        and str(st.get("summary") or "").strip()
                    ):
                        session_error = str(st.get("summary") or "").strip()
                        break

    return {
        "id": row["id"],
        "title": row.get("title") or "新研究会话",
        "session_family": SESSION_FAMILY_EXTERNAL,
        "harness_id": row.get("harness_id") or "",
        "harness_name": normalize_harness_display_name(
            row.get("harness_name") or row.get("harness_id") or ""
        ),
        "model": row.get("model") or "",
        "reasoning_effort": normalize_reasoning_effort(row.get("reasoning_effort")),
        "mode": mode,
        "deep_research": deep_research,
        "status": status,
        "error": session_error,
        "active_turn_id": active_turn_id,
        "last_event_seq": max(0, int(last_event_seq)),
        "can_cancel": bool(active_turn_id),
        "as_of": row.get("as_of"),
        "created_at": float(row.get("created_at") or row.get("updated_at") or 0.0),
        "updated_at": float(row.get("updated_at") or 0.0),
        "messages": messages,
        "plan": copy.deepcopy(ledger.get("plan", [])),
        "sources": deduped_sources,
        "steps": copy.deepcopy(raw_steps),
        "timeline": all_timeline,
        "workspace_files": attributed_workspace_files,
        "input_files": resolved_inputs,
        "artifact_files": resolved_artifacts,
        "user_notes": resolved_user_notes,
        "ai_notes": resolved_ai_notes,
        "todo_progress": resolved_todo_progress,
        "todo_tree": resolved_todo_tree,
        "ai_note_groups": resolved_ai_note_groups,
        "notify_on_complete": resolved_notify_on_complete,
        "notify_channel_ids": resolved_notify_channels,
        "has_configured_delivery_channels": bool(has_configured_delivery_channels),
        "organization": resolved_org,
        "mounted_capabilities": resolved_caps,
        "quality_summary": compute_quality_summary(ledger, workspace_files),
        "turns": projected_turns,
    }
