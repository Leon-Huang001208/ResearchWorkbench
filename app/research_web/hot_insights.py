"""Hot Insights aggregator: buy-side clusters, quant crowding/trend, 2-way flash linking,
on-demand Zhiqiu/Guosheng theme enrichment, and tracked themes."""

from __future__ import annotations

import asyncio
import copy
import json
import math
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from core.observability import get_logger

from .aihot_remote import AihotRemoteClient, get_remote_aihot_client
from .discovery.news import classify_sector
from .discovery.sources import stamp, string

log = get_logger(__name__)
CACHE_SECONDS = 90
QUANT_CACHE_SECONDS = 1800
ENRICH_CACHE_SECONDS = 3600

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

# Map theme/sector keywords to Guosheng CITIC level-1 industry display names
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


_BOILERPLATE_THESIS_MARKERS: tuple[str, ...] = (
    "原因未明",
    "无事件证据",
    "给定事件为空",
    "无法形成有支持的最佳解释",
    "无给定事件id",
    "未提供事件证据",
    "无事件id支持",
)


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
    # Prefer a short later chain step if first step is a verbose sentence
    for step in chain_steps[1:3]:
        s = re.sub(r"[，,（(]?\s*待验证[）)]?", "", step).strip(" ，,。；;：:")
        if 3 <= len(s) <= 14 and s != name:
            return s
    # Otherwise clip cleanly at punctuation boundary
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


def _build_trend_points(r1: float | None, r5: float | None, r20: float | None) -> list[float]:
    """Compute exact 4-anchor relative index levels (T-20 -> T-5 -> T-1 -> T0) from real returns."""
    if r5 is None and r20 is None:
        return []
    r20_v = r20 if r20 is not None else (r5 or 0.0)
    r5_v = r5 if r5 is not None else (r1 or 0.0)
    r1_v = r1 if r1 is not None else 0.0
    end = 100.0 * (1.0 + r20_v / 100.0)
    t_m5 = end / max(0.2, 1.0 + r5_v / 100.0)
    t_m1 = end / max(0.2, 1.0 + r1_v / 100.0)
    return [100.0, round(t_m5, 2), round(t_m1, 2), round(end, 2)]


def _crowding_direction_label(
    crowd_pct: float | None, r5: float | None, trend_label: str | None
) -> str | None:
    if crowd_pct is None:
        return None
    r5_v = r5 if r5 is not None else 0.0
    if crowd_pct >= 72:
        if r5_v <= -3.5:
            return "高位出清"
        if r5_v >= 1.5:
            return "拥挤升温"
        return "高位钝化"
    if crowd_pct <= 36:
        if r5_v >= 1.0:
            return "低位吸筹"
        if r5_v <= -3.0:
            return "左侧磨底"
        return "低位蓄势"
    if trend_label == "上行" or r5_v >= 2.5:
        return "中位加速"
    if r5_v <= -3.5:
        return "中位降温"
    return "温和轮动"


def _clean_theme_thesis(
    reason: str,
    recent_change: str,
    chain_steps: list[str],
    milestones: list[dict[str, str]],
    related_events: list[dict[str, Any]],
    hypothesis: str = "",
) -> tuple[str, str]:
    """Return (display_thesis, evidence_note) preferring buy-side logic hypothesis over boilerplate."""
    if reason and not _is_boilerplate_reason(reason):
        return reason, ""
    disclaimer = reason if _is_boilerplate_reason(reason) else ""
    if hypothesis and not _is_boilerplate_reason(hypothesis):
        return _normalize_hypothesis_statement(hypothesis, milestones, chain_steps), disclaimer
    if (
        recent_change
        and not _is_boilerplate_reason(recent_change)
        and "暂无已确认" not in recent_change
    ):
        return recent_change, disclaimer
    if related_events:
        first_ev = related_events[0]
        summary = string(first_ev.get("summary") or first_ev.get("title"), 240)
        if summary:
            return f"最新线索：{summary}", disclaimer
    if milestones:
        for ms in milestones:
            ev = ms.get("event", "").strip()
            if ev and ev not in {"待确认", "待核实", "暂无"} and len(ev) >= 6:
                return f"核心观察：{ev}", disclaimer
    if len(chain_steps) >= 2:
        return f"产业链传导：{' → '.join(chain_steps[:3])}", disclaimer
    if chain_steps:
        return chain_steps[0], disclaimer
    return "主线逻辑持续跟踪中，详见产业链传导与预期差拆解。", disclaimer


