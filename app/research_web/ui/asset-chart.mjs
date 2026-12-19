import {INDICATOR_IDS, INDICATOR_CATALOG, UNAVAILABLE_INDICATORS, DEFAULT_FAVORITES, INDICATOR_RULES, normalizeIndicatorSettings, normalizeFavorites, calculatePanelIndicators, indicatorSeries, indicatorTitle, panelField} from './asset-indicator-library.mjs';
import {indicatorStrip, indicatorManager, indicatorParameterForm, readStoredChartPresets, writeStoredChartPresets, activePresetIdFor, CHART_PRESETS_STORAGE_KEY} from './asset-panel-manager.mjs';
import { barCurrency, comparablePreviousClose, formatAssetPrice, formatAssetMagnitude, formatAssetVolume, assetPriceClass, assetChangeClass } from './asset-format.mjs';
import { escapeHTML as e } from './markdown.mjs';
import { safeLog } from './core.mjs';
import { createRangeController } from './asset-range-controller.mjs';
import { MA_PERIODS, finite, enrichMarketBars, aggregateMarketBars, sourceFrequency } from './asset-indicators.mjs';
import { CHIP_AGES, estimateChips, normalizeChipSettings, unavailable } from './asset-chips.mjs';
import { chipPanel, chipStatistics, chipSettingsForm, chipChartOption, chipPeakLines, chipReason } from './asset-chip-panel.mjs';
export { enrichMarketBars } from './asset-indicators.mjs';

const UP = '#ff4d4f'; const DOWN = '#00c896';
const COLORS = ['#ed8936', '#3182ce', '#805ad5', '#10b981', '#22d3ee', '#a3a3a3'];
const LIGHT_COLORS = ['#c2410c', '#1d4ed8', '#6d28d9', '#047857', '#0e7490', '#475569'];
const CHART_THEMES = {
  dark: {
    mode: 'dark',
    seriesColors: ['#d1d5db','#ed8936','#22d3ee','#a78bfa'],
    maColors: COLORS,
    bollColors: ['#facc15', '#cbd5e1', '#e879f9'],
    lineColor: '#22d3ee',
    lineAreaTop: 'rgba(34, 211, 238, 0.24)',
    lineAreaBottom: 'rgba(34, 211, 238, 0.01)',
    text: '#d1d5db', muted: '#9ca3af', grid: 'rgba(148,163,184,.18)', surface: '#11151c', selected: 'rgba(148,163,184,.18)',
  },
  light: {
    mode: 'light',
    seriesColors: ['#242424','#a5500d','#086aa6','#7552a2'],
    maColors: LIGHT_COLORS,
    bollColors: ['#b45309', '#334155', '#a21caf'],
    lineColor: '#0284c7',
    lineAreaTop: 'rgba(2, 132, 199, 0.20)',
    lineAreaBottom: 'rgba(2, 132, 199, 0.01)',
    text: '#242424', muted: '#686860', grid: '#e8e8e5', surface: '#fafaf9', selected: '#e8e8e5',
  },
};
// Pure option builders remain usable without a DOM; browser controllers supply
// the resolved page tokens so the canvas never owns a separate color scheme.
const chartTheme = theme => ({ ...(theme === 'light' || theme?.mode === 'light' ? CHART_THEMES.light : CHART_THEMES.dark), ...(theme && typeof theme === 'object' ? theme : {}) });
const BOLL = [['bollUpper', 'BOLL上轨'], ['ma20', 'BOLL中轨'], ['bollLower', 'BOLL下轨']];
const clamp = (v, low, high) => Math.min(high, Math.max(low, v));
const fmt = (v, digits = 2) => finite(v) === null ? '—' : v.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const priceFmt = value => finite(value) === null ? '—' : Number(value).toFixed(2);
const initialRange = (length, visible = 120) => {
  const count = finite(visible) !== null && visible > 0 ? Math.round(visible) : 120;
  return { start: Math.max(0, length - count), end: length, activeIndex: length - 1 };
};
const periodLabel = period => ({ timeshare: '分时', multiday: '5日分时', '1m': '1分', '5m': '5分', '15m': '15分', '30m': '30分', '60m': '60分', '120m': '120分', day: '日', week: '周', month: '月', unknown: '原始（频率未知）' })[period] || '原始';
const STOCK_PERIOD_SPECS = Object.freeze([
  ['timeshare', '分时'],
  ['multiday', '多日'],
  ['1m', '1分'],
  ['5m', '5分'],
  ['15m', '15分'],
  ['30m', '30分'],
  ['60m', '60分'],
  ['120m', '120分'],
  ['day', '日K'],
  ['week', '周K'],
  ['month', '月K'],
]);
const INTRADAY_PERIOD_SET = new Set(['timeshare', 'multiday', '1m', '5m', '15m', '30m', '60m', '120m']);
const maEnabled = state => Array.isArray(state.enabledMA) ? state.enabledMA : MA_PERIODS;
const overlayKeys = state => state.overlay === 'boll' ? BOLL.map(v => v[0]) : state.overlay === 'none' ? [] : maEnabled(state).map(n => `ma${n}`);
const overlayLegendSelected = state => Object.fromEntries([...MA_PERIODS.map(period => [`MA${period}`, (state.overlay || 'ma') === 'ma' && maEnabled(state).includes(period)]), ...BOLL.map(([, name]) => [name, state.overlay === 'boll'])]);
const PANEL_NAMES = Object.fromEntries(INDICATOR_CATALOG.map(item => [item.id,item.name]));
const DEFAULT_PANELS = ['volume', 'macd'];
const panelsFor = state => [...new Set((Array.isArray(state.panels) ? state.panels : DEFAULT_PANELS).filter(id => Object.hasOwn(PANEL_NAMES, id)))];
const historyFor = metadata => metadata.asset_history || {};
const canLoadChip = metadata => Boolean(metadata.canLoadHistory && (historyFor(metadata).source === 'tinysoft' || ((historyFor(metadata).source === 'auto' || !historyFor(metadata).source) && (metadata.provider === 'tinysoft' || metadata.source === 'tinysoft'))));
const jobFor = metadata => metadata.historyJob || historyFor(metadata).job || {};
const completeHistory = metadata => {
  const history = historyFor(metadata); const coverage = history.coverage || {};
  if (Object.hasOwn(coverage, 'full_history')) return coverage.full_history === true;
  if (coverage.scope && coverage.scope !== 'all') return false;
  return coverage.complete === true || history.coverage_complete === true || history.complete === true;
};
const busyHistory = metadata => ['queued', 'pending', 'running', 'loading', 'fetching', 'cancelling', 'draining', 'waiting_resources'].includes(String(jobFor(metadata).status || jobFor(metadata).state || ''));
const retryableHistory = metadata => typeof jobFor(metadata).retryable === 'boolean' ? jobFor(metadata).retryable : ['failed', 'error', 'interrupted', 'cancelled'].includes(String(jobFor(metadata).status || jobFor(metadata).state || ''));
const requiresHistoryRebuild = metadata => jobFor(metadata).retryable === false && ['failed', 'error', 'interrupted'].includes(String(jobFor(metadata).status || jobFor(metadata).state || ''));
const adjustmentFor = metadata => {
  const text = String(historyFor(metadata).adjustment || metadata.adjustment || 'qfq');
  return ({ '不复权': 'none', '前复权': 'qfq', '后复权': 'hfq' })[text] || (['none', 'qfq', 'hfq'].includes(text) ? text : 'qfq');
};
const adjustmentLabel = value => ({ none: '不复权', qfq: '前复权', hfq: '后复权' })[value] || String(value || '口径未提供');
const nearestIndex = (bars, date) => {
  if (!bars.length) return -1;
  if (!date) return bars.length - 1;
  const index = bars.findIndex(bar => bar.date >= date);
  return index < 0 ? bars.length - 1 : index;
};
const actualDateIndex = (bars, date) => {
  const next = nearestIndex(bars, date);
  if (next <= 0 || !date || bars[next]?.date === date) return next;
  return Math.abs(Date.parse(bars[next - 1].date) - Date.parse(date)) <= Math.abs(Date.parse(bars[next].date) - Date.parse(date)) ? next - 1 : next;
};
const selectedIndex = (bars, state) => state.selectedDate ? nearestIndex(bars, state.selectedDate) : finite(state.activeIndex) === null ? bars.length - 1 : clamp(Math.round(state.activeIndex), 0, bars.length - 1);
const identityFor = (metadata, key) => {
  const identity = metadata.assetIdentity;
  const asset=typeof identity === 'string' ? identity : identity && typeof identity === 'object' ? `${identity.code || identity.asset || ''}:${identity.asset_type || identity.type || 'stock'}` : String(key || '').split(':dataset:')[0];
  return JSON.stringify([metadata.accountIdentity || 'single-user',asset,metadata.chartIdentity || '']);
};
const MAIN_RATIO_KEY = 'rwb.asset.chart.mainRatio.v1';
function readSavedMainRatio() {
  try {
    const raw = globalThis.localStorage?.getItem?.(MAIN_RATIO_KEY);
    if (!raw) return null;
    const num = Number(raw);
    return Number.isFinite(num) && num >= 0.28 && num <= 0.82 ? num : null;
  } catch {
    return null;
  }
}
function saveMainRatio(ratio) {
  try {
    if (ratio === null || ratio === undefined) globalThis.localStorage?.removeItem?.(MAIN_RATIO_KEY);
    else globalThis.localStorage?.setItem?.(MAIN_RATIO_KEY, String(Number(ratio).toFixed(4)));
  } catch { /* Ignore storage quota / sandbox errors. */ }
}
function chartLayout(state = {}) {
  const panels = panelsFor(state);
  const top = 26;
  const bottomReserve = 50;
  const stageHeight = finite(state.stageHeight);
  const ratio = finite(state.mainHeightRatio);

  if (stageHeight !== null && stageHeight >= 320) {
    const lockedReserve = 42;
    const totalHeight = Math.round(stageHeight);
    const usable = Math.max(200, totalHeight - top - lockedReserve);
    if (!panels.length) {
      return {
        panels,
        top,
        mainHeight: usable,
        panelStep: 0,
        panelPlotOffset: 26,
        panelPlotHeight: 0,
        height: totalHeight,
        bottomReserve: lockedReserve,
        viewportLocked: true,
        grid: [{ left: 8, right: 54, top, height: usable }],
      };
    }
    const minStep = 48;
    const desiredRatio = ratio !== null ? clamp(ratio, 0.28, 0.82) : 0.56;
    const maxMain = Math.max(150, usable - panels.length * minStep);
    const minMain = Math.min(160, maxMain);
    const mainHeight = Math.round(clamp(usable * desiredRatio, minMain, maxMain));
    const subArea = Math.max(panels.length * minStep, usable - mainHeight);
    const panelStep = Math.floor(subArea / panels.length);
    const panelPlotOffset = panelStep >= 84 ? 26 : 22;
    const panelPlotHeight = Math.max(22, panelStep - panelPlotOffset - 4);
    const height = Math.max(totalHeight, top + mainHeight + panels.length * panelStep + lockedReserve);
    return {
      panels,
      top,
      mainHeight,
      panelStep,
      panelPlotOffset,
      panelPlotHeight,
      height,
      bottomReserve: lockedReserve,
      viewportLocked: true,
      grid: [
        { left: 8, right: 54, top, height: mainHeight },
        ...panels.map((id, index) => ({
          left: 8,
          right: 54,
          top: top + mainHeight + panelPlotOffset + index * panelStep,
          height: panelPlotHeight,
        })),
      ],
    };
  }

  const mainHeight = ratio !== null ? Math.round(clamp(300 * (ratio / 0.56), 160, 520)) : 300;
  const panelStep = 100;
  return {
    panels,
    top,
    mainHeight,
    panelStep,
    panelPlotOffset: 28,
    panelPlotHeight: 68,
    height: top + mainHeight + panels.length * panelStep + bottomReserve,
    viewportLocked: false,
    grid: [
      { left: 8, right: 54, top, height: mainHeight },
      ...panels.map((id, index) => ({
        left: 8,
        right: 54,
        top: top + mainHeight + 28 + index * panelStep,
        height: 68,
      })),
    ],
  };
}
function rangeFor(length, state = {}) {
  if (!length) return { start: 0, end: 0, activeIndex: -1 };
  const end = finite(state.end) === null || !state.end ? length : clamp(Math.floor(state.end), 1, length);
  const start = finite(state.start) === null ? Math.max(0, end - 120) : clamp(Math.floor(state.start), 0, end - 1);
  const activeIndex = finite(state.activeIndex) === null ? end - 1 : clamp(Math.round(state.activeIndex), 0, length - 1);
  return { start, end, activeIndex };
}
function displayBars(rows, state, metadata) {
  const bars = enrichMarketBars(rows, {timestamp: metadata.minute_k === true}); const source = sourceFrequency(metadata.frequency);
  return calculatePanelIndicators(source === 'day' && ['week', 'month'].includes(state.period) ? aggregateMarketBars(bars, state.period) : bars, state.indicatorSettings);
}
const BENCHMARK_PRESETS = [
  ['000300.SH', '沪深300'],
  ['000001.SH', '上证指数'],
  ['399006.SZ', '创业板指'],
  ['000688.SH', '科创50'],
  ['000905.SH', '中证500'],
  ['HSTECH', '恒生科技'],
];

export function computeBenchmarkProjection(bars = [], benchmarkBars = [], startIdx = 0) {
  if (!Array.isArray(bars) || bars.length < 2 || !Array.isArray(benchmarkBars) || !benchmarkBars.length) {
    return null;
  }
  const byDate = new Map();
  for (const row of benchmarkBars) {
    const d = String(row?.date || '').slice(0, 10);
    const c = finite(row?.close);
    if (d && c !== null && c > 0) byDate.set(d, c);
  }
  if (!byDate.size) return null;
  const clampedStart = clamp(Math.floor(startIdx || 0), 0, bars.length - 1);
  let anchorAsset = null;
  let anchorBench = null;
  let anchorIdx = -1;
  for (let i = clampedStart; i < bars.length; i += 1) {
    const d = String(bars[i]?.source_end_date || bars[i]?.date || '').slice(0, 10);
    const ac = finite(bars[i]?.close);
    const bc = byDate.get(d) ?? null;
    if (ac !== null && ac > 0 && bc !== null && bc > 0) {
      anchorAsset = ac;
      anchorBench = bc;
      anchorIdx = i;
      break;
    }
  }
  if (anchorIdx < 0) return null;
  const projected = [];
  const benchRetByIdx = new Map();
  const assetRetByIdx = new Map();
  let lastBench = anchorBench;
  for (let i = 0; i < bars.length; i += 1) {
    const d = String(bars[i]?.source_end_date || bars[i]?.date || '').slice(0, 10);
    const ac = finite(bars[i]?.close);
    const exactBench = byDate.get(d);
    if (exactBench !== undefined) lastBench = exactBench;
    const bc = exactBench !== undefined ? exactBench : (i >= anchorIdx ? lastBench : null);
    if (bc !== null && bc > 0) {
      const scaled = anchorAsset * (bc / anchorBench);
      projected.push([i, Number(scaled.toFixed(4))]);
      benchRetByIdx.set(i, ((bc / anchorBench) - 1) * 100);
      if (ac !== null && ac > 0) {
        assetRetByIdx.set(i, ((ac / anchorAsset) - 1) * 100);
      }
    } else {
      projected.push([i, null]);
    }
  }
  return { anchorIdx, anchorAsset, anchorBench, projected, benchRetByIdx, assetRetByIdx };
}

function priceDomain(bars, state, metadata = {}, extraValues = []) {
  const { start, end } = rangeFor(bars.length, state); const keys = metadata?.lockPriceDomainToCandles ? [] : overlayKeys(state); const values = [];
  for (const bar of bars.slice(start, end)) {
    if (metadata.chartMode === 'line' && finite(bar.close) !== null) values.push(bar.close);
    else if (bar.validOHLC && !bar.gap) values.push(bar.low, bar.high);
    for (const key of keys) if (finite(bar[key]) !== null) values.push(bar[key]);
  }
  for (const v of extraValues) if (finite(v) !== null) values.push(v);
  if (!values.length) return [0, 1];
  const low = Math.min(...values); const high = Math.max(...values); const padding = Math.max((high - low) * .08, .01);
  const baseLow = low - padding; const baseHigh = high + padding;
  const scale = finite(state.priceScale);
  if (scale !== null && scale > 0 && Math.abs(scale - 1) > 0.005) {
    const clamped = clamp(scale, 0.3, 4);
    const center = (baseLow + baseHigh) / 2;
    const half = ((baseHigh - baseLow) / 2) / clamped;
    return [center - half, center + half];
  }
  return [baseLow, baseHigh];
}
function kdjDomain(bars, state) {
  const range = rangeFor(bars.length, state);
  const values = bars.slice(range.start, range.end).flatMap(b => [b[panelField('kdj','k')] ?? b.k, b[panelField('kdj','d')] ?? b.d, b[panelField('kdj','j')] ?? b.j]).filter(v => finite(v) !== null);
  return [Math.min(0, ...values), Math.max(100, ...values)];
}
function panelDomain(id, bars, state) {
  if (id === 'kdj') {
    const [low, high] = kdjDomain(bars, state);
    return { min: low, max: high };
  }
  if (['rsi', 'wr', 'dmi'].includes(id)) {
    return { min: 0, max: 100 };
  }
  const range = rangeFor(bars.length, state);
  const visible = bars.slice(range.start, range.end);
  const values = [];
  const items = indicatorSeries(id);
  for (const bar of visible) {
    for (const item of items) {
      const v = finite(bar[item.key] ?? (id === 'volume' && item.name === 'VOL' ? bar.volume : null));
      if (v !== null) values.push(v);
    }
  }
  if (!values.length) return {};
  if (id === 'volume') {
    const maxVal = Math.max(...values);
    return { min: 0, max: maxVal > 0 ? maxVal * 1.08 : 1 };
  }
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  if (id === 'macd') {
    lo = Math.min(0, lo);
    hi = Math.max(0, hi);
  }
  const span = hi - lo;
  const pad = Math.max(span * 0.1, Math.abs(hi || lo) * 0.02, 0.01);
  const min = ['atr', 'vr'].includes(id) && lo >= 0 ? Math.max(0, lo - pad) : lo - pad;
  return { min, max: hi + pad };
}
const subAxisFmt = value => {
  const n = finite(value);
  if (n === null) return '';
  if (Math.abs(n) >= 100) return n.toFixed(0);
  if (Math.abs(n) >= 10) return Number(n.toFixed(1)).toString();
  return Number(n.toFixed(2)).toString();
};
function fieldUnit(metadata, key) {
  const fields = metadata.fields; const field = Array.isArray(fields) ? fields.find(f => f?.name === key || f?.key === key) : fields?.[key];
  if (typeof field !== 'object' || !field) return '';
  const unit = String(field.unit || field.units || '').trim(); const normalized = unit.toLowerCase();
  const currency = String(field.currency || (normalized === 'currency' ? metadata.currency : '') || '').toUpperCase();
  const currencies = { CNY: '元', RMB: '元', USD: '美元', HKD: '港元', EUR: '欧元', GBP: '英镑', JPY: '日元' };
  if (normalized === 'share' || normalized === 'shares') return '股';
  if (currencies[unit.toUpperCase()]) return currencies[unit.toUpperCase()];
  if ((!unit || normalized === 'currency') && currencies[currency]) return currencies[currency];
  return /^(?:万|亿)?(?:股|手|元|美元|港元|份|张|吨|克)$/.test(unit) ? unit : '';
}
function metadataLabel(metadata) {
  const history = historyFor(metadata), coverage = history.coverage || {};
  const start = coverage.actual_range?.start_date || coverage.actual_range?.start || history.loaded_start || '';
  const end = coverage.actual_range?.end_date || coverage.actual_range?.end || history.loaded_end || '';
  return [`${periodLabel(sourceFrequency(metadata.frequency))}线`, adjustmentLabel(adjustmentFor(metadata)), start ? `${start}${end ? `–${end}` : ''}` : '', coverage.boundary_verified === false ? '历史起点未核实' : ''].filter(Boolean).join(' · ');
}
function timeshareReadout(point, timeline = {}, metadata = {}) {
  if (!point) {
    if (metadata.intradayLoading) {
      return '<span class="rwb-inline-skel-pill" role="status" aria-label="正在加载分时行情"><i class="rwb-skel-bar"></i></span>';
    }
    if (metadata.intradayError) return `<span class="asset-chart-warning">${e(metadata.intradayError)}</span>`;
    return '<span>暂无分时行情数据。</span>';
  }
  const base = finite(point.dayPrevClose ?? timeline.prevClose);
  const price = finite(point.close);
  const avg = finite(point.avg);
  const diff = base !== null && price !== null ? price - base : null;
  const pct = base && diff !== null ? (diff / base) * 100 : null;
  const movement = pct === null ? '—' : `${pct > 0 ? '+' : ''}${fmt(pct)}%（${diff > 0 ? '+' : ''}${fmt(diff)}）`;
  const volText = formatAssetVolume(point.volume, '股', metadata.assetIdentity || 'stock:000001.SZ', { compact: true });
  const amtText = formatAssetMagnitude(point.amount, '元', '', { compact: true });
  const stamp = timeline.multiDay ? point.time : `${point.day || ''} ${point.time || ''}`.trim();
  const values = [
    ['价', fmt(price), assetPriceClass(price, base)],
    ['涨跌', movement, assetChangeClass(pct)],
    ['均价', fmt(avg), assetPriceClass(avg, base)],
    ['量', volText, ''],
    ['额', amtText, ''],
  ];
  return `<span class="asset-history-date"><strong>${e(stamp)}</strong></span>${values.map(([label, value, tone]) => `<span>${e(label)} <strong${tone ? ` class="${tone}"` : ''}>${e(value)}</strong></span>`).join('')}`;
}
function timeshareOverlayReadout(point, timeline = {}, palette = CHART_THEMES.dark) {
  if (!point) return '';
  const isLight = palette === 'light' || palette?.mode === 'light';
  const priceColor = isLight ? '#0f172a' : '#f1f5f9';
  const avgColor = isLight ? '#d97706' : '#f59e0b';
  const baseColor = palette?.muted || '#9ca3af';
  const base = finite(timeline?.prevClose);
  return [
    `<span style="--asset-series-color:${priceColor}">分时价: ${e(fmt(point?.close))}</span>`,
    `<span style="--asset-series-color:${avgColor}">均价: ${e(fmt(point?.avg))}</span>`,
    ...(base !== null ? [`<span style="--asset-series-color:${baseColor}">昨收: ${e(fmt(base))}</span>`] : []),
  ].join('');
}
export function computeVolumeAnomalies(bars = [], { window = 20, ratioThreshold = 2.0, extremeThreshold = 3.0 } = {}) {
  if (!Array.isArray(bars) || bars.length <= window) return [];
  const out = [];
  let rollingSum = 0;
  for (let i = 0; i < bars.length; i += 1) {
    const vol = finite(bars[i]?.volume);
    if (i >= window) {
      const avg = rollingSum / window;
      if (vol !== null && avg > 0 && vol / avg >= ratioThreshold && bars[i]?.validOHLC) {
        const ratio = Number((vol / avg).toFixed(1));
        const up = Number(bars[i].close) >= Number(bars[i].open);
        out.push({
          barIndex: i,
          date: String(bars[i].date || '').slice(0, 10),
          ratio,
          isExtreme: ratio >= extremeThreshold,
          volume: vol,
          kind: up ? 'vol_up' : 'vol_down',
          y: finite(bars[i].low) ?? finite(bars[i].close),
        });
      }
      const leaving = finite(bars[i - window]?.volume);
      if (leaving !== null && leaving > 0) rollingSum -= leaving;
    }
    if (vol !== null && vol > 0) rollingSum += vol;
  }
  return out.length > 40 ? out.slice(-40) : out;
}

// Keep original chart indices. A missing currency alone does not start a new run.
function* priceRanges(bars) {
  let start = 0, known = '';
  for (let i = 0; i < bars.length; i++) {
    const bar = bars[i];
    const currency = barCurrency(bar);
    const gap = !bar?.validOHLC || bar.gap || bar.mixedCurrency;
    if (gap || bar.currencyBreak || (known && currency && known !== currency)) {
      if (i > start) yield [start, i];
      start = gap ? i + 1 : i;
      known = '';
    }
    if (!gap && currency) known = currency;
  }
  if (start < bars.length) yield [start, bars.length];
}

export function computePlatformBreakouts(
  bars = [],
  { lookback = 20, maxAmplitudePct = 18, maxDriftPct = 14, volConfirmRatio = 1.3, cooldown = 10 } = {},
) {
  if (!Array.isArray(bars) || bars.length <= lookback) return [];
  const out = [];
  for (const [start, end] of priceRanges(bars)) {
    scanBox(start, end);
  }
  return out.slice(-12);

  function scanBox(start, end) {
    let lastUpIdx = -cooldown - 1;
    let lastDownIdx = -cooldown - 1;
    for (let i = start + lookback; i < end; i += 1) {
      const cur = bars[i];
      const prev = bars[i - 1];
      if (!cur?.validOHLC || !prev?.validOHLC) continue;
      let boxHigh = -Infinity;
      let boxLow = Infinity;
      let volSum = 0;
      let volCount = 0;
      for (let j = i - lookback; j < i; j += 1) {
        const h = finite(bars[j]?.high);
        const l = finite(bars[j]?.low);
        const v = finite(bars[j]?.volume);
        if (h !== null && h > boxHigh) boxHigh = h;
        if (l !== null && l < boxLow) boxLow = l;
        if (v !== null && v > 0) {
          volSum += v;
          volCount += 1;
        }
      }
      if (!Number.isFinite(boxHigh) || !Number.isFinite(boxLow) || boxLow <= 0 || boxHigh <= boxLow) continue;
      const amplitudePct = ((boxHigh - boxLow) / boxLow) * 100;
      if (amplitudePct > maxAmplitudePct) continue;
      const startClose = finite(bars[i - lookback]?.close);
      const endClose = finite(prev.close);
      if (startClose !== null && endClose !== null) {
        const driftPct = (Math.abs(endClose - startClose) / boxLow) * 100;
        if (driftPct > maxDriftPct) continue;
      }
      const avgVol = volCount > 0 ? volSum / volCount : 0;
      const curVol = finite(cur.volume);
      const volRatio = avgVol > 0 && curVol !== null && curVol > 0 ? Number((curVol / avgVol).toFixed(2)) : null;
      const volConfirmed = volRatio !== null && volRatio >= volConfirmRatio;

      if (cur.close > boxHigh && prev.close <= boxHigh && i - lastUpIdx >= cooldown) {
        lastUpIdx = i;
        out.push({
          barIndex: i,
          boxStartIdx: i - lookback,
          boxEndIdx: i - 1,
          date: String(cur.date || '').slice(0, 10),
          kind: 'break_up',
          level: Number(boxHigh.toFixed(2)),
          boxHigh: Number(boxHigh.toFixed(2)),
          boxLow: Number(boxLow.toFixed(2)),
          amplitudePct: Number(amplitudePct.toFixed(1)),
          volRatio,
          volConfirmed,
          y: finite(cur.high) ?? cur.close,
        });
      } else if (cur.close < boxLow && prev.close >= boxLow && i - lastDownIdx >= cooldown) {
        lastDownIdx = i;
        out.push({
          barIndex: i,
          boxStartIdx: i - lookback,
          boxEndIdx: i - 1,
          date: String(cur.date || '').slice(0, 10),
          kind: 'break_down',
          level: Number(boxLow.toFixed(2)),
          boxHigh: Number(boxHigh.toFixed(2)),
          boxLow: Number(boxLow.toFixed(2)),
          amplitudePct: Number(amplitudePct.toFixed(1)),
          volRatio,
          volConfirmed,
          y: finite(cur.low) ?? cur.close,
        });
      }
    }
  }
}

/** Standard Chanlun centers (中枢): price overlap [ZD, ZG] of 3 consecutive strokes. */
export function computeChanlunCenters(pivots = []) {
  if (!Array.isArray(pivots) || pivots.length < 4) return [];
  const centers = [];
  let i = 0;
  while (i <= pivots.length - 4) {
    const s1High = Math.max(pivots[i].price, pivots[i + 1].price);
    const s1Low = Math.min(pivots[i].price, pivots[i + 1].price);
    const s2High = Math.max(pivots[i + 1].price, pivots[i + 2].price);
    const s2Low = Math.min(pivots[i + 1].price, pivots[i + 2].price);
    const s3High = Math.max(pivots[i + 2].price, pivots[i + 3].price);
    const s3Low = Math.min(pivots[i + 2].price, pivots[i + 3].price);
    const zg = Math.min(s1High, s2High, s3High);
    const zd = Math.max(s1Low, s2Low, s3Low);
    if (zg > zd) {
      let endPivotIdx = i + 3;
      // Extend center across subsequent strokes that still overlap [zd, zg]
      while (endPivotIdx + 1 < pivots.length) {
        const nextHigh = Math.max(pivots[endPivotIdx].price, pivots[endPivotIdx + 1].price);
        const nextLow = Math.min(pivots[endPivotIdx].price, pivots[endPivotIdx + 1].price);
        if (nextLow <= zg && nextHigh >= zd) {
          endPivotIdx += 1;
        } else {
          break;
        }
      }
      centers.push({
        startIdx: pivots[i + 1].barIndex,
        endIdx: pivots[endPivotIdx].barIndex,
        zg: Number(zg.toFixed(2)),
        zd: Number(zd.toFixed(2)),
      });
      i = endPivotIdx;
    } else {
      i += 1;
    }
  }
  return centers.length > 3 ? centers.slice(-3) : centers;
}

/**
 * Classic price-action morphology:
 * 1) Context-filtered candlestick reversal patterns (Engulfing, Morning/Evening Star, Hammer, Shooting Star).
 * 2) Swing structural patterns (W-Bottom, M-Top, Head & Shoulders Top/Bottom) derived from strict pivots.
 */
export function computeChartMorphology(bars = [], { cooldown = 6 } = {}) {
  const empty = { candlePatterns: [], structurePatterns: [] };
  if (!Array.isArray(bars) || bars.length < 8) return empty;

  const candlePatterns = [], structurePatterns = [];
  for (const [start, end] of priceRanges(bars)) {
    if (end - start < 8) continue;
    const patterns = morphologyInRange(bars, start, end, cooldown);
    candlePatterns.push(...patterns.candlePatterns);
    structurePatterns.push(...patterns.structurePatterns);
  }
  return { candlePatterns: candlePatterns.slice(-24), structurePatterns: structurePatterns.slice(-4) };
}

