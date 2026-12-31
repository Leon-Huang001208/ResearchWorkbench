"""AI-native research copilot helpers: NL automation drafts, multi-doc matrix, memory recall.

Pure standard-library deterministic engines:
1. `parse_nl_automation_draft`: CN/EN natural language -> human-confirmable `AutomationDraftPlan`.
2. `build_multidoc_comparison_matrix`: multi-filing metric alignment with exact
   `(doc_id, page_number, excerpt)` citation provenance per cell.
3. `recall_research_memory`: relevance scoring for historical logic/memory cards with
   assumption-drift and falsification alert detection.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# 1. Natural-Language Automation Rule Copilot (CN/EN)
# ---------------------------------------------------------------------------

_CN_WEEKDAY_MAP: dict[str, int] = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "日": 0,
    "天": 0,
}

_EN_WEEKDAY_MAP: dict[str, int] = {
    "sunday": 0,
    "sun": 0,
    "monday": 1,
    "mon": 1,
    "tuesday": 2,
    "tue": 2,
    "wednesday": 3,
    "wed": 3,
    "thursday": 4,
    "thu": 4,
    "friday": 5,
    "fri": 5,
    "saturday": 6,
    "sat": 6,
}

# Matches suffixed securities/indices like H00922.CSI, 600519.SH, 00700.HK, AAPL.US, 510300.SH.
_SYMBOL_SUFFIX_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z]{0,4}[0-9]{4,6}\.(?:SH|SZ|BJ|CSI|HK|SI|WI|HI|SZI|SHI)"
    r"|[A-Z]{1,6}\.US)(?![A-Za-z0-9])",
    re.IGNORECASE,
)

_TIME_HHMM_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[:：]\s*(\d{2})(?!\d)")
_CN_TIME_RE = re.compile(r"(早上|上午|中午|下午|晚上)?\s*(\d{1,2})\s*点(?:\s*(\d{1,2})\s*分?|半)?")
_CN_WEEKDAY_RE = re.compile(r"(?:每?周|星期)([一二三四五六日天])")
_EN_WEEKDAY_RE = re.compile(
    r"\b(?:every\s+)?(monday|mon|tuesday|tue|wednesday|wed|thursday|thu|friday|fri|saturday|sat|sunday|sun)\b",
    re.IGNORECASE,
)
_CN_MONTHLY_RE = re.compile(r"每月\s*(\d{1,2})\s*[日号]")
_EN_MONTHLY_RE = re.compile(r"\bmonthly\s+(?:on\s+)?(?:day\s+)?(\d{1,2})\b", re.IGNORECASE)
_INTERVAL_RE = re.compile(
    r"(?:每隔?|every)\s*(\d{1,3})\s*(分钟|小时|minutes?|mins?|hours?|hrs?)",
    re.IGNORECASE,
)

_CHANNEL_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("feishu", ("飞书", "feishu", "lark")),
    ("dingtalk", ("钉钉", "dingtalk")),
    ("wecom", ("企微", "企业微信", "wecom", "wechat work")),
    ("email", ("邮件", "邮箱", "email", "mail")),
    ("webhook", ("webhook", "回调")),
    ("in_app", ("站内", "系统通知", "in-app", "in_app")),
)

_METRIC_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("momentum", ("动量", "趋势", "momentum", "trend")),
    ("valuation", ("估值", "pe", "pb", "市盈率", "市净率", "valuation")),
    ("volatility", ("波动率", "波动", "volatility", "vix")),
    ("drawdown", ("回撤", "止损", "drawdown", "stop loss", "stop-loss")),
    ("earnings", ("财报", "业绩", "年报", "季报", "earnings", "filing")),
    ("capital_flow", ("资金流", "北向", "南向", "主力资金", "flow")),
    ("price", ("价格", "收盘价", "涨跌幅", "price", "return")),
)

_THRESHOLD_RE = re.compile(
    r"(超过|高于|大于|突破|上穿|低于|小于|跌破|下穿|>=|<=|>|<|above|below|exceeds?)\s*"
    r"(-?\d+(?:\.\d+)?)\s*(%|倍|元|亿|bp|bps)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AutomationDraftPlan:
    """Schema-validated, human-confirmable automation draft plan (never auto-armed)."""

    raw_prompt: str
    title: str
    schedule_cron: str
    schedule_spec: dict[str, Any]
    symbols: list[str]
    condition: dict[str, Any]
    delivery_channel: str | None
    confidence: float
    warnings: list[str]
    requires_human_confirmation: bool = True
    auto_armed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _extract_time_hm(prompt: str) -> tuple[int, int, bool]:
    """Return `(hour, minute, explicit)` parsed from CN/EN text or market-session cues."""
    m = _TIME_HHMM_RE.search(prompt)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return (hour, minute, True)

    m_cn = _CN_TIME_RE.search(prompt)
    if m_cn:
        period = m_cn.group(1) or ""
        hour = int(m_cn.group(2))
        if "半" in m_cn.group(0):
            minute = 30
        elif m_cn.group(3):
            minute = int(m_cn.group(3))
        else:
            minute = 0
        if period in {"下午", "晚上"} and 1 <= hour <= 11:
            hour += 12
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return (hour, minute, True)

    lower = prompt.lower()
    if any(k in lower for k in ("收盘后", "after close", "post-close", "market close")):
        return (15, 15, True)
    if any(k in lower for k in ("开盘前", "盘前", "pre-market", "before open")):
        return (8, 45, True)
    if any(k in lower for k in ("开盘", "market open")):
        return (9, 30, True)
    if any(k in lower for k in ("午盘", "midday")):
        return (11, 35, True)
    return (9, 0, False)


def _parse_schedule(prompt: str) -> tuple[str, dict[str, Any], bool, list[str]]:
    """Parse schedule into `(cron_5field, AutomationSchedule-aligned dict, matched, warnings)`."""
    warnings: list[str] = []
    lower = prompt.lower()

    m_int = _INTERVAL_RE.search(prompt)
    if m_int:
        qty = int(m_int.group(1))
        unit = m_int.group(2).lower()
        minutes = qty * 60 if unit.startswith(("小时", "hour", "hr")) else qty
        clamped = max(5, min(1440, minutes))
        if clamped != minutes:
            warnings.append(f"interval_clamped_to_{clamped}_minutes")
        cron = f"*/{clamped} * * * *" if clamped < 60 else f"0 */{max(1, clamped // 60)} * * *"
        return (
            cron,
            {
                "kind": "interval",
                "interval_minutes": clamped,
                "timezone": "Asia/Shanghai",
            },
            True,
            warnings,
        )

    hour, minute, time_explicit = _extract_time_hm(prompt)

    cn_days = [_CN_WEEKDAY_MAP[d] for d in _CN_WEEKDAY_RE.findall(prompt)]
    en_days = [_EN_WEEKDAY_MAP[d.lower()] for d in _EN_WEEKDAY_RE.findall(prompt)]
    weekdays = sorted(set(cn_days + en_days))
    if weekdays:
        dow_expr = ",".join(str(d) for d in weekdays)
        cron = f"{minute} {hour} * * {dow_expr}"
        spec: dict[str, Any] = {
            "kind": "weekly",
            "timezone": "Asia/Shanghai",
            "hour": hour,
            "minute": minute,
        }
        if len(weekdays) == 1:
            # AutomationSchedule uses 0=Mon..6=Sun or 0..6; store cron dow consistently.
            spec["weekday"] = weekdays[0]
        else:
            spec["weekdays"] = weekdays
        if not time_explicit:
            warnings.append("schedule_time_defaulted_to_09:00")
        return (cron, spec, True, warnings)

    m_mon_cn = _CN_MONTHLY_RE.search(prompt)
    m_mon_en = _EN_MONTHLY_RE.search(prompt)
    if m_mon_cn or m_mon_en:
        day = int((m_mon_cn or m_mon_en).group(1))  # type: ignore[union-attr]
        day = max(1, min(31, day))
        cron = f"{minute} {hour} {day} * *"
        if not time_explicit:
            warnings.append("schedule_time_defaulted_to_09:00")
        return (
            cron,
            {
                "kind": "monthly",
                "timezone": "Asia/Shanghai",
                "day": day,
                "hour": hour,
                "minute": minute,
            },
            True,
            warnings,
        )

    if any(k in lower for k in ("工作日", "交易日", "weekday", "trading day")):
        cron = f"{minute} {hour} * * 1-5"
        if not time_explicit:
            warnings.append("schedule_time_defaulted_to_09:00")
        return (
            cron,
            {
                "kind": "weekly",
                "timezone": "Asia/Shanghai",
                "weekdays": [1, 2, 3, 4, 5],
                "hour": hour,
                "minute": minute,
            },
            True,
            warnings,
        )

    if any(k in lower for k in ("每天", "每日", "daily", "every day")):
        cron = f"{minute} {hour} * * *"
        if not time_explicit:
            warnings.append("schedule_time_defaulted_to_09:00")
        return (
            cron,
            {
                "kind": "daily",
                "timezone": "Asia/Shanghai",
                "hour": hour,
                "minute": minute,
            },
            True,
            warnings,
        )

    warnings.append("schedule_not_specified_defaulted_daily")
    return (
        f"{minute} {hour} * * *",
        {
            "kind": "daily",
            "timezone": "Asia/Shanghai",
            "hour": hour,
            "minute": minute,
        },
        False,
        warnings,
    )


def _extract_symbols(prompt: str) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _SYMBOL_SUFFIX_RE.finditer(prompt):
        sym = match.group(1).upper()
        if sym not in seen:
            seen.add(sym)
            ordered.append(sym)
    return ordered


def _extract_delivery_channel(prompt: str) -> str | None:
    lower = prompt.lower()
    for channel, keywords in _CHANNEL_PATTERNS:
        if any(kw in lower for kw in keywords):
            return channel
    return None


def _extract_condition(prompt: str) -> tuple[dict[str, Any], bool]:
    lower = prompt.lower()
    detected_metric = "general_check"
    metric_matched = False
    for metric, keywords in _METRIC_KEYWORDS:
        if any(kw in lower for kw in keywords):
            detected_metric = metric
            metric_matched = True
            break

    operator: str | None = None
    threshold: float | None = None
    unit: str | None = None
    m_thr = _THRESHOLD_RE.search(prompt)
    if m_thr:
        raw_op = m_thr.group(1).lower()
        if raw_op in {"超过", "高于", "大于", "突破", "上穿", ">", "above", "exceed", "exceeds"}:
            operator = ">"
        elif raw_op == ">=":
            operator = ">="
        elif raw_op in {"低于", "小于", "跌破", "下穿", "<", "below"}:
            operator = "<"
        elif raw_op == "<=":
            operator = "<="
        threshold = float(m_thr.group(2))
        unit = m_thr.group(3) or None

    condition = {
        "metric": detected_metric,
        "operator": operator,
        "threshold": threshold,
        "unit": unit,
        "summary": prompt.strip()[:160],
    }
    return (condition, metric_matched or operator is not None)


def parse_nl_automation_draft(prompt: str) -> AutomationDraftPlan:
    """Deterministically parse a CN/EN NL instruction into a human-confirmable `AutomationDraftPlan`."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    cleaned = re.sub(r"\s+", " ", prompt.strip())

    cron, schedule_spec, schedule_matched, warnings = _parse_schedule(cleaned)
    symbols = _extract_symbols(cleaned)
    if not symbols:
        warnings.append("no_symbols_detected")

    condition, condition_matched = _extract_condition(cleaned)
    if not condition_matched:
        warnings.append("condition_metric_unspecified")

    channel = _extract_delivery_channel(cleaned)
    if channel is None:
        warnings.append("delivery_channel_unspecified")

    score = 0.20
    if schedule_matched:
        score += 0.30
    if symbols:
        score += 0.25
    if condition_matched:
        score += 0.15
    if channel is not None:
        score += 0.10
    confidence = round(min(1.0, score), 4)

    sym_label = ",".join(symbols[:3]) if symbols else "未指定标的"
    title = f"[{condition['metric']}] {sym_label}"
    plan = AutomationDraftPlan(
        raw_prompt=cleaned,
        title=title,
        schedule_cron=cron,
        schedule_spec=schedule_spec,
        symbols=symbols,
        condition=condition,
        delivery_channel=channel,
        confidence=confidence,
        warnings=warnings,
        requires_human_confirmation=True,
        auto_armed=False,
    )
    log.debug(
        "nl_automation_draft_parsed",
        cron=cron,
        symbol_count=len(symbols),
        channel=channel,
        confidence=confidence,
    )
    return plan


