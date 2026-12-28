"""Authoritative 1:1 citation ledger injection and deterministic reconciliation for FinGPT Harness.

Two-layer provenance guarantee:
1. Prompt Layer (`build_authoritative_source_ledger_block` / `build_citation_discipline_rule`):
   Injects a compact, deduplicated, signal-prioritized `[S#]` source ledger with strict
   anti-renumbering instructions into synthesis, handoff, cross-review, and multi-turn prompts.
2. Post-Processing Layer (`reconcile_report_citations` / `align_report_citations`):
   Detects when an LLM invents a local `[S1]..[Sk]` bibliography whose numbering diverges from
   the session's authoritative `S1..SN` ledger, deterministically maps each local `[Sk]` to its
   best matching session source `S<m>` (or registers a clean workspace `document` source when it
   references real workspace files like `artifacts/...`), rewrites body and legend citations 1:1,
   strips dangling out-of-range `[S#]` tags, and attaches `[S<n>]` after uncited captured URLs —
   all while strictly preserving fenced code blocks, inline code, and already-aligned citations.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from core.observability import get_logger

from .events import (
    _enrich_source_metadata,
    _source_citation_index,
    append_source,
    deduplicate_sources,
    normalize_web_url,
    sanitize_url,
)

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Prompt-layer constants & helpers
# ---------------------------------------------------------------------------

CITATION_DISCIPLINE_RULE = (
    "- **权威来源编号 1:1 铁律（严禁重编 `[S#]`）**：正文行内引用**仅允许使用本会话权威来源账本中真实存在的 `[S#]` 编号**（如 `[S14]`、`[S28]`）；"
    "**严禁自行重新编号为局部 `[S1]..[S7]` 清单**，严禁编造账本中不存在的 `[S#]`，严禁把工作区底稿/脚本/复算表写成 `[S7] 工作区底稿与复算`（工作区文件请直接使用可点击 Markdown 链接如 `[底表复算](artifacts/valuation.csv)`）。"
)

_HIGH_SIGNAL_GROUPS = frozenset(
    {
        "财务报表",
        "个股估值",
        "一致预期",
        "公司公告",
        "研报检索",
        "研报正文",
        "研报库检索",
        "研报库读取",
        "知识库检索",
        "知识库文档",
        "宏观经济序列",
        "个股行情",
        "个股 K 线",
        "指数 K 线",
        "ETF K 线",
        "股东与事件",
        "资金流向",
        "文档资料",
    }
)

_HIGH_SIGNAL_INSTITUTIONS = frozenset(
    {
        "Wind",
        "天软",
        "理杏仁",
        "巨潮资讯",
        "上交所",
        "深交所",
        "SEC",
        "Bloomberg",
        "Reuters",
        "内部研报库",
        "私有知识库",
        "东方财富",
        "财联社",
        "中证网",
    }
)


def build_citation_discipline_rule() -> str:
    """Return the canonical Chinese anti-renumbering citation instruction clause."""
    return CITATION_DISCIPLINE_RULE


def _compact_date(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    m = re.match(r"^(20\d{2}-\d{2}-\d{2})", text)
    if m:
        return m.group(1)
    return text[:16]


def _compact_url_hint(url: Any, max_len: int = 64) -> str:
    clean = sanitize_url(url)
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean
    try:
        parts = urlsplit(clean)
        host = (parts.hostname or "").lower()
        path = parts.path or ""
        budget = max(12, max_len - len(host) - 10)
        trimmed_path = path if len(path) <= budget else path[:budget] + "…"
        return f"{parts.scheme}://{host}{trimmed_path}"
    except ValueError:
        return clean[: max_len - 1] + "…"


def _source_signal_priority(src: dict[str, Any]) -> tuple[int, int, int]:
    """Compute a deterministic priority tuple (higher is more important) for budget selection."""
    kind = str(src.get("source_kind") or "document").lower()
    qgroup = str(src.get("query_group") or "").strip()
    inst = str(src.get("institution") or "").strip()
    visits = int(src.get("visit_count") or 1)

    if kind == "datahub":
        tier = 30
        if qgroup in _HIGH_SIGNAL_GROUPS:
            tier += 8
        if src.get("dataset_id"):
            tier += 4
        if src.get("local_lake_hit"):
            tier += 2
    elif kind == "document":
        tier = 28
        if inst in _HIGH_SIGNAL_INSTITUTIONS:
            tier += 6
    else:  # web
        tier = 16
        if inst in _HIGH_SIGNAL_INSTITUTIONS:
            tier += 6
        if visits > 1:
            tier += min(6, visits * 2)

    richness = 0
    if src.get("source_date") or src.get("as_of"):
        richness += 2
    if src.get("excerpt"):
        richness += 2
    if src.get("url"):
        richness += 1
    if src.get("title"):
        richness += 1

    return (tier, richness, visits)


def _format_authoritative_source_line(src: dict[str, Any], cit_idx: int) -> str:
    """Format a single compact, high-signal authoritative `[S#]` ledger entry."""
    kind = str(src.get("source_kind") or "document").lower()
    kind_label = "DataHub" if kind == "datahub" else ("Web" if kind == "web" else "文档")
    title = re.sub(r"\s+", " ", str(src.get("title") or "").strip())[:96] or "参考来源"
    inst = str(src.get("institution") or src.get("provider") or "").strip()[:32]
    date_str = _compact_date(src.get("source_date") or src.get("as_of"))
    meta_bits: list[str] = [kind_label]
    if inst and inst.lower() != kind_label.lower():
        meta_bits.append(inst)
    if date_str:
        meta_bits.append(date_str)
    if kind == "datahub" and src.get("dataset_id"):
        ds = str(src["dataset_id"]).strip()[:48]
        if ds and ds not in title:
            meta_bits.append(f"dataset_id={ds}")
    elif kind == "web" and src.get("url"):
        url_hint = _compact_url_hint(src["url"], max_len=60)
        if url_hint and url_hint not in title:
            meta_bits.append(url_hint)
    return f"- [S{cit_idx}] {title} ({' | '.join(meta_bits)})"


def _select_prioritized_sources(
    deduped: list[dict[str, Any]],
    max_entries: int,
) -> list[tuple[int, dict[str, Any]]]:
    """Select up to `max_entries` sources preserving branch/group diversity, sorted by citation index."""
    indexed = [(_source_citation_index(src, i), src) for i, src in enumerate(deduped, start=1)]
    if len(indexed) <= max_entries:
        return sorted(indexed, key=lambda pair: pair[0])

    # First pass: ensure at least 1 top-priority source per collab_branch_id and per query_group
    selected_ids: set[int] = set()
    selected: list[tuple[int, dict[str, Any]]] = []
    ranked = sorted(
        indexed,
        key=lambda pair: (_source_signal_priority(pair[1]), -pair[0]),
        reverse=True,
    )

    seen_branches: set[str] = set()
    for cit_idx, src in ranked:
        if len(selected) >= max_entries:
            break
        bid = str(src.get("collab_branch_id") or "").strip()
        if bid and bid not in seen_branches:
            seen_branches.add(bid)
            selected_ids.add(cit_idx)
            selected.append((cit_idx, src))

    seen_groups: set[str] = set()
    for cit_idx, src in ranked:
        if len(selected) >= max_entries:
            break
        if cit_idx in selected_ids:
            continue
        grp = str(src.get("query_group") or "").strip()
        if grp and grp not in seen_groups:
            seen_groups.add(grp)
            selected_ids.add(cit_idx)
            selected.append((cit_idx, src))

    for cit_idx, src in ranked:
        if len(selected) >= max_entries:
            break
        if cit_idx in selected_ids:
            continue
        selected_ids.add(cit_idx)
        selected.append((cit_idx, src))

    selected.sort(key=lambda pair: pair[0])
    return selected


def build_authoritative_source_ledger_block(
    sources: list[dict[str, Any]] | None,
    *,
    workspace_files: list[dict[str, Any]] | None = None,
    max_entries: int = 50,
    max_chars: int = 5500,
    include_rules: bool = True,
    heading: str = "## 本会话权威来源账本（唯一合法 `[S#]` 引用索引）",
) -> str:
    """Build a compact, deduplicated, budget-capped `[S#]` source index for prompt injection."""
    if not isinstance(sources, list) or not sources:
        return ""
    try:
        deduped = deduplicate_sources([s for s in sources if isinstance(s, dict)])
    except Exception as exc:  # noqa: BLE001 - safe prompt construction fallback
        log.warning(
            "fingpt_citation_ledger_block_failed",
            error_type=type(exc).__name__,
        )
        return ""
    if not deduped:
        return ""

    safe_max_entries = max(1, int(max_entries or 50))
    safe_max_chars = max(400, int(max_chars or 5500))

    header_lines: list[str] = [heading]
    if include_rules:
        header_lines.append(
            "引用铁律：正文**仅允许使用下方真实存在的 `[S#]` 编号**；**严禁重新编号为局部 `[S1]..[S7]` 清单**"
            "，严禁编造账本外编号；工作区底稿/脚本/表格请用 Markdown 链接 `[名称](artifacts/...)` 引用，切勿赋予自定义 `[S#]`。"
        )
    header_text = "\n".join(header_lines)

    candidates = _select_prioritized_sources(deduped, safe_max_entries)
    total_count = len(deduped)
    reserve_footer = 110  # room for truncation summary line if needed
    used_chars = len(header_text)
    rendered_lines: list[str] = []

    for cit_idx, src in candidates:
        line = _format_authoritative_source_line(src, cit_idx)
        needed = 1 + len(line)
        if used_chars + needed + reserve_footer > safe_max_chars:
            if not rendered_lines:
                # Always include at least one entry within budget
                avail = max(48, safe_max_chars - used_chars - reserve_footer - 2)
                rendered_lines.append(line[:avail])
            break
        rendered_lines.append(line)
        used_chars += needed

    parts = [header_text, *rendered_lines]
    omitted = total_count - len(rendered_lines)
    if omitted > 0:
        parts.append(
            f"- …（已按高信号优先级展示 {len(rendered_lines)}/{total_count} 条权威来源；仅可引用真实 `[S#]`，禁止自行重编）"
        )

    if isinstance(workspace_files, list) and workspace_files:
        artifact_hints = [
            str(f.get("path") or "").strip()
            for f in workspace_files
            if isinstance(f, dict) and str(f.get("path") or "").strip().startswith("artifacts/")
        ][:8]
        if artifact_hints:
            hint_line = "工作区可直链产物（用 `[名称](路径)` 引用，勿编造 `[S#]`）：" + "、".join(
                f"`{p}`" for p in artifact_hints
            )
            if used_chars + 1 + len(hint_line) <= safe_max_chars:
                parts.append(hint_line)

    result = "\n".join(parts)
    if len(result) > safe_max_chars:
        result = result[: safe_max_chars - 1].rstrip() + "…"
    return result


# ---------------------------------------------------------------------------
# Post-processing layer: code-safe scanning, local legend parsing & matching
# ---------------------------------------------------------------------------

_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_INLINE_CODE_SPLIT_RE = re.compile(r"(``[^`\n]+``|`[^`\n]+`)")

_SOURCE_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s+|\*\*)(?:(?:[0-9一二三四五六七八九十]+(?:\.[0-9]+)*|[（(][一二三四五六七八九十0-9]+[）)]|附录\s*[A-Za-z0-9]*)\s*[、.．:：\-—]?\s*)?"
    r"(?:来源与证据范围|来源与证据清单|来源与证据|数据来源与参考文献|数据来源与引用索引|数据来源与引用|数据来源|参考来源|参考资料|参考文献|引用来源|引用说明|来源说明|来源索引|来源清单|证据来源|主要来源|数据源|来源|Sources|References|Data\s+Sources|Citations|Bibliography|Evidence\s+Sources|Source\s+Legend)"
    r"(?:\s*[（(][^）)\n]{1,30}[）)])?\s*(?:\*\*)?\s*[：:]?\s*$",
    re.IGNORECASE,
)

_ANY_HEADING_RE = re.compile(r"^\s*#{1,6}\s+\S")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")

# Bullet / numbered / bare legend entry: `- [S7] 工作区底稿...` / `7. **[S7]**：...` / `[S7] ...`
_LEGEND_LINE_RE = re.compile(
    r"^(?P<prefix>\s*(?:[-*+]|\d+[.)、])?\s*)(?P<bold_l>\*\*)?\[S(?P<num>[1-9]\d*)\](?P<bold_r>\*\*)?(?P<sep>\s*(?:[:：\-—–|·]\s*|\s+))(?P<desc>.+?)\s*$"
)
# Markdown table legend row: `| [S7] | 工作区底稿 | ... |` or `| S7 | ... |`
_LEGEND_TABLE_ROW_RE = re.compile(
    r"^(?P<prefix>\s*\|\s*)(?P<bold_l>\*\*)?(?P<lb>\[)?S(?P<num>[1-9]\d*)(?P<rb>\])?(?P<bold_r>\*\*)?(?P<sep>\s*\|\s*)(?P<desc>.+?)\s*$"
)
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_TABLE_HEADER_SOURCE_RE = re.compile(
    r"^\s*\|.*(?:编号|来源|出处|ID|Source|Citation|Ref).*\|", re.IGNORECASE
)

# Inline citation groups: `[S7]`, `[S1, S7]`, `[S1、S7]` — never `[S7](url)`
_INLINE_CITATION_GROUP_RE = re.compile(r"\[((?:S[1-9]\d*)(?:\s*[,，、;；]\s*S[1-9]\d*)*)\](?!\()")
_SINGLE_SID_RE = re.compile(r"S([1-9]\d*)")
_ADJACENT_DUP_CIT_RE = re.compile(r"(\[S[1-9]\d*\])(?:\s*\1)+")

# URL & artifact path extraction
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>)\]`'\"，。；：！？】》]+")
_WORKSPACE_PATH_RE = re.compile(
    r"(?:artifacts|uploads|references)/[A-Za-z0-9_.\-/%\u4e00-\u9fff]+",
    re.IGNORECASE,
)
_ARTIFACT_FILENAME_RE = re.compile(
    r"(?<![A-Za-z0-9_/\-.])([A-Za-z0-9_\-\u4e00-\u9fff]{2,80}\.(?:chart\.json|csv|xlsx|xls|py|json|md|pdf|png|jpg|jpeg|svg|tsv))(?![A-Za-z0-9_\-])",
    re.IGNORECASE,
)

# Ticker extraction: suffixed codes (`300750.SZ`, `TSLA.US`, `00700.HK`) and bounded 6-digit A-share codes
_SUFFIXED_TICKER_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z0-9]{1,8}\.(?:SH|SZ|BJ|HK|US|OF|CSI|WI|HI))(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_BARE_ASHARE_RE = re.compile(r"(?<![0-9.])((?:00|30|60|68|83|87|43|92)\d{4})(?![0-9.])")
_DATE_TOKEN_RE = re.compile(r"(?<!\d)(20\d{2})[-/.年](\d{1,2})(?:[-/.月](\d{1,2}))?(?!\d)")

# Workspace artifact intent indicators
_WORKSPACE_INTENT_KEYWORDS = (
    "工作区底稿",
    "底稿与复算",
    "复算底稿",
    "工作区复算",
    "工作区产物",
    "工作区文件",
    "本地脚本",
    "自建脚本",
    "自建模型",
    "本地复算",
    "python复算",
    "python 复算",
    "底表复算",
    "测算底稿",
    "估值底稿",
    "过程笔记",
    "workspace artifact",
    "working paper",
)

# Domain / tool semantic categories
_DOMAIN_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "financials",
        (
            "get_stock_financials",
            "财务报表",
            "财报",
            "年报",
            "季报",
            "中报",
            "利润表",
            "资产负债表",
            "现金流",
            "毛利率",
            "净利润",
            "营收",
            "roe",
            "financials",
            "income statement",
        ),
    ),
    (
        "valuation",
        (
            "get_stock_valuation",
            "个股估值",
            "估值",
            "pe-ttm",
            "pe_ttm",
            "市盈率",
            "市净率",
            "估值分位",
            "valuation",
        ),
    ),
    (
        "quote_kline",
        (
            "get_stock_quote",
            "get_stock_kline",
            "get_index_kline",
            "get_index_quote",
            "get_etf_kline",
            "get_etf_quote",
            "个股行情",
            "个股 k 线",
            "指数行情",
            "指数 k 线",
            "etf k 线",
            "行情",
            "股价",
            "收盘价",
            "日线",
            "k线",
            "涨跌幅",
            "quote",
            "kline",
        ),
    ),
    (
        "consensus",
        (
            "get_stock_consensus",
            "get_consensus_estimates",
            "一致预期",
            "盈利预测",
            "consensus",
        ),
    ),
    (
        "announcements",
        (
            "search_announcements",
            "公司公告",
            "公告",
            "10-k",
            "10-q",
            "20-f",
            "filing",
            "announcement",
        ),
    ),
    (
        "reports",
        (
            "search_research_reports",
            "read_research_report",
            "search_report_library",
            "read_report_artifact",
            "研报检索",
            "研报正文",
            "研报库",
            "券商研报",
            "深度研报",
            "研究报告",
            "research_report",
        ),
    ),
    (
        "holders_flow",
        (
            "get_stock_holders_events",
            "get_stock_flow_margin",
            "股东与事件",
            "资金流向",
            "股东",
            "机构持仓",
            "北向",
            "融资融券",
            "龙虎榜",
        ),
    ),
    (
        "macro",
        (
            "get_economic_series",
            "get_economic_calendar",
            "宏观经济序列",
            "财经日历",
            "宏观",
            "cpi",
            "gdp",
            "pmi",
            "社融",
            "利率",
            "美联储",
            "macro",
            "economic",
        ),
    ),
    (
        "news_intel",
        (
            "get_financial_news",
            "get_intel_feed",
            "财经资讯",
            "情报流",
            "新闻",
            "快讯",
            "资讯",
            "news",
            "intel",
        ),
    ),
    (
        "knowledge",
        (
            "search_knowledge",
            "read_knowledge_doc",
            "私有知识库",
            "知识库",
            "weknora",
            "knowledge",
        ),
    ),
)

_PROVIDER_TOKENS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tinysoft", ("tinysoft", "天软")),
    ("wind", ("wind", "万得")),
    ("lixinger", ("lixinger", "理杏仁")),
    ("eastmoney", ("eastmoney", "东方财富", "东财")),
    ("akshare", ("akshare",)),
    ("baostock", ("baostock",)),
    ("gjresearch", ("gjresearch", "国金")),
    ("cninfo", ("cninfo", "巨潮")),
    ("cls", ("cls.cn", "财联社")),
    ("sina", ("sina", "新浪")),
    ("cfi", ("cfi.cn", "中财网")),
    ("sec", ("sec.gov", "edgar", "sec")),
    ("bloomberg", ("bloomberg", "彭博")),
    ("reuters", ("reuters", "路透")),
    ("tushare", ("tushare",)),
    ("yfinance", ("yfinance", "yahoo")),
    ("cnstock", ("cnstock", "中证网")),
    ("zhiqiu", ("知丘",)),
)

_STOP_EN_TOKENS = frozenset(
    {
        "the",
        "and",
        "for",
        "from",
        "with",
        "data",
        "source",
        "sources",
        "datahub",
        "web",
        "http",
        "https",
        "www",
        "com",
        "org",
        "net",
        "html",
        "htm",
        "get",
        "stock",
        "search",
        "read",
        "query",
        "tool",
        "mcp",
        "rwb",
    }
)

_STOP_ZH_BIGRAMS = frozenset(
    {
        "数据",
        "来源",
        "参考",
        "资料",
        "信息",
        "报告",
        "分析",
        "研究",
        "公司",
        "快照",
        "指标",
        "统计",
        "公开",
        "官方",
        "平台",
        "系统",
        "相关",
        "主要",
        "综合",
        "汇总",
    }
)

_DATAHUB_EXPLICIT_RE = re.compile(
    r"\b(?:datahub|tinysoft|akshare|baostock|tushare|gjresearch|get_[a-z_]+|search_[a-z_]+)\b",
    re.IGNORECASE,
)

# Existing URL alignment regexes (preserved from events.py for 100% compatibility)
_ALIGN_INLINE_TOKEN_RE = re.compile(
    r"(``[^`\n]+``|`[^`\n]+`)"
    r"|(!\[[^\]]*\]\([^)\n]+\))"
    r"|(\[[^\]\n]+\]\((https?://[^)\s]+)(?:\s+\"[^\"]*\")?\))"
    r"|(https?://[^\s<>)\]]+)"
)
_FOLLOWING_CITATION_RE = re.compile(r"^\s*\[(?:S\d+|\d+)\]")


@dataclass
class LocalLegendEntry:
    local_num: int
    local_id: str
    description: str
    line_index: int
    is_table_row: bool
    urls: list[str] = field(default_factory=list)
    artifact_paths: list[str] = field(default_factory=list)
    tickers: set[str] = field(default_factory=set)
    base_tickers: set[str] = field(default_factory=set)
    is_workspace_artifact: bool = False


@dataclass
class CitationReconciliationResult:
    text: str
    sources: list[dict[str, Any]]
    remapped: dict[str, str] = field(default_factory=dict)
    registered_sources: list[dict[str, Any]] = field(default_factory=list)
    stripped_out_of_range: list[str] = field(default_factory=list)
    diverged_legend_detected: bool = False
    url_tags_added: int = 0


def _compute_fenced_line_mask(lines: list[str]) -> list[bool]:
    """Linear-time O(N) mask marking lines inside or bounding fenced code blocks."""
    mask = [False] * len(lines)
    in_fence = False
    fence_char = ""
    fence_len = 0
    for idx, line in enumerate(lines):
        if not in_fence:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                marker = m.group(1)
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                mask[idx] = True
        else:
            mask[idx] = True
            stripped = line.strip()
            if stripped and all(ch == fence_char for ch in stripped) and len(stripped) >= fence_len:
                in_fence = False
                fence_char = ""
                fence_len = 0
    return mask


def _extract_urls(text: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for m in _URL_IN_TEXT_RE.finditer(text):
        raw = m.group(0).rstrip(".,;:!?)。，；：！？】》")
        clean = sanitize_url(raw)
        if clean:
            norm = normalize_web_url(clean)
            if norm and norm not in seen:
                seen.add(norm)
                urls.append(clean)
    return urls


def _extract_artifact_paths(
    text: str,
    workspace_file_paths: list[str],
) -> list[str]:
    # Strip URLs first so URL filenames like quote1243.html or file.pdf don't look like workspace paths
    scrubbed = _URL_IN_TEXT_RE.sub(" ", text)
    found: list[str] = []
    seen: set[str] = set()

    for m in _WORKSPACE_PATH_RE.finditer(scrubbed):
        rel = m.group(0).rstrip(".,;:!?)`'\"]）】，。；：")
        if rel and rel not in seen:
            seen.add(rel)
            found.append(rel)

    ws_by_base: dict[str, str] = {}
    for wp in workspace_file_paths:
        clean_wp = str(wp or "").strip()
        if not clean_wp:
            continue
        base = clean_wp.rsplit("/", 1)[-1].lower()
        if base and base not in ws_by_base:
            ws_by_base[base] = clean_wp

    for m in _ARTIFACT_FILENAME_RE.finditer(scrubbed):
        fname = m.group(1).strip()
        resolved = ws_by_base.get(fname.lower())
        if resolved:
            if resolved not in seen:
                seen.add(resolved)
                found.append(resolved)
        elif (
            fname.lower().endswith((".chart.json", ".csv", ".xlsx", ".py", ".tsv"))
            and fname not in seen
        ):
            seen.add(fname)
            found.append(fname)

    return found


def _extract_tickers(text: str) -> tuple[set[str], set[str]]:
    """Return (full_tickers, base_codes) extracted from text."""
    scrubbed = _URL_IN_TEXT_RE.sub(" ", text)
    full: set[str] = set()
    base: set[str] = set()
    for m in _SUFFIXED_TICKER_RE.finditer(scrubbed):
        code = m.group(1).upper()
        full.add(code)
        base.add(code.split(".", 1)[0])
    for m in _BARE_ASHARE_RE.finditer(scrubbed):
        code = m.group(1)
        # Skip if it looks like a year-month-day prefix (e.g. 202603)
        if not code.startswith("20"):
            full.add(code)
            base.add(code)
    return full, base


def _is_workspace_artifact_entry(
    description: str,
    urls: list[str],
    artifact_paths: list[str],
) -> bool:
    if urls:
        return False
    lower = description.lower()
    has_explicit_ws_path = any(
        p.startswith(("artifacts/", "uploads/", "references/")) for p in artifact_paths
    )
    if has_explicit_ws_path:
        return True
    if any(kw in lower for kw in _WORKSPACE_INTENT_KEYWORDS) and (
        not _DATAHUB_EXPLICIT_RE.search(lower)
        or any(k in lower for k in ("底稿", "复算", "脚本", "working paper", "workspace"))
    ):
        return True
    return bool(artifact_paths and not _DATAHUB_EXPLICIT_RE.search(lower))


def _extract_categories(text: str) -> set[str]:
    lower = text.lower()
    cats: set[str] = set()
    for name, keywords in _DOMAIN_CATEGORIES:
        if any(kw in lower for kw in keywords):
            cats.add(name)
    return cats


def _extract_providers(text: str) -> set[str]:
    lower = text.lower()
    provs: set[str] = set()
    for key, keywords in _PROVIDER_TOKENS:
        if any(kw in lower for kw in keywords):
            provs.add(key)
    return provs


def _extract_lexical_tokens(text: str) -> set[str]:
    scrubbed = _URL_IN_TEXT_RE.sub(" ", text).lower()
    tokens: set[str] = set()
    for m in re.finditer(r"[a-z][a-z0-9_]{1,24}", scrubbed):
        tok = m.group(0)
        if tok not in _STOP_EN_TOKENS:
            tokens.add(tok)
    for m in re.finditer(r"[\u4e00-\u9fff]{2,}", scrubbed):
        chunk = m.group(0)
        if len(chunk) == 2:
            if chunk not in _STOP_ZH_BIGRAMS:
                tokens.add(chunk)
        else:
            for i in range(len(chunk) - 1):
                bg = chunk[i : i + 2]
                if bg not in _STOP_ZH_BIGRAMS:
                    tokens.add(bg)
    return tokens


def _extract_dates(text: str) -> set[str]:
    dates: set[str] = set()
    for m in _DATE_TOKEN_RE.finditer(text):
        y, mo, d = m.group(1), m.group(2).zfill(2), (m.group(3) or "").zfill(2)
        dates.add(f"{y}-{mo}-{d}" if d else f"{y}-{mo}")
    for m in re.finditer(r"(20\d{2})[Qq]([1-4])", text):
        dates.add(f"{m.group(1)}q{m.group(2)}")
    return dates


def _extract_hostnames(urls: list[str]) -> set[str]:
    hosts: set[str] = set()
    for u in urls:
        try:
            h = (urlsplit(u).hostname or "").lower().removeprefix("www.")
            if h:
                hosts.add(h)
        except ValueError:
            pass
    return hosts


def _parse_local_legend(
    lines: list[str],
    fenced_mask: list[bool],
    workspace_file_paths: list[str],
) -> tuple[list[LocalLegendEntry], set[int]]:
    """Detect a local `[S#]` legend/appendix block and return (entries, legend_line_indices)."""
    n = len(lines)

    def _make_entry(line_idx: int, num: int, desc: str, *, is_table_row: bool) -> LocalLegendEntry:
        clean_desc = desc.strip()
        if is_table_row:
            clean_desc = re.sub(r"\s*\|\s*$", "", clean_desc).strip()
            clean_desc = re.sub(r"\s*\|\s*", " · ", clean_desc)
        urls = _extract_urls(clean_desc)
        art_paths = _extract_artifact_paths(clean_desc, workspace_file_paths)
        tickers, base_tickers = _extract_tickers(clean_desc)
        is_ws = _is_workspace_artifact_entry(clean_desc, urls, art_paths)
        return LocalLegendEntry(
            local_num=num,
            local_id=f"S{num}",
            description=clean_desc,
            line_index=line_idx,
            is_table_row=is_table_row,
            urls=urls,
            artifact_paths=art_paths,
            tickers=tickers,
            base_tickers=base_tickers,
            is_workspace_artifact=is_ws,
        )

    # Pass 1: Heading-anchored source legend (scan from bottom-most matching heading first,
    # or collect all matching source-legend headings).
    heading_candidates: list[int] = [
        idx
        for idx, line in enumerate(lines)
        if not fenced_mask[idx] and _SOURCE_HEADING_RE.match(line)
    ]

    for start_idx in reversed(heading_candidates):
        entries: list[LocalLegendEntry] = []
        legend_lines: set[int] = set()
        seen_nums: set[int] = set()
        intro_skipped = 0
        in_table = False

        for i in range(start_idx + 1, n):
            if fenced_mask[i]:
                if entries:
                    break
                continue
            line = lines[i]
            if not line.strip():
                continue
            if _ANY_HEADING_RE.match(line) or _HR_RE.match(line):
                break
            if _TABLE_HEADER_SOURCE_RE.match(line):
                in_table = True
                continue
            if _TABLE_SEP_RE.match(line):
                in_table = True
                continue

            m_line = _LEGEND_LINE_RE.match(line)
            if m_line:
                num = int(m_line.group("num"))
                if num not in seen_nums:
                    seen_nums.add(num)
                    entries.append(_make_entry(i, num, m_line.group("desc"), is_table_row=False))
                    legend_lines.add(i)
                continue

            if in_table or line.lstrip().startswith("|"):
                m_tbl = _LEGEND_TABLE_ROW_RE.match(line)
                if m_tbl:
                    in_table = True
                    num = int(m_tbl.group("num"))
                    if num not in seen_nums:
                        seen_nums.add(num)
                        entries.append(_make_entry(i, num, m_tbl.group("desc"), is_table_row=True))
                        legend_lines.add(i)
                    continue

            if not entries and intro_skipped < 2 and len(line.strip()) <= 120:
                intro_skipped += 1
                continue
            if entries:
                break

        if entries:
            return entries, legend_lines

    # Pass 2: Headingless trailing legend block (>= 2 distinct start-of-line `[Sk]` definitions
    # in the trailing half of the document or immediately following a `---` separator).
    blocks: list[list[tuple[int, int, str]]] = []
    current_block: list[tuple[int, int, str]] = []
    for idx, line in enumerate(lines):
        if fenced_mask[idx]:
            if current_block:
                blocks.append(current_block)
                current_block = []
            continue
        if not line.strip():
            continue
        m_line = _LEGEND_LINE_RE.match(line)
        if m_line:
            current_block.append((idx, int(m_line.group("num")), m_line.group("desc")))
        else:
            if current_block:
                blocks.append(current_block)
                current_block = []
    if current_block:
        blocks.append(current_block)

    for blk in reversed(blocks):
        distinct_nums = {num for _, num, _ in blk}
        if len(distinct_nums) < 2:
            continue
        first_idx = blk[0][0]
        preceded_by_hr = any(
            _HR_RE.match(lines[k]) for k in range(max(0, first_idx - 3), first_idx)
        )
        in_trailing_region = first_idx >= int(n * 0.45)
        if not (preceded_by_hr or in_trailing_region):
            continue
        entries = []
        legend_lines = set()
        seen_nums = set()
        for line_idx, num, desc in blk:
            if num not in seen_nums:
                seen_nums.add(num)
                entries.append(_make_entry(line_idx, num, desc, is_table_row=False))
                legend_lines.add(line_idx)
        if len(entries) >= 2:
            return entries, legend_lines

    return [], set()


@dataclass
class _SourceProfile:
    cit_idx: int
    src: dict[str, Any]
    kind: str
    norm_urls: set[str]
    hostnames: set[str]
    tickers: set[str]
    base_tickers: set[str]
    categories: set[str]
    providers: set[str]
    tokens: set[str]
    dates: set[str]
    dataset_id_lower: str
    artifact_paths_lower: set[str]
    artifact_bases_lower: set[str]
    full_text_lower: str


def _build_source_profile(
    src: dict[str, Any],
    cit_idx: int,
    workspace_file_paths: list[str],
) -> _SourceProfile:
    kind = str(src.get("source_kind") or "document").lower()
    title = str(src.get("title") or "")
    provider = str(src.get("provider") or "")
    institution = str(src.get("institution") or "")
    qgroup = str(src.get("query_group") or "")
    dataset_id = str(src.get("dataset_id") or "")
    excerpt = str(src.get("excerpt") or "")[:300]
    as_of = str(src.get("source_date") or src.get("as_of") or "")
    raw_urls: list[str] = []
    if src.get("url"):
        raw_urls.append(str(src["url"]))
    for alias in src.get("alias_urls") or []:
        if alias:
            raw_urls.append(str(alias))
    norm_urls = {normalize_web_url(u) for u in raw_urls if normalize_web_url(u)}
    hostnames = _extract_hostnames(raw_urls)

    combined = " ".join(
        part for part in (title, provider, institution, qgroup, dataset_id, as_of, excerpt) if part
    )
    tickers, base_tickers = _extract_tickers(combined)
    categories = _extract_categories(combined)
    providers = _extract_providers(combined + " " + " ".join(hostnames))
    tokens = _extract_lexical_tokens(combined)
    dates = _extract_dates(combined)

    art_paths = _extract_artifact_paths(combined, workspace_file_paths)
    art_paths_lower = {p.lower() for p in art_paths}
    art_bases_lower = {p.rsplit("/", 1)[-1].lower() for p in art_paths}

    return _SourceProfile(
        cit_idx=cit_idx,
        src=src,
        kind=kind,
        norm_urls=norm_urls,
        hostnames=hostnames,
        tickers=tickers,
        base_tickers=base_tickers,
        categories=categories,
        providers=providers,
        tokens=tokens,
        dates=dates,
        dataset_id_lower=dataset_id.strip().lower(),
        artifact_paths_lower=art_paths_lower,
        artifact_bases_lower=art_bases_lower,
        full_text_lower=combined.lower(),
    )


def _score_entry_vs_profile(
    entry: LocalLegendEntry,
    profile: _SourceProfile,
) -> tuple[float, bool]:
    """Return (similarity_score, has_hard_conflict) for a local legend entry vs a session source."""
    desc_lower = entry.description.lower()

    # 1. Exact URL match -> deterministic highest confidence
    entry_norm_urls = {normalize_web_url(u) for u in entry.urls if normalize_web_url(u)}
    if entry_norm_urls:
        if entry_norm_urls & profile.norm_urls:
            return (1.25, False)
        if profile.norm_urls:
            # Entry specifies a different URL than this web source
            entry_hosts = _extract_hostnames(entry.urls)
            if not (entry_hosts & profile.hostnames):
                return (0.0, True)

    # 2. Workspace artifact guard: workspace artifact entries MUST only match `document` sources
    if entry.is_workspace_artifact:
        if profile.kind != "document":
            return (0.0, True)
        entry_paths_lower = {p.lower() for p in entry.artifact_paths}
        entry_bases_lower = {p.rsplit("/", 1)[-1].lower() for p in entry.artifact_paths}
        if entry_paths_lower and (entry_paths_lower & profile.artifact_paths_lower):
            return (1.15, False)
        if entry_bases_lower and (entry_bases_lower & profile.artifact_bases_lower):
            return (0.95, False)
        # Check direct filename substring in document title/excerpt
        if entry_bases_lower and any(b in profile.full_text_lower for b in entry_bases_lower):
            return (0.90, False)

    # 3. Exact dataset_id match
    if (
        profile.dataset_id_lower
        and len(profile.dataset_id_lower) >= 6
        and profile.dataset_id_lower in desc_lower
    ):
        return (1.10, False)

    score = 0.0
    hard_conflict = False

    # 4. Ticker alignment / conflict
    if entry.base_tickers and profile.base_tickers:
        if entry.tickers & profile.tickers:
            score += 0.50
        elif entry.base_tickers & profile.base_tickers:
            score += 0.45
        else:
            # Explicit disjoint security tickers (e.g. 300750.SZ vs TSLA.US)
            hard_conflict = True
            return (0.0, True)

    # 5. Hostname overlap (for web entries)
    if entry.urls and profile.hostnames and (_extract_hostnames(entry.urls) & profile.hostnames):
        score += 0.35

    # 6. Semantic domain / tool category overlap
    entry_cats = _extract_categories(entry.description)
    if entry_cats and profile.categories:
        overlap_cats = entry_cats & profile.categories
        if overlap_cats:
            score += min(0.32, 0.24 + 0.08 * (len(overlap_cats) - 1))

    # 7. Provider / institution match
    entry_provs = _extract_providers(entry.description)
    if entry_provs and profile.providers:
        if entry_provs & profile.providers:
            score += 0.22
    elif "datahub" in desc_lower and profile.kind == "datahub":
        score += 0.06

    # 8. Lexical overlap (entity names, titles, domain words)
    entry_tokens = _extract_lexical_tokens(entry.description)
    if entry_tokens and profile.tokens:
        shared = entry_tokens & profile.tokens
        if shared:
            containment = len(shared) / max(1, min(len(entry_tokens), len(profile.tokens)))
            jaccard = len(shared) / max(1, len(entry_tokens | profile.tokens))
            score += 0.38 * (0.65 * containment + 0.35 * jaccard)

    # 9. Date match bonus
    entry_dates = _extract_dates(entry.description)
    if entry_dates and profile.dates and (entry_dates & profile.dates):
        score += 0.08

    # 10. Source kind alignment minor tie-breaker
    if (entry.urls and profile.kind == "web") or (
        not entry.urls
        and not entry.is_workspace_artifact
        and profile.kind == "datahub"
        and _DATAHUB_EXPLICIT_RE.search(desc_lower)
    ):
        score += 0.05

    return (score, hard_conflict)


def _detect_legend_divergence(
    entries: list[LocalLegendEntry],
    profiles_by_num: dict[int, _SourceProfile],
    all_profiles: list[_SourceProfile],
) -> bool:
    """Return True if the local legend diverges from the session's authoritative source ledger."""
    if not entries or not all_profiles:
        return False

    conflicts = 0
    for entry in entries:
        self_prof = profiles_by_num.get(entry.local_num)
        if self_prof is None:
            # Local legend references an ID not present in the authoritative ledger
            return True

        self_score, self_hard_conflict = _score_entry_vs_profile(entry, self_prof)
        if self_hard_conflict:
            return True

        best_num = entry.local_num
        best_score = self_score
        for prof in all_profiles:
            if prof.cit_idx == entry.local_num:
                continue
            sc, hc = _score_entry_vs_profile(entry, prof)
            if not hc and sc > best_score:
                best_score = sc
                best_num = prof.cit_idx

        # Clear divergence if another source matches much better while the same-numbered source barely matches
        if best_num != entry.local_num and (
            (best_score >= 0.42 and self_score < 0.25)
            or (best_score >= self_score + 0.35 and self_score < 0.35)
        ):
            conflicts += 1
        elif entry.is_workspace_artifact and self_score < 0.45:
            return True

    return conflicts > 0


