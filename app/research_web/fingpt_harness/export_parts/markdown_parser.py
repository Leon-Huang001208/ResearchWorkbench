"""Institutional Markdown block/inline parser and standalone Markdown renderer."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from .models import ExportChart, ExportContext, _facade

_NUMERIC_CELL_RE = re.compile(
    r"^[+\-−]?\s*[$¥€£]?\s*\d[\d,]*(?:\.\d+)?\s*(?:%|‰|bp|bps|倍|x|X|亿|万|元|美元|港币|亿元|万元)?$"
)
_CONCLUSION_KEYWORDS = (
    "核心结论",
    "研究结论",
    "投资建议",
    "投资结论",
    "核心观点",
    "摘要",
    "summary",
    "conclusion",
)
_RISK_KEYWORDS = (
    "风险提示",
    "主要风险",
    "风险因素",
    "免责声明",
    "注意事项",
    "risk",
    "warning",
    "caveat",
)
_CITATION_ATOM_PAT = (
    r"(?:\[(?:S)?\d+\]\(#fg-source-\d+\)"
    r"|\[(?:S\d+|\d+)(?:\s*[,，、;；]\s*(?:S\d+|\d+))*\](?!\())"
)
_CITATION_CLUSTER_PAT = rf"{_CITATION_ATOM_PAT}(?:\s*[,，、;；]?\s*{_CITATION_ATOM_PAT})*"
_CITATION_CLUSTER_RE = re.compile(rf"^{_CITATION_CLUSTER_PAT}$")
_CITATION_FG_SOURCE_RE = re.compile(r"\[(?:S)?\d+\]\(#fg-source-(\d+)\)")
_CITATION_BRACKET_RE = re.compile(r"\[(S?\d+(?:\s*[,，、;；]\s*S?\d+)*)\](?!\()")
_INLINE_TOKEN_RE = re.compile(
    rf"(\*\*[^*\n]+?\*\*|`[^`\n]+?`|!\[[^\]]*\]\([^)\n]+\)|{_CITATION_CLUSTER_PAT}|\[[^\]\n]+\]\([^)\n]+\)|\*[^*\n]+?\*)"
)
_MD_IMAGE_LINE_RE = re.compile(r"^\s*!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)\s*$")
_MD_CHART_LINK_LINE_RE = re.compile(
    r"^\s*\[([^\]]+)\]\(([^)\s]+\.chart\.json)(?:\s+\"[^\"]*\")?\)\s*$",
    re.IGNORECASE,
)
_MD_IMAGE_INLINE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MD_CHART_LINK_INLINE_RE = re.compile(
    r"(?<!!)\[([^\]]+)\]\(([^)\s]+\.chart\.json)(?:\s+\"[^\"]*\")?\)",
    re.IGNORECASE,
)
_MD_EMBED_ANY_RE = re.compile(
    r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)"
    r"|(?<!!)\[([^\]]+)\]\(([^)\s]+\.chart\.json)(?:\s+\"[^\"]*\")?\)",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.+)$")
_OL_RE = re.compile(r"^\s*(\d+)\.\s+(.+)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    stripped = stripped.removeprefix("|")
    stripped = stripped.removesuffix("|")
    return [cell.strip() for cell in stripped.split("|")]


def _parse_table_alignments(sep_line: str, col_count: int) -> list[str]:
    ex = _facade()
    cells = ex._split_table_row(sep_line)
    aligns: list[str] = []
    for idx in range(col_count):
        token = cells[idx].strip() if idx < len(cells) else "---"
        left = token.startswith(":")
        right = token.endswith(":")
        if left and right:
            aligns.append("center")
        elif right:
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def _infer_numeric_alignments(
    headers: list[str], rows: list[list[str]], explicit: list[str]
) -> list[str]:
    out = list(explicit)
    for col_idx in range(len(headers)):
        if col_idx < len(out) and out[col_idx] in {"right", "center"}:
            continue
        non_empty = [
            row[col_idx].strip()
            for row in rows
            if col_idx < len(row) and row[col_idx].strip() not in {"", "-", "--", "—", "N/A"}
        ]
        if (
            non_empty
            and sum(1 for v in non_empty if _NUMERIC_CELL_RE.match(v)) / len(non_empty) >= 0.65
        ):
            out[col_idx] = "right"
    return out


def _classify_callout(lines: list[str]) -> tuple[str, str]:
    joined = " ".join(lines).lower()
    first = lines[0].strip() if lines else ""
    first_clean = re.sub(r"[*_`#：:]+", "", first).strip().lower()
    for kw in _RISK_KEYWORDS:
        if kw in first_clean or joined.startswith(kw):
            return "risk", "风险提示"
    for kw in _CONCLUSION_KEYWORDS:
        if kw in first_clean or joined.startswith(kw):
            return "conclusion", "核心结论"
    return "note", "要点摘录"


def _parse_markdown_blocks(
    markdown: str,
    *,
    session_id: str,
    charts_by_rel: dict[str, ExportChart],
) -> list[dict[str, Any]]:
    ex = _facade()
    blocks: list[dict[str, Any]] = []
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()[:40]
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append({"type": "code", "language": lang, "code": "\n".join(code_lines)})
            continue

        # Horizontal rule
        if _HR_RE.match(stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # Standalone image or `.chart.json` link line
        img_match = _MD_IMAGE_LINE_RE.match(line) or _MD_CHART_LINK_LINE_RE.match(line)
        if img_match:
            alt_text, raw_src = img_match.group(1).strip(), img_match.group(2).strip()
            norm = ex._normalize_chart_ref(raw_src, session_id)
            chart = charts_by_rel.get(norm) if norm else None
            blocks.append(
                {
                    "type": "image",
                    "alt": alt_text,
                    "raw_src": raw_src,
                    "chart": chart,
                }
            )
            i += 1
            continue

        # Heading
        h_match = _HEADING_RE.match(stripped)
        if h_match:
            level = len(h_match.group(1))
            text = h_match.group(2).strip()
            blocks.append({"type": "heading", "level": level, "text": text})
            i += 1
            continue

        # Blockquote / Callout
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^\s*>\s?", "", lines[i]).strip())
                i += 1
            non_empty_q = [ln for ln in q_lines if ln]
            if non_empty_q:
                kind, label = ex._classify_callout(non_empty_q)
                blocks.append(
                    {"type": "callout", "kind": kind, "title": label, "lines": non_empty_q}
                )
            continue

        # GFM Table
        if "|" in stripped and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            headers = ex._split_table_row(stripped)
            explicit_aligns = ex._parse_table_alignments(lines[i + 1], len(headers))
            i += 2
            rows: list[list[str]] = []
            while i < n:
                row_line = lines[i].strip()
                if not row_line or "|" not in row_line:
                    break
                cells = ex._split_table_row(row_line)
                if len(cells) < len(headers):
                    cells.extend([""] * (len(headers) - len(cells)))
                rows.append(cells[: len(headers)])
                i += 1
            aligns = ex._infer_numeric_alignments(headers, rows, explicit_aligns)
            blocks.append({"type": "table", "headers": headers, "rows": rows, "alignments": aligns})
            continue

        # Unordered list
        if _UL_RE.match(line):
            items: list[str] = []
            while i < n:
                m_ul = _UL_RE.match(lines[i])
                if not m_ul:
                    break
                items.append(m_ul.group(1).strip())
                i += 1
            blocks.append({"type": "ul", "items": items})
            continue

        # Ordered list
        if _OL_RE.match(line):
            items = []
            while i < n:
                m_ol = _OL_RE.match(lines[i])
                if not m_ol:
                    break
                items.append(m_ol.group(2).strip())
                i += 1
            blocks.append({"type": "ol", "items": items})
            continue

        # Paragraph (collect contiguous plain lines)
        para_lines: list[str] = []
        while i < n:
            cur = lines[i]
            cur_s = cur.strip()
            if (
                not cur_s
                or cur_s.startswith(("```", ">"))
                or _HR_RE.match(cur_s)
                or _HEADING_RE.match(cur_s)
                or _UL_RE.match(cur)
                or _OL_RE.match(cur)
                or _MD_IMAGE_LINE_RE.match(cur)
                or _MD_CHART_LINK_LINE_RE.match(cur)
                or ("|" in cur_s and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()))
            ):
                break
            para_lines.append(cur_s)
            i += 1
        if para_lines:
            para_text = " ".join(para_lines)
            if _MD_EMBED_ANY_RE.search(para_text):
                pos = 0
                for emb_match in _MD_EMBED_ANY_RE.finditer(para_text):
                    before = para_text[pos : emb_match.start()].strip()
                    if before:
                        blocks.append({"type": "paragraph", "text": before})
                    alt_text = (emb_match.group(1) or emb_match.group(3) or "").strip()
                    raw_src = (emb_match.group(2) or emb_match.group(4) or "").strip()
                    norm = ex._normalize_chart_ref(raw_src, session_id)
                    chart = charts_by_rel.get(norm) if norm else None
                    blocks.append(
                        {
                            "type": "image",
                            "alt": alt_text,
                            "raw_src": raw_src,
                            "chart": chart,
                        }
                    )
                    pos = emb_match.end()
                after = para_text[pos:].strip()
                if after:
                    blocks.append({"type": "paragraph", "text": after})
            else:
                blocks.append({"type": "paragraph", "text": para_text})

    return blocks


def _format_citation_cluster(
    raw_cluster: str,
    citation_map: dict[str, int] | None = None,
) -> str:
    """Normalize `[S1]`, `[S2][S3]`, `[1](#fg-source-1)` clusters into clean `1,2` superscript text."""
    nums: list[int] = []
    seen: set[int] = set()
    cmap = citation_map or {}

    def _add_ref(token: str) -> None:
        clean = token.strip()
        if not clean:
            return
        mapped = cmap.get(clean) or cmap.get(clean.upper())
        if mapped is None:
            digits = clean[1:] if clean[:1] in {"S", "s"} else clean
            mapped = cmap.get(f"S{digits}") or cmap.get(digits)
            if mapped is None:
                try:
                    mapped = int(digits)
                except ValueError:
                    return
        if mapped > 0 and mapped not in seen:
            seen.add(mapped)
            nums.append(mapped)

    pos = 0
    while pos < len(raw_cluster):
        m_fg = _CITATION_FG_SOURCE_RE.match(raw_cluster, pos)
        if m_fg:
            _add_ref(m_fg.group(1))
            pos = m_fg.end()
            continue
        m_br = _CITATION_BRACKET_RE.match(raw_cluster, pos)
        if m_br:
            for part in re.split(r"\s*[,，、;；]\s*", m_br.group(1)):
                _add_ref(part)
            pos = m_br.end()
            continue
        pos += 1

    if not nums:
        return raw_cluster
    return ",".join(str(n) for n in nums)


def _tokenize_inline(
    text: str,
    *,
    citation_map: dict[str, int] | None = None,
) -> list[tuple[str, str]]:
    """Split inline Markdown text into (kind, value) tokens: text/bold/italic/code/citation/link."""
    ex = _facade()
    tokens: list[tuple[str, str]] = []
    pos = 0
    for match in _INLINE_TOKEN_RE.finditer(text):
        if match.start() > pos:
            tokens.append(("text", text[pos : match.start()]))
        raw = match.group(0)
        if raw.startswith("**") and raw.endswith("**"):
            tokens.append(("bold", raw[2:-2]))
        elif raw.startswith("`") and raw.endswith("`"):
            tokens.append(("code", raw[1:-1]))
        elif raw.startswith("![") and "](" in raw and raw.endswith(")"):
            alt = raw[2 : raw.index("](")].strip()
            src = raw[raw.index("](") + 2 : -1].strip()
            fallback_name = alt or ex._chart_spec_stem(PurePosixPath(src).name)
            label = (
                f"[图表：{fallback_name}]"
                if ex.is_chart_spec_path(src)
                else f"[图片：{fallback_name}]"
            )
            tokens.append(("italic", label))
        elif _CITATION_CLUSTER_RE.match(raw):
            tokens.append(("citation", ex._format_citation_cluster(raw, citation_map)))
        elif raw.startswith("[") and "](" in raw and raw.endswith(")"):
            label = raw[1 : raw.index("](")]
            tokens.append(("link", label))
        elif raw.startswith("*") and raw.endswith("*"):
            tokens.append(("italic", raw[1:-1]))
        else:
            tokens.append(("text", raw))
        pos = match.end()
    if pos < len(text):
        tokens.append(("text", text[pos:]))
    return tokens


def render_report_markdown(ctx: ExportContext) -> bytes:
    """Render standalone Markdown report or personal notes with metadata and bibliography."""
    ex = _facade()
    bib_sources, _citation_map = ex._resolve_export_sources(ctx)
    lines: list[str] = []
    if not ctx.markdown.lstrip().startswith("# "):
        lines.append(f"# {ctx.title}")
        lines.append("")
    meta_parts = [f"生成时间：{ctx.generated_at}"]
    if ctx.harness_name:
        engine_label = f"{ctx.harness_name} / {ctx.model}" if ctx.model else ctx.harness_name
        if ctx.reasoning_effort:
            engine_label += f" ({ctx.reasoning_effort})"
        meta_parts.append(f"执行引擎：{engine_label}")
    if ctx.scope == "report":
        meta_parts.append(f"模式：{ex._MODE_LABELS.get(ctx.mode, ctx.mode)}")
    if ctx.as_of:
        meta_parts.append(f"研究时点：{ctx.as_of}")
    lines.append(f"> {' ｜ '.join(meta_parts)}")
    if ctx.research_question and ctx.scope == "report":
        lines.append(f"> 研究问题：{ex.format_cover_question(ctx.research_question)}")
    lines.append("")
    lines.append(ctx.markdown.strip())
    if (
        bib_sources
        and ctx.scope == "report"
        and not ex._markdown_has_equivalent_bibliography(ctx.markdown, bib_sources)
    ):
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append("## 参考文献与数据来源")
        lines.append("")
        for idx, src in enumerate(bib_sources, start=1):
            lines.append(f"- {ex._format_source_entry(idx, src)}")
    lines.append("")
    return "\n".join(lines).encode("utf-8")
