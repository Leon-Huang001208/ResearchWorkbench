import React, { useEffect, useMemo, useRef, useState } from 'react';
import { notifyToast } from '../components';
import { FinGPTInteractiveChart, parseInteractiveChartSpec } from '../FinGPTInteractiveChart';
import { InlineTokenGlyph } from '../FinGPTRichComposer';
import { ShellIcon } from '../icons';
import { FinGPTInlineTickerSearch } from './FinGPTCompareBar';
import { FinGPTDateRangeCalendar } from './FinGPTDateRangeCalendar';
import type {
  CompareAnnualReturnRow,
  CompareBundle,
  CompareBundleAsset,
  CompareBundleMetricRow,
  CompareCorrelationMatrix,
  CompareDimensionId,
  ComparePreviewPayload,
  CompareWindowId,
  MentionTickerItem,
  ReferencedTickerPayload,
  WorkspaceFileItem,
} from '../fingpt-m2-types';

type CompareStudioTabId = 'chart' | 'matrix' | 'annual' | 'correlation';

const DIMENSION_LABELS: Record<string, string> = {
  performance: '行情表现',
  risk: '风险特征',
  valuation: '估值与规模',
  profitability: '盈利与成长',
};

const GROUP_LABELS: Record<string, string> = {
  market_liquidity: '行情与流动性',
  risk: '风险与夏普',
  valuation: '估值与预期',
  quality: '盈利与现金流质量',
  fund_profile: '基金概况',
};

const MIXED_GROUP_SCOPE_HINTS: Record<string, string> = {
  valuation: '仅股票适用',
  quality: '仅股票适用',
  fund_profile: '仅基金适用',
};

const WINDOW_TABS: ReadonlyArray<{ id: Exclude<CompareWindowId, 'custom'>; label: string }> = [
  { id: '1m', label: '近1月' },
  { id: '3m', label: '近3月' },
  { id: '6m', label: '近6月' },
  { id: 'ytd', label: '今年' },
  { id: '1y', label: '近1年' },
  { id: '3y', label: '近3年' },
  { id: '5y', label: '近5年' },
];

const BENCHMARK_OPTIONS: ReadonlyArray<{ id: string; label: string }> = [
  { id: '', label: '无' },
  { id: '000300.SH', label: '沪深300' },
  { id: 'SP500', label: '标普500' },
  { id: 'HSTECH', label: '恒生科技' },
];

const DIRECTIONAL_METRIC_KEYS = new Set([
  'period_return_pct',
  'annualized_return_pct',
  'change_pct',
  'revenue_yoy_pct',
  'net_profit_yoy_pct',
  'consensus_growth_pct',
  'net_inflow_yi',
  'excess_return_pct',
]);

const UNITLESS_RATIO_KEYS = new Set([
  'sharpe_ratio',
  'calmar_ratio',
  'beta',
  'information_ratio',
]);

const CHART_VIEW_LABELS: Record<string, string> = {
  nav: '归一化走势',
  return_drawdown: '收益与回撤',
  relative_strength: '相对强弱',
};

function shortIsoDate(iso: string): string {
  return iso.length === 10 ? iso.slice(2) : iso;
}

function resolveCssVar(style: CSSStyleDeclaration, expr: string, fallback = ''): string {
  const m = expr.trim().match(/^var\(\s*(--[a-zA-Z0-9_-]+)(?:\s*,\s*([^)]+))?\s*\)$/);
  if (!m) return expr;
  const val = style.getPropertyValue(m[1]).trim();
  if (val) return val;
  return m[2] ? m[2].trim() : fallback;
}

function resolveSvgForCanvas(svgEl: SVGSVGElement, hostEl: HTMLElement): string {
  const clone = svgEl.cloneNode(true) as SVGSVGElement;
  const hostStyle = window.getComputedStyle(hostEl);
  const rootStyle = window.getComputedStyle(document.documentElement);
  const pick = (varName: string, fb: string) =>
    hostStyle.getPropertyValue(varName).trim() || rootStyle.getPropertyValue(varName).trim() || fb;

  const fontNum = pick('--font-num', hostStyle.fontFamily || 'sans-serif');
  const textCol = pick('--text', '#111114');
  const mutedCol = pick('--muted', '#6c6c78');
  const lineCol = pick('--line', '#e6e6eb');
  const surfaceCol = pick('--surface', '#ffffff');

  const vb = svgEl.getAttribute('viewBox') || '0 0 720 256';
  const [, , vbW, vbH] = vb.split(/\s+/).map(Number);
  clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  clone.setAttribute('width', String(vbW || 720));
  clone.setAttribute('height', String(vbH || 256));

  const nodes = [clone, ...Array.from(clone.querySelectorAll('*'))];
  for (const node of nodes) {
    if (!(node instanceof Element)) continue;
    const cls = node.getAttribute('class') || '';
    if (cls.includes('fg-ichart-crosshair')) {
      node.remove();
      continue;
    }
    for (const attr of ['stroke', 'fill']) {
      const raw = node.getAttribute(attr);
      if (raw && raw.includes('var(')) {
        const resolved = resolveCssVar(hostStyle, raw) || resolveCssVar(rootStyle, raw, textCol);
        node.setAttribute(attr, resolved);
      }
    }
    if (cls.includes('fg-ichart-grid')) {
      node.setAttribute('stroke', lineCol);
      node.setAttribute('stroke-width', '1');
      node.setAttribute('stroke-opacity', '0.65');
    } else if (cls.includes('fg-ichart-axis-label') || cls.includes('fg-ichart-axis-unit')) {
      node.setAttribute('fill', mutedCol);
      node.setAttribute('font-size', '10.5');
      node.setAttribute('font-family', fontNum);
    } else if (cls.includes('fg-ichart-refline-pill')) {
      node.setAttribute('fill', surfaceCol);
      node.setAttribute('fill-opacity', '0.92');
      node.setAttribute('stroke', lineCol);
      node.setAttribute('stroke-width', '0.75');
      node.removeAttribute('style');
    } else if (cls.includes('fg-ichart-refline-label')) {
      node.setAttribute('fill', mutedCol);
      node.setAttribute('font-size', '10');
      node.setAttribute('font-family', fontNum);
      node.removeAttribute('style');
    } else if (cls.includes('fg-ichart-refline')) {
      node.setAttribute('stroke', mutedCol);
      node.setAttribute('stroke-width', '1');
      node.setAttribute('stroke-opacity', '0.65');
      if (!cls.includes('fg-ichart-refline-solid')) {
        node.setAttribute('stroke-dasharray', '4 3');
      }
    } else if (cls.includes('fg-ichart-data-label')) {
      node.setAttribute('fill', textCol);
      node.setAttribute('font-size', '10');
      node.setAttribute('font-family', fontNum);
    }
  }
  return new XMLSerializer().serializeToString(clone);
}

