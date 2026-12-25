"""Unified Financial & Event Calendar aggregator for Page 4 (#/intel/timeline)."""

from __future__ import annotations

import asyncio
import calendar as py_calendar
import copy
import json
import re
import sqlite3
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from core.observability import get_logger

from .calendar_sources import (
    CalendarUserStore,
    _cache_dir_from_research,
    _extract_watchlist_sets,
    central_bank_and_china_macro_items,
    compute_surprise_direction,
    curated_major_event_items,
    fetch_baidu_calendar,
    fetch_cls_calendar,
    fetch_eastmoney_calendar,
    fetch_public_holidays_cn_us_hk,
    fetch_treasury_auctions,
    market_mechanics_event_items,
)
from .datahub import pit_facade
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
    item.setdefault("is_holding", False)
    item.setdefault("is_logic_node", False)
    item.setdefault("logic_theme_slug", "")
    item.setdefault("logic_theme_name", "")
    item.setdefault("logic_entity_symbol", "")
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


def _canonical_symbol(raw: Any) -> str:
    code = string(raw, 32).strip().upper()
    if not code:
        return ""
    if "." in code:
        return code
    if code.isdigit() and len(code) == 6:
        suffix = (
            "SH" if code.startswith(("6", "9")) else ("BJ" if code.startswith(("4", "8")) else "SZ")
        )
        return f"{code}.{suffix}"
    if code.isdigit() and 4 <= len(code) <= 5:
        return f"{code.zfill(5)}.HK"
    return code


def _sqlite_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _load_active_holding_sets(
    *, db_path: Path | None = None
) -> tuple[set[str], set[str], dict[str, str]]:
    """Read active (OPEN) strategy holdings read-only from WorkDisk PIT lake."""
    full_codes: set[str] = set()
    bare_codes: set[str] = set()
    names_by_code: dict[str, str] = {}
    try:
        resolved = db_path if db_path is not None else (pit_facade.select_root() / pit_facade.DB)
    except (pit_facade.LakeDenied, OSError):
        return full_codes, bare_codes, names_by_code
    if not resolved.is_file():
        return full_codes, bare_codes, names_by_code
    try:
        conn = pit_facade.open_readonly(resolved)
    except (pit_facade.LakeDenied, sqlite3.Error, OSError):
        return full_codes, bare_codes, names_by_code
    try:
        if not _sqlite_table_exists(conn, "trade_decision_journal"):
            return full_codes, bare_codes, names_by_code
        rows = conn.execute("""
            SELECT symbol, action, snapshot_7d_json
            FROM trade_decision_journal
            ORDER BY trade_date DESC, created_at DESC
            LIMIT 200
            """).fetchall()
        has_dim = _sqlite_table_exists(conn, "dim_assets")
        dim_names: dict[str, str] = {}
        if has_dim:
            for drow in conn.execute(
                "SELECT symbol, name FROM dim_assets WHERE name IS NOT NULL AND name != ''"
            ).fetchall():
                cs = _canonical_symbol(drow["symbol"])
                if cs:
                    dim_names[cs] = str(drow["name"]).strip()
        seen: set[str] = set()
        for row in rows:
            sym = _canonical_symbol(row["symbol"])
            if not sym or sym in seen:
                continue
            seen.add(sym)
            action = str(row["action"] or "").strip().upper()
            meta: dict[str, Any] = {}
            raw_meta = row["snapshot_7d_json"]
            if isinstance(raw_meta, str) and raw_meta.strip():
                try:
                    parsed = json.loads(raw_meta)
                    if isinstance(parsed, dict):
                        meta = parsed
                except ValueError:
                    pass
            status = str(meta.get("status") or ("OPEN" if action == "BUY" else "CLOSED")).upper()
            if status != "OPEN" or action in {"SELL", "REDUCE", "CLOSE"}:
                continue
            full_codes.add(sym)
            bare_codes.add(sym.split(".")[0])
            name = str(meta.get("name") or dim_names.get(sym) or "").strip()
            if name:
                names_by_code[sym] = name
    except sqlite3.Error as exc:
        log.warning("calendar_holdings_read_failed", error_type=type(exc).__name__)
    finally:
        conn.close()
    return full_codes, bare_codes, names_by_code


def _is_code_in_sets(code: str, full_codes: set[str], bare_codes: set[str]) -> bool:
    if not code or (not full_codes and not bare_codes):
        return False
    upper = _canonical_symbol(code)
    return upper in full_codes or upper.split(".")[0] in bare_codes


def _store_root_from_research(research: Any) -> Path | None:
    store = getattr(research, "store", None)
    data_dir = getattr(store, "data_dir", None) or getattr(store, "root", None)
    if isinstance(data_dir, (str, Path)) and str(data_dir):
        return Path(data_dir)
    return None


