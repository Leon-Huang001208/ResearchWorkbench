"""CLS investment calendar, CN/US/HK statutory holidays, and curated major events."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..discovery.sources import string
from ._facade import _facade

log = get_logger(__name__)

_HOLIDAY_ZH_MAP: dict[str, str] = {
    "New Year's Day": "元旦",
    "Martin Luther King, Jr. Day": "马丁·路德·金纪念日",
    "Washington's Birthday": "总统日",
    "Presidents' Day": "总统日",
    "Good Friday": "耶稣受难节",
    "Memorial Day": "阵亡将士纪念日",
    "Juneteenth National Independence Day": "六月节",
    "Independence Day": "美国独立日",
    "Labor Day": "美国劳工节",
    "Labour Day": "劳动节",
    "Columbus Day": "哥伦布日",
    "Veterans Day": "退伍军人节",
    "Thanksgiving Day": "感恩节",
    "Christmas Day": "圣诞节",
    "Christmas Eve": "平安夜",
    "Chinese New Year": "春节",
    "Lunar New Year's Day": "农历年初一",
    "Qingming Festival": "清明节",
    "Dragon Boat Festival": "端午节",
    "Mid-Autumn Festival": "中秋节",
    "National Day": "国庆节",
    "HKSAR Establishment Day": "香港特别行政区成立纪念日",
    "Chung Yeung Festival": "重阳节",
    "The Birthday of the Buddha": "佛诞",
    "Boxing Day": "节礼日",
}

# Major global & China recurring catalysts across quarters (non-PIT calendar preview)
_CURATED_MAJOR_EVENTS: tuple[dict[str, Any], ...] = (
    {
        "id": "curated:2026-12:cewc",
        "date": "2026-12-15",
        "title": "中央经济工作会议定调窗口（2027 财政与扩内需政策）",
        "sub_category": "政策会议",
        "kind_badge": "政策",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "宏观政策",
        "summary": "年度最高级别经济定调会议窗口，关注赤字率、化债与消费/科技产业支持方向。",
    },
    {
        "id": "curated:2027-01:ces",
        "date": "2027-01-06",
        "end_date": "2027-01-09",
        "title": "CES 2027 国际消费电子展（拉斯维加斯）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "US",
        "region_label": "美国",
        "importance": "high",
        "sector_tag": "AI硬件/消费电子",
        "summary": "全球消费电子与 AI 终端风向标，关注 AI PC、机器人、智能眼镜与算力新品发布。",
    },
    {
        "id": "curated:2027-01:davos",
        "date": "2027-01-18",
        "end_date": "2027-01-22",
        "title": "2027 世界经济论坛年会（达沃斯）",
        "sub_category": "政策会议",
        "kind_badge": "峰会",
        "region": "EU",
        "region_label": "欧元区",
        "importance": "high",
        "sector_tag": "全球宏观/AI治理",
        "summary": "各国政要、央行官员与跨国科技领袖年度对话。",
    },
    {
        "id": "curated:2027-01:ausopen",
        "date": "2027-01-18",
        "end_date": "2027-01-31",
        "title": "2027 澳大利亚网球公开赛开赛",
        "sub_category": "赛事活动",
        "kind_badge": "赛事",
        "region": "GLOBAL",
        "region_label": "全球",
        "importance": "medium",
        "sector_tag": "体育/运动服饰",
        "summary": "年度四大满贯揭幕战，关注运动品牌曝光与体育传媒热度。",
    },
    {
        "id": "curated:2027-03:mwc",
        "date": "2027-03-01",
        "end_date": "2027-03-04",
        "title": "MWC 2027 世界移动通信大会（巴塞罗那）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "EU",
        "region_label": "欧元区",
        "importance": "high",
        "sector_tag": "通信/5G-A/端侧AI",
        "summary": "全球通信与终端新品密集发布窗口。",
    },
    {
        "id": "curated:2027-03:two-sessions",
        "date": "2027-03-04",
        "end_date": "2027-03-11",
        "title": "2027 全国两会召开窗口（政府工作报告与年度目标）",
        "sub_category": "政策会议",
        "kind_badge": "政策",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "财政/产业政策",
        "summary": "明确全年 GDP 目标、赤字率、特别国债与重点产业支持方向。",
    },
    {
        "id": "curated:2027-03:gtc",
        "date": "2027-03-15",
        "end_date": "2027-03-18",
        "title": "NVIDIA GTC 2027 全球 AI 开发者大会（预期窗口）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "US",
        "region_label": "美国",
        "importance": "high",
        "sector_tag": "AI算力/半导体",
        "summary": "新一代 GPU 架构路线图、液冷与光互联方案及具身智能重磅发布窗口。",
    },
    {
        "id": "curated:2027-06:wwdc",
        "date": "2027-06-07",
        "end_date": "2027-06-11",
        "title": "Apple WWDC 2027 全球开发者大会（预期窗口）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "US",
        "region_label": "美国",
        "importance": "high",
        "sector_tag": "果链/端侧AI",
        "summary": "关注 iOS/macOS 端侧 AI 升级与硬件生态催化。",
    },
    {
        "id": "curated:2027-06:lujiazui",
        "date": "2027-06-18",
        "end_date": "2027-06-19",
        "title": "2027 陆家嘴论坛（预期窗口）",
        "sub_category": "政策会议",
        "kind_badge": "政策",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "金融/资本市场改革",
        "summary": "一行一局一会高层发声与资本市场制度改革重要观察窗口。",
    },
    {
        "id": "curated:2027-07:waic",
        "date": "2027-07-08",
        "end_date": "2027-07-10",
        "title": "WAIC 2027 世界人工智能大会（上海 · 预期窗口）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "国产AI/机器人",
        "summary": "国产大模型、算力芯片与人形机器人集中展示。",
    },
)


def _classify_cls_event(title: str) -> tuple[str, str, str]:
    """Return (sub_category, kind_badge, sector_tag)."""
    if any(
        k in title
        for k in ("指数", "样本股", "调样", "沪深300", "创业板指", "中证", "富时", "MSCI")
    ):
        return "指数调样", "调样", "宽基/指数"
    if any(
        k in title
        for k in (
            "世界杯",
            "奥运",
            "亚运",
            "网球",
            "大满贯",
            "马拉松",
            "电竞",
            "赛事",
            "联赛",
            "锦标赛",
            "F1",
            "NBA",
            "欧洲杯",
        )
    ):
        return "赛事活动", "赛事", "体育/消费"
    if any(
        k in title
        for k in (
            "国务院",
            "央行",
            "发改委",
            "证监会",
            "工信部",
            "财政部",
            "政治局",
            "两会",
            "会议",
            "听证",
            "立法",
            "关税",
            "政策",
            "白皮书",
        )
    ):
        return "政策会议", "政策", "政策监管"
    if any(
        k in title
        for k in (
            "大会",
            "峰会",
            "论坛",
            "博览会",
            "交易会",
            "展会",
            "发布会",
            "展览",
            "CES",
            "MWC",
            "GTC",
            "WWDC",
            "WAIC",
        )
    ):
        return "产业大会", "大会", "产业催化"
    return "产业大会", "活动", "事件催化"


def _holiday_badge_for(region: str, title: str) -> str:
    prefix = {"CN": "A", "HK": "港", "US": "美"}.get(region, "")
    if "半日" in title:
        return f"{prefix}半日" if prefix else "半日市"
    if "提前" in title:
        return f"{prefix}早收" if prefix else "早收"
    return f"{prefix}休" if prefix else "休市"


async def fetch_cls_calendar(
    cache_dir: Path,
    *,
    anchor: date,
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fac = _facade()
    token_iso = anchor.replace(day=1).isoformat()
    key = f"cls_cal_{token_iso}"

    def _fetch_cls() -> list[dict[str, Any]]:
        # Fetch current month (flag=2) and default upcoming window (flag=0)
        collected: list[dict[str, Any]] = []
        urls = [
            f"https://www.cls.cn/api/calendar/web/list?app=CailianpressWeb&flag=2&os=web&sv=7.7.5&token={anchor.isoformat()}&type=0",
            "https://www.cls.cn/api/calendar/web/list?app=CailianpressWeb&flag=0&os=web&sv=7.7.5&type=0",
        ]
        seen_ids: set[str] = set()
        for url in urls:
            try:
                data = fac._fetch_json_sync(url)
                for day_block in (data.get("data") or []) if isinstance(data, dict) else []:
                    if not isinstance(day_block, dict):
                        continue
                    day_iso = string(day_block.get("calendar_day"), 16)[:10]
                    for it in day_block.get("items") or []:
                        if not isinstance(it, dict):
                            continue
                        cid = str(it.get("id") or "")
                        if cid and cid in seen_ids:
                            continue
                        if cid:
                            seen_ids.add(cid)
                        it["_calendar_day"] = day_iso
                        collected.append(it)
            except Exception as exc:  # noqa: BLE001
                log.debug("cls_calendar_part_failed", error_type=type(exc).__name__)
        return collected

    raw, status = await fac._cached_fetch(cache_dir, key, _fetch_cls, ttl_s=900, refresh=refresh)
    if not isinstance(raw, list):
        return [], {
            "id": "cls_calendar",
            "label": "财联社投资日历与休市",
            "status": status,
            "count": 0,
        }

    items: list[dict[str, Any]] = []
    for it in raw:
        if not isinstance(it, dict):
            continue
        day_iso = string(it.get("_calendar_day") or it.get("calendar_time"), 16)[:10]
        if len(day_iso) != 10:
            continue
        itype = it.get("type")
        cal_time = string(it.get("calendar_time"), 24)
        hhmm = cal_time[11:16] if len(cal_time) >= 16 and cal_time[11:16] != "00:00" else "全天"

        if itype == 2:
            ev = it.get("event")
            if not isinstance(ev, dict):
                ev = {}
            title = string(ev.get("title") or it.get("title"), 240).strip()
            if not title:
                continue
            sub_cat, kind_badge, sector_tag = fac._classify_cls_event(title)
            region, region_label = fac._infer_region_from_text(title, default=("CN", "中国"))
            imp = (
                "high" if (it.get("mark_red") or sub_cat in {"政策会议", "指数调样"}) else "medium"
            )
            items.append(
                {
                    "id": f"cls_evt:{it.get('id') or day_iso}:{hash(title) & 0xFFFF}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": hhmm,
                    "title": title,
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": sub_cat,
                    "kind_badge": kind_badge,
                    "region": region,
                    "region_label": region_label,
                    "currency": "",
                    "importance": imp,
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": sector_tag,
                    "metric_secondary": "",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": sector_tag,
                    "source": "财联社投资日历",
                    "source_url": "https://www.cls.cn/investCalender",
                    "summary": title,
                    "event_study_hint": "适合结合相关板块与主题 ETF 提前布局事件催化窗口。",
                }
            )
        elif itype == 3:
            hol = it.get("holiday")
            if not isinstance(hol, dict):
                hol = {}
            exch = string(hol.get("exchange_name"), 40).strip()
            country = string(hol.get("country"), 24).strip()
            title_body = string(hol.get("title") or it.get("title"), 220).strip()
            if not title_body:
                continue
            # Focus on China, Hong Kong, US exchanges per user preference
            full_text = f"{exch} {country} {title_body}"
            if "香港" in full_text or "港交所" in full_text:
                region, region_label = "HK", "香港"
            elif any(k in full_text for k in ("美国", "纽交所", "纳斯达克", "NYSE", "NASDAQ")):
                region, region_label = "US", "美国"
            elif any(
                k in full_text for k in ("上海", "深圳", "北京", "上交所", "深交所", "沪深", "中国")
            ):
                region, region_label = "CN", "中国"
            else:
                continue
            badge = fac._holiday_badge_for(region, title_body)
            state_txt = (
                "半日市"
                if "半日" in title_body
                else ("提前休市" if "提前" in title_body else "休市一日")
            )
            items.append(
                {
                    "id": f"cls_hol:{day_iso}:{region}:{it.get('id') or 0}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": state_txt[:4],
                    "title": f"{exch or region_label} · {title_body}",
                    "original_title": None,
                    "category": "holidays",
                    "category_label": "休市",
                    "sub_category": "节假休市",
                    "kind_badge": (
                        "半日"
                        if "半日" in title_body
                        else ("早收" if "提前" in title_body else "休市")
                    ),
                    "holiday_badge": badge,
                    "region": region,
                    "region_label": region_label,
                    "currency": "",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": state_txt,
                    "metric_secondary": exch or region_label,
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "交易所休市",
                    "source": "财联社休市日历",
                    "source_url": "https://www.cls.cn/investCalender",
                    "summary": f"{exch or region_label}：{title_body}",
                    "event_study_hint": "跨市场休市或南北向关闭窗口，注意港美/A股流动性切换。",
                }
            )
    return items, {
        "id": "cls_calendar",
        "label": "财联社投资日历与休市",
        "status": status if items else ("empty" if status in {"ready", "cached"} else status),
        "count": len(items),
    }


async def fetch_public_holidays_cn_us_hk(
    cache_dir: Path,
    *,
    years: set[int],
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fac = _facade()
    items: list[dict[str, Any]] = []
    any_ready = False
    any_cached = False

    async def _one_country(year: int, code: str, label: str) -> list[dict[str, Any]]:
        nonlocal any_ready, any_cached
        key = f"holidays_{code}_{year}"
        url = f"https://date.nager.at/api/v3/PublicHolidays/{year}/{code}"
        raw, st = await fac._cached_fetch(
            cache_dir, key, lambda: fac._fetch_json_sync(url), ttl_s=7 * 86400, refresh=refresh
        )
        if st == "ready":
            any_ready = True
        elif st == "cached":
            any_cached = True
        if not isinstance(raw, list):
            return []
        holiday_map = fac._HOLIDAY_ZH_MAP
        out: list[dict[str, Any]] = []
        for row in raw:
            if not isinstance(row, dict):
                continue
            day_iso = string(row.get("date"), 16)[:10]
            if len(day_iso) != 10:
                continue
            local_name = string(row.get("localName"), 80).strip()
            eng_name = string(row.get("name"), 80).strip()
            zh_name = (
                local_name
                if any("\u4e00" <= ch <= "\u9fff" for ch in local_name)
                else holiday_map.get(eng_name)
                or holiday_map.get(local_name)
                or eng_name
                or local_name
            )
            if not zh_name:
                continue
            badge = {"CN": "A休", "HK": "港休", "US": "美休"}.get(code, "休市")
            out.append(
                {
                    "id": f"pub_hol:{code}:{day_iso}:{zh_name}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": "全天",
                    "title": f"{label}法定节假日 · {zh_name}",
                    "original_title": eng_name if eng_name and eng_name != zh_name else None,
                    "category": "holidays",
                    "category_label": "休市",
                    "sub_category": "节假休市",
                    "kind_badge": "节假",
                    "holiday_badge": badge,
                    "region": code,
                    "region_label": label,
                    "currency": "",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": f"{label}节假",
                    "metric_secondary": zh_name[:12],
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "法定节假日",
                    "source": "公众假期日历（中/美/港）",
                    "source_url": "https://date.nager.at/",
                    "summary": f"{label}法定节假日「{zh_name}」，留意对应市场休市与消费/资金节奏。",
                    "event_study_hint": "节假日前后可观察消费旺季催化与跨市场流动性效应。",
                }
            )
        return out

    tasks = [
        _one_country(y, code, label)
        for y in sorted(years)
        for code, label in (("CN", "中国"), ("HK", "香港"), ("US", "美国"))
    ]
    settled = await asyncio.gather(*tasks, return_exceptions=True)
    for out in settled:
        if isinstance(out, list):
            items.extend(out)
    status = "ready" if any_ready else ("cached" if any_cached else "unavailable")
    return items, {
        "id": "public_holidays",
        "label": "中/美/港法定节假日",
        "status": status,
        "count": len(items),
    }


def curated_major_event_items() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ev in _facade()._CURATED_MAJOR_EVENTS:
        out.append(
            {
                "id": ev["id"],
                "date": ev["date"],
                "end_date": ev.get("end_date"),
                "time_label": "全天",
                "title": ev["title"],
                "original_title": None,
                "category": "events",
                "category_label": "活动",
                "sub_category": ev["sub_category"],
                "kind_badge": ev["kind_badge"],
                "region": ev["region"],
                "region_label": ev["region_label"],
                "currency": "",
                "importance": ev["importance"],
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": ev["sector_tag"],
                "metric_secondary": "",
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "sector_tag": ev["sector_tag"],
                "source": "重大大会与赛事排期",
                "source_url": None,
                "summary": ev["summary"],
                "event_study_hint": "年度重磅大会/赛事窗口，适合提前跟踪主题资金与产业链预期。",
            }
        )
    return out
