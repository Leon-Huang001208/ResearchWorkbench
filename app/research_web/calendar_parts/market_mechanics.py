"""Pure-rule deterministic market-mechanics key dates and date arithmetic helpers."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def _iter_year_months(start_d: date, end_d: date) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    y, m = start_d.year, start_d.month
    while (y, m) <= (end_d.year, end_d.month):
        months.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Return the n-th occurrence (1-indexed) of weekday (Mon=0..Sun=6) in year-month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_day_of_month(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _next_business_day(d: date, holidays: set[str]) -> date:
    cur = d
    for _ in range(14):
        if cur.weekday() < 5 and cur.isoformat() not in holidays:
            return cur
        cur += timedelta(days=1)
    return cur


def _prev_business_day(d: date, holidays: set[str]) -> date:
    cur = d
    for _ in range(14):
        if cur.weekday() < 5 and cur.isoformat() not in holidays:
            return cur
        cur -= timedelta(days=1)
    return cur


def market_mechanics_event_items(
    start_iso: str,
    end_iso: str,
    *,
    cn_holidays: set[str] | None = None,
    hk_holidays: set[str] | None = None,
    us_holidays: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Pure deterministic market-mechanics key dates (zero external calls).

    Covers:
    1. A-share stock index futures expiry (3rd Friday monthly, CN holiday-adjusted)
    2. A-share ETF options expiry (4th Wednesday monthly, CN holiday-adjusted)
    3. US Quadruple Witching (3rd Friday of Mar/Jun/Sep/Dec, US holiday-adjusted)
    4. Southbound Stock Connect closures (HK holiday on weekday when A-share is open)
    5. Major index periodic rebalance effective windows (CSI Jun/Dec, HSI quarterly, MSCI quarterly)
    """
    try:
        start_d = date.fromisoformat(start_iso[:10])
        end_d = date.fromisoformat(end_iso[:10])
    except ValueError:
        return []
    if end_d < start_d:
        return []

    cn_hol = cn_holidays or set()
    hk_hol = hk_holidays or set()
    us_hol = us_holidays or set()
    items: list[dict[str, Any]] = []

    def _in_range(d: date) -> bool:
        return start_d <= d <= end_d

    # Extend month scan by 1 month on either side to handle holiday rollovers cleanly
    scan_start = (start_d.replace(day=1) - timedelta(days=1)).replace(day=1)
    scan_end = _last_day_of_month(end_d.year, end_d.month) + timedelta(days=1)
    for year, month in _iter_year_months(scan_start, scan_end):
        # 1. A-share Index Futures Expiry (3rd Friday, rolled forward on CN holiday)
        fut_raw = _nth_weekday(year, month, 4, 3)
        fut_d = _next_business_day(fut_raw, cn_hol)
        if _in_range(fut_d):
            items.append(
                {
                    "id": f"mech:cn_if_expiry:{year:04d}-{month:02d}",
                    "date": fut_d.isoformat(),
                    "end_date": None,
                    "time_label": "15:00",
                    "title": f"A 股股指期货交割日（{year}年{month}月合约）",
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": "交易机制",
                    "kind_badge": "交割",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": "IF/IH/IC/IM",
                    "metric_secondary": "期指交割",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "交易机制",
                    "source": "交易机制规则引擎",
                    "source_url": None,
                    "summary": (
                        f"沪深300/上证50/中证500/中证1000 股指期货当月合约最后交易日与交割日"
                        f"（每月第三个周五，遇法定节假日顺延；原定 {fut_raw.isoformat()}）。"
                    ),
                    "event_study_hint": "期指交割日前后留意基差收敛、尾盘权重异动与换月移仓波动。",
                }
            )

        # 2. A-share ETF Options Expiry (4th Wednesday, rolled forward on CN holiday)
        opt_raw = _nth_weekday(year, month, 2, 4)
        opt_d = _next_business_day(opt_raw, cn_hol)
        if _in_range(opt_d):
            items.append(
                {
                    "id": f"mech:cn_etf_opt_expiry:{year:04d}-{month:02d}",
                    "date": opt_d.isoformat(),
                    "end_date": None,
                    "time_label": "15:00",
                    "title": f"A 股 ETF 期权到期行权日（50/300/500 ETF · {month}月）",
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": "交易机制",
                    "kind_badge": "期权",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "medium",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": "50/300/500 ETF",
                    "metric_secondary": "期权到期",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "交易机制",
                    "source": "交易机制规则引擎",
                    "source_url": None,
                    "summary": (
                        f"上证50、沪深300、中证500 等股票 ETF 期权当月合约到期日"
                        f"（每月第四个周三，遇法定节假日顺延；原定 {opt_raw.isoformat()}）。"
                    ),
                    "event_study_hint": "关注平值期权 Gamma 钉住效应与末日轮隐含波动率回落。",
                }
            )

        # 3. US Quadruple Witching (3rd Friday of Mar/Jun/Sep/Dec)
        if month in {3, 6, 9, 12}:
            qw_raw = _nth_weekday(year, month, 4, 3)
            qw_d = _prev_business_day(qw_raw, us_hol)
            if _in_range(qw_d):
                items.append(
                    {
                        "id": f"mech:us_quad_witching:{year:04d}-{month:02d}",
                        "date": qw_d.isoformat(),
                        "end_date": None,
                        "time_label": "美股盘中",
                        "title": f"美股四巫日（{year}年Q{month // 3} 衍生品集中到期）",
                        "original_title": "US Quadruple Witching Day",
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "交易机制",
                        "kind_badge": "四巫日",
                        "region": "US",
                        "region_label": "美国",
                        "currency": "USD",
                        "importance": "high",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "美股四巫日",
                        "metric_secondary": "期指/期权到期",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "交易机制",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": "美股股指期货、股指期权、个股期货与个股期权同日到期，成交量与尾盘波动通常显著放大。",
                        "event_study_hint": "留意美股科技权重尾盘放量换手与次周 Gamma 释放方向。",
                    }
                )

        # 4. CSI / SSE Semi-Annual Index Rebalance (Jun & Dec: next CN trading day after 2nd Friday)
        if month in {6, 12}:
            second_fri = _nth_weekday(year, month, 4, 2)
            csi_eff = _next_business_day(second_fri + timedelta(days=1), cn_hol)
            if _in_range(csi_eff):
                items.append(
                    {
                        "id": f"mech:csi_rebalance:{year:04d}-{month:02d}",
                        "date": csi_eff.isoformat(),
                        "end_date": None,
                        "time_label": "开盘",
                        "title": f"中证 / 上证指数半年度定期调样生效日（{year}年{month}月）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "指数调样",
                        "kind_badge": "调样",
                        "region": "CN",
                        "region_label": "中国",
                        "currency": "CNY",
                        "importance": "high",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "沪深300/中证500",
                        "metric_secondary": "被动资金调仓",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "指数调样",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": (
                            "中证系列（沪深300/中证500/中证1000）与上证系列样本定期调整生效日"
                            "（6月/12月第二个周五后下一交易日）；被动 ETF 通常于前一交易日尾盘集中调仓。"
                        ),
                        "event_study_hint": "重点关注调入/调出个股在生效日前一交易日尾盘被动资金冲击。",
                    }
                )

        # 5. Hang Seng Index Quarterly Rebalance Window (Mar/Jun/Sep/Dec: Monday after 1st Friday)
        if month in {3, 6, 9, 12}:
            first_fri = _nth_weekday(year, month, 4, 1)
            hsi_eff = _next_business_day(first_fri + timedelta(days=1), hk_hol)
            if _in_range(hsi_eff):
                items.append(
                    {
                        "id": f"mech:hsi_rebalance:{year:04d}-{month:02d}",
                        "date": hsi_eff.isoformat(),
                        "end_date": None,
                        "time_label": "开盘",
                        "title": f"恒生系列指数季度检讨生效窗口（{year}年Q{month // 3}）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "指数调样",
                        "kind_badge": "恒指调样",
                        "region": "HK",
                        "region_label": "香港",
                        "currency": "HKD",
                        "importance": "medium",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "恒指/恒科/港股通",
                        "metric_secondary": "成分检讨生效",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "指数调样",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": "恒生指数、恒生科技及港股通标的定期调整通常于季末首周五盘后调仓、次一交易日生效。",
                        "event_study_hint": "新纳入港股通标的常在生效日前后呈现显著南向资金增量。",
                    }
                )

        # 6. MSCI Quarterly / Semi-Annual Index Rebalance (last business day of Feb/May/Aug/Nov)
        if month in {2, 5, 8, 11}:
            msci_d = _prev_business_day(_last_day_of_month(year, month), us_hol)
            if _in_range(msci_d):
                is_semi = month in {5, 11}
                items.append(
                    {
                        "id": f"mech:msci_rebalance:{year:04d}-{month:02d}",
                        "date": msci_d.isoformat(),
                        "end_date": None,
                        "time_label": "尾盘",
                        "title": f"MSCI {'半年度' if is_semi else '季度'}指数调样尾盘生效窗口（{year}年{month}月）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "指数调样",
                        "kind_badge": "MSCI",
                        "region": "GLOBAL",
                        "region_label": "全球",
                        "currency": "USD",
                        "importance": "high" if is_semi else "medium",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "MSCI 中国/全球",
                        "metric_secondary": "尾盘被动调仓",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "指数调样",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": "MSCI 指数定期评审通常于 2/5/8/11 月最后一个交易日收盘后生效，外资被动基金尾盘集中调仓。",
                        "event_study_hint": "关注北向与港股核心成分在尾盘集合竞价的异常放量。",
                    }
                )

    # 7. Southbound Stock Connect Closures (A-share open on weekday, HK statutory holiday)
    for hol_iso in sorted(hk_hol):
        try:
            d = date.fromisoformat(hol_iso[:10])
        except ValueError:
            continue
        if not _in_range(d) or d.weekday() >= 5:
            continue
        if hol_iso in cn_hol:
            continue
        items.append(
            {
                "id": f"mech:southbound_closed:{hol_iso}",
                "date": hol_iso,
                "end_date": None,
                "time_label": "全天",
                "title": "港股通（南向）休市窗口 · A 股开市但港股休市",
                "original_title": None,
                "category": "holidays",
                "category_label": "休市",
                "sub_category": "南向休市",
                "kind_badge": "南向休",
                "holiday_badge": "南向休",
                "region": "HK",
                "region_label": "香港",
                "currency": "HKD",
                "importance": "high",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": "南向通道关闭",
                "metric_secondary": "A股正常开市",
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "sector_tag": "港股通休市",
                "source": "交易机制规则引擎（中/港节假日比对）",
                "source_url": None,
                "summary": f"{hol_iso} 港股法定节假日休市而 A 股正常交易，沪深港通南向与北向通道暂停交易，注意港股通 ETF 折溢价。",
                "event_study_hint": "南向通道关闭期间留意跨境港股 ETF 溢价波动及复市首日资金回流。",
            }
        )

    return items
