/**
 * Market Hub — Data controller & React adapter for the Market Intelligence Workspace:
 * 1. dashboard : 市场全景
 * 2. ranking   : 综合排名
 * 3. sectors   : 板块与情绪
 */
import { safeLog } from './core.mjs';
import { executeDataTool } from './datahub-client.mjs';
import { buildIntradayTimeline, cleanSecurityName, normalizeMinuteBars, watchlistSymbol } from './asset-datahub.mjs';

export const MARKET_HUB_VIEWS = Object.freeze([
  { id: 'dashboard', label: '市场全景', href: '#/market' },
  { id: 'ranking', label: '综合排名', href: '#/market?view=ranking' },
  { id: 'sectors', label: '板块与情绪', href: '#/market?view=sectors' },
]);

export const MARKET_COCKPIT_VIEW = Object.freeze({
  id: 'cockpit',
  label: '框架与轮动',
  href: '#/simulation/cockpit',
});

export const LOGIC_INTAKE_HANDOFF_KEY = 'rwb.logic.intake_handoff.v1';
export const MARKET_FINGPT_HANDOFF_EVENT = 'rwb:market-fingpt-handoff';

export const SCALE_BAROMETER_INDICES = Object.freeze([
  { code: '000016.SH', shortCode: '000016', label: '上证50', slot: 1 },
  { code: '000300.SH', shortCode: '000300', label: '沪深300', slot: 2 },
  { code: '000905.SH', shortCode: '000905', label: '中证500', slot: 3 },
  { code: '000852.SH', shortCode: '000852', label: '中证1000', slot: 4 },
  { code: '399006.SZ', shortCode: '399006', label: '创业板指', slot: 5 },
  { code: '000688.SH', shortCode: '000688', label: '科创50', slot: 6 },
]);

export const CROSS_ASSET_ETFS = Object.freeze([
  { code: '518880.SH', label: '黄金ETF', tag: '避险' },
  { code: '511090.SH', label: '30年国债ETF', tag: '利率' },
  { code: '512400.SH', label: '有色ETF', tag: '周期' },
  { code: '159981.SZ', label: '能化ETF', tag: '大宗' },
  { code: '510880.SH', label: '红利ETF', tag: '防御' },
]);

const STAGE2_CROSS_ASSET_ETFS = Object.freeze([
  { code: '511090.SH', label: '30年国债ETF', tag: '利率' },
  { code: '510880.SH', label: '红利ETF', tag: '防御' },
]);

const COMMODITY_TAPE_SPEC = Object.freeze([
  { asset: 'XAUUSD', label: '伦敦金现', unit: 'USD/盎司', digits: 2 },
  { asset: 'BRENT', label: '布伦特原油', unit: 'USD/桶', digits: 2 },
  { asset: 'LMECU', label: 'LME 伦铜', unit: 'USD/吨', digits: 2 },
]);

const CROSS_ASSET_ORDER = Object.freeze([
  'FTSE_A50',
  'USDCNH',
  'DXY',
  'XAUUSD',
  'COMEXGC',
  'BRENT',
  'LMECU',
  'CN_10Y',
  'US_10Y',
  '511090.SH',
  '510880.SH',
]);

const EXTENDED_INDEX_IDS = new Set(['STAR_ALL', 'HXC']);

const PERIOD_LABELS = Object.freeze({
  today: '今日',
  '5d': '5日',
  '10d': '10日',
});

// Front-loaded A-share intraday cumulative volume profile (240 trading minutes).
const INTRADAY_VOLUME_KNOTS = Object.freeze([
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
]);