function morphologyInRange(bars, start, end, cooldown) {
  const candlePatterns = [];
  let lastBullIdx = -cooldown - 1;
  let lastBearIdx = -cooldown - 1;

  for (let i = start + 5; i < end; i += 1) {
    const cur = bars[i];
    const prev = bars[i - 1];
    const prev2 = bars[i - 2];
    if (!cur?.validOHLC || !prev?.validOHLC) continue;
    const o = finite(cur.open);
    const c = finite(cur.close);
    const h = finite(cur.high);
    const l = finite(cur.low);
    const po = finite(prev.open);
    const pc = finite(prev.close);
    const base5 = finite(bars[i - 5]?.close);
    if (o === null || c === null || h === null || l === null || po === null || pc === null || base5 === null || base5 <= 0) continue;

    const range = h - l;
    if (range <= 0) continue;
    const body = Math.abs(c - o);
    const bodyPct = (body / o) * 100;
    const prevBody = Math.abs(pc - po);
    const upperShadow = h - Math.max(o, c);
    const lowerShadow = Math.min(o, c) - l;
    const trend5Pct = ((pc - base5) / base5) * 100;
    const curVol = finite(cur.volume) ?? 0;
    const prevVol = finite(prev.volume) ?? 0;

    let hit = null;

    // 1. Morning Star (启明星) / Evening Star (黄昏星)
    if (prev2?.validOHLC) {
      const p2o = finite(prev2.open);
      const p2c = finite(prev2.close);
      if (p2o !== null && p2c !== null && p2o > 0) {
        const p2BodyPct = (Math.abs(p2c - p2o) / p2o) * 100;
        const p1BodyPct = (prevBody / po) * 100;
        const p2Mid = (p2o + p2c) / 2;
        if (
          trend5Pct <= -2.0 &&
          p2c < p2o &&
          p2BodyPct >= 1.5 &&
          p1BodyPct <= 0.9 &&
          c > o &&
          c > p2Mid &&
          bodyPct >= 1.2 &&
          i - lastBullIdx >= cooldown
        ) {
          hit = { kind: 'morning_star', label: '启明', fullName: '启明星（看涨反转）', dir: 'bull' };
        } else if (
          trend5Pct >= 2.0 &&
          p2c > p2o &&
          p2BodyPct >= 1.5 &&
          p1BodyPct <= 0.9 &&
          c < o &&
          c < p2Mid &&
          bodyPct >= 1.2 &&
          i - lastBearIdx >= cooldown
        ) {
          hit = { kind: 'evening_star', label: '黄昏', fullName: '黄昏星（看跌反转）', dir: 'bear' };
        }
      }
    }

    // 2. Bullish / Bearish Engulfing (看涨/看跌吞没)
    if (!hit && bodyPct >= 1.8 && prevBody > 0) {
      if (
        trend5Pct <= -1.5 &&
        pc < po &&
        c > o &&
        o <= pc &&
        c >= po &&
        body > prevBody * 1.15 &&
        (prevVol <= 0 || curVol >= prevVol * 0.9) &&
        i - lastBullIdx >= cooldown
      ) {
        hit = { kind: 'bull_engulf', label: '吞没', fullName: '看涨吞没', dir: 'bull' };
      } else if (
        trend5Pct >= 1.5 &&
        pc > po &&
        c < o &&
        o >= pc &&
        c <= po &&
        body > prevBody * 1.15 &&
        i - lastBearIdx >= cooldown
      ) {
        hit = { kind: 'bear_engulf', label: '吞没', fullName: '看跌吞没', dir: 'bear' };
      }
    }

    // 3. Hammer (低位锤子线) / Shooting Star (高位流星线)
    if (!hit && body > 0 && range / o >= 0.02) {
      if (
        trend5Pct <= -3.0 &&
        lowerShadow >= body * 2.2 &&
        lowerShadow / range >= 0.6 &&
        upperShadow <= body * 0.55 &&
        i - lastBullIdx >= cooldown
      ) {
        hit = { kind: 'hammer', label: '锤子', fullName: '低位锤子线', dir: 'bull' };
      } else if (
        trend5Pct >= 3.0 &&
        upperShadow >= body * 2.2 &&
        upperShadow / range >= 0.6 &&
        lowerShadow <= body * 0.55 &&
        i - lastBearIdx >= cooldown
      ) {
        hit = { kind: 'shooting_star', label: '流星', fullName: '高位流星线', dir: 'bear' };
      }
    }

    if (hit) {
      if (hit.dir === 'bull') lastBullIdx = i;
      else lastBearIdx = i;
      candlePatterns.push({
        barIndex: i,
        date: String(cur.date || '').slice(0, 10),
        ...hit,
        y: hit.dir === 'bull' ? l : h,
      });
    }
  }

  // Swing structural patterns from strict Chanlun pivots
  const pivots = strokesInRange(bars, start, end);
  const structurePatterns = [];
  const usedUntilIdx = { value: -1 };

  // Prefer 5-pivot Head & Shoulders first, then 3-pivot Double Bottom / Double Top
  for (let p = 0; p < pivots.length; p += 1) {
    if (pivots[p].barIndex <= usedUntilIdx.value) continue;
    // Head & Shoulders Bottom (bottom-top-bottom-top-bottom) / Top (top-bottom-top-bottom-top)
    if (p + 4 < pivots.length) {
      const [p0, p1, p2, p3, p4] = pivots.slice(p, p + 5);
      if (p0.type === 'bottom' && p1.type === 'top' && p2.type === 'bottom' && p3.type === 'top' && p4.type === 'bottom') {
        const shoulderDiff = Math.abs(p4.price - p0.price) / Math.max(0.01, p0.price);
        const headDepth = (Math.min(p0.price, p4.price) - p2.price) / Math.max(0.01, p2.price);
        const neckAvg = (p1.price + p3.price) / 2;
        if (shoulderDiff <= 0.05 && headDepth >= 0.03 && neckAvg > Math.max(p0.price, p4.price) * 1.03) {
          structurePatterns.push({
            kind: 'hs_bottom',
            label: '头肩底',
            dir: 'bull',
            startIdx: p0.barIndex,
            endIdx: p4.barIndex,
            neckStartIdx: p1.barIndex,
            neckEndIdx: p4.barIndex,
            neckStartPrice: Number(p1.price.toFixed(2)),
            neckEndPrice: Number(p3.price.toFixed(2)),
            anchorIdx: p4.barIndex,
            anchorPrice: Number(p4.price.toFixed(2)),
          });
          usedUntilIdx.value = p4.barIndex;
          continue;
        }
      } else if (p0.type === 'top' && p1.type === 'bottom' && p2.type === 'top' && p3.type === 'bottom' && p4.type === 'top') {
        const shoulderDiff = Math.abs(p4.price - p0.price) / Math.max(0.01, p0.price);
        const headHeight = (p2.price - Math.max(p0.price, p4.price)) / Math.max(0.01, p0.price);
        const neckAvg = (p1.price + p3.price) / 2;
        if (shoulderDiff <= 0.05 && headHeight >= 0.03 && neckAvg < Math.min(p0.price, p4.price) * 0.97) {
          structurePatterns.push({
            kind: 'hs_top',
            label: '头肩顶',
            dir: 'bear',
            startIdx: p0.barIndex,
            endIdx: p4.barIndex,
            neckStartIdx: p1.barIndex,
            neckEndIdx: p4.barIndex,
            neckStartPrice: Number(p1.price.toFixed(2)),
            neckEndPrice: Number(p3.price.toFixed(2)),
            anchorIdx: p4.barIndex,
            anchorPrice: Number(p4.price.toFixed(2)),
          });
          usedUntilIdx.value = p4.barIndex;
          continue;
        }
      }
    }

    // Double Bottom (W底) / Double Top (M头)
    if (p + 2 < pivots.length) {
      const [p0, p1, p2] = pivots.slice(p, p + 3);
      if (p0.type === 'bottom' && p1.type === 'top' && p2.type === 'bottom') {
        const diff = Math.abs(p2.price - p0.price) / Math.max(0.01, p0.price);
        const rise = (p1.price - Math.min(p0.price, p2.price)) / Math.max(0.01, Math.min(p0.price, p2.price));
        if (diff <= 0.035 && rise >= 0.05) {
          structurePatterns.push({
            kind: 'double_bottom',
            label: 'W底',
            dir: 'bull',
            startIdx: p0.barIndex,
            endIdx: p2.barIndex,
            neckStartIdx: p0.barIndex,
            neckEndIdx: p2.barIndex,
            neckStartPrice: Number(p1.price.toFixed(2)),
            neckEndPrice: Number(p1.price.toFixed(2)),
            anchorIdx: p2.barIndex,
            anchorPrice: Number(p2.price.toFixed(2)),
          });
          usedUntilIdx.value = p2.barIndex;
        }
      } else if (p0.type === 'top' && p1.type === 'bottom' && p2.type === 'top') {
        const diff = Math.abs(p2.price - p0.price) / Math.max(0.01, p0.price);
        const drop = (Math.max(p0.price, p2.price) - p1.price) / Math.max(0.01, p1.price);
        if (diff <= 0.035 && drop >= 0.05) {
          structurePatterns.push({
            kind: 'double_top',
            label: 'M头',
            dir: 'bear',
            startIdx: p0.barIndex,
            endIdx: p2.barIndex,
            neckStartIdx: p0.barIndex,
            neckEndIdx: p2.barIndex,
            neckStartPrice: Number(p1.price.toFixed(2)),
            neckEndPrice: Number(p1.price.toFixed(2)),
            anchorIdx: p2.barIndex,
            anchorPrice: Number(p2.price.toFixed(2)),
          });
          usedUntilIdx.value = p2.barIndex;
        }
      }
    }
  }

  return {
    candlePatterns: candlePatterns.length > 24 ? candlePatterns.slice(-24) : candlePatterns,
    structurePatterns: structurePatterns.length > 4 ? structurePatterns.slice(-4) : structurePatterns,
  };
}

export function computeChanlunStrokes(bars = []) {
  if (!Array.isArray(bars) || bars.length < 7) return [];
  // A flat pivot list can only represent one connected stroke sequence.
  let latest;
  for (const range of priceRanges(bars)) latest = range;
  return latest && latest[1] === bars.length ? strokesInRange(bars, ...latest) : [];
}

function strokesInRange(bars, start, end) {
  if (end - start < 7) return [];
  // Step 1: K-line containment merging
  const merged = [];
  for (let i = start; i < end; i += 1) {
    const b = bars[i];
    if (!b?.validOHLC) continue;
    const h = finite(b.high);
    const l = finite(b.low);
    if (h === null || l === null) continue;
    if (!merged.length) {
      merged.push({ high: h, low: l, highIdx: i, lowIdx: i });
      continue;
    }
    const last = merged[merged.length - 1];
    const contained = (h <= last.high && l >= last.low) || (h >= last.high && l <= last.low);
    if (contained) {
      const prev = merged.length >= 2 ? merged[merged.length - 2] : null;
      const trendUp = prev ? last.high >= prev.high : h >= last.high;
      if (trendUp) {
        if (h >= last.high) { last.high = h; last.highIdx = i; }
        if (l > last.low) { last.low = l; last.lowIdx = i; }
      } else {
        if (h < last.high) { last.high = h; last.highIdx = i; }
        if (l <= last.low) { last.low = l; last.lowIdx = i; }
      }
    } else {
      merged.push({ high: h, low: l, highIdx: i, lowIdx: i });
    }
  }
  if (merged.length < 5) return [];
  // Step 2: Top & bottom fractals
  const fractals = [];
  for (let k = 1; k < merged.length - 1; k += 1) {
    const a = merged[k - 1], m = merged[k], c = merged[k + 1];
    if (m.high > a.high && m.high > c.high && m.low > a.low && m.low > c.low) {
      fractals.push({ type: 'top', mergedIdx: k, barIndex: m.highIdx, price: m.high });
    } else if (m.low < a.low && m.low < c.low && m.high < a.high && m.high < c.high) {
      fractals.push({ type: 'bottom', mergedIdx: k, barIndex: m.lowIdx, price: m.low });
    }
  }
  if (fractals.length < 2) return [];
  // Step 3: Strict alternating strokes (>= 4 merged bars between opposite pivots)
  const pivots = [];
  for (const fx of fractals) {
    if (!pivots.length) {
      pivots.push(fx);
      continue;
    }
    const last = pivots[pivots.length - 1];
    if (fx.type === last.type) {
      if ((fx.type === 'top' && fx.price >= last.price) || (fx.type === 'bottom' && fx.price <= last.price)) {
        pivots[pivots.length - 1] = fx;
      }
      continue;
    }
    if (fx.mergedIdx - last.mergedIdx < 4) continue;
    if (last.type === 'top' && fx.price >= last.price) continue;
    if (last.type === 'bottom' && fx.price <= last.price) continue;
    pivots.push(fx);
  }
  return pivots.length >= 2 ? pivots : [];
}

function findEventsForBar(bar, metadata = {}) {
  if (!bar || !metadata.showEventMarkers || metadata.minute_k) return [];
  const markers = Array.isArray(metadata.eventMarkers) ? metadata.eventMarkers : [];
  if (!markers.length) return [];
  const start = String(bar.source_start_date || bar.date || '').slice(0, 10);
  const end = String(bar.source_end_date || bar.date || '').slice(0, 10);
  if (!start || !end) return [];
  return markers.filter((m) => {
    const d = String(m?.date || '').slice(0, 10);
    return d && d >= start && d <= end;
  });
}
function classifyEventMarker(marker = {}) {
  const title = String(marker?.title || '').trim();
  if (/分红|派息|权益分派|利润分配/.test(title)) {
    return { category: 'dividend', badge: '红', priority: 3 };
  }
  if (/回购/.test(title)) {
    return { category: 'buyback', badge: '回', priority: 2 };
  }
  if (marker?.kind === 'earnings' || /业绩|年报|中报|季报|半年报|快报/.test(title)) {
    return { category: 'earnings', badge: '财', priority: 4 };
  }
  return { category: 'announcement', badge: '公', priority: 1 };
}

function buildEventMarkerPoints(bars, metadata = {}, palette = CHART_THEMES.dark, domain = null, precomputed = {}) {
  if (!Array.isArray(bars) || !bars.length) return { markPoint: undefined, eventStems: [] };
  const isLight = palette?.mode === 'light';
  const upColor = palette.up || UP;
  const downColor = palette.down || DOWN;
  const data = [];
  const eventStems = [];

  if (metadata.showEventMarkers && !metadata.minute_k && Array.isArray(metadata.eventMarkers) && metadata.eventMarkers.length) {
    const byBar = new Map();
    for (const marker of metadata.eventMarkers) {
      const d = String(marker?.date || '').slice(0, 10);
      if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) continue;
      let barIdx = -1;
      for (let i = 0; i < bars.length; i += 1) {
        const b = bars[i];
        const bStart = String(b?.source_start_date || b?.date || '').slice(0, 10);
        const bEnd = String(b?.source_end_date || b?.date || '').slice(0, 10);
        if (d >= bStart && d <= bEnd) {
          barIdx = i;
          break;
        }
        if (bStart > d) {
          barIdx = i;
          break;
        }
      }
      if (barIdx < 0) continue;
      const bar = bars[barIdx];
      const lowY = finite(bar?.low) ?? finite(bar?.close);
      if (lowY === null) continue;
      const cls = classifyEventMarker(marker);
      let bucket = byBar.get(barIdx);
      if (!bucket) {
        bucket = {
          barIndex: barIdx,
          lowY,
          date: String(bar.date || d).slice(0, 10),
          category: cls.category,
          badge: cls.badge,
          priority: cls.priority,
          titles: [],
          url: '',
        };
        byBar.set(barIdx, bucket);
      } else if (cls.priority > bucket.priority) {
        bucket.category = cls.category;
        bucket.badge = cls.badge;
        bucket.priority = cls.priority;
      }
      const title = String(marker.title || '').trim();
      if (title && !bucket.titles.includes(title)) bucket.titles.push(title);
      if (!bucket.url && typeof marker.url === 'string' && /^https?:\/\//i.test(marker.url)) {
        bucket.url = marker.url;
      }
    }

    // Merge dense adjacent event bars (within 2 bars) into a single clean cluster pin
    const sortedBuckets = [...byBar.values()].sort((a, b) => a.barIndex - b.barIndex);
    const clustered = [];
    for (const bucket of sortedBuckets) {
      const prev = clustered[clustered.length - 1];
      if (prev && bucket.barIndex - prev.barIndex <= 2) {
        if (bucket.priority > prev.priority) {
          prev.category = bucket.category;
          prev.badge = bucket.badge;
          prev.priority = bucket.priority;
        }
        for (const t of bucket.titles) {
          if (!prev.titles.includes(t)) prev.titles.push(t);
        }
        if (!prev.url && bucket.url) prev.url = bucket.url;
      } else {
        clustered.push({ ...bucket, titles: [...bucket.titles] });
      }
    }

    const catColors = {
      earnings: isLight ? '#d97706' : '#f59e0b',
      dividend: isLight ? '#db2777' : '#ec4899',
      buyback: isLight ? '#0d9488' : '#14b8a6',
      announcement: isLight ? '#7c3aed' : '#8b5cf6',
    };
    const railY =
      Array.isArray(domain) && Number.isFinite(domain[0]) && Number.isFinite(domain[1]) && domain[1] > domain[0]
        ? Number((domain[0] + (domain[1] - domain[0]) * 0.032).toFixed(4))
        : null;

    for (const pt of clustered) {
      const y = railY !== null ? railY : pt.lowY;
      const color = catColors[pt.category] || catColors.announcement;
      const labelText = pt.titles.length > 1 ? `${pt.badge}${pt.titles.length}` : pt.badge;
      if (railY !== null && pt.lowY > railY) {
        eventStems.push([
          { coord: [pt.barIndex, railY], lineStyle: { color, opacity: 0.28, width: 1, type: 'dotted' } },
          { coord: [pt.barIndex, pt.lowY] },
        ]);
      }
      data.push({
        name: pt.titles[0] || '公司公告',
        coord: [pt.barIndex, y],
        value: pt.badge,
        symbol: pt.titles.length > 1 ? 'roundRect' : 'circle',
        symbolSize: pt.titles.length > 1 ? [22, 15] : 15,
        symbolOffset: [0, 0],
        eventDate: pt.date,
        eventCategory: pt.category,
        eventCount: pt.titles.length,
        eventTitles: pt.titles,
        eventUrl: pt.url || '',
        itemStyle: {
          color,
          borderColor: palette.surface,
          borderWidth: 1.25,
        },
        label: { show: true, formatter: labelText, color: '#ffffff', fontSize: 9, fontWeight: 700 },
      });
    }
  }

  if (metadata.showPlatformBreakout && !metadata.minute_k) {
    const breakouts = Array.isArray(precomputed.breakouts) ? precomputed.breakouts : computePlatformBreakouts(bars);
    for (const pt of breakouts) {
      const isUp = pt.kind === 'break_up';
      const tag = `${isUp ? '突' : '破'} ${pt.level.toFixed(2)}${pt.volConfirmed ? '·量' : ''}`;
      data.push({
        name: `${isUp ? '平台向上突破' : '平台向下跌破'} ${pt.level}（箱体振幅 ${pt.amplitudePct}%${pt.volRatio ? ` · 量比 ${pt.volRatio}x` : ''}）`,
        coord: [pt.barIndex, pt.y],
        value: isUp ? '突' : '破',
        symbol: 'triangle',
        symbolRotate: isUp ? 0 : 180,
        symbolSize: 10,
        symbolOffset: [0, isUp ? -9 : 9],
        overlayKind: 'platform_breakout',
        breakLevel: pt.level,
        amplitudePct: pt.amplitudePct,
        volRatio: pt.volRatio,
        volConfirmed: pt.volConfirmed,
        itemStyle: {
          color: isUp ? upColor : downColor,
          borderColor: palette.surface,
          borderWidth: 1,
        },
        label: {
          show: true,
          position: isUp ? 'top' : 'bottom',
          distance: 3,
          formatter: tag,
          color: isUp ? upColor : downColor,
          fontSize: 9,
          fontWeight: 600,
        },
      });
    }
  }

  if (metadata.showVolumeAnomaly) {
    const anomalies = Array.isArray(precomputed.anomalies) ? precomputed.anomalies : computeVolumeAnomalies(bars);
    const extremeColor = isLight ? '#d97706' : '#facc15';
    for (const pt of anomalies) {
      const isUp = pt.kind === 'vol_up';
      data.push({
        name: `${pt.isExtreme ? '巨量异动' : '放量异动'} ${pt.ratio}x`,
        coord: [pt.barIndex, pt.y],
        value: `${pt.ratio}x`,
        symbol: 'circle',
        symbolSize: pt.isExtreme ? 7 : 5,
        symbolOffset: [0, 8],
        overlayKind: 'volume_anomaly',
        volumeRatio: pt.ratio,
        isExtreme: pt.isExtreme,
        itemStyle: {
          color: isUp ? upColor : downColor,
          borderColor: pt.isExtreme ? extremeColor : palette.surface,
          borderWidth: pt.isExtreme ? 1.5 : 1,
        },
        label: { show: false },
      });
    }
  }

  if (metadata.showMorphology && !metadata.minute_k) {
    const morph = precomputed.morphology || computeChartMorphology(bars);
    const bullBg = isLight ? 'rgba(220, 38, 38, 0.14)' : 'rgba(255, 77, 79, 0.18)';
    const bearBg = isLight ? 'rgba(5, 150, 105, 0.14)' : 'rgba(0, 200, 150, 0.18)';
    for (const pt of morph.candlePatterns || []) {
      const isBull = pt.dir === 'bull';
      const tone = isBull ? upColor : downColor;
      data.push({
        name: pt.fullName,
        coord: [pt.barIndex, pt.y],
        value: pt.label,
        symbol: 'roundRect',
        symbolSize: [28, 15],
        symbolOffset: [0, isBull ? 13 : -13],
        overlayKind: 'morphology',
        patternKind: pt.kind,
        itemStyle: {
          color: isBull ? bullBg : bearBg,
          borderColor: tone,
          borderWidth: 1,
        },
        label: {
          show: true,
          formatter: pt.label,
          color: tone,
          fontSize: 9,
          fontWeight: 600,
        },
      });
    }
    for (const st of morph.structurePatterns || []) {
      const isBull = st.dir === 'bull';
      const tone = isBull ? upColor : downColor;
      data.push({
        name: `${st.label}（颈线 ${st.neckEndPrice}）`,
        coord: [st.anchorIdx, st.anchorPrice],
        value: st.label,
        symbol: 'roundRect',
        symbolSize: [st.label.length >= 3 ? 38 : 30, 16],
        symbolOffset: [0, isBull ? 16 : -16],
        overlayKind: 'morphology_structure',
        patternKind: st.kind,
        itemStyle: {
          color: tone,
          borderColor: palette.surface,
          borderWidth: 1,
        },
        label: {
          show: true,
          formatter: st.label,
          color: '#ffffff',
          fontSize: 9,
          fontWeight: 700,
        },
      });
    }
  }

  return {
    markPoint: data.length
      ? {
          symbol: 'circle',
          symbolSize: 15,
          silent: false,
          animation: false,
          data,
        }
      : undefined,
    eventStems,
  };
}
function barMovement(bar, previous) {
  const base = finite(bar.sessionReferenceClose) ?? finite(comparablePreviousClose(bar, previous));
  const close = finite(bar.close);
  const change = finite(bar.sessionChangePct) ?? (base && close !== null ? (close / base - 1) * 100 : finite(bar.daily_change_pct));
  const changeAmount = finite(bar.sessionChange) ?? (base !== null && close !== null ? close - base : null);
  return { base, change, changeAmount };
}
function movementLabel(period) {
  return period === 'week' ? '周涨跌' : period === 'month' ? '月涨跌' : '日涨跌';
}
function readout(bar, previous, metadata = {}, period = metadata.activePeriod) {
  if (!bar) {
    if (metadata.chartLoading) {
      return '<span class="asset-history-skel" role="status" aria-label="正在加载行情历史"><span class="rwb-skel-bar asset-skel-chip-sm"></span><span class="rwb-skel-bar asset-skel-chip-md"></span><span class="rwb-skel-bar asset-skel-chip-md"></span><span class="rwb-skel-bar asset-skel-chip-sm"></span></span>';
    }
    return '<span>没有可绘制的有效日期历史记录。不会生成模拟行情。</span>';
  }
  const { base, change, changeAmount } = barMovement(bar, previous);
  if (metadata.chartMode === 'line') {
    const decimals = finite(bar.close) !== null && Math.abs(bar.close) < 20 ? 4 : 2;
    const movement = change === null ? '—' : `${change > 0 ? '+' : ''}${fmt(change)}%${changeAmount !== null ? `（${changeAmount > 0 ? '+' : ''}${fmt(changeAmount, decimals)}）` : ''}`;
    const isFund = metadata.assetType === 'fund' || metadata.assetType === 'etf';
    const items = [
      [isFund ? '单位净值' : '收盘', fmt(bar.close, decimals), assetPriceClass(bar.close, base)],
      [movementLabel(period), movement, assetChangeClass(change)],
      ...(finite(bar.cumulative_nav) !== null ? [['累计净值', fmt(bar.cumulative_nav, decimals), '']] : []),
      ...(bar.distribution_text ? [['分红', String(bar.distribution_text), '']] : []),
    ];
    return `<span class="asset-history-date"><strong>${e(bar.date)}</strong></span>${items.map(([label, value, tone]) => `<span>${e(label)} <strong${tone ? ` class="${tone}"` : ''}>${e(value)}</strong></span>`).join('')}`;
  }
  const price = value => formatAssetPrice(value, metadata.assetIdentity ?? metadata.asset, fmt);
  const movement = change === null ? '—' : `${change > 0 ? '+' : ''}${fmt(change)}%（${changeAmount > 0 ? '+' : ''}${price(changeAmount)}）`;
  const amplitude = base && bar.validOHLC ? (bar.high - bar.low) / base * 100 : null;
  const volumeUnit = fieldUnit(metadata, 'volume') || '源单位'; const amountUnit = fieldUnit(metadata, 'amount') || fieldUnit(metadata, 'turnover') || '源单位';
  const volumeNote = typeof metadata.assetIdentity === 'string' && /^stock:\d{6}\.(?:SH|SZ|BJ)$/i.test(metadata.assetIdentity) && /股$/.test(volumeUnit) ? '成交量（手；1手=100股，仅展示换算）' : `成交量（${volumeUnit}；不推测未知单位）`;
  const values = [['收', price(bar.close), assetPriceClass(bar.close, base)], ['幅', movement, assetChangeClass(change)], ['开', price(bar.open), assetPriceClass(bar.open, base)], ['高', price(bar.high), assetPriceClass(bar.high, base)], ['低', price(bar.low), assetPriceClass(bar.low, base)], ['均', price(bar.vwap), assetPriceClass(bar.vwap, base)], ['量', formatAssetVolume(bar.volume, volumeUnit === '源单位' ? '' : volumeUnit, metadata.assetIdentity, { compact: true }), '', volumeNote], ['换', bar.turnover_rate_pct === null ? '—' : `${fmt(bar.turnover_rate_pct)}%`], ['振', amplitude === null ? '—' : `${fmt(amplitude)}%`], ['额', formatAssetMagnitude(bar.amount, amountUnit === '源单位' ? '' : amountUnit, '', { compact: true }), '', `成交额（${amountUnit}）`]];
  const barEvents = findEventsForBar(bar, metadata);
  const eventPill = barEvents.length
    ? `<span class="asset-event-pill" title="${e(barEvents.map((ev) => `${ev.date} ${ev.title}`).join('\n'))}">${barEvents.some((ev) => ev.kind === 'earnings') ? '财报' : '公告'}: ${e(String(barEvents[0].title || '').slice(0, 22))}${barEvents[0].title?.length > 22 ? '…' : ''}${barEvents.length > 1 ? ` +${barEvents.length - 1}` : ''}</span>`
    : '';
  return `<span class="asset-history-date"><strong>${e(metadata.minute_k ? bar.date.replace('T',' ').slice(0,16) : bar.date)}</strong></span>${values.map(([label, value, tone, title]) => `<span${title ? ` title="${e(title)}"` : ''}>${e(label)} <strong${tone ? ` class="${tone}"` : ''}>${e(value)}</strong></span>`).join('')}${eventPill}${bar.validOHLC && !bar.gap ? '' : '<span class="asset-chart-warning">OHLC 缺失、间断或不一致，未绘制该蜡烛</span>'}`;
}
function overlayReadout(bar, state, palette = CHART_THEMES.dark) {
  if (!bar) return '';
  const resolved = chartTheme(palette);
  const bollPalette = resolved.bollColors || CHART_THEMES.dark.bollColors;
  const maPalette = resolved.maColors || COLORS;
  const keys = state.overlay === 'boll'
    ? BOLL.map(([key, label], index) => [key, label, bollPalette[index] || CHART_THEMES.dark.bollColors[index]])
    : state.overlay === 'none'
      ? []
      : maEnabled(state).map(n => [`ma${n}`, `MA${n}`, maPalette[MA_PERIODS.indexOf(n)] || COLORS[MA_PERIODS.indexOf(n)]]);
  return keys.map(([key, label, color]) => `<span style="--asset-series-color:${color}">${label}: ${e(fmt(bar[key]))}</span>`).join('');
}
function panelValues(id, bar = {}, metadata = {}, state = {}) {
  const settings = state.indicatorSettings || normalizeIndicatorSettings();
  return indicatorSeries(id).map(item => {
    const label = id === 'volume' && item.name === 'MA1' ? `MA${settings.volume.short}` : id === 'volume' && item.name === 'MA2' ? `MA${settings.volume.long}` : item.name;
    const value = bar[item.key] ?? (id === 'volume' && item.name === 'VOL' ? bar.volume : null);
    return { ...item, label, formatted: ['volume','obv'].includes(id) ? formatAssetVolume(value, fieldUnit(metadata,'volume') || '', metadata.assetIdentity, { compact: true }) : fmt(value, ['macd','emv'].includes(id) ? 4 : 2) };
  });
}
function panelText(id, bar = {}, metadata = {}, state = {}) {
  return `${indicatorTitle(id,state.indicatorSettings)} ${panelValues(id,bar,metadata,state).map(item=>`${item.label}:${item.formatted}`).join(' ')}`;
}
function panelReadout(id, bar, metadata, state, palette) {
  return panelValues(id,bar,metadata,state).map((item,index)=>`<span style="color:${palette.seriesColors?.[index] || item.color}">${e(item.label)}:${e(item.formatted)}</span>`).join(' ');
}
function panelLabels(bar = {}, theme = CHART_THEMES.dark, state = {}, metadata = {}) {
  const layout = chartLayout(state);
  const labelOffset = layout.panelStep && layout.panelStep < 84 ? 6 : 9;
  return layout.panels.map((id, index) => ({ id: `kline-panel-label-${id}`, type: 'text', left: 10, top: layout.top + layout.mainHeight + labelOffset + index * layout.panelStep, silent: true, style: { opacity: state.domPanelHeaders ? 0 : 1, fill: theme.text, font: '10px SF Mono, Consolas, monospace', textAlign: 'left', textVerticalAlign: 'top', text: panelText(id, bar, metadata, state) } }));
}
function panelHeaders(state) {
  const layout = chartLayout(state);
  const compact = layout.panelStep > 0 && layout.panelStep < 84;
  return layout.panels.map((id, index) => `<div class="asset-panel-header${state.activePanel===id?' is-active':''}${compact?' is-compact':''}" style="top:${layout.top + layout.mainHeight + (compact ? 1 : 3) + index * layout.panelStep}px" data-asset-panel="${id}"><button type="button" class="asset-panel-name kline-btn" data-asset-chart-action="indicator-replace-${id}" aria-label="替换 ${PANEL_NAMES[id]} 副图">${e(indicatorTitle(id,state.indicatorSettings))}</button><span class="asset-panel-readout" tabindex="0" data-asset-panel-readout="${id}"></span><span class="asset-panel-tools"><button type="button" class="kline-btn" data-asset-chart-action="panel-remove-${id}" aria-label="移除 ${PANEL_NAMES[id]}" title="关闭此副图">×</button></span></div>`).join('');
}
function historyStatus(state, metadata) {
  if (metadata.historyNotice) return metadata.historyNotice;
  const job = jobFor(metadata); const status = String(job.status || job.state || ''); const pending = busyHistory(metadata) || state.historyRequestPending;
  const chunks = finite(job.progress?.chunks_total); const completed = finite(job.progress?.chunks_completed);
  const progress = finite(job.progress?.percent ?? job.progress_pct ?? (typeof job.progress === 'number' ? job.progress : chunks > 0 && completed !== null ? completed / chunks * 100 : null));
  const count = finite(job.loaded_rows ?? job.progress?.loaded_rows ?? job.progress?.rows); const failed = ['failed', 'error', 'interrupted'].includes(status);
  if (pending && job.progress?.phase === 'chip_inputs') return `筹码输入 ${job.progress.chip_batches_completed || 0}/${job.progress.chip_batches_total || 0}批 · 行情仍可查看`;
  if (pending) return `${state.requestedAdjustment ? `正在生成${adjustmentLabel(state.requestedAdjustment)}，当前仍显示${adjustmentLabel(state.adjustment)}原版本 · ` : ''}加载历史${progress === null ? '…' : ` ${fmt(clamp(progress, 0, 100), 0)}%`}${count === null ? '' : ` · ${fmt(count, 0)}条`}`;
  if (failed) return `${retryableHistory(metadata) ? '历史加载失败，可重试' : '历史口径已变化，请重新加载全历史'}${job.failure_code ? ` · ${job.failure_code}` : ''}`;
  if (status === 'cancelled') return '历史加载已取消，已取得数据保留，可重试';
  if ((state.historySource || metadata.historySource) === 'unknown') return '历史来源未知 · 请核验快照';
  return completeHistory(metadata) ? '全部历史已加载' : (state.historySource || metadata.historySource || 'tinysoft') !== 'tinysoft' ? '近期不复权 · 更早/全历史请先选择固定天软' : metadata.canLoadHistory ? '可向前加载更多历史' : '旧快照 · 全历史尚未接入';
}
const KLINE_ANNOTATE_OPTIONS = Object.freeze([
  { id: 'volume_anomaly', metaKey: 'showVolumeAnomaly', label: '量能异动', hint: '20日均量≥2x · 副图标倍数' },
  { id: 'platform_breakout', metaKey: 'showPlatformBreakout', label: '平台突破', hint: '20日横盘振幅≤18%箱体' },
  { id: 'chanlun_stroke', metaKey: 'showChanlunStroke', label: '缠论笔', hint: '严格笔 · 端点价 · 中枢' },
  { id: 'morphology', metaKey: 'showMorphology', label: '形态学', hint: '吞没/启明/锤子 · W底/M头/头肩' },
  { id: 'event_markers', metaKey: 'showEventMarkers', label: '事件节点', hint: '财/红/回/公 · 底部事件轨' },
]);

