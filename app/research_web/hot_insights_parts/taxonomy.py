"""Hot Insights symbol normalization, CITIC industry mapping, and beneficiary/headline extraction."""

from __future__ import annotations

import math
import re
from typing import Any

from ..discovery.news import classify_sector
from ..discovery.sources import string

_SUPPORT_SCORE = {"高": 20, "中高": 15, "中": 10, "低": 4}
_CN_6DIGIT_RE = re.compile(r"^\d{6}$")
_TOKEN_SPLIT_RE = re.compile(r"[\s/、,，·:：()（）\[\]【】+与和及的]+")
_GENERIC_KEYWORDS = frozenset(
    {
        "主线",
        "板块",
        "行业",
        "概念",
        "主题",
        "题材",
        "热点",
        "相关",
        "受益",
        "龙头",
        "市场",
        "股票",
        "公司",
        "中国",
        "美国",
        "全球",
        "国内",
        "海外",
        "产业链",
        "上涨",
        "下跌",
        "增长",
        "需求",
        "政策",
        "预期",
        "周期",
    }
)

_CITIC_INDUSTRY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("通信", ("光模块", "光互联", "算力网络", "CPO", "通信", "5G", "6G", "卫星", "运营商")),
    (
        "电子",
        ("半导体", "芯片", "存储", "HBM", "PCB", "晶圆", "光刻", "消费电子", "果链", "AI硬件"),
    ),
    (
        "计算机",
        ("AI", "大模型", "智能体", "算力", "云计算", "软件", "信创", "数据要素", "网安", "智驾"),
    ),
    (
        "电力设备及新能源",
        ("光伏", "储能", "风电", "锂电", "电池", "固态电池", "电网", "特高压", "核电", "新能源"),
    ),
    ("机械", ("机器人", "具身智能", "人形机器人", "工控", "机床", "工程机械", "自动化", "设备")),
    ("汽车", ("汽车", "电动车", "新能源车", "智驾", "自动驾驶", "整车", "汽零")),
    ("国防军工", ("军工", "商业航天", "低空", "无人机", "航空", "导弹", "国防", "船舶")),
    ("医药", ("医药", "创新药", "医疗", "生物", "ADC", "GLP-1", "CXO", "器械", "中药")),
    ("有色金属", ("有色", "黄金", "白银", "铜", "铝", "稀土", "锂矿", "贵金属", "小金属")),
    ("石油石化", ("原油", "石油", "油价", "天然气", "油气", "炼化", "油运")),
    ("煤炭", ("煤炭", "动力煤", "焦煤", "高股息煤")),
    ("基础化工", ("化工", "氟化工", "MDI", "化纤", "磷化工", "农化", "涨价化工")),
    ("交通运输", ("航运", "油运", "集运", "航空", "机场", "物流", "港口", "快递")),
    ("电力及公用事业", ("电力", "火电", "水电", "绿电", "公用事业", "燃气", "水务")),
    ("食品饮料", ("白酒", "茅台", "食品", "饮料", "啤酒", "乳业", "消费")),
    ("传媒", ("游戏", "影视", "AI应用", "传媒", "短剧", "广告", "出版")),
    ("银行", ("银行", "国有大行", "城商行", "高股息银行")),
    ("非银行金融", ("券商", "证券", "保险", "并购重组", "多元金融")),
    ("房地产", ("地产", "房地产", "楼市", "城中村", "保交楼")),
    ("钢铁", ("钢铁", "特钢", "铁矿")),
    ("建筑", ("基建", "建筑", "一带一路", "水利")),
    ("家电", ("家电", "白电", "黑电", "以旧换新")),
    ("农林牧渔", ("猪周期", "生猪", "养殖", "农业", "种业", "宠物")),
)

_SECTOR_FALLBACK_INDUSTRY: dict[str, str] = {
    "大科技": "电子",
    "制造与新能源": "电力设备及新能源",
    "医药保健": "医药",
    "能源与基建": "石油石化",
    "大消费": "食品饮料",
    "金融与地产": "非银行金融",
}

_BOILERPLATE_THESIS_MARKERS: tuple[str, ...] = (
    "原因未明",
    "无事件证据",
    "给定事件为空",
    "无法形成有支持的最佳解释",
    "无给定事件id",
    "未提供事件证据",
    "无事件id支持",
)


def _normalize_symbol(raw: str, market_hint: str = "") -> str:
    code = string(raw, 40).strip().upper()
    if not code:
        return ""
    if "." in code:
        return code
    if _CN_6DIGIT_RE.fullmatch(code):
        if code.startswith(("60", "68")):
            return f"{code}.SH"
        if code.startswith(("00", "30")):
            return f"{code}.SZ"
        if code.startswith(("43", "83", "87", "92")):
            return f"{code}.BJ"
    if market_hint.upper() == "US":
        return f"{code}.US"
    if market_hint.upper() == "HK" and code.isdigit():
        return f"{code.zfill(5)}.HK"
    return code


