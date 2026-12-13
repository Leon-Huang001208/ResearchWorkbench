"""Track A / M3 · V2-1.4: 60+ Strictly PIT Macro Liquidity, Market Drain Ledger & High-Frequency Industry Spot Backfill.

Expands `macro_series_pit` from 12 baseline series to 75+ authentic historical series and populates
`commodity_spot_fundamentals_pit` and `industry_alt_series_pit`:
- China Money, Credit & Liquidity: TSF (社融), New RMB Loans, M0/M1/M2 & M1-M2 Scissors, Household/Total Deposits,
  PBOC Balance Sheet, RRR, LPR 1Y/5Y, NIFD Macro Leverage (Household/Corporate/Gov/Total).
- China Growth, Inflation & Sentiment: CPI, PPI & PPI-CPI Scissors, NBS Mfg & Non-Mfg PMI, Caixin Mfg/Srv/Comp PMI,
  GDP, Industrial Value-Added, Retail Sales, FAI, Exports/Imports/Trade Balance, Fiscal Revenue, Urban Unemployment,
  Real Estate Climate, Electricity Consumption, Consumer Confidence, Enterprise Boom.
- Rates, Cross-Asset & Global Liquidity (FRED + AKShare): CN/US 2Y/10Y & Term Spreads, CN-US 10Y Spread,
  Fed Funds (`DFF`), SOFR, Broad USD (`DTWEXBGS`), US 10Y Breakeven Inflation (`T10YIE`), US HY OAS (`BAMLH0A0HYM2`),
  VIX (`VIXCLS`), Fed Total Assets (`WALCL`), US Treasury TGA (`WTREGEN`), US CPI/Unemployment/Payrolls.
- Market Drain Ledger, Cross-Border Flows & PBOC Gold:
  * PBOC Gold Reserves & Monthly Net Purchases (`CN_PBOC_GOLD_RESERVES`, `CN_PBOC_GOLD_NET_BUY`), FX Reserves
  * HK Southbound Daily & Cumulative Net Flows (`HK_SOUTHBOUND_NET_BUY`, `HK_SOUTHBOUND_CUM`)
  * A-share Market Margin Balance (`CN_MARGIN_BALANCE_SH`, `CN_MARGIN_BALANCE_SZ`, `CN_MARGIN_BALANCE_TOTAL`)
  * IPO Drain Ledger from `RPTA_APP_IPOAPPLY` (`CN_IPO_COUNT_MONTHLY`, `CN_IPO_RAISE_MONTHLY`) + Equity Financing
- Industry High-Frequency Spot & Cycle Proxies:
  * Agriculture / Hog & Egg Cycle: Hog spot (`spot_hog_*_soozhu`), Corn, Soybean, Hog-Corn Ratio, Agri/Veg Indices,
    plus Hog/Egg continuous futures derived monthly cycle proxies
  * Metals & Energy Spot: SGE Gold/Silver benchmarks, Energy/Commodity/Construction Price Indices, WTI Crude (`DCOILWTICO`)
  * Shipping & Freight: BDI, BCI, BPI, BCTI, BDTI, BSI
  * Semicon (DRAM/NAND cycle proxies) & North America Cloud Big-4 CapEx:
    - Official SEC EDGAR XBRL quarterly CapEx for MSFT / GOOGL / AMZN / META + Big-4 Aggregate (exact `filed` PIT dates!)
    - FRED Semiconductor Mfg PPI (`PCU334413334413`), Electronic Components PPI (`WPU1178`), Semicon Industrial Production (`IPG3344S`),
      and Yiwu Electronic Price Index

Strict PIT & DQ Firewall compliance:
- Every monthly/quarterly macro indicator carries an official NBS / PBOC / Customs / BLS / SEC publication lag offset
  and MUST pass `dq_firewall.validate_macro_series_pit_batch` (`DQ5_MACRO_LAG`) before persistence.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import logging
import math
import re
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.ingest.backfill_financials_pit import fetch_eastmoney_report_pages
from research_engine.ingest.dq_firewall import persist_quarantine, validate_macro_series_pit_batch
from research_engine.ingest.lake_store import (
    connect_research,
    ensure_databases,
    lake_write_lock,
    record_sync_run,
    refresh_data_catalog_stats,
    register_raw_original,
    update_watermark,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.sync_market import strip_proxies

log = logging.getLogger(__name__)

MACRO_COLS: list[str] = [
    "series_id",
    "business_date",
    "available_at",
    "pit_basis",
    "value",
    "frequency",
    "release_lag_days",
    "extra_json",
    "source",
]

SPOT_COLS: list[str] = [
    "series_id",
    "business_date",
    "available_at",
    "pit_basis",
    "commodity",
    "metric_type",
    "value",
    "unit",
    "extra_json",
    "source",
]

ALT_COLS: list[str] = [
    "series_id",
    "business_date",
    "available_at",
    "pit_basis",
    "domain_tag",
    "value",
    "unit",
    "extra_json",
    "source",
]

# Official SEC EDGAR CIKs for North America Cloud Big-4 CapEx
SEC_CLOUD_BIG4: tuple[tuple[str, str, str], ...] = (
    ("MSFT", "0000789019", "PaymentsToAcquirePropertyPlantAndEquipment"),
    ("GOOGL", "0001652044", "PaymentsToAcquirePropertyPlantAndEquipment"),
    ("AMZN", "0001018724", "PaymentsToAcquirePropertyPlantAndEquipment"),
    ("META", "0001326801", "PaymentsToAcquirePropertyPlantAndEquipment"),
)

# Public FRED CSV series (daily/weekly/monthly) with explicit official release lag rules
FRED_SERIES_SPECS: tuple[tuple[str, str, str, int, str, str], ...] = (
    # (fred_id, series_id, frequency, lag_day_of_next_month_or_days, category_target, unit)
    ("DFF", "US_FED_FUNDS_EFF", "daily", 1, "macro", "pct"),
    ("SOFR", "US_SOFR", "daily", 1, "macro", "pct"),
    ("DTWEXBGS", "US_BROAD_USD_IDX", "daily", 1, "macro", "index"),
    ("T10YIE", "US_10Y_BREAKEVEN_INFL", "daily", 1, "macro", "pct"),
    ("BAMLH0A0HYM2", "US_HY_CREDIT_OAS", "daily", 1, "macro", "pct"),
    ("VIXCLS", "US_VIX_INDEX", "daily", 1, "macro", "index"),
    ("DCOILWTICO", "GLOBAL_WTI_CRUDE_SPOT", "daily", 1, "spot:crude_oil", "usd_bbl"),
    ("WALCL", "US_FED_TOTAL_ASSETS", "weekly", 2, "macro", "million_usd"),
    ("WTREGEN", "US_TREASURY_TGA_CASH", "weekly", 2, "macro", "million_usd"),
    ("PCU334413334413", "US_SEMICON_PPI_MEMORY_PROXY", "monthly", 16, "alt:semicon", "index"),
    ("WPU1178", "US_ELECTRONIC_COMP_PPI", "monthly", 16, "alt:semicon", "index"),
    ("IPG3344S", "US_SEMICON_IND_PROD", "monthly", 18, "alt:semicon", "index"),
    ("CPIAUCSL", "US_CPI_INDEX", "monthly", 15, "macro", "index"),
    ("UNRATE", "US_UNEMPLOYMENT_RATE", "monthly", 10, "macro", "pct"),
    ("PAYEMS", "US_NONFARM_PAYROLLS", "monthly", 10, "macro", "thousand_persons"),
)


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    text = str(val).strip().replace("%", "").replace(",", "")
    if not text or text in {".", "-", "nan", "NaN", "None"}:
        return None
    try:
        num = float(text)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _iso_date(val: Any) -> str | None:
    if not val:
        return None
    text = str(val).strip()[:10]
    if len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    try:
        date.fromisoformat(text)
        return text
    except ValueError:
        return None


def parse_month_with_official_lag(
    ym_raw: Any,
    *,
    release_day_next_month: int = 15,
    same_month_day: int | None = None,
) -> tuple[str, str] | None:
    """Convert a monthly period string into `(business_date, available_at)` enforcing official lag."""
    text = str(ym_raw or "").strip()
    m = re.search(r"(19\d{2}|20\d{2})\D{0,2}(\d{1,2})", text)
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    if not (1 <= mo <= 12):
        return None
    biz = f"{y:04d}-{mo:02d}-28"
    if same_month_day is not None:
        max_day = calendar.monthrange(y, mo)[1]
        avail = f"{y:04d}-{mo:02d}-{min(max_day, max(1, same_month_day)):02d}"
    else:
        ny, nmo = (y + 1, 1) if mo == 12 else (y, mo + 1)
        avail = f"{ny:04d}-{nmo:02d}-{min(28, max(1, release_day_next_month)):02d}"
    return biz, avail


def parse_quarter_with_official_lag(
    q_raw: Any,
    *,
    release_day_next_month: int = 20,
) -> tuple[str, str] | None:
    """Convert a quarterly string (e.g. '2026年第1-3季度', '2026Q3', '2024-12-31', '2024-12') into `(business_date, available_at)`."""
    text = str(q_raw or "").strip()
    # 1. Explicit YYYY-MM-DD or YYYY-MM date strings (never misparse day '31' as Q1!)
    m_ymd = re.fullmatch(r"(19\d{2}|20\d{2})[-/年](\d{1,2})(?:[-/月](\d{1,2})日?)?", text)
    if m_ymd:
        y, mo = int(m_ymd.group(1)), int(m_ymd.group(2))
        if mo in (3, 6, 9, 12):
            day = "31" if mo in (3, 12) else "30"
            biz = f"{y:04d}-{mo:02d}-{day}"
            ny, nmo = (y + 1, 1) if mo == 12 else (y, mo + 1)
            avail = f"{ny:04d}-{nmo:02d}-{min(28, release_day_next_month):02d}"
            return biz, avail
        return None
    m_yr = re.search(r"(19\d{2}|20\d{2})", text)
    if not m_yr:
        return None
    y = int(m_yr.group(1))
    # 2. Explicit quarter expressions: '2026Q3', '2026年第1-4季度', '2026年第1季度'
    tail = text[m_yr.end() :]
    m_q = re.search(r"(?:[Qq]([1-4])|第(?:\d+-)?([1-4])季度|([1-4])季度)", tail)
    if not m_q:
        return None
    q = int(m_q.group(1) or m_q.group(2) or m_q.group(3))
    q_month = {1: 3, 2: 6, 3: 9, 4: 12}[q]
    q_day = 31 if q_month in (3, 12) else 30
    biz = f"{y:04d}-{q_month:02d}-{q_day:02d}"
    ny, nmo = (y + 1, 1) if q_month == 12 else (y, q_month + 1)
    avail = f"{ny:04d}-{nmo:02d}-{min(28, release_day_next_month):02d}"
    return biz, avail


def _make_macro_row(
    series_id: str,
    business_date: str,
    available_at: str,
    value: float,
    *,
    frequency: str,
    source: str,
    pit_basis: str = "official_release",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "series_id": series_id.upper(),
        "business_date": business_date,
        "available_at": available_at,
        "pit_basis": pit_basis,
        "value": float(value),
        "frequency": frequency,
        "extra_json": json.dumps(extra, ensure_ascii=False) if extra else None,
        "source": source,
    }


def _collect_akshare_china_macro(
    ref_today: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Collect China liquidity, inflation, growth, sentiment, gold, shipping & spot series from AKShare."""
    import akshare as ak

    today_str = ref_today.isoformat()
    macro_rows: list[dict[str, Any]] = []
    spot_rows: list[dict[str, Any]] = []
    alt_rows: list[dict[str, Any]] = []
    errors: list[str] = []

    def _safe(label: str, fn: Any) -> pd.DataFrame | None:
        try:
            df = fn()
            if df is None or df.empty:
                errors.append(f"{label}:empty")
                return None
            return df
        except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            log.warning("macro_ak_fetch_failed label=%s err=%s", label, exc)
            errors.append(f"{label}:{type(exc).__name__}")
            return None

    # 1. Social Financing (社融规模增量及分项) — PBOC mid-next-month (15th)
    df = _safe("social_financing", ak.macro_china_social_financing)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_month_with_official_lag(r[c0], release_day_next_month=15)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            for col_name, sid in [
                ("社会融资规模增量", "CN_TSF_INCREMENT"),
                ("其中-人民币贷款", "CN_TSF_RMB_LOAN"),
                ("其中-企业债券", "CN_TSF_CORP_BOND"),
                ("其中-委托贷款", "CN_TSF_ENTRUST_LOAN"),
                ("其中-信托贷款", "CN_TSF_TRUST_LOAN"),
            ]:
                if col_name in df.columns:
                    v = _f(r[col_name])
                    if v is not None:
                        macro_rows.append(
                            _make_macro_row(
                                sid, biz, avail, v, frequency="monthly", source="akshare_pboc_tsf"
                            )
                        )

    # 2. Money Supply M0/M1/M2 (levels + YoY) & M1-M2 Scissors
    df = _safe("money_supply_em", ak.macro_china_money_supply_em)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_month_with_official_lag(r[c0], release_day_next_month=15)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            m1_yoy = _f(r.get("货币(M1)-同比增长"))
            m2_yoy = _f(r.get("货币和准货币(M2)-同比增长"))
            for col_name, sid in [
                ("货币和准货币(M2)-数量(亿元)", "CN_M2_LEVEL"),
                ("货币(M1)-数量(亿元)", "CN_M1_LEVEL"),
                ("流通中的现金(M0)-数量(亿元)", "CN_M0_LEVEL"),
                ("流通中的现金(M0)-同比增长", "CN_M0_YOY"),
                ("货币(M1)-同比增长", "CN_M1_YOY"),
                ("货币和准货币(M2)-同比增长", "CN_M2_YOY"),
            ]:
                if col_name in df.columns:
                    v = _f(r[col_name])
                    if v is not None:
                        macro_rows.append(
                            _make_macro_row(
                                sid, biz, avail, v, frequency="monthly", source="akshare_pboc_m"
                            )
                        )
            if m1_yoy is not None and m2_yoy is not None:
                macro_rows.append(
                    _make_macro_row(
                        "CN_M1_M2_SCISSORS",
                        biz,
                        avail,
                        round(m1_yoy - m2_yoy, 4),
                        frequency="monthly",
                        source="derived_pboc",
                        pit_basis="derived_reference",
                    )
                )

    # 3. Household / Corporate / Total Deposits & RMB Loans
    df = _safe("deposit", ak.macro_china_deposit)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_month_with_official_lag(r[c0], release_day_next_month=15)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            for col_name, sid in [
                ("当月", "CN_NEW_DEPOSIT_MONTHLY"),
                ("同比增长", "CN_NEW_DEPOSIT_YOY"),
                ("累计", "CN_DEPOSIT_CUM"),
            ]:
                if col_name in df.columns:
                    v = _f(r[col_name])
                    if v is not None:
                        macro_rows.append(
                            _make_macro_row(
                                sid,
                                biz,
                                avail,
                                v,
                                frequency="monthly",
                                source="akshare_pboc_deposit",
                            )
                        )

    df = _safe("rmb_deposit_ths", ak.macro_china_rmb_deposit_ths)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_month_with_official_lag(r[c0], release_day_next_month=15)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            for col_name, sid in [
                ("新增储蓄存款-数量", "CN_HOUSEHOLD_DEPOSIT_NEW"),
                ("新增企业存款-数量", "CN_CORP_DEPOSIT_NEW"),
                ("新增存款-数量", "CN_TOTAL_DEPOSIT_BAL"),
            ]:
                if col_name in df.columns:
                    v = _f(r[col_name])
                    if v is not None:
                        macro_rows.append(
                            _make_macro_row(
                                sid,
                                biz,
                                avail,
                                v,
                                frequency="monthly",
                                source="akshare_ths_deposit",
                            )
                        )

    # 4. PBOC Monthly Gold Reserves & FX Reserves (plus derived Monthly Net Gold Purchases!)
    df = _safe("fx_gold_em", ak.macro_china_fx_gold_em)
    if df is not None:
        c0 = df.columns[0]
        gold_pts: list[tuple[str, str, float]] = []
        for _, r in df.iterrows():
            parsed = parse_month_with_official_lag(r[c0], release_day_next_month=8)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            g_val = _f(r.get("黄金储备-数值"))
            fx_val = _f(r.get("国家外汇储备-数值"))
            if g_val is not None:
                gold_pts.append((biz, avail, g_val))
                macro_rows.append(
                    _make_macro_row(
                        "CN_PBOC_GOLD_RESERVES",
                        biz,
                        avail,
                        g_val,
                        frequency="monthly",
                        source="akshare_pboc_fx_gold",
                    )
                )
            if fx_val is not None:
                macro_rows.append(
                    _make_macro_row(
                        "CN_FX_RESERVES_USD_100M",
                        biz,
                        avail,
                        fx_val,
                        frequency="monthly",
                        source="akshare_pboc_fx_gold",
                    )
                )
        gold_pts.sort(key=lambda x: x[0])
        for idx in range(1, len(gold_pts)):
            biz, avail, val = gold_pts[idx]
            prev_val = gold_pts[idx - 1][2]
            delta = round(val - prev_val, 4)
            macro_rows.append(
                _make_macro_row(
                    "CN_PBOC_GOLD_NET_BUY",
                    biz,
                    avail,
                    delta,
                    frequency="monthly",
                    source="derived_pboc_gold",
                    pit_basis="derived_reference",
                )
            )
            alt_rows.append(
                {
                    "series_id": "CN_PBOC_GOLD_NET_BUY",
                    "business_date": biz,
                    "available_at": avail,
                    "pit_basis": "derived_reference",
                    "domain_tag": "pboc_gold",
                    "value": delta,
                    "unit": "10k_oz_or_usd_delta",
                    "extra_json": json.dumps({"level": val, "prev_level": prev_val}),
                    "source": "derived_pboc_gold",
                }
            )

    # 5. NIFD Quarterly Macro Leverage Ratios (Household / Corporate / Gov / Real Economy)
    df = _safe("leverage_nifd", ak.macro_china_leverage_nifd)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_quarter_with_official_lag(r[c0], release_day_next_month=25)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            for col_name, sid in [
                ("居民部门", "CN_LEVERAGE_HOUSEHOLD"),
                ("非金融企业部门", "CN_LEVERAGE_CORPORATE"),
                ("政府部门", "CN_LEVERAGE_GOVERNMENT"),
                ("实体经济部门", "CN_LEVERAGE_REAL_ECON"),
            ]:
                if col_name in df.columns:
                    v = _f(r[col_name])
                    if v is not None:
                        macro_rows.append(
                            _make_macro_row(
                                sid, biz, avail, v, frequency="quarterly", source="akshare_nifd"
                            )
                        )

    # 6. PBOC Reserve Requirement Ratio (RRR — published date -> available_at)
    df = _safe("reserve_req", ak.macro_china_reserve_requirement_ratio)
    if df is not None:
        for _, r in df.iterrows():
            pub = _iso_date(r.get("公布时间"))
            eff = _iso_date(r.get("生效时间")) or pub
            if not pub or pub > today_str:
                continue
            biz = min(pub, eff) if eff else pub
            for col_name, sid in [
                ("大型金融机构-调整后", "CN_RRR_LARGE_BANKS"),
                ("中小金融机构-调整后", "CN_RRR_SMALL_BANKS"),
            ]:
                if col_name in df.columns:
                    v = _f(r[col_name])
                    if v is not None:
                        macro_rows.append(
                            _make_macro_row(
                                sid, biz, pub, v, frequency="daily", source="akshare_pboc_rrr"
                            )
                        )

    # 7. NBS PMI (Non-Mfg — released on the last calendar day of the reference month) + Caixin PMIs
    df = _safe("pmi_nbs", ak.macro_china_pmi)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_month_with_official_lag(r[c0], same_month_day=31)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            v = _f(r.get("非制造业-指数"))
            if v is not None:
                macro_rows.append(
                    _make_macro_row(
                        "CN_PMI_NON_MFG",
                        biz,
                        avail,
                        v,
                        frequency="monthly",
                        source="akshare_nbs_pmi",
                    )
                )

    for label, fn, sid in [
        ("cx_pmi_mfg", ak.macro_china_pmi_manufacturing_cx, "CN_CAIXIN_PMI_MFG"),
        ("cx_pmi_srv", ak.macro_china_pmi_services_cx, "CN_CAIXIN_PMI_SRV"),
        ("cx_pmi_cmp", ak.macro_china_pmi_composite_cx, "CN_CAIXIN_PMI_COMP"),
    ]:
        df = _safe(label, fn)
        if df is not None:
            dcol = df.columns[0]
            vcol = df.columns[1]
            for _, r in df.iterrows():
                dt = _iso_date(r[dcol])
                v = _f(r[vcol])
                if not dt or v is None:
                    continue
                # Caixin PMI is published on 1st-3rd business day of next month -> lag >= 3 days
                d_obj = date.fromisoformat(dt)
                ny, nmo = (
                    (d_obj.year + 1, 1) if d_obj.month == 12 else (d_obj.year, d_obj.month + 1)
                )
                biz = f"{d_obj.year:04d}-{d_obj.month:02d}-28"
                avail = f"{ny:04d}-{nmo:02d}-05"
                if avail <= today_str:
                    macro_rows.append(
                        _make_macro_row(
                            sid, biz, avail, v, frequency="monthly", source="akshare_caixin_pmi"
                        )
                    )

    # 8. China Real Activity: GDP, Industrial Value Added, Retail, FAI, Customs, Fiscal, Unemployment, Real Estate, Electricity, Confidence
    df = _safe("gdp", ak.macro_china_gdp)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_quarter_with_official_lag(r[c0], release_day_next_month=18)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            v = _f(r.get("国内生产总值-同比增长"))
            if v is not None:
                macro_rows.append(
                    _make_macro_row(
                        "CN_GDP_YOY", biz, avail, v, frequency="quarterly", source="akshare_nbs_gdp"
                    )
                )

    monthly_specs: list[tuple[str, Any, int, list[tuple[str, str]]]] = [
        (
            "ind_val",
            ak.macro_china_industrial_value_added,
            16,
            [("同比增长", "CN_INDUSTRIAL_VA_YOY")],
        ),
        ("retail", ak.macro_china_consumer_goods_retail, 16, [("同比增长", "CN_RETAIL_SALES_YOY")]),
        ("fai", ak.macro_china_fixed_asset_investment, 16, [("同比增长", "CN_FAI_YOY")]),
        (
            "customs",
            ak.macro_china_customs_trade,
            10,
            [
                ("当月出口额-同比增长", "CN_EXPORTS_YOY"),
                ("当月进口额-同比增长", "CN_IMPORTS_YOY"),
                ("当月出口额-金额", "CN_EXPORTS_USD"),
                ("当月进口额-金额", "CN_IMPORTS_USD"),
            ],
        ),
        ("fdi", ak.macro_china_fdi, 18, [("当月-同比增长", "CN_FDI_YOY")]),
        ("fiscal", ak.macro_china_fiscal_revenue, 20, [("当月-同比增长", "CN_FISCAL_REV_YOY")]),
        ("real_estate", ak.macro_china_real_estate, 16, [("最新值", "CN_REAL_ESTATE_CLIMATE")]),
        (
            "elec",
            ak.macro_china_society_electricity,
            16,
            [("全社会用电量-同比", "CN_ELECTRICITY_YOY")],
        ),
        (
            "cons_conf",
            ak.macro_china_consumer_confidence,
            25,
            [("消费者信心指数-指数值", "CN_CONSUMER_CONFIDENCE")],
        ),
        (
            "stk_fin_ths",
            ak.macro_china_stock_financing_ths,
            10,
            [
                ("募集资金", "CN_EQUITY_FINANCING_TOTAL"),
                ("首发募集资金", "CN_EQUITY_FINANCING_IPO"),
                ("增发募集资金", "CN_EQUITY_FINANCING_SEO"),
            ],
        ),
    ]
    for label, fn, lag_day, mappings in monthly_specs:
        df = _safe(label, fn)
        if df is None:
            continue
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_month_with_official_lag(r[c0], release_day_next_month=lag_day)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            for col_name, sid in mappings:
                if col_name in df.columns:
                    v = _f(r[col_name])
                    if v is not None:
                        macro_rows.append(
                            _make_macro_row(
                                sid, biz, avail, v, frequency="monthly", source=f"akshare_{label}"
                            )
                        )

    # Urban unemployment (long format: date, item, value)
    df = _safe("unemp", ak.macro_china_urban_unemployment)
    if df is not None and {"date", "item", "value"} <= set(df.columns):
        sub = df[df["item"].astype(str).str.contains("全国城镇调查失业率")]
        for _, r in sub.iterrows():
            parsed = parse_month_with_official_lag(r["date"], release_day_next_month=16)
            v = _f(r["value"])
            if parsed and v is not None and parsed[1] <= today_str:
                macro_rows.append(
                    _make_macro_row(
                        "CN_URBAN_UNEMPLOYMENT",
                        parsed[0],
                        parsed[1],
                        v,
                        frequency="monthly",
                        source="akshare_nbs_unemp",
                    )
                )

    # Enterprise boom (quarterly)
    df = _safe("ent_boom", ak.macro_china_enterprise_boom_index)
    if df is not None:
        c0 = df.columns[0]
        for _, r in df.iterrows():
            parsed = parse_quarter_with_official_lag(r[c0], release_day_next_month=20)
            v = _f(r.get("企业景气指数-指数"))
            if parsed and v is not None and parsed[1] <= today_str:
                macro_rows.append(
                    _make_macro_row(
                        "CN_ENTERPRISE_BOOM_IDX",
                        parsed[0],
                        parsed[1],
                        v,
                        frequency="quarterly",
                        source="akshare_nbs_boom",
                    )
                )

    # 9. Daily Shipping, Commodity Price Indices, Agriculture, Electronic & Metals Spot
    daily_idx_specs: list[tuple[str, Any, str, str | None, str | None]] = [
        ("bdi", ak.macro_shipping_bdi, "GLOBAL_SHIPPING_BDI", None, "shipping"),
        ("bci", ak.macro_shipping_bci, "GLOBAL_SHIPPING_BCI", None, "shipping"),
        ("bpi", ak.macro_shipping_bpi, "GLOBAL_SHIPPING_BPI", None, "shipping"),
        ("bcti", ak.macro_shipping_bcti, "GLOBAL_SHIPPING_BCTI", None, "shipping"),
        ("bdti", ak.macro_china_bdti_index, "GLOBAL_SHIPPING_BDTI", None, "shipping"),
        ("bsi", ak.macro_china_bsi_index, "GLOBAL_SHIPPING_BSI", None, "shipping"),
        (
            "comm_idx",
            ak.macro_china_commodity_price_index,
            "CN_COMMODITY_PRICE_IDX",
            "commodity_basket",
            None,
        ),
        ("energy_idx", ak.macro_china_energy_index, "CN_ENERGY_PRICE_IDX", "energy_basket", None),
        (
            "agri_idx",
            ak.macro_china_agricultural_index,
            "CN_AGRI_HOG_CYCLE_IDX",
            "agriculture",
            None,
        ),
        (
            "agri_prod",
            ak.macro_china_agricultural_product,
            "CN_AGRI_PRODUCT_PRICE_IDX",
            "agriculture",
            None,
        ),
        (
            "veg_basket",
            ak.macro_china_vegetable_basket,
            "CN_VEG_BASKET_PRICE_IDX",
            "food_basket",
            None,
        ),
        (
            "const_idx",
            ak.macro_china_construction_index,
            "CN_CONSTRUCTION_PRICE_IDX",
            "steel_building",
            None,
        ),
        ("yw_elec", ak.macro_china_yw_electronic_index, "CN_YIWU_ELECTRONIC_IDX", None, "semicon"),
    ]
    for label, fn, sid, spot_comm, alt_tag in daily_idx_specs:
        df = _safe(label, fn)
        if df is None:
            continue
        dcol = "日期" if "日期" in df.columns else df.columns[0]
        vcol = "最新值" if "最新值" in df.columns else df.columns[1]
        for _, r in df.iterrows():
            dt = _iso_date(r[dcol])
            v = _f(r[vcol])
            if not dt or v is None or dt > today_str:
                continue
            macro_rows.append(
                _make_macro_row(
                    sid,
                    dt,
                    dt,
                    v,
                    frequency="daily",
                    source=f"akshare_{label}",
                    pit_basis="vendor_native",
                )
            )
            if spot_comm:
                spot_rows.append(
                    {
                        "series_id": sid,
                        "business_date": dt,
                        "available_at": dt,
                        "pit_basis": "vendor_native",
                        "commodity": spot_comm,
                        "metric_type": "spot_price",
                        "value": v,
                        "unit": "index",
                        "extra_json": None,
                        "source": f"akshare_{label}",
                    }
                )
            if alt_tag:
                alt_rows.append(
                    {
                        "series_id": sid,
                        "business_date": dt,
                        "available_at": dt,
                        "pit_basis": "vendor_native",
                        "domain_tag": alt_tag,
                        "value": v,
                        "unit": "index",
                        "extra_json": None,
                        "source": f"akshare_{label}",
                    }
                )

    # 10. Physical Spot Prices: SGE Gold/Silver & Soozhu Hog/Corn/Soybean
    for label, fn, sid, comm, unit in [
        ("sge_gold", ak.spot_golden_benchmark_sge, "CN_SGE_GOLD_SPOT", "gold", "cny_gram"),
        ("sge_silver", ak.spot_silver_benchmark_sge, "CN_SGE_SILVER_SPOT", "silver", "cny_kg"),
    ]:
        df = _safe(label, fn)
        if df is not None:
            for _, r in df.iterrows():
                dt = _iso_date(r.get("交易时间"))
                v = _f(r.get("晚盘价")) or _f(r.get("早盘价"))
                if not dt or v is None or dt > today_str:
                    continue
                macro_rows.append(
                    _make_macro_row(
                        sid,
                        dt,
                        dt,
                        v,
                        frequency="daily",
                        source=f"akshare_{label}",
                        pit_basis="official_release",
                    )
                )
                spot_rows.append(
                    {
                        "series_id": sid,
                        "business_date": dt,
                        "available_at": dt,
                        "pit_basis": "official_release",
                        "commodity": comm,
                        "metric_type": "spot_price",
                        "value": v,
                        "unit": unit,
                        "extra_json": None,
                        "source": f"akshare_{label}",
                    }
                )

    soozhu_cache: dict[str, dict[str, float]] = {}
    for label, fn, sid, comm, unit in [
        ("hog_lean", ak.spot_hog_lean_price_soozhu, "CN_HOG_LEAN_SPOT", "hog", "cny_kg"),
        ("hog_3way", ak.spot_hog_three_way_soozhu, "CN_HOG_PIGLET_SPOT", "hog_piglet", "cny_head"),
        ("corn_spot", ak.spot_corn_price_soozhu, "CN_CORN_SPOT", "corn", "cny_kg"),
        (
            "soy_spot",
            ak.spot_soybean_price_soozhu,
            "CN_SOYBEAN_MEAL_SPOT",
            "soybean_meal",
            "cny_kg",
        ),
    ]:
        df = _safe(label, fn)
        if df is not None:
            dcol, vcol = df.columns[0], df.columns[1]
            cmap: dict[str, float] = {}
            for _, r in df.iterrows():
                dt = _iso_date(r[dcol])
                v = _f(r[vcol])
                if not dt or v is None or dt > today_str:
                    continue
                cmap[dt] = v
                macro_rows.append(
                    _make_macro_row(
                        sid,
                        dt,
                        dt,
                        v,
                        frequency="daily",
                        source=f"akshare_{label}",
                        pit_basis="first_observed",
                    )
                )
                spot_rows.append(
                    {
                        "series_id": sid,
                        "business_date": dt,
                        "available_at": dt,
                        "pit_basis": "first_observed",
                        "commodity": comm,
                        "metric_type": "spot_price",
                        "value": v,
                        "unit": unit,
                        "extra_json": None,
                        "source": f"akshare_{label}",
                    }
                )
            soozhu_cache[label] = cmap
    # Derived Hog-to-Corn Ratio (猪粮比)
    for dt, hog_p in soozhu_cache.get("hog_lean", {}).items():
        corn_p = soozhu_cache.get("corn_spot", {}).get(dt)
        if corn_p and corn_p > 0:
            ratio = round(hog_p / corn_p, 4)
            macro_rows.append(
                _make_macro_row(
                    "CN_HOG_CORN_RATIO",
                    dt,
                    dt,
                    ratio,
                    frequency="daily",
                    source="derived_soozhu",
                    pit_basis="derived_reference",
                )
            )
            spot_rows.append(
                {
                    "series_id": "CN_HOG_CORN_RATIO",
                    "business_date": dt,
                    "available_at": dt,
                    "pit_basis": "derived_reference",
                    "commodity": "hog",
                    "metric_type": "margin",
                    "value": ratio,
                    "unit": "ratio",
                    "extra_json": None,
                    "source": "derived_soozhu",
                }
            )

    # 11. HK Southbound Capital Flows (港股南向资金)
    df = _safe("hk_southbound", lambda: ak.stock_hsgt_hist_em(symbol="南向资金"))
    if df is not None:
        for _, r in df.iterrows():
            dt = _iso_date(r.get("日期"))
            if not dt or dt > today_str:
                continue
            net_buy = _f(r.get("当日成交净买额"))
            cum_buy = _f(r.get("历史累计净买额"))
            if net_buy is not None:
                macro_rows.append(
                    _make_macro_row(
                        "HK_SOUTHBOUND_NET_BUY",
                        dt,
                        dt,
                        net_buy,
                        frequency="daily",
                        source="akshare_hsgt",
                        pit_basis="official_release",
                    )
                )
                alt_rows.append(
                    {
                        "series_id": "HK_SOUTHBOUND_NET_BUY",
                        "business_date": dt,
                        "available_at": dt,
                        "pit_basis": "official_release",
                        "domain_tag": "southbound",
                        "value": net_buy,
                        "unit": "100m_hkd",
                        "extra_json": None,
                        "source": "akshare_hsgt",
                    }
                )
            if cum_buy is not None:
                macro_rows.append(
                    _make_macro_row(
                        "HK_SOUTHBOUND_CUM",
                        dt,
                        dt,
                        cum_buy,
                        frequency="daily",
                        source="akshare_hsgt",
                        pit_basis="official_release",
                    )
                )

    # 12. Global Central Bank Rates (Japan / UK / Australia / Canada / Swiss)
    for label, fn, sid in [
        ("jpn_rate", ak.macro_japan_bank_rate, "JP_BOJ_POLICY_RATE"),
        ("uk_rate", ak.macro_uk_bank_rate, "UK_BOE_POLICY_RATE"),
        ("au_rate", ak.macro_australia_bank_rate, "AU_RBA_POLICY_RATE"),
        ("ca_rate", ak.macro_canada_bank_rate, "CA_BOC_POLICY_RATE"),
        ("ch_rate", ak.macro_swiss_bank_rate, "CH_SNB_POLICY_RATE"),
    ]:
        df = _safe(label, fn)
        if df is not None and "日期" in df.columns and "今值" in df.columns:
            for _, r in df.iterrows():
                dt = _iso_date(r.get("日期"))
                v = _f(r.get("今值"))
                if dt and v is not None and dt <= today_str:
                    macro_rows.append(
                        _make_macro_row(
                            sid,
                            dt,
                            dt,
                            v,
                            frequency="daily",
                            source=f"akshare_{label}",
                            pit_basis="official_release",
                        )
                    )

    return macro_rows, spot_rows, alt_rows, errors


