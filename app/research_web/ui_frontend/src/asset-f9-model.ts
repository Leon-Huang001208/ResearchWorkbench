/**
 * Pure view-model, 7-dimension resonance computation, formatting, and ECharts
 * option builders for the native React Asset F9 Deep Data View.
 */

import { sanitizeHref } from './workspace-utils';

export type F9Mode = 'f5' | 'f9';

export type F9TabId =
  | 'overview'
  | 'financials'
  | 'capital'
  | 'holders'
  | 'news'
  | 'announcements'
  | 'holdings'
  | 'distributions'
  | 'materials'
  | 'research'
  | 'pit';

export type F9FeedTab = 'news' | 'announcements';

export type F9FinPeriodId = 'all' | 'fy' | 'q3' | 'h1' | 'q1';

export type F9Tone = 'up' | 'down' | 'flat' | 'mid' | 'muted';

export interface F9TabDef {
  id: F9TabId;
  label: string;
}

export interface F9ResonanceDimDef {
  index: string;
  id:
    | 'fundamental'
    | 'prosperity'
    | 'capital'
    | 'policy'
    | 'sentiment'
    | 'technical'
    | 'macro_risk';
  title: string;
  tag: string;
  factors: string;
}

export interface F9ResonanceDim extends F9ResonanceDimDef {
  score: number | null;
  pitScore: number | null;
  source: 'live' | 'pit' | 'live+pit' | 'pending';
  tone: F9Tone;
  status: string;
  evidence: string;
}

export interface F9WikiEraSlot {
  status?: string;
  slot?: string;
  era_id?: string | null;
  era_label?: string | null;
  summary?: string | null;
  note?: string | null;
}

export interface F9ResonanceSummary {
  dims: F9ResonanceDim[];
  composite: number | null;
  scoredCount: number;
  totalCount: number;
  tone: F9Tone;
  label: string;
  pitBackfilledCount: number;
  pitAsOfDate: string | null;
  wikiEraSlot: F9WikiEraSlot | null;
  specialistCommittee: Record<string, unknown> | null;
}

export interface F9KeyStat {
  label: string;
  value: string;
  tone: F9Tone;
}

export interface F9MiniBar {
  label: string;
  revPct: number;
  npPct: number;
  revText: string;
  npText: string;
}

export interface F9ProfileRow {
  label: string;
  value: string;
}

export interface F9FeedItem {
  id: string;
  date: string;
  title: string;
  source: string;
  href: string;
}

export interface F9HoldingPreview {
  code: string;
  name: string;
  weight: string;
  href: string;
}

export interface F9AiPrompt {
  id: string;
  title: string;
  desc: string;
  prompt: string;
}

export interface F9OperationHighlight {
  category: string;
  keyword: string;
  isPoint: boolean;
  snippet: string;
}

export interface F9ViewModel {
  symbol: string;
  assetType: string;
  assetTypeBadge: string;
  name: string;
  price: string;
  change: string;
  changePct: string;
  tone: 'up' | 'down' | 'flat';
  marketStamp: string;
  quoteDate: string;
  quoteStatus: string;
  retired: boolean;
  intro: string;
  operationsHighlights: F9OperationHighlight[];
  latestFinPeriod: string;
  latestHoldingPeriod: string;
  fundTopHoldings: F9HoldingPreview[];
  keyStats: F9KeyStat[];
  miniBars: F9MiniBar[];
  profileRows: F9ProfileRow[];
  recentNews: F9FeedItem[];
  recentAnnouncements: F9FeedItem[];
  badges: Partial<Record<F9TabId, number | null>>;
  aiPrompts: F9AiPrompt[];
}

export interface F9PitPattern {
  trade_date?: string;
  pattern_id?: string;
  name?: string;
  direction?: string;
  sample_count?: number;
  hist_60d_win_pct?: number | null;
  barrier_success_pct?: number | null;
  barrier_fail_pct?: number | null;
}

export interface F9PitWave {
  t_start?: string;
  t_end?: string;
  trading_days?: number;
  ret_total_pct?: number | null;
  ret_alpha_pct?: number | null;
  capital_type?: string;
  drivers?: string[];
}

export interface F9PitValuationRow {
  trade_date?: string;
  close?: number | null;
  pe_ttm?: number | null;
  pb_mrq?: number | null;
  ps_ttm?: number | null;
}

export interface F9PitHolderRow {
  stat_date?: string;
  available_at?: string;
  holder_count?: number | null;
  holder_chg_pct?: number | null;
}

export interface F9PitInsights {
  available?: boolean;
  found?: boolean;
  symbol?: string;
  as_of_date?: string;
  headline_status?: string;
  headline_tone?: string;
  market_context?: {
    regime?: string;
    fan_rotation_speed?: number | null;
  };
  three_horizon_verdict?: {
    short_term_1_15d?: string;
    medium_term_1_6m?: string;
    long_term_6m_2y?: string;
  };
  action_and_risk_plan?: {
    suggested_action?: string;
    position_cap?: string;
  };
  key_pit_metrics?: {
    chip_profit_pct?: number | null;
    chip_overhead_pressure_pct?: number | null;
    chip_conc90_pct?: number | null;
    recent_30d_lhb_hits?: number | null;
    latest_pit_yoy_ni_pct?: number | null;
    latest_pit_roe_pct?: number | null;
    pe_ttm?: number | null;
    pb_mrq?: number | null;
    ma20?: number | null;
    ma60?: number | null;
  };
  recent_patterns?: F9PitPattern[];
  waves?: {
    total_waves?: number;
    trend_waves?: F9PitWave[];
    short_impulse_waves?: F9PitWave[];
  };
  valuation_history?: F9PitValuationRow[];
  holder_history?: F9PitHolderRow[];
  disclaimer?: string;
  seven_dim_resonance?: {
    dimensions?: Record<string, { score?: number | null; evidence?: string }>;
  };
  wiki_era_slot?: F9WikiEraSlot | null;
  specialist_committee?: Record<string, unknown> | null;
}

export interface F9DataHubSnapshot {
  symbol?: string;
  assetType?: string;
  quote?: Record<string, any> | null;
  quoteMeta?: { asOf?: string; provider?: string; frequency?: string; delay_minutes?: number | string } | null;
  klineMeta?: { provider?: string; asOf?: string; historyNotice?: string } | null;
  profile?: Record<string, any> | null;
  bondInfo?: Record<string, any> | null;
  statements?: Record<string, { provider: string; rows: Array<Record<string, unknown>> }>;
  indexMembers?: Array<Record<string, any>>;
  financials?: Array<Record<string, any>>;
  financialsMeta?: { provider?: string; asOf?: string; status?: string } | null;
  klineRows?: Array<Record<string, any>>;
  indexAnnual?: {
    weeks52: Array<Record<string, any>>;
    year: Array<Record<string, any>>;
    previousClose: number | null;
  };
  margin?: Array<Record<string, any>>;
  marginDaysLoaded?: number;
  marginLoadingMore?: boolean;
  fundFlow?: Array<Record<string, any>>;
  billboard?: Array<Record<string, any>>;
  holdersSummary?: Record<string, any> | null;
  holdersDetails?: Array<Record<string, any>>;
  news?: Array<Record<string, any>>;
  announcements?: Array<Record<string, any>>;
  announcementsHasMore?: boolean;
  announcementsLoadingMore?: boolean;
  research?: Array<Record<string, any>>;
  researchDaysLoaded?: number;
  researchLoadingMore?: boolean;
  operations?: Array<Record<string, any>>;
  consensusExpect?: Record<string, any> | null;
  consensusRating?: Array<Record<string, any>>;
  consensusInvestor?: Array<Record<string, any>>;
  consensusInteraction?: Array<Record<string, any>>;
  consensusQuietHours?: boolean;
  fundProfile?: Array<Record<string, any>>;
  fundHoldings?: Array<Record<string, any>>;
  fundDistributions?: Array<Record<string, any>>;
  loadedTopics?: Record<string, boolean>;
  loadingTopic?: string;
  errors?: Record<string, string>;
  pitInsights?: F9PitInsights | null;
  pitLoading?: boolean;
  pitError?: string;
}

export interface F9WatchlistEntry {
  id: string;
  name: string;
  items?: Array<{ asset?: string; symbol?: string; name?: string; asset_type?: string; assetType?: string }>;
}

export interface F9ChartPalette {
  text: string;
  muted: string;
  line: string;
  surface: string;
  accent: string;
  up: string;
  down: string;
  info: string;
}

export const F9_TABS: readonly F9TabDef[] = Object.freeze([
  { id: 'overview', label: '速览' },
  { id: 'financials', label: '财务' },
  { id: 'capital', label: '资金' },
  { id: 'holders', label: '股东' },
  { id: 'news', label: '资讯' },
  { id: 'announcements', label: '公告' },
  { id: 'materials', label: '资料' },
  { id: 'research', label: '研报' },
  { id: 'pit', label: 'PIT实证' },
]);

