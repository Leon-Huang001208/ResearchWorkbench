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

export const barCurrency = bar => String(bar?.currency || '').trim().toUpperCase();

export function hasMixedCurrencies(bars) {
  let known = '';
  for (const bar of bars) {
    const currency = barCurrency(bar);
    if (bar?.mixedCurrency || (known && currency && currency !== known)) return true;
    if (currency) known = currency;
  }
  return false;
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

export function overseasQuoteInfo(dh) {
  const market = overseasMarket(dh.symbol);
  if (!market) return null;
  const quote = dh.quote || {};
  const currency = quote.currency || dh.klineMeta?.currency || (dh.assetType === 'index' ? '点' : '币种待核');
  const raw = String(quote.date || quote['时间'] || dh.klineRows?.at(-1)?.date || '').trim();
  const timestamp = /T.*(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) ? Date.parse(raw) : NaN;
  const date = Number.isFinite(timestamp)
    ? new Intl.DateTimeFormat('sv-SE', { timeZone: market === 'HK' ? 'Asia/Hong_Kong' : 'America/New_York' }).format(timestamp)
    : raw.slice(0, 10);
  const provider = [dh?.quoteMeta?.provider, dh?.klineMeta?.provider]
    .find((value) => typeof value === 'string' && value.trim())?.trim() || '';
  const zone = market === 'HK' ? '香港时间' : '美东时间';
  const delay = quote.delay_minutes ?? dh.quoteMeta?.delay_minutes;
  const discontinued = dh.assetType === 'index' && (dh.profile?.discontinued === true || dh.profile?.status === 'discontinued');
  let status = '非实时';
  if (discontinued) status = `已停编 ${String(dh.profile.end_date || date).slice(0, 10)}`.trim();
  else if (delay != null && delay !== '' && Number.isFinite(Number(delay)) && Number(delay) >= 0) status = `延迟 ${Number(delay)} 分钟`;
  return { market, currency, date, provider, zone, status };
}

export function reportCurrency(row, meta) {
  return String(row?.report_currency || row?.reporting_currency || row?.currency || meta?.currency || '').trim().toUpperCase();
}

export function hasFinancialPair(row) {
  return [row?.TOTAL_OPERATE_INCOME ?? row?.revenue, row?.PARENT_NETPROFIT ?? row?.net_profit]
    .every(value => value != null && String(value).trim() && Number.isFinite(Number(value)));
}
