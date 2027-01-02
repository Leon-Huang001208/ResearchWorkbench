/**
 * Wind-inspired high-density F5 right rail (dual-column on wide screens,
 * compact single-column fallback or user toggle) backed strictly by real
 * DataHub snapshots (orderBook, quote, watchlistExtended, klineRows,
 * financials, profile, fundFlow, margin, news, announcements).
 */

import { comparablePreviousClose, formatAssetPrice, hasFinancialPair, overseasMarket, overseasQuoteInfo, reportCurrency } from './asset-format.mjs';

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

function toNum(value) {
  if (value === null || value === undefined || value === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function toneOf(val) {
  const n = toNum(val);
  if (n === null || n === 0) return 'flat';
  return n > 0 ? 'up' : 'down';
}

function toneVs(val, ref) {
  const n = toNum(val);
  const r = toNum(ref);
  if (n === null || r === null || r <= 0 || n === r) return 'flat';
  return n > r ? 'up' : 'down';
}

function fmtPct(val, { signed = true, digits = 2 } = {}) {
  const n = toNum(val);
  if (n === null) return '--';
  const sign = signed && n > 0 ? '+' : '';
  return `${sign}${n.toFixed(digits)}%`;
}

function fmtRatio(val, digits = 2) {
  const n = toNum(val);
  return n === null ? '--' : n.toFixed(digits);
}

function fmtAmount(val, { signed = false } = {}) {
  const n = toNum(val);
  if (n === null) return '--';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e8) {
    const yi = abs / 1e8;
    return `${sign}${yi >= 1000 ? yi.toFixed(0) : yi >= 100 ? yi.toFixed(1) : yi.toFixed(2)}亿`;
  }
  if (abs >= 1e4) {
    const wan = abs / 1e4;
    return `${sign}${wan >= 100 ? wan.toFixed(1) : wan.toFixed(2)}万`;
  }
  return `${sign}${abs.toFixed(0)}`;
}

function fmtOverseasAmount(val) {
  const n = toNum(val);
  if (n === null) return '--';
  return n.toLocaleString('zh-CN', { maximumSignificantDigits: 15 });
}

function fmtVolumeLots(rawVol, { compact = false } = {}) {
  const n = toNum(rawVol);
  if (n === null) return '--';
  const lots = n / 100;
  const unit = compact ? '' : '手';
  if (lots >= 1e8) return `${(lots / 1e8).toFixed(2)}亿${unit}`;
  if (lots >= 1e4) return `${(lots / 1e4).toFixed(2)}万${unit}`;
  return `${Math.round(lots)}${unit}`;
}

function fmtPeriodShort(raw, compact = false) {
  const text = String(raw || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return text || '--';
  const yyyy = compact ? text.slice(2, 4) : text.slice(0, 4);
  const md = text.slice(5);
  if (md === '12-31') return compact ? `${yyyy}年` : `${yyyy}年报`;
  if (md === '09-30') return `${yyyy}Q3`;
  if (md === '06-30') return `${yyyy}H1`;
  if (md === '03-31') return `${yyyy}Q1`;
  return text.slice(2, 7);
}

function fmtReportTitle(raw) {
  const text = String(raw || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return text || '--';
  const yyyy = text.slice(0, 4);
  const md = text.slice(5);
  if (md === '12-31') return `${yyyy}年年报`;
  if (md === '09-30') return `${yyyy}年三季报`;
  if (md === '06-30') return `${yyyy}年中报`;
  if (md === '03-31') return `${yyyy}年一季报`;
  return text;
}

function fmtShortDate(raw) {
  const text = String(raw || '').trim();
  const m = /(\d{4})-(\d{2})-(\d{2})/.exec(text);
  return m ? `${m[2]}-${m[3]}` : text.slice(0, 10) || '--';
}

/** Determine CN A-share trading session status from an HH:MM:SS timestamp. */
export function detectTradingStatus(timeStr = '', quoteDate = '', now = new Date()) {
  const tm = /^(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(String(timeStr || '').trim());
  if (!tm) return '';
  const hh = Number(tm[1]);
  const mm = Number(tm[2]);
  const mins = hh * 60 + mm;
  const bjNow = new Date(now.getTime() + 480 * 60000);
  const todayStr = `${bjNow.getUTCFullYear()}-${String(bjNow.getUTCMonth() + 1).padStart(2, '0')}-${String(bjNow.getUTCDate()).padStart(2, '0')}`;
  if (quoteDate && /^\d{4}-\d{2}-\d{2}$/.test(quoteDate) && quoteDate !== todayStr) {
    return '已收盘';
  }
  const day = bjNow.getUTCDay();
  if (day === 0 || day === 6) return '已收盘';
  const nowMins = bjNow.getUTCHours() * 60 + bjNow.getUTCMinutes();
  if (nowMins >= 15 * 60 || mins >= 15 * 60) return '已收盘';
  if (nowMins >= 11 * 60 + 30 && nowMins < 13 * 60) return '午间休市';
  if (nowMins >= 9 * 60 + 15 && nowMins < 15 * 60) return '交易中';
  return '未开盘';
}

/** Derive compact Wind-style board/market micro-badges for CN stocks. */
export function deriveBoardBadges(symbol = '', profile = null, ext = null, marginRows = []) {
  const upper = String(symbol || '').trim().toUpperCase();
  const badges = [];
  const rawBoard = String(ext?.board || profile?.TRADE_MARKET || '').trim();
  if (/科创/.test(rawBoard) || /^68[89]\d{3}\.SH$/.test(upper)) badges.push('科创板');
  else if (/创业/.test(rawBoard) || /^30\d{4}\.SZ$/.test(upper)) badges.push('创业板');
  else if (/北交所|北京/.test(rawBoard) || upper.endsWith('.BJ')) badges.push('北交所');
  else if (/^(60\d{4}\.SH|00\d{4}\.SZ)$/.test(upper)) badges.push('主板');

  if (Array.isArray(marginRows) && marginRows.length > 0) badges.push('两融');
  return badges;
}

/** Derive limit-up / limit-down prices from extended snapshot or standard A-share rules. */
export function resolveLimitPrices(symbol = '', name = '', yclose = null, ext = null) {
  if (overseasMarket(symbol)) return { limitUp: null, limitDown: null };
  const extUp = toNum(ext?.limit_up_price);
  const extDown = toNum(ext?.limit_down_price);
  if (extUp !== null && extDown !== null && extUp > 0 && extDown > 0) {
    return { limitUp: extUp, limitDown: extDown };
  }
  const yc = toNum(yclose);
  if (yc === null || yc <= 0) return { limitUp: null, limitDown: null };
  const upper = String(symbol || '').toUpperCase();
  let ratio = 0.1;
  if (upper.endsWith('.BJ')) ratio = 0.3;
  else if (/^(68[89]\d{3}\.SH|30\d{4}\.SZ)$/.test(upper)) ratio = 0.2;
  else if (/^\*?ST/i.test(String(name || '').trim())) ratio = 0.05;
  return {
    limitUp: Number((yc * (1 + ratio)).toFixed(2)),
    limitDown: Number((yc * (1 - ratio)).toFixed(2)),
  };
}

function computeReturnPct(cur, base) {
  if (cur === null || base === null || base <= 0) return null;
  return ((cur - base) / base) * 100;
}

function computeTechSummary(klineRows = [], refPrice = null) {
  if (!Array.isArray(klineRows) || klineRows.length < 5 || refPrice === null || refPrice <= 0) return null;
  const closes = klineRows.map((b) => toNum(b?.close)).filter((v) => v !== null && v > 0);
  if (closes.length < 5) return null;
  const avgLast = (arr, n) => {
    if (arr.length < n) return null;
    let s = 0;
    for (let i = arr.length - n; i < arr.length; i += 1) s += arr[i];
    return s / n;
  };
  const ma5 = avgLast(closes, 5);
  const ma20 = avgLast(closes, 20);
  const ma60 = avgLast(closes, 60);
  const bias = (ma) => (ma !== null && ma > 0 ? ((refPrice - ma) / ma) * 100 : null);

  const vols = klineRows.map((b) => toNum(b?.volume)).filter((v) => v !== null && v >= 0);
  const vol5 = avgLast(vols, 5);
  const vol20 = avgLast(vols, 20);
  const volRatio5_20 = vol5 !== null && vol20 !== null && vol20 > 0 ? vol5 / vol20 : null;

  const amts = klineRows.map((b) => toNum(b?.amount ?? b?.turnover)).filter((v) => v !== null && v > 0);
  const avgAmt20 = avgLast(amts, Math.min(20, amts.length));

  const recent20 = klineRows.slice(-20);
  let hi20 = null;
  let lo20 = null;
  for (const b of recent20) {
    const h = toNum(b?.high ?? b?.close);
    const l = toNum(b?.low ?? b?.close);
    if (h !== null && (hi20 === null || h > hi20)) hi20 = h;
    if (l !== null && (lo20 === null || l < lo20)) lo20 = l;
  }
  const amp20 = hi20 !== null && lo20 !== null && lo20 > 0 ? ((hi20 - lo20) / lo20) * 100 : null;

  const b5 = bias(ma5);
  const b20 = bias(ma20);
  const b60 = bias(ma60);
  return [
    { k: 'MA5偏离', v: fmtPct(b5, { signed: true, digits: 1 }), tone: toneOf(b5) },
    { k: 'MA20偏离', v: fmtPct(b20, { signed: true, digits: 1 }), tone: toneOf(b20) },
    { k: 'MA60偏离', v: fmtPct(b60, { signed: true, digits: 1 }), tone: toneOf(b60) },
    { k: '5/20量比', v: volRatio5_20 !== null ? `${volRatio5_20.toFixed(2)}x` : '--', tone: 'flat' },
    { k: '20日均额', v: fmtAmount(avgAmt20), tone: 'flat' },
    { k: '20日振幅', v: amp20 !== null ? fmtPct(amp20, { signed: false, digits: 1 }) : '--', tone: 'flat' },
  ];
}

function buildFinancialPeriodMap(financials = []) {
  const map = new Map();
  for (const r of financials) {
    const d = String(r?.REPORTDATE || r?.report_date || '').slice(0, 10);
    if (/^\d{4}-\d{2}-\d{2}$/.test(d) && !map.has(d)) map.set(d, r);
  }
  return map;
}

function computeFinancialYoYPct(row, fieldKeys, directKeys, periodMap) {
  for (const k of directKeys) {
    const direct = toNum(row?.[k]);
    if (direct !== null) return direct;
  }
  const d = String(row?.REPORTDATE || row?.report_date || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) return null;
  const prevDate = `${Number(d.slice(0, 4)) - 1}${d.slice(4)}`;
  const prevRow = periodMap.get(prevDate);
  if (!prevRow || reportCurrency(row) !== reportCurrency(prevRow)) return null;
  let cur = null;
  let prev = null;
  for (const k of fieldKeys) {
    if (cur === null) cur = toNum(row?.[k]);
    if (prev === null) prev = toNum(prevRow?.[k]);
  }
  if (cur === null || prev === null || prev === 0) return null;
  return ((cur - prev) / Math.abs(prev)) * 100;
}

/** Build a complete Wind-style right rail view model from live DataHub state. */
export function buildWindRailViewModel({
  dh = null,
  ext = null,
  now = new Date(),
} = {}) {
  if (!dh || dh.assetType !== 'stock') return null;
  const symbol = String(dh.symbol || '').toUpperCase();
  const fmtPrice = value => {
    const n = toNum(value);
    return n === null ? '--' : formatAssetPrice(n, symbol);
  };
  const quote = dh.quote || null;
  const market = overseasQuoteInfo(dh);
  const ob = market ? null : dh.orderBook || null;
  const profile = dh.profile || null;
  const klineRows = Array.isArray(dh.klineRows) ? dh.klineRows : [];
  const financials = Array.isArray(dh.financials) ? dh.financials : [];
  const fundFlow = !market && Array.isArray(dh.fundFlow) ? dh.fundFlow : [];
  const margin = !market && Array.isArray(dh.margin) ? dh.margin : [];
  const news = Array.isArray(dh.news) ? dh.news : [];
  const announcements = Array.isArray(dh.announcements) ? dh.announcements : [];

  const latestBar = klineRows.length ? klineRows[klineRows.length - 1] : null;
  const prevBar = klineRows.length > 1 ? klineRows[klineRows.length - 2] : null;

  const refPrice = toNum(quote?.close ?? quote?.price ?? quote?.['收盘']) ?? toNum(latestBar?.close);
  const yclose =
    toNum(ob?.yclose) ??
    toNum(quote?.yclose ?? quote?.prev_close ?? quote?.['昨收']) ??
    toNum(ext?.yclose) ??
    toNum(comparablePreviousClose(latestBar, prevBar));
  const open = toNum(quote?.open ?? quote?.['开盘']) ?? toNum(latestBar?.open);
  const high = toNum(quote?.high ?? quote?.['最高']) ?? toNum(latestBar?.high);
  const low = toNum(quote?.low ?? quote?.['最低']) ?? toNum(latestBar?.low);
  const volume = toNum(quote?.vol ?? quote?.volume ?? quote?.['成交量']) ?? toNum(latestBar?.volume);
  const amount = toNum(quote?.amount ?? quote?.turnover ?? quote?.['成交额']) ?? toNum(latestBar?.amount);
  const amplitude = high !== null && low !== null && yclose !== null && yclose > 0 ? ((high - low) / yclose) * 100 : null;
  const rawAvg = amount !== null && volume !== null && volume > 0 ? amount / volume : null;
  const avgPrice = rawAvg !== null && rawAvg > 0 && (refPrice === null || Math.abs(rawAvg - refPrice) / refPrice < 0.25) ? rawAvg : null;

  const quoteDate = market ? market.date : String(quote?.['时间'] || quote?.date || dh.quoteMeta?.asOf || latestBar?.date || '').slice(0, 10);
  const liveTime = market ? quoteDate : String(ob?.time || '').trim();
  const tradingStatus = market ? `${market.currency} · 日线 · ${market.status}` : detectTradingStatus(liveTime, quoteDate, now);
  const secName = String(quote?.['简称'] || quote?.name || profile?.SECURITY_NAME_ABBR || '').trim();
  const badges = market ? [market.market === 'HK' ? '港股' : '美股', market.currency] : deriveBoardBadges(symbol, profile, ext, margin);

  // Turnover rate: prefer extended snapshot, fallback to quote or REG_CAPITAL share basis
  let turnoverPct = toNum(ext?.turnover_rate_pct ?? quote?.['换手率'] ?? quote?.turnover_rate_pct ?? latestBar?.turnover_rate_pct);
  if (!market && turnoverPct === null && volume !== null && volume >= 0) {
    const regCapWan = toNum(profile?.REG_CAPITAL);
    if (regCapWan !== null && regCapWan > 0) {
      turnoverPct = (volume / (regCapWan * 1e4)) * 100;
    }
  }
  const volumeRatio = toNum(ext?.volume_ratio ?? quote?.['量比'] ?? quote?.volume_ratio);
  const { limitUp, limitDown } = resolveLimitPrices(symbol, secName, yclose, ext);

  // 52-week high/low from loaded daily bars + today's high/low
  let high52 = null;
  let low52 = null;
  const recentYearBars = klineRows.slice(-252);
  for (const bar of recentYearBars) {
    const h = toNum(bar?.high ?? bar?.close);
    const l = toNum(bar?.low ?? bar?.close);
    if (h !== null && (high52 === null || h > high52)) high52 = h;
    if (l !== null && (low52 === null || l < low52)) low52 = l;
  }
  if (high !== null && (high52 === null || high > high52)) high52 = high;
  if (low !== null && (low52 === null || low < low52)) low52 = low;

  // Multi-horizon returns
  let ret5 = null;
  let ret20 = null;
  let ret60 = null;
  let retYtd = null;
  if (refPrice !== null && klineRows.length >= 2) {
    const n = klineRows.length;
    const latestBarDate = String(klineRows[n - 1]?.date || '').slice(0, 10);
    const sameLatest = Boolean(latestBarDate && quoteDate && latestBarDate === quoteDate);
    const baseBack = (sessions) => {
      if (n <= sessions) return null;
      const idx = Math.max(0, n - 1 - (sameLatest ? sessions : Math.max(0, sessions - 1)));
      return toNum(klineRows[idx]?.close);
    };
    ret5 = computeReturnPct(refPrice, baseBack(5));
    ret20 = computeReturnPct(refPrice, baseBack(20));
    ret60 = computeReturnPct(refPrice, baseBack(60));
    const currentYear = (quoteDate || latestBarDate).slice(0, 4);
    const prevYearBar = [...klineRows].reverse().find((b) => String(b?.date || '').slice(0, 4) < currentYear);
    const ytdBase = prevYearBar ? toNum(prevYearBar.close) : toNum(klineRows[0]?.close);
    retYtd = computeReturnPct(refPrice, ytdBase);
  }
  if (ret60 === null) ret60 = toNum(ext?.change_60d_pct);
  if (retYtd === null) retYtd = toNum(ext?.change_ytd_pct);

  // Core quote KV (dual left & single top)
  const volumeText = compact => market
    ? (volume === null ? '--' : `${fmtAmount(volume)}${dh.quote?.volumeUnit || '（源单位）'}`)
    : fmtVolumeLots(volume, { compact });
  const quoteCellsDual = [
    { k: '总量', v: volumeText(true), tone: 'flat' },
    { k: '换手', v: turnoverPct !== null ? fmtPct(turnoverPct, { signed: false }) : '--', tone: 'flat' },
    { k: '总额', v: fmtAmount(amount), tone: 'flat' },
    { k: '振幅', v: amplitude !== null ? fmtPct(amplitude, { signed: false }) : '--', tone: 'flat' },
    { k: '均价', v: fmtPrice(avgPrice), tone: toneVs(avgPrice, yclose) },
    { k: '今开', v: fmtPrice(open), tone: toneVs(open, yclose) },
    { k: '最高', v: fmtPrice(high), tone: toneVs(high, yclose) },
    { k: '最低', v: fmtPrice(low), tone: toneVs(low, yclose) },
    { k: '涨停', v: fmtPrice(limitUp), tone: limitUp !== null ? 'up' : 'flat' },
    { k: '跌停', v: fmtPrice(limitDown), tone: limitDown !== null ? 'down' : 'flat' },
    { k: '昨收', v: fmtPrice(yclose), tone: 'flat' },
    { k: '量比', v: fmtRatio(volumeRatio), tone: 'flat' },
  ];

  const techCellsDual = computeTechSummary(klineRows, refPrice);

  const quoteCellsSingle = [
    { k: '今开', v: fmtPrice(open), tone: toneVs(open, yclose) },
    { k: '昨收', v: fmtPrice(yclose), tone: 'flat' },
    { k: '最高', v: fmtPrice(high), tone: toneVs(high, yclose) },
    { k: '最低', v: fmtPrice(low), tone: toneVs(low, yclose) },
    { k: '总量', v: volumeText(false), tone: 'flat' },
    { k: '换手', v: turnoverPct !== null ? fmtPct(turnoverPct, { signed: false }) : '--', tone: 'flat' },
    { k: '总额', v: fmtAmount(amount), tone: 'flat' },
    { k: '振幅', v: amplitude !== null ? fmtPct(amplitude, { signed: false }) : '--', tone: 'flat' },
    { k: '均价', v: fmtPrice(avgPrice), tone: toneVs(avgPrice, yclose) },
    {
      k: volumeRatio !== null ? '量比' : '涨跌停',
      v: volumeRatio !== null ? fmtRatio(volumeRatio) : null,
      limitPair: volumeRatio === null && limitUp !== null && limitDown !== null ? { up: fmtPrice(limitUp), down: fmtPrice(limitDown) } : null,
      tone: 'flat',
    },
  ];

  // Valuation KV
  const pe = market ? toNum(quote?.pe_ttm ?? ext?.pe_ttm) : toNum(ext?.pe_dynamic ?? quote?.['市盈率'] ?? quote?.pe_ttm);
  const pb = toNum(ext?.pb ?? quote?.['市净率'] ?? quote?.pb);
  const totalCap = toNum(ext?.total_market_cap ?? quote?.['总市值'] ?? quote?.market_cap);
  const floatCap = toNum(ext?.float_market_cap ?? quote?.['流通市值'] ?? quote?.float_market_cap);

  const valuationCellsDual = [];
  if (pe !== null || totalCap !== null || pb !== null || floatCap !== null || volumeRatio !== null) {
    valuationCellsDual.push(
      { k: market ? 'PE(TTM)' : 'PE(动)', v: fmtRatio(pe), tone: 'flat' },
      { k: '总市值', v: fmtAmount(totalCap), tone: 'flat' },
      { k: 'PB', v: fmtRatio(pb), tone: 'flat' },
      { k: floatCap !== null ? '流通值' : '量比', v: floatCap !== null ? fmtAmount(floatCap) : fmtRatio(volumeRatio), tone: 'flat' },
    );
  }

  const valuationCellsSingle = [];
  if (pe !== null || totalCap !== null || pb !== null || floatCap !== null || limitUp !== null || limitDown !== null) {
    valuationCellsSingle.push(
      { k: market ? 'PE(TTM)' : 'PE(动)', v: fmtRatio(pe), tone: 'flat' },
      { k: '总市值', v: fmtAmount(totalCap), tone: 'flat' },
      { k: 'PB', v: fmtRatio(pb), tone: 'flat' },
      { k: '流通值', v: fmtAmount(floatCap), tone: 'flat' },
      { k: '涨停', v: fmtPrice(limitUp), tone: limitUp !== null ? 'up' : 'flat' },
      { k: '跌停', v: fmtPrice(limitDown), tone: limitDown !== null ? 'down' : 'flat' },
    );
  }

  const applicableCells = cells => market
    ? cells.filter(cell => !['涨停', '跌停', '涨跌停'].includes(cell.k))
    : cells;
  const range52 =
    high52 !== null && low52 !== null && high52 > low52 && refPrice !== null
      ? {
          lowText: fmtPrice(low52),
          highText: fmtPrice(high52),
          pct: Math.max(0, Math.min(100, Math.round(((refPrice - low52) / (high52 - low52)) * 100))),
        }
      : null;

  // Returns + 52w block
  const returnsDual = [
    { k: '今年', v: fmtPct(retYtd), tone: toneOf(retYtd) },
    { k: '52周高', v: fmtPrice(high52), tone: 'flat' },
    { k: '5日', v: fmtPct(ret5), tone: toneOf(ret5) },
    { k: '52周低', v: fmtPrice(low52), tone: 'flat' },
    { k: '20日', v: fmtPct(ret20), tone: toneOf(ret20) },
    { k: '60日', v: fmtPct(ret60), tone: toneOf(ret60) },
  ];

  const returnsSingle = [
    { k: '5日', v: fmtPct(ret5, { digits: 1 }), tone: toneOf(ret5) },
    { k: '20日', v: fmtPct(ret20, { digits: 1 }), tone: toneOf(ret20) },
    { k: '60日', v: fmtPct(ret60, { digits: 1 }), tone: toneOf(ret60) },
    { k: '今年', v: fmtPct(retYtd, { digits: 1 }), tone: toneOf(retYtd) },
  ];

  // Financial matrix (recent 3 periods, including same-period YoY & net margin)
  const recentThree = financials.slice(0, 3);
  const periodMap = buildFinancialPeriodMap(financials);
  const revYoys = recentThree.map((r) =>
    computeFinancialYoYPct(
      r,
      ['TOTAL_OPERATE_INCOME', 'revenue'],
      ['TOTALOPERATEREVETZ', 'REVENUE_YOY', 'YSTZ', '营业总收入同比增长'],
      periodMap,
    ),
  );
  const npYoys = recentThree.map((r) =>
    computeFinancialYoYPct(
      r,
      ['PARENT_NETPROFIT', 'net_profit'],
      ['PARENTNETPROFITTZ', 'NETPROFIT_YOY', 'JLTZ', '归母净利润同比增长'],
      periodMap,
    ),
  );
  const hasRevYoy = revYoys.some((v) => v !== null);
  const hasNpYoy = npYoys.some((v) => v !== null);
  const formatFinCell = (rawValue) => {
    if (!market) return { text: fmtAmount(rawValue), tone: 'flat' };
    const text = fmtOverseasAmount(rawValue);
    return text === '--'
      ? { text, tone: 'flat' }
      : { text, tone: 'flat', tooltip: `来源原值 ${text}（金额单位待核）` };
  };
  const financialRows = [
    {
      label: '营业收入',
      labelShort: '营收',
      values: recentThree.map((r) => formatFinCell(r?.TOTAL_OPERATE_INCOME ?? r?.revenue)),
    },
  ];
  if (hasRevYoy) {
    financialRows.push({
      label: '营收同比',
      labelShort: '营收同比',
      values: revYoys.map((v) => ({ text: fmtPct(v, { signed: true, digits: 1 }), tone: toneOf(v) })),
    });
  }
  financialRows.push({
    label: market ? '净利润' : '归母净利',
    labelShort: market ? '净利润' : '归母净利',
    values: recentThree.map((r) => formatFinCell(r?.PARENT_NETPROFIT ?? r?.net_profit)),
  });
  if (hasNpYoy) {
    financialRows.push({
      label: '净利同比',
      labelShort: '净利同比',
      values: npYoys.map((v) => ({ text: fmtPct(v, { signed: true, digits: 1 }), tone: toneOf(v) })),
    });
  }
  financialRows.push(
    {
      label: '净利率',
      labelShort: '净利率',
      values: recentThree.map((r) => {
        const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue);
        const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit);
        if (rev === null || rev === 0 || np === null) return { text: '--', tone: 'flat' };
        return { text: fmtPct((np / rev) * 100, { signed: false, digits: 1 }), tone: 'flat' };
      }),
    },
    {
      label: market ? 'ROE' : '加权ROE',
      labelShort: market ? 'ROE' : '加权ROE',
      values: recentThree.map((r) => ({
        text: fmtPct(r?.WEIGHTAVG_ROE ?? r?.roe, { signed: false }),
        tone: 'flat',
      })),
    },
  );
  const periodLabel = (r, compact) => {
    const date = String(r?.REPORTDATE || r?.report_date || '').slice(0, 10);
    if (!market) return fmtPeriodShort(date, compact);
    return (compact ? date.slice(2) : date) || '--';
  };
  if (market) {
    financialRows.unshift({
      label: '财报币种',
      labelShort: '币种',
      values: recentThree.map((r) => {
        const cur = reportCurrency(r, dh.financialsMeta);
        return {
          text: cur || '--',
          tone: 'flat',
          tooltip: cur ? `财报币种 ${cur}` : '来源未声明财报币种（待核）',
        };
      }),
    });
  }
  const financialMatrix = recentThree.length
    ? {
        periodsCompact: recentThree.map((r) => periodLabel(r, true)),
        periodsFull: recentThree.map((r) => periodLabel(r, false)),
        rows: financialRows,
        unitNotice: market ? '来源原值，金额单位待核' : '',
      }
    : null;

  // Mini 6-period revenue & net profit bar chart
  const currency = reportCurrency(financials[0], dh.financialsMeta);
  const recentSix = financials.slice(0, 6).filter(row => hasFinancialPair(row)
    && (!market || (currency && reportCurrency(row, dh.financialsMeta) === currency))).reverse();
  const maxFin = recentSix.reduce((acc, r) => {
    const rev = Math.abs(toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) ?? 0);
    const np = Math.abs(toNum(r?.PARENT_NETPROFIT ?? r?.net_profit) ?? 0);
    return Math.max(acc, rev, np);
  }, 0);
  const miniBars =
    recentSix.length >= 2 && maxFin > 0
      ? recentSix.map((r) => {
          const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) ?? 0;
          const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit) ?? 0;
          return {
            label: periodLabel(r, true),
            revText: market ? fmtOverseasAmount(rev) : fmtAmount(rev),
            npText: market ? fmtOverseasAmount(np) : fmtAmount(np),
            revPct: Math.max(6, Math.round((Math.abs(rev) / maxFin) * 100)),
            npPct: Math.max(4, Math.round((Math.abs(np) / maxFin) * 100)),
            npNeg: np < 0,
          };
        })
      : [];

  // Profile rows
  const latestReportDate = recentThree[0]?.REPORTDATE || recentThree[0]?.report_date;
  const latestReportTitle = latestReportDate ? (market ? periodLabel(recentThree[0], false) : fmtReportTitle(latestReportDate)) : '';
  const profileRows = [];
  if (market) {
    profileRows.push({ k: '交易币种', v: market.currency }, { k: '交易日', v: `${quoteDate || '--'} · ${market.zone}` });
    const adjustment = dh.klineMeta?.adjustment || 'none';
    profileRows.push({ k: '日线口径', v: ({ none: '不复权', qfq: '前复权', hfq: '后复权' })[adjustment] || adjustment });
    if (market.provider) profileRows.push({ k: '行情来源', v: market.provider });
    if (dh.financialsMeta?.provider) profileRows.push({ k: '财报来源', v: dh.financialsMeta.provider });
    if (profile?.industry) profileRows.push({ k: '所属行业', v: String(profile.industry) });
  }
  if (latestReportTitle) {
    profileRows.push({ k: '最新财报', v: latestReportTitle, mono: true });
  }
  if (profile?.EM2016) profileRows.push({ k: '所属行业', v: String(profile.EM2016).trim() });
  if (profile?.INDUSTRYCSRC1) profileRows.push({ k: '证监会', v: String(profile.INDUSTRYCSRC1).trim() });
  if (!market && profile?.REG_CAPITAL != null) {
    const cap = toNum(profile.REG_CAPITAL);
    if (cap !== null && cap > 0) profileRows.push({ k: '注册资本', v: fmtAmount(cap * 1e4), mono: true });
  }
  if (profile?.CHAIRMAN) {
    profileRows.push({ k: '董事长', v: String(profile.CHAIRMAN).trim() });
  }
  if (profile?.EMP_NUM != null) {
    const emp = toNum(profile.EMP_NUM);
    if (emp !== null && emp > 0) {
      profileRows.push({ k: '员工人数', v: `${emp.toLocaleString('zh-CN')}人`, mono: true });
    }
  }
  const profileDesc = String(profile?.ORG_PROFILE || profile?.description || '').replace(/\s+/g, ' ').trim();

  // Capital view model (prefer real fundFlow; gracefully fallback to real margin daily series when fundFlow is empty)
  const latestFlow = fundFlow[0] || null;
  const mainFlow = toNum(latestFlow?.main_force_inflow ?? latestFlow?.main_net_inflow ?? latestFlow?.['主力净流入']);
  const superFlow = toNum(latestFlow?.super_large_inflow ?? latestFlow?.['超大单净流入']);
  const latestMargin = margin.length ? margin[margin.length - 1] : null;
  const finBal = toNum(latestMargin?.financing_balance);
  const finBuy = toNum(latestMargin?.financing_buy);
  const finRepay = toNum(latestMargin?.financing_repay);
  const finNet = finBuy !== null && finRepay !== null ? finBuy - finRepay : null;

  const flowRowsRaw = fundFlow
    .slice(0, 6)
    .map((r) => {
      const v = toNum(r?.main_force_inflow ?? r?.main_net_inflow ?? r?.['主力净流入']);
      return {
        date: fmtShortDate(r?.date || r?.['日期']),
        rawVal: v,
        value: fmtAmount(v, { signed: true }),
        tone: toneOf(v),
      };
    })
    .filter((r) => r.rawVal !== null);

  const marginRowsRaw = [...margin]
    .reverse()
    .slice(0, 6)
    .map((r) => {
      const buy = toNum(r?.financing_buy);
      const repay = toNum(r?.financing_repay);
      const net = buy !== null && repay !== null ? buy - repay : null;
      return {
        date: fmtShortDate(r?.date || r?.['日期']),
        rawVal: net,
        value: fmtAmount(net, { signed: true }),
        tone: toneOf(net),
      };
    })
    .filter((r) => r.rawVal !== null);

  const useMarginFallback = flowRowsRaw.length === 0 && marginRowsRaw.length > 0;
  const capitalKv = useMarginFallback
    ? [
        { k: '融资余额', v: fmtAmount(finBal), tone: 'flat' },
        { k: '融资净买', v: fmtAmount(finNet, { signed: true }), tone: toneOf(finNet) },
        { k: '融资买入', v: fmtAmount(finBuy), tone: 'flat' },
        { k: '融资偿还', v: fmtAmount(finRepay), tone: 'flat' },
      ]
    : [
        { k: '主力净流', v: fmtAmount(mainFlow, { signed: true }), tone: toneOf(mainFlow) },
        { k: '超大单', v: fmtAmount(superFlow, { signed: true }), tone: toneOf(superFlow) },
        { k: '融资余额', v: fmtAmount(finBal), tone: 'flat' },
        { k: '融资净买', v: fmtAmount(finNet, { signed: true }), tone: toneOf(finNet) },
      ];
  const activeCapitalRowsRaw = useMarginFallback ? marginRowsRaw : flowRowsRaw;
  const maxFlowAbs = Math.max(1, ...activeCapitalRowsRaw.map((r) => Math.abs(r.rawVal || 0)));
  const capitalRows = activeCapitalRowsRaw.map((r) => ({
    ...r,
    pct: r.rawVal !== null ? Math.max(6, Math.round((Math.abs(r.rawVal) / maxFlowAbs) * 100)) : 0,
  }));
  const capitalSeriesTitle = useMarginFallback ? '近5日融资净买' : '近6日主力净流入';

  // News & announcements merged list for 快讯 tab
  const mergedIntel = [];
  for (const a of announcements.slice(0, 5)) {
    mergedIntel.push({
      tag: '公告',
      title: String(a?.title || a?.title_ch || '公司公告').trim(),
      date: fmtShortDate(a?.date || a?.notice_date || a?.published_at),
      sortKey: String(a?.date || a?.notice_date || a?.published_at || ''),
      url: String(a?.url || '').trim(),
    });
  }
  for (const n of news.slice(0, 5)) {
    mergedIntel.push({
      tag: '快讯',
      title: String(n?.title || n?.headline || '').trim(),
      date: fmtShortDate(n?.published_at || n?.date || n?.time),
      sortKey: String(n?.published_at || n?.date || n?.time || ''),
      url: String(n?.url || '').trim(),
    });
  }
  mergedIntel.sort((a, b) => b.sortKey.localeCompare(a.sortKey));

  // Sell-side consensus expectation (from get_stock_consensus view=expect)
  const consRaw = dh?.consensusExpect && typeof dh.consensusExpect === 'object' ? dh.consensusExpect : null;
  let consensus = null;
  if (!market && consRaw) {
    const epsMap = consRaw.eps_consensus && typeof consRaw.eps_consensus === 'object' ? consRaw.eps_consensus : {};
    const profMap = consRaw.profit_consensus && typeof consRaw.profit_consensus === 'object' ? consRaw.profit_consensus : {};
    const years = [...new Set([...Object.keys(epsMap), ...Object.keys(profMap)])]
      .filter((y) => /^\d{4}$/.test(y))
      .sort()
      .slice(-3);
    const fmtConsProfit = (val) => {
      const v = toNum(val);
      if (v === null) return '--';
      // ZhiQiu profit_consensus may come in 亿元 (<1e5) or 元 (>=1e5)
      if (Math.abs(v) < 1e5) return `${Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1)}亿`;
      return fmtAmount(v);
    };
    const ratingCodeMap = { 1: '买入', 2: '增持', 3: '中性', 4: '减持', 5: '卖出' };
    const targetPrice = toNum(consRaw.target_price);
    const upside = toNum(consRaw.target_upside_pct);
    const ratingCode = toNum(consRaw.rating_code);
    const ratingScore = toNum(consRaw.rating_score);
    const calcYearMatch = /^(\d{4})/.exec(String(consRaw.calc_date || ''));
    const curYear = calcYearMatch ? Number(calcYearMatch[1]) : now.getFullYear();
    const consRefPx = refPrice ?? toNum(consRaw.price);
    const yearCols = years.map((y) => {
      const yrNum = Number(y);
      const eps = toNum(epsMap[y]);
      const pe = consRefPx !== null && eps !== null && eps > 0 ? (consRefPx / eps).toFixed(1) : '--';
      return {
        label: yrNum >= curYear ? `${y.slice(2)}E` : y,
        eps: eps !== null ? eps.toFixed(2) : '--',
        profit: fmtConsProfit(profMap[y]),
        pe,
      };
    });
    if (yearCols.length || targetPrice !== null) {
      consensus = {
        targetPrice: targetPrice !== null ? targetPrice.toFixed(2) : '--',
        upside: upside !== null ? `${upside > 0 ? '+' : ''}${upside.toFixed(1)}%` : '',
        upsideTone: toneOf(upside),
        ratingLabel: (ratingCode !== null && ratingCodeMap[ratingCode]) || (ratingScore !== null ? `${ratingScore.toFixed(1)}分` : ''),
        calcDate: String(consRaw.calc_date || '').slice(0, 10),
        years: yearCols,
      };
    }
  }

  return {
    symbol,
    quoteDate,
    liveTime,
    tradingStatus,
    badges,
    orderBook: ob && (ob.bids?.length || ob.asks?.length) ? ob : null,
    quoteCellsDual: applicableCells(quoteCellsDual),
    quoteCellsSingle: applicableCells(quoteCellsSingle),
    techCellsDual,
    valuationCellsDual: applicableCells(valuationCellsDual),
    valuationCellsSingle: applicableCells(valuationCellsSingle),
    range52,
    returnsDual,
    returnsSingle,
    financialMatrix,
    latestReportTitle,
    miniBars,
    consensus,
    profileRows,
    profileDesc,
    capitalKv,
    capitalRows,
    capitalSeriesTitle,
    hasCapitalData: Boolean(fundFlow.length || margin.length),
    capitalLoaded: Boolean(market || dh.loadedTopics?.capital),
    intelRows: mergedIntel.filter((x) => x.title).slice(0, 7),
    intelLoaded: Boolean(dh.loadedTopics?.news || dh.loadedTopics?.announcements),
  };
}