def _classify_trading_stage(
    *,
    market: dict[str, Any],
    active: bool,
    support_level: str,
    counter_count: int,
    recent_flash_count: int,
    quant_industry: dict[str, Any] | None,
) -> tuple[dict[str, Any], int]:
    """Classify theme into 4 buy-side trading stages + catalyst-start priority score."""
    r5 = market.get("return_5d")
    r20 = market.get("return_20d")
    ex5 = market.get("excess_5d")

    crowd_pct: float | None = None
    crowd_label: str | None = None
    trend_label: str | None = None
    ind_name: str | None = None
    is_crowded = False
    if quant_industry:
        ind_name = string(quant_industry.get("display_name"), 40) or None
        rank_val = _safe_float(quant_industry.get("crowd_rank"))
        cn = _safe_float(quant_industry.get("crowd_norm"))
        if rank_val is not None and 1.0 <= rank_val <= 35.0:
            total_ind = 29.0
            crowd_pct = round(
                max(0.0, min(100.0, (total_ind - rank_val) / (total_ind - 1.0) * 100.0)), 0
            )
            crowd_label = (
                "高拥挤" if rank_val <= 7.0 else "中拥挤" if rank_val <= 19.0 else "低拥挤"
            )
            is_crowded = bool(quant_industry.get("is_crowded")) or rank_val <= 7.0
        elif cn is not None:
            if 0.0 <= cn <= 1.0:
                crowd_pct = round(cn * 100.0, 0)
                crowd_label = (
                    "高拥挤" if crowd_pct >= 75 else "中拥挤" if crowd_pct >= 40 else "低拥挤"
                )
                is_crowded = bool(quant_industry.get("is_crowded")) or crowd_pct >= 78
            else:
                crowd_pct = round(max(0.0, min(100.0, 50.0 + cn * 28.0)), 0)
                crowd_label = "高拥挤" if cn >= 0.55 else "中拥挤" if cn >= -0.25 else "低拥挤"
                is_crowded = bool(quant_industry.get("is_crowded")) or cn >= 0.55
        tn = _safe_float(quant_industry.get("trend_norm"))
        if tn is not None:
            trend_label = "强趋势" if tn >= 0.5 else "震荡" if tn >= -0.5 else "弱趋势"

    # 1. Near-term sharp drawdown / underperformance ALWAYS goes to cooling (never 高位分歧)
    if (
        (r5 is not None and r5 <= -4.0)
        or (ex5 is not None and ex5 <= -3.0)
        or (not active and r5 is not None and r5 < -1.5)
    ):
        code, label, tone = "cooling", "回调观察", "slate"
        parts = []
        if r5 is not None:
            parts.append(f"5日回撤{r5:.1f}%")
        if ex5 is not None and ex5 < 0:
            parts.append(f"跑输沪深300 {abs(ex5):.1f}pp")
        if crowd_label:
            parts.append(f"{ind_name or '行业'}{crowd_label}")
        reason = " · ".join(parts) or "短期明显回撤，进入回调消化与重新验证期"
        catalyst_priority = 25 + (10 if crowd_label == "低拥挤" and recent_flash_count > 0 else 0)
    # 2. High crowding / extended gains / heavy counter-divergence at elevated level
    elif (
        (is_crowded and (r5 is None or r5 >= -1.0))
        or (r5 is not None and r5 >= 7.5)
        or (r20 is not None and r20 >= 18.0 and r5 is not None and r5 >= 0.0)
        or (counter_count >= 2 and r5 is not None and r5 >= 3.0)
    ):
        code, label, tone = "high_divergence", "高位分歧", "amber"
        reasons = []
        if is_crowded and ind_name:
            reasons.append(
                f"{ind_name}拥挤度偏高({crowd_pct:.0f}%)"
                if crowd_pct is not None
                else f"{ind_name}拥挤度偏高"
            )
        if r5 is not None and r5 >= 7.5:
            reasons.append(f"5日已涨+{r5:.1f}%")
        if counter_count >= 2:
            reasons.append(f"出现{counter_count}项反证分歧")
        reason = " · ".join(reasons) or "短期涨幅或拥挤度偏高，重点关注反证与兑现风险"
        catalyst_priority = 40
    # 3. Clear active uptrend with solid 5D outperformance
    elif (ex5 is not None and ex5 >= 3.0 and (r5 is None or r5 >= 2.0)) or (
        r5 is not None and r5 > 4.5
    ):
        code, label, tone = "main_trend", "主升趋势", "blue"
        parts = []
        if ex5 is not None and ex5 > 0:
            parts.append(f"5日超额+{ex5:.1f}pp")
        elif r5 is not None:
            parts.append(f"5日+{r5:.1f}%")
        if trend_label:
            parts.append(f"{ind_name or '行业'}{trend_label}")
        if crowd_label:
            parts.append(crowd_label)
        reason = " · ".join(parts) or "趋势延续且拥挤度可控"
        catalyst_priority = 72 + (6 if crowd_label == "低拥挤" else 0)
    # 4. Early catalyst / mild gain + low-to-medium crowding
    else:
        code, label, tone = "catalyst_start", "催化启动", "emerald"
        parts = []
        if recent_flash_count > 0:
            parts.append(f"近24h新增{recent_flash_count}条快讯")
        if ex5 is not None and ex5 > 0:
            parts.append(f"5日超额+{ex5:.1f}pp且涨幅温和")
        elif r5 is not None:
            parts.append(f"5日{'+' if r5 >= 0 else ''}{r5:.1f}%尚温和")
        if crowd_label:
            parts.append(f"{ind_name or '行业'}{crowd_label}")
        reason = " · ".join(parts) or "催化活跃且尚未过热，赔率窗口较佳"
        catalyst_priority = (
            90 + min(10, recent_flash_count * 3) + (5 if crowd_label == "低拥挤" else 0)
        )

    stage = {
        "code": code,
        "label": label,
        "tone": tone,
        "reason": reason,
        "crowding_label": crowd_label,
        "crowding_pct": crowd_pct,
        "crowding_direction": _crowding_direction_label(crowd_pct, r5, trend_label),
        "trend_label": trend_label,
        "industry_name": ind_name,
        "pe": _safe_float(quant_industry.get("pe")) if quant_industry else None,
        "prosperity_score": (
            _safe_float(quant_industry.get("prosperity_score")) if quant_industry else None
        ),
        "quant_as_of": (
            string(quant_industry.get("latest_date") or quant_industry.get("as_of"), 32) or None
            if quant_industry
            else None
        ),
    }
    return stage, catalyst_priority


def match_themes_for_news(
    news_item: dict[str, Any],
    clusters: list[dict[str, Any]],
    *,
    limit: int = 2,
) -> list[dict[str, Any]]:
    """Deterministically link a discovery news item to cached active Hot clusters."""
    if not clusters or not isinstance(news_item, dict):
        return []
    raw_codes = news_item.get("asset_codes") or news_item.get("assets") or []
    news_symbols = {
        _normalize_symbol(str(c)) for c in raw_codes if isinstance(c, str) and c.strip()
    }
    news_symbols.discard("")
    title = string(news_item.get("title") or news_item.get("name"), 240)
    summary = string(
        news_item.get("summary")
        or news_item.get("description")
        or news_item.get("change")
        or news_item.get("content"),
        400,
    )
    haystack = f"{title} {summary}".lower()

    scored: list[tuple[int, dict[str, Any]]] = []
    for cluster in clusters:
        c_syms = {
            str(b.get("symbol") or "").upper()
            for b in (cluster.get("beneficiaries") or [])
            if isinstance(b, dict) and b.get("symbol")
        }
        c_names = {
            str(b.get("name") or "").strip().lower()
            for b in (cluster.get("beneficiaries") or [])
            if isinstance(b, dict) and len(str(b.get("name") or "").strip()) >= 2
        }
        score = 0
        if news_symbols and (news_symbols & c_syms):
            score += 10
        if any(nm in haystack for nm in c_names):
            score += 6
        keywords = cluster.get("match_keywords") or _theme_keywords(
            str(cluster.get("name") or ""), str(cluster.get("chain_raw") or "")
        )
        matched_kw = 0
        for kw in keywords:
            if len(kw) >= 2 and kw.lower() in haystack:
                matched_kw += 1
                if kw == cluster.get("name") or len(kw) >= 3:
                    score += 6
                else:
                    score += 3
        if score >= 6 or matched_kw >= 2:
            stage = cluster.get("trading_stage") or {}
            mkt = cluster.get("market") or {}
            scored.append(
                (
                    score,
                    {
                        "id": cluster["id"],
                        "rank": cluster.get("rank") or "",
                        "name": cluster["name"],
                        "return_5d": mkt.get("return_5d"),
                        "stage_code": stage.get("code"),
                        "stage_label": stage.get("label"),
                    },
                )
            )
    scored.sort(key=lambda pair: (-pair[0], pair[1]["rank"]))
    return [item for _, item in scored[:limit]]