def _safe_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
        return round(num, 2) if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _channels_for_theme(group: str, name: str, chain: str) -> list[str]:
    sector = classify_sector(name)
    if sector == "其他":
        sector = classify_sector(f"{group} {name}", chain)
    return ["全市场", sector]


def _extract_beneficiaries(market: dict[str, Any]) -> list[dict[str, Any]]:
    quotes_by_sym: dict[str, dict[str, Any]] = {}
    raw_quotes = market.get("live_quotes")
    if isinstance(raw_quotes, list):
        for q in raw_quotes:
            if isinstance(q, dict) and q.get("symbol"):
                quotes_by_sym[str(q["symbol"]).upper()] = q

    leaders_map = market.get("leaders")
    if not isinstance(leaders_map, dict):
        leaders_map = {}
    entries: dict[str, dict[str, Any]] = {}

    for opp in market.get("opportunities") or []:
        if not isinstance(opp, dict):
            continue
        raw_sym = string(opp.get("symbol"), 40).strip()
        if not raw_sym:
            continue
        mkt = string(opp.get("market"), 16)
        norm = _normalize_symbol(raw_sym, mkt)
        q = quotes_by_sym.get(raw_sym.upper()) or quotes_by_sym.get(norm) or {}
        links = opp.get("links")
        if not isinstance(links, list):
            links = []
        first_quote = ""
        if links and isinstance(links[0], dict):
            first_quote = string(links[0].get("quote"), 180)
        role = string(opp.get("role"), 60) or "关联标的"
        entries[norm] = {
            "symbol": norm,
            "raw_symbol": raw_sym,
            "name": string(opp.get("name"), 80) or raw_sym,
            "market": mkt or ("CN" if norm.endswith((".SH", ".SZ", ".BJ")) else ""),
            "role": role,
            "is_core": "龙头" in role or "核心" in role or raw_sym.upper() in leaders_map,
            "pct_1d": _safe_float(q.get("pct")),
            "pct_5d": None,
            "price": _safe_float(q.get("price")),
            "currency": string(opp.get("currency") or q.get("currency"), 16),
            "logic": first_quote or string(opp.get("association"), 180) or role,
            "source": string(q.get("source"), 60),
        }

    for mem in market.get("members") or []:
        if not isinstance(mem, dict):
            continue
        raw_code = string(mem.get("code"), 40).strip()
        if not raw_code:
            continue
        norm = _normalize_symbol(raw_code, "CN")
        returns = mem.get("returns")
        if not isinstance(returns, dict):
            returns = {}
        pct_1d = _safe_float(returns.get("1"))
        pct_5d = _safe_float(returns.get("5"))
        existing = entries.get(norm)
        if existing:
            if existing["pct_1d"] is None:
                existing["pct_1d"] = pct_1d
            existing["pct_5d"] = pct_5d
            continue
        entries[norm] = {
            "symbol": norm,
            "raw_symbol": raw_code,
            "name": string(mem.get("name"), 80) or raw_code,
            "market": "CN",
            "role": "A股核心成分",
            "is_core": True,
            "pct_1d": pct_1d,
            "pct_5d": pct_5d,
            "price": None,
            "currency": "CNY",
            "logic": "主线核心成分标的",
            "source": string(mem.get("source"), 60),
        }

    for sym, label in leaders_map.items():
        raw_sym = string(sym, 40).strip()
        if not raw_sym:
            continue
        mkt = "US" if raw_sym.isalpha() else ""
        norm = _normalize_symbol(raw_sym, mkt)
        if norm in entries:
            entries[norm]["is_core"] = True
            continue
        q = quotes_by_sym.get(raw_sym.upper()) or quotes_by_sym.get(norm) or {}
        entries[norm] = {
            "symbol": norm,
            "raw_symbol": raw_sym,
            "name": string(label, 80) or raw_sym,
            "market": mkt or ("CN" if norm.endswith((".SH", ".SZ", ".BJ")) else "GLOBAL"),
            "role": "海外/产业龙头",
            "is_core": True,
            "pct_1d": _safe_float(q.get("pct")),
            "pct_5d": None,
            "price": _safe_float(q.get("price")),
            "currency": string(q.get("currency"), 16),
            "logic": "主线标杆龙头",
            "source": string(q.get("source"), 60),
        }

    if not entries and market.get("proxy_code"):
        raw_proxy = string(market.get("proxy_code"), 40)
        norm = _normalize_symbol(raw_proxy, "CN")
        horizons = market.get("horizons")
        if not isinstance(horizons, dict):
            horizons = {}
        h1 = horizons.get("1")
        if not isinstance(h1, dict):
            h1 = {}
        h5 = horizons.get("5")
        if not isinstance(h5, dict):
            h5 = {}
        entries[norm] = {
            "symbol": norm,
            "raw_symbol": raw_proxy,
            "name": string(market.get("proxy_name"), 80) or raw_proxy,
            "market": "CN",
            "role": "主线指数代理",
            "is_core": True,
            "pct_1d": _safe_float(h1.get("return_pct")),
            "pct_5d": _safe_float(h5.get("return_pct")),
            "price": None,
            "currency": "CNY",
            "logic": "主线板块行情代理",
            "source": string(market.get("source"), 60),
        }

    ordered = sorted(
        entries.values(),
        key=lambda item: (
            0 if item["is_core"] else 1,
            0 if item["pct_1d"] is not None or item["pct_5d"] is not None else 1,
            item["symbol"],
        ),
    )
    return ordered[:8]