function renderKvHtml(cells = []) {
  if (!cells.length) return '';
  return `<div class="rwb-wr-kv">${cells
    .map((c) => {
      if (c.limitPair) {
        return `<div class="rwb-wr-kv-row"><span class="rwb-wr-k">${escapeHtml(c.k)}</span><strong class="rwb-wr-v"><span class="tone-up">${escapeHtml(c.limitPair.up)}</span>/<span class="tone-down">${escapeHtml(c.limitPair.down)}</span></strong></div>`;
      }
      const toneCls = c.tone && c.tone !== 'flat' ? ` tone-${c.tone}` : '';
      return `<div class="rwb-wr-kv-row"><span class="rwb-wr-k">${escapeHtml(c.k)}</span><strong class="rwb-wr-v${toneCls}">${escapeHtml(c.v ?? '--')}</strong></div>`;
    })
    .join('')}</div>`;
}

function fmtOrderAmount(yuan, { signed = false } = {}) {
  const n = toNum(yuan);
  if (n === null) return '--';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(abs >= 1e9 ? 1 : 2)}亿`;
  if (abs >= 1e4) {
    const wan = abs / 1e4;
    return `${sign}${wan >= 100 ? Math.round(wan) : wan.toFixed(1)}万`;
  }
  return `${sign}${Math.round(abs)}`;
}

function resolveLevelAmount(item) {
  if (!item) return null;
  const direct = toNum(item.amount);
  if (direct !== null) return direct;
  const price = toNum(item.price);
  const shares = toNum(item.shares);
  if (price !== null && shares !== null) return price * shares;
  const lots = toNum(item.lots);
  if (price !== null && lots !== null) return price * lots * 100;
  return null;
}

function renderOrderBookHtml(ob, orderBookUnit = 'amount') {
  const isAmount = orderBookUnit === 'amount';
  const unitBtn = `<button type="button" class="rwb-ob-unit-btn" data-rwb-ob-unit-toggle="1" title="切换挂单手数 / 挂单金额" aria-label="切换挂单显示单位"><span class="${!isAmount ? 'is-on' : ''}">手</span><span class="rwb-ob-unit-sep">/</span><span class="${isAmount ? 'is-on' : ''}">额</span></button>`;
  if (!ob) {
    return `<div class="rwb-wr-ob is-empty"><div class="rwb-wr-ob-head"><span><span class="rwb-wr-k">委比</span> <strong class="rwb-wr-v">—</strong></span><span class="rwb-wr-ob-right"><span><span class="rwb-wr-k">委差</span> <strong class="rwb-wr-v">—</strong></span>${unitBtn}</span></div><div class="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在加载五档盘口"><span class="rwb-skel-bar" style="width:88%"></span><span class="rwb-skel-bar" style="width:72%"></span><span class="rwb-skel-bar" style="width:94%"></span><span class="rwb-skel-bar" style="width:80%"></span></div></div>`;
  }
  const yclose = ob.yclose;
  const allItems = [...(ob.asks || []), ...(ob.bids || [])];
  const maxMetric = isAmount
    ? Math.max(1, ...allItems.map((it) => resolveLevelAmount(it) || 0))
    : Math.max(1, ob.maxLots || 0, ...allItems.map((it) => toNum(it?.lots) || 0));

  const rowHtml = (label, item, side, isTop) => {
    const amt = resolveLevelAmount(item);
    const metricVal = isAmount ? (amt || 0) : (toNum(item?.lots) || 0);
    const pct = Math.min(100, Math.round((metricVal / maxMetric) * 100));
    const px = item?.price != null ? Number(item.price).toFixed(2) : '--';
    const rightTxt = isAmount
      ? (amt !== null ? fmtOrderAmount(amt) : '--')
      : (item?.lots != null ? String(item.lots) : '--');
    const pxTone = toneVs(item?.price, yclose);
    return `<div class="rwb-ob-row is-${side}${isTop ? ' is-top' : ''}"><span class="rwb-ob-bar" style="width:${pct}%"></span><span class="rwb-ob-lvl">${label}</span><strong class="rwb-ob-px tone-${pxTone}">${px}</strong><span class="rwb-ob-vol is-toggle" data-rwb-ob-unit-toggle="1" data-tooltip="点击切换挂单手数 / 挂单金额">${rightTxt}</span></div>`;
  };
  const askLabels = ['卖一', '卖二', '卖三', '卖四', '卖五'];
  const bidLabels = ['买一', '买二', '买三', '买四', '买五'];
  const asksHtml = [4, 3, 2, 1, 0].map((idx) => rowHtml(askLabels[idx], ob.asks?.[idx], 'ask', idx === 0)).join('');
  const bidsHtml = [0, 1, 2, 3, 4].map((idx) => rowHtml(bidLabels[idx], ob.bids?.[idx], 'bid', idx === 0)).join('');
  const ratio = ob.committeeRatioPct;
  const diffLots = ob.committeeDiffLots;
  const bidAmtSum = (ob.bids || []).reduce((s, it) => s + (resolveLevelAmount(it) || 0), 0);
  const askAmtSum = (ob.asks || []).reduce((s, it) => s + (resolveLevelAmount(it) || 0), 0);
  const diffAmt = bidAmtSum - askAmtSum;
  const rTone = ratio === null ? 'flat' : ratio > 0 ? 'up' : ratio < 0 ? 'down' : 'flat';
  const dTone = isAmount ? toneOf(diffAmt) : rTone;
  const rTxt = ratio === null ? '--' : `${ratio > 0 ? '+' : ''}${ratio.toFixed(2)}%`;
  const dTxt = isAmount
    ? fmtOrderAmount(diffAmt, { signed: true })
    : (Number.isFinite(diffLots) ? `${diffLots > 0 ? '+' : ''}${diffLots}手` : '--');

  return `<div class="rwb-wr-ob" aria-label="五档买卖盘"><div class="rwb-wr-ob-head"><span><span class="rwb-wr-k">委比</span><strong class="rwb-wr-v tone-${rTone}">${rTxt}</strong></span><span class="rwb-wr-ob-right"><span><span class="rwb-wr-k">委差</span><strong class="rwb-wr-v tone-${dTone}">${dTxt}</strong></span>${unitBtn}</span></div><div class="rwb-ob-book">${asksHtml}<div class="rwb-ob-sep"></div>${bidsHtml}</div></div>`;
}

function renderFinancialsHtml(vm, isDual) {
  if (!vm.financialMatrix) {
    return `<div class="rwb-wr-fin"><div class="rwb-wr-sec-head"><span>核心财务</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="financials">F9 ↗</button></div><div class="rwb-wr-empty">暂无财务摘要</div></div>`;
  }
  const periods = isDual ? vm.financialMatrix.periodsCompact : vm.financialMatrix.periodsFull;
  const thead = `<thead><tr><th>指标</th>${periods.map((p) => `<th>${escapeHtml(p)}</th>`).join('')}</tr></thead>`;
  const overseas = Boolean(overseasMarket(vm.symbol));
  const tbody = `<tbody>${vm.financialMatrix.rows
    .map(
      (r) =>
        `<tr><td>${escapeHtml(isDual ? r.labelShort : r.label)}</td>${r.values
          .map((cell) => {
            const txt = typeof cell === 'object' ? cell.text : cell;
            const toneCls = typeof cell === 'object' && cell.tone && cell.tone !== 'flat' ? ` class="tone-${cell.tone}"` : '';
            const tipAttr = typeof cell === 'object' && cell.tooltip ? ` data-tooltip="${escapeHtml(cell.tooltip)}"` : '';
            return `<td${toneCls}${tipAttr}>${escapeHtml(txt)}</td>`;
          })
          .join('')}</tr>`,
    )
    .join('')}</tbody>`;

  const barsHtml = vm.miniBars.length
    ? `<div class="rwb-wr-bars-wrap"><div class="rwb-wr-bars-legend"><span><i class="is-rev"></i>营业总收入</span><span><i class="is-np"></i>${overseas ? '净利润' : '归母净利润'}</span></div><div class="rwb-wr-bars" role="img" aria-label="近六期营收与净利润趋势">${vm.miniBars
        .map(
          (b) =>
            `<div class="rwb-wr-bar-col" data-tooltip="${escapeHtml(`${b.label}｜营收 ${b.revText}｜${overseas ? '净利' : '归母净利'} ${b.npText}${overseas ? '（金额单位待核）' : ''}`)}"><div class="rwb-wr-bar-pair"><span class="is-rev" style="height:${b.revPct}%"></span><span class="is-np${b.npNeg ? ' is-neg' : ''}" style="height:${b.npPct}%"></span></div><span class="rwb-wr-bar-lbl">${escapeHtml(b.label)}</span></div>`,
        )
        .join('')}</div></div>`
    : '';

  const secTitle = isDual
    ? '核心财务'
    : vm.latestReportTitle
      ? `财务摘要 · ${vm.latestReportTitle}`
      : '财务摘要';
  const unitNoteHtml = vm.financialMatrix.unitNotice
    ? `<div class="rwb-wr-fin-note" role="note">${escapeHtml(vm.financialMatrix.unitNotice)}</div>`
    : '';

  return `<div class="rwb-wr-fin"><div class="rwb-wr-sec-head"><span>${escapeHtml(secTitle)}</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="financials">F9 ↗</button></div><table class="rwb-wr-fin-tbl">${thead}${tbody}</table>${unitNoteHtml}${barsHtml}</div>`;
}

function renderProfileHtml(rows = [], isDual = true, profileDesc = '') {
  const list = isDual ? rows : rows.filter((r) => r.k !== '最新财报').filter((r, i) => i === 0 || r.k === '行情来源');
  if (!list.length && !(isDual && profileDesc)) return '';
  const rowsHtml = list
    .map(
      (r) =>
        `<div class="rwb-wr-prof-row"><span class="rwb-wr-k">${escapeHtml(r.k)}</span><span class="rwb-wr-pv${r.mono ? ' is-mono' : ''}" data-tooltip="${escapeHtml(r.v)}">${escapeHtml(r.v)}</span></div>`,
    )
    .join('');
  const descHtml =
    isDual && profileDesc
      ? `<p class="rwb-wr-prof-desc" data-tooltip="${escapeHtml(profileDesc)}">${escapeHtml(profileDesc)}</p>`
      : '';
  return `<div class="rwb-wr-prof">${rowsHtml}${descHtml}</div>`;
}

function renderDualTechHtml(techCells) {
  if (!Array.isArray(techCells) || !techCells.length) return '';
  return `<div class="rwb-wr-tech"><div class="rwb-wr-sec-head"><span>均线与量能</span></div>${renderKvHtml(techCells)}</div>`;
}

function renderDualCapitalCardHtml(vm) {
  const bars = vm.capitalRows.slice(0, 5);
  const barsHtml = bars.length
    ? `<div class="rwb-wr-flow-list">${bars
        .map(
          (r) =>
            `<div class="rwb-wr-flow-row"><span class="rwb-wr-k is-mono">${escapeHtml(r.date)}</span><span class="rwb-wr-flow-track"><span class="rwb-wr-flow-fill is-${r.tone}" style="width:${r.pct}%"></span></span><strong class="rwb-wr-v tone-${r.tone}">${escapeHtml(r.value)}</strong></div>`,
        )
        .join('')}</div>`
    : `<div class="rwb-wr-empty">${vm.capitalLoaded ? '暂无资金与两融' : '待同步资金与两融'}</div>`;
  return `<div class="rwb-wr-dual-cap"><div class="rwb-wr-sec-head"><span>资金与两融</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="capital">F9 ↗</button></div>${renderKvHtml(vm.capitalKv)}${barsHtml}</div>`;
}

function unavailableIntelHtml(dual) {
  return `<div class="${dual ? 'rwb-wr-dual-intel' : 'rwb-wr-mini-list'}"><div class="rwb-wr-sec-head"><span>公告与快讯</span></div><div class="rwb-wr-empty">该市场暂未接入此专题</div></div>`;
}

function renderDualIntelCardHtml(vm) {
  if (overseasMarket(vm.symbol)) return unavailableIntelHtml(true);
  const items = vm.intelRows.slice(0, 6);
  const rowsHtml = items.length
    ? items
        .map((item) => {
          const inner = `<span class="rwb-wr-intel-tag">${escapeHtml(item.tag)}</span><span class="rwb-wr-mini-title" data-tooltip="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span><span class="rwb-wr-k is-mono">${escapeHtml(item.date)}</span>`;
          if (item.url && /^https?:\/\//i.test(item.url)) {
            return `<a class="rwb-wr-mini-item is-link" href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${inner}</a>`;
          }
          return `<div class="rwb-wr-mini-item">${inner}</div>`;
        })
        .join('')
    : vm.intelLoaded
      ? '<div class="rwb-wr-empty">暂无近期公告与快讯</div>'
      : '<div class="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在加载公告与快讯"><span class="rwb-skel-bar" style="width:92%"></span><span class="rwb-skel-bar" style="width:76%"></span><span class="rwb-skel-bar" style="width:84%"></span></div>';
  return `<div class="rwb-wr-dual-intel"><div class="rwb-wr-sec-head"><span>最新公告与快讯</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="news">更多 ↗</button></div>${rowsHtml}</div>`;
}

