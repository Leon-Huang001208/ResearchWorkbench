"""Unified Financial & Event Calendar aggregator for Page 4 (#/intel/timeline)."""

from __future__ import annotations

import asyncio
import calendar as py_calendar
import copy
import json
import re
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from core.observability import get_logger

from .calendar_sources import (
    CalendarUserStore,
    _cache_dir_from_research,
    _extract_watchlist_sets,
    compute_surprise_direction,
    curated_major_event_items,
    fetch_baidu_calendar,
    fetch_cls_calendar,
    fetch_eastmoney_calendar,
    fetch_public_holidays_cn_us_hk,
)
from .discovery.sources import safe_url, string

log = get_logger(__name__)
CACHE_SECONDS = 120
BEIJING_OFFSET = timedelta(hours=8)

_WEEKDAY_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_CN_ASSET_RE = re.compile(r"^\d{6}\.(?:SH|SZ|BJ)$", re.IGNORECASE)

_CURRENCY_REGION: dict[str, tuple[str, str]] = {
    "USD": ("US", "美国"),
    "CNY": ("CN", "中国"),
    "CNH": ("CN", "中国"),
    "EUR": ("EU", "欧元区"),
    "JPY": ("JP", "日本"),
    "GBP": ("GB", "英国"),
    "HKD": ("HK", "中国香港"),
    "AUD": ("GLOBAL", "澳洲"),
    "CAD": ("GLOBAL", "加拿大"),
    "CHF": ("EU", "瑞士"),
    "NZD": ("GLOBAL", "新西兰"),
}

_MARKET_REGION: dict[str, tuple[str, str]] = {
    "US": ("US", "美国"),
    "CN": ("CN", "中国"),
    "HK": ("HK", "中国香港"),
    "EU": ("EU", "欧元区"),
    "JP": ("JP", "日本"),
    "GB": ("GB", "英国"),
}

_OFFICIAL_LABELS: dict[str, tuple[str, str, str, str]] = {
    "fed_fomc": ("美联储 FOMC 议息会议", "US", "美国", "high"),
    "bls_cpi": ("美国 CPI 通胀数据发布", "US", "美国", "high"),
    "bls_jobs": ("美国非农就业报告发布", "US", "美国", "high"),
}

_OFFICIAL_URLS: dict[str, str] = {
    "fed_fomc": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
    "bls_cpi": "https://www.bls.gov/schedule/news_release/cpi.htm",
    "bls_jobs": "https://www.bls.gov/schedule/news_release/empsit.htm",
}

