"""Stage B deterministic intake dissection, L0 crosscheck, version Diff & conflict engine.

100% offline & deterministic (zero LLM dependency):
1. Entity / symbol / date / theme extraction.
2. Industry-trend vs company-multiplier separation (`fragile_multipliers`).
3. L0 financial / PIT crosscheck (>1.35x / <0.70x mismatch detection).
4. Hard forensic clause detection (36个月不注入 / 老股套现 / 关联采购 / 不并表 / 清仓分红 / 质押小贷).
5. Dated milestone & event window extraction.
6. Cross-version Diff fake-undervaluation detection (price drop >= 20% with revenue revision < 5%).
7. Cross-source stance conflict detection against existing open claims.
"""

from __future__ import annotations

import calendar
import re
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from .intake_parser import ParsedDocument
from .models import normalize_logic_symbol
from .pit_bridge import LogicPitBridge
from .storage import LogicStore

log = get_logger(__name__)

# ---------- Pattern Definitions ----------

_SYMBOL_EXPLICIT_RE = re.compile(
    r"(?<![0-9A-Za-z])(\d{6}\.(?:SH|SZ|BJ)|0*\d{4,5}\.HK|[A-Z]{2,6}\.US)(?![0-9A-Za-z])",
    re.IGNORECASE,
)
_BARE_A_SHARE_RE = re.compile(r"(?<!\d)((?:00|30|60|68)\d{4})(?!\d)")

_ISO_DATE_RE = re.compile(r"(20[2-3]\d)[-/.年](\d{1,2})[-/.月](\d{1,2})日?")
_COMPACT_DATE_RE = re.compile(r"(?<!\d)(20[2-3]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")
_SHORT_6_DATE_RE = re.compile(r"(?<!\d)(2[4-9])(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")

_INDUSTRY_KEYWORDS = (
    "行业",
    "趋势",
    "宏观",
    "论文",
    "供需",
    "渗透率",
    "周期",
    "Agentic",
    "AI",
    "算力",
    "景气",
    "国产替代",
    "产能",
    "模组厂",
    "合约价",
    "出货量",
    "大模型",
    "具身智能",
    "人形机器人",
    "HBM",
    "DRAM",
    "NAND",
    "商业航天",
)

_COMPANY_CHAIN_KEYWORDS = (
    "预计",
    "测算",
    "拍",
    "目标市值",
    "对标",
    "PS",
    "PE",
    "意向订单",
    "拟增资",
    "拟并表",
    "假设",
    "弹性",
    "空间",
    "持股",
    "股权",
    "并表",
    "市值",
    "估值",
    "低估",
)

_MULTIPLIER_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "unverified_orders",
        "未验证订单/拍脑袋营收假设",
        re.compile(
            r"(?:无意向订单|尚无订单|预计.{0,12}(?:营收|收入|订单)|测算.{0,12}(?:营收|收入)|拍.{0,8}亿)"
        ),
    ),
    (
        "unsettled_equity",
        "未落地股权比例/待增资并表假设",
        re.compile(r"(?:拟增资|第三次增资|拟并表|尚未并表|不并表|未并表|持股\s*\d+(?:\.\d+)?%)"),
    ),
    (
        "aggressive_valuation_anchor",
        "高倍数对标/PS连乘目标市值",
        re.compile(r"(?:对标.{0,16}|\d+(?:\.\d+)?\s*[xX倍]\s*P[SE]|目标市值|PS\s*不到)"),
    ),
    (
        "conditional_ramp",
        "送样/爬坡/尚未量产条件依赖",
        re.compile(r"(?:送样|验证阶段|尚未量产|爬坡|待落地|意向合作)"),
    ),
    (
        "extrapolated_assumptions",
        "远期线性外推假设",
        re.compile(r"(?:假设|保守估计|乐观估计|中性预计|弹性测算)"),
    ),
)

HARD_CLAUSE_PATTERNS: tuple[tuple[str, str, str, re.Pattern[str]], ...] = (
    (
        "no_injection_36m",
        "36个月不注入硬条款",
        "存在明确的36个月内不注入资产/不重组约束，构成重大资产注入预期拦截项。",
        re.compile(
            r"(?:36\s*个月.{0,10}不注入|不注入.{0,10}资产|承诺.{0,10}不注入|未来\s*3\s*年.{0,8}不注入)"
        ),
    ),
    (
        "old_share_cashout",
        "老股套现/关联方受让老股风险",
        "涉及老股转让套现、关联方受让老股或控股股东高位减持，须核查利益输送与资金去向。",
        re.compile(
            r"(?:老股套现|关联方受让老股|受让老股|转让老股|大股东.{0,8}减持|高管.{0,8}减持)"
        ),
    ),
    (
        "related_party_procurement",
        "关联采购/利益输送风险",
        "存在大额关联采购或非公允关联交易线索，须核验商业实质与独立性。",
        re.compile(r"(?:关联采购|大额关联交易|关联方采购|关联交易占比|利益输送)"),
    ),
    (
        "non_consolidation",
        "不并表/表外体外循环风险",
        "核心新业务未并表或处于体外持股，上市公司财报无法直接兑现利润。",
        re.compile(r"(?:不并表|无法并表|未并表|暂不并表|体外运营|表外)"),
    ),
    (
        "cash_dividend_drain",
        "清仓式分红/抽血分红风险",
        "存在高比例/清仓式分红抽离现金流特征，警惕主业失血或大股东套现。",
        re.compile(r"(?:清仓分红|清仓式分红|突击分红|大额分红抽血)"),
    ),
    (
        "pledge_microfinance",
        "高息质押/质押给小贷机构风险",
        "大股东股权质押给小贷公司或高息非银机构，显示极高流动性压力与强平风险。",
        re.compile(r"(?:质押给?小贷|小贷公司质押|高息质押|高比例质押|股权质押.{0,8}违约)"),
    ),
)

_THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "semi-memory": ("存储", "HBM", "DRAM", "NAND", "模组厂", "闪存", "内存", "SSD", "晶圆"),
    "humanoid-robot": (
        "人形机器人",
        "具身智能",
        "灵巧手",
        "丝杠",
        "减速器",
        "Optimus",
        "执行器",
        "机器人",
    ),
    "gold": ("黄金", "金价", "央行购金", "实际利率"),
    "dollar": ("美元流动性", "TGA", "RRP", "美联储", "缩表"),
    "ai-economy": ("Agentic", "算力", "大模型", "Token", "AI芯片", "GPU", "推理芯片", "智算"),
}

_BULLISH_WORDS = (
    "牛股",
    "强烈推荐",
    "重点推荐",
    "买入",
    "增持",
    "看多",
    "核心标的",
    "首推",
    "反转",
    "超预期",
    "空间大",
    "弹性大",
    "大机会",
    "重估",
    "主升",
    "翻倍",
    "极具性价比",
)
_BEARISH_WORDS = (
    "减持",
    "证伪",
    "排除",
    "无空间",
    "顶部确认",
    "看空",
    "警惕",
    "回避",
    "高估",
    "泡沫",
    "清空",
    "风险极大",
    "不注入",
    "假低估",
    "不推荐",
    "下调评级",
    "卖出",
    "出清",
    "承压",
    "不及预期",
)

_UNDERVALUATION_RHETORIC_RE = re.compile(
    r"(?:低估|PS\s*不到|左侧|跌出性价比|估值回落|性价比凸显|便宜|估值底|跌无可跌)"
)

_PRICE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:现价|当前股价|股价|收盘价|最新价|价格)[:：为约\s]*([0-9]+(?:\.[0-9]+)?)\s*元?"),
    re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*元\s*/\s*股"),
)

_FORWARD_REV_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:202[6-9]|2[6-9]\s*年|明年|远期|预计|测算)[^。\n；;]{0,28}?(?:收入|营收|营业收入)[^。\n；;]{0,14}?([0-9]+(?:\.[0-9]+)?)\s*(亿|万)"
    ),
    re.compile(
        r"(?:202[6-9]|2[6-9]\s*年|明年|远期|预计|测算)[^。\n；;]{0,24}?([0-9]+(?:\.[0-9]+)?)\s*(亿|万)\s*(?:元)?\s*(?:左右|以上|的)?\s*(?:收入|营收|营业收入)"
    ),
)

_HIST_REV_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(202[0-6]年?|2[0-6]年|2[5-6]H1|2[5-6]Q[1-4]|去年|上年)[^。\n；;]{0,28}?(?:实现|完成|录得|达到|约|为)?[^。\n；;]{0,12}?([0-9]+(?:\.[0-9]+)?)\s*(亿|万)\s*(?:元)?\s*(?:的)?\s*(?:收入|营收|营业收入)"
    ),
    re.compile(
        r"(202[0-6]年?|2[0-6]年|2[5-6]H1|2[5-6]Q[1-4]|去年|上年)[^。\n；;]{0,24}?(?:收入|营收|营业收入)[^。\n；;]{0,12}?([0-9]+(?:\.[0-9]+)?)\s*(亿|万)"
    ),
)

_PS_RE = re.compile(
    r"([0-9]+(?:\.[0-9]+)?)\s*[xX倍]\s*PS|PS\s*(?:不到|约|为)?\s*([0-9]+(?:\.[0-9]+)?)\s*[xX倍]?"
)
_EQUITY_PCT_RE = re.compile(r"(?:持股|股权比例|占股)\s*(?:约|为)?\s*([0-9]+(?:\.[0-9]+)?)\s*%")

_MILESTONE_CONTEXT_RE = re.compile(
    r"(?:增资|并表|订单|量产|交付|送样|抛售|解禁|入通|发布|财报|签约|落地|投产|窗口|验证|定型|批产|中报|年报|存货|注入|股权)"
)
_MONTH_RANGE_RE = re.compile(r"(?:(20[2-3]\d)年?)?\s*(\d{1,2})\s*[-~至到–—]\s*(\d{1,2})\s*月")
_YEAR_MONTH_RE = re.compile(r"(20[2-3]\d)\s*年\s*(\d{1,2})\s*月(?:(\d{1,2})\s*日)?")
_BARE_MONTH_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月(?:份|底|中旬|下旬|上旬)?")
_HALF_QUARTER_RE = re.compile(r"(?:20)?(2[5-9])\s*(H[12]|Q[1-4])", re.IGNORECASE)


def _last_day_of_month(year: int, month: int) -> str:
    month = max(1, min(12, month))
    day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-{day:02d}"


def _to_yi(value: float, unit: str) -> float:
    return value if unit == "亿" else value / 10000.0