# ---------------------------------------------------------------------------
# 2. Multi-Document Metric Comparison Matrix Binder
# ---------------------------------------------------------------------------

_NUMBER_UNIT_RE = re.compile(
    r"(-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|亿元|万元|元|倍|x|X|USD|CNY|RMB|HKD|bps|bp)?"
)


def _to_numeric(val: Any) -> float | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    if isinstance(val, str):
        m = _NUMBER_UNIT_RE.search(val.strip())
        if m:
            try:
                fval = float(m.group(1).replace(",", ""))
                return fval if math.isfinite(fval) else None
            except ValueError:
                return None
    return None


def _extract_metric_from_pages(
    doc_id: str,
    pages: Sequence[Mapping[str, Any]],
    metric_name: str,
    aliases: Sequence[str],
) -> dict[str, Any] | None:
    labels = [metric_name, *aliases]
    sorted_labels = sorted(
        {lbl.strip() for lbl in labels if str(lbl).strip()}, key=len, reverse=True
    )
    if not sorted_labels:
        return None
    label_pattern = "|".join(re.escape(lbl) for lbl in sorted_labels)
    pattern = re.compile(
        rf"(?:{label_pattern})\s*[:：=]?\s*"
        r"(-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|亿元|万元|元|倍|x|X|USD|CNY|RMB|HKD|bps|bp)?",
        re.IGNORECASE,
    )

    for page in pages:
        page_num = int(page.get("page_number") or 0)
        text = str(page.get("text") or "")
        if page_num < 1 or not text:
            continue
        match = pattern.search(text)
        if not match:
            continue
        raw_num = match.group(1)
        unit = match.group(2) or ""
        start = max(0, match.start() - 24)
        end = min(len(text), match.end() + 24)
        excerpt = re.sub(r"\s+", " ", text[start:end].strip())
        numeric_val = float(raw_num.replace(",", ""))
        display_val = f"{raw_num}{unit}" if unit else raw_num
        return {
            "doc_id": doc_id,
            "value": display_val,
            "numeric_value": numeric_val,
            "unit": unit or None,
            "status": "found",
            "citation": {
                "doc_id": doc_id,
                "page_number": page_num,
                "excerpt": excerpt,
            },
        }
    return None