function renderRange52Html(range52) {
  if (!range52) return '';
  return `<div class="rwb-wr-range52" data-tooltip="${escapeHtml(`52周低 ${range52.lowText} ~ 52周高 ${range52.highText} · 当前位于 ${range52.pct}% 分位`)}"><span class="rwb-wr-k">52周</span><span class="rwb-wr-range52-num">${escapeHtml(range52.lowText)}</span><span class="rwb-wr-range52-track"><span class="rwb-wr-range52-fill" style="width:${range52.pct}%"></span><i class="rwb-wr-range52-dot" style="left:${range52.pct}%"></i></span><span class="rwb-wr-range52-num">${escapeHtml(range52.highText)}</span><strong class="rwb-wr-range52-pct">${range52.pct}%</strong></div>`;
}

function renderConsensusHtml(consensus) {
  if (!consensus) return '';
  const summaryParts = [];
  if (consensus.targetPrice && consensus.targetPrice !== '--') {
    summaryParts.push(
      `<span><span class="rwb-wr-k">目标价</span><strong class="rwb-wr-v is-mono">${escapeHtml(consensus.targetPrice)}</strong>${
        consensus.upside ? `<em class="rwb-wr-cons-up tone-${consensus.upsideTone}">${escapeHtml(consensus.upside)}</em>` : ''
      }</span>`,
    );
  }
  if (consensus.ratingLabel) {
    summaryParts.push(`<span><span class="rwb-wr-k">评级</span><strong class="rwb-wr-v">${escapeHtml(consensus.ratingLabel)}</strong></span>`);
  }
  const summaryHtml = summaryParts.length ? `<div class="rwb-wr-cons-bar">${summaryParts.join('')}</div>` : '';
  const tableHtml = consensus.years?.length
    ? `<table class="rwb-wr-fin-tbl"><thead><tr><th>一致预期</th>${consensus.years
        .map((c) => `<th>${escapeHtml(c.label)}</th>`)
        .join('')}</tr></thead><tbody><tr><td>EPS</td>${consensus.years
        .map((c) => `<td>${escapeHtml(c.eps)}</td>`)
        .join('')}</tr><tr><td>预测净利</td>${consensus.years
        .map((c) => `<td>${escapeHtml(c.profit)}</td>`)
        .join('')}</tr><tr><td>预测PE</td>${consensus.years
        .map((c) => `<td>${escapeHtml(c.pe)}</td>`)
        .join('')}</tr></tbody></table>`
    : '';
  return `<div class="rwb-wr-cons"><div class="rwb-wr-sec-head"><span>一致预期</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="research">F9 ↗</button></div>${summaryHtml}${tableHtml}</div>`;
}

