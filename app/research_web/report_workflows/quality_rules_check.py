"""Phase 3: Zero-LLM deterministic rules check (numeric, unit, period, citation & source diversity).

Strictly avoids importing `reporting/` or `research_engine/` to satisfy `layer-boundaries.json`,
implementing clean deterministic verification matching `reporting/compiler/{citation_verifier,numeric_checker}.py`.
"""

from __future__ import annotations

import copy
import json
import math
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import collaboration_acl, correction_impact, editor
from .models import WorkflowError
from .office_edits import EDITABLE_SUFFIXES, OfficeDocument

log = get_logger(__name__)

RuleCategory = Literal[
    "fabricated_number",
    "unit_mismatch",
    "period_mismatch",
    "orphan_or_low_precision_citation",
    "source_diversity_warning",
]

_VALUE_TOLERANCE = 0.05
_MAX_SOURCE_RATIO = 0.80
_MIN_PRECISION_SCORE = 0.50

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)(?![A-Za-z0-9_])")
_CITATION_MARKER_RE = re.compile(r"\[(\d+)\]")
_ANY_BRACKET_CITATION_RE = re.compile(r"\[[^\]]*?\d+[^\]]*?\]")
_INDEX_NAME_RE = re.compile(
    r"(?:"
    r"沪深\s*300"
    r"|中证\s*(?:A?\s*500|A?\s*100|A?\s*50|200|500|800|1000|2000)"
    r"|上证\s*(?:50|180|380)"
    r"|深证\s*(?:100|300)"
    r"|科创\s*(?:50|100|200)"
    r"|创业板\s*(?:50|100|200|300)"
    r"|北证\s*50"
    r"|标普\s*500"
    r"|纳斯达克\s*100"
    r"|道琼斯\s*30"
    r"|日经\s*225"
    r"|富时\s*(?:A?\s*50|100)"
    r"|恒生(?:科技|国企|中国企业)?\s*(?:30|50|100)"
    r"|申万\s*31"
    r"|CSI\s*(?:300|500|800|1000|A500)"
    r"|S&P\s*500"
    r")",
    re.IGNORECASE,
)

_KNOWN_UNITS: tuple[str, ...] = tuple(
    sorted(
        (
            "亿元",
            "万元",
            "元",
            "美元",
            "港元",
            "欧元",
            "日元",
            "%",
            "pct",
            "倍",
            "亿",
            "万",
            "bps",
            "bp",
            "pp",
            "百分点",
            "点",
            "分",
            "家",
            "个",
            "吨",
            "kWh",
            "GW",
            "MW",
            "kW",
        ),
        key=len,
        reverse=True,
    )
)

_FINANCIAL_UNITS: frozenset[str] = frozenset(
    {
        "亿元",
        "万元",
        "亿",
        "万",
        "元",
        "美元",
        "港元",
        "%",
        "pct",
        "倍",
        "bps",
        "bp",
        "pp",
        "百分点",
    }
)

_UNIT_SYNONYM_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"%", "pct", "percent", "百分比"}),
    frozenset({"亿元", "亿"}),
    frozenset({"万元", "万"}),
    frozenset({"元", "rmb", "cny"}),
    frozenset({"美元", "usd", "$"}),
    frozenset({"倍", "x", "倍数"}),
    frozenset({"bps", "bp"}),
    frozenset({"pp", "百分点"}),
)

_PERIOD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(\d{4})\s*[Qq]([1-4])"),
    re.compile(r"(\d{4})\s*年\s*第?\s*([一二三四1-4])\s*季度"),
    re.compile(r"(\d{4})\s*[Hh]([12])"),
    re.compile(r"(\d{4})\s*年?\s*(上半年|下半年|前三季度|全年)"),
    re.compile(r"(\d{4})-(\d{2})-(\d{2})"),
    re.compile(r"[Ff][Yy]\s*(\d{4})"),
    re.compile(r"(\d{4})\s*年"),
    re.compile(r"(上半年|下半年|前三季度|全年)"),
    re.compile(r"(同比|环比|去年同期|上季度|年初至今|本季)"),
)