_MACRO_TITLE_ZH: dict[str, str] = {
    "cpi m/m": "CPI 环比",
    "cpi y/y": "CPI 同比",
    "core cpi m/m": "核心 CPI 环比",
    "core cpi y/y": "核心 CPI 同比",
    "cpi flash estimate y/y": "CPI 初值同比",
    "core cpi flash estimate y/y": "核心 CPI 初值同比",
    "ppi m/m": "PPI 环比",
    "ppi y/y": "PPI 同比",
    "core ppi m/m": "核心 PPI 环比",
    "core pce price index m/m": "核心 PCE 物价环比",
    "core pce price index y/y": "核心 PCE 物价同比",
    "non-farm employment change": "非农就业人数变动",
    "adp non-farm employment change": "ADP 就业人数变动",
    "unemployment rate": "失业率",
    "unemployment claims": "初请失业金人数",
    "initial jobless claims": "初请失业金人数",
    "average hourly earnings m/m": "平均时薪环比",
    "average cash earnings y/y": "平均现金收入同比",
    "jolts job openings": "JOLTS 职位空缺",
    "federal funds rate": "美联储利率决议",
    "fomc statement": "FOMC 货币政策声明",
    "fomc press conference": "FOMC 新闻发布会",
    "fomc economic projections": "FOMC 经济预期点阵图",
    "fomc meeting minutes": "FOMC 会议纪要",
    "main refinancing rate": "欧央行主要再融资利率",
    "ecb press conference": "欧央行新闻发布会",
    "monetary policy statement": "央行货币政策声明",
    "monetary policy summary": "货币政策纪要",
    "official bank rate": "英国央行基准利率",
    "mpc official bank rate votes": "英央行利率投票比",
    "boj policy rate": "日本央行利率决议",
    "boj press conference": "日本央行新闻发布会",
    "snb policy rate": "瑞士央行利率决议",
    "snb monetary policy assessment": "瑞士央行货币政策评估",
    "snb press conference": "瑞士央行新闻发布会",
    "cash rate": "央行基准利率决议",
    "rba rate statement": "澳联储利率声明",
    "overnight rate": "央行隔夜利率决议",
    "boc rate statement": "加拿大央行利率声明",
    "gdp q/q": "GDP 季率",
    "gdp m/m": "GDP 月率",
    "advance gdp q/q": "GDP 初值季率",
    "prelim gdp q/q": "GDP 修正值季率",
    "final gdp q/q": "GDP 终值季率",
    "final gdp price index y/y": "GDP 平减指数终值同比",
    "retail sales m/m": "零售销售环比",
    "core retail sales m/m": "核心零售销售环比",
    "brc retail sales monitor y/y": "BRC 零售销售同比",
    "ism manufacturing pmi": "ISM 制造业 PMI",
    "ism services pmi": "ISM 服务业 PMI",
    "flash manufacturing pmi": "制造业 PMI 初值",
    "flash services pmi": "服务业 PMI 初值",
    "industrial production m/m": "工业产出环比",
    "manufacturing sales q/q": "制造业销售季率",
    "household spending y/y": "家庭支出同比",
    "bank lending y/y": "银行贷款同比",
    "consumer credit m/m": "消费信贷环比",
    "current account": "经常帐",
    "trade balance": "贸易帐",
    "crude oil inventories": "EIA 原油库存",
    "natural gas storage": "EIA 天然气库存",
    "prelim uom consumer sentiment": "密歇根消费者信心初值",
    "revised uom consumer sentiment": "密歇根消费者信心终值",
    "cb consumer confidence": "谘商会消费者信心",
    "nab business confidence": "NAB 商业景气指数",
    "german ifo business climate": "德国 Ifo 商业景气指数",
    "zew economic sentiment": "ZEW 经济景气指数",
    "10-y bond auction": "10 年期国债拍卖",
    "30-y bond auction": "30 年期国债拍卖",
    "building permits": "营建许可",
    "housing starts": "新屋开工",
    "existing home sales": "成屋销售",
    "new home sales": "新屋销售",
    "durable goods orders m/m": "耐用品订单环比",
    "core durable goods orders m/m": "核心耐用品订单环比",
    "empire state manufacturing index": "纽约联储制造业指数",
    "philly fed manufacturing index": "费城联储制造业指数",
    "adp weekly employment change": "ADP 周度就业人数变动",
    "api weekly statistical bulletin": "API 原油周度库存报告",
    "boc press conference": "加拿大央行新闻发布会",
    "bsi manufacturing index": "BSI 制造业景气指数",
    "building permits m/m": "营建许可环比",
    "businessnz manufacturing index": "新西兰制造业 PMI",
    "cb leading index m/m": "谘商会领先指标环比",
    "construction output m/m": "建筑产出环比",
    "consumer inflation expectations": "消费者通胀预期",
    "ecofin meetings": "欧盟财长会议",
    "economy watchers sentiment": "经济观察家前景指数",
    "eurogroup meetings": "欧元集团会议",
    "federal budget balance": "联邦预算平衡",
    "final employment change q/q": "就业人数终值季率",
    "final wholesale inventories m/m": "批发库存终值环比",
    "foreign currency reserves": "外汇储备",
    "french final cpi m/m": "法国 CPI 终值环比",
    "french trade balance": "法国贸易帐",
    "german factory orders m/m": "德国工厂订单环比",
    "german final cpi m/m": "德国 CPI 终值环比",
    "german industrial production m/m": "德国工业产出环比",
    "german trade balance": "德国贸易帐",
    "goods trade balance": "商品贸易帐",
    "index of services 3m/3m": "服务业产出 3 个月环比",
    "italian bank holiday": "意大利银行休市",
    "italian industrial production m/m": "意大利工业产出环比",
    "italian quarterly unemployment rate": "意大利季度失业率",
    "leading indicators": "领先指标",
    "lloyds hpi m/m": "劳埃德房价指数环比",
    "m2 money stock y/y": "M2 货币供应量同比",
    "m2 money supply y/y": "M2 货币供应量同比",
    "manufacturing production m/m": "制造业产出环比",
    "mid-year economic and fiscal outlook": "年中经济与财政展望",
    "nfib small business index": "NFIB 中小企业乐观指数",
    "new loans": "新增人民币贷款",
    "official cash rate": "官方现金利率决议",
    "prelim machine tool orders y/y": "机床订单初值同比",
    "rba press conference": "澳联储新闻发布会",
    "rbnz monetary policy statement": "新西兰联储货币政策声明",
    "rbnz press conference": "新西兰联储新闻发布会",
    "rbnz rate statement": "新西兰联储利率声明",
    "rics house price balance": "RICS 房价平衡指数",
    "revised gdp q/q": "GDP 修正值季率",
    "revised nonfarm productivity q/q": "非农生产力修正值季率",
    "revised unit labor costs q/q": "单位劳动力成本修正值季率",
    "sentix investor confidence": "Sentix 投资者信心指数",
    "usd-denominated trade balance": "美元计价贸易帐",
    "visitor arrivals m/m": "入境游客人数环比",
}

_SPEECH_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^fomc member (.+?) speaks$", re.IGNORECASE), "美联储官员 {name} 讲话"),
    (re.compile(r"^fed chair (.+?) speaks$", re.IGNORECASE), "美联储主席 {name} 讲话"),
    (
        re.compile(r"^ecb president(?:-designate)? (.+?) speaks$", re.IGNORECASE),
        "欧央行行长 {name} 讲话",
    ),
    (re.compile(r"^boe gov (.+?) speaks$", re.IGNORECASE), "英国央行行长 {name} 讲话"),
    (re.compile(r"^mpc member (.+?) speaks$", re.IGNORECASE), "英国央行委员 {name} 讲话"),
    (re.compile(r"^treasury sec (.+?) speaks$", re.IGNORECASE), "美国财长 {name} 讲话"),
    (
        re.compile(r"^german buba president (.+?) speaks$", re.IGNORECASE),
        "德国央行行长 {name} 讲话",
    ),
)