function renderAnnotateDropdown(metadata = {}, isTimeshare = false, isLineMode = false) {
  const hideMenu = isTimeshare || isLineMode;
  const activeCount = KLINE_ANNOTATE_OPTIONS.reduce((n, item) => n + (metadata[item.metaKey] ? 1 : 0), 0);
  const triggerLabel = activeCount > 0 ? `标注 (${activeCount})` : '标注';
  const itemsHtml = KLINE_ANNOTATE_OPTIONS.map((item) => {
    const checked = Boolean(metadata[item.metaKey]);
    const unsupportedInMin = Boolean(
      metadata.minute_k && (item.id === 'platform_breakout' || item.id === 'event_markers' || item.id === 'morphology'),
    );
    return `<label class="kline-annotate-item${checked ? ' is-checked' : ''}${unsupportedInMin ? ' is-disabled' : ''}"><input type="checkbox" data-asset-annotate-item="${item.id}"${checked ? ' checked' : ''}${unsupportedInMin ? ' disabled' : ''}><span class="kline-annotate-item-body"><span class="kline-annotate-item-lbl">${item.label}</span><span class="kline-annotate-item-hint">${unsupportedInMin ? '日/周/月K可用' : item.hint}</span></span></label>`;
  }).join('');
  return `<div class="kline-annotate-menu" data-asset-chart-annotate${hideMenu ? ' hidden' : ''}><button type="button" class="kline-annotate-trigger${activeCount > 0 ? ' is-active' : ''}" data-asset-annotate-toggle="1" aria-haspopup="true" aria-expanded="false" aria-label="K线标注多选">${triggerLabel}</button><div class="kline-annotate-panel" data-asset-annotate-panel role="group" aria-label="K线标注多选" aria-hidden="true">${itemsHtml}<div class="kline-annotate-foot"><button type="button" class="kline-annotate-foot-btn" data-asset-annotate-bulk="all">全选</button><button type="button" class="kline-annotate-foot-btn" data-asset-annotate-bulk="clear">清空</button></div></div></div>`;
}

function renderBenchmarkPicker(metadata = {}, hideBench = false) {
  const activeSym = String(metadata.benchmark?.symbol || '');
  const activeName = String(metadata.benchmark?.name || activeSym || '');
  const loading = Boolean(metadata.benchmark?.loading);
  const hasBars = Boolean(metadata.benchmark?.bars?.length);
  const benchErr = String(metadata.benchmark?.error || '');
  const noDataSuffix = activeSym && !loading && !hasBars && benchErr ? ' (无数据)' : '';
  const triggerText = activeSym
    ? `对比: ${activeName.slice(0, 6)}${loading ? '…' : noDataSuffix}`
    : '对比';
  const presetsHtml = BENCHMARK_PRESETS.map(
    ([sym, lbl]) =>
      `<button type="button" class="kline-compare-chip${activeSym === sym ? ' is-active' : ''}" data-asset-benchmark-pick="${e(sym)}" data-asset-benchmark-name="${e(lbl)}">${e(lbl)}</button>`,
  ).join('');
  const wlItems = (Array.isArray(metadata.benchmarkWatchlist) ? metadata.benchmarkWatchlist : []).slice(0, 6);
  const wlHtml = wlItems.length
    ? `<div class="kline-compare-section" data-asset-benchmark-wl><div class="kline-compare-sec-lbl">自选快捷对比</div><div class="kline-compare-list">${wlItems
        .map(
          (item) =>
            `<button type="button" class="kline-compare-row${activeSym === item.symbol ? ' is-active' : ''}" data-asset-benchmark-pick="${e(item.symbol)}" data-asset-benchmark-name="${e(item.name || item.symbol)}"><span class="kline-compare-row-name">${e(item.name || item.symbol)}</span><span class="kline-compare-row-code">${e(item.symbol)}</span></button>`,
        )
        .join('')}</div></div>`
    : '';
  const clearHtml = `<div class="kline-compare-foot" data-asset-benchmark-foot${activeSym ? '' : ' hidden'}><span class="kline-compare-cur" data-asset-benchmark-cur>${activeSym ? `当前：${e(activeName)}` : ''}</span><button type="button" class="kline-annotate-foot-btn" data-asset-benchmark-clear="1">清除对比</button></div>`;
  return `<div class="kline-compare-menu" data-asset-chart-benchmark${hideBench ? ' hidden' : ''}><button type="button" class="kline-compare-trigger${activeSym ? ' is-active' : ''}" data-asset-benchmark-toggle="1" aria-haspopup="true" aria-expanded="false" aria-label="叠加对比标的" title="叠加任意个股、指数、ETF 或可转债对比收益率">${e(triggerText)}</button><div class="kline-compare-panel" data-asset-benchmark-panel role="dialog" aria-label="选择叠加对比标的" aria-hidden="true"><div class="kline-compare-search-wrap"><input type="search" class="kline-compare-input" data-asset-benchmark-input placeholder="代码 / 简称 / 简拼" autocomplete="off" spellcheck="false" aria-label="搜索叠加对比标的"></div><div class="kline-compare-results" data-asset-benchmark-results hidden></div><div class="kline-compare-defaults" data-asset-benchmark-defaults><div class="kline-compare-section"><div class="kline-compare-sec-lbl">常用指数</div><div class="kline-compare-chips">${presetsHtml}</div></div>${wlHtml}</div>${clearHtml}</div></div>`;
}

const KLINE_ADJUSTMENT_OPTIONS = Object.freeze([
  ['qfq', '前复权'],
  ['hfq', '后复权'],
  ['none', '不复权'],
]);
const KLINE_MULTIDAY_OPTIONS = Object.freeze(
  Array.from({ length: 10 }, (_, idx) => {
    const d = String(idx + 1);
    return [d, `${d}日`];
  }),
);
const overlayOptionsFor = (isLineMode = false) => [
  ['ma', 'MA'],
  ['boll', 'BOLL'],
  ['none', isLineMode ? '纯走势' : '裸K'],
];
const overlayLabel = (value, isLineMode = false) => {
  const hit = overlayOptionsFor(isLineMode).find(([v]) => v === value);
  return hit ? hit[1] : 'MA';
};

function renderKlineTightDropdown({
  kind,
  value,
  label,
  options,
  active = false,
  hidden = false,
  disabled = false,
  selectClass = '',
  selectAttr = '',
  selectName = '',
  ariaLabel = '',
  extraClass = '',
  optionActionPrefix = '',
  columns = 1,
}) {
  const valStr = String(value ?? '');
  const isGrid = columns > 1;
  const selectOpts = options
    .map(([optVal, optLbl]) => `<option value="${e(optVal)}"${valStr === String(optVal) ? ' selected' : ''}>${e(optLbl)}</option>`)
    .join('');
  const menuOpts = options
    .map(([optVal, optLbl]) => {
      const selected = valStr === String(optVal);
      const actionAttr = optionActionPrefix ? ` data-asset-chart-action="${e(`${optionActionPrefix}${optVal}`)}"` : '';
      return `<button type="button" role="option" class="kline-tight-option${selected ? ' is-selected' : ''}" data-kline-dropdown-option="${e(kind)}" data-value="${e(optVal)}"${actionAttr} aria-selected="${selected ? 'true' : 'false'}">${e(optLbl)}</button>`;
    })
    .join('');
  const extraCls = extraClass ? ` ${extraClass}` : '';
  return `<div class="kline-tight-dropdown${extraCls}${isGrid ? ' is-grid' : ''}${active ? ' is-active' : ''}" data-kline-dropdown="${e(kind)}"${hidden ? ' hidden' : ''}><select class="${selectClass}${active ? ' is-active' : ''} rwb-sr-only" ${selectAttr} name="${e(selectName)}" aria-label="${e(ariaLabel)}" tabindex="-1" aria-hidden="true"${hidden ? ' hidden' : ''}${disabled ? ' disabled' : ''}>${selectOpts}</select><button type="button" class="kline-tight-trigger${active ? ' is-active' : ''}" data-kline-dropdown-trigger="${e(kind)}" aria-haspopup="listbox" aria-expanded="false" aria-label="${e(ariaLabel)}"${disabled ? ' disabled' : ''}><span class="kline-tight-value" data-kline-dropdown-value>${e(label)}</span></button><div class="kline-tight-menu${isGrid ? ' is-grid' : ''}" data-kline-dropdown-menu="${e(kind)}" role="listbox" aria-label="${e(ariaLabel)}" aria-hidden="true"><span class="kline-tight-glider" data-kline-dropdown-glider aria-hidden="true"></span>${menuOpts}</div></div>`;
}

function controls(state, length, metadata) {
  const source = sourceFrequency(metadata.frequency); const pending = busyHistory(metadata) || state.historyRequestPending;
  const isLineMode = metadata.chartMode === 'line';
  const activePeriod = metadata.activePeriod || state.period;
  const isTimeshare = metadata.chartMode === 'timeshare' || activePeriod === 'timeshare' || activePeriod === 'multiday';
  const hideAdjustment = Boolean(metadata.supportsAdjustment === false || (metadata.assetType && metadata.assetType !== 'stock') || isTimeshare);
  const button = (action, label, active = false, disabled = false, extra = '') => `<button type="button" class="kline-btn${active ? ' active' : ''}" data-asset-chart-action="${action}" aria-pressed="${active}"${disabled ? ' disabled' : ''}${extra}>${label}</button>`;
  const periodLabels = metadata.supportsIntraday
    ? STOCK_PERIOD_SPECS
    : isLineMode
      ? [['day', '日线'], ['week', '周线'], ['month', '月线']]
      : [['day', '日K'], ['week', '周K'], ['month', '月K']];
  const activeMultiday = Math.max(1, Math.min(10, Math.round(Number(metadata.multidayCount)) || 1));
  const periods = periodLabels
    .map(([period, label]) => {
      if (metadata.supportsIntraday && period === 'multiday') {
        const isActive = activePeriod === 'multiday';
        const dropdownHtml = renderKlineTightDropdown({
          kind: 'multiday',
          value: String(activeMultiday),
          label: `${activeMultiday}日`,
          options: KLINE_MULTIDAY_OPTIONS,
          active: isActive,
          selectClass: 'kline-multiday-select',
          selectAttr: 'data-asset-chart-multiday',
          selectName: 'multiday',
          ariaLabel: '多日分时天数',
          columns: 2,
        });
        return `${dropdownHtml}<span class="kline-period-sep" aria-hidden="true"></span>`;
      }
      const btn = button(
        `period-${period}`,
        label,
        activePeriod === period,
        metadata.supportsIntraday ? false : source !== 'day' && source !== period,
      );
      return metadata.supportsIntraday && period === '120m'
        ? `${btn}<span class="kline-period-sep" aria-hidden="true"></span>`
        : btn;
    })
    .join('');
  const failed = retryableHistory(metadata);
  const intradayStatusText = metadata.intradayLoading ? '加载中…' : metadata.intradayError || '';
  const f9Btn = metadata.showF9Trigger
    ? '<button type="button" class="kline-btn asset-f9-btn" data-asset-chart-action="open-f9" title="切换到 F9 深度资料（快捷键 F9）">F9 资料</button>'
    : '';
  const hideBench = isTimeshare || Boolean(metadata.minute_k);
  const benchPicker = renderBenchmarkPicker(metadata, hideBench);
  const annotateDropdown = renderAnnotateDropdown(metadata, isTimeshare, isLineMode);
  const adjustmentDropdown = renderKlineTightDropdown({
    kind: 'adjustment',
    value: state.adjustment,
    label: adjustmentLabel(state.adjustment),
    options: KLINE_ADJUSTMENT_OPTIONS,
    hidden: hideAdjustment,
    disabled: pending || !metadata.canLoadHistory,
    selectClass: 'asset-chart-adjustment',
    selectAttr: 'data-asset-chart-adjustment',
    selectName: 'adjustment',
    ariaLabel: '复权方式',
    columns: 1,
  });
  const overlayDropdown = renderKlineTightDropdown({
    kind: 'overlay',
    value: state.overlay,
    label: overlayLabel(state.overlay, isLineMode),
    options: overlayOptionsFor(isLineMode),
    hidden: isTimeshare,
    selectClass: 'asset-chart-overlay',
    selectAttr: 'data-asset-chart-overlay',
    selectName: 'overlay',
    ariaLabel: '主图叠加指标',
    extraClass: 'asset-overlay-controls',
    optionActionPrefix: 'overlay-',
    columns: 1,
  });
  return `<div class="asset-chart-toolbar"><div class="kline-period-group" role="group" aria-label="行情周期">${periods}</div><span class="asset-intraday-status" data-asset-intraday-status role="status"${intradayStatusText ? '' : ' hidden'}>${e(intradayStatusText)}</span><span class="asset-history-status" data-asset-history-status role="status"${metadata.historyNotice ? '' : ' hidden'}>${e(historyStatus(state, metadata))}</span>${button('history-cancel', '取消', false, false, pending ? '' : ' hidden')}${button('history-retry', '重试', false, pending || !metadata.canLoadHistory, failed ? '' : ' hidden')}<div class="kline-toolbar-tools">${adjustmentDropdown}${overlayDropdown}${benchPicker}${annotateDropdown}${f9Btn}</div></div>`;
}
function safeIndicatorSettings(settings) { try { return normalizeIndicatorSettings(settings || {}); } catch { safeLog('asset_indicator_settings_restore_failed', {status:'invalid'}); return normalizeIndicatorSettings(); } }
function safeFavorites(favorites) { try { return normalizeFavorites(favorites); } catch { safeLog('asset_indicator_favorites_restore_failed', {status:'invalid'}); return [...DEFAULT_FAVORITES]; } }
function safeChipSettings(settings) { try { return normalizeChipSettings(settings || {}); } catch { safeLog('asset_chip_settings_restore_failed', { status: 'invalid' }); return normalizeChipSettings(); } }
export function minuteChipInputs(reference, selectedDate) {
  if (reference?.cutoff_policy !== 'strictly_before_selected_minute_date') return [];
  return enrichMarketBars(reference.rows || []).filter(row => row.date < String(selectedDate || '').slice(0,10));
}
function canonicalChip(daily, state, metadata) {
  const input = metadata.minute_k ? minuteChipInputs(metadata.daily_reference, state.selectedDate) : daily.slice(0, nearestIndex(daily, state.selectedDate) + 1);
  const contract = (metadata.minute_k ? metadata.daily_reference?.asset_history : historyFor(metadata))?.chip_inputs;
  if (contract?.status !== 'complete' || contract.contract_version !== 'chip-turnover-1' || contract.turnover_unit !== 'percent') return unavailable('chip_inputs_not_loaded', input);
  return estimateChips(input, state.chipSettings, 180, { partialWindow: metadata.historyPaging === 'datahub' && !completeHistory(metadata) });
}
const volumeTick = (value, metadata) => formatAssetVolume(value, fieldUnit(metadata,'volume') || '', metadata.assetIdentity, { compact: true });

function renderChartLoadingSkeleton(hidden = true) {
  return `<div class="asset-kline-loading-skel" data-asset-chart-skel role="status" aria-label="正在加载 K 线与指标图表"${hidden ? ' hidden' : ''}><div class="asset-kline-skel-main"><span class="rwb-skel-bar asset-kline-skel-bar"></span></div><div class="asset-kline-skel-sub"><span class="rwb-skel-bar asset-kline-skel-bar"></span></div><div class="asset-kline-skel-sub"><span class="rwb-skel-bar asset-kline-skel-bar"></span></div></div>`;
}

function renderChipLoadingSkeleton(hidden = true) {
  return `<div class="asset-chip-loading-skel" data-asset-chip-skel role="status" aria-label="正在加载筹码分布"${hidden ? ' hidden' : ''}><div class="asset-chip-skel-plot"><span class="rwb-skel-bar asset-kline-skel-bar"></span></div><div class="rwb-inline-skel-rows"><span class="rwb-skel-bar" style="width:88%"></span><span class="rwb-skel-bar" style="width:72%"></span><span class="rwb-skel-bar" style="width:80%"></span><span class="rwb-skel-bar" style="width:64%"></span></div></div>`;
}

export function renderMarketTerminal(rows = [], state = {}, metadata = {}) {
  const source = sourceFrequency(metadata.frequency); const daily = enrichMarketBars(rows, {timestamp: metadata.minute_k === true});
  const normalized = { indicatorSettings: safeIndicatorSettings(state.indicatorSettings), favorites: safeFavorites(state.favorites), activePanel: state.activePanel || panelsFor(state).at(-1) || '', overlay: 'ma', enabledMA: [...MA_PERIODS], panels: [...DEFAULT_PANELS], period: source, showAll: false, adjustment: adjustmentFor(metadata), ...state };
  normalized.indicatorSettings = safeIndicatorSettings(state.indicatorSettings); normalized.favorites = safeFavorites(state.favorites); normalized.panels = panelsFor(normalized); normalized.chipSettings = safeChipSettings(normalized.chipSettings); normalized.chipTab ||= 'statistics';
  const bars = displayBars(rows, normalized, metadata); Object.assign(normalized, rangeFor(bars.length, normalized));
  const activeIndex = selectedIndex(bars, normalized); normalized.activeIndex = activeIndex;
  normalized.selectedDate = daily[actualDateIndex(daily, normalized.selectedDate || bars[activeIndex]?.source_end_date || bars[activeIndex]?.date)]?.date || '';
  const active = bars[activeIndex];
  const previous = bars[activeIndex - 1];
  const isTimeshareInit = metadata.chartMode === 'timeshare';
  const chartLoadingEmpty = Boolean(metadata.chartLoading) && (isTimeshareInit ? !metadata.timeshareTimeline?.points?.length : !bars.length);
  const chip = metadata.hideChipPanel ? null : canonicalChip(source === 'day' ? daily : [], normalized, metadata); const layout = chartLayout(normalized);
  const resizerHtml = `<div class="asset-main-resizer" data-asset-main-resizer role="separator" aria-orientation="horizontal" aria-label="上下拖动调节主K线高度，双击恢复默认" title="上下拖动调节主K线高度，双击恢复默认"${layout.panels.length && !chartLoadingEmpty ? '' : ' hidden'} style="top:${layout.top + layout.mainHeight}px"></div>`;
  const priceScaleHtml = `<div class="asset-price-scale-zone" data-asset-price-scale role="slider" aria-orientation="vertical" aria-label="上下拖动缩放主K线纵轴，双击恢复自动" title="上下拖动缩放主K线纵轴，双击恢复自动" style="top:${layout.top}px;height:${layout.mainHeight}px"></div>`;
  const chipHtml = metadata.hideChipPanel
    ? ''
    : chipPanel(chip, normalized.chipSettings, normalized.chipTab).replace(
        '<div class="asset-chip-chart"',
        `${renderChipLoadingSkeleton(!chartLoadingEmpty)}<div class="asset-chip-chart"`,
      );
  return `<section class="asset-market-terminal${chartLoadingEmpty ? ' is-chart-loading' : ''}" aria-label="行情与技术指标">${controls(normalized, bars.length, metadata)}<div class="asset-terminal-quote asset-history-readout" data-asset-history aria-live="off">${readout(active, previous, metadata, normalized.period)}</div><div class="kline-terminal-layout${metadata.hideChipPanel ? ' is-no-chips' : ''}"><div class="asset-kline-stage"><div class="asset-main-overlay" tabindex="0" aria-label="主图指标读数，可横向滚动" data-asset-overlay-label${chartLoadingEmpty ? ' hidden' : ''}>${chartLoadingEmpty ? '' : overlayReadout(bars[activeIndex], normalized)}</div><div class="asset-terminal-chart" style="height:${layout.height}px" data-asset-chart data-asset-echarts role="img" tabindex="0" aria-label="K线与自定义副图；方向键选择历史交易日"></div>${renderChartLoadingSkeleton(!chartLoadingEmpty)}<div class="asset-panel-headers" data-asset-panel-headers${chartLoadingEmpty ? ' hidden' : ''}>${panelHeaders(normalized)}</div>${resizerHtml}${priceScaleHtml}<div class="asset-panel-controls"><details class="asset-panel-legacy" hidden><summary>增加副图</summary><div data-asset-panel-choices>${Object.entries(PANEL_NAMES).map(([id,name])=>`<button type="button" data-asset-chart-action="panel-add-${id}"${normalized.panels.includes(id)?' disabled':''}>${name}</button>`).join('')}</div></details><div data-asset-indicator-strip>${indicatorStrip(normalized)}</div><span class="asset-range-summary" data-asset-range-summary>第 ${bars.length ? normalized.start + 1 : 0}–${normalized.end} 条 / 共 ${bars.length} 条</span></div></div>${chipHtml}</div><dialog class="asset-indicator-dialog" data-asset-indicator-manager aria-label="指标管理"></dialog><dialog class="asset-indicator-dialog asset-indicator-parameters-dialog" data-asset-indicator-parameter-dialog aria-label="指标参数"></dialog></section>`;
}

export function renderChartExplanation() { return `<p class="asset-chart-help">滚轮缩放 · 拖动平移 · 底部滑块联动所有副图。点击 / 方向键选择交易日，End 回到最新，视区变化保留所选日。</p><details class="asset-indicator-method"><summary>指标计算与数据缺口</summary><p>MA5/10/20/60/120/250 使用完整窗口；BOLL20 为样本标准差 ±2σ。EMA12/26 首收盘价起算，DIF 第26条、DEA9 与 MACD×2 第34条显示。KDJ9 从首个有效 RSV 起算、α=1/3；RSI14 为14个实际涨跌的简单滚动均值。缺失或无效 OHLC 和明确间断重置预热，周/月先聚合 OHLCV 再重算全部指标。筹码始终使用同一版本日线的首日至所选日，视区和主图指标只改变显示价格轴。源字段单位缺失时不推测。</p></details>`; }

/** Wind-style single-day / 5-day intraday time-sharing ECharts option with symmetric prevClose dual axes. */
export function buildTimeshareChartOption(timeline = {}, state = {}, metadata = {}, theme) {
  const palette = chartTheme(theme);
  const isLight = theme === 'light' || palette.mode === 'light';
  const upColor = palette.up || UP;
  const downColor = palette.down || DOWN;
  const priceLineColor = isLight ? '#0f172a' : '#f1f5f9';
  const avgLineColor = isLight ? '#d97706' : '#f59e0b';
  const areaTop = isLight ? 'rgba(15, 23, 42, 0.10)' : 'rgba(241, 245, 249, 0.12)';
  const areaBottom = isLight ? 'rgba(15, 23, 42, 0.01)' : 'rgba(241, 245, 249, 0.01)';

  const points = Array.isArray(timeline?.points) ? timeline.points : [];
  const labels = Array.isArray(timeline?.labels) ? timeline.labels : [];
  const valid = points.filter((p) => p && finite(p.close) !== null);
  const prevClose = finite(timeline?.prevClose) ?? finite(valid[0]?.close) ?? 1;

  let maxDelta = prevClose * 0.006;
  for (const p of valid) {
    maxDelta = Math.max(maxDelta, Math.abs(p.close - prevClose));
    if (finite(p.avg) !== null) maxDelta = Math.max(maxDelta, Math.abs(p.avg - prevClose));
  }
  maxDelta *= 1.08;
  const step = Math.max(0.01, Math.ceil((maxDelta / 4) * 100) / 100);
  const halfSpan = step * 4;
  const minPrice = Number((prevClose - halfSpan).toFixed(4));
  const maxPrice = Number((prevClose + halfSpan).toFixed(4));
  const pctBound = prevClose > 0 ? (halfSpan / prevClose) * 100 : 1;
  const pctStep = pctBound / 4;

  const totalH = Math.max(320, Math.round(finite(state.stageHeight) ?? 420));
  const topPad = 24;
  const bottomPad = 26;
  const usable = Math.max(220, totalH - topPad - bottomPad);
  const mainH = Math.round(usable * 0.72);
  const volTop = topPad + mainH + 18;
  const volH = Math.max(48, usable - mainH - 18);

  const dayStartMap = new Map((timeline?.dayStarts || []).map((d) => [d.index, d.label]));
  const singleAnchors = new Set(['09:30', '10:00', '10:30', '11:00', '11:30', '13:30', '14:00', '14:30', '15:00']);
  const lastDayRange = timeline?.dayRanges?.at?.(-1) || null;
  const lastDayAfternoon13 = lastDayRange ? lastDayRange.start + 121 : -1;
  const lastDayEnd15 = lastDayRange ? lastDayRange.end : -1;
  const showLastDayTailTicks = Boolean(
    timeline?.multiDay && lastDayRange && timeline.lastValidIndex >= lastDayRange.start && timeline.lastValidIndex < lastDayRange.end - 10,
  );
  const xLabelFormatter = (value, idx) => {
    if (!timeline?.multiDay) {
      if (!singleAnchors.has(value)) return '';
      return value === '11:30' ? '11:30/13:00' : value;
    }
    if (dayStartMap.has(idx)) return dayStartMap.get(idx);
    if (showLastDayTailTicks) {
      if (idx === lastDayAfternoon13) return '13:00';
      if (idx === lastDayEnd15) return '15:00';
    }
    return '';
  };

  const daySeparatorData = timeline?.multiDay
    ? (timeline.dayStarts || [])
        .filter((d) => d.index > 0)
        .map((d) => ({ xAxis: d.index, label: { show: false } }))
    : [
        { xAxis: 120, label: { show: false } }, // 11:30 / 13:00 midday boundary
      ];

  const toneForPrice = (val) => {
    const n = finite(val);
    if (n === null || Math.abs(n - prevClose) <= 1e-4) return palette.muted;
    return n > prevClose ? upColor : downColor;
  };
  const toneForPct = (val) => {
    const n = finite(val);
    if (n === null || Math.abs(n) <= 1e-4) return palette.muted;
    return n > 0 ? upColor : downColor;
  };

  const priceData = points.map((p) => (p && finite(p.close) !== null ? p.close : null));
  const volData = points.map((p, idx) => [idx, p ? p.volume : null, p ? p.dir : 0]);
  const maxVol = Math.max(1, ...valid.map((p) => finite(p.volume) ?? 0));

  // Render amber VWAP average line cleanly per trading day so multi-day charts reset without diagonal bridges across days (Wind convention)
  const dayRanges = Array.isArray(timeline?.dayRanges) && timeline.dayRanges.length
    ? timeline.dayRanges
    : [{ start: 0, end: Math.max(0, points.length - 1), day: '' }];
  const avgSeriesList = dayRanges.map((dr, idx) => ({
    id: `asset-timeshare-avg-${idx}`,
    name: idx === 0 ? '均价' : `均价-${idx}`,
    type: 'line',
    xAxisIndex: 0,
    yAxisIndex: 0,
    data: points.map((p, i) => (i >= dr.start && i <= dr.end && p && finite(p.avg) !== null ? p.avg : null)),
    smooth: false,
    connectNulls: false,
    symbol: 'none',
    showSymbol: false,
    silent: idx > 0,
    lineStyle: { width: 1.2, color: avgLineColor },
    itemStyle: { color: avgLineColor },
  }));

  return {
    backgroundColor: 'transparent',
    animation: false,
    tooltip: {
      trigger: 'axis',
      showContent: false,
      axisPointer: { type: 'cross', crossStyle: { color: palette.muted } },
    },
    axisPointer: {
      link: [{ xAxisIndex: 'all' }],
      lineStyle: { color: palette.muted, type: 'dashed' },
      label: { backgroundColor: palette.surface, color: palette.text, fontSize: 11 },
    },
    grid: [
      { left: 56, right: 56, top: topPad, height: mainH },
      { left: 56, right: 56, top: volTop, height: volH },
    ],
    xAxis: [
      {
        type: 'category',
        gridIndex: 0,
        data: labels,
        boundaryGap: false,
        axisLine: { lineStyle: { color: palette.grid } },
        axisTick: { show: false },
        axisLabel: { show: false },
        axisPointer: { label: { show: false } },
        splitLine: { show: false },
      },
      {
        type: 'category',
        gridIndex: 1,
        data: labels,
        boundaryGap: false,
        axisLine: { lineStyle: { color: palette.grid } },
        axisTick: { show: false },
        axisLabel: {
          show: true,
          interval: (idx, value) => Boolean(xLabelFormatter(value, idx)),
          color: palette.muted,
          fontSize: 11,
          formatter: xLabelFormatter,
        },
        axisPointer: { label: { show: true } },
        splitLine: { show: false },
      },
    ],
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        position: 'left',
        min: minPrice,
        max: maxPrice,
        interval: step,
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { show: true, lineStyle: { color: palette.grid } },
        axisLabel: {
          fontSize: 11,
          formatter: (val) => priceFmt(val),
          color: (val) => toneForPrice(val),
        },
        axisPointer: { label: { formatter: (params) => priceFmt(params.value) } },
      },
      {
        type: 'value',
        gridIndex: 0,
        position: 'right',
        min: -pctBound,
        max: pctBound,
        interval: pctStep,
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { show: false },
        axisLabel: {
          fontSize: 11,
          formatter: (val) => {
            const n = finite(val);
            if (n === null) return '';
            if (Math.abs(n) < 0.005) return '0.00%';
            return `${n > 0 ? '+' : ''}${n.toFixed(2)}%`;
          },
          color: (val) => toneForPct(val),
        },
        axisPointer: {
          label: {
            formatter: (params) => {
              const n = finite(params.value);
              return n === null ? '' : `${n > 0 ? '+' : ''}${n.toFixed(2)}%`;
            },
          },
        },
      },
      {
        type: 'value',
        gridIndex: 1,
        position: 'right',
        min: 0,
        max: maxVol * 1.12,
        splitNumber: 2,
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { show: false },
        axisLabel: {
          color: palette.muted,
          fontSize: 10,
          formatter: (val) => volumeTick(val, metadata),
        },
      },
    ],
    series: [
      {
        id: 'asset-timeshare-price',
        name: '分时价',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: priceData,
        smooth: false,
        connectNulls: false,
        symbol: 'none',
        showSymbol: false,
        lineStyle: { width: 1.6, color: priceLineColor },
        itemStyle: { color: priceLineColor },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: areaTop },
              { offset: 1, color: areaBottom },
            ],
          },
        },
        markLine: {
          silent: true,
          symbol: 'none',
          lineStyle: { type: 'dashed', width: 1, color: palette.grid },
          label: { show: false },
          data: [
            { yAxis: prevClose, lineStyle: { type: 'dashed', width: 1, color: palette.muted } },
            ...daySeparatorData,
          ],
        },
      },
      ...avgSeriesList,
      {
        id: 'asset-timeshare-vol',
        name: '成交量',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 2,
        data: volData,
        barWidth: timeline?.multiDay ? '70%' : '65%',
        itemStyle: {
          color: (params) => (params.data?.[2] >= 0 ? upColor : downColor),
        },
      },
    ],
  };
}