def _split_tagged_segments(doc: ParsedDocument) -> list[tuple[str, str]]:
    """Split document pages into `(page_label, sentence)` tuples preserving slide/page provenance."""
    segments: list[tuple[str, str]] = []
    pages = doc.pages or [{"label": "Text", "text": doc.text}]
    for p in pages:
        label = str(p.get("label") or f"Page {p.get('page', 1)}")
        raw = str(p.get("text") or "")
        for block in raw.splitlines():
            line = block.strip()
            if not line:
                continue
            for part in re.split(r"[。！？；;]", line):
                s = part.strip()
                if len(s) >= 4:
                    segments.append((label, s))
    return segments


def _extract_doc_date(
    explicit_date: str | None,
    filename: str,
    title: str,
    head_text: str,
) -> str:
    if explicit_date:
        return explicit_date[:10]
    for source in (filename, title, head_text[:1200]):
        if not source:
            continue
        m = _ISO_DATE_RE.search(source)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        m = _COMPACT_DATE_RE.search(source)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        m = _SHORT_6_DATE_RE.search(source)
        if m:
            return f"20{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _extract_symbols_and_names(
    text: str,
    filename: str,
    title: str,
    company_dict: dict[str, str],
) -> tuple[list[str], dict[str, str]]:
    """Return ordered extracted symbols and `{symbol: name}` map."""
    found_order: list[str] = []
    sym_to_name: dict[str, str] = {}
    rev_dict: dict[str, str] = {}
    for cname, csym in company_dict.items():
        rev_dict.setdefault(csym, cname)

    def _add(sym: str, name: str | None = None) -> None:
        if sym not in found_order:
            found_order.append(sym)
        if name:
            sym_to_name[sym] = name
        elif sym in rev_dict and sym not in sym_to_name:
            sym_to_name[sym] = rev_dict[sym]

    scan_head = f"{filename}\n{title}\n{text[:2500]}"
    for m in _SYMBOL_EXPLICIT_RE.finditer(scan_head):
        try:
            _add(normalize_logic_symbol(m.group(1)))
        except ValueError:
            continue
    for m in _BARE_A_SHARE_RE.finditer(scan_head):
        code = m.group(1)
        # Skip 6-digit dates like 260520 (never starts with 00/30/60/68 anyway)
        try:
            _add(normalize_logic_symbol(code))
        except ValueError:
            continue

    # Name dictionary matching (longer names first to avoid partial collisions)
    # Prioritize filename + title first, then body head
    sorted_names = sorted(company_dict.keys(), key=len, reverse=True)
    for zone in (f"{filename} {title}", text[:3000]):
        if not zone.strip():
            continue
        for cname in sorted_names:
            if len(cname) >= 2 and cname in zone:
                _add(company_dict[cname], cname)
                if len(found_order) >= 12:
                    break

    return found_order, sym_to_name


def _infer_theme_slug(
    explicit_theme: str | None,
    title: str,
    text: str,
    available_slugs: set[str],
) -> str | None:
    if explicit_theme and explicit_theme in available_slugs:
        return explicit_theme
    haystack = f"{title}\n{text[:3000]}"
    best_slug: str | None = None
    best_hits = 0
    for slug, keywords in _THEME_KEYWORDS.items():
        if slug not in available_slugs:
            continue
        hits = sum(1 for kw in keywords if kw.lower() in haystack.lower())
        if hits > best_hits:
            best_hits = hits
            best_slug = slug
    return best_slug if best_hits > 0 else explicit_theme


def _score_stance(text: str) -> tuple[str, int, int]:
    bull = sum(text.count(w) for w in _BULLISH_WORDS)
    bear = sum(text.count(w) for w in _BEARISH_WORDS)
    if bull > bear and bull >= 1:
        return "bullish", bull, bear
    if bear > bull and bear >= 1:
        return "bearish", bull, bear
    return "neutral", bull, bear


def _extract_metrics_snapshot(text: str, doc_year: int) -> dict[str, Any]:
    snap: dict[str, Any] = {}
    for pat in _PRICE_PATTERNS:
        m = pat.search(text)
        if m:
            try:
                px = float(m.group(1))
                if 0.1 <= px <= 50000:
                    snap["price"] = round(px, 2)
                    break
            except ValueError:
                pass

    for pat in _FORWARD_REV_PATTERNS:
        m = pat.search(text)
        if m:
            try:
                val = _to_yi(float(m.group(1)), m.group(2))
                if val > 0:
                    snap["target_rev_yi"] = round(val, 4)
                    year_m = re.search(r"(202[6-9]|2[6-9])", m.group(0))
                    if year_m:
                        yr = year_m.group(1)
                        snap["target_rev_year"] = int(yr) if len(yr) == 4 else 2000 + int(yr)
                    else:
                        snap["target_rev_year"] = doc_year + 1
                    break
            except ValueError:
                pass

    m_ps = _PS_RE.search(text)
    if m_ps:
        raw_ps = m_ps.group(1) or m_ps.group(2)
        if raw_ps:
            try:
                snap["ps_multiple"] = round(float(raw_ps), 2)
            except ValueError:
                pass

    m_eq = _EQUITY_PCT_RE.search(text)
    if m_eq:
        try:
            pct = float(m_eq.group(1))
            if 0 < pct <= 100:
                snap["equity_pct"] = round(pct, 2)
        except ValueError:
            pass

    return snap


