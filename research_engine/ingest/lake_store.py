"""PIT-enforced unified Option-A research warehouse (SQLite WAL + ZSTD Parquet + DuckDB).

Design guarantees (Track A / M1 · V2-0.1):
- Canonical symbol normalization across A-shares (SH/SZ/BJ), HK, US, Shenwan indices (.SI), and futures (.FUT).
- Strict physical separation of raw unadjusted daily bars (`bars_daily_raw`) and standalone adjustment factors
  (`adjustment_factors`), with deterministic dynamic forward (`qfq`) and backward (`hfq`) adjustment computation.
- Tiered K-line layout: `bars_daily_raw` holds full-market full-history daily bars; `bars_minute_raw` serves
  near-window on-demand hot caching and watchlist incremental updates only.
- 19 core standard entity tables (+ 6 extended macro/quant domain tables aligned with DataHub 10 domains / 47 tools),
  6 governance tables (`data_catalog`, `sync_runs`, `sync_watermarks`, `sync_checkpoints`, `sync_gaps`,
  `raw_originals`), 1 DQ quarantine table (`dq_quarantine`), plus Gold empirical tables.
- Non-market fact tables enforce `business_date + available_at + pit_basis` aligned with the 5-tier PIT taxonomy
  defined in `app/research_web/local_store/models.py`.
- Backward-compatible legacy views (`stock_daily_bars`, `stock_universe`, `index_daily_bars`, `dragon_tiger_pit`,
  `financials_pit`, `holder_count_pit`) can be materialized on top of the standard tables so existing read-only
  consumers (`pit_research_bridge.py`, F9 `pit-insights`, `/mcp/harness`) keep working with zero disruption.
- WorkDisk APFS UUID verification & POSIX flock guard + atomic staging-verify-swap publication with rollback snapshot.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import math
import os
import plistlib
import shutil
import sqlite3
import subprocess
import threading
import time
import types
import uuid
from collections.abc import Iterable, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

import numpy as np
import pandas as pd

from core.lake_common import (
    DISKUTIL_BIN,
    WORKDISK_APFS_UUID,
    WORKDISK_MOUNT_POINT,
    apply_sqlite_perf_pragmas,
    is_under_workdisk,
)
from core.symbols import classify_a_share_board, normalize_canonical_symbol  # noqa: F401
from research_engine import DB_PATH, KNOWLEDGE_DB_PATH, LAKE_ROOT

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Authoritative constants: 5-tier PIT taxonomy, table catalog
# (WorkDisk identity constants live in pure-stdlib `core.lake_common`.)
# ---------------------------------------------------------------------------

# Exact 5-tier PIT taxonomy matching app/research_web/local_store/models.py::VALID_BASES
VALID_PIT_BASES: frozenset[str] = frozenset(
    {
        "official_release",
        "official_archived_release",
        "vendor_native",
        "first_observed",
        "derived_reference",
    }
)

# 19 Core Standard Entity Tables (aligned with DataHub 10 domains)
STANDARD_ENTITY_TABLES: tuple[str, ...] = (
    "dim_assets",
    "trading_calendar",
    "bars_daily_raw",
    "bars_minute_raw",
    "adjustment_factors",
    "financial_records_pit",
    "holders_events_pit",
    "flow_margin_pit",
    "consensus_pit",
    "risk_metrics_daily",
    "fund_records_pit",
    "industry_membership_pit",
    "bond_daily_raw",
    "doc_metadata_index",
    "event_timeline_pit",
    "macro_series_pit",
    "derivatives_daily_raw",
    "commodity_spot_fundamentals_pit",
    "industry_alt_series_pit",
)

# 6 Extended Domain Tables (economic_data calendar/signals + quant_factor_data)
EXTENDED_ENTITY_TABLES: tuple[str, ...] = (
    "economic_calendar_pit",
    "macro_allocation_signals",
    "quant_factor_catalog",
    "quant_factor_values",
    "cne6_risk_daily",
    "rotation_signals_daily",
)

# 6 Governance Tables
GOVERNANCE_TABLES: tuple[str, ...] = (
    "data_catalog",
    "sync_runs",
    "sync_watermarks",
    "sync_checkpoints",
    "sync_gaps",
    "raw_originals",
)

# 1 DQ Firewall Quarantine Table
DQ_TABLES: tuple[str, ...] = ("dq_quarantine",)

# Gold Empirical Derived Tables
GOLD_TABLES: tuple[str, ...] = (
    "market_regime_daily",
    "pattern_events_pit",
    "pattern_probability_cards",
    "waves_dual_level",
    "sector_divergence_events",
    "veto_flags_daily",
    "framework_backtest_ledgers",
    "trade_decision_journal",
)

# DataHub 10-domain catalog mapping (table_name -> domain, layer, pit_required, description)
DATA_CATALOG_SEED: tuple[tuple[str, str, str, int, str], ...] = (
    ("dim_assets", "stock_data", "bronze", 0, "统一证券/指数/ETF/债券/期货主数据维表"),
    ("trading_calendar", "stock_data", "bronze", 0, "交易所交易日历(CN/HK/US)，缺口对账权威基准"),
    (
        "bars_daily_raw",
        "stock_data",
        "bronze",
        0,
        "全市场不复权日线 OHLCV（股票/ETF/指数统一实体表）",
    ),
    (
        "bars_minute_raw",
        "stock_data",
        "bronze",
        0,
        "分钟K线近窗口按需热缓存与重点池增量表(5m/15m/30m/60m)",
    ),
    (
        "adjustment_factors",
        "stock_data",
        "bronze",
        0,
        "独立复权因子表，支持按任意 as_of 动态前/后复权",
    ),
    (
        "financial_records_pit",
        "stock_data",
        "bronze",
        1,
        "严格 PIT 财报/业绩预告/分红窄长与核心指标表",
    ),
    ("holders_events_pit", "stock_data", "bronze", 1, "严格 PIT 股东户数与十大流通股东/机构持仓表"),
    ("flow_margin_pit", "stock_data", "bronze", 1, "龙虎榜、资金流向与融资融券 PIT 事实表"),
    ("consensus_pit", "stock_data", "bronze", 1, "分析师一致预期(EPS/营收/目标价) PIT 事实表"),
    (
        "risk_metrics_daily",
        "stock_data",
        "silver",
        0,
        "日频流动性/波动率/涨跌停锁死/冲击成本风险表",
    ),
    ("fund_records_pit", "fund_data", "bronze", 1, "ETF 与公募基金净值/份额/持仓 PIT 表"),
    (
        "industry_membership_pit",
        "index_data",
        "bronze",
        1,
        "申万/中信历史行业成分归属区间表(防行业穿越)",
    ),
    ("bond_daily_raw", "bond_data", "bronze", 0, "国债/可转债/信用债不复权日行情与强赎指标表"),
    (
        "doc_metadata_index",
        "financial_docs",
        "bronze",
        1,
        "公告/研报/纪要轻量元数据索引(正文逻辑入右脑wiki)",
    ),
    ("event_timeline_pit", "financial_docs", "bronze", 1, "历史重大事件与催化时间轴 PIT 表"),
    (
        "macro_series_pit",
        "economic_data",
        "bronze",
        1,
        "宏观经济与流动性窄长表(强制月度官方发布滞后)",
    ),
    ("economic_calendar_pit", "economic_data", "bronze", 1, "财经日历与官方发布日程 PIT 表"),
    ("macro_allocation_signals", "economic_data", "silver", 1, "宏观配置信号与流动性状态衍生表"),
    (
        "derivatives_daily_raw",
        "derivatives_data",
        "bronze",
        0,
        "商品/金融期货主连日线、持仓与期权链基础表",
    ),
    (
        "commodity_spot_fundamentals_pit",
        "derivatives_data",
        "bronze",
        1,
        "大宗商品/农产品现货价与库存周期 PIT 表",
    ),
    (
        "industry_alt_series_pit",
        "industry_alt_data",
        "bronze",
        1,
        "产业链高频指标/南向资金/IPO抽血账本窄长表",
    ),
    (
        "quant_factor_catalog",
        "quant_factor_data",
        "silver",
        0,
        "通过 quant_audit 复现的日频量化因子货架目录",
    ),
    ("quant_factor_values", "quant_factor_data", "silver", 1, "高频核心因子横截面数值表"),
    ("cne6_risk_daily", "quant_factor_data", "silver", 0, "Barra CNE6 风格与行业因子日收益表"),
    (
        "rotation_signals_daily",
        "quant_factor_data",
        "silver",
        0,
        "风格/行业赔率×趋势×拥挤度日频轮动表",
    ),
    ("data_catalog", "analytics_data", "governance", 0, "统一数据仓元数据自省目录表"),
    ("sync_runs", "analytics_data", "governance", 0, "增量/回补同步批次运行审计表"),
    ("sync_watermarks", "analytics_data", "governance", 0, "数据集/标的水位线与行数跟踪表"),
    ("sync_checkpoints", "analytics_data", "governance", 0, "大批量同步断点续传检查点表"),
    ("sync_gaps", "analytics_data", "governance", 0, "基于交易日历对账出的真漏数缺口账本"),
    ("raw_originals", "analytics_data", "governance", 0, "内容寻址不可变原始载荷哈希登记表"),
    ("dq_quarantine", "analytics_data", "governance", 0, "DQ Firewall 6项硬校验拦截的脏数据隔离表"),
)


def validate_pit_basis(basis: str) -> str:
    text = str(basis or "").strip()
    if text not in VALID_PIT_BASES:
        raise ValueError(f"invalid_pit_basis:{basis!r}")
    return text


# ---------------------------------------------------------------------------
# WorkDisk Safety Guard & Lock (mirrors app/research_web/local_store/workdisk.py)
# ---------------------------------------------------------------------------


_is_under_workdisk = is_under_workdisk


def verify_workdisk_identity(
    target_path: Path, *, require_workdisk: bool | None = None
) -> dict[str, Any]:
    """Verify /Volumes/WorkDisk APFS Volume UUID before any write on WorkDisk."""
    resolved = Path(os.path.abspath(str(target_path)))
    must_check = (
        _is_under_workdisk(resolved) if require_workdisk is None else bool(require_workdisk)
    )
    if not must_check:
        return {"verified": True, "workdisk_required": False, "path": str(resolved)}

    if not WORKDISK_MOUNT_POINT.exists() or not os.path.ismount(str(WORKDISK_MOUNT_POINT)):
        raise RuntimeError(f"workdisk_not_mounted:{WORKDISK_MOUNT_POINT}")

    proc = subprocess.run(
        [DISKUTIL_BIN, "info", "-plist", str(WORKDISK_MOUNT_POINT)],
        capture_output=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"workdisk_diskutil_failed:rc={proc.returncode}")
    plist = plistlib.loads(proc.stdout)
    vol_uuid = str(plist.get("VolumeUUID", "")).strip().upper()
    fs_type = str(plist.get("FilesystemType", "")).strip().lower()
    if vol_uuid != WORKDISK_APFS_UUID:
        raise RuntimeError(
            f"workdisk_uuid_mismatch:expected={WORKDISK_APFS_UUID},actual={vol_uuid}"
        )
    if fs_type != "apfs":
        raise RuntimeError(f"workdisk_not_apfs:actual={fs_type}")
    usage = shutil.disk_usage(WORKDISK_MOUNT_POINT)
    return {
        "verified": True,
        "workdisk_required": True,
        "volume_uuid": vol_uuid,
        "filesystem": fs_type,
        "free_gb": round(usage.free / (1024**3), 2),
        "path": str(resolved),
    }


_LAKE_THREAD_LOCKS_GUARD = threading.Lock()
_LAKE_THREAD_LOCKS: dict[str, threading.Lock] = {}


def _get_lake_thread_lock(lock_path: Path) -> threading.Lock:
    key = os.path.abspath(str(lock_path))
    with _LAKE_THREAD_LOCKS_GUARD:
        lock = _LAKE_THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LAKE_THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def lake_write_lock(lake_root: Path = LAKE_ROOT, *, timeout_seconds: float = 60.0):
    """Thread-safe + POSIX flock exclusive write lock for WorkDisk lake mutations."""
    verify_workdisk_identity(lake_root)
    lake_root.mkdir(parents=True, exist_ok=True)
    lock_path = lake_root / ".lake.lock"
    timeout = max(0.0, float(timeout_seconds))
    deadline = time.monotonic() + timeout
    thread_lock = _get_lake_thread_lock(lock_path)
    if not thread_lock.acquire(timeout=timeout):
        raise TimeoutError(f"lake_write_lock_timeout:{lock_path}")
    fd: int | None = None
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"lake_write_lock_timeout:{lock_path}") from None
                time.sleep(0.05)
        yield lock_path
    finally:
        try:
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
        finally:
            thread_lock.release()


# ---------------------------------------------------------------------------
# Unified Option-A SQLite Schema (19 core + 6 extended + 6 governance + DQ + Gold)
# ---------------------------------------------------------------------------

UNIFIED_STANDARD_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA temp_store=MEMORY;

-- ===================== 19 CORE STANDARD ENTITY TABLES =====================

CREATE TABLE IF NOT EXISTS dim_assets (
    symbol TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    asset_type TEXT NOT NULL DEFAULT 'stock', -- stock | etf | index | sw1 | global_index | bond | futures | fund
    exchange TEXT NOT NULL,
    board_type TEXT NOT NULL DEFAULT 'MAIN',  -- MAIN | ST | STAR | CHINEXT | BJ | NA
    sector_sw1 TEXT,
    sector_sw2 TEXT,
    list_date TEXT,
    delist_date TEXT,
    is_st INTEGER NOT NULL DEFAULT 0,
    is_golden_50 INTEGER NOT NULL DEFAULT 0,
    tag TEXT,
    as_of_date TEXT NOT NULL,
    source TEXT NOT NULL,
    extra_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_dim_assets_type ON dim_assets(asset_type, exchange);
CREATE INDEX IF NOT EXISTS idx_dim_assets_tag ON dim_assets(tag);

CREATE TABLE IF NOT EXISTS trading_calendar (
    market TEXT NOT NULL DEFAULT 'CN',        -- CN | HK | US
    trade_date TEXT NOT NULL,
    is_trading_day INTEGER NOT NULL DEFAULT 1,
    prev_trade_date TEXT,
    next_trade_date TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (market, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_cal_open ON trading_calendar(market, is_trading_day, trade_date);

CREATE TABLE IF NOT EXISTS bars_daily_raw (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    asset_type TEXT NOT NULL DEFAULT 'stock', -- stock | etf | benchmark | sw1 | global_index | futures
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    preclose REAL,
    volume REAL,
    amount REAL,
    turnover_rate_pct REAL,
    pct_chg REAL,
    pe_ttm REAL,
    pb_mrq REAL,
    ps_ttm REAL,
    is_st INTEGER NOT NULL DEFAULT 0,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    source TEXT NOT NULL,
    extra_json TEXT,
    PRIMARY KEY (symbol, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_bars_daily_raw_date ON bars_daily_raw(trade_date);
CREATE INDEX IF NOT EXISTS idx_bars_daily_raw_type_date ON bars_daily_raw(asset_type, trade_date);

CREATE TABLE IF NOT EXISTS bars_minute_raw (
    symbol TEXT NOT NULL,
    bar_ts TEXT NOT NULL,                     -- ISO-8601 UTC or Shanghai timestamp
    cycle TEXT NOT NULL,                      -- 5m | 15m | 30m | 60m
    trade_date TEXT NOT NULL,
    asset_type TEXT NOT NULL DEFAULT 'stock',
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL,
    amount REAL,
    vwap REAL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    source TEXT NOT NULL,
    extra_json TEXT,
    PRIMARY KEY (symbol, bar_ts, cycle)
);
CREATE INDEX IF NOT EXISTS idx_bars_minute_sym_date ON bars_minute_raw(symbol, cycle, trade_date);

CREATE TABLE IF NOT EXISTS adjustment_factors (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,                 -- effective date of factor step (or ex-div date)
    adj_factor REAL NOT NULL,                 -- multiplicative factor (>0), e.g. foreAdjustFactor or cum factor
    cum_factor REAL NOT NULL,                 -- monotonic cumulative backward factor (>=1.0 from listing)
    ex_div_date TEXT,                         -- non-null when trade_date matches an ex-dividend/split event
    div_cash_ps REAL,
    bonus_share_ps REAL,
    split_ratio REAL,
    factor_contract TEXT NOT NULL DEFAULT 'baostock_fore_v1',
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    source TEXT NOT NULL,
    extra_json TEXT,
    PRIMARY KEY (symbol, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_adj_factors_exdiv ON adjustment_factors(symbol, ex_div_date);

CREATE TABLE IF NOT EXISTS financial_records_pit (
    symbol TEXT NOT NULL,
    business_date TEXT NOT NULL,              -- reporting period end date (stat_date)
    available_at TEXT NOT NULL,               -- strictly real pubDate / official disclosure date
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    report_type TEXT NOT NULL,                -- profit | growth | balance | cash_flow | forecast | dividend
    metric_key TEXT NOT NULL DEFAULT 'summary',
    value_num REAL,
    value_text TEXT,
    currency TEXT DEFAULT 'CNY',
    unit_scale TEXT DEFAULT 'yuan',           -- yuan | wan_yuan | ratio | per_share
    roe_avg REAL,
    net_profit REAL,
    np_margin REAL,
    gp_margin REAL,
    eps_ttm REAL,
    yoy_ni REAL,
    yoy_equity REAL,
    cash_div_ps REAL,
    forecast_type TEXT,
    forecast_chg_up REAL,
    forecast_chg_down REAL,
    raw_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, business_date, report_type, metric_key, available_at)
);
CREATE INDEX IF NOT EXISTS idx_fin_records_pit_sym_avail ON financial_records_pit(symbol, available_at);

CREATE TABLE IF NOT EXISTS holders_events_pit (
    symbol TEXT NOT NULL,
    business_date TEXT NOT NULL,              -- stat_date
    available_at TEXT NOT NULL,               -- disclosure date
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    record_type TEXT NOT NULL DEFAULT 'holder_count', -- holder_count | top10_float | top10_total | insider
    holder_name TEXT NOT NULL DEFAULT '__ALL__',
    holder_category TEXT,                     -- national_team | social_security | mutual_fund | northbound | retail
    holder_count REAL,
    holder_chg_pct REAL,
    avg_shares REAL,
    hold_shares REAL,
    hold_ratio_pct REAL,
    raw_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, business_date, record_type, holder_name)
);
CREATE INDEX IF NOT EXISTS idx_holders_pit_sym_avail ON holders_events_pit(symbol, available_at);

CREATE TABLE IF NOT EXISTS flow_margin_pit (
    symbol TEXT NOT NULL,
    business_date TEXT NOT NULL,              -- trade_date
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    record_type TEXT NOT NULL DEFAULT 'lhb',  -- lhb | margin | fund_flow | block_trade
    sub_key TEXT NOT NULL DEFAULT 'default',  -- LHB reason or flow bucket
    name TEXT,
    close REAL,
    pct_chg REAL,
    net_buy REAL,
    buy_amt REAL,
    sell_amt REAL,
    lhb_amt REAL,
    mkt_amt REAL,
    net_buy_ratio REAL,
    turnover_pct REAL,
    float_mktcap REAL,
    margin_balance REAL,
    short_balance REAL,
    reason TEXT,
    interpretation TEXT,
    raw_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, business_date, record_type, sub_key)
);
CREATE INDEX IF NOT EXISTS idx_flow_margin_type_date ON flow_margin_pit(record_type, business_date);
CREATE INDEX IF NOT EXISTS idx_flow_margin_sym_date ON flow_margin_pit(symbol, business_date);

CREATE TABLE IF NOT EXISTS consensus_pit (
    symbol TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    forecast_year INTEGER NOT NULL,
    metric_key TEXT NOT NULL,                 -- eps | revenue | net_profit | target_price
    institution TEXT NOT NULL DEFAULT '__CONSENSUS__',
    value_num REAL,
    rating TEXT,
    raw_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, business_date, forecast_year, metric_key, institution)
);
CREATE INDEX IF NOT EXISTS idx_consensus_sym_avail ON consensus_pit(symbol, available_at);

CREATE TABLE IF NOT EXISTS risk_metrics_daily (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'derived_reference',
    volatility_20d REAL,
    volatility_60d REAL,
    beta_60d REAL,
    max_dd_60d REAL,
    avg_amount_20d REAL,
    limit_status TEXT,                        -- up | down | none | suspended
    extra_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date)
);

CREATE TABLE IF NOT EXISTS fund_records_pit (
    symbol TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    record_type TEXT NOT NULL,                -- nav | shares | holdings | profile
    item_key TEXT NOT NULL DEFAULT 'default',
    unit_nav REAL,
    acc_nav REAL,
    shares REAL,
    payload_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, business_date, record_type, item_key)
);

CREATE TABLE IF NOT EXISTS industry_membership_pit (
    index_code TEXT NOT NULL,
    symbol TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    effective_to TEXT,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    taxonomy TEXT NOT NULL DEFAULT 'SW2021',
    industry_name TEXT,
    weight REAL,
    source TEXT NOT NULL,
    PRIMARY KEY (index_code, symbol, effective_from)
);
CREATE INDEX IF NOT EXISTS idx_ind_member_sym ON industry_membership_pit(symbol, effective_from);

CREATE TABLE IF NOT EXISTS bond_daily_raw (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    bond_type TEXT NOT NULL DEFAULT 'convertible', -- gov | convertible | credit
    open REAL,
    high REAL,
    low REAL,
    close REAL NOT NULL,
    clean_price REAL,
    dirty_price REAL,
    ytm REAL,
    volume REAL,
    amount REAL,
    conv_premium_pct REAL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    source TEXT NOT NULL,
    extra_json TEXT,
    PRIMARY KEY (symbol, trade_date)
);

CREATE TABLE IF NOT EXISTS doc_metadata_index (
    doc_id TEXT PRIMARY KEY,
    doc_type TEXT NOT NULL,                   -- announcement | report | transcript | news | wechat
    symbol TEXT,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'first_observed',
    title TEXT NOT NULL,
    publisher TEXT,
    url TEXT,
    content_hash TEXT,
    wiki_node_id TEXT,
    metadata_json TEXT,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doc_meta_sym_avail ON doc_metadata_index(symbol, available_at);

CREATE TABLE IF NOT EXISTS event_timeline_pit (
    event_id TEXT PRIMARY KEY,
    symbol TEXT,
    event_type TEXT NOT NULL,                 -- earnings | unlock | buyback | investigation | policy | mna
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    title TEXT NOT NULL,
    impact_direction TEXT,
    severity TEXT,
    metadata_json TEXT,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_event_timeline_sym_avail ON event_timeline_pit(symbol, available_at);

CREATE TABLE IF NOT EXISTS macro_series_pit (
    series_id TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    value REAL,
    frequency TEXT,                           -- daily | weekly | monthly | quarterly
    release_lag_days INTEGER,
    extra_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (series_id, business_date)
);
CREATE INDEX IF NOT EXISTS idx_macro_avail ON macro_series_pit(series_id, available_at);

CREATE TABLE IF NOT EXISTS derivatives_daily_raw (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    contract_type TEXT NOT NULL DEFAULT 'futures', -- futures | option
    open REAL,
    high REAL,
    low REAL,
    close REAL NOT NULL,
    settle REAL,
    volume REAL,
    open_interest REAL,
    amount REAL,
    pct_chg REAL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    source TEXT NOT NULL,
    extra_json TEXT,
    PRIMARY KEY (symbol, trade_date)
);

CREATE TABLE IF NOT EXISTS commodity_spot_fundamentals_pit (
    series_id TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'first_observed',
    commodity TEXT NOT NULL,
    metric_type TEXT NOT NULL,                -- spot_price | inventory | output | margin
    value REAL,
    unit TEXT,
    extra_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (series_id, business_date)
);

CREATE TABLE IF NOT EXISTS industry_alt_series_pit (
    series_id TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'first_observed',
    domain_tag TEXT NOT NULL,                 -- semicon | ai_capex | southbound | ipo_drain | shipping
    value REAL,
    unit TEXT,
    extra_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (series_id, business_date)
);

-- ===================== 6 EXTENDED DOMAIN TABLES =====================

CREATE TABLE IF NOT EXISTS economic_calendar_pit (
    event_id TEXT PRIMARY KEY,
    country TEXT NOT NULL,
    indicator TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    actual_val REAL,
    consensus_val REAL,
    previous_val REAL,
    importance TEXT,
    extra_json TEXT,
    source TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS macro_allocation_signals (
    trade_date TEXT PRIMARY KEY,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'derived_reference',
    regime_label TEXT,
    equity_weight REAL,
    bond_weight REAL,
    gold_weight REAL,
    cash_weight REAL,
    signals_json TEXT,
    source TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quant_factor_catalog (
    factor_id TEXT PRIMARY KEY,
    factor_name TEXT NOT NULL,
    category TEXT NOT NULL,
    formula_desc TEXT,
    oos_ic REAL,
    oos_rank_ic REAL,
    oos_icir REAL,
    quant_audit_status TEXT NOT NULL DEFAULT 'pending', -- passed | failed_replication | pending
    updated_at TEXT NOT NULL,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS quant_factor_values (
    factor_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'derived_reference',
    value REAL,
    zscore REAL,
    source TEXT NOT NULL,
    PRIMARY KEY (factor_id, symbol, business_date)
);
CREATE INDEX IF NOT EXISTS idx_quant_factor_date ON quant_factor_values(factor_id, business_date);

CREATE TABLE IF NOT EXISTS cne6_risk_daily (
    trade_date TEXT NOT NULL,
    factor_name TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'vendor_native',
    factor_return REAL,
    extra_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (trade_date, factor_name)
);

CREATE TABLE IF NOT EXISTS rotation_signals_daily (
    trade_date TEXT NOT NULL,
    target_code TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT 'sw1',  -- sw1 | style | etf
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'derived_reference',
    odds_score REAL,
    trend_score REAL,
    crowding_score REAL,
    composite_score REAL,
    extra_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (trade_date, target_code, target_type)
);

-- ===================== 6 GOVERNANCE TABLES + 1 DQ QUARANTINE =====================

CREATE TABLE IF NOT EXISTS data_catalog (
    table_name TEXT PRIMARY KEY,
    datahub_domain TEXT NOT NULL,
    layer TEXT NOT NULL,                      -- bronze | silver | gold | governance
    pit_required INTEGER NOT NULL DEFAULT 0,
    row_count INTEGER NOT NULL DEFAULT 0,
    min_date TEXT,
    max_date TEXT,
    description TEXT,
    schema_version TEXT NOT NULL DEFAULT 'v2.0',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_runs (
    run_id TEXT PRIMARY KEY,
    pipeline_name TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'incremental', -- incremental | backfill | migration
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,                     -- running | succeeded | partial | failed | quarantined
    rows_read INTEGER NOT NULL DEFAULT 0,
    rows_written INTEGER NOT NULL DEFAULT 0,
    rows_quarantined INTEGER NOT NULL DEFAULT 0,
    gaps_detected INTEGER NOT NULL DEFAULT 0,
    gaps_resolved INTEGER NOT NULL DEFAULT 0,
    detail_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_sync_runs_started ON sync_runs(started_at DESC, status);

CREATE TABLE IF NOT EXISTS sync_watermarks (
    dataset_key TEXT PRIMARY KEY,
    last_date TEXT,
    row_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS sync_checkpoints (
    checkpoint_key TEXT PRIMARY KEY,
    dataset_key TEXT NOT NULL,
    cursor_value TEXT,
    completed_items INTEGER NOT NULL DEFAULT 0,
    total_items INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running',
    updated_at TEXT NOT NULL,
    detail_json TEXT
);

CREATE TABLE IF NOT EXISTS sync_gaps (
    gap_id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_key TEXT NOT NULL,
    symbol TEXT NOT NULL,
    missing_date TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT 'missing_trading_day', -- missing_trading_day | dq_rejected | upstream_empty
    state TEXT NOT NULL DEFAULT 'open',                 -- open | resolved | suspended_verified | ignored
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    run_id TEXT,
    detail TEXT,
    UNIQUE (dataset_key, symbol, missing_date)
);
CREATE INDEX IF NOT EXISTS idx_sync_gaps_open ON sync_gaps(state, dataset_key, symbol);

CREATE TABLE IF NOT EXISTS raw_originals (
    raw_hash TEXT PRIMARY KEY,
    dataset_key TEXT NOT NULL,
    source TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'application/json',
    byte_size INTEGER NOT NULL,
    storage_relpath TEXT,
    ingested_at TEXT NOT NULL,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS dq_quarantine (
    quarantine_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    target_table TEXT NOT NULL,
    rule_id TEXT NOT NULL,                    -- DQ1_PRICE_VOLUME | DQ2_ADJ_JUMP | DQ3_LIMIT_BREACH | DQ4_FIN_SCALE_PIT | DQ5_MACRO_LAG | DQ6_PK_CALENDAR
    severity TEXT NOT NULL DEFAULT 'hard',    -- hard | warning
    symbol TEXT,
    business_date TEXT,
    reason TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    quarantined_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'quarantined' -- quarantined | reviewed_accepted | rejected
);
CREATE INDEX IF NOT EXISTS idx_dq_quarantine_rule ON dq_quarantine(rule_id, status, quarantined_at);

-- ===================== GOLD EMPIRICAL TABLES =====================

CREATE TABLE IF NOT EXISTS market_regime_daily (
    trade_date TEXT PRIMARY KEY,
    available_at TEXT NOT NULL,
    regime_label TEXT NOT NULL,
    trend_score REAL,
    breadth_up_ratio REAL,
    pct_above_ma20 REAL,
    pct_above_ma60 REAL,
    limit_up_count INTEGER,
    limit_down_count INTEGER,
    sentiment_phase TEXT,
    fan_rotation_speed REAL,
    bubble_temp_score REAL,
    erp_spread REAL,
    growth_vs_value_20d REAL,
    large_vs_small_20d REAL,
    details_json TEXT
);

CREATE TABLE IF NOT EXISTS waves_dual_level (
    wave_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    board_type TEXT NOT NULL,
    level TEXT NOT NULL,
    direction TEXT NOT NULL,
    t_start TEXT NOT NULL,
    t_end TEXT NOT NULL,
    trading_days INTEGER NOT NULL,
    start_price REAL NOT NULL,
    end_price REAL NOT NULL,
    ret_total REAL NOT NULL,
    ret_market_beta REAL,
    ret_industry_beta REAL,
    ret_alpha REAL,
    max_drawdown_in_wave REAL,
    regime_at_start TEXT,
    era_id TEXT,
    dominant_drivers_json TEXT,
    capital_type TEXT,
    is_signal_led INTEGER,
    pre_start_pit_json TEXT,
    mid_pit_json TEXT,
    turn_pit_json TEXT,
    confidence REAL
);
CREATE INDEX IF NOT EXISTS idx_waves_sym ON waves_dual_level(symbol, level, t_start);

CREATE TABLE IF NOT EXISTS pattern_events_pit (
    event_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    board_type TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pattern_id TEXT NOT NULL,
    category TEXT NOT NULL,
    direction TEXT NOT NULL,
    regime_at_signal TEXT,
    ret_5d REAL,
    ret_10d REAL,
    ret_20d REAL,
    ret_60d REAL,
    ret_120d REAL,
    max_up_60d REAL,
    max_dd_60d REAL,
    barrier_outcome TEXT,
    days_to_outcome INTEGER,
    chip_profit_frac REAL,
    chip_conc90 REAL,
    vol_ratio_20d REAL,
    pe_pct_rank REAL,
    details_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_pattern_id_date ON pattern_events_pit(pattern_id, trade_date);
CREATE INDEX IF NOT EXISTS idx_pattern_sym ON pattern_events_pit(symbol, trade_date);

CREATE TABLE IF NOT EXISTS pattern_probability_cards (
    pattern_id TEXT PRIMARY KEY,
    pattern_name TEXT NOT NULL,
    category TEXT NOT NULL,
    direction TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    stock_count INTEGER NOT NULL,
    era_span TEXT,
    win_rate_5d REAL,
    win_rate_20d REAL,
    win_rate_60d REAL,
    avg_ret_20d REAL,
    median_ret_20d REAL,
    avg_ret_60d REAL,
    median_ret_60d REAL,
    barrier_success_prob REAL,
    barrier_fail_prob REAL,
    barrier_dissipation_prob REAL,
    payoff_ratio REAL,
    expectancy REAL,
    oos_is_win_rate REAL,
    oos_out_win_rate REAL,
    oos_stability_pass INTEGER,
    regime_matrix_json TEXT,
    board_matrix_json TEXT,
    seven_dim_lift_json TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sector_divergence_events (
    event_id TEXT PRIMARY KEY,
    sector_code TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'derived_reference',
    leader_symbol TEXT,
    laggard_symbol TEXT,
    spread_20d REAL,
    details_json TEXT
);

CREATE TABLE IF NOT EXISTS veto_flags_daily (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'official_release',
    is_vetoed INTEGER NOT NULL DEFAULT 0,
    veto_reasons_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date)
);

CREATE TABLE IF NOT EXISTS framework_backtest_ledgers (
    ledger_id TEXT PRIMARY KEY,
    framework_id TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    oos_cagr REAL,
    oos_sharpe REAL,
    oos_max_dd REAL,
    quant_audit_pass INTEGER NOT NULL DEFAULT 0,
    details_json TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trade_decision_journal (
    entry_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    action TEXT NOT NULL,                     -- buy | sell | hold | skip
    trade_date TEXT NOT NULL,
    framework_id TEXT,
    stop_loss_price REAL,
    snapshot_7d_json TEXT,
    notes TEXT,
    created_at TEXT NOT NULL
);
"""