export async function exportCompareChartPng(opts: {
  container: HTMLElement;
  title: string;
  subtitle: string;
  footnote: string;
  filename: string;
}): Promise<boolean> {
  const { container, title, subtitle, footnote, filename } = opts;
  const svgEl = container.querySelector('svg.fg-ichart-svg') as SVGSVGElement | null;
  if (!svgEl) return false;

  const hostStyle = window.getComputedStyle(container);
  const rootStyle = window.getComputedStyle(document.documentElement);
  const pick = (varName: string, fb: string) =>
    hostStyle.getPropertyValue(varName).trim() || rootStyle.getPropertyValue(varName).trim() || fb;

  const bgCol = pick('--canvas', pick('--surface', '#fafafa'));
  const textCol = pick('--text', '#111114');
  const mutedCol = pick('--muted', '#6c6c78');
  const lineCol = pick('--line', '#e6e6eb');
  const fontUi = hostStyle.fontFamily || '-apple-system, BlinkMacSystemFont, sans-serif';

  const legendButtons = Array.from(container.querySelectorAll('.fg-ichart-legend-btn'));
  const legendItems = legendButtons
    .filter((btn) => btn.getAttribute('data-hidden') !== 'true')
    .map((btn) => {
      const swatch = btn.querySelector('.fg-ichart-swatch') as HTMLElement | null;
      const isDashed = Boolean(swatch?.classList.contains('fg-ichart-swatch--dashed'));
      const rawColor = swatch
        ? (isDashed ? swatch.style.borderTopColor : swatch.style.backgroundColor) || ''
        : '';
      const resolvedColor = rawColor.includes('var(')
        ? resolveCssVar(hostStyle, rawColor) || resolveCssVar(rootStyle, rawColor, mutedCol)
        : rawColor || mutedCol;
      const name = btn.getAttribute('data-chart-legend-item') || btn.textContent?.trim() || '';
      const badge = btn.querySelector('.fg-ichart-legend-badge')?.textContent?.trim() || '';
      return { name, badge, color: resolvedColor, isDashed };
    });

  const vb = (svgEl.getAttribute('viewBox') || '0 0 720 256').split(/\s+/).map(Number);
  const svgW = vb[2] || 720;
  const svgH = vb[3] || 256;
  const padX = 24;
  const headerH = legendItems.length > 0 ? 64 : 42;
  const footerH = footnote ? 28 : 16;
  const totalW = svgW + padX * 2;
  const totalH = headerH + svgH + footerH;
  const scale = 2;

  const canvas = document.createElement('canvas');
  canvas.width = totalW * scale;
  canvas.height = totalH * scale;
  const ctx = canvas.getContext('2d');
  if (!ctx) return false;

  ctx.scale(scale, scale);
  ctx.fillStyle = bgCol;
  ctx.fillRect(0, 0, totalW, totalH);

  // Header title & period/scale subtitle
  ctx.fillStyle = textCol;
  ctx.font = `600 14px ${fontUi}`;
  ctx.textBaseline = 'top';
  ctx.fillText(title, padX, 14);

  if (subtitle) {
    ctx.fillStyle = mutedCol;
    ctx.font = `400 11px ${fontUi}`;
    const subWidth = ctx.measureText(subtitle).width;
    ctx.fillText(subtitle, Math.max(padX + 220, totalW - padX - subWidth), 16);
  }

  // Legend row
  if (legendItems.length > 0) {
    let curX = padX;
    const legY = 40;
    ctx.font = `500 11px ${fontUi}`;
    for (const item of legendItems) {
      ctx.save();
      ctx.strokeStyle = item.color;
      ctx.lineWidth = 2;
      if (item.isDashed) ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(curX, legY + 6);
      ctx.lineTo(curX + 14, legY + 6);
      ctx.stroke();
      ctx.restore();
      curX += 19;

      ctx.fillStyle = item.isDashed ? mutedCol : textCol;
      ctx.font = `500 11px ${fontUi}`;
      ctx.fillText(item.name, curX, legY);
      curX += ctx.measureText(item.name).width + 5;

      if (item.badge) {
        ctx.fillStyle = mutedCol;
        ctx.font = `400 11px ${fontUi}`;
        ctx.fillText(item.badge, curX, legY);
        curX += ctx.measureText(item.badge).width + 14;
      } else {
        curX += 12;
      }
      if (curX > totalW - padX - 80) break;
    }
  }

  // Hairline header separator
  ctx.strokeStyle = lineCol;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padX, headerH - 4);
  ctx.lineTo(totalW - padX, headerH - 4);
  ctx.stroke();

  // Render serialized standalone SVG into canvas
  const svgMarkup = resolveSvgForCanvas(svgEl, container);
  const svgBlob = new Blob([svgMarkup], { type: 'image/svg+xml;charset=utf-8' });
  const svgUrl = URL.createObjectURL(svgBlob);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error('SVG 渲染失败'));
      el.src = svgUrl;
    });
    ctx.drawImage(img, padX, headerH, svgW, svgH);
  } finally {
    URL.revokeObjectURL(svgUrl);
  }

  if (footnote) {
    ctx.fillStyle = mutedCol;
    ctx.font = `400 10.5px ${fontUi}`;
    ctx.fillText(footnote, padX, headerH + svgH + 8);
  }

  const downloadBlob = (blob: Blob) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  if (typeof canvas.toBlob === 'function') {
    const pngBlob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'));
    if (pngBlob) {
      downloadBlob(pngBlob);
      return true;
    }
  }
  const dataUrl = canvas.toDataURL('image/png');
  const a = document.createElement('a');
  a.href = dataUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  return true;
}

function normalizeBenchmarkId(raw: string | null | undefined): string {
  const s = String(raw || '').trim().toUpperCase();
  if (!s) return '';
  if (s === 'CSI300' || s === '000300.SH') return '000300.SH';
  if (s === 'SPX' || s === 'SP500' || s === 'SP500.GI') return 'SP500';
  if (s === 'HSTECH' || s === 'HSTECH.HI') return 'HSTECH';
  return s;
}

function buildCompareCacheKey(opts: {
  symbols: string[];
  windowId: CompareWindowId;
  startDate?: string | null;
  endDate?: string | null;
  benchmarkSymbol?: string | null;
  baseSymbol?: string | null;
}): string {
  const syms = opts.symbols.map((s) => s.trim().toUpperCase()).filter(Boolean).join(',');
  const winPart =
    opts.windowId === 'custom'
      ? `custom:${opts.startDate || ''}:${opts.endDate || ''}`
      : opts.windowId;
  const bm = normalizeBenchmarkId(opts.benchmarkSymbol);
  const base = String(opts.baseSymbol || '').trim().toUpperCase();
  return `${syms}|${winPart}|bm:${bm}|base:${base}`;
}

function formatSignedPct(val: number | null | undefined): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(2)}%`;
}

function formatSignedYi(val: number | null | undefined, unit = '亿'): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(2)}${unit}`;
}

function isMissingMetricVal(val: number | string | null | undefined): boolean {
  if (val === null || val === undefined) return true;
  if (typeof val === 'number') return !Number.isFinite(val);
  if (typeof val === 'string') return !val.trim();
  return true;
}

function formatMetricValue(val: number | string | null | undefined, row: CompareBundleMetricRow): string {
  if (val === null || val === undefined) return '--';
  if (row.format === 'text' || typeof val === 'string') {
    const txt = String(val).trim();
    return txt || '--';
  }
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  if (row.format === 'signed_pct') return formatSignedPct(val);
  if (row.format === 'pct') return `${val.toFixed(2)}%`;
  if (row.format === 'ratio') {
    const suffix = row.unit !== undefined ? row.unit : UNITLESS_RATIO_KEYS.has(row.key) ? '' : 'x';
    return `${val.toFixed(2)}${suffix}`;
  }
  if (row.format === 'number_yi') {
    const suffix = row.unit !== undefined ? row.unit : '亿';
    return `${val.toFixed(2)}${suffix}`;
  }
  if (row.format === 'signed_yi') {
    const suffix = row.unit !== undefined ? row.unit : '亿';
    return formatSignedYi(val, suffix);
  }
  if (row.format === 'corr') return val.toFixed(2);
  return `${val.toFixed(2)}${row.unit || ''}`;
}

function directionalTone(val: number | string | null | undefined, key: string): 'up' | 'down' | 'flat' {
  if (typeof val !== 'number' || !Number.isFinite(val) || Math.abs(val) < 1e-6) return 'flat';
  if (DIRECTIONAL_METRIC_KEYS.has(key)) {
    return val > 0 ? 'up' : 'down';
  }
  return 'flat';
}

