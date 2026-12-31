"""Extract and record DataHub, Web, and Document sources from MCP tool results."""

from __future__ import annotations

import json
from typing import Any

from ..events import append_source, sanitize_url, utc_now_iso
from .constants import (
    _URL_IN_TEXT_RE,
    _summarize_tool_title,
    is_datahub_tool,
    is_document_library_tool,
    is_meta_discovery_tool,
    is_web_search_tool,
    unwrap_execute_tool_name,
)


def _try_parse_json(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        return json.loads(stripped)
    except ValueError:
        return None


def _unwrap_mcp_payload(parsed: Any) -> Any:
    """Unwrap MCP CallToolResult envelopes (`structuredContent`/`structured_content`/`content[].text`)."""
    if not isinstance(parsed, dict):
        return parsed
    for key in ("structuredContent", "structured_content"):
        inner = parsed.get(key)
        if isinstance(inner, (dict, list)) and inner:
            return inner
    content = parsed.get("content")
    if isinstance(content, list) and content:
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                inner = _try_parse_json(block["text"])
                if inner is not None:
                    return inner
    return parsed


def _build_datahub_excerpt(rec: dict[str, Any]) -> str | None:
    excerpt = rec.get("summary") or rec.get("excerpt")
    if isinstance(excerpt, str) and excerpt.strip():
        return excerpt.strip()
    parts: list[str] = []
    row_count = rec.get("row_count")
    if isinstance(row_count, int):
        parts.append(f"返回 {row_count} 条 DataHub 记录")
    cols = rec.get("columns")
    if isinstance(cols, list) and cols:
        col_names = [str(c) for c in cols[:8] if str(c).strip()]
        if col_names:
            parts.append("字段: " + ", ".join(col_names))
    if not parts and isinstance(rec.get("sample"), list) and rec["sample"]:
        first = rec["sample"][0]
        if isinstance(first, dict):
            col_names = [str(k) for k in list(first.keys())[:8]]
            parts.append(f"样例 {len(rec['sample'])} 条 · 字段: {', '.join(col_names)}")
    return " · ".join(parts) if parts else None


def _is_error_tool_result(result: Any, parsed: Any) -> bool:
    """Return True when a tool call failed, returned an error envelope, or is unconfigured."""
    if isinstance(result, dict):
        if result.get("isError") is True or result.get("is_error") is True:
            return True
        if result.get("error") and not result.get("rows") and not result.get("items"):
            return True
    if not isinstance(parsed, dict):
        return False
    if parsed.get("isError") is True or parsed.get("is_error") is True:
        return True
    if parsed.get("error"):
        return True
    status_low = str(parsed.get("status") or "").strip().lower()
    if status_low in {"error", "failed", "unconfigured", "unavailable", "quiet_hours"}:
        return True
    if parsed.get("available") is False and not parsed.get("items") and not parsed.get("content"):
        return True
    if parsed.get("error_code") and parsed.get("data_success") is not True:
        return True
    return bool(
        parsed.get("data_success") is False
        and not parsed.get("rows")
        and not parsed.get("sample")
        and not parsed.get("items")
    )


def _extract_document_sources(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    tool_name: str,
    parsed: Any,
) -> list[dict[str, Any]]:
    """Record Knowledge Base / Report Library hits into the ledger as source_kind='document'."""
    if not isinstance(parsed, dict):
        return []
    added: list[dict[str, Any]] = []
    is_knowledge = tool_name in {"search_knowledge", "read_knowledge_doc"}
    default_provider = "知识库" if is_knowledge else "内部研报库"

    if tool_name in {"search_knowledge", "search_report_library"}:
        raw_items = parsed.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return []
        for entry in raw_items[:10]:
            if not isinstance(entry, dict):
                continue
            title = str(
                entry.get("title") or entry.get("source_id") or entry.get("doc_id") or ""
            ).strip()
            if not title:
                continue
            provider = str(entry.get("kb_name") or default_provider).strip() or default_provider
            as_of = entry.get("period_label") or entry.get("updated_at")
            excerpt = str(entry.get("excerpt") or "").strip() or None
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="document",
                    title=title,
                    provider=provider,
                    as_of=str(as_of) if as_of else None,
                    excerpt=excerpt[:240] if excerpt else None,
                )
            )
        return added

    content = str(parsed.get("content") or "").strip()
    if not content:
        return []
    title = str(
        parsed.get("title")
        or parsed.get("filename")
        or parsed.get("doc_id")
        or parsed.get("run_id")
        or default_provider
    ).strip()
    added.append(
        append_source(
            ledger,
            turn_id=turn_id,
            source_kind="document",
            title=title,
            provider=default_provider,
            as_of=str(parsed.get("version")) if parsed.get("version") else None,
            excerpt=content[:240],
        )
    )
    return added