def _load_logic_event_window_items(
    research: Any,
    *,
    full_hold: set[str],
    bare_hold: set[str],
    full_wl: set[str],
    bare_wl: set[str],
    db_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read-only projection of Logic OS `logic_event_windows` into unified calendar items."""
    resolved = db_path
    if resolved is None:
        root = _store_root_from_research(research)
        if root is not None:
            resolved = root / "logic" / "logic.sqlite3"
    if resolved is None or not resolved.is_file():
        return [], {
            "id": "logic_event_windows",
            "label": "Logic OS 逻辑验证节点",
            "status": "empty",
            "count": 0,
        }
    items: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        log.warning("calendar_logic_db_open_failed", error_type=type(exc).__name__)
        return [], {
            "id": "logic_event_windows",
            "label": "Logic OS 逻辑验证节点",
            "status": "unavailable",
            "count": 0,
        }
    try:
        if not _sqlite_table_exists(conn, "logic_event_windows"):
            return [], {
                "id": "logic_event_windows",
                "label": "Logic OS 逻辑验证节点",
                "status": "empty",
                "count": 0,
            }
        has_themes = _sqlite_table_exists(conn, "logic_themes")
        sql = (
            """
            SELECT w.id, w.title, w.event_date, w.theme_slug, w.symbol, w.severity,
                   w.category, w.summary, w.status, t.name AS theme_name
            FROM logic_event_windows w
            LEFT JOIN logic_themes t ON t.slug = w.theme_slug
            WHERE w.status != 'archived' AND w.event_date IS NOT NULL AND w.event_date != ''
            ORDER BY w.event_date ASC
            LIMIT 120
            """
            if has_themes
            else """
            SELECT id, title, event_date, theme_slug, symbol, severity,
                   category, summary, status, '' AS theme_name
            FROM logic_event_windows
            WHERE status != 'archived' AND event_date IS NOT NULL AND event_date != ''
            ORDER BY event_date ASC
            LIMIT 120
            """
        )
        for row in conn.execute(sql).fetchall():
            day_iso = string(row["event_date"], 20).strip()[:10]
            title = string(row["title"], 220).strip()
            if len(day_iso) != 10 or not title:
                continue
            try:
                date.fromisoformat(day_iso)
            except ValueError:
                continue
            slug = string(row["theme_slug"], 80).strip()
            theme_name = string(row["theme_name"], 80).strip()
            sym = _canonical_symbol(row["symbol"])
            sev = string(row["severity"], 20).strip().lower()
            imp = (
                "high"
                if sev in {"high", "critical", "urgent"}
                else ("low" if sev == "low" else "medium")
            )
            is_hold = _is_code_in_sets(sym, full_hold, bare_hold)
            is_wl = _is_code_in_sets(sym, full_wl, bare_wl)
            if is_hold:
                imp = "high"
            summary = string(row["summary"], 360).strip() or (
                f"Logic OS 逻辑验证窗口（主线：{theme_name or slug or '未绑定'}）。"
            )
            items.append(
                {
                    "id": f"logic_win:{string(row['id'], 80)}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": "逻辑节点",
                    "title": title,
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": "逻辑验证",
                    "kind_badge": "逻辑节点",
                    "region": "CN",
                    "region_label": "Logic OS",
                    "currency": "",
                    "importance": imp,
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": sym or theme_name or "逻辑节点",
                    "metric_secondary": string(row["category"], 24) or "逻辑验证",
                    "is_watchlist": is_wl,
                    "is_holding": is_hold,
                    "is_logic_node": True,
                    "logic_theme_slug": slug,
                    "logic_theme_name": theme_name,
                    "logic_entity_symbol": sym,
                    "stock_code": sym,
                    "stock_name": "",
                    "sector_tag": theme_name or "Logic OS",
                    "source": "Logic OS 逻辑验证节点",
                    "source_url": None,
                    "summary": summary,
                    "event_study_hint": "到期时点跳转 Logic OS 核验主线/标的假设是否证伪或兑现。",
                }
            )
    except sqlite3.Error as exc:
        log.warning("calendar_logic_windows_read_failed", error_type=type(exc).__name__)
    finally:
        conn.close()
    return items, {
        "id": "logic_event_windows",
        "label": "Logic OS 逻辑验证节点",
        "status": "ready" if items else "empty",
        "count": len(items),
    }


def _resolve_delivery_channel_store(research: Any) -> Any | None:
    if research is None:
        return None
    store = getattr(research, "delivery_channels", None)
    if store is not None:
        return store
    automations = getattr(research, "automations", None)
    if automations is None:
        return None
    return getattr(automations, "channels", None) or getattr(automations, "channel_store", None)


def list_delivery_channels_safe(research: Any) -> list[dict[str, Any]]:
    """Return read-only delivery channel metadata (`id`, `name`, `kind`, `enabled`) without secrets."""
    channel_store = _resolve_delivery_channel_store(research)
    if channel_store is None or not callable(getattr(channel_store, "list", None)):
        return []
    try:
        raw = channel_store.list()
    except Exception as exc:  # noqa: BLE001
        log.warning("calendar_delivery_channels_list_failed", error_type=type(exc).__name__)
        return []
    items = raw.get("items") if isinstance(raw, dict) else []
    if not isinstance(items, list):
        return []
    safe_rows: list[dict[str, Any]] = []
    for row in items:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        safe_rows.append(
            {
                "id": str(row["id"]),
                "name": str(row.get("name") or row["id"]),
                "kind": str(row.get("kind") or "unknown"),
                "enabled": bool(row.get("enabled", False)),
            }
        )
    return safe_rows


# ---------------------------------------------------------------------------
# Macro 6-Period Historical Trend (WorkDisk PIT lake `macro_series_pit`, mode=ro)
# ---------------------------------------------------------------------------

# (region_hint_or_empty, keywords_any, series_id, display_name, unit)
_MACRO_SERIES_MAP: tuple[tuple[str, tuple[str, ...], str, str, str], ...] = (
    ("CN", ("财新", "服务业"), "CN_CAIXIN_PMI_SRV", "财新中国服务业 PMI", "点"),
    ("CN", ("财新", "pmi"), "CN_CAIXIN_PMI_MFG", "财新中国制造业 PMI", "点"),
    ("CN", ("非制造业", "pmi"), "CN_PMI_NON_MFG", "中国官方非制造业 PMI", "点"),
    ("CN", ("pmi", "制造业采购经理"), "CN_PMI_MFG", "中国官方制造业 PMI", "点"),
    ("CN", ("5年期", "lpr"), "CN_LPR_5Y", "中国 5 年期以上 LPR", "%"),
    ("CN", ("lpr", "贷款市场报价"), "CN_LPR_1Y", "中国 1 年期 LPR", "%"),
    ("CN", ("社融", "社会融资"), "CN_TSF_INCREMENT", "中国社会融资规模增量", "亿元"),
    ("CN", ("新增人民币贷款", "新增贷款"), "CN_TSF_RMB_LOAN", "中国新增人民币贷款", "亿元"),
    ("CN", ("m1",), "CN_M1_YOY", "中国 M1 同比", "%"),
    ("CN", ("m2",), "CN_M2_YOY", "中国 M2 同比", "%"),
    ("CN", ("cpi", "居民消费价格"), "CN_CPI_YOY", "中国 CPI 同比", "%"),
    ("CN", ("ppi", "工业生产者出厂"), "CN_PPI_YOY", "中国 PPI 同比", "%"),
    ("CN", ("gdp", "国内生产总值"), "CN_GDP_YOY", "中国 GDP 同比", "%"),
    (
        "CN",
        ("社零", "社会消费品零售", "零售总额"),
        "CN_RETAIL_SALES_YOY",
        "中国社会消费品零售同比",
        "%",
    ),
    (
        "CN",
        ("工业增加值", "规模以上工业"),
        "CN_INDUSTRIAL_VA_YOY",
        "中国规模以上工业增加值同比",
        "%",
    ),
    ("CN", ("固投", "固定资产投资"), "CN_FAI_YOY", "中国固定资产投资累计同比", "%"),
    ("CN", ("出口",), "CN_EXPORTS_YOY", "中国出口同比", "%"),
    ("CN", ("进口",), "CN_IMPORTS_YOY", "中国进口同比", "%"),
    ("CN", ("外汇储备",), "CN_FX_RESERVES_USD_100M", "中国外汇储备", "亿美元"),
    ("CN", ("失业率",), "CN_URBAN_UNEMPLOYMENT", "中国城镇调查失业率", "%"),
    ("CN", ("10年", "国债"), "CN_BOND_10Y", "中国 10 年期国债收益率", "%"),
    (
        "US",
        ("非农", "non-farm", "nonfarm", "payroll"),
        "US_NONFARM_PAYROLLS",
        "美国非农就业人数",
        "千人",
    ),
    ("US", ("失业率", "unemployment rate"), "US_UNEMPLOYMENT_RATE", "美国失业率", "%"),
    ("US", ("cpi", "通胀", "consumer price"), "US_CPI_INDEX", "美国 CPI 指数", "点"),
    (
        "US",
        ("fomc", "美联储", "联邦基金", "fed funds", "利率决议"),
        "US_FED_FUNDS_EFF",
        "美国联邦基金有效利率",
        "%",
    ),
    ("US", ("2年期", "2-year"), "US_BOND_2Y", "美国 2 年期国债收益率", "%"),
    (
        "US",
        ("10年期", "10-year", "美债", "国债", "treasury"),
        "US_BOND_10Y",
        "美国 10 年期国债收益率",
        "%",
    ),
    ("US", ("sofr",), "US_SOFR", "美国 SOFR 利率", "%"),
    ("US", ("tga", "财政部现金"), "US_TREASURY_TGA_CASH", "美国财政部 TGA 现金", "百万美元"),
)


def _match_macro_series(title: str, region: str = "") -> tuple[str, str, str] | None:
    text = string(title, 240).strip().lower()
    if not text:
        return None
    reg = string(region, 16).strip().upper()
    if not reg:
        if any(k in text for k in ("中国", "lpr", "社融", "财新", "国家统计局", "固投", "社零")):
            reg = "CN"
        elif any(
            k in text
            for k in ("美国", "美联储", "fomc", "非农", "美债", "treasury", "us ", "non-farm")
        ):
            reg = "US"

    # Multi-keyword specific entries require ALL keywords when tuple len == 2 and first is qualifier
    for map_reg, keywords, series_id, display_name, unit in _MACRO_SERIES_MAP:
        if reg and map_reg != reg:
            continue
        if len(keywords) == 2 and keywords[0] in {"财新", "非制造业", "5年期"}:
            if all(k in text for k in keywords):
                return series_id, display_name, unit
        elif any(k in text for k in keywords):
            return series_id, display_name, unit
    return None


def get_macro_historical_trend(
    title: str,
    region: str = "",
    *,
    db_path: Path | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    """Read-only lookup of the last N observations from WorkDisk PIT lake `macro_series_pit`."""
    bounded = max(2, min(int(limit or 6), 12))
    empty = {
        "available": False,
        "series_key": "",
        "series_name": "",
        "unit": "",
        "frequency": "",
        "latest_value": None,
        "previous_value": None,
        "delta": None,
        "points": [],
    }
    matched = _match_macro_series(title, region)
    if matched is None:
        return empty
    series_id, series_name, unit = matched

    try:
        resolved = db_path if db_path is not None else (pit_facade.select_root() / pit_facade.DB)
    except (pit_facade.LakeDenied, OSError):
        return empty
    if not resolved.is_file():
        return empty

    try:
        conn = pit_facade.open_readonly(resolved)
    except (pit_facade.LakeDenied, sqlite3.Error, OSError):
        return empty
    try:
        if not _sqlite_table_exists(conn, "macro_series_pit"):
            return empty
        rows = conn.execute(
            """
            SELECT business_date, value, frequency
            FROM macro_series_pit
            WHERE series_id = ? AND value IS NOT NULL
            ORDER BY business_date DESC
            LIMIT ?
            """,
            (series_id, bounded),
        ).fetchall()
    except sqlite3.Error as exc:
        log.warning(
            "calendar_macro_trend_read_failed", series_id=series_id, error_type=type(exc).__name__
        )
        return empty
    finally:
        conn.close()

    if len(rows) < 2:
        return empty
    ordered = list(reversed(rows))
    points = [
        {
            "date": str(r["business_date"])[:10],
            "value": round(float(r["value"]), 4),
        }
        for r in ordered
    ]
    latest_v = points[-1]["value"]
    prev_v = points[-2]["value"]
    return {
        "available": True,
        "series_key": series_id,
        "series_name": series_name,
        "unit": unit,
        "frequency": str(ordered[-1]["frequency"] or ""),
        "latest_value": latest_v,
        "previous_value": prev_v,
        "delta": round(latest_v - prev_v, 4),
        "points": points,
    }


# ---------------------------------------------------------------------------
# Related Last-48h News (strictly local read of `news-center-cache.json`)
# ---------------------------------------------------------------------------

_NEWS_QUERY_STOPWORDS = frozenset(
    {
        "发布",
        "公布",
        "窗口",
        "数据",
        "同比",
        "环比",
        "月率",
        "季率",
        "年率",
        "初值",
        "终值",
        "修正值",
        "财报",
        "预告",
        "公告",
        "会议",
        "预期",
        "今日",
        "官方",
        "日程",
        "中国",
        "美国",
        "全球",
        "市场",
        "指数",
        "行业",
        "公司",
    }
)


def _extract_related_news_tokens(q: str, stock_code: str) -> tuple[list[str], list[str]]:
    code_tokens: list[str] = []
    if stock_code:
        canon = _canonical_symbol(stock_code)
        if canon:
            code_tokens.append(canon.lower())
            bare = canon.split(".")[0].lower()
            if bare and bare != canon.lower():
                code_tokens.append(bare)
    raw = string(q, 200).strip()
    if not raw:
        return code_tokens, []
    # Split on punctuation / whitespace and extract meaningful CJK & ASCII phrases
    raw_cleaned = re.sub(r"[（）()【】\[\]·:：,，。/\\|—–\-]+", " ", raw)
    tokens: list[str] = []
    seen: set[str] = set()
    for part in raw_cleaned.split():
        p = part.strip()
        if not p or p in _NEWS_QUERY_STOPWORDS:
            continue
        pl = p.lower()
        if len(pl) < 2:
            continue
        if pl not in seen:
            seen.add(pl)
            tokens.append(pl)
        # Also pull uppercase macro acronyms (CPI/PPI/PMI/LPR/FOMC/ECB/BOJ/GDP/ETF/MSCI)
        for acr in re.findall(r"[A-Za-z]{2,8}", p):
            al = acr.lower()
            if al not in seen and al not in {"year", "week", "note", "bill", "month"}:
                seen.add(al)
                tokens.append(al)
    return code_tokens, tokens[:8]


def get_calendar_related_news(
    research: Any,
    *,
    q: str = "",
    stock_code: str = "",
    limit: int = 3,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Read local `news-center-cache.json` (zero network I/O) and return up to `limit` matching flashes."""
    bounded = max(1, min(int(limit or 3), 6))
    clean_q = string(q, 200).strip()
    clean_code = _canonical_symbol(stock_code) if stock_code else ""
    empty = {"items": [], "query": clean_q, "stock_code": clean_code}

    code_tokens, text_tokens = _extract_related_news_tokens(clean_q, clean_code)
    if not code_tokens and not text_tokens:
        return empty

    resolved = cache_path
    if resolved is None:
        root = _store_root_from_research(research)
        if root is not None:
            preferred = root / "discovery" / "news-center-cache.json"
            resolved = preferred if preferred.is_file() else (root / "news-center-cache.json")
    if resolved is None or not resolved.is_file():
        return empty

    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.debug("calendar_related_news_cache_read_failed", error_type=type(exc).__name__)
        return empty

    raw_items = payload.get("items") if isinstance(payload, dict) else []
    translations = payload.get("translations") if isinstance(payload, dict) else {}
    if not isinstance(raw_items, list):
        return empty
    if not isinstance(translations, dict):
        translations = {}

    cutoff_ms = int((time.time() - 48 * 3600) * 1000)
    scored: list[tuple[int, int, dict[str, Any]]] = []
    seen_titles: set[str] = set()
    for row in raw_items:
        if not isinstance(row, dict):
            continue
        ts = int(row.get("ts") or 0)
        if ts and ts < cutoff_ms:
            continue
        item_id = string(row.get("id"), 120).strip()
        raw_title = string(row.get("title"), 300).strip()
        zh_title = string(translations.get(item_id), 300).strip() if item_id else ""
        title = zh_title or raw_title
        text = string(row.get("text"), 600).strip()
        if not title:
            continue
        hay_title = f"{title} {raw_title}".lower()
        hay_text = text.lower()
        score = 0
        for ct in code_tokens:
            if ct in hay_title:
                score += 10
            elif ct in hay_text:
                score += 6
        for tt in text_tokens:
            if tt in hay_title:
                score += 4
            elif tt in hay_text:
                score += 2
        if score <= 0:
            continue
        norm_key = "".join(ch for ch in title.casefold() if ch.isalnum())[:36]
        if norm_key in seen_titles:
            continue
        seen_titles.add(norm_key)
        scored.append(
            (
                score,
                ts,
                {
                    "id": item_id or norm_key,
                    "title": title,
                    "ts": ts,
                    "src": string(row.get("src"), 40).strip() or "实时资讯",
                    "url": safe_url(row.get("url")) or "",
                    "text": text[:280],
                },
            )
        )

    scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return {
        "items": [entry for _, _, entry in scored[:bounded]],
        "query": clean_q,
        "stock_code": clean_code,
    }


# ---------------------------------------------------------------------------
# 7-Day Schedule Markdown Brief & Controlled Delivery Push
# ---------------------------------------------------------------------------


def build_calendar_push_brief(
    items: list[dict[str, Any]],
    *,
    today: date,
    days: int = 7,
) -> tuple[str, str, int]:
    """Format next N days high-priority calendar items into a clean Markdown brief."""
    span = max(1, min(int(days or 7), 14))
    start_iso = today.isoformat()
    end_iso = (today + timedelta(days=span - 1)).isoformat()

    in_window = [it for it in items if start_iso <= str(it.get("date") or "") <= end_iso]

    holding_items = [it for it in in_window if it.get("is_holding")]
    watchlist_items = [
        it for it in in_window if it.get("is_watchlist") and not it.get("is_holding")
    ]
    logic_items = [it for it in in_window if it.get("is_logic_node") and not it.get("is_holding")]
    macro_mech_items = [
        it
        for it in in_window
        if not it.get("is_holding")
        and not it.get("is_watchlist")
        and not it.get("is_logic_node")
        and (
            it.get("importance") == "high"
            or it.get("category") == "holidays"
            or it.get("sub_category") in {"交易机制", "央行与流动性", "南向休市", "指数调样"}
        )
    ]

    seen_ids: set[str] = set()

    def _dedup(rows: list[dict[str, Any]], cap: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in rows:
            rid = str(r.get("id") or f"{r.get('date')}:{r.get('title')}")
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            out.append(r)
            if len(out) >= cap:
                break
        return out

    holding_items = _dedup(holding_items, 12)
    watchlist_items = _dedup(watchlist_items, 10)
    logic_items = _dedup(logic_items, 10)
    macro_mech_items = _dedup(macro_mech_items, 18)
    total_count = (
        len(holding_items) + len(watchlist_items) + len(logic_items) + len(macro_mech_items)
    )

    title = f"财经日历未来 {span} 天日程简报（{start_iso} ~ {end_iso}）"
    lines: list[str] = [f"### {title}", ""]

    def _fmt_row(it: dict[str, Any]) -> str:
        d = str(it.get("date") or "")
        t = str(it.get("time_label") or "全天")
        badge = str(it.get("kind_badge") or it.get("category_label") or "")
        head = f"- **{d} {t}** [{badge}] {it.get('title') or ''}"
        extras: list[str] = []
        if it.get("stock_code"):
            extras.append(str(it["stock_code"]))
        if it.get("logic_theme_name"):
            extras.append(f"主线:{it['logic_theme_name']}")
        if it.get("forecast"):
            extras.append(f"预期 {it['forecast']}")
        if it.get("previous"):
            extras.append(f"前值 {it['previous']}")
        return f"{head}（{' · '.join(extras)}）" if extras else head

    if holding_items:
        lines.append(f"**持仓防踩雷提醒（{len(holding_items)}）**")
        lines.extend(_fmt_row(it) for it in holding_items)
        lines.append("")
    if logic_items:
        lines.append(f"**Logic OS 逻辑验证节点（{len(logic_items)}）**")
        lines.extend(_fmt_row(it) for it in logic_items)
        lines.append("")
    if watchlist_items:
        lines.append(f"**自选公司日程（{len(watchlist_items)}）**")
        lines.extend(_fmt_row(it) for it in watchlist_items)
        lines.append("")
    if macro_mech_items:
        lines.append(f"**重磅宏观 / 央行流动性 / 交易机制与休市（{len(macro_mech_items)}）**")
        lines.extend(_fmt_row(it) for it in macro_mech_items)
        lines.append("")

    if total_count == 0:
        lines.append("未来窗口内暂无重磅宏观、持仓/自选或 Logic OS 验证日程。")

    return title, "\n".join(lines).strip(), total_count


def build_calendar_feed_response(
    *,
    all_items: list[dict[str, Any]],
    anchor: date,
    today: date,
    sources_status: list[dict[str, Any]],
    view: str = "week",
    bookmarked_ids: set[str] | None = None,
    retrieved_at: str | None = None,
    delivery_channels: list[dict[str, Any]] | None = None,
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
            if (
                r.get("is_holding")
                or r.get("is_logic_node")
                or r.get("importance") == "high"
                or r.get("is_watchlist")
                or r.get("is_custom")
            ):
                short = string(r.get("title"), 12)
                tone = (
                    "holding"
                    if r.get("is_holding")
                    else (
                        "watchlist"
                        if r.get("is_watchlist")
                        else ("high" if r.get("importance") == "high" else "event")
                    )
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
                "holding_count": sum(1 for r in day_rows if r.get("is_holding")),
                "watchlist_count": sum(
                    1 for r in day_rows if r.get("is_watchlist") or r.get("bookmarked")
                ),
                "holiday_badge": holiday_badge,
                "highlights": highlights,
            }
        )

    # Upcoming 60-day high-impact countdown (prioritize Holdings & Logic OS nodes first)
    upcoming_holdings: list[dict[str, Any]] = []
    upcoming_others: list[dict[str, Any]] = []
    seen_cd: set[tuple[str, str]] = set()
    for item in deduped:
        d_iso = item.get("date") or ""
        if not (today_iso <= d_iso <= horizon_iso):
            continue
        is_cd_worthy = (
            item.get("is_holding")
            or item.get("is_logic_node")
            or item.get("importance") == "high"
            or item.get("category") == "holidays"
            or item.get("is_watchlist")
            or item.get("is_custom")
        )
        if not is_cd_worthy:
            continue
        cd_key = (d_iso, item.get("category") or "")
        if item.get("category") == "macro" and not item.get("is_holding") and cd_key in seen_cd:
            continue
        seen_cd.add(cd_key)
        try:
            delta = (date.fromisoformat(d_iso) - today).days
        except ValueError:
            delta = 0
        enriched_cd = {**item, "days_until": delta}
        if item.get("is_holding"):
            upcoming_holdings.append(enriched_cd)
        else:
            upcoming_others.append(enriched_cd)
    upcoming_highlights = [*upcoming_holdings[:4], *upcoming_others][:8]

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
        "delivery_channels": list(delivery_channels or []),
        "summary": {
            "week_total": len(range_items),
            "week_high": sum(1 for x in range_items if x.get("importance") == "high"),
            "week_holding": sum(1 for x in range_items if x.get("is_holding")),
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
        delivery_channels = list_delivery_channels_safe(research)
        full_hold, bare_hold, _hold_names = _load_active_holding_sets()
        full_wl, bare_wl = _extract_watchlist_sets(getattr(research, "store", None))

        def _tag_holdings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            for it in rows:
                code = str(it.get("stock_code") or it.get("logic_entity_symbol") or "")
                if code and _is_code_in_sets(code, full_hold, bare_hold):
                    it["is_holding"] = True
                    it["importance"] = "high"
                else:
                    it.setdefault("is_holding", False)
            return rows

        async with self._lock:
            cached_entry = self._raw_cache.get(cache_key)
            if (
                cached_entry is not None
                and not refresh
                and time.monotonic() - cached_entry[0] < CACHE_SECONDS
            ):
                cached_items, cached_sources = cached_entry[1], cached_entry[2]
                logic_items, _ = _load_logic_event_window_items(
                    research,
                    full_hold=full_hold,
                    bare_hold=bare_hold,
                    full_wl=full_wl,
                    bare_wl=bare_wl,
                )
                combined = _tag_holdings(
                    [*copy.deepcopy(cached_items), *logic_items, *copy.deepcopy(custom_items)]
                )
                return build_calendar_feed_response(
                    all_items=combined,
                    anchor=anchor,
                    today=today,
                    view=view_mode,
                    bookmarked_ids=bm_ids,
                    sources_status=copy.deepcopy(cached_sources),
                    delivery_channels=delivery_channels,
                )

        datahub = getattr(research, "datahub", None)
        store = getattr(research, "store", None)
        event_tl = getattr(research, "event_timeline", None)
        cache_dir = _cache_dir_from_research(research)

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
            fetch_treasury_auctions(cache_dir, refresh=refresh),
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

        # Extract CN/HK/US holiday sets for deterministic market-mechanics & Southbound rules
        cn_hol: set[str] = set()
        hk_hol: set[str] = set()
        us_hol: set[str] = set()
        for it in fetched_items:
            if it.get("category") != "holidays":
                continue
            d_iso = str(it.get("date") or "")[:10]
            if len(d_iso) != 10:
                continue
            reg = str(it.get("region") or "").upper()
            if reg == "CN":
                cn_hol.add(d_iso)
            elif reg == "HK":
                hk_hol.add(d_iso)
            elif reg == "US":
                us_hol.add(d_iso)

        rule_end = max(fetch_end, today + timedelta(days=60))
        mechanics_items = market_mechanics_event_items(
            fetch_start.isoformat(),
            rule_end.isoformat(),
            cn_holidays=cn_hol,
            hk_holidays=hk_hol,
            us_holidays=us_hol,
        )
        cb_macro_items = central_bank_and_china_macro_items(
            fetch_start.isoformat(),
            rule_end.isoformat(),
            cn_holidays=cn_hol,
        )
        sources_status.append(
            {
                "id": "market_mechanics",
                "label": "交易机制与央行固定日程",
                "status": "ready" if (mechanics_items or cb_macro_items) else "empty",
                "count": len(mechanics_items) + len(cb_macro_items),
            }
        )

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

        logic_items, logic_status = _load_logic_event_window_items(
            research,
            full_hold=full_hold,
            bare_hold=bare_hold,
            full_wl=full_wl,
            bare_wl=bare_wl,
        )
        sources_status.append(logic_status)

        curated = curated_major_event_items()
        base_items = [*fetched_items, *mechanics_items, *cb_macro_items, *tl_items, *curated]
        async with self._lock:
            self._raw_cache[cache_key] = (time.monotonic(), base_items, sources_status)
            # Bound cache entries to 12 windows
            if len(self._raw_cache) > 12:
                oldest_key = min(self._raw_cache, key=lambda k: self._raw_cache[k][0])
                self._raw_cache.pop(oldest_key, None)

        all_items = _tag_holdings(
            [*copy.deepcopy(base_items), *logic_items, *copy.deepcopy(custom_items)]
        )
        log.info(
            "calendar_insights_loaded",
            total=len(all_items),
            anchor=anchor.isoformat(),
            view=view_mode,
        )
        return build_calendar_feed_response(
            all_items=all_items,
            anchor=anchor,
            today=today,
            view=view_mode,
            bookmarked_ids=bm_ids,
            sources_status=copy.deepcopy(sources_status),
            delivery_channels=delivery_channels,
        )

    async def push_schedule(
        self,
        research: Any,
        *,
        channel_id: str | None = None,
        dry_run: bool = True,
        days: int = 7,
    ) -> dict[str, Any]:
        """Preview (dry_run=True) or push next N days calendar brief via configured delivery channel."""
        today = beijing_today()
        span = max(1, min(int(days or 7), 14))
        feed = await self.get_feed(
            research,
            anchor_date=today.isoformat(),
            view="month",
            refresh=False,
        )
        items = list(feed.get("items") or [])
        # Also include upcoming_highlights / upcoming_holidays in case today+span crosses month grid
        extra_seen = {str(it.get("id") or "") for it in items}
        for extra in [
            *(feed.get("upcoming_highlights") or []),
            *(feed.get("upcoming_holidays") or []),
        ]:
            eid = str(extra.get("id") or "")
            if eid and eid not in extra_seen:
                extra_seen.add(eid)
                items.append(extra)

        title, markdown, item_count = build_calendar_push_brief(items, today=today, days=span)
        channels = list_delivery_channels_safe(research)
        enabled_channels = [c for c in channels if c.get("enabled")]
        selected_channel_id = channel_id or (
            str(enabled_channels[0]["id"]) if enabled_channels else None
        )

        if dry_run:
            return {
                "pushed": False,
                "dry_run": True,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": selected_channel_id,
                "channels": channels,
            }

        channel_store = _resolve_delivery_channel_store(research)
        if channel_store is None:
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": selected_channel_id,
                "channels": channels,
                "reason": "channel_not_configured",
                "message": "当前运行实例未启用交付渠道存储，请前往「设置 → 通知渠道」配置。",
            }

        target_channel: dict[str, Any] | None = None
        if selected_channel_id:
            try:
                row = channel_store.get(selected_channel_id)
                if isinstance(row, dict) and row.get("enabled"):
                    target_channel = row
            except Exception:  # noqa: BLE001
                target_channel = None

        if target_channel is None:
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": selected_channel_id,
                "channels": channels,
                "reason": "channel_not_configured",
                "message": "未找到已启用的通知渠道，请先在「设置 → 通知渠道」完成配置并启用。",
            }

        from .automation.models import AutomationError
        from .automation.transport import DeliveryTransport

        transport = getattr(
            getattr(getattr(research, "automations", None), "dispatcher", None),
            "transport",
            None,
        )
        active_transport = transport if transport is not None else DeliveryTransport(channel_store)
        event = {
            "event_id": f"cal-push-{uuid.uuid4().hex}",
            "kind": "calendar_schedule_brief",
            "status": title,
            "summary": markdown,
            "channel_name": str(target_channel.get("name") or target_channel["id"]),
            "sent_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        }
        try:
            await active_transport(target_channel, event)
        except AutomationError as exc:
            log.warning(
                "calendar_schedule_push_failed",
                code=exc.code,
                channel_kind=target_channel.get("kind"),
            )
            reason = (
                "channel_not_configured"
                if exc.code
                in {
                    "delivery_channel_unconfigured",
                    "delivery_channel_not_found",
                    "delivery_credential_store_unavailable",
                }
                else "delivery_failed"
            )
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": str(target_channel["id"]),
                "channels": channels,
                "reason": reason,
                "message": exc.message,
            }
        except Exception as exc:  # noqa: BLE001
            log.warning("calendar_schedule_push_unexpected_error", error_type=type(exc).__name__)
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": str(target_channel["id"]),
                "channels": channels,
                "reason": "delivery_failed",
                "message": "通知渠道发送失败，请检查网络与渠道配置后重试。",
            }

        return {
            "pushed": True,
            "dry_run": False,
            "days": span,
            "item_count": item_count,
            "title": title,
            "markdown": markdown,
            "channel_id": str(target_channel["id"]),
            "channel_name": str(target_channel.get("name") or target_channel["id"]),
            "channels": channels,
            "message": f"已推送至「{target_channel.get('name') or target_channel['id']}」",
        }