function resolveAssetUnitTag(asset: CompareBundleAsset): string {
  const unit = String(asset.unit || '').trim();
  const currency = String(asset.currency || '').trim().toUpperCase();
  if (unit && unit !== '元' && unit !== '股' && unit !== '点') return unit;
  if (currency) return currency;
  return unit;
}

function shouldShowAssetUnits(assets: CompareBundleAsset[], compareProfile?: string): boolean {
  if (compareProfile === 'mixed' || compareProfile === 'commodity') return true;
  const currencies = new Set(assets.map((a) => String(a.currency || '').trim().toUpperCase()).filter(Boolean));
  if (currencies.size > 1) return true;
  return assets.some((a) => {
    const u = String(a.unit || '').trim();
    return Boolean(u && u !== '元' && u !== '股' && u !== '点');
  });
}

function correlationBand(val: number | null | undefined, isDiag: boolean): string {
  if (isDiag) return 'diag';
  if (typeof val !== 'number' || !Number.isFinite(val)) return 'missing';
  if (val >= 0.7) return 'high-pos';
  if (val >= 0.35) return 'mid-pos';
  if (val > -0.35) return 'low';
  if (val > -0.7) return 'mid-neg';
  return 'high-neg';
}

function buildMatrixMarkdown(bundle: CompareBundle): string {
  const assets = bundle.assets || [];
  const metrics = bundle.metrics || [];
  if (!assets.length) return '';
  const header = `| 指标 | ${assets.map((a) => `${a.name}(${a.symbol})`).join(' | ')} |`;
  const sep = `| --- | ${assets.map(() => '---:').join(' | ')} |`;
  const priceRow = `| 最新价 | ${assets
    .map((a) => (typeof a.latest_price === 'number' && Number.isFinite(a.latest_price) ? a.latest_price.toFixed(2) : '--'))
    .join(' | ')} |`;
  const dataRows = metrics.map((row) => {
    const cells = assets.map((a) => formatMetricValue(row.values?.[a.symbol], row));
    return `| ${row.label} | ${cells.join(' | ')} |`;
  });
  return [header, sep, priceRow, ...dataRows].join('\n');
}

