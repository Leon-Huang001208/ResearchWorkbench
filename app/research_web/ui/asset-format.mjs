/** Display scaling only. Raw snapshots, units and calculations remain unchanged. */
export function formatAssetMagnitude(value, unit = '', currency = '', options = {}) {
  if (value === null || value === undefined || typeof value === 'boolean' || !['number', 'string'].includes(typeof value) || String(value).trim() === '' || !Number.isFinite(Number(value))) return '—';
  const currencies = { CNY: '元', USD: '美元', HKD: '港元' };
  const canonical = { provider_defined: '', unknown: '', currency: currencies[currency] || currency || '原币', share: '股', shares: '股' };
  const text = typeof unit === 'string' ? Object.hasOwn(canonical, unit) ? canonical[unit] : unit : '';
  const match = /^(万|亿|百万|千)?(元|股|手|份|户|美元|港元)$/.exec(text);
  const multiplier = match ? ({ 万: 1e4, 亿: 1e8, 百万: 1e6, 千: 1e3 }[match[1]] || 1) : 1;
  const base = Number(value) * multiplier;
  if (!Number.isFinite(base)) return '—';
  const divisor = Math.abs(base) >= 1e8 ? 1e8 : 1e4;
  const magnitude = Math.abs(base) >= 1e8 ? '亿' : '万';
  const suffix = match ? match[2] : text;
  return `${(Object.is(base, -0) ? 0 : base / divisor).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: false })}${magnitude}${options?.compact === true ? '' : suffix}`;
}

/** Display lots only for identified mainland stocks with confirmed share units. */
export function formatAssetVolume(value, unit = '', assetIdentity = '', options = {}) {
  if (formatAssetMagnitude(value, unit) === '—') return '—';
  const normalized = typeof unit === 'string' ? /^(?:share|shares)$/i.test(unit) ? '股' : unit : '';
  const lots = typeof assetIdentity === 'string' && /^stock:\d{6}\.(?:SH|SZ|BJ)$/i.test(assetIdentity) && /^(?:万|亿|百万|千)?股$/.test(normalized);
  return formatAssetMagnitude(lots ? Number(value) / 100 : value, lots ? normalized.replace(/股$/, '手') : normalized, '', options);
}

export const ASSET_MAGNITUDE_FIELDS = new Set(['volume', 'vol', 'amount', 'turnover', 'market_cap', 'total_shares', 'revenue', 'net_profit', 'net_profit_parent', 'total_assets', 'operating_cost', 'gross_profit', 'gross_profit_ttm', 'free_cf', 'equity', 'financing_balance', 'financing_buy', 'financing_repay', 'margin_balance', 'margin_buy', 'margin_repay', 'securities_lending_volume', 'securities_lending_sell', 'securities_lending_repay', 'short_balance', 'short_sell_vol', 'short_repay_vol', 'north_bound_shares', 'main_force_inflow', 'top10_quantity', 'institutional_holding', 'average_holding']);


// A-share display semantics only: positive red, negative green, zero/unknown neutral.
const movementNumber = value => {
  if (typeof value === 'string' && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim())) value = Number(value);
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
};
export function assetChangeClass(value) {
  const n = movementNumber(value);
  return n === null || n === 0 ? '' : n > 0 ? 'asset-price-up' : 'asset-price-down';
}
export function assetPriceClass(value, previousClose) {
  const price = movementNumber(value); const base = movementNumber(previousClose);
  return price === null || base === null || price <= 0 || base <= 0 ? '' : assetChangeClass(price - base);
}

// HK stocks can trade in thousandths. Keep the existing two-place minimum.
const hkPrice = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2, maximumFractionDigits: 3, useGrouping: false,
});
export function formatAssetPrice(value, identity, fallback = n => n.toFixed(2)) {
  return Number.isFinite(value) && typeof identity === 'string' && /^(?:stock:)?\d{4,5}\.HK$/i.test(identity)
    ? hkPrice.format(value) : fallback(value);
}

export const barCurrency = bar => (String(bar?.currency || '').trim() || String(bar?.sessionCurrency || '').trim()).toUpperCase();

export function hasMixedCurrencies(bars) {
  let known = '';
  for (const bar of bars) {
    const currency = barCurrency(bar);
    if (bar?.mixedCurrency || (known && currency && currency !== known)) return true;
    if (currency) known = currency;
  }
  return false;
}

// Work backwards from the quote. A currency break starts a new segment:
// the bar on that boundary is a valid base, but earlier bars are not.
export function comparableIndexBars(rows, date, quote) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || quote?.mixedCurrency || quote?.currencyBreak) return [];
  let currency = barCurrency(quote);
  let end = rows.length;
  while (end && rows[end - 1].date > date) end--;
  let start = end;
  while (start > 0) {
    const bar = rows[start - 1];
    const unit = barCurrency(bar);
    if (bar.mixedCurrency || (unit && currency && unit !== currency)) break;
    currency ||= unit;
    start--;
    if (bar.currencyBreak) break;
  }
  return rows.slice(start, end);
}

// A boundary on the current bar can reflect a change across missing currency labels.
export function comparablePreviousClose(current, previous) {
  return current?.currencyBreak || hasMixedCurrencies([current, previous]) ? null : previous?.close;
}