# Backward-compatible SQLite views exposing legacy V1 table names on top of V2 standard tables.
# Live `pit_research_bridge.py` & F9 `pit-insights` query these views seamlessly with zero downtime!
LEGACY_COMPAT_VIEWS_SQL = """
CREATE VIEW IF NOT EXISTS stock_universe AS
SELECT
    symbol, code, name, exchange, board_type,
    sector_sw1, tag, is_golden_50, as_of_date, source
FROM dim_assets
WHERE asset_type = 'stock';

CREATE VIEW IF NOT EXISTS stock_daily_bars AS
SELECT
    b.symbol,
    b.trade_date,
    b.available_at,
    b.open,
    b.high,
    b.low,
    b.close,
    b.preclose,
    b.volume,
    b.amount,
    b.turnover_rate_pct,
    b.pct_chg,
    b.pe_ttm,
    b.pb_mrq,
    b.ps_ttm,
    b.is_st,
    COALESCE(
        COALESCE(
            (SELECT a.cum_factor FROM adjustment_factors a
             WHERE a.symbol = b.symbol AND a.trade_date <= b.trade_date
             ORDER BY a.trade_date DESC LIMIT 1),
            (SELECT a_first.cum_factor FROM adjustment_factors a_first
             WHERE a_first.symbol = b.symbol
             ORDER BY a_first.trade_date ASC LIMIT 1)
        )
        / NULLIF(
            (SELECT a_latest.cum_factor FROM adjustment_factors a_latest
             WHERE a_latest.symbol = b.symbol
             ORDER BY a_latest.trade_date DESC LIMIT 1),
            0.0
        ),
        1.0
    ) AS adj_factor,
    b.close * COALESCE(
        COALESCE(
            (SELECT a.cum_factor FROM adjustment_factors a
             WHERE a.symbol = b.symbol AND a.trade_date <= b.trade_date
             ORDER BY a.trade_date DESC LIMIT 1),
            (SELECT a_first.cum_factor FROM adjustment_factors a_first
             WHERE a_first.symbol = b.symbol
             ORDER BY a_first.trade_date ASC LIMIT 1)
        )
        / NULLIF(
            (SELECT a_latest.cum_factor FROM adjustment_factors a_latest
             WHERE a_latest.symbol = b.symbol
             ORDER BY a_latest.trade_date DESC LIMIT 1),
            0.0
        ),
        1.0
    ) AS close_qfq,
    b.source
FROM bars_daily_raw b
WHERE +b.asset_type = 'stock';

CREATE VIEW IF NOT EXISTS index_daily_bars AS
SELECT
    b.symbol,
    COALESCE(d.name, b.symbol) AS name,
    b.asset_type AS kind,
    b.trade_date,
    b.available_at,
    b.open,
    b.high,
    b.low,
    b.close,
    b.volume,
    b.amount,
    b.pct_chg,
    b.source
FROM bars_daily_raw b
LEFT JOIN dim_assets d ON d.symbol = b.symbol
WHERE b.asset_type != 'stock'
UNION ALL
SELECT
    f.symbol,
    COALESCE(d.name, f.symbol) AS name,
    'futures' AS kind,
    f.trade_date,
    f.available_at,
    f.open,
    f.high,
    f.low,
    f.close,
    f.volume,
    f.amount,
    f.pct_chg,
    f.source
FROM derivatives_daily_raw f
LEFT JOIN dim_assets d ON d.symbol = f.symbol
WHERE f.contract_type = 'futures';

CREATE VIEW IF NOT EXISTS financials_pit AS
SELECT
    symbol,
    business_date AS stat_date,
    available_at,
    report_type,
    roe_avg,
    net_profit,
    np_margin,
    gp_margin,
    eps_ttm,
    yoy_ni,
    yoy_equity,
    cash_div_ps,
    forecast_type,
    forecast_chg_up,
    forecast_chg_down,
    raw_json,
    source
FROM financial_records_pit;

CREATE VIEW IF NOT EXISTS holder_count_pit AS
SELECT
    symbol,
    business_date AS stat_date,
    available_at,
    holder_count,
    holder_chg_pct,
    avg_shares,
    source
FROM holders_events_pit
WHERE record_type = 'holder_count';

CREATE VIEW IF NOT EXISTS dragon_tiger_pit AS
SELECT
    symbol,
    business_date AS trade_date,
    available_at,
    name,
    close,
    pct_chg,
    net_buy,
    buy_amt,
    sell_amt,
    lhb_amt,
    mkt_amt,
    net_buy_ratio,
    turnover_pct,
    float_mktcap,
    reason,
    interpretation,
    source
FROM flow_margin_pit
WHERE record_type = 'lhb';
"""

