"""Deterministic China monthly macro schedule hints and official ECB & BoJ decision dates."""

from __future__ import annotations

from datetime import date
from typing import Any

from ._facade import _facade
from .market_mechanics import (
    _iter_year_months,
    _last_day_of_month,
    _next_business_day,
    _prev_business_day,
)

# Official ECB Governing Council monetary policy decision dates (2026-2027 published calendar)
_ECB_DECISION_DATES: tuple[str, ...] = (
    "2026-02-05",
    "2026-03-19",
    "2026-04-30",
    "2026-06-11",
    "2026-07-23",
    "2026-09-10",
    "2026-10-29",
    "2026-12-17",
    "2027-02-04",
    "2027-03-18",
    "2027-04-29",
    "2027-06-10",
    "2027-07-22",
    "2027-09-09",
    "2027-10-28",
    "2027-12-16",
)

# Official Bank of Japan (BoJ) Monetary Policy Meeting decision dates (2026-2027 published calendar)
_BOJ_DECISION_DATES: tuple[str, ...] = (
    "2026-01-23",
    "2026-03-19",
    "2026-04-28",
    "2026-06-16",
    "2026-07-31",
    "2026-09-18",
    "2026-10-30",
    "2026-12-18",
    "2027-01-22",
    "2027-03-19",
    "2027-04-28",
    "2027-06-18",
    "2027-07-30",
    "2027-09-17",
    "2027-10-29",
    "2027-12-17",
)