def build_multidoc_comparison_matrix(
    documents: Sequence[Mapping[str, Any]],
    metrics: Sequence[str | Mapping[str, Any]],
) -> dict[str, Any]:
    """Align metric rows across multiple filings/PDFs with exact `(doc_id, page_number, excerpt)` citations."""
    doc_headers: list[dict[str, Any]] = []
    normalized_docs: list[dict[str, Any]] = []
    seen_doc_ids: set[str] = set()

    for idx, doc in enumerate(documents):
        doc_id = str(doc.get("doc_id") or "").strip()
        if not doc_id:
            raise ValueError(f"document at index {idx} missing doc_id")
        if doc_id in seen_doc_ids:
            raise ValueError(f"duplicate doc_id: {doc_id!r}")
        seen_doc_ids.add(doc_id)
        title = str(doc.get("title") or doc_id).strip()
        as_of = str(doc.get("as_of_date") or "").strip() or None
        pages = list(doc.get("pages") or [])
        extracted = dict(doc.get("extracted_metrics") or {})
        doc_headers.append({"doc_id": doc_id, "title": title, "as_of_date": as_of})
        normalized_docs.append(
            {
                "doc_id": doc_id,
                "title": title,
                "as_of_date": as_of,
                "pages": pages,
                "extracted_metrics": extracted,
            }
        )

    metric_specs: list[tuple[str, str, tuple[str, ...]]] = []
    for raw_m in metrics:
        if isinstance(raw_m, Mapping):
            name = str(raw_m.get("name") or raw_m.get("metric") or "").strip()
            if not name:
                raise ValueError("metric spec missing name")
            label = str(raw_m.get("label") or name).strip()
            aliases = tuple(str(a).strip() for a in (raw_m.get("aliases") or ()) if str(a).strip())
            metric_specs.append((name, label, aliases))
        else:
            name = str(raw_m or "").strip()
            if not name:
                raise ValueError("metric name must be non-empty")
            metric_specs.append((name, name, ()))

    rows: list[dict[str, Any]] = []
    total_cells = 0
    populated_cells = 0
    cited_cells = 0

    for metric_name, label, aliases in metric_specs:
        cells_list: list[dict[str, Any]] = []
        cells_by_doc: dict[str, dict[str, Any]] = {}
        numeric_values: list[float] = []
        units_seen: set[str] = set()

        for doc in normalized_docs:
            total_cells += 1
            doc_id = doc["doc_id"]
            pre_extracted = doc["extracted_metrics"].get(metric_name)
            cell: dict[str, Any] | None = None

            if isinstance(pre_extracted, Mapping) and pre_extracted.get("value") is not None:
                page_num = int(pre_extracted.get("page_number") or 0)
                excerpt = str(pre_extracted.get("excerpt") or "").strip()
                if page_num < 1 or not excerpt:
                    # Attempt to recover missing citation provenance from document pages.
                    recovered = _extract_metric_from_pages(
                        doc_id, doc["pages"], metric_name, aliases
                    )
                    if recovered is not None:
                        page_num = (
                            page_num if page_num >= 1 else recovered["citation"]["page_number"]
                        )
                        excerpt = excerpt or recovered["citation"]["excerpt"]
                if page_num < 1 or not excerpt:
                    raise ValueError(
                        f"extracted metric {metric_name!r} in doc {doc_id!r} missing valid "
                        "(page_number, excerpt) provenance"
                    )
                val = pre_extracted["value"]
                num_val = _to_numeric(val)
                unit = pre_extracted.get("unit")
                cell = {
                    "doc_id": doc_id,
                    "value": val,
                    "numeric_value": num_val,
                    "unit": str(unit) if unit is not None else None,
                    "status": "found",
                    "citation": {
                        "doc_id": doc_id,
                        "page_number": page_num,
                        "excerpt": excerpt,
                    },
                }
            else:
                cell = _extract_metric_from_pages(doc_id, doc["pages"], metric_name, aliases)

            if cell is None:
                cell = {
                    "doc_id": doc_id,
                    "value": None,
                    "numeric_value": None,
                    "unit": None,
                    "status": "missing",
                    "citation": None,
                }
            else:
                populated_cells += 1
                cit = cell["citation"]
                if (
                    cit
                    and cit.get("doc_id")
                    and int(cit.get("page_number", 0)) >= 1
                    and cit.get("excerpt")
                ):
                    cited_cells += 1
                if cell["numeric_value"] is not None:
                    numeric_values.append(float(cell["numeric_value"]))
                    units_seen.add(str(cell["unit"] or ""))

            cells_list.append(cell)
            cells_by_doc[doc_id] = cell

        spread: dict[str, Any] | None = None
        if len(numeric_values) >= 2 and len(units_seen) <= 1:
            min_v = min(numeric_values)
            max_v = max(numeric_values)
            spread = {
                "min": round(min_v, 6),
                "max": round(max_v, 6),
                "delta": round(max_v - min_v, 6),
                "unit": next(iter(units_seen)) or None,
            }

        doc_count = len(normalized_docs)
        found_count = sum(1 for c in cells_list if c["status"] == "found")
        rows.append(
            {
                "metric": metric_name,
                "label": label,
                "coverage_ratio": round(found_count / doc_count, 6) if doc_count > 0 else 0.0,
                "numeric_spread": spread,
                "cells": cells_list,
                "cells_by_doc": cells_by_doc,
            }
        )

    citation_coverage = (cited_cells / populated_cells) if populated_cells > 0 else 1.0
    log.debug(
        "multidoc_matrix_built",
        document_count=len(doc_headers),
        metric_count=len(rows),
        populated_cells=populated_cells,
    )
    return {
        "documents": doc_headers,
        "metrics": [m[0] for m in metric_specs],
        "rows": rows,
        "summary": {
            "document_count": len(doc_headers),
            "metric_count": len(rows),
            "total_cells": total_cells,
            "populated_cells": populated_cells,
            "missing_cells": total_cells - populated_cells,
            "citation_coverage_ratio": round(citation_coverage, 6),
        },
    }


