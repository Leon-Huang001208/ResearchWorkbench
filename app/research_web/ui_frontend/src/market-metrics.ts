export type AnyRow = Record<string, any>;

export const STAGE_NAMES: Record<number, string> = {
  1: '货币衰退',
  2: '信用扩张',
  3: '增长复苏',
  4: '信用退潮',
  5: '货币收紧',
  6: '货币扩张',
};

export const MARKET_GROUP_META = [
  { id: 'CN', label: 'A 股' },
  { id: 'HK', label: '港股' },
  { id: 'US', label: '美股' },
] as const;

export const PERIOD_LABELS: Record<string, string> = {
  today: '今日',
  '5d': '5日',
  '10d': '10日',
};

export const SCOPE_OPTIONS = [
  { id: 'all', label: '全A' },
  { id: 'sh', label: '上证' },
  { id: 'sz', label: '深证' },
  { id: 'bj', label: '北交' },
  { id: 'cyb', label: '创业' },
  { id: 'kcb', label: '科创' },
] as const;

export const SCALE_BAROMETER_INDICES = [
  { code: '000016.SH', label: '上证50', slot: 1 },
  { code: '000300.SH', label: '沪深300', slot: 2 },
  { code: '000905.SH', label: '中证500', slot: 3 },
  { code: '000852.SH', label: '中证1000', slot: 4 },
  { code: '399006.SZ', label: '创业板指', slot: 5 },
  { code: '000688.SH', label: '科创50', slot: 6 },
] as const;

export const CROSS_ASSET_ETFS = [
  { code: '518880.SH', label: '黄金ETF' },
  { code: '511090.SH', label: '30年国债ETF' },
  { code: '512400.SH', label: '有色ETF' },
  { code: '159981.SZ', label: '能化ETF' },
  { code: '510880.SH', label: '红利ETF' },
] as const;

export interface TurnoverComparison {
  deltaAmount: number | null;
  deltaPct: number | null;
  estimatedFullDayAmount: number | null;
  isIntradayEstimate: boolean;
  elapsedRatio: number | null;
}

export function toNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function toneOf(v: unknown): 'up' | 'down' | 'flat' {
  const n = toNum(v);
  if (n === null || n === 0) return 'flat';
  return n > 0 ? 'up' : 'down';
}

export function fmtPrice(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === null) return '—';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtSignedPct(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`;
}

export function fmtSignedNum(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}`;
}

export function fmtMoney(v: unknown, { signed = false } = {}): string {
  const n = toNum(v);
  if (n === null) return '—';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e12) return `${sign}${(abs / 1e12).toFixed(2)}万亿`;
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(abs >= 1e10 ? 1 : 2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1)}万`;
  return `${sign}${abs.toFixed(0)}`;
}

export function fmtYmd(raw: unknown): string {
  const s = String(raw || '').trim();
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  return s || '—';
}

export function beijingTodayYmd(offsetDays = 0): string {
  const target = offsetDays ? new Date(Date.now() + offsetDays * 86400000) : new Date();
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Shanghai',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(target);
  } catch {
    return target.toISOString().slice(0, 10);
  }
}

export function cleanSecurityName(raw: unknown): string {
  return String(raw || '')
    .replace(/\u3000/g, ' ')
    .replace(/([\u4e00-\u9fff])\s+([\u4e00-\u9fff])/g, '$1$2')
    .replace(/\s+/g, ' ')
    .trim();
}

export function isStName(name: unknown): boolean {
  return /^(?:\*?ST|S\*?ST|退市)/i.test(cleanSecurityName(name));
}

export function extractCode6(rowOrSym: unknown): string {
  const raw =
    typeof rowOrSym === 'string'
      ? rowOrSym
      : String((rowOrSym as AnyRow)?.asset || (rowOrSym as AnyRow)?.symbol || (rowOrSym as AnyRow)?.code || '');
  const m = raw.trim().match(/(\d{6})/);
  return m ? m[1] : raw.trim().toUpperCase();
}

export function normalizeSymbol(rowOrSym: AnyRow | string): string {
  const raw = (
    typeof rowOrSym === 'string'
      ? rowOrSym
      : String(rowOrSym?.asset || rowOrSym?.symbol || rowOrSym?.code || '')
  )
    .trim()
    .toUpperCase();
  if (!raw) return '';
  if (raw.includes('.')) {
    const hk = raw.match(/^0*(\d{1,5})\.HK$/);
    if (hk) return `${hk[1].padStart(5, '0')}.HK`;
    return raw;
  }
  const c6 = extractCode6(raw);
  if (!/^\d{6}$/.test(c6)) return raw;
  const mkt =
    c6.startsWith('6')
      ? 'SH'
      : c6.startsWith('8') || c6.startsWith('4') || c6.startsWith('92')
        ? 'BJ'
        : 'SZ';
  return `${c6}.${mkt}`;
}

export function assetHref(symbol: string, type: 'stock' | 'index' | 'etf'): string {
  const params = new URLSearchParams({ view: 'overview', asset: symbol.trim().toUpperCase(), asset_type: type });
  return `#/assets?${params}`;
}

export function indexTargetHref(item: AnyRow): string {
  const code = String(item?.code || item?.asset || item?.index_id || '').trim();
  if (!code) return '#/assets?tab=stocks';
  return assetHref(code, 'index');
}

export function filterQuotesByScope(quoteRows: AnyRow[], scope = 'all'): AnyRow[] {
  if (!Array.isArray(quoteRows) || !quoteRows.length) return [];
  if (!scope || scope === 'all') return quoteRows;
  return quoteRows.filter((r) => {
    if (!r || typeof r !== 'object') return false;
    const sym = normalizeSymbol(r);
    const c6 = extractCode6(sym);
    const ex = String(r.exchange || '').toUpperCase() || (sym.endsWith('.SH') ? 'SH' : sym.endsWith('.BJ') ? 'BJ' : 'SZ');
    if (scope === 'sh') return ex === 'SH';
    if (scope === 'sz') return ex === 'SZ';
    if (scope === 'bj') return ex === 'BJ' || c6.startsWith('8') || c6.startsWith('4') || c6.startsWith('92');
    if (scope === 'cyb') return c6.startsWith('300') || c6.startsWith('301');
    if (scope === 'kcb') return c6.startsWith('688') || c6.startsWith('689');
    return true;
  });
}