def extract_sources_from_tool_result(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    tool_name: str,
    arguments: Any = None,
    result: Any = None,
) -> list[dict[str, Any]]:
    """Extract and record DataHub vs Web vs Document sources from a tool result."""
    added: list[dict[str, Any]] = []
    raw_parsed = _try_parse_json(result)
    parsed = _unwrap_mcp_payload(raw_parsed)

    effective_tool, effective_args = unwrap_execute_tool_name(tool_name, arguments, parsed)
    if is_meta_discovery_tool(tool_name) or is_meta_discovery_tool(effective_tool):
        return added
    if _is_error_tool_result(result, parsed) or _is_error_tool_result(raw_parsed, raw_parsed):
        return added

    if is_document_library_tool(effective_tool):
        return _extract_document_sources(
            ledger,
            turn_id=turn_id,
            tool_name=effective_tool,
            parsed=parsed,
        )

    has_dataset_payload = isinstance(parsed, dict) and bool(parsed.get("dataset_id"))
    if is_datahub_tool(effective_tool) or (
        not is_web_search_tool(effective_tool) and has_dataset_payload
    ):
        canon = effective_tool
        records = (
            parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
        )
        for rec in records:
            if not isinstance(rec, dict):
                continue
            dataset_id = (
                rec.get("dataset_id")
                or rec.get("query_id")
                or (rec.get("meta") or {}).get("dataset_id")
                if isinstance(rec.get("meta"), dict)
                else rec.get("dataset_id") or rec.get("query_id")
            )
            provider = str(
                rec.get("provider")
                or rec.get("source")
                or (rec.get("meta") or {}).get("provider", "")
                if isinstance(rec.get("meta"), dict)
                else rec.get("provider") or rec.get("source") or "DataHub"
            )
            as_of = rec.get("as_of") or rec.get("retrieved_at") or rec.get("trade_date")
            rec_rows = rec.get("rows")
            single_notice_title = ""
            if (
                isinstance(rec_rows, list)
                and len(rec_rows) == 1
                and isinstance(rec_rows[0], dict)
                and isinstance(rec_rows[0].get("notice_title"), str)
            ):
                single_notice_title = rec_rows[0]["notice_title"].strip()
            title = str(
                rec.get("title")
                or rec.get("name")
                or (
                    f"DataHub · {canon} ({single_notice_title[:36]})"
                    if single_notice_title
                    else _summarize_tool_title(canon, effective_args)
                )
            )
            excerpt = _build_datahub_excerpt(rec)
            raw_pmeta = rec.get("provider_metadata")
            pmeta: dict[str, Any] = raw_pmeta if isinstance(raw_pmeta, dict) else {}
            local_lake_hit = bool(
                rec.get("unified_lake_hit")
                or rec.get("local_store_hit")
                or rec.get("warehouse_hit")
                or pmeta.get("unified_lake_hit")
                or pmeta.get("local_store_hit")
                or pmeta.get("warehouse_hit")
                or pmeta.get("local_store_stitched")
            )
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="datahub",
                    title=title,
                    provider=provider or "DataHub",
                    dataset_id=str(dataset_id) if dataset_id else f"{canon}:{turn_id}",
                    as_of=str(as_of) if as_of else None,
                    excerpt=str(excerpt) if excerpt else None,
                    local_lake_hit=local_lake_hit,
                )
            )
        if not added:
            args_dict = effective_args
            title = _summarize_tool_title(canon, args_dict)
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="datahub",
                    title=title,
                    provider="DataHub",
                    dataset_id=f"{canon}:{turn_id}",
                    as_of=str(args_dict.get("as_of")) if args_dict.get("as_of") else None,
                    excerpt=(
                        str(result)[:240] if isinstance(result, str) and result.strip() else None
                    ),
                )
            )
        return added

    if is_web_search_tool(effective_tool):
        items: list[dict[str, Any]] = []
        if isinstance(parsed, dict):
            for key in ("results", "items", "sources", "citations", "links"):
                if isinstance(parsed.get(key), list):
                    items.extend(x for x in parsed[key] if isinstance(x, dict))
            if not items and parsed.get("url"):
                items.append(parsed)
        elif isinstance(parsed, list):
            items.extend(x for x in parsed if isinstance(x, dict))

        for entry in items[:15]:
            url = sanitize_url(entry.get("url") or entry.get("href") or entry.get("link"))
            if not url:
                continue
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="web",
                    title=str(entry.get("title") or entry.get("name") or url),
                    provider=str(entry.get("source") or entry.get("domain") or "外部网页"),
                    url=url,
                    accessed_at=str(entry.get("accessed_at") or utc_now_iso()),
                    excerpt=str(
                        entry.get("snippet") or entry.get("excerpt") or entry.get("summary") or ""
                    )
                    or None,
                )
            )

        if not added and isinstance(result, str):
            for match in _URL_IN_TEXT_RE.findall(result)[:8]:
                url = sanitize_url(match.rstrip(".,;)"))
                if not url:
                    continue
                added.append(
                    append_source(
                        ledger,
                        turn_id=turn_id,
                        source_kind="web",
                        title=url,
                        provider="外部网页",
                        url=url,
                        accessed_at=utc_now_iso(),
                    )
                )
        return added

    return added
