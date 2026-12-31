"""Baidu Gushitong economic data & earnings calendar fetcher."""

from __future__ import annotations

import asyncio
import urllib.parse
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ..discovery.sources import string
from ._facade import _facade


def _normalize_baidu_economic(raw_days: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_days, list):
        return []
    fac = _facade()
    out: list[dict[str, Any]] = []
    for day_block in raw_days:
        if not isinstance(day_block, dict):
            continue
        day_iso = string(day_block.get("date"), 16).strip()[:10]
        rows = day_block.get("list")
        if not day_iso or len(day_iso) != 10 or not isinstance(rows, list):
            continue
        for idx, row in enumerate(rows[:150]):
            if not isinstance(row, dict):
                continue
            title = string(row.get("title"), 220).strip()
            if not title:
                continue
            t_str = string(row.get("time"), 16).strip()
            time_label = t_str[:5] if len(t_str) >= 5 and ":" in t_str else "全天"
            star_raw = str(row.get("star") or "1").strip()
            imp = (
                "high" if star_raw in {"3", "4", "5"} else ("medium" if star_raw == "2" else "low")
            )
            # Keep major regions or >=2-star items to suppress micro-country noise
            region, region_label = fac._infer_region_from_text(title)
            if region == "GLOBAL" and imp == "low":
                continue
            prev_v = fac._clean_val(row.get("formerVal"))
            fcst_v = fac._clean_val(row.get("indicateVal"))
            act_v = fac._clean_val(row.get("pubVal"))
            surprise = fac.compute_surprise_direction(act_v, fcst_v, prev_v)
            parts = []
            if prev_v:
                parts.append(f"前值 {prev_v}")
            if fcst_v:
                parts.append(f"预期 {fcst_v}")
            if act_v:
                parts.append(f"公布 {act_v}")
            out.append(
                {
                    "id": f"baidu_eco:{day_iso}:{time_label}:{idx}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": time_label,
                    "title": title,
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": region,
                    "region_label": region_label,
                    "currency": "",
                    "importance": imp,
                    "previous": prev_v,
                    "forecast": fcst_v,
                    "actual": act_v,
                    "surprise_direction": surprise,
                    "metric_primary": act_v or "待公布",
                    "metric_secondary": (
                        f"预期 {fcst_v}" if fcst_v else (f"前值 {prev_v}" if prev_v else "")
                    ),
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "",
                    "source": "百度股市通财经日历",
                    "source_url": "https://gushitong.baidu.com/",
                    "summary": " · ".join(parts) if parts else "全球宏观经济指标排期。",
                    "event_study_hint": "可结合该指标历史公布窗口在「事件与日历研究」检验 T-5 ~ T+20 表现。",
                }
            )
    return out


