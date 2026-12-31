"""URL sanitization, focus normalization, source enrichment, and deduplication for FinGPT harness."""

from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .inputs import _safe_int
from .tool_formatting import (
    _FRIENDLY_TOOL_LABELS,
    is_meta_or_error_source,
    strip_mcp_tool_prefix,
    unwrap_tool_call,
)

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
    from ..citations import align_report_citations as _align_report_citations

    return _align_report_citations(
        markdown,
        sources,
        ledger=ledger,
        turn_id=turn_id,
        workspace_files=workspace_files,
    )