def _localize_macro_title(raw_title: str) -> tuple[str, str | None]:
    clean = raw_title.strip()
    if not clean or any("\u4e00" <= ch <= "\u9fff" for ch in clean):
        return clean, None
    key = clean.lower()
    if key in _MACRO_TITLE_ZH:
        return _MACRO_TITLE_ZH[key], clean
    for prefix in ("us ", "uk ", "eu ", "cn ", "jp "):
        if key.startswith(prefix) and key[len(prefix) :] in _MACRO_TITLE_ZH:
            return _MACRO_TITLE_ZH[key[len(prefix) :]], clean
    for pat, template in _SPEECH_PATTERNS:
        m = pat.match(clean)
        if m:
            return template.format(name=m.group(1).strip()), clean
    return clean, None


def beijing_today() -> date:
    return (datetime.now(UTC) + BEIJING_OFFSET).date()


def parse_week_anchor(raw: str | None, *, fallback: date | None = None) -> date:
    base = fallback or beijing_today()
    text = string(raw, 20).strip()
    if text:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass
    return base


def week_bounds(anchor: date) -> tuple[date, date]:
    monday = anchor - timedelta(days=anchor.weekday())
    return monday, monday + timedelta(days=6)


def month_grid_bounds(anchor: date) -> tuple[date, date, date, date]:
    """Return (grid_start_mon, grid_end_sun, month_first, month_last)."""
    month_first = anchor.replace(day=1)
    last_dom = py_calendar.monthrange(anchor.year, anchor.month)[1]
    month_last = anchor.replace(day=last_dom)
    grid_start = month_first - timedelta(days=month_first.weekday())
    grid_end = month_last + timedelta(days=6 - month_last.weekday())
    return grid_start, grid_end, month_first, month_last


def _enrich_unified_fields(
    item: dict[str, Any],
    *,
    bookmarked_ids: set[str],
    now_bj: datetime,
) -> dict[str, Any]:
    """Guarantee every item has unified fields for the revamped Calendar UI."""
    cat = str(item.get("category") or "macro")
    if cat == "exchange":
        cat = "holidays"
        item["category"] = "holidays"
    if not item.get("sub_category"):
        item["sub_category"] = (
            "节假休市"
            if cat == "holidays"
            else "财报" if cat == "company" else "产业大会" if cat == "events" else "宏观数据"
        )
    if not item.get("kind_badge"):
        item["kind_badge"] = (
            "休市"
            if cat == "holidays"
            else "公司" if cat == "company" else "活动" if cat == "events" else "宏观"
        )
    if cat == "macro":
        if not item.get("surprise_direction"):
            item["surprise_direction"] = compute_surprise_direction(
                item.get("actual"), item.get("forecast"), item.get("previous")
            )
        if not item.get("metric_primary"):
            item["metric_primary"] = item.get("actual") or "待公布"
        if not item.get("metric_secondary"):
            if item.get("forecast"):
                item["metric_secondary"] = f"预期 {item['forecast']}"
            elif item.get("previous"):
                item["metric_secondary"] = f"前值 {item['previous']}"
            else:
                item["metric_secondary"] = ""
    else:
        item.setdefault("surprise_direction", "flat")
        if not item.get("metric_primary"):
            item["metric_primary"] = (
                item.get("stock_code")
                or item.get("sector_tag")
                or item.get("holiday_badge")
                or item.get("kind_badge")
                or ""
            )
        item.setdefault("metric_secondary", "")

    # Imminent countdown label for today's unreleased timed items (e.g. "2h 后" / "45m 后")
    item["imminent_label"] = ""
    if (
        cat == "macro"
        and item.get("date") == now_bj.date().isoformat()
        and not item.get("actual")
        and isinstance(item.get("time_label"), str)
        and len(item["time_label"]) == 5
        and ":" in item["time_label"]
    ):
        try:
            hh, mm = int(item["time_label"][:2]), int(item["time_label"][3:5])
            target_dt = now_bj.replace(hour=hh, minute=mm, second=0, microsecond=0)
            diff_min = int((target_dt - now_bj).total_seconds() // 60)
            if 0 < diff_min <= 720:
                if diff_min >= 60:
                    item["imminent_label"] = f"{diff_min // 60}h 后"
                else:
                    item["imminent_label"] = f"{diff_min}m 后"
        except ValueError:
            pass

    item["bookmarked"] = str(item.get("id") or "") in bookmarked_ids or bool(item.get("bookmarked"))
    item.setdefault("is_custom", False)
    item.setdefault("holiday_badge", "")
    item.setdefault("sector_tag", "")
    return item


def _normalize_importance(raw: Any, title: str = "") -> str:
    text = string(raw, 30).strip().lower()
    if text in {"high", "3", "red", "critical"}:
        return "high"
    if text in {"medium", "2", "orange", "moderate"}:
        return "medium"
    if text in {"low", "1", "yellow", "holiday"}:
        return "low"
    upper = title.upper()
    if any(
        k in upper
        for k in (
            "FOMC",
            "CPI",
            "NON-FARM",
            "PAYROLL",
            "GDP",
            "RATE DECISION",
            "央行",
            "降准",
            "议息",
            "年报",
        )
    ):
        return "high"
    return "medium"


def _extract_time_label(raw_iso: str | None) -> str:
    text = string(raw_iso, 40).strip()
    if not text:
        return "全天"
    if "T" in text:
        try:
            dt = datetime.fromisoformat(text)
            bj = dt.astimezone(UTC) + BEIJING_OFFSET
            return bj.strftime("%H:%M")
        except ValueError:
            pass
    if len(text) >= 16 and text[10] in {" ", "T"}:
        return text[11:16]
    return "全天"


def _normalize_forexfactory_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:200]):
        if not isinstance(row, dict):
            continue
        day = string(row.get("date") or row.get("occurrence_start"), 20).strip()[:10]
        title = string(row.get("title"), 220).strip()
        if not day or len(day) != 10 or not title:
            continue
        currency = string(row.get("currency") or row.get("country"), 16).strip().upper()
        region, region_label = _CURRENCY_REGION.get(currency, ("GLOBAL", currency or "全球"))
        imp = _normalize_importance(row.get("impact"), title)
        scheduled_at = string(row.get("scheduled_at"), 40)
        zh_title, orig_title = _localize_macro_title(title)
        prev_v = string(row.get("previous"), 40) or None
        fcst_v = string(row.get("forecast"), 40) or None
        act_v = string(row.get("actual"), 40) or None
        summary_parts: list[str] = []
        if prev_v:
            summary_parts.append(f"前值 {prev_v}")
        if fcst_v:
            summary_parts.append(f"市场预期 {fcst_v}")
        if act_v:
            summary_parts.append(f"最新公布 {act_v}")
        summary_text = (
            " · ".join(summary_parts) + "，重点观察实际公布值与预期差。" if summary_parts else ""
        )
        items.append(
            {
                "id": f"ff:{day}:{idx}:{currency}",
                "date": day,
                "end_date": None,
                "time_label": _extract_time_label(scheduled_at),
                "title": zh_title,
                "original_title": orig_title,
                "category": "macro",
                "category_label": "宏观数据",
                "region": region,
                "region_label": region_label,
                "currency": currency,
                "importance": imp,
                "previous": prev_v,
                "forecast": fcst_v,
                "actual": act_v,
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "source": "Forex Factory 财经日历",
                "source_url": safe_url(row.get("url")) or "https://www.forexfactory.com/calendar",
                "summary": summary_text,
                "event_study_hint": "可在「事件与日历研究」核验该类宏观发布在 T-5 ~ T+20 窗口内的历史超额收益分布。",
            }
        )
    return items