# ---------------------------------------------------------------------------
# 3. Research Memory Recall & Assumption-Drift / Falsification Alerts
# ---------------------------------------------------------------------------

_EN_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,31}", re.IGNORECASE)
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")

_FALSIFICATION_CUES: tuple[str, ...] = (
    "证伪",
    "下修",
    "跌破",
    "恶化",
    "不及预期",
    "失速",
    "违约",
    "崩塌",
    "falsif",
    "refut",
    "downgrade",
    "miss",
    "breach",
    "deteriorat",
)


def _tokenize_bilingual(text: str) -> set[str]:
    """Extract lowercase ASCII tokens and CJK 2-grams for dependency-free lexical matching."""
    raw = str(text or "").strip().lower()
    if not raw:
        return set()
    tokens: set[str] = set(_EN_TOKEN_RE.findall(raw))
    for run in _CJK_RUN_RE.findall(raw):
        tokens.add(run)
        for i in range(len(run) - 1):
            tokens.add(run[i : i + 2])
    return tokens


def _evaluate_numeric_rule(actual: float, operator: str, threshold: float) -> bool:
    if operator == ">":
        return actual > threshold
    if operator == ">=":
        return actual >= threshold
    if operator == "<":
        return actual < threshold
    if operator == "<=":
        return actual <= threshold
    if operator == "==":
        return math.isclose(actual, threshold, rel_tol=1e-9, abs_tol=1e-9)
    if operator == "!=":
        return not math.isclose(actual, threshold, rel_tol=1e-9, abs_tol=1e-9)
    return False