def central_bank_and_china_macro_items(
    start_iso: str,
    end_iso: str,
    *,
    cn_holidays: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic China monthly macro schedule hints + official ECB & BoJ decision dates."""
    try:
        start_d = date.fromisoformat(start_iso[:10])
        end_d = date.fromisoformat(end_iso[:10])
    except ValueError:
        return []
    if end_d < start_d:
        return []

    fac = _facade()
    cn_hol = cn_holidays or set()
    items: list[dict[str, Any]] = []

    def _in_range(d: date) -> bool:
        return start_d <= d <= end_d

    # 1. China fixed monthly macro & policy nodes
    for year, month in _iter_year_months(start_d.replace(day=1), end_d):
        # 20th LPR (rolled forward on CN holiday/weekend)
        lpr_d = _next_business_day(date(year, month, 20), cn_hol)
        if _in_range(lpr_d):
            items.append(
                {
                    "id": f"cb:cn_lpr:{year:04d}-{month:02d}",
                    "date": lpr_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:15",
                    "title": f"中国 1 年期 / 5 年期 LPR 报价公布（{month}月）",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "央行与流动性",
                    "kind_badge": "央行",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "LPR 报价",
                    "metric_secondary": "每月20日(顺延)",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国货币政策",
                    "source": "中国央行固定日程",
                    "source_url": "https://www.pbc.gov.cn/",
                    "summary": "全国银行间同业拆借中心每月 20 日（遇节假日顺延）09:15 公布 1 年期与 5 年期以上贷款市场报价利率（LPR）。",
                    "event_study_hint": "结合历史 LPR 走势观察地产、银行及宽基利率敏感度。",
                }
            )

        # Month-end Official NBS PMI (last day of month, 09:30)
        pmi_d = _last_day_of_month(year, month)
        if _in_range(pmi_d):
            items.append(
                {
                    "id": f"cb:cn_nbs_pmi:{year:04d}-{month:02d}",
                    "date": pmi_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:30",
                    "title": f"中国官方制造业 / 非制造业 PMI 发布（{month}月）",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "官方 PMI",
                    "metric_secondary": "50 荣枯线",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国景气度",
                    "source": "国家统计局固定日程",
                    "source_url": "https://www.stats.gov.cn/",
                    "summary": "国家统计局月底公布当月中国制造业采购经理指数（PMI）与非制造业商务活动指数。",
                    "event_study_hint": "重点跟踪新订单、新出口订单与产成品库存分项拐点。",
                }
            )

        # Early-month Caixin Manufacturing PMI (1st CN business day)
        caixin_d = _next_business_day(date(year, month, 1), cn_hol)
        if _in_range(caixin_d):
            items.append(
                {
                    "id": f"cb:cn_caixin_pmi:{year:04d}-{month:02d}",
                    "date": caixin_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:45",
                    "title": f"财新中国制造业 PMI 发布窗口（{month}月）",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "medium",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "财新 PMI",
                    "metric_secondary": "民企/出口景气",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国景气度",
                    "source": "中国宏观固定日程",
                    "source_url": None,
                    "summary": "财新制造业 PMI 侧重中小民营及沿海出口企业景气，与官方 PMI 交叉验证。",
                    "event_study_hint": "对比官方与财新 PMI 剪刀差判断内外需强弱。",
                }
            )

        # Mid-month CPI/PPI window (9th, adjusted to CN business day)
        cpi_d = _next_business_day(date(year, month, 9), cn_hol)
        if _in_range(cpi_d):
            items.append(
                {
                    "id": f"cb:cn_cpi_ppi:{year:04d}-{month:02d}",
                    "date": cpi_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:30",
                    "title": "中国 CPI / PPI 通胀数据发布窗口",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "CPI / PPI",
                    "metric_secondary": "月中通胀窗口",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国通胀",
                    "source": "国家统计局固定日程",
                    "source_url": "https://www.stats.gov.cn/",
                    "summary": "国家统计局通常于每月 9–11 日 09:30 发布上月居民消费价格（CPI）与工业生产者出厂价格（PPI）。",
                    "event_study_hint": "跟踪 PPI 同比拐点与 CPI-PPI 剪刀差对中游制造毛利率的影响。",
                }
            )

        # Mid-month Activity Data (15th, adjusted to CN business day)
        act_d = _next_business_day(date(year, month, 15), cn_hol)
        if _in_range(act_d):
            items.append(
                {
                    "id": f"cb:cn_activity:{year:04d}-{month:02d}",
                    "date": act_d.isoformat(),
                    "end_date": None,
                    "time_label": "10:00",
                    "title": "中国规模以上工业 / 社零 / 固投月度经济数据窗口",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "工业/社零/固投",
                    "metric_secondary": "月中经济窗口",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国宏观",
                    "source": "国家统计局固定日程",
                    "source_url": "https://www.stats.gov.cn/",
                    "summary": "国家统计局月中 10:00 集中发布上月工业增加值、社会消费品零售总额、固定资产投资及城镇调查失业率。",
                    "event_study_hint": "结合社融与高频景气验证顺周期板块盈利周期位置。",
                }
            )

        # Politburo Economic Meeting windows (Apr / Jul / Dec late month)
        if month in {4, 7, 12}:
            pb_d = _prev_business_day(date(year, month, 28), cn_hol)
            if _in_range(pb_d):
                label = {4: "一季度经济", 7: "年中经济", 12: "来年经济定调"}[month]
                items.append(
                    {
                        "id": f"cb:cn_politburo:{year:04d}-{month:02d}",
                        "date": pb_d.isoformat(),
                        "end_date": None,
                        "time_label": "全天",
                        "title": f"中央政治局会议窗口（{year}年{month}月 · {label}）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "政策会议",
                        "kind_badge": "政策",
                        "region": "CN",
                        "region_label": "中国",
                        "currency": "CNY",
                        "importance": "high",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "顶层政策窗口",
                        "metric_secondary": label,
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "宏观政策",
                        "source": "中国政策固定窗口",
                        "source_url": None,
                        "summary": f"{month}月下旬通常召开分析研究当前经济形势与经济工作的政治局会议，关注财政、货币、地产与产业政策措辞变化。",
                        "event_study_hint": "政策定调前后留意顺周期、地产链与科技主线风险偏好切换。",
                    }
                )

    # 2. ECB Monetary Policy Decisions
    for iso in fac._ECB_DECISION_DATES:
        d = date.fromisoformat(iso)
        if _in_range(d):
            items.append(
                {
                    "id": f"cb:ecb:{iso}",
                    "date": iso,
                    "end_date": None,
                    "time_label": "20:15",
                    "title": "欧洲央行（ECB）货币政策利率决议与行长发布会",
                    "original_title": "ECB Governing Council Monetary Policy Decision",
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "央行与流动性",
                    "kind_badge": "央行",
                    "region": "EU",
                    "region_label": "欧元区",
                    "currency": "EUR",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "ECB 利率决议",
                    "metric_secondary": "欧央行官方排期",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "海外央行",
                    "source": "欧洲央行官方日程",
                    "source_url": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
                    "summary": f"欧洲央行管理委员会预定于 {iso} 公布利率决议（北京时间 20:15/21:15，冬夏令时略有差异），随后召开新闻发布会。",
                    "event_study_hint": "关注欧央行利率路径对美元指数、欧元汇率及全球流动性边际影响。",
                }
            )

    # 3. BoJ Monetary Policy Decisions
    for iso in fac._BOJ_DECISION_DATES:
        d = date.fromisoformat(iso)
        if _in_range(d):
            items.append(
                {
                    "id": f"cb:boj:{iso}",
                    "date": iso,
                    "end_date": None,
                    "time_label": "11:00",
                    "title": "日本央行（BoJ）货币政策利率决议",
                    "original_title": "Bank of Japan Monetary Policy Meeting Decision",
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "央行与流动性",
                    "kind_badge": "央行",
                    "region": "JP",
                    "region_label": "日本",
                    "currency": "JPY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "BoJ 利率决议",
                    "metric_secondary": "日央行官方排期",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "海外央行",
                    "source": "日本央行官方日程",
                    "source_url": "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm",
                    "summary": f"日本央行货币政策委员会预定于 {iso} 午间公布目标利率决议与经济展望声明，警惕日元套息交易波动。",
                    "event_study_hint": "关注日债收益率与日元汇率急变引发的全球权益流动性外溢风险。",
                }
            )

    return items