function renderBasicPaneHtml(vm, isDual) {
  const returnsHtml = isDual
    ? `${renderKvHtml(vm.returnsDual)}${renderRange52Html(vm.range52)}`
    : `<div class="rwb-wr-ret-strip">${vm.returnsSingle
        .map(
          (r) =>
            `<div class="rwb-wr-ret-cell"><span class="rwb-wr-k">${escapeHtml(r.k)}</span><strong class="rwb-wr-v tone-${r.tone}">${escapeHtml(r.v)}</strong></div>`,
        )
        .join('')}</div>${renderKvHtml(vm.valuationCellsSingle)}${renderRange52Html(vm.range52)}`;
  const intelHtml = isDual ? renderDualIntelCardHtml(vm) : '';
  return `${returnsHtml}${renderFinancialsHtml(vm, isDual)}${overseasMarket(vm.symbol) ? '' : renderConsensusHtml(vm.consensus)}${renderProfileHtml(vm.profileRows, isDual, vm.profileDesc)}${intelHtml}`;
}

function renderCapitalPaneHtml(vm, loadingTab) {
  const kvHtml = renderKvHtml(vm.capitalKv);
  if (loadingTab === 'capital' && !vm.hasCapitalData) {
    return `${kvHtml}<div class="rwb-wr-mini-list"><div class="rwb-wr-sec-head"><span>主力资金与两融</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="capital">F9 ↗</button></div><div class="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在加载资金流向与两融"><span class="rwb-skel-bar" style="width:90%"></span><span class="rwb-skel-bar" style="width:74%"></span><span class="rwb-skel-bar" style="width:82%"></span></div></div>`;
  }
  const rowsHtml = vm.capitalRows.length
    ? vm.capitalRows
        .map(
          (r) =>
            `<div class="rwb-wr-mini-item"><span class="rwb-wr-k is-mono">${escapeHtml(r.date)}</span><strong class="rwb-wr-v tone-${r.tone}">${escapeHtml(r.value)}</strong></div>`,
        )
        .join('')
    : `<div class="rwb-wr-empty">${vm.capitalLoaded ? '暂无近期资金与两融记录' : '点击或稍候加载资金明细'}</div>`;
  return `${kvHtml}<div class="rwb-wr-mini-list"><div class="rwb-wr-sec-head"><span>${escapeHtml(vm.capitalSeriesTitle || '近6日主力净流入')}</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="capital">F9 ↗</button></div>${rowsHtml}</div>`;
}