export function computeMarketBreadth(quoteRows: AnyRow[], limitUpRows: AnyRow[] = []) {
  let up = 0;
  let down = 0;
  let flat = 0;
  let limitUp = 0;
  let limitDown = 0;
  let totalAmount = 0;
  const pcts: number[] = [];
  const validRows: Array<{
    symbol: string;
    name: string;
    price: number;
    changePct: number;
    amount: number | null;
    turnoverPct: number | null;
  }> = [];
  const bins = [
    { label: '跌停', min: -Infinity, max: -9.85, count: 0, tone: 'down' as const },
    { label: '-7~-10', min: -9.85, max: -7, count: 0, tone: 'down' as const },
    { label: '-5~-7', min: -7, max: -5, count: 0, tone: 'down' as const },
    { label: '-3~-5', min: -5, max: -3, count: 0, tone: 'down' as const },
    { label: '-1~-3', min: -3, max: -1, count: 0, tone: 'down' as const },
    { label: '-1~0', min: -1, max: 0, count: 0, tone: 'down' as const },
    { label: '0~1', min: 0, max: 1, count: 0, tone: 'up' as const },
    { label: '1~3', min: 1, max: 3, count: 0, tone: 'up' as const },
    { label: '3~5', min: 3, max: 5, count: 0, tone: 'up' as const },
    { label: '5~7', min: 5, max: 7, count: 0, tone: 'up' as const },
    { label: '7~10', min: 7, max: 9.85, count: 0, tone: 'up' as const },
    { label: '涨停', min: 9.85, max: Infinity, count: 0, tone: 'up' as const },
  ];

  for (const r of Array.isArray(quoteRows) ? quoteRows : []) {
    if (!r || typeof r !== 'object') continue;
    const status = String(r.trade_status || '').toLowerCase();
    if (status === 'suspended' || status === 'unlisted' || status === 'delisted') continue;
    const amt = toNum(r.amount);
    if (amt !== null && amt > 0) totalAmount += amt;
    const px = toNum(r.price);
    const pct = toNum(r.change_pct);
    if (px === null || px <= 0 || pct === null) continue;
    pcts.push(pct);
    if (pct > 0) up += 1;
    else if (pct < 0) down += 1;
    else flat += 1;

    const lu = toNum(r.limit_up_price);
    const ld = toNum(r.limit_down_price);
    const isLu = (px !== null && lu !== null && lu > 0 && px >= lu - 0.005) || pct >= 9.85;
    const isLd = (px !== null && ld !== null && ld > 0 && px <= ld + 0.005) || pct <= -9.85;
    if (isLu) limitUp += 1;
    if (isLd) limitDown += 1;

    if (isLd) bins[0].count += 1;
    else if (isLu) bins[bins.length - 1].count += 1;
    else {
      for (let i = 1; i < bins.length - 1; i += 1) {
        if (pct >= bins[i].min && pct < bins[i].max) {
          bins[i].count += 1;
          break;
        }
      }
    }
    const sym = String(r.asset || r.symbol || r.code || '').trim();
    if (sym && px !== null && px > 0) {
      validRows.push({
        symbol: sym,
        name: cleanSecurityName(r.name || sym),
        price: px,
        changePct: pct,
        amount: amt,
        turnoverPct: toNum(r.turnover_rate_pct),
      });
    }
  }

  pcts.sort((a, b) => a - b);
  const medianPct = pcts.length ? pcts[Math.floor(pcts.length / 2)] : null;
  const totalValid = up + down + flat;
  const sortedByPct = [...validRows].sort((a, b) => b.changePct - a.changePct);
  const gainers = sortedByPct.slice(0, 10);
  const losers = sortedByPct.slice(-10).reverse();
  return {
    up,
    down,
    flat,
    totalValid,
    limitUp: Array.isArray(limitUpRows) && limitUpRows.length ? limitUpRows.length : limitUp,
    limitDown,
    totalAmount,
    medianPct,
    bins,
    gainers,
    losers,
  };
}

// Front-loaded A-share intraday cumulative volume profile (240 trading minutes: 09:30-11:30 & 13:00-15:00).
const INTRADAY_VOLUME_KNOTS: ReadonlyArray<readonly [number, number]> = [
  [0, 0.0],
  [5, 0.07],
  [15, 0.16],
  [30, 0.27],
  [60, 0.41],
  [120, 0.58],
  [150, 0.67],
  [180, 0.76],
  [210, 0.86],
  [235, 0.96],
  [240, 1.0],
];

function interpolateElapsedVolumeRatio(elapsedMinutes: number): number {
  const m = Math.max(0, Math.min(240, elapsedMinutes));
  for (let i = 1; i < INTRADAY_VOLUME_KNOTS.length; i += 1) {
    const [m0, r0] = INTRADAY_VOLUME_KNOTS[i - 1];
    const [m1, r1] = INTRADAY_VOLUME_KNOTS[i];
    if (m <= m1) {
      const t = m1 > m0 ? (m - m0) / (m1 - m0) : 0;
      const ratio = r0 + t * (r1 - r0);
      return Math.max(0.06, Math.min(0.98, ratio));
    }
  }
  return 0.98;
}