_RELATIVE_PERIOD_TOKENS: tuple[str, ...] = (
    "同比",
    "环比",
    "去年同期",
    "上季度",
    "年初至今",
    "本季",
)


class RulesCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(default="", max_length=160)
    workbook: str = Field(default="", max_length=160)


@dataclass(frozen=True)
class _EvidenceFact:
    fact_id: str
    value: float | None
    unit: str
    period: str
    source_label: str
    claim_text: str


def _parse_numeric_str(raw: Any) -> tuple[float | None, str]:
    text = str(raw or "").strip()
    if not text:
        return None, ""
    cleaned = text.replace(",", "").replace("，", "")
    m = re.search(r"([+-]?\d+(?:\.\d+)?)", cleaned)
    if not m:
        return None, ""
    try:
        val = abs(float(m.group(1)))
    except ValueError:
        return None, ""
    if not math.isfinite(val):
        return None, ""
    tail = cleaned[m.end() : m.end() + 8]
    unit = ""
    for cand in _KNOWN_UNITS:
        if tail.startswith(cand) or cand in tail[: len(cand) + 2]:
            unit = cand
            break
    return val, unit


def _units_match(text_unit: str, fact_unit: str) -> bool:
    a = text_unit.strip().lower()
    b = fact_unit.strip().lower()
    if not a or not b or a == b:
        return True
    for group in _UNIT_SYNONYM_GROUPS:
        if a in group and b in group:
            return True
    return False


def _extract_year(text: str) -> int | None:
    m = re.search(r"(?:[Ff][Yy]\s*)?(\d{4})", text)
    return int(m.group(1)) if m else None


def _extract_quarter(text: str) -> int | None:
    m = re.search(r"[Qq]([1-4])", text)
    if m:
        return int(m.group(1))
    m2 = re.search(r"第?\s*([一二三四1-4])\s*季度", text)
    if m2:
        q_map = {"一": 1, "二": 2, "三": 3, "四": 4, "1": 1, "2": 2, "3": 3, "4": 4}
        return q_map.get(m2.group(1))
    return None


def _extract_span(text: str) -> str | None:
    if "全年" in text:
        return "FY"
    if "前三季度" in text:
        return "Q1-Q3"
    if "上半年" in text or re.search(r"[Hh]1\b", text):
        return "H1"
    if "下半年" in text or re.search(r"[Hh]2\b", text):
        return "H2"
    return None


def _periods_match(text_period: str, fact_period: str) -> bool:
    tp = text_period.strip()
    fp = fact_period.strip()
    if not tp or not fp or tp == fp:
        return True
    if any(tok in tp for tok in _RELATIVE_PERIOD_TOKENS):
        return True
    tp_y, fp_y = _extract_year(tp), _extract_year(fp)
    if tp_y is not None and fp_y is not None and tp_y != fp_y:
        return False
    tp_q, fp_q = _extract_quarter(tp), _extract_quarter(fp)
    if tp_q is not None and fp_q is not None and tp_q != fp_q:
        return False
    tp_s, fp_s = _extract_span(tp), _extract_span(fp)
    if tp_s is not None and fp_s is not None and tp_s != fp_s:
        return False
    return not ((tp_q is not None and fp_s == "FY") or (fp_q is not None and tp_s == "FY"))


def _extract_unit_near(text: str, pos: int, num_str: str) -> str:
    after = text[pos + len(num_str) : pos + len(num_str) + 10]
    for unit in _KNOWN_UNITS:
        if unit in after[: len(unit) + 2]:
            return unit
    before = text[max(0, pos - 4) : pos]
    for unit in _KNOWN_UNITS:
        if unit in before:
            return unit
    return ""


def _extract_period_near(text: str, pos: int) -> str:
    w_start = max(0, pos - 30)
    w_end = min(len(text), pos + 30)
    window = text[w_start:w_end]
    best = ""
    best_dist = float("inf")
    num_pos = pos - w_start
    for pat in _PERIOD_PATTERNS:
        for match in pat.finditer(window):
            mid = (match.start() + match.end()) / 2.0
            dist = abs(mid - num_pos)
            if dist < best_dist:
                best_dist = dist
                best = match.group(0).strip()
    return best