# Keep legacy RESEARCH_SCHEMA alias for backwards compatibility with any caller
RESEARCH_SCHEMA = UNIFIED_STANDARD_SCHEMA

KNOWLEDGE_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS wisdom_verification_cards (
    card_id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL, -- report | master | book | social | industry_cycle
    source_id TEXT NOT NULL,
    title TEXT NOT NULL,
    author_or_broker TEXT,
    published_at TEXT,
    sector_or_topic TEXT,
    logic_chain TEXT,
    chart_metrics_json TEXT,
    testable_rules_json TEXT,
    pit_test_result_json TEXT,
    framework_grade TEXT,
    conclusion_grade TEXT,     -- ✅ | ⚠️ | ❌ | 🔄 | ⏳
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wisdom_type ON wisdom_verification_cards(source_type, conclusion_grade);

CREATE TABLE IF NOT EXISTS quant_paper_catalog (
    paper_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    title_zh TEXT,
    authors TEXT,
    source_type TEXT,
    source_provider TEXT,
    source_url TEXT,
    publication_date TEXT,
    journal TEXT,
    primary_category TEXT,
    market TEXT,
    domain TEXT,
    methodology TEXT,
    citation_count INTEGER,
    concepts_json TEXT,
    raw_json TEXT,
    available_at TEXT NOT NULL,
    pit_basis TEXT NOT NULL DEFAULT 'first_observed',
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_quant_paper_domain ON quant_paper_catalog(domain, market, publication_date);
"""


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _table_exists_as_table(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = ?",
        (name,),
    ).fetchone()
    return row is not None and row[0] == "table"


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl_type: str) -> None:
    cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()}
    if col not in cols:
        conn.execute(f'ALTER TABLE "{table}" ADD COLUMN {col} {ddl_type}')


def seed_data_catalog(conn: sqlite3.Connection) -> None:
    """Ensure all standard/extended/governance/DQ tables are registered in data_catalog."""
    now = utc_now_iso()
    conn.executemany(
        """
        INSERT INTO data_catalog
        (table_name, datahub_domain, layer, pit_required, description, schema_version, updated_at)
        VALUES (?, ?, ?, ?, ?, 'v2.0', ?)
        ON CONFLICT(table_name) DO UPDATE SET
            datahub_domain = excluded.datahub_domain,
            layer = excluded.layer,
            pit_required = excluded.pit_required,
            description = excluded.description,
            schema_version = 'v2.0',
            updated_at = excluded.updated_at
        """,
        [(t, dom, layer, pit, desc, now) for t, dom, layer, pit, desc in DATA_CATALOG_SEED],
    )


LEGACY_COMPAT_VIEW_NAMES: tuple[str, ...] = (
    "stock_universe",
    "stock_daily_bars",
    "index_daily_bars",
    "financials_pit",
    "holder_count_pit",
    "dragon_tiger_pit",
)


def refresh_legacy_compat_views(conn: sqlite3.Connection) -> bool:
    """Recreate legacy compatibility views when none of the legacy names are physical tables."""
    if any(_table_exists_as_table(conn, name) for name in LEGACY_COMPAT_VIEW_NAMES):
        return False
    for name in LEGACY_COMPAT_VIEW_NAMES:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='view' AND name=?",
            (name,),
        ).fetchone()
        if row is not None:
            conn.execute(f'DROP VIEW IF EXISTS "{name}"')
    conn.executescript(LEGACY_COMPAT_VIEWS_SQL)
    return True


def ensure_databases(
    db_path: Path | None = None,
    knowledge_path: Path | None = None,
    *,
    create_legacy_views: bool = True,
) -> None:
    """Create/upgrade the unified Option-A database schema and seed governance catalog.

    When called with a custom ``db_path`` (for example, inside an isolated test
    or temporary directory) and ``knowledge_path=None``, derive a sibling
    ``knowledge.sqlite3`` beside ``db_path`` instead of writing to the default
    WorkDisk ``KNOWLEDGE_DB_PATH`` (which fails with PermissionError on Linux CI).
    Similarly, when called with only a custom ``knowledge_path``, do not touch
    the default ``DB_PATH``.
    """
    init_research = db_path is not None or knowledge_path is None
    init_knowledge = knowledge_path is not None or db_path is None

    resolved_db = Path(db_path) if db_path is not None else DB_PATH
    if knowledge_path is not None:
        resolved_knowledge = Path(knowledge_path)
    elif resolved_db == DB_PATH:
        resolved_knowledge = KNOWLEDGE_DB_PATH
    elif resolved_db.parent.name == "lake":
        resolved_knowledge = resolved_db.parent.parent / "knowledge" / "knowledge.sqlite3"
    else:
        resolved_knowledge = resolved_db.parent / "knowledge.sqlite3"
        init_knowledge = True

    if init_research:
        resolved_db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(resolved_db, timeout=60.0) as conn:
            conn.executescript(UNIFIED_STANDARD_SCHEMA)
            # Upgrade existing macro_series_pit if migrating in-place from V1
            if _table_exists_as_table(conn, "macro_series_pit"):
                _ensure_column(
                    conn,
                    "macro_series_pit",
                    "pit_basis",
                    "TEXT NOT NULL DEFAULT 'official_release'",
                )
                _ensure_column(conn, "macro_series_pit", "frequency", "TEXT")
                _ensure_column(conn, "macro_series_pit", "release_lag_days", "INTEGER")
            if create_legacy_views:
                # Refresh views only when legacy names are not physical tables
                refresh_legacy_compat_views(conn)
            seed_data_catalog(conn)
            conn.commit()
    if init_knowledge or (init_research and knowledge_path is None):
        resolved_knowledge.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(resolved_knowledge, timeout=60.0) as conn:
            conn.executescript(KNOWLEDGE_SCHEMA)
            conn.commit()


def _apply_sqlite_perf_pragmas(conn: sqlite3.Connection, *, readonly: bool) -> None:
    """Apply high-throughput SQLite PRAGMAs via shared L0 kernel `core.lake_common`."""
    apply_sqlite_perf_pragmas(conn, readonly=readonly)


@contextmanager
def connect_research(db_path: Path = DB_PATH, readonly: bool = False):
    if not readonly:
        if not db_path.exists():
            ensure_databases(db_path=db_path)
        conn = sqlite3.connect(db_path, timeout=60.0)
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
    _apply_sqlite_perf_pragmas(conn, readonly=readonly)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        if not readonly:
            conn.commit()
    finally:
        conn.close()


@contextmanager
def connect_knowledge(db_path: Path = KNOWLEDGE_DB_PATH, readonly: bool = False):
    if not readonly:
        if not db_path.exists():
            ensure_databases(knowledge_path=db_path)
        conn = sqlite3.connect(db_path, timeout=60.0)
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
    _apply_sqlite_perf_pragmas(conn, readonly=readonly)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        if not readonly:
            conn.commit()
    finally:
        conn.close()


def upsert_many(
    conn: sqlite3.Connection,
    table: str,
    columns: list[str],
    rows: Iterable[tuple[Any, ...]],
) -> int:
    row_list = list(rows)
    if not row_list:
        return 0
    placeholders = ",".join(["?"] * len(columns))
    col_sql = ",".join(columns)
    sql = f"INSERT OR REPLACE INTO {table} ({col_sql}) VALUES ({placeholders})"
    conn.executemany(sql, row_list)
    return len(row_list)


def update_watermark(
    conn: sqlite3.Connection,
    dataset_key: str,
    last_date: str | None,
    row_count: int,
    status: str = "ok",
    detail: str = "",
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO sync_watermarks
        (dataset_key, last_date, row_count, status, updated_at, detail)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (dataset_key, last_date, row_count, status, utc_now_iso(), detail),
    )


def register_raw_original(
    conn: sqlite3.Connection,
    *,
    dataset_key: str,
    source: str,
    payload_bytes: bytes,
    content_type: str = "application/json",
    storage_relpath: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Record an immutable content-addressed raw payload in `raw_originals`."""
    raw_hash = hashlib.sha256(payload_bytes).hexdigest()
    conn.execute(
        """
        INSERT OR IGNORE INTO raw_originals
        (raw_hash, dataset_key, source, content_type, byte_size, storage_relpath, ingested_at, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            raw_hash,
            dataset_key,
            source,
            content_type,
            len(payload_bytes),
            storage_relpath,
            utc_now_iso(),
            json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
        ),
    )
    return raw_hash


def record_sync_run(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    pipeline_name: str,
    mode: str = "incremental",
    status: str = "running",
    started_at: str | None = None,
    finished_at: str | None = None,
    rows_read: int = 0,
    rows_written: int = 0,
    rows_quarantined: int = 0,
    gaps_detected: int = 0,
    gaps_resolved: int = 0,
    detail: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO sync_runs
        (run_id, pipeline_name, mode, started_at, finished_at, status,
         rows_read, rows_written, rows_quarantined, gaps_detected, gaps_resolved, detail_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            pipeline_name,
            mode,
            started_at or utc_now_iso(),
            finished_at,
            status,
            int(rows_read),
            int(rows_written),
            int(rows_quarantined),
            int(gaps_detected),
            int(gaps_resolved),
            json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
        ),
    )


def upsert_checkpoint(
    conn: sqlite3.Connection,
    *,
    checkpoint_key: str,
    dataset_key: str,
    cursor_value: str | None,
    completed_items: int,
    total_items: int,
    status: str = "running",
    detail: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO sync_checkpoints
        (checkpoint_key, dataset_key, cursor_value, completed_items, total_items, status, updated_at, detail_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            checkpoint_key,
            dataset_key,
            cursor_value,
            int(completed_items),
            int(total_items),
            status,
            utc_now_iso(),
            json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
        ),
    )


def record_sync_gap(
    conn: sqlite3.Connection,
    *,
    dataset_key: str,
    symbol: str,
    missing_date: str,
    reason: str = "missing_trading_day",
    run_id: str | None = None,
    detail: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO sync_gaps
        (dataset_key, symbol, missing_date, reason, state, detected_at, run_id, detail)
        VALUES (?, ?, ?, ?, 'open', ?, ?, ?)
        ON CONFLICT(dataset_key, symbol, missing_date) DO UPDATE SET
            reason = excluded.reason,
            state = 'open',
            detected_at = excluded.detected_at,
            run_id = excluded.run_id,
            detail = excluded.detail
        """,
        (dataset_key, symbol, missing_date, reason, utc_now_iso(), run_id, detail),
    )


def resolve_sync_gap(
    conn: sqlite3.Connection,
    *,
    dataset_key: str,
    symbol: str,
    missing_date: str,
    state: str = "resolved",
    detail: str | None = None,
) -> int:
    cur = conn.execute(
        """
        UPDATE sync_gaps
        SET state = ?, resolved_at = ?, detail = COALESCE(?, detail)
        WHERE dataset_key = ? AND symbol = ? AND missing_date = ? AND state = 'open'
        """,
        (state, utc_now_iso(), detail, dataset_key, symbol, missing_date),
    )
    return int(cur.rowcount)


# ---------------------------------------------------------------------------
# Dynamic Forward (QFQ) / Backward (HFQ) Adjustment Engine
# ---------------------------------------------------------------------------


def apply_dynamic_adjustment(
    bars_df: pd.DataFrame,
    factors_df: pd.DataFrame | None,
    *,
    adjust: str = "qfq",
    as_of: str | None = None,
) -> pd.DataFrame:
    """Compute dynamic QFQ or HFQ OHLC from raw unadjusted bars + standalone `adjustment_factors`.

    Mathematical contract:
    - `bars_daily_raw` stores raw unadjusted OHLCV only.
    - `adjustment_factors` stores piecewise-constant step factors `(trade_date, adj_factor, cum_factor)`.
    - For any date `t`, lookup the latest factor row with `factor.trade_date <= t` (step function).
    - Dynamic QFQ anchored at `as_of` (default: latest bar date in `bars_df`):
        ratio(t) = cum_factor(t) / cum_factor(anchor_date)
      Note: if `factor_contract == 'baostock_fore_v1'` and `as_of is None`, and the latest `adj_factor`
      differs from 1.0 (e.g., suspended stock whose last bar precedes a later corporate action),
      `adj_factor(t)` preserves exact `< 1e-12` parity with `close_qfq`.
    - Dynamic HFQ (anchored at listing / earliest factor = 1.0):
        ratio(t) = cum_factor(t)
    - Volume and amount are NEVER price-adjusted (remain raw shares / CNY).
    """
    adj_mode = str(adjust or "none").strip().lower()
    if adj_mode not in {"none", "qfq", "hfq"}:
        raise ValueError(f"unsupported_adjustment:{adjust}")
    out = bars_df.copy()
    if out.empty:
        out["adj_factor"] = pd.Series(dtype=float)
        out["close_qfq"] = pd.Series(dtype=float)
        return out

    out = out.sort_values("trade_date").reset_index(drop=True)
    dates = out["trade_date"].astype(str).to_numpy()

    if factors_df is None or factors_df.empty:
        step_adj = np.ones(len(out), dtype=np.float64)
        step_cum = np.ones(len(out), dtype=np.float64)
        has_non_unit_tail = False
    else:
        fdf = factors_df.sort_values("trade_date").reset_index(drop=True)
        f_dates = fdf["trade_date"].astype(str).to_numpy()
        f_adj = pd.to_numeric(fdf["adj_factor"], errors="coerce").to_numpy(dtype=np.float64)
        if "cum_factor" in fdf.columns and fdf["cum_factor"].notna().all():
            f_cum = pd.to_numeric(fdf["cum_factor"], errors="coerce").to_numpy(dtype=np.float64)
        else:
            f0 = f_adj[0] if len(f_adj) > 0 and f_adj[0] > 0 else 1.0
            f_cum = f_adj / f0
        idx = np.searchsorted(f_dates, dates, side="right") - 1
        idx = np.clip(idx, 0, len(f_dates) - 1)
        step_adj = f_adj[idx]
        step_cum = f_cum[idx]
        # If anchor is explicitly None and the latest bar's stored fore factor is != 1.0
        # (historical BaoStock foreAdjustFactor where last bar < latest corporate action),
        # `step_adj` is already anchored to the vendor's latest corporate action date.
        has_non_unit_tail = bool(len(step_adj) > 0 and abs(float(step_adj[-1]) - 1.0) > 1e-9)

    if as_of is not None:
        anchor_candidates = np.flatnonzero(dates <= str(as_of))
        if len(anchor_candidates) == 0:
            raise ValueError(f"no_bars_on_or_before_as_of:{as_of}")
        anchor_idx = int(anchor_candidates[-1])
        qfq_mult = step_cum / step_cum[anchor_idx]
    elif has_non_unit_tail:
        qfq_mult = step_adj
    else:
        qfq_mult = step_cum / step_cum[-1]

    out["adj_factor"] = qfq_mult
    out["close_qfq"] = (
        pd.to_numeric(out["close"], errors="coerce").to_numpy(dtype=np.float64) * qfq_mult
    )

    if adj_mode == "none":
        return out

    mult = qfq_mult if adj_mode == "qfq" else step_cum
    for col in ("open", "high", "low", "close", "preclose"):
        if col in out.columns:
            vals = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=np.float64)
            out[col] = vals * mult
    return out


# ---------------------------------------------------------------------------
# Unified PIT Readers (works identically on V2 standard tables or V1 legacy)
# ---------------------------------------------------------------------------


def read_stock_bars(
    symbol: str,
    db_path: Path = DB_PATH,
    as_of: str | None = None,
    *,
    adjust: str = "none",
) -> pd.DataFrame:
    """Strictly PIT-filtered stock daily bars with dynamic `adj_factor` and `close_qfq`.

    Reads `bars_daily_raw` + `adjustment_factors` when available, falling back cleanly
    to legacy `stock_daily_bars` for older databases.
    """
    sym = normalize_canonical_symbol(symbol)
    with connect_research(db_path=db_path, readonly=True) as conn:
        use_v2 = _table_exists_as_table(conn, "bars_daily_raw")
        if use_v2:
            if as_of:
                bars = pd.read_sql_query(
                    """
                    SELECT symbol, trade_date, available_at, open, high, low, close, preclose,
                           volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                           is_st, source
                    FROM bars_daily_raw
                    WHERE symbol = ? AND +asset_type = 'stock' AND available_at <= ?
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym, as_of),
                )
                factors = pd.read_sql_query(
                    """
                    SELECT trade_date, adj_factor, cum_factor, ex_div_date, factor_contract
                    FROM adjustment_factors
                    WHERE symbol = ? AND available_at <= ?
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym, as_of),
                )
            else:
                bars = pd.read_sql_query(
                    """
                    SELECT symbol, trade_date, available_at, open, high, low, close, preclose,
                           volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                           is_st, source
                    FROM bars_daily_raw
                    WHERE symbol = ? AND +asset_type = 'stock'
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym,),
                )
                factors = pd.read_sql_query(
                    """
                    SELECT trade_date, adj_factor, cum_factor, ex_div_date, factor_contract
                    FROM adjustment_factors
                    WHERE symbol = ?
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym,),
                )
            if not bars.empty:
                return apply_dynamic_adjustment(bars, factors, adjust=adjust, as_of=as_of)

        # Fallback to legacy table/view if V2 table is empty or absent
        if as_of:
            df = pd.read_sql_query(
                """
                SELECT * FROM stock_daily_bars
                WHERE symbol = ? AND available_at <= ?
                ORDER BY trade_date ASC
                """,
                conn,
                params=(sym, as_of),
            )
        else:
            df = pd.read_sql_query(
                "SELECT * FROM stock_daily_bars WHERE symbol = ? ORDER BY trade_date ASC",
                conn,
                params=(sym,),
            )
    return df