def _normalize_official_rows(source_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    default_title, region, region_label, imp = _OFFICIAL_LABELS.get(
        source_id, ("宏观官方日程", "US", "美国", "high")
    )
    url = _OFFICIAL_URLS.get(source_id)
    items: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:120]):
        if not isinstance(row, dict):
            continue
        day = string(row.get("date") or row.get("occurrence_start"), 20).strip()[:10]
        if not day or len(day) != 10:
            continue
        end_day = string(row.get("end_date") or row.get("occurrence_end"), 20).strip()[:10] or None
        raw_title = string(row.get("title"), 200).strip()
        title = (
            f"{default_title}（{raw_title}）"
            if raw_title and raw_title.lower() not in default_title.lower()
            else default_title
        )
        items.append(
            {
                "id": f"off:{source_id}:{day}:{idx}",
                "date": day,
                "end_date": end_day if end_day and end_day != day else None,
                "time_label": "官方日程",
                "title": title,
                "category": "macro",
                "category_label": "央行/官方日程",
                "region": region,
                "region_label": region_label,
                "currency": "USD",
                "importance": imp,
                "previous": None,
                "forecast": None,
                "actual": None,
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "source": f"官方发布日历 · {source_id}",
                "source_url": url,
                "summary": (
                    f"官方预定发布/会议日期：{day}"
                    + (f" 至 {end_day}" if end_day and end_day != day else "")
                    + "（公开排期，不含实际结果正文）。"
                ),
                "event_study_hint": "适合结合美债收益率、美元指数及沪深300/纳指开展 T-5 ~ T+20 历史事件研究。",
            }
        )
    return items