def _extract_numbers_from_text(content: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if not content:
        return results
    cleaned = _ANY_BRACKET_CITATION_RE.sub("", content)
    masked = _INDEX_NAME_RE.sub(lambda m: " " * len(m.group(0)), cleaned)
    for m in _NUMBER_RE.finditer(masked):
        n_str = m.group(1)
        try:
            val = float(n_str)
        except ValueError:
            continue
        if not math.isfinite(val) or val == 0:
            continue
        start = m.start(1)
        end = m.end(1)
        # Filter 4-digit years (1990-2099)
        if len(n_str) == 4 and "." not in n_str and 1990 <= int(val) <= 2099:
            continue
        # Filter dates like 2026-12-23 or 12-23 or 12/23 or Q1..Q4 / H1..H2 / W52
        before_char = cleaned[start - 1] if start >= 1 else ""
        after_char = cleaned[end] if end < len(cleaned) else ""
        if before_char in {"第", "-", "/", "Q", "q", "H", "h", "W", "w", "#"}:
            continue
        if after_char in {"-", "/"} and "." not in n_str and val <= 31:
            continue
        # Filter standalone list numbering like "1." or "2、" at start of line/sentence
        if start <= 2 and after_char in {".", "、", ")", "）"} and "." not in n_str and val <= 20:
            continue
        # Filter calendar day/month numbers like "12月" / "24日" / "52周"
        if after_char in {"年", "月", "日", "周", "号"} and "." not in n_str:
            continue

        unit = _extract_unit_near(cleaned, start, n_str)
        period = _extract_period_near(cleaned, start)
        ctx_start = max(0, start - 50)
        ctx_end = min(len(cleaned), end + 50)
        results.append(
            {
                "value": val,
                "num_str": n_str,
                "unit": unit,
                "period": period,
                "snippet": cleaned[ctx_start:ctx_end].strip(),
            }
        )
    return results


def _text_overlap(text1: str, text2: str) -> bool:
    t1 = text1.strip().lower()
    t2 = text2.strip().lower()
    if not t1 or not t2:
        return False
    tokens1 = {w for w in re.findall(r"[a-z0-9_]{2,}", t1)}
    tokens2 = {w for w in re.findall(r"[a-z0-9_]{2,}", t2)}
    if len(tokens1 & tokens2) >= 1:
        return True
    cjk1 = "".join(re.findall(r"[\u4e00-\u9fff]", t1))
    cjk2 = "".join(re.findall(r"[\u4e00-\u9fff]", t2))
    if len(cjk1) >= 2 and len(cjk2) >= 2:
        bg1 = {cjk1[i : i + 2] for i in range(len(cjk1) - 1)}
        bg2 = {cjk2[i : i + 2] for i in range(len(cjk2) - 1)}
        if len(bg1 & bg2) >= 2:
            return True
    return False


def _find_sentence(content: str, marker: str) -> str:
    idx = content.find(marker)
    if idx == -1:
        return content[:160]
    start = 0
    for sep in ("。", "！", "？", "!", "?", "\n"):
        pos = content.rfind(sep, 0, idx)
        if pos != -1:
            start = max(start, pos + 1)
    end = len(content)
    for sep in ("。", "！", "？", "!", "?", "\n"):
        pos = content.find(sep, idx + len(marker))
        if pos != -1 and pos < end:
            end = pos + 1
    return content[start:end].strip()


def _locate_doc(
    manager, row: dict[str, Any], requested_filename: str
) -> tuple[str, OfficeDocument]:
    run_id = str(row["id"])
    candidates: list[str] = []
    if requested_filename.strip():
        candidates.append(Path(requested_filename).name)
    for art in row.get("artifacts") or []:
        if isinstance(art, dict) and art.get("name"):
            aname = str(art["name"])
            if Path(aname).suffix.lower() in {".docx", ".md", ".markdown"}:
                candidates.append(aname)
    if not candidates:
        candidates.extend(["report.docx", "report.md"])

    seen: set[str] = set()
    for fname in candidates:
        if fname in seen or Path(fname).suffix.lower() not in EDITABLE_SUFFIXES:
            continue
        seen.add(fname)
        raw: bytes | None = None
        if row.get("editor") and fname in (row["editor"].get("versions") or {}):
            try:
                raw = editor._current(manager, row, fname)
            except (WorkflowError, OSError):
                raw = None
        if raw is None:
            run_root = manager.catalog.run_path(run_id)
            for sub in ("outputs", "inputs"):
                cand = run_root / sub / fname
                if cand.is_file() and not cand.is_symlink():
                    raw = cand.read_bytes()
                    break
        if raw is not None:
            return fname, OfficeDocument(fname, raw)
    raise WorkflowError("未找到可核验的报告正文文件", "rules_check_document_missing", 404)


def _collect_evidence_facts(
    manager,
    row: dict[str, Any],
    citations: list[dict[str, Any]],
    *,
    requested_workbook: str = "",
) -> list[_EvidenceFact]:
    facts: list[_EvidenceFact] = []
    run_id = str(row["id"])
    run_root = manager.catalog.run_path(run_id)

    # 1. Bound citations
    for idx, cit in enumerate(citations, 1):
        val, parsed_unit = _parse_numeric_str(cit.get("captured_value"))
        unit = str(cit.get("captured_unit") or "").strip() or parsed_unit
        period = str(cit.get("source_version") or cit.get("captured_at") or "").strip()
        label = str(
            cit.get("source_label") or cit.get("metric_key") or cit.get("source_id") or f"引用{idx}"
        ).strip()
        claim_text = " ".join(
            part
            for part in (
                label,
                str(cit.get("metric_key") or ""),
                str(cit.get("captured_value") or ""),
                str(cit.get("section_label") or ""),
            )
            if part
        )
        facts.append(
            _EvidenceFact(
                fact_id=str(cit.get("citation_id") or f"cit_{idx}"),
                value=val,
                unit=unit,
                period=period,
                source_label=label,
                claim_text=claim_text,
            )
        )

    # 2. Refresh snapshot JSON (if present)
    snap_path = run_root / "outputs" / "datahub-refresh-snapshot.json"
    if snap_path.is_file() and not snap_path.is_symlink():
        try:
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            for idx, m in enumerate(snap.get("metrics") or []):
                if not isinstance(m, dict):
                    continue
                val, parsed_unit = _parse_numeric_str(m.get("value"))
                unit = str(m.get("unit") or "").strip() or parsed_unit
                facts.append(
                    _EvidenceFact(
                        fact_id=f"snap_{idx}_{m.get('key') or ''}",
                        value=val,
                        unit=unit,
                        period=str(m.get("as_of") or ""),
                        source_label=str(m.get("label") or m.get("source") or "refresh_snapshot"),
                        claim_text=f"{m.get('label') or ''} {m.get('value') or ''}{unit}".strip(),
                    )
                )
        except (OSError, ValueError, TypeError) as exc:
            log.debug("report_rules_check_snapshot_skip", error_type=type(exc).__name__)

    # 3. Attached Excel workbook numeric cells
    wb_candidates: list[str] = []
    if requested_workbook.strip():
        wb_candidates.append(Path(requested_workbook).name)
    for art in row.get("artifacts") or []:
        if isinstance(art, dict) and str(art.get("name") or "").lower().endswith(".xlsx"):
            wb_candidates.append(str(art["name"]))
    for sub in ("outputs", "inputs"):
        sub_dir = run_root / sub
        if sub_dir.is_dir():
            for child in sorted(sub_dir.iterdir()):
                if child.is_file() and child.suffix.lower() == ".xlsx":
                    wb_candidates.append(child.name)

    seen_wb: set[str] = set()
    for wb_name in wb_candidates:
        if wb_name in seen_wb:
            continue
        seen_wb.add(wb_name)
        wb_raw: bytes | None = None
        if row.get("editor") and wb_name in (row["editor"].get("versions") or {}):
            try:
                wb_raw = editor._current(manager, row, wb_name)
            except (WorkflowError, OSError):
                wb_raw = None
        if wb_raw is None:
            for sub in ("outputs", "inputs"):
                cand = run_root / sub / wb_name
                if cand.is_file() and not cand.is_symlink():
                    wb_raw = cand.read_bytes()
                    break
        if wb_raw is None:
            continue
        try:
            wb_doc = OfficeDocument(wb_name, wb_raw)
            for cell in wb_doc.items.values():
                if cell.get("kind") not in {"number", "formula"}:
                    continue
                val, parsed_unit = _parse_numeric_str(cell.get("value"))
                if val is None or val == 0:
                    continue
                facts.append(
                    _EvidenceFact(
                        fact_id=f"wb:{wb_name}:{cell.get('id')}",
                        value=val,
                        unit=parsed_unit,
                        period="",
                        source_label=f"{wb_name}!{cell.get('group') or ''}",
                        claim_text=f"{cell.get('group') or ''} {cell.get('label') or ''} {cell.get('value') or ''}",
                    )
                )
        except WorkflowError as exc:
            log.debug("report_rules_check_workbook_skip", error_type=type(exc).__name__)

    return facts


def _find_closest_fact(value: float, valued_facts: list[_EvidenceFact]) -> _EvidenceFact | None:
    best_err = float("inf")
    best_fact: _EvidenceFact | None = None
    for fact in valued_facts:
        if fact.value is None or fact.value == 0:
            continue
        rel_err = abs(value - fact.value) / abs(fact.value)
        if rel_err <= _VALUE_TOLERANCE and rel_err < best_err:
            best_err = rel_err
            best_fact = fact
    return best_fact


def run_deterministic_rules_check(
    manager,
    run_id: str,
    body: RulesCheckRequest | None = None,
    *,
    principal: correction_impact.PrincipalContext,
) -> dict[str, Any]:
    """Run all 5 zero-LLM deterministic quality checks and record summary into run quality snapshot."""
    req = body or RulesCheckRequest()
    now = time.time()

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        acl = collaboration_acl.evaluate_run_access(
            manager,
            row,
            principal_id=principal.principal_id,
            principal_groups=list(principal.principal_groups),
            is_admin=principal.is_admin,
            action="read",
            resource_scope="report_body",
        )
        if not acl.get("allowed"):
            raise WorkflowError("当前账号无权核验该报告", "report_access_denied", 403)
        row_snapshot = copy.deepcopy(row)

    doc_filename, doc = _locate_doc(manager, row_snapshot, req.filename)
    citations = [c for c in (row_snapshot.get("source_citations") or []) if isinstance(c, dict)]
    facts = _collect_evidence_facts(
        manager, row_snapshot, citations, requested_workbook=req.workbook
    )
    valued_facts = [f for f in facts if f.value is not None and f.value != 0]

    issues: list[dict[str, Any]] = []
    total_numbers = 0
    matched_numbers = 0
    referenced_citation_indices: set[int] = set()
    doc_object_ids: set[str] = set()

    text_items = [
        obj
        for obj in doc.items.values()
        if obj.get("kind") == "text" and str(obj.get("value") or "").strip()
    ]

    for obj in text_items:
        oid = str(obj.get("id") or "")
        doc_object_ids.add(oid)
        group = str(obj.get("group") or "正文")
        label = str(obj.get("label") or oid)
        location = f"{group} · {label}".strip(" ·")
        content = str(obj.get("value") or "")

        # Checks 1, 2, 3: Numeric verification (fabricated_number, unit_mismatch, period_mismatch)
        for num in _extract_numbers_from_text(content):
            val = num["value"]
            n_str = num["num_str"]
            unit = num["unit"]
            period = num["period"]
            snippet = num["snippet"]

            # Skip bare unitless integers when no evidence pool exists yet
            if not valued_facts and unit not in _FINANCIAL_UNITS:
                continue

            total_numbers += 1
            closest = _find_closest_fact(val, valued_facts)
            if closest is None:
                issues.append(
                    {
                        "issue_id": f"rc_{uuid.uuid4().hex[:10]}",
                        "category": "fabricated_number",
                        "severity": "blocker" if valued_facts else "warning",
                        "object_id": oid,
                        "location": location,
                        "description": (
                            f"正文数字「{n_str}{unit}」在底稿、刷新快照及绑定引用中无 ±5% 容差内支撑"
                            if valued_facts
                            else f"正文含金融数值「{n_str}{unit}」，但尚未绑定底稿、刷新快照或来源引用"
                        ),
                        "snippet": snippet,
                        "suggested_fix": "补充来源引用或核对配套底稿，将正文数值修正为可追溯口径",
                    }
                )
                continue

            matched_numbers += 1

            if unit and closest.unit and not _units_match(unit, closest.unit):
                issues.append(
                    {
                        "issue_id": f"rc_{uuid.uuid4().hex[:10]}",
                        "category": "unit_mismatch",
                        "severity": "warning",
                        "object_id": oid,
                        "location": location,
                        "description": (
                            f"单位不一致：正文使用「{unit}」，证据「{closest.source_label}」记录为「{closest.unit}」"
                        ),
                        "snippet": snippet,
                        "suggested_fix": f"将正文单位从「{unit}」统一为「{closest.unit}」",
                    }
                )

            if period and closest.period and not _periods_match(period, closest.period):
                issues.append(
                    {
                        "issue_id": f"rc_{uuid.uuid4().hex[:10]}",
                        "category": "period_mismatch",
                        "severity": "warning",
                        "object_id": oid,
                        "location": location,
                        "description": (
                            f"期间不一致：正文表述为「{period}」，证据「{closest.source_label}」对应期间为「{closest.period}」"
                        ),
                        "snippet": snippet,
                        "suggested_fix": f"核对口径并将正文期间从「{period}」修正为「{closest.period}」",
                    }
                )

        # Check 4: Orphan or low-precision inline [N] citations
        for m in _CITATION_MARKER_RE.finditer(content):
            cit_idx = int(m.group(1))
            marker = m.group(0)
            sentence = _find_sentence(content, marker)
            if cit_idx < 1 or cit_idx > len(citations):
                issues.append(
                    {
                        "issue_id": f"rc_{uuid.uuid4().hex[:10]}",
                        "category": "orphan_or_low_precision_citation",
                        "severity": "blocker",
                        "object_id": oid,
                        "location": location,
                        "description": f"孤立引用标记 {marker}：当前报告仅绑定 {len(citations)} 条来源引用",
                        "snippet": sentence[:160],
                        "suggested_fix": f"删除无效标记 {marker} 或在「来源引用」中补绑对应证据",
                    }
                )
                continue

            referenced_citation_indices.add(cit_idx)
            cit_fact = facts[cit_idx - 1]
            score = 0.0
            if cit_fact.value is not None and cit_fact.value != 0:
                for num_str in _NUMBER_RE.findall(_ANY_BRACKET_CITATION_RE.sub("", sentence)):
                    try:
                        n_val = float(num_str)
                    except ValueError:
                        continue
                    if (
                        abs(n_val - cit_fact.value) / max(abs(cit_fact.value), 1e-6)
                        <= _VALUE_TOLERANCE
                    ):
                        score += 0.5
                        break
            if _text_overlap(sentence, cit_fact.claim_text):
                score += 0.5
            if score < _MIN_PRECISION_SCORE:
                issues.append(
                    {
                        "issue_id": f"rc_{uuid.uuid4().hex[:10]}",
                        "category": "orphan_or_low_precision_citation",
                        "severity": "warning",
                        "object_id": oid,
                        "location": location,
                        "description": (
                            f"低精度引用 {marker}：与来源「{cit_fact.source_label}」在所在句子缺少数值或文本重叠（精度 {score:.1f}）"
                        ),
                        "snippet": sentence[:160],
                        "suggested_fix": "核实该句是否误引其他来源，或替换为更贴合的引用条目",
                    }
                )

    # Check 5: Source diversity warning (single source > 80% when >= 3 bound citations)
    if len(citations) >= 3:
        source_counts: Counter[str] = Counter()
        for cit in citations:
            src_key = (
                str(cit.get("source_label") or "").strip()
                or f"{cit.get('source_kind') or 'source'}:{cit.get('source_id') or ''}"
            )
            source_counts[src_key] += 1
        top_source, top_count = source_counts.most_common(1)[0]
        ratio = top_count / len(citations)
        if ratio > _MAX_SOURCE_RATIO:
            first_oid = str(text_items[0].get("id") or "") if text_items else ""
            issues.append(
                {
                    "issue_id": f"rc_{uuid.uuid4().hex[:10]}",
                    "category": "source_diversity_warning",
                    "severity": "warning",
                    "object_id": first_oid,
                    "location": "全篇来源结构",
                    "description": (
                        f"来源集中度偏高：{top_count}/{len(citations)}（{ratio:.0%}）引用来自单一来源「{top_source}」"
                    ),
                    "snippet": f"已绑定 {len(citations)} 条引用，涵盖 {len(source_counts)} 个独立来源",
                    "suggested_fix": "补充交叉验证来源以降低单一数据源依赖风险",
                }
            )

    # Coverage & consistency rates
    if citations:
        covered_cits = set(referenced_citation_indices)
        for idx, cit in enumerate(citations, 1):
            bound_oid = str(cit.get("object_id") or "").strip()
            if bound_oid and bound_oid in doc_object_ids:
                covered_cits.add(idx)
        citation_coverage = round(len(covered_cits) / len(citations), 4)
    else:
        citation_coverage = 0.0 if total_numbers > 0 else 1.0

    numeric_consistency_rate = (
        round(matched_numbers / total_numbers, 4) if total_numbers > 0 else 1.0
    )
    blocker_count = sum(1 for item in issues if item["severity"] == "blocker")
    warning_count = sum(1 for item in issues if item["severity"] == "warning")

    if not issues:
        summary = f"零 LLM 规则核验通过（引用覆盖率 {citation_coverage:.0%}，数值一致率 {numeric_consistency_rate:.0%}）"
    else:
        summary = (
            f"零 LLM 规则核验发现 {blocker_count} 处阻断项、{warning_count} 处提示项"
            f"（引用覆盖率 {citation_coverage:.0%}，数值一致率 {numeric_consistency_rate:.0%}）"
        )

    result = {
        "run_id": run_id,
        "filename": doc_filename,
        "checked_at": now,
        "citation_coverage": citation_coverage,
        "numeric_consistency_rate": numeric_consistency_rate,
        "total_numbers_checked": total_numbers,
        "matched_numbers_count": matched_numbers,
        "bound_citations_count": len(citations),
        "issue_count": len(issues),
        "blocker_count": blocker_count,
        "warning_count": warning_count,
        "issues": issues,
        "summary": summary,
    }

    # Record compact rules-check snapshot into run quality_gates without altering existing keys
    with manager.catalog._exclusive():
        live_row = manager.catalog.data.get("runs", {}).get(run_id)
        if live_row is not None:
            qgates = live_row.setdefault("quality_gates", {})
            if isinstance(qgates, dict):
                qgates["rules_check"] = {
                    "checked_at": now,
                    "artifact_name": doc_filename,
                    "citation_coverage": citation_coverage,
                    "numeric_consistency_rate": numeric_consistency_rate,
                    "issue_count": len(issues),
                    "blocker_count": blocker_count,
                    "warning_count": warning_count,
                    "summary": summary,
                }
                live_row["updated_at"] = now
                manager.catalog._save()

    log.info(
        "report_rules_check_completed",
        run_id=run_id,
        artifact_name=doc_filename,
        issue_count=len(issues),
        blocker_count=blocker_count,
        citation_coverage=citation_coverage,
        numeric_consistency_rate=numeric_consistency_rate,
    )
    return result


def run_rules_check_route(
    run_id: str,
    request: Request,
    body: RulesCheckRequest | None = None,
) -> dict[str, Any]:
    correction_impact.require_explicit_user_action(request)
    research = getattr(request.app.state, "research", None)
    manager = getattr(research, "report_workflows", None) if research is not None else None
    if manager is None:
        raise WorkflowError("报告工作流服务未就绪", "report_workflows_unavailable", 503)
    principal = correction_impact.resolve_request_principal(request)
    return run_deterministic_rules_check(manager, run_id, body, principal=principal)
