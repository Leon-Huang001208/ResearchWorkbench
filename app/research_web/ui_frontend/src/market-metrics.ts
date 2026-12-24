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
  if (raw.includes('.')) return raw;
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

export function computeRankingPanels(quoteRows: AnyRow[], { scope = 'all', excludeSt = false, limit = 10 } = {}) {
  const scoped = filterQuotesByScope(quoteRows, scope);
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
    if (!r || typeof r !== 'object') continue;
    const status = String(r.trade_status || '').toLowerCase();
    if (status === 'suspended' || status === 'unlisted' || status === 'delisted') continue;
    const price = toNum(r.price);
    if (price === null || price <= 0) continue;
    const symbol = normalizeSymbol(r);
    if (!symbol) continue;
    const name = cleanSecurityName(r.name || symbol);
    if (excludeSt && isStName(name)) continue;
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