function getBeijingTradingElapsedMinutes(now: Date): number | null {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Shanghai',
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(now);
    const wd = parts.find((p) => p.type === 'weekday')?.value || '';
    if (wd === 'Sat' || wd === 'Sun') return null;
    const hh = Number(parts.find((p) => p.type === 'hour')?.value || 0);
    const mm = Number(parts.find((p) => p.type === 'minute')?.value || 0);
    const mins = (hh === 24 ? 0 : hh) * 60 + mm;
    // Active intraday estimation windows: 09:35-11:30 & 13:00-14:55 Beijing time.
    if (mins >= 9 * 60 + 35 && mins <= 11 * 60 + 30) {
      return mins - (9 * 60 + 30);
    }
    if (mins >= 13 * 60 && mins <= 14 * 60 + 55) {
      return 120 + (mins - 13 * 60);
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * Compute turnover delta vs previous session and honest intraday full-day estimate.
 * Never fabricates estimates outside 09:35-11:30 / 13:00-14:55 Beijing Mon-Fri or on previous-session fallback.
 */
export function computeTurnoverComparison(
  totalAmount: number,
  prevTotalAmount: number | null,
  now: Date = new Date(),
  isPreviousSession = false,
): TurnoverComparison {
  const cur = toNum(totalAmount);
  const prev = toNum(prevTotalAmount);
  const hasCur = cur !== null && cur > 0;
  const hasPrev = prev !== null && prev > 0;

  const deltaAmount = hasCur && hasPrev ? cur - prev : null;
  const deltaPct = hasCur && hasPrev ? ((cur - prev) / prev) * 100 : null;

  if (!hasCur || isPreviousSession) {
    return {
      deltaAmount,
      deltaPct,
      estimatedFullDayAmount: null,
      isIntradayEstimate: false,
      elapsedRatio: null,
    };
  }

  const elapsedMinutes = getBeijingTradingElapsedMinutes(now);
  if (elapsedMinutes === null) {
    return {
      deltaAmount,
      deltaPct,
      estimatedFullDayAmount: null,
      isIntradayEstimate: false,
      elapsedRatio: null,
    };
  }

  const elapsedRatio = interpolateElapsedVolumeRatio(elapsedMinutes);
  return {
    deltaAmount,
    deltaPct,
    estimatedFullDayAmount: cur / elapsedRatio,
    isIntradayEstimate: true,
    elapsedRatio,
  };
}

export function heatBucket(val: unknown, maxAbs = 5): number {
  const n = toNum(val);
  if (n === null || Math.abs(n) < 0.05) return 0;
  const r = Math.min(1, Math.abs(n) / Math.max(0.5, maxAbs));
  if (r < 0.25) return 1;
  if (r < 0.55) return 2;
  if (r < 0.82) return 3;
  return 4;
}

export function computeSquarifiedTreemap<T extends { weight?: number }>(
  items: T[],
  width = 100,
  height = 100,
): Array<T & { x: number; y: number; w: number; h: number }> {
  const valid = (Array.isArray(items) ? items : [])
    .filter((it) => it && toNum(it.weight) !== null && Number(it.weight) > 0)
    .sort((a, b) => Number(b.weight) - Number(a.weight));
  if (!valid.length || width <= 0 || height <= 0) return [];
  const totalW = valid.reduce((s, it) => s + Number(it.weight), 0);
  const scale = (width * height) / totalW;
  const scaled = valid.map((it) => ({ ...it, _area: Number(it.weight) * scale }));
  const result: Array<T & { x: number; y: number; w: number; h: number }> = [];
  let rx = 0;
  let ry = 0;
  let rw = width;
  let rh = height;
  let idx = 0;

  const worst = (row: Array<{ _area: number }>, side: number) => {
    const sum = row.reduce((s, r) => s + r._area, 0);
    if (sum <= 0 || side <= 0) return Infinity;
    let hi = 0;
    let lo = Infinity;
    for (const r of row) {
      if (r._area > hi) hi = r._area;
      if (r._area < lo) lo = r._area;
    }
    const s2 = side * side;
    const sum2 = sum * sum;
    return Math.max((s2 * hi) / sum2, sum2 / (s2 * lo));
  };

  while (idx < scaled.length && rw > 1e-6 && rh > 1e-6) {
    const horizontal = rw >= rh;
    const side = horizontal ? rh : rw;
    const row = [scaled[idx++]];
    let currWorst = worst(row, side);
    while (idx < scaled.length) {
      const next = scaled[idx];
      const test = [...row, next];
      const nextWorst = worst(test, side);
      if (nextWorst <= currWorst) {
        row.push(next);
        currWorst = nextWorst;
        idx += 1;
      } else {
        break;
      }
    }
    const rowSum = row.reduce((s, r) => s + r._area, 0);
    const thick = side > 0 ? rowSum / side : 0;
    let cursor = 0;
    for (const item of row) {
      const len = thick > 0 ? item._area / thick : 0;
      if (horizontal) {
        result.push({ ...item, x: rx, y: ry + cursor, w: thick, h: len });
      } else {
        result.push({ ...item, x: rx + cursor, y: ry, w: len, h: thick });
      }
      cursor += len;
    }
    if (horizontal) {
      rx += thick;
      rw = Math.max(0, rw - thick);
    } else {
      ry += thick;
      rh = Math.max(0, rh - thick);
    }
  }
  return result;
}

export function normalizeIndexSeries(rows: AnyRow[] = []) {
  const out: Array<{ date: string; close: number }> = [];
  for (const r of Array.isArray(rows) ? rows : []) {
    if (!r || typeof r !== 'object') continue;
    const date = String(r.date || r['时间'] || r.trade_date || '').slice(0, 10);
    const close = toNum(r.close ?? r['收盘价']);
    if (!date || close === null || close <= 0) continue;
    out.push({ date, close });
  }
  out.sort((a, b) => a.date.localeCompare(b.date));
  return out;
}

export interface RankingFilterOptions {
  scope?: string;
  excludeSt?: boolean;
  excludeNew?: boolean;
  minAmount?: number;
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet?: Set<string> | null;
  focusOnly?: boolean;
  now?: Date;
}

function parseListingDateMs(raw: unknown): number | null {
  const s = String(raw || '').trim();
  if (!s) return null;
  let iso = '';
  if (/^\d{8}$/.test(s)) {
    iso = `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
  } else if (/^\d{4}-\d{2}-\d{2}/.test(s)) {
    iso = s.slice(0, 10);
  } else {
    return null;
  }
  const ms = Date.parse(`${iso}T00:00:00Z`);
  return Number.isFinite(ms) ? ms : null;
}

function isWatchedSymbol(watchedSet: Set<string> | null | undefined, symbol: string): boolean {
  if (!watchedSet || !(watchedSet instanceof Set) || !watchedSet.size || !symbol) return false;
  for (const key of symbolLookupCandidates(symbol)) {
    if (watchedSet.has(key)) return true;
  }
  return false;
}

/**
 * Filter A-share ranking quotes by scope, ST flag, new-listing (<60d) flag, min CNY amount, and holdings/watchlist focus.
 */
export function filterRankingQuotes(
  quoteRows: AnyRow[],
  {
    scope = 'all',
    excludeSt = false,
    excludeNew = false,
    minAmount = 0,
    holdingsBySymbol = null,
    watchedSet = null,
    focusOnly = false,
    now = new Date(),
  }: RankingFilterOptions = {},
): AnyRow[] {
  const scoped = filterQuotesByScope(quoteRows, scope);
  if (!scoped.length) return [];
  const floorAmt = toNum(minAmount) ?? 0;
  const todayIso = (() => {
    try {
      return new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Shanghai',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
      }).format(now);
    } catch {
      return now.toISOString().slice(0, 10);
    }
  })();
  const todayMs = Date.parse(`${todayIso}T00:00:00Z`);
  const sixtyDaysMs = 60 * 86400000;

  return scoped.filter((r) => {
    if (!r || typeof r !== 'object') return false;
    const status = String(r.trade_status || '').toLowerCase();
    if (status === 'suspended' || status === 'unlisted' || status === 'delisted') return false;
    const price = toNum(r.price);
    if (price === null || price <= 0) return false;
    const symbol = normalizeSymbol(r);
    if (!symbol) return false;
    const name = cleanSecurityName(r.name || symbol);
    if (excludeSt && isStName(name)) return false;
    if (excludeNew) {
      const listMs = parseListingDateMs(r.listing_date ?? r.list_date ?? r.ipo_date);
      if (listMs !== null && Number.isFinite(todayMs) && todayMs - listMs >= 0 && todayMs - listMs < sixtyDaysMs) {
        return false;
      }
    }
    if (floorAmt > 0) {
      const amt = toNum(r.amount);
      if (amt === null || amt < floorAmt) return false;
    }
    if (focusOnly) {
      const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, symbol));
      const isWatched = isWatchedSymbol(watchedSet, symbol);
      if (!isHolding && !isWatched) return false;
    }
    return true;
  });
}

export function computeRankingPanels(
  quoteRows: AnyRow[],
  {
    scope = 'all',
    excludeSt = false,
    excludeNew = false,
    minAmount = 0,
    holdingsBySymbol = null,
    watchedSet = null,
    focusOnly = false,
    limit = 10,
  }: RankingFilterOptions & { limit?: number } = {},
) {
  const scoped = filterRankingQuotes(quoteRows, {
    scope,
    excludeSt,
    excludeNew,
    minAmount,
    holdingsBySymbol,
    watchedSet,
    focusOnly,
  });
  const valid: Array<{
    symbol: string;
    code6: string;
    name: string;
    price: number;
    changePct: number | null;
    change5mPct: number | null;
    turnoverPct: number | null;
    amount: number | null;
    amplitudePct: number | null;
    volumeRatio: number | null;
    change60dPct: number | null;
    totalMv: number | null;
  }> = [];

  for (const r of scoped) {
    const price = toNum(r.price);
    if (price === null || price <= 0) continue;
    const symbol = normalizeSymbol(r);
    if (!symbol) continue;
    const name = cleanSecurityName(r.name || symbol);
    valid.push({
      symbol,
      code6: extractCode6(symbol),
      name,
      price,
      changePct: toNum(r.change_pct),
      change5mPct: toNum(r.change_5m_pct),
      turnoverPct: toNum(r.turnover_rate_pct),
      amount: toNum(r.amount),
      amplitudePct: toNum(r.amplitude_pct),
      volumeRatio: toNum(r.volume_ratio),
      change60dPct: toNum(r.change_60d_pct),
      totalMv: toNum(r.total_market_cap),
    });
  }

  const pickTop = (
    field: keyof (typeof valid)[number],
    {
      asc = false,
      predicate = () => true,
      fmt,
      toneOfRow,
    }: {
      asc?: boolean;
      predicate?: (r: (typeof valid)[number]) => boolean;
      fmt: (v: number) => string;
      toneOfRow: (r: (typeof valid)[number]) => 'up' | 'down' | 'flat';
    },
  ) => {
    const rows = valid
      .filter((r) => toNum(r[field]) !== null && predicate(r))
      .sort((a, b) => (asc ? Number(a[field]) - Number(b[field]) : Number(b[field]) - Number(a[field])))
      .slice(0, limit);
    const maxAbs = Math.max(0.01, ...rows.map((r) => Math.abs(Number(r[field]) || 0)));
    return rows.map((r) => ({
      ...r,
      metricText: fmt(Number(r[field])),
      metricTone: toneOfRow(r),
      relPct: Math.max(8, Math.min(100, Math.round((Math.abs(Number(r[field]) || 0) / maxAbs) * 100))),
    }));
  };

  return [
    { id: 'gainers', title: '涨幅', colLabel: '涨幅', showPct: false, rows: pickTop('changePct', { fmt: (v) => fmtSignedPct(v), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'speed_up', title: '5分钟涨', colLabel: '5分钟', showPct: false, rows: pickTop('change5mPct', { predicate: (r) => (r.change5mPct ?? 0) > 0, fmt: (v) => fmtSignedPct(v), toneOfRow: () => 'up' }) },
    { id: 'turnover', title: '换手率', colLabel: '换手', showPct: true, rows: pickTop('turnoverPct', { predicate: (r) => (r.turnoverPct ?? 0) > 0, fmt: (v) => `${v.toFixed(2)}%`, toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'losers', title: '跌幅', colLabel: '跌幅', showPct: false, rows: pickTop('changePct', { asc: true, fmt: (v) => fmtSignedPct(v), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'speed_down', title: '5分钟跌', colLabel: '5分钟', showPct: false, rows: pickTop('change5mPct', { asc: true, predicate: (r) => (r.change5mPct ?? 0) < 0, fmt: (v) => fmtSignedPct(v), toneOfRow: () => 'down' }) },
    { id: 'amount', title: '成交额', colLabel: '成交额', showPct: true, rows: pickTop('amount', { predicate: (r) => (r.amount ?? 0) > 0, fmt: (v) => fmtMoney(v), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'amplitude', title: '振幅', colLabel: '振幅', showPct: true, rows: pickTop('amplitudePct', { predicate: (r) => (r.amplitudePct ?? 0) > 0, fmt: (v) => `${v.toFixed(2)}%`, toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'vol_ratio', title: '量比', colLabel: '量比', showPct: true, rows: pickTop('volumeRatio', { predicate: (r) => (r.volumeRatio ?? 0) > 0, fmt: (v) => v.toFixed(2), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'gain_60d', title: '60日涨', colLabel: '60日', showPct: false, rows: pickTop('change60dPct', { fmt: (v) => fmtSignedPct(v), toneOfRow: (r) => toneOf(r.change60dPct) }) },
  ];
}

function symbolLookupCandidates(symbol: string): string[] {
  const raw = String(symbol || '').trim();
  if (!raw) return [];
  const upper = raw.toUpperCase();
  const norm = normalizeSymbol(upper);
  const out = new Set<string>([raw, upper, norm]);
  const c6 = extractCode6(upper);
  if (/^\d{6}$/.test(c6)) {
    out.add(c6);
    out.add(normalizeSymbol(c6));
  }
  const hkMatch = upper.match(/^0*(\d{1,5})\.HK$/);
  if (hkMatch) {
    out.add(`${hkMatch[1].padStart(5, '0')}.HK`);
    out.add(`${hkMatch[1]}.HK`);
  }
  return Array.from(out).filter(Boolean);
}

/** Deterministic lookup in a symbol-keyed map (checks exact, normalized symbol, 6-digit code, HK zero-padded). */
export function matchSymbolRecord<T>(
  map: Record<string, T> | null | undefined,
  symbol: string,
): T | null {
  if (!map || typeof map !== 'object' || !symbol) return null;
  for (const key of symbolLookupCandidates(symbol)) {
    if (Object.prototype.hasOwnProperty.call(map, key) && map[key] !== undefined && map[key] !== null) {
      return map[key];
    }
  }
  return null;
}

function symbolTokenMatches(candidateSet: Set<string>, code6: string, rawToken: unknown): boolean {
  const s = String(rawToken || '').trim().toUpperCase();
  if (!s) return false;
  if (candidateSet.has(s)) return true;
  const norm = normalizeSymbol(s);
  if (norm && candidateSet.has(norm)) return true;
  if (code6 && /^\d{6}$/.test(code6)) {
    const tokenCode6 = extractCode6(s);
    if (/^\d{6}$/.test(tokenCode6) && tokenCode6 === code6) return true;
  }
  const hkMatch = s.match(/^0*(\d{1,5})\.HK$/);
  if (hkMatch && candidateSet.has(`${hkMatch[1].padStart(5, '0')}.HK`)) return true;
  return false;
}

/**
 * Deterministic Logic OS theme matching for a symbol (checks explicit entities, symbols, anchors, nodes, keywords).
 * Never guesses from free-form prose.
 */
export function matchLogicThemesForSymbol(
  themes: AnyRow[] | null | undefined,
  symbol: string,
  name = '',
): AnyRow[] {
  if (!Array.isArray(themes) || !themes.length || !symbol) return [];
  const candidates = symbolLookupCandidates(symbol);
  if (!candidates.length) return [];
  const candidateSet = new Set(candidates.map((c) => c.toUpperCase()));
  const code6 = extractCode6(symbol);
  const validCode6 = /^\d{6}$/.test(code6) ? code6 : '';
  const cleanNameUpper = cleanSecurityName(name).toUpperCase();

  const seen = new Set<string>();
  const matched: AnyRow[] = [];

  for (const theme of themes) {
    if (!theme || typeof theme !== 'object') continue;
    if (theme.archived === true || theme.archived === 1) continue;

    let hit = false;

    // 1. Explicit entities list (strings or { symbol, code, asset })
    if (Array.isArray(theme.entities)) {
      for (const ent of theme.entities) {
        if (typeof ent === 'string') {
          if (symbolTokenMatches(candidateSet, validCode6, ent)) {
            hit = true;
            break;
          }
        } else if (ent && typeof ent === 'object') {
          const tok = ent.symbol || ent.asset || ent.code;
          if (tok && symbolTokenMatches(candidateSet, validCode6, tok)) {
            hit = true;
            break;
          }
        }
      }
    }

    // 2. Explicit symbol lists
    if (!hit) {
      for (const field of ['symbols', 'linked_symbols', 'watchlist_symbols'] as const) {
        const list = theme[field];
        if (!Array.isArray(list)) continue;
        if (list.some((tok) => symbolTokenMatches(candidateSet, validCode6, tok))) {
          hit = true;
          break;
        }
      }
    }

    // 3. Explicit global anchors
    if (!hit && Array.isArray(theme.global_anchors)) {
      for (const anchor of theme.global_anchors) {
        const tok = typeof anchor === 'string' ? anchor : anchor?.symbol || anchor?.code || anchor?.asset;
        if (tok && symbolTokenMatches(candidateSet, validCode6, tok)) {
          hit = true;
          break;
        }
      }
    }

    // 4. Chain / node explicit symbol lists
    if (!hit) {
      for (const field of ['nodes', 'chain'] as const) {
        const nodes = theme[field];
        if (!Array.isArray(nodes)) continue;
        for (const node of nodes) {
          if (!node || typeof node !== 'object') continue;
          for (const subField of ['symbols', 'entities', 'tickers', 'stocks'] as const) {
            const sub = node[subField];
            if (!Array.isArray(sub)) continue;
            if (
              sub.some((item) =>
                symbolTokenMatches(
                  candidateSet,
                  validCode6,
                  typeof item === 'string' ? item : item?.symbol || item?.code || item?.asset,
                ),
              )
            ) {
              hit = true;
              break;
            }
          }
          if (hit) break;
        }
        if (hit) break;
      }
    }

    // 5. Explicit keywords (>= 2 chars) against symbol tokens or exact security name inclusion
    if (!hit && Array.isArray(theme.keywords)) {
      for (const rawKw of theme.keywords) {
        const kw = String(rawKw || '').trim();
        if (kw.length < 2) continue;
        if (symbolTokenMatches(candidateSet, validCode6, kw)) {
          hit = true;
          break;
        }
        if (cleanNameUpper && cleanNameUpper.includes(kw.toUpperCase())) {
          hit = true;
          break;
        }
      }
    }

    if (hit) {
      const dedupeKey = String(theme.slug || theme.id || theme.name || matched.length);
      if (!seen.has(dedupeKey)) {
        seen.add(dedupeKey);
        matched.push(theme);
      }
    }
  }

  return matched;
}

// ============================================================================
// Phase 2: Multi-Pool Sentiment Normalizers, Formulas, Overseas Pools & Sector Theme Matching
// ============================================================================

export interface BrokenLimitRow {
  symbol: string;
  code: string;
  name: string;
  price: number | null;
  changePct: number | null;
  highPct: number | null;
  brokenCount: number;
  firstSeal: string;
  amount: number | null;
  turnoverPct: number | null;
  industry: string;
  isSt: boolean;
}

export interface LimitDownRow {
  symbol: string;
  code: string;
  name: string;
  price: number | null;
  changePct: number | null;
  streak: number;
  openCount: number;
  sealFund: number | null;
  amount: number | null;
  turnoverPct: number | null;
  industry: string;
  isSt: boolean;
}

export interface PrevLimitUpRow {
  symbol: string;
  code: string;
  name: string;
  price: number | null;
  changePct: number | null;
  openPct: number | null;
  prevStreak: number;
  isPromoted: boolean;
  industry: string;
  amount: number | null;
  turnoverPct: number | null;
}

export interface DailyBillboardRow {
  symbol: string;
  code: string;
  name: string;
  tradeDate: string;
  close: number | null;
  changePct: number | null;
  reason: string;
  explain?: string;
  netBuy: number | null;
  buyAmount: number | null;
  sellAmount: number | null;
  turnoverPct: number | null;
  instNetBuy: number | null;
}

export interface SentimentPromotionRate {
  label: string;
  fromStreak: number;
  promoted: number;
  prevTotal: number;
  ratePct: number | null;
}

export interface IndustryLimitUpStat {
  count: number;
  leader: {
    symbol: string;
    name: string;
    streak: number;
    changePct: number | null;
  } | null;
}

export interface SentimentSummary {
  limitUpCount: number;
  brokenCount: number;
  limitDownCount: number;
  firstBoardCount: number;
  multiBoardCount: number;
  maxStreak: number;
  maxStreakName: string;
  totalSealFund: number;
  oneWordCount: number;
  turnoverBoardCount: number;
  brokenEverCount: number;
  cleanSealPct: number | null;
  trueSealRatePct: number | null;
  trueSealRateExact: boolean;
  prevLimitUpCount: number;
  prevLimitUpAvgPct: number | null;
  prevLimitUpWinPct: number | null;
  promotionRates: SentimentPromotionRate[];
  industryLimitUpStats: Record<string, IndustryLimitUpStat>;
}

export interface OverseasFeaturedSpec {
  symbol: string;
  name: string;
  sector: string;
}

function fmtHmsInt(raw: unknown): string {
  if (typeof raw === 'string' && raw.includes(':')) return raw.trim().slice(0, 5);
  const n = toNum(raw);
  if (n === null || n <= 0) return '—';
  const padded = String(Math.round(n)).padStart(6, '0');
  return `${padded.slice(0, 2)}:${padded.slice(2, 4)}`;
}

function resolveEastMoneySymbol(r: AnyRow): { symbol: string; code: string } | null {
  const rawSym = String(r.symbol || r.SECUCODE || r.secucode || '').trim().toUpperCase();
  const rawCode = String(r.c ?? r.SECURITY_CODE ?? r.code ?? '').trim();
  const code6 = extractCode6(rawCode || rawSym);
  if (!code6) return null;
  if (rawSym.includes('.')) {
    return { symbol: normalizeSymbol(rawSym), code: code6 };
  }
  const mkt =
    r.m === 1 || code6.startsWith('6')
      ? 'SH'
      : code6.startsWith('8') || code6.startsWith('4') || code6.startsWith('92')
        ? 'BJ'
        : 'SZ';
  return { symbol: `${code6}.${mkt}`, code: code6 };
}

function parseScaledPrice(r: AnyRow, scaledKey: string, plainKey: string): number | null {
  if (r[plainKey] !== undefined && r[plainKey] !== null && r[plainKey] !== '') {
    return toNum(r[plainKey]);
  }
  const raw = toNum(r[scaledKey]);
  if (raw === null) return null;
  return raw > 500 ? raw / 1000 : raw;
}

/** Normalize EastMoney broken limit-up pool rows (`dataset=broken_limit_pool`). */
export function normalizeBrokenLimitRows(rawRows: AnyRow[] = []): BrokenLimitRow[] {
  const out: BrokenLimitRow[] = [];
  for (const r of Array.isArray(rawRows) ? rawRows : []) {
    if (!r || typeof r !== 'object') continue;
    const id = resolveEastMoneySymbol(r);
    if (!id) continue;
    const name = cleanSecurityName(r.n || r.name || id.symbol);
    const price = parseScaledPrice(r, 'p', 'price');
    const changePct = toNum(r.zdp ?? r.change_pct ?? r.changePct);
    let highPct = toNum(r.high_pct ?? r.highPct ?? r.zdzf);
    if (highPct === null) {
      const ztp = parseScaledPrice(r, 'ztp', 'limit_up_price');
      if (ztp !== null && price !== null && changePct !== null && changePct > -99) {
        const prevClose = price / (1 + changePct / 100);
        if (prevClose > 0) {
          highPct = Math.round(((ztp - prevClose) / prevClose) * 10000) / 100;
        }
      }
    }
    out.push({
      symbol: id.symbol,
      code: id.code,
      name,
      price,
      changePct,
      highPct,
      brokenCount: Math.max(0, toNum(r.zbc ?? r.broken_count ?? r.brokenCount) ?? 0),
      firstSeal: fmtHmsInt(r.fbt ?? r.first_seal ?? r.firstSeal),
      amount: toNum(r.amount ?? r.cje),
      turnoverPct: toNum(r.hs ?? r.turnover_pct ?? r.turnoverPct ?? r.turnover_rate_pct),
      industry: String(r.hybk || r.industry || '其他').trim() || '其他',
      isSt: isStName(name),
    });
  }
  out.sort((a, b) => (b.brokenCount - a.brokenCount) || ((b.amount || 0) - (a.amount || 0)));
  return out;
}

/** Normalize EastMoney limit-down pool rows (`dataset=limit_down_pool`). */
export function normalizeLimitDownRows(rawRows: AnyRow[] = []): LimitDownRow[] {
  const out: LimitDownRow[] = [];
  for (const r of Array.isArray(rawRows) ? rawRows : []) {
    if (!r || typeof r !== 'object') continue;
    const id = resolveEastMoneySymbol(r);
    if (!id) continue;
    const name = cleanSecurityName(r.n || r.name || id.symbol);
    out.push({
      symbol: id.symbol,
      code: id.code,
      name,
      price: parseScaledPrice(r, 'p', 'price'),
      changePct: toNum(r.zdp ?? r.change_pct ?? r.changePct),
      streak: Math.max(1, toNum(r.days ?? r.lbc ?? r.streak) ?? 1),
      openCount: Math.max(0, toNum(r.oc ?? r.open_count ?? r.openCount ?? r.zbc) ?? 0),
      sealFund: toNum(r.fund ?? r.seal_fund ?? r.sealFund),
      amount: toNum(r.amount ?? r.cje),
      turnoverPct: toNum(r.hs ?? r.turnover_pct ?? r.turnoverPct ?? r.turnover_rate_pct),
      industry: String(r.hybk || r.industry || '其他').trim() || '其他',
      isSt: isStName(name),
    });
  }
  out.sort((a, b) => (b.streak - a.streak) || ((b.sealFund || 0) - (a.sealFund || 0)) || ((b.amount || 0) - (a.amount || 0)));
  return out;
}

/** Normalize EastMoney previous-day limit-up performance rows (`dataset=prev_limit_up_pool`). */
export function normalizePrevLimitUpRows(rawRows: AnyRow[] = [], todayLimitUpRows: AnyRow[] = []): PrevLimitUpRow[] {
  const luSymbolSet = new Set<string>();
  for (const lu of Array.isArray(todayLimitUpRows) ? todayLimitUpRows : []) {
    const sym = normalizeSymbol(lu);
    if (sym) luSymbolSet.add(sym);
  }
  const out: PrevLimitUpRow[] = [];
  for (const r of Array.isArray(rawRows) ? rawRows : []) {
    if (!r || typeof r !== 'object') continue;
    const id = resolveEastMoneySymbol(r);
    if (!id) continue;
    const name = cleanSecurityName(r.n || r.name || id.symbol);
    const price = parseScaledPrice(r, 'p', 'price');
    const changePct = toNum(r.zdp ?? r.change_pct ?? r.changePct);
    let openPct = toNum(r.open_pct ?? r.openPct ?? r.kpzf);
    if (openPct === null) {
      const openPx = parseScaledPrice(r, 'o', 'open');
      const prevClose = parseScaledPrice(r, 'yc', 'pre_close');
      if (openPx !== null && prevClose !== null && prevClose > 0) {
        openPct = Math.round(((openPx - prevClose) / prevClose) * 10000) / 100;
      }
    }
    const prevStreak = Math.max(1, toNum(r.ylbc ?? r.zslbc ?? r.prev_streak ?? r.prevStreak ?? r.lbc) ?? 1);
    const curStreak = toNum(r.lbc);
    const ztp = parseScaledPrice(r, 'ztp', 'limit_up_price');
    const explicitPromoted = r.is_promoted ?? r.isPromoted;
    const isPromoted =
      typeof explicitPromoted === 'boolean'
        ? explicitPromoted
        : Boolean(
            luSymbolSet.has(id.symbol) ||
              (curStreak !== null && r.ylbc !== undefined && curStreak > prevStreak) ||
              (ztp !== null && price !== null && ztp > 0 && price >= ztp - 0.005) ||
              (changePct !== null && changePct >= 9.85),
          );
    out.push({
      symbol: id.symbol,
      code: id.code,
      name,
      price,
      changePct,
      openPct,
      prevStreak,
      isPromoted,
      industry: String(r.hybk || r.industry || '其他').trim() || '其他',
      amount: toNum(r.amount ?? r.cje),
      turnoverPct: toNum(r.hs ?? r.turnover_pct ?? r.turnoverPct ?? r.turnover_rate_pct),
    });
  }
  out.sort((a, b) => (b.changePct ?? -999) - (a.changePct ?? -999));
  return out;
}

/** Normalize EastMoney daily full-market billboard rows (`dataset=daily_billboard`). */
export function normalizeDailyBillboardRows(rawRows: AnyRow[] = []): DailyBillboardRow[] {
  const out: DailyBillboardRow[] = [];
  for (const r of Array.isArray(rawRows) ? rawRows : []) {
    if (!r || typeof r !== 'object') continue;
    const id = resolveEastMoneySymbol(r);
    if (!id) continue;
    const name = cleanSecurityName(r.SECURITY_NAME_ABBR || r.name || r.n || id.symbol);
    const tradeDate = fmtYmd(r.TRADE_DATE || r.trade_date || r.tradeDate || '');
    const explain = String(r.EXPLAIN || r.explain || '').trim();
    out.push({
      symbol: id.symbol,
      code: id.code,
      name,
      tradeDate: tradeDate === '—' ? '' : tradeDate,
      close: toNum(r.CLOSE_PRICE ?? r.close ?? r.price),
      changePct: toNum(r.CHANGE_RATE ?? r.change_pct ?? r.changePct),
      reason: String(r.EXPLANATION || r.EXPLAIN || r.reason || '').trim(),
      ...(explain ? { explain } : {}),
      netBuy: toNum(r.BILLBOARD_NET_AMT ?? r.net_buy ?? r.netBuy),
      buyAmount: toNum(r.BILLBOARD_BUY_AMT ?? r.buy_amount ?? r.buyAmount),
      sellAmount: toNum(r.BILLBOARD_SELL_AMT ?? r.sell_amount ?? r.sellAmount),
      turnoverPct: toNum(r.TURNOVERRATE ?? r.turnover_pct ?? r.turnoverPct),
      instNetBuy: toNum(r.ORG_NET_AMT ?? r.INST_NET_BUY ?? r.inst_net_buy ?? r.instNetBuy),
    });
  }
  out.sort((a, b) => (b.netBuy ?? -Infinity) - (a.netBuy ?? -Infinity));
  return out;
}

/**
 * Compute comprehensive A-share short-term sentiment summary across all 4 sentiment pools:
 * true seal rate, prev-day limit-up premium & win rate, board promotion rates (1进2, 2进3, 3进4+),
 * and per-industry limit-up counts & leaders.
 */
export function computeSentimentSummary(
  limitUpRows: AnyRow[] = [],
  brokenLimitRows: AnyRow[] = [],
  limitDownRows: AnyRow[] = [],
  prevLimitUpRows: AnyRow[] = [],
): SentimentSummary {
  const lu = Array.isArray(limitUpRows) ? limitUpRows : [];
  const broken = Array.isArray(brokenLimitRows) ? brokenLimitRows : [];
  const ld = Array.isArray(limitDownRows) ? limitDownRows : [];
  const prev = Array.isArray(prevLimitUpRows) ? prevLimitUpRows : [];

  const limitUpCount = lu.length;
  const brokenCount = broken.length;
  const limitDownCount = ld.length;

  let firstBoardCount = 0;
  let multiBoardCount = 0;
  let maxStreak = 0;
  let maxStreakName = '';
  let totalSealFund = 0;
  let oneWordCount = 0;
  let brokenEverCount = 0;

  const luSymbolSet = new Set<string>();
  const industryLimitUpStats: Record<string, IndustryLimitUpStat> = {};

  for (const r of lu) {
    if (!r || typeof r !== 'object') continue;
    const sym = normalizeSymbol(r);
    if (sym) luSymbolSet.add(sym);
    const streak = Math.max(1, toNum(r.streak ?? r.lbc) ?? 1);
    const name = cleanSecurityName(r.name || sym);
    const sealFund = toNum(r.sealFund ?? r.seal_fund ?? r.fund) ?? 0;
    const changePct = toNum(r.changePct ?? r.change_pct ?? r.zdp);

    if (streak >= 2) multiBoardCount += 1;
    else firstBoardCount += 1;

    if (streak > maxStreak) {
      maxStreak = streak;
      maxStreakName = name;
    }
    if (sealFund > 0) totalSealFund += sealFund;
    if (r.isOneWord) oneWordCount += 1;
    if ((toNum(r.brokenCount ?? r.zbc) ?? 0) > 0) brokenEverCount += 1;

    const ind = String(r.industry || r.hybk || '其他').trim() || '其他';
    const existing = industryLimitUpStats[ind];
    const candidate = { symbol: sym, name, streak, changePct };
    if (!existing) {
      industryLimitUpStats[ind] = { count: 1, leader: candidate };
    } else {
      existing.count += 1;
      const cur = existing.leader;
      if (
        !cur ||
        streak > cur.streak ||
        (streak === cur.streak && (changePct ?? -999) > (cur.changePct ?? -999))
      ) {
        existing.leader = candidate;
      }
    }
  }

  const turnoverBoardCount = Math.max(0, limitUpCount - oneWordCount);
  const cleanSealPct =
    limitUpCount > 0 ? Math.round(((limitUpCount - brokenEverCount) / limitUpCount) * 100) : null;

  const trueSealRateExact = brokenCount > 0 && limitUpCount + brokenCount > 0;
  const trueSealRatePct = trueSealRateExact
    ? Math.round((limitUpCount / (limitUpCount + brokenCount)) * 100)
    : cleanSealPct;

  let prevSum = 0;
  let prevValid = 0;
  let prevWin = 0;
  const promoBuckets: Record<1 | 2 | 3, { promoted: number; prevTotal: number }> = {
    1: { promoted: 0, prevTotal: 0 },
    2: { promoted: 0, prevTotal: 0 },
    3: { promoted: 0, prevTotal: 0 },
  };

  for (const r of prev) {
    if (!r || typeof r !== 'object') continue;
    const pct = toNum(r.changePct ?? r.change_pct ?? r.zdp);
    if (pct !== null) {
      prevSum += pct;
      prevValid += 1;
      if (pct > 0) prevWin += 1;
    }
    const ps = Math.max(1, toNum(r.prevStreak ?? r.prev_streak ?? r.ylbc) ?? 1);
    const bucketKey: 1 | 2 | 3 = ps === 1 ? 1 : ps === 2 ? 2 : 3;
    promoBuckets[bucketKey].prevTotal += 1;
    const sym = normalizeSymbol(r);
    const promoted = Boolean(r.isPromoted || (sym && luSymbolSet.has(sym)));
    if (promoted) {
      promoBuckets[bucketKey].promoted += 1;
    }
  }

  const prevLimitUpAvgPct = prevValid > 0 ? Math.round((prevSum / prevValid) * 100) / 100 : null;
  const prevLimitUpWinPct = prevValid > 0 ? Math.round((prevWin / prevValid) * 100) : null;

  const promotionRates: SentimentPromotionRate[] = (
    [
      { label: '1进2', fromStreak: 1 as const },
      { label: '2进3', fromStreak: 2 as const },
      { label: '3进4+', fromStreak: 3 as const },
    ] as const
  ).map(({ label, fromStreak }) => {
    const b = promoBuckets[fromStreak];
    return {
      label,
      fromStreak,
      promoted: b.promoted,
      prevTotal: b.prevTotal,
      ratePct: b.prevTotal > 0 ? Math.round((b.promoted / b.prevTotal) * 100) : null,
    };
  });

  return {
    limitUpCount,
    brokenCount,
    limitDownCount,
    firstBoardCount,
    multiBoardCount,
    maxStreak,
    maxStreakName,
    totalSealFund,
    oneWordCount,
    turnoverBoardCount,
    brokenEverCount,
    cleanSealPct,
    trueSealRatePct,
    trueSealRateExact,
    prevLimitUpCount: prev.length,
    prevLimitUpAvgPct,
    prevLimitUpWinPct,
    promotionRates,
    industryLimitUpStats,
  };
}

/** 36 curated liquid Hong Kong leaders across internet/AI, semis/hardware, EV, energy/resources, finance, healthcare & consumer. */
export const HK_FEATURED_POOL: ReadonlyArray<OverseasFeaturedSpec> = Object.freeze([
  // 互联网 / 科技 / AI
  { symbol: '00700.HK', name: '腾讯控股', sector: '互联网' },
  { symbol: '09988.HK', name: '阿里巴巴-W', sector: '互联网' },
  { symbol: '03690.HK', name: '美团-W', sector: '互联网' },
  { symbol: '01810.HK', name: '小米集团-W', sector: '科技硬件' },
  { symbol: '09618.HK', name: '京东集团-SW', sector: '互联网' },
  { symbol: '09888.HK', name: '百度集团-SW', sector: '互联网' },
  { symbol: '09999.HK', name: '网易-S', sector: '互联网' },
  { symbol: '01024.HK', name: '快手-W', sector: '互联网' },
  { symbol: '09961.HK', name: '携程集团-S', sector: '互联网' },
  // 半导体 / 科技硬件
  { symbol: '00981.HK', name: '中芯国际', sector: '半导体' },
  { symbol: '01347.HK', name: '华虹半导体', sector: '半导体' },
  { symbol: '00992.HK', name: '联想集团', sector: '科技硬件' },
  { symbol: '02382.HK', name: '舜宇光学科技', sector: '科技硬件' },
  // 新能源 / 汽车
  { symbol: '01211.HK', name: '比亚迪股份', sector: '新能源车' },
  { symbol: '02015.HK', name: '理想汽车-W', sector: '新能源车' },
  { symbol: '09868.HK', name: '小鹏汽车-W', sector: '新能源车' },
  { symbol: '00175.HK', name: '吉利汽车', sector: '新能源车' },
  // 运营商 / 能源 / 资源
  { symbol: '00941.HK', name: '中国移动', sector: '通信红利' },
  { symbol: '00883.HK', name: '中国海洋石油', sector: '能源红利' },
  { symbol: '00857.HK', name: '中国石油股份', sector: '能源红利' },
  { symbol: '01088.HK', name: '中国神华', sector: '能源红利' },
  { symbol: '02899.HK', name: '紫金矿业', sector: '有色金属' },
  { symbol: '01378.HK', name: '中国宏桥', sector: '有色金属' },
  // 金融 / 交易所
  { symbol: '00005.HK', name: '汇丰控股', sector: '金融' },
  { symbol: '00388.HK', name: '香港交易所', sector: '金融' },
  { symbol: '01299.HK', name: '友邦保险', sector: '金融' },
  { symbol: '02318.HK', name: '中国平安', sector: '金融' },
  { symbol: '00939.HK', name: '建设银行', sector: '金融' },
  { symbol: '01398.HK', name: '工商银行', sector: '金融' },
  { symbol: '03968.HK', name: '招商银行', sector: '金融' },
  // 医药 / 消费
  { symbol: '02269.HK', name: '药明生物', sector: '医药' },
  { symbol: '06160.HK', name: '百济神州', sector: '医药' },
  { symbol: '01801.HK', name: '信达生物', sector: '医药' },
  { symbol: '02020.HK', name: '安踏体育', sector: '消费' },
  { symbol: '09633.HK', name: '农夫山泉', sector: '消费' },
  { symbol: '09992.HK', name: '泡泡玛特', sector: '消费' },
]);

/** 36 curated liquid US leaders across Magnificent 7, semiconductors, software/AI, blue-chip finance/consumer/health & China ADRs. */
export const US_FEATURED_POOL: ReadonlyArray<OverseasFeaturedSpec> = Object.freeze([
  // 科技巨头 (Mag 7+)
  { symbol: 'NVDA.US', name: '英伟达', sector: '半导体' },
  { symbol: 'AAPL.US', name: '苹果', sector: '科技巨头' },
  { symbol: 'MSFT.US', name: '微软', sector: '科技巨头' },
  { symbol: 'AMZN.US', name: '亚马逊', sector: '科技巨头' },
  { symbol: 'GOOGL.US', name: '谷歌', sector: '科技巨头' },
  { symbol: 'META.US', name: 'Meta', sector: '科技巨头' },
  { symbol: 'TSLA.US', name: '特斯拉', sector: '科技巨头' },
  // 半导体 / 算力链
  { symbol: 'AVGO.US', name: '博通', sector: '半导体' },
  { symbol: 'TSM.US', name: '台积电', sector: '半导体' },
  { symbol: 'AMD.US', name: 'AMD', sector: '半导体' },
  { symbol: 'ASML.US', name: '阿斯麦', sector: '半导体' },
  { symbol: 'MU.US', name: '美光科技', sector: '半导体' },
  { symbol: 'QCOM.US', name: '高通', sector: '半导体' },
  { symbol: 'ARM.US', name: 'Arm', sector: '半导体' },
  // 软件 / AI / 云
  { symbol: 'ORCL.US', name: '甲骨文', sector: '软件与云' },
  { symbol: 'CRM.US', name: 'Salesforce', sector: '软件与云' },
  { symbol: 'PLTR.US', name: 'Palantir', sector: '软件与云' },
  { symbol: 'NFLX.US', name: '奈飞', sector: '软件与云' },
  // 金融 / 支付 / 工业蓝筹
  { symbol: 'BRK-B.US', name: '伯克希尔-B', sector: '金融蓝筹' },
  { symbol: 'JPM.US', name: '摩根大通', sector: '金融蓝筹' },
  { symbol: 'V.US', name: 'Visa', sector: '金融蓝筹' },
  { symbol: 'GS.US', name: '高盛', sector: '金融蓝筹' },
  { symbol: 'COIN.US', name: 'Coinbase', sector: '金融蓝筹' },
  // 医药 / 消费 / 能源蓝筹
  { symbol: 'LLY.US', name: '礼来', sector: '医药消费' },
  { symbol: 'UNH.US', name: '联合健康', sector: '医药消费' },
  { symbol: 'COST.US', name: '开市客', sector: '医药消费' },
  { symbol: 'WMT.US', name: '沃尔玛', sector: '医药消费' },
  { symbol: 'XOM.US', name: '埃克森美孚', sector: '能源工业' },
  { symbol: 'GE.US', name: 'GE Aerospace', sector: '能源工业' },
  // 核心中概 ADR
  { symbol: 'BABA.US', name: '阿里巴巴', sector: '中概ADR' },
  { symbol: 'PDD.US', name: '拼多多', sector: '中概ADR' },
  { symbol: 'JD.US', name: '京东', sector: '中概ADR' },
  { symbol: 'BIDU.US', name: '百度', sector: '中概ADR' },
  { symbol: 'NIO.US', name: '蔚来', sector: '中概ADR' },
  { symbol: 'LI.US', name: '理想汽车', sector: '中概ADR' },
  { symbol: 'FUTU.US', name: '富途控股', sector: '中概ADR' },
]);

/**
 * Deterministic match returning active Logic OS themes associated with a sector/concept board,
 * matching by boardName (against theme name, keywords, industry/sector tags) or overlapping memberSymbols.
 */
export function matchLogicThemesForSector(
  themes: AnyRow[] | null | undefined,
  boardName: string,
  memberSymbols: string[] = [],
): AnyRow[] {
  if (!Array.isArray(themes) || !themes.length) return [];
  const cleanBoard = cleanSecurityName(boardName).toUpperCase();
  const memberSet = new Set<string>();
  const memberCode6Set = new Set<string>();
  for (const sym of Array.isArray(memberSymbols) ? memberSymbols : []) {
    for (const cand of symbolLookupCandidates(sym)) {
      const up = cand.toUpperCase();
      memberSet.add(up);
      const c6 = extractCode6(up);
      if (/^\d{6}$/.test(c6)) memberCode6Set.add(c6);
    }
  }
  if (!cleanBoard && !memberSet.size) return [];

  const seen = new Set<string>();
  const matched: AnyRow[] = [];

  for (const theme of themes) {
    if (!theme || typeof theme !== 'object') continue;
    if (theme.archived === true || theme.archived === 1) continue;

    let hit = false;

    // 1. Direct name / tag / keyword matching against boardName
    if (cleanBoard.length >= 2) {
      const themeName = cleanSecurityName(theme.name || '').toUpperCase();
      if (themeName.length >= 2 && (themeName.includes(cleanBoard) || cleanBoard.includes(themeName))) {
        hit = true;
      }
      if (!hit) {
        for (const tagField of ['industry', 'sector', 'sw1_name', 'board_name'] as const) {
          const tag = cleanSecurityName(theme[tagField] || '').toUpperCase();
          if (tag.length >= 2 && (tag.includes(cleanBoard) || cleanBoard.includes(tag))) {
            hit = true;
            break;
          }
        }
      }
      if (!hit && Array.isArray(theme.keywords)) {
        for (const rawKw of theme.keywords) {
          const kw = cleanSecurityName(rawKw).toUpperCase();
          if (kw.length >= 2 && (cleanBoard.includes(kw) || kw.includes(cleanBoard))) {
            hit = true;
            break;
          }
        }
      }
    }

    // 2. Overlapping member symbols
    if (!hit && memberSet.size > 0) {
      const checkToken = (rawTok: unknown): boolean => {
        const s = String(rawTok || '').trim().toUpperCase();
        if (!s) return false;
        if (memberSet.has(s)) return true;
        const norm = normalizeSymbol(s);
        if (norm && memberSet.has(norm)) return true;
        const c6 = extractCode6(s);
        if (/^\d{6}$/.test(c6) && memberCode6Set.has(c6)) return true;
        return false;
      };

      if (Array.isArray(theme.entities)) {
        hit = theme.entities.some((ent: AnyRow | string) =>
          checkToken(typeof ent === 'string' ? ent : ent?.symbol || ent?.asset || ent?.code),
        );
      }
      if (!hit) {
        for (const field of ['symbols', 'linked_symbols', 'watchlist_symbols'] as const) {
          const list = theme[field];
          if (Array.isArray(list) && list.some(checkToken)) {
            hit = true;
            break;
          }
        }
      }
    }

    if (hit) {
      const dedupeKey = String(theme.slug || theme.id || theme.name || matched.length);
      if (!seen.has(dedupeKey)) {
        seen.add(dedupeKey);
        matched.push(theme);
      }
    }
  }

  return matched;
}
