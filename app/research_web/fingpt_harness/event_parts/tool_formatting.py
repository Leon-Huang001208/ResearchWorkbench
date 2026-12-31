"""Tool timeline classification, friendly labels, and MCP error unwrapping for FinGPT harness."""

from __future__ import annotations

import ast
import json
import re
from typing import Any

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