function renderNewsPaneHtml(vm, loadingTab) {
  if (overseasMarket(vm.symbol)) return unavailableIntelHtml(false);
  if (loadingTab === 'news' && !vm.intelRows.length) {
    return `<div class="rwb-wr-mini-list"><div class="rwb-wr-sec-head"><span>个股公告与快讯</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="news">更多 ↗</button></div><div class="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在加载个股快讯与公告"><span class="rwb-skel-bar" style="width:94%"></span><span class="rwb-skel-bar" style="width:78%"></span><span class="rwb-skel-bar" style="width:86%"></span></div></div>`;
  }
  const rowsHtml = vm.intelRows.length
    ? vm.intelRows
        .map((item) => {
          const inner = `<span class="rwb-wr-intel-tag">${escapeHtml(item.tag)}</span><span class="rwb-wr-mini-title" data-tooltip="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span><span class="rwb-wr-k is-mono">${escapeHtml(item.date)}</span>`;
          if (item.url && /^https?:\/\//i.test(item.url)) {
            return `<a class="rwb-wr-mini-item is-link" href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${inner}</a>`;
          }
          return `<div class="rwb-wr-mini-item">${inner}</div>`;
        })
        .join('')
    : vm.intelLoaded
      ? '<div class="rwb-wr-empty">暂无近期个股公告与快讯</div>'
      : '<div class="rwb-inline-skel-rows rwb-wr-skel" role="status" aria-label="正在准备个股快讯"><span class="rwb-skel-bar" style="width:92%"></span><span class="rwb-skel-bar" style="width:76%"></span><span class="rwb-skel-bar" style="width:84%"></span></div>';
  return `<div class="rwb-wr-mini-list"><div class="rwb-wr-sec-head"><span>个股公告与快讯</span><button type="button" class="rwb-wr-link" data-rwb-rail-f9-tab="news">更多 ↗</button></div>${rowsHtml}</div>`;
}

