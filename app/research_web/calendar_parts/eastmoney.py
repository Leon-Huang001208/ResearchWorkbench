"""Eastmoney Datacenter A-share IPO, forecasts, dividends, and unlocks calendar."""

from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..discovery.sources import string
from ._facade import _facade

log = get_logger(__name__)


def _em_query(
    report_name: str, flt: str, sort_col: str, page_size: int = 80
) -> list[dict[str, Any]]:
    qs = urllib.parse.urlencode(
        {
            "reportName": report_name,
            "columns": "ALL",
            "filter": flt,
            "pageNumber": 1,
            "pageSize": page_size,
            "sortColumns": sort_col,
            "sortTypes": -1,
        }
    )
    data = _facade()._fetch_json_sync(f"https://datacenter-web.eastmoney.com/api/data/v1/get?{qs}")
    result = data.get("result") if isinstance(data, dict) else None
    rows = result.get("data") if isinstance(result, dict) else None
    return rows if isinstance(rows, list) else []


async def fetch_eastmoney_calendar(
    cache_dir: Path,
    *,
    start_iso: str,
    end_iso: str,
    full_wl: set[str],
    bare_wl: set[str],
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fac = _facade()
    key = f"em_cal_{start_iso}_{end_iso}"

    def _fetch_all_em() -> dict[str, list[dict[str, Any]]]:
        payload: dict[str, list[dict[str, Any]]] = {}
        queries = (
            (
                "ipo",
                "RPTA_APP_IPOAPPLY",
                f"(APPLY_DATE>='{start_iso}')(APPLY_DATE<='{end_iso}')",
                "APPLY_DATE",
                40,
            ),
            (
                "ipo_list",
                "RPTA_APP_IPOAPPLY",
                f"(LISTING_DATE>='{start_iso}')(LISTING_DATE<='{end_iso}')",
                "LISTING_DATE",
                40,
            ),
            (
                "predict",
                "RPT_PUBLIC_OP_NEWPREDICT",
                f"(NOTICE_DATE>='{start_iso}')(NOTICE_DATE<='{end_iso}')",
                "NOTICE_DATE",
                60,
            ),
            (
                "bonus",
                "RPT_SHAREBONUS_DET",
                f"(EX_DIVIDEND_DATE>='{start_iso}')(EX_DIVIDEND_DATE<='{end_iso}')",
                "EX_DIVIDEND_DATE",
                50,
            ),
            (
                "lift",
                "RPT_LIFT_STAGE",
                f"(FREE_DATE>='{start_iso}')(FREE_DATE<='{end_iso}')",
                "FREE_DATE",
                50,
            ),
        )
        for name, rpt, flt, sort_col, size in queries:
            try:
                payload[name] = fac._em_query(rpt, flt, sort_col, size)
            except Exception as exc:  # noqa: BLE001
                log.debug("em_calendar_sub_failed", report=rpt, error_type=type(exc).__name__)
                payload[name] = []
        return payload

    raw, status = await fac._cached_fetch(
        cache_dir, key, _fetch_all_em, ttl_s=1200, refresh=refresh
    )
    if not isinstance(raw, dict):
        return [], {
            "id": "eastmoney_calendar",
            "label": "东财 A 股新股与公司提醒",
            "status": status,
            "count": 0,
        }

    items: list[dict[str, Any]] = []

    # IPO Subscribe
    for row in raw.get("ipo") or []:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE") or row.get("SECURITY_CODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME") or row.get("SECURITY_NAME_ABBR"), 60).strip() or code
        day = string(row.get("APPLY_DATE"), 16)[:10]
        if not code or len(day) != 10:
            continue
        price = row.get("ISSUE_PRICE")
        price_str = (
            f"发行价 {price}元"
            if price not in (None, "")
            else (string(row.get("MARKET_TYPE_NEW"), 20) or "新股申购")
        )
        is_wl = fac._is_watchlist_match(code, full_wl, bare_wl)
        items.append(
            {
                "id": f"em_ipo_apply:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "09:30",
                "title": f"{name} · 今日新股申购",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "新股",
                "kind_badge": "新股",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": "medium",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "pending",
                "metric_primary": code,
                "metric_secondary": price_str,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": string(row.get("MARKET_TYPE_NEW"), 24) or "A股新股",
                "source": "东方财富新股日历",
                "source_url": f"https://data.eastmoney.com/xg/xg/detail/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）{price_str}，申购代码 {string(row.get('APPLY_CODE'), 16) or '—'}。",
                "event_study_hint": "新股申购日历提醒，可用于跟踪打新节奏与板块抽血效应。",
            }
        )

    # IPO Listing
    for row in raw.get("ipo_list") or []:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE") or row.get("SECURITY_CODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME") or row.get("SECURITY_NAME_ABBR"), 60).strip() or code
        day = string(row.get("LISTING_DATE"), 16)[:10]
        if not code or len(day) != 10:
            continue
        price = row.get("ISSUE_PRICE")
        price_str = f"发行价 {price}元" if price not in (None, "") else "今日上市"
        is_wl = fac._is_watchlist_match(code, full_wl, bare_wl)
        items.append(
            {
                "id": f"em_ipo_list:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "09:30",
                "title": f"{name} · 今日新股上市",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "新股",
                "kind_badge": "上市",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": "high",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "pending",
                "metric_primary": code,
                "metric_secondary": price_str,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": string(row.get("MARKET_TYPE_NEW"), 24) or "A股上市",
                "source": "东方财富新股日历",
                "source_url": f"https://data.eastmoney.com/xg/xg/detail/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）今日上市交易，{price_str}。",
                "event_study_hint": "新股上市首日情绪可作为次新板块与市场风险偏好参考。",
            }
        )

    # Earnings Forecasts (A-share)
    for row in (raw.get("predict") or [])[:30]:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME_ABBR"), 60).strip()
        day = string(row.get("NOTICE_DATE"), 16)[:10]
        if not code or not name or len(day) != 10:
            continue
        ptype = string(row.get("PREDICT_TYPE"), 24) or "业绩预告"
        amp_lo = row.get("ADD_AMP_LOWER")
        amp_hi = row.get("ADD_AMP_UPPER")
        amp_str = ""
        if isinstance(amp_lo, (int, float)) and isinstance(amp_hi, (int, float)):
            amp_str = f"{amp_lo:+.0f}%~{amp_hi:+.0f}%"
        elif isinstance(amp_lo, (int, float)):
            amp_str = f"{amp_lo:+.0f}%"
        is_wl = fac._is_watchlist_match(code, full_wl, bare_wl)
        imp = (
            "high" if (is_wl or ptype in {"预增", "扭亏", "预亏", "首亏", "大幅上升"}) else "medium"
        )
        items.append(
            {
                "id": f"em_predict:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "盘后",
                "title": f"{name} · 业绩预告（{ptype}）",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "财报",
                "kind_badge": "预告",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": imp,
                "previous": None,
                "forecast": None,
                "actual": amp_str or ptype,
                "surprise_direction": (
                    "up"
                    if ptype in {"预增", "略增", "续盈", "扭亏"}
                    else ("down" if ptype in {"预减", "略减", "首亏", "续亏"} else "flat")
                ),
                "metric_primary": code,
                "metric_secondary": amp_str or ptype,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": "业绩预告",
                "source": "东方财富业绩预告",
                "source_url": f"https://data.eastmoney.com/bbsj/yjyg/{code.split('.')[0]}.html",
                "summary": string(row.get("PREDICT_CONTENT"), 240)
                or f"{name} 披露 {ptype} 业绩预告。",
                "event_study_hint": f"可检验 {code} 业绩预告披露后 T-5 ~ T+20 的超额收益漂移。",
            }
        )

    # Dividends Ex-Date
    for row in (raw.get("bonus") or [])[:25]:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME_ABBR"), 60).strip()
        day = string(row.get("EX_DIVIDEND_DATE"), 16)[:10]
        if not code or not name or len(day) != 10:
            continue
        plan = string(row.get("IMPL_PLAN_PROFILE"), 80)
        if not plan and row.get("PRETAX_BONUS_RMB") not in (None, ""):
            plan = f"10派{row.get('PRETAX_BONUS_RMB')}元"
        is_wl = fac._is_watchlist_match(code, full_wl, bare_wl)
        items.append(
            {
                "id": f"em_bonus:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "开盘",
                "title": f"{name} · 分红除权除息",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "交易提醒",
                "kind_badge": "分红",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": "high" if is_wl else "low",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": code,
                "metric_secondary": plan[:20] or "除权除息",
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": "分红除权",
                "source": "东方财富分红日历",
                "source_url": f"https://data.eastmoney.com/yjfp/detail/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）今日除权除息：{plan or '分红实施'}。",
                "event_study_hint": "可跟踪高股息标的填权表现与红利风格资金节奏。",
            }
        )

    # Restricted-Share Unlocks
    lift_rows = sorted(
        [r for r in (raw.get("lift") or []) if isinstance(r, dict)],
        key=lambda r: float(r.get("LIFT_MARKET_CAP") or 0),
        reverse=True,
    )
    for row in lift_rows[:25]:
        code = string(row.get("SECUCODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME_ABBR"), 60).strip() or code
        day = string(row.get("FREE_DATE"), 16)[:10]
        if not code or len(day) != 10:
            continue
        cap_wan = float(row.get("LIFT_MARKET_CAP") or 0)
        cap_yi = cap_wan / 10000.0
        cap_str = (
            f"解禁 {cap_yi:.1f}亿"
            if cap_yi >= 1.0
            else (f"解禁 {cap_wan:.0f}万" if cap_wan > 0 else "限售解禁")
        )
        is_wl = fac._is_watchlist_match(code, full_wl, bare_wl)
        imp = "high" if (is_wl or cap_yi >= 10.0) else "medium"
        items.append(
            {
                "id": f"em_lift:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "开盘",
                "title": f"{name} · 限售股解禁",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "交易提醒",
                "kind_badge": "解禁",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": imp,
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": code,
                "metric_secondary": cap_str,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": "限售解禁",
                "source": "东方财富解禁日历",
                "source_url": f"https://data.eastmoney.com/dxf/q/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）{cap_str}（{string(row.get('FREE_SHARES_TYPE'), 60) or '限售流通'}）。",
                "event_study_hint": f"大额解禁窗口可结合 {code} 历史筹码与 T-5 ~ T+20 表现评估供给压力。",
            }
        )

    return items, {
        "id": "eastmoney_calendar",
        "label": "东财 A 股新股与公司提醒",
        "status": status if items else ("empty" if status in {"ready", "cached"} else status),
        "count": len(items),
    }