def _build_workspace_doc_title(entry: LocalLegendEntry) -> str:
    clean_desc = re.sub(r"[`*_]", "", entry.description).strip()
    if entry.artifact_paths:
        primary_path = entry.artifact_paths[0]
        if primary_path in clean_desc:
            return clean_desc[:160]
        prefix = clean_desc.split("（", 1)[0].split("(", 1)[0].strip()[:80]
        if prefix:
            return f"{prefix} ({primary_path})"[:160]
        return f"工作区底稿 · {primary_path}"[:160]
    return (clean_desc or "工作区底稿与复算")[:160]


def _register_clean_source(
    *,
    working_sources: list[dict[str, Any]],
    ledger: dict[str, Any] | None,
    turn_id: str,
    source_kind: str,
    title: str,
    provider: str,
    url: str | None = None,
    excerpt: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Register a clean document/web source into ledger (if provided) or cloned working_sources."""
    if ledger is not None:
        created = append_source(
            ledger,
            turn_id=turn_id or "citation-align",
            source_kind=source_kind,
            title=title,
            provider=provider,
            url=url,
            excerpt=excerpt,
        )
        cit_idx = _source_citation_index(created, len(ledger.get("sources") or []))
        created_copy = copy.deepcopy(created)
        created_copy["citation_index"] = cit_idx
        _enrich_source_metadata(created_copy)
        if not any(
            _source_citation_index(s, idx) == cit_idx
            for idx, s in enumerate(working_sources, start=1)
        ):
            working_sources.append(created_copy)
        return cit_idx, created_copy

    max_num = max(
        (_source_citation_index(s, idx) for idx, s in enumerate(working_sources, start=1)),
        default=0,
    )
    next_num = max_num + 1
    clean_url = sanitize_url(url) if source_kind == "web" else None
    item: dict[str, Any] = {
        "id": f"S{next_num}",
        "citation_index": next_num,
        "source_kind": source_kind,
        "title": title[:240],
        "provider": provider[:120],
        "dataset_id": None,
        "as_of": None,
        "url": clean_url,
        "accessed_at": None,
        "excerpt": str(excerpt or "").strip()[:600] or None,
        "turn_id": turn_id or "citation-align",
        "visit_count": 1,
    }
    _enrich_source_metadata(item)
    working_sources.append(item)
    return next_num, item


def _rewrite_inline_citations_in_segment(
    segment: str,
    *,
    local_to_auth: dict[int, int | None],
    valid_auth_nums: set[int],
    stripped_out: list[str],
) -> str:
    """Rewrite or strip `[S#]` tokens in a non-code prose segment (preserving inline code)."""
    parts = _INLINE_CODE_SPLIT_RE.split(segment)

    def _replace_group(match: re.Match[str]) -> str:
        inner = match.group(1)
        nums = [int(m.group(1)) for m in _SINGLE_SID_RE.finditer(inner)]
        if not nums:
            return match.group(0)

        mapped_tags: list[str] = []
        seen_tags: set[str] = set()
        for num in nums:
            if num in local_to_auth:
                target = local_to_auth[num]
                if target is None:
                    tag_raw = f"S{num}"
                    if tag_raw not in stripped_out:
                        stripped_out.append(tag_raw)
                    continue
                resolved = f"S{target}"
            elif num in valid_auth_nums:
                resolved = f"S{num}"
            else:
                tag_raw = f"S{num}"
                if tag_raw not in stripped_out:
                    stripped_out.append(tag_raw)
                continue

            if resolved not in seen_tags:
                seen_tags.add(resolved)
                mapped_tags.append(resolved)

        if not mapped_tags:
            return ""
        if len(mapped_tags) == 1:
            return f"[{mapped_tags[0]}]"
        return "".join(f"[{t}]" for t in mapped_tags)

    for idx in range(0, len(parts), 2):
        chunk = parts[idx]
        if not chunk:
            continue
        rewritten = _INLINE_CITATION_GROUP_RE.sub(_replace_group, chunk)
        if rewritten != chunk:
            # Collapse exact adjacent duplicates introduced by remapping (e.g. [S18][S18] -> [S18])
            rewritten = _ADJACENT_DUP_CIT_RE.sub(r"\1", rewritten)
            # Clean orphaned space left before punctuation without touching leading indentation
            lead_len = len(rewritten) - len(rewritten.lstrip(" \t"))
            lead, body = rewritten[:lead_len], rewritten[lead_len:]
            body = re.sub(r"[ \t]+([，。；：！？、,.!?;:])", r"\1", body)
            if "|" not in body:
                body = re.sub(r" {2,}", " ", body)
            rewritten = lead + body
        parts[idx] = rewritten
    return "".join(parts)


def _rewrite_legend_line(
    line: str,
    entry: LocalLegendEntry,
    target_num: int | None,
) -> str:
    """Update a local legend definition line to use its authoritative `[S<m>]` ID (or drop broken ID)."""
    if entry.is_table_row:
        m = _LEGEND_TABLE_ROW_RE.match(line)
        if not m:
            return line
        prefix, bold_l, lb, rb, bold_r, sep, desc = (
            m.group("prefix"),
            m.group("bold_l") or "",
            m.group("lb") or "",
            m.group("rb") or "",
            m.group("bold_r") or "",
            m.group("sep"),
            m.group("desc"),
        )
        if target_num is None:
            return f"{prefix}—{sep}{desc}"
        return f"{prefix}{bold_l}{lb or '['}S{target_num}{rb or ']'}{bold_r}{sep}{desc}"

    m = _LEGEND_LINE_RE.match(line)
    if not m:
        return line
    prefix, bold_l, bold_r, sep, desc = (
        m.group("prefix"),
        m.group("bold_l") or "",
        m.group("bold_r") or "",
        m.group("sep"),
        m.group("desc"),
    )
    if target_num is None:
        lead = prefix if prefix.strip() else "- "
        return f"{lead}{desc}"
    return f"{prefix}{bold_l}[S{target_num}]{bold_r}{sep}{desc}"


def _attach_uncited_source_urls(
    text: str,
    sources: list[dict[str, Any]],
    *,
    skip_line_indices: set[int] | None = None,
) -> tuple[str, int]:
    """Append `[S<n>]` after inline links/bare URLs matching captured sources (skip code & images)."""
    url_to_tag: dict[str, str] = {}
    for idx, src in enumerate(sources, start=1):
        cit_idx = _source_citation_index(src, idx)
        tag = f"S{cit_idx}"
        primary_norm = normalize_web_url(src.get("url"))
        if primary_norm and primary_norm not in url_to_tag:
            url_to_tag[primary_norm] = tag
        for alias in src.get("alias_urls") or []:
            alias_norm = normalize_web_url(alias) if "://" in str(alias) else str(alias).strip()
            if alias_norm and alias_norm not in url_to_tag:
                url_to_tag[alias_norm] = tag

    if not url_to_tag:
        return text, 0

    added_count = 0

    def _align_segment(segment: str) -> str:
        nonlocal added_count
        out: list[str] = []
        pos = 0
        for match in _ALIGN_INLINE_TOKEN_RE.finditer(segment):
            if match.start() > pos:
                out.append(segment[pos : match.start()])
            inline_code, md_img, md_link, link_url, bare_url = match.groups()
            token = match.group(0)
            if inline_code or md_img:
                out.append(token)
                pos = match.end()
                continue

            tail = segment[match.end() :]
            already_cited = bool(_FOLLOWING_CITATION_RE.match(tail))

            if md_link and link_url:
                tag = url_to_tag.get(normalize_web_url(link_url))
                if tag and not already_cited:
                    out.append(f"{token} [{tag}]")
                    added_count += 1
                else:
                    out.append(token)
            elif bare_url:
                stripped_url = bare_url.rstrip(".,;:!?)。，；：！？】》")
                trailing_punct = bare_url[len(stripped_url) :]
                tag = url_to_tag.get(normalize_web_url(stripped_url))
                if tag and not already_cited:
                    out.append(f"{stripped_url} [{tag}]{trailing_punct}")
                    added_count += 1
                else:
                    out.append(token)
            else:
                out.append(token)
            pos = match.end()

        if pos < len(segment):
            out.append(segment[pos:])
        return "".join(out)

    lines = text.splitlines(keepends=True)
    fenced_mask = _compute_fenced_line_mask([ln.rstrip("\r\n") for ln in lines])
    skip_lines = skip_line_indices or set()
    out_lines: list[str] = []
    for idx, raw_line in enumerate(lines):
        if fenced_mask[idx] or idx in skip_lines:
            out_lines.append(raw_line)
        else:
            out_lines.append(_align_segment(raw_line))
    return "".join(out_lines), added_count


def reconcile_report_citations(
    markdown: str,
    sources: list[dict[str, Any]] | None,
    *,
    ledger: dict[str, Any] | None = None,
    turn_id: str = "",
    workspace_files: list[dict[str, Any]] | None = None,
    allow_register: bool | None = None,
) -> CitationReconciliationResult:
    """Deterministically align report `[S#]` citations 1:1 with the authoritative session ledger.

    Safe on malformed inputs: logs a warning and falls back to the original markdown if anything
    unexpected occurs.
    """
    text = markdown if isinstance(markdown, str) else ("" if markdown is None else str(markdown))
    if not text or not isinstance(sources, list) or not sources:
        safe_sources = (
            [copy.deepcopy(s) for s in sources if isinstance(s, dict)]
            if isinstance(sources, list)
            else []
        )
        return CitationReconciliationResult(text=text, sources=safe_sources)

    try:
        working_sources = deduplicate_sources([s for s in sources if isinstance(s, dict)])
        if not working_sources:
            return CitationReconciliationResult(text=text, sources=[])

        can_register = bool(ledger is not None) if allow_register is None else bool(allow_register)
        ws_paths = [
            str(f.get("path") or "").strip()
            for f in (workspace_files or [])
            if isinstance(f, dict) and str(f.get("path") or "").strip()
        ]

        raw_lines = text.splitlines(keepends=True)
        plain_lines = [ln.rstrip("\r\n") for ln in raw_lines]
        fenced_mask = _compute_fenced_line_mask(plain_lines)

        profiles: list[_SourceProfile] = []
        profiles_by_num: dict[int, _SourceProfile] = {}
        for idx, src in enumerate(working_sources, start=1):
            cit_idx = _source_citation_index(src, idx)
            prof = _build_source_profile(src, cit_idx, ws_paths)
            profiles.append(prof)
            profiles_by_num[cit_idx] = prof

        valid_auth_nums: set[int] = set(profiles_by_num.keys())
        legend_entries, legend_line_indices = _parse_local_legend(
            plain_lines, fenced_mask, ws_paths
        )

        diverged = _detect_legend_divergence(legend_entries, profiles_by_num, profiles)
        local_to_auth: dict[int, int | None] = {}
        remapped_str: dict[str, str] = {}
        registered: list[dict[str, Any]] = []
        stripped_out: list[str] = []

        if diverged and legend_entries:
            for entry in legend_entries:
                best_num: int | None = None
                best_score = 0.0
                for prof in profiles:
                    sc, hc = _score_entry_vs_profile(entry, prof)
                    if hc:
                        continue
                    if sc > best_score:
                        best_score = sc
                        best_num = prof.cit_idx

                if best_num is not None and best_score >= 0.30:
                    target_num: int | None = best_num
                elif entry.is_workspace_artifact:
                    if can_register:
                        reg_num, reg_src = _register_clean_source(
                            working_sources=working_sources,
                            ledger=ledger,
                            turn_id=turn_id,
                            source_kind="document",
                            title=_build_workspace_doc_title(entry),
                            provider="Workspace",
                            excerpt=entry.description,
                        )
                        new_prof = _build_source_profile(reg_src, reg_num, ws_paths)
                        profiles.append(new_prof)
                        profiles_by_num[reg_num] = new_prof
                        valid_auth_nums.add(reg_num)
                        registered.append(reg_src)
                        target_num = reg_num
                    else:
                        target_num = None
                elif entry.urls and can_register:
                    clean_u = sanitize_url(entry.urls[0])
                    if clean_u:
                        host = ""
                        try:
                            host = (urlsplit(clean_u).hostname or "").lower().removeprefix("www.")
                        except ValueError:
                            host = ""
                        reg_num, reg_src = _register_clean_source(
                            working_sources=working_sources,
                            ledger=ledger,
                            turn_id=turn_id,
                            source_kind="web",
                            title=re.sub(r"[`*_]", "", entry.description).strip()[:160]
                            or host
                            or clean_u,
                            provider=host or "外部网页",
                            url=clean_u,
                            excerpt=entry.description,
                        )
                        new_prof = _build_source_profile(reg_src, reg_num, ws_paths)
                        profiles.append(new_prof)
                        profiles_by_num[reg_num] = new_prof
                        valid_auth_nums.add(reg_num)
                        registered.append(reg_src)
                        target_num = reg_num
                    else:
                        target_num = None
                else:
                    # Conservative check: keep same-numbered source only if it has no hard conflict
                    self_prof = profiles_by_num.get(entry.local_num)
                    if self_prof is not None:
                        _, self_hc = _score_entry_vs_profile(entry, self_prof)
                        target_num = None if self_hc else entry.local_num
                    else:
                        target_num = None

                local_to_auth[entry.local_num] = target_num
                if target_num is not None and target_num != entry.local_num:
                    remapped_str[f"S{entry.local_num}"] = f"S{target_num}"

        # Rewrite lines: body lines rewrite `[Sk]` -> `[S<m>]` & strip dangling out-of-range `[S#]`;
        # legend lines update their leading `[Sk]` -> `[S<m>]` when diverged.
        entry_by_line = {e.line_index: e for e in legend_entries}
        rebuilt_lines: list[str] = []
        rebuilt_legend_indices: set[int] = set()
        seen_legend_targets: dict[int, int] = {}

        for idx, raw_line in enumerate(raw_lines):
            if fenced_mask[idx]:
                rebuilt_lines.append(raw_line)
                continue

            eol = raw_line[len(plain_lines[idx]) :]
            line_body = plain_lines[idx]

            if idx in legend_line_indices and idx in entry_by_line:
                if not diverged:
                    rebuilt_legend_indices.add(len(rebuilt_lines))
                    rebuilt_lines.append(raw_line)
                    continue
                entry = entry_by_line[idx]
                target_num = local_to_auth.get(entry.local_num)
                if (
                    target_num is not None
                    and target_num in seen_legend_targets
                    and not entry.is_table_row
                ):
                    # Merge duplicate target legend descriptions onto the earlier line cleanly
                    prev_out_idx = seen_legend_targets[target_num]
                    prev_raw = rebuilt_lines[prev_out_idx]
                    prev_plain = prev_raw.rstrip("\r\n")
                    prev_eol = prev_raw[len(prev_plain) :]
                    if entry.description not in prev_plain:
                        rebuilt_lines[prev_out_idx] = f"{prev_plain}；{entry.description}{prev_eol}"
                    continue
                updated = _rewrite_legend_line(line_body, entry, target_num)
                out_pos = len(rebuilt_lines)
                rebuilt_legend_indices.add(out_pos)
                if target_num is not None:
                    seen_legend_targets[target_num] = out_pos
                rebuilt_lines.append(updated + eol)
                continue

            rewritten = _rewrite_inline_citations_in_segment(
                line_body,
                local_to_auth=local_to_auth if diverged else {},
                valid_auth_nums=valid_auth_nums,
                stripped_out=stripped_out,
            )
            rebuilt_lines.append(rewritten + eol)

        reconciled_text = "".join(rebuilt_lines)
        reconciled_text, url_tags_added = _attach_uncited_source_urls(
            reconciled_text,
            working_sources,
            skip_line_indices=rebuilt_legend_indices,
        )

        if remapped_str or registered or stripped_out:
            log.info(
                "fingpt_citation_reconciled",
                turn_id=turn_id or None,
                diverged_legend=diverged,
                remapped_count=len(remapped_str),
                registered_count=len(registered),
                stripped_out_of_range_count=len(stripped_out),
                url_tags_added=url_tags_added,
            )

        return CitationReconciliationResult(
            text=reconciled_text,
            sources=working_sources,
            remapped=remapped_str,
            registered_sources=registered,
            stripped_out_of_range=stripped_out,
            diverged_legend_detected=diverged,
            url_tags_added=url_tags_added,
        )
    except Exception as exc:  # noqa: BLE001 - safe fallback on unexpected malformed data
        log.warning(
            "fingpt_citation_reconcile_failed",
            turn_id=turn_id or None,
            error_type=type(exc).__name__,
        )
        safe_sources = [copy.deepcopy(s) for s in sources if isinstance(s, dict)]
        return CitationReconciliationResult(text=text, sources=safe_sources)


def align_report_citations(
    markdown: str,
    sources: list[dict[str, Any]] | None,
    *,
    ledger: dict[str, Any] | None = None,
    turn_id: str = "",
    workspace_files: list[dict[str, Any]] | None = None,
) -> str:
    """Reconcile local `[S#]` legends, strip dangling out-of-range tags, and attach captured URL tags."""
    result = reconcile_report_citations(
        markdown,
        sources,
        ledger=ledger,
        turn_id=turn_id,
        workspace_files=workspace_files,
        allow_register=(ledger is not None),
    )
    return result.text
