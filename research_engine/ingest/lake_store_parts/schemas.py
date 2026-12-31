"""Authoritative PIT taxonomy, table catalog seeds, and SQLite DDL schemas for lake_store."""

from __future__ import annotations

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

LEGACY_COMPAT_VIEW_NAMES: tuple[str, ...] = (
    "stock_universe",
    "stock_daily_bars",
    "index_daily_bars",
    "financials_pit",
    "holder_count_pit",
    "dragon_tiger_pit",
)