def _recency_boost(card: Mapping[str, Any]) -> float:
    raw_ts = card.get("updated_at") or card.get("created_at")
    if not raw_ts:
        return 0.0
    try:
        text = str(raw_ts).strip()[:10]
        parsed = date.fromisoformat(text)
        age_days = max(0, (datetime.now().date() - parsed).days)
        return round(0.15 / (1.0 + age_days / 180.0), 6)
    except ValueError:
        return 0.0


def _detect_card_alerts(
    card_id: str,
    card: Mapping[str, Any],
    query_lower: str,
    query_tokens: set[str],
    current_facts: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    status = str(card.get("status") or "open").strip().lower()
    if status == "refuted":
        alerts.append(
            {
                "card_id": card_id,
                "kind": "card_refuted",
                "severity": "high",
                "reason": "Historical memory card is already marked refuted.",
                "expected": None,
                "actual": status,
            }
        )
    elif status == "overdue":
        alerts.append(
            {
                "card_id": card_id,
                "kind": "milestone_overdue",
                "severity": "medium",
                "reason": "Memory card verification milestone is overdue.",
                "expected": "verified_on_time",
                "actual": status,
            }
        )

    facts = current_facts or {}
    # Structured assumptions: must hold; violation => assumption_drift.
    for raw_assump in card.get("assumptions") or ():
        if not isinstance(raw_assump, Mapping):
            continue
        metric = str(raw_assump.get("metric") or "").strip()
        op = str(raw_assump.get("operator") or "").strip()
        thr = raw_assump.get("threshold")
        if not metric or not op or thr is None or metric not in facts:
            continue
        actual_num = _to_numeric(facts[metric])
        thr_num = _to_numeric(thr)
        if actual_num is None or thr_num is None:
            continue
        if not _evaluate_numeric_rule(actual_num, op, thr_num):
            alerts.append(
                {
                    "card_id": card_id,
                    "kind": "assumption_drift",
                    "severity": "high",
                    "reason": (
                        f"Assumption violated for {metric}: expected {op} {thr_num}, "
                        f"observed {actual_num}."
                    ),
                    "expected": f"{metric} {op} {thr_num}",
                    "actual": actual_num,
                }
            )

    # Structured or textual falsification triggers: firing => falsification_alert.
    has_cue = any(cue in query_lower for cue in _FALSIFICATION_CUES)
    for raw_trig in card.get("falsification_triggers") or ():
        if isinstance(raw_trig, Mapping):
            metric = str(raw_trig.get("metric") or "").strip()
            op = str(raw_trig.get("operator") or "").strip()
            thr = raw_trig.get("threshold")
            if metric and op and thr is not None and metric in facts:
                actual_num = _to_numeric(facts[metric])
                thr_num = _to_numeric(thr)
                if (
                    actual_num is not None
                    and thr_num is not None
                    and _evaluate_numeric_rule(actual_num, op, thr_num)
                ):
                    alerts.append(
                        {
                            "card_id": card_id,
                            "kind": "falsification_triggered",
                            "severity": "high",
                            "reason": (
                                f"Falsification trigger hit for {metric}: condition "
                                f"{op} {thr_num} matched by {actual_num}."
                            ),
                            "expected": f"not ({metric} {op} {thr_num})",
                            "actual": actual_num,
                        }
                    )
        elif isinstance(raw_trig, str) and raw_trig.strip():
            trig_tokens = _tokenize_bilingual(raw_trig)
            overlap = query_tokens & trig_tokens
            if overlap and (has_cue or len(overlap) >= 2):
                alerts.append(
                    {
                        "card_id": card_id,
                        "kind": "potential_falsification_signal",
                        "severity": "medium",
                        "reason": f"Query overlaps falsification trigger: {raw_trig.strip()}",
                        "expected": raw_trig.strip(),
                        "actual": sorted(overlap)[:5],
                    }
                )

    return alerts


def recall_research_memory(
    symbol: str | None,
    query: str,
    memory_cards: Sequence[Mapping[str, Any]],
    *,
    limit: int = 5,
    current_facts: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Score and recall relevant historical research memory cards and flag drift/falsification."""
    cap = max(1, int(limit))
    norm_symbol = str(symbol or "").strip().upper()
    query_text = str(query or "").strip()
    query_lower = query_text.lower()
    query_tokens = _tokenize_bilingual(query_text)

    scored: list[dict[str, Any]] = []
    for idx, card in enumerate(memory_cards):
        card_id = str(card.get("card_id") or card.get("id") or f"card-{idx + 1}")
        raw_symbols: list[str] = []
        if card.get("symbol"):
            raw_symbols.append(str(card["symbol"]).strip().upper())
        for extra_sym in card.get("symbols") or ():
            s = str(extra_sym).strip().upper()
            if s:
                raw_symbols.append(s)
        card_symbols = set(raw_symbols)

        title = str(card.get("title") or "").strip()
        thesis = str(card.get("thesis") or card.get("content") or card.get("summary") or "").strip()
        tags = [str(t).strip() for t in (card.get("tags") or ()) if str(t).strip()]
        assumptions_text = " ".join(
            str(a.get("label") or a.get("metric") or "") if isinstance(a, Mapping) else str(a)
            for a in (card.get("assumptions") or ())
        )
        triggers_text = " ".join(
            str(t.get("label") or t.get("metric") or "") if isinstance(t, Mapping) else str(t)
            for t in (card.get("falsification_triggers") or ())
        )

        corpus = " ".join([title, thesis, " ".join(tags), assumptions_text, triggers_text])
        card_tokens = _tokenize_bilingual(corpus)
        matched_terms = sorted(query_tokens & card_tokens)

        score = 0.0
        symbol_match = False
        if norm_symbol:
            if norm_symbol in card_symbols:
                score += 3.0
                symbol_match = True
            elif not card_symbols:
                # Theme-level or macro card without pinned symbol.
                score += 0.5
            else:
                # Card pinned to a different symbol.
                score -= 0.5

        if query_tokens:
            overlap_ratio = len(matched_terms) / len(query_tokens)
            score += 4.0 * overlap_ratio + min(1.5, 0.25 * len(matched_terms))

        alerts = _detect_card_alerts(card_id, card, query_lower, query_tokens, current_facts)
        if alerts:
            # Surface cards with active assumption drift or falsification alerts.
            score += 1.0

        score += _recency_boost(card)

        if score <= 0.0 and not symbol_match and not matched_terms and not alerts:
            continue

        scored.append(
            {
                "card_id": card_id,
                "symbol": next(iter(raw_symbols), None),
                "symbols": sorted(card_symbols),
                "title": title,
                "stance": str(card.get("stance") or "neutral").strip().lower(),
                "status": str(card.get("status") or "open").strip().lower(),
                "score": round(score, 6),
                "symbol_match": symbol_match,
                "matched_terms": matched_terms[:12],
                "alerts": alerts,
                "card": dict(card),
            }
        )

    scored.sort(key=lambda item: (-float(item["score"]), str(item["card_id"])))
    recalled = scored[:cap]
    consolidated_alerts: list[dict[str, Any]] = []
    for item in recalled:
        consolidated_alerts.extend(item["alerts"])

    log.debug(
        "research_memory_recalled",
        symbol=norm_symbol,
        candidates=len(memory_cards),
        returned=len(recalled),
        alert_count=len(consolidated_alerts),
    )
    return {
        "symbol": norm_symbol or None,
        "query": query_text,
        "total_candidates": len(memory_cards),
        "returned_count": len(recalled),
        "recalled_cards": recalled,
        "drift_alerts": consolidated_alerts,
    }


__all__ = [
    "AutomationDraftPlan",
    "build_multidoc_comparison_matrix",
    "parse_nl_automation_draft",
    "recall_research_memory",
]
