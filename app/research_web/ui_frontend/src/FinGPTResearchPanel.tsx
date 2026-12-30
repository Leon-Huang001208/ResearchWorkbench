import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassModal, notifyToast, Select, ToggleSwitch } from './components';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';
import { smoothScrollToBottom, syncScrollEdgeFade } from './FinGPTHistorySidebar';
import { FileTypeIcon } from './FileTypeIcon';
import { SafeMarkdown, sanitizeHref, type SafeMarkdownLinkInfo } from './workspace-utils';
import { extractFinGPTWorkspaceFilePath, resolveFinGPTWorkspaceHref } from './fingpt-ticker-links';
import { FinGPTInteractiveChart, parseInteractiveChartSpec } from './FinGPTInteractiveChart';
import { FinGPTSpreadsheetViewer } from './FinGPTSpreadsheetViewer';
import { FinGPTCodeViewer, type FileQuotePayload } from './FinGPTCodeViewer';
import type {
  AiNoteGroup,
  AiNoteItem,
  CollaborationBranchState,
  FilePreviewResponse,
  FinGPTM2Api,
  FinGPTM3Api,
  QualitySummary,
  ResearchPanelTabId,
  ResearchSource,
  ResearchStep,
  ResearchTurnActivity,
  ResearchTurnMeta,
  TodoProgress,
  TodoTreeTopic,
  UserNotesState,
  WorkspaceFileItem,
} from './fingpt-m2-types';

const BATCH_SIZE = 30;

const STATUS_LABELS: Record<string, string> = {
  completed: '已完成',
  done: '已完成',
  success: '已完成',
  failed: '失败',
  running: '执行中',
  in_progress: '执行中',
  pending: '待处理',
  cancelled: '已停止',
  interrupted: '已中断',
  passed: '核验通过',
  incomplete: '有待核实',
  invalid: '检查未通过',
};

const SOURCE_FILTERS: ReadonlyArray<{ id: 'all' | 'datahub' | 'web' | 'document'; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'datahub', label: 'DataHub' },
  { id: 'web', label: '外部网页' },
  { id: 'document', label: '文档' },
];

const SOURCE_TOOL_LABELS: Record<string, string> = {
  // 48 DataHub MCP TASKS (aligned 1:1 with mcp_bridge.TASKS)
  get_bond_basicinfo: '债券档案',
  get_bond_issuer_financials: '发债主体财报',
  get_bond_market_data: '债券行情与估值',
  get_commodity_fundamentals: '大宗商品基本面',
  get_commodity_spot: '大宗商品现货',
  get_database_schema: '数据库表结构',
  get_earnings_transcript: '业绩会纪要',
  get_economic_calendar: '财经日历',
  get_economic_series: '宏观经济序列',
  get_etf_kline: 'ETF K 线',
  get_etf_quote: 'ETF 行情',
  get_financial_news: '财经新闻',
  get_fund_detail: '基金档案与持仓',
  get_fund_kline: '基金 K 线',
  get_fund_nav: '基金净值',
  get_fund_quote: '基金行情',
  search_fund_info: '基金检索',
  get_futures_kline: '期货 K 线',
  get_futures_positions: '期货持仓',
  get_global_fund_flows: '全球资金流向',
  get_index_constituents: '指数成分股',
  get_index_kline: '指数 K 线',
  get_index_profile: '指数档案',
  get_index_quote: '指数行情',
  get_industry_chain_metrics: '产业链指标',
  get_industry_classification: '行业分类',
  get_intel_feed: '市场情报',
  get_macro_allocation_signals: '宏观配置信号',
  get_option_chain: '期权链',
  get_prediction_market_odds: '预测市场赔率',
  get_quant_factor_values: '量化因子值',
  get_quant_portfolios_signals: '量化组合信号',
  get_risk_model: '风险模型',
  get_stock_board: '板块行情',
  get_stock_consensus: '一致预期与盈利预测',
  get_stock_financials: '财务报表',
  get_stock_flow_margin: '资金流向与两融',
  get_stock_holders_events: '股东与重要事件',
  get_stock_kline: '个股 K 线',
  get_stock_profile: '公司概况',
  get_stock_quote: '个股行情',
  get_stock_risk_metrics: '个股风险指标',
  get_trading_calendar: '交易日历',
  query_database_table: '数据库表查询',
  query_external_dataset: '外部数据集查询',
  read_research_report: '研报正文',
  search_announcements: '公司公告',
  search_assets: '标的检索',
  search_quant_factors: '量化因子检索',
  search_quant_papers: '量化论文检索',
  search_research_reports: '研报检索',
  search_wechat_articles: '公众号文章检索',
  // 8 PIT_TOOLS (aligned 1:1 with pit_facade.PIT_TOOLS)
  rwb_pit_allocate: 'PIT 宏观与风格配置',
  rwb_pit_diagnose_stock: 'PIT 个股诊断',
  rwb_pit_dynamic_frameworks: 'PIT 常胜框架库',
  rwb_pit_industry_cycles: 'PIT 行业与商品周期',
  rwb_pit_pattern_probabilities: 'PIT 形态与筹码概率',
  rwb_pit_quant_factors: 'PIT 量化因子货架',
  rwb_pit_query_stock_waves: 'PIT 个股波段归因',
  rwb_pit_wisdom_audit: 'PIT 研报与名家核验',
  // Document & legacy aliases kept for historical sessions
  search_knowledge: '知识库检索',
  read_knowledge_doc: '知识库文档',
  search_report_library: '研报库检索',
  read_report_artifact: '研报库读取',
  get_consensus_estimates: '一致预期与盈利预测',
  web_search: '联网搜索',
};

const SOURCE_PROVIDER_LABELS: Record<string, string> = {
  eastmoney_market: '东方财富',
  eastmoney: '东方财富',
  global_indices: '全球指数',
  sina: '新浪财经',
  tencent: '腾讯财经',
  tinysoft: '天软',
  zhiqiu_wechat: '知丘公众号',
  gsdatabase: '国盛量化库',
  baostock: 'BaoStock',
  akshare: 'AKShare',
  tushare: 'Tushare',
  wind: 'Wind',
  lixinger: '理杏仁',
  ths: '同花顺',
  cls: '财联社',
  wallstreetcn: '华尔街见闻',
  jin10: '金十数据',
  cninfo: '巨潮资讯',
  cnstock: '中证网',
  csindex: '中证指数',
  danjuan: '蛋卷基金',
  etfrun: 'ETF.run',
  funddb: '韭圈儿',
  cicc: '中金点睛',
  aihot: 'AI HOT',
  daole: '道乐数据',
  realfund: 'RealFund',
  tikhub: 'TikHub',
  golddata: 'Golddata',
  'golddata-intel': 'Golddata 情报',
  fred: '美联储 FRED',
  fed: '美联储',
  nyfed: '纽约联储',
  atlantafed: '亚特兰大联储',
  treasury: '美国财政部',
  bls: '美国劳工统计局',
  worldbank: '世界银行',
  wgc: '世界黄金协会',
  lbma: 'LBMA',
  cftc: 'CFTC',
  cboe: 'Cboe',
  spdr: 'SPDR',
  moex: 'MOEX',
  yahoo: 'Yahoo Finance',
  nasdaq: 'Nasdaq',
  morningstar: 'Morningstar',
  tradingview: 'TradingView',
  forexfactory: 'Forex Factory',
  'google-news': 'Google News',
  'official-schedule': '官方日程',
  'rwb-pit': 'RWB PIT 库',
  rwb_pit: 'RWB PIT 库',
  alphadesk: 'AlphaDesk',
};

const SOURCE_PARAM_LABELS: Record<string, string> = {
  'core-v1': 'A 股核心宽基',
  'global-v1': '全球主要指数',
  'global-extended-v1': '全球扩展指数',
  'macro-tape-v1': '宏观资产看板',
  'terminal-v2': '终端核心指数',
  overview: '总览',
  summary: '摘要',
  signals: '信号明细',
  holdings: '持仓',
  performance: '业绩表现',
  valuation: '估值',
  daily: '日频',
  weekly: '周频',
  quarter: '季报',
  annual: '年报',
  limit_up_pool: '涨停股池',
  limit_down_pool: '跌停股池',
  broken_limit_pool: '炸板股池',
  strong_pool: '强势股池',
  sub_new_pool: '次新股池',
  financial_highlights: '财务摘要',
  indicators: '财务指标',
  income: '利润表',
  balance: '资产负债表',
  cashflow: '现金流量表',
  disclosure_body: '公告正文',
  sina_market_page: 'A 股全市场',
  sina_source: '实时快照',
  tencent_overseas: '港美股行情',
  snapshot: '实时快照',
  industry: '行业板块',
  concept: '概念板块',
  region: '地域板块',
  northbound: '北向资金',
  main_force: '主力资金',
  china_calendar: '中国财经日历',
  trading_economics: '全球宏观日历',
  official_schedule: '官方日程',
  forexfactory: '外汇财经日历',
};

function humanizeSourceParam(rawArg: string): string {
  const parts = rawArg
    .split(/\s*[·•]\s*/)
    .map((part) => {
      const clean = part.trim();
      if (!clean) return '';
      return SOURCE_PARAM_LABELS[clean] || SOURCE_PARAM_LABELS[clean.toLowerCase()] || clean;
    })
    .filter(Boolean);
  return parts.join(' · ');
}

export function humanizeSourceTitle(rawTitle: string): string {
  const stripped = (rawTitle || '')
    .trim()
    .replace(/^DataHub\s*[·•:\-]\s*/i, '')
    .replace(/^rwb_datahub\//i, '');
  const match = stripped.match(/^([a-z][a-z0-9_]*)(?:\s*[（(]([^）)]+)[）)])?$/i);
  if (match) {
    const key = match[1].toLowerCase();
    const mapped = SOURCE_TOOL_LABELS[key];
    if (mapped) {
      const arg = humanizeSourceParam((match[2] || '').trim());
      return arg ? `${mapped} · ${arg}` : mapped;
    }
  }
  return stripped || rawTitle;
}

export function humanizeSourceProvider(item: ResearchSource): string {
  const raw = (item.institution || item.provider || '').trim();
  const low = raw.toLowerCase();
  const withoutExt = low.replace(/^ext[_-]/, '');
  const mapped = raw
    ? SOURCE_PROVIDER_LABELS[raw] ||
      SOURCE_PROVIDER_LABELS[low] ||
      SOURCE_PROVIDER_LABELS[withoutExt] ||
      raw
    : '';
  if (item.localLakeHit) {
    if (!mapped || /^datahub$/i.test(mapped) || /本地|PIT/i.test(mapped)) {
      return mapped && /本地|PIT/i.test(mapped) ? mapped : '本地研究湖';
    }
    return `本地研究湖 · ${mapped}`;
  }
  return mapped;
}

export function formatSourceDateShort(raw: string): string {
  const text = (raw || '').trim();
  if (!text) return '';
  const isoDate = text.match(/^(\d{4}-\d{2}-\d{2})T/);
  return isoDate ? isoDate[1] : text;
}

export const SNAPSHOT_COLUMN_LABELS: Record<string, string> = {
  // 标的/名称/标题
  name: '名称',
  n: '名称',
  short_name: '简称',
  简称: '简称',
  title: '标题',
  notice_title: '公告标题',
  portfolio_name: '组合',
  code: '代码',
  c: '代码',
  symbol: '代码',
  asset: '代码',
  windcode: '代码',
  index_id: '指数',
  security_code: '代码',
  代码: '代码',
  // 行情与 OHLCV
  price: '最新价',
  p: '最新价',
  trade: '最新价',
  close: '收盘',
  收盘价: '收盘',
  open: '开盘',
  high: '最高',
  low: '最低',
  previous_close: '昨收',
  yclose: '昨收',
  settlement: '昨收',
  change: '涨跌',
  pricechange: '涨跌',
  change_pct: '涨跌幅',
  pct_chg: '涨跌幅',
  changepercent: '涨跌幅',
  zdp: '涨跌幅',
  __derived_pct_chg: '涨跌幅',
  涨跌幅: '涨跌幅',
  volume: '成交量',
  vol: '成交量',
  turnover: '成交额',
  amount: '成交额',
  hs: '换手率',
  turnoverratio: '换手率',
  turnover_rate_pct: '换手率',
  pb_mrq: 'PB',
  ps_ttm: 'PS',
  adjustment: '复权',
  // 涨停/板块股池
  lbc: '连板',
  zbc: '炸板',
  oc: '开板',
  days: '天数',
  hybk: '行业',
  ltsz: '流通市值',
  tshare: '总市值',
  fund: '封板资金',
  // 估值与财务
  pe_ttm: 'PE(TTM)',
  pe: 'PE',
  per: 'PE',
  pb: 'PB',
  mktcap: '总市值',
  nmc: '流通市值',
  total_operate_income: '营业总收入',
  parent_netprofit: '归母净利润',
  weightavg_roe: 'ROE',
  roe: 'ROE',
  // 资金流
  '主力净流入-净额': '主力净流入',
  '主力净流入-净占比': '主力占比',
  '超大单净流入-净额': '超大单净额',
  '超大单净流入-净占比': '超大单占比',
  '大单净流入-净额': '大单净额',
  '大单净流入-净占比': '大单占比',
  main_net: '主力净流入',
  // 量化组合信号
  universe: '样本域',
  domain: '分类',
  method: '策略',
  start_date: '起始',
  end_date: '截止',
  annualized_return: '年化',
  excess_annualized_return: '超额年化',
  excess_annualized_volatility: '超额波动',
  excess_information_ratio: '信息比',
  excess_max_drawdown: '最大回撤',
  annualized_turnover: '年换手',
  ret_1m: '近1月',
  ret_3m: '近3月',
  ret_6m: '近6月',
  ret_1y: '近1年',
  ret_ytd: '今年以来',
  // 时间与市场
  market: '市场',
  exchange: '交易所',
  asset_type: '类型',
  currency: '币种',
  as_of: '时间',
  ticktime: '时间',
  trade_date: '交易日',
  date: '日期',
  日期: '日期',
  时间: '时间',
  report_date: '报告期',
  reportdate: '报告期',
  publish_date: '发布日',
  display_time: '发布时间',
  notice_date: '公告日期',
};

const SNAPSHOT_HIDDEN_COLUMNS = new Set([
  'series',
  'request_id',
  'dataset_id',
  'source_symbol',
  'timezone',
  'raw',
  'meta',
  'extra',
  // 东方财富/公告接口内部噪音字段
  'm',
  'art_code',
  'eitime',
  'language',
  'listing_state',
  'product_code',
  'sort_date',
  'source_type',
  'title_ch',
  'title_en',
  'attach_size',
  'attach_type',
  'extend',
  'is_ai_summary',
  'is_rich',
  'is_rich2',
  'page_size',
  'page_size_ch',
  'page_size_cht',
  'page_size_en',
  'stale',
  'partial_daily_bar',
  'daily_history_status',
  'daily_source',
  'definition_url',
  'return_basis',
  'publisher',
  'is_fx',
]);

const SNAPSHOT_TIME_SERIES_KEYS = new Set([
  '时间',
  '日期',
  'date',
  'trade_date',
  'report_date',
  'reportdate',
]);

const SNAPSHOT_ENTITY_ID_KEYS = new Set([
  'code',
  'c',
  'symbol',
  'asset',
  'windcode',
  'security_code',
  '代码',
  '简称',
  'short_name',
]);

const SNAPSHOT_RATIO_PCT_KEYS = new Set([
  'annualized_return',
  'excess_annualized_return',
  'excess_annualized_volatility',
  'excess_max_drawdown',
  'ret_1m',
  'ret_3m',
  'ret_6m',
  'ret_1y',
  'ret_ytd',
]);

const SNAPSHOT_SIGNED_PCT_KEYS = new Set([
  'change_pct',
  'pct_chg',
  'changepercent',
  'zdp',
  '涨跌幅',
  '主力净流入-净占比',
  '超大单净流入-净占比',
  '大单净流入-净占比',
]);

const SNAPSHOT_UNSIGNED_PCT_KEYS = new Set([
  'weightavg_roe',
  'roe',
  'hs',
  'turnoverratio',
  'turnover_rate_pct',
  'excess_max_drawdown',
  'excess_annualized_volatility',
]);

const SNAPSHOT_SIGNED_FLOW_KEYS = new Set([
  '主力净流入-净额',
  '超大单净流入-净额',
  '大单净流入-净额',
  'main_net',
  'super_net',
  'large_net',
]);

const SNAPSHOT_PRICE_KEYS = new Set([
  'price',
  'trade',
  'close',
  '收盘价',
  'open',
  'high',
  'low',
  'previous_close',
  'yclose',
  'settlement',
]);

const SNAPSHOT_CODE_DISPLAY_KEYS = new Set([
  'code',
  'c',
  'symbol',
  'asset',
  'windcode',
  'security_code',
  '代码',
]);

function formatSnapshotSecurityCode(rawVal: string, row?: Record<string, unknown>): string {
  const raw = rawVal.trim();
  if (!raw) return '--';
  // 已带市场后缀（如 000001.SH、399001.SZ、CHA50.SGX、00700.HK）
  if (/^[A-Za-z0-9_-]+\.[A-Za-z]{2,5}$/.test(raw)) {
    const [stem, suffix] = raw.split('.');
    return `${stem}.${suffix.toUpperCase()}`;
  }
  // 自身带前缀（如 bj920000、sh000001、SZ300308）
  const selfPrefixed = raw.match(/^(sh|sz|bj|hk)(\d{5,6})$/i);
  if (selfPrefixed) {
    return `${selfPrefixed[2]}.${selfPrefixed[1].toUpperCase()}`;
  }
  if (row) {
    // 1. 优先复用同行已有完整带后缀字段（如 S1 指数表 asset: "000001.SH"，S2 全球指数 code: "000001.SH"）
    for (const candidateKey of ['windcode', 'asset', 'code', 'symbol']) {
      const cand = typeof row[candidateKey] === 'string' ? row[candidateKey].trim() : '';
      if (/^[A-Za-z0-9_-]+\.[A-Za-z]{2,5}$/.test(cand)) {
        const [stem, suffix] = cand.split('.');
        if (!/^\d{5,6}$/.test(raw) || stem.toUpperCase() === raw.toUpperCase()) {
          return `${stem}.${suffix.toUpperCase()}`;
        }
      }
    }
    // 2. 复用同行带前缀的 symbol / source_symbol（如 Sina symbol: "bj920000"、sh000001）
    for (const candidateKey of ['symbol', 'source_symbol']) {
      const cand = typeof row[candidateKey] === 'string' ? row[candidateKey].trim() : '';
      const pref = cand.match(/^(sh|sz|bj|hk)(\d{5,6})$/i);
      if (pref && pref[2] === raw) {
        return `${pref[2]}.${pref[1].toUpperCase()}`;
      }
    }
    // 3. 复用同行 exchange 字段（如 exchange: "SH" / "SZ" / "BJ" / "HK"）
    const ex = typeof row.exchange === 'string' ? row.exchange.trim().toUpperCase() : '';
    if (ex && /^(SH|SZ|BJ|HK|US|SGX|OF)$/.test(ex) && /^\d{5,6}$/.test(raw)) {
      return `${raw}.${ex}`;
    }
    // 4. 东方财富股池市场码 m（1=沪市 .SH；0=深市 .SZ，其中 4/8/92 开头为北交所 .BJ）
    if ((row.m === 0 || row.m === 1 || row.m === '0' || row.m === '1') && /^\d{6}$/.test(raw)) {
      const marketNum = Number(row.m);
      if (marketNum === 1) return `${raw}.SH`;
      return /^(4|8|92)/.test(raw) ? `${raw}.BJ` : `${raw}.SZ`;
    }
  }
  return raw;
}

function isConstantColumn(rows: Record<string, unknown>[], key: string): boolean {
  if (rows.length < 2) return false;
  let first: string | null = null;
  for (const r of rows) {
    const v = r?.[key];
    if (v == null || v === '') continue;
    const s = String(v);
    if (first === null) first = s;
    else if (first !== s) return false;
  }
  return first !== null;
}

function isSnapshotCellBlank(col: string, row: Record<string, unknown>): boolean {
  if (!row || typeof row !== 'object') return true;
  const low = col.toLowerCase();
  if (low === '__derived_pct_chg') {
    return formatSnapshotCell(col, undefined, row).text === '--';
  }
  const v = row[col];
  if (v == null) return true;
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return true;
    return formatSnapshotCell(col, v, row).text === '--';
  }
  if (typeof v === 'string') {
    const trimmed = v.trim();
    if (!trimmed || /^(?:--|—|null|nan|none)$/i.test(trimmed)) return true;
    return formatSnapshotCell(col, v, row).text === '--';
  }
  return false;
}

export function pickSnapshotColumns(rows: Record<string, unknown>[], maxCols = 6): string[] {
  if (!rows.length) return [];
  const allKeys = Array.from(new Set(rows.flatMap((r) => Object.keys(r || {}))));
  const scalarKeys = allKeys.filter((key) => {
    const low = key.toLowerCase();
    if (SNAPSHOT_HIDDEN_COLUMNS.has(low)) return false;
    return !rows.some((r) => r && typeof r[key] === 'object' && r[key] !== null);
  });
  let pool = (scalarKeys.length ? scalarKeys : allKeys).filter((col) =>
    rows.some((r) => !isSnapshotCellBlank(col, r)),
  );
  const lowSet = new Set(pool.map((k) => k.toLowerCase()));

  // 时间序列单标的快照（K线/财报/资金流）：若代码/简称在所有行完全相同，则隐去重复列
  const hasTimeSeries = pool.some((k) => SNAPSHOT_TIME_SERIES_KEYS.has(k.toLowerCase()));
  if (hasTimeSeries && rows.length >= 2) {
    const trimmed = pool.filter((k) => {
      const low = k.toLowerCase();
      if (SNAPSHOT_ENTITY_ID_KEYS.has(low) && isConstantColumn(rows, k)) return false;
      return true;
    });
    if (trimmed.length >= 2) pool = trimmed;
  }

  // 量化组合信号：domain/universe 与 portfolio_name 高度冗余，有指标列时跳过
  if (lowSet.has('portfolio_name') && lowSet.has('annualized_return')) {
    pool = pool.filter((k) => !['domain', 'universe'].includes(k.toLowerCase()));
  }

  // 公告列表：已有 display_time 时隐去重复的 notice_date
  if (lowSet.has('title') && lowSet.has('display_time')) {
    pool = pool.filter((k) => k.toLowerCase() !== 'notice_date');
  }

  // 资金流：已有中文「日期」时隐去英文重复列
  if (pool.includes('日期')) {
    pool = pool.filter((k) => !['date', 'main_net', 'super_net', 'large_net', 'medium_net', 'small_net'].includes(k.toLowerCase()));
  }

  // 按场景决定列优先级：K线把时间放最前，有 close+yclose 但无涨跌幅时自动补算衍生涨跌幅列
  const isOhlcSeries = hasTimeSeries && lowSet.has('close') && lowSet.has('open');
  const hasPrevClose = lowSet.has('yclose') || lowSet.has('previous_close') || lowSet.has('settlement');
  const hasAnyPct = ['change_pct', 'pct_chg', 'changepercent', 'zdp', '涨跌幅'].some((k) => lowSet.has(k) || pool.includes(k));
  if (isOhlcSeries && hasPrevClose && !hasAnyPct && rows.some((r) => !isSnapshotCellBlank('__derived_pct_chg', r))) {
    pool = [...pool, '__derived_pct_chg'];
  }
  const priority = isOhlcSeries
    ? ['时间', '日期', 'trade_date', 'date', 'open', 'high', 'low', 'close', '__derived_pct_chg', 'change_pct', 'pct_chg', '涨跌幅', 'yclose', 'previous_close', 'amount', 'vol', 'volume']
    : [
        'portfolio_name',
        'name',
        'n',
        'title',
        'notice_title',
        'reportdate',
        'report_date',
        '日期',
        '时间',
        'trade_date',
        'date',
        'code',
        'c',
        'symbol',
        'asset',
        'method',
        'annualized_return',
        'excess_annualized_return',
        'ret_ytd',
        'excess_max_drawdown',
        'price',
        'p',
        'trade',
        'close',
        '收盘价',
        'change_pct',
        'pct_chg',
        'changepercent',
        'zdp',
        '涨跌幅',
        'change',
        'pricechange',
        '主力净流入-净额',
        '主力净流入-净占比',
        'total_operate_income',
        'parent_netprofit',
        'weightavg_roe',
        'lbc',
        'oc',
        'zbc',
        'hs',
        'turnoverratio',
        'hybk',
        'amount',
        'pe_ttm',
        'pb',
        'display_time',
        'notice_date',
        'as_of',
        'ticktime',
        'end_date',
        'start_date',
      ];

  const ordered = [...pool].sort((a, b) => {
    const ia = priority.indexOf(a.toLowerCase());
    const ib = priority.indexOf(b.toLowerCase());
    const ja = ia >= 0 ? ia : priority.indexOf(a);
    const jb = ib >= 0 ? ib : priority.indexOf(b);
    if (ja >= 0 && jb >= 0) return ja - jb;
    if (ja >= 0) return -1;
    if (jb >= 0) return 1;
    return 0;
  });

  const deduped: string[] = [];
  let hasCodeCol = false;
  for (const col of ordered) {
    const low = col.toLowerCase();
    if (['code', 'c', 'symbol', 'asset', 'windcode', 'index_id', 'security_code'].includes(low)) {
      if (hasCodeCol) continue;
      hasCodeCol = true;
    }
    if (['change_pct', 'pct_chg', 'changepercent', 'zdp'].includes(low) && deduped.some((x) => ['change_pct', 'pct_chg', 'changepercent', 'zdp'].includes(x.toLowerCase()))) {
      continue;
    }
    deduped.push(col);
    if (deduped.length >= maxCols) break;
  }
  return deduped;
}

function isSnapshotNumericColumn(col: string, rows: Record<string, unknown>[]): boolean {
  const low = col.toLowerCase();
  if (
    [
      'price', 'p', 'trade', 'close', '收盘价', 'open', 'high', 'low', 'previous_close', 'yclose', 'settlement',
      'change', 'pricechange', 'change_pct', 'pct_chg', 'changepercent', 'zdp', '涨跌幅', '__derived_pct_chg',
      'volume', 'vol', 'turnover', 'amount', 'hs', 'turnoverratio', 'lbc', 'zbc', 'oc', 'days',
      'ltsz', 'tshare', 'fund', 'pe_ttm', 'pe', 'per', 'pb', 'mktcap', 'nmc',
      'weightavg_roe', 'roe', 'total_operate_income', 'parent_netprofit',
      '主力净流入-净额', '主力净流入-净占比', '超大单净流入-净额', '超大单净流入-净占比',
      'annualized_return', 'excess_annualized_return', 'excess_annualized_volatility',
      'excess_information_ratio', 'excess_max_drawdown', 'annualized_turnover',
      'ret_1m', 'ret_3m', 'ret_6m', 'ret_1y', 'ret_ytd',
      'as_of', 'ticktime', 'trade_date', 'date', '日期', '时间', 'report_date', 'reportdate',
      'publish_date', 'display_time', 'notice_date', 'start_date', 'end_date',
    ].includes(low) ||
    [
      '收盘价', '涨跌幅', '主力净流入-净额', '主力净流入-净占比', '日期', '时间',
    ].includes(col)
  ) {
    return true;
  }
  return rows.some((r) => typeof r?.[col] === 'number' && Number.isFinite(r[col] as number));
}

function getSnapshotSortValue(col: string, row: Record<string, unknown>): number | string | null {
  const low = col.toLowerCase();
  if (low === '__derived_pct_chg') {
    const prev = getRowPrevClose(row);
    const closeRaw = row?.close ?? row?.['收盘价'];
    const closeNum =
      typeof closeRaw === 'number' && Number.isFinite(closeRaw)
        ? closeRaw
        : typeof closeRaw === 'string' && /^-?\d+(?:\.\d+)?$/.test(closeRaw.trim())
          ? Number(closeRaw.trim())
          : null;
    return prev !== null && closeNum !== null ? ((closeNum - prev) / prev) * 100 : null;
  }
  const val = row?.[col];
  if (val == null || val === '') return null;
  if (typeof val === 'number' && Number.isFinite(val)) {
    if (low === 'p' && ('zdp' in row || 'ltsz' in row || 'hybk' in row || 'lbc' in row)) {
      return val / 1000;
    }
    return val;
  }
  if (typeof val === 'string') {
    const trimmed = val.trim();
    if (!trimmed) return null;
    if (/^-?\d+(?:\.\d+)?$/.test(trimmed)) return Number(trimmed);
    return trimmed;
  }
  return String(val);
}

function getRowPrevClose(row?: Record<string, unknown>): number | null {
  if (!row) return null;
  for (const key of ['yclose', 'previous_close', 'settlement']) {
    const v = row[key];
    if (typeof v === 'number' && Number.isFinite(v) && v > 0) return v;
    if (typeof v === 'string' && /^\d+(?:\.\d+)?$/.test(v.trim())) {
      const n = Number(v.trim());
      if (Number.isFinite(n) && n > 0) return n;
    }
  }
  return null;
}

