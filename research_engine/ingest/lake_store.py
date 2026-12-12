"""PIT-enforced local research warehouse (SQLite WAL + indexed tables; DuckDB/Parquet-ready)."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH, LAKE_ROOT

log = logging.getLogger(__name__)

RESEARCH_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA temp_store=MEMORY;

CREATE TABLE IF NOT EXISTS stock_universe (
    symbol TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    exchange TEXT NOT NULL,
    board_type TEXT NOT NULL,
    sector_sw1 TEXT,
    tag TEXT,
    is_golden_50 INTEGER NOT NULL DEFAULT 0,
    as_of_date TEXT NOT NULL,
    source TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock_daily_bars (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    preclose REAL,
    volume REAL,
    amount REAL,
    turnover_rate_pct REAL,
    pct_chg REAL,
    pe_ttm REAL,
    pb_mrq REAL,
    ps_ttm REAL,
    is_st INTEGER NOT NULL DEFAULT 0,
    adj_factor REAL NOT NULL DEFAULT 1.0,
    close_qfq REAL,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_stock_bars_date ON stock_daily_bars(trade_date);

CREATE TABLE IF NOT EXISTS index_daily_bars (
    symbol TEXT NOT NULL,
    name TEXT,
    kind TEXT NOT NULL, -- benchmark | sw1 | etf | global_index | futures
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    amount REAL,
    pct_chg REAL,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_index_bars_kind_date ON index_daily_bars(kind, trade_date);

CREATE TABLE IF NOT EXISTS macro_series_pit (
    series_id TEXT NOT NULL,
    business_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    value REAL,
    extra_json TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (series_id, business_date)
);
CREATE INDEX IF NOT EXISTS idx_macro_avail ON macro_series_pit(series_id, available_at);

CREATE TABLE IF NOT EXISTS financials_pit (
    symbol TEXT NOT NULL,
    stat_date TEXT NOT NULL,
    available_at TEXT NOT NULL, -- strictly real pubDate!
    report_type TEXT NOT NULL,  -- profit | growth | balance | cash_flow | forecast | dividend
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
    PRIMARY KEY (symbol, stat_date, report_type, available_at)
);
CREATE INDEX IF NOT EXISTS idx_fin_pit_sym_avail ON financials_pit(symbol, available_at);

CREATE TABLE IF NOT EXISTS holder_count_pit (
    symbol TEXT NOT NULL,
    stat_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
    holder_count REAL,
    holder_chg_pct REAL,
    avg_shares REAL,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, stat_date)
);

CREATE TABLE IF NOT EXISTS dragon_tiger_pit (
    symbol TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    available_at TEXT NOT NULL,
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
    reason TEXT,
    interpretation TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (symbol, trade_date, reason)
);
CREATE INDEX IF NOT EXISTS idx_lhb_date ON dragon_tiger_pit(trade_date);

CREATE TABLE IF NOT EXISTS market_regime_daily (
    trade_date TEXT PRIMARY KEY,
    available_at TEXT NOT NULL,
    regime_label TEXT NOT NULL,       -- bull | range | bear
    trend_score REAL,
    breadth_up_ratio REAL,
    pct_above_ma20 REAL,
    pct_above_ma60 REAL,
    limit_up_count INTEGER,
    limit_down_count INTEGER,
    sentiment_phase TEXT,             -- ice | start | ferment | climax | ebb
    fan_rotation_speed REAL,          -- 0..100 电风扇轮动速度指数
    bubble_temp_score REAL,           -- 0..100 泡沫温度计
    erp_spread REAL,                  -- 股债性价比
    growth_vs_value_20d REAL,         -- 成长-价值20日超额跷跷板
    large_vs_small_20d REAL,          -- 大盘-小盘20日超额跷跷板
    details_json TEXT
);

CREATE TABLE IF NOT EXISTS waves_dual_level (
    wave_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    board_type TEXT NOT NULL,
    level TEXT NOT NULL,              -- trend | short
    direction TEXT NOT NULL,          -- up | down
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
    direction TEXT NOT NULL,          -- bullish | bearish | warning
    regime_at_signal TEXT,
    ret_5d REAL,
    ret_10d REAL,
    ret_20d REAL,
    ret_60d REAL,
    ret_120d REAL,
    max_up_60d REAL,
    max_dd_60d REAL,
    barrier_outcome TEXT,             -- success | fail | dissipation | open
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

CREATE TABLE IF NOT EXISTS sync_watermarks (
    dataset_key TEXT PRIMARY KEY,
    last_date TEXT,
    row_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    detail TEXT
);
"""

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
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_databases(db_path: Path = DB_PATH, knowledge_path: Path = KNOWLEDGE_DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    knowledge_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(RESEARCH_SCHEMA)
    with sqlite3.connect(knowledge_path) as conn:
        conn.executescript(KNOWLEDGE_SCHEMA)


@contextmanager
def connect_research(db_path: Path = DB_PATH, readonly: bool = False):
    if not readonly:
        if not db_path.exists():
            ensure_databases(db_path=db_path)
        conn = sqlite3.connect(db_path, timeout=60.0)
        conn.execute("PRAGMA busy_timeout=60000")
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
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
        conn.execute("PRAGMA busy_timeout=60000")
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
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


def read_stock_bars(
    symbol: str,
    db_path: Path = DB_PATH,
    as_of: str | None = None,
) -> pd.DataFrame:
    """Strictly PIT-filtered stock daily bars (only available_at <= as_of when provided)."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        if as_of:
            df = pd.read_sql_query(
                """
                SELECT * FROM stock_daily_bars
                WHERE symbol = ? AND available_at <= ?
                ORDER BY trade_date ASC
                """,
                conn,
                params=(symbol, as_of),
            )
        else:
            df = pd.read_sql_query(
                "SELECT * FROM stock_daily_bars WHERE symbol = ? ORDER BY trade_date ASC",
                conn,
                params=(symbol,),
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