def _collect_eastmoney_ipo_and_margin(
    ref_today: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Collect IPO monthly drain ledger (`RPTA_APP_IPOAPPLY`) & market margin balance (`RPTA_WEB_RZRQ_LSSH`)."""
    today_str = ref_today.isoformat()
    macro_rows: list[dict[str, Any]] = []
    alt_rows: list[dict[str, Any]] = []
    errors: list[str] = []

    # 1. IPO Drain Ledger (monthly IPO count & capital raised from 1991-2026)
    try:
        ipo_raw = fetch_eastmoney_report_pages(
            "RPTA_APP_IPOAPPLY",
            filter_expr="(LISTING_DATE>='2005-01-01')",
            page_size=500,
            polite_delay=0.04,
            columns="SECUCODE,LISTING_DATE,TOTAL_RAISE_FUNDS,ISSUE_PRICE,ISSUE_NUM",
        )
        monthly_cnt: dict[str, int] = defaultdict(int)
        monthly_raise: dict[str, float] = defaultdict(float)
        for r in ipo_raw:
            ldt = _iso_date(r.get("LISTING_DATE"))
            if not ldt or ldt > today_str:
                continue
            ym = ldt[:7]
            monthly_cnt[ym] += 1
            raise_f = _f(r.get("TOTAL_RAISE_FUNDS"))
            if raise_f is None:
                ip = _f(r.get("ISSUE_PRICE"))
                inum = _f(r.get("ISSUE_NUM"))
                if ip is not None and inum is not None:
                    raise_f = ip * inum * 10000.0
            if raise_f is not None and raise_f > 0:
                monthly_raise[ym] += raise_f / 1e8  # 亿元

        for ym, cnt in sorted(monthly_cnt.items()):
            parsed = parse_month_with_official_lag(ym, release_day_next_month=2)
            if not parsed or parsed[1] > today_str:
                continue
            biz, avail = parsed
            macro_rows.append(
                _make_macro_row(
                    "CN_IPO_COUNT_MONTHLY",
                    biz,
                    avail,
                    float(cnt),
                    frequency="monthly",
                    source="eastmoney_ipo_ledger",
                )
            )
            alt_rows.append(
                {
                    "series_id": "CN_IPO_COUNT_MONTHLY",
                    "business_date": biz,
                    "available_at": avail,
                    "pit_basis": "official_release",
                    "domain_tag": "ipo_drain",
                    "value": float(cnt),
                    "unit": "count",
                    "extra_json": None,
                    "source": "eastmoney_ipo_ledger",
                }
            )
            raised_yi = round(monthly_raise.get(ym, 0.0), 3)
            macro_rows.append(
                _make_macro_row(
                    "CN_IPO_RAISE_MONTHLY_YI",
                    biz,
                    avail,
                    raised_yi,
                    frequency="monthly",
                    source="eastmoney_ipo_ledger",
                )
            )
            alt_rows.append(
                {
                    "series_id": "CN_IPO_RAISE_MONTHLY_YI",
                    "business_date": biz,
                    "available_at": avail,
                    "pit_basis": "official_release",
                    "domain_tag": "ipo_drain",
                    "value": raised_yi,
                    "unit": "100m_cny",
                    "extra_json": None,
                    "source": "eastmoney_ipo_ledger",
                }
            )
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        log.warning("ipo_drain_ledger_failed err=%s", exc)
        errors.append(f"ipo_drain:{type(exc).__name__}")

    # 2. A-share Market Margin Balance (`RPTA_WEB_RZRQ_LSSH`)
    try:
        margin_raw = fetch_eastmoney_report_pages(
            "RPTA_WEB_RZRQ_LSSH",
            filter_expr="(DIM_DATE>='2014-01-01')",
            page_size=500,
            polite_delay=0.04,
            columns="DIM_DATE,XOB_MARKET_0001,RZYE,RQYE,RZMRE",
        )
        by_day_sh: dict[str, float] = {}
        by_day_sz: dict[str, float] = {}
        for r in margin_raw:
            dt = _iso_date(r.get("DIM_DATE"))
            if not dt or dt > today_str:
                continue
            mkt = str(r.get("XOB_MARKET_0001") or "")
            rzye = _f(r.get("RZYE"))
            if rzye is None:
                continue
            val_yi = round(rzye / 1e8, 3)
            if "沪" in mkt:
                by_day_sh[dt] = val_yi
            elif "深" in mkt:
                by_day_sz[dt] = val_yi
        all_days = sorted(set(by_day_sh) | set(by_day_sz))
        for dt in all_days:
            sh_v = by_day_sh.get(dt)
            sz_v = by_day_sz.get(dt)
            # Exchanges publish previous day's margin balance next morning before open -> strictly T+1 calendar day
            avail_dt = (date.fromisoformat(dt) + timedelta(days=1)).isoformat()
            if avail_dt > today_str:
                continue
            if sh_v is not None:
                macro_rows.append(
                    _make_macro_row(
                        "CN_MARGIN_BALANCE_SH_YI",
                        dt,
                        avail_dt,
                        sh_v,
                        frequency="daily",
                        source="eastmoney_rzrq_hist",
                    )
                )
            if sz_v is not None:
                macro_rows.append(
                    _make_macro_row(
                        "CN_MARGIN_BALANCE_SZ_YI",
                        dt,
                        avail_dt,
                        sz_v,
                        frequency="daily",
                        source="eastmoney_rzrq_hist",
                    )
                )
            if sh_v is not None and sz_v is not None:
                macro_rows.append(
                    _make_macro_row(
                        "CN_MARGIN_BALANCE_TOTAL_YI",
                        dt,
                        avail_dt,
                        round(sh_v + sz_v, 3),
                        frequency="daily",
                        source="derived_rzrq_hist",
                        pit_basis="derived_reference",
                    )
                )
    except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        log.warning("margin_balance_sync_failed err=%s", exc)
        errors.append(f"margin_balance:{type(exc).__name__}")

    return macro_rows, alt_rows, errors


def _collect_fred_series(
    ref_today: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Collect public FRED Graph CSV global liquidity, rates, credit & semicon PPI series."""
    strip_proxies()
    today_str = ref_today.isoformat()
    macro_rows: list[dict[str, Any]] = []
    spot_rows: list[dict[str, Any]] = []
    alt_rows: list[dict[str, Any]] = []
    errors: list[str] = []

    with httpx.Client(timeout=18.0, trust_env=False) as http:
        for fred_id, sid, freq, lag_param, target, unit in FRED_SERIES_SPECS:
            try:
                resp = http.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={fred_id}")
                resp.raise_for_status()
                lines = resp.text.splitlines()
                for line in lines[1:]:
                    parts = line.split(",")
                    if len(parts) < 2:
                        continue
                    dt = _iso_date(parts[0])
                    val = _f(parts[1])
                    if not dt or val is None or dt < "2005-01-01":
                        continue
                    if freq == "monthly":
                        parsed = parse_month_with_official_lag(
                            dt[:7], release_day_next_month=lag_param
                        )
                        if not parsed or parsed[1] > today_str:
                            continue
                        biz, avail = parsed
                    else:
                        d_obj = date.fromisoformat(dt)
                        avail = (d_obj + timedelta(days=lag_param)).isoformat()
                        if avail > today_str:
                            continue
                        biz = dt

                    macro_rows.append(
                        _make_macro_row(
                            sid, biz, avail, val, frequency=freq, source=f"fred:{fred_id}"
                        )
                    )
                    if target.startswith("spot:"):
                        spot_rows.append(
                            {
                                "series_id": sid,
                                "business_date": biz,
                                "available_at": avail,
                                "pit_basis": "official_release",
                                "commodity": target.split(":", 1)[1],
                                "metric_type": "spot_price",
                                "value": val,
                                "unit": unit,
                                "extra_json": None,
                                "source": f"fred:{fred_id}",
                            }
                        )
                    elif target.startswith("alt:"):
                        alt_rows.append(
                            {
                                "series_id": sid,
                                "business_date": biz,
                                "available_at": avail,
                                "pit_basis": "official_release",
                                "domain_tag": target.split(":", 1)[1],
                                "value": val,
                                "unit": unit,
                                "extra_json": None,
                                "source": f"fred:{fred_id}",
                            }
                        )
            except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                log.warning("fred_series_failed id=%s err=%s", fred_id, exc)
                errors.append(f"fred_{fred_id}:{type(exc).__name__}")
    return macro_rows, spot_rows, alt_rows, errors


def _collect_sec_cloud_capex(
    ref_today: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Collect official SEC EDGAR XBRL quarterly CapEx for MSFT/GOOGL/AMZN/META with exact `filed` PIT dates."""
    strip_proxies()
    today_str = ref_today.isoformat()
    macro_rows: list[dict[str, Any]] = []
    alt_rows: list[dict[str, Any]] = []
    errors: list[str] = []

    # Map calendar quarter end (YYYY-Q#) -> {ticker: (filed_date, capex_billion_usd)}
    big4_qtr: dict[str, dict[str, tuple[str, float]]] = defaultdict(dict)

    headers = {"User-Agent": "ResearchWorkbench/2.0 (pit-research@local)"}
    with httpx.Client(timeout=20.0, headers=headers, trust_env=False) as http:
        for ticker, cik, concept in SEC_CLOUD_BIG4:
            try:
                resp = http.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
                resp.raise_for_status()
                body = resp.json()
                entries = (
                    body.get("facts", {})
                    .get("us-gaap", {})
                    .get(concept, {})
                    .get("units", {})
                    .get("USD", [])
                )
                # Keep single-quarter (~80-100 day span) 10-Q/10-K filings, deduplicating by earliest filed per end date
                by_end: dict[str, tuple[str, float, str]] = {}
                for it in entries:
                    st = _iso_date(it.get("start"))
                    en = _iso_date(it.get("end"))
                    filed = _iso_date(it.get("filed"))
                    val = _f(it.get("val"))
                    if (
                        not st
                        or not en
                        or not filed
                        or val is None
                        or filed > today_str
                        or filed < en
                    ):
                        continue
                    span_days = (date.fromisoformat(en) - date.fromisoformat(st)).days
                    if not (75 <= span_days <= 105):
                        continue
                    val_b = round(val / 1e9, 4)  # USD Billions
                    prev = by_end.get(en)
                    if prev is None or filed < prev[0]:
                        by_end[en] = (filed, val_b, str(it.get("form") or "10-Q"))

                sid = f"US_CLOUD_CAPEX_{ticker}_QTR"
                for en, (filed, val_b, form) in sorted(by_end.items()):
                    macro_rows.append(
                        _make_macro_row(
                            sid,
                            en,
                            filed,
                            val_b,
                            frequency="quarterly",
                            source="sec_edgar_xbrl",
                            extra={"ticker": ticker, "form": form, "unit": "billion_usd"},
                        )
                    )
                    alt_rows.append(
                        {
                            "series_id": sid,
                            "business_date": en,
                            "available_at": filed,
                            "pit_basis": "official_release",
                            "domain_tag": "ai_capex",
                            "value": val_b,
                            "unit": "billion_usd",
                            "extra_json": json.dumps({"ticker": ticker, "form": form}),
                            "source": "sec_edgar_xbrl",
                        }
                    )
                    q_bucket = f"{en[:4]}-Q{(int(en[5:7]) - 1) // 3 + 1}"
                    big4_qtr[q_bucket][ticker] = (filed, val_b)
            except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                log.warning("sec_capex_failed ticker=%s err=%s", ticker, exc)
                errors.append(f"sec_{ticker}:{type(exc).__name__}")

    # Aggregate Big-4 Cloud CapEx only when ALL 4 hyperscalers have filed (available_at = max filed date -> strictly PIT!)
    q_end_map = {"Q1": "03-31", "Q2": "06-30", "Q3": "09-30", "Q4": "12-31"}
    for q_bucket, tmap in sorted(big4_qtr.items()):
        if len(tmap) < len(SEC_CLOUD_BIG4):
            continue
        yr, qtr = q_bucket.split("-")
        biz = f"{yr}-{q_end_map[qtr]}"
        avail = max(v[0] for v in tmap.values())
        if avail < biz or avail > today_str:
            continue
        tot_b = round(sum(v[1] for v in tmap.values()), 4)
        macro_rows.append(
            _make_macro_row(
                "US_CLOUD_BIG4_CAPEX_QTR",
                biz,
                avail,
                tot_b,
                frequency="quarterly",
                source="derived_sec_edgar_big4",
                pit_basis="derived_reference",
                extra={"tickers": sorted(tmap.keys()), "unit": "billion_usd"},
            )
        )
        alt_rows.append(
            {
                "series_id": "US_CLOUD_BIG4_CAPEX_QTR",
                "business_date": biz,
                "available_at": avail,
                "pit_basis": "derived_reference",
                "domain_tag": "ai_capex",
                "value": tot_b,
                "unit": "billion_usd",
                "extra_json": json.dumps({"tickers": sorted(tmap.keys())}),
                "source": "derived_sec_edgar_big4",
            }
        )

    return macro_rows, alt_rows, errors


def _derive_spread_and_futures_series(
    conn: Any, ref_today: date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Derive PIT spreads (PPI-CPI, US 10Y-2Y, CN-US 10Y) & futures cycle spot proxies from existing lake."""
    today_str = ref_today.isoformat()
    macro_rows: list[dict[str, Any]] = []
    spot_rows: list[dict[str, Any]] = []

    def _load_series(sid: str) -> dict[str, tuple[str, float]]:
        return {
            str(r[0]): (str(r[1]), float(r[2]))
            for r in conn.execute(
                "SELECT business_date, available_at, value FROM macro_series_pit WHERE series_id = ? AND value IS NOT NULL",
                (sid,),
            ).fetchall()
        }

    # 1. PPI - CPI Scissors (monthly, available_at = max(ppi_avail, cpi_avail))
    ppi = _load_series("CN_PPI_YOY")
    cpi = _load_series("CN_CPI_YOY")
    for biz in sorted(set(ppi) & set(cpi)):
        av = max(ppi[biz][0], cpi[biz][0])
        if av <= today_str:
            macro_rows.append(
                _make_macro_row(
                    "CN_PPI_CPI_SCISSORS",
                    biz,
                    av,
                    round(ppi[biz][1] - cpi[biz][1], 4),
                    frequency="monthly",
                    source="derived_nbs_scissors",
                    pit_basis="derived_reference",
                )
            )

    # 2. US 10Y-2Y Term Spread & CN-US 10Y Spread (daily)
    us10 = _load_series("US_BOND_10Y")
    us2 = _load_series("US_BOND_2Y")
    cn10 = _load_series("CN_BOND_10Y")
    for biz in sorted(set(us10) & set(us2)):
        av = max(us10[biz][0], us2[biz][0])
        if av <= today_str:
            macro_rows.append(
                _make_macro_row(
                    "US_BOND_10Y_2Y",
                    biz,
                    av,
                    round(us10[biz][1] - us2[biz][1], 4),
                    frequency="daily",
                    source="derived_yield_spread",
                    pit_basis="derived_reference",
                )
            )
    for biz in sorted(set(cn10) & set(us10)):
        av = max(cn10[biz][0], us10[biz][0])
        if av <= today_str:
            macro_rows.append(
                _make_macro_row(
                    "CN_US_10Y_SPREAD",
                    biz,
                    av,
                    round(cn10[biz][1] - us10[biz][1], 4),
                    frequency="daily",
                    source="derived_yield_spread",
                    pit_basis="derived_reference",
                )
            )

    # 3. Commodity futures main continuous closes mirrored into `macro_series_pit` & `commodity_spot_fundamentals_pit`
    fut_map = [
        ("LH0.FUT", "CN_HOG_FUTURES_MAIN", "hog", "cny_ton"),
        ("JD0.FUT", "CN_EGG_FUTURES_MAIN", "egg", "cny_500kg"),
        ("CU0.FUT", "CN_COPPER_FUTURES_MAIN", "copper", "cny_ton"),
        ("LC0.FUT", "CN_LITHIUM_FUTURES_MAIN", "lithium_carbonate", "cny_ton"),
        ("JM0.FUT", "CN_COKING_COAL_FUTURES_MAIN", "coking_coal", "cny_ton"),
        ("RB0.FUT", "CN_REBAR_FUTURES_MAIN", "rebar_steel", "cny_ton"),
    ]
    for fsym, sid, comm, unit in fut_map:
        frows = conn.execute(
            "SELECT trade_date, available_at, close FROM derivatives_daily_raw WHERE symbol = ? AND close IS NOT NULL ORDER BY trade_date ASC",
            (fsym,),
        ).fetchall()
        for td, av, cl in frows:
            td_s, av_s = str(td), str(av)
            if av_s <= today_str:
                macro_rows.append(
                    _make_macro_row(
                        sid,
                        td_s,
                        av_s,
                        float(cl),
                        frequency="daily",
                        source="lake_derivatives_main",
                        pit_basis="vendor_native",
                    )
                )
                spot_rows.append(
                    {
                        "series_id": sid,
                        "business_date": td_s,
                        "available_at": av_s,
                        "pit_basis": "vendor_native",
                        "commodity": comm,
                        "metric_type": "spot_price",
                        "value": float(cl),
                        "unit": unit,
                        "extra_json": json.dumps({"futures_symbol": fsym}),
                        "source": "lake_derivatives_main",
                    }
                )
    return macro_rows, spot_rows


def sync_macro_and_industry_pit(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    include_fred: bool = True,
    include_sec_capex: bool = True,
    include_eastmoney_drain: bool = True,
    include_akshare: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    """Backfill 60+ strictly PIT macro, liquidity, market-drain & industry high-frequency series."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    ensure_databases(db_path=db_path)
    strip_proxies()

    run_id = f"m3_macro_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()

    all_macro: list[dict[str, Any]] = []
    all_spot: list[dict[str, Any]] = []
    all_alt: list[dict[str, Any]] = []
    errors: list[str] = []

    if include_akshare:
        m, s, a, err = _collect_akshare_china_macro(ref_today)
        all_macro.extend(m)
        all_spot.extend(s)
        all_alt.extend(a)
        errors.extend(err)

    if include_eastmoney_drain:
        m, a, err = _collect_eastmoney_ipo_and_margin(ref_today)
        all_macro.extend(m)
        all_alt.extend(a)
        errors.extend(err)

    if include_fred:
        m, s, a, err = _collect_fred_series(ref_today)
        all_macro.extend(m)
        all_spot.extend(s)
        all_alt.extend(a)
        errors.extend(err)

    if include_sec_capex:
        m, a, err = _collect_sec_cloud_capex(ref_today)
        all_macro.extend(m)
        all_alt.extend(a)
        errors.extend(err)

    # Deduplicate by primary key before DQ5 firewall (keep latest source row)
    dedup_macro: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in all_macro:
        dedup_macro[(str(rec["series_id"]).upper(), str(rec["business_date"]))] = rec

    dq_res = validate_macro_series_pit_batch(dedup_macro.values(), today=ref_today)

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        quarantined = persist_quarantine(conn, dq_res.violations, run_id=run_id)
        n_macro = upsert_many(
            conn,
            "macro_series_pit",
            MACRO_COLS,
            [tuple(r.get(c) for c in MACRO_COLS) for r in dq_res.accepted],
        )
        # Now derive spreads & futures-based proxies using freshly persisted base series
        d_macro, d_spot = _derive_spread_and_futures_series(conn, ref_today)
        d_dedup = {(r["series_id"], r["business_date"]): r for r in d_macro}
        dq_derived = validate_macro_series_pit_batch(d_dedup.values(), today=ref_today)
        quarantined += persist_quarantine(conn, dq_derived.violations, run_id=run_id)
        n_macro += upsert_many(
            conn,
            "macro_series_pit",
            MACRO_COLS,
            [tuple(r.get(c) for c in MACRO_COLS) for r in dq_derived.accepted],
        )

        all_spot.extend(d_spot)
        today_iso = ref_today.isoformat()
        dedup_spot = {
            (r["series_id"], r["business_date"]): r
            for r in all_spot
            if r.get("business_date")
            and r.get("available_at")
            and str(r["business_date"]) <= str(r["available_at"]) <= today_iso
        }
        n_spot = upsert_many(
            conn,
            "commodity_spot_fundamentals_pit",
            SPOT_COLS,
            [tuple(r.get(c) for c in SPOT_COLS) for r in dedup_spot.values()],
        )

        dedup_alt = {
            (r["series_id"], r["business_date"]): r
            for r in all_alt
            if r.get("business_date")
            and r.get("available_at")
            and str(r["business_date"]) <= str(r["available_at"]) <= today_iso
        }
        n_alt = upsert_many(
            conn,
            "industry_alt_series_pit",
            ALT_COLS,
            [tuple(r.get(c) for c in ALT_COLS) for r in dedup_alt.values()],
        )

        # Audit counts & DQ5 compliance across entire macro_series_pit table
        macro_distinct = int(
            conn.execute("SELECT COUNT(DISTINCT series_id) FROM macro_series_pit").fetchone()[0]
        )
        macro_total = int(conn.execute("SELECT COUNT(*) FROM macro_series_pit").fetchone()[0])
        spot_distinct = int(
            conn.execute(
                "SELECT COUNT(DISTINCT series_id) FROM commodity_spot_fundamentals_pit"
            ).fetchone()[0]
        )
        spot_total = int(
            conn.execute("SELECT COUNT(*) FROM commodity_spot_fundamentals_pit").fetchone()[0]
        )
        alt_distinct = int(
            conn.execute(
                "SELECT COUNT(DISTINCT series_id) FROM industry_alt_series_pit"
            ).fetchone()[0]
        )
        alt_total = int(conn.execute("SELECT COUNT(*) FROM industry_alt_series_pit").fetchone()[0])
        max_macro_dt = conn.execute("SELECT MAX(business_date) FROM macro_series_pit").fetchone()[0]
        series_list = [
            str(r[0])
            for r in conn.execute(
                "SELECT DISTINCT series_id FROM macro_series_pit ORDER BY series_id"
            ).fetchall()
        ]
        # Verify ALL rows in DB pass DQ5_MACRO_LAG
        all_db_macro = [
            dict(r)
            for r in conn.execute(
                "SELECT series_id, business_date, available_at, pit_basis, value, frequency FROM macro_series_pit"
            ).fetchall()
        ]
        full_dq5_audit = validate_macro_series_pit_batch(all_db_macro, today=ref_today)

        digest_bytes = json.dumps(
            {"macro_series": series_list, "macro_total": macro_total}, sort_keys=True
        ).encode("utf-8")
        register_raw_original(
            conn,
            dataset_key="macro_series_pit:v2_1_4",
            source="akshare+eastmoney+fred+sec_edgar",
            payload_bytes=digest_bytes,
            metadata={"run_id": run_id, "sha256": hashlib.sha256(digest_bytes).hexdigest()},
        )

        summary = {
            "run_id": run_id,
            "status": "succeeded" if macro_distinct >= 60 else "partial",
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "rows_written": {
                "macro_series_pit": n_macro,
                "commodity_spot_fundamentals_pit": n_spot,
                "industry_alt_series_pit": n_alt,
            },
            "rows_quarantined": quarantined,
            "db_totals": {
                "macro_series_distinct": macro_distinct,
                "macro_series_rows": macro_total,
                "commodity_spot_distinct": spot_distinct,
                "commodity_spot_rows": spot_total,
                "industry_alt_distinct": alt_distinct,
                "industry_alt_rows": alt_total,
            },
            "dq5_full_db_audit_passed": full_dq5_audit.passed,
            "dq5_full_db_violations": len(full_dq5_audit.violations),
            "series_ids": series_list,
            "fetch_errors": errors[:30],
        }
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v2_1_4_macro_industry_pit_backfill",
            mode="backfill",
            status=summary["status"],
            started_at=started_at,
            finished_at=utc_now_iso(),
            rows_written=n_macro + n_spot + n_alt,
            rows_quarantined=quarantined,
            detail=summary,
        )
        update_watermark(
            conn,
            "macro_series_pit:v2_1_4",
            max_macro_dt,
            macro_total,
            "ok" if macro_distinct >= 60 else "partial",
            f"distinct_series={macro_distinct}",
        )
        refresh_data_catalog_stats(
            conn,
            tables=[
                "macro_series_pit",
                "commodity_spot_fundamentals_pit",
                "industry_alt_series_pit",
            ],
        )

    return summary


BOND_COLS: list[str] = [
    "symbol",
    "trade_date",
    "bond_type",
    "open",
    "high",
    "low",
    "close",
    "clean_price",
    "dirty_price",
    "ytm",
    "volume",
    "amount",
    "conv_premium_pct",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

TREASURY_GOLD_CB_ETFS: tuple[tuple[str, str], ...] = (
    ("511010.SH", "gov"),
    ("511090.SH", "gov"),
    ("511260.SH", "gov"),
    ("518880.SH", "gold_etf"),
    ("511380.SH", "convertible"),
)


def _default_china_yield_fetch(start_yyyymmdd: str, end_yyyymmdd: str) -> pd.DataFrame:
    import akshare as ak

    fn = getattr(ak, "bond_china_yield", None)
    if fn is None:
        raise AttributeError("module 'akshare' has no attribute 'bond_china_yield'")
    return fn(start_date=start_yyyymmdd, end_date=end_yyyymmdd)


def _default_zh_us_yield_fetch(start_yyyymmdd: str) -> pd.DataFrame:
    import akshare as ak

    fn = getattr(ak, "bond_zh_us_yield_em", None)
    if fn is None:
        raise AttributeError("module 'akshare' has no attribute 'bond_zh_us_yield_em'")
    return fn(start_date=start_yyyymmdd)


def _default_etf_sina_fetch(symbol: str) -> pd.DataFrame:
    import akshare as ak

    fn = getattr(ak, "fund_etf_hist_sina", None)
    if fn is None:
        raise AttributeError("module 'akshare' has no attribute 'fund_etf_hist_sina'")
    code, exch = symbol.split(".", 1)
    sina_sym = f"{exch.lower()}{code}"
    return fn(symbol=sina_sym)


def _default_cb_index_fetch() -> pd.DataFrame:
    import akshare as ak

    fn = getattr(ak, "bond_cb_index_jsl", None)
    if fn is None:
        raise AttributeError("module 'akshare' has no attribute 'bond_cb_index_jsl'")
    return fn()


def sync_bond_and_yield_curve_pit(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    start_date: str = "2010-01-01",
    end_date: str | None = None,
    yield_fetch_fn: Callable[[], pd.DataFrame] | None = None,
    china_yield_fetch_fn: Callable[[str, str], pd.DataFrame] | None = None,
    etf_fetch_fn: Callable[[str], pd.DataFrame] | None = None,
    cb_index_fetch_fn: Callable[[], pd.DataFrame] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """V3-A.3: Backfill ChinaBond yield curve (1Y/2Y/5Y/10Y/30Y), Treasury/Gold/CB ETFs & CB index.

    Bypasses failing `ext_gjresearch` `get_bond_market_data` by ingesting authentic public
    ChinaBond yield curves and exchange-traded Treasury/Gold/Convertible ETFs into
    `macro_series_pit` and `bond_daily_raw` (populating `close` & `ytm` for `bond_type='gov'`).
    """
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    today_str = ref_today.isoformat()
    cutoff = min(end_date or today_str, today_str)
    ensure_databases(db_path=db_path)
    strip_proxies()

    run_id = f"v3_a3_bond_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()
    errors: list[str] = []
    macro_candidates: dict[tuple[str, str], dict[str, Any]] = {}
    bond_candidates: dict[tuple[str, str], tuple[Any, ...]] = {}

    def _add_gov_yield(series_id: str, dt: str, yld: Any, src: str) -> None:
        clean_yld = _f(yld)
        if clean_yld is None or not math.isfinite(clean_yld) or clean_yld <= 0:
            return
        if dt < start_date or dt > cutoff:
            return
        macro_candidates[(series_id, dt)] = _make_macro_row(
            series_id,
            dt,
            dt,
            clean_yld,
            frequency="daily",
            source=src,
            pit_basis="official_release",
        )
        bond_candidates[(series_id, dt)] = (
            series_id,
            dt,
            "gov",
            clean_yld,
            clean_yld,
            clean_yld,
            clean_yld,  # bond_daily_raw.close is REAL NOT NULL: mirror yield % into close & ytm
            None,
            None,
            clean_yld,
            None,
            None,
            None,
            dt,
            "official_release",
            src,
            json.dumps({"unit": "pct_yield", "series_id": series_id}, ensure_ascii=False),
        )

    # 1. ChinaBond + US Treasury yield curve (2Y/5Y/10Y/30Y + 10Y-2Y) via AKShare Eastmoney
    try:
        start_compact = start_date.replace("-", "")
        df_em = (
            yield_fetch_fn()
            if yield_fetch_fn is not None
            else _default_zh_us_yield_fetch(start_compact)
        )
        if df_em is not None and not df_em.empty and len(df_em.columns) > 0:
            col_map = [
                ("中国国债收益率2年", "CN_BOND_2Y", True),
                ("中国国债收益率5年", "CN_BOND_5Y", True),
                ("中国国债收益率10年", "CN_BOND_10Y", True),
                ("中国国债收益率30年", "CN_BOND_30Y", True),
                ("中国国债收益率10年-2年", "CN_BOND_10Y_2Y", False),
                ("美国国债收益率2年", "US_BOND_2Y", False),
                ("美国国债收益率5年", "US_BOND_5Y", False),
                ("美国国债收益率10年", "US_BOND_10Y", False),
                ("美国国债收益率30年", "US_BOND_30Y", False),
                ("美国国债收益率10年-2年", "US_BOND_10Y_2Y", False),
            ]
            dcol = "日期" if "日期" in df_em.columns else df_em.columns[0]
            for _, r in df_em.iterrows():
                dt = _iso_date(r.get(dcol))
                if not dt or dt < start_date or dt > cutoff:
                    continue
                for col, sid, mirror_bond in col_map:
                    if col not in df_em.columns:
                        continue
                    v = _f(r.get(col))
                    if v is None or not math.isfinite(v):
                        continue
                    if mirror_bond:
                        _add_gov_yield(sid, dt, v, "akshare_bond_zh_us_yield_em")
                    else:
                        macro_candidates[(sid, dt)] = _make_macro_row(
                            sid,
                            dt,
                            dt,
                            v,
                            frequency="daily",
                            source="akshare_bond_zh_us_yield_em",
                            pit_basis="official_release",
                        )
    except (
        AttributeError,
        httpx.HTTPError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        log.warning("bond_zh_us_yield_em_failed err=%s", exc)
        errors.append(f"bond_zh_us_yield_em:{type(exc).__name__}")

    # 2. ChinaBond official 1Y (+ 5Y/10Y/30Y fill) in <=360-day windows (ChinaBond endpoint cap)
    win_start = max(date.fromisoformat(start_date), date(2015, 1, 1))
    win_end = date.fromisoformat(cutoff)
    cur = win_start
    while cur <= win_end:
        nxt = min(cur + timedelta(days=359), win_end)
        s_str, e_str = cur.strftime("%Y%m%d"), nxt.strftime("%Y%m%d")
        try:
            df_cb = (
                china_yield_fetch_fn(s_str, e_str)
                if china_yield_fetch_fn is not None
                else _default_china_yield_fetch(s_str, e_str)
            )
            if df_cb is not None and not df_cb.empty:
                if "曲线名称" in df_cb.columns:
                    df_cb = df_cb[df_cb["曲线名称"].astype(str).str.contains("国债", na=False)]
                for _, r in df_cb.iterrows():
                    dt = _iso_date(r.get("日期"))
                    if not dt or dt > cutoff:
                        continue
                    for col, sid in (
                        ("1年", "CN_BOND_1Y"),
                        ("5年", "CN_BOND_5Y"),
                        ("10年", "CN_BOND_10Y"),
                        ("30年", "CN_BOND_30Y"),
                    ):
                        if col in df_cb.columns:
                            v = _f(r.get(col))
                            if (
                                v is not None
                                and math.isfinite(v)
                                and v > 0
                                and (sid, dt) not in bond_candidates
                            ):
                                _add_gov_yield(sid, dt, v, "akshare_bond_china_yield")
        except (
            AttributeError,
            httpx.HTTPError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            log.warning("bond_china_yield_window_failed window=%s..%s err=%s", s_str, e_str, exc)
            errors.append(f"bond_china_yield:{s_str}:{type(exc).__name__}")
        cur = nxt + timedelta(days=1)

    # 3. Treasury ETFs (511010/511090/511260), Gold ETF (518880), Convertible Bond ETF (511380)
    for sym, btype in TREASURY_GOLD_CB_ETFS:
        try:
            df_etf = etf_fetch_fn(sym) if etf_fetch_fn is not None else _default_etf_sina_fetch(sym)
            if df_etf is None or df_etf.empty or len(df_etf.columns) == 0:
                continue
            dcol = "date" if "date" in df_etf.columns else df_etf.columns[0]
            for _, r in df_etf.iterrows():
                dt = _iso_date(r.get(dcol))
                cl = _f(r.get("close"))
                if (
                    not dt
                    or cl is None
                    or not math.isfinite(cl)
                    or cl <= 0
                    or dt < start_date
                    or dt > cutoff
                ):
                    continue
                bond_candidates[(sym, dt)] = (
                    sym,
                    dt,
                    btype,
                    _f(r.get("open")),
                    _f(r.get("high")),
                    _f(r.get("low")),
                    cl,
                    cl,
                    cl,
                    None,
                    _f(r.get("volume")),
                    _f(r.get("amount")),
                    None,
                    dt,
                    "vendor_native",
                    "akshare_fund_etf_sina",
                    None,
                )
        except (
            AttributeError,
            httpx.HTTPError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            log.warning("bond_etf_fetch_failed symbol=%s err=%s", sym, exc)
            errors.append(f"etf_{sym}:{type(exc).__name__}")

    # 4. Convertible Bond equal-weight index (JSL)
    try:
        df_jsl = cb_index_fetch_fn() if cb_index_fetch_fn is not None else _default_cb_index_fetch()
        if df_jsl is not None and not df_jsl.empty:
            for _, r in df_jsl.iterrows():
                dt = _iso_date(r.get("price_dt") or r.get("date"))
                cl = _f(r.get("price") or r.get("close"))
                if (
                    not dt
                    or cl is None
                    or not math.isfinite(cl)
                    or cl <= 0
                    or dt < start_date
                    or dt > cutoff
                ):
                    continue
                bond_candidates[("JSL_CB_EQ.IDX", dt)] = (
                    "JSL_CB_EQ.IDX",
                    dt,
                    "convertible",
                    None,
                    None,
                    None,
                    cl,
                    _f(r.get("avg_price")),
                    _f(r.get("mid_price")),
                    _f(r.get("avg_ytm_rt")),
                    _f(r.get("volume")),
                    _f(r.get("amount")),
                    _f(r.get("avg_premium_rt")),
                    dt,
                    "vendor_native",
                    "akshare_bond_cb_index_jsl",
                    json.dumps(
                        {
                            "temperature": _f(r.get("temperature")),
                            "avg_dblow": _f(r.get("avg_dblow")),
                            "count": _f(r.get("count")),
                        },
                        ensure_ascii=False,
                    ),
                )
    except (
        AttributeError,
        httpx.HTTPError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        log.warning("bond_cb_index_jsl_failed err=%s", exc)
        errors.append(f"cb_index_jsl:{type(exc).__name__}")

    dq_macro = validate_macro_series_pit_batch(macro_candidates.values(), today=ref_today)
    bond_rows = list(bond_candidates.values())

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        quarantined = persist_quarantine(conn, dq_macro.violations, run_id=run_id)
        n_macro = upsert_many(
            conn,
            "macro_series_pit",
            MACRO_COLS,
            [tuple(r.get(c) for c in MACRO_COLS) for r in dq_macro.accepted],
        )
        n_bond = upsert_many(conn, "bond_daily_raw", BOND_COLS, bond_rows)

        # Derive CN_BOND_10Y_2Y & CN_US_10Y_SPREAD if base points are present
        d_macro, _ = _derive_spread_and_futures_series(conn, ref_today)
        d_dedup = {(r["series_id"], r["business_date"]): r for r in d_macro}
        dq_derived = validate_macro_series_pit_batch(d_dedup.values(), today=ref_today)
        quarantined += persist_quarantine(conn, dq_derived.violations, run_id=run_id)
        n_macro += upsert_many(
            conn,
            "macro_series_pit",
            MACRO_COLS,
            [tuple(r.get(c) for c in MACRO_COLS) for r in dq_derived.accepted],
        )

        bond_total = int(conn.execute("SELECT COUNT(*) FROM bond_daily_raw").fetchone()[0])
        bond_max_dt = conn.execute("SELECT MAX(trade_date) FROM bond_daily_raw").fetchone()[0]
        macro_total = int(conn.execute("SELECT COUNT(*) FROM macro_series_pit").fetchone()[0])
        by_type = {
            str(r[0]): int(r[1])
            for r in conn.execute(
                "SELECT bond_type, COUNT(*) FROM bond_daily_raw GROUP BY bond_type"
            ).fetchall()
        }
        digest = json.dumps(
            {"bond_total": bond_total, "by_type": by_type, "max_date": bond_max_dt}, sort_keys=True
        ).encode("utf-8")
        register_raw_original(
            conn,
            dataset_key="bond_daily_raw:v3_a3",
            source="akshare_chinabond_etf_cb",
            payload_bytes=digest,
            metadata={"run_id": run_id, "sha256": hashlib.sha256(digest).hexdigest()},
        )
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v3_a3_bond_yield_backfill",
            mode="backfill",
            status=(
                "succeeded"
                if bond_total > 0 and not errors
                else ("partial" if bond_total > 0 else "failed")
            ),
            started_at=started_at,
            finished_at=utc_now_iso(),
            rows_written=n_bond + n_macro,
            rows_quarantined=quarantined,
            detail={
                "bond_rows_written": n_bond,
                "macro_rows_written": n_macro,
                "bond_total_in_db": bond_total,
                "by_type": by_type,
                "errors": errors[:20],
            },
        )
        update_watermark(
            conn,
            "bond_daily_raw:v3_a3",
            bond_max_dt,
            bond_total,
            "ok" if bond_total > 0 else "empty",
            f"by_type={json.dumps(by_type, sort_keys=True)}",
        )
        refresh_data_catalog_stats(conn, tables=["bond_daily_raw", "macro_series_pit"])

    return {
        "run_id": run_id,
        "status": (
            "succeeded"
            if bond_total > 0 and not errors
            else ("partial" if bond_total > 0 else "failed")
        ),
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "rows_written": {"bond_daily_raw": n_bond, "macro_series_pit": n_macro},
        "bond_total_in_db": bond_total,
        "macro_total_in_db": macro_total,
        "bond_by_type": by_type,
        "max_trade_date": bond_max_dt,
        "errors": errors[:20],
    }


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-fred", action="store_true")
    parser.add_argument("--skip-sec", action="store_true")
    parser.add_argument("--bond-only", action="store_true")
    parser.add_argument("--include-bond", action="store_true")
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.bond_only:
        summary: dict[str, Any] = sync_bond_and_yield_curve_pit()
    else:
        summary = sync_macro_and_industry_pit(
            include_fred=not args.skip_fred,
            include_sec_capex=not args.skip_sec,
        )
        if args.include_bond:
            summary["bond_backfill"] = sync_bond_and_yield_curve_pit()
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.bond_only:
        return 0 if summary.get("bond_total_in_db", 0) > 0 else 1
    return 0 if summary["db_totals"]["macro_series_distinct"] >= 60 else 1


if __name__ == "__main__":
    raise SystemExit(main())
