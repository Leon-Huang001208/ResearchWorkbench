"""Calendar item localization, date bounds, and source row normalization."""

from __future__ import annotations

import calendar as py_calendar
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from ..calendar_sources import compute_surprise_direction
from ..discovery.sources import safe_url, string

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
