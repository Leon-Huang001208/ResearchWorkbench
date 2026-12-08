/**
 * Unified DataHub tool controller for the Asset single-stock workspace.
 * Routes quote, K-line, company profile, financials, capital/margin,
 * holders, announcements, news, and research reports through
 * `/api/research/data/tools/{tool}/execute` via `datahub-client.mjs`.
 */

import { executeDataTool } from './datahub-client.mjs';
import { safeLog } from './core.mjs';

export const DEFAULT_ASSET_SYMBOL = '600519.SH';

function randomRequestId(prefix = 'asset') {
  const suffix = globalThis.crypto?.randomUUID?.()?.replace(/-/g, '').slice(0, 12)
    || Math.random().toString(36).slice(2, 14);
  return `${prefix}-${suffix}`;
}

function formatDateYmd(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

const EARLIEST_MARKET_DATE = '1990-12-19';
const HISTORY_CHUNK_DAYS = 1095;
const DEFAULT_KLINE_ADJUSTMENT = 'qfq';
const VALID_ADJUSTMENTS = new Set(['none', 'qfq', 'hfq']);

function shiftYmd(ymd, deltaDays) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(ymd || ''));
  if (!m) return daysAgoYmd(-deltaDays);
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + deltaDays));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
}

function mergeKlineBars(existing = [], incoming = []) {
  const byDate = new Map();
  for (const row of existing) {
    if (row?.date) byDate.set(row.date, row);
  }
  for (const row of incoming) {
    if (row?.date && !byDate.has(row.date)) byDate.set(row.date, row);
  }
  return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

function daysAgoYmd(days) {
  const now = new Date();
  now.setDate(now.getDate() - days);
  return formatDateYmd(now);
}

/** Normalize user-entered asset codes across stocks, indices, ETFs, funds, bonds, futures & commodities. */
export const GLOBAL_INDEX_IDS = Object.freeze([
  'SSE',
  'CHINEXT',
  'CSI300',
  'HSI',
  'HSTECH',
  'HSCEI',
  'DJI',
  'NASDAQ',
  'SP500',
]);
const GLOBAL_INDEX_SET = new Set(GLOBAL_INDEX_IDS);

export const MULTI_ASSET_CATALOG = Object.freeze([
  // Major A-share & global indices
  { asset: '000001.SH', name: '上证指数', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'sz sZZs sh000001 sse 上证综指 大盘' },
  { asset: '399001.SZ', name: '深证成指', asset_type: 'index', exchange: 'SZ', tag: '指数', aliases: 'szcz sz399001 深成指' },
  { asset: '399006.SZ', name: '创业板指', asset_type: 'index', exchange: 'SZ', tag: '指数', aliases: 'cyb cybz chinext 创业板' },
  { asset: '000300.SH', name: '沪深300', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'hs300 csi300 沪深300指数' },
  { asset: '000688.SH', name: '科创50', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'kc50 star50 科创板50' },
  { asset: '000905.SH', name: '中证500', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'zz500 csi500' },
  { asset: '000852.SH', name: '中证1000', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'zz1000 csi1000' },
  { asset: '000016.SH', name: '上证50', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'sz50 sse50' },
  { asset: '899050.BJ', name: '北证50', asset_type: 'index', exchange: 'BJ', tag: '指数', aliases: 'bz50 bj899050' },
  { asset: 'HSI', name: '恒生指数', asset_type: 'index', exchange: 'HK', tag: '港指', aliases: 'hz hszs 恒指 hang seng' },
  { asset: 'HSTECH', name: '恒生科技', asset_type: 'index', exchange: 'HK', tag: '港指', aliases: 'hk hskj 恒科' },
  { asset: 'HSCEI', name: '恒生国企', asset_type: 'index', exchange: 'HK', tag: '港指', aliases: 'gq hsgq 国企指数' },
  { asset: 'DJI', name: '道琼斯工业', asset_type: 'index', exchange: 'US', tag: '美指', aliases: 'dz dqs 道指 dow' },
  { asset: 'NASDAQ', name: '纳斯达克', asset_type: 'index', exchange: 'US', tag: '美指', aliases: 'nz nsdk 纳指 ndx' },
  { asset: 'SP500', name: '标普500', asset_type: 'index', exchange: 'US', tag: '美指', aliases: 'bp bp500 spx 标普' },
  // Popular ETFs
  { asset: '510300.SH', name: '沪深300ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'hs300etf 华泰柏瑞沪深300' },
  { asset: '510500.SH', name: '中证500ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'zz500etf 南方中证500' },
  { asset: '510050.SH', name: '上证50ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'sz50etf 华夏上证50' },
  { asset: '588000.SH', name: '科创50ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'kc50etf 华夏科创50' },
  { asset: '159915.SZ', name: '创业板ETF', asset_type: 'etf', exchange: 'SZ', tag: 'ETF', aliases: 'cybetf 易方达创业板' },
  { asset: '513100.SH', name: '纳指ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'nzetf 国泰纳斯达克100' },
  { asset: '513050.SH', name: '中概互联ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'zghletf 中概互联网' },
  { asset: '518880.SH', name: '黄金ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'hjetf 华安黄金' },
  { asset: '512880.SH', name: '证券ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'zqetf 券商etf' },
  { asset: '512480.SH', name: '半导体ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'bdtetf 芯片etf' },
  { asset: '512010.SH', name: '医药ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'yyetf 易方达沪深300医药' },
  { asset: '511090.SH', name: '30年国债ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'gzetf 国债etf 债券etf' },
  { asset: '512890.SH', name: '红利低波ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'hldbetf 红利etf' },
  // Popular public funds
  { asset: '110011.OF', name: '易方达优质精选混合', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'yfdyzjx 易方达中小盘' },
  { asset: '005827.OF', name: '易方达蓝筹精选混合', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'yfdlcjx 蓝筹精选' },
  { asset: '161725.OF', name: '招商中证白酒指数', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'zsbj 白酒基金' },
  { asset: '000001.OF', name: '华夏成长混合', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'hxcz 华夏成长' },
  // Representative convertible bonds, futures & spot commodities
  { asset: '113050.SH', name: '南银转债', asset_type: 'bond', exchange: 'SH', tag: '债券', aliases: 'nyzz 可转债' },
  { asset: '127045.SZ', name: '牧原转债', asset_type: 'bond', exchange: 'SZ', tag: '债券', aliases: 'myzz 可转债' },
  { asset: 'AU9999', name: '黄金现货 AU9999', asset_type: 'commodity', exchange: 'SGE', tag: '商品', aliases: 'hjxh gold 黄金 现货黄金' },
  { asset: 'AU2506', name: '沪金主力 AU2506', asset_type: 'futures', exchange: 'SHFE', tag: '期货', aliases: 'hj 黄金期货 沪金' },
  { asset: 'IF2506', name: '沪深300期指 IF2506', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'gzqh 股指期货 沪深300期货' },
]);

const CATALOG_BY_ASSET = new Map(MULTI_ASSET_CATALOG.map((item) => [item.asset, item]));

export function lookupCatalogAsset(symbol) {
  const upper = String(symbol || '').trim().toUpperCase();
  return CATALOG_BY_ASSET.get(upper) || null;
}

/** Search curated indices, ETFs, funds, bonds & futures + synthesize direct 6-digit multi-asset candidates. */
export function searchMultiAssetCatalog(rawQuery, { limit = 6 } = {}) {
  const q = String(rawQuery || '').normalize('NFKC').trim().toLowerCase();
  if (!q) return [];
  const scored = [];
  const seen = new Set();
  for (const item of MULTI_ASSET_CATALOG) {
    const assetLower = item.asset.toLowerCase();
    const codeLower = assetLower.split('.')[0];
    const nameLower = item.name.toLowerCase();
    const aliasTokens = String(item.aliases || '').toLowerCase().split(/\s+/).filter(Boolean);
    let score = -1;
    if (q === assetLower || q === codeLower || q === nameLower || aliasTokens.includes(q)) score = 320;
    else if (codeLower.startsWith(q) || assetLower.startsWith(q)) score = 260;
    else if (nameLower.startsWith(q) || aliasTokens.some((t) => t.startsWith(q))) score = 220;
    else if (nameLower.includes(q) || assetLower.includes(q) || aliasTokens.some((t) => t.includes(q))) score = 140;
    if (score >= 0) {
      seen.add(item.asset);
      scored.push({ score, item });
    }
  }
  if (/^\d{6}$/.test(q)) {
    const pushDirect = (asset, name, assetType, exchange, tag, score) => {
      if (seen.has(asset)) return;
      seen.add(asset);
      scored.push({ score, item: { asset, name, asset_type: assetType, exchange, tag } });
    };
    if (/^(51|56|58)\d{4}$/.test(q)) pushDirect(`${q}.SH`, `上交所 ETF ${q}`, 'etf', 'SH', 'ETF', 240);
    else if (/^159\d{3}$/.test(q)) pushDirect(`${q}.SZ`, `深交所 ETF ${q}`, 'etf', 'SZ', 'ETF', 240);
    else if (/^399\d{3}$/.test(q)) pushDirect(`${q}.SZ`, `深证指数 ${q}`, 'index', 'SZ', '指数', 240);
    else if (/^899\d{3}$/.test(q)) pushDirect(`${q}.BJ`, `北证指数 ${q}`, 'index', 'BJ', '指数', 240);
    else if (/^000\d{3}$/.test(q)) pushDirect(`${q}.SH`, `上证/中证指数 ${q}`, 'index', 'SH', '指数', 210);
    else if (/^(113|118)\d{3}$/.test(q)) pushDirect(`${q}.SH`, `上交所债券 ${q}`, 'bond', 'SH', '债券', 230);
    else if (/^(123|127|128)\d{3}$/.test(q)) pushDirect(`${q}.SZ`, `深交所债券 ${q}`, 'bond', 'SZ', '债券', 230);
    if (/^(0[0-9]|1[016]|2[0-9]|3[0-9]|4[0-9]|5[0168])\d{4}$/.test(q)) {
      pushDirect(`${q}.OF`, `公募基金 ${q}`, 'fund', 'OF', '基金', 160);
    }
  }
  scored.sort((a, b) => b.score - a.score || a.item.asset.localeCompare(b.item.asset));
  return scored.slice(0, limit).map(({ item }) => ({
    asset: item.asset,
    name: item.name,
    exchange: item.exchange,
    asset_type: item.asset_type,
    tag: item.tag,
  }));
}

export function normalizeAssetSymbol(raw) {
  const text = String(raw || '').trim().toUpperCase();
  if (!text) return '';
  if (GLOBAL_INDEX_SET.has(text)) return text;
  if (/^[0-9]{6}\.(SH|SZ|BJ|OF|IB)$/.test(text)) return text;
  const prefixed = text.match(/^(SH|SZ|BJ|OF)([0-9]{6})$/);
  if (prefixed) return `${prefixed[2]}.${prefixed[1]}`;
  if (/^[0-9]{6}$/.test(text)) {
    if (text.startsWith('6') || text.startsWith('5')) return `${text}.SH`;
    if (text.startsWith('8') || text.startsWith('4') || text.startsWith('92')) return `${text}.BJ`;
    return `${text}.SZ`;
  }
  return text;
}

export function isCnEquitySymbol(symbol) {
  return /^[0-9]{6}\.(SH|SZ|BJ)$/.test(String(symbol || '').trim().toUpperCase());
}

/** Detect canonical asset type from symbol & optional explicit hint. */
export function detectAssetType(symbol, explicitType = '') {
  const upper = String(symbol || '').trim().toUpperCase();
  const explicit = String(explicitType || '').trim().toLowerCase();
  if (!upper) return explicit || 'stock';
  if (GLOBAL_INDEX_SET.has(upper)) return 'index';
  if (['index', 'etf', 'fund', 'bond', 'futures', 'commodity'].includes(explicit)) return explicit;
  if (/^[0-9]{6}\.OF$/.test(upper)) return 'fund';
  if (/^(000\d{3}\.SH|399\d{3}\.SZ|899\d{3}\.BJ)$/.test(upper)) return 'index';
  if (/^(5[168]\d{4}\.SH|159\d{3}\.SZ)$/.test(upper)) return 'etf';
  if (/^(11\d{4}\.SH|12\d{4}\.SZ|[0-9]{6}\.IB)$/.test(upper)) return 'bond';
  if (/^(AU|AG)\d{4}$/.test(upper) && upper.endsWith('9999')) return 'commodity';
  if (/^[A-Z]{1,3}\d{3,4}(?:\.[A-Z]{2,5})?$/.test(upper)) return 'futures';
  return explicit || 'stock';
}

export function isSupportedAssetSymbol(symbol, assetType = 'stock') {
  const upper = String(symbol || '').trim().toUpperCase();
  if (!upper) return false;
  const resolved = detectAssetType(upper, assetType);
  if (resolved === 'stock') return isCnEquitySymbol(upper);
  if (resolved === 'index') return GLOBAL_INDEX_SET.has(upper) || /^[0-9]{6}\.(SH|SZ|BJ)$/.test(upper);
  if (resolved === 'etf' || resolved === 'fund') return /^[0-9]{6}(?:\.(SH|SZ|BJ|OF))?$/.test(upper);
  if (resolved === 'bond') return /^[0-9]{6}(?:\.(SH|SZ|IB))?$/.test(upper);
  if (resolved === 'futures' || resolved === 'commodity') return /^[A-Z0-9._-]{2,20}$/.test(upper);
  return false;
}

/** Read recently viewed asset symbols from browser storage without coupling app.mjs to storage globals. */
export function readRecentAssetSymbols(accountId = 'single-user') {
  try {
    const storage = globalThis.localStorage;
    if (!storage || typeof storage.getItem !== 'function') return [];
    const raw = storage.getItem(`rwb.asset.recent.v1:${String(accountId || 'single-user')}`);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.map((row) => row?.symbol).filter(Boolean) : [];
  } catch {
    return [];
  }
}

function extractRows(result) {
  if (!result || typeof result !== 'object') return [];
  if (Array.isArray(result.rows)) return result.rows;
  if (Array.isArray(result.sample_rows)) return result.sample_rows;
  if (Array.isArray(result.items)) return result.items;
  return [];
}

function extractLimitation(result) {
  if (!result || typeof result !== 'object') return '';
  if (Array.isArray(result.limitations) && result.limitations.length) {
    return String(result.limitations[0]);
  }
  if (result.error?.message) return String(result.error.message);
  if (result.status && result.status !== 'complete' && result.status !== 'snapshot') {
    return String(result.status);
  }
  return '';
}

function toNum(value) {
  if (value === null || value === undefined || value === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

/** Normalize get_stock_kline (history or sina_recent) rows into asset-chart OHLCV bars. */
export function normalizeKlineRows(rawRows = [], symbol = '') {
  const out = [];
  for (const row of Array.isArray(rawRows) ? rawRows : []) {
    if (!row || typeof row !== 'object') continue;
    const rawDate = row.date || row.day || row['时间'] || row['日期'] || '';
    const date = String(rawDate).slice(0, 10);
    const close = toNum(row.close ?? row['收盘']);
    if (!date || close === null) continue;
    const open = toNum(row.open ?? row['开盘']) ?? close;
    const high = toNum(row.high ?? row['最高']) ?? Math.max(open, close);
    const low = toNum(row.low ?? row['最低']) ?? Math.min(open, close);
    const volume = toNum(row.volume ?? row.vol ?? row['成交量']) ?? 0;
    const amount = toNum(row.amount ?? row.turnover ?? row['成交额']) ?? null;
    out.push({
      asset: row.asset || symbol,
      date,
      open,
      high,
      low,
      close,
      volume,
      ...(amount !== null ? { amount, turnover: amount } : {}),
      ...(row.turnover_rate_pct != null ? { turnover_rate_pct: toNum(row.turnover_rate_pct) } : {}),
    });
  }
  out.sort((a, b) => a.date.localeCompare(b.date));
  return out;
}

/** Normalize fund NAV rows (`get_fund_detail(dataset=nav)`) into line-series bars. */
export function normalizeNavRows(rawRows = [], symbol = '') {
  const out = [];
  for (const row of Array.isArray(rawRows) ? rawRows : []) {
    if (!row || typeof row !== 'object') continue;
    const rawDate = row.date || row['净值日期'] || row['日期'] || '';
    const date = String(rawDate).slice(0, 10);
    const nav = toNum(row.unit_nav ?? row.nav ?? row.close ?? row['单位净值']);
    if (!date || nav === null || nav <= 0) continue;
    const cumNav = toNum(row.cumulative_nav ?? row['累计净值']);
    const dailyPct = toNum(row.daily_change_pct ?? row.change_pct ?? row['日增长率']);
    out.push({
      asset: symbol,
      date,
      open: nav,
      high: nav,
      low: nav,
      close: nav,
      volume: 0,
      lineOnly: true,
      ...(cumNav !== null ? { cumulative_nav: cumNav } : {}),
      ...(dailyPct !== null ? { daily_change_pct: dailyPct } : {}),
      ...(row.distribution_text ? { distribution_text: String(row.distribution_text).trim() } : {}),
    });
  }
  out.sort((a, b) => a.date.localeCompare(b.date));
  return out;
}

function createEmptySnapshot(symbol = '', assetType = 'stock') {
  const resolvedType = detectAssetType(symbol, assetType);
  return {
    symbol,
    assetType: resolvedType,
    chartMode: resolvedType === 'fund' || resolvedType === 'etf' || resolvedType === 'bond' || resolvedType === 'commodity' ? 'line' : 'kline',
    quote: null,
    quoteMeta: null,
    klineRows: [],
    klineMeta: null,
    klineAdjustment: resolvedType === 'stock' ? DEFAULT_KLINE_ADJUSTMENT : 'none',
    klineByAdjustment: {},
    profile: null,
    profileMeta: null,
    fundProfile: [],
    fundHoldings: [],
    fundHoldingsMeta: null,
    fundDistributions: [],
    fundDistributionsMeta: null,
    bondInfo: null,
    derivativesInfo: [],
    financials: [],
    financialsMeta: null,
    margin: [],
    marginMeta: null,
    marginDaysLoaded: 0,
    marginLoadingMore: false,
    fundFlow: [],
    fundFlowMeta: null,
    holdersSummary: null,
    holdersDetails: [],
    holdersMeta: null,
    news: [],
    newsMeta: null,
    announcements: [],
    announcementsMeta: null,
    announcementsPage: 0,
    announcementsHasMore: false,
    announcementsLoadingMore: false,
    research: [],
    researchMeta: null,
    researchDaysLoaded: 0,
    researchLoadingMore: false,
    loadedCore: false,
    loadedTopics: {},
    errors: {},
  };
}

function normalizeDisclosureRows(rows = [], symbol = '') {
  const code6 = String(symbol || '').split('.')[0];
  return (Array.isArray(rows) ? rows : []).map((row) => {
    const artCode = String(row?.art_code || '').trim();
    const title = String(row?.title_ch || row?.title || '公司公告').trim();
    const colName = Array.isArray(row?.columns) && row.columns[0]?.column_name
      ? String(row.columns[0].column_name).trim()
      : '';
    const dateRaw = String(row?.notice_date || row?.display_time || row?.eiTime || '').slice(0, 10);
    const url = artCode && /^\d{6}$/.test(code6)
      ? `https://data.eastmoney.com/notices/detail/${code6}/${encodeURIComponent(artCode)}.html`
      : String(row?.url || '');
    return {
      id: artCode || `${title}:${dateRaw}`,
      art_code: artCode,
      title,
      publisher: colName || '东方财富公告',
      document_date: dateRaw,
      published_at: String(row?.display_time || row?.notice_date || dateRaw),
      notice_date: dateRaw,
      summary: '',
      url,
    };
  });
}

function mergeUniqueAnnouncements(existing = [], incoming = []) {
  const seen = new Set();
  const merged = [];
  for (const row of [...(Array.isArray(existing) ? existing : []), ...(Array.isArray(incoming) ? incoming : [])]) {
    const key = String(row?.art_code || `${row?.title || ''}|${String(row?.document_date || row?.notice_date || row?.published_at || '').slice(0, 10)}`);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    merged.push(row);
  }
  return merged;
}

function mergeUniqueMarginRows(existing = [], incoming = []) {
  const byDate = new Map();
  for (const row of [...(Array.isArray(existing) ? existing : []), ...(Array.isArray(incoming) ? incoming : [])]) {
    const d = String(row?.date || '').slice(0, 10);
    if (!d) continue;
    byDate.set(d, { ...row, date: d });
  }
  return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

function mergeUniqueResearch(existing = [], incoming = []) {
  const seen = new Set();
  const merged = [];
  for (const row of [...(Array.isArray(existing) ? existing : []), ...(Array.isArray(incoming) ? incoming : [])]) {
    const dt = String(row?.published_at || row?.publish_date || '').slice(0, 10);
    const key = String(row?.report_id || row?.id || `${row?.title || ''}|${dt}`);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    merged.push(row);
  }
  return merged.sort((a, b) =>
    String(b?.published_at || b?.publish_date || '').localeCompare(String(a?.published_at || a?.publish_date || '')),
  );
}

const isBusyLimitation = (text) => /provider_busy|busy/i.test(String(text || ''));
const delayMs = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export function createAssetDataHubController({ api, onChange = () => {} } = {}) {
  const cache = new Map();
  const topicInflight = new Map();
  const watchlistQuoteCache = new Map();
  const previewKlineCache = new Map();
  const previewAttemptTs = new Map();
  let previewGen = 0;
  let previewInflightSym = '';
  let previewInflightPromise = null;
  let abortController = null;
  let watchlistAbort = null;
  let watchlistGen = 0;
  let generation = 0;

  const state = {
    symbol: '',
    assetType: 'stock',
    activeTopic: 'overview',
    loading: false,
    topicLoading: false,
    error: null,
    topicError: null,
    data: createEmptySnapshot(),
    watchlistQuotes: {},
    watchlistExtended: {},
    watchlistPreviewIntel: {},
    watchlistLoading: false,
    previewSymbol: '',
    previewBars: [],
  };
  let marketSnapshotMap = new Map();
  let marketSnapshotTs = 0;
  let marketSnapshotInflight = null;
  const boardCatalogCache = new Map();
  const boardCatalogInflight = new Map();
  const boardMembersCache = new Map();
  const boardMembersInflight = new Map();
  const extendedSparklineCache = new Map();
  const extendedProfileCache = new Map();
  const extendedMarginCache = new Map();
  const previewIntelCache = new Map();
  const extendedInflight = new Set();

  function getOrCreateCache(symbol, assetType) {
    const key = `${assetType}:${symbol}`;
    if (!cache.has(key)) {
      if (cache.size >= 16) {
        const oldest = cache.keys().next().value;
        if (oldest !== undefined) cache.delete(oldest);
      }
      cache.set(key, createEmptySnapshot(symbol, assetType));
    }
    return cache.get(key);
  }

  function syncSnapshot(entry) {
    state.data = { ...entry, loadedTopics: { ...entry.loadedTopics }, errors: { ...entry.errors } };
    onChange();
  }

  function cancel() {
    generation += 1;
    abortController?.abort();
    abortController = null;
    topicInflight.clear();
    watchlistGen += 1;
    watchlistAbort?.abort();
    watchlistAbort = null;
    state.loading = false;
    state.topicLoading = false;
    state.watchlistLoading = false;
  }

  async function callTool(toolName, args, { scope = 'market', refresh = false, signal } = {}) {
    const response = await executeDataTool(
      api,
      toolName,
      { request_id: randomRequestId(toolName), ...args },
      { scope, refresh, signal },
    );
    const rows = extractRows(response);
    const ok = response?.data_success !== false && response?.status !== 'failed';
    return {
      ok,
      rows,
      provider: response?.provider || response?.source || null,
      asOf: response?.as_of || response?.retrieved_at || null,
      status: response?.status || (ok ? 'complete' : 'failed'),
      limitation: extractLimitation(response),
      raw: response,
    };
  }

  function parseFundProfileMap(rows = []) {
    const map = {};
    for (const row of Array.isArray(rows) ? rows : []) {
      const k = String(row?.field || '').trim();
      const v = String(row?.value ?? row?.original_value ?? '').trim();
      if (k && v) map[k] = v;
    }
    return map;
  }

  async function loadIndexCore(entry, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const today = daysAgoYmd(0);
    const isGlobal = GLOBAL_INDEX_SET.has(symbol);
    const startHistory = daysAgoYmd(isGlobal ? 180 : HISTORY_CHUNK_DAYS);
    const isCurrent = () => ticket === generation && !signal?.aborted;
    const catalogHit = lookupCatalogAsset(symbol);
    entry.chartMode = 'kline';
    entry.klineAdjustment = 'none';

    let fallbackDailyBars = [];
    const tasks = [
      (async () => {
        try {
          let res = await callTool(
            'get_index_kline',
            { index: symbol, start_date: startHistory, end_date: today },
            { scope: 'market', refresh, signal },
          );
          let bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
          if (!bars.length && isCurrent()) {
            res = await callTool(
              'get_index_kline',
              { index: symbol, start_date: startHistory, end_date: today },
              { scope: 'market', refresh: true, signal },
            );
            bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
          }
          if (!isCurrent()) return;
          if (bars.length) {
            const firstBar = res.rows?.[0] || {};
            if (!entry.quote && firstBar['简称']) {
              entry.profile = { ...(entry.profile || {}), SECURITY_NAME_ABBR: String(firstBar['简称']).trim() };
            }
            const meta = {
              provider: res.provider,
              asOf: res.asOf || bars.at(-1)?.date || today,
              status: res.status,
              rowCount: bars.length,
              degraded: false,
              adjustment: 'none',
              loadedStartDate: isGlobal ? bars[0].date : startHistory,
              fullHistory: isGlobal,
              olderLoading: false,
            };
            entry.klineRows = bars;
            entry.klineDegraded = false;
            entry.klineMeta = meta;
            delete entry.errors.kline;
          } else {
            entry.klineDegraded = true;
            entry.errors.kline = res.limitation || '暂无指数日线行情';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.klineDegraded = true;
          entry.errors.kline = err?.message || '指数日线读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_index_kline', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const indexSet = isGlobal ? 'global-v1' : 'core-v1';
          let res = await callTool('get_index_price_indicators', { index_set: indexSet }, { scope: 'market', refresh, signal });
          if ((!res.ok || !res.rows.length) && isCurrent()) {
            res = await callTool('get_index_price_indicators', { index_set: indexSet }, { scope: 'market', refresh: true, signal });
          }
          if (!isCurrent()) return;
          const match = (res.rows || []).find((r) => {
            const keys = [r?.index_id, r?.asset, r?.code].map((k) => String(k || '').trim().toUpperCase());
            return keys.includes(symbol);
          });
          if (match) {
            if (Array.isArray(match.daily_bars) && match.daily_bars.length) {
              fallbackDailyBars = normalizeKlineRows(match.daily_bars, symbol);
            }
            if (toNum(match.price) !== null) {
              entry.quote = {
                name: match.name || catalogHit?.name || symbol,
                close: match.price,
                price: match.price,
                yclose: match.previous_close ?? (toNum(match.price) !== null && toNum(match.change) !== null ? toNum(match.price) - toNum(match.change) : null),
                change: match.change,
                change_pct: match.change_pct,
                date: String(match.quote_trade_date || match.as_of || '').slice(0, 10),
                market: match.market || catalogHit?.exchange || '',
                currency: match.currency || 'CNY',
                publisher: match.publisher || '',
              };
              entry.quoteMeta = { provider: res.provider, asOf: match.as_of || res.asOf, status: res.status };
              delete entry.errors.quote;
            }
          }
        } catch (err) {
          if (!isCurrent()) return;
          safeLog('asset_datahub_tool_failed', { tool: 'get_index_price_indicators', status: err?.code || 'failed' });
        }
      })(),
    ];

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    if (!entry.klineRows.length && fallbackDailyBars.length) {
      entry.klineRows = fallbackDailyBars;
      entry.klineDegraded = false;
      entry.klineMeta = {
        provider: entry.quoteMeta?.provider || 'global_indices',
        asOf: fallbackDailyBars.at(-1)?.date || today,
        status: 'complete',
        rowCount: fallbackDailyBars.length,
        degraded: false,
        adjustment: 'none',
        loadedStartDate: fallbackDailyBars[0].date,
        fullHistory: true,
        olderLoading: false,
      };
      delete entry.errors.kline;
    }
    if (!entry.quote && entry.klineRows.length) {
      const last = entry.klineRows.at(-1);
      const prev = entry.klineRows.length > 1 ? entry.klineRows.at(-2) : null;
      const change = prev ? last.close - prev.close : null;
      const changePct = prev && prev.close ? ((last.close - prev.close) / prev.close) * 100 : null;
      entry.quote = {
        name: entry.profile?.SECURITY_NAME_ABBR || catalogHit?.name || symbol,
        close: last.close,
        price: last.close,
        open: last.open,
        high: last.high,
        low: last.low,
        yclose: prev?.close ?? null,
        volume: last.volume,
        amount: last.amount ?? null,
        change,
        change_pct: changePct,
        date: last.date,
      };
      entry.quoteMeta = entry.klineMeta;
      delete entry.errors.quote;
    } else if (!entry.quote && catalogHit) {
      entry.quote = { name: catalogHit.name, date: '' };
    }
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  async function loadFundCore(entry, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const code6 = symbol.split('.')[0];
    const today = daysAgoYmd(0);
    const startHistory = daysAgoYmd(HISTORY_CHUNK_DAYS);
    const isCurrent = () => ticket === generation && !signal?.aborted;
    const catalogHit = lookupCatalogAsset(symbol);
    entry.chartMode = 'line';
    entry.klineAdjustment = 'none';

    const tasks = [
      (async () => {
        try {
          let res = await callTool(
            'get_fund_detail',
            { code: code6, dataset: 'nav', start_date: startHistory, end_date: today },
            { scope: 'market', refresh, signal },
          );
          let bars = res.ok ? normalizeNavRows(res.rows, symbol) : [];
          if (!bars.length && isCurrent()) {
            res = await callTool(
              'get_fund_detail',
              { code: code6, dataset: 'nav', start_date: startHistory, end_date: today },
              { scope: 'market', refresh: true, signal },
            );
            bars = res.ok ? normalizeNavRows(res.rows, symbol) : [];
          }
          if (!isCurrent()) return;
          if (bars.length) {
            const meta = {
              provider: res.provider,
              asOf: res.asOf || bars.at(-1)?.date || today,
              status: res.status,
              rowCount: bars.length,
              degraded: false,
              adjustment: 'none',
              loadedStartDate: startHistory,
              fullHistory: false,
              olderLoading: false,
            };
            entry.klineRows = bars;
            entry.klineDegraded = false;
            entry.klineMeta = meta;
            delete entry.errors.kline;
          } else {
            entry.klineDegraded = true;
            entry.errors.kline = res.limitation || '暂无基金净值历史';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.klineDegraded = true;
          entry.errors.kline = err?.message || '基金净值读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_fund_detail', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const res = await callTool('get_fund_info', { asset: symbol }, { scope: 'market', refresh, signal });
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.fundProfile = res.rows;
            const pmap = parseFundProfileMap(res.rows);
            entry.profile = {
              SECURITY_NAME_ABBR: pmap['基金简称'] || catalogHit?.name || symbol,
              ORG_NAME: pmap['基金全称'] || pmap['基金简称'] || '',
              TRADE_MARKET: pmap['基金类型'] || (entry.assetType === 'etf' ? 'ETF 指数基金' : '开放式基金'),
              EM2016: pmap['跟踪标的'] && !/无跟踪标的/.test(pmap['跟踪标的']) ? pmap['跟踪标的'] : pmap['基金类型'] || '',
              CHAIRMAN: pmap['基金经理人'] || pmap['基金经理'] || '',
              ORG_PROFILE: pmap['业绩比较基准'] ? `业绩比较基准：${pmap['业绩比较基准']}` : '',
              ...pmap,
            };
            entry.profileMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.profile;
          } else {
            entry.errors.profile = res.limitation || '暂无基金档案';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.profile = err?.message || '基金档案读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_fund_info', status: err?.code || 'failed' });
        }
      })(),
    ];

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    const last = entry.klineRows.at(-1) || null;
    const prev = entry.klineRows.length > 1 ? entry.klineRows.at(-2) : null;
    const displayName = entry.profile?.SECURITY_NAME_ABBR || catalogHit?.name || symbol;
    if (last) {
      const change = prev ? last.close - prev.close : null;
      const changePct =
        last.daily_change_pct != null
          ? last.daily_change_pct
          : prev && prev.close
            ? ((last.close - prev.close) / prev.close) * 100
            : null;
      entry.quote = {
        name: displayName,
        close: last.close,
        price: last.close,
        yclose: prev?.close ?? null,
        change,
        change_pct: changePct,
        cumulative_nav: last.cumulative_nav ?? null,
        date: last.date,
      };
      entry.quoteMeta = entry.klineMeta;
      delete entry.errors.quote;
    } else {
      entry.quote = { name: displayName, date: '' };
    }
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  async function loadBondOrDerivativesCore(entry, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const type = entry.assetType;
    const today = daysAgoYmd(0);
    const startHistory = daysAgoYmd(180);
    const isCurrent = () => ticket === generation && !signal?.aborted;
    const catalogHit = lookupCatalogAsset(symbol);
    entry.klineAdjustment = 'none';

    const toolName =
      type === 'bond'
        ? 'get_bond_market_data'
        : type === 'commodity'
          ? 'get_commodity_spot'
          : 'get_futures_kline';
    const tasks = [
      (async () => {
        try {
          const res = await callTool(
            toolName,
            { asset: symbol, start_date: startHistory, end_date: today },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            const bars = normalizeKlineRows(res.rows, symbol);
            if (bars.length) {
              const hasOhlcSpread = bars.some((b) => b.high !== b.low || b.open !== b.close);
              entry.chartMode = hasOhlcSpread ? 'kline' : 'line';
              entry.klineRows = bars;
              entry.klineMeta = {
                provider: res.provider,
                asOf: res.asOf || bars.at(-1)?.date || today,
                status: res.status,
                rowCount: bars.length,
                degraded: false,
                adjustment: 'none',
                loadedStartDate: bars[0].date,
                fullHistory: false,
                olderLoading: false,
              };
              delete entry.errors.kline;
              return;
            }
          }
          entry.klineDegraded = true;
          entry.errors.kline = res.limitation || '上游数据源暂未返回该品种行情';
        } catch (err) {
          if (!isCurrent()) return;
          entry.klineDegraded = true;
          entry.errors.kline = err?.message || '行情读取失败';
          safeLog('asset_datahub_tool_failed', { tool: toolName, status: err?.code || 'failed' });
        }
      })(),
    ];

    if (type === 'bond') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool('get_bond_basicinfo', { asset: symbol }, { scope: 'market', refresh, signal });
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.bondInfo = res.rows[0];
              entry.profile = res.rows[0];
              entry.profileMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.profile;
            } else {
              entry.errors.profile = res.limitation || '暂无债券基本资料';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.profile = err?.message || '债券资料读取失败';
          }
        })(),
      );
    }

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    const last = entry.klineRows.at(-1) || null;
    const prev = entry.klineRows.length > 1 ? entry.klineRows.at(-2) : null;
    const displayName = entry.bondInfo?.name || entry.bondInfo?.['简称'] || catalogHit?.name || symbol;
    entry.quote = last
      ? {
          name: displayName,
          close: last.close,
          price: last.close,
          yclose: prev?.close ?? null,
          change: prev ? last.close - prev.close : null,
          change_pct: prev && prev.close ? ((last.close - prev.close) / prev.close) * 100 : null,
          date: last.date,
        }
      : { name: displayName, date: '' };
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  async function loadCore(entry, { refresh = false, signal, ticket }) {
    if (entry.assetType === 'index') return loadIndexCore(entry, { refresh, signal, ticket });
    if (entry.assetType === 'etf' || entry.assetType === 'fund') return loadFundCore(entry, { refresh, signal, ticket });
    if (['bond', 'futures', 'commodity'].includes(entry.assetType)) {
      return loadBondOrDerivativesCore(entry, { refresh, signal, ticket });
    }
    const symbol = entry.symbol;
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const startHistory = daysAgoYmd(HISTORY_CHUNK_DAYS);
    const isCurrent = () => ticket === generation && !signal?.aborted;

    const tasks = [
      (async () => {
        try {
          const res = await callTool('get_stock_quote', { assets: [symbol] }, { scope: 'market', refresh, signal });
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.quote = res.rows[0];
            entry.quoteMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.quote;
          } else {
            entry.errors.quote = res.limitation || '暂无最新报价';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.quote = err?.message || '报价读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_quote', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const adj =
            !entry.klineDegraded && VALID_ADJUSTMENTS.has(entry.klineAdjustment)
              ? entry.klineAdjustment
              : DEFAULT_KLINE_ADJUSTMENT;
          const historyArgs = {
            asset: symbol,
            view: 'history',
            start_date: startHistory,
            end_date: yesterday,
            frequency: 'daily',
            adjustment: adj,
          };
          let res = { ok: false, rows: [] };
          let bars = [];
          try {
            res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh, signal });
            bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
          } catch (firstErr) {
            if (signal?.aborted) throw firstErr;
            res = { ok: false, rows: [], limitation: firstErr?.message || '' };
          }
          if (!bars.length && isCurrent()) {
            try {
              res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh: true, signal });
              bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
            } catch (retryErr) {
              if (signal?.aborted) throw retryErr;
              res = { ok: false, rows: [], limitation: retryErr?.message || '' };
            }
          }
          let degraded = false;
          let resolvedAdj = adj;
          if (!bars.length && isCurrent()) {
            if (adj === 'qfq') {
              try {
                res = await callTool(
                  'get_stock_kline',
                  { asset: symbol, view: 'tencent_qfq_recent' },
                  { scope: 'market', refresh, signal },
                );
                bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
              } catch (qfqErr) {
                if (signal?.aborted) throw qfqErr;
                bars = [];
              }
            }
            if (!bars.length && isCurrent()) {
              res = await callTool(
                'get_stock_kline',
                { asset: symbol, view: 'sina_recent' },
                { scope: 'market', refresh, signal },
              );
              bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
              resolvedAdj = 'none';
            }
            degraded = bars.length > 0 && bars.length < 30;
          }
          if (!isCurrent()) return;
          if (bars.length) {
            const meta = {
              provider: res.provider,
              asOf: res.asOf || bars.at(-1)?.date || today,
              status: res.status,
              rowCount: bars.length,
              degraded,
              adjustment: resolvedAdj,
              loadedStartDate: degraded ? bars[0].date : startHistory,
              fullHistory: false,
              olderLoading: false,
            };
            entry.klineRows = bars;
            entry.klineDegraded = degraded;
            entry.klineAdjustment = resolvedAdj;
            entry.klineMeta = meta;
            entry.klineByAdjustment = { ...(entry.klineByAdjustment || {}), [resolvedAdj]: { rows: bars, meta, degraded } };
            delete entry.errors.kline;
          } else {
            entry.klineDegraded = true;
            entry.errors.kline = res.limitation || '暂无日线行情';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.klineDegraded = true;
          entry.errors.kline = err?.message || '日线行情读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_kline', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const res = await callTool(
            'get_stock_company_profile',
            { asset: symbol, dataset: 'profile' },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.profile = res.rows[0];
            entry.profileMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.profile;
          } else {
            entry.errors.profile = res.limitation || '暂无公司资料';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.profile = err?.message || '公司资料读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_company_profile', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const res = await callTool(
            'get_stock_financials',
            { asset: symbol, dataset: 'financial_highlights' },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.financials = res.rows;
            entry.financialsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.financials;
          } else {
            entry.errors.financials = res.limitation || '暂无财务指标';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.financials = err?.message || '财务指标读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_financials', status: err?.code || 'failed' });
        }
      })(),
    ];

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  async function loadTopic(entry, topic, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const today = daysAgoYmd(0);
    const start30 = daysAgoYmd(30);
    const isCurrent = () => ticket === generation && !signal?.aborted;

    if (entry.assetType === 'etf' || entry.assetType === 'fund') {
      const code6 = symbol.split('.')[0];
      const fundTasks = [];
      if (topic === 'overview' || topic === 'holdings') {
        if (refresh || !entry.fundHoldings.length) {
          fundTasks.push(
            (async () => {
              try {
                const res = await callTool('get_fund_holdings', { asset: symbol }, { scope: 'market', refresh, signal });
                if (!isCurrent()) return;
                if (res.ok && res.rows.length) {
                  entry.fundHoldings = res.rows;
                  entry.fundHoldingsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
                  delete entry.errors.fundHoldings;
                } else {
                  entry.errors.fundHoldings = res.limitation || '暂无基金重仓股明细';
                }
              } catch (err) {
                if (!isCurrent()) return;
                entry.errors.fundHoldings = err?.message || '基金持仓读取失败';
                safeLog('asset_datahub_tool_failed', { tool: 'get_fund_holdings', status: err?.code || 'failed' });
              }
            })(),
          );
        }
      }
      if (topic === 'distributions') {
        if (refresh || !entry.fundDistributions.length) {
          fundTasks.push(
            (async () => {
              try {
                const res = await callTool(
                  'get_fund_detail',
                  { code: code6, dataset: 'distributions' },
                  { scope: 'market', refresh, signal },
                );
                if (!isCurrent()) return;
                if (res.ok && res.rows.length) {
                  entry.fundDistributions = res.rows;
                  entry.fundDistributionsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
                  delete entry.errors.fundDistributions;
                } else {
                  entry.errors.fundDistributions = res.limitation || '暂无历年分红记录';
                }
              } catch (err) {
                if (!isCurrent()) return;
                entry.errors.fundDistributions = err?.message || '分红记录读取失败';
                safeLog('asset_datahub_tool_failed', { tool: 'get_fund_detail', status: err?.code || 'failed' });
              }
            })(),
          );
        }
      }
      if (fundTasks.length) await Promise.allSettled(fundTasks);
      if (!isCurrent()) return;
      entry.loadedTopics[topic] = true;
      syncSnapshot(entry);
      return;
    }

    if (entry.assetType !== 'stock') {
      entry.loadedTopics[topic] = true;
      syncSnapshot(entry);
      return;
    }

    const loadFinancials = async () => {
      if (!refresh && entry.financials.length) return;
      try {
        const res = await callTool(
          'get_stock_financials',
          { asset: symbol, dataset: 'financial_highlights' },
          { scope: 'market', refresh, signal },
        );
        if (!isCurrent()) return;
        if (res.ok && res.rows.length) {
          entry.financials = res.rows;
          entry.financialsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
          delete entry.errors.financials;
        } else {
          entry.errors.financials = res.limitation || '暂无财务指标';
        }
      } catch (err) {
        if (!isCurrent()) return;
        entry.errors.financials = err?.message || '财务指标读取失败';
        safeLog('asset_datahub_tool_failed', { tool: 'get_stock_financials', status: err?.code || 'failed' });
      }
    };

    const tasks = [];
    let transientBusy = false;
    if (topic === 'overview' || topic === 'financials') {
      tasks.push(loadFinancials());
    } else if (topic === 'capital') {
      tasks.push(
        (async () => {
          const callMarginChunk = async (startDate, endDate) => {
            let res = await callTool(
              'get_stock_margin_trading',
              { asset: symbol, start_date: startDate, end_date: endDate },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return null;
            if (!res.ok && isBusyLimitation(res.limitation)) {
              await delayMs(450);
              if (!isCurrent()) return null;
              res = await callTool(
                'get_stock_margin_trading',
                { asset: symbol, start_date: startDate, end_date: endDate },
                { scope: 'market', refresh, signal },
              );
            }
            return res;
          };

          // Fetch sequentially: 2 chunks (~116 calendar days, respecting <60d cap per call) then fund flow.
          try {
            const c1 = await callMarginChunk(daysAgoYmd(58), today);
            if (!c1 || !isCurrent()) return;
            if (c1.ok && c1.rows.length) {
              entry.margin = mergeUniqueMarginRows([], c1.rows);
              entry.marginMeta = { provider: c1.provider, asOf: c1.asOf, status: c1.status };
              entry.marginDaysLoaded = 58;
              delete entry.errors.margin;
              syncSnapshot(entry);
              const c2 = await callMarginChunk(daysAgoYmd(116), daysAgoYmd(59));
              if (c2 && isCurrent() && c2.ok && c2.rows.length) {
                entry.margin = mergeUniqueMarginRows(entry.margin, c2.rows);
                entry.marginDaysLoaded = 116;
                syncSnapshot(entry);
              }
            } else {
              if (isBusyLimitation(c1.limitation)) transientBusy = true;
              entry.errors.margin = c1.limitation || '暂无两融数据';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (isBusyLimitation(err?.message)) transientBusy = true;
            entry.errors.margin = err?.message || '两融数据读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_margin_trading', status: err?.code || 'failed' });
          }

          try {
            const res = await callTool(
              'get_stock_fund_flow',
              { asset: symbol, start_date: start30, end_date: today },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.fundFlow = res.rows;
              entry.fundFlowMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.fundFlow;
            } else {
              entry.errors.fundFlow = res.limitation || '上游资金流暂不可用';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.fundFlow = err?.message || '资金流读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_fund_flow', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'holders') {
      tasks.push(
        (async () => {
          const callWithBusyRetry = async (dataset) => {
            let res = await callTool(
              'get_stock_equity_holders',
              { asset: symbol, dataset },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return null;
            if (!res.ok && isBusyLimitation(res.limitation)) {
              await delayMs(450);
              if (!isCurrent()) return null;
              res = await callTool(
                'get_stock_equity_holders',
                { asset: symbol, dataset },
                { scope: 'market', refresh, signal },
              );
            }
            return res;
          };

          // Run sequentially to respect Tinysoft's single-session concurrency limit.
          try {
            const res = await callWithBusyRetry('latest_top10_summary');
            if (!res || !isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.holdersSummary = res.rows[0];
              entry.holdersMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.holdersSummary;
            } else {
              if (isBusyLimitation(res.limitation)) transientBusy = true;
              entry.errors.holdersSummary = res.limitation || '暂无前十汇总';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (isBusyLimitation(err?.message)) transientBusy = true;
            entry.errors.holdersSummary = err?.message || '前十汇总读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_equity_holders', status: err?.code || 'failed' });
          }

          try {
            const res = await callWithBusyRetry('latest_top10_details');
            if (!res || !isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.holdersDetails = res.rows;
              entry.holdersMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.holdersDetails;
            } else {
              if (isBusyLimitation(res.limitation)) transientBusy = true;
              entry.errors.holdersDetails = res.limitation || '暂无十大股东明细';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (isBusyLimitation(err?.message)) transientBusy = true;
            entry.errors.holdersDetails = err?.message || '十大股东明细读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_equity_holders', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'news') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool(
              'get_stock_news',
              { asset: symbol, limit: 50 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.news = res.rows;
              entry.newsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.news;
            } else {
              entry.errors.news = res.limitation || '暂无个股资讯';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.news = err?.message || '个股资讯读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_news', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'announcements') {
      tasks.push(
        (async () => {
          // Prefer paginated EastMoney disclosures (20/page, no 31-day cap); fallback to get_company_announcements.
          try {
            const disc = await callTool(
              'get_stock_disclosure',
              { asset: symbol, dataset: 'list', page: 1 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (disc.ok && disc.rows.length) {
              const normalized = normalizeDisclosureRows(disc.rows, symbol);
              entry.announcements = normalized;
              entry.announcementsMeta = { provider: disc.provider, asOf: disc.asOf, status: disc.status };
              entry.announcementsPage = 1;
              entry.announcementsHasMore = disc.rows.length >= 15;
              delete entry.errors.announcements;
              return;
            }
          } catch {
            // Fall through to get_company_announcements.
          }
          try {
            const res = await callTool(
              'get_company_announcements',
              { asset: symbol, start_date: start30, end_date: today, top_k: 50 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.announcements = res.rows;
              entry.announcementsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              entry.announcementsPage = 1;
              entry.announcementsHasMore = false;
              delete entry.errors.announcements;
            } else {
              entry.announcementsHasMore = false;
              entry.errors.announcements = res.limitation || '近 30 日暂无公告';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.announcementsHasMore = false;
            entry.errors.announcements = err?.message || '公司公告读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_company_announcements', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'research') {
      tasks.push(
        (async () => {
          try {
            const w1 = await callTool(
              'search_research_reports',
              { asset: symbol, start_date: daysAgoYmd(29), end_date: today, limit: 30 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (w1.ok && w1.rows.length) {
              entry.research = mergeUniqueResearch([], w1.rows);
              entry.researchMeta = { provider: w1.provider, asOf: w1.asOf, status: w1.status };
              entry.researchDaysLoaded = 30;
              delete entry.errors.research;
              syncSnapshot(entry);
            } else {
              entry.researchDaysLoaded = 30;
            }
            const w2 = await callTool(
              'search_research_reports',
              { asset: symbol, start_date: daysAgoYmd(59), end_date: daysAgoYmd(30), limit: 30 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            entry.researchDaysLoaded = 60;
            if (w2.ok && w2.rows.length) {
              entry.research = mergeUniqueResearch(entry.research, w2.rows);
              entry.researchMeta = { provider: w2.provider, asOf: w2.asOf, status: w2.status };
              delete entry.errors.research;
            }
            if (!entry.research.length) {
              entry.errors.research = w1.limitation || w2.limitation || '近 60 日暂无研报';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (!entry.research.length) {
              entry.errors.research = err?.message || '个股研报读取失败';
            }
            safeLog('asset_datahub_tool_failed', { tool: 'search_research_reports', status: err?.code || 'failed' });
          }
        })(),
      );
    }

    if (tasks.length) {
      await Promise.allSettled(tasks);
    }
    if (!isCurrent()) return;
    if (!transientBusy) {
      entry.loadedTopics[topic] = true;
    }
    syncSnapshot(entry);
  }

  async function activate(route = {}, { fallbackSymbol = '', refresh = false } = {}) {
    const rawSymbol = route?.asset || fallbackSymbol || DEFAULT_ASSET_SYMBOL;
    const symbol = normalizeAssetSymbol(rawSymbol);
    const assetType = detectAssetType(symbol, route?.assetType || 'stock');
    const topic = String(route?.assetView || 'overview');

    if (!symbol || !isSupportedAssetSymbol(symbol, assetType)) {
      state.symbol = symbol;
      state.assetType = assetType;
      state.activeTopic = topic;
      state.loading = false;
      state.topicLoading = false;
      state.error = null;
      state.topicError = null;
      state.data = createEmptySnapshot(symbol, assetType);
      onChange();
      return state.data;
    }

    const entry = getOrCreateCache(symbol, assetType);
    const needsCore = refresh || !entry.loadedCore || Boolean(entry.klineDegraded);
    const needsTopic = refresh || !entry.loadedTopics[topic];

    state.symbol = symbol;
    state.assetType = assetType;
    state.activeTopic = topic;
    state.error = null;
    state.topicError = null;
    state.data = { ...entry, loadedTopics: { ...entry.loadedTopics }, errors: { ...entry.errors } };

    if (!needsCore && !needsTopic) {
      state.loading = false;
      state.topicLoading = false;
      onChange();
      return state.data;
    }

    cancel();
    const ticket = generation;
    abortController = new AbortController();
    const signal = abortController.signal;

    state.loading = needsCore && !entry.quote && !entry.klineRows.length;
    state.topicLoading = needsTopic && !state.loading;
    onChange();

    try {
      const jobs = [];
      if (needsCore) jobs.push(loadCore(entry, { refresh, signal, ticket }));
      if (needsTopic) jobs.push(loadTopic(entry, topic, { refresh, signal, ticket }));
      await Promise.all(jobs);
    } finally {
      if (ticket === generation) {
        state.loading = false;
        state.topicLoading = false;
        syncSnapshot(entry);
      }
    }
    return state.data;
  }

  /** Sequentially fetch real-time quotes for multi-asset watchlist symbols. */
  async function ensureMarketSnapshot({ refresh = false } = {}) {
    const now = Date.now();
    if (!refresh && marketSnapshotMap.size && now - marketSnapshotTs <= 90000) {
      return marketSnapshotMap;
    }
    if (!marketSnapshotInflight) {
      marketSnapshotInflight = callTool(
        'get_stock_quote',
        { exchange: 'ALL' },
        { scope: 'market', refresh },
      )
        .then((res) => {
          if (res.ok && Array.isArray(res.rows) && res.rows.length) {
            const nextMap = new Map();
            for (const row of res.rows) {
              const key = normalizeAssetSymbol(row?.asset || row?.symbol || '');
              if (key) nextMap.set(key, row);
            }
            if (nextMap.size) {
              marketSnapshotMap = nextMap;
              marketSnapshotTs = Date.now();
            }
          }
          return marketSnapshotMap;
        })
        .catch(() => {
          safeLog('watchlist_extended_snapshot_failed');
          return marketSnapshotMap;
        })
        .finally(() => {
          marketSnapshotInflight = null;
        });
    }
    await marketSnapshotInflight;
    return marketSnapshotMap;
  }

  function snapshotRowToBoardMember(hit, fallbackSymbol = '', fallbackName = '') {
    const sym = normalizeAssetSymbol(hit?.asset || hit?.symbol || fallbackSymbol);
    const price = toNum(hit?.price ?? hit?.close);
    const change = toNum(hit?.change);
    const derivedYclose =
      toNum(hit?.yclose ?? hit?.prev_close) ??
      (price !== null && change !== null ? Number((price - change).toFixed(4)) : null);
    return {
      symbol: sym,
      code: sym.split('.')[0] || String(hit?.code || ''),
      name: String(hit?.name || fallbackName || sym).replace(/\s+/g, ''),
      price,
      change,
      change_pct: toNum(hit?.change_pct),
      amplitude_pct: toNum(hit?.amplitude_pct),
      open: toNum(hit?.open),
      high: toNum(hit?.high),
      low: toNum(hit?.low),
      yclose: derivedYclose,
      volume: toNum(hit?.volume),
      amount: toNum(hit?.amount),
      turnover_rate_pct: toNum(hit?.turnover_rate_pct),
      volume_ratio: toNum(hit?.volume_ratio),
      change_5m_pct: toNum(hit?.change_5m_pct),
      change_60d_pct: toNum(hit?.change_60d_pct),
      change_ytd_pct: toNum(hit?.change_ytd_pct),
      float_market_cap: toNum(hit?.float_market_cap),
      total_market_cap: toNum(hit?.total_market_cap),
      pe_dynamic: toNum(hit?.pe_dynamic ?? hit?.pe_ttm),
      pb: toNum(hit?.pb ?? hit?.pb_mrq),
      limit_up_price: toNum(hit?.limit_up_price),
      limit_down_price: toNum(hit?.limit_down_price),
      board: hit?.board || null,
      exchange: hit?.exchange || sym.split('.')[1] || null,
      listing_date: hit?.listing_date || null,
      trade_status: hit?.trade_status || null,
    };
  }

  function getMarketSegmentStats() {
    const acc = {};
    for (const hit of marketSnapshotMap.values()) {
      const seg = String(hit?.board || '').toLowerCase();
      if (!seg) continue;
      if (!acc[seg]) acc[seg] = { sumPct: 0, cntPct: 0, amount: 0, count: 0 };
      acc[seg].count += 1;
      const pct = toNum(hit?.change_pct);
      if (pct !== null) {
        acc[seg].sumPct += pct;
        acc[seg].cntPct += 1;
      }
      const amt = toNum(hit?.amount);
      if (amt !== null) acc[seg].amount += amt;
    }
    const out = {};
    for (const [seg, s] of Object.entries(acc)) {
      out[`market:${seg}`] = {
        change_pct: s.cntPct ? Number((s.sumPct / s.cntPct).toFixed(2)) : null,
        amount: s.amount || null,
        count: s.count,
      };
    }
    return out;
  }

  async function loadPredefinedBoardCatalog(kind = 'industry', { refresh = false } = {}) {
    const normalizedKind = kind === 'concept' ? 'concept' : 'industry';
    const cached = boardCatalogCache.get(normalizedKind);
    if (!refresh && cached && Date.now() - cached.ts < 300000) {
      return cached.rows;
    }
    if (!refresh && boardCatalogInflight.has(normalizedKind)) {
      return boardCatalogInflight.get(normalizedKind);
    }
    const task = (async () => {
      try {
        const res = await callTool(
          'get_index_basicinfo',
          { kind: normalizedKind },
          { scope: 'market', refresh },
        );
        const rows = (res.ok && Array.isArray(res.rows) ? res.rows : [])
          .filter((r) => r && r.board_id && r.name)
          .map((r) => ({
            id: String(r.board_id).trim(),
            board_id: String(r.board_id).trim(),
            name: String(r.name).trim(),
            kind: normalizedKind,
            change_pct: toNum(r.change_pct),
            amount: toNum(r.amount),
            total_market_cap: toNum(r.total_market_cap),
            up_count: toNum(r.up_count),
            down_count: toNum(r.down_count),
            leader_name: r.leader_name ? String(r.leader_name).trim() : '',
            leader_change_pct: toNum(r.leader_change_pct),
            as_of: r.as_of || null,
          }));
        if (rows.length) {
          boardCatalogCache.set(normalizedKind, { rows, ts: Date.now() });
        }
        return rows;
      } catch (err) {
        safeLog('watchlist_board_catalog_failed', { kind: normalizedKind, status: err?.code || 'failed' });
        return cached?.rows || [];
      } finally {
        boardCatalogInflight.delete(normalizedKind);
      }
    })();
    boardCatalogInflight.set(normalizedKind, task);
    return task;
  }

  async function loadPredefinedBoardMembers(board, { refresh = false } = {}) {
    if (!board || typeof board !== 'object') return { rows: [], asOf: null, error: '无效板块' };
    const id = String(board.id || board.board_id || '').trim();
    if (!id) return { rows: [], asOf: null, error: '无效板块代码' };

    const cached = boardMembersCache.get(id);
    if (!refresh && cached && Date.now() - cached.ts < 90000) {
      return cached.data;
    }
    if (!refresh && boardMembersInflight.has(id)) {
      return boardMembersInflight.get(id);
    }

    const task = (async () => {
      try {
        // 1. Market-segment boards (科创板/创业板/北交所/沪深主板) filter directly from the full-market snapshot.
        if (id.startsWith('market:')) {
          const segment = id.slice('market:'.length);
          const snap = await ensureMarketSnapshot({ refresh });
          const rows = [];
          for (const hit of snap.values()) {
            if (!hit) continue;
            if (segment === 'all' || String(hit.board || '').toLowerCase() === segment) {
              rows.push(snapshotRowToBoardMember(hit));
            }
          }
          const data = { rows, asOf: rows[0]?.as_of || null, provider: 'eastmoney', error: '' };
          if (rows.length) boardMembersCache.set(id, { data, ts: Date.now() });
          return data;
        }

        // 1b. Multi-asset curated pools (ETF / Bond / Commodity / Futures)
        if (Array.isArray(board.items) && board.items.length) {
          const sourceKind = String(board.sourceKind || 'fund_nav');
          const today = daysAgoYmd(0);
          const startNav = daysAgoYmd(95);
          const rows = [];
          const extPatch = {};
          let providerName = '';
          let failedCount = 0;

          const fetchOne = async (item) => {
            const sym = normalizeAssetSymbol(item.symbol || item.asset || '');
            const code6 = sym.split('.')[0];
            const baseRow = {
              symbol: sym,
              code: code6 || sym,
              name: String(item.name || sym).trim(),
              asset_type: item.asset_type || board.assetType || 'etf',
              price: null,
              change: null,
              change_pct: null,
              amplitude_pct: null,
              open: null,
              high: null,
              low: null,
              yclose: null,
              volume: null,
              amount: null,
              turnover_rate_pct: null,
              volume_ratio: null,
              change_5m_pct: null,
              change_60d_pct: null,
              change_ytd_pct: null,
              float_market_cap: null,
              total_market_cap: null,
              pe_dynamic: null,
              pb: null,
              limit_up_price: null,
              limit_down_price: null,
              board: item.tag || board.badge || null,
              exchange: sym.includes('.') ? sym.split('.')[1] : (item.exchange || null),
              listing_date: null,
              trade_status: null,
            };

            try {
              if (sourceKind === 'fund_nav') {
                const res = await callTool(
                  'get_fund_detail',
                  { code: code6, dataset: 'nav', start_date: startNav, end_date: today },
                  { scope: 'market', refresh },
                );
                if (res.ok && Array.isArray(res.rows) && res.rows.length) {
                  providerName = providerName || res.provider || 'eastmoney_fund';
                  const bars = normalizeNavRows(res.rows, sym);
                  const last = bars.at(-1);
                  const prev = bars.length >= 2 ? bars.at(-2) : null;
                  const first = bars[0];
                  const rawLast = res.rows.at(-1) || {};
                  const price = toNum(last?.close ?? rawLast.unit_nav);
                  const yclose = toNum(prev?.close);
                  const change = price !== null && yclose !== null ? Number((price - yclose).toFixed(4)) : null;
                  const changePct =
                    toNum(rawLast.daily_change_pct) ??
                    (price !== null && yclose !== null && yclose > 0 ? Number((((price - yclose) / yclose) * 100).toFixed(2)) : null);
                  const change60d =
                    price !== null && first?.close > 0 ? Number((((price - first.close) / first.close) * 100).toFixed(2)) : null;
                  const sparkPoints = bars.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
                  baseRow.price = price;
                  baseRow.yclose = yclose;
                  baseRow.change = change;
                  baseRow.change_pct = changePct;
                  baseRow.change_60d_pct = change60d;
                  baseRow.as_of = last?.date || rawLast.date || null;
                  if (bars.length >= 2) {
                    previewKlineCache.set(sym, bars.slice(-60));
                  }
                  if (sparkPoints.length >= 2) {
                    extendedSparklineCache.set(sym, { points: sparkPoints, ts: Date.now() });
                    extPatch[sym] = {
                      ...(state.watchlistExtended[sym] || {}),
                      sparkline: sparkPoints,
                      change_60d_pct: change60d,
                      yclose,
                      board: baseRow.board,
                    };
                  }
                  return baseRow;
                }
                failedCount += 1;
                return baseRow;
              }

              const toolName =
                sourceKind === 'bond'
                  ? 'get_bond_market_data'
                  : sourceKind === 'commodity'
                    ? 'get_commodity_spot'
                    : 'get_futures_kline';
              const res = await callTool(
                toolName,
                { asset: sym, start_date: daysAgoYmd(90), end_date: today },
                { scope: 'market', refresh },
              );
              if (res.ok && Array.isArray(res.rows) && res.rows.length) {
                providerName = providerName || res.provider || '';
                const bars = normalizeKlineRows(res.rows, sym);
                const last = bars.at(-1);
                const prev = bars.length >= 2 ? bars.at(-2) : null;
                const first = bars[0];
                if (last) {
                  const price = toNum(last.close);
                  const yclose = toNum(prev?.close);
                  const change = price !== null && yclose !== null ? Number((price - yclose).toFixed(4)) : null;
                  const changePct =
                    price !== null && yclose !== null && yclose > 0
                      ? Number((((price - yclose) / yclose) * 100).toFixed(2))
                      : null;
                  const change60d =
                    price !== null && first?.close > 0 ? Number((((price - first.close) / first.close) * 100).toFixed(2)) : null;
                  const sparkPoints = bars.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
                  baseRow.price = price;
                  baseRow.open = toNum(last.open);
                  baseRow.high = toNum(last.high);
                  baseRow.low = toNum(last.low);
                  baseRow.yclose = yclose;
                  baseRow.change = change;
                  baseRow.change_pct = changePct;
                  baseRow.volume = toNum(last.volume);
                  baseRow.amount = toNum(last.amount);
                  baseRow.change_60d_pct = change60d;
                  baseRow.as_of = last.date || null;
                  if (bars.length >= 2) previewKlineCache.set(sym, bars.slice(-60));
                  if (sparkPoints.length >= 2) {
                    extendedSparklineCache.set(sym, { points: sparkPoints, ts: Date.now() });
                    extPatch[sym] = {
                      ...(state.watchlistExtended[sym] || {}),
                      sparkline: sparkPoints,
                      change_60d_pct: change60d,
                      yclose,
                      board: baseRow.board,
                    };
                  }
                  return baseRow;
                }
              }
              failedCount += 1;
              return baseRow;
            } catch {
              failedCount += 1;
              return baseRow;
            }
          };

          // Run in bounded concurrency batches of 6 to stay fast without overwhelming DataHub
          const batchSize = 6;
          for (let i = 0; i < board.items.length; i += batchSize) {
            const chunk = board.items.slice(i, i + batchSize);
            const settled = await Promise.all(chunk.map(fetchOne));
            rows.push(...settled);
          }

          if (Object.keys(extPatch).length) {
            state.watchlistExtended = { ...state.watchlistExtended, ...extPatch };
            onChange();
          }
          const anyPriced = rows.some((r) => r.price !== null);
          const sourceHint =
            !anyPriced && failedCount > 0
              ? sourceKind === 'bond'
                ? '债券行情数据源待配置（需配置外部债券源）'
                : sourceKind === 'commodity'
                  ? '商品现货行情数据源待配置（可切换「商品 ETF 跟踪池」查看实盘净值）'
                  : sourceKind === 'futures'
                    ? '期货行情数据源待配置（需配置外部衍生品源）'
                    : '部分标的净值暂不可用'
              : '';
          const data = {
            rows,
            asOf: rows.find((r) => r.as_of)?.as_of || null,
            provider: providerName || null,
            notice: sourceHint,
            error: '',
          };
          if (rows.length && anyPriced) {
            boardMembersCache.set(id, { data, ts: Date.now() });
          }
          return data;
        }

        // 2. Eastmoney BK* boards (core index / industry / concept) fetch constituents + merge snapshot in parallel.
        const kind = board.kind === 'industry' ? 'industry' : 'concept';
        const boardId = String(board.board_id || id).trim();
        const [membersRes, snap] = await Promise.all([
          callTool('get_index_basicinfo', { kind, board_id: boardId }, { scope: 'market', refresh }),
          ensureMarketSnapshot({ refresh }),
        ]);

        const rawMembers = membersRes.ok && Array.isArray(membersRes.rows) ? membersRes.rows : [];
        const rows = [];
        const seen = new Set();
        const extPatch = {};
        for (const item of rawMembers) {
          const code = String(item?.code || '').trim();
          if (!code) continue;
          const mkt = item?.market === 1 ? 'SH' : item?.market === 0 ? 'SZ' : '';
          const sym = normalizeAssetSymbol(item?.asset || (mkt ? `${code}.${mkt}` : code));
          if (!sym || seen.has(sym)) continue;
          seen.add(sym);
          const hit = snap.get(sym);
          const merged = snapshotRowToBoardMember(hit, sym, item?.name || '');
          rows.push(merged);
          if (hit) {
            extPatch[sym] = {
              ...(state.watchlistExtended[sym] || {}),
              turnover_rate_pct: merged.turnover_rate_pct,
              volume_ratio: merged.volume_ratio,
              change_5m_pct: merged.change_5m_pct,
              change_60d_pct: merged.change_60d_pct,
              change_ytd_pct: merged.change_ytd_pct,
              float_market_cap: merged.float_market_cap,
              total_market_cap: merged.total_market_cap,
              pe_dynamic: merged.pe_dynamic,
              pb: merged.pb,
              limit_up_price: merged.limit_up_price,
              limit_down_price: merged.limit_down_price,
              board: merged.board,
              exchange: merged.exchange,
              listing_date: merged.listing_date,
              yclose: merged.yclose,
            };
          }
        }
        if (Object.keys(extPatch).length) {
          state.watchlistExtended = { ...state.watchlistExtended, ...extPatch };
        }
        const data = {
          rows,
          asOf: membersRes.asOf || null,
          provider: membersRes.provider || 'eastmoney',
          error: rows.length ? '' : '暂未获取到该板块成分股',
        };
        if (rows.length) {
          boardMembersCache.set(id, { data, ts: Date.now() });
        }
        return data;
      } catch (err) {
        safeLog('watchlist_board_members_failed', { board: id, status: err?.code || 'failed' });
        return cached?.data || { rows: [], asOf: null, error: err?.message || '成分股读取失败' };
      } finally {
        boardMembersInflight.delete(id);
      }
    })();

    boardMembersInflight.set(id, task);
    return task;
  }

  async function loadWatchlistQuotes(rawSymbols = [], { refresh = false } = {}) {
    const unique = [];
    const seen = new Set();
    for (const raw of Array.isArray(rawSymbols) ? rawSymbols : []) {
      const sym = normalizeAssetSymbol(raw);
      const type = detectAssetType(sym);
      if (sym && isSupportedAssetSymbol(sym, type) && !seen.has(sym)) {
        seen.add(sym);
        unique.push({ sym, type });
      }
      if (unique.length >= 30) break;
    }
    watchlistGen += 1;
    watchlistAbort?.abort();
    watchlistAbort = null;
    if (!unique.length) {
      state.watchlistLoading = false;
      return;
    }
    const ticket = watchlistGen;
    const controller = new AbortController();
    watchlistAbort = controller;
    const now = Date.now();
    const toFetch = unique.filter(({ sym }) => {
      if (refresh) return true;
      const cached = watchlistQuoteCache.get(sym);
      return !cached || now - cached.ts > 60000;
    });
    if (!toFetch.length) {
      state.watchlistLoading = false;
      onChange();
      return;
    }
    state.watchlistLoading = true;
    onChange();
    const indexMap = new Map();
    const hasIndex = toFetch.some((item) => item.type === 'index');
    try {
      if (hasIndex) {
        for (const indexSet of ['global-v1', 'core-v1']) {
          if (ticket !== watchlistGen || controller.signal.aborted) return;
          try {
            const res = await callTool('get_index_price_indicators', { index_set: indexSet }, { scope: 'market', refresh, signal: controller.signal });
            if (res.ok) {
              for (const r of res.rows) {
                for (const k of [r?.index_id, r?.asset, r?.code]) {
                  const key = String(k || '').trim().toUpperCase();
                  if (key && !indexMap.has(key)) indexMap.set(key, { row: r, provider: res.provider });
                }
              }
            }
          } catch {
            // Ignore index batch failure and fall back per item.
          }
        }
      }
      for (const { sym, type } of toFetch) {
        if (ticket !== watchlistGen || controller.signal.aborted) return;
        try {
          if (type === 'index') {
            const hit = indexMap.get(sym);
            if (hit?.row) {
              const r = hit.row;
              const row = {
                name: r.name || sym,
                close: r.price,
                price: r.price,
                yclose: r.previous_close ?? (toNum(r.price) !== null && toNum(r.change) !== null ? toNum(r.price) - toNum(r.change) : null),
                change: r.change,
                change_pct: r.change_pct,
                date: String(r.quote_trade_date || r.as_of || '').slice(0, 10),
                _provider: hit.provider,
              };
              watchlistQuoteCache.set(sym, { row, provider: hit.provider, ts: Date.now() });
              state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: row };
              onChange();
            }
            continue;
          }
          if (type === 'etf' || type === 'fund') {
            const code6 = sym.split('.')[0];
            const res = await callTool(
              'get_fund_detail',
              { code: code6, dataset: 'nav', start_date: daysAgoYmd(20), end_date: daysAgoYmd(0) },
              { scope: 'market', refresh, signal: controller.signal },
            );
            if (ticket !== watchlistGen || controller.signal.aborted) return;
            const bars = res.ok ? normalizeNavRows(res.rows, sym) : [];
            const last = bars.at(-1);
            const prev = bars.length > 1 ? bars.at(-2) : null;
            if (last) {
              const row = {
                name: lookupCatalogAsset(sym)?.name || sym,
                close: last.close,
                price: last.close,
                yclose: prev?.close ?? null,
                change: prev ? last.close - prev.close : null,
                change_pct: last.daily_change_pct ?? (prev && prev.close ? ((last.close - prev.close) / prev.close) * 100 : null),
                date: last.date,
                _provider: res.provider,
              };
              watchlistQuoteCache.set(sym, { row, provider: res.provider, ts: Date.now() });
              state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: row };
              onChange();
            }
            continue;
          }
          if (type !== 'stock') continue;
          const res = await callTool(
            'get_stock_quote',
            { assets: [sym] },
            { scope: 'market', refresh, signal: controller.signal },
          );
          if (ticket !== watchlistGen || controller.signal.aborted) return;
          if (res.ok && res.rows.length) {
            const row = res.rows[0];
            watchlistQuoteCache.set(sym, { row, provider: res.provider, ts: Date.now() });
            state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: { ...row, _provider: res.provider } };
            onChange();
          }
        } catch (err) {
          if (ticket !== watchlistGen || controller.signal.aborted) return;
          safeLog('asset_watchlist_quote_failed', { symbol: sym, status: err?.code || 'failed' });
        }
      }
    } finally {
      if (ticket === watchlistGen) {
        state.watchlistLoading = false;
        if (watchlistAbort === controller) watchlistAbort = null;
        onChange();
      }
    }
  }

  async function loadWatchlistExtendedMetrics(
    rawSymbols = [],
    {
      needMarketSnapshot = false,
      needSparkline = false,
      needProfile = false,
      needMargin = false,
      refresh = false,
    } = {},
  ) {
    const symbols = [];
    const stocks = [];
    const seen = new Set();
    for (const raw of rawSymbols || []) {
      const sym = normalizeAssetSymbol(raw);
      if (!sym || seen.has(sym)) continue;
      const type = detectAssetType(sym);
      seen.add(sym);
      symbols.push({ sym, type });
      if (type === 'stock') stocks.push(sym);
    }
    if (!symbols.length) return state.watchlistExtended;

    const mergeExt = (sym, patch) => {
      const prev = state.watchlistExtended[sym] || {};
      state.watchlistExtended = {
        ...state.watchlistExtended,
        [sym]: { ...prev, ...patch },
      };
    };

    const now = Date.now();
    let changed = false;

    // 1. Single cached full-market snapshot brings turnover, volume ratio, 60d/YTD, mcap, PE/PB, limit prices, board.
    if (needMarketSnapshot) {
      try {
        await ensureMarketSnapshot({ refresh });
        for (const sym of stocks) {
          const hit = marketSnapshotMap.get(sym);
          if (!hit) continue;
          mergeExt(sym, {
            turnover_rate_pct: toNum(hit.turnover_rate_pct),
            volume_ratio: toNum(hit.volume_ratio),
            change_5m_pct: toNum(hit.change_5m_pct),
            change_60d_pct: toNum(hit.change_60d_pct),
            change_ytd_pct: toNum(hit.change_ytd_pct),
            float_market_cap: toNum(hit.float_market_cap),
            total_market_cap: toNum(hit.total_market_cap),
            pe_dynamic: toNum(hit.pe_dynamic ?? hit.pe_ttm),
            pb: toNum(hit.pb ?? hit.pb_mrq),
            limit_up_price: toNum(hit.limit_up_price),
            limit_down_price: toNum(hit.limit_down_price),
            board: hit.board || null,
            exchange: hit.exchange || null,
            listing_date: hit.listing_date || null,
            yclose: toNum(hit.yclose ?? hit.prev_close),
          });
          changed = true;
        }
        if (changed) onChange();
      } catch {
        safeLog('watchlist_extended_snapshot_failed');
      }
    }

    // 2. Lazy per-symbol sparklines (recent 20 closes; reuses previewKlineCache, supports stock/etf/fund/index).
    if (needSparkline) {
      for (const { sym, type } of symbols) {
        const cached = extendedSparklineCache.get(sym);
        if (!refresh && cached && Date.now() - cached.ts < 300000) {
          if (!state.watchlistExtended[sym]?.sparkline?.length) {
            mergeExt(sym, { sparkline: cached.points });
            changed = true;
          }
          continue;
        }
        const previewBars = previewKlineCache.get(sym) || cache.get(`${type}:${sym}`)?.klineRows;
        if (!refresh && Array.isArray(previewBars) && previewBars.length >= 2) {
          const pts = previewBars.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
          if (pts.length >= 2) {
            extendedSparklineCache.set(sym, { points: pts, ts: Date.now() });
            mergeExt(sym, { sparkline: pts });
            changed = true;
            continue;
          }
        }
        const key = `spark:${sym}`;
        if (extendedInflight.has(key)) continue;
        extendedInflight.add(key);
        void (async () => {
          try {
            let bars = [];
            if (type === 'index') {
              const res = await callTool(
                'get_index_kline',
                { index: sym, start_date: daysAgoYmd(60), end_date: daysAgoYmd(0) },
                { scope: 'market', refresh: false },
              );
              bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
            } else if (type === 'etf' || type === 'fund') {
              const res = await callTool(
                'get_fund_detail',
                { code: sym.split('.')[0], dataset: 'nav', start_date: daysAgoYmd(60), end_date: daysAgoYmd(0) },
                { scope: 'market', refresh: false },
              );
              bars = res.ok ? normalizeNavRows(res.rows, sym) : [];
            } else if (type === 'stock') {
              const args = {
                asset: sym,
                view: 'history',
                start_date: daysAgoYmd(60),
                end_date: daysAgoYmd(1),
                frequency: 'daily',
                adjustment: DEFAULT_KLINE_ADJUSTMENT,
              };
              try {
                const res = await callTool('get_stock_kline', args, { scope: 'market', refresh: false });
                bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
              } catch {
                bars = [];
              }
              if (!bars.length) {
                try {
                  const res = await callTool('get_stock_kline', { asset: sym, view: 'tencent_qfq_recent' }, { scope: 'market', refresh: false });
                  bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
                } catch {
                  bars = [];
                }
              }
              if (!bars.length) {
                const res = await callTool('get_stock_kline', { asset: sym, view: 'sina_recent' }, { scope: 'market', refresh: false });
                bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
              }
            }
            const points = bars.map((r) => toNum(r?.close)).filter((v) => v !== null).slice(-20);
            if (points.length >= 2) {
              extendedSparklineCache.set(sym, { points, ts: Date.now() });
              if (!previewKlineCache.has(sym) && bars.length) {
                previewKlineCache.set(sym, bars.slice(-60));
              }
              mergeExt(sym, { sparkline: points });
              onChange();
            }
          } catch {
            safeLog('watchlist_sparkline_failed', { symbol: sym });
          } finally {
            extendedInflight.delete(key);
          }
        })();
      }
      if (changed) onChange();
    }

    // 3. Lazy per-symbol company profile industry (cached 15 min).
    if (needProfile) {
      for (const sym of stocks) {
        const cached = extendedProfileCache.get(sym);
        if (!refresh && cached && Date.now() - cached.ts < 900000) {
          mergeExt(sym, { industry: cached.industry });
          continue;
        }
        const key = `prof:${sym}`;
        if (extendedInflight.has(key)) continue;
        extendedInflight.add(key);
        void callTool('get_stock_company_profile', { asset: sym, dataset: 'profile' }, { scope: 'market', refresh: false })
          .then((res) => {
            const row = res.ok && Array.isArray(res.rows) ? res.rows[0] : null;
            const industry = String(
              row?.EM2016 || row?.INDUSTRY || row?.industry || row?.sw_industry || row?.sector || '',
            ).trim();
            if (industry) {
              extendedProfileCache.set(sym, { industry, ts: Date.now() });
              mergeExt(sym, { industry });
              onChange();
            }
          })
          .catch(() => {
            safeLog('watchlist_profile_failed', { symbol: sym });
          })
          .finally(() => {
            extendedInflight.delete(key);
          });
      }
    }

    // 4. Lazy per-symbol margin balance (融资余额 / 融券余额, cached 5 min).
    if (needMargin) {
      for (const sym of stocks) {
        const cached = extendedMarginCache.get(sym);
        if (!refresh && cached && Date.now() - cached.ts < 300000) {
          mergeExt(sym, cached.data);
          continue;
        }
        const key = `margin:${sym}`;
        if (extendedInflight.has(key)) continue;
        extendedInflight.add(key);
        void callTool(
          'get_stock_margin_trading',
          { asset: sym, start_date: daysAgoYmd(20), end_date: daysAgoYmd(0) },
          { scope: 'market', refresh: false },
        )
          .then((res) => {
            const rows = res.ok && Array.isArray(res.rows) ? res.rows : [];
            const latest = rows.at(-1);
            if (!latest) return;
            const data = {
              margin_buy_balance: toNum(latest.rzye ?? latest.margin_buy_balance ?? latest.fin_balance),
              margin_sell_balance: toNum(latest.rqye ?? latest.margin_sell_balance ?? latest.sec_balance),
            };
            extendedMarginCache.set(sym, { data, ts: Date.now() });
            mergeExt(sym, data);
            onChange();
          })
          .catch(() => {
            safeLog('watchlist_margin_failed', { symbol: sym });
          })
          .finally(() => {
            extendedInflight.delete(key);
          });
      }
    }

    return state.watchlistExtended;
  }

  async function loadWatchlistPreviewIntel(rawSymbol, tab = 'news', { refresh = false } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol);
    const type = detectAssetType(sym);
    if (!sym || type !== 'stock') return null;

    const mode = ['news', 'announcements', 'fundFlow'].includes(tab) ? tab : 'news';
    const cacheKey = `${sym}:${mode}`;
    const existing = state.watchlistPreviewIntel[sym] || {};
    const updateIntel = (patch) => {
      state.watchlistPreviewIntel = {
        ...state.watchlistPreviewIntel,
        [sym]: { ...(state.watchlistPreviewIntel[sym] || {}), ...patch },
      };
      onChange();
    };

    const cached = previewIntelCache.get(cacheKey);
    if (!refresh && cached && Date.now() - cached.ts < 180000) {
      if (!existing[`${mode}Loaded`]) {
        updateIntel({ [mode]: cached.rows, [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
      }
      return cached.rows;
    }

    // Reuse already-loaded stock detail snapshot if available (zero network request).
    const stockEntry = cache.get(`stock:${sym}`);
    if (!refresh && stockEntry) {
      const reused =
        mode === 'news'
          ? stockEntry.news
          : mode === 'announcements'
            ? stockEntry.announcements
            : stockEntry.fundFlow;
      if (Array.isArray(reused) && reused.length) {
        previewIntelCache.set(cacheKey, { rows: reused, ts: Date.now() });
        updateIntel({ [mode]: reused, [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
        return reused;
      }
    }

    const inflightKey = `previewIntel:${cacheKey}`;
    if (extendedInflight.has(inflightKey)) return null;
    extendedInflight.add(inflightKey);
    updateIntel({ [`${mode}Loading`]: true });

    try {
      let rows = [];
      if (mode === 'news') {
        const res = await callTool('get_stock_news', { asset: sym, limit: 8 }, { scope: 'intel', refresh });
        if (res.ok && Array.isArray(res.rows)) rows = res.rows;
      } else if (mode === 'announcements') {
        try {
          const disc = await callTool(
            'get_stock_disclosure',
            { asset: sym, dataset: 'list', page: 1 },
            { scope: 'intel', refresh },
          );
          if (disc.ok && Array.isArray(disc.rows) && disc.rows.length) {
            rows = normalizeDisclosureRows(disc.rows, sym);
          }
        } catch {
          rows = [];
        }
        if (!rows.length) {
          const fallback = await callTool(
            'get_company_announcements',
            { asset: sym, start_date: daysAgoYmd(30), end_date: daysAgoYmd(0), limit: 8 },
            { scope: 'intel', refresh },
          );
          if (fallback.ok && Array.isArray(fallback.rows)) rows = fallback.rows;
        }
      } else if (mode === 'fundFlow') {
        const res = await callTool(
          'get_stock_fund_flow',
          { asset: sym, start_date: daysAgoYmd(25), end_date: daysAgoYmd(0) },
          { scope: 'market', refresh },
        );
        if (res.ok && Array.isArray(res.rows)) rows = res.rows;
      }
      previewIntelCache.set(cacheKey, { rows, ts: Date.now() });
      updateIntel({ [mode]: rows, [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
      return rows;
    } catch {
      safeLog('watchlist_preview_intel_failed', { symbol: sym, mode });
      updateIntel({ [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
      return [];
    } finally {
      extendedInflight.delete(inflightKey);
    }
  }

  async function loadPreviewKline(rawSymbol, explicitType = '') {
    const sym = normalizeAssetSymbol(rawSymbol);
    const type = detectAssetType(sym, explicitType);
    if (!sym || !isSupportedAssetSymbol(sym, type)) return;
    if (previewInflightSym === sym && previewInflightPromise) {
      return previewInflightPromise;
    }
    const cachedPreview = previewKlineCache.get(sym);
    if (cachedPreview?.length) {
      if (state.previewSymbol !== sym || state.previewBars !== cachedPreview) {
        state.previewSymbol = sym;
        state.previewBars = cachedPreview;
        onChange();
      }
      return;
    }
    const cachedEntry = cache.get(`${type}:${sym}`);
    if (cachedEntry?.klineRows?.length) {
      const recent = cachedEntry.klineRows.slice(-60);
      previewKlineCache.set(sym, recent);
      if (state.previewSymbol !== sym || state.previewBars !== recent) {
        state.previewSymbol = sym;
        state.previewBars = recent;
        onChange();
      }
      return;
    }
    const lastAttempt = previewAttemptTs.get(sym) || 0;
    if (state.previewSymbol === sym && Date.now() - lastAttempt < 15000) {
      return;
    }
    const prevSym = state.previewSymbol;
    const hadBars = state.previewBars.length > 0;
    const ticket = ++previewGen;
    previewInflightSym = sym;
    previewAttemptTs.set(sym, Date.now());
    state.previewSymbol = sym;
    state.previewBars = [];
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const startPreview = daysAgoYmd(400);
    const task = (async () => {
      try {
        let res = { ok: false, rows: [] };
        let bars = [];
        if (type === 'index') {
          res = await callTool('get_index_kline', { index: sym, start_date: startPreview, end_date: today }, { scope: 'market', refresh: false });
          bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
        } else if (type === 'etf' || type === 'fund') {
          res = await callTool('get_fund_detail', { code: sym.split('.')[0], dataset: 'nav', start_date: startPreview, end_date: today }, { scope: 'market', refresh: false });
          bars = res.ok ? normalizeNavRows(res.rows, sym) : [];
        } else if (type === 'stock') {
          const previewArgs = {
            asset: sym,
            view: 'history',
            start_date: startPreview,
            end_date: yesterday,
            frequency: 'daily',
            adjustment: DEFAULT_KLINE_ADJUSTMENT,
          };
          try {
            res = await callTool('get_stock_kline', previewArgs, { scope: 'market', refresh: false });
            bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
          } catch {
            bars = [];
          }
          if (!bars.length) {
            try {
              res = await callTool('get_stock_kline', previewArgs, { scope: 'market', refresh: true });
              bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
            } catch {
              bars = [];
            }
          }
          if (!bars.length) {
            try {
              res = await callTool('get_stock_kline', { asset: sym, view: 'tencent_qfq_recent' }, { scope: 'market', refresh: false });
              bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
            } catch {
              bars = [];
            }
          }
          if (!bars.length) {
            res = await callTool('get_stock_kline', { asset: sym, view: 'sina_recent' }, { scope: 'market', refresh: false });
            bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
          }
        }
        if (bars.length) {
          const recent = bars.slice(-60);
          previewKlineCache.set(sym, recent);
          const sparkPoints = recent.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
          if (sparkPoints.length >= 2) {
            extendedSparklineCache.set(sym, { points: sparkPoints, ts: Date.now() });
            state.watchlistExtended = {
              ...state.watchlistExtended,
              [sym]: { ...(state.watchlistExtended[sym] || {}), sparkline: sparkPoints },
            };
          }
          if (ticket === previewGen && state.previewSymbol === sym) {
            state.previewBars = recent;
            onChange();
          }
        }
      } catch (err) {
        safeLog('asset_preview_kline_failed', { symbol: sym, status: err?.code || 'failed' });
      } finally {
        if (previewInflightSym === sym && previewInflightPromise === task) {
          previewInflightSym = '';
          previewInflightPromise = null;
        }
      }
    })();
    previewInflightPromise = task;
    if (prevSym !== sym || hadBars) {
      onChange();
    }
    return task;
  }

  async function loadOlderKline(rawSymbol, { assetType = state.assetType || 'stock' } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol || state.symbol);
    if (!sym) return false;
    const resolvedType = detectAssetType(sym, assetType);
    const entry = cache.get(`${resolvedType}:${sym}`);
    if (!entry || !entry.klineRows.length) return false;
    if (entry.klineMeta?.olderLoading || entry.klineMeta?.fullHistory) return false;
    const anchor = entry.klineMeta?.loadedStartDate || entry.klineRows[0]?.date || daysAgoYmd(HISTORY_CHUNK_DAYS);
    if (anchor <= EARLIEST_MARKET_DATE) {
      entry.klineMeta = { ...(entry.klineMeta || {}), fullHistory: true, olderLoading: false };
      if (state.symbol === sym) syncSnapshot(entry);
      return false;
    }
    const chunkEnd = shiftYmd(anchor, -1);
    const rawStart = shiftYmd(chunkEnd, -HISTORY_CHUNK_DAYS);
    const chunkStart = rawStart < EARLIEST_MARKET_DATE ? EARLIEST_MARKET_DATE : rawStart;
    if (chunkStart > chunkEnd) {
      entry.klineMeta = { ...(entry.klineMeta || {}), fullHistory: true, olderLoading: false };
      if (state.symbol === sym) syncSnapshot(entry);
      return false;
    }
    const ticket = generation;
    const signal = abortController?.signal;
    const adj = resolvedType === 'stock' && VALID_ADJUSTMENTS.has(entry.klineAdjustment) ? entry.klineAdjustment : 'none';
    entry.klineMeta = { ...(entry.klineMeta || {}), olderLoading: true };
    if (state.symbol === sym) syncSnapshot(entry);
    try {
      let res = { ok: false, rows: [] };
      let incoming = [];
      if (resolvedType === 'index') {
        res = await callTool('get_index_kline', { index: sym, start_date: chunkStart, end_date: chunkEnd }, { scope: 'market', refresh: false, signal });
        if ((!res.ok || !res.rows.length) && ticket === generation && !signal?.aborted) {
          res = await callTool('get_index_kline', { index: sym, start_date: chunkStart, end_date: chunkEnd }, { scope: 'market', refresh: true, signal });
        }
        incoming = res.ok ? normalizeKlineRows(res.rows, sym) : [];
      } else if (resolvedType === 'etf' || resolvedType === 'fund') {
        const code6 = sym.split('.')[0];
        res = await callTool('get_fund_detail', { code: code6, dataset: 'nav', start_date: chunkStart, end_date: chunkEnd }, { scope: 'market', refresh: false, signal });
        incoming = res.ok ? normalizeNavRows(res.rows, sym) : [];
      } else {
        const olderArgs = {
          asset: sym,
          view: 'history',
          start_date: chunkStart,
          end_date: chunkEnd,
          frequency: 'daily',
          adjustment: adj,
        };
        try {
          res = await callTool('get_stock_kline', olderArgs, { scope: 'market', refresh: false, signal });
        } catch {
          res = { ok: false, rows: [] };
        }
        if ((!res.ok || !res.rows.length) && ticket === generation && !signal?.aborted) {
          res = await callTool('get_stock_kline', olderArgs, { scope: 'market', refresh: true, signal });
        }
        incoming = res.ok ? normalizeKlineRows(res.rows, sym) : [];
      }
      if (ticket !== generation || signal?.aborted) {
        entry.klineMeta = { ...(entry.klineMeta || {}), olderLoading: false };
        return false;
      }
      const previousCount = entry.klineRows.length;
      const merged = incoming.length ? mergeKlineBars(entry.klineRows, incoming) : entry.klineRows;
      const added = merged.length - previousCount;
      const reachedEnd = (res.ok && added === 0) || chunkStart <= EARLIEST_MARKET_DATE;
      const nextMeta = {
        ...(entry.klineMeta || {}),
        ...(res.provider ? { provider: res.provider } : {}),
        rowCount: merged.length,
        adjustment: adj,
        loadedStartDate: res.ok ? chunkStart : anchor,
        fullHistory: reachedEnd,
        olderLoading: false,
      };
      entry.klineRows = merged;
      entry.klineMeta = nextMeta;
      entry.klineByAdjustment = { ...(entry.klineByAdjustment || {}), [adj]: { rows: merged, meta: nextMeta, degraded: entry.klineDegraded } };
      if (state.symbol === sym) syncSnapshot(entry);
      return res.ok;
    } catch (err) {
      entry.klineMeta = { ...(entry.klineMeta || {}), olderLoading: false };
      safeLog('asset_datahub_older_kline_failed', { symbol: sym, status: err?.code || 'failed' });
      if (state.symbol === sym) syncSnapshot(entry);
      return false;
    }
  }

  async function switchKlineAdjustment(rawSymbol, nextAdjustment, { assetType = state.assetType || 'stock' } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol || state.symbol);
    const adj = VALID_ADJUSTMENTS.has(nextAdjustment) ? nextAdjustment : null;
    if (!sym || !adj) return false;
    const entry = cache.get(`${assetType}:${sym}`);
    if (!entry) return false;
    if (entry.klineAdjustment === adj && entry.klineRows.length) return true;
    const cached = entry.klineByAdjustment?.[adj];
    if (cached?.rows?.length) {
      entry.klineRows = cached.rows;
      entry.klineMeta = cached.meta;
      entry.klineDegraded = Boolean(cached.degraded);
      entry.klineAdjustment = adj;
      if (state.symbol === sym) syncSnapshot(entry);
      return true;
    }
    const ticket = generation;
    const signal = abortController?.signal;
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const startHistory = daysAgoYmd(HISTORY_CHUNK_DAYS);
    try {
      const historyArgs = {
        asset: sym,
        view: 'history',
        start_date: startHistory,
        end_date: yesterday,
        frequency: 'daily',
        adjustment: adj,
      };
      let res = { ok: false, rows: [] };
      let bars = [];
      try {
        res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh: false, signal });
        bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
      } catch (firstErr) {
        if (signal?.aborted) throw firstErr;
        bars = [];
      }
      if (!bars.length && ticket === generation && !signal?.aborted) {
        res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh: true, signal });
        bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
      }
      if (ticket !== generation || signal?.aborted || !bars.length) return false;
      const meta = {
        provider: res.provider,
        asOf: res.asOf || bars.at(-1)?.date || today,
        status: res.status,
        rowCount: bars.length,
        degraded: false,
        adjustment: adj,
        loadedStartDate: startHistory,
        fullHistory: false,
        olderLoading: false,
      };
      entry.klineRows = bars;
      entry.klineDegraded = false;
      entry.klineAdjustment = adj;
      entry.klineMeta = meta;
      entry.klineByAdjustment = { ...(entry.klineByAdjustment || {}), [adj]: { rows: bars, meta, degraded: false } };
      delete entry.errors.kline;
      if (state.symbol === sym) syncSnapshot(entry);
      return true;
    } catch (err) {
      safeLog('asset_datahub_switch_adjustment_failed', { symbol: sym, adjustment: adj, status: err?.code || 'failed' });
      return false;
    }
  }

  const SUPPORTED_TOPICS = new Set([
    'overview',
    'financials',
    'capital',
    'holders',
    'news',
    'announcements',
    'materials',
    'research',
    'holdings',
    'distributions',
  ]);

  /** Load an additional DataHub topic for the active (or specified) symbol without aborting sibling loads. */
  async function loadTopicByName(topic, { symbol = '', assetType = '', refresh = false } = {}) {
    const topicName = String(topic || '').trim();
    if (!SUPPORTED_TOPICS.has(topicName)) return state.data;
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = detectAssetType(sym, assetType || state.assetType || 'stock');
    if (!sym || !isSupportedAssetSymbol(sym, type)) return state.data;

    const entry = getOrCreateCache(sym, type);
    if (!refresh && entry.loadedTopics[topicName]) {
      return state.data;
    }

    const inflightKey = `${type}:${sym}:${topicName}`;
    if (!refresh && topicInflight.has(inflightKey)) {
      return topicInflight.get(inflightKey);
    }

    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;

    const promise = (async () => {
      try {
        await loadTopic(entry, topicName, { refresh, signal, ticket });
      } finally {
        if (topicInflight.get(inflightKey) === promise) {
          topicInflight.delete(inflightKey);
        }
      }
      return state.data;
    })();

    topicInflight.set(inflightKey, promise);
    return promise;
  }

  async function loadMoreAnnouncements({ symbol = '', assetType = '' } = {}) {
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = String(assetType || state.assetType || 'stock');
    if (!sym || !isCnEquitySymbol(sym)) return false;
    const entry = getOrCreateCache(sym, type);
    if (entry.announcementsLoadingMore || !entry.announcementsHasMore) return false;
    const nextPage = Math.max(2, (entry.announcementsPage || 1) + 1);
    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;
    entry.announcementsLoadingMore = true;
    syncSnapshot(entry);
    try {
      const disc = await callTool(
        'get_stock_disclosure',
        { asset: sym, dataset: 'list', page: nextPage },
        { scope: 'intel', refresh: false, signal },
      );
      if (ticket !== generation || signal?.aborted) return false;
      if (disc.ok && disc.rows.length) {
        const normalized = normalizeDisclosureRows(disc.rows, sym);
        const before = entry.announcements.length;
        entry.announcements = mergeUniqueAnnouncements(entry.announcements, normalized);
        entry.announcementsPage = nextPage;
        entry.announcementsHasMore = disc.rows.length >= 15 && entry.announcements.length > before;
        delete entry.errors.announcements;
        return true;
      }
      entry.announcementsHasMore = false;
      return false;
    } catch (err) {
      safeLog('asset_datahub_tool_failed', { tool: 'get_stock_disclosure', status: err?.code || 'failed' });
      return false;
    } finally {
      entry.announcementsLoadingMore = false;
      if (ticket === generation) syncSnapshot(entry);
    }
  }

  async function loadMoreMargin({ symbol = '', assetType = '' } = {}) {
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = String(assetType || state.assetType || 'stock');
    if (!sym || !isCnEquitySymbol(sym)) return false;
    const entry = getOrCreateCache(sym, type);
    if (entry.marginLoadingMore) return false;
    const loadedDays = Math.max(58, entry.marginDaysLoaded || 58);
    if (loadedDays >= 365) return false;
    const nextStart = daysAgoYmd(loadedDays + 58);
    const nextEnd = daysAgoYmd(loadedDays + 1);
    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;
    entry.marginLoadingMore = true;
    syncSnapshot(entry);
    try {
      const res = await callTool(
        'get_stock_margin_trading',
        { asset: sym, start_date: nextStart, end_date: nextEnd },
        { scope: 'market', refresh: false, signal },
      );
      if (ticket !== generation || signal?.aborted) return false;
      entry.marginDaysLoaded = loadedDays + 58;
      if (res.ok && res.rows.length) {
        entry.margin = mergeUniqueMarginRows(entry.margin, res.rows);
        delete entry.errors.margin;
        return true;
      }
      return false;
    } catch (err) {
      safeLog('asset_datahub_tool_failed', { tool: 'get_stock_margin_trading', status: err?.code || 'failed' });
      return false;
    } finally {
      entry.marginLoadingMore = false;
      if (ticket === generation) syncSnapshot(entry);
    }
  }

  async function loadMoreResearch({ symbol = '', assetType = '' } = {}) {
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = String(assetType || state.assetType || 'stock');
    if (!sym || !isCnEquitySymbol(sym)) return false;
    const entry = getOrCreateCache(sym, type);
    if (entry.researchLoadingMore) return false;
    const loadedDays = Math.max(30, entry.researchDaysLoaded || 30);
    if (loadedDays >= 360) return false;
    const nextStart = daysAgoYmd(loadedDays + 29);
    const nextEnd = daysAgoYmd(loadedDays);
    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;
    entry.researchLoadingMore = true;
    syncSnapshot(entry);
    try {
      const res = await callTool(
        'search_research_reports',
        { asset: sym, start_date: nextStart, end_date: nextEnd, limit: 30 },
        { scope: 'intel', refresh: false, signal },
      );
      if (ticket !== generation || signal?.aborted) return false;
      entry.researchDaysLoaded = loadedDays + 30;
      if (res.ok && res.rows.length) {
        entry.research = mergeUniqueResearch(entry.research, res.rows);
        entry.researchMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
        delete entry.errors.research;
        return true;
      }
      return false;
    } catch (err) {
      safeLog('asset_datahub_tool_failed', { tool: 'search_research_reports', status: err?.code || 'failed' });
      return false;
    } finally {
      entry.researchLoadingMore = false;
      if (ticket === generation) syncSnapshot(entry);
    }
  }

  return {
    state,
    activate,
    loadTopic: loadTopicByName,
    loadMoreAnnouncements,
    loadMoreMargin,
    loadMoreResearch,
    loadWatchlistQuotes,
    loadWatchlistExtendedMetrics,
    loadWatchlistPreviewIntel,
    loadPredefinedBoardCatalog,
    loadPredefinedBoardMembers,
    getMarketSegmentStats,
    loadPreviewKline,
    loadOlderKline,
    switchKlineAdjustment,
    cancel,
    clearActive() {
      generation += 1;
      abortController?.abort();
      abortController = null;
      topicInflight.clear();
      state.loading = false;
      state.topicLoading = false;
      state.symbol = '';
      state.assetType = 'stock';
      state.activeTopic = 'overview';
      state.error = null;
      state.topicError = null;
      state.data = createEmptySnapshot('', 'stock');
    },
    clearCache() {
      cache.clear();
      topicInflight.clear();
      watchlistQuoteCache.clear();
      previewKlineCache.clear();
      previewAttemptTs.clear();
      previewGen += 1;
      previewInflightSym = '';
      previewInflightPromise = null;
      state.watchlistQuotes = {};
      state.watchlistExtended = {};
      state.watchlistPreviewIntel = {};
      marketSnapshotMap.clear();
      marketSnapshotTs = 0;
      boardCatalogCache.clear();
      boardCatalogInflight.clear();
      boardMembersCache.clear();
      boardMembersInflight.clear();
      extendedSparklineCache.clear();
      extendedProfileCache.clear();
      extendedMarginCache.clear();
      previewIntelCache.clear();
      state.previewSymbol = '';
      state.previewBars = [];
    },
  };
}