def _normalize_watchlist_announcements(
    rows: list[dict[str, Any]], *, asset: str, stock_name: str
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        art_code = string(row.get("art_code"), 80).strip()
        title = string(row.get("title") or row.get("title_ch"), 240).strip()
        raw_time = string(row.get("display_time") or row.get("notice_date"), 40).strip()
        day = raw_time[:10]
        if not art_code or not title or len(day) != 10:
            continue
        codes = row.get("codes")
        if not isinstance(codes, list):
            codes = []
        first_code = codes[0] if codes and isinstance(codes[0], dict) else {}
        sname = string(first_code.get("short_name"), 60) or stock_name
        cols = row.get("columns")
        if not isinstance(cols, list):
            cols = []
        col_label = " · ".join(
            string(c.get("column_name"), 40)
            for c in cols[:2]
            if isinstance(c, dict) and c.get("column_name")
        )
        major_kw = (
            "年度报告",
            "半年度报告",
            "季度报告",
            "业绩",
            "分红",
            "分配",
            "股东大会",
            "异常波动",
            "回购",
            "重组",
        )
        imp = "high" if any(k in f"{title} {col_label}" for k in major_kw) else "medium"
        items.append(
            {
                "id": f"wlann:{art_code}",
                "date": day,
                "end_date": None,
                "time_label": raw_time[11:16] if len(raw_time) >= 16 else "盘后/公告",
                "title": f"{sname or asset}：{title}",
                "category": "company",
                "category_label": "公司大事",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": imp,
                "previous": None,
                "forecast": None,
                "actual": None,
                "is_watchlist": True,
                "stock_code": asset,
                "stock_name": sname,
                "source": f"东方财富公告 · {col_label or '公司披露'}",
                "source_url": f"https://data.eastmoney.com/notices/detail/{asset.split('.')[0]}/{art_code}.html",
                "summary": f"自选标的 {sname or asset} 官方披露事件（{col_label or '公告'}）。",
                "event_study_hint": f"可针对 {asset} 同类公告或财报披露开展历史 T-5 ~ T+20 异常收益回测。",
            }
        )
    return items


def _normalize_timeline_records(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for row in rows[:120]:
        if not isinstance(row, dict):
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict):
            payload = row
        day = string(payload.get("occurrence_start"), 20).strip()[:10]
        title = string(payload.get("title"), 220).strip()
        if not day or len(day) != 10 or not title:
            continue
        raw_cat = string(payload.get("category"), 30).lower()
        category = (
            "exchange"
            if raw_cat == "calendar"
            else "company" if raw_cat in {"earnings", "company", "corporate"} else "macro"
        )
        cat_label = (
            "交易日历"
            if category == "exchange"
            else "公司大事" if category == "company" else "事件时间线"
        )
        markets = payload.get("markets")
        if not isinstance(markets, list):
            markets = []
        first_mkt = string(markets[0], 10).upper() if markets else "GLOBAL"
        region, region_label = _MARKET_REGION.get(first_mkt, ("GLOBAL", "全球"))
        items.append(
            {
                "id": f"tl:{string(row.get('id'), 80)}",
                "date": day,
                "end_date": string(payload.get("occurrence_end"), 20).strip()[:10] or None,
                "time_label": "全天",
                "title": title,
                "category": category,
                "category_label": cat_label,
                "region": region,
                "region_label": region_label,
                "currency": "",
                "importance": _normalize_importance(payload.get("importance"), title),
                "previous": None,
                "forecast": None,
                "actual": None,
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "source": f"本地事件库 · {string(payload.get('admission'), 24) or '候选'}",
                "source_url": safe_url(payload.get("source_url")),
                "summary": string(payload.get("description"), 280) or "本地事件时间线已收录事件。",
                "event_study_hint": "支持直接在事件治理台中确认/冻结并进入「事件与日历研究」。",
            }
        )
    return items


def _latest_disk_calendar_rows(datahub: Any, *, dataset_key: str) -> list[dict[str, Any]]:
    snapshots = getattr(datahub, "snapshots", None)
    if snapshots is None or not hasattr(snapshots, "ids"):
        return []
    best_ts = ""
    best_rows: list[dict[str, Any]] = []
    try:
        sids = list(snapshots.ids("calendar"))
    except Exception as exc:  # noqa: BLE001
        log.debug("calendar_insights_snapshot_ids_failed", error_type=type(exc).__name__)
        return []
    for did in sids:
        try:
            manifest = json.loads(snapshots.read("calendar", did, "manifest.json"))
        except Exception as exc:  # noqa: BLE001
            log.debug("calendar_insights_manifest_skipped", error_type=type(exc).__name__)
            continue
        if not isinstance(manifest, dict):
            continue
        if manifest.get("status") not in {"snapshot", "complete", "partial"}:
            continue
        params = (manifest.get("query") or {}).get("parameters") or {}
        if params.get("dataset") != dataset_key and params.get("source_id") != dataset_key:
            continue
        ts = str(manifest.get("retrieved_at") or "")
        if ts <= best_ts:
            continue
        try:
            parsed = json.loads(snapshots.read("calendar", did, "rows.json"))
            if isinstance(parsed, list) and parsed:
                best_ts = ts
                best_rows = parsed
        except Exception as exc:  # noqa: BLE001
            log.debug("calendar_insights_rows_skipped", error_type=type(exc).__name__)
    return best_rows


def _watchlist_cn_targets(store: Any) -> list[tuple[str, str]]:
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return []
    watchlists = data.get("watchlists")
    iter_wl = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else watchlists if isinstance(watchlists, list) else []
    )
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for wl in iter_wl:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            code = string(entry.get("asset") or entry.get("code"), 32).strip().upper()
            name = string(entry.get("name"), 60).strip()
            if code and code not in seen and _CN_ASSET_RE.fullmatch(code):
                seen.add(code)
                out.append((code, name))
            if len(out) >= 3:
                return out
    return out