function csvEscape(cell: string): string {
  if (/[",\n\r]/.test(cell)) return `"${cell.replace(/"/g, '""')}"`;
  return cell;
}

export function buildCompareCsv(bundle: CompareBundle): string {
  const assets = bundle.assets || [];
  const metrics = bundle.metrics || [];
  const assetBySym = new Map(assets.map((a) => [a.symbol, a]));
  const lines: string[] = [];

  lines.push(['指标', ...assets.map((a) => `${a.name}(${a.symbol})`)].map(csvEscape).join(','));
  lines.push(
    [
      '最新价',
      ...assets.map((a) =>
        typeof a.latest_price === 'number' && Number.isFinite(a.latest_price) ? a.latest_price.toFixed(2) : '',
      ),
    ]
      .map(csvEscape)
      .join(','),
  );
  for (const row of metrics) {
    lines.push(
      [row.label, ...assets.map((a) => formatMetricValue(row.values?.[a.symbol], row))]
        .map((c) => csvEscape(c === '--' ? '' : c))
        .join(','),
    );
  }

  const annualRows: CompareAnnualReturnRow[] = Array.isArray(bundle.annual_returns) ? bundle.annual_returns : [];
  if (annualRows.length > 0 && assets.length > 0) {
    lines.push('');
    lines.push(['分年度收益', ...assets.map((a) => `${a.name}(${a.symbol})`)].map(csvEscape).join(','));
    for (const row of annualRows) {
      const cells = assets.map((a) => {
        const v = row.values?.[a.symbol];
        return typeof v === 'number' && Number.isFinite(v) ? formatSignedPct(v) : '';
      });
      const yearLabel = row.label_suffix ? `${row.year} (${row.label_suffix})` : String(row.year);
      lines.push([yearLabel, ...cells].map(csvEscape).join(','));
    }
  }

  const corr: CompareCorrelationMatrix | null | undefined = bundle.correlation_matrix;
  if (corr && Array.isArray(corr.symbols) && corr.symbols.length >= 2 && Array.isArray(corr.matrix)) {
    const corrLabels = corr.symbols.map((sym) => {
      const matched = assetBySym.get(sym);
      return matched ? `${matched.name}(${sym})` : sym;
    });
    lines.push('');
    lines.push(['相关性矩阵', ...corrLabels].map(csvEscape).join(','));
    corr.symbols.forEach((sym, rIdx) => {
      const rowLabel = corrLabels[rIdx] || sym;
      const matrixRow = corr.matrix[rIdx] || [];
      const vals = corr.symbols.map((_, cIdx) => {
        if (rIdx === cIdx) return '1.00';
        const v = matrixRow[cIdx];
        return typeof v === 'number' && Number.isFinite(v) ? v.toFixed(2) : '';
      });
      lines.push([rowLabel, ...vals].map(csvEscape).join(','));
    });
  }

  const navView = bundle.chart_spec?.views?.find((v) => v.id === 'nav') || bundle.chart_spec;
  const dates = navView?.x_axis?.categories || [];
  const series = navView?.series || [];
  if (dates.length > 0 && series.length > 0) {
    lines.push('');
    lines.push(['日期 (基期=100)', ...series.map((s) => s.name)].map(csvEscape).join(','));
    for (let i = 0; i < dates.length; i += 1) {
      const vals = series.map((s) => {
        const pt = s.data[i];
        return typeof pt === 'number' && Number.isFinite(pt) ? pt.toFixed(2) : '';
      });
      lines.push([String(dates[i]), ...vals].map(csvEscape).join(','));
    }
  }
  return `\uFEFF${lines.join('\n')}`;
}

function formatPriceText(asset: CompareBundleAsset): string {
  if (typeof asset.latest_price !== 'number' || !Number.isFinite(asset.latest_price)) return '--';
  return asset.latest_price.toFixed(2);
}

function buildAssetKpiSubBits(asset: CompareBundleAsset): string[] {
  const cls = String(asset.asset_class || asset.asset_type || 'stock').toLowerCase();
  const bits: string[] = [];
  if (cls === 'etf' || cls === 'fund') {
    if (typeof asset.fund_aum_yi === 'number' && Number.isFinite(asset.fund_aum_yi)) {
      bits.push(`规模 ${asset.fund_aum_yi.toFixed(0)}亿`);
    }
    if (typeof asset.annualized_vol_pct === 'number' && Number.isFinite(asset.annualized_vol_pct)) {
      bits.push(`波动 ${asset.annualized_vol_pct.toFixed(1)}%`);
    }
  } else if (cls === 'commodity' || cls === 'fx' || cls === 'index') {
    if (typeof asset.annualized_vol_pct === 'number' && Number.isFinite(asset.annualized_vol_pct)) {
      bits.push(`波动 ${asset.annualized_vol_pct.toFixed(1)}%`);
    }
    if (typeof asset.sharpe_ratio === 'number' && Number.isFinite(asset.sharpe_ratio)) {
      bits.push(`夏普 ${asset.sharpe_ratio.toFixed(2)}`);
    }
  } else {
    if (typeof asset.market_cap_yi === 'number' && Number.isFinite(asset.market_cap_yi)) {
      bits.push(`市值 ${asset.market_cap_yi.toFixed(0)}亿`);
    }
    if (typeof asset.pe_ttm === 'number' && Number.isFinite(asset.pe_ttm)) {
      bits.push(`PE ${asset.pe_ttm.toFixed(1)}x`);
    } else if (bits.length === 0 && typeof asset.annualized_vol_pct === 'number' && Number.isFinite(asset.annualized_vol_pct)) {
      bits.push(`波动 ${asset.annualized_vol_pct.toFixed(1)}%`);
    }
  }
  bits.push(
    `回撤 ${typeof asset.max_drawdown_pct === 'number' && Number.isFinite(asset.max_drawdown_pct) ? `${asset.max_drawdown_pct.toFixed(1)}%` : '--'}`,
  );
  return bits;
}

export function FinGPTCompareCard({
  bundle,
  onOpenAuditFile,
  onPreviewCompare,
  onSearchTickers,
}: {
  bundle: CompareBundle;
  onOpenAuditFile?: (relPath: string) => void;
  onPreviewCompare?: (
    payload: ComparePreviewPayload,
    opts?: { signal?: AbortSignal },
  ) => Promise<CompareBundle>;
  onSearchTickers?: (query: string, signal?: AbortSignal) => Promise<MentionTickerItem[]>;
}) {
  const initialWindow = (bundle?.window as CompareWindowId) || '1y';
  const initialSymbols = (bundle?.assets || []).map((a) => a.symbol);
  const initialBenchmark = normalizeBenchmarkId(bundle?.benchmark_symbol || bundle?.benchmark?.symbol);
  const initialBase = String(bundle?.base_symbol || bundle?.assets?.[0]?.symbol || '').trim().toUpperCase();
  const initialKey = buildCompareCacheKey({
    symbols: initialSymbols,
    windowId: initialWindow,
    startDate: bundle?.start_date,
    endDate: bundle?.end_date,
    benchmarkSymbol: initialBenchmark,
    baseSymbol: initialBase,
  });

  const [bundleCache, setBundleCache] = useState<Record<string, CompareBundle>>(() => ({
    [initialKey]: bundle,
  }));
  const [selectedKey, setSelectedKey] = useState<string>(initialKey);
  const [switchingKey, setSwitchingKey] = useState<string | null>(null);
  const [customOpen, setCustomOpen] = useState(false);
  const [cardSearchOpen, setCardSearchOpen] = useState(false);
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});
  const [hoverCorr, setHoverCorr] = useState<{ r: number; c: number } | null>(null);
  const [activeChartScale, setActiveChartScale] = useState<'linear' | 'log'>('linear');
  const abortRef = useRef<AbortController | null>(null);
  const customWrapRef = useRef<HTMLDivElement | null>(null);
  const chartPaneRef = useRef<HTMLDivElement | null>(null);

  const activeBundle = bundleCache[selectedKey] || bundle;
  const selectedWindow = (activeBundle?.window as CompareWindowId) || initialWindow;
  const activeBenchmark = normalizeBenchmarkId(activeBundle?.benchmark_symbol || activeBundle?.benchmark?.symbol);

  useEffect(() => {
    const nextWin = (bundle?.window as CompareWindowId) || '1y';
    const nextSyms = (bundle?.assets || []).map((a) => a.symbol);
    const nextBm = normalizeBenchmarkId(bundle?.benchmark_symbol || bundle?.benchmark?.symbol);
    const nextBase = String(bundle?.base_symbol || bundle?.assets?.[0]?.symbol || '').trim().toUpperCase();
    const nextKey = buildCompareCacheKey({
      symbols: nextSyms,
      windowId: nextWin,
      startDate: bundle?.start_date,
      endDate: bundle?.end_date,
      benchmarkSymbol: nextBm,
      baseSymbol: nextBase,
    });
    setBundleCache({ [nextKey]: bundle });
    setSelectedKey(nextKey);
    setSwitchingKey(null);
    setCustomOpen(false);
    setCardSearchOpen(false);
    setCollapsedGroups({});
    setHoverCorr(null);
  }, [bundle]);

  useEffect(() => {
    if (!customOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (customWrapRef.current && !customWrapRef.current.contains(ev.target as Node)) {
        setCustomOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.stopPropagation();
        setCustomOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [customOpen]);

  useEffect(
    () => () => {
      abortRef.current?.abort();
    },
    [],
  );

  const assets = useMemo(() => (Array.isArray(activeBundle?.assets) ? activeBundle.assets : []), [activeBundle]);
  const metrics = useMemo(() => (Array.isArray(activeBundle?.metrics) ? activeBundle.metrics : []), [activeBundle]);
  const annualReturns = useMemo(
    () => (Array.isArray(activeBundle?.annual_returns) ? activeBundle.annual_returns : []),
    [activeBundle],
  );
  const correlationMatrix = useMemo(() => {
    const cm = activeBundle?.correlation_matrix;
    if (!cm || !Array.isArray(cm.symbols) || cm.symbols.length < 3 || !Array.isArray(cm.matrix)) return null;
    return cm;
  }, [activeBundle]);

  const parsedChartSpec = useMemo(
    () => (activeBundle?.chart_spec ? parseInteractiveChartSpec(activeBundle.chart_spec) : null),
    [activeBundle?.chart_spec],
  );
  const defaultChartViewId = parsedChartSpec?.default_view || parsedChartSpec?.views?.[0]?.id || 'nav';
  const [activeChartView, setActiveChartView] = useState<string>(defaultChartViewId);
  const [activeTab, setActiveTab] = useState<CompareStudioTabId>(() => (parsedChartSpec ? 'chart' : 'matrix'));
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!parsedChartSpec?.views?.length) {
      setActiveChartView('nav');
      return;
    }
    if (!parsedChartSpec.views.some((v) => v.id === activeChartView)) {
      setActiveChartView(defaultChartViewId);
    }
  }, [parsedChartSpec, activeChartView, defaultChartViewId]);

  const hasAnnualTab = annualReturns.length >= 2;
  const hasCorrelationTab = Boolean(correlationMatrix);
  const currentBaseSymbol = String(activeBundle?.base_symbol || assets[0]?.symbol || '').trim();
  const compareProfile = activeBundle?.compare_profile || '';
  const showUnits = useMemo(() => shouldShowAssetUnits(assets, compareProfile), [assets, compareProfile]);
  const assetBySymbol = useMemo(() => new Map(assets.map((a) => [a.symbol, a])), [assets]);

  const groupedMetrics = useMemo(() => {
    const groups: Array<{ key: string; label: string; rows: CompareBundleMetricRow[] }> = [];
    for (const row of metrics) {
      const groupKey = row.group || row.dimension || 'other';
      let existing = groups.find((g) => g.key === groupKey);
      if (!existing) {
        const fallbackLabel =
          row.group_label ||
          (groupKey === 'market_liquidity' && compareProfile === 'commodity'
            ? '行情与波动'
            : GROUP_LABELS[groupKey] || DIMENSION_LABELS[groupKey] || groupKey);
        existing = { key: groupKey, label: fallbackLabel, rows: [] };
        groups.push(existing);
      }
      existing.rows.push(row);
    }
    return groups;
  }, [metrics, compareProfile]);

  if (assets.length < 2) return null;

  const effectiveTab: CompareStudioTabId = (() => {
    if (activeTab === 'chart' && !parsedChartSpec) return 'matrix';
    if (activeTab === 'annual' && !hasAnnualTab) return parsedChartSpec ? 'chart' : 'matrix';
    if (activeTab === 'correlation' && !hasCorrelationTab) return parsedChartSpec ? 'chart' : 'matrix';
    return activeTab;
  })();

  const dr = activeBundle.date_range || {};
  const rangeText =
    dr.start && dr.end ? `${shortIsoDate(dr.start)} ~ ${shortIsoDate(dr.end)}` : '';
  const daysSuffix =
    typeof dr.trading_days === 'number' && dr.trading_days > 0 ? ` (${dr.trading_days}日)` : '';
  const windowLabel = activeBundle.window_label || activeBundle.window || '';
  const triggerDateLabel = rangeText ? `${rangeText}${daysSuffix}` : windowLabel || '选择区间';
  const providersText =
    Array.isArray(activeBundle.providers) && activeBundle.providers.length
      ? activeBundle.providers.slice(0, 3).join(' / ')
      : 'DataHub';
  const reportDates = Array.from(
    new Set(assets.map((a) => a.report_date).filter((d): d is string => Boolean(d && d.trim()))),
  );
  const gaps = Array.isArray(activeBundle.gaps) ? activeBundle.gaps.filter(Boolean) : [];
  const pairwiseCorr =
    typeof activeBundle.pairwise_correlation === 'number' && Number.isFinite(activeBundle.pairwise_correlation)
      ? activeBundle.pairwise_correlation
      : null;

  const chartLineageFile: WorkspaceFileItem | undefined = activeBundle.chart_path
    ? {
        path: activeBundle.chart_path,
        name: activeBundle.chart_path.split('/').pop() || 'compare_nav.chart.json',
        category: 'artifacts',
      }
    : undefined;

  const toTickerPayloads = (list: CompareBundleAsset[]): ReferencedTickerPayload[] =>
    list.map((a) => ({
      symbol: a.symbol,
      name: a.name,
      market: a.market,
      asset_type: a.asset_type || a.asset_class,
    }));

  const fetchPreview = async (overrides: {
    tickers?: ReferencedTickerPayload[];
    window?: CompareWindowId;
    startDate?: string | null;
    endDate?: string | null;
    benchmarkSymbol?: string | null;
    baseSymbol?: string | null;
  }) => {
    if (!onPreviewCompare) return;
    const nextTickers = overrides.tickers || toTickerPayloads(assets);
    if (nextTickers.length < 2) return;
    const nextWin = overrides.window || selectedWindow;
    const nextStart =
      nextWin === 'custom'
        ? (overrides.startDate !== undefined ? overrides.startDate : activeBundle.start_date) || undefined
        : undefined;
    const nextEnd =
      nextWin === 'custom'
        ? (overrides.endDate !== undefined ? overrides.endDate : activeBundle.end_date) || undefined
        : undefined;
    const nextBenchmark =
      overrides.benchmarkSymbol !== undefined
        ? normalizeBenchmarkId(overrides.benchmarkSymbol)
        : activeBenchmark;
    const candidateBase =
      overrides.baseSymbol !== undefined
        ? String(overrides.baseSymbol || '').trim()
        : currentBaseSymbol;
    const tickerSymSet = new Set(nextTickers.map((t) => t.symbol.trim().toUpperCase()));
    const nextBase =
      candidateBase && tickerSymSet.has(candidateBase.toUpperCase())
        ? candidateBase
        : nextTickers[0].symbol;

    const cacheKey = buildCompareCacheKey({
      symbols: nextTickers.map((t) => t.symbol),
      windowId: nextWin,
      startDate: nextStart,
      endDate: nextEnd,
      benchmarkSymbol: nextBenchmark,
      baseSymbol: nextBase,
    });
    if (cacheKey === selectedKey && !switchingKey) return;
    if (bundleCache[cacheKey]) {
      setSelectedKey(cacheKey);
      return;
    }

    abortRef.current?.abort();
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    abortRef.current = ctrl;
    setSwitchingKey(cacheKey);
    try {
      const dims = Array.isArray(activeBundle.dimensions)
        ? (activeBundle.dimensions as CompareDimensionId[])
        : undefined;
      const fresh = await onPreviewCompare(
        {
          tickers: nextTickers,
          window: nextWin,
          dimensions: dims,
          startDate: nextStart,
          endDate: nextEnd,
          asOf: activeBundle.as_of || undefined,
          ...(nextBenchmark ? { benchmarkSymbol: nextBenchmark, benchmark_symbol: nextBenchmark } : {}),
          ...(nextBase ? { baseSymbol: nextBase, base_symbol: nextBase } : {}),
        },
        { signal: ctrl?.signal },
      );
      if (ctrl?.signal.aborted) return;
      setBundleCache((prev) => ({ ...prev, [cacheKey]: fresh }));
      setSelectedKey(cacheKey);
    } catch (err) {
      if (ctrl?.signal.aborted) return;
      notifyToast(err instanceof Error ? err.message : '刷新对比数据失败');
    } finally {
      if (!ctrl?.signal.aborted) setSwitchingKey(null);
    }
  };

  const handleSelectWindow = (
    nextWin: CompareWindowId,
    customRange?: { startDate: string; endDate?: string },
  ) => {
    void fetchPreview({
      window: nextWin,
      startDate: nextWin === 'custom' ? customRange?.startDate : null,
      endDate: nextWin === 'custom' ? customRange?.endDate : null,
    });
  };

  const handleSelectBenchmark = (bmId: string) => {
    void fetchPreview({ benchmarkSymbol: bmId });
  };

  const handleSelectBaseSymbol = (sym: string) => {
    void fetchPreview({ baseSymbol: sym });
  };

  const handleAddTicker = (ticker: ReferencedTickerPayload) => {
    const cleanSym = ticker.symbol.trim().toUpperCase();
    if (!cleanSym) return;
    if (assets.length >= 6 || assets.some((a) => a.symbol.trim().toUpperCase() === cleanSym)) {
      setCardSearchOpen(false);
      return;
    }
    const nextTickers: ReferencedTickerPayload[] = [
      ...toTickerPayloads(assets),
      {
        symbol: ticker.symbol.trim(),
        name: ticker.name || ticker.symbol.trim(),
        market: ticker.market,
        asset_type: ticker.asset_type,
      },
    ];
    setCardSearchOpen(false);
    void fetchPreview({ tickers: nextTickers });
  };

  const handleRemoveTicker = (symbol: string) => {
    if (assets.length <= 2) return;
    const target = symbol.trim().toUpperCase();
    const nextTickers = toTickerPayloads(assets).filter((t) => t.symbol.trim().toUpperCase() !== target);
    if (nextTickers.length < 2) return;
    const nextBase =
      currentBaseSymbol.toUpperCase() === target ? nextTickers[0].symbol : currentBaseSymbol;
    void fetchPreview({ tickers: nextTickers, baseSymbol: nextBase });
  };

  const handleCopyMatrix = async () => {
    const md = buildMatrixMarkdown(activeBundle);
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      setCopied(true);
      notifyToast('已复制同口径对比矩阵');
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      notifyToast('复制失败，请检查浏览器剪贴板权限');
    }
  };

  const handleExportCsv = () => {
    const csv = buildCompareCsv(activeBundle);
    if (!csv) return;
    try {
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      const codes = assets
        .slice(0, 3)
        .map((item) => item.symbol.replace(/[^A-Za-z0-9]/g, ''))
        .join('_');
      a.href = url;
      a.download = `compare_${codes || 'assets'}_${selectedWindow}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      notifyToast('已导出同口径对比 CSV');
    } catch {
      notifyToast('导出 CSV 失败');
    }
  };

  const handleExportPng = async () => {
    const paneEl = chartPaneRef.current;
    if (!paneEl) return;
    const title = assets.map((a) => a.name || a.symbol).join(' vs ');
    const viewName = CHART_VIEW_LABELS[activeChartView] || '走势对比';
    const scaleTag = activeChartScale === 'log' ? '对数刻度' : '线性刻度';
    const subtitleBits = [triggerDateLabel, viewName];
    if (activeChartView === 'nav' || activeChartView === 'relative_strength') {
      subtitleBits.push(scaleTag);
    }
    const footnote = `来源：${providersText} · Research Workbench FinGPT`;
    const filename = `compare-${selectedWindow}.png`;
    try {
      const ok = await exportCompareChartPng({
        container: paneEl,
        title,
        subtitle: subtitleBits.filter(Boolean).join(' · '),
        footnote,
        filename,
      });
      notifyToast(ok ? '已导出 PNG 图表' : '导出 PNG 失败');
    } catch {
      notifyToast('导出 PNG 失败');
    }
  };

  const activeBenchmarkOverlay = activeBundle.benchmark || null;
  const showBenchmarkBar =
    effectiveTab === 'chart' &&
    activeChartView !== 'relative_strength' &&
    activeChartView !== 'return_drawdown' &&
    Boolean(onPreviewCompare || activeBenchmarkOverlay);
  const showBaseSymbolBar =
    effectiveTab === 'chart' && activeChartView === 'relative_strength' && Boolean(onPreviewCompare);

  return (
    <section
      className={`fg-compare-studio${switchingKey ? ' is-loading' : ''}`}
      data-compare-studio="true"
      data-compare-active-window={selectedWindow}
      data-compare-profile={compareProfile || undefined}
      data-compare-active-benchmark={activeBenchmark || 'none'}
      data-compare-base-symbol={currentBaseSymbol || undefined}
      aria-label="多标的同口径对比看板"
    >
      <header className="fg-compare-studio-head">
        <div className="fg-compare-studio-meta">
          <span className="fg-compare-studio-title">同口径对比</span>
          {switchingKey ? (
            <span className="fg-compare-studio-range" role="status">
              刷新中…
            </span>
          ) : onPreviewCompare ? (
            <div className="fg-compare-card-custom-wrap" ref={customWrapRef}>
              <button
                type="button"
                className={`fg-compare-studio-range fg-compare-studio-range-btn is-num${customOpen ? ' is-active' : ''}`}
                data-compare-card-custom-trigger="true"
                aria-haspopup="dialog"
                aria-expanded={customOpen}
                aria-label="切换对比时间周期或自定义起止日期"
                data-tooltip="切换对比周期或自定义日期区间"
                onClick={() => setCustomOpen((v) => !v)}
              >
                <span>{triggerDateLabel}</span>
                <ShellIcon name="chevronDown" className="ui-icon fg-compare-range-chev" />
              </button>
              {customOpen && (
                <div
                  className="fg-compare-card-date-pop"
                  role="dialog"
                  aria-label="选择对比时间周期或自定义起止日期"
                  data-compare-card-date-pop="true"
                >
                  <div
                    className="fg-compare-pop-presets"
                    role="tablist"
                    aria-label="快捷时间窗口"
                    data-compare-card-windows="true"
                  >
                    {WINDOW_TABS.map((wt) => {
                      const isActive = selectedWindow === wt.id;
                      return (
                        <button
                          key={wt.id}
                          type="button"
                          role="tab"
                          aria-selected={isActive}
                          disabled={Boolean(switchingKey)}
                          className={`fg-compare-studio-win-btn${isActive ? ' is-active' : ''}`}
                          data-compare-card-window={wt.id}
                          onClick={() => {
                            setCustomOpen(false);
                            handleSelectWindow(wt.id);
                          }}
                        >
                          {wt.label}
                        </button>
                      );
                    })}
                  </div>
                  <FinGPTDateRangeCalendar
                    initialStart={activeBundle.start_date || dr.start || undefined}
                    initialEnd={activeBundle.end_date || dr.end || undefined}
                    onApply={({ startDate: s, endDate: e }) => {
                      setCustomOpen(false);
                      handleSelectWindow('custom', { startDate: s, endDate: e });
                    }}
                  />
                </div>
              )}
            </div>
          ) : (
            <span className="fg-compare-studio-range is-num">{triggerDateLabel}</span>
          )}
        </div>
        <div className="fg-compare-studio-controls">
          <div className="fg-compare-studio-tabs" role="tablist" aria-label="对比视图切换">
            {parsedChartSpec && (
              <button
                type="button"
                role="tab"
                aria-selected={effectiveTab === 'chart'}
                className={`fg-compare-studio-tab${effectiveTab === 'chart' ? ' is-active' : ''}`}
                data-compare-tab="chart"
                onClick={() => setActiveTab('chart')}
              >
                走势对比
              </button>
            )}
            <button
              type="button"
              role="tab"
              aria-selected={effectiveTab === 'matrix'}
              className={`fg-compare-studio-tab${effectiveTab === 'matrix' ? ' is-active' : ''}`}
              data-compare-tab="matrix"
              onClick={() => setActiveTab('matrix')}
            >
              核心矩阵
            </button>
            {hasAnnualTab && (
              <button
                type="button"
                role="tab"
                aria-selected={effectiveTab === 'annual'}
                className={`fg-compare-studio-tab${effectiveTab === 'annual' ? ' is-active' : ''}`}
                data-compare-tab="annual"
                onClick={() => setActiveTab('annual')}
              >
                分年度
              </button>
            )}
            {hasCorrelationTab && (
              <button
                type="button"
                role="tab"
                aria-selected={effectiveTab === 'correlation'}
                className={`fg-compare-studio-tab${effectiveTab === 'correlation' ? ' is-active' : ''}`}
                data-compare-tab="correlation"
                onClick={() => setActiveTab('correlation')}
              >
                相关性
              </button>
            )}
          </div>
          <div className="fg-compare-studio-actions">
            {effectiveTab === 'chart' && parsedChartSpec && (
              <button
                type="button"
                className="fg-compare-studio-action"
                data-compare-export-png="true"
                data-tooltip="导出 PNG 图表"
                aria-label="导出 PNG 图表"
                onClick={() => void handleExportPng()}
              >
                <ShellIcon name="image" />
                <span>PNG</span>
              </button>
            )}
            <button
              type="button"
              className="fg-compare-studio-action"
              data-compare-copy="true"
              data-tooltip="复制 Markdown 对比表"
              onClick={() => void handleCopyMatrix()}
            >
              <ShellIcon name={copied ? 'check' : 'copy'} />
              <span>{copied ? '已复制' : '复制表'}</span>
            </button>
            <button
              type="button"
              className="fg-compare-studio-action"
              data-compare-export-csv="true"
              data-tooltip="导出 CSV 完整数据"
              onClick={handleExportCsv}
            >
              <ShellIcon name="download" />
              <span>CSV</span>
            </button>
            {activeBundle.bundle_path && onOpenAuditFile && (
              <button
                type="button"
                className="fg-compare-studio-action"
                data-compare-open-bundle="true"
                data-tooltip="查看原始底表 JSON"
                onClick={() => onOpenAuditFile(activeBundle.bundle_path!)}
              >
                <ShellIcon name="table" />
                <span>底表</span>
              </button>
            )}
          </div>
        </div>
      </header>

      {onPreviewCompare && (
        <div className="fg-compare-card-targets" data-compare-card-targets="true">
          {assets.map((asset, idx) => {
            const title = asset.name && asset.name !== asset.symbol ? asset.name : asset.symbol;
            const showCode = Boolean(asset.name && asset.name !== asset.symbol);
            const canRemove = assets.length > 2;
            return (
              <React.Fragment key={asset.symbol}>
                {idx > 0 && (
                  <span className="fg-compare-vs" aria-hidden="true">
                    vs
                  </span>
                )}
                <span className="fg-compare-target fg-inline-token--ticker" data-compare-card-target={asset.symbol}>
                  <InlineTokenGlyph
                    token={{
                      kind: 'ticker',
                      symbol: asset.symbol,
                      label: title,
                      asset_type: asset.asset_type || asset.asset_class,
                      market: asset.market,
                    }}
                    size={13}
                  />
                  <span className="fg-compare-target-name">{title}</span>
                  {showCode && <span className="fg-compare-target-code is-num">{asset.symbol}</span>}
                  {canRemove && (
                    <button
                      type="button"
                      className="fg-compare-target-remove"
                      data-compare-card-remove={asset.symbol}
                      disabled={Boolean(switchingKey)}
                      aria-label={`移除对比标的 ${title}`}
                      onClick={() => handleRemoveTicker(asset.symbol)}
                    >
                      <ShellIcon name="close" />
                    </button>
                  )}
                </span>
              </React.Fragment>
            );
          })}

          {assets.length < 6 && onSearchTickers && cardSearchOpen && (
            <FinGPTInlineTickerSearch
              selectedSymbols={assets.map((a) => a.symbol)}
              showVsPrefix
              menuDirection="down"
              placeholder="输入代码或名称…"
              onSearchTickers={onSearchTickers}
              onPick={handleAddTicker}
              onClose={() => setCardSearchOpen(false)}
              inputDataAttr="data-compare-card-search-input"
              menuDataAttr="data-compare-card-search-menu"
            />
          )}

          {assets.length < 6 && onSearchTickers && !cardSearchOpen && (
            <button
              type="button"
              className="fg-compare-add-btn fg-compare-card-add-btn"
              data-compare-card-add-ticker="true"
              disabled={Boolean(switchingKey)}
              aria-label="添加对比标的"
              onClick={() => setCardSearchOpen(true)}
            >
              <ShellIcon name="plus" />
              <span>标的</span>
            </button>
          )}
        </div>
      )}

      <div
        className="fg-compare-kpi-strip"
        data-compare-kpi-strip="true"
        style={{ '--fg-cmp-cols': String(Math.min(assets.length, 4)) } as React.CSSProperties}
      >
        {assets.map((asset) => {
          const retTone = directionalTone(asset.period_return_pct, 'period_return_pct');
          const subBits = buildAssetKpiSubBits(asset);
          const unitTag = showUnits ? resolveAssetUnitTag(asset) : '';
          return (
            <div key={asset.symbol} className="fg-compare-kpi-cell" data-compare-kpi={asset.symbol}>
              <div className="fg-compare-kpi-head">
                <strong className="fg-compare-kpi-name" data-tooltip={asset.name}>
                  {asset.name}
                </strong>
                <span className="fg-compare-kpi-code is-num">{asset.symbol}</span>
              </div>
              <div className="fg-compare-kpi-values">
                <span className="fg-compare-kpi-price is-num">{formatPriceText(asset)}</span>
                {unitTag && (
                  <span className="fg-compare-kpi-unit" data-compare-kpi-unit={unitTag}>
                    {unitTag}
                  </span>
                )}
                <span className={`fg-compare-kpi-ret is-num is-${retTone}`} data-compare-return={asset.symbol}>
                  {formatSignedPct(asset.period_return_pct)}
                </span>
              </div>
              <div className="fg-compare-kpi-sub is-num">
                {subBits.map((bit, bIdx) => (
                  <React.Fragment key={bit}>
                    {bIdx > 0 && <span aria-hidden="true">·</span>}
                    <span>{bit}</span>
                  </React.Fragment>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      {effectiveTab === 'chart' && parsedChartSpec && (
        <div className="fg-compare-chart-pane" data-compare-pane="chart" ref={chartPaneRef}>
          {showBenchmarkBar && (
            <div className="fg-compare-chart-subbar" data-compare-benchmark-bar="true">
              <div className="fg-compare-chart-subbar-group" role="group" aria-label="叠加市场基准">
                <span className="fg-compare-chart-subbar-label">叠加基准</span>
                {onPreviewCompare ? (
                  BENCHMARK_OPTIONS.map((opt) => {
                    const isActive = activeBenchmark === opt.id;
                    return (
                      <button
                        key={opt.id || 'none'}
                        type="button"
                        disabled={Boolean(switchingKey)}
                        aria-pressed={isActive}
                        className={`fg-compare-inline-opt${isActive ? ' is-active' : ''}`}
                        data-compare-benchmark={opt.id || 'none'}
                        onClick={() => handleSelectBenchmark(opt.id)}
                      >
                        {opt.label}
                      </button>
                    );
                  })
                ) : (
                  activeBenchmarkOverlay && (
                    <span className="fg-compare-chart-subbar-meta">{activeBenchmarkOverlay.name}</span>
                  )
                )}
              </div>
              {activeBenchmarkOverlay && (
                <span className="fg-compare-chart-subbar-meta is-num" data-compare-benchmark-summary="true">
                  {activeBenchmarkOverlay.name} {formatSignedPct(activeBenchmarkOverlay.total_return_pct)}
                  {typeof activeBenchmarkOverlay.max_drawdown_pct === 'number' &&
                  Number.isFinite(activeBenchmarkOverlay.max_drawdown_pct)
                    ? ` · 回撤 ${activeBenchmarkOverlay.max_drawdown_pct.toFixed(1)}%`
                    : ''}
                </span>
              )}
            </div>
          )}

          {showBaseSymbolBar && (
            <div className="fg-compare-chart-subbar" data-compare-base-bar="true">
              <div className="fg-compare-chart-subbar-group" role="group" aria-label="切换相对强弱基准标的">
                <span className="fg-compare-chart-subbar-label">强弱基准</span>
                {assets.map((asset) => {
                  const isActive = asset.symbol.toUpperCase() === currentBaseSymbol.toUpperCase();
                  return (
                    <button
                      key={asset.symbol}
                      type="button"
                      disabled={Boolean(switchingKey)}
                      aria-pressed={isActive}
                      className={`fg-compare-inline-opt${isActive ? ' is-active' : ''}`}
                      data-compare-base-select={asset.symbol}
                      onClick={() => handleSelectBaseSymbol(asset.symbol)}
                    >
                      {asset.name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <FinGPTInteractiveChart
            spec={parsedChartSpec}
            embedded
            allowLogScale
            lineageFile={chartLineageFile}
            onOpenLineageFile={onOpenAuditFile}
            onActiveViewChange={setActiveChartView}
            onScaleChange={setActiveChartScale}
          />
        </div>
      )}

      {effectiveTab === 'matrix' && (
        <div className="fg-compare-matrix-pane" data-compare-pane="matrix">
          <div className="fg-compare-matrix-scroll">
            <table className="fg-compare-matrix-table" data-compare-matrix-table="true">
              <thead>
                <tr>
                  <th scope="col" className="fg-compare-col-dim">
                    指标
                  </th>
                  {assets.map((asset) => {
                    const unitTag = showUnits ? resolveAssetUnitTag(asset) : '';
                    return (
                      <th key={asset.symbol} scope="col" className="fg-compare-col-asset">
                        <span className="fg-compare-th-name">{asset.name}</span>
                        <span className="fg-compare-th-code is-num">{asset.symbol}</span>
                        {unitTag && (
                          <span className="fg-compare-th-unit" data-compare-asset-unit={unitTag}>
                            {unitTag}
                          </span>
                        )}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {groupedMetrics.map((group) => {
                  const scopeHint = compareProfile === 'mixed' ? MIXED_GROUP_SCOPE_HINTS[group.key] : '';
                  const isCollapsible = Boolean(scopeHint);
                  const isCollapsed = isCollapsible && Boolean(collapsedGroups[group.key]);
                  return (
                    <React.Fragment key={group.key}>
                      <tr className="fg-compare-group-row" data-compare-group={group.key}>
                        <th scope="rowgroup" colSpan={assets.length + 1}>
                          {isCollapsible ? (
                            <button
                              type="button"
                              className="fg-compare-group-toggle"
                              data-compare-group-toggle={group.key}
                              aria-expanded={!isCollapsed}
                              onClick={() =>
                                setCollapsedGroups((prev) => ({ ...prev, [group.key]: !prev[group.key] }))
                              }
                            >
                              <span>{group.label}</span>
                              <span className="fg-compare-group-scope">{scopeHint}</span>
                              <ShellIcon
                                name="chevronDown"
                                className={`ui-icon fg-compare-group-chev${isCollapsed ? ' is-collapsed' : ''}`}
                              />
                            </button>
                          ) : (
                            <span>{group.label}</span>
                          )}
                        </th>
                      </tr>
                      {!isCollapsed &&
                        group.rows.map((row) => {
                          const bestSet = new Set(row.best_symbols || []);
                          const isTextRow = row.format === 'text';
                          return (
                            <tr key={row.key} data-compare-metric={row.key}>
                              <th scope="row" className="fg-compare-row-label">
                                {row.label}
                              </th>
                              {assets.map((asset) => {
                                const rawVal = row.values?.[asset.symbol];
                                const isBest = !isTextRow && bestSet.has(asset.symbol);
                                const isMissing = isMissingMetricVal(rawVal);
                                const tone = isTextRow ? 'flat' : directionalTone(rawVal, row.key);
                                const formatted = formatMetricValue(rawVal, row);
                                return (
                                  <td
                                    key={asset.symbol}
                                    className={`fg-compare-val-cell${isTextRow ? ' is-text' : ' is-num'}${isBest ? ' is-best' : ''}${isMissing ? ' is-missing' : ''}${tone !== 'flat' ? ` is-${tone}` : ''}`}
                                    data-compare-best={isBest ? 'true' : undefined}
                                    data-tooltip={isTextRow && !isMissing ? formatted : undefined}
                                  >
                                    {formatted}
                                  </td>
                                );
                              })}
                            </tr>
                          );
                        })}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {effectiveTab === 'annual' && hasAnnualTab && (
        <div className="fg-compare-matrix-pane" data-compare-pane="annual">
          <div className="fg-compare-matrix-scroll">
            <table className="fg-compare-matrix-table fg-compare-annual-table" data-compare-annual-table="true">
              <thead>
                <tr>
                  <th scope="col" className="fg-compare-col-dim">
                    年度
                  </th>
                  {assets.map((asset) => {
                    const unitTag = showUnits ? resolveAssetUnitTag(asset) : '';
                    return (
                      <th key={asset.symbol} scope="col" className="fg-compare-col-asset">
                        <span className="fg-compare-th-name">{asset.name}</span>
                        <span className="fg-compare-th-code is-num">{asset.symbol}</span>
                        {unitTag && <span className="fg-compare-th-unit">{unitTag}</span>}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {annualReturns.map((row) => {
                  const bestSet = new Set(row.best_symbols || []);
                  return (
                    <tr key={row.year} data-compare-annual-year={row.year}>
                      <th scope="row" className="fg-compare-row-label is-num">
                        <span>{row.year}</span>
                        {row.label_suffix && (
                          <span className="fg-compare-annual-suffix" data-compare-annual-partial="true">
                            · {row.label_suffix}
                          </span>
                        )}
                      </th>
                      {assets.map((asset) => {
                        const rawVal = row.values?.[asset.symbol];
                        const isBest = bestSet.has(asset.symbol);
                        const isMissing = isMissingMetricVal(rawVal);
                        const tone = directionalTone(rawVal, 'period_return_pct');
                        return (
                          <td
                            key={asset.symbol}
                            className={`fg-compare-val-cell is-num${isBest ? ' is-best' : ''}${isMissing ? ' is-missing' : ''}${tone !== 'flat' ? ` is-${tone}` : ''}`}
                            data-compare-best={isBest ? 'true' : undefined}
                          >
                            {formatSignedPct(rawVal)}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {effectiveTab === 'correlation' && correlationMatrix && (
        <div className="fg-compare-matrix-pane" data-compare-pane="correlation">
          <div className="fg-compare-matrix-scroll">
            <table
              className="fg-compare-matrix-table fg-compare-corr-table"
              data-compare-corr-table="true"
              onMouseLeave={() => setHoverCorr(null)}
            >
              <thead>
                <tr>
                  <th scope="col" className="fg-compare-col-dim">
                    日收益相关性
                  </th>
                  {correlationMatrix.symbols.map((sym, cIdx) => {
                    const matched = assetBySymbol.get(sym);
                    const isColActive = hoverCorr?.c === cIdx;
                    return (
                      <th
                        key={sym}
                        scope="col"
                        className={`fg-compare-col-asset fg-compare-corr-th${isColActive ? ' is-crosshair' : ''}`}
                      >
                        <span className="fg-compare-th-name">{matched?.name || sym}</span>
                        <span className="fg-compare-th-code is-num">{sym}</span>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {correlationMatrix.symbols.map((rowSym, rIdx) => {
                  const rowAsset = assetBySymbol.get(rowSym);
                  const isRowActive = hoverCorr?.r === rIdx;
                  const matrixRow = correlationMatrix.matrix[rIdx] || [];
                  return (
                    <tr key={rowSym} data-compare-corr-row={rowSym}>
                      <th
                        scope="row"
                        className={`fg-compare-row-label fg-compare-corr-rowhead${isRowActive ? ' is-crosshair' : ''}`}
                      >
                        <span className="fg-compare-corr-rowname">{rowAsset?.name || rowSym}</span>
                        <span className="fg-compare-corr-rowcode is-num">{rowSym}</span>
                      </th>
                      {correlationMatrix.symbols.map((colSym, cIdx) => {
                        const isDiag = rIdx === cIdx;
                        const rawVal = isDiag ? 1 : matrixRow[cIdx];
                        const isMissing = !isDiag && (typeof rawVal !== 'number' || !Number.isFinite(rawVal));
                        const band = correlationBand(rawVal, isDiag);
                        const isHovered = hoverCorr?.r === rIdx && hoverCorr?.c === cIdx;
                        const isCrosshair = !isHovered && (hoverCorr?.r === rIdx || hoverCorr?.c === cIdx);
                        return (
                          <td
                            key={colSym}
                            className={`fg-compare-val-cell fg-compare-corr-cell is-num${isMissing ? ' is-missing' : ''}${isHovered ? ' is-hovered' : ''}${isCrosshair ? ' is-crosshair' : ''}`}
                            data-corr-band={band}
                            data-corr-cell={`${rowSym}:${colSym}`}
                            onMouseEnter={() => setHoverCorr({ r: rIdx, c: cIdx })}
                          >
                            {isDiag ? '1.00' : isMissing ? '--' : (rawVal as number).toFixed(2)}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="fg-compare-corr-note">
            基于对齐交易日收益率计算的 Pearson 相关系数（1.00 为完全正相关，0 为无线性相关，-1.00 为完全负相关）。
          </p>
        </div>
      )}

      <footer className="fg-compare-studio-foot">
        <span className="is-num">
          来源：{providersText}
          {reportDates.length > 0 ? ` · 财报期 ${reportDates.slice(0, 2).join(' / ')}` : ''}
          {pairwiseCorr !== null && !hasCorrelationTab ? ` · 日收益相关系数 ${pairwiseCorr.toFixed(2)}` : ''}
        </span>
        {gaps.length > 0 && (
          <span className="fg-compare-studio-gaps" data-compare-gaps="true">
            缺口：{gaps.join('；')}
          </span>
        )}
      </footer>
    </section>
  );
}
