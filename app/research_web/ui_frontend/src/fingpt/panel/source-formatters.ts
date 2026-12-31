import { cleanHarnessDisplayName } from '../../icons';
import type { ResearchSource, ResearchTurnMeta } from '../../fingpt-m2-types';

export const SOURCE_BATCH_SIZE = 30;
export const ACTIVITY_WINDOW_SIZE = 80;
export const SNAPSHOT_WINDOW_SIZE = 100;

export const STATUS_LABELS: Record<string, string> = {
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

export const SOURCE_FILTERS: ReadonlyArray<{ id: 'all' | 'datahub' | 'web' | 'document'; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'datahub', label: 'DataHub' },
  { id: 'web', label: '外部网页' },
  { id: 'document', label: '文档' },
];

export const SOURCE_TOOL_LABELS: Record<string, string> = {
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

export const SOURCE_PROVIDER_LABELS: Record<string, string> = {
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

export const SOURCE_PARAM_LABELS: Record<string, string> = {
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

export function humanizeSourceParam(rawArg: string): string {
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

export function isSnapshotNumericColumn(col: string, rows: Record<string, unknown>[]): boolean {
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

export function getSnapshotSortValue(col: string, row: Record<string, unknown>): number | string | null {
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

export function formatSourceGapText(raw: string): string {
  let text = (raw || '').trim();
  if (!text) return '';
  text = text.replace(/tool call error:\s*tool call failed for\s*`?[^`）)]+`?/gi, '接口调用失败');
  text = text.replace(/\b([a-z][a-z0-9_]{3,})\b/g, (token) => SOURCE_TOOL_LABELS[token.toLowerCase()] || token);
  return text;
}

export const CATEGORY_LABELS: Record<string, string> = {
  uploads: '上传',
  references: '引用',
  artifacts: '产出',
};

export const SOURCE_TYPE_LABELS: Record<string, string> = {
  upload: '本地上传',
  knowledge: '知识库',
  report: '报告库',
};

export function errorText(err: unknown): string {
  return err instanceof Error ? err.message : '操作未完成，请重试。';
}

export function sourceNumber(s: ResearchSource, i: number): number {
  return /^S[1-9]\d*$/.test(s.id) ? Number(s.id.slice(1)) : i + 1;
}

export function workspaceFileIcon(name: string, mime?: string): string {
  const lower = name.toLowerCase();
  if (/\.chart\.json$/i.test(lower)) return 'chart';
  if ((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/.test(lower)) return 'image';
  if (/\.(py|js|mjs|ts|tsx|json|sh|sql)$/.test(lower)) return 'code';
  if (/\.(csv|xlsx?|tsv)$/.test(lower)) return 'table';
  return 'document';
}

export function formatFileSize(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDuration(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '--';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const totalSec = Math.round(ms / 1000);
  if (totalSec < 60) return `${(ms / 1000).toFixed(1)}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`;
}

export function formatTokensCompact(usage?: ResearchTurnMeta['tokenUsage']): string {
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

export function formatTokens(usage?: ResearchTurnMeta['tokenUsage']): string {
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

export function downloadBlob(blob: Blob, filename: string) {
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

export function rowsToCsv(rows: Record<string, unknown>[]): string {
  if (!rows.length) return '';
  const keys = Array.from(new Set(rows.flatMap((row) => Object.keys(row || {}))));
  const escape = (val: unknown) => {
    const str = val == null ? '' : typeof val === 'object' ? JSON.stringify(val) : String(val);
    return /[",\r\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
  };
  return [keys.map(escape).join(','), ...rows.map((row) => keys.map((k) => escape(row?.[k])).join(','))].join('\n');
}

export function shortHarnessLabel(meta?: ResearchTurnMeta): string {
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

export function shortEngineLabel(raw?: string | null): string {
  const cleaned = cleanHarnessDisplayName(raw || '');
  return cleaned.replace(/\s+CLI$/i, '').trim() || cleaned;
}

export function formatJsonPretty(raw?: string): string {
  const text = (raw || '').trim();
  if (!text) return '';
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}