def build_calendar_feed_response(
    *,
    all_items: list[dict[str, Any]],
    anchor: date,
    today: date,
    sources_status: list[dict[str, Any]],
    view: str = "week",
    bookmarked_ids: set[str] | None = None,
    retrieved_at: str | None = None,
) -> dict[str, Any]:
    view_mode = "month" if str(view).lower() == "month" else "week"
    monday, sunday = week_bounds(anchor)
    grid_start, grid_end, month_first, month_last = month_grid_bounds(anchor)
    range_start = grid_start if view_mode == "month" else monday
    range_end = grid_end if view_mode == "month" else sunday
    start_iso = range_start.isoformat()
    end_iso = range_end.isoformat()
    today_iso = today.isoformat()
    horizon_iso = (today + timedelta(days=60)).isoformat()
    now_bj = datetime.now(UTC) + BEIJING_OFFSET
    bm_set = bookmarked_ids or set()

    # Enrich & deduplicate by (date, category, normalized title) — prefer richer items (actual/forecast/baidu)
    def _quality(it: dict[str, Any]) -> int:
        score = 0
        if it.get("is_custom"):
            score += 100
        if it.get("actual"):
            score += 4
        if it.get("forecast"):
            score += 2
        if it.get("previous"):
            score += 1
        if any("\u4e00" <= ch <= "\u9fff" for ch in str(it.get("title") or "")):
            score += 2
        return score

    enriched = [
        _enrich_unified_fields(dict(it), bookmarked_ids=bm_set, now_bj=now_bj) for it in all_items
    ]
    enriched.sort(key=_quality, reverse=True)

    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for item in enriched:
        norm_title = "".join(ch for ch in str(item.get("title", "")).casefold() if ch.isalnum())[
            :42
        ]
        key = (item.get("date", ""), item.get("category", ""), norm_title)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(item)

    imp_rank = {"high": 0, "medium": 1, "low": 2}
    deduped.sort(
        key=lambda x: (
            x.get("date") or "",
            (
                "00:00"
                if x.get("time_label") in {"全天", "开盘", "早盘"}
                else (x.get("time_label") or "99:99")
            ),
            imp_rank.get(x.get("importance") or "medium", 1),
            x.get("title") or "",
        )
    )

    # In range items (plus upcoming holidays when user switches to 'holidays' tab)
    range_items = [x for x in deduped if start_iso <= (x.get("date") or "") <= end_iso]
    # Also attach upcoming 90-day holidays so the "休市" tab is never empty in non-holiday weeks
    hol_horizon_iso = (today + timedelta(days=90)).isoformat()
    upcoming_holidays = [
        x
        for x in deduped
        if x.get("category") == "holidays" and today_iso <= (x.get("date") or "") <= hol_horizon_iso
    ]

    by_day: dict[str, list[dict[str, Any]]] = {}
    for x in range_items:
        by_day.setdefault(x["date"], []).append(x)

    total_span_days = (range_end - range_start).days + 1
    days: list[dict[str, Any]] = []
    for offset in range(total_span_days):
        d = range_start + timedelta(days=offset)
        d_iso = d.isoformat()
        day_rows = by_day.get(d_iso, [])
        hol_badges = [r.get("holiday_badge") for r in day_rows if r.get("holiday_badge")]
        uniq_hol = list(dict.fromkeys(b for b in hol_badges if b))
        holiday_badge = "/".join(uniq_hol[:2])
        # Build top 2 short highlights for Month Grid cells
        highlights: list[dict[str, str]] = []
        if holiday_badge:
            highlights.append({"label": holiday_badge, "tone": "holiday"})
        for r in day_rows:
            if len(highlights) >= 2:
                break
            if r.get("category") == "holidays":
                continue
            if r.get("importance") == "high" or r.get("is_watchlist") or r.get("is_custom"):
                short = string(r.get("title"), 12)
                tone = (
                    "watchlist"
                    if r.get("is_watchlist")
                    else ("high" if r.get("importance") == "high" else "event")
                )
                highlights.append({"label": short, "tone": tone})
        days.append(
            {
                "date": d_iso,
                "day_num": d.day,
                "label": f"{d.month:02d}/{d.day:02d}",
                "weekday": _WEEKDAY_ZH[d.weekday()],
                "in_month": month_first <= d <= month_last,
                "is_today": d_iso == today_iso,
                "total": len(day_rows),
                "high_count": sum(1 for r in day_rows if r.get("importance") == "high"),
                "watchlist_count": sum(
                    1 for r in day_rows if r.get("is_watchlist") or r.get("bookmarked")
                ),
                "holiday_badge": holiday_badge,
                "highlights": highlights,
            }
        )

    # Upcoming 60-day high-impact countdown (prioritize FOMC/CPI/Holidays/Major Conferences/Custom)
    upcoming_highlights: list[dict[str, Any]] = []
    seen_cd: set[tuple[str, str]] = set()
    for item in deduped:
        d_iso = item.get("date") or ""
        if not (today_iso <= d_iso <= horizon_iso):
            continue
        is_cd_worthy = (
            item.get("importance") == "high"
            or item.get("category") == "holidays"
            or item.get("is_watchlist")
            or item.get("is_custom")
        )
        if not is_cd_worthy:
            continue
        cd_key = (d_iso, item.get("category") or "")
        if item.get("category") == "macro" and cd_key in seen_cd:
            # Keep at most 1 top macro highlight per day in countdown
            continue
        seen_cd.add(cd_key)
        try:
            delta = (date.fromisoformat(d_iso) - today).days
        except ValueError:
            delta = 0
        upcoming_highlights.append({**item, "days_until": delta})
        if len(upcoming_highlights) >= 6:
            break

    return {
        "view": view_mode,
        "anchor_date": anchor.isoformat(),
        "today": today_iso,
        "week_start": monday.isoformat(),
        "week_end": sunday.isoformat(),
        "range_start": start_iso,
        "range_end": end_iso,
        "month_label": f"{anchor.year} 年 {anchor.month} 月",
        "days": days,
        "items": range_items,
        "upcoming_holidays": upcoming_holidays,
        "upcoming_highlights": upcoming_highlights,
        "summary": {
            "week_total": len(range_items),
            "week_high": sum(1 for x in range_items if x.get("importance") == "high"),
            "week_watchlist": sum(
                1 for x in range_items if x.get("is_watchlist") or x.get("bookmarked")
            ),
            "total_loaded": len(deduped),
        },
        "sources_status": sources_status,
        "retrieved_at": retrieved_at or datetime.now(UTC).isoformat(),
    }