export const F9_TABS_BY_TYPE: Readonly<Record<string, readonly F9TabDef[]>> = Object.freeze({
  stock: F9_TABS,
  etf: [
    { id: 'overview', label: '速览' },
    { id: 'holdings', label: '重仓股' },
    { id: 'distributions', label: '分红' },
    { id: 'materials', label: '资料' },
  ],
  fund: [
    { id: 'overview', label: '速览' },
    { id: 'holdings', label: '重仓股' },
    { id: 'distributions', label: '分红' },
    { id: 'materials', label: '资料' },
  ],
  index: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
  bond: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
  futures: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
  commodity: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
});

export const ASSET_TYPE_BADGES: Readonly<Record<string, string>> = Object.freeze({
  index: '指数',
  etf: 'ETF',
  fund: '基金',
  bond: '债券',
  futures: '期货',
  commodity: '商品',
});

export const FIN_PERIOD_FILTERS: ReadonlyArray<{ id: F9FinPeriodId; label: string; suffix: string }> = Object.freeze([
  { id: 'all', label: '全部报告期', suffix: '' },
  { id: 'fy', label: '年报', suffix: '-12-31' },
  { id: 'q3', label: '三季报', suffix: '-09-30' },
  { id: 'h1', label: '中报', suffix: '-06-30' },
  { id: 'q1', label: '一季报', suffix: '-03-31' },
]);

export const RESONANCE_DIMS: readonly F9ResonanceDimDef[] = Object.freeze([
  { index: '01', id: 'fundamental', title: '基本面与经营', tag: '公司阿尔法', factors: '营收/利润增速、ROE、毛利率与估值水位' },
  { index: '02', id: 'prosperity', title: '行业景气度', tag: '中观贝塔', factors: '机构研报覆盖、毛利率水平与中期趋势' },
  { index: '03', id: 'capital', title: '资金与筹码', tag: '资金博弈', factors: '主力净流向、融资余额变动与量能重心' },
  { index: '04', id: 'policy', title: '政策与事件', tag: '事件窗口', factors: '近30日财报/分红/回购/增减持公告与资讯催化' },
  { index: '05', id: 'sentiment', title: '情绪与题材', tag: '主线情绪', factors: '5/20日动量强弱、换手活跃度与60日分位' },
  { index: '06', id: 'technical', title: '量价与技术', tag: '量价择时', factors: 'MA5/MA20/MA60 均线结构、箱体位置与量价配合' },
  { index: '07', id: 'macro_risk', title: '系统性风险', tag: '风险底线', factors: '60日最大回撤、20日年化波动与高位风险约束' },
]);

export function tabsForAssetType(assetType = 'stock', symbol = ''): readonly F9TabDef[] {
  if (assetType === 'stock' && /\.(HK|US)$/.test(symbol)) {
    return F9_TABS.filter((tab) => ['overview', 'financials', 'materials'].includes(tab.id));
  }
  return F9_TABS_BY_TYPE[String(assetType || 'stock').toLowerCase()] || F9_TABS;
}

export function cleanSecurityName(raw: unknown): string {
  return String(raw || '')
    .trim()
    .replace(/^(?:SZSE|SSE|BSE|HKEX|NASDAQ|NYSE|SH|SZ|BJ)\s+/i, '')
    .trim();
}

export function toNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

const SAFE_HTTP_RE = /^https?:\/\//i;

export function safeExternalHref(raw: unknown): string {
  const s = String(raw || '').trim();
  if (!SAFE_HTTP_RE.test(s)) return '';
  return sanitizeHref(s) || '';
}

export function fmtPrice(v: unknown): string {
  const n = toNum(v);
  return n === null ? '--' : n.toFixed(2);
}

export function fmtSigned(v: unknown, suffix = ''): string {
  const n = toNum(v);
  if (n === null) return '';
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}${suffix}`;
}

export function fmtReportAmount(value: unknown, overseas: boolean): string {
  if (!overseas) return fmtAmount(value);
  const number = toNum(value);
  return number === null ? '--' : number.toLocaleString('zh-CN', { maximumSignificantDigits: 15 });
}

function normalizeIsoDate(raw: unknown): string {
  const text = String(raw || '').trim();
  const hyphen = /^(\d{4})-(\d{2})-(\d{2})/.exec(text);
  if (hyphen) return `${hyphen[1]}-${hyphen[2]}-${hyphen[3]}`;
  const compact = /^(\d{4})(\d{2})(\d{2})$/.exec(text);
  if (compact) return `${compact[1]}-${compact[2]}-${compact[3]}`;
  return '';
}

function latestRowIsoDate(rows: Array<Record<string, unknown>> | undefined | null): string {
  if (!Array.isArray(rows) || !rows.length) return '';
  let latest = '';
  for (const row of rows) {
    if (!row || typeof row !== 'object') continue;
    const candidate = normalizeIsoDate(
      row.report_period || row.period_ending || row.REPORTDATE || row.report_date || row.date,
    );
    if (candidate && candidate > latest) latest = candidate;
  }
  return latest;
}

export function buildStatementFreshnessNotice(input: {
  period: string;
  datasetTitle: string;
  statement?: { provider?: string; rows?: Array<Record<string, unknown>> } | null;
  annualStatement?: { provider?: string; rows?: Array<Record<string, unknown>> } | null;
  annualFinancials?: Array<Record<string, unknown>> | null;
  financialsProvider?: string | null;
}): string {
  if (input.period !== 'quarter') return '';
  const provider = String(input.statement?.provider || '').trim();
  if (!provider) return '';
  const quarterLatest = latestRowIsoDate(input.statement?.rows);
  if (!quarterLatest) return '';

  let annualLatest = '';
  if (input.annualStatement && String(input.annualStatement.provider || '').trim() === provider) {
    annualLatest = latestRowIsoDate(input.annualStatement.rows);
  }
  const sameFinProvider = String(input.financialsProvider || '').trim() === provider;
  if (Array.isArray(input.annualFinancials) && input.annualFinancials.length) {
    const matchedRows = sameFinProvider
      ? input.annualFinancials
      : input.annualFinancials.filter((row) => String(row?.provider || '').trim() === provider);
    const finLatest = latestRowIsoDate(matchedRows);
    if (finLatest && finLatest > annualLatest) annualLatest = finLatest;
  }
  if (!annualLatest || quarterLatest >= annualLatest) return '';
  return `该来源（${provider}）季度${input.datasetTitle}最新截止日为 ${quarterLatest}，早于同来源年报最新期（${annualLatest}）；此差异仅反映当前来源返回范围，不能推定发行人未披露最新季报。`;
}

export function fmtAmount(v: unknown, signed = false): string {
  const n = toNum(v);
  if (n === null) return '--';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(2)}万`;
  return `${sign}${abs.toFixed(2)}`;
}

export function fmtShares(v: unknown): string {
  const n = toNum(v);
  if (n === null) return '--';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${(n / 1e8).toFixed(2)}亿股`;
  if (abs >= 1e4) return `${(n / 1e4).toFixed(2)}万股`;
  return `${Math.round(n).toLocaleString('zh-CN')}股`;
}

export function fmtPct(v: unknown): string {
  const n = toNum(v);
  return n === null ? '--' : `${n.toFixed(2)}%`;
}

export function fmtDate(raw: unknown): string {
  const s = String(raw || '').trim();
  const m = /(\d{4})-(\d{2})-(\d{2})/.exec(s);
  return m ? `${m[1]}-${m[2]}-${m[3]}` : s.slice(0, 10) || '--';
}

export function fmtShortDate(raw: unknown): string {
  const d = fmtDate(raw);
  return /^\d{4}-\d{2}-\d{2}$/.test(d) ? d.slice(5) : d;
}

export function shortPeriodLabel(raw: unknown): string {
  const d = fmtDate(raw);
  const m = /^(\d{4})-(\d{2})/.exec(d);
  if (!m) return d;
  const yy = m[1].slice(2);
  if (m[2] === '12') return `${yy}年`;
  if (m[2] === '09') return `${yy}Q3`;
  if (m[2] === '06') return `${yy}H1`;
  if (m[2] === '03') return `${yy}Q1`;
  return d.slice(2, 7);
}

export function fmtPeriodLabel(raw: unknown): string {
  const d = fmtDate(raw);
  const m = /^(\d{4})-(\d{2})/.exec(d);
  if (!m) return d;
  const yy = m[1].slice(2);
  if (m[2] === '03') return `${yy}Q1`;
  if (m[2] === '06') return `${yy}H1`;
  if (m[2] === '09') return `${yy}Q3`;
  if (m[2] === '12') return `${yy}年`;
  return `${yy}-${m[2]}`;
}

export function fmtPitPct(val: unknown, { signed = false, digits = 1 } = {}): string {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '—';
  const n = Number(val);
  const sign = signed && n > 0 ? '+' : '';
  return `${sign}${n.toFixed(digits)}%`;
}

export function fmtPitNum(val: unknown, digits = 2): string {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '—';
  return Number(val).toFixed(digits);
}

export function normalizeHoldingStockHref(rawCode: unknown): string {
  const digits = String(rawCode || '').trim().replace(/\D/g, '');
  if (digits.length !== 6) return '';
  const market = digits.startsWith('6')
    ? 'SH'
    : digits.startsWith('8') || digits.startsWith('4') || digits.startsWith('92')
      ? 'BJ'
      : 'SZ';
  return sanitizeHref(`#/assets?view=overview&asset=${encodeURIComponent(`${digits}.${market}`)}&asset_type=stock`) || '';
}