function normalizeNearZero(value: number, eps = 0.005): number {
  return Math.abs(value) < eps ? 0 : value;
}

export function formatSnapshotCell(
  col: string,
  val: unknown,
  row?: Record<string, unknown>,
): { text: string; tone?: 'up' | 'down'; numeric?: boolean; tabular?: boolean } {
  const low = col.toLowerCase();

  // 衍生 K 线日涨跌幅：(close - yclose) / yclose * 100%
  if (low === '__derived_pct_chg') {
    const prev = getRowPrevClose(row);
    const closeRaw = row?.close ?? row?.['收盘价'];
    const closeNum =
      typeof closeRaw === 'number' && Number.isFinite(closeRaw)
        ? closeRaw
        : typeof closeRaw === 'string' && /^-?\d+(?:\.\d+)?$/.test(closeRaw.trim())
          ? Number(closeRaw.trim())
          : null;
    if (prev !== null && closeNum !== null) {
      const pct = normalizeNearZero(((closeNum - prev) / prev) * 100);
      const sign = pct > 0 ? '+' : '';
      return {
        text: `${sign}${pct.toFixed(2)}%`,
        tone: pct > 0 ? 'up' : pct < 0 ? 'down' : undefined,
        numeric: true,
      };
    }
    return { text: '--', numeric: true };
  }

  if (val == null || val === '') return { text: '--' };

  // 证券/指数代码统一补齐市场后缀（如 000001.SH、002101.SZ、920000.BJ）
  if (SNAPSHOT_CODE_DISPLAY_KEYS.has(low) || SNAPSHOT_CODE_DISPLAY_KEYS.has(col)) {
    return { text: formatSnapshotSecurityCode(String(val), row), tabular: true };
  }

  // 解析行情接口里字符串形态的数字价格与百分比（如 Sina trade: "9.000", pct_chg: "-0.00%"）
  let numVal: number | null = typeof val === 'number' && Number.isFinite(val) ? val : null;
  const isPctCol =
    SNAPSHOT_SIGNED_PCT_KEYS.has(low) ||
    SNAPSHOT_SIGNED_PCT_KEYS.has(col) ||
    SNAPSHOT_UNSIGNED_PCT_KEYS.has(low);
  if (numVal === null && typeof val === 'string') {
    const trimmed = val.trim();
    if (isPctCol && /^-?\d+(?:\.\d+)?%?$/.test(trimmed)) {
      numVal = Number(trimmed.replace(/%$/, ''));
    } else if (
      ['trade', 'open', 'high', 'low', 'settlement', 'price', 'close', 'changepercent', 'pricechange'].includes(low) &&
      /^-?\d+(?:\.\d+)?$/.test(trimmed)
    ) {
      numVal = Number(trimmed);
    }
  }

  if (numVal !== null) {
    // 东方财富股池价格 p 单位为毫元（10660 -> 10.66）
    if (low === 'p' && row && ('zdp' in row || 'ltsz' in row || 'hybk' in row || 'lbc' in row)) {
      return { text: (numVal / 1000).toFixed(2), numeric: true };
    }
    // 价格/OHLC 统一保留 2 位小数；收盘价相对昨收（或涨跌幅）标注红涨绿跌
    if (SNAPSHOT_PRICE_KEYS.has(low) || SNAPSHOT_PRICE_KEYS.has(col)) {
      let tone: 'up' | 'down' | undefined;
      if (low === 'close' || col === '收盘价') {
        const prev = getRowPrevClose(row);
        if (prev !== null) {
          tone = numVal > prev ? 'up' : numVal < prev ? 'down' : undefined;
        } else if (row) {
          const pctRaw = row.pct_chg ?? row.change_pct ?? row['涨跌幅'];
          const pctNum = typeof pctRaw === 'number' && Number.isFinite(pctRaw) ? normalizeNearZero(pctRaw) : null;
          if (pctNum !== null) {
            tone = pctNum > 0 ? 'up' : pctNum < 0 ? 'down' : undefined;
          }
        }
      }
      return { text: numVal.toFixed(2), tone, numeric: true };
    }
    // 涨停连板数
    if (low === 'lbc') {
      return { text: numVal > 0 ? `${Math.round(numVal)}板` : '--', numeric: true };
    }
    // 量化小数收益率（0.2477 -> +24.77%）
    if (SNAPSHOT_RATIO_PCT_KEYS.has(low)) {
      const pct = normalizeNearZero(numVal * 100);
      const unsigned = SNAPSHOT_UNSIGNED_PCT_KEYS.has(low);
      const sign = !unsigned && pct > 0 ? '+' : '';
      return {
        text: `${sign}${pct.toFixed(2)}%`,
        tone: unsigned ? undefined : pct > 0 ? 'up' : pct < 0 ? 'down' : undefined,
        numeric: true,
      };
    }
    // 已是百分数形态的涨跌幅 / 占比
    if (SNAPSHOT_SIGNED_PCT_KEYS.has(low) || SNAPSHOT_SIGNED_PCT_KEYS.has(col)) {
      const pct = normalizeNearZero(numVal);
      const sign = pct > 0 ? '+' : '';
      return {
        text: `${sign}${pct.toFixed(2)}%`,
        tone: pct > 0 ? 'up' : pct < 0 ? 'down' : undefined,
        numeric: true,
      };
    }
    // 无符号百分数（ROE、换手率）
    if (SNAPSHOT_UNSIGNED_PCT_KEYS.has(low)) {
      const pct = normalizeNearZero(numVal);
      return { text: `${pct.toFixed(2)}%`, numeric: true };
    }
    // 涨跌额
    if (low === 'change' || low === 'pricechange') {
      const chg = normalizeNearZero(numVal);
      const sign = chg > 0 ? '+' : '';
      return {
        text: `${sign}${chg.toFixed(2)}`,
        tone: chg > 0 ? 'up' : chg < 0 ? 'down' : undefined,
        numeric: true,
      };
    }
    // 带正负方向的资金流金额
    if (SNAPSHOT_SIGNED_FLOW_KEYS.has(low) || SNAPSHOT_SIGNED_FLOW_KEYS.has(col)) {
      const sign = numVal > 0 ? '+' : '';
      const abs = Math.abs(numVal);
      const body = abs >= 1e8 ? `${(numVal / 1e8).toFixed(2)}亿` : abs >= 1e4 ? `${(numVal / 1e4).toFixed(1)}万` : numVal.toFixed(0);
      return {
        text: `${sign}${body}`,
        tone: numVal > 0 ? 'up' : numVal < 0 ? 'down' : undefined,
        numeric: true,
      };
    }
    if (Math.abs(numVal) >= 1e8) {
      return { text: `${(numVal / 1e8).toFixed(2)}亿`, numeric: true };
    }
    if (Math.abs(numVal) >= 1e5) {
      return { text: `${(numVal / 1e4).toFixed(1)}万`, numeric: true };
    }
    return { text: Number.isInteger(numVal) ? String(numVal) : numVal.toFixed(2), numeric: true };
  }

  if (typeof val === 'object') {
    return { text: Array.isArray(val) ? `[${val.length}项]` : JSON.stringify(val).slice(0, 40) };
  }
  const str = String(val).trim();
  if (!str || /^(?:--|—)$/.test(str)) return { text: '--' };
  // 规范化字符串负零百分比（"-0.00%" -> "0.00%"，中性无负号）
  if (/^-0(?:\.0+)?%$/.test(str)) return { text: str.slice(1), numeric: true };
  // 裁剪报告期多余的 00:00:00（2026-09-30 00:00:00 -> 2026-09-30）
  const midnightDate = str.match(/^(\d{4}-\d{2}-\d{2})\s+00:00:00(?::000|\.\d+)?$/);
  if (midnightDate) return { text: midnightDate[1], numeric: true };
  // 裁剪公告发布时间多余秒和毫秒（2026-12-24 18:01:42:612 -> 2026-12-24 18:01）
  const fullTs = str.match(/^(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}):\d{2}(?:[:.]\d+)?$/);
  if (fullTs) return { text: `${fullTs[1]} ${fullTs[2]}`, numeric: true };
  // ISO 时间戳（2026-12-25T10:58:42+08:00 -> 12-25 10:58）
  const isoTs = str.match(/^\d{4}-(\d{2}-\d{2})T(\d{2}:\d{2})/);
  if (isoTs) return { text: `${isoTs[1]} ${isoTs[2]}`, numeric: true };
  // 纯 YYYY-MM-DD 日期启用等宽数字
  if (/^\d{4}-\d{2}-\d{2}$/.test(str)) return { text: str, numeric: true };
  return { text: str };
}

export function parseDataHubMachineExcerpt(excerpt?: string): { recordLabel: string; rowCount: number | null; isMachineDump: boolean } {
  const text = (excerpt || '').trim();
  if (!text) return { recordLabel: '', rowCount: null, isMachineDump: false };
  const m = text.match(/^返回\s*(\d+)\s*条\s*DataHub\s*记录(?:\s*[·•]\s*字段[:：].*)?$/i);
  if (!m) return { recordLabel: '', rowCount: null, isMachineDump: false };
  const count = Number(m[1]);
  return {
    recordLabel: count > 0 ? `${count} 行` : '无数据',
    rowCount: count,
    isMachineDump: true,
  };
}