def _match_flashes_for_cluster(
    cluster_name: str,
    keywords: list[str],
    beneficiaries: list[dict[str, Any]],
    flashes: list[dict[str, Any]],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    if not flashes:
        return []
    c_syms = {
        str(b.get("symbol") or "").upper()
        for b in beneficiaries
        if isinstance(b, dict) and b.get("symbol")
    }
    c_names = {
        str(b.get("name") or "").strip().lower()
        for b in beneficiaries
        if isinstance(b, dict) and len(str(b.get("name") or "").strip()) >= 2
    }
    matched: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in flashes:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("id") or "")
        if fid and fid in seen_ids:
            continue
        raw_codes = item.get("asset_codes") or item.get("assets") or []
        item_syms = {
            _normalize_symbol(str(c)) for c in raw_codes if isinstance(c, str) and c.strip()
        }
        title = string(item.get("title") or item.get("name"), 240)
        summary = string(item.get("summary") or item.get("description") or item.get("change"), 300)
        haystack = f"{title} {summary}".lower()
        hit = False
        reason = ""
        if c_syms and (c_syms & item_syms):
            hit = True
            reason = "命中受益标的"
        elif any(nm in haystack for nm in c_names):
            hit = True
            reason = "提及核心标的"
        elif cluster_name.lower() in haystack:
            hit = True
            reason = "命中主线词"
        else:
            kw_hits = [kw for kw in keywords if len(kw) >= 2 and kw.lower() in haystack]
            if len(kw_hits) >= 2 or (len(kw_hits) == 1 and len(kw_hits[0]) >= 3):
                hit = True
                reason = f"命中「{kw_hits[0]}」"
        if not hit:
            continue
        if fid:
            seen_ids.add(fid)
        channel = string(item.get("source_channel") or item.get("origin"), 24) or "radar"
        matched.append(
            {
                "id": fid,
                "title": title,
                "summary": summary,
                "published_at": item.get("published_at"),
                "source": (
                    "财联社电报"
                    if channel == "cls"
                    else string(item.get("publisher") or item.get("source"), 60) or "实时快讯"
                ),
                "origin": channel,
                "match_reason": reason,
                "url": item.get("url")
                or (
                    (item.get("materials") or [{}])[0].get("url")
                    if isinstance(item.get("materials"), list) and item.get("materials")
                    else None
                ),
            }
        )
        if len(matched) >= limit:
            break
    matched.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    return matched