export function pickHoldingField(row: Record<string, any> | null | undefined, candidates: string[]): string {
  if (!row || typeof row !== 'object') return '';
  for (const key of candidates) {
    if (row[key] !== undefined && row[key] !== null && String(row[key]).trim() !== '') {
      return String(row[key]).trim();
    }
  }
  const normalizedKeys = Object.keys(row);
  for (const want of candidates) {
    const compactWant = want.replace(/\s+/g, '');
    const hit = normalizedKeys.find((k) => k.replace(/\s+/g, '') === compactWant);
    if (hit && row[hit] !== undefined && row[hit] !== null && String(row[hit]).trim() !== '') {
      return String(row[hit]).trim();
    }
  }
  return '';
}

export function filterFinancialRows(
  rawRows: Array<Record<string, any>> | undefined | null,
  periodFilter: F9FinPeriodId = 'all',
): Array<Record<string, any>> {
  const suffix = FIN_PERIOD_FILTERS.find((f) => f.id === periodFilter)?.suffix || '';
  const list = Array.isArray(rawRows) ? rawRows : [];
  if (!suffix) return list;
  return list.filter((r) => String(r?.REPORTDATE || r?.report_date || '').slice(0, 10).endsWith(suffix));
}

function validDay(raw: unknown): string {
  const day = typeof raw === 'string' ? raw.trim() : '';
  return /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day)) && new Date(day).toISOString().startsWith(day) ? day : '';
}

function overseasStamp(dh: F9DataHubSnapshot, market: string, hasPrice: boolean) {
  const { quote, quoteMeta, profile } = dh;
  const retired = dh.assetType === 'index' && [profile, quote].find(row => row?.discontinued === true || row?.status === 'discontinued');
  if (!hasPrice && !retired) return { date: '', status: '', session: '' };
  const priced = (quote?.['最新价'] ?? quote?.close ?? quote?.price) != null;
  const daily = quote?.frequency === 'daily' || quoteMeta?.frequency === 'daily' || !priced;
  const raw = quote?.quote_trade_date || quote?.trade_date || quote?.date || quote?.['时间'] || (!priced && dh.klineRows?.at(-1)?.date);
  let session = validDay(raw);
  let date = session;
  // Only a row timestamp belongs to this instrument. The envelope can cover multiple sessions.
  const time = raw && !session ? raw : quote?.as_of || raw;
  if (!daily && typeof time === 'string' && /^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:?\d{2})$/.test(time) && validDay(time.slice(0, 10)) && Number.isFinite(Date.parse(time))) {
    const hk = market.startsWith('HK');
    const local = new Intl.DateTimeFormat('sv-SE', {
      timeZone: hk ? 'Asia/Hong_Kong' : 'America/New_York', dateStyle: 'short', timeStyle: 'short',
    }).format(Date.parse(time));
    if (!session || local.startsWith(session)) {
      session = local.slice(0, 10);
      date = `${local} ${hk ? '香港' : '美东'}`;
    }
  }
  if (retired) return { retired: true, date: hasPrice && session ? `末值 ${session}` : '', session, status: `已停编 ${validDay(retired.end_date) || '日期待核'}` };
  const delay = quote?.delay_minutes ?? quoteMeta?.delay_minutes;
  const known = (typeof delay === 'number' || typeof delay === 'string') && /^\d+(?:\.\d+)?$/.test(String(delay).trim()) && Number.isFinite(Number(delay));
  const status = daily ? '日线非实时' : known ? `延迟 ${Number(delay)} 分钟` : '延迟未知';
  return { date: date || '时间待核', session, status };
}

function reportedNumber(...fields: unknown[]) {
  for (const value of fields) {
    if (typeof value !== 'number' && !(typeof value === 'string' && value.trim())) continue;
    const number = Number(value);
    if (Number.isFinite(number)) return number;
  }
  return null;
}

// Keep the standalone shell in sync with asset-format.mjs. An empty session
// means the priced index quote has no usable trading day, not the last bar.
function quoteBarContext(bars: NonNullable<F9DataHubSnapshot['klineRows']>, quote: F9DataHubSnapshot['quote'], session: string | null) {
  let latestBar = bars.at(-1);
  let previous = bars.at(-2);
  const independent = session !== null;
  if (independent) {
    latestBar = previous = undefined;
    for (let i = bars.length - 1; session && i >= 0; i--) {
      const bar = bars[i];
      if (bar.date === session) latestBar = bar;
      if (bar.date < session) { previous = bar; break; }
    }
  }
  const currency = (row: F9DataHubSnapshot['quote']) => (String(row?.currency || '').trim() || String(row?.sessionCurrency || '').trim()).toUpperCase();
  const current = independent ? currency(quote) : '';
  const same = currency(latestBar);
  const prior = currency(previous);
  const reportedChange = independent ? reportedNumber(quote?.change, quote?.['涨跌额']) : null;
  const reportedPct = independent ? reportedNumber(quote?.change_pct, quote?.pct_chg, quote?.['涨跌幅']) : null;
  const supplied = reportedChange !== null || reportedPct !== null;
  if (independent && (quote?.mixedCurrency || latestBar?.mixedCurrency || (current && same && current !== same))) {
    return { latestBar: undefined, priorClose: null, reportedChange, reportedPct };
  }

  const blocked = latestBar?.currencyBreak || latestBar?.mixedCurrency || previous?.mixedCurrency
    || (independent && (quote?.currencyBreak || supplied)) || (prior && (current || same) && prior !== (current || same));
  return { latestBar, priorClose: blocked ? null : previous?.close, reportedChange, reportedPct };
}

function marketStampFor(symbol: string, assetType = 'stock'): string {
  const upper = String(symbol || '').toUpperCase();
  if (assetType === 'index') {
    if (upper.endsWith('.HI') || ['HSI', 'HSTECH', 'HSCEI'].includes(upper)) return 'HK INDEX';
    if (upper.endsWith('.GI') || ['DJI', 'NASDAQ', 'NDX', 'SP500', 'IXIC'].includes(upper)) return 'US INDEX';
    if (upper.endsWith('.SH') || upper === 'SSE' || upper === 'CSI300') return 'SSE INDEX';
    if (upper.endsWith('.SZ') || upper === 'CHINEXT') return 'SZSE INDEX';
    if (upper.endsWith('.BJ')) return 'BSE INDEX';
    return 'INDEX';
  }
  if (assetType === 'etf') return upper.endsWith('.SZ') ? 'SZSE ETF' : 'SSE ETF';
  if (assetType === 'fund') return '公募基金 CNY';
  if (assetType === 'bond') return upper.endsWith('.SZ') ? 'SZSE BOND' : upper.endsWith('.IB') ? 'CFETS BOND' : 'SSE BOND';
  if (assetType === 'futures') return '期货合约';
  if (assetType === 'commodity') return '商品现货';
  if (upper.endsWith('.SH')) return 'SSE CNY';
  if (upper.endsWith('.SZ')) return 'SZSE CNY';
  if (upper.endsWith('.BJ')) return 'BSE CNY';
  if (upper.endsWith('.HK')) return 'HKEX';
  if (upper.endsWith('.US')) return 'US';
  return '';
}

const clampScore = (val: number) => Math.max(5, Math.min(98, Math.round(val)));

function scoreToneAndLabel(score: number | null): { tone: F9Tone; label: string } {
  if (score === null || score === undefined) return { tone: 'muted', label: '待取得' };
  if (score >= 75) return { tone: 'up', label: '强共振' };
  if (score >= 60) return { tone: 'mid', label: '偏强' };
  if (score >= 45) return { tone: 'flat', label: '中性' };
  return { tone: 'down', label: '偏弱' };
}