function formatSourceGapText(raw: string): string {
  let text = (raw || '').trim();
  if (!text) return '';
  text = text.replace(/tool call error:\s*tool call failed for\s*`?[^`）)]+`?/gi, '接口调用失败');
  text = text.replace(/\b([a-z][a-z0-9_]{3,})\b/g, (token) => SOURCE_TOOL_LABELS[token.toLowerCase()] || token);
  return text;
}

const CATEGORY_LABELS: Record<string, string> = {
  uploads: '上传',
  references: '引用',
  artifacts: '产出',
};

const SOURCE_TYPE_LABELS: Record<string, string> = {
  upload: '本地上传',
  knowledge: '知识库',
  report: '报告库',
};

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : '操作未完成，请重试。';
}

function sourceNumber(s: ResearchSource, i: number): number {
  return /^S[1-9]\d*$/.test(s.id) ? Number(s.id.slice(1)) : i + 1;
}

function workspaceFileIcon(name: string, mime?: string): string {
  const lower = name.toLowerCase();
  if (/\.chart\.json$/i.test(lower)) return 'chart';
  if ((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/.test(lower)) return 'image';
  if (/\.(py|js|mjs|ts|tsx|json|sh|sql)$/.test(lower)) return 'code';
  if (/\.(csv|xlsx?|tsv)$/.test(lower)) return 'table';
  return 'document';
}

function formatFileSize(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDuration(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '--';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const totalSec = Math.round(ms / 1000);
  if (totalSec < 60) return `${(ms / 1000).toFixed(1)}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`;
}

function formatTokensCompact(usage?: ResearchTurnMeta['tokenUsage']): string {
  if (!usage) return '';
  const input = typeof usage.inputTokens === 'number' && Number.isFinite(usage.inputTokens) ? usage.inputTokens : 0;
  const output = typeof usage.outputTokens === 'number' && Number.isFinite(usage.outputTokens) ? usage.outputTokens : 0;
  const total =
    typeof usage.totalTokens === 'number' && Number.isFinite(usage.totalTokens) && usage.totalTokens > 0
      ? usage.totalTokens
      : input + output;
  if (total <= 0) return '';
  if (total >= 1_000_000) return `${(total / 1_000_000).toFixed(1)}M tok`;
  if (total >= 1_000) return `${Math.round(total / 1_000)}K tok`;
  return `${total} tok`;
}

const ACTIVITY_TOOL_LABELS: Record<string, string> = {
  tool_search: '检索可用工具',
  update_plan: '更新研究计划',
  rwb_datahub_status: '数据中心状态',
  rwb_datahub_browse_domains: '浏览数据域',
  rwb_datahub_describe_tool: '读取接口契约',
  rwb_datahub_catalog: '读取数据目录',
  get_stock_consensus: '一致预期',
  get_stock_risk_metrics: '个股风险指标',
  get_economic_series: '宏观经济序列',
  get_etf_kline: 'ETF K 线',
  get_etf_quote: 'ETF 行情',
  search_fund_info: '基金检索',
  get_fund_nav: '基金净值',
  spawn_research_subagent: '派发子智能体',
  wait_research_subagents: '等待子智能体',
  list_skills: '检索可用技能',
  get_skill_guide: '读取技能指南',
  read_skill_asset: '读取技能资产',
  load_skill: '加载技能',
  exec: '终端命令',
  shell: '终端命令',
  bash: '终端命令',
  run_command: '终端命令',
  execute_command: '终端命令',
  read: '读取文件',
  read_file: '读取文件',
  view_file: '读取文件',
  write: '写入文件',
  write_file: '写入文件',
  edit: '编辑文件',
  edit_file: '编辑文件',
  apply_patch: '更新文件',
  web_search: '联网搜索',
  web_fetch: '读取网页',
  search_web: '联网搜索',
};

function cleanShellSnippet(raw: string): string {
  return raw
    .replace(/^shell\s*[·:：-]?\s*/i, '')
    .replace(/^(?:\/bin\/)?(?:ba|z)?sh\s+-[a-z]*c\s+/i, '')
    .replace(/^["']|["']$/g, '')
    .trim();
}

function humanizeActivityStep(
  step: ResearchStep,
  visual: { icon: string; verb: string; cleanTitle: string },
): { label: string; isThinking: boolean; noiseKey: string | null } {
  const kind = (step.kind || '').toLowerCase();
  if (kind === 'thinking') {
    const text = (visual.cleanTitle || step.title || '推理思考').trim();
    return { label: text, isThinking: true, noiseKey: null };
  }

  const rawTitle = (visual.cleanTitle || step.title || step.name || '执行步骤').trim();
  // 1. 终端命令：剥离 /bin/bash -lc 包装，裸 exec 标为可合并噪音
  if (visual.icon === 'terminal' || /^(?:exec|shell|bash)(?:\s*[·•:\-]|$)/i.test(rawTitle)) {
    const stripped = cleanShellSnippet(rawTitle);
    if (!stripped || /^(?:exec|shell|bash)$/i.test(stripped)) {
      return { label: '终端命令', isThinking: false, noiseKey: 'exec' };
    }
    return { label: `终端命令 · ${stripped}`, isThinking: false, noiseKey: null };
  }

  // 2. 技能调用
  if (visual.icon === 'bookOpen') {
    return { label: `技能 · ${rawTitle}`, isThinking: false, noiseKey: null };
  }

  // 3. 工具名 + 参数映射（复用 ① 来源审计过的 48+ 中文化字典）
  const splitMatch = rawTitle.match(/^([a-z][a-z0-9_]*)(?:\s*[·•:\-]\s*(.+)|\s*[（(]([^）)]+)[）)])?$/i);
  if (splitMatch) {
    const toolKey = splitMatch[1].toLowerCase();
    const rawParam = (splitMatch[2] || splitMatch[3] || '').trim();
    const mappedTool = SOURCE_TOOL_LABELS[toolKey] || ACTIVITY_TOOL_LABELS[toolKey];
    if (mappedTool) {
      const paramText = rawParam ? humanizeSourceParam(rawParam) : '';
      const isNoise = !paramText && (toolKey === 'tool_search' || toolKey === 'list_skills');
      return {
        label: paramText ? `${mappedTool} · ${paramText}` : mappedTool,
        isThinking: false,
        noiseKey: isNoise ? toolKey : null,
      };
    }
  }

  // 4. 其它步骤（读取/写入/联网/核验）
  if (visual.verb && !rawTitle.startsWith(visual.verb)) {
    if (visual.icon === 'eye' || visual.icon === 'fileEdit' || visual.icon === 'globe') {
      return { label: `${visual.verb} · ${rawTitle}`, isThinking: false, noiseKey: null };
    }
  }
  return { label: rawTitle, isThinking: false, noiseKey: null };
}

const ACTIVITY_PROBE_NOISE_TOOLS = new Set([
  'tool_search',
  'list_skills',
  'rwb_datahub_browse_domains',
  'rwb_datahub_describe_tool',
  'rwb_datahub_catalog',
  'rwb_datahub_status',
  'get_database_schema',
  'glob',
  'grep',
  'ls',
  'list_dir',
  'find',
]);

const ACTIVITY_PROBE_RETRY_REASON_RE =
  /no such file|enoent|file not found|does not exist|not found|command not found|retrying|retry|timeout|timed out|rate limit|temporarily unavailable|429|502|503|504/i;

function normalizeActivityCapabilityKey(step: ResearchStep): string {
  const unwrapped = unwrapStepDisplay(step);
  const raw = (unwrapped.realToolName || step.name || '').trim().toLowerCase();
  if (!raw) return '';
  if (/^(?:exec|bash|shell|run_command|execute_command)$/.test(raw)) return 'exec';
  if (/^(?:read|read_file|view_file|cat|head)$/.test(raw)) return 'read_file';
  if (/^(?:write|write_file|create_file)$/.test(raw)) return 'write_file';
  if (/^(?:edit|edit_file|multiedit|update_file|apply_patch)$/.test(raw)) return 'edit_file';
  if (/^(?:web_search|search_web)$/.test(raw)) return 'web_search';
  return raw;
}

export function isActivityStepFailed(step: ResearchStep): boolean {
  const s = (step.status || '').toLowerCase();
  return s === 'failed' || s === 'error';
}

export function isActivityStepSucceeded(step: ResearchStep): boolean {
  const s = (step.status || '').toLowerCase();
  return s === 'completed' || s === 'done' || s === 'success';
}

export interface ActivityFailureClassification {
  terminalFailed: Set<ResearchStep>;
  recoveredFailed: Set<ResearchStep>;
  terminalCount: number;
  recoveredCount: number;
}

export function classifyActivityFailures(steps: ResearchStep[]): ActivityFailureClassification {
  const terminalFailed = new Set<ResearchStep>();
  const recoveredFailed = new Set<ResearchStep>();
  if (!steps.length) {
    return { terminalFailed, recoveredFailed, terminalCount: 0, recoveredCount: 0 };
  }

  const lastSucceededByCap = new Map<string, number>();
  const lastSucceededByScope = new Map<string, number>();
  const scopeOf = (st: ResearchStep) => `${st.turnId || ''}::${st.collabBranchId || ''}`;

  for (let i = 0; i < steps.length; i += 1) {
    const st = steps[i];
    if (!isActivityStepSucceeded(st)) continue;
    const scope = scopeOf(st);
    lastSucceededByScope.set(scope, i);
    const cap = normalizeActivityCapabilityKey(st);
    if (cap) {
      lastSucceededByCap.set(`${scope}||${cap}`, i);
    }
  }

  for (let i = 0; i < steps.length; i += 1) {
    const st = steps[i];
    if (!isActivityStepFailed(st)) continue;
    const scope = scopeOf(st);
    const cap = normalizeActivityCapabilityKey(st);
    const laterSameCapIdx = cap ? (lastSucceededByCap.get(`${scope}||${cap}`) ?? -1) : -1;
    const laterAnySuccessIdx = lastSucceededByScope.get(scope) ?? -1;
    const hasLaterProgress = laterAnySuccessIdx > i;
    const reasonAndDetail = `${st.reason || ''} ${st.detail || ''}`;
    const isProbeTool =
      ACTIVITY_PROBE_NOISE_TOOLS.has(cap) ||
      ((cap === 'read_file' || cap === 'exec') &&
        hasLaterProgress &&
        ACTIVITY_PROBE_RETRY_REASON_RE.test(reasonAndDetail));

    if (laterSameCapIdx > i || isProbeTool || (hasLaterProgress && ACTIVITY_PROBE_RETRY_REASON_RE.test(reasonAndDetail))) {
      recoveredFailed.add(st);
    } else {
      terminalFailed.add(st);
    }
  }

  return {
    terminalFailed,
    recoveredFailed,
    terminalCount: terminalFailed.size,
    recoveredCount: recoveredFailed.size,
  };
}

type ActivityDisplayEntry =
  | { type: 'single'; key: string; step: ResearchStep }
  | { type: 'group'; key: string; label: string; steps: ResearchStep[] };

function groupActivityEntries(steps: ResearchStep[]): ActivityDisplayEntry[] {
  const out: ActivityDisplayEntry[] = [];
  for (let i = 0; i < steps.length; i += 1) {
    const step = steps[i];
    const visual = classifyStepVisual(step);
    const info = humanizeActivityStep(step, visual);
    const isCompleted = step.status === 'completed' || step.status === 'done';
    const hasPayload = Boolean((step.args && step.args !== '{}') || (step.detail && step.detail.trim()) || step.reason);
    // Skip zero-info bare shell receipts (completed, no command text, no args, no detail, no error)
    if (info.noiseKey === 'exec' && isCompleted && !hasPayload) {
      continue;
    }
    if (info.noiseKey && isCompleted && !hasPayload) {
      const grouped: ResearchStep[] = [step];
      while (i + 1 < steps.length) {
        const next = steps[i + 1];
        const nextVisual = classifyStepVisual(next);
        const nextInfo = humanizeActivityStep(next, nextVisual);
        const nextDone = next.status === 'completed' || next.status === 'done';
        const nextPayload = Boolean((next.args && next.args !== '{}') || (next.detail && next.detail.trim()) || next.reason);
        if (nextInfo.noiseKey === info.noiseKey && nextDone && !nextPayload) {
          grouped.push(next);
          i += 1;
        } else {
          break;
        }
      }
      if (grouped.length >= 2) {
        out.push({
          type: 'group',
          key: `grp-${info.noiseKey}-${grouped[0].callId || grouped[0].seq || i}`,
          label: info.label,
          steps: grouped,
        });
        continue;
      }
    }
    out.push({
      type: 'single',
      key: String(step.callId || step.seq || i),
      step,
    });
  }
  return out;
}

function formatTokens(usage?: ResearchTurnMeta['tokenUsage']): string {
  if (!usage) return '--';
  const input = typeof usage.inputTokens === 'number' && Number.isFinite(usage.inputTokens) ? usage.inputTokens : null;
  const output = typeof usage.outputTokens === 'number' && Number.isFinite(usage.outputTokens) ? usage.outputTokens : null;
  const total = typeof usage.totalTokens === 'number' && Number.isFinite(usage.totalTokens) ? usage.totalTokens : null;
  const fmt = (v: number) => v.toLocaleString('en-US');
  if (input !== null || output !== null) {
    return `${input !== null ? fmt(input) : '--'} / ${output !== null ? fmt(output) : '--'}`;
  }
  return total !== null ? fmt(total) : '--';
}

function downloadBlob(blob: Blob, filename: string) {
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

function rowsToCsv(rows: Record<string, unknown>[]): string {
  if (!rows.length) return '';
  const keys = Array.from(new Set(rows.flatMap((row) => Object.keys(row || {}))));
  const escape = (val: unknown) => {
    const str = val == null ? '' : typeof val === 'object' ? JSON.stringify(val) : String(val);
    return /[",\r\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
  };
  return [keys.map(escape).join(','), ...rows.map((row) => keys.map((k) => escape(row?.[k])).join(','))].join('\n');
}

function shortHarnessLabel(meta?: ResearchTurnMeta): string {
  const raw = cleanHarnessDisplayName(meta?.harnessName || meta?.harnessId || '');
  if (!raw) return '外置';
  if (/claude/i.test(raw)) return 'Claude';
  if (/codex/i.test(raw)) return 'Codex';
  if (/antigravity|\bagy\b/i.test(raw)) return 'Antigravity';
  if (/\bdsh\b|deepseek/i.test(raw)) return 'DeepSeek Harness';
  if (/opencode/i.test(raw)) return 'OpenCode';
  if (/openclaw/i.test(raw)) return 'OpenClaw';
  if (/hermes/i.test(raw)) return 'Hermes';
  return raw.slice(0, 14);
}

export function compactAgentBadgeLabel(
  agentLabel?: string,
  harnessId?: string,
  collabBranchId?: string,
): { display: string; full: string } {
  const full = cleanHarnessDisplayName(agentLabel || '') || (collabBranchId ? `分支 ${collabBranchId}` : '');
  const idLow = (harnessId || '').trim().toLowerCase();
  let short = '';
  if (idLow === 'builtin-claude' || /claude/i.test(idLow)) short = 'Claude Code';
  else if (idLow === 'builtin-codex' || /codex/i.test(idLow)) short = 'Codex';
  else if (idLow === 'builtin-agy' || /antigravity|\bagy\b/i.test(idLow)) short = 'Antigravity';
  else if (idLow === 'builtin-external-dsh' || /deepseek|\bdsh\b/i.test(idLow)) short = 'DeepSeek Harness';
  else if (idLow === 'builtin-opencode' || /opencode/i.test(idLow)) short = 'OpenCode';
  else if (idLow === 'builtin-openclaw' || /openclaw/i.test(idLow)) short = 'OpenClaw';
  else if (idLow === 'builtin-hermes' || /hermes/i.test(idLow)) short = 'Hermes';
  if (!short && full) {
    const segments = full.split('·').map((seg) => cleanHarnessDisplayName(seg.trim())).filter(Boolean);
    short = segments.length > 1 ? segments[segments.length - 1] : full;
  }
  return { display: short || full, full: full || short };
}

function AgentAttributionBadge({
  agentLabel,
  harnessId,
  collabBranchId,
}: {
  agentLabel?: string;
  harnessId?: string;
  collabBranchId?: string;
}) {
  const { display, full } = compactAgentBadgeLabel(agentLabel, harnessId, collabBranchId);
  if (!display) return null;
  return (
    <span
      className="fg-agent-attr-badge"
      data-agent-attribution={full}
      data-collab-branch-id={collabBranchId || undefined}
      title={full}
    >
      {harnessId && <ProviderIcon id={harnessId} size={12} className="fg-agent-attr-icon" />}
      <span>{display}</span>
    </span>
  );
}

function parseInlineCsvPreview(text: string, file: WorkspaceFileItem, maxRows = 50): FilePreviewResponse {
  const delimiter = /\.tsv$/i.test(file.name) ? '\t' : ',';
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = '';
  let inQuotes = false;
  const src = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < src.length; i += 1) {
    const ch = src[i];
    if (inQuotes) {
      if (ch === '"' && src[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else if (ch === '"') {
        inQuotes = false;
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === delimiter) {
      row.push(cell);
      cell = '';
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && src[i + 1] === '\n') i += 1;
      row.push(cell);
      if (row.some((c) => c.trim().length > 0)) rows.push(row);
      row = [];
      cell = '';
    } else {
      cell += ch;
    }
  }
  if (cell.length > 0 || row.length > 0) {
    row.push(cell);
    if (row.some((c) => c.trim().length > 0)) rows.push(row);
  }
  const columns = rows.length ? rows[0].map((c, idx) => c.trim() || `col_${idx + 1}`) : [];
  const dataRows = rows.slice(1);
  return {
    path: file.path,
    name: file.name,
    kind: 'table',
    tableFormat: /\.tsv$/i.test(file.name) ? 'tsv' : 'csv',
    mimeType: file.mimeType || 'text/csv',
    sizeBytes: file.sizeBytes,
    previewUrl: file.previewUrl || '',
    downloadUrl: file.downloadUrl || file.previewUrl || '',
    columns,
    headers: columns,
    rows: dataRows.slice(0, maxRows),
    totalRows: dataRows.length,
    totalCols: columns.length,
    truncated: dataRows.length > maxRows,
    rawText: src.slice(0, 128 * 1024),
    rawTruncated: src.length > 128 * 1024,
    sheetNames: [],
    activeSheet: '',
  };
}

interface FileTreeDirNode {
  type: 'dir';
  path: string;
  name: string;
  children: FileTreeNode[];
  fileCount: number;
}

interface FileTreeLeafNode {
  type: 'file';
  path: string;
  name: string;
  file: WorkspaceFileItem;
}

type FileTreeNode = FileTreeDirNode | FileTreeLeafNode;

function buildWorkspaceFileTree(files: WorkspaceFileItem[]): {
  nodes: FileTreeNode[];
  dirPaths: string[];
} {
  const rootChildren = new Map<string, FileTreeDirNode | FileTreeLeafNode>();
  const allDirs: string[] = [];

  function ensureDir(map: Map<string, FileTreeNode>, seg: string, fullPath: string): FileTreeDirNode {
    const existing = map.get(`d:${seg}`);
    if (existing && existing.type === 'dir') return existing;
    const node: FileTreeDirNode = {
      type: 'dir',
      path: fullPath,
      name: seg,
      children: [],
      fileCount: 0,
    };
    map.set(`d:${seg}`, node);
    allDirs.push(fullPath);
    return node;
  }

  const dirChildMaps = new WeakMap<FileTreeDirNode, Map<string, FileTreeNode>>();

  for (const file of files) {
    const cleanPath = String(file.path || file.name || '').replace(/^\/+/, '').replace(/^\.\//, '');
    const parts = cleanPath.split('/').filter(Boolean);
    if (parts.length <= 1) {
      rootChildren.set(`f:${cleanPath}`, {
        type: 'file',
        path: file.path,
        name: file.name || cleanPath,
        file,
      });
      continue;
    }
    let curMap = rootChildren;
    let curPrefix = '';
    for (let idx = 0; idx < parts.length - 1; idx += 1) {
      const seg = parts[idx];
      curPrefix = curPrefix ? `${curPrefix}/${seg}` : seg;
      const dir = ensureDir(curMap, seg, curPrefix);
      dir.fileCount += 1;
      let nextMap = dirChildMaps.get(dir);
      if (!nextMap) {
        nextMap = new Map<string, FileTreeNode>();
        dirChildMaps.set(dir, nextMap);
      }
      curMap = nextMap;
    }
    const leafName = parts[parts.length - 1];
    curMap.set(`f:${file.path}`, {
      type: 'file',
      path: file.path,
      name: leafName,
      file,
    });
  }

  function finalize(map: Map<string, FileTreeNode>): FileTreeNode[] {
    const dirs: FileTreeDirNode[] = [];
    const leaves: FileTreeLeafNode[] = [];
    for (const node of map.values()) {
      if (node.type === 'dir') {
        const childMap = dirChildMaps.get(node);
        node.children = childMap ? finalize(childMap) : [];
        dirs.push(node);
      } else {
        leaves.push(node);
      }
    }
    dirs.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'));
    leaves.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'));
    return [...dirs, ...leaves];
  }

  return {
    nodes: finalize(rootChildren),
    dirPaths: allDirs,
  };
}

function isImageFile(name: string, mime?: string): boolean {
  return Boolean((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/i.test(name));
}

function isTableFile(name: string): boolean {
  return /\.(csv|xlsx?|tsv)$/i.test(name);
}

function isTextFile(name: string): boolean {
  return /\.(md|txt|py|json|js|mjs|ts|tsx|log|yaml|yml|sql|html|css)$/i.test(name);
}

export interface FinGPTResearchPanelProps {
  sessionId?: string;
  sessionKey: string;
  sharedDesk: boolean;
  activeTab: ResearchPanelTabId;
  onTabChange: (tab: ResearchPanelTabId) => void;
  onClose?: () => void;
  running: boolean;
  sources: ResearchSource[];
  sourceDetails: Map<number, string>;
  focusedSource: number;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, offset?: number) => Promise<Record<string, unknown>[]>;
  plan: ResearchStep[];
  steps: ResearchStep[];
  turns?: ResearchTurnActivity[];
  turnMeta?: ResearchTurnMeta;
  inputFiles: WorkspaceFileItem[];
  artifactFiles: WorkspaceFileItem[];
  workspaceFiles: WorkspaceFileItem[];
  legacyFiles: { name: string; url: string }[];
  userNotes: UserNotesState;
  aiNotes: AiNoteItem[];
  todoProgress?: TodoProgress | null;
  todoTree?: TodoTreeTopic[];
  aiNoteGroups?: AiNoteGroup[];
  legacyNotes: { title: string; body: string }[];
  qualitySummary?: QualitySummary;
  legacyQuality?: string;
  legacyIssues?: string[];
  m2?: FinGPTM2Api;
  m3?: FinGPTM3Api;
  requestedFile?: { file: WorkspaceFileItem; nonce: number } | null;
  requestedActivity?: { turnId?: string; step?: ResearchStep; branchId?: string; nonce: number } | null;
  onOpenMaterialModal?: () => void;
  onExcerptToNotes?: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<void>;
  onRerunBranch?: (payload: {
    branchId: string;
    turnId?: string;
    instruction?: string;
    refreshSynthesis?: boolean;
  }) => Promise<void> | void;
  rerunningBranchId?: string;
  onQuoteFromFile?: (payload: FileQuotePayload) => void;
  canQuoteSend?: boolean;
  onOpenSource?: (n: number) => void;
  onLog?: (event: string) => void;
}

function PanelSourceItem({
  item,
  n,
  detail,
  focused,
  showKindBadge,
  historyId,
  queryRows,
  matchedFile,
  onPreviewFile,
  onExcerpt,
  onLog,
}: {
  item: ResearchSource;
  n: number;
  detail?: string;
  focused: boolean;
  showKindBadge: boolean;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, offset?: number) => Promise<Record<string, unknown>[]>;
  matchedFile?: WorkspaceFileItem;
  onPreviewFile?: (file: WorkspaceFileItem) => void;
  onExcerpt?: () => Promise<void>;
  onLog?: (event: string) => void;
}) {
  const [rows, setRows] = useState<Record<string, unknown>[]>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [excerpting, setExcerpting] = useState(false);
  const url = sanitizeHref(item.url);

  async function inspect() {
    if (rows || !item.datasetId || !queryRows) {
      setExpanded(!expanded);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const result = await queryRows(item.datasetId, historyId, item.row_offset);
      if (!result.length) throw new Error('这条快照记录暂时无法读取。');
      setRows(result);
      setExpanded(true);
    } catch (e) {
      setError(errorText(e));
      onLog?.('source_unavailable');
    } finally {
      setLoading(false);
    }
  }

  async function handleExcerpt() {
    if (!onExcerpt || excerpting) return;
    setExcerpting(true);
    try {
      await onExcerpt();
    } finally {
      setExcerpting(false);
    }
  }

  const displayTitle = item.sourceKind === 'datahub'
    ? humanizeSourceTitle(item.title || item.id)
    : (item.title || item.id);
  const providerLabel = humanizeSourceProvider(item);
  const dateLabel = formatSourceDateShort(item.sourceDate || item.asof || '');
  const machineExcerpt = item.sourceKind === 'datahub'
    ? parseDataHubMachineExcerpt(item.excerpt)
    : { recordLabel: '', rowCount: null, isMachineDump: false };
  const visibleExcerpt = machineExcerpt.isMachineDump ? '' : (item.excerpt || '');
  const channelLabel =
    item.channel &&
    item.channel !== providerLabel &&
    !(item.sourceKind === 'datahub' && /^datahub$/i.test(item.channel.trim()))
      ? item.channel
      : '';
  const kindBadge = !showKindBadge ? null : (
    item.sourceKind === 'datahub' ? (
      <Badge size="sm" tone="info" className="fg-source-kind" data-source-kind="datahub">DataHub</Badge>
    ) : item.sourceKind === 'web' ? (
      <Badge size="sm" tone="warning" className="fg-source-kind" data-source-kind="web">外部网页</Badge>
    ) : item.sourceKind === 'document' ? (
      <Badge size="sm" tone="neutral" className="fg-source-kind" data-source-kind="document">文档</Badge>
    ) : null
  );

  const providerOrigin =
    item.sourceKind === 'datahub'
      ? providerLabel && !/^datahub$/i.test(providerLabel)
        ? `DataHub · ${providerLabel}`
        : 'DataHub'
      : providerLabel;
  const metaParts = [
    providerOrigin,
    channelLabel,
    dateLabel,
    item.accessedAt && !dateLabel ? `访问时间 ${item.accessedAt}` : item.accessedAt ? `访问时间 ${item.accessedAt}` : '',
  ].filter((v) => v && v !== displayTitle && v !== item.title);
  const visitCount = Number(item.visitCount ?? 1) || 1;
  const hasSnapshotRows = Boolean(
    item.datasetId &&
    queryRows &&
    !item.datasetId.includes(':') &&
    machineExcerpt.rowCount !== 0,
  );
  const canInspectRows = Boolean(item.datasetId && queryRows && machineExcerpt.rowCount !== 0);

  const columns = useMemo(() => (rows && rows.length ? pickSnapshotColumns(rows.slice(0, 10)) : []), [rows]);

  return (
    <li
      id={`fg-source-${n}`}
      className="fg-source-card"
      tabIndex={-1}
      data-active={focused}
      data-expanded={expanded ? 'true' : undefined}
      data-clickable={hasSnapshotRows || Boolean(matchedFile && onPreviewFile) || Boolean(url) ? 'true' : undefined}
      data-source-index={n}
      data-source-kind={item.sourceKind || undefined}
    >
      <div
        className="fg-source-row-main"
        onClick={
          hasSnapshotRows
            ? (ev) => {
                if ((ev.target as HTMLElement)?.closest('a, button')) return;
                void inspect();
              }
            : undefined
        }
      >
        <span className="fg-source-id is-num" aria-label={`S${n}`}>{String(n).padStart(2, '0')}</span>
        <div className="fg-source-body" data-snapshot={Boolean(item.datasetId)}>
          <div className="fg-source-head">
            <strong>
              {url ? (
                <a href={url} target="_blank" rel="noopener noreferrer">
                  {displayTitle}
                  {item.sourceKind === 'web' && <ShellIcon name="externalLink" />}
                </a>
              ) : matchedFile && onPreviewFile ? (
                <button type="button" className="fg-link-button" onClick={() => onPreviewFile(matchedFile)}>
                  {displayTitle}
                </button>
              ) : canInspectRows ? (
                <button type="button" className="fg-source-title-btn" onClick={() => void inspect()}>
                  {displayTitle}
                </button>
              ) : (
                displayTitle
              )}
            </strong>
            {kindBadge}
            <AgentAttributionBadge agentLabel={item.agentLabel} harnessId={item.harnessId} collabBranchId={item.collabBranchId} />
          </div>
          {detail ? (
            <div className="fg-source-detail-inline">
              <small className="fg-ref-meta">
                {metaParts.join(' · ')}
                {visitCount > 1 && (
                  <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                    {metaParts.length ? ' · ' : ''}引用 {visitCount} 次
                  </span>
                )}
              </small>
              <p>{detail}</p>
              {item.asof && <small>来源时间 {formatSourceDateShort(item.asof)}</small>}
            </div>
          ) : (
            <small className="fg-ref-meta">
              {metaParts.join(' · ')}
              {visitCount > 1 && (
                <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                  {metaParts.length ? ' · ' : ''}引用 {visitCount} 次
                </span>
              )}
            </small>
          )}
          {visibleExcerpt && <p className="fg-source-excerpt">{visibleExcerpt}</p>}
        </div>
        <div className="fg-source-trail">
          {onExcerpt && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action fg-source-bookmark-btn"
              pending={excerpting}
              aria-label={`摘录 ${displayTitle} 到笔记`}
              data-tooltip="摘录到笔记"
              onClick={() => void handleExcerpt()}
            >
              <ShellIcon name="bookmark" />
            </Button>
          )}
          {matchedFile && onPreviewFile && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              aria-label={`预览文档 ${displayTitle}`}
              data-tooltip="预览文档"
              onClick={() => onPreviewFile(matchedFile)}
            >
              <ShellIcon name="eye" />
            </Button>
          )}
          {hasSnapshotRows ? (
            <button
              type="button"
              className="fg-source-inspect-pill"
              data-source-inspect="true"
              aria-expanded={expanded}
              aria-label={expanded ? '收起数据' : '查看数据'}
              disabled={loading}
              onClick={() => void inspect()}
            >
              <span className="is-num">{loading ? '读取中' : machineExcerpt.recordLabel || '数据'}</span>
              <ShellIcon name="chevronDown" />
            </button>
          ) : machineExcerpt.rowCount === 0 ? (
            <span className="fg-source-empty-tag">无数据</span>
          ) : null}
        </div>
      </div>
      {error && <small role="alert" className="fg-error fg-source-err">{error}</small>}
      {expanded && rows && (
        <div className="fg-source-rows" data-source-rows="true">
          <div className="fg-source-rows-head">
            <small className="is-num">
              {item.row_offset === undefined ? `原始快照前 ${rows.length} 行` : `原始快照第 ${item.row_offset + 1} 行`}
            </small>
            <Button
              size="sm"
              variant="ghost"
              className="fg-source-csv-btn"
              onClick={() => downloadBlob(new Blob([rowsToCsv(rows)], { type: 'text/csv;charset=utf-8' }), `${item.id || 'data'}.csv`)}
            >
              <ShellIcon name="download" />
              导出 CSV
            </Button>
          </div>
          {columns.length > 0 ? (
            <div className="fg-mini-table-wrap">
              <table className="fg-mini-table">
                <thead>
                  <tr>
                    {columns.map((col) => (
                      <th key={col}>{SNAPSHOT_COLUMN_LABELS[col.toLowerCase()] || SNAPSHOT_COLUMN_LABELS[col] || col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(0, 10).map((row, rIdx) => (
                    <tr key={rIdx}>
                      {columns.map((col) => {
                        const cell = formatSnapshotCell(col, row?.[col], row);
                        return (
                          <td
                            key={col}
                            className={cell.numeric ? 'is-num' : undefined}
                            data-tone={cell.tone}
                          >
                            {cell.text}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <pre>{JSON.stringify(rows, null, 2)}</pre>
          )}
        </div>
      )}
    </li>
  );
}

function parseArgsJson(raw?: string): Record<string, unknown> | null {
  if (!raw || !raw.trim()) return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

export function unwrapStepDisplay(
  step: Pick<ResearchStep, 'kind' | 'name' | 'innerToolName' | 'skillId' | 'skillName' | 'title' | 'args' | 'hint'>,
): { realToolName: string; paramHint: string; skillName: string; displayLabel: string } {
  const argsObj = parseArgsJson(step.args);
  const rawName = (step.name || '').trim();
  const strippedRaw = rawName.replace(/^mcp__[a-z0-9_-]+__/i, '');
  let inner = (step.innerToolName || '').trim();
  if (!inner && /^rwb_datahub_execute_tool$/i.test(strippedRaw) && argsObj) {
    inner = String(argsObj.tool_name || argsObj.tool || argsObj.name || '').trim();
  }
  const realToolName = (inner || strippedRaw).replace(/^mcp__[a-z0-9_-]+__/i, '');
  const skillName = (
    step.skillName ||
    step.skillId ||
    (argsObj ? String(argsObj.skill_name || argsObj.skill_id || '') : '')
  ).trim();

  let paramHint = (step.hint || '').trim();
  if (!paramHint && argsObj) {
    const nestedRaw = argsObj.arguments ?? argsObj.arguments_json ?? argsObj.params;
    const nestedObj =
      nestedRaw && typeof nestedRaw === 'object' && !Array.isArray(nestedRaw)
        ? (nestedRaw as Record<string, unknown>)
        : typeof nestedRaw === 'string'
          ? parseArgsJson(nestedRaw)
          : null;
    const src = nestedObj || argsObj;
    const val =
      src.query ??
      src.keyword ??
      src.asset ??
      src.assets ??
      src.symbol ??
      src.symbols ??
      src.code ??
      src.codes ??
      src.name ??
      src.path ??
      src.file_path ??
      src.dataset ??
      src.series ??
      src.index ??
      src.metric ??
      src.command ??
      '';
    paramHint = Array.isArray(val) ? val.slice(0, 3).map(String).join('、') : String(val || '').trim().slice(0, 72);
  }

  const rawTitle = (step.title || '').trim();
  let displayLabel = rawTitle;
  if (skillName) {
    displayLabel = rawTitle && rawTitle.includes(skillName) ? rawTitle : skillName;
  } else if (
    realToolName &&
    (!rawTitle ||
      rawTitle === rawName ||
      /rwb_datahub_execute_tool|mcp__rwb-datahub__/i.test(rawTitle))
  ) {
    displayLabel = paramHint && paramHint !== realToolName ? `${realToolName} · ${paramHint}` : realToolName;
  }
  return { realToolName, paramHint, skillName, displayLabel: displayLabel || realToolName || '执行步骤' };
}

export function classifyStepVisual(
  step: Pick<ResearchStep, 'kind' | 'name' | 'innerToolName' | 'skillId' | 'skillName' | 'title' | 'args' | 'hint' | 'status' | 'reason'>,
  { legacyAlphaDesk = false }: { legacyAlphaDesk?: boolean } = {},
): { icon: string; verb: string; cleanTitle: string } {
  const kind = (step.kind || '').toLowerCase();
  const unwrapped = unwrapStepDisplay(step);
  const name = unwrapped.realToolName || (step.name || '').trim();
  const title = unwrapped.displayLabel || (step.title || '').trim();
  const combined = `${step.name || ''} ${name} ${title}`.toLowerCase();
  const isRunning = step.status === 'running' || step.status === 'in_progress';
  const isFailed = step.status === 'failed';

  if (kind === 'thinking') {
    return { icon: 'brain', verb: '', cleanTitle: title || '思考过程' };
  }
  if (
    kind === 'skill' ||
    Boolean(unwrapped.skillName) ||
    /^(?:get_skill_guide|read_skill_asset|load_skill|skill)$/i.test(name) ||
    /调用技能|加载技能/.test(title)
  ) {
    const stripped = title.replace(/^(?:已?调用技能|加载研究技能|加载技能)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'bookOpen',
      verb: isRunning ? '正在调用技能' : '调用技能',
      cleanTitle: unwrapped.skillName || stripped || name,
    };
  }
  if (kind === 'review') {
    return { icon: 'shield', verb: '', cleanTitle: title || '证据核验' };
  }
  if (/steered|纠偏/.test(combined)) {
    return { icon: 'refresh', verb: '', cleanTitle: title || '研究方向已纠偏' };
  }
  if (kind === 'command' || /^(exec|bash|shell|run_command|execute_command)$/i.test(name) || /执行命令|\bbash\b|\bexec\b/.test(combined)) {
    const stripped = title.replace(/^执行命令\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'terminal',
      verb: isRunning ? '正在执行' : '执行命令',
      cleanTitle: stripped && !/^exec$/i.test(stripped) ? stripped : name || 'exec',
    };
  }
  if (kind === 'file_read' || /^(read|read_file|view_file|cat|head|grep|glob|ls|list_dir)$/i.test(name) || /\bread\b|读取文件/.test(combined)) {
    const stripped = title.replace(/^(?:已读取|正在读取|读取)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'eye',
      verb: isRunning ? '正在读取' : '已读取',
      cleanTitle: stripped || name,
    };
  }
  if (
    kind === 'file' ||
    kind === 'file_write' ||
    /^(write|edit|multiedit|write_file|edit_file|create_file|update_file|apply_patch)$/i.test(name) ||
    /写入文件|编辑文件|创建文件|修改文件/.test(combined)
  ) {
    const isEdit = /edit|update|patch|修改|编辑/i.test(combined);
    const stripped = title.replace(/^(?:新建|更新|写入文件|编辑文件|创建文件|修改文件)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'fileEdit',
      verb: isEdit ? '编辑文件' : '写入文件',
      cleanTitle: stripped || title || name,
    };
  }
  if (kind === 'web_search' || /web_?search|web_?fetch|联网搜索|tavily|perplexity|search_web/i.test(combined)) {
    const stripped = title.replace(/^联网搜索\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'globe',
      verb: isRunning ? '正在搜索' : '联网搜索',
      cleanTitle: stripped || name,
    };
  }
  if (
    Boolean(SOURCE_TOOL_LABELS[name.toLowerCase()]) ||
    /mcp__rwb-datahub__|rwb_|search_assets|get_stock_|get_index_|get_intel_|get_economic_|get_fund_|get_macro_|get_quant_|get_bond_|get_futures_|get_commodity_|get_industry_|get_option_|get_earnings_|get_global_|search_announcements|search_research_reports|get_financial_news|query_external_dataset|datahub|pit_/i.test(
      combined,
    )
  ) {
    const verb = legacyAlphaDesk
      ? step.reason === '未确认完成'
        ? '结果未确认'
        : isFailed
          ? '检索失败'
          : isRunning
            ? '正在检索'
            : '完成检索'
      : isRunning
        ? '正在查询'
        : isFailed
          ? '查询失败'
          : '查询数据';
    return { icon: 'database', verb, cleanTitle: title || name };
  }
  if (kind === 'step') {
    return { icon: 'terminal', verb: '', cleanTitle: title || name || '执行步骤' };
  }
  const fallbackVerb = legacyAlphaDesk
    ? step.reason === '未确认完成'
      ? '结果未确认'
      : isFailed
        ? '检索失败'
        : isRunning
          ? '正在检索'
          : '完成检索'
    : isRunning
      ? '正在执行'
      : isFailed
        ? '执行失败'
        : '调用工具';
  return { icon: 'hammer', verb: fallbackVerb, cleanTitle: title || name || '执行步骤' };
}

function shortEngineLabel(raw?: string | null): string {
  const cleaned = cleanHarnessDisplayName(raw || '');
  return cleaned.replace(/\s+CLI$/i, '').trim() || cleaned;
}

function formatJsonPretty(raw?: string): string {
  const text = (raw || '').trim();
  if (!text) return '';
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function PanelStepRow({
  step,
  recoveredRetry = false,
  hideBranchBadge = false,
  onSelect,
}: {
  step: ResearchStep;
  recoveredRetry?: boolean;
  hideBranchBadge?: boolean;
  onSelect?: (step: ResearchStep, label: string) => void;
}) {
  const visual = classifyStepVisual(step);
  const info = humanizeActivityStep(step, visual);
  const isRunning = step.status === 'running' || step.status === 'in_progress';
  const isFailed = step.status === 'failed' || step.status === 'error';
  const hasArgs = Boolean(step.args && step.args !== '{}');
  const hasDetail = Boolean(step.detail && step.detail.trim());
  const hasReason = Boolean(step.reason && step.reason.trim());
  const expandable = hasArgs || hasDetail || hasReason;
  const isMutedNoise = !expandable && Boolean(info.noiseKey);
  const iconName = isRunning ? 'loaderDashed' : visual.icon;
  const iconTone = isFailed && !recoveredRetry ? 'failed' : isRunning ? 'running' : info.isThinking ? 'thinking' : 'done';

  const rowInner = (
    <>
      <span className="fg-step-icon" data-tone={iconTone} aria-hidden="true">
        <ShellIcon name={iconName} />
      </span>
      <span className="fg-panel-step-title" title={info.label.length > 36 ? info.label : undefined}>
        {info.label}
      </span>
      {!hideBranchBadge && (
        <AgentAttributionBadge agentLabel={step.agentLabel} harnessId={step.harnessId} collabBranchId={step.collabBranchId} />
      )}
      {isFailed && (
        recoveredRetry ? (
          <span className="fg-step-retry-tag">已重试</span>
        ) : (
          <span className="fg-step-fail-tag">失败</span>
        )
      )}
      {step.ms !== undefined && !isFailed && <span className="fg-panel-step-ms is-num">{formatDuration(step.ms)}</span>}
      {expandable && (
        <span className="fg-step-chevron" aria-hidden="true">
          <ShellIcon name="chevronRight" />
        </span>
      )}
    </>
  );

  return (
    <div
      className="fg-panel-step"
      data-status={step.status}
      data-kind={step.kind || 'tool'}
      data-thinking={info.isThinking ? 'true' : undefined}
      data-muted={isMutedNoise ? 'true' : undefined}
      data-retry-failure={recoveredRetry ? 'true' : undefined}
      data-step-icon={iconName}
    >
      {expandable ? (
        <button
          type="button"
          className="fg-panel-step-trigger"
          data-activity-step-open="true"
          onClick={() => onSelect?.(step, info.label)}
        >
          {rowInner}
        </button>
      ) : (
        <div className="fg-panel-step-trigger fg-panel-step-static">{rowInner}</div>
      )}
    </div>
  );
}

function PanelStepGroupRow({
  label,
  steps,
  hideBranchBadge = false,
  onSelect,
}: {
  label: string;
  steps: ResearchStep[];
  hideBranchBadge?: boolean;
  onSelect?: (step: ResearchStep, label: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const groupIcon = steps.length > 0 ? classifyStepVisual(steps[0]).icon : 'hammer';
  return (
    <div className="fg-panel-step-group" data-open={open ? 'true' : undefined}>
      <button
        type="button"
        className="fg-panel-step-trigger fg-panel-step-group-trigger"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="fg-step-icon" data-tone="thinking" aria-hidden="true">
          <ShellIcon name={groupIcon} />
        </span>
        <span className="fg-panel-step-title">{label}</span>
        <span className="fg-panel-step-group-count is-num">× {steps.length}</span>
        <span className="fg-step-chevron" aria-hidden="true">
          <ShellIcon name={open ? 'chevronDown' : 'chevronRight'} />
        </span>
      </button>
      {open && (
        <div className="fg-panel-step-group-items">
          {steps.map((st, idx) => (
            <PanelStepRow key={st.callId || st.seq || idx} step={st} hideBranchBadge={hideBranchBadge} onSelect={onSelect} />
          ))}
        </div>
      )}
    </div>
  );
}

function renderMiddleTruncatedText(text: string): React.ReactNode {
  if (!text || text.length < 15) return text;
  const dotIdx = text.lastIndexOf('.');
  const extLen = dotIdx > 0 && text.length - dotIdx <= 6 ? text.length - dotIdx : 0;
  let tailLen = extLen > 0
    ? Math.min(Math.max(extLen + 5, 8), 10)
    : Math.min(8, Math.floor(text.length * 0.4));
  const candidateTail = text.slice(-tailLen);
  if (/[\u3400-\u9fff]/.test(candidateTail)) {
    tailLen = extLen > 0 ? Math.min(extLen + 3, 8) : Math.min(5, tailLen);
  }
  if (text.length - tailLen < 6) return text;
  const head = text.slice(0, text.length - tailLen);
  const tail = text.slice(text.length - tailLen);
  return (
    <>
      <span className="fg-mid-trunc-head">{head}</span>
      <span className="fg-mid-trunc-tail">{tail}</span>
    </>
  );
}

function WorkspaceFileRowItem({
  file,
  isInput,
  busyPath,
  activeInTabs,
  treeDepth = 0,
  showAttribution = false,
  onToggleInclude,
  onDeleteInput,
  onOpenTab,
  onFullscreenPreview,
}: {
  file: WorkspaceFileItem;
  isInput: boolean;
  busyPath: string;
  sessionId?: string;
  m2?: FinGPTM2Api;
  activeInTabs?: boolean;
  treeDepth?: number;
  showAttribution?: boolean;
  onToggleInclude?: (file: WorkspaceFileItem, next: boolean) => void;
  onDeleteInput?: (file: WorkspaceFileItem) => void;
  onOpenTab?: (file: WorkspaceFileItem) => void;
  onFullscreenPreview: (file: WorkspaceFileItem) => void;
}) {
  const downloadHref = sanitizeHref(file.downloadUrl || file.previewUrl);
  const isBusy = busyPath === file.path;
  const compactTreeLeaf = !isInput;
  const fullTooltip = [
    file.path,
    formatFileSize(file.sizeBytes),
    file.agentLabel ? `生成：${file.agentLabel}` : '',
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <li
      className={`fg-workspace-file-row${compactTreeLeaf ? ' fg-tree-leaf' : ''}`}
      style={compactTreeLeaf ? ({ '--fg-tree-depth': treeDepth } as React.CSSProperties) : undefined}
      data-workspace-file={file.path}
      data-included={isInput ? String(file.includedInTurn !== false) : undefined}
      data-tab-active={activeInTabs ? 'true' : undefined}
    >
      <div className="fg-workspace-file-head">
        <button
          type="button"
          className="fg-file-row-main"
          data-open-file-tab={file.path}
          data-drill-file={file.path}
          aria-label={`打开 ${file.name}`}
          onClick={() => {
            if (onOpenTab) onOpenTab(file);
            else onFullscreenPreview(file);
          }}
        >
          <FileTypeIcon name={file.name} mimeType={file.mimeType} sourceType={file.sourceType} size={14} />
          <span className="fg-file-row-copy">
            <span
              className={`fg-workspace-file-name${compactTreeLeaf ? ' fg-mid-trunc' : ''}`}
              data-tooltip={fullTooltip || file.path}
            >
              {compactTreeLeaf ? renderMiddleTruncatedText(file.title || file.name) : (file.title || file.name)}
            </span>
            {!compactTreeLeaf && (
              <small className="fg-file-row-meta">
                {isInput && file.includedInTurn === false ? (
                  <span className="fg-file-excluded-label">已排除</span>
                ) : (
                  <>
                    {isInput && file.sourceType && <span>{SOURCE_TYPE_LABELS[file.sourceType] || CATEGORY_LABELS[file.category] || file.category}</span>}
                    {formatFileSize(file.sizeBytes) && <span className="is-num">{formatFileSize(file.sizeBytes)}</span>}
                    {showAttribution && (
                      <AgentAttributionBadge agentLabel={file.agentLabel} harnessId={file.harnessId} collabBranchId={file.collabBranchId} />
                    )}
                  </>
                )}
              </small>
            )}
          </span>
          {compactTreeLeaf && showAttribution && file.collabBranchId && (
            <AgentAttributionBadge agentLabel={file.agentLabel} harnessId={file.harnessId} collabBranchId={file.collabBranchId} />
          )}
        </button>
        <div className="fg-workspace-file-actions fg-hover-actions">
          {isInput && onToggleInclude && (() => {
            const included = file.includedInTurn !== false;
            return (
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                aria-label={`本轮包含 ${file.name}`}
                aria-pressed={included}
                data-toggle-include={file.path}
                data-tooltip={included ? '暂不带入本轮上下文' : '恢复带入本轮上下文'}
                disabled={isBusy}
                onClick={() => onToggleInclude(file, !included)}
              >
                <ShellIcon name={included ? 'eyeOff' : 'checkCircle'} />
              </Button>
            );
          })()}
          <Button
            size="sm"
            variant="ghost"
            className="fg-icon-action"
            aria-label={`全屏预览 ${file.name}`}
            data-tooltip="全屏预览"
            onClick={() => onFullscreenPreview(file)}
          >
            <ShellIcon name="maximize" />
          </Button>
          {downloadHref && (
            <a
              className="rwb-button fg-icon-action"
              data-variant="ghost"
              data-size="sm"
              href={downloadHref}
              download={file.name}
              aria-label={`下载 ${file.name}`}
              data-tooltip="下载"
            >
              <ShellIcon name="download" />
            </a>
          )}
          {isInput && onDeleteInput && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              disabled={isBusy}
              aria-label={`移除 ${file.name}`}
              data-tooltip="移除材料"
              onClick={() => onDeleteInput(file)}
            >
              <ShellIcon name="trash" />
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

export function FinGPTFilePreviewModal({
  file,
  sessionId,
  m2,
  onClose,
  onOpenInPanel,
}: {
  file: WorkspaceFileItem | null;
  sessionId?: string;
  m2?: FinGPTM2Api;
  onClose: () => void;
  onOpenInPanel?: (file: WorkspaceFileItem) => void;
}) {
  const [previewData, setPreviewData] = useState<FilePreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const m2Ref = useRef(m2);
  m2Ref.current = m2;
  const reqIdRef = useRef(0);

  async function loadPreview(target: WorkspaceFileItem, sheet = '') {
    const reqId = ++reqIdRef.current;
    setPreviewLoading(true);
    setPreviewError('');
    try {
      const api = m2Ref.current;
      if (api && sessionId) {
        const data = await api.previewFile(target.path, { sheet, maxRows: 200 });
        if (reqId !== reqIdRef.current) return;
        setPreviewData(data);
        return;
      }
      const url = sanitizeHref(target.previewUrl) || '';
      const dl = sanitizeHref(target.downloadUrl || target.previewUrl) || '';
      if (isImageFile(target.name, target.mimeType)) {
        setPreviewData({
          path: target.path, name: target.name, kind: 'image', mimeType: target.mimeType || 'image/png',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (/\.pdf$/i.test(target.name)) {
        setPreviewData({
          path: target.path, name: target.name, kind: 'pdf', mimeType: 'application/pdf',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (isTableFile(target.name) && url) {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
        if (reqId !== reqIdRef.current) return;
        setPreviewData(parseInlineCsvPreview(await res.text(), target, 200));
      } else if (isTextFile(target.name) && url) {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
        if (reqId !== reqIdRef.current) return;
        setPreviewData({
          path: target.path, name: target.name, kind: 'text', mimeType: target.mimeType || 'text/plain',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl, text: await res.text(),
        });
      } else {
        setPreviewData({
          path: target.path, name: target.name, kind: 'binary', mimeType: target.mimeType || 'application/octet-stream',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      }
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setPreviewError(errorText(err));
      setPreviewData(null);
    } finally {
      if (reqId === reqIdRef.current) setPreviewLoading(false);
    }
  }

  useEffect(() => {
    if (!file) {
      reqIdRef.current += 1;
      setPreviewData(null);
      setPreviewError('');
      setPreviewLoading(false);
      return;
    }
    void loadPreview(file);
  }, [file, sessionId]);

  const pathSegments = (file?.path || '').split('/').filter(Boolean);

  return (
    <GlassModal
      open={Boolean(file)}
      size="xl"
      className="fg-file-preview-modal"
      title={
        file ? (
          <span className="fg-file-preview-title">
            <FileTypeIcon name={file.name} size={15} />
            <span>{file.name}</span>
          </span>
        ) : '文件预览'
      }
      headerActions={
        file && onOpenInPanel ? (
          <Button
            variant="ghost"
            size="sm"
            className="fg-preview-dock-btn"
            data-preview-open-in-panel="true"
            onClick={() => onOpenInPanel(file)}
          >
            <ShellIcon name="panelRight" />
            <span>在面板中打开</span>
          </Button>
        ) : undefined
      }
      onClose={onClose}
    >
      {file && (
        <div className="fg-file-preview-dialog" data-file-preview-modal="true" data-preview-file-path={file.path}>
          <div className="fg-file-preview-bar">
            <div className="fg-file-preview-meta">
              <span className="fg-file-preview-crumb">
                {pathSegments.map((seg, idx) => (
                  <React.Fragment key={`${seg}-${idx}`}>
                    {idx > 0 && <span className="fg-file-preview-crumb-sep" aria-hidden="true">›</span>}
                    <span className={idx === pathSegments.length - 1 ? 'is-current' : ''}>{seg}</span>
                  </React.Fragment>
                ))}
              </span>
              {formatFileSize(previewData?.sizeBytes ?? file.sizeBytes) && (
                <small className="is-num">{formatFileSize(previewData?.sizeBytes ?? file.sizeBytes)}</small>
              )}
              {previewData?.kind === 'table' && previewData.totalRows !== undefined && (
                <small className="is-num">
                  共 {previewData.totalRows} 行{previewData.truncated ? '（预览前 200 行）' : ''}
                </small>
              )}
            </div>
            <div className="fg-file-preview-actions">
              {previewData?.text && (
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label="复制文件内容"
                  data-tooltip="复制文件内容"
                  onClick={() => {
                    void navigator.clipboard?.writeText(previewData.text || '').then(() => notifyToast('已复制文件内容'));
                  }}
                >
                  <ShellIcon name="copy" />
                </Button>
              )}
              {(previewData?.downloadUrl || file.downloadUrl || file.previewUrl) && (
                <a
                  className="rwb-button"
                  data-variant="ghost"
                  data-size="sm"
                  aria-label="下载原文件"
                  data-tooltip="下载原文件"
                  href={sanitizeHref(previewData?.downloadUrl || file.downloadUrl || file.previewUrl)}
                  download={file.name}
                >
                  <ShellIcon name="download" />
                </a>
              )}
            </div>
          </div>

          {previewLoading && <p className="fg-empty" role="status">正在加载文件预览…</p>}
          {previewError && <p role="alert" className="fg-error">{previewError}</p>}

          {!previewLoading && previewData && (
            <div className="fg-file-preview-stage" data-preview-kind={previewData.kind}>
              {previewData.kind === 'chart' && (previewData.chartSpec || parseInteractiveChartSpec(previewData.text)) && (
                <FinGPTInteractiveChart spec={(previewData.chartSpec || parseInteractiveChartSpec(previewData.text))!} />
              )}

              {previewData.kind === 'image' && (
                <img src={sanitizeHref(previewData.previewUrl)} alt={previewData.name} />
              )}

              {previewData.kind === 'table' && (
                <FinGPTSpreadsheetViewer
                  preview={previewData}
                  loadingSheet={previewLoading}
                  showDownload={false}
                  onSelectSheet={(sheet) => void loadPreview(file, sheet)}
                />
              )}

              {previewData.kind === 'text' && (
                <div className="fg-preview-text-stage">
                  {previewData.truncated && (
                    <div className="fg-preview-truncated" role="status">文件较大，已截断展示，可下载原文件查看完整内容。</div>
                  )}
                  {/\.md$/i.test(previewData.name) ? (
                    <div className="fg-body">
                      <SafeMarkdown
                        content={previewData.text || ''}
                        resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                      />
                    </div>
                  ) : (
                    <FinGPTCodeViewer code={previewData.text || ''} filename={previewData.name} />
                  )}
                </div>
              )}

              {previewData.kind === 'pdf' && (
                <iframe
                  className="fg-preview-pdf"
                  title={previewData.name}
                  src={sanitizeHref(previewData.previewUrl)}
                />
              )}

              {previewData.kind === 'binary' && (
                <div className="fg-preview-binary">
                  <ShellIcon name="document" />
                  <p>当前文件类型暂不支持在线预览，请下载到本地打开。</p>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </GlassModal>
  );
}

export function FinGPTResearchPanel({
  sessionId,
  sessionKey,
  sharedDesk,
  activeTab,
  onTabChange,
  onClose,
  running,
  sources,
  sourceDetails,
  focusedSource,
  historyId,
  queryRows,
  plan,
  steps,
  turns,
  turnMeta,
  inputFiles,
  artifactFiles,
  workspaceFiles,
  legacyFiles,
  userNotes,
  aiNotes,
  todoProgress,
  todoTree,
  aiNoteGroups,
  legacyNotes,
  qualitySummary,
  legacyQuality,
  legacyIssues,
  m2,
  m3,
  requestedFile,
  requestedActivity,
  onOpenMaterialModal,
  onExcerptToNotes,
  onRerunBranch,
  rerunningBranchId,
  onQuoteFromFile,
  canQuoteSend = true,
  onLog,
}: FinGPTResearchPanelProps) {
  const [sourceFilter, setSourceFilter] = useState<'all' | 'datahub' | 'web' | 'document'>('all');
  const showAgentAttribution = useMemo(() => {
    const harnesses = new Set<string>();
    const add = (id?: string) => {
      const clean = String(id || '').trim().toLowerCase();
      if (clean) harnesses.add(clean);
    };
    add(turnMeta?.harnessId);
    for (const br of turnMeta?.collaborationMeta?.branches || []) add(br.harnessId);
    for (const t of turns || []) {
      add(t.turnMeta?.harnessId);
      for (const br of t.turnMeta?.collaborationMeta?.branches || []) add(br.harnessId);
      for (const st of t.steps || []) add(st.harnessId);
    }
    for (const s of sources) add(s.harnessId);
    for (const st of steps) add(st.harnessId);
    for (const f of [...inputFiles, ...artifactFiles, ...workspaceFiles]) add(f.harnessId);
    return harnesses.size >= 2;
  }, [turnMeta, turns, sources, steps, inputFiles, artifactFiles, workspaceFiles]);
  const [selectedSourceDetail, setSelectedSourceDetail] = useState<{ item: ResearchSource; n: number } | null>(null);
  const [selectedSourceRows, setSelectedSourceRows] = useState<Record<string, unknown>[] | null>(null);
  const [selectedSourceLoading, setSelectedSourceLoading] = useState(false);
  const [selectedSourceError, setSelectedSourceError] = useState('');
  const [sourceTableSort, setSourceTableSort] = useState<{ col: string; dir: 'asc' | 'desc' } | null>(null);
  const [copiedCellText, setCopiedCellText] = useState('');
  const copiedCellTimerRef = useRef<number | null>(null);
  const drillCopyTimerRef = useRef<number | null>(null);
  const activityCopyTimerRef = useRef<number | null>(null);
  const sourceReqIdRef = useRef(0);
  const [gapsOpen, setGapsOpen] = useState(false);
  const [sourceExcerpting, setSourceExcerpting] = useState(false);
  const [sourceViewMode, setSourceViewMode] = useState<'auto' | 'grouped' | 'list'>('auto');
  const [collapsedSourceGroups, setCollapsedSourceGroups] = useState<Record<string, boolean>>({});
  const [sourceLimit, setSourceLimit] = useState(BATCH_SIZE);
  const [stepLimit, setStepLimit] = useState(BATCH_SIZE);
  const [selectedActivityTurn, setSelectedActivityTurn] = useState<string>('all');
  const [activityOnlyFailed, setActivityOnlyFailed] = useState(false);
  const [showRecoveredRetries, setShowRecoveredRetries] = useState(false);
  const [expandedThinkingStreams, setExpandedThinkingStreams] = useState<Record<string, boolean>>({});
  const [selectedActivityDetail, setSelectedActivityDetail] = useState<{ step: ResearchStep; label: string } | null>(null);
  const [selectedSubagentRef, setSelectedSubagentRef] = useState<{ branchId: string; turnId?: string } | null>(null);
  const [expandedSubagentArtifacts, setExpandedSubagentArtifacts] = useState<Record<string, boolean>>({});
  const [rerunEditor, setRerunEditor] = useState<{ branchId: string; turnId?: string; scope: 'row' | 'detail' } | null>(null);
  const [rerunInstruction, setRerunInstruction] = useState('');
  const [rerunRefreshSynthesis, setRerunRefreshSynthesis] = useState(true);
  useEffect(() => {
    if (running) setRerunEditor(null);
  }, [running]);
  const [activityCopied, setActivityCopied] = useState(false);
  const [collapsedRounds, setCollapsedRounds] = useState<Record<string, boolean>>({});
  const [busyPath, setBusyPath] = useState('');
  const [fileError, setFileError] = useState('');

  // Right-Panel Multi-File Tab Bar + Drill-In Reader state
  const [openFileTabs, setOpenFileTabs] = useState<WorkspaceFileItem[]>([]);
  const [activeFileTabPath, setActiveFileTabPath] = useState<string | null>(null);
  const [tabPreviews, setTabPreviews] = useState<Record<string, { data: FilePreviewResponse | null; loading: boolean; error: string }>>({});
  const tabReqIdsRef = useRef<Record<string, number>>({});

  // T3 Code Collapsible & Resizable File Tree state
  const [fileTreeQuery, setFileTreeQuery] = useState('');
  const [collapsedDirs, setCollapsedDirs] = useState<Record<string, boolean>>({});
  const [refreshedWorkspaceFiles, setRefreshedWorkspaceFiles] = useState<WorkspaceFileItem[] | null>(null);
  const [refreshingFiles, setRefreshingFiles] = useState(false);
  const [sideTreeOpen, setSideTreeOpen] = useState(true);
  const DRILL_TREE_WIDTH_KEY = 'rwb.fingpt.drill_tree_width';
  const DRILL_TREE_MIN_WIDTH = 140;
  const DRILL_TREE_DEFAULT_WIDTH = 232;
  const DRILL_TREE_MAX_WIDTH = 440;
  const DRILL_MIN_READER_WIDTH = 280;
  const [drillTreePreferredWidth, setDrillTreePreferredWidth] = useState<number>(() => {
    try {
      const raw = globalThis.localStorage?.getItem(DRILL_TREE_WIDTH_KEY);
      const parsed = raw ? Number(raw) : NaN;
      if (Number.isFinite(parsed) && parsed >= DRILL_TREE_MIN_WIDTH && parsed <= DRILL_TREE_MAX_WIDTH) {
        return Math.round(parsed);
      }
    } catch {
      /* ignore storage errors */
    }
    return DRILL_TREE_DEFAULT_WIDTH;
  });
  const [drillSplitWidth, setDrillSplitWidth] = useState(0);
  const [drillTreeDragging, setDrillTreeDragging] = useState(false);
  const drillSplitRef = useRef<HTMLDivElement | null>(null);
  const drillTreeDragRef = useRef<{ id: number; startX: number; startWidth: number } | null>(null);
  const drillReaderRef = useRef<HTMLDivElement | null>(null);
  const drillQuoteInputRef = useRef<HTMLTextAreaElement | null>(null);
  const [drillSelectionBar, setDrillSelectionBar] = useState<{
    text: string;
    prefix?: string;
    suffix?: string;
    heading: string;
    path: string;
    top: number;
    left: number;
  } | null>(null);
  const [drillQuoteEditor, setDrillQuoteEditor] = useState<{
    text: string;
    prefix?: string;
    suffix?: string;
    heading: string;
    path: string;
    top: number;
    left: number;
    note: string;
  } | null>(null);

  useEffect(() => {
    setDrillSelectionBar(null);
    setDrillQuoteEditor(null);
  }, [activeFileTabPath, sessionKey]);

  useEffect(() => {
    if (drillQuoteEditor) {
      requestAnimationFrame(() => drillQuoteInputRef.current?.focus());
    }
  }, [drillQuoteEditor?.text, drillQuoteEditor?.path]);

  useEffect(() => {
    if (!drillSelectionBar && !drillQuoteEditor) return;
    const onDocDown = (ev: MouseEvent) => {
      const target = ev.target as HTMLElement | null;
      if (drillSelectionBar && target && !target.closest?.('[data-drill-selection-toolbar="true"]')) {
        setDrillSelectionBar(null);
      }
      if (drillQuoteEditor && target && !target.closest?.('[data-drill-quote-popover="true"]')) {
        setDrillQuoteEditor(null);
      }
    };
    const onDocKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        setDrillSelectionBar(null);
        setDrillQuoteEditor(null);
      }
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onDocKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onDocKey);
    };
  }, [drillSelectionBar, drillQuoteEditor]);

  const captureDrillMarkdownSelection = (file: WorkspaceFileItem) => {
    if (!onQuoteFromFile) return;
    const sel = typeof globalThis.getSelection === 'function' ? globalThis.getSelection() : null;
    const text = sel && !sel.isCollapsed ? sel.toString().trim() : '';
    if (text.length < 1) {
      setDrillSelectionBar(null);
      return;
    }
    const readerEl = drillReaderRef.current;
    if (!readerEl || !sel || sel.rangeCount === 0) return;
    const range = sel.getRangeAt(0);
    const mdRoot =
      (range.commonAncestorContainer.nodeType === 1
        ? (range.commonAncestorContainer as HTMLElement)
        : range.commonAncestorContainer.parentElement
      )?.closest?.('.fg-drill-md, .fg-drill-todo-tree');
    if (!mdRoot) {
      setDrillSelectionBar(null);
      return;
    }
    let prefix: string | undefined;
    let suffix: string | undefined;
    try {
      const commonEl =
        range.commonAncestorContainer.nodeType === 1
          ? (range.commonAncestorContainer as HTMLElement)
          : range.commonAncestorContainer.parentElement;
      const blockEl = commonEl?.closest?.('p, li, td, th, blockquote, pre, h1, h2, h3, h4, h5, h6') || mdRoot;
      const scopeEl = mdRoot.contains(blockEl) ? blockEl : mdRoot;
      const beforeRange = document.createRange();
      beforeRange.setStart(scopeEl, 0);
      beforeRange.setEnd(range.startContainer, range.startOffset);
      const rawBefore = beforeRange.toString().replace(/\s+/g, ' ').replace(/^\s+/, '');
      if (rawBefore.trim()) prefix = `...${rawBefore.slice(-42)}`.slice(0, 160);
      const afterRange = document.createRange();
      afterRange.setStart(range.endContainer, range.endOffset);
      afterRange.setEnd(scopeEl, scopeEl.childNodes.length);
      const rawAfter = afterRange.toString().replace(/\s+/g, ' ').replace(/\s+$/, '');
      if (rawAfter.trim()) suffix = `${rawAfter.slice(0, 42)}...`.slice(0, 160);
    } catch {
      /* fallback */
    }
    let top = 72;
    let left = 24;
    try {
      const readerRect = readerEl.getBoundingClientRect();
      const rect = range.getBoundingClientRect();
      if (rect && (rect.width > 0 || rect.height > 0)) {
        top = Math.max(48, Math.round(rect.top - readerRect.top - 40));
        left = Math.max(12, Math.min(Math.round(rect.left - readerRect.left + rect.width / 2 - 44), Math.max(12, Math.round(readerRect.width - 120))));
      }
    } catch {
      /* fallback */
    }
    setDrillSelectionBar({
      text: text.slice(0, 8000),
      ...(prefix ? { prefix } : {}),
      ...(suffix ? { suffix } : {}),
      heading: file.name,
      path: file.path,
      top,
      left,
    });
  };

  const drillTreeMaxWidth = useMemo(() => {
    if (drillSplitWidth <= 0) return DRILL_TREE_MAX_WIDTH;
    return Math.max(
      DRILL_TREE_MIN_WIDTH,
      Math.min(
        DRILL_TREE_MAX_WIDTH,
        Math.floor(drillSplitWidth * 0.45),
        Math.floor(drillSplitWidth - DRILL_MIN_READER_WIDTH),
      ),
    );
  }, [drillSplitWidth]);

  const effectiveDrillTreeWidth = Math.max(
    DRILL_TREE_MIN_WIDTH,
    Math.min(drillTreePreferredWidth, drillTreeMaxWidth),
  );

  const updateDrillTreeWidth = (next: number, persist = false) => {
    const clamped = Math.max(DRILL_TREE_MIN_WIDTH, Math.min(Math.round(next), drillTreeMaxWidth));
    setDrillTreePreferredWidth(clamped);
    if (persist) {
      try {
        globalThis.localStorage?.setItem(DRILL_TREE_WIDTH_KEY, String(clamped));
      } catch {
        /* ignore storage errors */
      }
    }
    return clamped;
  };

  useLayoutEffect(() => {
    const el = drillSplitRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const sync = () => {
      const w = el.clientWidth;
      if (w > 0) setDrillSplitWidth(w);
    };
    sync();
    const obs = new ResizeObserver(sync);
    obs.observe(el);
    return () => obs.disconnect();
  }, [activeFileTabPath, sideTreeOpen]);

  const drillFile = useMemo(
    () => (activeFileTabPath ? openFileTabs.find((f) => f.path === activeFileTabPath) || null : null),
    [activeFileTabPath, openFileTabs],
  );
  const activeTabState = activeFileTabPath ? tabPreviews[activeFileTabPath] : undefined;
  const drillData = activeTabState?.data ?? null;
  const drillLoading = Boolean(activeTabState?.loading);
  const drillError = activeTabState?.error ?? '';

  // Dual Work Notes editor state (debounced autosave)
  const [noteDraft, setNoteDraft] = useState(userNotes.content);
  const [notesPreviewMode, setNotesPreviewMode] = useState(false);
  const [drillCopied, setDrillCopied] = useState(false);
  const noteEditorRef = useRef<HTMLTextAreaElement | null>(null);
  const [injectToContext, setInjectToContext] = useState(userNotes.injectToContext);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [savingNotesKb, setSavingNotesKb] = useState(false);
  const [noteError, setNoteError] = useState('');
  const [noteErrorRoute, setNoteErrorRoute] = useState('');
  const saveTimerRef = useRef<number | null>(null);
  const lastSavedRef = useRef(userNotes.content);

  // Fullscreen File Preview Modal state
  const [previewTarget, setPreviewTarget] = useState<WorkspaceFileItem | null>(null);
  const [previewData, setPreviewData] = useState<FilePreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');

  useEffect(() => {
    setSelectedActivityTurn('all');
    setSelectedActivityDetail(null);
    setSelectedSubagentRef(null);
    setExpandedSubagentArtifacts({});
    setRerunEditor(null);
    setRerunInstruction('');
    setRerunRefreshSynthesis(true);
    setActivityOnlyFailed(false);
    setShowRecoveredRetries(false);
    setExpandedThinkingStreams({});
    setActivityCopied(false);
    setCollapsedRounds({});
    setOpenFileTabs([]);
    setActiveFileTabPath(null);
    setDrillCopied(false);
    setNotesPreviewMode(false);
    setTabPreviews({});
    tabReqIdsRef.current = {};
    setFileTreeQuery('');
    setCollapsedDirs({});
    setRefreshedWorkspaceFiles(null);
    sourceReqIdRef.current += 1;
    setSelectedSourceDetail(null);
    setSelectedSourceRows(null);
    setSelectedSourceLoading(false);
    setSelectedSourceError('');
    setGapsOpen(false);
    setSourceLimit(BATCH_SIZE);
    setStepLimit(BATCH_SIZE);
    setSourceViewMode('auto');
  }, [sessionId]);

  useEffect(() => {
    setRefreshedWorkspaceFiles(null);
  }, [workspaceFiles, artifactFiles, inputFiles]);

  const openSourceDetailView = async (item: ResearchSource, n: number) => {
    const reqId = ++sourceReqIdRef.current;
    setSelectedSourceDetail({ item, n });
    setSelectedSourceRows(null);
    setSelectedSourceError('');
    const machineExcerpt = item.sourceKind === 'datahub'
      ? parseDataHubMachineExcerpt(item.excerpt)
      : { recordLabel: '', rowCount: null, isMachineDump: false };
    const canFetch = Boolean(
      item.datasetId &&
      queryRows &&
      !item.datasetId.includes(':') &&
      machineExcerpt.rowCount !== 0,
    );
    if (!canFetch) {
      setSelectedSourceLoading(false);
      return;
    }
    setSelectedSourceLoading(true);
    try {
      const result = await queryRows!(item.datasetId!, historyId, item.row_offset);
      if (sourceReqIdRef.current !== reqId) return;
      setSelectedSourceRows(result || []);
    } catch (e) {
      if (sourceReqIdRef.current !== reqId) return;
      setSelectedSourceError(errorText(e));
      onLog?.('source_unavailable');
    } finally {
      if (sourceReqIdRef.current === reqId) {
        setSelectedSourceLoading(false);
      }
    }
  };

  useEffect(() => {
    setSourceTableSort(null);
    setCopiedCellText('');
  }, [selectedSourceDetail?.item?.id, selectedSourceDetail?.item?.datasetId]);

  useEffect(() => () => {
    sourceReqIdRef.current += 1;
    if (copiedCellTimerRef.current !== null) {
      globalThis.clearTimeout(copiedCellTimerRef.current);
    }
    if (drillCopyTimerRef.current !== null) {
      globalThis.clearTimeout(drillCopyTimerRef.current);
    }
    if (activityCopyTimerRef.current !== null) {
      globalThis.clearTimeout(activityCopyTimerRef.current);
    }
  }, []);

  const copySnapshotCell = (text: string) => {
    const clean = (text || '').trim();
    if (!clean || clean === '--') return;
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(clean).catch(() => {});
    }
    setCopiedCellText(clean.length > 18 ? `${clean.slice(0, 18)}…` : clean);
    if (copiedCellTimerRef.current !== null) {
      globalThis.clearTimeout(copiedCellTimerRef.current);
    }
    copiedCellTimerRef.current = globalThis.setTimeout(() => {
      setCopiedCellText('');
      copiedCellTimerRef.current = null;
    }, 1400) as unknown as number;
  };

  useEffect(() => {
    if (!requestedActivity) return;
    setActivityOnlyFailed(false);
    if (requestedActivity.turnId) {
      const hasTurn = Boolean(turns && turns.some((t) => String(t.turnId || t.id) === requestedActivity.turnId));
      if (hasTurn) {
        setSelectedActivityTurn(requestedActivity.turnId);
        setCollapsedRounds((prev) => ({ ...prev, [requestedActivity.turnId!]: false }));
      }
    }
    if (requestedActivity.branchId) {
      setSelectedActivityDetail(null);
      setSelectedSubagentRef({
        branchId: requestedActivity.branchId,
        turnId: requestedActivity.turnId,
      });
    } else if (requestedActivity.step) {
      setSelectedSubagentRef(null);
      const target = requestedActivity.step;
      const pool: ResearchStep[] = turns && turns.length > 0 ? turns.flatMap((t) => t.steps || []) : steps;
      const matched =
        pool.find((st) => target.callId && st.callId && st.callId === target.callId) ||
        pool.find((st) => target.seq !== undefined && st.seq === target.seq && st.title === target.title) ||
        pool.find((st) => st.title === target.title && (!target.name || st.name === target.name)) ||
        target;
      const visual = classifyStepVisual(matched);
      const info = humanizeActivityStep(matched, visual);
      setActivityCopied(false);
      setSelectedActivityDetail({ step: matched, label: info.label });
    } else {
      setSelectedActivityDetail(null);
      setSelectedSubagentRef(null);
    }
  }, [requestedActivity?.nonce]);

  useEffect(() => {
    if ((!selectedSourceDetail && !selectedActivityDetail && !selectedSubagentRef) || typeof window === 'undefined') return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        if (selectedActivityDetail) setSelectedActivityDetail(null);
        else if (selectedSubagentRef) setSelectedSubagentRef(null);
        else if (selectedSourceDetail) setSelectedSourceDetail(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selectedSourceDetail, selectedActivityDetail, selectedSubagentRef]);

  const [flashingSource, setFlashingSource] = useState(0);

  useEffect(() => {
    if (focusedSource > 0) {
      setSourceFilter('all');
      setSelectedSourceDetail(null);
      setActiveFileTabPath(null);
      setFlashingSource(0);
      if (focusedSource > sourceLimit) {
        setSourceLimit(focusedSource + 10);
        return;
      }
      let cancelled = false;
      let startTimer: number | null = null;
      let endTimer: number | null = null;
      let settleRaf: number | null = null;

      const triggerFlash = (delayMs: number) => {
        startTimer = window.setTimeout(() => {
          if (cancelled) return;
          setFlashingSource(focusedSource);
          endTimer = window.setTimeout(() => {
            if (cancelled) return;
            setFlashingSource((prev) => (prev === focusedSource ? 0 : prev));
          }, 1450);
        }, delayMs);
      };

      const findScrollHost = (el: HTMLElement): HTMLElement | null => {
        let cur = el.parentElement;
        while (cur && cur !== document.body) {
          const style = typeof window.getComputedStyle === 'function' ? window.getComputedStyle(cur) : null;
          const oy = style?.overflowY || '';
          if ((oy === 'auto' || oy === 'scroll' || oy === 'overlay') && cur.scrollHeight > cur.clientHeight + 2) {
            return cur;
          }
          cur = cur.parentElement;
        }
        return null;
      };

      const frame = requestAnimationFrame(() => {
        if (cancelled) return;
        const node = document.getElementById(`fg-source-${focusedSource}`);
        if (!node) return;
        const host = findScrollHost(node);
        if (host) {
          const hostRect = host.getBoundingClientRect();
          const nodeRect = node.getBoundingClientRect();
          const maxTop = Math.max(0, host.scrollHeight - host.clientHeight);
          const rawTargetTop = host.scrollTop + (nodeRect.top - hostRect.top) - Math.max(0, (host.clientHeight - node.offsetHeight) / 2);
          const targetTop = Math.max(0, Math.min(maxTop, rawTargetTop));
          const distance = Math.abs(targetTop - host.scrollTop);
          if (distance > host.clientHeight * 1.5) {
            // Far jump: land immediately on the row, then illuminate once
            host.scrollTop = targetTop;
            triggerFlash(120);
          } else if (distance > 4 && typeof host.scrollTo === 'function') {
            host.scrollTo({ top: targetTop, behavior: 'smooth' });
            let lastTop = host.scrollTop;
            let stableFrames = 0;
            const startedAt = Date.now();
            const waitSettle = () => {
              if (cancelled) return;
              const curTop = host.scrollTop;
              if (Math.abs(curTop - lastTop) < 1 || Math.abs(curTop - targetTop) < 2) {
                stableFrames += 1;
              } else {
                stableFrames = 0;
              }
              lastTop = curTop;
              if (stableFrames >= 2 || Date.now() - startedAt > 520) {
                triggerFlash(80);
              } else {
                settleRaf = requestAnimationFrame(waitSettle);
              }
            };
            settleRaf = requestAnimationFrame(waitSettle);
          } else {
            triggerFlash(80);
          }
        } else {
          node.scrollIntoView({ behavior: 'smooth', block: 'center' });
          triggerFlash(220);
        }
      });
      return () => {
        cancelled = true;
        cancelAnimationFrame(frame);
        if (settleRaf !== null) cancelAnimationFrame(settleRaf);
        if (startTimer !== null) window.clearTimeout(startTimer);
        if (endTimer !== null) window.clearTimeout(endTimer);
      };
    }
    setFlashingSource(0);
  }, [focusedSource, sourceLimit]);

  const distinctQueryGroupCount = useMemo(() => {
    const groups = new Set<string>();
    for (const s of sources) {
      groups.add(s.queryGroup?.trim() || '其他来源');
    }
    return groups.size;
  }, [sources]);
  const hasQueryGroups = useMemo(
    () => distinctQueryGroupCount >= 2 && sources.some((s) => Boolean(s.queryGroup?.trim())),
    [distinctQueryGroupCount, sources],
  );
  const effectiveSourceView: 'grouped' | 'list' = 'list';

  async function resolvePreviewForFile(file: WorkspaceFileItem, sheet = ''): Promise<FilePreviewResponse> {
    const url = sanitizeHref(file.previewUrl) || '';
    const dl = sanitizeHref(file.downloadUrl || file.previewUrl) || '';
    if (isImageFile(file.name, file.mimeType) && url) {
      return {
        path: file.path, name: file.name, kind: 'image', mimeType: file.mimeType || 'image/png',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
      };
    }
    if (m2 && sessionId) {
      return m2.previewFile(file.path, { sheet, maxRows: 200 });
    }
    if (/\.chart\.json$/i.test(file.name) && url) {
      const res = await fetch(url, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`读取图表失败（HTTP ${res.status}）`);
      const text = await res.text();
      return {
        path: file.path, name: file.name, kind: 'chart', mimeType: 'application/json',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl, text,
        chartSpec: parseInteractiveChartSpec(text),
      };
    }
    if (isImageFile(file.name, file.mimeType)) {
      return {
        path: file.path, name: file.name, kind: 'image', mimeType: file.mimeType || 'image/png',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
      };
    }
    if (/\.pdf$/i.test(file.name)) {
      return {
        path: file.path, name: file.name, kind: 'pdf', mimeType: 'application/pdf',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
      };
    }
    if (isTableFile(file.name) && url) {
      const res = await fetch(url, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
      return parseInlineCsvPreview(await res.text(), file, 200);
    }
    if (isTextFile(file.name) && url) {
      const res = await fetch(url, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
      return {
        path: file.path, name: file.name, kind: 'text', mimeType: file.mimeType || 'text/plain',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl, text: await res.text(),
      };
    }
    return {
      path: file.path, name: file.name, kind: 'binary', mimeType: file.mimeType || 'application/octet-stream',
      sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
    };
  }

  async function openDrillInReader(file: WorkspaceFileItem, sheet = '', opts: { forceReload?: boolean } = {}) {
    setOpenFileTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === file.path);
      if (idx >= 0) {
        const next = [...prev];
        next[idx] = { ...prev[idx], ...file };
        return next;
      }
      return [...prev, file];
    });
    setActiveFileTabPath(file.path);

    const existing = tabPreviews[file.path];
    if (!sheet && !opts.forceReload && existing?.data && !existing.error) {
      return;
    }

    const reqId = (tabReqIdsRef.current[file.path] || 0) + 1;
    tabReqIdsRef.current[file.path] = reqId;
    setTabPreviews((prev) => ({
      ...prev,
      [file.path]: { data: prev[file.path]?.data ?? null, loading: true, error: '' },
    }));
    try {
      const data = await resolvePreviewForFile(file, sheet);
      if (tabReqIdsRef.current[file.path] !== reqId) return;
      setTabPreviews((prev) => ({
        ...prev,
        [file.path]: { data, loading: false, error: '' },
      }));
    } catch (err) {
      if (tabReqIdsRef.current[file.path] !== reqId) return;
      setTabPreviews((prev) => ({
        ...prev,
        [file.path]: { data: null, loading: false, error: errorText(err) },
      }));
    }
  }

  function closeFileTab(path: string) {
    setOpenFileTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === path);
      if (idx < 0) return prev;
      const next = prev.filter((t) => t.path !== path);
      if (activeFileTabPath === path) {
        const fallback = next[Math.min(idx, next.length - 1)] || null;
        setActiveFileTabPath(fallback ? fallback.path : null);
      }
      return next;
    });
    setTabPreviews((prev) => {
      if (!(path in prev)) return prev;
      const copy = { ...prev };
      delete copy[path];
      return copy;
    });
  }

  useEffect(() => {
    setDrillCopied(false);
  }, [activeFileTabPath]);

  useLayoutEffect(() => {
    const el = noteEditorRef.current;
    if (!el || notesPreviewMode) return;
    el.style.height = 'auto';
    if (el.scrollHeight > 0) {
      el.style.height = `${Math.min(Math.max(el.scrollHeight, 176), 448)}px`;
    }
  }, [noteDraft, notesPreviewMode, activeTab]);

  const lastRequestedNonceRef = useRef<number | null>(null);
  useEffect(() => {
    if (!requestedFile || requestedFile.nonce === lastRequestedNonceRef.current) return;
    lastRequestedNonceRef.current = requestedFile.nonce;
    void openDrillInReader(requestedFile.file, '', { forceReload: false });
  }, [requestedFile]);

  async function handleRefreshFileTree() {
    if (!m2?.listFiles || !sessionId || refreshingFiles) return;
    setRefreshingFiles(true);
    setFileError('');
    try {
      const items = await m2.listFiles();
      if (Array.isArray(items)) setRefreshedWorkspaceFiles(items);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setRefreshingFiles(false);
    }
  }

  useEffect(() => {
    setNoteDraft(userNotes.content);
    setInjectToContext(userNotes.injectToContext);
    lastSavedRef.current = userNotes.content;
    setSaveState('idle');
    setNoteError('');
    setNoteErrorRoute('');
  }, [sessionId, userNotes.content, userNotes.injectToContext]);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    };
  }, []);

  const effectiveTodoTree = useMemo<TodoTreeTopic[]>(
    () => (todoTree && todoTree.length ? todoTree : todoProgress?.tree || []),
    [todoTree, todoProgress?.tree],
  );

  const sourceWorkspaceFiles = refreshedWorkspaceFiles ?? workspaceFiles;
  const effectiveInputs = useMemo(
    () =>
      refreshedWorkspaceFiles
        ? refreshedWorkspaceFiles.filter((f) => f.category === 'uploads' || f.category === 'references')
        : inputFiles.length
          ? inputFiles
          : sourceWorkspaceFiles.filter((f) => f.category === 'uploads' || f.category === 'references'),
    [refreshedWorkspaceFiles, inputFiles, sourceWorkspaceFiles],
  );
  const effectiveArtifacts = useMemo(
    () =>
      refreshedWorkspaceFiles
        ? refreshedWorkspaceFiles.filter((f) => f.category !== 'uploads' && f.category !== 'references')
        : artifactFiles.length
          ? artifactFiles
          : sourceWorkspaceFiles.filter((f) => f.category === 'artifacts'),
    [refreshedWorkspaceFiles, artifactFiles, sourceWorkspaceFiles],
  );
  const allFileCount = effectiveInputs.length + effectiveArtifacts.length + legacyFiles.length;

  const trimmedFileQuery = fileTreeQuery.trim().toLowerCase();
  const filteredInputs = useMemo(
    () =>
      trimmedFileQuery
        ? effectiveInputs.filter((f) =>
            `${f.path} ${f.name} ${f.title || ''}`.toLowerCase().includes(trimmedFileQuery),
          )
        : effectiveInputs,
    [effectiveInputs, trimmedFileQuery],
  );
  const filteredArtifacts = useMemo(
    () =>
      trimmedFileQuery
        ? effectiveArtifacts.filter((f) =>
            `${f.path} ${f.name} ${f.title || ''}`.toLowerCase().includes(trimmedFileQuery),
          )
        : effectiveArtifacts,
    [effectiveArtifacts, trimmedFileQuery],
  );
  const artifactTree = useMemo(() => buildWorkspaceFileTree(filteredArtifacts), [filteredArtifacts]);
  const allDirsCollapsed =
    artifactTree.dirPaths.length > 0 && artifactTree.dirPaths.every((p) => Boolean(collapsedDirs[p]));

  function toggleAllTreeDirs() {
    if (!artifactTree.dirPaths.length) return;
    const nextState = !allDirsCollapsed;
    const nextMap: Record<string, boolean> = {};
    for (const p of artifactTree.dirPaths) nextMap[p] = nextState;
    setCollapsedDirs(nextMap);
  }

  function renderTreeNodes(nodes: FileTreeNode[], depth = 0): React.ReactNode {
    return nodes.map((node) => {
      if (node.type === 'dir') {
        const isCollapsed = !trimmedFileQuery && Boolean(collapsedDirs[node.path]);
        return (
          <li
            key={`dir:${node.path}`}
            className="fg-tree-dir"
            data-tree-dir-node={node.path}
            style={{ '--fg-tree-depth': depth } as React.CSSProperties}
          >
            <button
              type="button"
              className="fg-tree-dir-row"
              data-tree-dir={node.path}
              aria-expanded={!isCollapsed}
              style={{ '--fg-tree-depth': depth } as React.CSSProperties}
              onClick={() =>
                setCollapsedDirs((prev) => ({
                  ...prev,
                  [node.path]: !prev[node.path],
                }))
              }
            >
              <ShellIcon name={isCollapsed ? 'chevronRight' : 'chevronDown'} className="ui-icon fg-tree-chevron" />
              <span className="fg-tree-dir-name fg-mid-trunc" data-tooltip={node.path}>
                {renderMiddleTruncatedText(node.name)}
              </span>
            </button>
            {!isCollapsed && node.children.length > 0 && (
              <ul className="fg-tree-children" role="group">
                {renderTreeNodes(node.children, depth + 1)}
              </ul>
            )}
          </li>
        );
      }
      return (
        <WorkspaceFileRowItem
          key={node.file.path}
          file={node.file}
          isInput={false}
          busyPath={busyPath}
          sessionId={sessionId}
          m2={m2}
          activeInTabs={activeFileTabPath === node.file.path}
          treeDepth={depth}
          showAttribution={showAgentAttribution}
          onOpenTab={(file) => void openDrillInReader(file)}
          onFullscreenPreview={(file) => void openFullscreenPreview(file)}
        />
      );
    });
  }

  const sourceKindCounts = useMemo(() => {
    let datahub = 0;
    let web = 0;
    let doc = 0;
    for (const s of sources) {
      if (s.sourceKind === 'datahub') datahub += 1;
      else if (s.sourceKind === 'web') web += 1;
      else if (s.sourceKind === 'document') doc += 1;
    }
    return { all: sources.length, datahub, web, document: doc };
  }, [sources]);

  const effectiveSourceFilter =
    sourceFilter === 'all' || sourceKindCounts[sourceFilter] > 0 ? sourceFilter : 'all';

  const filteredSources = useMemo(() => {
    if (effectiveSourceFilter === 'all') return sources;
    return sources.filter((s) => s.sourceKind === effectiveSourceFilter);
  }, [sources, effectiveSourceFilter]);

  const gaps = useMemo(() => {
    const list = [...(qualitySummary?.gaps || []), ...(legacyIssues || [])];
    return Array.from(new Set(list.filter(Boolean)));
  }, [qualitySummary, legacyIssues]);

  const activityTurns = useMemo<ResearchTurnActivity[]>(() => {
    if (turns && turns.length > 0) return turns;
    if (plan.length || steps.length || turnMeta) {
      return [{ id: 'current', turnId: turnMeta?.turnId, roundNumber: 1, plan, steps, turnMeta }];
    }
    return [];
  }, [turns, plan, steps, turnMeta]);

  const isMultiTurnActivity = activityTurns.length > 1;
  const newestFirstTurns = useMemo(() => [...activityTurns].reverse(), [activityTurns]);
  const activityCount = useMemo(
    () => (turns && turns.length > 0 ? turns.reduce((acc, t) => acc + t.plan.length + t.steps.length, 0) : plan.length + steps.length),
    [turns, plan.length, steps.length],
  );
  const notesCount = noteDraft.trim() ? 1 : 0;

  async function persistNotes(nextContent: string, nextInject?: boolean) {
    if (!m2 || !sessionId) return;
    setSaveState('saving');
    setNoteError('');
    try {
      await m2.saveNotes({
        content: nextContent,
        ...(nextInject !== undefined ? { injectToContext: nextInject } : {}),
      });
      lastSavedRef.current = nextContent;
      setSaveState('saved');
    } catch (err) {
      setSaveState('error');
      setNoteError(errorText(err));
    }
  }

  function handleNoteChange(nextValue: string) {
    setNoteDraft(nextValue);
    setSaveState('idle');
    if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    if (!m2 || !sessionId) return;
    saveTimerRef.current = window.setTimeout(() => {
      void persistNotes(nextValue);
    }, 600);
  }

  function handleNoteBlur() {
    if (saveTimerRef.current) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    if (noteDraft !== lastSavedRef.current) {
      void persistNotes(noteDraft);
    }
  }

  async function handleToggleInject(next: boolean) {
    const prev = injectToContext;
    setInjectToContext(next);
    if (!m2 || !sessionId) return;
    try {
      await m2.saveNotes({ injectToContext: next });
      notifyToast(next ? '已将研究笔记加入本轮参考上下文' : '已暂停将研究笔记注入上下文');
    } catch (err) {
      setInjectToContext(prev);
      setNoteError(errorText(err));
    }
  }

  async function handleToggleInput(file: WorkspaceFileItem, included: boolean) {
    if (!m2) return;
    setBusyPath(file.path);
    setFileError('');
    try {
      await m2.toggleInputInclusion(file.path, included);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setBusyPath('');
    }
  }

  async function handleDeleteInput(file: WorkspaceFileItem) {
    if (!m2) return;
    setBusyPath(file.path);
    setFileError('');
    try {
      await m2.deleteInputFile(file.path);
      notifyToast(`已移除 ${file.name}`);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setBusyPath('');
    }
  }

  async function openFullscreenPreview(file: WorkspaceFileItem, sheet = '') {
    setPreviewTarget(file);
    setPreviewLoading(true);
    setPreviewError('');
    try {
      if (m2 && sessionId) {
        const data = await m2.previewFile(file.path, { sheet, maxRows: 200 });
        setPreviewData(data);
        return;
      }
      // Graceful fallback without backend preview API
      const url = sanitizeHref(file.previewUrl) || '';
      const dl = sanitizeHref(file.downloadUrl || file.previewUrl) || '';
      if (isImageFile(file.name, file.mimeType)) {
        setPreviewData({
          path: file.path, name: file.name, kind: 'image', mimeType: file.mimeType || 'image/png',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (/\.pdf$/i.test(file.name)) {
        setPreviewData({
          path: file.path, name: file.name, kind: 'pdf', mimeType: 'application/pdf',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (isTextFile(file.name) && url) {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
        setPreviewData({
          path: file.path, name: file.name, kind: 'text', mimeType: file.mimeType || 'text/plain',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl, text: await res.text(),
        });
      } else {
        setPreviewData({
          path: file.path, name: file.name, kind: 'binary', mimeType: file.mimeType || 'application/octet-stream',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      }
    } catch (err) {
      setPreviewError(errorText(err));
      setPreviewData(null);
    } finally {
      setPreviewLoading(false);
    }
  }

  function closePreview() {
    setPreviewTarget(null);
    setPreviewData(null);
    setPreviewError('');
  }

  function exportLocalMarkdownNote() {
    const content = noteDraft || '# 研究笔记\n';
    downloadBlob(new Blob([content], { type: 'text/markdown;charset=utf-8' }), `FinGPT-研究笔记-${sessionId || 'local'}.md`);
  }

  async function handleSaveNotesToKnowledge() {
    if (!m3 || !sessionId || savingNotesKb) return;
    setSavingNotesKb(true);
    setNoteError('');
    setNoteErrorRoute('');
    try {
      await m3.saveToKnowledge({
        scope: 'notes',
        title: '研究笔记',
        markdown: noteDraft,
      });
      notifyToast('已保存研究笔记到知识库');
    } catch (err) {
      setNoteError(errorText(err));
      if (err && typeof err === 'object' && 'payload' in err) {
        const p = (err as { payload?: { settings_route?: unknown } }).payload;
        if (typeof p?.settings_route === 'string') setNoteErrorRoute(p.settings_route);
      }
    } finally {
      setSavingNotesKb(false);
    }
  }

  const tabs: ReadonlyArray<{ id: ResearchPanelTabId; label: string; count: number; icon: string }> = [
    { id: 'sources', label: '来源', count: sources.length, icon: 'globe' },
    { id: 'activity', label: '活动', count: activityCount, icon: 'activity' },
    { id: 'files', label: '文件', count: allFileCount, icon: 'folder' },
    { id: 'notes', label: '笔记', count: notesCount, icon: 'pencil' },
  ];

  const mdExportHref = m2 && sessionId ? sanitizeHref(m2.notesExportUrl('md')) : undefined;
  const docxExportHref = m2 && sessionId ? sanitizeHref(m2.notesExportUrl('docx')) : undefined;
  const panelScrollRef = useRef<HTMLDivElement>(null);
  const [panelAway, setPanelAway] = useState(false);
  const panelProgrammaticScrollRef = useRef(false);
  const panelLastScrollTopRef = useRef(0);
  const panelTouchStartYRef = useRef(0);
  const panelScrollTimerRef = useRef<number | null>(null);

  const releasePanelAutoFollow = () => {
    panelProgrammaticScrollRef.current = false;
    if (panelScrollTimerRef.current !== null) {
      globalThis.clearTimeout(panelScrollTimerRef.current);
      panelScrollTimerRef.current = null;
    }
  };

  const handlePanelScroll = (el: HTMLDivElement) => {
    syncScrollEdgeFade(el);
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    const nearBottom = maxScroll - el.scrollTop < 80;
    if (nearBottom) {
      releasePanelAutoFollow();
      setPanelAway(false);
    } else if (!panelProgrammaticScrollRef.current) {
      setPanelAway(true);
    } else if (el.scrollTop < panelLastScrollTopRef.current - 2) {
      releasePanelAutoFollow();
      setPanelAway(true);
    }
    panelLastScrollTopRef.current = el.scrollTop;
  };

  const handlePanelScrollToBottom = () => {
    const el = panelScrollRef.current;
    if (!el) return;
    panelProgrammaticScrollRef.current = true;
    panelLastScrollTopRef.current = el.scrollTop;
    setPanelAway(false);
    smoothScrollToBottom(el);
    if (panelScrollTimerRef.current !== null) {
      globalThis.clearTimeout(panelScrollTimerRef.current);
      panelScrollTimerRef.current = null;
    }
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (maxScroll - el.scrollTop < 80) {
      panelProgrammaticScrollRef.current = false;
      syncScrollEdgeFade(el);
      return;
    }
    panelScrollTimerRef.current = globalThis.setTimeout(() => {
      panelProgrammaticScrollRef.current = false;
      panelScrollTimerRef.current = null;
      if (panelScrollRef.current) handlePanelScroll(panelScrollRef.current);
    }, 1200) as unknown as number;
  };

  useLayoutEffect(() => {
    const el = panelScrollRef.current;
    if (!el) return;
    syncScrollEdgeFade(el);
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (maxScroll - el.scrollTop < 80) setPanelAway(false);
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      syncScrollEdgeFade(el);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [activeTab, Boolean(drillFile), drillLoading, sources.length, steps.length, workspaceFiles.length, aiNotes.length]);

  useEffect(() => () => releasePanelAutoFollow(), []);

  return (
    <div className="fg-desk-content fg-m2-panel" key={sessionKey} data-m2-panel="true" data-rwb-react-fingpt-terminal="true">
      {!sharedDesk && (
        <div className="fg-row fg-desk-title">
          <strong>研究空间</strong>
          {onClose && (
            <Button size="sm" variant="ghost" aria-label="关闭研究空间" data-tooltip="关闭研究空间" onClick={onClose}>
              <ShellIcon name="close" />
            </Button>
          )}
        </div>
      )}

      <div className="fg-m2-tabs" role="tablist" aria-label="研究空间标签页">
        {tabs.map((tab) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selected}
              data-panel-tab={tab.id}
              className="fg-m2-tab"
              onClick={() => {
                setActiveFileTabPath(null);
                onTabChange(tab.id);
              }}
            >
              <span>{tab.label}</span>
              {tab.count > 0 && <span className="fg-m2-tab-count is-num">{tab.count}</span>}
            </button>
          );
        })}
        <span className="fg-m2-tabs-tools-slot" aria-hidden="true" />
        {sharedDesk && (
          <button
            type="button"
            className="context-close fg-space-close fg-m2-tabs-close"
            data-toggle-context=""
            data-tooltip="关闭研究空间"
            aria-label="关闭研究空间"
          >
            <ShellIcon name="panelRight" />
          </button>
        )}
      </div>

      {openFileTabs.length > 0 && activeFileTabPath === null && activeTab === 'files' && (
        <div className="fg-file-tabs-bar fg-file-tabs-bar-idle" data-file-tabs-bar="true" role="tablist" aria-label="已打开文件标签页">
          <button
            type="button"
            role="tab"
            className="fg-file-tab-tree-btn"
            data-file-tab="__tree__"
            aria-selected="true"
            data-active="true"
            onClick={() => {
              setActiveFileTabPath(null);
              onTabChange('files');
            }}
          >
            <ShellIcon name="folder" />
            <span>文件</span>
          </button>
          {openFileTabs.map((tab) => (
            <div key={tab.path} className="fg-file-tab" data-file-tab={tab.path}>
              <button
                type="button"
                role="tab"
                aria-selected="false"
                className="fg-file-tab-btn"
                data-tooltip={tab.path}
                onClick={() => void openDrillInReader(tab)}
              >
                <FileTypeIcon name={tab.name} mimeType={tab.mimeType} sourceType={tab.sourceType} size={13} />
                <span className="fg-file-tab-name">{tab.title || tab.name}</span>
              </button>
              <button
                type="button"
                className="fg-file-tab-close"
                data-file-tab-close={tab.path}
                aria-label={`关闭 ${tab.name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  closeFileTab(tab.path);
                }}
              >
                <ShellIcon name="close" />
              </button>
            </div>
          ))}
        </div>
      )}

      {drillFile ? (
        <div ref={drillReaderRef} className="fg-drill-reader" data-drill-reader="true" data-drill-path={drillFile.path}>
          {onQuoteFromFile && drillSelectionBar && !drillQuoteEditor && (
            <div
              className="fg-selection-bar fg-drill-selection-bar"
              role="toolbar"
              aria-label="引用文件内容"
              data-drill-selection-toolbar="true"
              style={{ top: `${drillSelectionBar.top}px`, left: `${drillSelectionBar.left}px` }}
              onMouseDown={(e) => e.preventDefault()}
            >
              <button
                type="button"
                className="fg-selection-btn"
                data-drill-selection-quote="true"
                onClick={() => {
                  const readerW = drillReaderRef.current?.getBoundingClientRect?.()?.width || 480;
                  const popW = 340;
                  const clampedLeft = Math.max(12, Math.min(drillSelectionBar.left, Math.max(12, Math.round(readerW - popW - 12))));
                  setDrillQuoteEditor({
                    ...drillSelectionBar,
                    left: clampedLeft,
                    note: '',
                  });
                  setDrillSelectionBar(null);
                }}
              >
                <ShellIcon name="quote" />
                <span>引用</span>
              </button>
            </div>
          )}
          {onQuoteFromFile && drillQuoteEditor && (
            <div
              className="fg-quote-popover fg-drill-quote-popover"
              role="dialog"
              aria-label="引用文件内容并提问"
              data-drill-quote-popover="true"
              style={{ top: `${drillQuoteEditor.top}px`, left: `${drillQuoteEditor.left}px` }}
            >
              <div className="fg-quote-popover-excerpt">
                <ShellIcon name="quote" />
                <span>{drillQuoteEditor.heading} · {drillQuoteEditor.text}</span>
              </div>
              <textarea
                ref={drillQuoteInputRef}
                className="fg-quote-popover-input"
                data-drill-quote-input="true"
                rows={2}
                placeholder="添加评论..."
                value={drillQuoteEditor.note}
                onChange={(e) => setDrillQuoteEditor((prev) => (prev ? { ...prev, note: e.target.value } : null))}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    setDrillQuoteEditor(null);
                  } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    onQuoteFromFile({
                      text: drillQuoteEditor.text,
                      ...(drillQuoteEditor.note.trim() ? { note: drillQuoteEditor.note.trim() } : {}),
                      heading: drillQuoteEditor.heading,
                      path: drillQuoteEditor.path,
                      ...(drillQuoteEditor.prefix ? { prefix: drillQuoteEditor.prefix } : {}),
                      ...(drillQuoteEditor.suffix ? { suffix: drillQuoteEditor.suffix } : {}),
                      sendImmediately: Boolean(canQuoteSend),
                    });
                    setDrillQuoteEditor(null);
                  }
                }}
              />
              <div className="fg-quote-popover-foot">
                <button type="button" className="fg-quote-cancel-btn" onClick={() => setDrillQuoteEditor(null)}>
                  取消
                </button>
                <button
                  type="button"
                  className="fg-code-quote-insert-btn"
                  data-drill-quote-insert="true"
                  onClick={() => {
                    onQuoteFromFile({
                      text: drillQuoteEditor.text,
                      ...(drillQuoteEditor.note.trim() ? { note: drillQuoteEditor.note.trim() } : {}),
                      heading: drillQuoteEditor.heading,
                      path: drillQuoteEditor.path,
                      ...(drillQuoteEditor.prefix ? { prefix: drillQuoteEditor.prefix } : {}),
                      ...(drillQuoteEditor.suffix ? { suffix: drillQuoteEditor.suffix } : {}),
                      sendImmediately: false,
                    });
                    setDrillQuoteEditor(null);
                  }}
                >
                  <ShellIcon name="quote" />
                  <span>引用</span>
                </button>
                <button
                  type="button"
                  className="fg-code-quote-send-btn"
                  data-drill-quote-send="true"
                  aria-label="立即发送"
                  data-tooltip="立即发送 (⌘⏎)"
                  disabled={!canQuoteSend}
                  onClick={() => {
                    onQuoteFromFile({
                      text: drillQuoteEditor.text,
                      ...(drillQuoteEditor.note.trim() ? { note: drillQuoteEditor.note.trim() } : {}),
                      heading: drillQuoteEditor.heading,
                      path: drillQuoteEditor.path,
                      ...(drillQuoteEditor.prefix ? { prefix: drillQuoteEditor.prefix } : {}),
                      ...(drillQuoteEditor.suffix ? { suffix: drillQuoteEditor.suffix } : {}),
                      sendImmediately: true,
                    });
                    setDrillQuoteEditor(null);
                  }}
                >
                  <ShellIcon name="arrowUp" />
                </button>
              </div>
            </div>
          )}
          <div
            className="fg-file-tabs-bar fg-drill-bar"
            data-file-tabs-bar="true"
            data-single-tab={openFileTabs.length <= 1 ? 'true' : undefined}
            role="tablist"
            aria-label="已打开文件标签页"
          >
            <div className="fg-drill-bar-left">
              <button
                type="button"
                role="tab"
                aria-selected="false"
                className="fg-drill-back fg-file-tab-tree-btn"
                data-file-tab="__tree__"
                data-drill-back="true"
                onClick={() => {
                  setActiveFileTabPath(null);
                  onTabChange('files');
                }}
              >
                <ShellIcon name="chevronLeft" />
                <span>文件</span>
              </button>
              {openFileTabs.length <= 1 ? (
                <div
                  className="fg-file-tab fg-drill-single-crumb"
                  data-file-tab={drillFile.path}
                  data-active="true"
                >
                  <FileTypeIcon name={drillFile.name} mimeType={drillFile.mimeType} sourceType={drillFile.sourceType} size={13} />
                  <span className="fg-drill-breadcrumbs" data-drill-breadcrumbs="true" title={drillFile.path}>
                    {drillFile.path.split('/').map((seg, idx, arr) => (
                      <React.Fragment key={`${seg}-${idx}`}>
                        {idx > 0 && <span className="fg-drill-crumb-sep" aria-hidden="true">/</span>}
                        <span className={idx === arr.length - 1 ? 'fg-drill-filename fg-drill-crumb-leaf' : 'fg-drill-crumb-dir'}>
                          {idx === arr.length - 1 ? (drillFile.title || seg) : seg}
                        </span>
                      </React.Fragment>
                    ))}
                  </span>
                  <button
                    type="button"
                    className="fg-file-tab-close"
                    data-file-tab-close={drillFile.path}
                    aria-label={`关闭 ${drillFile.name}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      closeFileTab(drillFile.path);
                    }}
                  >
                    <ShellIcon name="close" />
                  </button>
                </div>
              ) : (
                <div className="fg-file-tabs-strip">
                  {openFileTabs.map((tab) => {
                    const isTabActive = activeFileTabPath === tab.path;
                    return (
                      <div
                        key={tab.path}
                        className="fg-file-tab"
                        data-file-tab={tab.path}
                        data-active={isTabActive ? 'true' : undefined}
                      >
                        <button
                          type="button"
                          role="tab"
                          aria-selected={isTabActive}
                          className="fg-file-tab-btn"
                          data-tooltip={tab.path}
                          onClick={() => void openDrillInReader(tab)}
                        >
                          <FileTypeIcon name={tab.name} mimeType={tab.mimeType} sourceType={tab.sourceType} size={13} />
                          <span className="fg-file-tab-name">{tab.title || tab.name}</span>
                        </button>
                        <button
                          type="button"
                          className="fg-file-tab-close"
                          data-file-tab-close={tab.path}
                          aria-label={`关闭 ${tab.name}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            closeFileTab(tab.path);
                          }}
                        >
                          <ShellIcon name="close" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
            <div className="fg-drill-actions">
              {(drillData?.text || drillData?.rawText) && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="fg-icon-action fg-drill-copy-btn"
                  data-drill-copy="true"
                  data-copied={drillCopied ? 'true' : undefined}
                  aria-label={`复制 ${drillFile.name}`}
                  data-tooltip={drillCopied ? '已复制' : '复制内容'}
                  onClick={() => {
                    const text = drillData.text || drillData.rawText || '';
                    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                      void navigator.clipboard.writeText(text).catch(() => {});
                    }
                    setDrillCopied(true);
                    if (drillCopyTimerRef.current !== null) {
                      globalThis.clearTimeout(drillCopyTimerRef.current);
                    }
                    drillCopyTimerRef.current = globalThis.setTimeout(() => {
                      setDrillCopied(false);
                      drillCopyTimerRef.current = null;
                    }, 1400) as unknown as number;
                  }}
                >
                  <ShellIcon name={drillCopied ? 'check' : 'copy'} />
                </Button>
              )}
              {(drillData?.downloadUrl || drillFile.downloadUrl || drillFile.previewUrl) && (
                <a
                  className="rwb-button fg-icon-action"
                  data-variant="ghost"
                  data-size="sm"
                  href={sanitizeHref(drillData?.downloadUrl || drillFile.downloadUrl || drillFile.previewUrl)}
                  download={drillFile.name}
                  aria-label={`下载 ${drillFile.name}`}
                  data-tooltip="下载"
                >
                  <ShellIcon name="download" />
                </a>
              )}
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                aria-label={`全屏预览 ${drillFile.name}`}
                data-tooltip="全屏查看"
                onClick={() => void openFullscreenPreview(drillFile)}
              >
                <ShellIcon name="maximize" />
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action fg-drill-tree-toggle"
                data-drill-tree-toggle="true"
                aria-pressed={sideTreeOpen}
                aria-label={sideTreeOpen ? '隐藏文件树' : '显示文件树'}
                data-tooltip={sideTreeOpen ? '隐藏文件树' : '显示文件树'}
                onClick={() => setSideTreeOpen((v) => !v)}
              >
                <ShellIcon name="panel" />
              </Button>
            </div>
          </div>
          <div
            ref={drillSplitRef}
            className="fg-drill-split"
            data-side-tree-open={sideTreeOpen ? 'true' : 'false'}
            data-resizing={drillTreeDragging ? 'true' : undefined}
          >
          <div
            className="fg-desk-scroll fg-drill-body"
            ref={panelScrollRef}
            onWheel={(e) => {
              if (e.deltaY < 0) releasePanelAutoFollow();
            }}
            onTouchStart={(e) => {
              panelTouchStartYRef.current = e.touches?.[0]?.clientY ?? 0;
            }}
            onTouchMove={(e) => {
              const curY = e.touches?.[0]?.clientY;
              if (curY === undefined || curY > panelTouchStartYRef.current) releasePanelAutoFollow();
            }}
            onScroll={(e) => handlePanelScroll(e.currentTarget)}
          >
            {drillLoading && !drillData && <p className="fg-empty" role="status">正在读取 {drillFile.name}…</p>}
            {drillError && <p role="alert" className="fg-error">{drillError}</p>}
            {drillData && (
              <>
                {drillData.kind === 'chart' && (drillData.chartSpec || parseInteractiveChartSpec(drillData.text)) && (
                  <FinGPTInteractiveChart
                    spec={(drillData.chartSpec || parseInteractiveChartSpec(drillData.text))!}
                    lineageFile={drillFile}
                    onZoom={() => void openFullscreenPreview(drillFile)}
                  />
                )}
                {drillData.kind === 'image' && (
                  <div className="fg-drill-image">
                    <img src={sanitizeHref(drillData.previewUrl)} alt={drillData.name} />
                  </div>
                )}
                {drillData.kind === 'table' && (
                  <FinGPTSpreadsheetViewer
                    preview={drillData}
                    loadingSheet={drillLoading}
                    compact
                    showDownload={false}
                    onSelectSheet={(sheet) => void openDrillInReader(drillFile, sheet, { forceReload: true })}
                  />
                )}
                {drillData.kind === 'text' && (
                  /todo\.md$/i.test(drillData.name) && effectiveTodoTree.length > 0 ? (
                    <div className="fg-drill-todo-tree" data-drill-todo-tree="true">
                      <ul className="fg-todo-tree-list">
                        {effectiveTodoTree.map((topic) => (
                          <li
                            key={topic.id}
                            className="fg-todo-tree-topic"
                            data-todo-level="1"
                            data-todo-topic={topic.id}
                            data-done={topic.done ? 'true' : 'false'}
                          >
                            <div className="fg-todo-tree-topic-row">
                              <ShellIcon name={topic.done ? 'checkCircle' : 'completedCircle'} />
                              <span className="fg-todo-tree-num is-num">{topic.number}.</span>
                              <strong className="fg-todo-tree-title">{topic.title}</strong>
                              <span className="fg-todo-tree-ratio is-num">
                                {topic.completedCount}/{topic.totalCount}
                              </span>
                            </div>
                            {topic.children.length > 0 && (
                              <ul className="fg-todo-tree-children">
                                {topic.children.map((child) => (
                                  <li
                                    key={child.id}
                                    className="fg-todo-check-item fg-todo-tree-child"
                                    data-todo-level="2"
                                    data-todo-subitem={child.id}
                                    data-checked={child.done ? 'true' : 'false'}
                                    data-done={child.done ? 'true' : 'false'}
                                  >
                                    <ShellIcon name={child.done ? 'checkCircle' : 'completedCircle'} />
                                    <span className="fg-todo-tree-num is-num">{child.number}</span>
                                    <span className="fg-todo-tree-child-title">{child.title}</span>
                                    {child.notePath && (
                                      <button
                                        type="button"
                                        className="fg-todo-note-link"
                                        data-open-subnote={child.notePath}
                                        onClick={() =>
                                          void openDrillInReader({
                                            path: child.notePath!,
                                            name: child.notePath!.split('/').pop() || 'note.md',
                                            title: child.title,
                                            category: 'artifacts',
                                            previewUrl: resolveFinGPTWorkspaceHref(child.notePath!, sessionId) || '',
                                          })
                                        }
                                      >
                                        <FileTypeIcon name={child.notePath} size={13} />
                                        <span>笔记</span>
                                      </button>
                                    )}
                                  </li>
                                ))}
                              </ul>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : /\.md$/i.test(drillData.name) ? (
                    <div
                      className="fg-body fg-drill-md"
                      onMouseUp={() => captureDrillMarkdownSelection(drillFile)}
                      onKeyUp={() => captureDrillMarkdownSelection(drillFile)}
                    >
                      <SafeMarkdown
                        content={drillData.text || ''}
                        resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        renderLink={(link: SafeMarkdownLinkInfo) => {
                          const allKnown = [...effectiveArtifacts, ...effectiveInputs];
                          const rel = extractFinGPTWorkspaceFilePath(link.rawHref, allKnown);
                          if (!rel) return null;
                          const target = allKnown.find((f) => f.path === rel) || {
                            path: rel,
                            name: rel.split('/').pop() || rel,
                            category: rel.startsWith('uploads/') ? 'uploads' : 'artifacts',
                            previewUrl: resolveFinGPTWorkspaceHref(rel, sessionId) || '',
                          };
                          const safeHref = sanitizeHref(link.resolvedHref || target.previewUrl || resolveFinGPTWorkspaceHref(rel, sessionId)) || '#';
                          return (
                            <a
                              className="fg-inline-file-link"
                              href={safeHref}
                              data-workspace-file-link={target.path}
                              onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                void openDrillInReader(target);
                              }}
                            >
                              <FileTypeIcon name={target.name} mimeType={target.mimeType} size={14} />
                              <span className="fg-inline-file-link-label">{link.label}</span>
                            </a>
                          );
                        }}
                      />
                    </div>
                  ) : (
                    <FinGPTCodeViewer
                      code={drillData.text || ''}
                      filename={drillData.name}
                      filePath={drillFile.path}
                      canSend={canQuoteSend}
                      onQuoteLines={onQuoteFromFile}
                    />
                  )
                )}
                {drillData.kind === 'pdf' && (
                  <iframe className="fg-preview-pdf" title={drillData.name} src={sanitizeHref(drillData.previewUrl)} />
                )}
                {drillData.kind === 'binary' && (
                  <div className="fg-preview-binary">
                    <ShellIcon name="document" />
                    <p>当前文件类型暂不支持在线阅读，请下载到本地打开。</p>
                  </div>
                )}
              </>
            )}
          </div>
          {sideTreeOpen && (
            <>
              <div
                className="fg-drill-tree-splitter"
                data-drill-tree-splitter="true"
                data-dragging={drillTreeDragging ? 'true' : undefined}
                role="separator"
                tabIndex={0}
                aria-orientation="vertical"
                aria-label="调整文件树宽度"
                aria-valuemin={DRILL_TREE_MIN_WIDTH}
                aria-valuemax={drillTreeMaxWidth}
                aria-valuenow={effectiveDrillTreeWidth}
                onDoubleClick={() => {
                  updateDrillTreeWidth(DRILL_TREE_DEFAULT_WIDTH, true);
                }}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowLeft') {
                    e.preventDefault();
                    updateDrillTreeWidth(effectiveDrillTreeWidth + 16, true);
                  } else if (e.key === 'ArrowRight') {
                    e.preventDefault();
                    updateDrillTreeWidth(effectiveDrillTreeWidth - 16, true);
                  } else if (e.key === 'Home') {
                    e.preventDefault();
                    updateDrillTreeWidth(DRILL_TREE_MIN_WIDTH, true);
                  } else if (e.key === 'End') {
                    e.preventDefault();
                    updateDrillTreeWidth(drillTreeMaxWidth, true);
                  }
                }}
                onPointerDown={(e) => {
                  if (!e.isPrimary || e.button !== 0) return;
                  e.preventDefault();
                  e.currentTarget.setPointerCapture?.(e.pointerId);
                  const liveSplitW = drillSplitRef.current?.clientWidth || drillSplitWidth;
                  if (liveSplitW > 0 && liveSplitW !== drillSplitWidth) setDrillSplitWidth(liveSplitW);
                  drillTreeDragRef.current = {
                    id: e.pointerId,
                    startX: e.clientX,
                    startWidth: effectiveDrillTreeWidth,
                  };
                  setDrillTreeDragging(true);
                }}
                onPointerMove={(e) => {
                  const drag = drillTreeDragRef.current;
                  if (!drag || drag.id !== e.pointerId) return;
                  const delta = drag.startX - e.clientX;
                  updateDrillTreeWidth(drag.startWidth + delta, false);
                }}
                onPointerUp={(e) => {
                  const drag = drillTreeDragRef.current;
                  if (!drag || drag.id !== e.pointerId) return;
                  const delta = drag.startX - e.clientX;
                  updateDrillTreeWidth(drag.startWidth + delta, true);
                  drillTreeDragRef.current = null;
                  setDrillTreeDragging(false);
                }}
                onLostPointerCapture={() => {
                  if (!drillTreeDragRef.current) return;
                  drillTreeDragRef.current = null;
                  setDrillTreeDragging(false);
                }}
              />
              <aside
                className="fg-drill-tree-aside"
                data-drill-tree-aside="true"
                aria-label="工作区文件树"
                style={{ width: `${effectiveDrillTreeWidth}px` }}
              >
              <div className="fg-file-tree-toolbar" data-file-tree-toolbar="true">
                <Button
                  size="sm"
                  variant="ghost"
                  className="fg-icon-action"
                  data-file-tree-refresh="true"
                  pending={refreshingFiles}
                  disabled={!m2?.listFiles || !sessionId}
                  aria-label="刷新文件列表"
                  data-tooltip="刷新文件列表"
                  onClick={() => void handleRefreshFileTree()}
                >
                  <ShellIcon name="refresh" />
                </Button>
                <div className="fg-file-tree-search-wrap">
                  <input
                    type="search"
                    className="fg-file-tree-search"
                    data-file-tree-search="true"
                    placeholder="搜索文件…"
                    aria-label="搜索文件"
                    value={fileTreeQuery}
                    onChange={(e) => setFileTreeQuery(e.target.value)}
                  />
                  {fileTreeQuery && (
                    <button
                      type="button"
                      className="fg-file-tree-clear"
                      aria-label="清空搜索"
                      onClick={() => setFileTreeQuery('')}
                    >
                      <ShellIcon name="close" />
                    </button>
                  )}
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  className="fg-icon-action"
                  data-file-tree-toggle-all="true"
                  data-all-collapsed={allDirsCollapsed ? 'true' : 'false'}
                  disabled={artifactTree.dirPaths.length === 0}
                  aria-label={allDirsCollapsed ? '全部展开' : '全部折叠'}
                  data-tooltip={allDirsCollapsed ? '全部展开' : '全部折叠'}
                  onClick={toggleAllTreeDirs}
                >
                  <ShellIcon name="chevronsUpDown" />
                </Button>
              </div>
              <div className="fg-drill-tree-scroll">
                {effectiveInputs.length > 0 && (
                  <div className="fg-panel-block fg-files-inputs-block" data-files-group="inputs">
                    <div className="fg-panel-block-head">
                      <h4>输入资料</h4>
                      <span className="count is-num">{filteredInputs.length}</span>
                    </div>
                    {filteredInputs.length > 0 && (
                      <ul className="fg-file-list">
                        {filteredInputs.map((f) => (
                          <WorkspaceFileRowItem
                            key={f.path}
                            file={f}
                            isInput
                            busyPath={busyPath}
                            sessionId={sessionId}
                            m2={m2}
                            activeInTabs={activeFileTabPath === f.path}
                            onToggleInclude={m2 ? handleToggleInput : undefined}
                            onDeleteInput={m2 ? handleDeleteInput : undefined}
                            onOpenTab={(file) => void openDrillInReader(file)}
                            onFullscreenPreview={(file) => void openFullscreenPreview(file)}
                          />
                        ))}
                      </ul>
                    )}
                  </div>
                )}
                <ul className="fg-file-tree" data-file-tree="true" role="tree" aria-label="工作区目录树">
                  {renderTreeNodes(artifactTree.nodes, 0)}
                </ul>
              </div>
            </aside>
            </>
          )}
          </div>
        </div>
      ) : (
      <div
        className="fg-desk-scroll fg-m2-panel-body"
        ref={panelScrollRef}
        onWheel={(e) => {
          if (e.deltaY < 0) releasePanelAutoFollow();
        }}
        onTouchStart={(e) => {
          panelTouchStartYRef.current = e.touches?.[0]?.clientY ?? 0;
        }}
        onTouchMove={(e) => {
          const curY = e.touches?.[0]?.clientY;
          if (curY === undefined || curY > panelTouchStartYRef.current) releasePanelAutoFollow();
        }}
        onScroll={(e) => handlePanelScroll(e.currentTarget)}
      >
        {/* TAB 1: Sources & Evidence (T3 Code minimalist list + drill-down detail view) */}
        <section
          role="tabpanel"
          aria-label="来源"
          data-panel-view="sources"
          hidden={activeTab !== 'sources'}
        >
          {selectedSourceDetail ? (() => {
            const { item, n } = selectedSourceDetail;
            const displayTitle = item.sourceKind === 'datahub'
              ? humanizeSourceTitle(item.title || item.id)
              : (item.title || item.id);
            const providerLabel = humanizeSourceProvider(item);
            const dateLabel = formatSourceDateShort(item.sourceDate || item.asof || '');
            const machineExcerpt = item.sourceKind === 'datahub'
              ? parseDataHubMachineExcerpt(item.excerpt)
              : { recordLabel: '', rowCount: null, isMachineDump: false };
            const visibleExcerpt = machineExcerpt.isMachineDump ? '' : (item.excerpt || '');
            const detailNote = sourceDetails.get(n);
            const providerOrigin = providerLabel || (item.sourceKind === 'datahub' ? 'DataHub' : '');
            const url = sanitizeHref(item.url);
            const matchedFile = item.sourceKind === 'document'
              ? [...effectiveInputs, ...effectiveArtifacts].find(
                  (f) => f.name === item.title || f.path === item.title || f.path === item.url,
                )
              : undefined;
            const displayedDetailRows = selectedSourceRows && selectedSourceRows.length
              ? selectedSourceRows.slice(0, 50)
              : [];
            const detailCols = displayedDetailRows.length
              ? pickSnapshotColumns(displayedDetailRows)
              : [];

            return (
              <div className="fg-source-detail-view" data-source-detail-view="true">
                <div className="fg-source-detail-nav">
                  <button
                    type="button"
                    className="fg-source-detail-back"
                    data-source-detail-back="true"
                    onClick={() => {
                      sourceReqIdRef.current += 1;
                      setSelectedSourceLoading(false);
                      setSelectedSourceDetail(null);
                    }}
                  >
                    <ShellIcon name="chevronLeft" />
                    <span>来源</span>
                    <span className="fg-source-detail-num is-num">[{n}]</span>
                  </button>
                  <div className="fg-source-detail-actions">
                    {copiedCellText && (
                      <span className="fg-source-copy-toast" role="status" aria-live="polite">
                        已复制 {copiedCellText}
                      </span>
                    )}
                    {onExcerptToNotes && item.sourceKind !== 'datahub' && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="fg-source-detail-action-btn"
                        pending={sourceExcerpting}
                        onClick={() => {
                          if (sourceExcerpting) return;
                          setSourceExcerpting(true);
                          void onExcerptToNotes({
                            text: [displayTitle, item.excerpt || detailNote || '', item.url || ''].filter(Boolean).join('\n'),
                            sourceLabel: `S${n} ${displayTitle}`,
                            sourceId: item.id,
                          }).finally(() => setSourceExcerpting(false));
                        }}
                      >
                        <ShellIcon name="bookmark" />
                        <span>摘录</span>
                      </Button>
                    )}
                    {selectedSourceRows && selectedSourceRows.length > 0 && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="fg-source-detail-action-btn"
                        onClick={() =>
                          downloadBlob(
                            new Blob([rowsToCsv(selectedSourceRows)], { type: 'text/csv;charset=utf-8' }),
                            `${item.id || `S${n}`}.csv`,
                          )
                        }
                      >
                        <ShellIcon name="download" />
                        <span>导出 CSV</span>
                      </Button>
                    )}
                    {url && (
                      <a
                        className="rwb-button fg-source-detail-action-btn"
                        data-variant="ghost"
                        data-size="sm"
                        href={url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        <ShellIcon name="externalLink" />
                        <span>原文</span>
                      </a>
                    )}
                    {matchedFile && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="fg-source-detail-action-btn"
                        onClick={() => void openDrillInReader(matchedFile)}
                      >
                        <ShellIcon name="eye" />
                        <span>打开文档</span>
                      </Button>
                    )}
                  </div>
                </div>

                <h3 className="fg-source-detail-title">{displayTitle}</h3>
                <dl className="fg-source-detail-kv">
                  {providerOrigin && (
                    <div className="fg-source-detail-kv-row">
                      <dt>数据来源</dt>
                      <dd>{providerOrigin}</dd>
                    </div>
                  )}
                  {(dateLabel || machineExcerpt.recordLabel || (selectedSourceRows && selectedSourceRows.length > 0)) && (
                    <div className="fg-source-detail-kv-row">
                      <dt>快照信息</dt>
                      <dd className="is-num">
                        {[
                          selectedSourceRows && selectedSourceRows.length > 0
                            ? `${selectedSourceRows.length} 行`
                            : machineExcerpt.recordLabel,
                          dateLabel,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </dd>
                    </div>
                  )}
                </dl>

                {detailNote && <p className="fg-source-detail-copy">{detailNote}</p>}
                {visibleExcerpt && <p className="fg-source-detail-copy">{visibleExcerpt}</p>}

                {selectedSourceLoading && (
                  <p className="fg-empty" role="status">正在读取原始数据快照…</p>
                )}
                {selectedSourceError && (
                  <p role="alert" className="fg-error">{selectedSourceError}</p>
                )}
                {!selectedSourceLoading && selectedSourceRows && selectedSourceRows.length > 0 && (() => {
                  const firstRow = selectedSourceRows[0];
                  const noticeBody =
                    selectedSourceRows.length === 1 && typeof firstRow?.notice_content === 'string'
                      ? firstRow.notice_content.trim()
                      : '';
                  if (noticeBody) {
                    const noticeTitle = typeof firstRow.notice_title === 'string' ? firstRow.notice_title.trim() : '';
                    const noticeDate = typeof firstRow.notice_date === 'string' ? formatSnapshotCell('notice_date', firstRow.notice_date).text : '';
                    const noticePdf = sanitizeHref(
                      typeof firstRow.attach_url_web === 'string'
                        ? firstRow.attach_url_web
                        : typeof firstRow.attach_url === 'string'
                          ? firstRow.attach_url
                          : undefined,
                    );
                    return (
                      <div className="fg-source-detail-notice" data-source-rows="true">
                        {(noticeTitle || noticeDate || noticePdf) && (
                          <div className="fg-source-detail-notice-head">
                            {noticeTitle && <div className="fg-source-detail-notice-title">{noticeTitle}</div>}
                            <div className="fg-source-detail-notice-meta">
                              {noticeDate && <span className="is-num">{noticeDate}</span>}
                              {noticePdf && (
                                <a href={noticePdf} target="_blank" rel="noopener noreferrer">
                                  查看原始 PDF
                                </a>
                              )}
                            </div>
                          </div>
                        )}
                        <div className="fg-source-detail-notice-body">{noticeBody}</div>
                      </div>
                    );
                  }
                  const sortedRows = (() => {
                    const base = selectedSourceRows.slice(0, 50);
                    if (!sourceTableSort) return base;
                    const { col, dir } = sourceTableSort;
                    const factor = dir === 'asc' ? 1 : -1;
                    return [...base].sort((a, b) => {
                      const va = getSnapshotSortValue(col, a);
                      const vb = getSnapshotSortValue(col, b);
                      if (va === null && vb === null) return 0;
                      if (va === null) return 1;
                      if (vb === null) return -1;
                      if (typeof va === 'number' && typeof vb === 'number') {
                        return (va - vb) * factor;
                      }
                      return String(va).localeCompare(String(vb), 'zh-Hans-CN', { numeric: true }) * factor;
                    });
                  })();
                  const totalRowEstimate = Math.max(
                    selectedSourceRows.length,
                    typeof item.count === 'number' ? item.count : 0,
                    typeof machineExcerpt.rowCount === 'number' ? machineExcerpt.rowCount : 0,
                  );
                  const isTruncatedAtLimit = selectedSourceRows.length >= 50 || totalRowEstimate > 50;
                  return (
                  <div className="fg-source-rows fg-source-detail-table-block" data-source-rows="true">
                    {detailCols.length > 0 ? (
                      <>
                      <div className="fg-mini-table-wrap">
                        <table className="fg-mini-table" data-col-count={detailCols.length}>
                          <thead>
                            <tr>
                              {detailCols.map((col, colIdx) => {
                                const colIsNum = isSnapshotNumericColumn(col, selectedSourceRows);
                                const isSorted = sourceTableSort?.col === col;
                                const sortDir = isSorted ? sourceTableSort.dir : null;
                                const colLabel = SNAPSHOT_COLUMN_LABELS[col.toLowerCase()] || SNAPSHOT_COLUMN_LABELS[col] || col;
                                return (
                                  <th
                                    key={col}
                                    className={colIdx > 0 && colIsNum ? 'is-num is-sortable' : 'is-sortable'}
                                    aria-sort={sortDir === 'asc' ? 'ascending' : sortDir === 'desc' ? 'descending' : 'none'}
                                    data-sorted={sortDir || undefined}
                                    onClick={() => {
                                      setSourceTableSort((prev) => {
                                        if (!prev || prev.col !== col) {
                                          return { col, dir: colIsNum ? 'desc' : 'asc' };
                                        }
                                        const firstDir = colIsNum ? 'desc' : 'asc';
                                        const secondDir = colIsNum ? 'asc' : 'desc';
                                        if (prev.dir === firstDir) return { col, dir: secondDir };
                                        return null;
                                      });
                                    }}
                                  >
                                    <span>{colLabel}</span>
                                    {sortDir && (
                                      <span className="fg-th-sort-ind" aria-hidden="true">
                                        {sortDir === 'asc' ? '↑' : '↓'}
                                      </span>
                                    )}
                                  </th>
                                );
                              })}
                            </tr>
                          </thead>
                          <tbody>
                            {sortedRows.map((row, rIdx) => (
                              <tr key={rIdx}>
                                {detailCols.map((col, colIdx) => {
                                  const cell = formatSnapshotCell(col, row?.[col], row);
                                  const isRightNum = colIdx > 0 && (cell.numeric || isSnapshotNumericColumn(col, selectedSourceRows));
                                  const isLeftTabular = cell.tabular || (colIdx === 0 && (cell.numeric || isSnapshotNumericColumn(col, selectedSourceRows)));
                                  const copyable = cell.text !== '--';
                                  return (
                                    <td
                                      key={col}
                                      className={isRightNum ? 'is-num' : isLeftTabular ? 'is-tabular' : undefined}
                                      data-tone={cell.tone}
                                      data-copyable={copyable ? 'true' : undefined}
                                      title={copyable ? `${cell.text}（点击复制）` : undefined}
                                      onClick={copyable ? () => copySnapshotCell(cell.text) : undefined}
                                    >
                                      {cell.text}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {isTruncatedAtLimit && (
                        <p className="fg-source-table-footnote">
                          当前展示前 50 行{totalRowEstimate > 50 ? `（共 ${totalRowEstimate} 行）` : ''}，完整数据请点击右上角导出 CSV
                        </p>
                      )}
                      </>
                    ) : (
                      <pre>{JSON.stringify(selectedSourceRows, null, 2)}</pre>
                    )}
                  </div>
                  );
                })()}
                {!selectedSourceLoading && !selectedSourceError && (!selectedSourceRows || selectedSourceRows.length === 0) && !visibleExcerpt && !detailNote && (
                  <p className="fg-empty">
                    {machineExcerpt.rowCount === 0 ? '该次查询未返回匹配记录' : '该工具返回结构化结论，无明细行快照'}
                  </p>
                )}
              </div>
            );
          })() : (() => {
            const activeSourceKinds = [
              sourceKindCounts.datahub,
              sourceKindCounts.web,
              sourceKindCounts.document,
            ].filter((c) => c > 0).length;
            const showKindFilters = sources.length > 0 && activeSourceKinds >= 2;
            const showSourcesBar = showKindFilters || gaps.length > 0 || Boolean(legacyQuality);
            return (
              <>
                {showSourcesBar && (
                  <div className="fg-quality-strip fg-sources-subhead" data-has-gaps={gaps.length > 0}>
                    <div className="fg-sources-subhead-row">
                      {showKindFilters && (
                        <div className="fg-filter-pills" role="group" aria-label="按来源类型筛选">
                          {SOURCE_FILTERS.filter((flt) => flt.id === 'all' || sourceKindCounts[flt.id] > 0).map((flt) => {
                            const count = sourceKindCounts[flt.id];
                            const active = effectiveSourceFilter === flt.id;
                            return (
                              <button
                                key={flt.id}
                                type="button"
                                className="fg-filter-pill"
                                data-source-filter={flt.id}
                                aria-pressed={active}
                                onClick={() => setSourceFilter(flt.id)}
                              >
                                {flt.label}
                                {count > 0 && <span className="is-num">{count}</span>}
                              </button>
                            );
                          })}
                        </div>
                      )}
                      {(legacyQuality || gaps.length > 0) && (
                        <div className="fg-sources-subhead-right">
                          {legacyQuality && (
                            <Badge size="sm" tone={legacyQuality === 'passed' ? 'success' : 'warning'}>
                              {STATUS_LABELS[legacyQuality] || legacyQuality}
                            </Badge>
                          )}
                          {gaps.length > 0 && (
                            <button
                              type="button"
                              className="fg-sources-gap-trigger"
                              aria-expanded={gapsOpen}
                              onClick={() => setGapsOpen((v) => !v)}
                            >
                              <ShellIcon name="warning" />
                              <span className="is-num">{gaps.length} 项异常</span>
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                    {gaps.length > 0 && (
                      <ul className="fg-quality-gaps-list" hidden={!gapsOpen}>
                        {gaps.map((gap, idx) => (
                          <li key={idx}>{formatSourceGapText(gap)}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {filteredSources.length === 0 ? (
                  <p className="fg-empty">
                    {running ? '正在收集资料与引用来源…' : sources.length ? '当前筛选条件下暂无来源' : '本轮暂无参考来源'}
                  </p>
                ) : (() => {
                  const visibleSources = filteredSources.slice(0, sourceLimit);
                  const remainingSources = filteredSources.length - visibleSources.length;
                  return (
                    <>
                      <ol className="fg-sources">
                        {visibleSources.map((item) => {
                          const n = sourceNumber(item, sources.indexOf(item));
                          const rawDisplayTitle = item.sourceKind === 'datahub'
                            ? humanizeSourceTitle(item.title || item.id)
                            : (item.title || item.id);
                          const displayTitle = String(rawDisplayTitle || '')
                            .replace(/\[([^\]]+)\]\s*\([^)]+\)/g, '$1')
                            .replace(/[*_`~]+/g, '')
                            .replace(/\s+/g, ' ')
                            .trim();
                          const providerLabel = humanizeSourceProvider(item);
                          const dateLabel = formatSourceDateShort(item.sourceDate || item.asof || '');
                          const machineExcerpt = item.sourceKind === 'datahub'
                            ? parseDataHubMachineExcerpt(item.excerpt)
                            : { recordLabel: '', rowCount: null, isMachineDump: false };
                          const providerOrigin =
                            item.sourceKind === 'datahub'
                              ? providerLabel || 'DataHub'
                              : providerLabel || (item.sourceKind === 'web' ? '外部网页' : '文档');
                          const visitCount = Number(item.visitCount ?? 1) || 1;
                          const focused = focusedSource === n;
                          const flashing = flashingSource === n;
                          return (
                            <li
                              key={`${item.id}-${item.datasetId || ''}-${n}`}
                              id={`fg-source-${n}`}
                              className="fg-source-card fg-source-t3-row"
                              tabIndex={-1}
                              data-active={focused}
                              data-flash={flashing ? 'true' : undefined}
                              data-source-index={n}
                              data-source-kind={item.sourceKind || undefined}
                            >
                              <button
                                type="button"
                                className="fg-source-t3-btn"
                                data-source-open={n}
                                onClick={() => void openSourceDetailView(item, n)}
                              >
                                <div className="fg-source-t3-left">
                                  <div className="fg-source-t3-line1">
                                    <span className="fg-source-id is-num" aria-label={`S${n}`}>[{n}]</span>
                                    <strong className="fg-source-t3-title">{displayTitle}</strong>
                                  </div>
                                  <div className="fg-source-t3-line2">
                                    <span>{providerOrigin}</span>
                                    {showAgentAttribution && item.collabBranchId && (
                                      <>
                                        <span aria-hidden="true">·</span>
                                        <AgentAttributionBadge agentLabel={item.agentLabel} harnessId={item.harnessId} collabBranchId={item.collabBranchId} />
                                      </>
                                    )}
                                    {visitCount > 1 && (
                                      <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                                        · 引用 {visitCount} 次
                                      </span>
                                    )}
                                  </div>
                                </div>
                                <div className="fg-source-t3-right">
                                  <span
                                    className={`fg-source-t3-metric is-num${!machineExcerpt.recordLabel && item.sourceKind === 'datahub' ? ' is-subtle' : ''}`}
                                  >
                                    {machineExcerpt.recordLabel || (item.sourceKind === 'web' ? '网页' : item.sourceKind === 'document' ? '文档' : '结论')}
                                  </span>
                                  {dateLabel && <span className="fg-source-t3-date is-num">{dateLabel}</span>}
                                </div>
                              </button>
                              {onExcerptToNotes && (
                                <button
                                  type="button"
                                  className="fg-source-t3-bookmark"
                                  aria-label={`摘录 ${displayTitle} 到笔记`}
                                  data-tooltip="摘录到笔记"
                                  onClick={(ev) => {
                                    ev.stopPropagation();
                                    void onExcerptToNotes({
                                      text: [displayTitle, item.excerpt || sourceDetails.get(n) || '', item.url || ''].filter(Boolean).join('\n'),
                                      sourceLabel: `S${n} ${displayTitle}`,
                                      sourceId: item.id,
                                    });
                                  }}
                                >
                                  <ShellIcon name="bookmark" />
                                </button>
                              )}
                            </li>
                          );
                        })}
                      </ol>
                      {remainingSources > 0 && (
                        <Button
                          size="sm"
                          variant="ghost"
                          className="fg-batch-more"
                          data-expand-batch="sources"
                          onClick={() => setSourceLimit((prev) => prev + BATCH_SIZE)}
                        >
                          展开剩余 {remainingSources} 条来源
                        </Button>
                      )}
                    </>
                  );
                })()}
              </>
            );
          })()}
        </section>

        {/* TAB 2: Activity (T3 Code minimalist timeline + drill-down detail view) */}
        <section
          role="tabpanel"
          aria-label="活动"
          data-panel-view="activity"
          hidden={activeTab !== 'activity'}
        >
          {selectedActivityDetail ? (() => {
            const { step, label } = selectedActivityDetail;
            const isFailed = step.status === 'failed' || step.status === 'error';
            const isRunning = step.status === 'running' || step.status === 'in_progress';
            const isThinking = (step.kind || '').toLowerCase() === 'thinking';
            const statusText = STATUS_LABELS[step.status] || (isFailed ? '失败' : isRunning ? '进行中' : '已完成');
            const prettyArgs = step.args && step.args !== '{}' ? formatJsonPretty(step.args) : '';
            const detailText = (step.detail || '').trim();
            const reasonText = (step.reason || '').trim();
            const unwrapped = unwrapStepDisplay(step);
            const rawToolId = unwrapped.realToolName || step.name || '';
            const copyPayload = [label, reasonText, prettyArgs, detailText].filter(Boolean).join('\n\n');
            return (
              <div className="fg-source-detail-view fg-activity-detail-view" data-activity-detail-view="true">
                <div className="fg-source-detail-nav">
                  <button
                    type="button"
                    className="fg-source-detail-back"
                    data-activity-detail-back="true"
                    onClick={() => {
                      setSelectedActivityDetail(null);
                      setActivityCopied(false);
                    }}
                  >
                    <ShellIcon name="chevronLeft" />
                    <span>{selectedSubagentRef ? '子智能体' : '活动'}</span>
                  </button>
                  <div className="fg-source-detail-actions">
                    {copyPayload && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="fg-source-detail-action-btn"
                        onClick={() => {
                          if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                            void navigator.clipboard.writeText(copyPayload).catch(() => {});
                          }
                          setActivityCopied(true);
                          if (activityCopyTimerRef.current !== null) {
                            globalThis.clearTimeout(activityCopyTimerRef.current);
                          }
                          activityCopyTimerRef.current = globalThis.setTimeout(() => {
                            setActivityCopied(false);
                            activityCopyTimerRef.current = null;
                          }, 1400) as unknown as number;
                        }}
                      >
                        <ShellIcon name={activityCopied ? 'check' : 'copy'} />
                        <span>{activityCopied ? '已复制' : '复制'}</span>
                      </Button>
                    )}
                  </div>
                </div>

                <h3 className="fg-source-detail-title">{isThinking ? '模型思考过程' : label}</h3>
                {(!isThinking || isFailed || isRunning || step.ms !== undefined) && (
                  <dl className="fg-source-detail-kv">
                    <div className="fg-source-detail-kv-row">
                      <dt>执行状态</dt>
                      <dd className={isFailed ? 'fg-activity-kv-failed' : undefined}>
                        {[statusText, step.ms !== undefined ? formatDuration(step.ms) : ''].filter(Boolean).join(' · ')}
                      </dd>
                    </div>
                    {!isThinking && rawToolId && (
                      <div className="fg-source-detail-kv-row">
                        <dt>工具接口</dt>
                        <dd className="fg-activity-kv-mono">{rawToolId}</dd>
                      </div>
                    )}
                  </dl>
                )}

                {reasonText && (
                  <div className="fg-activity-detail-section">
                    <div className="fg-activity-detail-label">异常原因</div>
                    <p className="fg-activity-detail-error">{reasonText}</p>
                  </div>
                )}

                {prettyArgs && (
                  <div className="fg-activity-detail-section">
                    <div className="fg-activity-detail-label">调用参数</div>
                    <pre className="fg-activity-detail-pre">{prettyArgs}</pre>
                  </div>
                )}

                {detailText && (
                  isThinking ? (
                    <div className="fg-activity-detail-md fg-body">
                      <SafeMarkdown
                        content={detailText}
                        resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                      />
                    </div>
                  ) : (
                    <div className="fg-activity-detail-section">
                      <div className="fg-activity-detail-label">返回详情</div>
                      <div className="fg-activity-detail-body">{detailText}</div>
                    </div>
                  )
                )}
              </div>
            );
          })() : (() => {
            const scopedTurns = isMultiTurnActivity
              ? (selectedActivityTurn === 'all'
                ? newestFirstTurns
                : newestFirstTurns.filter((t) => String(t.turnId || t.id) === selectedActivityTurn))
              : [];
            const scopedRawSteps = isMultiTurnActivity
              ? scopedTurns.flatMap((t) => t.steps)
              : steps;
            const failureInfo = classifyActivityFailures(scopedRawSteps);
            const terminalFailedCount = failureInfo.terminalCount;
            const recoveredFailedCount = failureInfo.recoveredCount;
            const effectiveOnlyFailed = activityOnlyFailed && terminalFailedCount > 0;
            const openStepDetail = (step: ResearchStep, label: string) => {
              setActivityCopied(false);
              setSelectedActivityDetail({ step, label });
            };
            const openSubagentTrace = (branchId: string, turnId?: string) => {
              setSelectedActivityDetail(null);
              setSelectedSubagentRef({ branchId, turnId });
            };
            const findSubagentEntry = (
              ref: { branchId: string; turnId?: string } | null,
            ): { branch: CollaborationBranchState; turnSteps: ResearchStep[]; roundNumber?: number; turnId?: string } | null => {
              if (!ref) return null;
              if (isMultiTurnActivity) {
                for (const turn of newestFirstTurns) {
                  const key = String(turn.turnId || turn.id);
                  if (ref.turnId && key !== ref.turnId) continue;
                  const found = turn.turnMeta?.collaborationMeta?.branches?.find(
                    (b) => b.collabBranchId === ref.branchId,
                  );
                  if (found) {
                    return {
                      branch: found,
                      turnSteps: turn.steps,
                      roundNumber: turn.roundNumber,
                      turnId: turn.turnId || key,
                    };
                  }
                }
                for (const turn of newestFirstTurns) {
                  const key = String(turn.turnId || turn.id);
                  const found = turn.turnMeta?.collaborationMeta?.branches?.find(
                    (b) => b.collabBranchId === ref.branchId,
                  );
                  if (found) {
                    return {
                      branch: found,
                      turnSteps: turn.steps,
                      roundNumber: turn.roundNumber,
                      turnId: turn.turnId || key,
                    };
                  }
                }
              }
              const singleFound = turnMeta?.collaborationMeta?.branches?.find(
                (b) => b.collabBranchId === ref.branchId,
              );
              if (singleFound) {
                return { branch: singleFound, turnSteps: steps, turnId: ref.turnId || turnMeta?.turnId };
              }
              return null;
            };
            const rerunDisabled = Boolean(running || rerunningBranchId);
            const openRerunEditor = (branchId: string, turnId: string | undefined, scope: 'row' | 'detail') => {
              if (rerunDisabled) return;
              if (
                rerunEditor &&
                rerunEditor.branchId === branchId &&
                (rerunEditor.turnId || '') === (turnId || '') &&
                rerunEditor.scope === scope
              ) {
                setRerunEditor(null);
                return;
              }
              setRerunEditor({ branchId, turnId, scope });
              setRerunInstruction('');
              setRerunRefreshSynthesis(true);
            };
            const triggerBranchRerun = (branchId: string, turnId?: string) => {
              if (!onRerunBranch || rerunDisabled) return;
              const cleanInstruction = rerunInstruction.trim();
              const shouldRefresh = rerunRefreshSynthesis;
              setRerunEditor(null);
              setRerunInstruction('');
              void Promise.resolve(
                onRerunBranch({
                  branchId,
                  turnId,
                  ...(cleanInstruction ? { instruction: cleanInstruction } : {}),
                  refreshSynthesis: shouldRefresh,
                }),
              ).catch(() => {
                // Error surface is handled by the parent terminal toast/banner.
              });
            };
            const renderRerunInlineBar = (branchId: string, turnId: string | undefined, scope: 'row' | 'detail') => {
              if (
                rerunDisabled ||
                !onRerunBranch ||
                !rerunEditor ||
                rerunEditor.branchId !== branchId ||
                (rerunEditor.turnId || '') !== (turnId || '') ||
                rerunEditor.scope !== scope
              ) {
                return null;
              }
              return (
                <div
                  className="fg-subagent-rerun-bar"
                  data-subagent-rerun-bar={branchId}
                  onClick={(e) => e.stopPropagation()}
                >
                  <input
                    type="text"
                    className="fg-subagent-rerun-input"
                    data-subagent-rerun-input={branchId}
                    value={rerunInstruction}
                    placeholder="可选：补充修订要求（留空直接重跑）"
                    aria-label="单章重跑修订说明"
                    maxLength={4000}
                    autoFocus
                    onChange={(e) => setRerunInstruction(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        e.stopPropagation();
                        setRerunEditor(null);
                      } else if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                        e.preventDefault();
                        triggerBranchRerun(branchId, turnId);
                      }
                    }}
                  />
                  <div className="fg-subagent-rerun-bar-foot">
                    <label className="fg-subagent-rerun-check">
                      <input
                        type="checkbox"
                        checked={rerunRefreshSynthesis}
                        onChange={(e) => setRerunRefreshSynthesis(e.target.checked)}
                      />
                      <span>同步刷新终稿</span>
                    </label>
                    <div className="fg-subagent-rerun-bar-actions">
                      <button
                        type="button"
                        className="fg-subagent-rerun-cancel"
                        onClick={() => setRerunEditor(null)}
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        className="fg-subagent-rerun-submit"
                        data-subagent-rerun-submit={branchId}
                        disabled={rerunDisabled}
                        onClick={() => triggerBranchRerun(branchId, turnId)}
                      >
                        重跑
                      </button>
                    </div>
                  </div>
                </div>
              );
            };
            const formatSubagentStatusText = (status: string) => {
              const s = (status || '').toLowerCase();
              if (s === 'completed' || s === 'done') return '已完成';
              if (s === 'failed' || s === 'error') return '失败';
              if (s === 'cancelled' || s === 'stopped') return '已取消';
              if (s === 'running' || s === 'in_progress') return '运行中';
              return '排队中';
            };
            const renderSubagentListSection = (
              branches: CollaborationBranchState[] | undefined,
              turnSteps: ResearchStep[],
              turnId?: string,
              collabMeta?: ResearchTurnMeta['collaborationMeta'],
            ) => {
              if (!branches || branches.length === 0) return null;
              const dispatchMode = collabMeta?.dispatchMode || 'multi_harness';
              const isSubagentCollab = Boolean(
                collabMeta?.enabled &&
                (dispatchMode === 'outline_parallel' || dispatchMode === 'dynamic_subagents'),
              );
              const showSynth = Boolean(
                isSubagentCollab &&
                (collabMeta?.stage === 'synthesis' || collabMeta?.stage === 'completed' || collabMeta?.synthesisStatus),
              );
              const synthStatus = (collabMeta?.synthesisStatus || (collabMeta?.stage === 'completed' ? 'completed' : 'running')).toLowerCase();
              const synthDur =
                typeof collabMeta?.lead?.elapsedMs === 'number' && Number.isFinite(collabMeta.lead.elapsedMs)
                  ? formatDuration(collabMeta.lead.elapsedMs)
                  : '';
              return (
                <div className="fg-subagent-section" data-subagent-list="true">
                  <div className="fg-activity-section-label">
                    <span>子智能体</span>
                    <span className="is-num">
                      {branches.filter((b) => b.status === 'completed').length}/{branches.length}
                    </span>
                  </div>
                  <div className="fg-subagent-list">
                    {branches.map((br) => {
                      const bSteps = turnSteps.filter((st) => st.collabBranchId === br.collabBranchId);
                      const count = bSteps.length || br.stepCount || 0;
                      const isRunning = br.status === 'running' || br.status === 'in_progress';
                      const isPending = br.status === 'pending' || br.status === 'queued';
                      const isFailed = br.status === 'failed' || br.status === 'error';
                      const modelLabel = shortEngineLabel(br.modelId || br.harnessName || br.harnessId || '');
                      const liveOrSummary = (isRunning || isPending) && br.currentAction
                        ? br.currentAction
                        : (br.summaryExcerpt || br.error || br.role || '');
                      const subSummary = liveOrSummary
                        .replace(/(?:^|\s)#+\s*/g, ' ')
                        .replace(/\*\*/g, '')
                        .replace(/`/g, '')
                        .replace(/\s+/g, ' ')
                        .trim();
                      const dur = typeof br.elapsedMs === 'number' && Number.isFinite(br.elapsedMs)
                        ? formatDuration(br.elapsedMs)
                        : '';
                      const isRowEditorOpen = Boolean(
                        rerunEditor &&
                        rerunEditor.branchId === br.collabBranchId &&
                        (rerunEditor.turnId || '') === (turnId || '') &&
                        rerunEditor.scope === 'row',
                      );
                      return (
                        <div
                          key={br.collabBranchId}
                          className={`fg-subagent-row-item${isRowEditorOpen ? ' is-rerun-open' : ''}`}
                        >
                          <div className="fg-subagent-row-line">
                            <button
                              type="button"
                              className="fg-subagent-row"
                              data-subagent-row={br.collabBranchId}
                              data-status={br.status}
                              onClick={() => openSubagentTrace(br.collabBranchId, turnId)}
                            >
                              <span className="fg-subagent-row-icon">
                                <ProviderIcon id={br.harnessId || 'custom'} size={15} />
                              </span>
                              <span className="fg-subagent-row-body">
                                <span
                                  className="fg-subagent-row-title"
                                  data-agent-attribution={br.collabBranchId}
                                  title={br.agentLabel || br.taskTitle || br.collabBranchId}
                                >
                                  {br.taskTitle || br.agentLabel || br.collabBranchId}
                                </span>
                                <span className="fg-subagent-row-sub">
                                  {[modelLabel, subSummary].filter(Boolean).join(' · ')}
                                </span>
                              </span>
                              <span className="fg-subagent-row-meta is-num">
                                <span className={`fg-subagent-row-status${isFailed ? ' is-failed' : isRunning ? ' is-running' : ''}`}>
                                  {isRunning ? '运行中' : dur && dur !== '--' ? dur : formatSubagentStatusText(br.status)}
                                </span>
                                {count > 0 && <span className="fg-subagent-row-steps">{count} 步</span>}
                              </span>
                              <ShellIcon name="chevronRight" className="ui-icon fg-subagent-row-open" />
                            </button>
                            {onRerunBranch && (
                              <button
                                type="button"
                                className="fg-subagent-rerun-btn"
                                data-subagent-rerun={br.collabBranchId}
                                disabled={rerunDisabled}
                                aria-label={`重跑本章：${br.taskTitle || br.agentLabel || br.collabBranchId}`}
                                data-tooltip={rerunDisabled ? '会话运行中，暂不可重跑' : '重跑本章'}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  openRerunEditor(br.collabBranchId, turnId, 'row');
                                }}
                              >
                                <ShellIcon name="refresh" className="ui-icon" />
                              </button>
                            )}
                          </div>
                          {renderRerunInlineBar(br.collabBranchId, turnId, 'row')}
                        </div>
                      );
                    })}
                    {showSynth && (
                      <div className="fg-subagent-synthesis-row" data-activity-synthesis={synthStatus}>
                        <span className="fg-subagent-row-icon">
                          <ShellIcon name="layers" className="ui-icon" />
                        </span>
                        <span className="fg-subagent-synthesis-title">
                          {synthStatus === 'completed' ? '总智能体汇总' : synthStatus === 'failed' ? '汇总失败' : '总智能体汇总中'}
                        </span>
                        <span className="fg-subagent-row-meta is-num">
                          <span>{synthDur && synthDur !== '--' ? synthDur : synthStatus === 'completed' ? '已完成' : '工作中'}</span>
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              );
            };
            const renderStepStream = (rawSteps: ResearchStep[], opts?: { hideBranchBadge?: boolean; streamKey?: string }) => {
              const streamKey = opts?.streamKey || 'default';
              const filtered = effectiveOnlyFailed
                ? rawSteps.filter((st) =>
                    failureInfo.terminalFailed.has(st) ||
                    (showRecoveredRetries && failureInfo.recoveredFailed.has(st)),
                  )
                : rawSteps.filter((st) => showRecoveredRetries || !failureInfo.recoveredFailed.has(st));

              if (filtered.length === 0) {
                if (effectiveOnlyFailed) {
                  return <p className="fg-empty-inline">该轮无未解决失败步骤</p>;
                }
                if (rawSteps.length > 0 && rawSteps.every((st) => failureInfo.recoveredFailed.has(st))) {
                  return <p className="fg-empty-inline">该轮仅有 {rawSteps.length} 次已恢复重试，点击上方可展开查看</p>;
                }
                return <p className="fg-empty-inline">该轮暂无工具调用步骤</p>;
              }

              const thinkingSteps = effectiveOnlyFailed
                ? []
                : filtered.filter((st) => (st.kind || '').toLowerCase() === 'thinking');
              const actionSteps = effectiveOnlyFailed
                ? filtered
                : filtered.filter((st) => (st.kind || '').toLowerCase() !== 'thinking');

              const hideBranchBadge = Boolean(opts?.hideBranchBadge);
              const grouped = groupActivityEntries(actionSteps);
              const entries = grouped.length > 0
                ? grouped
                : actionSteps.map((st, idx) => ({ type: 'single' as const, key: String(st.callId || st.seq || idx), step: st }));
              const visible = entries.slice(0, stepLimit);
              const thinkingExpanded = Boolean(expandedThinkingStreams[streamKey]);
              const effectiveHideBadge = hideBranchBadge || !showAgentAttribution;

              return (
                <div className="fg-panel-steps">
                  {visible.map((entry) =>
                    entry.type === 'group' ? (
                      <PanelStepGroupRow
                        key={entry.key}
                        label={entry.label}
                        steps={entry.steps}
                        hideBranchBadge={effectiveHideBadge}
                        onSelect={openStepDetail}
                      />
                    ) : (
                      <PanelStepRow
                        key={entry.key}
                        step={entry.step}
                        recoveredRetry={failureInfo.recoveredFailed.has(entry.step)}
                        hideBranchBadge={effectiveHideBadge}
                        onSelect={openStepDetail}
                      />
                    ),
                  )}
                  {entries.length > stepLimit && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="fg-batch-more"
                      data-expand-batch="steps"
                      onClick={() => setStepLimit((prev) => prev + BATCH_SIZE)}
                    >
                      展开剩余 {entries.length - stepLimit} 项步骤
                    </Button>
                  )}
                  {thinkingSteps.length > 0 && (
                    <div
                      className="fg-activity-thinking-collapse"
                      data-thinking-collapse="true"
                      data-expanded={thinkingExpanded ? 'true' : undefined}
                    >
                      <button
                        type="button"
                        className="fg-activity-thinking-toggle"
                        data-thinking-toggle="true"
                        data-thinking-count={thinkingSteps.length}
                        aria-expanded={thinkingExpanded}
                        onClick={() =>
                          setExpandedThinkingStreams((prev) => ({
                            ...prev,
                            [streamKey]: !prev[streamKey],
                          }))
                        }
                      >
                        <ShellIcon name={thinkingExpanded ? 'chevronDown' : 'chevronRight'} />
                        <span>
                          {thinkingExpanded
                            ? `收起 ${thinkingSteps.length} 条思考记录`
                            : `展开 ${thinkingSteps.length} 条思考记录`}
                        </span>
                      </button>
                      {thinkingExpanded && (
                        <div className="fg-activity-thinking-list" data-thinking-list="true">
                          {thinkingSteps.map((st, idx) => (
                            <PanelStepRow
                              key={st.callId || st.seq || `th-${idx}`}
                              step={st}
                              recoveredRetry={failureInfo.recoveredFailed.has(st)}
                              hideBranchBadge={effectiveHideBadge}
                              onSelect={openStepDetail}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            };
            const formatRoundHeadlineMeta = (meta?: ResearchTurnMeta | null) => {
              if (!meta) return { summary: '', tokenTitle: undefined };
              const dur = formatDuration(meta.durationMs);
              const tok = formatTokensCompact(meta.tokenUsage);
              const parts = [
                dur !== '--' ? dur : '',
                tok,
              ].filter(Boolean);
              return {
                summary: parts.join(' · '),
                tokenTitle: meta.tokenUsage ? `Token: ${formatTokens(meta.tokenUsage)}` : undefined,
              };
            };

            const activityToolsBar = (terminalFailedCount > 0 || recoveredFailedCount > 0) ? (
              <div className="fg-activity-subhead-actions">
                {recoveredFailedCount > 0 && (
                  <button
                    type="button"
                    className="fg-activity-retry-toggle"
                    data-activity-retry-toggle="true"
                    data-recovered-failure-count={recoveredFailedCount}
                    aria-pressed={showRecoveredRetries}
                    onClick={() => setShowRecoveredRetries((v) => !v)}
                  >
                    <span className="is-num">
                      {showRecoveredRetries ? '隐藏重试' : `显示 ${recoveredFailedCount} 次重试`}
                    </span>
                  </button>
                )}
                {terminalFailedCount > 0 && (
                  <button
                    type="button"
                    className="fg-sources-gap-trigger fg-activity-fail-filter"
                    data-activity-terminal-failures={terminalFailedCount}
                    aria-pressed={effectiveOnlyFailed}
                    onClick={() => setActivityOnlyFailed((v) => !v)}
                  >
                    <ShellIcon name="warning" />
                    <span className="is-num">{effectiveOnlyFailed ? '查看全部' : `${terminalFailedCount} 项失败`}</span>
                  </button>
                )}
              </div>
            ) : null;

            const activeSubagentEntry = findSubagentEntry(selectedSubagentRef);
            if (activeSubagentEntry) {
              const { branch, turnSteps, roundNumber, turnId: branchTurnId } = activeSubagentEntry;
              const branchSteps = turnSteps.filter((st) => st.collabBranchId === branch.collabBranchId);
              const isFailed = branch.status === 'failed' || branch.status === 'error';
              const isRunning = branch.status === 'running' || branch.status === 'in_progress';
              const dur = typeof branch.elapsedMs === 'number' && Number.isFinite(branch.elapsedMs)
                ? formatDuration(branch.elapsedMs)
                : '';
              const tok = formatTokensCompact(branch.usage);
              const metaBits = [
                formatSubagentStatusText(branch.status),
                dur && dur !== '--' ? dur : '',
                tok,
              ].filter(Boolean);
              const artifactPriority = (relPath: string): number => {
                const low = relPath.toLowerCase();
                if (/(?:^|\/)summary\.md$/.test(low)) return 0;
                if (low.endsWith('.chart.json')) return 1;
                if (/\.(?:xlsx?|csv|tsv)$/.test(low)) return 2;
                if (/\.(?:md|pdf|docx?|pptx?)$/.test(low)) return 3;
                if (low.endsWith('.py')) return 4;
                if (/\.rows\.json$/.test(low) || low.includes('/data/')) return 9;
                return 5;
              };
              const artifacts = [...(branch.artifactPaths || []).filter(Boolean)].sort(
                (a, b) => artifactPriority(a) - artifactPriority(b),
              );
              const artExpanded = Boolean(expandedSubagentArtifacts[branch.collabBranchId]);
              const visibleArtifacts = artExpanded ? artifacts : artifacts.slice(0, 6);
              const hiddenArtifactCount = Math.max(0, artifacts.length - visibleArtifacts.length);
              const openSubagentArtifact = (relPath: string) => {
                const matchedFile = workspaceFiles.find((f) => f.path === relPath) || {
                  path: relPath,
                  name: relPath.split('/').pop() || relPath,
                  category: 'artifacts' as const,
                };
                onTabChange('files');
                void openDrillInReader(matchedFile, '', { forceReload: false });
              };
              return (
                <div className="fg-source-detail-view fg-subagent-detail-view" data-subagent-detail="true" data-subagent-id={branch.collabBranchId}>
                  <div className="fg-source-detail-nav">
                    <button
                      type="button"
                      className="fg-source-detail-back"
                      data-subagent-back="true"
                      onClick={() => {
                        setRerunEditor(null);
                        setSelectedSubagentRef(null);
                      }}
                    >
                      <ShellIcon name="chevronLeft" />
                      <ProviderIcon id={branch.harnessId || 'custom'} size={14} />
                      <span className="fg-subagent-nav-title">{branch.taskTitle || branch.agentLabel || branch.collabBranchId}</span>
                    </button>
                    <div className="fg-subagent-nav-right">
                      <span className={`fg-subagent-nav-meta is-num${isFailed ? ' is-failed' : isRunning ? ' is-running' : ''}`}>
                        {metaBits.join(' · ')}
                      </span>
                      {onRerunBranch && (
                        <button
                          type="button"
                          className="fg-subagent-detail-rerun-btn"
                          data-subagent-detail-rerun={branch.collabBranchId}
                          disabled={rerunDisabled}
                          data-tooltip={rerunDisabled ? '会话运行中，暂不可重跑' : '重跑本章并刷新终稿'}
                          onClick={() => openRerunEditor(branch.collabBranchId, branchTurnId, 'detail')}
                        >
                          <ShellIcon name="refresh" className="ui-icon" />
                          <span>重跑本章</span>
                        </button>
                      )}
                    </div>
                  </div>
                  {renderRerunInlineBar(branch.collabBranchId, branchTurnId, 'detail')}

                  <div className="fg-subagent-overview">
                    <div className="fg-subagent-meta-line">
                      <span>{roundNumber ? `隶属于第 ${roundNumber} 轮研究` : '隶属于当前会话'}</span>
                      <span className="is-num">· 已执行 {branchSteps.length || branch.stepCount || 0} 步</span>
                      {artifacts.length > 0 && <span className="is-num">· 产出 {artifacts.length} 份文件</span>}
                    </div>
                    {artifacts.length > 0 && (
                      <div className="fg-subagent-artifacts">
                        {visibleArtifacts.map((relPath) => (
                          <button
                            key={relPath}
                            type="button"
                            className="fg-subagent-artifact-chip"
                            onClick={() => openSubagentArtifact(relPath)}
                          >
                            <FileTypeIcon name={relPath} size={13} />
                            <span>{relPath.split('/').pop() || relPath}</span>
                          </button>
                        ))}
                        {hiddenArtifactCount > 0 && (
                          <button
                            type="button"
                            className="fg-subagent-artifact-chip fg-subagent-artifact-more is-num"
                            onClick={() =>
                              setExpandedSubagentArtifacts((prev) => ({
                                ...prev,
                                [branch.collabBranchId]: true,
                              }))
                            }
                          >
                            +{hiddenArtifactCount} 份文件
                          </button>
                        )}
                        {artExpanded && artifacts.length > 6 && (
                          <button
                            type="button"
                            className="fg-subagent-artifact-chip fg-subagent-artifact-more"
                            onClick={() =>
                              setExpandedSubagentArtifacts((prev) => ({
                                ...prev,
                                [branch.collabBranchId]: false,
                              }))
                            }
                          >
                            收起
                          </button>
                        )}
                      </div>
                    )}
                    {branch.taskPrompt && (
                      <details className="fg-subagent-task">
                        <summary>
                          <ShellIcon name="chevronRight" className="ui-icon fg-subagent-task-chev" />
                          <span>派发任务说明</span>
                        </summary>
                        <pre className="fg-subagent-task-pre">{branch.taskPrompt}</pre>
                      </details>
                    )}
                  </div>

                  {isFailed && branch.error && (
                    <div className="fg-activity-detail-section">
                      <div className="fg-activity-detail-label">异常原因</div>
                      <p className="fg-activity-detail-error">{branch.error}</p>
                    </div>
                  )}

                  {isRunning && branch.currentAction && (
                    <div className="fg-subagent-live-banner" data-subagent-live-action="true">
                      <ShellIcon name="loaderDashed" className="ui-icon fg-collab-spin" />
                      <span>{branch.currentAction}</span>
                    </div>
                  )}

                  <div className="fg-subagent-trace-stream">
                    {branchSteps.length > 0 ? (
                      renderStepStream(branchSteps, { hideBranchBadge: true, streamKey: `sub:${branch.collabBranchId}` })
                    ) : (
                      <p className="fg-empty-inline">
                        {isRunning ? '子智能体正在执行取证与验算…' : '暂无逐条工具执行记录'}
                      </p>
                    )}
                  </div>

                  {branch.summaryExcerpt && (() => {
                    const summaryPath = branch.summaryFile || artifacts.find((p) => /(?:^|\/)summary\.md$/i.test(p)) || '';
                    const displaySummary = branch.summaryTruncated && !branch.summaryExcerpt.endsWith('…')
                      ? `${branch.summaryExcerpt}\n\n…`
                      : branch.summaryExcerpt;
                    return (
                      <div className="fg-activity-detail-section fg-subagent-summary">
                        <div className="fg-subagent-summary-head">
                          <div className="fg-activity-detail-label">分支阶段结论</div>
                          {summaryPath && (
                            <button
                              type="button"
                              className="fg-subagent-summary-open"
                              data-open-full-summary={summaryPath}
                              onClick={() => openSubagentArtifact(summaryPath)}
                            >
                              <span>查看完整 summary.md</span>
                              <ShellIcon name="externalLink" />
                            </button>
                          )}
                        </div>
                        <div className="fg-activity-detail-md fg-body">
                          <SafeMarkdown
                            content={displaySummary}
                            resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                            resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                          />
                        </div>
                      </div>
                    );
                  })()}
                </div>
              );
            }

            if (isMultiTurnActivity) {
              return (
                <>
                  <div className="fg-activity-subhead">
                    <Select
                      className="fg-activity-turn-select"
                      data-activity-turn-select="true"
                      aria-label="按轮次筛选活动"
                      value={selectedActivityTurn}
                      onChange={(e) => {
                        const next = e.target.value;
                        setSelectedActivityTurn(next);
                        const nextSteps = next === 'all'
                          ? newestFirstTurns.flatMap((t) => t.steps)
                          : newestFirstTurns
                              .filter((t) => String(t.turnId || t.id) === next)
                              .flatMap((t) => t.steps);
                        if (classifyActivityFailures(nextSteps).terminalCount === 0) {
                          setActivityOnlyFailed(false);
                        }
                        if (next !== 'all') {
                          setCollapsedRounds((prev) => ({ ...prev, [next]: false }));
                        }
                      }}
                    >
                      <option value="all" data-activity-turn="all">
                        全部 {activityTurns.length} 轮
                      </option>
                      {newestFirstTurns.map((turn) => {
                        const key = String(turn.turnId || turn.id);
                        const count = turn.plan.length + turn.steps.length;
                        return (
                          <option key={key} value={key} data-activity-turn={key}>
                            第 {turn.roundNumber} 轮 · {shortHarnessLabel(turn.turnMeta)}
                            {count > 0 ? ` · ${count}` : ''}
                          </option>
                        );
                      })}
                    </Select>
                    {activityToolsBar}
                  </div>

                  <div className="fg-activity-rounds">
                    {newestFirstTurns
                      .filter((turn) => selectedActivityTurn === 'all' || String(turn.turnId || turn.id) === selectedActivityTurn)
                      .map((turn) => {
                        const key = String(turn.turnId || turn.id);
                        const collapsed = selectedActivityTurn === 'all' && Boolean(collapsedRounds[key]);
                        const meta = turn.turnMeta;
                        const metaInfo = formatRoundHeadlineMeta(meta);
                        const harnessLabel = shortEngineLabel(meta?.harnessName || meta?.harnessId || '') || '外置引擎';
                        const providerId =
                          (meta?.turnKind === 'cross_review' ? meta?.crossReviewMeta?.reviewerHarnessId : '') ||
                          meta?.harnessId ||
                          'custom';
                        const collabMeta = meta?.collaborationMeta;
                        const dispatchMode = collabMeta?.dispatchMode || 'multi_harness';
                        const isSubagentCollab = Boolean(
                          collabMeta?.enabled &&
                          (dispatchMode === 'outline_parallel' || dispatchMode === 'dynamic_subagents'),
                        );
                        const roundTag =
                          meta?.turnKind === 'cross_review'
                            ? meta.crossReviewMeta?.perspectiveLabel || '交叉复核'
                            : isSubagentCollab
                              ? `${dispatchMode === 'outline_parallel' ? '分章并行' : '子智能体'}${collabMeta?.maxConcurrency ? ` · 并发 ${collabMeta.maxConcurrency}` : ''}`
                              : meta?.turnKind === 'collaboration'
                                ? '多底座协同'
                                : '';
                        return (
                          <section
                            key={key}
                            className="fg-activity-round"
                            data-activity-round={turn.roundNumber}
                            data-turn-id={key}
                          >
                            <button
                              type="button"
                              className="fg-activity-round-head"
                              aria-expanded={!collapsed}
                              onClick={() => setCollapsedRounds((prev) => ({ ...prev, [key]: !collapsed }))}
                            >
                              <div className="fg-activity-round-title">
                                <ShellIcon name={collapsed ? 'chevronRight' : 'chevronDown'} className="ui-icon fg-activity-round-chev" />
                                <ProviderIcon id={providerId} size={15} className="fg-activity-round-provider" />
                                <strong>
                                  {meta?.turnKind === 'cross_review'
                                    ? `独立复核 · ${harnessLabel}`
                                    : `第 ${turn.roundNumber} 轮 · ${harnessLabel}`}
                                </strong>
                                {roundTag && <span className="fg-activity-round-tag">· {roundTag}</span>}
                                {metaInfo.summary && (
                                  <span className="fg-activity-round-count is-num" title={metaInfo.tokenTitle}>
                                    {metaInfo.summary}
                                  </span>
                                )}
                              </div>
                            </button>

                            {!collapsed && (
                              <div className="fg-activity-round-body">
                                {!effectiveOnlyFailed &&
                                  renderSubagentListSection(
                                    collabMeta?.branches,
                                    turn.steps,
                                    key,
                                    collabMeta,
                                  )}
                                {turn.plan.length > 0 && !effectiveOnlyFailed && (
                                  <div className="fg-panel-block fg-activity-plan-block">
                                    <div className="fg-activity-section-label">
                                      <span>执行计划</span>
                                      <span className="is-num">
                                        {turn.plan.filter((p) => p.status === 'completed' || p.status === 'done').length}/{turn.plan.length}
                                      </span>
                                    </div>
                                    <ul className="fg-plan-list">
                                      {turn.plan.map((item, idx) => (
                                        <li key={item.subId || idx} className="fg-plan-item" data-status={item.status}>
                                          <ShellIcon
                                            name={
                                              item.status === 'completed' || item.status === 'done'
                                                ? 'check'
                                                : item.status === 'failed'
                                                  ? 'errorCircle'
                                                  : item.status === 'in_progress' || item.status === 'running'
                                                    ? 'spinner'
                                                    : item.status === 'cancelled' || item.status === 'interrupted'
                                                      ? 'stop'
                                                      : 'clock'
                                            }
                                          />
                                          <span>{item.title}</span>
                                        </li>
                                      ))}
                                    </ul>
                                  </div>
                                )}

                                {(() => {
                                  const hasBranches = Boolean(meta?.collaborationMeta?.branches?.length);
                                  const displaySteps =
                                    hasBranches && !effectiveOnlyFailed
                                      ? turn.steps.filter((st) => !st.collabBranchId)
                                      : turn.steps;
                                  if (displaySteps.length > 0) {
                                    return (
                                      <>
                                        {hasBranches && !effectiveOnlyFailed && (
                                          <div className="fg-activity-section-label">
                                            <span>主智能体轨迹</span>
                                            <span className="is-num">{displaySteps.length}</span>
                                          </div>
                                        )}
                                        {renderStepStream(displaySteps, { streamKey: `turn:${key}` })}
                                      </>
                                    );
                                  }
                                  if (!hasBranches && turn.plan.length === 0) {
                                    return <p className="fg-empty-inline">该轮暂无记录执行轨迹</p>;
                                  }
                                  return null;
                                })()}
                              </div>
                            )}
                          </section>
                        );
                      })}
                  </div>
                </>
              );
            }

            const singleMeta = formatRoundHeadlineMeta(turnMeta);
            const singleEngine = shortEngineLabel(turnMeta?.harnessName || turnMeta?.harnessId || '');
            const singleHeadline = [singleEngine, singleMeta.summary].filter(Boolean).join(' · ');
            return (
              <>
                {(singleHeadline || terminalFailedCount > 0 || recoveredFailedCount > 0) && (
                  <div className="fg-activity-subhead fg-activity-summary">
                    <span className="fg-activity-subhead-title is-num" title={singleMeta.tokenTitle}>
                      {singleHeadline || `${steps.length} 项执行步骤`}
                    </span>
                    {activityToolsBar}
                  </div>
                )}

                {!effectiveOnlyFailed &&
                  renderSubagentListSection(
                    turnMeta?.collaborationMeta?.branches,
                    steps,
                    turnMeta?.turnId,
                    turnMeta?.collaborationMeta,
                  )}

                {plan.length > 0 && !effectiveOnlyFailed && (
                  <div className="fg-panel-block fg-activity-plan-block">
                    <div className="fg-activity-section-label">
                      <span>执行计划</span>
                      <span className="is-num">
                        {plan.filter((p) => p.status === 'completed' || p.status === 'done').length}/{plan.length}
                      </span>
                    </div>
                    <ul className="fg-plan-list">
                      {plan.map((item, idx) => (
                        <li key={item.subId || idx} className="fg-plan-item" data-status={item.status}>
                          <ShellIcon
                            name={
                              item.status === 'completed' || item.status === 'done'
                                ? 'check'
                                : item.status === 'failed'
                                  ? 'errorCircle'
                                  : item.status === 'in_progress' || item.status === 'running'
                                    ? 'spinner'
                                    : item.status === 'cancelled' || item.status === 'interrupted'
                                      ? 'stop'
                                      : 'clock'
                            }
                          />
                          <span>{item.title}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {(() => {
                  const hasBranches = Boolean(turnMeta?.collaborationMeta?.branches?.length);
                  const displaySteps =
                    hasBranches && !effectiveOnlyFailed
                      ? steps.filter((st) => !st.collabBranchId)
                      : steps;
                  if (displaySteps.length > 0) {
                    return (
                      <>
                        {hasBranches && !effectiveOnlyFailed && (
                          <div className="fg-activity-section-label">
                            <span>主智能体轨迹</span>
                            <span className="is-num">{displaySteps.length}</span>
                          </div>
                        )}
                        {renderStepStream(displaySteps)}
                      </>
                    );
                  }
                  if (!hasBranches && plan.length === 0) {
                    return <p className="fg-empty">{running ? '正在执行研究任务…' : '本轮暂无执行轨迹'}</p>;
                  }
                  return null;
                })()}
              </>
            );
          })()}
        </section>

        {/* TAB 3: Files (Inputs + Workspace Artifacts) */}
        <section
          role="tabpanel"
          aria-label="文件"
          data-panel-view="files"
          hidden={activeTab !== 'files'}
        >
          {fileError && <p role="alert" className="fg-error">{fileError}</p>}

          <div className="fg-file-tree-toolbar" data-file-tree-toolbar="true">
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              data-file-tree-refresh="true"
              pending={refreshingFiles}
              disabled={!m2?.listFiles || !sessionId}
              aria-label="刷新文件列表"
              data-tooltip="刷新文件列表"
              onClick={() => void handleRefreshFileTree()}
            >
              <ShellIcon name="refresh" />
            </Button>
            <div className="fg-file-tree-search-wrap">
              <input
                type="search"
                className="fg-file-tree-search"
                data-file-tree-search="true"
                placeholder="搜索文件…"
                aria-label="搜索文件"
                value={fileTreeQuery}
                onChange={(e) => setFileTreeQuery(e.target.value)}
              />
              {fileTreeQuery && (
                <button
                  type="button"
                  className="fg-file-tree-clear"
                  aria-label="清空搜索"
                  onClick={() => setFileTreeQuery('')}
                >
                  <ShellIcon name="close" />
                </button>
              )}
            </div>
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              data-file-tree-toggle-all="true"
              data-all-collapsed={allDirsCollapsed ? 'true' : 'false'}
              disabled={artifactTree.dirPaths.length === 0}
              aria-label={allDirsCollapsed ? '全部展开' : '全部折叠'}
              data-tooltip={allDirsCollapsed ? '全部展开' : '全部折叠'}
              onClick={toggleAllTreeDirs}
            >
              <ShellIcon name="chevronsUpDown" />
            </Button>
          </div>

          {effectiveInputs.length > 0 && (
            <div className="fg-panel-block fg-files-inputs-block" data-files-group="inputs">
              <div className="fg-panel-block-head">
                <h4>输入资料</h4>
                <span className="count is-num">{filteredInputs.length}</span>
                {onOpenMaterialModal && (
                  <Button size="sm" variant="ghost" onClick={onOpenMaterialModal}>
                    <ShellIcon name="plus" />
                    添加材料
                  </Button>
                )}
              </div>
              {filteredInputs.length === 0 ? (
                <p className="fg-empty-inline">输入资料中无匹配文件</p>
              ) : (
                <ul className="fg-file-list">
                  {filteredInputs.map((f) => (
                    <WorkspaceFileRowItem
                      key={f.path}
                      file={f}
                      isInput
                      busyPath={busyPath}
                      sessionId={sessionId}
                      m2={m2}
                      activeInTabs={activeFileTabPath === f.path}
                      onToggleInclude={m2 ? handleToggleInput : undefined}
                      onDeleteInput={m2 ? handleDeleteInput : undefined}
                      onOpenTab={(file) => void openDrillInReader(file)}
                      onFullscreenPreview={(file) => void openFullscreenPreview(file)}
                    />
                  ))}
                </ul>
              )}
            </div>
          )}

          <section
            className={`fg-workspace-files${effectiveInputs.length === 0 ? ' is-standalone' : ''}`}
            aria-label="会话工作区文件"
            data-files-group="artifacts"
          >
            <div className="fg-panel-block-head">
              <h4>工作区产出</h4>
              <span className="count is-num">{filteredArtifacts.length + legacyFiles.length}</span>
              {effectiveInputs.length === 0 && onOpenMaterialModal && (
                <Button size="sm" variant="ghost" onClick={onOpenMaterialModal}>
                  <ShellIcon name="plus" />
                  添加材料
                </Button>
              )}
            </div>
            {filteredArtifacts.length === 0 && legacyFiles.length === 0 ? (
              <p className="fg-empty-inline">
                {trimmedFileQuery
                  ? `未找到匹配「${fileTreeQuery.trim()}」的工作区文件`
                  : running
                    ? '等待模型生成文件产出…'
                    : '本轮暂无代码、图表或报告产出'}
              </p>
            ) : (
              <ul className="fg-file-tree" data-file-tree="true" role="tree" aria-label="工作区目录树">
                {renderTreeNodes(artifactTree.nodes, 0)}
                {legacyFiles
                  .filter((lf) => !trimmedFileQuery || lf.name.toLowerCase().includes(trimmedFileQuery))
                  .map((lf) => (
                    <li key={lf.url} className="fg-workspace-file-row">
                      <div className="fg-workspace-file-head">
                        <FileTypeIcon name={lf.name} size={15} />
                        <span className="fg-workspace-file-name">{lf.name}</span>
                        <a
                          className="rwb-button"
                          data-variant="ghost"
                          data-size="sm"
                          href={sanitizeHref(lf.url)}
                          download={lf.name}
                          aria-label={`下载 ${lf.name}`}
                        >
                          <ShellIcon name="download" />
                        </a>
                      </div>
                    </li>
                  ))}
              </ul>
            )}
          </section>
        </section>

        {/* TAB 4: Dual Work Notes (UI_STANDARDS Scheme-A soft-well + zero duplicate thinking spam) */}
        <section
          role="tabpanel"
          aria-label="笔记"
          data-panel-view="notes"
          hidden={activeTab !== 'notes'}
        >
          <div className="fg-panel-block fg-user-notes-block">
            <div className="fg-panel-block-head fg-notes-head-bar">
              <h4>我的研究笔记</h4>
              {saveState !== 'idle' && (
                <span className="fg-note-save-state" role="status">
                  {saveState === 'saving'
                    ? '保存中…'
                    : saveState === 'saved'
                      ? '已自动保存'
                      : '保存失败'}
                </span>
              )}
              <div className="fg-note-export-links">
                {noteDraft.trim().length > 0 && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-note-export-btn"
                    data-notes-preview-toggle="true"
                    aria-pressed={notesPreviewMode}
                    onClick={() => setNotesPreviewMode((v) => !v)}
                  >
                    <ShellIcon name={notesPreviewMode ? 'edit' : 'eye'} />
                    {notesPreviewMode ? '编辑' : '预览'}
                  </Button>
                )}
                {m3 && sessionId && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-icon-action"
                    data-save-notes-kb="true"
                    aria-label="保存笔记到知识库"
                    data-tooltip="保存到知识库"
                    disabled={savingNotesKb || !noteDraft.trim()}
                    pending={savingNotesKb}
                    onClick={() => void handleSaveNotesToKnowledge()}
                  >
                    <ShellIcon name="book" />
                  </Button>
                )}
                {mdExportHref ? (
                  <a className="rwb-button fg-note-export-btn" data-variant="ghost" data-size="sm" href={mdExportHref} download>
                    <ShellIcon name="download" />
                    .md
                  </a>
                ) : (
                  <Button size="sm" variant="ghost" className="fg-note-export-btn" onClick={exportLocalMarkdownNote}>
                    <ShellIcon name="download" />
                    .md
                  </Button>
                )}
                {docxExportHref && (
                  <a className="rwb-button fg-note-export-btn" data-variant="ghost" data-size="sm" href={docxExportHref} download>
                    <ShellIcon name="download" />
                    .docx
                  </a>
                )}
              </div>
            </div>

            {notesPreviewMode && noteDraft.trim().length > 0 ? (
              <div
                className="fg-user-notes-preview fg-body"
                data-notes-preview="true"
                title="双击进入编辑"
                onDoubleClick={() => setNotesPreviewMode(false)}
              >
                <SafeMarkdown
                  content={noteDraft}
                  resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                  resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                />
              </div>
            ) : (
              <textarea
                ref={noteEditorRef}
                className="fg-user-notes-editor"
                aria-label="我的研究笔记 Markdown 编辑器"
                placeholder="记录研究假设、关键数据或待核实清单（支持 Markdown，自动保存）…"
                rows={7}
                value={noteDraft}
                onChange={(e) => handleNoteChange(e.target.value)}
                onBlur={handleNoteBlur}
              />
            )}

            <div className="fg-note-footer-bar">
              <div className="fg-note-inject-row">
                <ToggleSwitch
                  label="作为本轮参考上下文"
                  checked={injectToContext}
                  disabled={!m2 || !sessionId}
                  onChange={(e) => void handleToggleInject(e.target.checked)}
                />
              </div>
              {noteDraft.trim().length > 0 && (
                <span className="fg-note-char-count is-num">{noteDraft.trim().length} 字</span>
              )}
            </div>

            {noteError && (
              <small role="alert" className="fg-error">
                {noteError}
                {noteErrorRoute && (
                  <>
                    {' '}
                    <a href={noteErrorRoute}>前往设置</a>
                  </>
                )}
              </small>
            )}
          </div>
        </section>
      </div>
      )}

      <Button
        size="sm"
        variant="ghost"
        className="fg-bottom"
        data-scroll-bottom-pill="research"
        data-visible={panelAway ? 'true' : 'false'}
        aria-label="滚动到底部"
        data-tooltip="滚动到底部"
        aria-hidden={!panelAway}
        tabIndex={panelAway ? 0 : -1}
        onClick={handlePanelScrollToBottom}
      >
        <ShellIcon name="chevronDown" />
      </Button>

      {/* Fullscreen File Preview Modal (GlassModal size="xl") */}
      <GlassModal
        open={Boolean(previewTarget)}
        size="xl"
        className="fg-file-preview-modal"
        title={previewTarget?.name || '文件预览'}
        onClose={closePreview}
      >
        {previewTarget && (
          <div className="fg-file-preview-dialog">
            <div className="fg-file-preview-bar">
              <div className="fg-file-preview-meta">
                <span>{previewTarget.path}</span>
                {formatFileSize(previewData?.sizeBytes ?? previewTarget.sizeBytes) && (
                  <small className="is-num">{formatFileSize(previewData?.sizeBytes ?? previewTarget.sizeBytes)}</small>
                )}
                {previewData?.kind === 'table' && previewData.totalRows !== undefined && (
                  <small className="is-num">
                    共 {previewData.totalRows} 行{previewData.truncated ? '（预览前 200 行）' : ''}
                  </small>
                )}
              </div>
              <div className="fg-file-preview-actions">
                {previewData?.text && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      void navigator.clipboard?.writeText(previewData.text || '').then(() => notifyToast('已复制文件内容'));
                    }}
                  >
                    <ShellIcon name="copy" />
                    复制
                  </Button>
                )}
                {(previewData?.downloadUrl || previewTarget.downloadUrl || previewTarget.previewUrl) && (
                  <a
                    className="rwb-button"
                    data-variant="primary"
                    data-size="sm"
                    href={sanitizeHref(previewData?.downloadUrl || previewTarget.downloadUrl || previewTarget.previewUrl)}
                    download={previewTarget.name}
                  >
                    <ShellIcon name="download" />
                    下载原文件
                  </a>
                )}
              </div>
            </div>

            {previewLoading && <p className="fg-empty" role="status">正在加载文件预览…</p>}
            {previewError && <p role="alert" className="fg-error">{previewError}</p>}

            {!previewLoading && previewData && (
              <div className="fg-file-preview-stage" data-preview-kind={previewData.kind}>
                {previewData.kind === 'chart' && (previewData.chartSpec || parseInteractiveChartSpec(previewData.text)) && (
                  <FinGPTInteractiveChart spec={(previewData.chartSpec || parseInteractiveChartSpec(previewData.text))!} />
                )}

                {previewData.kind === 'image' && (
                  <img src={sanitizeHref(previewData.previewUrl)} alt={previewData.name} />
                )}

                {previewData.kind === 'table' && (
                  <FinGPTSpreadsheetViewer
                    preview={previewData}
                    loadingSheet={previewLoading}
                    showDownload={false}
                    onSelectSheet={(sheet) => void openFullscreenPreview(previewTarget, sheet)}
                  />
                )}

                {previewData.kind === 'text' && (
                  <div className="fg-preview-text-stage">
                    {previewData.truncated && (
                      <div className="fg-preview-truncated" role="status">文件较大，已截断展示，可下载原文件查看完整内容。</div>
                    )}
                    {/\.md$/i.test(previewData.name) ? (
                      <div className="fg-body">
                        <SafeMarkdown
                          content={previewData.text || ''}
                          resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                          resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        />
                      </div>
                    ) : (
                      <FinGPTCodeViewer code={previewData.text || ''} filename={previewData.name} />
                    )}
                  </div>
                )}

                {previewData.kind === 'pdf' && (
                  <iframe
                    className="fg-preview-pdf"
                    title={previewData.name}
                    src={sanitizeHref(previewData.previewUrl)}
                  />
                )}

                {previewData.kind === 'binary' && (
                  <div className="fg-preview-binary">
                    <ShellIcon name="document" />
                    <p>当前文件类型暂不支持在线预览，请下载到本地打开。</p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </GlassModal>
    </div>
  );
}