def build_hot_insights(
    payload: dict[str, Any],
    *,
    retrieved_at: str | None = None,
    aihot_summary: dict[str, Any] | None = None,
    local_hot_status: dict[str, Any] | None = None,
    quant_industries: dict[str, dict[str, Any]] | None = None,
    recent_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Project Golddata overview payload into structured Hot Insights channels, briefings, and clusters."""
    now_iso = retrieved_at or datetime.now(UTC).isoformat()
    reading_rows = payload.get("reading")
    if not isinstance(reading_rows, list):
        reading_rows = []
    reading_by_id: dict[str, dict[str, Any]] = {}
    for row in reading_rows:
        if isinstance(row, dict) and row.get("id"):
            reading_by_id[str(row["id"])] = row

    trading_rows = payload.get("trading")
    if not isinstance(trading_rows, list):
        trading_rows = []
    focus_rows = payload.get("focuses")
    if not isinstance(focus_rows, list):
        focus_rows = []
    logic_rows = payload.get("logics")
    if not isinstance(logic_rows, list):
        logic_rows = []
    market_rows = payload.get("market")
    if not isinstance(market_rows, list):
        market_rows = []

    trading_by_id: dict[str, dict[str, Any]] = {}
    for r in trading_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                trading_by_id[tid] = r

    focus_by_id: dict[str, dict[str, Any]] = {}
    for r in focus_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                focus_by_id[tid] = r

    logic_by_id: dict[str, dict[str, Any]] = {}
    for r in logic_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                logic_by_id[tid] = r

    market_by_id: dict[str, dict[str, Any]] = {}
    for r in market_rows:
        if isinstance(r, dict):
            tid = string(r.get("id") or r.get("group"), 120).strip()
            if tid:
                market_by_id[tid] = r

    ordered_ids = list(dict.fromkeys([*trading_by_id.keys(), *focus_by_id.keys()]))
    clusters: list[dict[str, Any]] = []
    for theme_id in ordered_ids:
        raw = trading_by_id.get(theme_id) or focus_by_id.get(theme_id) or {}
        is_trading_active = theme_id in trading_by_id
        logic = logic_by_id.get(theme_id) or {}
        name = string(raw.get("name") or logic.get("name"), 160).strip()
        if not theme_id or not name:
            continue
        group = string(raw.get("group") or theme_id, 120)
        chain_raw = string(raw.get("chain"), 400).strip()
        chain_steps = [step.strip() for step in re.split(r"[→\->]+", chain_raw) if step.strip()]
        raw_market = raw.get("market")
        if not isinstance(raw_market, dict):
            raw_market = {}
        top_market = market_by_id.get(theme_id) or {}
        market = {**top_market, **raw_market}
        if not market.get("members") and isinstance(logic.get("assets"), dict):
            market["members"] = [
                {"code": code, "name": cname, "returns": {}, "source": "主题研究篮子"}
                for code, cname in list(logic["assets"].items())[:8]
            ]
        horizons = market.get("horizons")
        if not isinstance(horizons, dict):
            horizons = {}
        h1 = horizons.get("1")
        if not isinstance(h1, dict):
            h1 = {}
        h5 = horizons.get("5")
        if not isinstance(h5, dict):
            h5 = {}
        h20 = horizons.get("20")
        if not isinstance(h20, dict):
            h20 = {}
        activity = raw.get("activity")
        if not isinstance(activity, dict):
            activity = {}

        support_ids = [str(x) for x in (raw.get("support_ids") or []) if x]
        counter_ids = [str(x) for x in (raw.get("counter_ids") or []) if x]
        fp_map = raw.get("event_fingerprints")
        if not isinstance(fp_map, dict):
            fp_map = {}
        candidate_ids = list(dict.fromkeys([*support_ids, *counter_ids, *list(fp_map.keys())[:20]]))

        related_events: list[dict[str, Any]] = []
        for eid in candidate_ids:
            ev = reading_by_id.get(eid)
            if not ev:
                continue
            kind = "反证" if eid in counter_ids else "支撑" if eid in support_ids else "动态"
            related_events.append(
                {
                    "id": eid,
                    "title": string(ev.get("title"), 240) or "关联事件",
                    "published_at": stamp(ev.get("first_public_at") or ev.get("updated_at")),
                    "impact": string(ev.get("impact"), 40),
                    "kind": kind,
                    "summary": string(ev.get("last_change") or ev.get("priority_reason"), 260),
                    "source": "Golddata 事件库",
                }
            )
            if len(related_events) >= 10:
                break
        related_events.sort(key=lambda x: x.get("published_at") or "", reverse=True)

        doc_count = max(len(fp_map), len(related_events), len(support_ids) + len(counter_ids))
        channels = _channels_for_theme(group, name, chain_raw)
        beneficiaries = _extract_beneficiaries(market)
        logic_aliases = [
            string(a, 40).strip()
            for a in (logic.get("aliases") or [])
            if isinstance(a, str) and 2 <= len(a.strip()) <= 18
        ]
        keywords = list(dict.fromkeys([*_theme_keywords(name, chain_raw), *logic_aliases]))[:10]
        matched_flashes = _match_flashes_for_cluster(
            name, keywords, beneficiaries, recent_news or []
        )
        heat = min(
            98,
            _heat_score(raw, doc_count, recent_flash_count=len(matched_flashes))
            + (4 if is_trading_active else 0),
        )
        reason = string(raw.get("reason"), 420).strip()
        recent_change = string(raw.get("recent_change"), 420).strip()
        hypothesis = string(logic.get("hypothesis"), 400).strip()
        catalyst_label = _clean_catalyst_label(name, chain_steps)
        headline = f"{name}：{catalyst_label}" if catalyst_label else name
        support_level = string(raw.get("support_level"), 20) or "中"
        market_view = {
            "as_of": string(market.get("as_of"), 40) or None,
            "benchmark": string(market.get("benchmark"), 40) or "000300.SH",
            "proxy_code": string(market.get("proxy_code"), 40) or None,
            "proxy_name": string(
                market.get("proxy_name") or logic.get("industry_benchmark_name"), 80
            )
            or None,
            "return_1d": _safe_float(h1.get("return_pct")),
            "return_5d": _safe_float(h5.get("return_pct")),
            "return_20d": _safe_float(h20.get("return_pct")),
            "excess_1d": _safe_float(h1.get("market_excess_pp")),
            "excess_5d": _safe_float(h5.get("market_excess_pp")),
            "excess_20d": _safe_float(h20.get("market_excess_pp")),
            "trend_points": _build_trend_points(
                _safe_float(h1.get("return_pct")),
                _safe_float(h5.get("return_pct")),
                _safe_float(h20.get("return_pct")),
            ),
        }
        quant_ind = _match_citic_industry(name, chain_raw, channels, quant_industries)
        divergences = _extract_divergences(raw)
        if len(divergences) < 3 and isinstance(logic.get("falsifiers"), list):
            for fls in logic["falsifiers"]:
                f_txt = string(fls, 180).strip()
                if f_txt and len(divergences) < 5:
                    divergences.append(
                        {
                            "thesis": f"证伪条件：{f_txt}",
                            "verify": "触发即重新评估主线",
                            "kind": "counter",
                        }
                    )
        milestones = _extract_milestones(raw)
        if len(milestones) < 4 and isinstance(logic.get("indicators"), list):
            existing_ms = {m["event"] for m in milestones}
            for ind in logic["indicators"]:
                i_txt = string(ind, 180).strip()
                if i_txt and i_txt not in existing_ms and len(milestones) < 6:
                    existing_ms.add(i_txt)
                    milestones.append(
                        {"window": "高频指标", "event": i_txt, "check": "景气度与兑现跟踪"}
                    )
        display_thesis, evidence_note = _clean_theme_thesis(
            reason, recent_change, chain_steps, milestones, related_events, hypothesis=hypothesis
        )
        counter_count = len(counter_ids) + sum(
            1 for d in _extract_divergences(raw) if d.get("kind") == "counter"
        )
        trading_stage, catalyst_priority = _classify_trading_stage(
            market=market_view,
            active=bool(activity.get("active")) or is_trading_active,
            support_level=support_level,
            counter_count=counter_count,
            recent_flash_count=len(matched_flashes),
            quant_industry=quant_ind,
        )

        clusters.append(
            {
                "id": theme_id,
                "name": name,
                "title": headline,
                "group": group,
                "is_trading_active": is_trading_active,
                "channel_buckets": channels,
                "heat_score": heat,
                "catalyst_priority": catalyst_priority,
                "trading_stage": trading_stage,
                "status": string(raw.get("status"), 40) or "跟踪中",
                "support_level": support_level,
                "activity_label": string(activity.get("label"), 40),
                "activity_summary": string(activity.get("summary") or raw.get("market_quote"), 280),
                "thesis": display_thesis,
                "hypothesis": hypothesis,
                "evidence_note": evidence_note,
                "recent_change": recent_change,
                "chain_raw": chain_raw,
                "chain_steps": chain_steps,
                "match_keywords": keywords,
                "market": market_view,
                "beneficiaries": beneficiaries,
                "divergences": divergences,
                "milestones": milestones,
                "related_events": related_events,
                "recent_flashes": matched_flashes,
                "recent_flash_count": len(matched_flashes),
                "doc_count": doc_count,
                "updated_at": stamp(raw.get("updated_at") or raw.get("last_verified_at")),
            }
        )

    clusters.sort(
        key=lambda c: (
            c["heat_score"],
            1 if c["activity_label"] else 0,
            c["doc_count"],
        ),
        reverse=True,
    )
    for idx, cluster in enumerate(clusters, start=1):
        cluster["rank"] = f"{idx:02d}"

    channel_order = [
        "全市场",
        "宏观经济",
        "地缘与政策",
        "策略研究",
        "大科技",
        "制造与新能源",
        "大消费",
        "医药保健",
        "能源与基建",
        "金融与地产",
        "其他",
    ]
    channel_counts = {
        ch: sum(1 for c in clusters if ch in c["channel_buckets"]) for ch in channel_order
    }
    channel_summaries = [
        {"id": ch, "label": ch, "count": channel_counts[ch]}
        for ch in channel_order
        if ch == "全市场" or channel_counts[ch] > 0
    ]

    daily_raw = payload.get("daily_reading")
    if not isinstance(daily_raw, dict):
        daily_raw = {}
    daily_items: list[dict[str, Any]] = []
    cluster_by_id = {c["id"]: c for c in clusters}
    for item in (daily_raw.get("items") or [])[:6]:
        if not isinstance(item, dict):
            continue
        title_txt = string(
            (reading_by_id.get(str(item.get("event_id"))) or {}).get("title") or item.get("quote"),
            180,
        )
        reason_txt = string(item.get("reason"), 280)
        zh_title, orig_en, source_badge, display_reason = _extract_source_and_zh_headline(
            title_txt, reason_txt
        )
        quote_txt = orig_en
        matched = match_themes_for_news(
            {"title": f"{zh_title} {title_txt}", "summary": reason_txt}, clusters, limit=2
        )
        eid = string(item.get("event_id"), 120)
        daily_items.append(
            {
                "event_id": eid,
                "title": zh_title or title_txt,
                "quote": quote_txt,
                "reason": display_reason,
                "kind": source_badge or None,
                "matched_themes": matched,
            }
        )
        for mt in matched:
            target = cluster_by_id.get(mt["id"])
            if target is None:
                continue
            existing_ids = {ev.get("id") for ev in target.get("related_events") or []}
            ev_key = eid or f"daily-{len(daily_items)}"
            if ev_key not in existing_ids:
                target.setdefault("related_events", []).insert(
                    0,
                    {
                        "id": ev_key,
                        "title": zh_title or title_txt,
                        "published_at": stamp(payload.get("as_of")),
                        "impact": "high",
                        "kind": "动态",
                        "summary": reason_txt or orig_en,
                        "source": source_badge or "全球精选研读",
                    },
                )

    challenges = []
    for c in (payload.get("challenges") or [])[:4]:
        if not isinstance(c, dict):
            continue
        c_title = string(c.get("title"), 180)
        c_reason = string(c.get("last_change") or c.get("priority_reason"), 220)
        challenges.append(
            {
                "event_id": string(c.get("id"), 120),
                "title": c_title,
                "reason": c_reason,
                "kind": "反证挑战",
                "matched_themes": match_themes_for_news(
                    {"title": c_title, "summary": c_reason}, clusters, limit=2
                ),
            }
        )
    potentials = []
    for p in (payload.get("potential") or [])[:4]:
        if not isinstance(p, dict):
            continue
        p_title = string(p.get("title"), 180)
        p_reason = string(p.get("last_change") or p.get("priority_reason"), 220)
        potentials.append(
            {
                "event_id": string(p.get("id"), 120),
                "title": p_title,
                "reason": p_reason,
                "kind": "潜在催化",
                "matched_themes": match_themes_for_news(
                    {"title": p_title, "summary": p_reason}, clusters, limit=2
                ),
            }
        )

    aihot_ready = bool(aihot_summary and aihot_summary.get("available"))
    aihot_mode = (
        string(aihot_summary.get("mode"), 32) if aihot_ready and aihot_summary else "unconfigured"
    )
    raw_aihot_items = (
        aihot_summary.get("items", [])
        if aihot_ready
        and isinstance(aihot_summary, dict)
        and isinstance(aihot_summary.get("items"), list)
        else []
    )
    aihot_items = [
        {
            **it,
            "matched_themes": match_themes_for_news(
                {"title": str(it.get("title") or ""), "summary": str(it.get("reason") or "")},
                clusters,
                limit=2,
            ),
        }
        for it in raw_aihot_items
        if isinstance(it, dict)
    ]
    briefings = [
        {
            "id": "daily_reading",
            "title": "每日精选研读",
            "badge": f"{len(daily_items)} 条精选" if daily_items else "待更新",
            "summary": (
                daily_items[0]["reason"]
                if daily_items
                else "当前时段暂无新增精选研读，点击下方热点主线查看产业链拆解。"
            ),
            "items": daily_items,
            "href": None,
        },
        {
            "id": "aihot",
            "title": "AIHOT 科技热点",
            "badge": (
                string(aihot_summary.get("daily_date"), 20)[-5:]
                if aihot_ready and aihot_summary and aihot_summary.get("daily_date")
                else ("实时" if aihot_ready else "可配置")
            ),
            "summary": (
                string(aihot_summary.get("summary"), 200)
                if aihot_ready and aihot_summary
                else "AI 频道已聚合算力/光模块/存储/机器人主线；直连 aihot.news 后自动同步 AI 日报与 Top 10 热点。"
            ),
            "items": aihot_items,
            "mode": aihot_mode,
            "daily_date": (
                aihot_summary.get("daily_date") if aihot_ready and aihot_summary else None
            ),
            "href": (
                None
                if aihot_mode == "remote_mcp"
                else ("#/aihot/daily" if aihot_ready else "#/aihot/manage")
            ),
        },
        {
            "id": "challenges_potential",
            "title": "反证与潜在催化",
            "badge": f"{len(challenges)} 反证 · {len(potentials)} 催化",
            "summary": (
                (challenges[0]["title"] if challenges else potentials[0]["title"])
                if (challenges or potentials)
                else "当前暂无显著反证或潜在催化告警。"
            ),
            "items": [*challenges, *potentials],
            "href": None,
        },
    ]

    return {
        "as_of": stamp(payload.get("as_of")),
        "retrieved_at": now_iso,
        "cache_stale": Boolean_or_false(payload.get("cache_stale")),
        "source_label": "Golddata 主线研判 · 国盛拥挤度 · 财联社实时脉冲",
        "channels": channel_summaries,
        "briefings": briefings,
        "clusters": clusters,
        "local_hot_status": local_hot_status or {"state": "disabled"},
        "aihot_status": {
            "available": aihot_ready,
            "mode": aihot_mode,
            "daily_date": (
                aihot_summary.get("daily_date") if aihot_ready and aihot_summary else None
            ),
            "source_url": (
                aihot_summary.get("source_url") if aihot_ready and aihot_summary else None
            ),
        },
        "quant_enrichment_ready": bool(quant_industries),
    }


def Boolean_or_false(value: Any) -> bool:
    return value is True


def _extract_cached_discovery_flashes(research: Any) -> list[dict[str, Any]]:
    """Read recent (<24h) flashes from discovery in-memory cache with zero network I/O."""
    disc = getattr(research, "discovery", None)
    feeds = getattr(disc, "_feeds", None)
    if not isinstance(feeds, dict) or not feeds:
        return []
    cutoff_iso = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
    latest_items: list[dict[str, Any]] = []
    for entry in reversed(list(feeds.values())):
        pub = entry.get("public") if isinstance(entry, dict) else None
        if not isinstance(pub, dict):
            continue
        news_items = pub.get("news") or pub.get("news_items") or pub.get("themes")
        if isinstance(news_items, list) and news_items:
            for row in news_items:
                if not isinstance(row, dict):
                    continue
                if row.get("source_kind") == "event":
                    continue
                ts = row.get("published_at")
                if ts is None or (isinstance(ts, str) and ts >= cutoff_iso):
                    latest_items.append(row)
            break
    return latest_items[:180]


def _extract_rows_from_datahub_result(
    datahub: Any, scope: str, res: dict[str, Any]
) -> list[dict[str, Any]]:
    if not isinstance(res, dict) or not res.get("data_success"):
        return []
    rows = res.get("rows")
    if isinstance(rows, list):
        return [r for r in rows if isinstance(r, dict)]
    sample = res.get("sample")
    dataset_id = res.get("dataset_id")
    if isinstance(dataset_id, str) and dataset_id and hasattr(datahub, "rows"):
        try:
            page = datahub.rows(scope, dataset_id, 0, 60)
            items = page.get("items") if isinstance(page, dict) else None
            if isinstance(items, list):
                return [r for r in items if isinstance(r, dict)]
        except Exception as exc:  # noqa: BLE001
            log.debug("hot_insights_datahub_rows_skipped", error_type=type(exc).__name__)
    if isinstance(sample, list):
        return [r for r in sample if isinstance(r, dict)]
    return []


class HotInsightsCache:
    """Per-app bounded cache for Hot Insights with Guosheng quant temp & AIHOT remote."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._cached: dict[str, Any] | None = None
        self._cached_at: float = 0.0
        self._quant_industries: dict[str, dict[str, Any]] = {}
        self._quant_cached_at: float = 0.0

    def peek_clusters(self) -> list[dict[str, Any]]:
        """Non-blocking read of currently cached clusters for Discovery→Hot linking."""
        if not self._cached:
            return []
        clusters = self._cached.get("clusters")
        return list(clusters) if isinstance(clusters, list) else []

    def find_cluster(self, theme_id: str) -> dict[str, Any] | None:
        for cluster in self.peek_clusters():
            if cluster.get("id") == theme_id:
                return copy.deepcopy(cluster)
        return None

    async def _load_quant_industries(self, research: Any) -> dict[str, dict[str, Any]]:
        now_mono = time.monotonic()
        if self._quant_industries and now_mono - self._quant_cached_at < QUANT_CACHE_SECONDS:
            return self._quant_industries
        datahub = getattr(research, "datahub", None)
        if datahub is None or not hasattr(datahub, "query_system"):
            return self._quant_industries
        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "get_quant_portfolios_signals",
                    {"view": "industry_citic_latest", "limit": 60},
                    refresh=False,
                ),
                timeout=8.0,
            )
            rows = _extract_rows_from_datahub_result(datahub, "discovery", res)
            mapping: dict[str, dict[str, Any]] = {}
            for row in rows:
                name = string(row.get("display_name"), 40).strip()
                if name:
                    mapping[name] = row
            if mapping:
                self._quant_industries = mapping
                self._quant_cached_at = time.monotonic()
                log.info("hot_insights_quant_industries_loaded", count=len(mapping))
        except Exception as exc:  # noqa: BLE001
            log.debug("hot_insights_quant_industries_skipped", error_type=type(exc).__name__)
        return self._quant_industries

    async def get(
        self, research: Any, hot_service: Any = None, *, refresh: bool = False
    ) -> dict[str, Any]:
        async with self._lock:
            now_mono = time.monotonic()
            if (
                self._cached is not None
                and not refresh
                and now_mono - self._cached_at < CACHE_SECONDS
            ):
                # Re-attach fresh in-memory discovery flashes even on cached hits
                cached_copy = copy.deepcopy(self._cached)
                recent_news = _extract_cached_discovery_flashes(research)
                if recent_news:
                    for cluster in cached_copy.get("clusters") or []:
                        flashes = _match_flashes_for_cluster(
                            str(cluster.get("name") or ""),
                            cluster.get("match_keywords") or [],
                            cluster.get("beneficiaries") or [],
                            recent_news,
                        )
                        cluster["recent_flashes"] = flashes
                        cluster["recent_flash_count"] = len(flashes)
                return cached_copy

            local_status: dict[str, Any] = {"state": "disabled"}
            datahub = getattr(research, "datahub", None)
            if hot_service is not None:
                try:
                    local_status = await hot_service.call("status")
                except Exception as exc:  # noqa: BLE001
                    log.warning("hot_insights_local_status_failed", error_type=type(exc).__name__)

            aihot_summary: dict[str, Any] | None = None
            ai_news_svc = getattr(research, "ai_news", None)
            if ai_news_svc is not None and hasattr(ai_news_svc, "status"):
                try:
                    st = ai_news_svc.status()
                    if isinstance(st, dict) and st.get("configured"):
                        aihot_summary = {
                            "available": True,
                            "mode": "local",
                            "summary": "AIHOT 自主资讯服务已就绪，点击可直达 AI 日报/周报/话题榜。",
                        }
                except Exception as exc:  # noqa: BLE001
                    log.warning("hot_insights_aihot_status_failed", error_type=type(exc).__name__)

            async def _fetch_remote_aihot() -> dict[str, Any] | None:
                if (
                    aihot_summary is not None
                    or datahub is None
                    or not AihotRemoteClient.is_enabled()
                ):
                    return aihot_summary
                try:
                    return await asyncio.wait_for(
                        get_remote_aihot_client().summary(refresh=refresh), timeout=10.0
                    )
                except Exception as exc:  # noqa: BLE001
                    log.debug("hot_insights_remote_aihot_skipped", error_type=type(exc).__name__)
                    return None

            aihot_summary, quant_industries = await asyncio.gather(
                _fetch_remote_aihot(),
                self._load_quant_industries(research),
            )
            recent_news = _extract_cached_discovery_flashes(research)

            def _latest_disk_overview() -> dict[str, Any] | None:
                snapshots = getattr(datahub, "snapshots", None)
                if datahub is None or snapshots is None or not hasattr(snapshots, "ids"):
                    return None
                candidates: list[tuple[str, str]] = []
                try:
                    for did in snapshots.ids("discovery"):
                        try:
                            meta = snapshots.detail("discovery", did)
                        except Exception as meta_exc:  # noqa: BLE001
                            log.debug(
                                "hot_insights_snapshot_detail_skipped",
                                error_type=type(meta_exc).__name__,
                            )
                            continue
                        if (
                            meta.get("provider") != "ext_golddata_intel"
                            or meta.get("status") not in {"snapshot", "complete"}
                            or int(meta.get("row_count") or 0) < 1
                        ):
                            continue
                        params = (meta.get("query") or {}).get("parameters") or {}
                        if params.get("dataset") != "overview":
                            continue
                        candidates.append((str(meta.get("retrieved_at") or ""), str(did)))
                    candidates.sort(reverse=True)
                    for _, ds_id in candidates[:5]:
                        try:
                            page = datahub.rows("discovery", ds_id, 0, 1)
                            items = page.get("items") if isinstance(page, dict) else None
                            if (
                                isinstance(items, list)
                                and items
                                and isinstance(items[0], dict)
                                and isinstance(items[0].get("trading"), list)
                                and items[0]["trading"]
                            ):
                                return items[0]
                        except Exception as row_exc:  # noqa: BLE001
                            log.debug(
                                "hot_insights_snapshot_row_skipped",
                                error_type=type(row_exc).__name__,
                            )
                            continue
                except Exception as disk_exc:  # noqa: BLE001
                    log.warning(
                        "hot_insights_disk_fallback_failed",
                        error_type=type(disk_exc).__name__,
                    )
                return None

            async def _load_overview(force_refresh: bool) -> dict[str, Any]:
                if datahub is not None and hasattr(datahub, "query_system"):
                    res = await datahub.query_system(
                        "discovery",
                        "get_intel_feed",
                        {"feed": "overview", "impact": "medium_high"},
                        refresh=force_refresh,
                    )
                    if res.get("data_success"):
                        meta = res.get("provider_metadata") or {}
                        payload = meta.get("payload")
                        if isinstance(payload, dict):
                            return payload
                        dataset_id = res.get("dataset_id")
                        if isinstance(dataset_id, str) and dataset_id:
                            if hasattr(datahub, "rows"):
                                page = datahub.rows("discovery", dataset_id, 0, 1)
                                items = page.get("items") if isinstance(page, dict) else None
                                if isinstance(items, list) and items and isinstance(items[0], dict):
                                    return items[0]
                            raw_rows = datahub.snapshots.read("discovery", dataset_id, "rows.json")
                            rows = json.loads(raw_rows)
                            if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                                return rows[0]
                return await research.discovery.reader(
                    "/intelligence", {"impact": "medium_high", "view": "compact"}
                )

            try:
                payload = await _load_overview(refresh)
                result = build_hot_insights(
                    payload,
                    aihot_summary=aihot_summary,
                    local_hot_status=local_status,
                    quant_industries=quant_industries,
                    recent_news=recent_news,
                )
                if not result["clusters"] and not refresh:
                    payload = await _load_overview(True)
                    result = build_hot_insights(
                        payload,
                        aihot_summary=aihot_summary,
                        local_hot_status=local_status,
                        quant_industries=quant_industries,
                        recent_news=recent_news,
                    )
                if not result["clusters"]:
                    disk_payload = _latest_disk_overview()
                    if disk_payload is not None:
                        result = build_hot_insights(
                            disk_payload,
                            aihot_summary=aihot_summary,
                            local_hot_status=local_status,
                            quant_industries=quant_industries,
                            recent_news=recent_news,
                        )
                        result["cache_stale"] = True
                if result["clusters"]:
                    self._cached = result
                    self._cached_at = time.monotonic()
                log.info("hot_insights_built", clusters=len(result["clusters"]))
                return copy.deepcopy(result)
            except Exception as exc:  # noqa: BLE001
                log.warning("hot_insights_fetch_failed", error_type=type(exc).__name__)
                if self._cached is not None:
                    fallback = copy.deepcopy(self._cached)
                    fallback["cache_stale"] = True
                    return fallback
                disk_payload = _latest_disk_overview()
                if disk_payload is not None:
                    result = build_hot_insights(
                        disk_payload,
                        aihot_summary=aihot_summary,
                        local_hot_status=local_status,
                        quant_industries=quant_industries,
                        recent_news=recent_news,
                    )
                    result["cache_stale"] = True
                    self._cached = result
                    self._cached_at = time.monotonic()
                    return copy.deepcopy(result)
                if refresh:
                    try:
                        payload = await _load_overview(False)
                        result = build_hot_insights(
                            payload,
                            aihot_summary=aihot_summary,
                            local_hot_status=local_status,
                            quant_industries=quant_industries,
                            recent_news=recent_news,
                        )
                        if result["clusters"]:
                            result["cache_stale"] = True
                            return result
                    except Exception as fallback_exc:  # noqa: BLE001
                        log.warning(
                            "hot_insights_cache_fallback_failed",
                            error_type=type(fallback_exc).__name__,
                        )
                return build_hot_insights(
                    {
                        "trading": [],
                        "reading": [],
                        "daily_reading": {},
                        "challenges": [],
                        "potential": [],
                    },
                    aihot_summary=aihot_summary,
                    local_hot_status=local_status,
                    quant_industries=quant_industries,
                    recent_news=recent_news,
                )