export function computeSevenDimensionResonance(dh: F9DataHubSnapshot = {}): F9ResonanceSummary {
  const quote = dh?.quote || {};
  const bars = Array.isArray(dh?.klineRows) ? dh.klineRows.filter((b) => toNum(b?.close) !== null) : [];
  const financials = Array.isArray(dh?.financials) ? dh.financials : [];
  const fundFlow = Array.isArray(dh?.fundFlow) ? dh.fundFlow : [];
  const margin = Array.isArray(dh?.margin) ? dh.margin : [];
  const announcements = Array.isArray(dh?.announcements) ? dh.announcements : [];
  const news = Array.isArray(dh?.news) ? dh.news : [];
  const research = Array.isArray(dh?.research) ? dh.research : [];

  const closes = bars.map((b) => toNum(b.close) as number);
  const latestClose = toNum(quote.close ?? quote.price ?? quote['收盘']) ?? closes.at(-1) ?? null;
  const avgSlice = (arr: number[], n: number): number | null => {
    if (arr.length < n) return null;
    let sum = 0;
    for (let i = arr.length - n; i < arr.length; i += 1) sum += arr[i];
    return sum / n;
  };
  const retOver = (n: number): number | null => {
    if (closes.length <= n || latestClose === null) return null;
    const base = closes[closes.length - 1 - n];
    return base > 0 ? ((latestClose - base) / base) * 100 : null;
  };

  // 01 基本面与经营
  const fin0 = financials[0] || {};
  const revYoy = toNum(fin0.TOTALOPERATEREVETZ ?? fin0.REVENUE_YOY ?? fin0.YSTZ ?? fin0['营业总收入同比增长']);
  const npYoy = toNum(fin0.PARENTNETPROFITTZ ?? fin0.NETPROFIT_YOY ?? fin0.SJLTZ ?? fin0['归属净利润同比增长']);
  const roe = toNum(fin0.ROEJQ ?? fin0.ROE_DILUTED ?? fin0.ROE ?? fin0['净资产收益率']);
  const grossMargin = toNum(fin0.XSMLL ?? fin0.GROSS_PROFIT_RATIO ?? fin0['销售毛利率']);
  const pe = toNum(quote.pe_ttm ?? quote.pe ?? quote['市盈率(动)'] ?? quote['市盈率']);
  const pb = toNum(quote.pb ?? quote['市净率']);
  let dim01: { score: number | null; evidence: string } = { score: null, evidence: '待加载财务与估值指标' };
  if (revYoy !== null || npYoy !== null || roe !== null || pe !== null) {
    let s = 54;
    const notes: string[] = [];
    if (revYoy !== null) {
      s += revYoy >= 20 ? 15 : revYoy >= 5 ? 8 : revYoy < -10 ? -14 : revYoy < 0 ? -6 : 2;
      notes.push(`营收同比 ${revYoy >= 0 ? '+' : ''}${revYoy.toFixed(1)}%`);
    }
    if (npYoy !== null) {
      s += npYoy >= 20 ? 16 : npYoy >= 5 ? 9 : npYoy < -15 ? -16 : npYoy < 0 ? -7 : 2;
      notes.push(`净利同比 ${npYoy >= 0 ? '+' : ''}${npYoy.toFixed(1)}%`);
    }
    if (roe !== null) {
      s += roe >= 15 ? 11 : roe >= 8 ? 5 : roe < 0 ? -12 : -2;
      notes.push(`ROE ${roe.toFixed(1)}%`);
    }
    if (pe !== null && pe > 0) {
      s += pe <= 22 ? 6 : pe >= 80 ? -8 : 0;
      notes.push(`PE ${pe.toFixed(1)}`);
    } else if (pb !== null && pb > 0) {
      notes.push(`PB ${pb.toFixed(2)}`);
    }
    dim01 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 02 行业景气度
  const ret60 = retOver(60);
  let dim02: { score: number | null; evidence: string } = { score: null, evidence: '缺少研报/毛利率及中期数据，暂无景气度判断' };
  if (research.length > 0 || grossMargin !== null || ret60 !== null) {
    let s = 52;
    const notes: string[] = [];
    if (research.length > 0) {
      s += research.length >= 10 ? 14 : research.length >= 4 ? 8 : 3;
      notes.push(`近期机构研报 ${research.length} 篇`);
    }
    if (grossMargin !== null) {
      s += grossMargin >= 40 ? 12 : grossMargin >= 20 ? 5 : grossMargin < 10 ? -8 : 0;
      notes.push(`毛利率 ${grossMargin.toFixed(1)}%`);
    }
    if (ret60 !== null) {
      s += ret60 >= 15 ? 14 : ret60 >= 3 ? 7 : ret60 <= -15 ? -14 : ret60 < 0 ? -5 : 0;
      notes.push(`60日趋势 ${ret60 >= 0 ? '+' : ''}${ret60.toFixed(1)}%`);
    }
    dim02 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 03 资金与筹码
  const recentFlows = fundFlow
    .slice(-5)
    .map((r) => toNum(r.main_net_inflow ?? r.net_inflow ?? r['主力净流入']))
    .filter((v): v is number => v !== null);
  const flowSum = recentFlows.length ? recentFlows.reduce((a, b) => a + b, 0) : null;
  const marginBalances = margin
    .slice(-6)
    .map((r) => toNum(r.rzye ?? r.financing_balance ?? r['融资余额']))
    .filter((v): v is number => v !== null);
  const marginChgPct =
    marginBalances.length >= 2 && marginBalances[0] > 0
      ? ((marginBalances[marginBalances.length - 1] - marginBalances[0]) / marginBalances[0]) * 100
      : null;
  const vols = bars.map((b) => toNum(b.volume)).filter((v): v is number => v !== null && v >= 0);
  const avgV5 = avgSlice(vols, 5);
  const avgV20 = avgSlice(vols, 20);
  const volRatio5 = avgV5 !== null && avgV20 !== null && avgV20 > 0 ? avgV5 / avgV20 : null;
  const vwap60 = avgSlice(closes, Math.min(60, closes.length));
  let dim03: { score: number | null; evidence: string } = { score: null, evidence: '主力资金与筹码量能数据未就绪' };
  if (flowSum !== null || marginChgPct !== null || (volRatio5 !== null && vwap60 !== null && latestClose !== null)) {
    let s = 52;
    const notes: string[] = [];
    if (flowSum !== null) {
      s += flowSum > 0 ? 15 : flowSum < 0 ? -13 : 0;
      const yi = flowSum / 1e8;
      notes.push(`近${recentFlows.length}日主力 ${yi >= 0 ? '+' : ''}${Math.abs(yi) >= 0.1 ? `${yi.toFixed(2)}亿` : `${(flowSum / 1e4).toFixed(0)}万`}`);
    }
    if (marginChgPct !== null) {
      s += marginChgPct > 1.5 ? 10 : marginChgPct < -1.5 ? -8 : 0;
      notes.push(`融资余额 ${marginChgPct >= 0 ? '+' : ''}${marginChgPct.toFixed(2)}%`);
    }
    if (vwap60 !== null && vwap60 > 0 && latestClose !== null) {
      const dev = ((latestClose - vwap60) / vwap60) * 100;
      s += dev > 2 && dev < 20 ? 10 : dev < -8 ? -10 : 0;
      notes.push(`相对60日均成本 ${dev >= 0 ? '+' : ''}${dev.toFixed(1)}%`);
    }
    if (volRatio5 !== null) {
      s += volRatio5 >= 1.25 ? 6 : volRatio5 <= 0.7 ? -5 : 0;
      notes.push(`5/20日量比 ${volRatio5.toFixed(2)}x`);
    }
    dim03 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 04 政策与事件
  let dim04: { score: number | null; evidence: string } = { score: null, evidence: '公告与资讯尚未加载，请稍候自动同步' };
  const eventPool = [...announcements.slice(0, 20), ...news.slice(0, 15)];
  if (eventPool.length > 0) {
    const posRe = /回购|增持|分红|派息|预增|中标|签约|获批|突破|新高|盈利|超预期|股权激励/;
    const negRe = /减持|质押|诉讼|问询|警示|预亏|亏损|违规|处罚|退市|立案|下滑/;
    let pos = 0;
    let neg = 0;
    for (const item of eventPool) {
      const t = String(item?.title || '');
      if (posRe.test(t)) pos += 1;
      if (negRe.test(t)) neg += 1;
    }
    dim04 = {
      score: clampScore(56 + pos * 8 - neg * 11),
      evidence: `近期公告 ${announcements.length} 条 · 资讯 ${news.length} 条 · 催化 ${pos} / 风险 ${neg}`,
    };
  }

  // 05 情绪与题材
  const ret5 = retOver(5);
  const ret20 = retOver(20);
  const recent60 = bars.slice(-60);
  const hi60 = recent60.length >= 2 ? Math.max(...recent60.map((b) => toNum(b.high) ?? toNum(b.close) ?? -Infinity)) : null;
  const lo60 = recent60.length >= 2 ? Math.min(...recent60.map((b) => toNum(b.low) ?? toNum(b.close) ?? Infinity)) : null;
  const pct60 =
    hi60 !== null && lo60 !== null && hi60 > lo60 && latestClose !== null
      ? Math.max(0, Math.min(100, Math.round(((latestClose - lo60) / (hi60 - lo60)) * 100)))
      : null;
  let dim05: { score: number | null; evidence: string } = { score: null, evidence: '缺少近期日线序列' };
  if (ret5 !== null || ret20 !== null || pct60 !== null) {
    let s = 52;
    const notes: string[] = [];
    if (ret5 !== null) {
      s += ret5 >= 4 ? 12 : ret5 >= 0 ? 4 : ret5 <= -6 ? -12 : -4;
      notes.push(`5日 ${ret5 >= 0 ? '+' : ''}${ret5.toFixed(1)}%`);
    }
    if (ret20 !== null) {
      s += ret20 >= 10 ? 14 : ret20 >= 2 ? 7 : ret20 <= -10 ? -14 : ret20 < 0 ? -5 : 0;
      notes.push(`20日 ${ret20 >= 0 ? '+' : ''}${ret20.toFixed(1)}%`);
    }
    if (pct60 !== null) {
      s += pct60 >= 40 && pct60 <= 85 ? 8 : pct60 > 95 ? -4 : pct60 < 20 ? -8 : 0;
      notes.push(`60日分位 ${pct60}%`);
    }
    dim05 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 06 量价与技术
  const ma5 = avgSlice(closes, 5);
  const ma20 = avgSlice(closes, 20);
  const ma60 = avgSlice(closes, 60);
  let dim06: { score: number | null; evidence: string } = { score: null, evidence: '需要至少 20 个交易日 K 线' };
  if (latestClose !== null && ma5 !== null && ma20 !== null) {
    let s = 50;
    const notes: string[] = [];
    if (latestClose > ma5 && ma5 > ma20 && (ma60 === null || ma20 > ma60)) {
      s += 26;
      notes.push('均线多头排列');
    } else if (latestClose > ma20) {
      s += 12;
      notes.push('站上 MA20');
    } else if (latestClose < ma5 && ma5 < ma20 && (ma60 === null || ma20 < ma60)) {
      s -= 22;
      notes.push('均线空头排列');
    } else {
      s -= 8;
      notes.push('位于 MA20 下方');
    }
    notes.push(`MA20 ${ma20.toFixed(2)}`);
    if (ma60 !== null) notes.push(`MA60 ${ma60.toFixed(2)}`);
    const last10 = bars.slice(-10);
    let upVol = 0;
    let downVol = 0;
    for (const b of last10) {
      const v = toNum(b.volume) || 0;
      if ((toNum(b.close) ?? 0) >= (toNum(b.open) ?? 0)) upVol += v;
      else downVol += v;
    }
    if (upVol + downVol > 0) {
      const ratio = upVol / (upVol + downVol);
      s += ratio >= 0.6 ? 12 : ratio <= 0.4 ? -10 : 0;
      notes.push(`近10日阳量占比 ${Math.round(ratio * 100)}%`);
    }
    dim06 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 07 系统性风险
  let dim07: { score: number | null; evidence: string } = { score: null, evidence: '缺少波动与回撤区间样本' };
  if (recent60.length >= 15) {
    let peak = -Infinity;
    let maxDD = 0;
    for (const b of recent60) {
      const c = toNum(b.close);
      if (c === null || c <= 0) continue;
      if (c > peak) peak = c;
      const dd = ((c - peak) / peak) * 100;
      if (dd < maxDD) maxDD = dd;
    }
    const r20: number[] = [];
    const slice21 = closes.slice(-21);
    for (let i = 1; i < slice21.length; i += 1) {
      if (slice21[i - 1] > 0) r20.push(Math.log(slice21[i] / slice21[i - 1]));
    }
    let annVol: number | null = null;
    if (r20.length >= 10) {
      const mean = r20.reduce((a, b) => a + b, 0) / r20.length;
      const variance = r20.reduce((a, b) => a + (b - mean) ** 2, 0) / (r20.length - 1);
      annVol = Math.sqrt(variance) * Math.sqrt(252) * 100;
    }
    let s = 74;
    s += maxDD >= -8 ? 14 : maxDD >= -15 ? 4 : maxDD <= -28 ? -28 : -12;
    if (annVol !== null) {
      s += annVol <= 25 ? 8 : annVol >= 55 ? -18 : annVol >= 40 ? -8 : 0;
    }
    dim07 = {
      score: clampScore(s),
      evidence: `60日最大回撤 ${maxDD.toFixed(1)}%${annVol !== null ? ` · 20日年化波动 ${annVol.toFixed(1)}%` : ''}`,
    };
  }

  const byId: Record<string, { score: number | null; evidence: string }> = {
    fundamental: dim01,
    prosperity: dim02,
    capital: dim03,
    policy: dim04,
    sentiment: dim05,
    technical: dim06,
    macro_risk: dim07,
  };
  const pitInsights =
    dh?.pitInsights && dh.pitInsights.available && dh.pitInsights.found ? dh.pitInsights : null;
  const pitDims = pitInsights?.seven_dim_resonance?.dimensions || null;
  let pitBackfilledCount = 0;

  const dims: F9ResonanceDim[] = RESONANCE_DIMS.map((def) => {
    const calc = byId[def.id] || { score: null, evidence: '' };
    const pitDim = pitDims && typeof pitDims === 'object' ? pitDims[def.id] || null : null;
    const pitScore = toNum(pitDim?.score);
    let score = calc.score;
    let evidence = calc.evidence || def.factors;
    let source: F9ResonanceDim['source'] = score !== null ? 'live' : 'pending';
    if (score === null && pitScore !== null) {
      score = clampScore(pitScore);
      evidence = String(pitDim?.evidence || '').trim() || evidence;
      source = 'pit';
      pitBackfilledCount += 1;
    } else if (score !== null && pitScore !== null) {
      source = 'live+pit';
      const pitNote = String(pitDim?.evidence || '').trim();
      if (pitNote) {
        evidence = `${evidence} · PIT(${clampScore(pitScore)}): ${pitNote}`;
      }
    }
    const meta = scoreToneAndLabel(score);
    return {
      ...def,
      score,
      pitScore: pitScore !== null ? clampScore(pitScore) : null,
      source,
      tone: meta.tone,
      status: meta.label,
      evidence,
    };
  });

  const scored = dims.filter((d) => d.score !== null);
  const composite = scored.length
    ? Math.round(scored.reduce((acc, d) => acc + (d.score ?? 0), 0) / scored.length)
    : null;
  const compMeta = scoreToneAndLabel(composite);
  return {
    dims,
    composite,
    scoredCount: scored.length,
    totalCount: dims.length,
    tone: compMeta.tone,
    label: compMeta.label,
    pitBackfilledCount,
    pitAsOfDate: pitInsights?.as_of_date || null,
    wikiEraSlot: pitInsights?.wiki_era_slot || null,
    specialistCommittee: pitInsights?.specialist_committee || null,
  };
}

// The standalone shell build cannot import the UI bridge's asset-format.mjs.
const hkStockPrice = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2, maximumFractionDigits: 3, useGrouping: false,
});

export function buildF9ViewModel(dh: F9DataHubSnapshot = {}, symbolFallback = ''): F9ViewModel {
  const symbol = String(dh?.symbol || symbolFallback || '').trim();
  const assetType = String(dh?.assetType || 'stock').toLowerCase();
  const isFundLike = assetType === 'fund' || assetType === 'etf';
  const quote = dh?.quote && typeof dh.quote === 'object' ? dh.quote : null;
  const profile = dh?.profile && typeof dh.profile === 'object' ? dh.profile : null;
  const financials = Array.isArray(dh?.financials) ? dh.financials : [];
  const klineRows = Array.isArray(dh?.klineRows) ? dh.klineRows : [];
  const news = Array.isArray(dh?.news) ? dh.news : [];
  const announcements = Array.isArray(dh?.announcements) ? dh.announcements : [];
  const research = Array.isArray(dh?.research) ? dh.research : [];
  const holdersSummary = dh?.holdersSummary && typeof dh.holdersSummary === 'object' ? dh.holdersSummary : null;
  const holdersDetails = Array.isArray(dh?.holdersDetails) ? dh.holdersDetails : [];
  const fundProfile = Array.isArray(dh?.fundProfile) ? dh.fundProfile : [];
  const fundHoldings = Array.isArray(dh?.fundHoldings) ? dh.fundHoldings : [];
  const fundDistributions = Array.isArray(dh?.fundDistributions) ? dh.fundDistributions : [];

  const market = marketStampFor(symbol, assetType);
  const overseas = (assetType === 'stock' && /\.(HK|US)$/i.test(symbol)) || market === 'HK INDEX' || market === 'US INDEX';
  const quotePrice = quote?.['最新价'] ?? quote?.close ?? quote?.price;
  const closeNum = toNum(quotePrice ?? klineRows.at(-1)?.close);
  const stamp = overseas ? overseasStamp(dh, market, closeNum !== null) : null;
  const quoteDate = stamp?.date ?? fmtDate(quote?.['时间'] || quote?.date || dh?.quoteMeta?.asOf || klineRows.at(-1)?.date);
  const session = stamp && assetType === 'index' && quotePrice != null ? stamp.session : null;
  const { latestBar, priorClose, reportedChange, reportedPct } = quoteBarContext(klineRows, quote, session);
  const ycloseNum = toNum(quote?.['昨收'] ?? quote?.yclose ?? quote?.prev_close ?? quote?.previous_close ?? priorClose);
  const openNum = toNum(quote?.['今开'] ?? quote?.open ?? latestBar?.open);
  const amountNum = toNum(quote?.['成交额'] ?? quote?.amount ?? latestBar?.amount);
  const changeNum = reportedChange ?? (closeNum !== null && ycloseNum !== null ? closeNum - ycloseNum : session !== null ? null : toNum(quote?.['涨跌额'] ?? quote?.change));
  const changePctNum = reportedPct ?? (
    isFundLike && toNum(quote?.change_pct ?? latestBar?.daily_change_pct) !== null
      ? toNum(quote?.change_pct ?? latestBar?.daily_change_pct)
      : closeNum !== null && ycloseNum !== null && ycloseNum > 0
        ? ((closeNum - ycloseNum) / ycloseNum) * 100
        : session !== null ? null : toNum(quote?.['涨跌幅'] ?? quote?.change_pct ?? quote?.pct_chg));

  const rawName = quote?.['简称'] || quote?.name || profile?.SECURITY_NAME_ABBR || profile?.ORG_NAME || symbol || ASSET_TYPE_BADGES[assetType] || '个股';
  // Exchange words can be part of an official index name (NASDAQ OMX, NYSE…).
  const name = assetType === 'index' ? String(rawName).trim() : cleanSecurityName(rawName);
  const provider = [dh?.quoteMeta?.provider, quotePrice == null ? dh?.klineMeta?.provider : undefined]
    .find(value => typeof value === 'string' && value.trim() && !value.includes('://'))?.trim();
  const tone: 'up' | 'down' | 'flat' = changePctNum === null ? 'flat' : changePctNum > 0 ? 'up' : changePctNum < 0 ? 'down' : 'flat';
  const priceDecimals = isFundLike && closeNum !== null && Math.abs(closeNum) < 20 ? 4 : 2;
  const fmtAssetPrice = (v: unknown) => {
    const n = toNum(v);
    if (n === null) return '--';
    return assetType === 'stock' && /^\d{4,5}\.HK$/i.test(symbol) ? hkStockPrice.format(n) : n.toFixed(priceDecimals);
  };

  let high52: number | null = null;
  let low52: number | null = null;
  let maxDdPct: number | null = null;
  let peakClose: number | null = null;
  const isIndex = assetType === 'index';
  const tailYear = isIndex ? dh.indexAnnual?.year ?? [] : klineRows.slice(-252);
  for (const bar of isIndex ? dh.indexAnnual?.weeks52 ?? [] : tailYear) {
    const h = toNum(bar?.high ?? bar?.close);
    const l = toNum(bar?.low ?? bar?.close);
    if (h !== null && (high52 === null || h > high52)) high52 = h;
    if (l !== null && (low52 === null || l < low52)) low52 = l;
  }
  for (const bar of tailYear) {
    const c = toNum(bar?.close);
    if (c !== null && c > 0) {
      if (peakClose === null || c > peakClose) peakClose = c;
      const dd = ((c - peakClose) / peakClose) * 100;
      if (maxDdPct === null || dd < maxDdPct) maxDdPct = dd;
    }
  }

  let ytdPct: number | null = null;
  if (closeNum !== null && klineRows.length > 1) {
    const year = (quoteDate !== '--' ? quoteDate : fmtDate(latestBar?.date)).slice(0, 4);
    if (/^\d{4}$/.test(year)) {
      const prevYearBar = [...klineRows].reverse().find((b) => String(b?.date || '').slice(0, 4) < year);
      const base = toNum(isIndex ? dh.indexAnnual?.previousClose : prevYearBar?.close);
      if (base !== null && base > 0) ytdPct = ((closeNum - base) / base) * 100;
    }
  }

  const latestFin = financials[0] || null;
  const latestFinPeriod = latestFin?.overseasAnnual
    ? `年报 · ${fmtDate(latestFin.report_date)} · ${latestFin.currency || '币种待核'} · 原值单位待核`
    : latestFin ? fmtPeriodLabel(latestFin.REPORTDATE || latestFin.report_date) : '';

  const keyStats: F9KeyStat[] = [];
  const pushStat = (label: string, value: string, statTone: F9Tone = 'flat') => {
    if (value && value !== '--') keyStats.push({ label, value, tone: statTone });
  };
  if (isFundLike) {
    pushStat('单位净值', fmtAssetPrice(closeNum));
    const cumNav = toNum(quote?.cumulative_nav ?? latestBar?.cumulative_nav);
    if (cumNav !== null) pushStat('累计净值', fmtAssetPrice(cumNav));
    if (changePctNum !== null) pushStat('日涨跌幅', fmtSigned(changePctNum, '%'), tone);
    if (ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (maxDdPct !== null) pushStat('近1年最大回撤', `${maxDdPct.toFixed(2)}%`, maxDdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtAssetPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtAssetPrice(low52));
    if (profile?.['资产规模']) pushStat('资产规模', String(profile['资产规模']));
    if (profile?.['跟踪标的'] && !/无跟踪标的/.test(String(profile['跟踪标的']))) {
      pushStat('跟踪标的', String(profile['跟踪标的']));
    }
  } else if (assetType === 'stock') {
    if (latestFin) {
      pushStat('营业总收入', fmtReportAmount(latestFin.TOTAL_OPERATE_INCOME ?? latestFin.revenue, Boolean(latestFin.overseasAnnual)));
      pushStat(latestFin.overseasAnnual ? '净利润' : '归母净利润', fmtReportAmount(latestFin.PARENT_NETPROFIT ?? latestFin.net_profit, Boolean(latestFin.overseasAnnual)));
      pushStat('加权 ROE', fmtPct(latestFin.WEIGHTAVG_ROE ?? latestFin.roe));
      if (toNum(latestFin.GROSS_PROFIT_MARGIN ?? latestFin.gross_margin) !== null) {
        pushStat('毛利率', fmtPct(latestFin.GROSS_PROFIT_MARGIN ?? latestFin.gross_margin));
      }
    }
    if (toNum(quote?.['总市值'] ?? quote?.market_cap) !== null) {
      pushStat('总市值', fmtAmount(quote?.['总市值'] ?? quote?.market_cap));
    }
    if (toNum(quote?.['市盈率'] ?? quote?.pe_ttm) !== null) {
      pushStat('PE(TTM)', fmtPrice(quote?.['市盈率'] ?? quote?.pe_ttm));
    }
    if (toNum(quote?.['市净率'] ?? quote?.pb) !== null) {
      pushStat('PB', fmtPrice(quote?.['市净率'] ?? quote?.pb));
    }
    pushStat('今开', fmtAssetPrice(openNum));
    pushStat('昨收', fmtAssetPrice(ycloseNum));
    pushStat('成交额', fmtAmount(amountNum));
    if (ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtAssetPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtAssetPrice(low52));
    if (holdersSummary?.top10_pct != null) pushStat('前十持股', fmtPct(holdersSummary.top10_pct));
  } else {
    const priceLabel = stamp?.retired ? '历史点位' : isIndex ? '最新点位' : '最新价';
    pushStat(priceLabel, fmtAssetPrice(closeNum), tone);
    if (changePctNum !== null) pushStat('涨跌幅', fmtSigned(changePctNum, '%'), tone);
    pushStat(stamp?.retired ? '当日开盘' : '今开', fmtAssetPrice(openNum));
    pushStat(stamp?.retired ? '前收' : '昨收', fmtAssetPrice(ycloseNum));
    if (amountNum !== null && amountNum > 0) pushStat('成交额', fmtAmount(amountNum));
    if (!stamp?.retired && ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (maxDdPct !== null) pushStat('近1年最大回撤', `${maxDdPct.toFixed(2)}%`, maxDdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtAssetPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtAssetPrice(low52));
  }

  const miniSource = financials.slice(0, 5).reverse();
  const maxRev = Math.max(
    1,
    ...miniSource.map((r) => Math.abs(toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) || 0)),
  );
  const miniBars: F9MiniBar[] = miniSource.map((r) => {
    const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) || 0;
    const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit) || 0;
    return {
      label: r.overseasAnnual ? fmtDate(r.report_date) : fmtPeriodLabel(r?.REPORTDATE || r?.report_date),
      revPct: rev === 0 ? 0 : Math.max(8, Math.round((Math.abs(rev) / maxRev) * 100)),
      npPct: np === 0 ? 0 : Math.max(6, Math.round((Math.abs(np) / maxRev) * 100)),
      revText: fmtReportAmount(r?.TOTAL_OPERATE_INCOME ?? r?.revenue, Boolean(r.overseasAnnual)),
      npText: fmtReportAmount(r?.PARENT_NETPROFIT ?? r?.net_profit, Boolean(r.overseasAnnual)),
    };
  });

  const profileRows: F9ProfileRow[] = [];
  if (isFundLike) {
    const wanted = ['基金类型', '基金管理人', '基金经理人', '基金经理', '成立日期/规模', '资产规模', '管理费率', '托管费率', '跟踪标的'];
    const seenLabels = new Set<string>();
    for (const row of fundProfile) {
      const k = String(row?.field || '').trim();
      const v = String(row?.value ?? row?.original_value ?? '').trim();
      if (k && v && wanted.includes(k) && !seenLabels.has(k)) {
        seenLabels.add(k);
        profileRows.push({ label: k, value: v });
      }
    }
  } else if (assetType === 'index') {
    if (profile?.directoryLabel) profileRows.push({ label: '恒生目录', value: String(profile.directoryLabel) });
    if (quote?.market) profileRows.push({ label: '所属市场', value: String(quote.market) });
    if (quote?.currency) profileRows.push({ label: '计价币种', value: String(quote.currency) });
    if (quote?.publisher) profileRows.push({ label: '发布机构', value: String(quote.publisher) });
    const indexProvider = overseas ? provider : dh?.klineMeta?.provider;
    if (indexProvider) profileRows.push({ label: '行情来源', value: profile?.directoryDetails && indexProvider === 'ext_gjresearch' ? '国金研究' : indexProvider });
    if (klineRows.length) profileRows.push({ label: '已加载区间', value: `${klineRows[0].date} ~ ${klineRows[klineRows.length - 1].date}（${klineRows.length} 交易日）` });
  } else if (assetType === 'stock') {
    if (/\.(HK|US)$/i.test(symbol)) {
      if (provider) profileRows.push({ label: '行情来源', value: provider });
    }
    if (profile?.EM2016) profileRows.push({ label: '所属行业', value: String(profile.EM2016) });
    if (profile?.TRADE_MARKET) profileRows.push({ label: '上市板块', value: String(profile.TRADE_MARKET) });
    if (profile?.CHAIRMAN) profileRows.push({ label: '董事长', value: String(profile.CHAIRMAN) });
    if (profile?.EMP_NUM != null) {
      const emp = toNum(profile.EMP_NUM);
      profileRows.push({ label: '员工人数', value: emp !== null ? `${emp.toLocaleString('zh-CN')}人` : String(profile.EMP_NUM) });
    }
    if (profile?.REG_CAPITAL != null) {
      const cap = toNum(profile.REG_CAPITAL);
      profileRows.push({ label: '注册资本', value: cap !== null ? fmtAmount(cap * 1e4) : String(profile.REG_CAPITAL) });
    }
    if (holdersDetails[0]?.shareholder_name) {
      const top1 = holdersDetails[0];
      const ratio = top1.share_ratio != null ? ` (${fmtPct(top1.share_ratio)})` : '';
      profileRows.push({ label: '第一大股东', value: `${top1.shareholder_name}${ratio}` });
    }
  }

  const latestHoldingPeriod = fundHoldings[0]?.report_period ? String(fundHoldings[0].report_period) : '';
  const fundTopHoldings: F9HoldingPreview[] = (latestHoldingPeriod
    ? fundHoldings.filter((r) => String(r?.report_period || '') === latestHoldingPeriod)
    : fundHoldings
  )
    .slice(0, 8)
    .map((r) => {
      const code = pickHoldingField(r, ['股票代码', 'code']);
      return {
        code,
        name: pickHoldingField(r, ['股票名称', 'name']) || code || '--',
        weight: pickHoldingField(r, ['占净值比例', '占净值 比例', 'weight']) || '--',
        href: normalizeHoldingStockHref(code),
      };
    });

  const indexGap = assetType === 'index' && !klineRows.length ? dh?.errors?.kline : '';
  const introRaw = isFundLike
    ? [profile?.ORG_NAME, profile?.['业绩比较基准'] ? `业绩比较基准：${profile['业绩比较基准']}` : ''].filter(Boolean).join(' · ')
    : assetType === 'index'
      ? `${name}（${symbol}） · ${indexGap || dh?.klineMeta?.historyNotice || (klineRows.length ? '可查看历史走势和区间回撤。' : '暂无已核验的历史行情。')}`
      : String(profile?.ORG_PROFILE || '').replace(/\s+/g, ' ').trim();
  const intro = introRaw.length > 260 ? `${introRaw.slice(0, 260).trimEnd()}…` : introRaw;

  const recentNews: F9FeedItem[] = news.slice(0, 6).map((row, idx) => ({
    id: String(row?.id || `f9-news-${idx}`),
    date: fmtShortDate(row?.published_at || row?.date),
    title: String(row?.title || row?.summary || '相关资讯').trim(),
    source: String(row?.publisher || row?.source || '').trim(),
    href: safeExternalHref(row?.url || row?.href || row?.source_url),
  }));

  const recentAnnouncements: F9FeedItem[] = announcements.slice(0, 6).map((row, idx) => ({
    id: String(row?.id || `f9-ann-${idx}`),
    date: fmtShortDate(row?.document_date || row?.published_at || row?.date),
    title: String(row?.title || '公司公告').trim(),
    source: String(row?.publisher || '公告').trim(),
    href: safeExternalHref(row?.url || row?.href),
  }));

  const labelTarget = name && symbol && name !== symbol ? `${name}（${symbol}）` : symbol || name;
  const aiPrompts: F9AiPrompt[] = isFundLike
    ? [
        {
          id: 'fund_holdings',
          title: '持仓与风格拆解',
          desc: '分析重仓股集中度、行业暴露与风格漂移',
          prompt: `请分析 ${labelTarget} 的最新重仓持仓结构、核心行业暴露与投资风格特征。`,
        },
        {
          id: 'fund_perf',
          title: '业绩与回撤评估',
          desc: '评估风险调整收益、最大回撤与牛熊适应性',
          prompt: `请评估 ${labelTarget} 的历史净值表现、回撤控制能力与当前阶段配置性价比。`,
        },
        {
          id: 'fund_benchmark',
          title: '跟踪标的景气度',
          desc: '结合所跟踪指数/赛道当前估值与景气周期',
          prompt: `请结合 ${labelTarget} 所跟踪标的或投资赛道的估值分位与景气度，给出配置建议。`,
        },
        {
          id: 'fund_peers',
          title: '同类产品与费率对比',
          desc: '对比同类 ETF/基金规模、费率与跟踪误差',
          prompt: `请将 ${labelTarget} 与同赛道主流 ETF/公募基金在费率、流动性与收益弹性上做横向对比。`,
        },
      ]
    : assetType === 'index'
      ? [
          {
            id: 'idx_valuation',
            title: '宏观与估值分位',
            desc: '拆解当前 ERP、PE/PB 分位与盈利预期',
            prompt: `请分析 ${labelTarget} 当前的估值分位、宏观流动性环境与盈利周期位置。`,
          },
          {
            id: 'idx_structure',
            title: '成分股与行业权重',
            desc: '梳理前十大权重股与核心行业驱动力',
            prompt: `请梳理 ${labelTarget} 的核心行业权重分布、龙头成分股盈利趋势与结构性驱动因素。`,
          },
          {
            id: 'idx_technical',
            title: '量价与趋势结构',
            desc: '结合 K 线趋势、均线排列与关键支撑阻力',
            prompt: `请结合近期量价走势分析 ${labelTarget} 的技术趋势、关键支撑阻力位与市场情绪。`,
          },
          {
            id: 'idx_global',
            title: '全球大类资产对比',
            desc: '与中美港核心指数及利率/商品联动对照',
            prompt: `请将 ${labelTarget} 与全球主要股指、美债利率及大宗商品做跨资产相对强弱对比。`,
          },
        ]
      : [
          {
            id: 'thesis',
            title: '投资逻辑拆解',
            desc: '梳理主业护城河、增长驱动与核心预期差',
            prompt: `请针对 ${labelTarget} 展开核心投资逻辑拆解：主营业务壁垒、行业景气与当前核心预期差是什么？`,
          },
          {
            id: 'earnings',
            title: '最新财报解读',
            desc: latestFinPeriod ? `拆解 ${latestFinPeriod} 营收、利润质量与 ROE 变化` : '拆解最新定期报告营收、利润质量与现金流',
            prompt: `请结合最新财务数据解读 ${labelTarget} 的财报质量：营收与归母净利趋势、盈利能力与潜在风险点。`,
          },
          {
            id: 'capital',
            title: '筹码与资金面',
            desc: '结合 K 线筹码分布、融资融券与资金流向',
            prompt: `请分析 ${labelTarget} 近期量价结构、筹码分布重心、融资融券及资金面变化。`,
          },
          {
            id: 'catalyst',
            title: '公告与研报汇总',
            desc: '聚合近期重要公告、事件催化与机构分歧',
            prompt: `请汇总 ${labelTarget} 近期重要公司公告、市场资讯与机构研报观点，提炼关键催化与风险。`,
          },
        ];

  const rawOperations = Array.isArray(dh?.operations) ? dh.operations : [];
  const operationsHighlights: F9OperationHighlight[] = [...rawOperations]
    .filter((r) => r && (r.MAINPOINT_CONTENT || r.KEYWORD || r.KEY_CLASSIF))
    .sort((a, b) => Number(String(b?.IS_POINT || '0') === '1') - Number(String(a?.IS_POINT || '0') === '1'))
    .slice(0, 4)
    .map((r) => {
      const content = String(r.MAINPOINT_CONTENT || '').replace(/\s+/g, ' ').trim();
      return {
        category: String(r.KEY_CLASSIF || '经营要点').trim(),
        keyword: String(r.KEYWORD || '').trim(),
        isPoint: String(r.IS_POINT || '0') === '1',
        snippet: content.length > 96 ? `${content.slice(0, 96).trimEnd()}…` : content,
      };
    });

  return {
    symbol,
    assetType,
    assetTypeBadge: ASSET_TYPE_BADGES[assetType] || '',
    name,
    price: fmtAssetPrice(closeNum),
    change: changeNum !== null ? `${changeNum > 0 ? '+' : ''}${fmtAssetPrice(changeNum)}` : '',
    changePct: fmtSigned(changePctNum, '%'),
    tone,
    marketStamp: overseas ? [market, quote?.currency || (assetType === 'stock' ? '币种待核' : '')].filter(Boolean).join(' ') : market,
    quoteStatus: stamp?.status || '',
    retired: Boolean(stamp?.retired),
    quoteDate: quoteDate !== '--' ? quoteDate : '',
    intro,
    operationsHighlights,
    latestFinPeriod,
    latestHoldingPeriod,
    fundTopHoldings,
    keyStats: keyStats.slice(0, 10),
    miniBars,
    profileRows,
    recentNews,
    recentAnnouncements,
    badges: {
      news: news.length || null,
      announcements: announcements.length || null,
      research: research.length || null,
      holdings: fundTopHoldings.length || null,
      distributions: fundDistributions.length || null,
    },
    aiPrompts: indexGap ? [] : aiPrompts,
  };
}

function escapeTooltipText(raw: unknown): string {
  return String(raw ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function readF9ChartPalette(host?: HTMLElement | null): F9ChartPalette {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const isDark = root?.dataset?.theme === 'dark';
  const fallback: F9ChartPalette = {
    text: isDark ? '#f4f4f5' : '#111114',
    muted: isDark ? '#8f8f9b' : '#6c6c78',
    line: isDark ? '#232329' : '#e6e6eb',
    surface: isDark ? '#141418' : '#ffffff',
    accent: isDark ? '#f4f4f5' : '#111114',
    up: isDark ? '#f87171' : '#dc2626',
    down: isDark ? '#34d399' : '#059669',
    info: isDark ? '#38bdf8' : '#0369a1',
  };
  try {
    const target = host || root;
    const styles = target && typeof window !== 'undefined' ? window.getComputedStyle?.(target) : null;
    if (!styles) return fallback;
    const pick = (k: string, fb: string) => styles.getPropertyValue(k).trim() || fb;
    return {
      text: pick('--text', fallback.text),
      muted: pick('--muted', fallback.muted),
      line: pick('--line', fallback.line),
      surface: pick('--surface', fallback.surface),
      accent: pick('--chart-s1', pick('--accent', fallback.accent)),
      up: pick('--market-up', pick('--color-up', fallback.up)),
      down: pick('--market-down', pick('--color-down', fallback.down)),
      info: pick('--chart-s2', pick('--color-info', fallback.info)),
    };
  } catch {
    return fallback;
  }
}

export function buildF9MarginChartOption(
  rawRows: Array<Record<string, any>> = [],
  palette: Partial<F9ChartPalette> = {},
): Record<string, unknown> {
  const p = { ...readF9ChartPalette(null), ...palette };
  const sorted = [...(Array.isArray(rawRows) ? rawRows : [])]
    .filter((r) => r && r.date)
    .sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const dates = sorted.map((r) => String(r.date).slice(0, 10));
  const balances = sorted.map((r) => toNum(r.financing_balance));
  const hasLendingBal = sorted.some((r) => toNum(r.securities_lending_balance) !== null);
  const lendings = sorted.map((r) => (hasLendingBal ? toNum(r.securities_lending_balance) : toNum(r.securities_lending_volume)));
  const maxBal = Math.max(0, ...balances.filter((v): v is number => v !== null));
  const useYi = maxBal >= 1e8;
  const balDiv = useYi ? 1e8 : 1e4;
  const balUnit = useYi ? '亿元' : '万元';
  const lendDiv = 1e4;
  const lendUnit = hasLendingBal ? '万元' : '万股';
  const lendName = hasLendingBal ? '融券余额' : '融券余量';

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 58, right: 64, top: 14, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: p.surface,
      borderColor: p.line,
      textStyle: { color: p.text, fontSize: 12 },
      formatter: (params: Array<{ dataIndex?: number }>) => {
        const idx = params?.[0]?.dataIndex;
        const row = idx !== undefined ? sorted[idx] : null;
        if (!row) return '';
        const buy = toNum(row.financing_buy);
        const repay = toNum(row.financing_repay);
        const net = buy !== null && repay !== null ? buy - repay : null;
        return [
          `<strong>${escapeTooltipText(String(row.date).slice(0, 10))}</strong>`,
          `融资余额：${escapeTooltipText(fmtAmount(row.financing_balance))}`,
          net !== null ? `融资净买入：${escapeTooltipText(fmtAmount(net, true))}` : '',
          `${lendName}：${escapeTooltipText(hasLendingBal ? fmtAmount(row.securities_lending_balance) : fmtShares(row.securities_lending_volume))}`,
        ]
          .filter(Boolean)
          .join('<br>');
      },
    },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisLine: { lineStyle: { color: p.line } },
      axisTick: { show: false },
      axisLabel: { color: p.muted, fontSize: 11, hideOverlap: true },
    },
    yAxis: [
      {
        type: 'value',
        name: lendUnit,
        nameTextStyle: { color: p.muted, fontSize: 10, padding: [0, 0, 0, 6] },
        position: 'left',
        scale: true,
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v: number) => Number(v).toFixed(Math.abs(v) >= 100 ? 0 : 1) },
        splitLine: { lineStyle: { color: p.line } },
      },
      {
        type: 'value',
        name: balUnit,
        nameTextStyle: { color: p.muted, fontSize: 10, padding: [0, 6, 0, 0] },
        position: 'right',
        scale: true,
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v: number) => Number(v).toFixed(useYi ? 2 : 0) },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: `${lendName}(左轴)`,
        type: 'line',
        yAxisIndex: 0,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: 1.6, color: p.down },
        itemStyle: { color: p.down },
        data: lendings.map((v) => (v !== null ? Number((v / lendDiv).toFixed(3)) : null)),
      },
      {
        name: '融资余额(右轴)',
        type: 'line',
        yAxisIndex: 1,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: 1.8, color: p.up },
        itemStyle: { color: p.up },
        data: balances.map((v) => (v !== null ? Number((v / balDiv).toFixed(4)) : null)),
      },
    ],
  };
}