/** One price grid and exactly the enabled lower panels; all axes share a range. */
export function buildMarketChartOption(bars, state = {}, metadata = {}, theme, chip = null) {
  const axisPrice = value => formatAssetPrice(finite(value), metadata.assetIdentity ?? metadata.asset, priceFmt);
  const palette = chartTheme(theme); const layout = chartLayout(state); const panels = layout.panels;
  bars = calculatePanelIndicators(bars, state.indicatorSettings);
  const range = rangeFor(bars.length, state);
  const benchProj = !metadata.minute_k && metadata.benchmark?.bars?.length
    ? computeBenchmarkProjection(bars, metadata.benchmark.bars, range.start)
    : null;
  const visibleBenchVals = benchProj
    ? benchProj.projected.slice(range.start, range.end).map((pt) => pt[1]).filter((v) => finite(v) !== null)
    : [];
  const domain = priceDomain(bars, state, metadata, visibleBenchVals);
  const dates = bars.map(bar => bar.date);
  const line = (name, key, axis, color, width = 1) => ({ name, type: 'line', xAxisIndex: axis, yAxisIndex: axis, data: bars.map((bar, index) => [index, bar[key]]), smooth: false, connectNulls: false, lineStyle: { width, color }, itemStyle: { color }, symbol: 'none', showSymbol: false });
  const upColor = palette.up || UP;
  const downColor = palette.down || DOWN;
  const maPalette = palette.maColors || COLORS;
  const bollPalette = palette.bollColors || CHART_THEMES.dark.bollColors;
  const lineColor = palette.lineColor || CHART_THEMES.dark.lineColor;
  const isLineMode = metadata.chartMode === 'line';
  const preBreakouts = metadata.showPlatformBreakout && !metadata.minute_k ? computePlatformBreakouts(bars) : [];
  const preAnomalies = metadata.showVolumeAnomaly ? computeVolumeAnomalies(bars) : [];
  const preMorphology = metadata.showMorphology && !metadata.minute_k && !isLineMode ? computeChartMorphology(bars) : null;
  const { markPoint: eventMarkPoint, eventStems } = buildEventMarkerPoints(bars, metadata, palette, domain, {
    breakouts: preBreakouts,
    anomalies: preAnomalies,
    morphology: preMorphology,
  });
  const isLightMode = palette.mode === 'light';
  const volumeAnomalyMarkPoint =
    metadata.showVolumeAnomaly && preAnomalies.length
      ? {
          symbol: 'pin',
          symbolSize: 1,
          silent: true,
          animation: false,
          data: preAnomalies.map((pt) => {
            const isUp = pt.kind === 'vol_up';
            const badgeColor = pt.isExtreme ? (isLightMode ? '#b45309' : '#facc15') : isUp ? upColor : downColor;
            return {
              coord: [pt.barIndex, pt.volume],
              value: `${pt.ratio}x`,
              itemStyle: { color: 'transparent' },
              label: {
                show: true,
                position: 'top',
                distance: 2,
                formatter: `${pt.ratio}x`,
                color: badgeColor,
                fontSize: 9,
                fontWeight: pt.isExtreme ? 700 : 600,
              },
            };
          }),
        }
      : undefined;
  const volume = axis => ({
    name: '成交量',
    type: 'bar',
    xAxisIndex: axis,
    yAxisIndex: axis,
    data: bars.map((bar, index) => [index, bar.volume, bar.validOHLC ? (bar.close >= bar.open ? 1 : -1) : 0]),
    barWidth: '60%',
    itemStyle: { color: params => params.data[2] > 0 ? upColor : params.data[2] < 0 ? downColor : palette.muted },
    ...(volumeAnomalyMarkPoint ? { markPoint: volumeAnomalyMarkPoint } : {}),
  });
  const platformMarkAreas = preBreakouts.slice(-6).map((pt) => {
    const isUp = pt.kind === 'break_up';
    const boxTone = isUp ? upColor : downColor;
    return [
      {
        name: `平台 ${pt.amplitudePct}%`,
        xAxis: pt.boxStartIdx,
        yAxis: pt.boxLow,
        itemStyle: {
          color: isUp ? 'rgba(255, 77, 79, 0.07)' : 'rgba(0, 200, 150, 0.07)',
          borderColor: boxTone,
          borderWidth: 1,
          borderType: 'dashed',
        },
        label: {
          show: true,
          position: 'insideTopLeft',
          color: boxTone,
          fontSize: 9,
          fontWeight: 500,
          distance: 3,
        },
      },
      { xAxis: pt.barIndex, yAxis: pt.boxHigh },
    ];
  });
  const mainSeries = isLineMode
    ? {
        id: 'asset-kline-price',
        ...(eventMarkPoint ? { markPoint: eventMarkPoint } : {}),
        name: metadata.assetType === 'fund' || metadata.assetType === 'etf' ? '单位净值' : '走势线',
        type: 'line',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: bars.map((bar, index) => [index, finite(bar.close)]),
        smooth: false,
        connectNulls: true,
        symbol: 'none',
        showSymbol: false,
        lineStyle: { width: 2, color: lineColor },
        itemStyle: { color: lineColor },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: palette.lineAreaTop || CHART_THEMES.dark.lineAreaTop },
              { offset: 1, color: palette.lineAreaBottom || CHART_THEMES.dark.lineAreaBottom },
            ],
          },
        },
      }
    : {
        id: 'asset-kline-price',
        markLine: chipPeakLines(chip, palette),
        ...(eventMarkPoint ? { markPoint: eventMarkPoint } : {}),
        ...(platformMarkAreas.length ? { markArea: { silent: true, animation: false, data: platformMarkAreas } } : {}),
        name: 'K线',
        type: 'candlestick',
        large: false,
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: bars.map(bar => bar.validOHLC && !bar.gap ? [bar.open, bar.close, bar.low, bar.high] : [null, null, null, null]),
        itemStyle: { color: upColor, color0: downColor, borderColor: upColor, borderColor0: downColor },
      };
  const series = [
    mainSeries,
    ...MA_PERIODS.map((period, index) => line(`MA${period}`, `ma${period}`, 0, maPalette[index] || COLORS[index])),
    ...BOLL.map(([key, name], index) => line(name, key, 0, bollPalette[index] || CHART_THEMES.dark.bollColors[index], 1.25)),
  ];
  if (eventStems.length) {
    series.push({
      id: 'asset-kline-event-stems',
      name: '事件对齐线',
      type: 'line',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: [],
      silent: true,
      animation: false,
      markLine: { silent: true, animation: false, symbol: ['none', 'none'], label: { show: false }, data: eventStems },
      z: 2,
    });
  }
  if (metadata.showChanlunStroke && !isLineMode) {
    for (const [start, end] of priceRanges(bars)) {
      const pivots = strokesInRange(bars, start, end);
      if (pivots.length >= 2) {
        const strokeColor = isLightMode ? '#b45309' : '#facc15';
        const centers = computeChanlunCenters(pivots);
        const centerAreas = centers.map((c) => [
          {
            name: `中枢 ${c.zd}-${c.zg}`,
            xAxis: c.startIdx,
            yAxis: c.zd,
            itemStyle: {
              color: isLightMode ? 'rgba(180, 83, 9, 0.08)' : 'rgba(250, 204, 21, 0.08)',
              borderColor: isLightMode ? 'rgba(180, 83, 9, 0.42)' : 'rgba(250, 204, 21, 0.38)',
              borderWidth: 1,
              borderType: 'solid',
            },
            label: {
              show: true,
              position: 'insideTopRight',
              color: strokeColor,
              fontSize: 9,
              fontWeight: 500,
              distance: 3,
            },
          },
          { xAxis: c.endIdx, yAxis: c.zg },
        ]);
        const labelStartIdx = Math.max(0, pivots.length - 6);
        const pivotData = pivots.map((p, idx) => ({
          value: [p.barIndex, p.price],
          label: {
            show: idx >= labelStartIdx,
            position: p.type === 'top' ? 'top' : 'bottom',
            distance: 4,
            formatter: p.price.toFixed(2),
            color: strokeColor,
            fontSize: 9,
            fontWeight: 600,
          },
        }));
        series.push({
          id: end === bars.length ? 'asset-kline-chanlun' : `asset-kline-chanlun-${start}`,
          name: '缠论笔',
          type: 'line',
          xAxisIndex: 0,
          yAxisIndex: 0,
          data: pivotData,
          smooth: false,
          connectNulls: true,
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { width: 1.8, color: strokeColor, type: 'solid' },
          itemStyle: { color: strokeColor, borderColor: palette.surface, borderWidth: 1 },
          ...(centerAreas.length ? { markArea: { silent: true, animation: false, data: centerAreas } } : {}),
          z: 6,
        });
        // Unfinished tail stroke (dashed) from last confirmed pivot to latest extreme bar
        const lastPivot = pivots[pivots.length - 1];
        if (end === bars.length && bars.length - 1 - lastPivot.barIndex >= 3) {
          let extIdx = -1;
          let extPrice = lastPivot.type === 'top' ? Infinity : -Infinity;
          for (let k = lastPivot.barIndex + 1; k < bars.length; k += 1) {
            const b = bars[k];
            if (!b?.validOHLC) continue;
            if (lastPivot.type === 'top' && finite(b.low) !== null && b.low < extPrice) {
              extPrice = b.low;
              extIdx = k;
            } else if (lastPivot.type === 'bottom' && finite(b.high) !== null && b.high > extPrice) {
              extPrice = b.high;
              extIdx = k;
            }
          }
          if (extIdx > lastPivot.barIndex && Number.isFinite(extPrice)) {
            series.push({
              id: 'asset-kline-chanlun-tail',
              name: '缠论未成笔',
              type: 'line',
              xAxisIndex: 0,
              yAxisIndex: 0,
              data: [
                [lastPivot.barIndex, lastPivot.price],
                [extIdx, extPrice],
              ],
              smooth: false,
              symbol: 'circle',
              symbolSize: 4,
              lineStyle: { width: 1.4, color: strokeColor, type: 'dashed', opacity: 0.85 },
              itemStyle: { color: strokeColor, borderColor: palette.surface, borderWidth: 1 },
              silent: true,
              z: 6,
            });
          }
        }
      }
    }
  }
  if (preMorphology?.structurePatterns?.length && !isLineMode) {
    const neckLines = preMorphology.structurePatterns.map((st) => {
      const tone = st.dir === 'bull' ? upColor : downColor;
      return [
        {
          name: `${st.label}颈线 ${st.neckEndPrice}`,
          coord: [st.neckStartIdx, st.neckStartPrice],
          lineStyle: { color: tone, width: 1.4, type: 'dashed', opacity: 0.85 },
          label: {
            show: true,
            position: 'end',
            formatter: `${st.label}颈线 ${st.neckEndPrice}`,
            color: tone,
            fontSize: 9,
            fontWeight: 600,
          },
        },
        { coord: [st.neckEndIdx, st.neckEndPrice] },
      ];
    });
    series.push({
      id: 'asset-kline-morphology',
      name: '形态颈线',
      type: 'line',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: [],
      silent: true,
      animation: false,
      markLine: { silent: true, animation: false, symbol: ['none', 'none'], data: neckLines },
      z: 5,
    });
  }
  if (benchProj) {
    const benchColor = palette.mode === 'light' ? '#d97706' : '#f59e0b';
    series.push({
      id: 'asset-kline-benchmark',
      name: `基准 ${metadata.benchmark?.name || metadata.benchmark?.symbol || ''}`,
      type: 'line',
      xAxisIndex: 0,
      yAxisIndex: 0,
      data: benchProj.projected,
      smooth: false,
      connectNulls: true,
      symbol: 'none',
      showSymbol: false,
      lineStyle: { width: 1.5, color: benchColor, type: 'dashed' },
      itemStyle: { color: benchColor },
      z: 5,
    });
  }
  panels.forEach((id, index) => {
    const axis = index + 1;
    for (const [seriesIndex,item] of indicatorSeries(id).entries()) {
      const color = palette.seriesColors?.[seriesIndex] || item.color;
      if (id === 'volume' && item.type === 'bar') { series.push(volume(axis)); continue; }
      if (id === 'macd' && item.type === 'bar') { series.push({name:'MACD柱',type:'bar',xAxisIndex:axis,yAxisIndex:axis,data:bars.map((bar,i)=>[i,bar[item.key],bar[item.key]>=0?1:-1]),barWidth:'60%',itemStyle:{color:params=>params.data[2]>0?upColor:downColor}});continue; }
      const name=id==='volume'?`VOLMA${item.name==='MA1'?(state.indicatorSettings?.volume?.short||5):(state.indicatorSettings?.volume?.long||10)}`:`${id.toUpperCase()} ${item.name}`;
      const entry = line(name,item.key,axis,color);
      if (item.type === 'scatter') Object.assign(entry,{type:'scatter',symbol:'circle',symbolSize:3});
      const levels = id === 'rsi' ? [30,70] : id === 'wr' ? [20,80] : [];
      if (levels.length && seriesIndex===0) entry.markLine={silent:true,symbol:'none',label:{color:palette.muted},lineStyle:{type:'dashed',width:1,color:palette.grid},data:levels.map(yAxis=>({yAxis}))};
      series.push(entry);
    }
  });
  const selected = overlayLegendSelected(state);
  const axes = layout.grid.map((grid, index) => index);
  const axisStyle = { axisLine: { onZero: false, lineStyle: { color: palette.grid } }, axisTick: { show: false }, splitLine: { show: false }, min: 'dataMin', max: 'dataMax' };
  return { backgroundColor: 'transparent', animation: false, legend: { show: false, selected }, tooltip: { trigger: 'axis', showContent: false, axisPointer: { type: 'cross', crossStyle: { color: palette.muted } }, backgroundColor: palette.surface, borderColor: palette.grid, textStyle: { color: palette.text, fontSize: 12 }, formatter: params => { const index = params?.[0]?.dataIndex; return index === undefined ? '' : readout(bars[index], bars[index - 1], metadata); } }, axisPointer: { link: [{ xAxisIndex: 'all' }], lineStyle: { color: palette.muted }, label: { backgroundColor: palette.surface, color: palette.text } }, graphic: panelLabels(bars[selectedIndex(bars, state)], palette, state, metadata), grid: layout.grid,
    xAxis: layout.grid.map((grid, index) => ({ ...axisStyle, type: 'category', gridIndex: index, data: dates, boundaryGap: true, axisPointer: { label: { show: index === axes.length - 1 } }, axisLabel: { ...(metadata.minute_k ? {formatter: value => `${value.slice(5,10)} ${value.slice(11,16)}`} : {}), show: index === axes.length - 1, color: palette.muted, fontSize: 12, hideOverlap: true } })),
    yAxis: layout.grid.map((grid, index) => { const id = panels[index - 1]; const bounds = index === 0 ? { min: domain[0], max: domain[1] } : panelDomain(id, bars, state); return { scale: !['rsi','wr','dmi'].includes(id), gridIndex: index, position: 'right', ...bounds, splitNumber: index === 0 ? 4 : 2, axisLabel: { color: palette.muted, fontSize: 12, formatter: index === 0 ? axisPrice : ['volume','obv'].includes(id) ? value => volumeTick(value, metadata) : ['rsi','wr','dmi','kdj'].includes(id) ? undefined : subAxisFmt }, ...(index === 0 ? { axisPointer: { label: { formatter: params => axisPrice(params.value) } } } : {}), axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: id !== 'volume', lineStyle: { color: palette.grid } }, splitArea: { show: false } }; }),
    dataZoom: [{ type: 'inside', xAxisIndex: axes, startValue: range.start, endValue: Math.max(0, range.end - 1), filterMode: 'none', zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false }, { type: 'slider', xAxisIndex: axes, startValue: range.start, endValue: Math.max(0, range.end - 1), filterMode: 'none', height: layout.viewportLocked ? 14 : 18, bottom: 2, left: 8, right: 54, showDetail: false, borderColor: palette.grid, backgroundColor: 'transparent', fillerColor: palette.selected, dataBackground: { lineStyle: { color: palette.muted }, areaStyle: { color: palette.grid } }, selectedDataBackground: { lineStyle: { color: palette.muted }, areaStyle: { color: palette.selected } }, handleStyle: { color: palette.muted, borderColor: palette.surface }, moveHandleStyle: { color: palette.muted }, emphasis: { handleStyle: { color: palette.text }, moveHandleStyle: { color: palette.text } }, textStyle: { color: palette.muted, fontSize: 12 } }], series };
}

export function buildChipChartOption(chip, domain, echarts = null, theme, tab = 'statistics', overlay = null) {
  return chipChartOption(chip, domain, echarts, chartTheme(theme), tab, overlay);
}