def is_quiet_hours_failure(exc: BaseException | None, res: dict[str, Any] | None = None) -> bool:
    """Detect Zhiqiu quiet_hours across wrapped exception chains or DataHub result envelopes."""
    if isinstance(res, dict):
        hay = f"{res.get('error', '')} {res.get('failure_code', '')} {res.get('limitations', '')}"
        if "quiet_hours" in hay:
            return True
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        text = f"{cur} {getattr(cur, 'code', '')} {getattr(cur, 'detail', '')}"
        if "quiet_hours" in text or "静默" in text:
            return True
        cur = cur.__cause__ or cur.__context__
    return False


class HotThemeEnrichmentCache:
    """On-demand 60-minute per-theme deep enrichment (Zhiqiu reports/wechat/consensus + Guosheng)."""

    def __init__(self, ttl_seconds: int = ENRICH_CACHE_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._lock = asyncio.Lock()
        self._cache: dict[str, dict[str, Any]] = {}

    async def enrich(
        self,
        research: Any,
        cluster: dict[str, Any],
        *,
        refresh: bool = False,
    ) -> dict[str, Any]:
        theme_id = str(cluster.get("id") or "")
        now_mono = time.monotonic()
        cached = self._cache.get(theme_id)
        if cached is not None and not refresh and now_mono - cached["ts"] < self._ttl:
            return copy.deepcopy(cached["data"])

        async with self._lock:
            now_mono = time.monotonic()
            cached = self._cache.get(theme_id)
            if cached is not None and not refresh and now_mono - cached["ts"] < self._ttl:
                return copy.deepcopy(cached["data"])

            datahub = getattr(research, "datahub", None)
            theme_name = string(cluster.get("name"), 80)
            keywords = cluster.get("match_keywords") or [theme_name]
            query_kw = keywords[0] if keywords else theme_name
            cn_symbols = [
                b["symbol"]
                for b in (cluster.get("beneficiaries") or [])
                if isinstance(b, dict)
                and str(b.get("symbol") or "").endswith((".SH", ".SZ", ".BJ"))
            ][:3]

            reports: list[dict[str, Any]] = []
            transcripts: list[dict[str, Any]] = []
            wechat_articles: list[dict[str, Any]] = []
            consensus_rows: list[dict[str, Any]] = []
            zhiqiu_state = "unavailable"
            zhiqiu_message = "未配置知丘数据源，或当前暂无新增卖方资料。"
            quiet_hours_hit = False

            async def _safe_query(
                tool: str, args: dict[str, Any]
            ) -> tuple[list[dict[str, Any]], str | None]:
                if datahub is None or not hasattr(datahub, "query_system"):
                    return [], "no_datahub"
                try:
                    res = await asyncio.wait_for(
                        datahub.query_system("discovery", tool, args, refresh=refresh),
                        timeout=12.0,
                    )
                    if is_quiet_hours_failure(None, res):
                        return [], "quiet_hours"
                    rows = _extract_rows_from_datahub_result(datahub, "discovery", res)
                    return rows, None
                except Exception as exc:  # noqa: BLE001
                    if is_quiet_hours_failure(exc):
                        return [], "quiet_hours"
                    log.debug(
                        "hot_theme_enrich_tool_skipped",
                        tool=tool,
                        error_type=type(exc).__name__,
                    )
                    return [], type(exc).__name__

            if datahub is not None and hasattr(datahub, "query_system"):
                tasks: list[Any] = [
                    _safe_query(
                        "search_research_reports",
                        {"source": "zhiqiu", "query": query_kw, "limit": 6},
                    ),
                    _safe_query(
                        "search_wechat_articles",
                        {"query": query_kw, "limit": 6},
                    ),
                    _safe_query(
                        "get_earnings_transcript",
                        {"source": "zhiqiu", "query": query_kw, "limit": 5},
                    ),
                ]
                for sym in cn_symbols:
                    tasks.append(
                        _safe_query(
                            "get_stock_consensus",
                            {"asset": sym, "view": "expect", "limit": 3},
                        )
                    )
                results = await asyncio.gather(*tasks)
                rep_rows, rep_err = results[0]
                wx_rows, wx_err = results[1]
                tr_rows, tr_err = results[2]
                cons_results = results[3:]

                errs = [rep_err, wx_err, tr_err, *(e for _, e in cons_results)]
                if any(e == "quiet_hours" for e in errs):
                    quiet_hours_hit = True
                    zhiqiu_state = "quiet_hours"
                    zhiqiu_message = "知丘处于夜间静默保护窗口（22:30–07:30），07:30 自动恢复；当前优先展示缓存快照。"
                elif any(r for r, _ in results):
                    zhiqiu_state = "ready"
                    zhiqiu_message = "已实时同步知丘卖方研报、纪要、公众号与一致预期。"

                for r in rep_rows[:6]:
                    reports.append(
                        {
                            "id": string(r.get("id") or r.get("report_id") or r.get("doc_id"), 80),
                            "title": string(r.get("title") or r.get("report_title"), 220),
                            "broker": string(
                                r.get("broker") or r.get("org_name") or r.get("institution"), 60
                            ),
                            "author": string(r.get("author") or r.get("analysts"), 80),
                            "published_at": string(
                                r.get("publish_time") or r.get("date") or r.get("published_at"), 40
                            ),
                            "summary": string(r.get("summary") or r.get("abstract"), 260),
                            "kind": "卖方研报",
                        }
                    )
                for r in tr_rows[:5]:
                    transcripts.append(
                        {
                            "id": string(r.get("id") or r.get("meeting_id") or r.get("doc_id"), 80),
                            "title": string(r.get("title") or r.get("meeting_title"), 220),
                            "broker": string(
                                r.get("broker") or r.get("company") or r.get("org_name"), 60
                            ),
                            "published_at": string(
                                r.get("publish_time") or r.get("date") or r.get("meeting_date"), 40
                            ),
                            "summary": string(r.get("summary") or r.get("content"), 260),
                            "kind": "调研/业绩纪要",
                        }
                    )
                for r in wx_rows[:6]:
                    wechat_articles.append(
                        {
                            "id": string(r.get("id") or r.get("article_id"), 80),
                            "title": string(r.get("title"), 220),
                            "account": string(
                                r.get("account_name") or r.get("author") or r.get("source"), 60
                            ),
                            "published_at": string(
                                r.get("publish_time") or r.get("published_at") or r.get("date"), 40
                            ),
                            "summary": string(r.get("summary") or r.get("digest"), 260),
                            "url": r.get("url") if isinstance(r.get("url"), str) else None,
                        }
                    )
                for sym, (c_rows, _) in zip(cn_symbols, cons_results, strict=False):
                    for r in c_rows[:2]:
                        consensus_rows.append(
                            {
                                "symbol": sym,
                                "name": string(r.get("stock_name") or r.get("name"), 60) or sym,
                                "broker": string(r.get("broker") or r.get("org_name"), 60),
                                "rating": string(r.get("rating") or r.get("rating_name"), 40),
                                "target_price": _safe_float(r.get("target_price")),
                                "eps_fy1": _safe_float(
                                    r.get("eps_fy1") or r.get("forecast_eps") or r.get("eps")
                                ),
                                "published_at": string(r.get("publish_time") or r.get("date"), 40),
                                "title": string(r.get("title") or r.get("summary"), 160),
                            }
                        )

            # If quiet_hours hit and we had previous cached data, serve stale cache with banner
            if quiet_hours_hit and cached is not None:
                stale_data = copy.deepcopy(cached["data"])
                stale_data["stale"] = True
                stale_data["zhiqiu_status"] = {
                    "state": "quiet_hours",
                    "message": zhiqiu_message,
                }
                return stale_data

            payload = {
                "theme_id": theme_id,
                "theme_name": theme_name,
                "query_keyword": query_kw,
                "retrieved_at": datetime.now(UTC).isoformat(),
                "stale": False,
                "zhiqiu_status": {"state": zhiqiu_state, "message": zhiqiu_message},
                "quant_stage": cluster.get("trading_stage"),
                "sell_side_reports": [*reports, *transcripts],
                "reports": reports,
                "transcripts": transcripts,
                "wechat_articles": wechat_articles,
                "consensus": consensus_rows,
            }
            if zhiqiu_state == "ready" or cached is None:
                self._cache[theme_id] = {"ts": time.monotonic(), "data": payload}
            return copy.deepcopy(payload)


def list_tracked_themes(
    research: Any, clusters: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    store = getattr(research, "store", None)
    if store is None or not isinstance(getattr(store, "data", None), dict):
        return []
    raw = store.data.get("hot_tracked_themes")
    if not isinstance(raw, dict):
        return []
    cluster_by_id = {c["id"]: c for c in (clusters or []) if isinstance(c, dict) and c.get("id")}
    items: list[dict[str, Any]] = []
    for theme_id, rec in raw.items():
        if not isinstance(rec, dict):
            continue
        live = cluster_by_id.get(theme_id)
        base_r5 = _safe_float(rec.get("baseline_return_5d"))
        curr_r5 = _safe_float((live.get("market") or {}).get("return_5d")) if live else None
        base_docs = int(rec.get("baseline_doc_count") or 0)
        curr_docs = int(live.get("doc_count") or 0) if live else base_docs
        delta_docs = max(0, curr_docs - base_docs)
        delta_r5 = (
            round(curr_r5 - base_r5, 2) if curr_r5 is not None and base_r5 is not None else None
        )
        items.append(
            {
                "theme_id": theme_id,
                "name": string(rec.get("name"), 160),
                "added_at": rec.get("added_at"),
                "last_viewed_at": rec.get("last_viewed_at"),
                "baseline_return_5d": base_r5,
                "baseline_doc_count": base_docs,
                "current_return_5d": curr_r5,
                "delta_return_5d": delta_r5,
                "delta_doc_count": delta_docs,
                "current_stage": live.get("trading_stage") if live else None,
                "beneficiaries": rec.get("beneficiaries") or [],
                "milestones": rec.get("milestones") or [],
                "note": string(rec.get("note"), 300),
            }
        )
    items.sort(key=lambda x: x.get("added_at") or "", reverse=True)
    return items


def save_tracked_theme(research: Any, payload: dict[str, Any]) -> dict[str, Any]:
    store = research.store
    table = store.data.setdefault("hot_tracked_themes", {})
    if not isinstance(table, dict):
        table = {}
        store.data["hot_tracked_themes"] = table
    theme_id = string(payload.get("theme_id"), 120).strip()
    now_iso = datetime.now(UTC).isoformat()
    existing = table.get(theme_id)
    if not isinstance(existing, dict):
        existing = {}
    record = {
        "theme_id": theme_id,
        "name": string(payload.get("name") or existing.get("name"), 160),
        "added_at": existing.get("added_at") or now_iso,
        "last_viewed_at": now_iso,
        "baseline_return_5d": (
            existing.get("baseline_return_5d")
            if existing.get("baseline_return_5d") is not None
            else _safe_float(payload.get("baseline_return_5d"))
        ),
        "baseline_doc_count": (
            int(existing["baseline_doc_count"])
            if "baseline_doc_count" in existing
            else int(payload.get("baseline_doc_count") or 0)
        ),
        "beneficiaries": list(payload.get("beneficiaries") or existing.get("beneficiaries") or [])[
            :8
        ],
        "milestones": list(payload.get("milestones") or existing.get("milestones") or [])[:6],
        "note": string(
            payload.get("note") if payload.get("note") is not None else existing.get("note"), 300
        ),
    }
    table[theme_id] = record
    store.save()
    log.info("hot_theme_tracked", theme_id=theme_id)
    return copy.deepcopy(record)


def delete_tracked_theme(research: Any, theme_id: str) -> bool:
    store = research.store
    table = store.data.get("hot_tracked_themes")
    if isinstance(table, dict) and theme_id in table:
        table.pop(theme_id, None)
        store.save()
        log.info("hot_theme_untracked", theme_id=theme_id)
        return True
    return False