class CalendarInsightsService:
    """Bounded multi-source calendar aggregator with memory cache, disk fallback & user store."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._raw_cache: dict[str, tuple[float, list[dict[str, Any]], list[dict[str, Any]]]] = {}
        self.user_store = CalendarUserStore()

    async def get_feed(
        self,
        research: Any,
        *,
        anchor_date: str | None = None,
        view: str = "week",
        refresh: bool = False,
    ) -> dict[str, Any]:
        today = beijing_today()
        anchor = parse_week_anchor(anchor_date, fallback=today)
        view_mode = "month" if str(view).lower() == "month" else "week"
        monday, sunday = week_bounds(anchor)
        grid_start, grid_end, _, _ = month_grid_bounds(anchor)
        fetch_start = grid_start if view_mode == "month" else monday
        fetch_end = grid_end if view_mode == "month" else sunday
        cache_key = f"{view_mode}:{fetch_start.isoformat()}:{fetch_end.isoformat()}"
        bm_ids, custom_items = self.user_store.read_state(research)

        async with self._lock:
            cached_entry = self._raw_cache.get(cache_key)
            if (
                cached_entry is not None
                and not refresh
                and time.monotonic() - cached_entry[0] < CACHE_SECONDS
            ):
                cached_items, cached_sources = cached_entry[1], cached_entry[2]
                return build_calendar_feed_response(
                    all_items=[*copy.deepcopy(cached_items), *copy.deepcopy(custom_items)],
                    anchor=anchor,
                    today=today,
                    view=view_mode,
                    bookmarked_ids=bm_ids,
                    sources_status=copy.deepcopy(cached_sources),
                )

        datahub = getattr(research, "datahub", None)
        store = getattr(research, "store", None)
        event_tl = getattr(research, "event_timeline", None)
        cache_dir = _cache_dir_from_research(research)
        full_wl, bare_wl = _extract_watchlist_sets(store)

        async def _fetch_forexfactory() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "forexfactory",
                    "label": "全球宏观日历",
                    "status": "unavailable",
                    "count": 0,
                }
            ff_start = (today - timedelta(days=7)).isoformat()
            ff_end = (today + timedelta(days=14)).isoformat()
            items: list[dict[str, Any]] = []
            try:
                res = await datahub.query_system(
                    "calendar",
                    "get_economic_calendar",
                    {"scope": "forexfactory", "start_date": ff_start, "end_date": ff_end},
                    refresh=refresh,
                )
                rows: list[dict[str, Any]] = []
                ds_id = res.get("dataset_id")
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("calendar", ds_id, 0, 200)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = list(res["sample"])
                items = _normalize_forexfactory_rows(rows)
            except Exception as exc:  # noqa: BLE001
                log.warning("calendar_insights_forexfactory_failed", error_type=type(exc).__name__)

            if not items:
                try:
                    te_res = await datahub.query_system(
                        "calendar",
                        "get_economic_calendar",
                        {"scope": "trading_economics"},
                        refresh=refresh,
                    )
                    te_rows: list[dict[str, Any]] = []
                    te_ds = te_res.get("dataset_id")
                    if isinstance(te_ds, str) and te_ds and hasattr(datahub, "rows"):
                        page = datahub.rows("calendar", te_ds, 0, 120)
                        te_rows = list(page.get("items") or []) if isinstance(page, dict) else []
                    elif isinstance(te_res.get("sample"), list):
                        te_rows = list(te_res["sample"])
                    items = _normalize_forexfactory_rows(te_rows)
                except Exception as exc:  # noqa: BLE001
                    log.debug("calendar_insights_te_fallback_failed", error_type=type(exc).__name__)

            return items, {
                "id": "forexfactory",
                "label": "全球宏观日历",
                "status": "ready" if items else "unavailable",
                "count": len(items),
            }

        async def _fetch_official() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "official_schedule",
                    "label": "央行与官方日程",
                    "status": "unavailable",
                    "count": 0,
                }
            collected: list[dict[str, Any]] = []
            used_cache = False

            async def _one_source(src_id: str) -> tuple[list[dict[str, Any]], bool]:
                try:
                    res = await datahub.query_system(
                        "calendar",
                        "get_economic_calendar",
                        {"scope": "official_schedule", "source_id": src_id},
                        refresh=refresh,
                    )
                    rows: list[dict[str, Any]] = []
                    ds_id = res.get("dataset_id")
                    if (
                        res.get("data_success")
                        and isinstance(ds_id, str)
                        and ds_id
                        and hasattr(datahub, "rows")
                    ):
                        page = datahub.rows("calendar", ds_id, 0, 120)
                        rows = list(page.get("items") or []) if isinstance(page, dict) else []
                    elif res.get("data_success") and isinstance(res.get("sample"), list):
                        rows = list(res["sample"])
                    if rows:
                        return _normalize_official_rows(src_id, rows), False
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "calendar_insights_official_failed",
                        source=src_id,
                        error_type=type(exc).__name__,
                    )
                disk_rows = _latest_disk_calendar_rows(datahub, dataset_key=src_id)
                if disk_rows:
                    return _normalize_official_rows(src_id, disk_rows), True
                return [], False

            settled = await asyncio.gather(
                *(_one_source(sid) for sid in ("fed_fomc", "bls_cpi", "bls_jobs")),
                return_exceptions=True,
            )
            for out in settled:
                if isinstance(out, tuple):
                    collected.extend(out[0])
                    used_cache = used_cache or out[1]
            status = (
                "ready"
                if collected and not used_cache
                else ("cached" if collected else "unavailable")
            )
            return collected, {
                "id": "official_schedule",
                "label": "央行与官方日程",
                "status": status,
                "count": len(collected),
            }

        async def _fetch_watchlist_events() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "watchlist_disclosures",
                    "label": "自选公司大事",
                    "status": "unavailable",
                    "count": 0,
                }
            targets = _watchlist_cn_targets(store)
            if not targets:
                return [], {
                    "id": "watchlist_disclosures",
                    "label": "自选公司大事",
                    "status": "empty",
                    "count": 0,
                }

            async def _one_stock(code: str, name: str) -> list[dict[str, Any]]:
                res = await datahub.query_system(
                    "discovery",
                    "search_announcements",
                    {"asset": code, "view": "disclosure_list", "page": 1},
                    refresh=refresh,
                )
                if not res.get("data_success"):
                    return []
                ds_id = res.get("dataset_id")
                rows: list[dict[str, Any]] = []
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("discovery", ds_id, 0, 15)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = list(res["sample"])
                return _normalize_watchlist_announcements(rows, asset=code, stock_name=name)

            settled = await asyncio.gather(
                *(_one_stock(c, n) for c, n in targets), return_exceptions=True
            )
            collected: list[dict[str, Any]] = []
            for out in settled:
                if isinstance(out, list):
                    collected.extend(out)
                elif isinstance(out, Exception):
                    log.warning("calendar_insights_watchlist_failed", error_type=type(out).__name__)
            return collected, {
                "id": "watchlist_disclosures",
                "label": "自选公司大事",
                "status": "ready" if collected else "empty",
                "count": len(collected),
            }

        holiday_years = {today.year, anchor.year, (today + timedelta(days=90)).year}
        results = await asyncio.gather(
            fetch_baidu_calendar(
                cache_dir,
                start_iso=fetch_start.isoformat(),
                end_iso=fetch_end.isoformat(),
                full_wl=full_wl,
                bare_wl=bare_wl,
                refresh=refresh,
            ),
            fetch_eastmoney_calendar(
                cache_dir,
                start_iso=fetch_start.isoformat(),
                end_iso=fetch_end.isoformat(),
                full_wl=full_wl,
                bare_wl=bare_wl,
                refresh=refresh,
            ),
            fetch_cls_calendar(cache_dir, anchor=anchor, refresh=refresh),
            fetch_public_holidays_cn_us_hk(cache_dir, years=holiday_years, refresh=refresh),
            _fetch_forexfactory(),
            _fetch_official(),
            _fetch_watchlist_events(),
            return_exceptions=True,
        )

        fetched_items: list[dict[str, Any]] = []
        sources_status: list[dict[str, Any]] = []
        for res in results:
            if isinstance(res, tuple) and len(res) == 2:
                fetched_items.extend(res[0])
                sources_status.append(res[1])
            elif isinstance(res, Exception):
                log.warning("calendar_insights_source_exception", error_type=type(res).__name__)

        tl_items: list[dict[str, Any]] = []
        if event_tl is not None and hasattr(event_tl, "timeline"):
            try:
                tl_res = event_tl.timeline(
                    start=(today - timedelta(days=30)).isoformat(), limit=120
                )
                tl_items = _normalize_timeline_records(list(tl_res.get("items") or []))
            except Exception as exc:  # noqa: BLE001
                log.warning("calendar_insights_timeline_failed", error_type=type(exc).__name__)

        sources_status.append(
            {
                "id": "event_timeline",
                "label": "本地事件库",
                "status": "ready" if tl_items else "empty",
                "count": len(tl_items),
            }
        )

        curated = curated_major_event_items()
        base_items = [*fetched_items, *tl_items, *curated]
        async with self._lock:
            self._raw_cache[cache_key] = (time.monotonic(), base_items, sources_status)
            # Bound cache entries to 12 windows
            if len(self._raw_cache) > 12:
                oldest_key = min(self._raw_cache, key=lambda k: self._raw_cache[k][0])
                self._raw_cache.pop(oldest_key, None)

        all_items = [*base_items, *custom_items]
        log.info(
            "calendar_insights_loaded",
            total=len(all_items),
            anchor=anchor.isoformat(),
            view=view_mode,
        )
        return build_calendar_feed_response(
            all_items=copy.deepcopy(all_items),
            anchor=anchor,
            today=today,
            view=view_mode,
            bookmarked_ids=bm_ids,
            sources_status=copy.deepcopy(sources_status),
        )