def _extract_milestones(theme: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    next_check = string(theme.get("next_check"), 240).strip()
    if next_check:
        seen.add(next_check)
        rows.append({"window": "下一关键窗口", "event": next_check, "check": "主线催化/兑现检验"})
    for obs in theme.get("observations") or []:
        text = string(obs, 240).strip()
        if text and text not in seen:
            seen.add(text)
            rows.append({"window": "持续跟踪", "event": text, "check": "高频/基本面观测"})
    for exp in theme.get("explanations") or []:
        if not isinstance(exp, dict):
            continue
        ver = string(exp.get("verify"), 240).strip()
        if ver and ver not in seen:
            seen.add(ver)
            rows.append({"window": "分歧验证", "event": ver, "check": "预期差证伪/证实"})
    return rows[:6]


def _extract_divergences(theme: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for exp in theme.get("explanations") or []:
        if not isinstance(exp, dict):
            continue
        text = string(exp.get("explanation"), 400).strip()
        if not text:
            continue
        has_counter = bool(exp.get("counter_ids"))
        has_support = bool(exp.get("support_ids"))
        kind = (
            "counter"
            if has_counter and not has_support
            else "support" if has_support else "neutral"
        )
        rows.append(
            {
                "thesis": text,
                "verify": string(exp.get("verify"), 260).strip() or "待后续数据与公告核验",
                "kind": kind,
            }
        )
    return rows[:6]


def _theme_keywords(name: str, chain_raw: str) -> list[str]:
    """Extract deterministic core entity tokens for precise flash↔theme matching."""
    tokens: list[str] = []
    seen: set[str] = set()
    clean_name = name.strip()
    if len(clean_name) >= 2 and clean_name not in _GENERIC_KEYWORDS:
        tokens.append(clean_name)
        seen.add(clean_name.lower())
    for raw in _TOKEN_SPLIT_RE.split(f"{name} {chain_raw}"):
        tok = raw.strip()
        if len(tok) < 2 or len(tok) > 16:
            continue
        low = tok.lower()
        if tok in _GENERIC_KEYWORDS or low in seen or tok.isdigit():
            continue
        if len(tok) == 2 and tok.isascii() and low not in {"ai", "ev", "5g", "6g", "pc"}:
            continue
        seen.add(low)
        tokens.append(tok)
        if len(tokens) >= 6:
            break
    return tokens


def _match_citic_industry(
    name: str,
    chain_raw: str,
    channels: list[str],
    quant_industries: dict[str, dict[str, Any]] | None,
) -> dict[str, Any] | None:
    if not quant_industries:
        return None
    haystack = f"{name} {chain_raw}"
    for ind_name, keywords in _CITIC_INDUSTRY_RULES:
        if ind_name in quant_industries and any(kw.lower() in haystack.lower() for kw in keywords):
            return quant_industries[ind_name]
    for ch in channels:
        fallback = _SECTOR_FALLBACK_INDUSTRY.get(ch)
        if fallback and fallback in quant_industries:
            return quant_industries[fallback]
    return None


def _heat_score(
    theme: dict[str, Any],
    doc_count: int,
    recent_flash_count: int = 0,
) -> int:
    """Catalytic & attention intensity score (48-98), decoupled from price direction."""
    score = 45
    score += _SUPPORT_SCORE.get(string(theme.get("support_level"), 16), 8)
    activity = theme.get("activity")
    if not isinstance(activity, dict):
        activity = {}
    if activity.get("active"):
        score += 12
    score += min(13, doc_count // 3 + (2 if doc_count > 0 else 0))
    score += min(10, recent_flash_count * 3)
    return max(48, min(98, score))


def _is_boilerplate_reason(text: str) -> bool:
    low = text.strip().lower()
    if not low:
        return True
    return any(marker in low for marker in _BOILERPLATE_THESIS_MARKERS)


def _normalize_hypothesis_statement(
    hypothesis: str, milestones: list[dict[str, str]], chain_steps: list[str]
) -> str:
    """Turn raw question-form hypotheses into crisp buy-side verification statements."""
    text = hypothesis.strip()
    if not text:
        return ""
    if not text.endswith(("？", "?")):
        return text
    stem = text.rstrip("？?").strip()
    for pattern, repl in (
        ("是否真正", "能否真正"),
        ("是否能够", "能否"),
        ("是否能", "能否"),
        ("是否", "能否"),
        ("如何共同", "如何共同"),
        ("如何", "如何"),
    ):
        if pattern in stem:
            stem = stem.replace(pattern, repl, 1)
            break
    anchor = ""
    if milestones:
        for ms in milestones:
            ev = (ms.get("event") or "").strip()
            if ev and ev not in {"待确认", "待核实", "暂无", "待定"} and len(ev) <= 28:
                anchor = ev
                break
    if not anchor and len(chain_steps) >= 2:
        anchor = " → ".join(s for s in chain_steps[1:3] if s and "待验证" not in s)
    if anchor:
        return f"核心验证：{stem}；关键观察 {anchor}。"
    return f"核心验证：{stem}。"


def _clean_catalyst_label(name: str, chain_steps: list[str]) -> str:
    """Extract a concise catalyst subtitle (<= 16 chars) without duplicating long sentences."""
    if not chain_steps:
        return ""
    raw = re.sub(r"[，,（(]?\s*待验证[）)]?", "", chain_steps[0]).strip(" ，,。；;：:")
    if not raw or raw == name:
        return ""
    if len(raw) <= 16:
        return raw
    for step in chain_steps[1:3]:
        s = re.sub(r"[，,（(]?\s*待验证[）)]?", "", step).strip(" ，,。；;：:")
        if 3 <= len(s) <= 14 and s != name:
            return s
    parts = [p.strip() for p in re.split(r"[，,、；;]", raw) if p.strip()]
    if parts and 3 <= len(parts[0]) <= 16:
        return parts[0]
    return f"{raw[:14]}…"


def _extract_source_and_zh_headline(title: str, reason: str) -> tuple[str, str, str, str]:
    """Return (display_title_zh, original_en_title, source_badge, remaining_reason) cleanly."""
    clean_orig = title.strip()
    source_badge = ""
    m = re.search(r"\(([A-Za-z][A-Za-z0-9\s.&/-]{1,28})\)\s*$", clean_orig)
    if m:
        source_badge = m.group(1).strip()
        clean_orig = clean_orig[: m.start()].strip()
    ascii_letters = sum(1 for ch in clean_orig if "a" <= ch.lower() <= "z")
    is_english = len(clean_orig) > 0 and (ascii_letters / max(1, len(clean_orig))) > 0.45
    clean_reason = reason.strip()

    if is_english and clean_reason:
        sentences = [s.strip() for s in re.split(r"(?<=[。！？；])", clean_reason) if s.strip()]
        first_sent = sentences[0] if sentences else clean_reason
        rest_sents = "".join(sentences[1:]).strip()
        if len(first_sent) <= 42:
            return first_sent.rstrip("。；;"), clean_orig, source_badge, rest_sents
        clauses = [c.strip() for c in re.split(r"[，,]", first_sent) if c.strip()]
        zh_parts: list[str] = []
        used = 0
        for cl in clauses:
            if zh_parts and len("，".join([*zh_parts, cl])) > 38:
                break
            zh_parts.append(cl)
            used += 1
        zh_title = "，".join(zh_parts).rstrip("。，,；;")
        rem_clauses = "，".join(clauses[used:]).strip()
        remaining = " ".join(x for x in [rem_clauses, rest_sents] if x).strip()
        return zh_title or first_sent[:38], clean_orig, source_badge, remaining

    zh_title = clean_orig or clean_reason
    if len(zh_title) > 46:
        clauses = [c.strip() for c in re.split(r"[。！？；，,]", zh_title) if c.strip()]
        zh_parts = []
        for cl in clauses:
            if zh_parts and len("，".join([*zh_parts, cl])) > 42:
                break
            zh_parts.append(cl)
        zh_title = "，".join(zh_parts) or zh_title[:42]
    return zh_title, "", source_badge, clean_reason