export function createAssetChartController({ onChange = () => {}, onPanelsChange = () => {}, onIndicatorPreferencesChange = null, onChipSettingsChange = () => {}, onHistoryRequest = () => {}, onPeriodRequest = null, onAnalyzeRange = null, onEventMarkerClick = null, onBenchmarkChange = null, onBenchmarkSearch = null, onOverlayToggle = null, onOpenF9 = () => false, logger = safeLog } = {}) {
  let rawRows = []; let daily = []; let bars = []; let identity; let datasetKey = ''; let metadata = {}; let source = 'day';
  let indicatorEditor = null; let rangeController = null; let rangeHost = null;
  let state = { indicatorSettings: normalizeIndicatorSettings(), favorites: [...DEFAULT_FAVORITES], activePanel: 'macd', chipSettings: normalizeChipSettings(), chipTab: 'statistics', historySource: metadata.historySource, overlay: 'ma', enabledMA: [...MA_PERIODS], panels: [...DEFAULT_PANELS], period: 'day', adjustment: 'qfq', requestedAdjustment: null, selectedDate: '', historyViewAllRequested: false, showAll: false, ...initialRange(0), timeshareIndex: -1, crosshairY: null, crosshairVisible: false, historyRequestPending: false, stageHeight: null, mainHeightRatio: readSavedMainRatio(), priceScale: 1 };
  let slot = null; let main = null; let chips = null; let observer = null; let stageObserver = null; let frame = null; let needsFull = false; let needsResize = false; let view = null; let library = null; let applying = false; let olderAnchor = ''; let lastHistoryScope = 'all'; let lastHistoryAdjustment = null; let pointerBlocked = false; let dragging = false; let gestureStartX = null; let historyRequestSerial = 0;
  let mainResizeDrag = null; let priceScaleDrag = null;
  let lastChipMarkers = ''; let theme = chartTheme(); const chipCache = new Map();
  let reactMode = false; let reactHost = null; let echartsMissing = false; let vmVersion = 0; let cachedViewModel = null;
  const reactSubscribers = new Set();
  const listeners = []; const chartListeners = []; const zrListeners = [];
  const log = method => { try { logger(`asset_chart_${method}_failed`, { status: 'error', method }); } catch { /* Diagnostics must not prevent disposal. */ } };
  const guarded = (method, fn) => { try { return fn(); } catch { log(method); return false; } };
  const outside = () => bars.length > 0 && (state.activeIndex < state.start || state.activeIndex >= state.end);
  const getState = () => ({ ...state, selectedOutsideView: outside(), enabledMA: [...state.enabledMA], panels: [...state.panels], indicatorSettings: normalizeIndicatorSettings(state.indicatorSettings), favorites: [...state.favorites], chipSettings: { ...state.chipSettings, visibleAges: [...state.chipSettings.visibleAges] } });
  const find = selector => {
    if (reactHost) {
      if (selector === '[data-asset-echarts]') return reactHost.mainCanvasEl || slot?.querySelector?.(selector) || null;
      if (selector === '[data-asset-chip-chart]') return reactHost.chipCanvasEl || slot?.querySelector?.(selector) || null;
      if (selector === '.asset-chip-panel') return reactHost.chipPanelEl || slot?.querySelector?.(selector) || null;
      if (selector === '.asset-kline-stage') return reactHost.stageEl || slot?.querySelector?.(selector) || null;
      if (selector === '.asset-market-terminal') return reactHost.rootEl || slot?.querySelector?.(selector) || null;
    }
    return slot?.querySelector?.(selector) || null;
  };
  const notify = reason => guarded('change', () => onChange(getState(), { reason }));
  const selectedDailyIndex = () => nearestIndex(daily, state.selectedDate);
  const currentBar = () => bars[state.activeIndex];
  const pctFmt = v => (typeof v === 'number' && Number.isFinite(v) ? `${fmt(v * 100)}%` : '—');
  const rangeFmt = v => (Array.isArray(v) ? `${fmt(v[0])}–${fmt(v[1])}` : '—');
  function buildReadoutModel(tsMode, chartLoadingEmpty, tsPoint, bar, previous) {
    if (tsMode) {
      if (chartLoadingEmpty) return { mode: 'loading-kline', items: [] };
      if (!tsPoint) {
        if (metadata.intradayLoading) return { mode: 'loading-timeshare', items: [] };
        if (metadata.intradayError) return { mode: 'error', errorText: String(metadata.intradayError), items: [] };
        return { mode: 'empty', emptyText: '暂无分时行情数据。', items: [] };
      }
      const timeline = metadata.timeshareTimeline || {};
      const base = finite(tsPoint.dayPrevClose ?? timeline.prevClose);
      const price = finite(tsPoint.close);
      const avg = finite(tsPoint.avg);
      const diff = base !== null && price !== null ? price - base : null;
      const pct = base && diff !== null ? (diff / base) * 100 : null;
      const movement = pct === null ? '—' : `${pct > 0 ? '+' : ''}${fmt(pct)}%（${diff > 0 ? '+' : ''}${fmt(diff)}）`;
      const volText = formatAssetVolume(tsPoint.volume, '股', metadata.assetIdentity || 'stock:000001.SZ', { compact: true });
      const amtText = formatAssetMagnitude(tsPoint.amount, '元', '', { compact: true });
      const stamp = timeline.multiDay ? tsPoint.time : `${tsPoint.day || ''} ${tsPoint.time || ''}`.trim();
      return {
        mode: 'timeshare',
        dateText: stamp,
        items: [
          { label: '价', value: fmt(price), tone: assetPriceClass(price, base) },
          { label: '涨跌', value: movement, tone: assetChangeClass(pct) },
          { label: '均价', value: fmt(avg), tone: assetPriceClass(avg, base) },
          { label: '量', value: volText, tone: '' },
          { label: '额', value: amtText, tone: '' },
        ],
      };
    }
    if (!bar) {
      if (metadata.chartLoading) return { mode: 'loading-kline', items: [] };
      return { mode: 'empty', emptyText: '没有可绘制的有效日期历史记录。不会生成模拟行情。', items: [] };
    }
    const { base, change, changeAmount } = barMovement(bar, previous);
    if (metadata.chartMode === 'line') {
      const decimals = finite(bar.close) !== null && Math.abs(bar.close) < 20 ? 4 : 2;
      const movement = change === null ? '—' : `${change > 0 ? '+' : ''}${fmt(change)}%${changeAmount !== null ? `（${changeAmount > 0 ? '+' : ''}${fmt(changeAmount, decimals)}）` : ''}`;
      const isFund = metadata.assetType === 'fund' || metadata.assetType === 'etf';
      const items = [
        { label: isFund ? '单位净值' : '收盘', value: fmt(bar.close, decimals), tone: assetPriceClass(bar.close, base) },
        { label: movementLabel(state.period), value: movement, tone: assetChangeClass(change) },
        ...(finite(bar.cumulative_nav) !== null ? [{ label: '累计净值', value: fmt(bar.cumulative_nav, decimals), tone: '' }] : []),
        ...(bar.distribution_text ? [{ label: '分红', value: String(bar.distribution_text), tone: '' }] : []),
      ];
      return { mode: 'line', dateText: String(bar.date || ''), items };
    }
    const price = value => formatAssetPrice(value, metadata.assetIdentity ?? metadata.asset, fmt);
    const movement = change === null ? '—' : `${change > 0 ? '+' : ''}${fmt(change)}%（${changeAmount > 0 ? '+' : ''}${price(changeAmount)}）`;
    const amplitude = base && bar.validOHLC ? (bar.high - bar.low) / base * 100 : null;
    const volumeUnit = fieldUnit(metadata, 'volume') || '源单位';
    const amountUnit = fieldUnit(metadata, 'amount') || fieldUnit(metadata, 'turnover') || '源单位';
    const volumeNote = typeof metadata.assetIdentity === 'string' && /^stock:\d{6}\.(?:SH|SZ|BJ)$/i.test(metadata.assetIdentity) && /股$/.test(volumeUnit) ? '成交量（手；1手=100股，仅展示换算）' : `成交量（${volumeUnit}；不推测未知单位）`;
    const items = [
      { label: '收', value: price(bar.close), tone: assetPriceClass(bar.close, base) },
      { label: '幅', value: movement, tone: assetChangeClass(change) },
      { label: '开', value: price(bar.open), tone: assetPriceClass(bar.open, base) },
      { label: '高', value: price(bar.high), tone: assetPriceClass(bar.high, base) },
      { label: '低', value: price(bar.low), tone: assetPriceClass(bar.low, base) },
      { label: '均', value: price(bar.vwap), tone: assetPriceClass(bar.vwap, base) },
      { label: '量', value: formatAssetVolume(bar.volume, volumeUnit === '源单位' ? '' : volumeUnit, metadata.assetIdentity, { compact: true }), tone: '', title: volumeNote },
      { label: '换', value: bar.turnover_rate_pct === null ? '—' : `${fmt(bar.turnover_rate_pct)}%`, tone: '' },
      { label: '振', value: amplitude === null ? '—' : `${fmt(amplitude)}%`, tone: '' },
      { label: '额', value: formatAssetMagnitude(bar.amount, amountUnit === '源单位' ? '' : amountUnit, '', { compact: true }), tone: '', title: `成交额（${amountUnit}）` },
    ];
    const barEvents = findEventsForBar(bar, metadata);
    const eventPill = barEvents.length
      ? {
          label: `${barEvents.some(ev => ev.kind === 'earnings') ? '财报' : '公告'}: ${String(barEvents[0].title || '').slice(0, 22)}${barEvents[0].title?.length > 22 ? '…' : ''}${barEvents.length > 1 ? ` +${barEvents.length - 1}` : ''}`,
          tooltip: barEvents.map(ev => `${ev.date} ${ev.title}`).join('\n'),
        }
      : null;
    return {
      mode: 'kline',
      dateText: metadata.minute_k ? String(bar.date || '').replace('T', ' ').slice(0, 16) : String(bar.date || ''),
      items,
      eventPill,
      warning: bar.validOHLC && !bar.gap ? '' : 'OHLC 缺失、间断或不一致，未绘制该蜡烛',
    };
  }
  function buildOverlayItemsModel(tsMode, chartLoadingEmpty, tsPoint, bar) {
    if (chartLoadingEmpty) return [];
    const resolved = chartTheme(theme);
    if (tsMode) {
      if (!tsPoint) return [];
      const isLight = resolved.mode === 'light';
      const priceColor = isLight ? '#0f172a' : '#f1f5f9';
      const avgColor = isLight ? '#d97706' : '#f59e0b';
      const baseColor = resolved.muted || '#9ca3af';
      const base = finite(metadata.timeshareTimeline?.prevClose);
      return [
        { key: 'ts-price', label: '分时价', value: fmt(tsPoint.close), color: priceColor },
        { key: 'ts-avg', label: '均价', value: fmt(tsPoint.avg), color: avgColor },
        ...(base !== null ? [{ key: 'ts-prev', label: '昨收', value: fmt(base), color: baseColor }] : []),
      ];
    }
    if (!bar) return [];
    const bollPalette = resolved.bollColors || CHART_THEMES.dark.bollColors;
    const maPalette = resolved.maColors || COLORS;
    const keys = state.overlay === 'boll'
      ? BOLL.map(([key, label], index) => [key, label, bollPalette[index] || CHART_THEMES.dark.bollColors[index]])
      : state.overlay === 'none'
        ? []
        : maEnabled(state).map(n => [`ma${n}`, `MA${n}`, maPalette[MA_PERIODS.indexOf(n)] || COLORS[MA_PERIODS.indexOf(n)]]);
    const items = keys.map(([key, label, color]) => ({ key, label, value: fmt(bar[key]), color }));
    if (!metadata.minute_k && metadata.benchmark?.bars?.length) {
      const proj = computeBenchmarkProjection(bars, metadata.benchmark.bars, state.start);
      const bRet = proj?.benchRetByIdx?.get(state.activeIndex);
      const aRet = proj?.assetRetByIdx?.get(state.activeIndex);
      const benchColor = resolved.mode === 'light' ? '#d97706' : '#f59e0b';
      const bLabel = metadata.benchmark.name || metadata.benchmark.symbol;
      if (finite(bRet) !== null) {
        const alpha = finite(aRet) !== null ? aRet - bRet : null;
        const bTxt = `${bRet >= 0 ? '+' : ''}${bRet.toFixed(2)}%`;
        const alphaTxt = alpha !== null ? ` · 超额 ${alpha >= 0 ? '+' : ''}${alpha.toFixed(2)}%` : '';
        items.push({ key: 'benchmark', label: bLabel, value: `${bTxt}${alphaTxt}`, color: benchColor });
      } else if (metadata.benchmark.loading) {
        items.push({ key: 'benchmark', label: bLabel, value: '加载中…', color: benchColor });
      }
    }
    return items;
  }
  function buildChipViewModel(chip, overlayChip) {
    const ready = chip?.status === 'ready';
    const windowLabel = chip?.startDate
      ? `${chip.startDate}–${chip.endDate} · 累计${chip.validBars}条有效日线`
      : source !== 'day'
        ? '缺少日线底稿，累计筹码不可用'
        : '暂无有效窗口';
    const note = `${metadata.minute_k ? '日线筹码截至所选分钟的前一交易日，未使用当日未来数据。' : ''}换手衰减估算，非实际持仓。${ready && chip.initialResidual > .01 ? `初始分布仍占 ${(chip.initialResidual * 100).toFixed(2)}%。` : ''}${state.chipSettings.overlayEnabled ? overlayChip?.status === 'ready' ? `历史叠加：${overlayChip.endDate}。` : '所选日期之前的历史不足，未绘制历史叠加。' : ''}`;
    return {
      status: ready ? 'ready' : 'unavailable',
      reasonText: ready ? '' : chipReason(chip?.reason),
      canLoadChip: canLoadChip(metadata),
      chipLoadDisabled: busyHistory(metadata) || state.historyRequestPending || !canLoadChip(metadata),
      chipLoadTitle: canLoadChip(metadata) ? '使用当前天软日线口径加载逐日换手率' : '当前日线来源未支持此筹码输入',
      tab: state.chipTab === 'age' ? 'age' : 'statistics',
      windowLabel,
      note,
      settings: { ...state.chipSettings, visibleAges: [...state.chipSettings.visibleAges] },
      agesMeta: CHIP_AGES.map(a => ({ id: a.id, name: a.name, color: a.color })),
      stats: ready
        ? {
            endDate: chip.endDate || '—',
            profitFraction: pctFmt(chip.profitFraction),
            averageCost: fmt(chip.averageCost),
            cost90: rangeFmt(chip.cost90),
            concentration90: pctFmt(chip.concentration90),
            cost70: rangeFmt(chip.cost70),
            concentration70: pctFmt(chip.concentration70),
            atCostFraction: chip.atCostFraction > 1e-9 ? pctFmt(chip.atCostFraction) : '',
            peak: fmt(chip.peak),
            peakAverageCost: fmt(chip.peakAverageCost),
            peakUpper: fmt(chip.peakUpper),
            peakLower: fmt(chip.peakLower),
            peakCapitalFraction: pctFmt(chip.peakCapitalFraction),
            meanAge: `${fmt(chip.meanAge)}期`,
            ageFractions: Array.isArray(chip.ageFractions) ? chip.ageFractions.map(v => Math.max(0, Number(v) || 0)) : [0, 0, 0, 0],
            ageFractionLabels: Array.isArray(chip.ageFractions) ? chip.ageFractions.map(v => pctFmt(v)) : ['—', '—', '—', '—'],
            peakMeanAge: chip.peakMeanAge === null ? '—' : `${fmt(chip.peakMeanAge)}期`,
            peakAgeFractions: Array.isArray(chip.peakAgeFractions) ? chip.peakAgeFractions.map(v => Math.max(0, Number(v) || 0)) : [0, 0, 0, 0],
            peakAgeFractionLabels: Array.isArray(chip.peakAgeFractions) ? chip.peakAgeFractions.map(v => pctFmt(v)) : ['—', '—', '—', '—'],
          }
        : null,
    };
  }
  function buildViewModel(chipOverride = null, overlayChipOverride = null) {
    const tsMode = isTimeshareMode();
    const isLineMode = metadata.chartMode === 'line';
    const activePeriod = metadata.activePeriod || state.period;
    const hideIntradayControls = tsMode || activePeriod === 'timeshare' || activePeriod === 'multiday';
    const chartLoadingEmpty = Boolean(metadata.chartLoading) && (tsMode ? !metadata.timeshareTimeline?.points?.length : !bars.length);
    const tsPoint = tsMode ? currentTimesharePoint() : null;
    const bar = currentBar();
    const layout = chartLayout(state);
    const compact = layout.panelStep > 0 && layout.panelStep < 84;
    const pending = busyHistory(metadata) || state.historyRequestPending;
    const jobStatus = String(jobFor(metadata).status || jobFor(metadata).state || '');
    const presets = readStoredChartPresets();
    const activePresetId = activePresetIdFor(state, presets);
    const hideChipPanel = Boolean(metadata.hideChipPanel);
    const chip = chipOverride || (hideChipPanel ? null : cumulativeChip());
    let overlayChip = overlayChipOverride;
    if (!overlayChip && chip?.status === 'ready' && state.chipSettings.overlayEnabled && !metadata.minute_k) {
      const cutoff = selectedDailyIndex() - state.chipSettings.overlayDays;
      if (cutoff >= 4) overlayChip = estimateChips(daily.slice(0, cutoff + 1), state.chipSettings, 180, { partialWindow: metadata.historyPaging === 'datahub' && !completeHistory(metadata) });
    }
    const periodSpecs = metadata.supportsIntraday
      ? STOCK_PERIOD_SPECS
      : isLineMode
        ? [['day', '日线'], ['week', '周线'], ['month', '月线']]
        : [['day', '日K'], ['week', '周K'], ['month', '月K']];
    const multidayCount = Math.max(1, Math.min(10, Math.round(Number(metadata.multidayCount)) || 1));
    const intradayStatusText = metadata.intradayLoading ? '加载中…' : metadata.intradayError || '';
    const panelNameText = (pList = []) => {
      const names = [...new Set((Array.isArray(pList) ? pList : []).filter(id => Object.hasOwn(PANEL_NAMES, id)))].map(id => PANEL_NAMES[id] || id);
      return names.length ? names.join(' / ') : '无副图';
    };
    const benchSym = String(metadata.benchmark?.symbol || '');
    const benchName = String(metadata.benchmark?.name || benchSym || '');
    return {
      version: vmVersion,
      isTimeshare: tsMode,
      isLineMode,
      isMinuteK: Boolean(metadata.minute_k),
      chartLoadingEmpty,
      hideChipPanel,
      supportsIntraday: Boolean(metadata.supportsIntraday),
      sourceFrequency: source,
      activePeriod,
      multidayCount,
      periodOptions: periodSpecs.map(([id, label]) => ({
        id,
        label,
        active: activePeriod === id,
        disabled: metadata.supportsIntraday ? false : source !== 'day' && source !== id,
      })),
      adjustment: state.adjustment,
      adjustmentLabel: adjustmentLabel(state.adjustment),
      adjustmentOptions: KLINE_ADJUSTMENT_OPTIONS.map(([v, l]) => [v, l]),
      hideAdjustment: Boolean(metadata.supportsAdjustment === false || (metadata.assetType && metadata.assetType !== 'stock') || hideIntradayControls),
      disableAdjustment: !metadata.canLoadHistory || pending,
      overlay: state.overlay,
      overlayLabel: overlayLabel(state.overlay, isLineMode),
      overlayOptions: overlayOptionsFor(isLineMode),
      enabledMA: [...state.enabledMA],
      hideOverlay: hideIntradayControls,
      hideBenchmark: Boolean(hideIntradayControls || metadata.minute_k),
      hideAnnotate: Boolean(hideIntradayControls || isLineMode),
      showF9Trigger: Boolean(metadata.showF9Trigger),
      intradayStatusText,
      historyStatusText: historyStatus(state, metadata),
      showHistoryStatus: Boolean(metadata.historyNotice || pending || ['failed', 'error', 'interrupted', 'cancelled', 'unknown'].includes(jobStatus)),
      historyPending: pending,
      historyCancelling: jobStatus === 'cancelling',
      historyRetryVisible: retryableHistory(metadata),
      historyRetryDisabled: pending || !metadata.canLoadHistory,
      benchmark: {
        symbol: benchSym,
        name: benchName,
        loading: Boolean(metadata.benchmark?.loading),
        error: String(metadata.benchmark?.error || ''),
        hasBars: Boolean(metadata.benchmark?.bars?.length),
        presets: BENCHMARK_PRESETS.map(([sym, lbl]) => ({ symbol: sym, name: lbl })),
        watchlist: (Array.isArray(metadata.benchmarkWatchlist) ? metadata.benchmarkWatchlist : []).slice(0, 6),
      },
      annotations: KLINE_ANNOTATE_OPTIONS.map(item => ({
        id: item.id,
        label: item.label,
        hint: item.hint,
        checked: Boolean(metadata[item.metaKey]),
        disabled: Boolean(metadata.minute_k && (item.id === 'platform_breakout' || item.id === 'event_markers' || item.id === 'morphology')),
      })),
      readout: buildReadoutModel(tsMode, chartLoadingEmpty, tsPoint, bar, bars[state.activeIndex - 1]),
      overlayItems: buildOverlayItemsModel(tsMode, chartLoadingEmpty, tsPoint, bar),
      layout: {
        top: layout.top,
        mainHeight: layout.mainHeight,
        panelStep: layout.panelStep,
        panelPlotOffset: layout.panelPlotOffset,
        panelPlotHeight: layout.panelPlotHeight,
        height: layout.height,
        bottomReserve: layout.bottomReserve,
        viewportLocked: layout.viewportLocked,
        panels: [...layout.panels],
      },
      chartHeight: tsMode ? Math.max(320, Math.round(finite(state.stageHeight) ?? 420)) : layout.height,
      chartDataset: {
        visibleStart: String(state.start),
        visibleEnd: String(state.end),
        visibleCount: String(state.end - state.start),
        activeIndex: String(state.activeIndex),
        selectedDate: state.selectedDate,
        selectedOutsideView: String(outside()),
        period: activePeriod,
        overlay: state.overlay,
        enabledMa: state.enabledMA.join(','),
        panels: state.panels.join(','),
        adjustment: state.adjustment,
      },
      echartsMissing,
      panelHeaders: tsMode || chartLoadingEmpty
        ? []
        : layout.panels.map((id, index) => ({
            id,
            name: PANEL_NAMES[id] || id,
            title: indicatorTitle(id, state.indicatorSettings),
            top: layout.top + layout.mainHeight + (compact ? 1 : 3) + index * layout.panelStep,
            active: state.activePanel === id,
            compact,
            values: panelValues(id, bar, metadata, state).map((item, idx) => ({
              label: item.label,
              formatted: item.formatted,
              color: theme.seriesColors?.[idx] || item.color,
            })),
          })),
      showResizer: !tsMode && !chartLoadingEmpty && layout.panels.length > 0,
      resizerTop: layout.top + layout.mainHeight,
      showPriceScale: !tsMode,
      priceScaleTop: layout.top,
      priceScaleHeight: layout.mainHeight,
      priceScale: finite(state.priceScale) || 1,
      isPriceScaled: Math.abs((finite(state.priceScale) || 1) - 1) > 0.01,
      showPanelControls: !tsMode,
      panels: [...state.panels],
      activePanel: state.activePanel,
      favorites: [...state.favorites],
      indicatorSettings: normalizeIndicatorSettings(state.indicatorSettings),
      indicatorCatalog: INDICATOR_CATALOG.map(item => ({ ...item })),
      unavailableIndicators: UNAVAILABLE_INDICATORS.map(item => ({ ...item })),
      indicatorRules: INDICATOR_RULES,
      presets: presets.map(p => ({ id: p.id, name: p.name, panelsText: panelNameText(p.config?.panels), config: p.config })),
      activePresetId,
      rangeSummary: tsMode
        ? `${metadata.timeshareTimeline?.multiDay ? `${metadata.timeshareTimeline?.days || metadata.multidayCount || 5}日分时` : '当日分时'} · 共 ${metadata.timeshareTimeline?.points?.filter(Boolean).length || 0} 分钟`
        : `第 ${bars.length ? state.start + 1 : 0}–${state.end} 条 / 共 ${bars.length} 条`,
      chip: buildChipViewModel(chip, overlayChip),
    };
  }
  function emitViewModel(chipOverride = null, overlayChipOverride = null) {
    vmVersion += 1;
    cachedViewModel = buildViewModel(chipOverride, overlayChipOverride);
    for (const fn of reactSubscribers) {
      guarded('react_subscriber', () => fn());
    }
  }
  function getViewModel() {
    if (!cachedViewModel) cachedViewModel = buildViewModel();
    return cachedViewModel;
  }
  function subscribe(listener) {
    if (typeof listener !== 'function') return () => {};
    reactSubscribers.add(listener);
    return () => {
      reactSubscribers.delete(listener);
    };
  }
  function rangeContext() {
    const node = find('[data-asset-echarts]'); const hostRect = rangeHost?.getBoundingClientRect?.() || {left:0,top:0}; const rect = node?.getBoundingClientRect?.() || {left:0,top:0,width:800,height:420};
    if (isTimeshareMode()) {
      const tl = metadata.timeshareTimeline;
      const validEnd = tl && tl.lastValidIndex >= 0 ? Math.min(tl.points.length, tl.lastValidIndex + 1) : 0;
      if (!validEnd) return null;
      const validPoints = [];
      for (let i = 0; i < validEnd; i += 1) {
        if (tl.points[i]) validPoints.push({ ...tl.points[i], _slotIndex: i });
      }
      if (!validPoints.length) return null;
      const totalSlots = Math.max(1, tl.points.length);
      const grid0 = main?.getModel?.()?.getComponent?.('grid', 0)?.coordinateSystem;
      const grid1 = main?.getModel?.()?.getComponent?.('grid', 1)?.coordinateSystem;
      const r0 = grid0?.getRect?.() || { x: 56, y: 12, width: Math.max(0, rect.width - 112), height: Math.max(180, rect.height * 0.68) };
      const r1 = grid1?.getRect?.();
      const fullHeight = r1 ? Math.max(r0.height, (r1.y + r1.height) - r0.y) : r0.height;
      const plot = { left: rect.left - hostRect.left + r0.x, top: rect.top - hostRect.top + r0.y, width: r0.width, height: fullHeight };
      const slotSpan = Math.max(1, totalSlots - 1);
      return {
        daily: validPoints,
        displayBars: validPoints,
        metadata,
        plot,
        visibleStart: 0,
        visibleEnd: validPoints.length,
        indexAt: x => {
          const converted = grid0 ? main?.convertFromPixel?.({ xAxisIndex: 0 }, x - (rect.left - hostRect.left)) : null;
          const slotIdx = finite(converted) === null
            ? Math.round(((x - plot.left) / Math.max(1, plot.width)) * slotSpan)
            : Number(converted);
          if (validPoints.length === validEnd) return slotIdx;
          let best = 0;
          let bestDist = Infinity;
          for (let i = 0; i < validPoints.length; i += 1) {
            const d = Math.abs(validPoints[i]._slotIndex - slotIdx);
            if (d < bestDist) { bestDist = d; best = i; }
          }
          return best;
        },
        pixelAt: index => {
          const slotIdx = validPoints[clamp(Math.round(index), 0, validPoints.length - 1)]?._slotIndex ?? index;
          const converted = grid0 ? main?.convertToPixel?.({ xAxisIndex: 0 }, slotIdx) : null;
          return finite(converted) === null
            ? plot.left + (slotIdx / slotSpan) * plot.width
            : Number(converted) + rect.left - hostRect.left;
        },
      };
    }
    // init() has no model until its first setOption(). Only a real grid
    // coordinate system permits ECharts conversions; layout geometry works
    // during same-slot theme restoration before that first draw.
    const coordinateSystem = main?.getModel?.()?.getComponent?.('grid',0)?.coordinateSystem;
    const grid = coordinateSystem?.getRect?.() || {x:8,y:26,width:Math.max(0,rect.width-62),height:chartLayout(state).mainHeight};
    const plot = {left:rect.left-hostRect.left+grid.x,top:rect.top-hostRect.top+grid.y,width:grid.width,height:grid.height};
    const step=plot.width/Math.max(1,state.end-state.start);
    return {daily,displayBars:bars,metadata,plot,visibleStart:state.start,visibleEnd:state.end,
      indexAt:x=>{const converted=coordinateSystem?main?.convertFromPixel?.({xAxisIndex:0},x-(rect.left-hostRect.left)):null;return finite(converted)===null?state.start+Math.floor((x-plot.left)/step):Number(converted);},
      pixelAt:index=>{const converted=coordinateSystem?main?.convertToPixel?.({xAxisIndex:0},index):null;return finite(converted)===null?plot.left+(index-state.start+.5)*step:Number(converted)+rect.left-hostRect.left;}};
  }
  function pageTheme() {
    const root = slot?.ownerDocument?.documentElement;
    const intlMarketColor = root?.dataset?.marketColor === 'intl';
    const marketPalette = { up: intlMarketColor ? DOWN : UP, down: intlMarketColor ? UP : DOWN };
    const fallback = { ...chartTheme(root && root.dataset?.theme !== 'dark' ? 'light' : 'dark'), ...marketPalette };
    try {
      const styles = view?.getComputedStyle?.(find('.asset-market-terminal') || slot); if (!styles) return fallback;
      return { ...fallback, ...Object.fromEntries([['text', '--text'], ['muted', '--muted'], ['grid', '--line'], ['surface', '--surface'], ['selected', '--selected']].map(([key, token]) => [key, styles.getPropertyValue(token).trim() || fallback[key]])) };
    } catch { log('theme'); return fallback; }
  }
  function cumulativeChip() {
    const history = historyFor(metadata);
    const version = history.canonical_version || history.canonicalVersion || history.version || metadata.canonicalVersion || datasetKey;
    const factor = history.factor_version || history.factorVersion || metadata.factorVersion || '';
    const key = JSON.stringify([identity, version, factor, state.selectedDate, adjustmentFor(metadata), state.chipSettings]);
    if (!chipCache.has(key)) {
      chipCache.set(key, canonicalChip(source === 'day' ? daily : [], state, metadata));
      if (chipCache.size > 24) chipCache.delete(chipCache.keys().next().value);
    }
    return chipCache.get(key);
  }
  function measureStageHeight() {
    if (!slot || !view) return null;
    if (!slot.ownerDocument?.body?.classList?.contains?.('rwb-asset-pinned-on')) return null;
    if (view.matchMedia?.('(max-width: 62rem)')?.matches) return null;
    const stage = find('.asset-kline-stage');
    if (!stage || typeof stage.getBoundingClientRect !== 'function') return null;
    const stageRect = stage.getBoundingClientRect();
    if (!stageRect || !(stageRect.height >= 360)) return null;
    const controlsEl = find('.asset-panel-controls');
    const controlsH = Math.round(controlsEl?.getBoundingClientRect?.().height || 30);
    return Math.max(320, Math.floor(stageRect.height - controlsH));
  }
  function syncStageHeight() {
    const nextHeight = measureStageHeight();
    if (nextHeight === state.stageHeight) return false;
    if (nextHeight !== null && state.stageHeight !== null && Math.abs(nextHeight - state.stageHeight) < 2) return false;
    state = { ...state, stageHeight: nextHeight };
    return true;
  }
  const isTimeshareMode = () => metadata.chartMode === 'timeshare';
  const currentTimesharePoint = () => {
    const tl = metadata.timeshareTimeline;
    if (!tl?.points?.length) return null;
    const idx = state.timeshareIndex >= 0 && state.timeshareIndex <= tl.lastValidIndex ? state.timeshareIndex : tl.lastValidIndex;
    return tl.points[idx] || tl.points.findLast?.(Boolean) || null;
  };
  function syncLabels() {
    if (reactMode) {
      emitViewModel();
      return;
    }
    const meta = find('[data-asset-chart-metadata]'); if (meta) meta.textContent = metadataLabel(metadata);
    const tsMode = isTimeshareMode();
    const chartLoadingEmpty = Boolean(metadata.chartLoading) && (tsMode ? !metadata.timeshareTimeline?.points?.length : !bars.length);
    const terminalEl = find('.asset-market-terminal');
    terminalEl?.classList?.toggle?.('is-chart-loading', chartLoadingEmpty);
    const chartSkel = find('[data-asset-chart-skel]');
    if (chartSkel) chartSkel.hidden = !chartLoadingEmpty;
    const chipSkel = find('[data-asset-chip-skel]');
    if (chipSkel) chipSkel.hidden = !chartLoadingEmpty;
    const activePeriod = metadata.activePeriod || state.period;
    const hideIntradayControls = tsMode || activePeriod === 'timeshare' || activePeriod === 'multiday';
    const tsPoint = tsMode ? currentTimesharePoint() : null;
    const bar = currentBar();
    const history = find('[data-asset-history]');
    if (history) {
      history.innerHTML = tsMode
        ? (chartLoadingEmpty ? readout(null, null, metadata) : timeshareReadout(tsPoint, metadata.timeshareTimeline, metadata))
        : readout(bar, bars[state.activeIndex - 1], metadata, state.period);
    }
    const overlay = find('[data-asset-overlay-label]');
    if (overlay) {
      overlay.hidden = chartLoadingEmpty;
      if (chartLoadingEmpty) {
        overlay.innerHTML = '';
      } else {
        let overlayHtml = tsMode ? timeshareOverlayReadout(tsPoint, metadata.timeshareTimeline, theme) : overlayReadout(bars[state.activeIndex], state, theme);
        if (!tsMode && !metadata.minute_k && metadata.benchmark?.bars?.length) {
          const proj = computeBenchmarkProjection(bars, metadata.benchmark.bars, state.start);
          const bRet = proj?.benchRetByIdx?.get(state.activeIndex);
          const aRet = proj?.assetRetByIdx?.get(state.activeIndex);
          const benchColor = theme?.mode === 'light' ? '#d97706' : '#f59e0b';
          const bLabel = metadata.benchmark.name || metadata.benchmark.symbol;
          if (finite(bRet) !== null) {
            const alpha = finite(aRet) !== null ? aRet - bRet : null;
            const bTxt = `${bRet >= 0 ? '+' : ''}${bRet.toFixed(2)}%`;
            const alphaTxt = alpha !== null ? ` · 超额 ${alpha >= 0 ? '+' : ''}${alpha.toFixed(2)}%` : '';
            overlayHtml += `<span style="--asset-series-color:${benchColor}">${e(bLabel)}: ${e(bTxt)}${e(alphaTxt)}</span>`;
          } else if (metadata.benchmark.loading) {
            overlayHtml += `<span style="--asset-series-color:${benchColor}">${e(bLabel)}: 加载中…</span>`;
          }
        }
        overlay.innerHTML = overlayHtml;
      }
    }
    const summary = find('[data-asset-range-summary]'); if (summary) summary.textContent = tsMode ? `${metadata.timeshareTimeline?.multiDay ? `${metadata.timeshareTimeline?.days || metadata.multidayCount || 5}日分时` : '当日分时'} · 共 ${metadata.timeshareTimeline?.points?.filter(Boolean).length || 0} 分钟` : `第 ${bars.length ? state.start + 1 : 0}–${state.end} 条 / 共 ${bars.length} 条`;
    const date = find('[data-asset-selected-date]'); if (date) {
      if (date.value !== state.selectedDate) date.value = state.selectedDate;
      const min = daily[0]?.date || ''; const max = daily.at(-1)?.date || '';
      if (date.min !== min) date.min = min;
      if (date.max !== max) date.max = max;
    }
    const cue = find('[data-asset-selection-cue]'); if (cue) cue.textContent = !tsMode && outside() ? `所选日 ${state.selectedDate} 在视区外` : '';
    const syncTightDropdown = (kind, { value, label, active = false, hidden = false, disabled = false }) => {
      const root = find(`[data-kline-dropdown="${kind}"]`);
      if (root) {
        root.hidden = hidden;
        root.classList?.toggle?.('is-active', active);
        if (hidden || disabled) setKlineDropdownOpen(kind, false);
        const trigger = root.querySelector?.(`[data-kline-dropdown-trigger="${kind}"]`);
        if (trigger) {
          trigger.disabled = disabled;
          trigger.classList?.toggle?.('is-active', active);
          const valEl = trigger.querySelector?.('[data-kline-dropdown-value]');
          if (valEl && valEl.textContent !== label) {
            valEl.textContent = label;
            valEl.classList?.remove?.('is-rolling');
            void valEl.offsetWidth;
            valEl.classList?.add?.('is-rolling');
          }
        }
        const valStr = String(value ?? '');
        for (const opt of root.querySelectorAll?.(`[data-kline-dropdown-option="${kind}"]`) || []) {
          const sel = opt.getAttribute?.('data-value') === valStr;
          opt.classList?.toggle?.('is-selected', sel);
          opt.setAttribute?.('aria-selected', sel ? 'true' : 'false');
        }
      }
    };
    const hideAdjustmentNow = Boolean(metadata.supportsAdjustment === false || (metadata.assetType && metadata.assetType !== 'stock') || hideIntradayControls);
    const disableAdjustmentNow = !metadata.canLoadHistory || busyHistory(metadata) || state.historyRequestPending;
    const adjustment = find('[data-asset-chart-adjustment]');
    if (adjustment) {
      adjustment.value = state.adjustment;
      adjustment.hidden = hideAdjustmentNow;
      adjustment.disabled = disableAdjustmentNow;
    }
    syncTightDropdown('adjustment', {
      value: state.adjustment,
      label: adjustmentLabel(state.adjustment),
      active: false,
      hidden: hideAdjustmentNow,
      disabled: disableAdjustmentNow,
    });
    const multidaySelect = find('[data-asset-chart-multiday]');
    const isMultiday = activePeriod === 'multiday';
    const targetMultiday = Math.max(1, Math.min(10, Math.round(Number(metadata.multidayCount)) || 1));
    const targetMultidayVal = String(targetMultiday);
    if (multidaySelect) {
      if (multidaySelect.value !== targetMultidayVal) multidaySelect.value = targetMultidayVal;
      multidaySelect.classList?.toggle?.('is-active', isMultiday);
    }
    syncTightDropdown('multiday', {
      value: targetMultidayVal,
      label: `${targetMultiday}日`,
      active: isMultiday,
      hidden: false,
      disabled: false,
    });
    const benchMenu = find('[data-asset-chart-benchmark]');
    if (benchMenu) {
      const targetBench = String(metadata.benchmark?.symbol || '');
      const targetName = String(metadata.benchmark?.name || targetBench || '');
      const loading = Boolean(metadata.benchmark?.loading);
      const hasBars = Boolean(metadata.benchmark?.bars?.length);
      const benchErr = String(metadata.benchmark?.error || '');
      const noDataSuffix = targetBench && !loading && !hasBars && benchErr ? ' (无数据)' : '';
      const hideBench = Boolean(hideIntradayControls || metadata.minute_k);
      benchMenu.hidden = hideBench;
      if (hideBench) setBenchmarkMenuOpen(false);
      const trigger = benchMenu.querySelector?.('[data-asset-benchmark-toggle]');
      if (trigger) {
        const nextTxt = targetBench ? `对比: ${targetName.slice(0, 6)}${loading ? '…' : noDataSuffix}` : '对比';
        if (trigger.textContent !== nextTxt) trigger.textContent = nextTxt;
        trigger.classList?.toggle?.('is-active', Boolean(targetBench));
      }
      for (const btn of benchMenu.querySelectorAll?.('[data-asset-benchmark-pick]') || []) {
        btn.classList?.toggle?.('is-active', btn.getAttribute?.('data-asset-benchmark-pick') === targetBench);
      }
      const foot = benchMenu.querySelector?.('[data-asset-benchmark-foot]');
      if (foot) foot.hidden = !targetBench;
      const curEl = benchMenu.querySelector?.('[data-asset-benchmark-cur]');
      if (curEl) curEl.textContent = targetBench ? `当前：${targetName}${noDataSuffix}` : '';
    }
    const annotateMenu = find('[data-asset-chart-annotate]');
    if (annotateMenu) {
      const isLine = metadata.chartMode === 'line';
      const hideMenu = Boolean(hideIntradayControls || isLine);
      annotateMenu.hidden = hideMenu;
      if (hideMenu) setAnnotateMenuOpen(false);
      const activeCount = KLINE_ANNOTATE_OPTIONS.reduce((n, item) => n + (metadata[item.metaKey] ? 1 : 0), 0);
      const trigger = annotateMenu.querySelector?.('[data-asset-annotate-toggle]');
      if (trigger) {
        const nextText = activeCount > 0 ? `标注 (${activeCount})` : '标注';
        if (trigger.textContent !== nextText) trigger.textContent = nextText;
        trigger.classList?.toggle?.('is-active', activeCount > 0);
      }
      for (const item of KLINE_ANNOTATE_OPTIONS) {
        const input = annotateMenu.querySelector?.(`[data-asset-annotate-item="${item.id}"]`);
        if (!input) continue;
        const checked = Boolean(metadata[item.metaKey]);
        const disabled = Boolean(
          metadata.minute_k && (item.id === 'platform_breakout' || item.id === 'event_markers' || item.id === 'morphology'),
        );
        if (input.checked !== checked) input.checked = checked;
        if (input.disabled !== disabled) input.disabled = disabled;
        const row = input.closest?.('.kline-annotate-item');
        row?.classList?.toggle?.('is-checked', checked);
        row?.classList?.toggle?.('is-disabled', disabled);
      }
    }
    const overlaySelect = find('[data-asset-chart-overlay]');
    const isLineModeNow = metadata.chartMode === 'line';
    if (overlaySelect) {
      if (overlaySelect.value !== state.overlay) overlaySelect.value = state.overlay;
      overlaySelect.hidden = hideIntradayControls;
    }
    syncTightDropdown('overlay', {
      value: state.overlay,
      label: overlayLabel(state.overlay, isLineModeNow),
      active: false,
      hidden: hideIntradayControls,
      disabled: false,
    });
    const overlayNoneOpt = find('[data-kline-dropdown-option="overlay"][data-value="none"]');
    if (overlayNoneOpt) {
      const noneLbl = isLineModeNow ? '纯走势' : '裸K';
      if (overlayNoneOpt.textContent !== noneLbl) overlayNoneOpt.textContent = noneLbl;
    }
    const intradayStatus = find('[data-asset-intraday-status]');
    if (intradayStatus) {
      const txt = metadata.intradayLoading ? '加载中…' : metadata.intradayError || '';
      intradayStatus.textContent = txt;
      intradayStatus.hidden = !txt;
    }
    const historySource = find('[data-asset-history-source]'); if (historySource) { historySource.value = state.historySource || metadata.historySource || 'tinysoft'; historySource.disabled = !metadata.canLoadHistory || busyHistory(metadata) || state.historyRequestPending; }
    const status = find('[data-asset-history-status]'); if (status) { status.textContent = historyStatus(state, metadata); status.hidden = !metadata.historyNotice && !busyHistory(metadata) && !state.historyRequestPending && !['failed', 'error', 'interrupted', 'cancelled', 'unknown'].includes(String(jobFor(metadata).status || jobFor(metadata).state || '')); }
    const pending = busyHistory(metadata) || state.historyRequestPending;
    for (const button of slot?.querySelectorAll('[data-asset-chart-action]') || []) {
      if (button.hasAttribute?.('data-kline-dropdown-option')) continue;
      const action = button.dataset.assetChartAction; if (action.startsWith('indicator-') || action.startsWith('panel-choose-') || action.startsWith('panel-toggle-')) continue; if (action.startsWith('panel-add-') || action.startsWith('panel-remove-')) {button.removeAttribute?.('aria-pressed');continue;} if (action.startsWith('chip-')) { if (action === 'chip-load') { button.disabled = busyHistory(metadata) || state.historyRequestPending || !canLoadChip(metadata); button.title = canLoadChip(metadata) ? '使用当前天软日线口径加载逐日换手率' : '当前日线来源未支持此筹码输入'; } continue; } let pressed = false;
      if (action.startsWith('overlay-')) pressed = state.overlay === action.slice(8);
      else if (action.startsWith('ma-')) pressed = state.enabledMA.includes(Number(action.slice(3)));
      else if (action.startsWith('period-')) { const period = action.slice(7); pressed = activePeriod === period; button.disabled = metadata.supportsIntraday ? false : source !== 'day' && source !== period; }
      else if (action.startsWith('panel-add-')) button.disabled = state.panels.includes(action.slice(10));
      else if (action === 'all') { pressed = state.showAll; button.disabled = pending || (state.historySource || metadata.historySource || 'tinysoft') !== 'tinysoft' || (!metadata.canLoadHistory && !completeHistory(metadata)); button.textContent = requiresHistoryRebuild(metadata) ? '重建全历史' : completeHistory(metadata) ? '全部已加载' : '全历史'; }
      else if (action === 'history-cancel') { button.hidden = !pending; button.disabled = String(jobFor(metadata).status || jobFor(metadata).state) === 'cancelling'; }
      else if (action === 'history-retry') { button.hidden = !retryableHistory(metadata); button.disabled = pending || !metadata.canLoadHistory; }
      else if (action === 'locate') button.hidden = tsMode || !outside();
      else if (action === 'pan-back') button.disabled = tsMode || (state.start === 0 && (!metadata.canLoadHistory || completeHistory(metadata) || (state.historySource || metadata.historySource || 'tinysoft') !== 'tinysoft'));
      else if (action === 'pan-forward') button.disabled = tsMode || state.end === bars.length;
      button.setAttribute('aria-pressed', String(pressed)); button.classList.toggle('active', pressed);
    }
    const layout = chartLayout(state);
    const headers = find('[data-asset-panel-headers]');
    if (headers) {
      headers.hidden = tsMode || chartLoadingEmpty;
      const headerKey = JSON.stringify([state.panels,state.activePanel,state.indicatorSettings,layout.mainHeight,layout.panelStep]);
      if (!tsMode && !chartLoadingEmpty && headers.dataset.headerKey !== headerKey) { headers.innerHTML = panelHeaders(state); headers.dataset.panels = state.panels.join(','); headers.dataset.headerKey = headerKey; }
    }
    if (!tsMode && !chartLoadingEmpty) {
      for (const id of state.panels) { const label = find(`[data-asset-panel-readout="${id}"]`); if (label) { label.innerHTML = panelReadout(id,bars[state.activeIndex],metadata,state,theme); } }
    }
    const resizer = find('[data-asset-main-resizer]');
    if (resizer) {
      resizer.hidden = tsMode || chartLoadingEmpty || !layout.panels.length;
      resizer.style.top = `${layout.top + layout.mainHeight}px`;
    }
    const priceZone = find('[data-asset-price-scale]');
    if (priceZone) {
      priceZone.hidden = tsMode;
      priceZone.style.top = `${layout.top}px`;
      priceZone.style.height = `${layout.mainHeight}px`;
      priceZone.classList?.toggle?.('is-scaled', Math.abs((finite(state.priceScale) || 1) - 1) > 0.01);
    }
    const panelControls = find('.asset-panel-controls');
    if (panelControls) panelControls.hidden = tsMode;
    const terminalLayout = find('.kline-terminal-layout');
    if (terminalLayout) terminalLayout.classList?.toggle?.('is-no-chips', Boolean(metadata.hideChipPanel));
    const chipPanelEl = find('.asset-chip-panel');
    if (chipPanelEl) chipPanelEl.hidden = Boolean(metadata.hideChipPanel);
    const strip = find('[data-asset-indicator-strip]'); if (strip) { const html = indicatorStrip(state); if (strip.dataset?.markup !== html) {strip.innerHTML=html;if(strip.dataset)strip.dataset.markup=html;} }
    const chart = find('[data-asset-echarts]'); if (chart) {
      chart.style.height = `${tsMode ? Math.max(320, Math.round(finite(state.stageHeight) ?? 420)) : layout.height}px`;
      if (chart.dataset) Object.assign(chart.dataset, { visibleStart: String(state.start), visibleEnd: String(state.end), visibleCount: String(state.end - state.start), activeIndex: String(state.activeIndex), selectedDate: state.selectedDate, selectedOutsideView: String(outside()), period: activePeriod, overlay: state.overlay, enabledMa: state.enabledMA.join(','), panels: state.panels.join(','), adjustment: state.adjustment });
    }
  }
  function alignChips() {
    const mainNode = find('[data-asset-echarts]'); const chipNode = find('[data-asset-chip-chart]'); const panel = find('.asset-chip-panel');
    if (!mainNode || !chipNode || !panel) return;
    // Read the resolved ECharts coordinate rectangle after layout/resize. Both
    // canvases use zero internal vertical padding, so equal prices share pixels.
    const rect = main?.getModel?.().getComponent?.('grid', 0)?.coordinateSystem?.getRect?.() || chartLayout(state).grid[0];
    const mainRect = mainNode.getBoundingClientRect(); const panelRect = panel.getBoundingClientRect();
    const narrow = view?.matchMedia?.('(max-width: 959px)')?.matches === true;
    const top = narrow ? 0 : mainRect.top + Number(rect.y ?? rect.top) - panelRect.top;
    panel.style.setProperty('--chip-plot-top', `${Math.max(0, top)}px`);
    panel.style.setProperty('--chip-plot-height', `${Number(rect.height)}px`);
    chipNode.style.height = `${narrow ? 190 : Number(rect.height)}px`;
    if (chipNode.dataset) Object.assign(chipNode.dataset, { plotTop: String(mainRect.top + Number(rect.y ?? rect.top)), plotHeight: String(rect.height), aligned: String(!narrow) });
  }
  function axisPatch(domain) {
    return [{ min: domain[0], max: domain[1] }, ...state.panels.map(id => panelDomain(id, bars, state))];
  }
  function flush() {
    frame = null; if (!slot) return;
    guarded('render', () => {
      if (syncStageHeight()) { needsFull = true; needsResize = true; }
      if (needsFull) theme = pageTheme();
      if (!reactMode) syncLabels();
      if (isTimeshareMode()) {
        const tsHeight = Math.max(320, Math.round(finite(state.stageHeight) ?? 420));
        if (needsResize || needsFull) main?.resize({ height: tsHeight });
        if (metadata.timeshareTimeline?.points?.length) {
          applying = true;
          try {
            if (needsFull) main?.setOption(buildTimeshareChartOption(metadata.timeshareTimeline, state, metadata, theme), true);
          } finally {
            applying = false;
          }
        } else if (needsFull) {
          main?.clear?.();
          chips?.clear?.();
        }
        if (reactMode) emitViewModel();
        else syncLabels();
        rangeController?.render();
        return;
      }
      if (!bars.length && metadata.chartLoading) {
        main?.clear?.();
        chips?.clear?.();
        if (reactMode) emitViewModel();
        else syncLabels();
        rangeController?.render();
        return;
      }
      if (needsResize || needsFull) main?.resize({ height: chartLayout(state).height });
      const domain = priceDomain(bars, state, metadata); const chip = cumulativeChip(); const markerKey = JSON.stringify([chip.status, chip.peak, chip.peakLower, chip.peakUpper, chip.settings?.showPeak]); applying = true;
      try { main?.setOption(needsFull ? buildMarketChartOption(bars, { ...state, domPanelHeaders: true }, metadata, theme, chip) : { ...(markerKey !== lastChipMarkers ? { series: [{ id: 'asset-kline-price', markLine: chipPeakLines(chip, theme) }] } : {}), legend: { selected: overlayLegendSelected(state) }, graphic: panelLabels(bars[state.activeIndex], theme, { ...state, domPanelHeaders: true }), yAxis: axisPatch(domain) }, needsFull); }
      finally { applying = false; }
      lastChipMarkers = markerKey;
      alignChips(); const chipNode = find('[data-asset-chip-chart]'); chips?.resize({ height: parseFloat(chipNode?.style.height) || 300 });
      let overlay = null;
      if (chip.status === 'ready' && state.chipSettings.overlayEnabled && !metadata.minute_k) {
        const cutoff = selectedDailyIndex() - state.chipSettings.overlayDays;
        if (cutoff >= 4) overlay = estimateChips(daily.slice(0, cutoff + 1), state.chipSettings, 180, { partialWindow: metadata.historyPaging === 'datahub' && !completeHistory(metadata) });
      }
      if (!reactMode) {
        const stats = find('[data-asset-chip-stats]'); if (stats) { const markup = chipStatistics(chip, state.chipTab); if (stats.dataset.chipMarkup !== markup) { stats.innerHTML = markup; stats.dataset.chipMarkup = markup; } }
        const windowLabel = find('[data-asset-chip-window]'); if (windowLabel) windowLabel.textContent = chip.startDate ? `${chip.startDate}–${chip.endDate} · 累计${chip.validBars}条有效日线` : source !== 'day' ? '缺少日线底稿，累计筹码不可用' : '暂无有效窗口';
        const tabs = find('[data-asset-chip-tabs]'); for (const button of tabs?.querySelectorAll('[aria-pressed]') || []) button.setAttribute('aria-pressed', String(button.dataset.assetChartAction === `chip-tab-${state.chipTab}`));
      }
      chips?.setOption(buildChipChartOption(chip, domain, library, theme, state.chipTab, overlay), true);
      if (!reactMode) {
        const note = find('.asset-chip-note'); if (note) note.textContent = `${metadata.minute_k ? '日线筹码截至所选分钟的前一交易日，未使用当日未来数据。' : ''}换手衰减估算，非实际持仓。${chip.status === 'ready' && chip.initialResidual > .01 ? `初始分布仍占 ${(chip.initialResidual * 100).toFixed(2)}%。` : ''}${state.chipSettings.overlayEnabled ? overlay?.status === 'ready' ? `历史叠加：${overlay.endDate}。` : '所选日期之前的历史不足，未绘制历史叠加。' : ''}`;
        syncLabels();
      } else {
        emitViewModel(chip, overlay);
      }
      rangeController?.render();
    });
    needsFull = needsResize = false;
  }
  function schedule(full = false, resize = false) {
    needsFull ||= full; needsResize ||= resize; if (!slot || frame !== null) return;
    if (view?.requestAnimationFrame) frame = view.requestAnimationFrame(flush); else flush();
  }
  function update(next, reason, full = false) {
    if (!Object.entries(next).some(([key, value]) => JSON.stringify(value) !== JSON.stringify(state[key]))) return false;
    state = { ...state, ...next }; if(next.indicatorSettings) bars=calculatePanelIndicators(bars,state.indicatorSettings); if (reactMode && !['select', 'leave', 'pan', 'zoom', 'price-scale', 'main-height'].includes(reason)) emitViewModel(); schedule(full); notify(reason); return true;
  }
  function hidePointer() {
    guarded('pointer_hide', () => { applying = true; try { main?.dispatchAction?.({ type: 'hideTip' }); main?.dispatchAction?.({ type: 'updateAxisPointer', currTrigger: 'leave' }); } finally { applying = false; } });
    if (isTimeshareMode()) {
      const latestIdx = metadata.timeshareTimeline?.lastValidIndex ?? -1;
      return update({ timeshareIndex: latestIdx, crosshairY: null, crosshairVisible: false }, 'leave');
    }
    if (metadata.resetToLatestOnLeave && bars.length) {
      const latestIndex = bars.length - 1;
      const latestDate = daily.at(-1)?.date || bars[latestIndex]?.source_end_date || bars[latestIndex]?.date || '';
      return update({ activeIndex: latestIndex, selectedDate: latestDate, crosshairY: null, crosshairVisible: false }, 'leave');
    }
    return update({ crosshairY: null, crosshairVisible: false }, 'leave');
  }
  function release() {
    rangeController?.dispose(); rangeController=null; rangeHost=null;
    closeIndicators(false);
    if (frame !== null) { guarded('cancel_frame', () => view?.cancelAnimationFrame?.(frame)); frame = null; }
    for (const [node, name, handler, options] of listeners.splice(0)) guarded('remove_listener', () => node.removeEventListener(name, handler, options));
    for (const [chart, name, handler] of chartListeners.splice(0)) guarded('remove_listener', () => chart.off(name, handler));
    for (const [zr, name, handler] of zrListeners.splice(0)) guarded('remove_listener', () => zr.off(name, handler));
    if (observer) guarded('observer_dispose', () => observer.disconnect()); observer = null;
    if (stageObserver) guarded('observer_dispose', () => stageObserver.disconnect()); stageObserver = null;
    if (main) guarded('dispose', () => main.dispose()); if (chips) guarded('dispose', () => chips.dispose());
    main = chips = null; slot = null; view = null; library = null; needsFull = needsResize = false; pointerBlocked = dragging = false; mainResizeDrag = null; priceScaleDrag = null;
    reactMode = false; reactHost = null; echartsMissing = false;
  }
  function requestHistory(action = 'load', scope = 'all', requestedAdjustment, requestedSource) {
    if (!metadata.canLoadHistory) return false;
    if (action !== 'cancel' && (busyHistory(metadata) || state.historyRequestPending)) return false;
    if (action === 'load' && scope === 'older' && !historyFor(metadata).canonical_version) scope = 'recent';
    let attemptAnchor = '';
    if (action === 'load' && scope === 'older') {
      if (completeHistory(metadata)) return false;
      attemptAnchor = `${identity}:${daily[0]?.date}:${historyFor(metadata).canonical_version || datasetKey}`;
      if (olderAnchor === attemptAnchor) return false; olderAnchor = attemptAnchor;
    }
    const previousTarget = jobFor(metadata).adjustment || lastHistoryAdjustment || state.adjustment;
    const adjustment = requestedAdjustment || (action === 'retry' || action === 'cancel' ? previousTarget : state.adjustment);
    const selectedSource = action === 'retry' || action === 'cancel' ? jobFor(metadata).source : requestedSource || state.historySource || metadata.historySource;
    if (action === 'load' && selectedSource && selectedSource !== 'tinysoft' && metadata.historyPaging !== 'datahub' && (scope !== 'recent' || adjustment !== 'none')) { log('history_source_scope'); return false; }
    if (action !== 'cancel') {
      lastHistoryScope = scope; lastHistoryAdjustment = adjustment;
      update({ historySource: selectedSource || state.historySource, historyRequestPending: true, historyViewAllRequested: scope === 'all', requestedAdjustment: adjustment === state.adjustment ? null : adjustment }, 'history');
    }
    const requestSerial = ++historyRequestSerial;
    const rejected = () => {
      if (requestSerial !== historyRequestSerial) return;
      if (attemptAnchor && olderAnchor === attemptAnchor) olderAnchor = '';
      update({ historyRequestPending: false, historyViewAllRequested: false, requestedAdjustment: null }, 'history_failed');
    };
    const result = guarded('history_request', () => onHistoryRequest({ action, scope, adjustment, ...(selectedSource ? { source: selectedSource } : {}), ...((action === 'retry' ? jobFor(metadata).include_chip_inputs === true : selectedSource === 'tinysoft') ? { includeChipInputs: true } : {}) }));
    if (result === false) { rejected(); return false; }
    if (result && typeof result.then === 'function') result.then(accepted => {
      if (requestSerial !== historyRequestSerial) return;
      if (accepted === false) { rejected(); return; }
      state = { ...state, historyRequestPending: false }; schedule();
    }, () => { if (requestSerial !== historyRequestSerial) return; log('history_request'); rejected(); });
    return true;
  }
  function reachedLeft(previousStart) { if (state.start === 0 && previousStart > 0) requestHistory('load', 'older'); }
  function initCharts() {
    const hasDrawable = bars.length > 0 || (isTimeshareMode() && (metadata.timeshareTimeline?.points?.length || 0) > 0);
    if (!slot || slot.isConnected === false || !hasDrawable) return;
    const mainNode = find('[data-asset-echarts]'); const chipNode = find('[data-asset-chip-chart]'); if (!mainNode) return;
    library = view?.echarts || globalThis.echarts;
    if (!library?.init) {
      echartsMissing = true;
      if (!reactMode) mainNode.textContent = '图表资源未加载，历史数据仍可读取。';
      else emitViewModel();
      log('library');
      return;
    }
    echartsMissing = false;
    if (main) {
      if (!chips && chipNode && !isTimeshareMode() && !metadata.hideChipPanel) {
        if (!reactMode) chipNode.textContent = '';
        chips = library.init(chipNode, null, { devicePixelRatio: view?.devicePixelRatio || 1 });
      }
      return;
    }
    if (!reactMode) { mainNode.textContent = ''; if (chipNode) chipNode.textContent = ''; }
    main = library.init(mainNode, null, { devicePixelRatio: view?.devicePixelRatio || 1 });
    chips = chipNode && !metadata.hideChipPanel ? library.init(chipNode, null, { devicePixelRatio: view?.devicePixelRatio || 1 }) : null;
    const on = (name, handler) => { const safe = event => guarded('interaction', () => handler(event)); main.on(name, safe); chartListeners.push([main, name, safe]); };
    on('click', params => {
      if (params?.componentType === 'markPoint' && params?.data?.eventTitles?.length && typeof onEventMarkerClick === 'function') {
        onEventMarkerClick(params.data);
      }
    });
    on('updateAxisPointer', event => {
      if (applying || pointerBlocked || dragging || event?.currTrigger === 'leave') return;
      const axis = event?.axesInfo?.find(item => item.axisDim === 'x'); if (!axis) return;
      if (isTimeshareMode()) {
        const tl = metadata.timeshareTimeline;
        if (!tl?.points?.length) return;
        const rawIdx = Number.isInteger(Number(axis.value)) ? Number(axis.value) : tl.labels.indexOf(String(axis.value));
        if (rawIdx >= 0) {
          const clamped = clamp(rawIdx, 0, Math.max(0, tl.lastValidIndex));
          if (state.timeshareIndex !== clamped) {
            state = { ...state, timeshareIndex: clamped };
            syncLabels();
          }
        }
        return;
      }
      const index = Number.isInteger(Number(axis.value)) ? Number(axis.value) : bars.findIndex(bar => bar.date === String(axis.value));
      if (index >= 0) select(clamp(index, state.start, state.end - 1), false, true);
    });
    on('dataZoom', event => {
      if (applying || !bars.length) return; pointerBlocked = true;
      const zoom = event?.batch?.[0] || event || {}; const count = bars.length;
      const index = (value, percent, fallback) => finite(value) !== null ? Math.round(Number(value)) : finite(percent) !== null ? Math.round(Number(percent) / 100 * Math.max(0, count - 1)) : fallback;
      const start = clamp(index(zoom.startValue, zoom.start, state.start), 0, count - 1); const end = clamp(index(zoom.endValue, zoom.end, state.end - 1) + 1, start + 1, count); const previousStart = state.start;
      update({ start, end, showAll: start === 0 && end === count, crosshairY: null }, 'zoom'); reachedLeft(previousStart);
    });
    const zr = main.getZr?.(); if (zr) {
      const leave = () => hidePointer(); zr.on('globalout', leave); zrListeners.push([zr, 'globalout', leave]);
      const choose = event => guarded('selection', () => { if(event?.event?.button===2)return; const point = [event.offsetX, event.offsetY]; const gridIndex=Array.from({length:state.panels.length+1},(_,i)=>i).find(i=>main.containPixel?.({gridIndex:i},point)!==false); if(gridIndex===undefined)return; if(gridIndex>0)update({activePanel:state.panels[gridIndex-1]},'panel-focus'); const value = main.convertFromPixel?.({ xAxisIndex: gridIndex }, point[0]); if (finite(value) !== null) select(Math.round(value), false, true); });
      zr.on('click', choose); zrListeners.push([zr, 'click', choose]);
      const gestures = { mousedown: event => { if(event?.event?.button===2)return; dragging = true; pointerBlocked = true; gestureStartX = finite(event?.offsetX); }, mouseup: () => { dragging = false; gestureStartX = null; }, mousemove: event => { if (!dragging && !event?.event?.buttons) pointerBlocked = false; else if (state.start === 0 && gestureStartX !== null && finite(event?.offsetX) !== null && event.offsetX - gestureStartX > 4) requestHistory('load', 'older'); }, mousewheel: () => { pointerBlocked = true; } };
      for (const [name, handler] of Object.entries(gestures)) { zr.on(name, handler); zrListeners.push([zr, name, handler]); }
    }
    if (view?.ResizeObserver) {
      observer = new view.ResizeObserver(() => schedule(false, true));
      observer.observe(mainNode);
      const stageNode = find('.asset-kline-stage');
      if (stageNode) {
        stageObserver = new view.ResizeObserver(() => {
          if (syncStageHeight()) schedule(true, true);
        });
        stageObserver.observe(stageNode);
      }
    }
    else if (view?.addEventListener) listen(view, 'resize', () => schedule(syncStageHeight(), true));
    return true;
  }
  function renderConfiguredChart(immediate = false) {
    const initialized = initCharts();
    // Embedded browsers can suspend animation frames while reporting a visible document.
    // Paint the first dataset immediately, then coalesce interaction updates as usual.
    if (main && (initialized || immediate)) {
      if (frame !== null) guarded('cancel_frame', () => view?.cancelAnimationFrame?.(frame));
      needsFull = needsResize = true;
      flush();
    } else schedule(true, true);
  }
  function configure(rows = [], key = '', nextMetadata = {}, preferences) {
    const result = guarded('configure', () => {
      const indicatorSettings = safeIndicatorSettings(preferences ? preferences.indicator_settings : state.indicatorSettings); const favorites = safeFavorites(preferences ? preferences.favorites : state.favorites);
      const nextIdentity = identityFor(nextMetadata || {}, key); const changedIdentity = identity !== nextIdentity;
      if (rawRows === rows && datasetKey === key && metadata === nextMetadata && !preferences) return getState();
      const previousBars = bars; const previous = state; const previousSource = source; const previousHistorySource = metadata.historySource; const previousMode = metadata.chartMode || ''; const previousActivePeriod = metadata.activePeriod || state.period; const changedRows = rawRows !== rows || datasetKey !== key;
      const rangeVersion = value => JSON.stringify([value.asset_history?.canonical_version,value.asset_history?.factor_version,value.canonicalVersion,value.factorVersion,adjustmentFor(value)]);
      const sameTimeshareStream = previousMode === 'timeshare' && (nextMetadata?.chartMode || '') === 'timeshare'
        && (metadata.activePeriod || '') === (nextMetadata?.activePeriod || '')
        && (metadata.multidayCount || 1) === (nextMetadata?.multidayCount || 1);
      if(changedIdentity || (!sameTimeshareStream && changedRows) || rangeVersion(metadata)!==rangeVersion(nextMetadata||{}))rangeController?.clear(false);
      rawRows = rows; identity = nextIdentity; datasetKey = key; metadata = nextMetadata || {}; source = sourceFrequency(metadata.frequency);
      daily = enrichMarketBars(rawRows, {timestamp: metadata.minute_k === true});
      const nextActivePeriod = metadata.activePeriod || '';
      const changedModeOrPeriod = previousMode !== (metadata.chartMode || '') || (nextActivePeriod && previousActivePeriod !== nextActivePeriod) || source !== previousSource;
      const period = changedIdentity || !previousBars.length || source !== previousSource
        ? (nextActivePeriod && ['day', 'week', 'month'].includes(nextActivePeriod) ? nextActivePeriod : source)
        : nextActivePeriod && ['day', 'week', 'month'].includes(nextActivePeriod)
          ? nextActivePeriod
          : source === 'day' ? state.period : source;
      bars = source === 'day' && ['week', 'month'].includes(period) ? aggregateMarketBars(daily, period) : daily;
      if (changedIdentity) {
        chipCache.clear(); olderAnchor = ''; lastHistoryAdjustment = null; historyRequestSerial++;
        state = { indicatorSettings, favorites, activePanel: panelsFor(preferences || previous).at(-1) || '', chipSettings: safeChipSettings(preferences ? preferences.chip_settings : previous.chipSettings), chipTab: previous.chipTab || 'statistics', historySource: metadata.historySource, overlay: 'ma', enabledMA: [...MA_PERIODS], panels: preferences ? panelsFor(preferences) : [...previous.panels], period, adjustment: adjustmentFor(metadata), requestedAdjustment: null, selectedDate: daily.at(-1)?.date || '', historyViewAllRequested: false, showAll: false, ...initialRange(bars.length, metadata.defaultVisibleBars), timeshareIndex: metadata.timeshareTimeline?.lastValidIndex ?? -1, crosshairY: null, crosshairVisible: false, historyRequestPending: false, stageHeight: previous.stageHeight ?? null, mainHeightRatio: previous.mainHeightRatio ?? readSavedMainRatio(), priceScale: 1 };
      } else {
        if (changedRows) chipCache.clear();
        const startDate = previousBars[previous.start]?.source_start_date || previousBars[previous.start]?.date;
        const endDate = previousBars[previous.end - 1]?.date;
        const resetViewport = (!previousBars.length && bars.length > 0) || changedModeOrPeriod;
        const start = resetViewport ? initialRange(bars.length, metadata.defaultVisibleBars).start : previous.showAll ? 0 : Math.max(0, nearestIndex(bars, startDate));
        const end = resetViewport ? bars.length : bars.length ? previous.showAll ? bars.length : Math.max(start + 1, nearestIndex(bars, endDate) + 1) : 0;
        const selectedDate = resetViewport ? (daily.at(-1)?.date || '') : (daily[actualDateIndex(daily, previous.selectedDate)]?.date || '');
        state = { ...previous, historySource: previousHistorySource !== metadata.historySource ? metadata.historySource : previous.historySource, period, selectedDate, start, end, timeshareIndex: metadata.timeshareTimeline?.lastValidIndex ?? -1, adjustment: adjustmentFor(metadata), historyRequestPending: busyHistory(metadata) ? previous.historyRequestPending : changedRows || ['completed', 'complete', 'succeeded', 'failed', 'error', 'cancelled', 'interrupted'].includes(String(jobFor(metadata).status || jobFor(metadata).state || '')) ? false : previous.historyRequestPending, crosshairY: null, crosshairVisible: false };
        if (preferences) { state.panels = panelsFor(preferences); state.chipSettings = safeChipSettings(preferences.chip_settings); }
        state.indicatorSettings=indicatorSettings; state.favorites=favorites;
        if (changedRows && adjustmentFor(metadata) === previous.requestedAdjustment) state.requestedAdjustment = null;
        if (changedRows && previous.historyViewAllRequested && completeHistory(metadata)) state = { ...state, start: 0, end: bars.length, showAll: true, historyViewAllRequested: false };
        if (['failed', 'error', 'cancelled', 'interrupted'].includes(String(jobFor(metadata).status || jobFor(metadata).state || ''))) {
          state.historyViewAllRequested = false; state.requestedAdjustment = null; olderAnchor = '';
        }
        state.activeIndex = selectedIndex(bars, state);
      }
      bars = calculatePanelIndicators(bars,state.indicatorSettings);
      if (!state.panels.includes(state.activePanel)) state.activePanel=state.panels.at(-1)||'';
      if (changedIdentity) closeIndicators(false);
      emitViewModel();
      if (slot && slot.isConnected !== false) renderConfiguredChart(changedIdentity || (!previousBars.length && bars.length > 0));
      return getState();
    });
    if (result === false) release(); return result;
  }
  function setPreferences(preferences = {}) { if (!Array.isArray(preferences.panels)) return false; return update({ panels: panelsFor(preferences), chipSettings: safeChipSettings(preferences.chip_settings), indicatorSettings:safeIndicatorSettings(preferences.indicator_settings), favorites:safeFavorites(preferences.favorites) }, 'preferences', true); }
  function select(index, reveal = true, pointer = false) {
    if (!bars.length || finite(index) === null) return false;
    const activeIndex = clamp(Math.round(index), 0, bars.length - 1); const selectedDate = bars[activeIndex].source_end_date || bars[activeIndex].date;
    const count = state.end - state.start; const start = reveal ? activeIndex < state.start ? activeIndex : activeIndex >= state.end ? Math.max(0, activeIndex - count + 1) : state.start : state.start;
    return update({ start, end: start + count, activeIndex, selectedDate, crosshairVisible: pointer }, 'select', start !== state.start);
  }
  function selectDate(date, reveal = false) {
    if (!daily.length || !/^\d{4}-\d{2}-\d{2}$/.test(String(date)) || !Number.isFinite(Date.parse(date)) || new Date(date).toISOString().slice(0, 10) !== date) return false;
    const selectedDate = daily[actualDateIndex(daily, date)].date; const activeIndex = nearestIndex(bars, selectedDate);
    const count = state.end - state.start; const start = reveal && (activeIndex < state.start || activeIndex >= state.end) ? clamp(activeIndex - Math.floor(count / 2), 0, bars.length - count) : state.start;
    return update({ selectedDate, activeIndex, start, end: start + count, crosshairVisible: false }, 'date', start !== state.start);
  }
  function pan(delta) {
    if (!bars.length || finite(delta) === null) return false;
    const count = state.end - state.start; const previousStart = state.start; const start = clamp(state.start + Math.round(delta), 0, bars.length - count); const end = start + count;
    const result = update({ start, end, showAll: start === 0 && end === bars.length }, 'pan', true);
    reachedLeft(previousStart); if (delta < 0 && previousStart === 0) requestHistory('load', 'older'); return result;
  }
  function zoom(factor) {
    if (!bars.length || finite(factor) === null || factor <= 0) return false;
    const count = clamp(Math.round((state.end - state.start) * factor), Math.min(10, bars.length), bars.length);
    const start = clamp(Math.round((state.start + state.end) / 2 - count / 2), 0, bars.length - count); const end = start + count; const previousStart = state.start;
    const result = update({ start, end, showAll: count === bars.length }, 'zoom', true); reachedLeft(previousStart); return result;
  }
  function reset() { hidePointer(); const { start, end } = initialRange(bars.length, metadata.defaultVisibleBars); return update({ start, end, historyViewAllRequested: false, showAll: false, crosshairY: null, crosshairVisible: false, priceScale: 1 }, 'reset', true); }
  function latest() { hidePointer(); return update({ ...initialRange(bars.length, metadata.defaultVisibleBars), selectedDate: daily.at(-1)?.date || '', historyViewAllRequested: false, showAll: false, crosshairY: null, crosshairVisible: false, priceScale: 1 }, 'reset', true); }
  function locate() { if (!bars.length) return false; const count = state.end - state.start; const start = clamp(state.activeIndex - Math.floor(count / 2), 0, bars.length - count); return update({ start, end: start + count }, 'locate', true); }
  function cancel() {
    dragging=false; gestureStartX=null; mainResizeDrag=null; priceScaleDrag=null;
    find('[data-asset-main-resizer]')?.classList?.remove?.('is-dragging');
    find('[data-asset-price-scale]')?.classList?.remove?.('is-dragging');
    if (frame !== null) { guarded('cancel_frame', () => view?.cancelAnimationFrame?.(frame)); frame = null; }
    hidePointer(); if (frame !== null) { guarded('cancel_frame', () => view?.cancelAnimationFrame?.(frame)); frame = null; }
    if (slot) flush(); else needsFull = needsResize = false; return true;
  }
  function changePeriod(period) {
    if (INTRADAY_PERIOD_SET.has(period) || /^multiday-\d+$/.test(period)) {
      if (metadata.supportsIntraday === false) return false;
      if (typeof onPeriodRequest === 'function') {
        guarded('period_request', () => onPeriodRequest(period));
        return true;
      }
      return false;
    }
    if (!['day', 'week', 'month'].includes(period)) return false;
    if (metadata.supportsIntraday && (isTimeshareMode() || INTRADAY_PERIOD_SET.has(metadata.activePeriod || '') || source !== 'day')) {
      if (typeof onPeriodRequest === 'function') {
        guarded('period_request', () => onPeriodRequest(period));
        return true;
      }
      return false;
    }
    if (source !== 'day' && source !== period) return false;
    const old = bars; const startDate = old[state.start]?.source_start_date || old[state.start]?.date; const endDate = old[state.end - 1]?.date;
    bars = calculatePanelIndicators(period === 'day' ? daily : aggregateMarketBars(daily, period), state.indicatorSettings);
    const start = state.showAll ? 0 : Math.max(0, nearestIndex(bars, startDate)); const end = bars.length ? Math.max(start + 1, state.showAll ? bars.length : nearestIndex(bars, endDate) + 1) : 0;
    if (typeof onPeriodRequest === 'function' && metadata.supportsIntraday) {
      guarded('period_request', () => onPeriodRequest(period));
    }
    return update({ period, start, end, activeIndex: nearestIndex(bars, state.selectedDate), crosshairVisible: false }, 'period', true);
  }
  function persistPanels(next = {}) {
    const panels = next.panels || state.panels;
    const changed = update({ ...next, panels, activePanel: next.activePanel ?? (panels.includes(state.activePanel) ? state.activePanel : panels.at(-1) || '') }, 'panels', true);
    if (changed) guarded('panels_change', () => typeof onIndicatorPreferencesChange === 'function'
      ? onIndicatorPreferencesChange({ panels:[...state.panels], favorites:[...state.favorites], indicator_settings:normalizeIndicatorSettings(state.indicatorSettings), ...(next.chipSettings ? { chip_settings: state.chipSettings } : {}) })
      : onPanelsChange([...state.panels]));
    return changed;
  }
  function applyChartPreset(presetId) {
    const presets = readStoredChartPresets();
    const record = presetId === 'default'
      ? { panels: [...DEFAULT_PANELS], favorites: [...DEFAULT_FAVORITES], indicator_settings: normalizeIndicatorSettings({}), chip_settings: normalizeChipSettings() }
      : presets.find(item => item.id === presetId)?.config || null;
    if (!record) return false;
    const panels = panelsFor({ panels: record.panels });
    const favorites = safeFavorites(record.favorites);
    const indicatorSettings = safeIndicatorSettings(record.indicator_settings);
    const chipSettings = record.chip_settings ? safeChipSettings(record.chip_settings) : null;
    if (chipSettings) chipCache.clear();
    const next = {
      panels,
      activePanel: panels.at(-1) || '',
      favorites,
      indicatorSettings,
      ...(chipSettings ? { chipSettings } : {}),
    };
    const changed = persistPanels(next);
    if (indicatorEditor) {
      indicatorEditor.panels = [...panels];
      indicatorEditor.favorites = [...favorites];
      indicatorEditor.settings = normalizeIndicatorSettings(indicatorSettings);
      indicatorEditor.presets = presets;
      indicatorEditor.addingPreset = false;
      indicatorEditor.presetName = '';
      renderIndicators();
    }
    return changed || true;
  }
  function closeIndicators(focus = true) {
    find('[data-asset-indicator-parameter-dialog]')?.close?.();
    find('[data-asset-indicator-manager]')?.close?.(); indicatorEditor=null;
    if (focus) find('[data-asset-echarts]')?.focus?.({preventScroll:true});
  }
  function renderIndicators(keepSearch = false) {
    const dialog=find('[data-asset-indicator-manager]'); if (!dialog || !indicatorEditor) return false;
    const input=dialog.querySelector('[data-asset-indicator-search]'); const cursor=input?.selectionStart;
    indicatorEditor.presets = readStoredChartPresets();
    dialog.innerHTML=indicatorManager(indicatorEditor);
    if (keepSearch) {const next=dialog.querySelector('[data-asset-indicator-search]');next?.focus?.({preventScroll:true});try {next?.setSelectionRange?.(cursor,cursor);} catch { /* Search inputs can omit text selection support. */ }}
    return true;
  }
  function openIndicators(mode='manage',anchor=state.activePanel) {
    indicatorEditor={mode,anchor,group:'全部',query:'',panels:[...state.panels],favorites:[...state.favorites],settings:normalizeIndicatorSettings(state.indicatorSettings),presets:readStoredChartPresets(),addingPreset:false,presetName:''};
    if (!renderIndicators()) return false;
    find('[data-asset-indicator-manager]')?.showModal?.(); return true;
  }
  function choosePanel(id,mode='replace',anchor=state.activePanel,draft=null) {
    if (!Object.hasOwn(PANEL_NAMES,id)) return false;
    let panels=[...state.panels];
    if (!panels.includes(id)) {
      const index=panels.indexOf(anchor);
      if (mode==='replace' && index>=0) panels.splice(index,1,id);
      else panels.splice(index<0?panels.length:index+1,0,id);
    }
    const next={panels,activePanel:id,...(draft?{favorites:[...draft.favorites],indicatorSettings:normalizeIndicatorSettings(draft.settings)}:{})};
    closeIndicators(); return persistPanels(next);
  }
  const modalOwnsEscape = event => event?.type==='keydown' && event.key==='Escape' && Boolean(event.target?.closest?.('dialog[open], [aria-modal="true"]') || slot?.ownerDocument?.activeElement?.closest?.('dialog[open], [aria-modal="true"]'));
  let benchmarkSearchTimer = null;
  let benchmarkSearchSeq = 0;
  let lastBenchmarkResults = [];
  function moveKlineDropdownGlider(menu, optionEl, instant = false) {
    if (!menu || !optionEl) return;
    const glider = menu.querySelector?.('[data-kline-dropdown-glider]');
    if (!glider) return;
    const w = optionEl.offsetWidth || 0;
    const h = optionEl.offsetHeight || 0;
    const x = (optionEl.offsetLeft || 0) - 4;
    const y = (optionEl.offsetTop || 0) - 4;
    if (!w || !h) return;
    if (instant) {
      glider.classList?.add?.('is-instant');
      glider.style.width = `${w}px`;
      glider.style.height = `${h}px`;
      glider.style.transform = `translate3d(${x}px, ${y}px, 0)`;
      glider.style.opacity = '1';
      view?.requestAnimationFrame?.(() => glider.classList?.remove?.('is-instant'));
    } else {
      glider.classList?.remove?.('is-instant');
      glider.style.width = `${w}px`;
      glider.style.height = `${h}px`;
      glider.style.transform = `translate3d(${x}px, ${y}px, 0)`;
      glider.style.opacity = '1';
    }
  }
  function closeKlineDropdowns(exceptKind = '') {
    for (const root of slot?.querySelectorAll?.('[data-kline-dropdown].is-open') || []) {
      const kind = root.getAttribute?.('data-kline-dropdown') || '';
      if (exceptKind && kind === exceptKind) continue;
      root.classList?.remove?.('is-open');
      const menu = root.querySelector?.('[data-kline-dropdown-menu]');
      menu?.setAttribute?.('aria-hidden', 'true');
      root.querySelector?.('[data-kline-dropdown-trigger]')?.setAttribute?.('aria-expanded', 'false');
    }
  }
  function setKlineDropdownOpen(kind, open) {
    const root = find(`[data-kline-dropdown="${kind}"]`);
    if (!root) return false;
    const menu = root.querySelector?.(`[data-kline-dropdown-menu="${kind}"]`);
    const trigger = root.querySelector?.(`[data-kline-dropdown-trigger="${kind}"]`);
    if (!menu || !trigger) return false;
    const next = Boolean(open) && !root.hidden && !trigger.disabled;
    if (next) {
      closeKlineDropdowns(kind);
      setBenchmarkMenuOpen(false);
      setAnnotateMenuOpen(false);
      const rect = trigger.getBoundingClientRect?.();
      const selected = menu.querySelector?.('.kline-tight-option.is-selected') || menu.querySelector?.('.kline-tight-option');
      if (rect && rect.width > 0) {
        const vw = view?.innerWidth || 1280;
        const vh = view?.innerHeight || 800;
        const gap = 4;
        menu.style.minWidth = `${Math.ceil(rect.width)}px`;
        const mRect = menu.getBoundingClientRect?.();
        let left = Math.round(rect.left);
        let top = Math.round(rect.bottom + gap);
        let above = false;
        if (mRect && mRect.width > 0) {
          if (left + mRect.width > vw - 8) left = Math.max(8, Math.round(vw - mRect.width - 8));
          if (left < 8) left = 8;
          if (top + mRect.height > vh - 8 && rect.top - gap - mRect.height >= 8) {
            top = Math.round(rect.top - gap - mRect.height);
            above = true;
          } else if (top + mRect.height > vh - 8) {
            top = Math.max(8, Math.round(vh - mRect.height - 8));
          }
        }
        menu.classList?.toggle?.('is-above', above);
        menu.style.left = `${left}px`;
        menu.style.top = `${top}px`;
        menu.style.transformOrigin = above ? 'bottom left' : 'top left';
      }
      if (selected) moveKlineDropdownGlider(menu, selected, true);
    }
    root.classList?.toggle?.('is-open', next);
    menu.setAttribute?.('aria-hidden', next ? 'false' : 'true');
    trigger.setAttribute?.('aria-expanded', String(next));
    return true;
  }
  function setAnnotateMenuOpen(open) {
    const menu = find('[data-asset-chart-annotate]');
    if (!menu) return false;
    const panel = menu.querySelector?.('[data-asset-annotate-panel]');
    const trigger = menu.querySelector?.('[data-asset-annotate-toggle]');
    const next = Boolean(open);
    if (next) {
      closeKlineDropdowns();
      setBenchmarkMenuOpen(false);
    }
    menu.classList?.toggle?.('is-open', next);
    panel?.setAttribute?.('aria-hidden', next ? 'false' : 'true');
    trigger?.setAttribute?.('aria-expanded', String(next));
    return true;
  }
  function setBenchmarkMenuOpen(open) {
    const menu = find('[data-asset-chart-benchmark]');
    if (!menu) return false;
    const panel = menu.querySelector?.('[data-asset-benchmark-panel]');
    const trigger = menu.querySelector?.('[data-asset-benchmark-toggle]');
    const next = Boolean(open);
    if (next) {
      closeKlineDropdowns();
      const ann = find('[data-asset-chart-annotate]');
      if (ann?.classList?.contains?.('is-open')) {
        ann.classList.remove('is-open');
        ann.querySelector?.('[data-asset-annotate-panel]')?.setAttribute?.('aria-hidden', 'true');
        ann.querySelector?.('[data-asset-annotate-toggle]')?.setAttribute?.('aria-expanded', 'false');
      }
    }
    menu.classList?.toggle?.('is-open', next);
    panel?.setAttribute?.('aria-hidden', next ? 'false' : 'true');
    trigger?.setAttribute?.('aria-expanded', String(next));
    if (next) {
      const input = menu.querySelector?.('[data-asset-benchmark-input]');
      if (input) {
        input.value = '';
        renderBenchmarkResults([], '');
        input.focus?.({ preventScroll: true });
      }
    }
    return true;
  }
  function renderBenchmarkResults(items = [], query = '', loading = false) {
    lastBenchmarkResults = Array.isArray(items) ? items : [];
    const resultsEl = find('[data-asset-benchmark-results]');
    const defaultsEl = find('[data-asset-benchmark-defaults]');
    const trimmed = String(query || '').trim();
    if (!resultsEl || !defaultsEl) return;
    if (!trimmed) {
      resultsEl.hidden = true;
      resultsEl.innerHTML = '';
      defaultsEl.hidden = false;
      return;
    }
    defaultsEl.hidden = true;
    resultsEl.hidden = false;
    if (loading && !lastBenchmarkResults.length) {
      resultsEl.innerHTML = '<div class="kline-compare-empty">搜索中…</div>';
      return;
    }
    if (!lastBenchmarkResults.length) {
      resultsEl.innerHTML = '<div class="kline-compare-empty">未找到匹配标的，可输入 6 位代码回车直达</div>';
      return;
    }
    const typeLbl = (t) => ({ stock: '个股', index: '指数', etf: 'ETF', fund: '基金', bond: '债券' })[t] || '';
    resultsEl.innerHTML = `<div class="kline-compare-list">${lastBenchmarkResults
      .slice(0, 8)
      .map((item) => {
        const badge = typeLbl(item.assetType);
        return `<button type="button" class="kline-compare-row" data-asset-benchmark-pick="${e(item.symbol)}" data-asset-benchmark-name="${e(item.name || item.symbol)}"><span class="kline-compare-row-name">${e(item.name || item.symbol)}${badge ? `<em class="kline-compare-tag">${e(badge)}</em>` : ''}</span><span class="kline-compare-row-code">${e(item.symbol)}</span></button>`;
      })
      .join('')}</div>`;
  }
  function triggerBenchmarkSearch(rawQuery) {
    const query = String(rawQuery || '').trim();
    if (benchmarkSearchTimer) {
      globalThis.clearTimeout?.(benchmarkSearchTimer);
      benchmarkSearchTimer = null;
    }
    const seq = ++benchmarkSearchSeq;
    if (!query) {
      renderBenchmarkResults([], '');
      return;
    }
    if (typeof onBenchmarkSearch !== 'function') {
      const q = query.toLowerCase();
      const hits = BENCHMARK_PRESETS
        .filter(([sym, lbl]) => sym.toLowerCase().includes(q) || lbl.toLowerCase().includes(q))
        .map(([symbol, name]) => ({ symbol, name, assetType: 'index' }));
      renderBenchmarkResults(hits, query);
      return;
    }
    renderBenchmarkResults([], query, true);
    benchmarkSearchTimer = globalThis.setTimeout?.(() => {
      benchmarkSearchTimer = null;
      Promise.resolve(guarded('benchmark_search', () => onBenchmarkSearch(query))).then((items) => {
        if (seq !== benchmarkSearchSeq) return;
        renderBenchmarkResults(Array.isArray(items) ? items : [], query, false);
      });
    }, 120);
  }
  function handle(event) {
    return guarded('interaction', () => {
      if (event?.assetChartHandled) return true;
      if (event?.type==='keydown' && event.key==='Escape') {
        const selector='[data-asset-indicator-manager], [data-asset-indicator-parameter-dialog]';
        const dialog=event.target?.closest?.(selector)||slot?.ownerDocument?.activeElement?.closest?.(selector);
        if(dialog?.open && (dialog===find('[data-asset-indicator-manager]')||dialog===find('[data-asset-indicator-parameter-dialog]'))) {
          // Owned dialogs cannot rely on the browser cancel default: the app
          // root also handles Escape. During composition leave the IME default
          // intact while keeping this event away from that root catchall.
          if(event.isComposing){event.stopPropagation?.();return true;}
          event.preventDefault?.();
          if(dialog===find('[data-asset-indicator-parameter-dialog]'))dialog.close?.();else closeIndicators();
          return true;
        }
      }
      if (modalOwnsEscape(event)) return false;
      if(rangeController?.handle(event))return true;
      if (event?.type === 'mouseleave' || event?.type === 'pointerleave') return hidePointer();
      if (event?.type === 'input' && event.target?.matches?.('[data-asset-benchmark-input]')) {
        triggerBenchmarkSearch(event.target.value);
        return true;
      }
      if (event?.type === 'input' && event.target?.matches?.('[data-asset-indicator-search]') && indicatorEditor) {
        indicatorEditor.query=event.target.value; return renderIndicators(true);
      }
      if (event?.type === 'cancel' && event.target?.matches?.('[data-asset-indicator-manager]')) { event.preventDefault?.(); closeIndicators(); return true; }
      if (event?.type === 'cancel' && event.target?.matches?.('[data-asset-indicator-parameter-dialog]')) { event.preventDefault?.(); event.target.close(); return true; }
      if (event?.type === 'submit' && event.target?.matches?.('[data-asset-preset-save-form]') && indicatorEditor) {
        event.preventDefault();
        const input = event.target.querySelector('input[name="preset_name"]');
        const trimmed = String(input?.value || '').trim().slice(0, 20);
        if (!trimmed) return true;
        const existing = readStoredChartPresets();
        const snapshot = {
          panels: [...(indicatorEditor.panels || state.panels)],
          favorites: [...(indicatorEditor.favorites || state.favorites)],
          indicator_settings: normalizeIndicatorSettings(indicatorEditor.settings || state.indicatorSettings),
          chip_settings: safeChipSettings(state.chipSettings),
        };
        const same = existing.find(item => item.name === trimmed);
        const nextPresets = same
          ? existing.map(item => (item.id === same.id ? { ...item, config: snapshot } : item))
          : [...existing, { id: `preset-${Date.now()}`, name: trimmed, config: snapshot }].slice(0, 8);
        writeStoredChartPresets(nextPresets);
        indicatorEditor.addingPreset = false;
        indicatorEditor.presetName = '';
        indicatorEditor.presets = nextPresets;
        syncLabels();
        return renderIndicators();
      }
      if (event?.type === 'submit' && event.target?.matches?.('[data-asset-indicator-parameters]') && indicatorEditor) {
        event.preventDefault();
        try {
          const data=new view.FormData(event.target); const id=data.get('indicator_id'); if (!Object.hasOwn(INDICATOR_RULES,id)) throw new Error('invalid');
          const keys=Object.keys(INDICATOR_RULES[id]).filter(key=>!(id==='rsi'&&key==='period'));
          const parameters=Object.fromEntries(keys.map(key=>{const value=String(data.get(key)??'').trim();if (!value) throw new Error('empty');return [key,Number(value)];}));
          if (id==='rsi' && indicatorEditor.settings?.rsi?.period) parameters.period=indicatorEditor.settings.rsi.period;
          indicatorEditor.settings=normalizeIndicatorSettings({...indicatorEditor.settings,[id]:parameters});
          find('[data-asset-indicator-parameter-dialog]')?.close(); renderIndicators();
        } catch {const error=event.target.querySelector('[data-asset-indicator-parameter-error]');if(error){error.hidden=false;error.textContent='请检查参数范围和周期顺序。';}log('indicator_parameters');}
        return true;
      }
      if (event?.type === 'change') {
        if (event.target?.matches?.('[data-asset-history-source]')) {
          const selected = event.target.value; if (!['auto', 'tinysoft', 'wind', 'akshare', 'baostock'].includes(selected) || !metadata.canLoadHistory || busyHistory(metadata) || state.historyRequestPending) return false;
          state = { ...state, historySource: selected };
          return requestHistory('load', 'recent', 'none', selected);
        }
        if (event.target?.matches?.('[data-asset-selected-date]')) return selectDate(event.target.value);
        if (event.target?.matches?.('[data-asset-chart-multiday]')) {
          const days = Number(event.target.value);
          if (!Number.isInteger(days) || days < 1 || days > 10) return false;
          return changePeriod(`multiday-${days}`);
        }
        if (event.target?.matches?.('[data-asset-annotate-item]')) {
          const id = String(event.target.getAttribute('data-asset-annotate-item') || '');
          const checked = Boolean(event.target.checked);
          if (id && typeof onOverlayToggle === 'function') {
            guarded('overlay_toggle', () => onOverlayToggle(id, checked));
            return true;
          }
          return false;
        }
        if (event.target?.matches?.('[data-asset-chart-benchmark]')) {
          if (typeof onBenchmarkChange === 'function') {
            guarded('benchmark', () => onBenchmarkChange(String(event.target.value || '')));
            return true;
          }
          return false;
        }
        if (event.target?.matches?.('[data-asset-chart-overlay]')) {
          const ov = String(event.target.value || '');
          if (!['ma', 'boll', 'none'].includes(ov)) return false;
          return update({ overlay: ov }, 'overlay', false);
        }
        if (event.target?.matches?.('[data-asset-chart-adjustment]')) {
          const adjustment = event.target.value; if (!['none', 'qfq', 'hfq'].includes(adjustment) || !metadata.canLoadHistory || busyHistory(metadata) || state.historyRequestPending) return false;
          if (adjustment === state.adjustment) return false;
          return requestHistory('load', completeHistory(metadata) ? 'all' : 'recent', adjustment, adjustment === 'none' ? state.historySource || metadata.historySource : 'tinysoft');
        }
      }
      if (event?.type === 'submit' && event.target?.matches?.('[data-asset-chip-settings-form]')) {
        event.preventDefault();
        const form = event.target;
        try {
          const data = new view.FormData(form); const value = key => { const text = String(data.get(key) ?? '').trim(); if (!text) throw new Error('empty'); return Number(text); };
          const settings = normalizeChipSettings({ algorithm: data.get('algorithm'), decay: value('decay'), peakUpperPct: value('peakUpperPct'), peakLowerPct: value('peakLowerPct'), ageShort: value('ageShort'), ageMiddle: value('ageMiddle'), ageLong: value('ageLong'), overlayDays: value('overlayDays'), showPeak: data.has('showPeak'), overlayEnabled: data.has('overlayEnabled'), visibleAges: ['long', 'middle', 'short', 'ultra'].filter(id => data.has(`age-${id}`)) });
          chipCache.clear(); update({ chipSettings: settings }, 'chip-settings', true); find('[data-asset-chip-settings]')?.close();
          guarded('chip_preferences', () => onChipSettingsChange(settings));
        } catch { const message = form.querySelector('[data-chip-settings-error]'); if (message) { message.hidden = false; message.textContent = '请检查数值范围，并保持短线起点＜中线起点＜长线起点。'; } log('chip_settings'); }
        return true;
      }
      if (event?.type === 'click') {
        const tightTrigger = event.target?.closest?.('[data-kline-dropdown-trigger]');
        if (tightTrigger) {
          event.preventDefault?.();
          const kind = String(tightTrigger.getAttribute?.('data-kline-dropdown-trigger') || '');
          const root = tightTrigger.closest?.('[data-kline-dropdown]');
          setKlineDropdownOpen(kind, !root?.classList?.contains?.('is-open'));
          return true;
        }
        const tightOption = event.target?.closest?.('[data-kline-dropdown-option]');
        if (tightOption) {
          event.preventDefault?.();
          const kind = String(tightOption.getAttribute?.('data-kline-dropdown-option') || '');
          const val = String(tightOption.getAttribute?.('data-value') || '');
          closeKlineDropdowns();
          if (kind === 'multiday') {
            const days = Number(val);
            if (!Number.isInteger(days) || days < 1 || days > 10) return false;
            const hiddenSel = find('[data-asset-chart-multiday]');
            if (hiddenSel) hiddenSel.value = String(days);
            const valEl = find('[data-kline-dropdown="multiday"] [data-kline-dropdown-value]');
            if (valEl && valEl.textContent !== `${days}日`) {
              valEl.textContent = `${days}日`;
              valEl.classList?.remove?.('is-rolling');
              void valEl.offsetWidth;
              valEl.classList?.add?.('is-rolling');
            }
            return changePeriod(`multiday-${days}`);
          }
          if (kind === 'overlay') {
            if (!['ma', 'boll', 'none'].includes(val)) return false;
            const hiddenSel = find('[data-asset-chart-overlay]');
            if (hiddenSel) hiddenSel.value = val;
            return update({ overlay: val }, 'overlay', false);
          }
          if (kind === 'adjustment') {
            if (!['none', 'qfq', 'hfq'].includes(val) || !metadata.canLoadHistory || busyHistory(metadata) || state.historyRequestPending) return false;
            if (val === state.adjustment) return true;
            const hiddenSel = find('[data-asset-chart-adjustment]');
            if (hiddenSel) hiddenSel.value = val;
            return requestHistory('load', completeHistory(metadata) ? 'all' : 'recent', val, val === 'none' ? state.historySource || metadata.historySource : 'tinysoft');
          }
          return true;
        }
        if (find('[data-kline-dropdown].is-open') && !event.target?.closest?.('[data-kline-dropdown]')) {
          closeKlineDropdowns();
        }
        const benchmarkToggle = event.target?.closest?.('[data-asset-benchmark-toggle]');
        if (benchmarkToggle) {
          event.preventDefault?.();
          const menu = benchmarkToggle.closest?.('[data-asset-chart-benchmark]');
          setBenchmarkMenuOpen(!menu?.classList?.contains?.('is-open'));
          return true;
        }
        const benchmarkPick = event.target?.closest?.('[data-asset-benchmark-pick]');
        if (benchmarkPick) {
          event.preventDefault?.();
          const sym = String(benchmarkPick.getAttribute?.('data-asset-benchmark-pick') || '');
          const name = String(benchmarkPick.getAttribute?.('data-asset-benchmark-name') || '');
          setBenchmarkMenuOpen(false);
          if (sym && typeof onBenchmarkChange === 'function') {
            guarded('benchmark', () => onBenchmarkChange(sym, name));
          }
          return true;
        }
        if (event.target?.closest?.('[data-asset-benchmark-clear]')) {
          event.preventDefault?.();
          setBenchmarkMenuOpen(false);
          if (typeof onBenchmarkChange === 'function') {
            guarded('benchmark', () => onBenchmarkChange('', ''));
          }
          return true;
        }
        if (event.target?.closest?.('[data-asset-benchmark-panel]')) {
          return false;
        }
        if (find('[data-asset-chart-benchmark].is-open')) {
          setBenchmarkMenuOpen(false);
        }
        const annotateToggle = event.target?.closest?.('[data-asset-annotate-toggle]');
        if (annotateToggle) {
          event.preventDefault?.();
          const menu = annotateToggle.closest?.('[data-asset-chart-annotate]');
          const isOpen = Boolean(menu?.classList?.contains?.('is-open'));
          setAnnotateMenuOpen(!isOpen);
          return true;
        }
        const annotateBulk = event.target?.closest?.('[data-asset-annotate-bulk]');
        if (annotateBulk) {
          event.preventDefault?.();
          const mode = annotateBulk.getAttribute?.('data-asset-annotate-bulk');
          if (typeof onOverlayToggle === 'function') {
            guarded('overlay_toggle', () => onOverlayToggle('__all__', mode === 'all'));
            return true;
          }
          return false;
        }
        if (event.target?.closest?.('[data-asset-annotate-panel]')) {
          return false;
        }
        if (find('[data-asset-chart-annotate].is-open')) {
          setAnnotateMenuOpen(false);
        }
        const group=event.target?.closest?.('[data-asset-indicator-group]');
        if (group && indicatorEditor) {indicatorEditor.group=group.dataset.assetIndicatorGroup;return renderIndicators();}
        const button = event.target?.closest?.('[data-asset-chart-action]'); if (!button || button.disabled) return false; const action = button.dataset.assetChartAction;
        if (action === 'open-f9') { guarded('open_f9', () => onOpenF9()); return true; }
        if(action==='range-open') {const menu=button.closest?.('.asset-more-menu');if(menu)menu.open=false;return rangeController?.open()||false;}
        if (action.startsWith('indicator-preset-')) {
          const rest = action.slice(17);
          if (rest === 'open-save' && indicatorEditor) {
            indicatorEditor.addingPreset = true;
            indicatorEditor.presetName = '';
            renderIndicators();
            find('[data-asset-preset-save-form] input')?.focus?.({ preventScroll: true });
            return true;
          }
          if (rest === 'cancel-save' && indicatorEditor) {
            indicatorEditor.addingPreset = false;
            indicatorEditor.presetName = '';
            return renderIndicators();
          }
          return applyChartPreset(rest);
        }
        if (action === 'indicator-manager' || action === 'indicator-add') return openIndicators(action==='indicator-add'?'add':'manage');
        if (action.startsWith('indicator-add-after-')) return openIndicators('add',action.slice(20));
        if (action.startsWith('indicator-replace-')) return openIndicators('replace',action.slice(18));
        if (action.startsWith('panel-choose-')) return choosePanel(action.slice(13));
        if (action.startsWith('panel-toggle-')) {
          const id = action.slice(13);
          if (!Object.hasOwn(PANEL_NAMES, id)) return false;
          const exists = state.panels.includes(id);
          const panels = exists ? state.panels.filter(value => value !== id) : [...state.panels, id];
          return persistPanels({ panels, activePanel: exists ? panels.at(-1) || '' : id });
        }
        if (action==='indicator-cancel') {closeIndicators();return true;}
        if (action==='indicator-parameters-cancel') {find('[data-asset-indicator-parameter-dialog]')?.close();return true;}
        if (indicatorEditor && action.startsWith('indicator-')) {
          const draft=indicatorEditor;
          if (action==='indicator-save') {const next={panels:[...(draft.panels||state.panels)],favorites:[...draft.favorites],indicatorSettings:normalizeIndicatorSettings(draft.settings)};closeIndicators();return persistPanels(next);}
          if (action==='indicator-default') {
            draft.panels=[...DEFAULT_PANELS];
            draft.favorites=[...DEFAULT_FAVORITES];
            draft.settings=normalizeIndicatorSettings();
            persistPanels({panels:[...draft.panels],activePanel:draft.panels.at(-1)||'',favorites:[...draft.favorites],indicatorSettings:normalizeIndicatorSettings(draft.settings)});
            return renderIndicators();
          }
          if (action.startsWith('indicator-remove-panel-')) {
            const id=action.slice(23);
            if(!Object.hasOwn(PANEL_NAMES,id))return false;
            draft.panels=(draft.panels||state.panels).filter(value=>value!==id);
            persistPanels({panels:[...draft.panels],activePanel:draft.panels.at(-1)||''});
            return renderIndicators();
          }
          if (action.startsWith('indicator-select-')) {
            const id=action.slice(17);
            if(!Object.hasOwn(PANEL_NAMES,id))return false;
            if (draft.mode==='replace') return choosePanel(id,'replace',draft.anchor,draft);
            const panels=[...(draft.panels||state.panels)];
            if (!panels.includes(id)) {
              const index=panels.indexOf(draft.anchor);
              panels.splice(index<0?panels.length:index+1,0,id);
              draft.panels=panels;
              draft.anchor=id;
              persistPanels({panels:[...panels],activePanel:id,favorites:[...draft.favorites],indicatorSettings:normalizeIndicatorSettings(draft.settings)});
            }
            return renderIndicators();
          }
          if (action.startsWith('indicator-parameters-')) {const id=action.slice(21);if(!Object.hasOwn(PANEL_NAMES,id))return false;const dialog=find('[data-asset-indicator-parameter-dialog]');if(dialog){dialog.innerHTML=indicatorParameterForm(id,draft.settings);dialog.showModal();}return true;}
          if (action.startsWith('indicator-favorite-')) {const id=action.slice(19);if(!Object.hasOwn(PANEL_NAMES,id))return false;draft.favorites=draft.favorites.includes(id)?draft.favorites.filter(value=>value!==id):[...draft.favorites,id];return renderIndicators();}
          const reorder=/^indicator-(up|down)-(.+)$/.exec(action);
          if(reorder){const index=draft.favorites.indexOf(reorder[2]);const other=index+(reorder[1]==='up'?-1:1);if(index>=0&&other>=0&&other<draft.favorites.length)[draft.favorites[index],draft.favorites[other]]=[draft.favorites[other],draft.favorites[index]];return renderIndicators();}
        }
        if (action === 'chip-tab-statistics' || action === 'chip-tab-age') return update({ chipTab: action.slice(9) }, 'chip-tab', true);
        if (action === 'chip-settings-open') { const dialog = find('[data-asset-chip-settings]'); if (dialog) { dialog.innerHTML = chipSettingsForm(state.chipSettings); dialog.showModal(); } return true; }
        if (action === 'chip-settings-cancel') { find('[data-asset-chip-settings]')?.close(); return true; }
        if (action === 'chip-settings-default') { const dialog = find('[data-asset-chip-settings]'); if (dialog) dialog.innerHTML = chipSettingsForm(normalizeChipSettings()); return true; }
        if (action === 'chip-load') return canLoadChip(metadata) && requestHistory('load', completeHistory(metadata) ? 'all' : 'recent', state.adjustment, 'tinysoft');
        if (['overlay-ma', 'overlay-boll', 'overlay-none'].includes(action)) return update({ overlay: action.slice(8) }, 'overlay', false);
        if (/^ma-(5|10|20|60|120|250)$/.test(action)) { const period = Number(action.slice(3)); return update({ enabledMA: state.enabledMA.includes(period) ? state.enabledMA.filter(value => value !== period) : MA_PERIODS.filter(value => value === period || state.enabledMA.includes(value)) }, 'ma', false); }
        if (action.startsWith('panel-add-') || action.startsWith('panel-remove-')) {
          const add = action.startsWith('panel-add-'); const id = action.slice(add ? 10 : 13); if (!Object.hasOwn(PANEL_NAMES, id) || add === state.panels.includes(id)) return false;
          const panels = add ? [...state.panels, id] : state.panels.filter(value => value !== id);
          return persistPanels({panels,activePanel:add?id:panels.at(-1)||''});
        }
        if (action.startsWith('period-')) return changePeriod(action.slice(7));
        if (action === 'all') {
          if (completeHistory(metadata) && !requiresHistoryRebuild(metadata)) return update({ start: 0, end: bars.length, showAll: true }, 'all', true);
          return requestHistory('load', 'all');
        }
        if (action === 'history-cancel') return requestHistory('cancel', jobFor(metadata).scope || lastHistoryScope);
        if (action === 'history-retry') return retryableHistory(metadata) && requestHistory('retry', jobFor(metadata).scope || lastHistoryScope);
        if (action === 'date-prev' || action === 'date-next') return selectDate(daily[clamp(selectedDailyIndex() + (action === 'date-prev' ? -1 : 1), 0, daily.length - 1)]?.date);
        if (action === 'latest') return latest(); if (action === 'reset') return reset(); if (action === 'locate') return locate();
        if (action === 'zoom-in') return zoom(.75); if (action === 'zoom-out') return zoom(1.4);
        if (action === 'pan-back') return pan(-Math.max(1, Math.round((state.end - state.start) / 4))); if (action === 'pan-forward') return pan(Math.max(1, Math.round((state.end - state.start) / 4))); return false;
      }
      if (event?.type === 'keydown' && !event.altKey && !event.ctrlKey && !event.metaKey) {
        if (event.key === 'Escape') {
          const openTight = find('[data-kline-dropdown].is-open');
          if (openTight) {
            event.preventDefault?.();
            const trigger = openTight.querySelector?.('[data-kline-dropdown-trigger]');
            closeKlineDropdowns();
            trigger?.focus?.({ preventScroll: true });
            return true;
          }
        }
        if (event.target?.matches?.('[data-asset-benchmark-input]')) {
          if (event.key === 'Escape') {
            event.preventDefault?.();
            setBenchmarkMenuOpen(false);
            find('[data-asset-benchmark-toggle]')?.focus?.();
            return true;
          }
          if (event.key === 'Enter') {
            event.preventDefault?.();
            const top = lastBenchmarkResults[0];
            const raw = String(event.target.value || '').trim();
            const sym = top?.symbol || raw;
            const name = top?.name || '';
            if (sym && typeof onBenchmarkChange === 'function') {
              setBenchmarkMenuOpen(false);
              guarded('benchmark', () => onBenchmarkChange(sym, name));
            }
            return true;
          }
          return false;
        }
        if (!event.target?.closest?.('[data-asset-chart]')) return false;
        let handled = true;
        if (event.key === 'ArrowLeft') select(state.activeIndex - 1); else if (event.key === 'ArrowRight') select(state.activeIndex + 1); else if (event.key === 'Home') select(0); else if (event.key === 'End') select(bars.length - 1); else if (['+', '='].includes(event.key)) zoom(.75); else if (['-', '−', '_'].includes(event.key)) zoom(1.4); else if (event.key === 'Escape') hidePointer(); else handled = false;
        if (handled) event.preventDefault?.(); return handled;
      }
      return false;
    });
  }
  function listen(node, name, handler, options) { node.addEventListener(name, handler, options); listeners.push([node, name, handler, options]); }
  function mount(nextSlot) {
    if (nextSlot && (nextSlot.matches?.('[data-rwb-react-chart="true"]') || nextSlot.querySelector?.('[data-rwb-react-chart="true"]'))) {
      return true;
    }
    const preservedRange=nextSlot===slot?rangeController?.getState():null;
    release(); if (!nextSlot) return false; slot = nextSlot; view = slot.ownerDocument?.defaultView || (typeof window === 'undefined' ? null : window);
    const result = guarded('mount', () => {
      const rangeLayer='<div class="asset-range-layer" data-asset-range-layer hidden><div class="asset-range-selection" data-asset-range-selection hidden></div><section class="asset-range-card" data-asset-range-card role="region" aria-label="区间统计" hidden></section></div>';
      slot.innerHTML = renderMarketTerminal(rawRows, state, metadata).replace('<div class="asset-panel-controls">',`${rangeLayer}<div class="asset-panel-controls">`);
      rangeHost=find('.asset-kline-stage')||slot;
      rangeController=createRangeController({host:rangeHost,getContext:rangeContext,onAnalyzeRange,logger});
      const capture=event=>rangeController?.capture(event);
      for(const name of ['pointerdown','mousedown','contextmenu','click','lostpointercapture'])listen(slot,name,capture,true);
      for(const name of ['pointermove','mousemove','pointerup','mouseup','pointercancel','blur','contextmenu'])if(view?.addEventListener)listen(view,name,capture,true);
      if(view?.addEventListener)listen(view,'keydown',event=>{if(event.key==='Escape'&&!modalOwnsEscape(event))rangeController?.handle(event);},true);
      for(const name of ['resize','scroll'])if(view?.addEventListener)listen(view,name,()=>rangeController?.render(),true);
      if(metadata.minute_k && view?.addEventListener) {
        for(const name of ['blur','pointerup','pointercancel'])listen(view,name,()=>{if(find('[data-asset-echarts]')?.getBoundingClientRect?.().width>0)cancel();});
      }
      let lastVerticalTap = { kind: '', time: 0, y: 0 };
      const resetMainHeight = () => {
        mainResizeDrag = null;
        find('[data-asset-main-resizer]')?.classList?.remove?.('is-dragging');
        saveMainRatio(null);
        update({ mainHeightRatio: null }, 'resize-main-reset', true);
      };
      const resetPriceScale = () => {
        priceScaleDrag = null;
        find('[data-asset-price-scale]')?.classList?.remove?.('is-dragging');
        update({ priceScale: 1 }, 'price-scale-reset', false);
      };
      const startVerticalControl = (event) => {
        if (event.button && event.button !== 0) return;
        const now = Date.now();
        const y = Number(event.clientY) || 0;
        const resizerHit = event.target?.closest?.('[data-asset-main-resizer]');
        if (resizerHit) {
          event.stopPropagation?.();
          if ((event.detail || 0) >= 2 || (lastVerticalTap.kind === 'main' && now - lastVerticalTap.time <= 350 && Math.abs(y - lastVerticalTap.y) <= 8)) {
            lastVerticalTap = { kind: '', time: 0, y: 0 };
            resetMainHeight();
            return;
          }
          lastVerticalTap = { kind: 'main', time: now, y };
          const layoutNow = chartLayout(state);
          const usable = Math.max(200, (finite(state.stageHeight) ?? layoutNow.height) - layoutNow.top - (layoutNow.bottomReserve || 50));
          mainResizeDrag = { startY: y, startMain: layoutNow.mainHeight, usable, el: resizerHit, moved: false };
          resizerHit.classList?.add?.('is-dragging');
          return;
        }
        const priceHit = event.target?.closest?.('[data-asset-price-scale]');
        if (priceHit) {
          event.stopPropagation?.();
          if ((event.detail || 0) >= 2 || (lastVerticalTap.kind === 'price' && now - lastVerticalTap.time <= 350 && Math.abs(y - lastVerticalTap.y) <= 8)) {
            lastVerticalTap = { kind: '', time: 0, y: 0 };
            resetPriceScale();
            return;
          }
          lastVerticalTap = { kind: 'price', time: now, y };
          priceScaleDrag = { startY: y, startScale: finite(state.priceScale) || 1, el: priceHit, moved: false };
          priceHit.classList?.add?.('is-dragging');
        }
      };
      const moveVerticalControl = (event) => {
        if (mainResizeDrag) {
          const dy = (Number(event.clientY) || 0) - mainResizeDrag.startY;
          if (!mainResizeDrag.moved && Math.abs(dy) < 2) return;
          mainResizeDrag.moved = true;
          event.preventDefault?.();
          const nextRatio = clamp((mainResizeDrag.startMain + dy) / mainResizeDrag.usable, 0.28, 0.82);
          update({ mainHeightRatio: nextRatio }, 'resize-main', true);
          return;
        }
        if (priceScaleDrag) {
          const dy = (Number(event.clientY) || 0) - priceScaleDrag.startY;
          if (!priceScaleDrag.moved && Math.abs(dy) < 2) return;
          priceScaleDrag.moved = true;
          event.preventDefault?.();
          const nextScale = clamp(priceScaleDrag.startScale * Math.exp(-dy / 160), 0.3, 4);
          update({ priceScale: nextScale }, 'price-scale', false);
        }
      };
      const endVerticalControl = () => {
        if (mainResizeDrag) {
          mainResizeDrag.el?.classList?.remove?.('is-dragging');
          if (mainResizeDrag.moved && finite(state.mainHeightRatio) !== null) saveMainRatio(state.mainHeightRatio);
          mainResizeDrag = null;
        }
        if (priceScaleDrag) {
          priceScaleDrag.el?.classList?.remove?.('is-dragging');
          priceScaleDrag = null;
        }
      };
      const resetVerticalControl = (event) => {
        if (event.target?.closest?.('[data-asset-main-resizer]')) {
          event.preventDefault?.();
          event.stopPropagation?.();
          lastVerticalTap = { kind: '', time: 0, y: 0 };
          resetMainHeight();
          return;
        }
        if (event.target?.closest?.('[data-asset-price-scale]')) {
          event.preventDefault?.();
          event.stopPropagation?.();
          lastVerticalTap = { kind: '', time: 0, y: 0 };
          resetPriceScale();
        }
      };
      listen(slot, 'pointerdown', startVerticalControl);
      listen(slot, 'dblclick', resetVerticalControl);
      if (view?.addEventListener) {
        listen(view, 'pointermove', moveVerticalControl);
        listen(view, 'pointerup', endVerticalControl);
        listen(view, 'pointercancel', endVerticalControl);
        listen(view, 'blur', endVerticalControl);
        listen(view, 'storage', (ev) => {
          if (!ev?.key || ev.key === CHART_PRESETS_STORAGE_KEY) {
            syncLabels();
            if (indicatorEditor) renderIndicators();
          }
        });
      }
      if (slot?.ownerDocument?.addEventListener) {
        listen(slot.ownerDocument, 'click', (ev) => {
          if (find('[data-kline-dropdown].is-open') && !ev.target?.closest?.('[data-kline-dropdown]')) {
            closeKlineDropdowns();
          }
          if (find('[data-asset-chart-annotate].is-open') && !ev.target?.closest?.('[data-asset-chart-annotate]')) {
            setAnnotateMenuOpen(false);
          }
          if (find('[data-asset-chart-benchmark].is-open') && !ev.target?.closest?.('[data-asset-chart-benchmark]')) {
            setBenchmarkMenuOpen(false);
          }
        });
      }
      listen(slot, 'pointerover', (ev) => {
        const opt = ev.target?.closest?.('[data-kline-dropdown-option]');
        if (!opt) return;
        const root = opt.closest?.('[data-kline-dropdown]');
        const menu = opt.closest?.('[data-kline-dropdown-menu]');
        if (root?.classList?.contains?.('is-open') && menu) moveKlineDropdownGlider(menu, opt, false);
      });
      listen(slot, 'focusin', (ev) => {
        const opt = ev.target?.closest?.('[data-kline-dropdown-option]');
        if (!opt) return;
        const root = opt.closest?.('[data-kline-dropdown]');
        const menu = opt.closest?.('[data-kline-dropdown-menu]');
        if (root?.classList?.contains?.('is-open') && menu) moveKlineDropdownGlider(menu, opt, false);
      });
      listen(slot, 'pointerout', (ev) => {
        const menu = ev.target?.closest?.('[data-kline-dropdown-menu]');
        const root = menu?.closest?.('[data-kline-dropdown]');
        if (!menu || !root?.classList?.contains?.('is-open')) return;
        if (ev.relatedTarget && menu.contains?.(ev.relatedTarget)) return;
        const selected = menu.querySelector?.('.kline-tight-option.is-selected') || menu.querySelector?.('.kline-tight-option');
        if (selected) moveKlineDropdownGlider(menu, selected, false);
      });
      if (view?.addEventListener) {
        const closeOnViewportMove = () => {
          if (find('[data-kline-dropdown].is-open')) closeKlineDropdowns();
        };
        listen(view, 'resize', closeOnViewportMove);
        listen(view, 'scroll', closeOnViewportMove, true);
      }
      listen(slot,'toggle',event=>{if(event.target?.matches?.('.asset-range-method'))rangeController?.render();},true);
      const localHandle = event => { const handled = handle(event); if (handled) { event.assetChartHandled = true; event.stopPropagation?.(); } };
      listen(slot, 'click', localHandle); listen(slot, 'keydown', localHandle); listen(slot, 'change', localHandle); listen(slot, 'input', localHandle); listen(slot, 'submit', localHandle);
      for (const selector of ['[data-asset-indicator-manager]','[data-asset-indicator-parameter-dialog]']) {const dialog=find(selector);if(dialog)listen(dialog,'cancel',localHandle);}
      for (const selector of ['[data-asset-echarts]', '[data-asset-chip-chart]']) { const node = find(selector); if (node) { listen(node, 'mouseleave', hidePointer); listen(node, 'pointerleave', hidePointer); } }
      renderConfiguredChart(); rangeController?.restore(preservedRange); return true;
    });
    if (result === false) release(); return result;
  }
  function attachReactHost(host = null) {
    const rootEl = host?.rootEl || null;
    const preservedRange = rootEl && rootEl === slot ? rangeController?.getState() : null;
    release();
    if (!rootEl) return () => {};
    reactMode = true;
    reactHost = {
      rootEl,
      stageEl: host.stageEl || rootEl.querySelector?.('.asset-kline-stage') || rootEl,
      mainCanvasEl: host.mainCanvasEl || rootEl.querySelector?.('[data-asset-echarts]') || null,
      chipCanvasEl: host.chipCanvasEl || rootEl.querySelector?.('[data-asset-chip-chart]') || null,
      chipPanelEl: host.chipPanelEl || rootEl.querySelector?.('.asset-chip-panel') || null,
    };
    slot = rootEl;
    view = rootEl.ownerDocument?.defaultView || (typeof window === 'undefined' ? null : window);
    guarded('mount', () => {
      rangeHost = reactHost.stageEl || slot;
      rangeController = createRangeController({ host: rangeHost, getContext: rangeContext, onAnalyzeRange, logger });
      const capture = event => rangeController?.capture(event);
      for (const name of ['pointerdown', 'mousedown', 'contextmenu', 'click', 'lostpointercapture']) listen(slot, name, capture, true);
      for (const name of ['pointermove', 'mousemove', 'pointerup', 'mouseup', 'pointercancel', 'blur', 'contextmenu']) {
        if (view?.addEventListener) listen(view, name, capture, true);
      }
      if (view?.addEventListener) {
        listen(view, 'keydown', event => { if (event.key === 'Escape' && !modalOwnsEscape(event)) rangeController?.handle(event); }, true);
        for (const name of ['resize', 'scroll']) listen(view, name, () => rangeController?.render(), true);
        listen(view, 'storage', (ev) => {
          if (!ev?.key || ev.key === CHART_PRESETS_STORAGE_KEY) emitViewModel();
        });
      }
      listen(slot, 'toggle', event => { if (event.target?.matches?.('.asset-range-method')) rangeController?.render(); }, true);
      for (const node of [reactHost.mainCanvasEl, reactHost.chipCanvasEl]) {
        if (node) {
          listen(node, 'mouseleave', hidePointer);
          listen(node, 'pointerleave', hidePointer);
        }
      }
      theme = pageTheme();
      renderConfiguredChart();
      rangeController?.restore(preservedRange);
      emitViewModel();
    });
    return () => {
      if (slot === rootEl) release();
    };
  }
  function syncReactChipHost(chipCanvasEl = null, chipPanelEl = null) {
    if (!reactMode || !reactHost) return;
    const prevCanvas = reactHost.chipCanvasEl;
    reactHost.chipCanvasEl = chipCanvasEl;
    reactHost.chipPanelEl = chipPanelEl;
    if (prevCanvas !== chipCanvasEl) {
      if (chips) {
        guarded('dispose', () => chips.dispose());
        chips = null;
      }
      if (chipCanvasEl) {
        listen(chipCanvasEl, 'mouseleave', hidePointer);
        listen(chipCanvasEl, 'pointerleave', hidePointer);
      }
    }
    if (slot && slot.isConnected !== false) {
      renderConfiguredChart();
    }
  }
  const actions = {
    setPeriod: (period) => changePeriod(period),
    setAdjustment: (val) => {
      if (metadata.supportsAdjustment === false) return false;
      if (!['none', 'qfq', 'hfq'].includes(val) || !metadata.canLoadHistory || busyHistory(metadata) || state.historyRequestPending) return false;
      if (val === state.adjustment) return true;
      return requestHistory('load', completeHistory(metadata) ? 'all' : 'recent', val, val === 'none' ? state.historySource || metadata.historySource : 'tinysoft');
    },
    setOverlay: (val) => {
      if (!['ma', 'boll', 'none'].includes(val)) return false;
      return update({ overlay: val }, 'overlay', false);
    },
    toggleMA: (period) => {
      const p = Number(period);
      if (!MA_PERIODS.includes(p)) return false;
      return update({ enabledMA: state.enabledMA.includes(p) ? state.enabledMA.filter(v => v !== p) : MA_PERIODS.filter(v => v === p || state.enabledMA.includes(v)) }, 'ma', false);
    },
    toggleAnnotation: (id, checked) => {
      if (!id || typeof onOverlayToggle !== 'function') return false;
      return guarded('overlay_toggle', () => onOverlayToggle(id, Boolean(checked)));
    },
    setAllAnnotations: (enabled) => {
      if (typeof onOverlayToggle !== 'function') return false;
      return guarded('overlay_toggle', () => onOverlayToggle('__all__', Boolean(enabled)));
    },
    selectBenchmark: (symbol, name = '') => {
      if (typeof onBenchmarkChange !== 'function') return false;
      return guarded('benchmark', () => onBenchmarkChange(String(symbol || ''), String(name || '')));
    },
    searchBenchmark: (rawQuery) => {
      const query = String(rawQuery || '').trim();
      if (!query) return Promise.resolve([]);
      if (typeof onBenchmarkSearch !== 'function') {
        const q = query.toLowerCase();
        const hits = BENCHMARK_PRESETS
          .filter(([sym, lbl]) => sym.toLowerCase().includes(q) || lbl.toLowerCase().includes(q))
          .map(([symbol, name]) => ({ symbol, name, assetType: 'index' }));
        return Promise.resolve(hits);
      }
      return Promise.resolve(guarded('benchmark_search', () => onBenchmarkSearch(query))).then(items => (Array.isArray(items) ? items : []));
    },
    openF9: () => guarded('open_f9', () => onOpenF9()),
    cancelHistory: () => requestHistory('cancel', jobFor(metadata).scope || lastHistoryScope),
    retryHistory: () => retryableHistory(metadata) && requestHistory('retry', jobFor(metadata).scope || lastHistoryScope),
    togglePanel: (id) => {
      if (!Object.hasOwn(PANEL_NAMES, id)) return false;
      const exists = state.panels.includes(id);
      const panels = exists ? state.panels.filter(value => value !== id) : [...state.panels, id];
      return persistPanels({ panels, activePanel: exists ? panels.at(-1) || '' : id });
    },
    addPanel: (id) => {
      if (!Object.hasOwn(PANEL_NAMES, id) || state.panels.includes(id)) return false;
      return persistPanels({ panels: [...state.panels, id], activePanel: id });
    },
    removePanel: (id) => {
      if (!Object.hasOwn(PANEL_NAMES, id) || !state.panels.includes(id)) return false;
      const panels = state.panels.filter(value => value !== id);
      return persistPanels({ panels, activePanel: panels.at(-1) || '' });
    },
    replacePanel: (anchorId, nextId, draft = null) => choosePanel(nextId, 'replace', anchorId || state.activePanel, draft),
    saveIndicatorPreferences: ({ panels, favorites, indicatorSettings } = {}) => {
      const next = {
        panels: panelsFor({ panels: panels ?? state.panels }),
        favorites: safeFavorites(favorites ?? state.favorites),
        indicatorSettings: normalizeIndicatorSettings(indicatorSettings ?? state.indicatorSettings),
      };
      return persistPanels(next);
    },
    resetIndicatorsDefault: () => persistPanels({
      panels: [...DEFAULT_PANELS],
      activePanel: DEFAULT_PANELS.at(-1) || '',
      favorites: [...DEFAULT_FAVORITES],
      indicatorSettings: normalizeIndicatorSettings(),
    }),
    applyPreset: (presetId) => applyChartPreset(presetId),
    savePreset: (rawName, draft = null) => {
      const trimmed = String(rawName || '').trim().slice(0, 20);
      if (!trimmed) return false;
      const existing = readStoredChartPresets();
      const snapshot = {
        panels: panelsFor({ panels: draft?.panels ?? state.panels }),
        favorites: safeFavorites(draft?.favorites ?? state.favorites),
        indicator_settings: normalizeIndicatorSettings(draft?.indicatorSettings ?? draft?.settings ?? state.indicatorSettings),
        chip_settings: safeChipSettings(state.chipSettings),
      };
      const same = existing.find(item => item.name === trimmed);
      const nextPresets = same
        ? existing.map(item => (item.id === same.id ? { ...item, config: snapshot } : item))
        : [...existing, { id: `preset-${Date.now()}`, name: trimmed, config: snapshot }].slice(0, 8);
      writeStoredChartPresets(nextPresets);
      emitViewModel();
      return true;
    },
    validateIndicatorParameters: (id, rawParams, baseSettings = null) => {
      if (!Object.hasOwn(INDICATOR_RULES, id)) throw new Error('invalid');
      const keys = Object.keys(INDICATOR_RULES[id]).filter(key => !(id === 'rsi' && key === 'period'));
      const parameters = Object.fromEntries(keys.map(key => {
        const raw = rawParams?.[key];
        const text = String(raw ?? '').trim();
        if (!text) throw new Error('empty');
        return [key, Number(text)];
      }));
      const base = baseSettings || state.indicatorSettings;
      if (id === 'rsi' && base?.rsi?.period) parameters.period = base.rsi.period;
      return normalizeIndicatorSettings({ ...base, [id]: parameters });
    },
    setChipTab: (tab) => {
      if (tab !== 'statistics' && tab !== 'age') return false;
      return update({ chipTab: tab }, 'chip-tab', true);
    },
    saveChipSettings: (rawSettings) => {
      const settings = normalizeChipSettings(rawSettings);
      chipCache.clear();
      update({ chipSettings: settings }, 'chip-settings', true);
      guarded('chip_preferences', () => onChipSettingsChange(settings));
      return settings;
    },
    defaultChipSettings: () => normalizeChipSettings(),
    loadChipInputs: () => canLoadChip(metadata) && requestHistory('load', completeHistory(metadata) ? 'all' : 'recent', state.adjustment, 'tinysoft'),
    setMainHeightRatio: (ratio, persist = false) => {
      const nextRatio = clamp(Number(ratio), 0.28, 0.82);
      if (!Number.isFinite(nextRatio)) return false;
      if (persist) saveMainRatio(nextRatio);
      return update({ mainHeightRatio: nextRatio }, 'resize-main', true);
    },
    resetMainHeightRatio: () => {
      saveMainRatio(null);
      return update({ mainHeightRatio: null }, 'resize-main-reset', true);
    },
    setPriceScale: (scale) => {
      const nextScale = clamp(Number(scale), 0.3, 4);
      if (!Number.isFinite(nextScale)) return false;
      return update({ priceScale: nextScale }, 'price-scale', false);
    },
    resetPriceScale: () => update({ priceScale: 1 }, 'price-scale-reset', false),
    handleChartKeydown: (key) => {
      if (key === 'ArrowLeft') return select(state.activeIndex - 1);
      if (key === 'ArrowRight') return select(state.activeIndex + 1);
      if (key === 'Home') return select(0);
      if (key === 'End') return select(bars.length - 1);
      if (['+', '='].includes(key)) return zoom(0.75);
      if (['-', '−', '_'].includes(key)) return zoom(1.4);
      if (key === 'Escape') return hidePointer();
      return false;
    },
    hidePointer: () => hidePointer(),
    openRange: () => rangeController?.open() || false,
  };
  function refreshTheme() {
    if (!slot || slot.isConnected === false) return false;
    schedule(true, false);
    return true;
  }
  function hasSlot(node) {
    return Boolean(slot && node && (slot === node || node.contains?.(slot)) && slot.isConnected !== false);
  }
  function isReactHosted() {
    return Boolean(reactMode && slot && slot.isConnected !== false);
  }
  return {
    configure,
    getState,
    setPreferences,
    mount,
    attachReactHost,
    syncReactChipHost,
    subscribe,
    getViewModel,
    isReactHosted,
    actions,
    refreshTheme,
    hasSlot,
    dispose: release,
    cancel,
    handle,
    select,
    selectDate,
    pan,
    zoom,
    reset,
    locate,
  };
}