/** Render the inner body of the Wind-style F5 right rail (dual or single column). */
export function renderWindRailBodyHtml(vm, { activeTab = 'basic', isDual = true, loadingTab = '', orderBookUnit = 'amount' } = {}) {
  if (!vm) return '';
  const overseas = overseasMarket(vm.symbol);
  const orderBook = overseas ? '' : renderOrderBookHtml(vm.orderBook, orderBookUnit);
  if (isDual) {
    const leftHtml = `${orderBook}${renderKvHtml(vm.quoteCellsDual)}${renderKvHtml(vm.valuationCellsDual)}${renderDualTechHtml(vm.techCellsDual)}${overseas ? '' : renderDualCapitalCardHtml(vm)}`;
    const rightHtml = renderBasicPaneHtml(vm, true);
    return `<div class="rwb-wr-body is-dual"><div class="rwb-wr-left">${leftHtml}</div><div class="rwb-wr-right"><div class="rwb-wr-pane">${rightHtml}</div></div></div>`;
  }
  const tab = ['basic', 'capital', 'news'].includes(activeTab) && !(overseas && activeTab === 'capital') ? activeTab : 'basic';
  const paneHtml =
    tab === 'capital'
      ? renderCapitalPaneHtml(vm, loadingTab)
      : tab === 'news'
        ? renderNewsPaneHtml(vm, loadingTab)
        : renderBasicPaneHtml(vm, false);

  const tabsHtml = `<div class="rwb-wr-tabs" role="tablist" aria-label="右栏信息切换">${[
    { id: 'basic', label: '基本' },
    ...(overseas ? [] : [{ id: 'capital', label: '资金' }]),
    { id: 'news', label: '快讯' },
  ]
    .map(
      (t) =>
        `<button type="button" role="tab" class="rwb-wr-tab${tab === t.id ? ' is-active' : ''}" data-rwb-rail-tab="${t.id}" aria-selected="${tab === t.id}">${t.label}</button>`,
    )
    .join('')}</div>`;

  const topHtml = `${orderBook}${renderKvHtml(vm.quoteCellsSingle)}`;
  return `<div class="rwb-wr-body is-single"><div class="rwb-wr-scroll"><div class="rwb-wr-left">${topHtml}</div><div class="rwb-wr-pane">${paneHtml}</div></div>${tabsHtml}</div>`;
}