// DataHub supplies exchange-local trading dates. Never interpret a date-only bar
// as a UTC timestamp or infer a live trading session from the browser clock.
export function overseasMarket(symbol) {
  const code = String(symbol || '').trim().toUpperCase();
  if (code.endsWith('.HK') || code.endsWith('.HI') || ['HSI', 'HSCEI', 'HSTECH'].includes(code)) return 'HK';
  if (code.endsWith('.US') || code.endsWith('.GI') || ['NASDAQ', 'SP500', 'DJI', 'NDX', 'IXIC'].includes(code)) return 'US';
  return '';
}

export function exchangeDay(market, value) {
  const raw = String(value || '').trim();
  if (!market) return raw.slice(0, 10);
  const day = raw.slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(Date.parse(day)) || !new Date(day).toISOString().startsWith(day)) return '';
  if (raw === day) return day;
  if (!/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) || !Number.isFinite(Date.parse(raw))) return '';
  return new Intl.DateTimeFormat('sv-SE', { timeZone: market === 'HK' ? 'Asia/Hong_Kong' : 'America/New_York' }).format(Date.parse(raw));
}

export function reportedNumber(...fields) {
  for (const value of fields) {
    if (typeof value !== 'number' && !(typeof value === 'string' && value.trim())) continue;
    const number = Number(value);
    if (Number.isFinite(number)) return number;
  }
  return null;
}

export function indexQuoteSession(symbol, assetType, quote) {
  const market = assetType === 'index' && overseasMarket(symbol);
  if (!market || (quote?.price ?? quote?.close ?? quote?.['最新价']) == null) return undefined;
  return exchangeDay(market, quote.quote_trade_date || quote.trade_date || quote.date || quote['时间'] || quote.as_of);
}

// Normalized daily rows are sorted ascending. An independent quote need not
// describe the last closed bar, and a missing session is not today's session.
export function quoteBarContext(symbol, assetType, quote, bars) {
  const sessionDate = indexQuoteSession(symbol, assetType, quote);
  if (sessionDate === undefined) {
    const latestBar = bars.at(-1);
    return { latestBar, priorClose: comparablePreviousClose(latestBar, bars.at(-2)) };
  }
  const same = sessionDate ? bars.findLast(bar => bar.date === sessionDate) : null;
  const previous = sessionDate ? bars.findLast(bar => bar.date < sessionDate) : null;
  const latestBar = hasMixedCurrencies([quote, same]) ? null : same;
  const reportedChange = reportedNumber(quote.change, quote['涨跌额']);
  const reportedPct = reportedNumber(quote.change_pct, quote.pct_chg, quote['涨跌幅']);
  const supplied = reportedChange !== null || reportedPct !== null;
  const priorClose = supplied || quote.currencyBreak || hasMixedCurrencies([quote, same, previous])
    ? null : comparablePreviousClose(same, previous);
  return { latestBar, priorClose, sessionDate, reportedChange, reportedPct };
}

export function overseasQuoteInfo(dh) {
  const market = overseasMarket(dh.symbol);
  if (!market) return null;
  const quote = dh.quote || {};
  const priced = (quote['最新价'] ?? quote.close ?? quote.price) != null;
  const currency = quote.currency || (!priced && dh.klineMeta?.currency) || (dh.assetType === 'index' ? '点' : '币种待核');
  const date = exchangeDay(market, quote.quote_trade_date || quote.trade_date || quote.date || quote['时间'] || quote.as_of || (!priced && dh.klineRows?.at(-1)?.date));
  const provider = [dh?.quoteMeta?.provider, !priced && dh?.klineMeta?.provider]
    .find((value) => typeof value === 'string' && value.trim() && !value.includes('://'))?.trim() || '';
  const zone = market === 'HK' ? '香港时间' : '美东时间';
  const delay = quote.delay_minutes ?? dh.quoteMeta?.delay_minutes;
  const retired = dh.assetType === 'index' && [dh.profile, quote].find(row => row?.discontinued === true || row?.status === 'discontinued');
  let status = '非实时';
  if (retired) {
    const end = typeof retired.end_date === 'string' ? retired.end_date.trim() : '';
    const valid = /^\d{4}-\d{2}-\d{2}$/.test(end) && Number.isFinite(Date.parse(end)) && new Date(end).toISOString().startsWith(end);
    status = `已停编 ${valid ? end : '日期待核'}`;
  } else if (dh.quoteMeta?.frequency !== 'daily' && (typeof delay === 'number' || typeof delay === 'string')
    && /^\d+(?:\.\d+)?$/.test(String(delay).trim()) && Number.isFinite(Number(delay))) {
    status = `延迟 ${Number(delay)} 分钟`;
  }
  return { market, currency, date, provider, zone, status, retired: Boolean(retired) };
}

export function reportCurrency(row, meta) {
  return String(row?.report_currency || row?.reporting_currency || row?.currency || meta?.currency || '').trim().toUpperCase();
}

export function hasFinancialPair(row) {
  return [row?.TOTAL_OPERATE_INCOME ?? row?.revenue, row?.PARENT_NETPROFIT ?? row?.net_profit]
    .every(value => value != null && String(value).trim() && Number.isFinite(Number(value)));
}