def _extract_historical_revenue_claims(text: str, doc_year: int) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    seen: set[tuple[str, float]] = set()
    for pat in _HIST_REV_PATTERNS:
        for m in pat.finditer(text):
            period_raw = m.group(1).strip()
            try:
                num = float(m.group(2))
                unit = m.group(3)
            except (ValueError, IndexError):
                continue
            val_yi = round(_to_yi(num, unit), 4)
            if val_yi <= 0:
                continue
            if period_raw in {"去年", "上年"}:
                period_key = str(doc_year - 1)
            elif re.fullmatch(r"2\d年", period_raw):
                period_key = f"20{period_raw[:2]}"
            elif re.fullmatch(r"20\d{2}年?", period_raw):
                period_key = period_raw[:4]
            else:
                period_key = period_raw.upper()
            sig = (period_key, round(val_yi, 3))
            if sig in seen:
                continue
            seen.add(sig)
            claims.append(
                {
                    "period": period_key,
                    "raw_period": period_raw,
                    "doc_value_yi": val_yi,
                    "raw_unit": unit,
                    "raw_number": num,
                    "excerpt": m.group(0)[:120],
                }
            )
    return claims[:6]


def _match_l0_period(
    period_key: str,
    financial_periods: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if not financial_periods:
        return None
    # Exact annual match (e.g. '2025' -> '2025-12-31')
    if len(period_key) == 4 and period_key.isdigit():
        annual = financial_periods.get(f"{period_key}-12-31")
        if annual and annual.get("revenue_yi") is not None:
            return annual
        # Fallback: any period in that year with revenue
        same_year = [
            v
            for k, v in sorted(financial_periods.items(), reverse=True)
            if k.startswith(period_key) and v.get("revenue_yi") is not None
        ]
        if same_year:
            return same_year[0]
    # Half-year match (e.g. '26H1' -> '2026-06-30')
    m_half = re.fullmatch(r"(?:20)?(\d{2})H([12])", period_key, re.IGNORECASE)
    if m_half:
        yr = f"20{m_half.group(1)}"
        bdate = f"{yr}-06-30" if m_half.group(2) == "1" else f"{yr}-12-31"
        cand = financial_periods.get(bdate)
        if cand and cand.get("revenue_yi") is not None:
            return cand
    # Quarter match (e.g. '26Q3' -> '2026-09-30')
    m_q = re.fullmatch(r"(?:20)?(\d{2})Q([1-4])", period_key, re.IGNORECASE)
    if m_q:
        yr = f"20{m_q.group(1)}"
        q_end = {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}[m_q.group(2)]
        cand = financial_periods.get(f"{yr}-{q_end}")
        if cand and cand.get("revenue_yi") is not None:
            return cand
    # Latest annual or latest period with revenue
    annuals = [
        v
        for k, v in sorted(financial_periods.items(), reverse=True)
        if k.endswith("-12-31") and v.get("revenue_yi") is not None
    ]
    if annuals:
        return annuals[0]
    with_rev = [
        v
        for _, v in sorted(financial_periods.items(), reverse=True)
        if v.get("revenue_yi") is not None
    ]
    return with_rev[0] if with_rev else None


def detect_hard_clauses(text: str) -> list[dict[str, Any]]:
    """Deterministically scan text for Layer-2 forensic hard clauses."""
    found: list[dict[str, Any]] = []
    for code, title, description, pattern in HARD_CLAUSE_PATTERNS:
        m = pattern.search(text)
        if m:
            start = max(0, m.start() - 30)
            end = min(len(text), m.end() + 50)
            snippet = text[start:end].replace("\n", " ").strip()
            found.append(
                {
                    "code": code,
                    "title": title,
                    "label": title,
                    "description": description,
                    "matched_text": m.group(0),
                    "snippet": snippet,
                    "severity": "danger",
                }
            )
    return found


def _extract_milestones(
    segments: list[tuple[str, str]],
    doc_year: int,
) -> list[dict[str, Any]]:
    milestones: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for label, sentence in segments:
        if not _MILESTONE_CONTEXT_RE.search(sentence):
            continue
        deadline: str | None = None
        m_range = _MONTH_RANGE_RE.search(sentence)
        if m_range:
            yr = int(m_range.group(1)) if m_range.group(1) else doc_year
            end_m = int(m_range.group(3))
            if 1 <= end_m <= 12:
                deadline = _last_day_of_month(yr, end_m)
        if deadline is None:
            m_ym = _YEAR_MONTH_RE.search(sentence)
            if m_ym:
                yr, mo = int(m_ym.group(1)), int(m_ym.group(2))
                day = int(m_ym.group(3)) if m_ym.group(3) else None
                if 1 <= mo <= 12:
                    if day and 1 <= day <= 31:
                        deadline = f"{yr:04d}-{mo:02d}-{day:02d}"
                    else:
                        deadline = _last_day_of_month(yr, mo)
        if deadline is None:
            m_hq = _HALF_QUARTER_RE.search(sentence)
            if m_hq:
                yr = 2000 + int(m_hq.group(1))
                tag = m_hq.group(2).upper()
                suffix = {
                    "H1": "06-30",
                    "H2": "12-31",
                    "Q1": "03-31",
                    "Q2": "06-30",
                    "Q3": "09-30",
                    "Q4": "12-31",
                }[tag]
                deadline = f"{yr:04d}-{suffix}"
        if deadline is None:
            m_mo = _BARE_MONTH_RE.search(sentence)
            if m_mo:
                mo = int(m_mo.group(1))
                if 1 <= mo <= 12:
                    deadline = _last_day_of_month(doc_year, mo)

        if deadline:
            short_title = sentence[:72]
            key = (deadline, short_title[:20])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            is_supply_event = any(
                kw in sentence for kw in ("抛售", "存货", "入通", "解禁", "大会", "政策", "发布")
            )
            milestones.append(
                {
                    "deadline": deadline,
                    "title": short_title,
                    "body": f"[{label}] {sentence}",
                    "is_event_window": is_supply_event,
                    "page_label": label,
                }
            )
            if len(milestones) >= 12:
                break
    return milestones


def analyze_document_stage_b(
    doc: ParsedDocument,
    *,
    store: LogicStore,
    pit_bridge: LogicPitBridge,
    title: str | None = None,
    source_label: str = "",
    evidence_tier: str = "L2",
    doc_date: str | None = None,
    target_theme_slug: str | None = None,
    target_symbol: str | None = None,
) -> dict[str, Any]:
    """Run Stage B deterministic dissection, L0 crosscheck, Diff, and conflict detection."""
    eff_title = (title or doc.filename or "未命名投料").strip()
    eff_date = _extract_doc_date(doc_date, doc.filename, eff_title, doc.text)
    try:
        doc_year = int(eff_date[:4])
    except ValueError:
        doc_year = datetime.now(UTC).year

    company_dict = pit_bridge.lookup_company_dictionary()
    extracted_symbols, sym_to_name = _extract_symbols_and_names(
        doc.text, doc.filename, eff_title, company_dict
    )

    eff_symbol: str | None = None
    if target_symbol and target_symbol.strip():
        eff_symbol = normalize_logic_symbol(target_symbol)
        if eff_symbol not in extracted_symbols:
            extracted_symbols.insert(0, eff_symbol)
    elif extracted_symbols:
        eff_symbol = extracted_symbols[0]

    existing_themes = store.list_themes(include_archived=False)
    available_slugs = {t["slug"] for t in existing_themes}
    eff_theme = _infer_theme_slug(target_theme_slug, eff_title, doc.text, available_slugs)

    # 1. Separate Industry Logic vs Company Multiplier Chain
    segments = _split_tagged_segments(doc)
    industry_logic: list[dict[str, str]] = []
    company_chain: list[dict[str, str]] = []
    for label, sentence in segments:
        has_ind = any(kw.lower() in sentence.lower() for kw in _INDUSTRY_KEYWORDS)
        has_comp = any(kw in sentence for kw in _COMPANY_CHAIN_KEYWORDS)
        slide_tag = label.replace("Slide ", "") if label.startswith("Slide ") else label
        if has_comp and len(company_chain) < 16:
            company_chain.append({"location": label, "slide": slide_tag, "text": sentence[:240]})
        elif has_ind and len(industry_logic) < 12:
            industry_logic.append({"location": label, "slide": slide_tag, "text": sentence[:240]})

    fragile_multiplier_details: list[dict[str, Any]] = []
    for rule_id, rule_label, pattern in _MULTIPLIER_RULES:
        m = pattern.search(doc.text)
        if m:
            start = max(0, m.start() - 24)
            end = min(len(doc.text), m.end() + 40)
            fragile_multiplier_details.append(
                {
                    "id": rule_id,
                    "label": rule_label,
                    "matched": m.group(0),
                    "excerpt": doc.text[start:end].replace("\n", " ").strip(),
                }
            )
    fragile_multipliers = [
        f"{item['label']}（{item['matched']}）" for item in fragile_multiplier_details
    ]
    multiplier_risk_level = (
        "danger"
        if len(fragile_multipliers) >= 2
        else ("warn" if len(fragile_multipliers) == 1 else "ok")
    )
    separation = {
        "industry_logic": industry_logic,
        "company_chain": company_chain,
        "fragile_multipliers": fragile_multipliers,
        "fragile_multiplier_details": fragile_multiplier_details,
        "multiplier_count": len(fragile_multipliers),
        "multiplier_risk_level": multiplier_risk_level,
        "warning": (
            f"检测到 {len(fragile_multipliers)} 重未验证个股假设连乘，严禁将行业大逻辑等同于个股确定性兑现。"
            if len(fragile_multipliers) >= 2
            else ""
        ),
    }

    # 2. L0 Financial & PIT Crosscheck
    l0_crosscheck: list[dict[str, Any]] = []
    has_l0_mismatch = False
    hist_rev_claims = _extract_historical_revenue_claims(doc.text, doc_year)
    layer1: dict[str, Any] = {}
    if eff_symbol:
        layer1 = pit_bridge.get_layer1_forensic(eff_symbol)
        fin_periods = layer1.get("financial_periods") or {}
        if hist_rev_claims:
            if fin_periods:
                for claim in hist_rev_claims:
                    matched_l0 = _match_l0_period(claim["period"], fin_periods)
                    if matched_l0 and matched_l0.get("revenue_yi") is not None:
                        l0_val = float(matched_l0["revenue_yi"])
                        doc_val = float(claim["doc_value_yi"])
                        ratio = round(doc_val / l0_val, 2) if l0_val > 0 else None
                        if ratio is not None and (ratio > 1.35 or ratio < 0.70):
                            sev = "danger"
                            has_l0_mismatch = True
                            note = (
                                f"L0 财报显著偏差：文档声称 {claim['raw_period']} 营收 {doc_val:.2f} 亿，"
                                f"PIT 审计财报（{matched_l0['business_date']}）实际 {l0_val:.2f} 亿"
                                f"（比值 {ratio:.2f}x，超出 0.70x–1.35x 安全带）"
                            )
                        elif ratio is not None and (ratio > 1.15 or ratio < 0.85):
                            sev = "warn"
                            note = f"口径略有偏差：文档声称 {doc_val:.2f} 亿 vs L0 财报 {l0_val:.2f} 亿（比值 {ratio:.2f}x）"
                        else:
                            sev = "ok"
                            note = f"与 L0 审计财报基本一致（{doc_val:.2f} 亿 vs {l0_val:.2f} 亿）"
                        l0_crosscheck.append(
                            {
                                "field": f"revenue:{claim['period']}",
                                "period": matched_l0["business_date"],
                                "doc_value": f"{doc_val:.2f}亿",
                                "doc_value_yi": doc_val,
                                "l0_value": f"{l0_val:.2f}亿",
                                "l0_value_yi": l0_val,
                                "l0_source": matched_l0.get("source") or "pit_lake",
                                "ratio": ratio,
                                "severity": sev,
                                "mismatch": sev == "danger",
                                "note": note,
                            }
                        )
                    else:
                        l0_crosscheck.append(
                            {
                                "field": f"revenue:{claim['period']}",
                                "doc_value": f"{claim['doc_value_yi']:.2f}亿",
                                "l0_value": None,
                                "l0_source": "unavailable",
                                "ratio": None,
                                "severity": "warn",
                                "mismatch": False,
                                "status": "L0_UNVERIFIED",
                                "note": f"未在 PIT 湖找到 {eff_symbol} 对应会计期营收数据，标记为 L0_UNVERIFIED",
                            }
                        )
            else:
                l0_crosscheck.append(
                    {
                        "field": "l0_financials",
                        "doc_value": f"{hist_rev_claims[0]['doc_value_yi']:.2f}亿",
                        "l0_value": None,
                        "l0_source": "unavailable",
                        "ratio": None,
                        "severity": "warn",
                        "mismatch": False,
                        "status": "L0_UNVERIFIED",
                        "note": "WorkDisk PIT 湖或财报数据暂不可用，L0 财报撞库降级为 L0_UNVERIFIED",
                    }
                )
        for rf in layer1.get("red_flags") or []:
            l0_crosscheck.append(
                {
                    "field": f"pit_{rf['code']}",
                    "doc_value": "文档未充分提示",
                    "l0_value": rf["label"],
                    "l0_source": "pit_lake",
                    "ratio": None,
                    "severity": rf["severity"],
                    "mismatch": rf["severity"] == "danger",
                    "note": rf["detail"],
                }
            )

    # 3. Hard Clauses
    hard_clauses = detect_hard_clauses(doc.text)

    # 4. Dated Milestones
    milestones = _extract_milestones(segments, doc_year)

    # 5. Cross-Version Diff Fake-Undervaluation Detection
    metrics_snapshot = _extract_metrics_snapshot(doc.text, doc_year)
    version_diff: dict[str, Any] = {}
    if eff_symbol:
        prev = store.get_latest_intake_for_symbol(eff_symbol)
        if prev is not None:
            prev_meta = prev.get("parse_meta") or {}
            prev_snap = prev_meta.get("metrics_snapshot") or {}
            if not prev_snap:
                for p_item in prev.get("proposed_items") or []:
                    if isinstance(p_item, dict) and p_item.get("metrics_snapshot"):
                        prev_snap = p_item["metrics_snapshot"]
                        break
            prev_price = prev_snap.get("price")
            cur_price = metrics_snapshot.get("price")
            prev_rev = prev_snap.get("target_rev_yi")
            cur_rev = metrics_snapshot.get("target_rev_yi")

            price_chg_pct = (
                round((cur_price - prev_price) / prev_price * 100.0, 2)
                if (prev_price and cur_price and prev_price > 0)
                else None
            )
            rev_chg_pct = (
                round((cur_rev - prev_rev) / prev_rev * 100.0, 2)
                if (prev_rev and cur_rev and prev_rev > 0)
                else None
            )
            has_rhetoric = bool(_UNDERVALUATION_RHETORIC_RE.search(doc.text))
            # Trigger fake undervaluation when price fell >= 20% while forward revenue was NOT cut by >= 5%
            rev_not_cut = rev_chg_pct is None or rev_chg_pct > -5.0
            fake_underval = bool(
                price_chg_pct is not None and price_chg_pct <= -20.0 and rev_not_cut
            )
            diff_note = ""
            if fake_underval:
                rev_desc = (
                    f"{rev_chg_pct:+.1f}%（下修不足5%）"
                    if rev_chg_pct is not None
                    else "未见同步下修"
                )
                diff_note = (
                    f"假低估陷阱告警：股价较前版（{prev.get('doc_date') or prev['created_at'][:10]}）"
                    f"下跌 {price_chg_pct:.1f}%，但远期营收假设仅变动 {rev_desc}"
                    + ("，且正文出现低估/左侧话术" if has_rhetoric else "")
                    + "，严防分母未下修制造的假低估！"
                )
            elif price_chg_pct is not None:
                diff_note = f"较前版股价变动 {price_chg_pct:+.1f}%" + (
                    f"，远期营收假设变动 {rev_chg_pct:+.1f}%" if rev_chg_pct is not None else ""
                )
            version_diff = {
                "prev_batch_id": prev["id"],
                "prev_title": prev["title"],
                "prev_date": prev.get("doc_date") or prev["created_at"][:10],
                "current_date": eff_date,
                "prev_price": prev_price,
                "cur_price": cur_price,
                "current_price": cur_price,
                "price_chg_pct": price_chg_pct,
                "prev_rev_yi": prev_rev,
                "cur_rev_yi": cur_rev,
                "current_rev_yi": cur_rev,
                "rev_assumption_chg_pct": rev_chg_pct,
                "undervaluation_rhetoric": has_rhetoric,
                "fake_undervaluation_flag": fake_underval,
                "note": diff_note,
            }

    # 6. Cross-Source Stance Conflict Detection
    doc_stance, bull_cnt, bear_cnt = _score_stance(doc.text)
    detected_conflicts: list[dict[str, Any]] = []
    seen_conflict_ids: set[str] = set()

    # Check target symbol entity and all mentioned symbols in multi-stock docs
    symbol_stances: dict[str, str] = {}
    if eff_symbol:
        symbol_stances[eff_symbol] = doc_stance

    for sym in extracted_symbols:
        cname = sym_to_name.get(sym)
        if not cname:
            continue
        sym_sents = [s for _, s in segments if cname in s or sym in s]
        if sym_sents:
            st, _, _ = _score_stance(" ".join(sym_sents))
            if st != "neutral":
                symbol_stances[sym] = st

    for sym, st in symbol_stances.items():
        if st not in {"bullish", "bearish"}:
            continue
        ent = store.get_entity(sym)
        if ent is None:
            continue
        opposites = store.find_opposite_open_claims(
            target_kind="entity",
            target_id=ent["id"],
            stance=st,
            within_days=45,
        )
        for opp in opposites:
            if opp["id"] in seen_conflict_ids:
                continue
            seen_conflict_ids.add(opp["id"])
            detected_conflicts.append(
                {
                    "existing_claim_id": opp["id"],
                    "existing_title": opp["title"],
                    "existing_stance": opp["stance"],
                    "existing_source_label": opp["source_label"],
                    "existing_source_date": opp["source_date"],
                    "new_stance": st,
                    "incoming_stance": st,
                    "target_kind": "entity",
                    "target_id": ent["id"],
                    "target_symbol": sym,
                    "target_name": ent["name"],
                    "conflict_group_id": opp["conflict_group_id"],
                }
            )

    if eff_theme and doc_stance in {"bullish", "bearish"}:
        opposites = store.find_opposite_open_claims(
            target_kind="theme",
            target_id=eff_theme,
            stance=doc_stance,
            within_days=45,
        )
        for opp in opposites:
            if opp["id"] in seen_conflict_ids:
                continue
            seen_conflict_ids.add(opp["id"])
            detected_conflicts.append(
                {
                    "existing_claim_id": opp["id"],
                    "existing_title": opp["title"],
                    "existing_stance": opp["stance"],
                    "existing_source_label": opp["source_label"],
                    "existing_source_date": opp["source_date"],
                    "new_stance": doc_stance,
                    "incoming_stance": doc_stance,
                    "target_kind": "theme",
                    "target_id": eff_theme,
                    "conflict_group_id": opp["conflict_group_id"],
                }
            )

    # 7. Build Proposed Review Checklist Items
    proposed_items: list[dict[str, Any]] = []
    primary_target_kind = "entity" if eff_symbol else "theme"
    primary_target_id = eff_symbol or eff_theme

    # Main thesis claim for primary target
    summary_body = (
        "\n".join(
            [f"[{x['location']}] {x['text']}" for x in company_chain[:3]]
            or [f"[{x['location']}] {x['text']}" for x in industry_logic[:3]]
        )
        or doc.excerpt[:400]
    )
    proposed_items.append(
        {
            "id": f"pi_{uuid4().hex[:10]}",
            "checked": True,
            "item_type": "claim",
            "target_kind": primary_target_kind,
            "target_id": primary_target_id,
            "claim_kind": "thesis",
            "evidence_tier": evidence_tier,
            "stance": doc_stance,
            "title": f"{eff_title} · 核心观点",
            "body": summary_body[:2000],
            "verify_metric": (
                f"核心营收假设 {metrics_snapshot['target_rev_yi']} 亿"
                if metrics_snapshot.get("target_rev_yi")
                else ""
            ),
            "verify_deadline": None,
            "metrics_snapshot": metrics_snapshot,
            "conflict_claim_ids": [c["existing_claim_id"] for c in detected_conflicts[:5]],
            "severity": "medium",
        }
    )

    # Additional per-symbol stance claims if multi-stock doc (e.g. robotics reports mentioning 福赛/斯菱/恒立)
    for sym, st in symbol_stances.items():
        if sym == eff_symbol or st == "neutral":
            continue
        cname = sym_to_name.get(sym, sym)
        sym_sents = [s for _, s in segments if cname in s or sym in s][:3]
        proposed_items.append(
            {
                "id": f"pi_{uuid4().hex[:10]}",
                "checked": True,
                "item_type": "claim",
                "target_kind": "entity",
                "target_id": sym,
                "claim_kind": "thesis",
                "evidence_tier": evidence_tier,
                "stance": st,
                "title": f"{cname}（{sym}）· {'看多' if st == 'bullish' else '看空/警示'}观点",
                "body": "；".join(sym_sents)[:1200],
                "verify_metric": "",
                "verify_deadline": None,
                "metrics_snapshot": {},
                "conflict_claim_ids": [
                    c["existing_claim_id"]
                    for c in detected_conflicts
                    if c.get("target_symbol") == sym
                ],
                "severity": (
                    "high"
                    if any(c.get("target_symbol") == sym for c in detected_conflicts)
                    else "medium"
                ),
            }
        )

    # Hard clause items
    for hc in hard_clauses:
        proposed_items.append(
            {
                "id": f"pi_{uuid4().hex[:10]}",
                "checked": True,
                "item_type": "claim",
                "target_kind": primary_target_kind,
                "target_id": primary_target_id,
                "claim_kind": "hard_clause",
                "evidence_tier": "L0" if evidence_tier == "L0" else "L2",
                "stance": "bearish",
                "title": f"硬条款红灯：{hc['title']}",
                "body": f"{hc['description']} 原文摘录：{hc['snippet']}",
                "verify_metric": hc["matched_text"],
                "verify_deadline": None,
                "metrics_snapshot": {},
                "conflict_claim_ids": [],
                "severity": "high",
            }
        )

    # L0 mismatch warning claim
    for check in l0_crosscheck:
        if check.get("severity") == "danger":
            proposed_items.append(
                {
                    "id": f"pi_{uuid4().hex[:10]}",
                    "checked": True,
                    "item_type": "claim",
                    "target_kind": primary_target_kind,
                    "target_id": primary_target_id,
                    "claim_kind": "risk",
                    "evidence_tier": "L0",
                    "stance": "bearish",
                    "title": f"L0 撞库偏差告警：{check['field']}",
                    "body": check["note"],
                    "verify_metric": f"L0={check.get('l0_value')} vs 文档={check.get('doc_value')}",
                    "verify_deadline": None,
                    "metrics_snapshot": {},
                    "conflict_claim_ids": [],
                    "severity": "high",
                }
            )

    # Fake undervaluation alert item
    if version_diff.get("fake_undervaluation_flag"):
        proposed_items.append(
            {
                "id": f"pi_{uuid4().hex[:10]}",
                "checked": True,
                "item_type": "claim",
                "target_kind": primary_target_kind,
                "target_id": primary_target_id,
                "claim_kind": "valuation",
                "evidence_tier": "L0",
                "stance": "bearish",
                "title": "跨版本 Diff 红灯：疑似假低估陷阱（股价大跌但分母未下修）",
                "body": version_diff["note"],
                "verify_metric": f"股价变动 {version_diff.get('price_chg_pct')}% / 营收假设变动 {version_diff.get('rev_assumption_chg_pct')}%",
                "verify_deadline": None,
                "metrics_snapshot": metrics_snapshot,
                "conflict_claim_ids": [],
                "severity": "high",
            }
        )

    # Dated milestones & event windows
    for ms in milestones:
        if ms["is_event_window"]:
            proposed_items.append(
                {
                    "id": f"pi_{uuid4().hex[:10]}",
                    "checked": True,
                    "item_type": "event_window",
                    "target_kind": primary_target_kind,
                    "target_id": primary_target_id,
                    "claim_kind": "event_window",
                    "evidence_tier": evidence_tier,
                    "stance": "neutral",
                    "title": ms["title"],
                    "body": ms["body"],
                    "verify_metric": "",
                    "verify_deadline": ms["deadline"],
                    "event_date": ms["deadline"],
                    "event_category": (
                        "industry_supply"
                        if "存货" in ms["title"] or "抛售" in ms["title"]
                        else "catalyst"
                    ),
                    "severity": (
                        "high" if "抛售" in ms["title"] or "解禁" in ms["title"] else "medium"
                    ),
                    "metrics_snapshot": {},
                    "conflict_claim_ids": [],
                }
            )
        else:
            proposed_items.append(
                {
                    "id": f"pi_{uuid4().hex[:10]}",
                    "checked": True,
                    "item_type": "claim",
                    "target_kind": primary_target_kind,
                    "target_id": primary_target_id,
                    "claim_kind": "milestone",
                    "evidence_tier": evidence_tier,
                    "stance": doc_stance,
                    "title": ms["title"],
                    "body": ms["body"],
                    "verify_metric": ms["title"],
                    "verify_deadline": ms["deadline"],
                    "metrics_snapshot": {},
                    "conflict_claim_ids": [],
                    "severity": "medium",
                }
            )

    parse_meta = {
        "page_count": doc.page_count,
        "char_count": doc.char_count,
        "warnings": list(doc.warnings),
        "extracted_symbols": extracted_symbols,
        "symbol_names": sym_to_name,
        "doc_stance": doc_stance,
        "stance_scores": {"bullish": bull_cnt, "bearish": bear_cnt},
        "metrics_snapshot": metrics_snapshot,
        "hard_clauses": hard_clauses,
        "milestones_count": len(milestones),
    }

    return {
        "title": eff_title,
        "input_type": doc.input_type,
        "original_filename": doc.filename,
        "content_sha256": doc.content_sha256,
        "source_label": source_label.strip(),
        "evidence_tier": evidence_tier,
        "doc_date": eff_date,
        "target_theme_slug": eff_theme,
        "target_symbol": eff_symbol,
        "raw_excerpt": doc.excerpt,
        "parse_meta": parse_meta,
        "separation": separation,
        "l0_crosscheck": l0_crosscheck,
        "version_diff": version_diff,
        "detected_conflicts": detected_conflicts,
        "proposed_items": proposed_items,
        "has_l0_mismatch": has_l0_mismatch,
    }