def read_index_bars(
    symbol: str,
    db_path: Path = DB_PATH,
    as_of: str | None = None,
) -> pd.DataFrame:
    with connect_research(db_path=db_path, readonly=True) as conn:
        if as_of:
            df = pd.read_sql_query(
                """
                SELECT * FROM index_daily_bars
                WHERE symbol = ? AND available_at <= ?
                ORDER BY trade_date ASC
                """,
                conn,
                params=(symbol, as_of),
            )
        else:
            df = pd.read_sql_query(
                "SELECT * FROM index_daily_bars WHERE symbol = ? ORDER BY trade_date ASC",
                conn,
                params=(symbol,),
            )
    return df


def read_trading_calendar(
    db_path: Path = DB_PATH,
    *,
    market: str = "CN",
    start_date: str | None = None,
    end_date: str | None = None,
    trading_only: bool = True,
) -> list[str]:
    """Read trading dates from `trading_calendar`."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        clauses = ["market = ?"]
        params: list[Any] = [market]
        if trading_only:
            clauses.append("is_trading_day = 1")
        if start_date:
            clauses.append("trade_date >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("trade_date <= ?")
            params.append(end_date)
        rows = conn.execute(
            f"SELECT trade_date FROM trading_calendar WHERE {' AND '.join(clauses)} ORDER BY trade_date ASC",
            params,
        ).fetchall()
    return [str(r[0]) for r in rows]


# ---------------------------------------------------------------------------
# Atomic Staging-Verify-Swap Publisher with Rollback Snapshot Retention
# ---------------------------------------------------------------------------


def atomic_swap_database(
    staging_db: Path,
    live_db: Path,
    *,
    backup_dir: Path | None = None,
    keep_backups: int = 1,
    verify_fn: Any | None = None,
) -> dict[str, Any]:
    """Atomically swap a verified staging SQLite DB onto `live_db`, keeping a rollback snapshot.

    Steps:
    1. Checkpoint staging DB WAL so it is a self-contained single file.
    2. Run `PRAGMA quick_check` + optional caller `verify_fn(staging_db)`.
    3. Copy existing `live_db` (if present) into a timestamped rollback snapshot before swapping.
    4. Remove stale `-wal`/`-shm` sidecars of `live_db` after swap via atomic `os.replace`.
    """
    if not staging_db.is_file():
        raise FileNotFoundError(f"staging_db_missing:{staging_db}")

    # 1. Consolidate staging WAL into main file and run integrity check
    with sqlite3.connect(staging_db, timeout=60.0) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        chk = conn.execute("PRAGMA quick_check").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            raise RuntimeError(f"staging_db_integrity_failed:{chk}")

    if verify_fn is not None:
        verify_fn(staging_db)

    # 2. Preserve rollback snapshot of current live DB (if exists)
    backup_path: Path | None = None
    if live_db.is_file():
        bdir = backup_dir or (live_db.parent / "snapshots")
        bdir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_path = bdir / f"{live_db.stem}.pre_swap_{ts}{live_db.suffix}"
        # Use SQLite online backup API so live readers are never disrupted
        with (
            sqlite3.connect(f"file:{live_db}?mode=ro", uri=True, timeout=60.0) as src_conn,
            sqlite3.connect(backup_path, timeout=60.0) as dst_conn,
        ):
            src_conn.backup(dst_conn)
        # Prune older backups beyond keep_backups
        existing = sorted(bdir.glob(f"{live_db.stem}.pre_swap_*{live_db.suffix}"))
        for old in existing[: max(0, len(existing) - max(1, keep_backups))]:
            try:
                old.unlink()
            except OSError as exc:
                log.debug("lake_backup_prune_failed path=%s error=%s", old, exc)

    # 3. Clean staging sidecars before atomic rename
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{staging_db}{suffix}")
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError as exc:
                log.debug("lake_staging_sidecar_cleanup_failed path=%s error=%s", sidecar, exc)

    # 4. Atomic replace on same APFS filesystem
    os.replace(staging_db, live_db)
    for suffix in ("-wal", "-shm"):
        live_sidecar = Path(f"{live_db}{suffix}")
        if live_sidecar.exists():
            try:
                live_sidecar.unlink()
            except OSError as exc:
                log.debug("lake_live_sidecar_cleanup_failed path=%s error=%s", live_sidecar, exc)

    # Re-enable WAL mode cleanly on the live DB
    with sqlite3.connect(live_db, timeout=60.0) as conn:
        conn.execute("PRAGMA journal_mode=WAL")

    return {
        "swapped": True,
        "live_db": str(live_db),
        "rollback_snapshot": str(backup_path) if backup_path else None,
        "live_size_bytes": live_db.stat().st_size,
    }


def _column_is_leading_indexed(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """Return True if `table` has an index whose leading column (seqno=0) is `column`."""
    idx_rows = conn.execute(f'PRAGMA index_list("{table}")').fetchall()
    for idx_row in idx_rows:
        idx_name = str(idx_row[1])
        info_rows = conn.execute(f'PRAGMA index_info("{idx_name}")').fetchall()
        if info_rows and str(info_rows[0][2]) == column:
            return True
    return False


def _query_table_date_bounds(
    conn: sqlite3.Connection,
    table: str,
    date_col: str,
) -> tuple[str | None, str | None]:
    """Query MIN and MAX separately so SQLite can satisfy both via O(log N) B-tree endpoints."""
    min_row = conn.execute(f'SELECT MIN("{date_col}") FROM "{table}"').fetchone()
    max_row = conn.execute(f'SELECT MAX("{date_col}") FROM "{table}"').fetchone()
    min_d = str(min_row[0]) if min_row and min_row[0] is not None else None
    max_d = str(max_row[0]) if max_row and max_row[0] is not None else None
    return min_d, max_d


def refresh_data_catalog_stats(
    conn: sqlite3.Connection,
    tables: Sequence[str] | None = None,
    incremental_counts: dict[str, int] | None = None,
    *,
    incremental_max_dates: dict[str, str | None] | None = None,
    incremental_min_dates: dict[str, str | None] | None = None,
) -> dict[str, int]:
    """Update row_count / min_date / max_date in `data_catalog` for standard tables.

    When `incremental_counts` is provided for a table (e.g. `{"bars_daily_raw": 5200}`),
    updates `row_count` incrementally (`existing + delta`) and refreshes date bounds
    without running a full-table `COUNT(*)` scan over 66M-row tables.
    """
    seed_data_catalog(conn)
    inc_counts = {str(k): int(v) for k, v in (incremental_counts or {}).items()}
    inc_max = dict(incremental_max_dates or {})
    inc_min = dict(incremental_min_dates or {})

    if tables is not None:
        target_tables: list[str] = list(dict.fromkeys([str(t) for t in tables]))
        for tbl in inc_counts:
            if tbl not in target_tables:
                target_tables.append(tbl)
    elif inc_counts:
        target_tables = list(inc_counts.keys())
    else:
        target_tables = [t for t, *_ in DATA_CATALOG_SEED]

    counts: dict[str, int] = {}
    now = utc_now_iso()
    for tbl in target_tables:
        if not _table_exists_as_table(conn, tbl):
            continue
        cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
        date_col = (
            "trade_date"
            if "trade_date" in cols
            else ("business_date" if "business_date" in cols else None)
        )

        if tbl in inc_counts:
            existing_row = conn.execute(
                "SELECT row_count, min_date, max_date FROM data_catalog WHERE table_name = ?",
                (tbl,),
            ).fetchone()
            prev_cnt = int(existing_row[0] or 0) if existing_row else 0
            min_d = str(existing_row[1]) if existing_row and existing_row[1] is not None else None
            max_d = str(existing_row[2]) if existing_row and existing_row[2] is not None else None
            cnt = max(0, prev_cnt + inc_counts[tbl])
            cand_min = inc_min.get(tbl)
            cand_max = inc_max.get(tbl)
            if cand_min is not None and (min_d is None or str(cand_min) < min_d):
                min_d = str(cand_min)
            if cand_max is not None and (max_d is None or str(cand_max) > max_d):
                max_d = str(cand_max)
            # Only probe SQLite date bounds in incremental mode when O(log N) leading-indexed
            if (
                date_col
                and cnt > 0
                and (min_d is None or max_d is None)
                and _column_is_leading_indexed(conn, tbl, date_col)
            ):
                idx_min, idx_max = _query_table_date_bounds(conn, tbl, date_col)
                if min_d is None:
                    min_d = idx_min
                if max_d is None:
                    max_d = idx_max
        else:
            cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
            min_d = max_d = None
            if date_col and cnt > 0:
                min_d, max_d = _query_table_date_bounds(conn, tbl, date_col)

        conn.execute(
            """
            UPDATE data_catalog
            SET row_count = ?, min_date = ?, max_date = ?, updated_at = ?
            WHERE table_name = ?
            """,
            (cnt, min_d, max_d, now, tbl),
        )
        counts[tbl] = cnt
    return counts


class LakeIngestRun:
    """Reusable context manager unifying write-lock, `sync_runs` audit, watermarks & catalog stats.

    Modes:
    - `hold_lock=True` (default): holds `lake_write_lock` and keeps `self.conn` open for the
      entire context block; suited for focused single-writer ingest tasks.
    - `hold_lock=False`: acquires `lake_write_lock` briefly on `__enter__` (insert `running`
      audit row), per `write_transaction()`, and on `__exit__` (flush queued watermarks,
      incremental `refresh_data_catalog_stats`, finalize `sync_runs`); suited for pipelines
      that perform parallel upstream network fetches before short SQLite write bursts.
    """

    def __init__(
        self,
        pipeline_name: str,
        *,
        mode: str = "incremental",
        db_path: Path = DB_PATH,
        lake_root: Path = LAKE_ROOT,
        run_id: str | None = None,
        hold_lock: bool = True,
        lock_timeout_seconds: float = 60.0,
        refresh_catalog: bool = True,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.pipeline_name = str(pipeline_name)
        self.mode = str(mode)
        self.db_path = Path(db_path)
        self.lake_root = Path(lake_root)
        self.run_id = run_id or f"{self.pipeline_name}:{uuid.uuid4().hex[:12]}"
        self.hold_lock = bool(hold_lock)
        self.lock_timeout_seconds = float(lock_timeout_seconds)
        self.refresh_catalog = bool(refresh_catalog)
        self.started_at: str = utc_now_iso()
        self.finished_at: str | None = None
        self.status: str = "running"
        self.rows_read: int = 0
        self.rows_written: int = 0
        self.rows_quarantined: int = 0
        self.gaps_detected: int = 0
        self.gaps_resolved: int = 0
        self.detail: dict[str, Any] = dict(detail or {})
        self.conn: sqlite3.Connection | None = None

        self._state_lock = threading.Lock()
        self._status_override: str | None = None
        self._table_deltas: dict[str, int] = {}
        self._table_min_dates: dict[str, str | None] = {}
        self._table_max_dates: dict[str, str | None] = {}
        self._pending_watermarks: dict[str, tuple[str | None, int, str, str]] = {}
        self._lock_cm: Any | None = None
        self._conn_cm: Any | None = None

    def add_rows(
        self,
        table: str | None = None,
        *,
        written: int = 0,
        read: int = 0,
        quarantined: int = 0,
        min_date: str | None = None,
        max_date: str | None = None,
    ) -> None:
        """Record row counters and optional per-table incremental catalog deltas."""
        w = int(written)
        r = int(read)
        q = int(quarantined)
        with self._state_lock:
            self.rows_written += w
            self.rows_read += r
            self.rows_quarantined += q
            if table:
                tbl = str(table)
                self._table_deltas[tbl] = self._table_deltas.get(tbl, 0) + w
                if min_date:
                    prev_min = self._table_min_dates.get(tbl)
                    if prev_min is None or str(min_date) < prev_min:
                        self._table_min_dates[tbl] = str(min_date)
                if max_date:
                    prev_max = self._table_max_dates.get(tbl)
                    if prev_max is None or str(max_date) > prev_max:
                        self._table_max_dates[tbl] = str(max_date)

    def record_gaps(self, *, detected: int = 0, resolved: int = 0) -> None:
        with self._state_lock:
            self.gaps_detected += int(detected)
            self.gaps_resolved += int(resolved)

    def set_watermark(
        self,
        dataset_key: str,
        last_date: str | None,
        row_count: int,
        status: str = "ok",
        detail: str = "",
    ) -> None:
        """Queue a watermark update to be persisted atomically on run completion."""
        with self._state_lock:
            self._pending_watermarks[str(dataset_key)] = (
                last_date,
                int(row_count),
                str(status),
                str(detail),
            )

    def set_status(self, status: str) -> None:
        with self._state_lock:
            self._status_override = str(status)

    def set_detail(self, key: str, value: Any) -> None:
        with self._state_lock:
            self.detail[str(key)] = value

    @contextmanager
    def write_transaction(self):
        """Yield a single-writer SQLite connection, acquiring lock only when `hold_lock=False`."""
        if self.conn is not None:
            yield self.conn
            return
        with (
            lake_write_lock(self.lake_root, timeout_seconds=self.lock_timeout_seconds),
            connect_research(db_path=self.db_path, readonly=False) as conn,
        ):
            yield conn

    def upsert_many(
        self,
        table: str,
        columns: list[str],
        rows: Iterable[tuple[Any, ...]],
        *,
        min_date: str | None = None,
        max_date: str | None = None,
    ) -> int:
        """Upsert rows inside the run's write transaction and track incremental counters."""
        row_list = list(rows)
        if not row_list:
            return 0
        with self.write_transaction() as conn:
            written = upsert_many(conn, table, columns, row_list)
        self.add_rows(
            table=table,
            written=written,
            read=len(row_list),
            min_date=min_date,
            max_date=max_date,
        )
        return written

    def summary(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "run_id": self.run_id,
                "pipeline_name": self.pipeline_name,
                "mode": self.mode,
                "status": self.status,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "rows_read": self.rows_read,
                "rows_written": self.rows_written,
                "rows_quarantined": self.rows_quarantined,
                "gaps_detected": self.gaps_detected,
                "gaps_resolved": self.gaps_resolved,
                "tables_updated": sorted(self._table_deltas.keys()),
            }

    def _flush_on_conn(self, conn: sqlite3.Connection, *, failed: bool) -> None:
        with self._state_lock:
            watermarks = dict(self._pending_watermarks)
            deltas = dict(self._table_deltas)
            min_dates = dict(self._table_min_dates)
            max_dates = dict(self._table_max_dates)
            detail_snapshot = dict(self.detail)
            status_override = self._status_override
            rows_read = self.rows_read
            rows_written = self.rows_written
            rows_quarantined = self.rows_quarantined
            gaps_detected = self.gaps_detected
            gaps_resolved = self.gaps_resolved

        if not failed:
            for ds_key, (last_date, row_count, wm_status, wm_detail) in watermarks.items():
                update_watermark(conn, ds_key, last_date, row_count, wm_status, wm_detail)
            if self.refresh_catalog and deltas:
                refresh_data_catalog_stats(
                    conn,
                    tables=list(deltas.keys()),
                    incremental_counts=deltas,
                    incremental_min_dates=min_dates,
                    incremental_max_dates=max_dates,
                )

        self.finished_at = utc_now_iso()
        if failed:
            self.status = "failed"
        else:
            self.status = status_override or "succeeded"

        record_sync_run(
            conn,
            run_id=self.run_id,
            pipeline_name=self.pipeline_name,
            mode=self.mode,
            status=self.status,
            started_at=self.started_at,
            finished_at=self.finished_at,
            rows_read=rows_read,
            rows_written=rows_written,
            rows_quarantined=rows_quarantined,
            gaps_detected=gaps_detected,
            gaps_resolved=gaps_resolved,
            detail=detail_snapshot,
        )

    def __enter__(self) -> Self:
        self.started_at = utc_now_iso()
        self.status = "running"
        log.info(
            "lake_ingest_run_start run_id=%s pipeline=%s mode=%s hold_lock=%s",
            self.run_id,
            self.pipeline_name,
            self.mode,
            self.hold_lock,
        )
        if self.hold_lock:
            self._lock_cm = lake_write_lock(
                self.lake_root, timeout_seconds=self.lock_timeout_seconds
            )
            self._lock_cm.__enter__()
            try:
                self._conn_cm = connect_research(db_path=self.db_path, readonly=False)
                self.conn = self._conn_cm.__enter__()
                record_sync_run(
                    self.conn,
                    run_id=self.run_id,
                    pipeline_name=self.pipeline_name,
                    mode=self.mode,
                    status="running",
                    started_at=self.started_at,
                    detail=self.detail,
                )
                self.conn.commit()
            except BaseException:
                if self._conn_cm is not None:
                    self._conn_cm.__exit__(None, None, None)
                    self._conn_cm = None
                    self.conn = None
                self._lock_cm.__exit__(None, None, None)
                self._lock_cm = None
                raise
        else:
            with self.write_transaction() as conn:
                record_sync_run(
                    conn,
                    run_id=self.run_id,
                    pipeline_name=self.pipeline_name,
                    mode=self.mode,
                    status="running",
                    started_at=self.started_at,
                    detail=self.detail,
                )
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: types.TracebackType | None,
    ) -> bool:
        failed = exc_type is not None
        if failed:
            self.set_detail("error_type", exc_type.__name__)
            self.set_detail("error", str(exc_val))

        if self.hold_lock:
            try:
                if self.conn is not None:
                    if failed:
                        try:
                            self.conn.rollback()
                        except sqlite3.Error as rb_exc:
                            log.warning(
                                "lake_ingest_run_rollback_failed run_id=%s error=%s",
                                self.run_id,
                                rb_exc,
                            )
                    self._flush_on_conn(self.conn, failed=failed)
                    self.conn.commit()
            except (sqlite3.Error, OSError, ValueError) as flush_exc:
                log.error(
                    "lake_ingest_run_finalize_failed run_id=%s pipeline=%s error=%s",
                    self.run_id,
                    self.pipeline_name,
                    flush_exc,
                )
                if not failed:
                    raise
            finally:
                if self._conn_cm is not None:
                    self._conn_cm.__exit__(None, None, None)
                    self._conn_cm = None
                    self.conn = None
                if self._lock_cm is not None:
                    self._lock_cm.__exit__(None, None, None)
                    self._lock_cm = None
        else:
            try:
                with self.write_transaction() as conn:
                    self._flush_on_conn(conn, failed=failed)
            except (sqlite3.Error, OSError, ValueError, TimeoutError) as flush_exc:
                log.error(
                    "lake_ingest_run_finalize_failed run_id=%s pipeline=%s error=%s",
                    self.run_id,
                    self.pipeline_name,
                    flush_exc,
                )
                if not failed:
                    raise

        log.info(
            "lake_ingest_run_finish run_id=%s pipeline=%s status=%s rows_written=%d tables=%d",
            self.run_id,
            self.pipeline_name,
            self.status,
            self.rows_written,
            len(self._table_deltas),
        )
        return False


def _is_finite_number(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False