function toNum(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function fmtPrice(v, digits = 2) {
  const n = toNum(v);
  if (n === null) return '—';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function fmtSignedPct(v, digits = 2) {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`;
}

function fmtSignedNum(v, digits = 2) {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}`;
}

function fmtMoney(v, { signed = false } = {}) {
  const n = toNum(v);
  if (n === null) return '—';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e12) return `${sign}${(abs / 1e12).toFixed(2)}万亿`;
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(abs >= 1e10 ? 1 : 2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1)}万`;
  return `${sign}${abs.toFixed(0)}`;
}

function fmtHmsInt(raw) {
  const n = toNum(raw);
  if (n === null || n <= 0) return '—';
  const padded = String(Math.round(n)).padStart(6, '0');
  return `${padded.slice(0, 2)}:${padded.slice(2, 4)}`;
}

function isStName(name) {
  return /^(?:\*?ST|S\*?ST|SST)/i.test(String(name || '').trim());
}

function extractCode6(rowOrSym) {
  const raw =
    typeof rowOrSym === 'string'
      ? rowOrSym
      : String(rowOrSym?.asset || rowOrSym?.symbol || rowOrSym?.code || '');
  const m = raw.trim().match(/(\d{6})/);
  return m ? m[1] : raw.trim().toUpperCase();
}

function normalizeSymbol(rowOrSym) {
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

function beijingTodayYmd(offsetDays = 0) {
  const target = offsetDays ? new Date(Date.now() + offsetDays * 86400000) : new Date();
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(target);
  } catch {
    return target.toISOString().slice(0, 10);
  }
}

/** True during Beijing A-share matched trading hours (Mon-Fri 09:25-11:30 / 13:00-15:05). */
export function isMarketTradingSession(now = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Shanghai',
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(now);
    const wd = parts.find((p) => p.type === 'weekday')?.value || '';
    if (wd === 'Sat' || wd === 'Sun') return false;
    const hh = Number(parts.find((p) => p.type === 'hour')?.value || 0);
    const mm = Number(parts.find((p) => p.type === 'minute')?.value || 0);
    const mins = (hh === 24 ? 0 : hh) * 60 + mm;
    return (mins >= 9 * 60 + 25 && mins <= 11 * 60 + 30) || (mins >= 13 * 60 && mins <= 15 * 60 + 5);
  } catch {
    return false;
  }
}

function interpolateElapsedVolumeRatio(elapsedMinutes) {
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

function getBeijingTradingElapsedMinutes(now) {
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
    if (mins >= 9 * 60 + 35 && mins <= 11 * 60 + 30) return mins - (9 * 60 + 30);
    if (mins >= 13 * 60 && mins <= 14 * 60 + 55) return 120 + (mins - 13 * 60);
    return null;
  } catch {
    return null;
  }
}

/**
 * Compute turnover delta vs previous session and honest intraday full-day estimate.
 */
export function computeTurnoverComparison(totalAmount, prevTotalAmount = null, now = new Date(), isPreviousSession = false) {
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

/** True when all-A quote rows look like pre-open cleared quotes (no valid price or zero turnover across all stocks). */
export function isPreOpenQuotes(rows = []) {
  if (!Array.isArray(rows) || !rows.length) return true;
  let hasPosAmount = false;
  let hasAmountKey = false;
  let hasValidPrice = false;
  let hasNonzeroPct = false;
  for (const r of rows) {
    if (!r || typeof r !== 'object') continue;
    const status = String(r.trade_status || '').toLowerCase();
    if (status === 'suspended' || status === 'unlisted' || status === 'delisted') continue;
    if (Object.hasOwn(r, 'amount')) {
      hasAmountKey = true;
      const amt = toNum(r.amount);
      if (amt !== null && amt > 0) hasPosAmount = true;
    }
    const px = toNum(r.price);
    if (px !== null && px > 0) hasValidPrice = true;
    const pct = toNum(r.change_pct);
    if (pct !== null && pct !== 0) hasNonzeroPct = true;
    if (hasPosAmount && hasValidPrice) return false;
  }
  if (!hasValidPrice) return true;
  if (hasAmountKey && !hasPosAmount) return true;
  return !hasPosAmount && !hasNonzeroPct;
}

/** True when sector flow rows have zero populated main_net values (e.g., pre-open before 09:30). */
export function isPreOpenFlows(rows = []) {
  if (!Array.isArray(rows) || !rows.length) return true;
  return !rows.some((r) => r && typeof r === 'object' && toNum(r.main_net) !== null);
}

function loadCachedFlows(kind) {
  try {
    const raw = globalThis.localStorage?.getItem(`rwb.market.lastValidFlows.${kind}.v1`);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && Array.isArray(parsed.rows) && parsed.rows.length && !isPreOpenFlows(parsed.rows)) {
      return parsed;
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

function saveCachedFlows(kind, rows, tradeDate) {
  try {
    if (!Array.isArray(rows) || !rows.length || isPreOpenFlows(rows)) return;
    globalThis.localStorage?.setItem(
      `rwb.market.lastValidFlows.${kind}.v1`,
      JSON.stringify({ tradeDate: tradeDate || '', rows }),
    );
  } catch {
    // ignore storage errors
  }
}

export function resolveHubView(rawView = 'dashboard') {
  if (rawView === 'ranking' || rawView === 'sectors') return rawView;
  return 'dashboard';
}

/** Normalize A-share limit-up pool rows from EastMoney (`get_stock_board dataset=limit_up_pool`). */
export function normalizeLimitUpRows(rawRows = []) {
  const out = [];
  for (const r of Array.isArray(rawRows) ? rawRows : []) {
    if (!r || typeof r !== 'object') continue;
    const code6 = String(r.c || r.code || '').trim();
    if (!code6) continue;
    const mkt = r.m === 1 || code6.startsWith('6') ? 'SH' : code6.startsWith('8') || code6.startsWith('4') || code6.startsWith('92') ? 'BJ' : 'SZ';
    const symbol = code6.includes('.') ? code6.toUpperCase() : `${code6}.${mkt}`;
    const rawP = toNum(r.p ?? r.price);
    const price = rawP !== null ? (r.p !== undefined && rawP > 500 ? rawP / 1000 : rawP) : null;
    const zttj = r.zttj && typeof r.zttj === 'object' ? r.zttj : null;
    const days = toNum(zttj?.days);
    const ct = toNum(zttj?.ct);
    const name = cleanSecurityName(r.n || r.name || symbol);
    const firstSealRaw = toNum(r.fbt);
    const brokenCount = Math.max(0, toNum(r.zbc) ?? 0);
    const sealFund = toNum(r.fund);
    const floatMv = toNum(r.ltsz);
    const sealRatioPct = floatMv && floatMv > 0 && sealFund !== null ? (sealFund / floatMv) * 100 : null;
    out.push({
      symbol,
      code: code6,
      name,
      price,
      changePct: toNum(r.zdp ?? r.change_pct),
      amount: toNum(r.amount),
      floatMv,
      turnoverPct: toNum(r.hs),
      streak: Math.max(1, toNum(r.lbc) ?? 1),
      brokenCount,
      firstSealRaw,
      firstSeal: fmtHmsInt(r.fbt),
      lastSeal: fmtHmsInt(r.lbt),
      sealFund,
      sealRatioPct,
      isOneWord: Boolean(firstSealRaw !== null && firstSealRaw > 0 && firstSealRaw <= 92505 && brokenCount === 0),
      isSt: isStName(name),
      industry: String(r.hybk || '其他').trim() || '其他',
      streakDesc: days && ct && days > ct ? `${days}天${ct}板` : '',
    });
  }
  out.sort((a, b) => b.streak - a.streak || (b.sealFund || 0) - (a.sealFund || 0));
  return out;
}

/** Compute market-wide A-share breadth, median return, total turnover, histogram & gainers/losers. */
export function computeMarketBreadth(quoteRows = [], limitUpRows = []) {
  let up = 0;
  let down = 0;
  let flat = 0;
  let limitUp = 0;
  let limitDown = 0;
  let totalAmount = 0;
  const pcts = [];
  const validRows = [];
  const bins = [
    { label: '跌停', min: -Infinity, max: -9.85, count: 0, tone: 'down' },
    { label: '-7~-10', min: -9.85, max: -7, count: 0, tone: 'down' },
    { label: '-5~-7', min: -7, max: -5, count: 0, tone: 'down' },
    { label: '-3~-5', min: -5, max: -3, count: 0, tone: 'down' },
    { label: '-1~-3', min: -3, max: -1, count: 0, tone: 'down' },
    { label: '-1~0', min: -1, max: 0, count: 0, tone: 'down' },
    { label: '0~1', min: 0, max: 1, count: 0, tone: 'up' },
    { label: '1~3', min: 1, max: 3, count: 0, tone: 'up' },
    { label: '3~5', min: 3, max: 5, count: 0, tone: 'up' },
    { label: '5~7', min: 5, max: 7, count: 0, tone: 'up' },
    { label: '7~10', min: 7, max: 9.85, count: 0, tone: 'up' },
    { label: '涨停', min: 9.85, max: Infinity, count: 0, tone: 'up' },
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

function formatCrossAssetLine(item) {
  const px = toNum(item?.price);
  if (px === null) return null;
  const label = cleanSecurityName(item.label || item.name || item.code || item.id);
  const digits = typeof item.digits === 'number' ? item.digits : item.id === 'USDCNH' ? 4 : 2;
  const unit = item.unit === '%' ? '%' : '';
  const valStr = `${fmtPrice(px, digits)}${unit}`;
  const bp = toNum(item.change_bp);
  const pct = toNum(item.change_pct);
  const chgStr = bp !== null ? `${fmtSignedNum(bp, 1)}bp` : pct !== null ? fmtSignedPct(pct) : '';
  const asOf = item.as_of ? ` (${String(item.as_of).slice(0, 10)})` : '';
  return `- ${label}: ${valStr}${chgStr ? ` ${chgStr}` : ''}${asOf}`;
}

/**
 * Build 6-section structured live market recap prompt for 1-click FinGPT handoff.
 * Strictly sanitized: emits ONLY symbol/name/change_pct for active holdings (never amounts/secrets).
 */
export function buildMarketRecapPrompt(state = {}, breadth = null, turnoverComparison = null) {
  const lines = [
    '请基于以下当前实盘市场快照，撰写一份结构化的买方盘后复盘简报（覆盖：全球与跨资产锚定、大盘广度与量能结构、短线情绪与资金主线、PIT 市场土壤定性、持仓异动核查与明日跟踪重点）：',
    '',
  ];

  // 1. Global indices + cross-asset real-time anchors
  const indices = Array.isArray(state.globalIndices) ? state.globalIndices : [];
  const crossItems = Array.isArray(state.crossAssetItems) ? state.crossAssetItems : [];
  const crossLines = [];
  if (crossItems.length) {
    for (const item of crossItems) {
      const line = formatCrossAssetLine(item);
      if (line) crossLines.push(line);
    }
  } else if (state.crossAssetByCode && typeof state.crossAssetByCode === 'object') {
    for (const etf of CROSS_ASSET_ETFS) {
      const row = state.crossAssetByCode[etf.code];
      const nav = toNum(row?.unit_nav ?? row?.price ?? row?.close);
      if (nav !== null) {
        const pct = toNum(row?.daily_change_pct ?? row?.change_pct);
        crossLines.push(`- ${etf.label} (${etf.code}): ${fmtPrice(nav, 3)}${pct !== null ? ` (${fmtSignedPct(pct)})` : ''}`);
      }
    }
  }
  if (indices.length || crossLines.length) {
    lines.push('【1. 全球核心指数与跨资产锚点】');
    for (const idx of indices) {
      if (toNum(idx?.price) === null) continue;
      lines.push(`- ${cleanSecurityName(idx.name || idx.index_id)} (${idx.code || idx.index_id}): ${fmtPrice(idx.price)} (${fmtSignedPct(idx.change_pct)})`);
    }
    for (const cl of crossLines) lines.push(cl);
    lines.push('');
  }

  // 2. A-share breadth + turnover delta / intraday estimate
  if (breadth && breadth.totalValid) {
    const sessionTag = state.quotesPreviousSession && state.quotesTradeDate ? `（前一交易日 ${state.quotesTradeDate}）` : '';
    lines.push(`【2. A 股广度与放缩量${sessionTag}】`);
    lines.push(`- 上涨 ${breadth.up} / 下跌 ${breadth.down} / 平盘 ${breadth.flat}，涨跌幅中位数 ${fmtSignedPct(breadth.medianPct)}`);
    const turnoverParts = [`全市场成交额 ${fmtMoney(breadth.totalAmount)}`];
    if (turnoverComparison?.deltaAmount !== null && turnoverComparison?.deltaAmount !== undefined) {
      const pctPart =
        turnoverComparison.deltaPct !== null && turnoverComparison.deltaPct !== undefined
          ? ` / ${fmtSignedPct(turnoverComparison.deltaPct, 1)}`
          : '';
      turnoverParts.push(`较前日 ${fmtMoney(turnoverComparison.deltaAmount, { signed: true })}${pctPart}`);
    }
    if (turnoverComparison?.isIntradayEstimate && turnoverComparison.estimatedFullDayAmount !== null) {
      turnoverParts.push(`盘中预估全天 ≈ ${fmtMoney(turnoverComparison.estimatedFullDayAmount)}`);
    }
    lines.push(`- ${turnoverParts.join(' · ')}`);
    lines.push('');
  }

  // 3. Short-term sentiment (limit-up / limit-down)
  const lu = Array.isArray(state.limitUpRows) ? state.limitUpRows : [];
  if (lu.length || (breadth && (breadth.limitUp || breadth.limitDown))) {
    const luCount = lu.length || breadth?.limitUp || 0;
    const ldCount = breadth?.limitDown ?? 0;
    const maxStreak = lu.reduce((m, r) => Math.max(m, toNum(r?.streak) ?? 1), 0);
    lines.push(`【3. 短线情绪（涨停 ${luCount} / 跌停 ${ldCount}${maxStreak >= 2 ? ` · 最高 ${maxStreak} 连板` : ''}）】`);
    for (const r of lu.slice(0, 6)) {
      lines.push(`- ${cleanSecurityName(r.name || r.symbol)} (${r.symbol}): ${r.streak || 1}连板，${r.industry || '其他'}，封单 ${fmtMoney(r.sealFund)}`);
    }
    lines.push('');
  }

  // 4. Sector fund flows top 6
  const flows = [...(Array.isArray(state.industryFlows) ? state.industryFlows : [])]
    .filter((r) => toNum(r?.main_net) !== null)
    .sort((a, b) => (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity))
    .slice(0, 6);
  if (flows.length) {
    lines.push('【4. 行业主力净流入 Top 6】');
    for (const f of flows) {
      lines.push(`- ${f.name}: 涨跌 ${fmtSignedPct(f.change_pct)}，主力净流入 ${fmtMoney(f.main_net, { signed: true })}`);
    }
    lines.push('');
  }

  // 5. PIT 5-state soil
  const pit = state.pitOverview;
  if (pit?.available && pit?.market_state) {
    const ms = pit.market_state;
    const headline = pit.allocation?.regime_headline ? `；配置提示：${pit.allocation.regime_headline}` : '';
    const dt = ms.as_of_date ? ` (${ms.as_of_date})` : '';
    lines.push('【5. PIT 五态市场土壤】');
    lines.push(`- 当前土壤态：${ms.regime_label || '—'}${dt}${ms.sentiment_phase ? ` · 情绪阶段 ${ms.sentiment_phase}` : ''}${headline}`);
    lines.push('');
  }

  // 6. Active holdings daily move (sanitized: ONLY symbol/name/change_pct)
  const holdingsMap = state.holdingsBySymbol && typeof state.holdingsBySymbol === 'object' ? state.holdingsBySymbol : null;
  const holdingsList = holdingsMap ? Object.values(holdingsMap).filter((h) => h && typeof h === 'object') : [];
  if (holdingsList.length) {
    const quoteBySym = new Map();
    for (const q of Array.isArray(state.allQuotes) ? state.allQuotes : []) {
      const sym = normalizeSymbol(q);
      if (sym) {
        quoteBySym.set(sym, q);
        const c6 = extractCode6(sym);
        if (/^\d{6}$/.test(c6)) quoteBySym.set(c6, q);
      }
    }
    lines.push('【6. 活跃持仓当日涨跌概览（仅涨跌幅，已脱敏）】');
    for (const h of holdingsList.slice(0, 20)) {
      const sym = normalizeSymbol(h);
      if (!sym) continue;
      const q = quoteBySym.get(sym) || quoteBySym.get(extractCode6(sym)) || null;
      const name = cleanSecurityName(q?.name || h.name || sym);
      const pct = toNum(q?.change_pct);
      lines.push(`- ${name} (${sym}): ${pct !== null ? fmtSignedPct(pct) : '—'}`);
    }
  }

  return lines.join('\n').trim();
}

/** Build structured buyer anomaly inquiry prompt for a single security. */
export function buildStockAnomalyPrompt(quoteOrItem = {}, extra = {}) {
  if (typeof quoteOrItem === 'string') return quoteOrItem.trim();
  const sym = normalizeSymbol(quoteOrItem) || String(quoteOrItem?.symbol || quoteOrItem?.code || '').trim().toUpperCase();
  const name = cleanSecurityName(quoteOrItem?.name || sym || '该标的');
  const price = toNum(quoteOrItem?.price);
  const pct = toNum(quoteOrItem?.change_pct ?? quoteOrItem?.changePct);
  const pct5m = toNum(quoteOrItem?.change_5m_pct ?? quoteOrItem?.change5mPct);
  const turnover = toNum(quoteOrItem?.turnover_rate_pct ?? quoteOrItem?.turnoverPct);
  const volRatio = toNum(quoteOrItem?.volume_ratio ?? quoteOrItem?.volumeRatio);
  const amount = toNum(quoteOrItem?.amount);
  const amplitude = toNum(quoteOrItem?.amplitude_pct ?? quoteOrItem?.amplitudePct);

  const lines = [
    `请以买方投研视角分析 ${name} (${sym}) 的盘面异动（核心催化与增量事实、基本面/主线共振度、潜在风险与证伪点、后续跟踪指标）：`,
    '',
    '【盘面快照】',
    `- 标的：${name} (${sym})${extra?.isHolding ? ' [当前活跃持仓]' : ''}`,
    `- 现价 / 涨跌幅：${fmtPrice(price)} (${fmtSignedPct(pct)})${pct5m !== null ? ` · 5分钟 ${fmtSignedPct(pct5m)}` : ''}`,
    `- 成交与筹码：成交额 ${fmtMoney(amount)} · 换手率 ${turnover !== null ? `${turnover.toFixed(2)}%` : '—'} · 量比 ${volRatio !== null ? volRatio.toFixed(2) : '—'}${amplitude !== null ? ` · 振幅 ${amplitude.toFixed(2)}%` : ''}`,
  ];

  if (extra?.limitUpRow) {
    const lu = extra.limitUpRow;
    lines.push(`- 涨停板特征：${lu.streak || 1}连板 · 行业 ${lu.industry || '其他'} · 首封 ${lu.firstSeal || '—'} · 炸板 ${lu.brokenCount ?? 0} 次 · 封单 ${fmtMoney(lu.sealFund)}`);
  }
  if (extra?.veto && Array.isArray(extra.veto.reasons) && extra.veto.reasons.length) {
    lines.push(`- PIT 排雷红线警示：${extra.veto.reasons.join('、')}`);
  }
  if (Array.isArray(extra?.themes) && extra.themes.length) {
    const labels = extra.themes.map((t) => cleanSecurityName(t?.name || t?.slug)).filter(Boolean).slice(0, 5);
    if (labels.length) lines.push(`- 关联 Logic OS 活跃主线：${labels.join('、')}`);
  }
  return lines.join('\n').trim();
}

export function createMarketHubController({
  api,
  onChange = () => {},
  getWatchlistSymbols = () => null,
  onToggleWatchlist = null,
  onOpenRecap = null,
} = {}) {
  const state = {
    activeView: 'dashboard',
    loading: false,
    secondaryLoading: false,
    macroLoading: false,
    livePollingActive: false,
    lastUpdatedAt: '',
    globalIndices: [],
    allQuotes: [],
    quotesTradeDate: '',
    quotesPreviousSession: false,
    crossAssetByCode: {},
    crossAssetItems: [],
    prevDayTotalAmount: null,
    prevDayTurnoverDate: '',
    scaleSeriesByCode: {},
    industryFlows: [],
    flowsTradeDate: '',
    flowsPreviousSession: false,
    flowsFallbackPeriod: '',
    sectorFlowsByKey: {},
    limitUpRows: [],
    limitUpDate: '',
    sectorKind: 'industry',
    sectorPeriod: 'today',
    selectedBoardId: '',
    selectedBoardName: '',
    boardMembersById: {},
    boardMembersLoading: false,
    previewSymbol: '',
    previewName: '',
    previewTab: isMarketTradingSession() ? 'timeshare' : 'kline',
    previewLoading: false,
    previewTsLoading: false,
    previewBarsBySymbol: {},
    previewTsBySymbol: {},
    previewList: [],
    upcomingEvents: [],
    macroSixCycle: [],
    macroUsdLiquidity: [],
    macroForeignSentiment: [],
    pitOverview: null,
    holdingsBySymbol: {},
    vetoesBySymbol: {},
    logicThemes: [],
    briefPushOpen: false,
    briefPushLoading: false,
    briefPushSending: false,
    briefPushPreview: null,
    briefPushError: '',
    watchedSet: null,
    loaded: { dashboard: false, ranking: false, sectors: false },
  };

  let generation = 0;
  let livePollTimer = null;
  let secondaryPromise = Promise.resolve();
  let secondaryHydrated = {
    pitOverview: false,
    holdings: false,
    vetoes: false,
    logicThemes: false,
    lakeAnchors: false,
    etfs: false,
  };

  // Segregated cross-asset buckets so live 25s polling updates only live sources without wiping static/lake yields or ETFs.
  const crossAssetBuckets = {
    macro: new Map(),
    commodity: new Map(),
    rate: new Map(),
    etf: new Map(),
  };

  function rebuildCrossAssetItems() {
    const merged = new Map();
    for (const bucket of [crossAssetBuckets.macro, crossAssetBuckets.commodity, crossAssetBuckets.rate, crossAssetBuckets.etf]) {
      for (const [id, item] of bucket.entries()) {
        if (item && toNum(item.price) !== null) {
          merged.set(id, item);
        }
      }
    }
    // Prefer real-time XAUUSD spot over COMEXGC futures when both exist to avoid duplicate gold cards.
    if (merged.has('XAUUSD') && merged.has('COMEXGC')) {
      merged.delete('COMEXGC');
    }
    const ordered = [];
    for (const id of CROSS_ASSET_ORDER) {
      if (merged.has(id)) {
        ordered.push(merged.get(id));
        merged.delete(id);
      }
    }
    for (const item of merged.values()) {
      ordered.push(item);
    }
    state.crossAssetItems = ordered;
  }

  function syncWatchedSet() {
    try {
      const s = getWatchlistSymbols?.();
      state.watchedSet = s instanceof Set ? s : null;
    } catch {
      state.watchedSet = null;
    }
  }

  function stopLivePolling() {
    if (livePollTimer) {
      clearInterval(livePollTimer);
      livePollTimer = null;
    }
    state.livePollingActive = false;
  }

  function stampNow() {
    try {
      return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date());
    } catch {
      return '';
    }
  }

  async function safeTool(tool, args, { scope = 'market', refresh = false, acceptPartial = false } = {}) {
    try {
      const res = await executeDataTool(api, tool, args, { scope, refresh });
      const rows = Array.isArray(res?.rows) ? res.rows : [];
      if (res && (res.data_success !== false || (acceptPartial && rows.length > 0)) && Array.isArray(res.rows)) {
        return { ok: true, rows, asOf: res.as_of || '', providerMetadata: res.provider_metadata || {} };
      }
      return { ok: false, rows: [], asOf: '', providerMetadata: {} };
    } catch (err) {
      safeLog('market_hub_tool_failed', { tool, status: err?.code || 'failed' });
      return { ok: false, rows: [], asOf: '', providerMetadata: {} };
    }
  }

  async function safeGetJson(path, fallback = null) {
    try {
      if (typeof api?.request !== 'function') return fallback;
      const res = await api.request(path);
      return res && typeof res === 'object' ? res : fallback;
    } catch (err) {
      safeLog('market_hub_get_failed', { path, status: err?.code || 'failed' });
      return fallback;
    }
  }

  async function runLivePollTick() {
    const ticket = generation;
    await Promise.allSettled([
      loadAllQuotes(true, ticket),
      state.activeView === 'dashboard'
        ? Promise.allSettled([
            loadGlobalIndices(true, ticket),
            loadLiveMacroTape(true, ticket),
          ])
        : Promise.resolve(),
      state.activeView === 'sectors' || state.activeView === 'dashboard'
        ? loadSectorFlows(state.sectorKind, 'today', true)
        : Promise.resolve(),
    ]);
    if (ticket !== generation) return;
    state.lastUpdatedAt = stampNow();
    syncWatchedSet();
    onChange();
  }

  function startLivePolling() {
    stopLivePolling();
    const shouldPoll = ['dashboard', 'ranking', 'sectors'].includes(state.activeView) && isMarketTradingSession();
    state.livePollingActive = shouldPoll;
    if (!shouldPoll || typeof setInterval !== 'function') return;
    livePollTimer = setInterval(async () => {
      if (!isMarketTradingSession() || typeof document === 'undefined' || document.hidden) {
        if (!isMarketTradingSession()) {
          stopLivePolling();
          onChange();
        }
        return;
      }
      await runLivePollTick();
    }, 25000);
  }

  async function loadLimitUp(refresh = false, ticket = null) {
    const base = new Date();
    for (let offset = 0; offset <= 5; offset += 1) {
      const d = new Date(base.getTime() - offset * 86400000);
      const day = d.getDay();
      if (offset > 0 && (day === 0 || day === 6)) continue;
      let ymd;
      try {
        ymd = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d);
      } catch {
        ymd = d.toISOString().slice(0, 10);
      }
      const res = await safeTool('get_stock_board', { dataset: 'limit_up_pool', date: ymd }, { scope: 'market', refresh });
      if ((ticket === null || ticket === generation) && res.ok && res.rows.length) {
        state.limitUpRows = normalizeLimitUpRows(res.rows);
        state.limitUpDate = ymd;
        return;
      }
    }
  }

  async function loadSectorFlows(kind, period, refresh = false) {
    const key = `${kind}:${period}`;
    if (!refresh && Array.isArray(state.sectorFlowsByKey[key]) && state.sectorFlowsByKey[key].length && !isPreOpenFlows(state.sectorFlowsByKey[key])) return;
    const res = await safeTool('get_index_profile', { dataset: 'flows', kind, period }, { scope: 'market', refresh });
    if (res.ok && res.rows.length && !isPreOpenFlows(res.rows)) {
      const tradeDate = String(res.providerMetadata?.fallback_trade_date || res.asOf || '').slice(0, 10);
      const isPrev = Boolean(res.providerMetadata?.previous_session_fallback) || (period === 'today' && Boolean(tradeDate) && tradeDate < beijingTodayYmd());
      state.sectorFlowsByKey = { ...state.sectorFlowsByKey, [key]: res.rows };
      if (kind === 'industry' && period === 'today') {
        state.industryFlows = res.rows;
        state.flowsTradeDate = tradeDate;
        state.flowsPreviousSession = isPrev;
        state.flowsFallbackPeriod = '';
      }
      if (period === 'today') saveCachedFlows(kind, res.rows, tradeDate);
      return;
    }
    if (period === 'today') {
      const cached = loadCachedFlows(kind);
      if (cached) {
        state.sectorFlowsByKey = { ...state.sectorFlowsByKey, [key]: cached.rows };
        if (kind === 'industry') {
          state.industryFlows = cached.rows;
          state.flowsTradeDate = cached.tradeDate || '';
          state.flowsPreviousSession = true;
          state.flowsFallbackPeriod = '';
        }
        return;
      }
      const fallback5d = await safeTool('get_index_profile', { dataset: 'flows', kind, period: '5d' }, { scope: 'market', refresh });
      if (fallback5d.ok && fallback5d.rows.length && !isPreOpenFlows(fallback5d.rows)) {
        state.sectorFlowsByKey = { ...state.sectorFlowsByKey, [key]: fallback5d.rows, [`${kind}:5d`]: fallback5d.rows };
        if (kind === 'industry') {
          state.industryFlows = fallback5d.rows;
          state.flowsTradeDate = String(fallback5d.asOf || '').slice(0, 10);
          state.flowsPreviousSession = true;
          state.flowsFallbackPeriod = '5d';
        }
      }
    }
  }

  async function loadAllQuotes(refresh = false, ticket = null) {
    if (!refresh && state.allQuotes.length && !isPreOpenQuotes(state.allQuotes)) return;
    const r = await safeTool('get_stock_quote', { exchange: 'ALL' }, { scope: 'market', refresh });
    if ((ticket === null || ticket === generation) && r.ok && r.rows.length) {
      if (isPreOpenQuotes(r.rows) && state.allQuotes.length && !isPreOpenQuotes(state.allQuotes)) {
        return;
      }
      if (!isPreOpenQuotes(r.rows)) {
        const tradeDate = String(r.providerMetadata?.fallback_trade_date || r.asOf || '').slice(0, 10);
        state.allQuotes = r.rows;
        state.quotesTradeDate = tradeDate;
        state.quotesPreviousSession = Boolean(r.providerMetadata?.previous_session_fallback) || (Boolean(tradeDate) && tradeDate < beijingTodayYmd());
      } else if (!state.allQuotes.length) {
        state.allQuotes = r.rows;
      }
    }
  }

  async function loadScaleIndices(refresh = false, ticket = null) {
    const endDate = beijingTodayYmd();
    const startObj = new Date(Date.now() - 100 * 86400000);
    let startDate;
    try {
      startDate = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(startObj);
    } catch {
      startDate = startObj.toISOString().slice(0, 10);
    }
    await Promise.allSettled(
      SCALE_BAROMETER_INDICES.map(async (item) => {
        if (!refresh && Array.isArray(state.scaleSeriesByCode[item.code]) && state.scaleSeriesByCode[item.code].length >= 5) return;
        const r = await safeTool('get_index_kline', { index: item.code, start_date: startDate, end_date: endDate }, { scope: 'market', refresh });
        if ((ticket === null || ticket === generation) && r.ok && r.rows.length) {
          state.scaleSeriesByCode = { ...state.scaleSeriesByCode, [item.code]: r.rows };
        }
      }),
    );
  }

  async function loadBoardMembers(boardId, boardName = '') {
    if (!boardId) return;
    state.selectedBoardId = boardId;
    if (boardName) state.selectedBoardName = boardName;
    if (Array.isArray(state.boardMembersById[boardId]) && state.boardMembersById[boardId].length) {
      onChange();
      return;
    }
    state.boardMembersLoading = true;
    onChange();
    const [res] = await Promise.all([
      safeTool('get_index_profile', { dataset: 'members', kind: state.sectorKind, board_id: boardId }, { scope: 'market' }),
      loadAllQuotes(false),
    ]);
    state.boardMembersLoading = false;
    if (res.ok && res.rows.length) {
      state.boardMembersById = { ...state.boardMembersById, [boardId]: res.rows };
    }
    onChange();
  }

  async function loadLiveMacroTape(refresh = false, ticket = null) {
    await Promise.allSettled([
      (async () => {
        let r = await safeTool('get_index_quote', { index_set: 'macro-tape-v1', refresh }, { scope: 'market', refresh, acceptPartial: true });
        if ((!r.ok || !r.rows.length) && !refresh) {
          r = await safeTool('get_index_quote', { index_set: 'macro-tape-v1', refresh: true }, { scope: 'market', refresh: true, acceptPartial: true });
        }
        if ((ticket !== null && ticket !== generation) || !r.ok || !r.rows.length) return;
        for (const row of r.rows) {
          if (!row || typeof row !== 'object') continue;
          const id = String(row.index_id || row.code || row.symbol || '').trim().toUpperCase();
          if (!id || !['FTSE_A50', 'USDCNH', 'DXY', 'COMEXGC'].includes(id)) continue;
          const price = toNum(row.price);
          if (price === null) continue;
          const isFx = Boolean(row.is_fx) || id === 'USDCNH' || id === 'DXY';
          const defaultLabels = {
            FTSE_A50: '富时A50期指',
            USDCNH: '离岸人民币',
            DXY: '美元指数',
            COMEXGC: 'COMEX黄金',
          };
          crossAssetBuckets.macro.set(id, {
            id,
            code: String(row.symbol || row.code || id),
            label: cleanSecurityName(row.name || defaultLabels[id] || id),
            category: id === 'COMEXGC' ? 'commodity' : 'equity_fx',
            price,
            change_pct: toNum(row.change_pct ?? row.pct_chg),
            change_bp: null,
            unit: '',
            digits: id === 'USDCNH' ? 4 : 2,
            as_of: String(row.as_of || r.asOf || ''),
            provider: String(row.provider || 'sina'),
            asset_type: id === 'COMEXGC' ? 'commodity' : isFx ? 'fx' : 'index',
          });
        }
        rebuildCrossAssetItems();
        onChange();
      })(),
      ...COMMODITY_TAPE_SPEC.map(async (spec) => {
        const r = await safeTool('get_commodity_spot', { asset: spec.asset, limit: 2 }, { scope: 'market', refresh, acceptPartial: true });
        if ((ticket !== null && ticket !== generation) || !r.ok || !r.rows.length) return;
        const latest = r.rows.at(-1);
        const price = toNum(latest?.price ?? latest?.close);
        if (price === null) return;
        let pct = toNum(latest?.change_pct);
        if (pct === null) {
          const pre = toNum(latest?.pre_close);
          if (pre !== null && pre > 0) pct = ((price - pre) / pre) * 100;
        }
        crossAssetBuckets.commodity.set(spec.asset, {
          id: spec.asset,
          code: spec.asset,
          label: spec.label,
          category: 'commodity',
          price,
          change_pct: pct,
          change_bp: null,
          unit: String(latest?.unit || spec.unit),
          digits: spec.digits,
          as_of: String(latest?.quote_date || latest?.date || latest?.trade_date || r.asOf || ''),
          provider: 'ext_global_commodity',
          asset_type: 'commodity',
        });
        rebuildCrossAssetItems();
        onChange();
      }),
    ]);
  }

  async function loadLakeAnchors(refresh = false, ticket = null) {
    if (!refresh && secondaryHydrated.lakeAnchors) return;
    const res = await safeGetJson('/market/lake-anchors', null);
    if (ticket !== null && ticket !== generation) return;
    secondaryHydrated.lakeAnchors = true;
    if (!res || !res.available) return;

    const prevAmt = toNum(res.prev_a_share_turnover?.total_amount);
    if (prevAmt !== null && prevAmt > 0) {
      state.prevDayTotalAmount = prevAmt;
      state.prevDayTurnoverDate = String(res.prev_a_share_turnover?.trade_date || '');
    }

    const yields = res.yields && typeof res.yields === 'object' ? res.yields : {};
    const cn10 = yields.cn_10y;
    const us10 = yields.us_10y;
    if (cn10 && toNum(cn10.value) !== null) {
      crossAssetBuckets.rate.set('CN_10Y', {
        id: 'CN_10Y',
        code: 'CN10Y',
        label: '中债10Y',
        category: 'rate',
        price: toNum(cn10.value),
        change_pct: null,
        change_bp: toNum(cn10.change_bp),
        unit: '%',
        digits: 2,
        as_of: String(cn10.date || res.as_of || ''),
        provider: 'pit_lake',
        asset_type: 'rate',
      });
    }
    if (us10 && toNum(us10.value) !== null) {
      crossAssetBuckets.rate.set('US_10Y', {
        id: 'US_10Y',
        code: 'US10Y',
        label: '美债10Y',
        category: 'rate',
        price: toNum(us10.value),
        change_pct: null,
        change_bp: toNum(us10.change_bp),
        unit: '%',
        digits: 2,
        as_of: String(us10.date || res.as_of || ''),
        provider: 'pit_lake',
        asset_type: 'rate',
      });
    }
    rebuildCrossAssetItems();
    onChange();
  }

  async function loadCrossAssetEtfs(refresh = false, ticket = null) {
    if (!refresh && secondaryHydrated.etfs) return;
    await Promise.allSettled(
      STAGE2_CROSS_ASSET_ETFS.map(async (item) => {
        if (!refresh && state.crossAssetByCode[item.code]) return;
        const r = await safeTool('get_fund_quote', { windcode: item.code }, { scope: 'market', refresh });
        if ((ticket === null || ticket === generation) && r.ok && r.rows.length) {
          const latest = r.rows.at(-1);
          if (latest) {
            state.crossAssetByCode = { ...state.crossAssetByCode, [item.code]: latest };
            const price = toNum(latest.price ?? latest.unit_nav ?? latest.close);
            if (price !== null) {
              crossAssetBuckets.etf.set(item.code, {
                id: item.code,
                code: item.code,
                label: item.label,
                category: 'etf',
                price,
                change_pct: toNum(latest.change_pct ?? latest.daily_change_pct),
                change_bp: null,
                unit: '',
                digits: 3,
                as_of: String(latest.date || latest.trade_date || r.asOf || ''),
                provider: 'fund_nav',
                href: `#/assets?view=overview&asset=${encodeURIComponent(item.code)}&asset_type=etf`,
                asset_type: 'etf',
              });
            }
          }
        }
      }),
    );
    if (ticket !== null && ticket !== generation) return;
    secondaryHydrated.etfs = true;
    rebuildCrossAssetItems();
    onChange();
  }

  async function loadActiveHoldings(refresh = false, ticket = null) {
    if (!refresh && secondaryHydrated.holdings) return;
    let res = null;
    try {
      if (typeof api?.pitCockpitJournal === 'function') {
        res = await api.pitCockpitJournal({ limit: 200 });
      } else {
        res = await safeGetJson('/pit-cockpit/journal?limit=200', null);
      }
    } catch (err) {
      safeLog('market_hub_holdings_failed', { status: err?.code || 'failed' });
      res = null;
    }
    if (ticket !== null && ticket !== generation) return;
    secondaryHydrated.holdings = true;
    const entries = Array.isArray(res?.entries) ? res.entries : [];
    const next = {};
    for (const entry of entries) {
      if (!entry || typeof entry !== 'object') continue;
      const status = String(entry.status || 'OPEN').toUpperCase();
      const action = String(entry.action || '').toLowerCase();
      if (status === 'CLOSED' || action === 'skip') continue;
      const sym = normalizeSymbol(entry.symbol || entry.asset || entry.code);
      if (!sym || next[sym]) continue;
      next[sym] = {
        symbol: sym,
        name: cleanSecurityName(entry.name || sym),
        action: entry.action || 'buy',
        status,
        trade_date: entry.trade_date || '',
        framework_id: entry.framework_id ?? null,
        entry_id: entry.entry_id || '',
        veto_triggered_at_entry: Boolean(entry.veto_triggered_at_entry),
        veto_reasons: Array.isArray(entry.veto_reasons) ? entry.veto_reasons : [],
        logic_alert: entry.logic_alert ?? null,
        logic_link: entry.logic_link ?? null,
      };
    }
    state.holdingsBySymbol = next;
    onChange();
  }

  async function loadPitOverview(refresh = false, ticket = null) {
    if (!refresh && secondaryHydrated.pitOverview) return;
    let res = null;
    try {
      if (typeof api?.pitCockpitOverview === 'function') {
        res = await api.pitCockpitOverview();
      } else {
        res = await safeGetJson('/pit-cockpit/overview', null);
      }
    } catch (err) {
      safeLog('market_hub_pit_overview_failed', { status: err?.code || 'failed' });
      res = null;
    }
    if (ticket !== null && ticket !== generation) return;
    secondaryHydrated.pitOverview = true;
    if (res && typeof res === 'object' && res.available) {
      state.pitOverview = res;
      onChange();
    } else if (res && res.available === false) {
      state.pitOverview = null;
    }
  }

  async function loadPitVetoes(refresh = false, ticket = null) {
    if (!refresh && secondaryHydrated.vetoes) return;
    let res = null;
    try {
      if (typeof api?.pitCockpitVetoes === 'function') {
        res = await api.pitCockpitVetoes({ limit: 200 });
      } else {
        res = await safeGetJson('/pit-cockpit/vetoes?limit=200', null);
      }
    } catch (err) {
      safeLog('market_hub_pit_vetoes_failed', { status: err?.code || 'failed' });
      res = null;
    }
    if (ticket !== null && ticket !== generation) return;
    secondaryHydrated.vetoes = true;
    const items = Array.isArray(res?.items) ? res.items : [];
    const next = {};
    for (const item of items) {
      if (!item || typeof item !== 'object') continue;
      const sym = normalizeSymbol(item.symbol || item.asset || item.code);
      if (!sym) continue;
      const reasons = Array.isArray(item.reasons)
        ? item.reasons.filter((x) => typeof x === 'string' && x.trim())
        : [];
      next[sym] = {
        symbol: sym,
        name: cleanSecurityName(item.name || sym),
        trade_date: item.trade_date || res?.trade_date || '',
        reasons,
        sector_sw1: item.sector_sw1 ?? null,
      };
    }
    state.vetoesBySymbol = next;
    onChange();
  }

  async function loadLogicThemes(refresh = false, ticket = null) {
    if (!refresh && secondaryHydrated.logicThemes) return;
    const [themesRes, entitiesRes] = await Promise.all([
      safeGetJson('/logic/themes', null),
      safeGetJson('/logic/entities', null),
    ]);
    if (ticket !== null && ticket !== generation) return;
    secondaryHydrated.logicThemes = true;
    const rawThemes = Array.isArray(themesRes?.items) ? themesRes.items : Array.isArray(themesRes) ? themesRes : [];
    const rawEntities = Array.isArray(entitiesRes?.items) ? entitiesRes.items : Array.isArray(entitiesRes) ? entitiesRes : [];

    // Group active Logic OS entities by primary & secondary theme slugs for deterministic symbol matching.
    const entitiesBySlug = new Map();
    for (const ent of rawEntities) {
      if (!ent || typeof ent !== 'object' || ent.archived) continue;
      const sym = normalizeSymbol(ent.symbol || ent.code || ent.asset);
      if (!sym) continue;
      const record = { symbol: sym, name: cleanSecurityName(ent.name || sym), id: ent.id };
      const slugs = new Set();
      if (ent.primary_theme_slug) slugs.add(String(ent.primary_theme_slug));
      if (Array.isArray(ent.secondary_themes)) {
        for (const s of ent.secondary_themes) {
          if (typeof s === 'string' && s.trim()) slugs.add(s.trim());
        }
      }
      for (const slug of slugs) {
        if (!entitiesBySlug.has(slug)) entitiesBySlug.set(slug, []);
        entitiesBySlug.get(slug).push(record);
      }
    }

    state.logicThemes = rawThemes
      .filter((t) => t && typeof t === 'object' && !t.archived)
      .map((t) => {
        const slug = String(t.slug || '');
        const attached = entitiesBySlug.get(slug) || [];
        if (!attached.length) return t;
        const existingEntities = Array.isArray(t.entities) ? t.entities : [];
        const existingSymbols = Array.isArray(t.symbols) ? t.symbols : [];
        const symbolSet = new Set([...existingSymbols, ...attached.map((e) => e.symbol)]);
        return {
          ...t,
          entities: [...existingEntities, ...attached],
          symbols: Array.from(symbolSet),
        };
      });
    onChange();
  }

  async function loadPreviewTimeshare(symbol) {
    if (!symbol || /\.BJ$/i.test(symbol)) return;
    if (state.previewTsBySymbol[symbol]?.points?.length) return;
    state.previewTsLoading = true;
    onChange();
    const today = beijingTodayYmd(0);
    let minuteBars = [];
    const r1 = await safeTool('get_stock_quote', { assets: [symbol], begin: `${today} 09:25:00`, end: `${today} 15:00:00` }, { scope: 'market' });
    if (r1.ok && r1.rows.length) {
      minuteBars = normalizeMinuteBars(r1.rows, symbol);
    }
    if (!minuteBars.length) {
      const r2 = await safeTool('get_stock_kline', { asset: symbol, start_date: beijingTodayYmd(-7), end_date: today, period: '1m' }, { scope: 'market' });
      if (r2.ok && r2.rows.length) {
        minuteBars = normalizeMinuteBars(r2.rows, symbol);
      }
    }
    state.previewTsLoading = false;
    if (minuteBars.length) {
      const q = state.allQuotes.find((r) => r.asset === symbol) || null;
      const px = toNum(q?.price);
      const chg = toNum(q?.change);
      const prevClose = px !== null && chg !== null ? px - chg : toNum(q?.previous_close);
      const timeline = buildIntradayTimeline(minuteBars, { prevClose, days: 1 });
      if (timeline) {
        state.previewTsBySymbol = { ...state.previewTsBySymbol, [symbol]: timeline };
      }
    }
    onChange();
  }

  async function loadPreviewKline(symbol) {
    if (!symbol || /\.BJ$/i.test(symbol)) return;
    if (Array.isArray(state.previewBarsBySymbol[symbol]) && state.previewBarsBySymbol[symbol].length >= 2) return;
    state.previewLoading = true;
    onChange();
    const res = await safeTool(
      'get_stock_kline',
      { asset: symbol, view: 'history', adjustment: 'qfq', start_date: beijingTodayYmd(-100), end_date: beijingTodayYmd(-1) },
      { scope: 'market' },
    );
    state.previewLoading = false;
    if (res.ok && res.rows.length) {
      state.previewBarsBySymbol = { ...state.previewBarsBySymbol, [symbol]: res.rows };
    }
    onChange();
  }

  async function openStockPreview(symbol, name = '', siblingList = null) {
    if (!symbol) return;
    state.previewSymbol = symbol;
    state.previewName = name || symbol;
    if (Array.isArray(siblingList) && siblingList.length) {
      state.previewList = siblingList;
    }
    syncWatchedSet();
    onChange();
    if (state.previewTab === 'timeshare') {
      await loadPreviewTimeshare(symbol);
    } else {
      await loadPreviewKline(symbol);
    }
  }

  function stepPreview(delta) {
    const list = Array.isArray(state.previewList) ? state.previewList : [];
    if (!list.length || !state.previewSymbol) return;
    const idx = list.findIndex((it) => it.symbol === state.previewSymbol);
    const nextIdx = idx < 0 ? 0 : (idx + delta + list.length) % list.length;
    const item = list[nextIdx];
    if (item?.symbol) void openStockPreview(item.symbol, item.name);
  }

  async function loadGlobalIndices(refresh = false, ticket = null) {
    const hasLivePrice = (rows) => Array.isArray(rows) && rows.some((row) => toNum(row?.price) !== null);
    let [r, ext] = await Promise.all([
      safeTool('get_index_quote', { index_set: 'global-v1', refresh }, { scope: 'market', refresh, acceptPartial: true }),
      safeTool('get_index_quote', { index_set: 'global-extended-v1', refresh }, { scope: 'market', refresh, acceptPartial: true }),
    ]);
    if (!refresh) {
      const retries = [];
      if (!r.ok || !hasLivePrice(r.rows)) {
        retries.push(
          safeTool('get_index_quote', { index_set: 'global-v1', refresh: true }, { scope: 'market', refresh: true, acceptPartial: true })
            .then((next) => { r = next; }),
        );
      }
      if (!ext.ok || !hasLivePrice(ext.rows)) {
        retries.push(
          safeTool('get_index_quote', { index_set: 'global-extended-v1', refresh: true }, { scope: 'market', refresh: true, acceptPartial: true })
            .then((next) => { ext = next; }),
        );
      }
      if (retries.length) await Promise.allSettled(retries);
    }
    let rows = r.ok && r.rows.length ? [...r.rows] : [];
    const needsCnFill = !rows.length || rows.some((row) => String(row?.market || '').toUpperCase() === 'CN' && toNum(row?.price) === null);
    if (needsCnFill) {
      const core = await safeTool('get_index_quote', { index_set: 'core-v1', refresh: true }, { scope: 'market', refresh: true, acceptPartial: true });
      if (core.ok && core.rows.length) {
        const coreByCode = new Map(core.rows.map((c) => [String(c.asset || c.code || '').toUpperCase(), c]));
        if (rows.length) {
          rows = rows.map((row) => {
            if (toNum(row?.price) !== null) return row;
            const c = coreByCode.get(String(row.code || row.asset || '').toUpperCase());
            return c ? { ...row, price: c.price, change: c.change, change_pct: c.change_pct, as_of: c.as_of || row.as_of } : row;
          });
        } else {
          rows = core.rows
            .filter((c) => ['000001.SH', '000300.SH', '399006.SZ'].includes(String(c.asset || '').toUpperCase()))
            .map((c) => ({ ...c, market: 'CN', code: c.asset || c.code, index_id: c.asset || c.code }));
        }
      }
    }
    // Merge STAR_ALL (CN) and HXC (US) from global-extended-v1 without mutating frozen global-v1 rows.
    if (ext.ok && ext.rows.length) {
      const existingIds = new Set(
        rows.map((row) => String(row?.index_id || row?.code || '').trim().toUpperCase()).filter(Boolean),
      );
      for (const extRow of ext.rows) {
        if (!extRow || typeof extRow !== 'object') continue;
        const eid = String(extRow.index_id || '').trim().toUpperCase();
        const code = String(extRow.code || '').trim().toUpperCase();
        const isExtended = EXTENDED_INDEX_IDS.has(eid) || code === '000680.SH' || code === 'HXC';
        if (!isExtended) continue;
        if (existingIds.has(eid) || (code && existingIds.has(code))) continue;
        if (toNum(extRow.price) === null) continue;
        rows.push(extRow);
        if (eid) existingIds.add(eid);
        if (code) existingIds.add(code);
      }
    }
    if ((ticket === null || ticket === generation) && rows.length) {
      state.globalIndices = rows;
      onChange();
    }
  }

  function kickOffDashboardSecondary(refresh, ticket) {
    state.secondaryLoading = true;
    secondaryPromise = Promise.allSettled([
      loadLiveMacroTape(refresh, ticket),
      loadLakeAnchors(refresh, ticket),
      loadCrossAssetEtfs(refresh, ticket),
      loadScaleIndices(refresh, ticket).then(() => { if (ticket === generation) onChange(); }),
      loadLimitUp(refresh, ticket).then(() => { if (ticket === generation) onChange(); }),
      loadPitOverview(refresh, ticket),
      loadPitVetoes(refresh, ticket),
      loadLogicThemes(refresh, ticket),
    ]).finally(() => {
      if (ticket === generation) {
        state.secondaryLoading = false;
        onChange();
      }
    });
    return secondaryPromise;
  }

  async function loadDashboard({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    state.secondaryLoading = true;
    syncWatchedSet();
    onChange();

    // Stage 1 (immediate core): global indices (+ extended), all quotes, today's sector flows, active holdings.
    // Keep Stage 1 isolated from Stage 2 so HTTP/1.1 connection slots (6/host) are not saturated by secondary klines.
    await Promise.allSettled([
      loadGlobalIndices(refresh, ticket),
      loadAllQuotes(refresh, ticket).then(() => { if (ticket === generation) onChange(); }),
      loadSectorFlows('industry', 'today', refresh).then(() => { if (ticket === generation) onChange(); }),
      loadActiveHoldings(refresh, ticket),
    ]);
    if (ticket !== generation) return;
    state.loading = false;
    state.loaded.dashboard = true;
    state.lastUpdatedAt = stampNow();
    syncWatchedSet();
    onChange();

    // Stage 2 (async non-blocking secondary): true cross-asset tape, lake anchors, scale klines, limit-up, PIT overview/vetoes, Logic themes.
    void kickOffDashboardSecondary(refresh, ticket);
  }

  async function loadRanking({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    onChange();
    await loadAllQuotes(refresh, ticket);
    if (ticket !== generation) return;
    state.loading = false;
    state.loaded.ranking = true;
    state.lastUpdatedAt = stampNow();
    onChange();
    // Non-blocking enrichment for holdings/veto/theme badges in ranking & preview drawer.
    secondaryPromise = Promise.allSettled([
      loadActiveHoldings(false, ticket),
      loadPitVetoes(false, ticket),
      loadLogicThemes(false, ticket),
    ]);
  }

  async function loadSectors({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    onChange();
    await Promise.allSettled([
      loadLimitUp(refresh, ticket),
      loadSectorFlows(state.sectorKind, state.sectorPeriod, refresh),
      loadAllQuotes(false, ticket),
    ]);
    if (ticket !== generation) return;
    state.loading = false;
    state.loaded.sectors = true;
    state.lastUpdatedAt = stampNow();
    onChange();
    secondaryPromise = Promise.allSettled([
      loadActiveHoldings(false, ticket),
      loadPitVetoes(false, ticket),
      loadLogicThemes(false, ticket),
    ]);
  }

  async function activate(route = {}, { refresh = false } = {}) {
    const view = resolveHubView(route?.marketView);
    state.activeView = view;
    syncWatchedSet();
    startLivePolling();
    if (view === 'ranking') {
      if (refresh || !state.loaded.ranking || !state.allQuotes.length) await loadRanking({ refresh });
      else onChange();
      return;
    }
    if (view === 'sectors') {
      if (route?.marketBoardId && route.marketBoardId !== state.selectedBoardId) {
        void loadBoardMembers(route.marketBoardId);
      }
      if (refresh || !state.loaded.sectors) await loadSectors({ refresh });
      else onChange();
      return;
    }
    if (refresh || !state.loaded.dashboard) await loadDashboard({ refresh });
    else onChange();
  }

  function cancel() {
    generation += 1;
    stopLivePolling();
    state.loading = false;
  }

  function setPreviewTab(nextTab) {
    const resolved = nextTab === 'timeshare' ? 'timeshare' : 'kline';
    if (resolved === state.previewTab) return;
    state.previewTab = resolved;
    onChange();
    if (state.previewSymbol) {
      if (resolved === 'timeshare') void loadPreviewTimeshare(state.previewSymbol);
      else void loadPreviewKline(state.previewSymbol);
    }
  }

  function closePreview() {
    if (!state.previewSymbol) return;
    state.previewSymbol = '';
    state.previewName = '';
    onChange();
  }

  function toggleWatchlist(symbol, name = '') {
    if (!symbol || !onToggleWatchlist) return;
    return Promise.resolve(onToggleWatchlist({ symbol, name: name || symbol })).finally(() => {
      syncWatchedSet();
      onChange();
    });
  }

  function openRecap() {
    const breadth = computeMarketBreadth(state.allQuotes, state.limitUpRows);
    const turnoverComparison = computeTurnoverComparison(
      breadth.totalAmount,
      state.prevDayTotalAmount,
      new Date(),
      state.quotesPreviousSession,
    );
    const prompt = buildMarketRecapPrompt(state, breadth, turnoverComparison);
    onOpenRecap?.(prompt);
    return prompt;
  }

  function buildBriefSnapshot() {
    const breadth = computeMarketBreadth(state.allQuotes, state.limitUpRows);
    const turnoverComparison = computeTurnoverComparison(
      breadth.totalAmount,
      state.prevDayTotalAmount,
      new Date(),
      state.quotesPreviousSession,
    );
    const quoteBySym = new Map();
    for (const q of Array.isArray(state.allQuotes) ? state.allQuotes : []) {
      const sym = normalizeSymbol(q);
      if (sym) {
        quoteBySym.set(sym, q);
        const c6 = extractCode6(sym);
        if (/^\d{6}$/.test(c6)) quoteBySym.set(c6, q);
      }
    }
    // Strictly sanitized holdings: ONLY symbol, name, change_pct (NEVER monetary sizes or secrets).
    const holdings = Object.values(state.holdingsBySymbol || {})
      .filter((h) => h && typeof h === 'object')
      .slice(0, 30)
      .map((h) => {
        const sym = normalizeSymbol(h);
        const q = quoteBySym.get(sym) || quoteBySym.get(extractCode6(sym)) || null;
        return {
          symbol: sym || h.symbol,
          name: cleanSecurityName(q?.name || h.name || sym),
          change_pct: toNum(q?.change_pct),
        };
      });
    const topFlows = [...(Array.isArray(state.industryFlows) ? state.industryFlows : [])]
      .filter((r) => toNum(r?.main_net) !== null)
      .sort((a, b) => (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity))
      .slice(0, 8)
      .map((f) => ({
        name: f.name,
        change_pct: toNum(f.change_pct),
        main_net: toNum(f.main_net),
      }));
    return {
      trade_date: state.quotesTradeDate || beijingTodayYmd(),
      quotes_previous_session: Boolean(state.quotesPreviousSession),
      global_indices: (Array.isArray(state.globalIndices) ? state.globalIndices : [])
        .filter((r) => toNum(r?.price) !== null)
        .map((r) => ({
          index_id: r.index_id,
          code: r.code || r.index_id,
          name: cleanSecurityName(r.name || r.index_id),
          market: r.market,
          price: toNum(r.price),
          change_pct: toNum(r.change_pct),
        })),
      cross_assets: (Array.isArray(state.crossAssetItems) ? state.crossAssetItems : []).map((c) => ({
        id: c.id,
        code: c.code,
        label: c.label,
        price: toNum(c.price),
        change_pct: toNum(c.change_pct),
        change_bp: toNum(c.change_bp),
        unit: c.unit || '',
        as_of: c.as_of || '',
      })),
      breadth: {
        up: breadth.up,
        down: breadth.down,
        flat: breadth.flat,
        total_valid: breadth.totalValid,
        limit_up: breadth.limitUp,
        limit_down: breadth.limitDown,
        total_amount: breadth.totalAmount,
        median_pct: breadth.medianPct,
        prev_total_amount: state.prevDayTotalAmount,
        prev_turnover_date: state.prevDayTurnoverDate || null,
        delta_amount: turnoverComparison.deltaAmount,
        delta_pct: turnoverComparison.deltaPct,
        estimated_full_day_amount: turnoverComparison.estimatedFullDayAmount,
        is_intraday_estimate: turnoverComparison.isIntradayEstimate,
      },
      limit_up_top: (Array.isArray(state.limitUpRows) ? state.limitUpRows : []).slice(0, 8).map((r) => ({
        symbol: r.symbol,
        name: r.name,
        streak: r.streak,
        industry: r.industry,
        seal_fund: r.sealFund,
      })),
      sector_flows_top: topFlows,
      pit_soil:
        state.pitOverview?.available && state.pitOverview?.market_state
          ? {
              regime_label: state.pitOverview.market_state.regime_label || null,
              as_of_date: state.pitOverview.market_state.as_of_date || null,
              sentiment_phase: state.pitOverview.market_state.sentiment_phase || null,
              regime_headline: state.pitOverview.allocation?.regime_headline || null,
            }
          : null,
      holdings,
    };
  }

  async function openBriefPush() {
    state.briefPushOpen = true;
    state.briefPushLoading = true;
    state.briefPushError = '';
    onChange();
    try {
      const res = await api.request('/market/brief/push', {
        method: 'POST',
        body: { dry_run: true, snapshot: buildBriefSnapshot() },
        userAction: true,
      });
      state.briefPushPreview = res && typeof res === 'object' ? res : null;
      state.briefPushLoading = false;
      onChange();
      return state.briefPushPreview;
    } catch (err) {
      safeLog('market_hub_brief_preview_failed', { status: err?.code || 'failed' });
      state.briefPushError = err?.message || '生成速报预览失败，请稍后重试';
      state.briefPushLoading = false;
      onChange();
      return null;
    }
  }

  async function sendBriefPush(channelId = null) {
    if (state.briefPushSending) return null;
    state.briefPushSending = true;
    state.briefPushError = '';
    onChange();
    try {
      const res = await api.request('/market/brief/push', {
        method: 'POST',
        body: {
          dry_run: false,
          channel_id: channelId || null,
          snapshot: buildBriefSnapshot(),
        },
        userAction: true,
      });
      if (res && typeof res === 'object') {
        state.briefPushPreview = {
          ...(state.briefPushPreview || {}),
          ...res,
        };
      }
      state.briefPushSending = false;
      onChange();
      return res;
    } catch (err) {
      safeLog('market_hub_brief_send_failed', { status: err?.code || 'failed' });
      state.briefPushError = err?.message || '推送速报失败，请稍后重试';
      state.briefPushSending = false;
      onChange();
      return null;
    }
  }

  function closeBriefPush() {
    state.briefPushOpen = false;
    state.briefPushError = '';
    onChange();
  }

  function selectSectorKind(kind) {
    const next = kind === 'concept' ? 'concept' : 'industry';
    if (next === state.sectorKind) return;
    state.sectorKind = next;
    state.selectedBoardId = '';
    state.selectedBoardName = '';
    void loadSectors({ refresh: false });
  }

  function selectSectorPeriod(period) {
    if (!PERIOD_LABELS[period] || period === state.sectorPeriod) return;
    state.sectorPeriod = period;
    void loadSectors({ refresh: false });
  }

  function selectBoard(boardId, boardName = '') {
    if (boardId) void loadBoardMembers(boardId, boardName);
  }

  function closeBoard() {
    if (!state.selectedBoardId) return;
    state.selectedBoardId = '';
    state.selectedBoardName = '';
    onChange();
  }

  return {
    state,
    activate,
    cancel,
    waitForSecondary: () => secondaryPromise,
    runLivePollTick,
    openPreview: openStockPreview,
    setPreviewTab,
    stepPreview,
    closePreview,
    toggleWatchlist,
    openRecap,
    openBriefPush,
    sendBriefPush,
    closeBriefPush,
    selectSectorKind,
    selectSectorPeriod,
    selectBoard,
    closeBoard,
  };
}

export function createMarketHubAdapter({
  api,
  getState,
  render,
  getToastController,
  safeLog: logFn,
  onOpenDetail,
  onOpenFinGPT = null,
}) {
  const account = () => String(globalThis.__RWB_USER_ID__ || getState?.()?.account?.id || 'single-user');
  let session = null;
  const isHubRoute = (r) => r?.page === 'market';
  const current = (scope) => scope && scope === session && scope.account === account() && isHubRoute(getState().route);
  const warn = (message) => getToastController?.()?.show(message, { tone: 'warning', duration: 3000 });

  function handoffToFinGPT(prompt, toastText = '已预填至 FinGPT（未自动发送）') {
    const cleanPrompt = String(prompt || '').trim();
    if (!cleanPrompt) return;
    const accountNamespace = account();
    if (typeof onOpenFinGPT === 'function') {
      onOpenFinGPT({ accountNamespace, prompt: cleanPrompt });
      return;
    }
    let handled = false;
    if (typeof globalThis.window?.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      const ev = new CustomEvent(MARKET_FINGPT_HANDOFF_EVENT, {
        cancelable: true,
        detail: { accountNamespace, prompt: cleanPrompt },
      });
      globalThis.window.dispatchEvent(ev);
      handled = ev.defaultPrevented;
    }
    if (!handled && globalThis.location) {
      globalThis.location.hash = '#/fingpt?view=ask';
    }
    if (toastText) {
      getToastController?.()?.show(toastText, { tone: 'info', duration: 2400 });
    }
  }

  function handoffToLogicIntake(payload = {}) {
    const title = String(payload.title || '').trim();
    const text = String(payload.text || title || '').trim();
    const rawDate = String(payload.doc_date || '').trim();
    const matchedDate = rawDate.match(/(\d{4}-\d{2}-\d{2})/);
    const record = {
      title,
      text,
      source_label: String(payload.source_label || '市场终端').trim() || undefined,
      evidence_tier: payload.evidence_tier || 'L2',
      doc_date: matchedDate ? matchedDate[1] : beijingTodayYmd(),
      target_symbol: String(payload.target_symbol || '').trim() || undefined,
      ...(payload.target_theme_slug ? { target_theme_slug: payload.target_theme_slug } : {}),
      origin_href: String(payload.origin_href || globalThis.location?.hash || '#/market'),
    };
    try {
      globalThis.sessionStorage?.setItem(LOGIC_INTAKE_HANDOFF_KEY, JSON.stringify(record));
    } catch {
      // Ignore storage errors in restricted environments
    }
    getToastController?.()?.show(`已送入逻辑拆解：「${title.slice(0, 22) || '市场异动'}」`, { tone: 'info', duration: 2400 });
    if (globalThis.location) {
      globalThis.location.hash = '#/frameworks?intake=1';
    }
  }

  async function readLists() {
    const result = await api.watchlists();
    if (!Array.isArray(result?.items) || result.items.some((list) => !list?.id || !Array.isArray(list.items))) {
      throw new Error('Invalid watchlists response');
    }
    return result.items;
  }

  function watchedSymbols() {
    const out = new Set();
    if (!current(session)) return out;
    for (const list of session.lists || []) {
      for (const item of list.items) {
        if (item.asset_type !== 'stock') continue;
        const symbol = watchlistSymbol(item);
        out.add(symbol);
        if (/^\d{6}\.(SH|SZ|BJ)$/.test(symbol)) out.add(symbol.slice(0, 6));
      }
    }
    return out;
  }

  function selection(lists, symbol) {
    const matches = lists.flatMap((list) =>
      list.items
        .filter((item) => watchlistSymbol(item) === symbol)
        .map((item) => ({ list, item })),
    );
    const first = matches[0];
    if (!first) return { key: '' };
    if (
      matches.length > 1 ||
      first.list !== lists[0] ||
      first.item.asset_type !== 'stock' ||
      (first.item.asset !== symbol && !/^(?!0+\.)\d{1,5}\.HK$/.test(first.item.asset))
    ) {
      return null;
    }
    return { key: first.item.asset, item: first.item };
  }

  const hub = createMarketHubController({
    api,
    onChange: () => { if (isHubRoute(getState().route)) render(); },
    getWatchlistSymbols: watchedSymbols,
    onToggleWatchlist: async ({ symbol, name }) => {
      const scope = session;
      if (!current(scope) || scope.busy) return;
      const asset = watchlistSymbol({ asset: symbol, asset_type: 'stock' });
      const before = scope.lists;
      scope.busy = true;
      try {
        const lists = await readLists();
        if (!current(scope)) return;
        scope.lists = lists;
        const primary = lists[0];
        if (!primary) return warn('请先在「资产 → 自选」中创建自选分组');
        const target = selection(lists, asset);
        if (!target) return warn('请到自选列表的「板块管理」中选择分组和原代码移除。');
        if (before?.[0]?.id !== primary.id || selection(before, asset)?.key !== target.key) {
          return warn('已刷新自选列表，请确认星标后再操作。');
        }
        const entry = { asset, name: name || asset, asset_type: 'stock' };
        if (target.key) {
          await api.request(`/watchlists/${encodeURIComponent(primary.id)}/items/${encodeURIComponent(target.key)}`, { method: 'DELETE', userAction: true });
        } else {
          await api.addWatchlistItem(primary.id, entry);
        }
        if (!current(scope)) return;
        const items = target.key ? primary.items.filter((item) => item !== target.item) : [...primary.items, entry];
        scope.lists = [{ ...primary, items }, ...lists.slice(1)];
        globalThis.document?.dispatchEvent?.(new CustomEvent('rwb-watchlists-changed', { detail: { account: scope.account } }));
        getToastController?.()?.show(`已将 ${entry.name} ${target.key ? '移出' : '加入'}自选`, { tone: target.key ? 'info' : 'success', duration: 2000 });
      } catch (err) {
        logFn?.('market_hub_watchlist_toggle_failed', { status: err?.code || 'failed' });
        if (current(scope)) warn(err?.status === 409 ? '请到自选列表的「板块管理」中按原代码移除。' : '更新自选失败，请稍后重试');
      } finally {
        scope.busy = false;
      }
    },
    onOpenRecap: (prompt) => {
      handoffToFinGPT(prompt, '已将今日市场实盘快照带入 FinGPT（未自动发送）');
    },
  });

  const { activate, cancel } = hub;
  hub.activate = async (...args) => {
    const scope = { account: account(), lists: null, busy: true };
    session = scope;
    const load = readLists()
      .then((lists) => {
        if (current(scope)) scope.lists = lists;
      })
      .catch((err) => {
        logFn?.('market_hub_watchlist_load_failed', { status: err?.code || 'failed' });
        if (current(scope)) warn('读取自选失败，请刷新后重试');
      })
      .finally(() => {
        scope.busy = false;
        if (current(scope)) {
          hub.state.watchedSet = watchedSymbols();
          render();
        }
      });
    await Promise.all([activate(...args), load]);
  };
  hub.cancel = () => {
    session = null;
    hub.state.watchedSet = new Set();
    cancel();
  };

  const callbacks = Object.freeze({
    onOpenDetail,
    onRefresh: () => { void hub.activate({ marketView: hub.state.activeView }, { refresh: true }); },
    onOpenRecap: () => { hub.openRecap(); },
    onOpenBriefPush: () => { void hub.openBriefPush(); },
    onCloseBriefPush: () => { hub.closeBriefPush(); },
    onSendBriefPush: (channelId) => hub.sendBriefPush(channelId),
    onAskStockAnomaly: (quoteOrItem, extra) => {
      const prompt = typeof quoteOrItem === 'string' ? quoteOrItem : buildStockAnomalyPrompt(quoteOrItem, extra);
      handoffToFinGPT(prompt, '已带入个股异动上下文至 FinGPT（未自动发送）');
    },
    onSendToLogicIntake: (payload) => { handoffToLogicIntake(payload); },
    onToggleWatchlist: (symbol, name) => hub.toggleWatchlist(symbol, name),
    onOpenPreview: (symbol, name, siblings) => { void hub.openPreview(symbol, name, siblings); },
    onPreviewTab: (tab) => { hub.setPreviewTab(tab); },
    onStepPreview: (delta) => { hub.stepPreview(delta); },
    onClosePreview: () => { hub.closePreview(); },
    onSelectSectorKind: (kind) => { hub.selectSectorKind(kind); },
    onSelectSectorPeriod: (period) => { hub.selectSectorPeriod(period); },
    onSelectBoard: (boardId, boardName) => { hub.selectBoard(boardId, boardName); },
    onCloseBoard: () => { hub.closeBoard(); },
  });

  function buildModel(route = {}) {
    const activeView = resolveHubView(route.marketView || hub.state.activeView || 'dashboard');
    return {
      ...hub.state,
      accountNamespace: route.accountNamespace || account(),
      watchedSet: current(session) ? hub.state.watchedSet : new Set(),
      activeView,
      legacyQuotesBanner: route.marketView === 'quotes',
      ...callbacks,
    };
  }

  return Object.assign(hub, { buildModel });
}