export function buildF9FinancialsChartOption(
  rawRows: Array<Record<string, any>> = [],
  palette: Partial<F9ChartPalette> = {},
  periodFilter: F9FinPeriodId = 'all',
): Record<string, unknown> {
  const p = { ...readF9ChartPalette(null), ...palette };
  const filtered = filterFinancialRows(rawRows, periodFilter).slice(0, 20);
  const sorted = [...filtered].reverse();
  const labels = sorted.map((r) => r.overseasAnnual ? fmtDate(r.report_date) : shortPeriodLabel(r?.REPORTDATE || r?.report_date));
  const revs = sorted.map((r) => toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue));
  const nps = sorted.map((r) => toNum(r?.PARENT_NETPROFIT ?? r?.net_profit));
  const roes = sorted.map((r) => toNum(r?.WEIGHTAVG_ROE ?? r?.roe));
  const maxMoney = Math.max(0, ...revs.map((v) => Math.abs(v || 0)), ...nps.map((v) => Math.abs(v || 0)));
  const useYi = maxMoney >= 1e8;
  const div = useYi ? 1e8 : 1e4;
  const overseas = sorted.some((r) => r.overseasAnnual);
  const profitLabel = overseas ? '净利润' : '归母净利润';
  const unit = overseas ? (useYi ? '亿（原值）' : '万（原值）') : useYi ? '亿元' : '万元';

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 54, right: 48, top: 24, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: p.surface,
      borderColor: p.line,
      textStyle: { color: p.text, fontSize: 12 },
      formatter: (params: Array<{ dataIndex?: number }>) => {
        const idx = params?.[0]?.dataIndex;
        const row = idx !== undefined ? sorted[idx] : null;
        if (!row) return '';
        const rev = toNum(row?.TOTAL_OPERATE_INCOME ?? row?.revenue);
        const np = toNum(row?.PARENT_NETPROFIT ?? row?.net_profit);
        const roe = toNum(row?.WEIGHTAVG_ROE ?? row?.roe);
        const margin = rev && np !== null ? `${((np / rev) * 100).toFixed(2)}%` : '--';
        return [
          `<strong>${escapeTooltipText(fmtDate(row?.REPORTDATE || row?.report_date))}</strong>`,
          `营业总收入：${escapeTooltipText(fmtReportAmount(rev, overseas))}`,
          `${profitLabel}：${escapeTooltipText(fmtReportAmount(np, overseas))}`,
          `净利率：${margin}`,
          `加权 ROE：${escapeTooltipText(fmtPct(roe))}`,
        ].join('<br>');
      },
    },
    xAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: p.line } },
      axisTick: { show: false },
      axisLabel: { color: p.muted, fontSize: 11, hideOverlap: true },
    },
    yAxis: [
      {
        type: 'value',
        name: unit,
        nameTextStyle: { color: p.muted, fontSize: 10 },
        position: 'left',
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v: number) => Number(v).toFixed(Math.abs(v) >= 100 ? 0 : 1) },
        splitLine: { lineStyle: { color: p.line } },
      },
      {
        type: 'value',
        name: 'ROE%',
        nameTextStyle: { color: p.muted, fontSize: 10 },
        position: 'right',
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v: number) => `${Number(v).toFixed(0)}%` },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '营业总收入',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 16,
        itemStyle: { color: p.accent, borderRadius: [2, 2, 0, 0] },
        data: revs.map((v) => (v !== null ? Number((v / div).toFixed(2)) : null)),
      },
      {
        name: profitLabel,
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 16,
        itemStyle: { color: p.up, borderRadius: [2, 2, 0, 0] },
        data: nps.map((v) => (v !== null ? Number((v / div).toFixed(2)) : null)),
      },
      {
        name: '加权 ROE',
        type: 'line',
        yAxisIndex: 1,
        smooth: false,
        symbol: 'circle',
        symbolSize: 5,
        lineStyle: { width: 1.8, color: p.info },
        itemStyle: { color: p.info },
        data: roes.map((v) => (v !== null ? Number(v.toFixed(2)) : null)),
      },
    ],
  };
}