def _normalize_baidu_earnings(
    raw_days: Any,
    *,
    market: str,
    full_wl: set[str],
    bare_wl: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(raw_days, list):
        return []
    fac = _facade()
    mkt_region = {"us": ("US", "美国"), "hk": ("HK", "香港"), "ab": ("CN", "中国")}.get(
        market, ("GLOBAL", "全球")
    )
    out: list[dict[str, Any]] = []
    for day_block in raw_days:
        if not isinstance(day_block, dict):
            continue
        day_iso = string(day_block.get("date"), 16).strip()[:10]
        rows = day_block.get("list")
        if not day_iso or len(day_iso) != 10 or not isinstance(rows, list):
            continue

        # Sort by market cap descending so blue chips always rank first
        def _cap(item: Any) -> float:
            try:
                return float(item.get("capitalization") or 0) if isinstance(item, dict) else 0.0
            except (TypeError, ValueError):
                return 0.0

        sorted_rows = sorted(rows, key=_cap, reverse=True)
        kept = 0
        for row in sorted_rows:
            if not isinstance(row, dict):
                continue
            code = string(row.get("code"), 24).strip().upper()
            name = string(row.get("name"), 80).strip()
            if not code or not name:
                continue
            cap = _cap(row)
            if market == "hk" and code.isdigit():
                code_norm = f"{code.zfill(5)}.HK"
            elif market == "ab" and code.isdigit() and len(code) == 6:
                suffix = (
                    "SH"
                    if code.startswith(("6", "9"))
                    else ("BJ" if code.startswith(("4", "8")) else "SZ")
                )
                code_norm = f"{code}.{suffix}"
            else:
                code_norm = code
            is_wl = fac._is_watchlist_match(code_norm, full_wl, bare_wl)
            # Keep top 12 by cap per day per market plus any watchlist match
            if not is_wl and kept >= 12:
                continue
            kept += 1
            rpt_type = string(row.get("reportType"), 120).strip() or "财报发布"
            time_hint = "盘前" if "盘前" in rpt_type else ("盘后" if "盘后" in rpt_type else "财报")
            imp = "high" if (is_wl or cap >= 2e10) else "medium"
            out.append(
                {
                    "id": f"baidu_earn:{market}:{day_iso}:{code_norm}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": time_hint,
                    "title": f"{name} · 财报发布",
                    "original_title": None,
                    "category": "company",
                    "category_label": "公司",
                    "sub_category": "财报",
                    "kind_badge": "财报",
                    "region": mkt_region[0],
                    "region_label": mkt_region[1],
                    "currency": "USD" if market == "us" else ("HKD" if market == "hk" else "CNY"),
                    "importance": imp,
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": code_norm,
                    "metric_secondary": rpt_type[:22],
                    "is_watchlist": is_wl,
                    "stock_code": code_norm,
                    "stock_name": name,
                    "sector_tag": f"{mkt_region[1]}财报",
                    "source": "百度股市通财报日历",
                    "source_url": "https://gushitong.baidu.com/",
                    "summary": f"{name}（{code_norm}）{rpt_type}。",
                    "event_study_hint": f"可针对 {code_norm} 财报发布窗口开展 T-5 ~ T+20 历史超额收益检验。",
                }
            )
    return out


async def fetch_baidu_calendar(
    cache_dir: Path,
    *,
    start_iso: str,
    end_iso: str,
    full_wl: set[str],
    bare_wl: set[str],
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fac = _facade()
    eco_key = f"baidu_eco_{start_iso}_{end_iso}"
    us_key = f"baidu_earn_us_{start_iso}_{end_iso}"
    hk_key = f"baidu_earn_hk_{start_iso}_{end_iso}"

    def _get_baidu(cate: str, market: str) -> Any:
        # Baidu financecalendar rejects spans wider than ~14 days; split month windows into <=12-day chunks.
        try:
            d0 = date.fromisoformat(start_iso)
            d1 = date.fromisoformat(end_iso)
        except ValueError:
            return []
        merged: list[Any] = []
        cur = d0
        while cur <= d1:
            chunk_end = min(cur + timedelta(days=11), d1)
            qs = urllib.parse.urlencode(
                {
                    "start_date": cur.isoformat(),
                    "end_date": chunk_end.isoformat(),
                    "market": market,
                    "cate": cate,
                }
            )
            data = fac._fetch_json_sync(f"https://finance.pae.baidu.com/api/financecalendar?{qs}")
            res = data.get("Result") if isinstance(data, dict) else None
            if isinstance(res, list):
                merged.extend(res)
            cur = chunk_end + timedelta(days=1)
        return merged

    (eco_raw, eco_st), (us_raw, us_st), (hk_raw, hk_st) = await asyncio.gather(
        fac._cached_fetch(
            cache_dir, eco_key, lambda: _get_baidu("economic_data", ""), ttl_s=600, refresh=refresh
        ),
        fac._cached_fetch(
            cache_dir, us_key, lambda: _get_baidu("report_time", "us"), ttl_s=1800, refresh=refresh
        ),
        fac._cached_fetch(
            cache_dir, hk_key, lambda: _get_baidu("report_time", "hk"), ttl_s=1800, refresh=refresh
        ),
    )

    items = [
        *fac._normalize_baidu_economic(eco_raw),
        *fac._normalize_baidu_earnings(us_raw, market="us", full_wl=full_wl, bare_wl=bare_wl),
        *fac._normalize_baidu_earnings(hk_raw, market="hk", full_wl=full_wl, bare_wl=bare_wl),
    ]
    status = (
        "ready" if "ready" in {eco_st, us_st, hk_st} else ("cached" if items else "unavailable")
    )
    return items, {
        "id": "baidu_finance_calendar",
        "label": "百度股市通宏观与海外财报",
        "status": status,
        "count": len(items),
    }
