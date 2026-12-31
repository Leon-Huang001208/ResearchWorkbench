"""Full-market index universe catalog, daily incremental snapshots, ChinaBond yields & resumable backfills.

Covers:
1. Official full-market index catalogs & daily close snapshots (~6,000+ indices in <10s):
   - CSI / SSE / BSE (`csindex.com.cn`: ~3,035 official indices)
   - CNI / SZSE (`cnindex.com.cn`: ~1,483 official indices with PE/volume/amount/MV)
   - Huazheng (`idmt.chindices.com`: ~714 official indices with latestPoint & returns)
   - Hang Seng Indexes Simplified Chinese (`hsi.com.hk`: ~776 official indices into `dim_assets`)
2. Extended verified core CSI H-prefix total-return & flagship indices (32 verified indices).
3. ChinaBond yield curves (`ak.bond_china_yield`: 3M/6M/1Y/3Y/5Y/7Y/10Y/30Y into `macro_series_pit`).
4. Global major indices (8 Tencent OHLCV + 9 Sina global quotes) for pre-market (08:30) sync.
5. Checkpoint-resumable full historical backfills for all CSI (3,035) and CNI (1,483) indices.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import re
import socket
import time
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from core.lake_common import safe_float as _safe_float

from .daily_equity_sync import BAR_COLS, DIM_ASSET_COLS, strip_proxies
from .lake_store import (
    DB_PATH,
    LAKE_ROOT,
    LakeIngestRun,
    connect_research,
    upsert_checkpoint,
    upsert_many,
    utc_now_iso,
)

log = logging.getLogger(__name__)
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

# Self-contained HK official code mappings so WorkDisk's minimal ingest venv has zero FastAPI/pydantic imports.
_HSI_KNOWN_HK: dict[str, str] = {
    "00001.00": "HSI",
    "00014.00": "HSCEI",
    "02083.00": "HSTECH",
    "00011.00": "HSCI.HI",
}
_HSI_PRICE_SHORTS: dict[str, str] = {
    "02033.00": "HSHYLV",
    "02053.00": "HSMCHYI",
    "02055.00": "HSSCHKY",
    "02222.00": "HSIT",
    "02223.00": "HSITI",
    "02238.00": "HSSEHDE",
    "02096.00": "HSTECH2L",
    "02284.00": "HSBIO2L",
    "02285.00": "HSBIOS",
    "02286.00": "HSB2SI",
    "02287.00": "HSB2LT",
    "02288.00": "HSCEISC",
    "02289.00": "HSTECHSC",
}

CSI_INDEX_LIST_URL = "https://www.csindex.com.cn/csindex-home/index-list/query-index-item"
CNI_INDEX_LIST_URL = "https://www.cnindex.com.cn/index/indexList"
HSI_SCHI_URL = (
    "https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/"
    "product-data/pub/indexes/metadata/v2?data=allIndexes&language=schi"
)
HUAZHENG_QUERY_URL = "https://idmt.chindices.com/idmt-backend/api/v2/index/query"
TENCENT_KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline"
SINA_QUOTE_URL = "https://hq.sinajs.cn/list="

MACRO_SERIES_COLS: tuple[str, ...] = (
    "series_id",
    "business_date",
    "available_at",
    "pit_basis",
    "value",
    "frequency",
    "release_lag_days",
    "extra_json",
    "source",
)

# 32 live-verified additional core CSI H-prefix total-return & flagship indices
# (complementing the 12 indices already in daily_equity_sync.CSI_OFFICIAL_INDEX_LIST).
EXTENDED_CSI_TR_INDEX_LIST: tuple[tuple[str, str, str, str], ...] = (
    ("H00985.CSI", "H00985", "中证全指全收益指数", "CSI"),
    ("H00906.CSI", "H00906", "中证800全收益指数", "CSI"),
    ("H00903.CSI", "H00903", "中证A100全收益指数", "CSI"),
    ("H00015.CSI", "H00015", "上证红利全收益指数", "CSI"),
    ("H00932.CSI", "H00932", "中证主要消费全收益指数", "CSI"),
    ("H00933.CSI", "H00933", "中证医药卫生全收益指数", "CSI"),
    ("H00986.CSI", "H00986", "中证全指能源全收益指数", "CSI"),
    ("H00987.CSI", "H00987", "中证全指原材料全收益指数", "CSI"),
    ("H00988.CSI", "H00988", "中证全指工业全收益指数", "CSI"),
    ("H00989.CSI", "H00989", "中证全指可选消费全收益指数", "CSI"),
    ("H00990.CSI", "H00990", "中证全指主要消费全收益指数", "CSI"),
    ("H00991.CSI", "H00991", "中证全指医药卫生全收益指数", "CSI"),
    ("H00992.CSI", "H00992", "中证全指金融地产全收益指数", "CSI"),
    ("H00993.CSI", "H00993", "中证全指信息技术全收益指数", "CSI"),
    ("H00994.CSI", "H00994", "中证全指通信服务全收益指数", "CSI"),
    ("H00995.CSI", "H00995", "中证全指公用事业全收益指数", "CSI"),
    ("H00913.CSI", "H00913", "沪深300医药卫生全收益指数", "CSI"),
    ("H00914.CSI", "H00914", "沪深300金融地产全收益指数", "CSI"),
    ("H00928.CSI", "H00928", "中证能源全收益指数", "CSI"),
    ("H00934.CSI", "H00934", "中证金融地产全收益指数", "CSI"),
    ("H00935.CSI", "H00935", "中证信息技术全收益指数", "CSI"),
    ("H00942.CSI", "H00942", "中证内地消费主题全收益指数", "CSI"),
    ("H00967.CSI", "H00967", "中证锐联基本面600全收益指数", "CSI"),
    ("H00980.CSI", "H00980", "中证超级大盘全收益指数", "CSI"),
    ("H00998.CSI", "H00998", "中证TMT产业主题全收益指数", "CSI"),
    ("H00138.CSI", "H00138", "上证380低贝塔全收益指数", "CSI"),
    ("H00140.CSI", "H00140", "上证5年期国债指数(全价)", "CSI"),
    ("H30184.CSI", "H30184", "中证全指半导体产品与设备指数", "CSI"),
    ("H30533.CSI", "H30533", "中证海外中国互联网50指数", "CSI"),
    ("H30094.CSI", "H30094", "中证主要消费红利指数", "CSI"),
    ("H11136.CSI", "H11136", "中证海外中国互联网指数", "CSI"),
)

# 8 live-verified Tencent OHLCV global indices (US & HK)
TENCENT_GLOBAL_INDICES: tuple[tuple[str, str, str, str], ...] = (
    ("SP500", "us.INX", "标普500", "US"),
    ("NASDAQ", "us.IXIC", "纳斯达克综合指数", "US"),
    ("NDX.GI", "us.NDX", "纳斯达克100指数", "US"),
    ("DJI", "us.DJI", "道琼斯工业平均指数", "US"),
    ("HXC", "us.HXC", "纳斯达克中国金龙指数", "US"),
    ("HSI", "hkHSI", "恒生指数", "HK"),
    ("HSCEI", "hkHSCEI", "恒生国企指数", "HK"),
    ("HSTECH", "hkHSTECH", "恒生科技指数", "HK"),
)

# 9 live-verified Sina global/macro indices (Asia, Europe, FX/Futures)
SINA_GLOBAL_INDICES: tuple[tuple[str, str, str, str], ...] = (
    ("N225.GI", "znb_NKY", "日经225指数", "JP"),
    ("GDAXI.GI", "znb_DAX", "德国DAX30指数", "DE"),
    ("FTSE.GI", "znb_UKX", "英国富时100指数", "UK"),
    ("FCHI.GI", "znb_CAC", "法国CAC40指数", "FR"),
    ("KS11.GI", "znb_KOSPI", "韩国KOSPI综合指数", "KR"),
    ("BSESN.GI", "znb_SENSEX", "印度孟买SENSEX指数", "IN"),
    ("TWII.GI", "znb_TWSE", "台湾加权指数", "TW"),
    ("DXY", "DINIW", "美元指数", "US"),
    ("FTSE_A50", "hf_CHA50CFD", "富时中国A50指数", "SG"),
)

_CHINABOND_CURVE_MAP: dict[str, str] = {
    "中债国债收益率曲线": "cn_gov_yield",
    "中债商业银行普通债收益率曲线(AAA)": "cn_bank_aaa_yield",
    "中债中短期票据收益率曲线(AAA)": "cn_mtn_aaa_yield",
}
_CHINABOND_TENORS: tuple[tuple[str, str], ...] = (
    ("3月", "3m"),
    ("6月", "6m"),
    ("1年", "1y"),
    ("3年", "3y"),
    ("5年", "5y"),
    ("7年", "7y"),
    ("10年", "10y"),
    ("30年", "30y"),
)
_CSI_CODE_RE = re.compile(r"^(?:000\d{3}|399\d{3}|899\d{3}|93\d{4}|95\d{4}|[HNL]\d{5})$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _today_cn() -> date:
    return datetime.now(SHANGHAI_TZ).date()


def _latest_cn_trade_date(conn: Any, fallback: str) -> str:
    try:
        row = conn.execute(
            "SELECT MAX(trade_date) FROM bars_daily_raw WHERE symbol IN ('000300.SH', '000001.SH', 'H00922.CSI')"
        ).fetchone()
        if row and row[0] and _ISO_DATE_RE.match(str(row[0])):
            return str(row[0])
    except Exception as exc:  # noqa: BLE001
        log.debug("index_universe_latest_trade_date_fallback error=%s", type(exc).__name__)
    return fallback


def _insert_ignore_bars(conn: Any, rows: Sequence[tuple[Any, ...]]) -> int:
    if not rows:
        return 0
    placeholders = ",".join("?" for _ in BAR_COLS)
    cols = ",".join(BAR_COLS)
    before = conn.total_changes
    conn.executemany(
        f"INSERT OR IGNORE INTO bars_daily_raw ({cols}) VALUES ({placeholders})",
        rows,
    )
    return int(conn.total_changes - before)


def _fetch_csindex_catalog(session: requests.Session) -> list[dict[str, Any]]:
    resp = session.post(
        CSI_INDEX_LIST_URL,
        json={
            "sorter": {"sortField": "null", "sortOrder": None},
            "pager": {"pageNum": 1, "pageSize": 5000},
            "indexFilter": {"indexSeries": None},
        },
        headers={"Content-Type": "application/json;charset=UTF-8"},
        timeout=25,
    )
    resp.raise_for_status()
    payload = resp.json()
    raw = payload.get("data") if isinstance(payload, dict) else None
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def _fetch_cni_catalog(session: requests.Session) -> list[dict[str, Any]]:
    resp = session.get(
        CNI_INDEX_LIST_URL,
        params={"channelCode": "-1", "rows": "2000", "pageNum": "1"},
        timeout=25,
    )
    resp.raise_for_status()
    payload = resp.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    raw = data.get("rows") if isinstance(data, dict) else None
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def _fetch_huazheng_catalog(session: requests.Session) -> list[dict[str, Any]]:
    base_filters = {
        "assetClass": [],
        "indexCategory": [],
        "usesExternalData": None,
        "isBranded": None,
        "productCodeOrName": None,
        "ioscoFlag": None,
        "indexType": None,
        "marketCoverage": [],
        "weightingMethod": [],
        "componentCount": [],
        "adjustFrequency": [],
        "hotspot": [],
    }
    all_rows: list[dict[str, Any]] = []
    for page in range(1, 9):
        resp = session.post(
            HUAZHENG_QUERY_URL,
            json={
                "queryParam": "",
                "filters": base_filters,
                "pageable": {
                    "page": page,
                    "size": 200,
                    "sort": {"field": None, "direction": "asc"},
                },
            },
            headers={"Accept-Language": "zh-CN"},
            timeout=20,
        )
        resp.raise_for_status()
        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        recs = data.get("records") if isinstance(data, dict) else None
        total_pages = int(data.get("totalPages") or 1) if isinstance(data, dict) else 1
        if isinstance(recs, list):
            all_rows.extend(r for r in recs if isinstance(r, dict))
        if page >= total_pages:
            break
    return all_rows


def _fetch_hsi_schi_catalog(session: requests.Session) -> list[dict[str, Any]]:
    resp = session.get(HSI_SCHI_URL, timeout=20)
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, dict) or str(payload.get("code", "")) != "0":
        return []
    raw = payload.get("data")
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def _csi_canonical_symbol(code: str) -> tuple[str, str]:
    if code.startswith("000"):
        return f"{code}.SH", "SH"
    if code.startswith("399"):
        return f"{code}.SZ", "SZ"
    if code.startswith("899"):
        return f"{code}.BJ", "BJ"
    return f"{code}.CSI", "CSI"


def sync_full_index_universe_daily_snapshot(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    trade_date_override: str | None = None,
) -> dict[str, Any]:
    """Upsert all ~6,000+ CSI/CNI/Huazheng/HSI official index metadata & daily close snapshots."""
    strip_proxies()
    t0 = time.monotonic()
    today_iso = _today_cn().isoformat()
    available_at = utc_now_iso()
    counts: dict[str, int] = {
        "csi_dim": 0,
        "csi_bars": 0,
        "cni_dim": 0,
        "cni_bars": 0,
        "huazheng_dim": 0,
        "huazheng_bars": 0,
        "hsi_dim": 0,
    }
    errors: list[str] = []

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})
    csi_raw: list[dict[str, Any]] = []
    cni_raw: list[dict[str, Any]] = []
    hz_raw: list[dict[str, Any]] = []
    hsi_raw: list[dict[str, Any]] = []

    for label, fn, target in (
        ("csindex", _fetch_csindex_catalog, "csi"),
        ("cnindex", _fetch_cni_catalog, "cni"),
        ("huazheng", _fetch_huazheng_catalog, "hz"),
        ("hsi", _fetch_hsi_schi_catalog, "hsi"),
    ):
        try:
            res = fn(session)
            if target == "csi":
                csi_raw = res
            elif target == "cni":
                cni_raw = res
            elif target == "hz":
                hz_raw = res
            else:
                hsi_raw = res
        except Exception as exc:  # noqa: BLE001 - isolate each publisher
            log.warning(
                "index_universe_catalog_fetch_failed publisher=%s error=%s",
                label,
                str(exc)[:160],
            )
            errors.append(f"{label}:{type(exc).__name__}")

    with LakeIngestRun(
        "index_universe_daily_snapshot",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        with connect_research(db_path, readonly=True) as ro_conn:
            snap_date = trade_date_override or _latest_cn_trade_date(ro_conn, today_iso)
        dim_rows: list[tuple[Any, ...]] = []
        bar_rows_ignore: list[tuple[Any, ...]] = []
        bar_rows_upsert: list[tuple[Any, ...]] = []
        seen_dim: set[str] = set()

        # 1. CSI / SSE / BSE (~3,035)
        for row in csi_raw:
            code = str(row.get("indexCode") or "").strip().upper()
            name = str(row.get("indexName") or "").strip()
            if not code or not name or not _CSI_CODE_RE.match(code):
                continue
            symbol, exch = _csi_canonical_symbol(code)
            if symbol not in seen_dim:
                seen_dim.add(symbol)
                pub_date = str(row.get("publishDate") or "").strip()[:10] or None
                dim_rows.append(
                    (
                        symbol,
                        code,
                        name,
                        "benchmark",
                        exch,
                        "INDEX",
                        None,
                        None,
                        pub_date,
                        None,
                        0,
                        0,
                        "csindex_universe",
                        today_iso,
                        "csindex_daily_snapshot",
                        json.dumps(
                            {
                                "index_series": row.get("indexSeries"),
                                "assets_classify": row.get("assetsClassify"),
                                "index_classify": row.get("indexClassify"),
                                "cons_number": _safe_float(row.get("consNumber")),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                counts["csi_dim"] += 1
            close_px = _safe_float(row.get("latestClose"))
            if close_px is not None and close_px > 0:
                bar_rows_ignore.append(
                    (
                        symbol,
                        snap_date,
                        "benchmark",
                        close_px,
                        close_px,
                        close_px,
                        close_px,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        0,
                        available_at,
                        "vendor_native",
                        "csindex_daily_snapshot",
                        json.dumps(
                            {
                                "ohlc_basis": "close_only",
                                "monthly_return_pct": _safe_float(row.get("monthlyReturn")),
                                "cons_number": _safe_float(row.get("consNumber")),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                counts["csi_bars"] += 1

        # 2. CNI / SZSE (~1,483)
        for row in cni_raw:
            code = str(row.get("indexcode") or "").strip().upper()
            name = str(row.get("indexname") or "").strip()
            if not code or not name or not re.fullmatch(r"[A-Z0-9]{4,12}", code):
                continue
            is_sz = bool(re.fullmatch(r"399\d{3}", code))
            symbol = f"{code}.SZ" if is_sz else f"{code}.CNI"
            exch = "SZ" if is_sz else "CNI"
            if symbol not in seen_dim:
                seen_dim.add(symbol)
                dim_rows.append(
                    (
                        symbol,
                        code,
                        name,
                        "benchmark",
                        exch,
                        "INDEX",
                        None,
                        None,
                        None,
                        None,
                        0,
                        0,
                        "cnindex_universe",
                        today_iso,
                        "cnindex_daily_snapshot",
                        json.dumps(
                            {"sample_size": _safe_float(row.get("samplesize"))},
                            ensure_ascii=False,
                        ),
                    )
                )
                counts["cni_dim"] += 1
            close_px = _safe_float(row.get("closeingPoint"))
            if close_px is not None and close_px > 0:
                pct_raw = _safe_float(row.get("percent"))
                pct_chg = round(pct_raw * 100.0, 4) if pct_raw is not None else None
                pe_ttm = _safe_float(row.get("peDynamic"))
                vol = _safe_float(row.get("volume"))
                amt = _safe_float(row.get("amount"))
                bar_rows_ignore.append(
                    (
                        symbol,
                        snap_date,
                        "benchmark",
                        close_px,
                        close_px,
                        close_px,
                        close_px,
                        None,
                        vol,
                        amt,
                        None,
                        pct_chg,
                        pe_ttm,
                        None,
                        None,
                        0,
                        available_at,
                        "vendor_native",
                        "cnindex_daily_snapshot",
                        json.dumps(
                            {
                                "ohlc_basis": "close_only",
                                "total_mv": _safe_float(row.get("totalMarketValue")),
                                "free_mv": _safe_float(row.get("freeMarketValue")),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                counts["cni_bars"] += 1

        # 3. Huazheng (~714)
        for row in hz_raw:
            code = str(row.get("indexCode") or "").strip().upper()
            name = str(row.get("indexName") or row.get("fullName") or "").strip()
            if not code or not name or not re.fullmatch(r"[A-Z0-9]{4,12}", code):
                continue
            symbol = f"{code}.SSI"
            if symbol not in seen_dim:
                seen_dim.add(symbol)
                rel_date = str(row.get("releaseDate") or "").strip()[:10] or None
                dim_rows.append(
                    (
                        symbol,
                        code,
                        name,
                        "benchmark",
                        "SSI",
                        "INDEX",
                        None,
                        None,
                        rel_date,
                        None,
                        0,
                        0,
                        "huazheng_universe",
                        today_iso,
                        "huazheng_daily_snapshot",
                        json.dumps(
                            {
                                "full_name": row.get("fullName"),
                                "index_type": row.get("indexType"),
                                "category": row.get("indexCategoryCode"),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                counts["huazheng_dim"] += 1
            close_px = _safe_float(row.get("latestPoint"))
            if close_px is not None and close_px > 0:
                bar_rows_upsert.append(
                    (
                        symbol,
                        snap_date,
                        "benchmark",
                        close_px,
                        close_px,
                        close_px,
                        close_px,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        0,
                        available_at,
                        "vendor_native",
                        "huazheng_daily_snapshot",
                        json.dumps(
                            {
                                "ohlc_basis": "close_only",
                                "month_return": _safe_float(row.get("monthReturn")),
                                "year_return": _safe_float(row.get("yearReturn")),
                                "annualized_return": _safe_float(row.get("annualizedReturn")),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                counts["huazheng_bars"] += 1

        # 4. Hang Seng Simplified Chinese metadata (~776)
        for row in hsi_raw:
            official_code = str(row.get("indexCode") or "").strip()
            name = str(row.get("indexName") or "").strip()
            short = str(row.get("indexShortName") or "").strip().upper()
            idx_type = str(row.get("indexType") or "").strip()
            if (
                not official_code
                or not name
                or not re.fullmatch(r"[0-9]{5}\.[0-9]{2}", official_code)
            ):
                continue
            if official_code in _HSI_KNOWN_HK:
                symbol = _HSI_KNOWN_HK[official_code]
                code = short or symbol.split(".", 1)[0]
            elif official_code in _HSI_PRICE_SHORTS and idx_type == "PI":
                mapped_short = _HSI_PRICE_SHORTS[official_code]
                symbol = f"{mapped_short}.HI"
                code = mapped_short
            else:
                symbol = f"HSI{official_code.replace('.', 'V')}.HI"
                code = short or symbol.split(".", 1)[0]
            if symbol not in seen_dim:
                seen_dim.add(symbol)
                dim_rows.append(
                    (
                        symbol,
                        code,
                        name,
                        "global_index",
                        "HK",
                        "INDEX",
                        None,
                        None,
                        None,
                        None,
                        0,
                        0,
                        "hsi_universe",
                        today_iso,
                        "hsi_official_metadata",
                        json.dumps(
                            {
                                "official_code": official_code,
                                "short_name": short,
                                "index_type": idx_type,
                                "region_id": row.get("regionId"),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                counts["hsi_dim"] += 1

        with run.write_transaction() as conn:
            dim_written = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            ignore_written = _insert_ignore_bars(conn, bar_rows_ignore)
            upsert_written = upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_rows_upsert)
            conn.commit()
        total_bars_written = ignore_written + upsert_written
        if dim_written > 0:
            run.add_rows(
                "dim_assets",
                written=dim_written,
                read=len(dim_rows),
                max_date=today_iso,
            )
        if total_bars_written > 0:
            bar_dates = [str(r[1])[:10] for r in bar_rows_ignore if r[1]] + [
                str(r[1])[:10] for r in bar_rows_upsert if r[1]
            ]
            run.add_rows(
                "bars_daily_raw",
                written=total_bars_written,
                read=len(bar_rows_ignore) + len(bar_rows_upsert),
                min_date=min(bar_dates) if bar_dates else snap_date,
                max_date=max(bar_dates) if bar_dates else snap_date,
            )
        run.set_watermark(
            "bars_daily_raw:full_index_universe_daily",
            snap_date,
            total_bars_written,
            "ok" if not errors else "partial",
        )
        run.set_status("succeeded" if not errors else "partial")
        run.set_detail("snapshot_date", snap_date)
        run.set_detail("error_count", len(errors))

    elapsed = round(time.monotonic() - t0, 2)
    log.info(
        "full_index_universe_daily_synced dim=%d bars=%d elapsed=%.2fs errors=%d",
        dim_written,
        total_bars_written,
        elapsed,
        len(errors),
    )
    return {
        "status": "ok" if not errors else "partial",
        "run_id": run.run_id,
        "snapshot_date": snap_date,
        "dim_written": dim_written,
        "bars_written": total_bars_written,
        "counts": counts,
        "errors": errors,
        "elapsed_seconds": elapsed,
    }


def sync_extended_csi_total_return_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 25,
    start_date: str | None = None,
    end_date: str | None = None,
    pause_seconds: float = 0.25,
) -> dict[str, Any]:
    """Sync the 31 verified core CSI H-prefix total-return & flagship indices into `bars_daily_raw`."""
    from .daily_equity_sync import sync_csi_official_indices_incremental

    symbols_5 = tuple(
        (sym, code, "benchmark", exch, name) for sym, code, name, exch in EXTENDED_CSI_TR_INDEX_LIST
    )
    return sync_csi_official_indices_incremental(
        db_path=db_path,
        lake_root=lake_root,
        lookback_days=lookback_days,
        start_date=start_date,
        end_date=end_date,
        symbols=symbols_5,
        pause_seconds=pause_seconds,
    )


def sync_chinabond_yield_curve_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 35,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    """Sync ChinaBond yield curves (3M..30Y) via keyless `ak.bond_china_yield` into `macro_series_pit`."""
    strip_proxies()
    t0 = time.monotonic()
    import akshare as ak

    today = _today_cn()
    end_d = date.fromisoformat(end_date) if end_date else today
    start_d = (
        date.fromisoformat(start_date) if start_date else (end_d - timedelta(days=lookback_days))
    )
    available_at = utc_now_iso()
    rows: list[tuple[Any, ...]] = []
    errors: list[str] = []
    latest_date: str | None = None

    # `bond_china_yield` requires window <= 1 year per call; chunk safely at 330 days
    cursor = start_d
    while cursor <= end_d:
        chunk_end = min(cursor + timedelta(days=330), end_d)
        try:
            df = ak.bond_china_yield(
                start_date=cursor.strftime("%Y%m%d"),
                end_date=chunk_end.strftime("%Y%m%d"),
            )
            if df is not None and not df.empty:
                for rec in df.to_dict(orient="records"):
                    curve_name = str(rec.get("曲线名称") or "").strip()
                    prefix = _CHINABOND_CURVE_MAP.get(curve_name)
                    if not prefix:
                        continue
                    bdate = str(rec.get("日期") or "").strip()[:10]
                    if not _ISO_DATE_RE.match(bdate):
                        continue
                    if latest_date is None or bdate > latest_date:
                        latest_date = bdate
                    for col_cn, tenor_key in _CHINABOND_TENORS:
                        val = _safe_float(rec.get(col_cn))
                        if val is None:
                            continue
                        rows.append(
                            (
                                f"{prefix}_{tenor_key}",
                                bdate,
                                available_at,
                                "official_release",
                                val,
                                "daily",
                                0,
                                json.dumps(
                                    {"curve_name": curve_name, "unit": "pct"}, ensure_ascii=False
                                ),
                                "akshare_bond_china_yield",
                            )
                        )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "chinabond_yield_chunk_failed start=%s end=%s error=%s",
                cursor.isoformat(),
                chunk_end.isoformat(),
                str(exc)[:140],
            )
            errors.append(f"{cursor.isoformat()}:{type(exc).__name__}")
        cursor = chunk_end + timedelta(days=1)

    written = 0
    with LakeIngestRun(
        "chinabond_yield_curve",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        if rows:
            with run.write_transaction() as conn:
                written = upsert_many(conn, "macro_series_pit", MACRO_SERIES_COLS, rows)
                conn.commit()
            min_bdate = min(str(r[1])[:10] for r in rows if r[1])
            run.add_rows(
                "macro_series_pit",
                written=written,
                read=len(rows),
                min_date=min_bdate,
                max_date=latest_date,
            )
            if latest_date:
                run.set_watermark(
                    "macro_series_pit:chinabond_yield_curve",
                    latest_date,
                    written,
                    "ok" if not errors else "partial",
                )
        run.set_status("succeeded" if not errors else ("partial" if written else "failed"))
        run.set_detail("error_count", len(errors))
    return {
        "status": "ok" if not errors else ("partial" if written else "failed"),
        "run_id": run.run_id,
        "rows_written": written,
        "latest_date": latest_date,
        "errors": errors,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def sync_global_indices_daily_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_bars: int = 35,
) -> dict[str, Any]:
    """Sync 8 Tencent OHLCV major US/HK indices + 9 Sina Asia/Europe/Macro global indices."""
    strip_proxies()
    t0 = time.monotonic()
    today_iso = _today_cn().isoformat()
    available_at = utc_now_iso()
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"})

    dim_rows: list[tuple[Any, ...]] = []
    bar_rows: list[tuple[Any, ...]] = []
    errors: list[str] = []
    latest_date: str | None = None
    symbols_synced = 0

    # 1. Tencent OHLCV daily bars (US + HK 8 indices)
    for symbol, tc_code, name, market in TENCENT_GLOBAL_INDICES:
        try:
            resp = session.get(
                TENCENT_KLINE_URL,
                params={"param": f"{tc_code},day,,,{int(lookback_bars)}"},
                timeout=12,
            )
            resp.raise_for_status()
            payload = resp.json()
            node = (payload.get("data") or {}).get(tc_code) or {}
            raw_bars = node.get("day") or node.get("qfqday") or []
            sym_count = 0
            for item in raw_bars:
                if not isinstance(item, list) or len(item) < 5:
                    continue
                tdate = str(item[0]).strip()[:10]
                o_px = _safe_float(item[1])
                c_px = _safe_float(item[2])
                h_px = _safe_float(item[3])
                l_px = _safe_float(item[4])
                vol = _safe_float(item[5]) if len(item) > 5 else None
                if not _ISO_DATE_RE.match(tdate) or c_px is None or c_px <= 0:
                    continue
                o_px = o_px if o_px is not None else c_px
                h_px = h_px if h_px is not None else c_px
                l_px = l_px if l_px is not None else c_px
                if latest_date is None or tdate > latest_date:
                    latest_date = tdate
                bar_rows.append(
                    (
                        symbol,
                        tdate,
                        "global_index",
                        o_px,
                        h_px,
                        l_px,
                        c_px,
                        None,
                        vol,
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        0,
                        available_at,
                        "vendor_native",
                        "tencent_fqkline_overseas",
                        json.dumps({"tencent_code": tc_code}, ensure_ascii=False),
                    )
                )
                sym_count += 1
            if sym_count > 0:
                symbols_synced += 1
                dim_rows.append(
                    (
                        symbol,
                        symbol.split(".", 1)[0],
                        name,
                        "global_index",
                        market,
                        "INDEX",
                        None,
                        None,
                        None,
                        None,
                        0,
                        0,
                        "global_index_core",
                        today_iso,
                        "tencent_fqkline_overseas",
                        json.dumps({"tencent_code": tc_code}, ensure_ascii=False),
                    )
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("global_index_tencent_failed symbol=%s error=%s", symbol, str(exc)[:120])
            errors.append(f"{symbol}:{type(exc).__name__}")

    # 2. Sina global quotes (9 indices in 1 batched call)
    try:
        sina_codes = ",".join(code for _, code, _, _ in SINA_GLOBAL_INDICES)
        resp = session.get(f"{SINA_QUOTE_URL}{sina_codes}", timeout=12)
        resp.raise_for_status()
        lines = resp.text.splitlines()
        code_map = {code: (sym, name, mkt) for sym, code, name, mkt in SINA_GLOBAL_INDICES}
        for line in lines:
            m = re.match(r'^var\s+hq_str_([^=]+)="(.*)";$', line.strip())
            if not m:
                continue
            sc, body = m.group(1), m.group(2)
            if sc not in code_map or not body:
                continue
            sym, name, mkt = code_map[sc]
            parts = body.split(",")
            close_px: float | None = None
            pct_chg: float | None = None
            tdate = today_iso
            if sc.startswith("znb_") and len(parts) >= 4:
                close_px = _safe_float(parts[1])
                pct_chg = _safe_float(parts[3])
                for p in parts[4:]:
                    if _ISO_DATE_RE.match(p.strip()):
                        tdate = p.strip()
                        break
            elif sc == "DINIW" and len(parts) >= 9:
                close_px = _safe_float(parts[1])
                for p in reversed(parts):
                    if _ISO_DATE_RE.match(p.strip()):
                        tdate = p.strip()
                        break
            elif sc.startswith("hf_") and len(parts) >= 13:
                close_px = _safe_float(parts[0])
                if _ISO_DATE_RE.match(parts[12].strip()):
                    tdate = parts[12].strip()
            if close_px is not None and close_px > 0:
                symbols_synced += 1
                if latest_date is None or tdate > latest_date:
                    latest_date = tdate
                dim_rows.append(
                    (
                        sym,
                        sym.split(".", 1)[0],
                        name,
                        "global_index",
                        mkt,
                        "INDEX",
                        None,
                        None,
                        None,
                        None,
                        0,
                        0,
                        "global_index_core",
                        today_iso,
                        "sina_global_index_daily",
                        json.dumps({"sina_code": sc}, ensure_ascii=False),
                    )
                )
                bar_rows.append(
                    (
                        sym,
                        tdate,
                        "global_index",
                        close_px,
                        close_px,
                        close_px,
                        close_px,
                        None,
                        None,
                        None,
                        None,
                        pct_chg,
                        None,
                        None,
                        None,
                        0,
                        available_at,
                        "vendor_native",
                        "sina_global_index_daily",
                        json.dumps(
                            {"ohlc_basis": "close_only", "sina_code": sc}, ensure_ascii=False
                        ),
                    )
                )
    except Exception as exc:  # noqa: BLE001
        log.warning("global_index_sina_failed error=%s", str(exc)[:140])
        errors.append(f"sina_global:{type(exc).__name__}")

    written = 0
    with LakeIngestRun(
        "global_indices_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        if bar_rows or dim_rows:
            dim_written = 0
            with run.write_transaction() as conn:
                if dim_rows:
                    dim_written = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
                if bar_rows:
                    written = upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_rows)
                conn.commit()
            if dim_written > 0:
                run.add_rows(
                    "dim_assets",
                    written=dim_written,
                    read=len(dim_rows),
                    max_date=today_iso,
                )
            if written > 0:
                bar_dates = [str(r[1])[:10] for r in bar_rows if r[1]]
                run.add_rows(
                    "bars_daily_raw",
                    written=written,
                    read=len(bar_rows),
                    min_date=min(bar_dates) if bar_dates else latest_date,
                    max_date=max(bar_dates) if bar_dates else latest_date,
                )
            if latest_date:
                run.set_watermark(
                    "bars_daily_raw:global_indices_daily",
                    latest_date,
                    written,
                    "ok" if not errors else "partial",
                )
        run.set_status("succeeded" if not errors else ("partial" if written else "failed"))
        run.set_detail("symbols_synced", symbols_synced)
        run.set_detail("error_count", len(errors))
    return {
        "status": "ok" if not errors else ("partial" if written else "failed"),
        "run_id": run.run_id,
        "symbols_synced": symbols_synced,
        "rows_written": written,
        "latest_date": latest_date,
        "errors": errors,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def _fetch_one_csi_history(
    symbol: str,
    csi_code: str,
    start_ymd: str,
    end_ymd: str,
    available_at: str,
) -> tuple[str, list[tuple[Any, ...]], str | None]:
    import akshare as ak

    try:
        _csindex_fn = getattr(ak, "index_hist_csindex", None) or ak.stock_zh_index_hist_csindex
        df = _csindex_fn(symbol=csi_code, start_date=start_ymd, end_date=end_ymd)
        if df is None or df.empty:
            return symbol, [], None
        rows: list[tuple[Any, ...]] = []
        for rec in df.to_dict(orient="records"):
            tdate = str(rec.get("日期") or "").strip()[:10]
            c_px = _safe_float(rec.get("收盘"))
            if not _ISO_DATE_RE.match(tdate) or c_px is None or c_px <= 0:
                continue
            o_px = _safe_float(rec.get("开盘"))
            h_px = _safe_float(rec.get("最高"))
            l_px = _safe_float(rec.get("最低"))
            close_only = o_px is None or h_px is None or l_px is None
            o_px = o_px if o_px is not None else c_px
            h_px = h_px if h_px is not None else c_px
            l_px = l_px if l_px is not None else c_px
            amt_yi = _safe_float(rec.get("成交金额"))
            amt_cny = round(amt_yi * 1e8, 2) if amt_yi is not None else None
            extra: dict[str, Any] = {}
            if close_only:
                extra["ohlc_basis"] = "close_only"
            cons = _safe_float(rec.get("样本数量"))
            if cons is not None:
                extra["constituent_count"] = int(cons)
            rows.append(
                (
                    symbol,
                    tdate,
                    "benchmark",
                    o_px,
                    h_px,
                    l_px,
                    c_px,
                    None,
                    _safe_float(rec.get("成交量")),
                    amt_cny,
                    None,
                    _safe_float(rec.get("涨跌幅")),
                    _safe_float(rec.get("滚动市盈率")),
                    None,
                    None,
                    0,
                    available_at,
                    "vendor_native",
                    "akshare_csindex",
                    json.dumps(extra, ensure_ascii=False) if extra else None,
                )
            )
        return symbol, rows, None
    except Exception as exc:  # noqa: BLE001
        return symbol, [], f"{type(exc).__name__}:{str(exc)[:100]}"


def backfill_csi_universe_history(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    start_date: str = "2005-01-01",
    end_date: str | None = None,
    workers: int = 1,
    batch_size: int = 20,
    pause_seconds: float = 2.8,
    max_consecutive_errors: int = 5,
    max_symbols: int | None = None,
) -> dict[str, Any]:
    """Checkpoint-resumable full historical backfill for all ~3,035 CSI official indices."""
    strip_proxies()
    t0 = time.monotonic()
    end_iso = end_date or _today_cn().isoformat()
    start_ymd = start_date.replace("-", "")
    end_ymd = end_iso.replace("-", "")
    available_at = utc_now_iso()
    ckpt_key = "backfill:csi_universe_history"

    with connect_research(db_path, readonly=True) as conn:
        all_targets = [
            (str(r[0]), str(r[1]))
            for r in conn.execute(
                "SELECT symbol, code FROM dim_assets WHERE tag = 'csindex_universe' ORDER BY symbol"
            ).fetchall()
        ]
        # Join via dim_assets so SQLite uses PRIMARY KEY (symbol, trade_date) instead of scanning bars_daily_raw.
        already_done = {str(r[0]) for r in conn.execute("""
                SELECT b.symbol FROM bars_daily_raw b
                JOIN dim_assets d ON d.symbol = b.symbol
                WHERE d.tag = 'csindex_universe'
                  AND b.source IN ('akshare_csindex', 'baostock')
                GROUP BY b.symbol HAVING COUNT(*) >= 50
                """).fetchall()}

    pending = [(sym, code) for sym, code in all_targets if sym not in already_done]
    if max_symbols is not None:
        pending = pending[:max_symbols]
    total = len(all_targets)
    completed = len(already_done)
    written_total = 0
    errors: list[str] = []
    consecutive_errors = 0
    rate_limited = False
    processed_now = 0

    with LakeIngestRun(
        "csi_universe_history_backfill",
        mode="backfill",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        for offset in range(0, len(pending), batch_size):
            if rate_limited:
                break
            chunk = pending[offset : offset + batch_size]
            batch_rows: list[tuple[Any, ...]] = []
            last_sym = chunk[0][0]
            if workers <= 1:
                for sym, code in chunk:
                    last_sym = sym
                    _, sym_rows, err = _fetch_one_csi_history(
                        sym, code, start_ymd, end_ymd, available_at
                    )
                    processed_now += 1
                    if err:
                        errors.append(f"{sym}:{err}")
                        consecutive_errors += 1
                        if consecutive_errors >= max_consecutive_errors:
                            log.warning(
                                "csi_backfill_circuit_breaker_tripped symbol=%s consecutive=%d",
                                sym,
                                consecutive_errors,
                            )
                            rate_limited = True
                            break
                    else:
                        consecutive_errors = 0
                        batch_rows.extend(sym_rows)
                        completed += 1
                    if pause_seconds > 0:
                        time.sleep(pause_seconds)
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = [
                        pool.submit(
                            _fetch_one_csi_history, sym, code, start_ymd, end_ymd, available_at
                        )
                        for sym, code in chunk
                    ]
                    for fut in concurrent.futures.as_completed(futs):
                        sym, sym_rows, err = fut.result()
                        last_sym = sym
                        processed_now += 1
                        if err:
                            errors.append(f"{sym}:{err}")
                            consecutive_errors += 1
                        else:
                            consecutive_errors = 0
                            batch_rows.extend(sym_rows)
                            completed += 1
                if consecutive_errors >= max_consecutive_errors:
                    rate_limited = True
                if pause_seconds > 0:
                    time.sleep(pause_seconds)
            batch_written = 0
            with run.write_transaction() as conn:
                if batch_rows:
                    batch_written = upsert_many(conn, "bars_daily_raw", BAR_COLS, batch_rows)
                    written_total += batch_written
                ckpt_status = (
                    "rate_limited_paused"
                    if rate_limited
                    else (
                        "completed"
                        if (offset + batch_size) >= len(pending) and not errors
                        else "running"
                    )
                )
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ckpt_key,
                    dataset_key="bars_daily_raw:csi_universe_history",
                    cursor_value=last_sym,
                    completed_items=completed,
                    total_items=total,
                    status=ckpt_status,
                    detail={"written_total": written_total, "errors": len(errors)},
                )
                conn.commit()
            if batch_written > 0:
                b_dates = [str(r[1])[:10] for r in batch_rows if r[1]]
                run.add_rows(
                    "bars_daily_raw",
                    written=batch_written,
                    read=len(batch_rows),
                    min_date=min(b_dates) if b_dates else None,
                    max_date=max(b_dates) if b_dates else None,
                )
        run.set_status("partial" if (rate_limited or errors) else "succeeded")
        run.set_detail("processed_now", processed_now)
        run.set_detail("rate_limited", rate_limited)
        run.set_detail("error_count", len(errors))

    return {
        "status": "rate_limited_paused" if rate_limited else ("ok" if not errors else "partial"),
        "run_id": run.run_id,
        "total_targets": total,
        "processed_now": processed_now,
        "rows_written": written_total,
        "error_count": len(errors),
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def _fetch_one_cni_history(
    symbol: str,
    cni_code: str,
    start_ymd: str,
    end_ymd: str,
    available_at: str,
) -> tuple[str, list[tuple[Any, ...]], str | None]:
    import akshare as ak

    try:
        df = ak.index_hist_cni(symbol=cni_code, start_date=start_ymd, end_date=end_ymd)
        if df is None or df.empty:
            return symbol, [], None
        rows: list[tuple[Any, ...]] = []
        for rec in df.to_dict(orient="records"):
            tdate = str(rec.get("日期") or "").strip()[:10]
            c_px = _safe_float(rec.get("收盘价"))
            if not _ISO_DATE_RE.match(tdate) or c_px is None or c_px <= 0:
                continue
            o_px = _safe_float(rec.get("开盘价")) or c_px
            h_px = _safe_float(rec.get("最高价")) or c_px
            l_px = _safe_float(rec.get("最低价")) or c_px
            pct_raw = _safe_float(rec.get("涨跌幅"))
            pct_chg = round(pct_raw * 100.0, 4) if pct_raw is not None else None
            amt_yi = _safe_float(rec.get("成交额"))
            amt_cny = round(amt_yi * 1e8, 2) if amt_yi is not None else None
            rows.append(
                (
                    symbol,
                    tdate,
                    "benchmark",
                    o_px,
                    h_px,
                    l_px,
                    c_px,
                    None,
                    _safe_float(rec.get("成交量")),
                    amt_cny,
                    None,
                    pct_chg,
                    None,
                    None,
                    None,
                    0,
                    available_at,
                    "vendor_native",
                    "akshare_cni",
                    None,
                )
            )
        return symbol, rows, None
    except Exception as exc:  # noqa: BLE001
        return symbol, [], f"{type(exc).__name__}:{str(exc)[:100]}"


def backfill_cni_universe_history(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    start_date: str = "2010-01-01",
    end_date: str | None = None,
    workers: int = 1,
    batch_size: int = 10,
    pause_seconds: float = 0.8,
    max_consecutive_errors: int = 5,
    max_symbols: int | None = None,
) -> dict[str, Any]:
    """Checkpoint-resumable full historical backfill for all ~1,483 CNI/SZSE official indices."""
    strip_proxies()
    t0 = time.monotonic()
    end_iso = end_date or _today_cn().isoformat()
    start_ymd = start_date.replace("-", "")
    end_ymd = end_iso.replace("-", "")
    available_at = utc_now_iso()
    ckpt_key = "backfill:cni_universe_history"

    with connect_research(db_path, readonly=True) as conn:
        all_targets = [
            (str(r[0]), str(r[1]))
            for r in conn.execute(
                "SELECT symbol, code FROM dim_assets WHERE tag = 'cnindex_universe' ORDER BY symbol"
            ).fetchall()
        ]
        # Join via dim_assets so SQLite uses PRIMARY KEY (symbol, trade_date) instead of scanning bars_daily_raw.
        already_done = {str(r[0]) for r in conn.execute("""
                SELECT b.symbol FROM bars_daily_raw b
                JOIN dim_assets d ON d.symbol = b.symbol
                WHERE d.tag = 'cnindex_universe'
                  AND b.source IN ('akshare_cni', 'baostock')
                GROUP BY b.symbol HAVING COUNT(*) >= 50
                """).fetchall()}

    pending = [(sym, code) for sym, code in all_targets if sym not in already_done]
    if max_symbols is not None:
        pending = pending[:max_symbols]
    total = len(all_targets)
    completed = len(already_done)
    written_total = 0
    errors: list[str] = []
    consecutive_errors = 0
    rate_limited = False
    processed_now = 0

    with LakeIngestRun(
        "cni_universe_history_backfill",
        mode="backfill",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        for offset in range(0, len(pending), batch_size):
            if rate_limited:
                break
            chunk = pending[offset : offset + batch_size]
            batch_rows: list[tuple[Any, ...]] = []
            last_sym = chunk[0][0]
            if workers <= 1:
                for sym, code in chunk:
                    last_sym = sym
                    _, sym_rows, err = _fetch_one_cni_history(
                        sym, code, start_ymd, end_ymd, available_at
                    )
                    processed_now += 1
                    if err:
                        errors.append(f"{sym}:{err}")
                        consecutive_errors += 1
                        if consecutive_errors >= max_consecutive_errors:
                            log.warning(
                                "cni_backfill_circuit_breaker_tripped symbol=%s consecutive=%d",
                                sym,
                                consecutive_errors,
                            )
                            rate_limited = True
                            break
                    else:
                        consecutive_errors = 0
                        batch_rows.extend(sym_rows)
                        completed += 1
                    if pause_seconds > 0:
                        time.sleep(pause_seconds)
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = [
                        pool.submit(
                            _fetch_one_cni_history, sym, code, start_ymd, end_ymd, available_at
                        )
                        for sym, code in chunk
                    ]
                    for fut in concurrent.futures.as_completed(futs):
                        sym, sym_rows, err = fut.result()
                        last_sym = sym
                        processed_now += 1
                        if err:
                            errors.append(f"{sym}:{err}")
                            consecutive_errors += 1
                        else:
                            consecutive_errors = 0
                            batch_rows.extend(sym_rows)
                            completed += 1
                if consecutive_errors >= max_consecutive_errors:
                    rate_limited = True
                if pause_seconds > 0:
                    time.sleep(pause_seconds)
            batch_written = 0
            with run.write_transaction() as conn:
                if batch_rows:
                    batch_written = upsert_many(conn, "bars_daily_raw", BAR_COLS, batch_rows)
                    written_total += batch_written
                ckpt_status = (
                    "rate_limited_paused"
                    if rate_limited
                    else (
                        "completed"
                        if (offset + batch_size) >= len(pending) and not errors
                        else "running"
                    )
                )
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ckpt_key,
                    dataset_key="bars_daily_raw:cni_universe_history",
                    cursor_value=last_sym,
                    completed_items=completed,
                    total_items=total,
                    status=ckpt_status,
                    detail={"written_total": written_total, "errors": len(errors)},
                )
                conn.commit()
            if batch_written > 0:
                b_dates = [str(r[1])[:10] for r in batch_rows if r[1]]
                run.add_rows(
                    "bars_daily_raw",
                    written=batch_written,
                    read=len(batch_rows),
                    min_date=min(b_dates) if b_dates else None,
                    max_date=max(b_dates) if b_dates else None,
                )
        run.set_status("partial" if (rate_limited or errors) else "succeeded")
        run.set_detail("processed_now", processed_now)
        run.set_detail("rate_limited", rate_limited)
        run.set_detail("error_count", len(errors))

    return {
        "status": "rate_limited_paused" if rate_limited else ("ok" if not errors else "partial"),
        "run_id": run.run_id,
        "total_targets": total,
        "processed_now": processed_now,
        "rows_written": written_total,
        "error_count": len(errors),
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Full-market index universe WorkDisk sync CLI")
    parser.add_argument(
        "--mode",
        choices=(
            "daily_snapshot",
            "core_tr_backfill",
            "global_backfill",
            "chinabond_backfill",
            "backfill_csi_all",
            "backfill_cni_all",
        ),
        required=True,
    )
    parser.add_argument("--db-path", type=Path, default=DB_PATH)
    parser.add_argument("--lake-root", type=Path, default=LAKE_ROOT)
    parser.add_argument("--start-date", default="2005-01-01")
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--max-symbols", type=int, default=None)
    args = parser.parse_args(argv)

    if args.mode == "daily_snapshot":
        out = {
            "universe": sync_full_index_universe_daily_snapshot(
                db_path=args.db_path, lake_root=args.lake_root
            ),
            "extended_tr": sync_extended_csi_total_return_incremental(
                db_path=args.db_path, lake_root=args.lake_root
            ),
            "chinabond": sync_chinabond_yield_curve_incremental(
                db_path=args.db_path, lake_root=args.lake_root
            ),
        }
    elif args.mode == "core_tr_backfill":
        out = sync_extended_csi_total_return_incremental(
            db_path=args.db_path,
            lake_root=args.lake_root,
            start_date=args.start_date,
            end_date=args.end_date,
        )
    elif args.mode == "global_backfill":
        out = sync_global_indices_daily_incremental(
            db_path=args.db_path, lake_root=args.lake_root, lookback_bars=1500
        )
    elif args.mode == "chinabond_backfill":
        out = sync_chinabond_yield_curve_incremental(
            db_path=args.db_path,
            lake_root=args.lake_root,
            start_date=args.start_date,
            end_date=args.end_date,
        )
    elif args.mode == "backfill_csi_all":
        socket.setdefaulttimeout(35.0)
        out = backfill_csi_universe_history(
            db_path=args.db_path,
            lake_root=args.lake_root,
            start_date=args.start_date,
            end_date=args.end_date,
            workers=args.workers,
            max_symbols=args.max_symbols,
        )
    else:
        socket.setdefaulttimeout(35.0)
        out = backfill_cni_universe_history(
            db_path=args.db_path,
            lake_root=args.lake_root,
            start_date=args.start_date,
            end_date=args.end_date,
            workers=args.workers,
            max_symbols=args.max_symbols,
        )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
