import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Badge, Button, Field, RefreshButton, Select, StateView, StatusBanner, ToggleSwitch } from '../components';
import { FinGPTInteractiveChart } from '../FinGPTInteractiveChart';
import type { ChartSeriesSpec, ChartViewSpec, InteractiveChartSpec } from '../fingpt-m2-types';
import { ShellIcon } from '../icons';
import { request } from '../ResearchDrafts';
import { usableEntries, type Entry, type Gap, type Snapshot } from '../rsi-model';
import '../styles/rsi-workbench-m5m7.css';

export interface BacktestVehicleOption {
  symbol: string;
  name: string;
  listed_at: string;
  bar_count: number;
  bar_start: string;
  bar_end: string;
  nav_count: number;
  lot: number;
  currency: string;
  kind?: 'etf' | 'stock' | 'fund';
}

export interface BacktestVehiclesResponse {
  pit_available: boolean;
  items: BacktestVehicleOption[];
  reason?: string;
}

export interface BacktestPlanRequest {
  decision_id: string;
  symbol: string;
  account_id: string;
  initial_cash: number;
  fee_bps: number;
  slippage_bps: number;
  fill_price_basis: 'open' | 'close';
  include_dividends: boolean;
  bind_pit_replay_receipt: boolean;
}

export interface CompareEtfRequest {
  decision_id: string;
  symbols: string[];
  account_id: string;
  initial_cash: number;
  fee_bps: number;
  slippage_bps: number;
  fill_price_basis: 'open' | 'close';
  include_dividends: boolean;
}

export interface CompareEtfItem {
  symbol: string;
  name: string;
  listed_at: string | null;
  eligible: boolean;
  cumulative_return_pct: number | null;
  cagr_pct: number | null;
  max_drawdown_pct: number | null;
  sharpe_zero_rf: number | null;
  tracking_diff_pct: number | null;
  total_fees: number | null;
  total_dividends: number | null;
  trade_count: number;
  restricted_count: number;
  gap_count: number;
  error: string | null;
}

export interface CompareEtfResponse {
  decision_id: string;
  account_id: string;
  initial_cash: number;
  benchmark_return_pct: number | null;
  theory_return_pct: number | null;
  best_symbol: string | null;
  items: CompareEtfItem[];
}

export interface BacktestLedger {
  cash?: number | null;
  positions?: Record<string, number>;
  fees?: number | null;
  settlement?: number | null;
  dividends?: number | null;
  fx?: number | null;
  fx_pnl?: number | null;
  price?: number | null;
  nav?: number | null;
}

export interface BacktestEventEntry {
  event?: Record<string, unknown>;
  target?: number | null;
  reason?: string;
  theory_nav?: number | null;
  posted?: boolean;
  ledger?: BacktestLedger | null;
}

export interface BacktestDifferences {
  tracking?: number | null;
  exposure?: number | null;
  execution_and_cash?: number | null;
  slippage?: number | null;
  fees?: number | null;
  account_vs_theory?: number | null;
}

export interface BacktestPreview {
  theory?: {
    periods?: { period: string; target?: number }[];
    nav?: number | null;
    index_nav?: number | null;
  } | null;
  vehicle?: {
    symbol?: string;
    name?: string;
    kind?: string;
    listed_at?: string;
    lot?: number;
    currency?: string;
    nav?: number | null;
  } | null;
  account?: {
    id?: string;
    cash?: number | null;
    nav?: number | null;
  } | null;
  ledger?: BacktestLedger | null;
  differences?: BacktestDifferences | null;
  curve?: {
    date: string;
    kind?: string;
    posted?: boolean;
    reason?: string;
    target?: number | null;
    theory_nav?: number | null;
    vehicle_nav?: number | null;
    account_nav?: number | null;
    index_nav?: number | null;
    cash?: number | null;
    position?: number | null;
  }[];
  entries?: BacktestEventEntry[];
  gaps?: Gap[];
}

export interface BacktestPlanResponse {
  vehicle: {
    symbol: string;
    kind: string;
    listed_at: string;
    eligible: boolean;
    lot: number;
    currency: string;
    name?: string;
  };
  account: { id: string; cash: number };
  events: Record<string, unknown>[];
  events_sha256: string;
  preview: BacktestPreview;
  pit_evidence_refs: string[];
  receipt_bound: boolean;
}

export interface BacktestDispatchPayload {
  decision_id: string;
  vehicle: BacktestPlanResponse['vehicle'];
  account: BacktestPlanResponse['account'];
  events: Record<string, unknown>[];
  events_sha256?: string;
  pit_evidence_refs?: string[];
  receipt_bound?: boolean;
}

export type BacktestFetcher = <T>(
  path: string,
  signal: AbortSignal,
  body?: object,
  method?: string,
) => Promise<T>;

export interface RsiBacktestPanelProps {
  draftId: string;
  snapshot: Snapshot;
  onSubmitBacktest?: (payload: BacktestDispatchPayload) => Promise<void> | void;
  submitting?: boolean;
  manualFallback?: ReactNode;
  fetcher?: BacktestFetcher;
}

export interface AttributionRow {
  key: 'cash' | 'position' | 'fees' | 'dividends' | 'fx' | 'nav';
  label: string;
  value: number | null;
  delta: number | null;
  unit: 'currency' | 'shares' | 'rate';
  note: string;
}

export interface UnfilledEventNotice {
  date: string;
  kind: string;
  reason: string;
}

export interface BacktestPerformanceMetrics {
  accountReturnPct: number | null;
  theoryReturnPct: number | null;
  maxDrawdownPct: number | null;
  trackingDiff: number | null;
  tradeCount: number;
  totalFees: number | null;
  totalDividends: number | null;
}

interface NormalizedCurvePoint {
  date: string;
  account_nav: number | null;
  vehicle_nav: number | null;
  theory_nav: number | null;
  index_nav: number | null;
}

interface RawBacktestResult {
  status?: string;
  gaps?: Gap[];
  decision?: string;
  decision_id?: string;
  version?: string;
  theory?: BacktestPreview['theory'];
  vehicle?: BacktestPreview['vehicle'];
  account?: BacktestPreview['account'] | string;
  ledger?: BacktestLedger | null;
  entries?: BacktestEventEntry[];
  differences?: BacktestDifferences | null;
}

export function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function formatNumber(value: unknown, digits = 2): string {
  if (!isFiniteNumber(value)) return '--';
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatSignedDelta(value: unknown, digits = 2, suffix = ''): string {
  if (!isFiniteNumber(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}${suffix}`;
}

export function formatReturnPct(nav: unknown, initialCash: unknown): string {
  if (!isFiniteNumber(nav) || !isFiniteNumber(initialCash) || initialCash <= 0) return '--';
  const pct = ((nav - initialCash) / initialCash) * 100;
  return formatSignedDelta(pct, 2, '%');
}

export function deltaToneClass(value: unknown): string {
  if (!isFiniteNumber(value) || value === 0) return 'rsi-num-muted';
  return value > 0 ? 'rsi-num-pos' : 'rsi-num-neg';
}

export function extractSixFactorAttribution(
  preview: BacktestPreview | null | undefined,
  initialCash: number | null,
): AttributionRow[] {
  const ledger = preview?.ledger ?? null;
  const diffs = preview?.differences ?? null;
  const positions = ledger?.positions ?? {};
  const totalShares = Object.values(positions).reduce(
    (sum, qty) => sum + (isFiniteNumber(qty) ? qty : 0),
    0,
  );
  const hasPositions = Object.keys(positions).length > 0;
  const positionSymbols = Object.entries(positions)
    .map(([sym, qty]) => `${sym}: ${formatNumber(qty, 0)}`)
    .join(' · ');

  const cashVal = isFiniteNumber(ledger?.cash)
    ? ledger.cash
    : isFiniteNumber(preview?.account?.cash)
      ? preview.account.cash
      : null;
  const navVal = isFiniteNumber(ledger?.nav)
    ? ledger.nav
    : isFiniteNumber(preview?.account?.nav)
      ? preview.account.nav
      : null;
  const feesVal = isFiniteNumber(ledger?.fees) ? ledger.fees : null;
  const divVal = isFiniteNumber(ledger?.dividends) ? ledger.dividends : null;
  const fxRate = isFiniteNumber(ledger?.fx) ? ledger.fx : null;
  const fxPnl = isFiniteNumber(ledger?.fx_pnl) ? ledger.fx_pnl : null;

  const cashDelta = isFiniteNumber(diffs?.execution_and_cash)
    ? diffs.execution_and_cash
    : isFiniteNumber(cashVal) && isFiniteNumber(initialCash)
      ? cashVal - initialCash
      : null;
  const feesDelta = isFiniteNumber(diffs?.fees)
    ? diffs.fees
    : isFiniteNumber(feesVal)
      ? -Math.abs(feesVal)
      : null;
  const navDelta = isFiniteNumber(diffs?.account_vs_theory)
    ? diffs.account_vs_theory
    : isFiniteNumber(navVal) && isFiniteNumber(initialCash)
      ? navVal - initialCash
      : null;

  return [
    {
      key: 'cash',
      label: '现金余额',
      value: cashVal,
      delta: cashDelta,
      unit: 'currency',
      note: isFiniteNumber(diffs?.execution_and_cash) ? '含执行与现金拖累差额' : '期末可用现金',
    },
    {
      key: 'position',
      label: '期末持仓',
      value: hasPositions ? totalShares : ledger ? 0 : null,
      delta: isFiniteNumber(diffs?.exposure) ? diffs.exposure : null,
      unit: 'shares',
      note: positionSymbols || (ledger ? '期末空仓' : '尚无成交持仓'),
    },
    {
      key: 'fees',
      label: '税费成本',
      value: feesVal,
      delta: feesDelta,
      unit: 'currency',
      note: isFiniteNumber(diffs?.slippage)
        ? `另计滑点影响 ${formatSignedDelta(diffs.slippage, 2)}`
        : '含佣金与税费',
    },
    {
      key: 'dividends',
      label: '累计分红',
      value: divVal,
      delta: isFiniteNumber(divVal) && divVal > 0 ? divVal : null,
      unit: 'currency',
      note: divVal && divVal > 0 ? '已按 PIT 核验分红入账' : '期间无分红或未计入分红',
    },
    {
      key: 'fx',
      label: '汇兑因素',
      value: fxRate,
      delta: fxPnl,
      unit: 'rate',
      note: fxRate === 1 ? '人民币本币结算（无汇兑折算）' : '按当期汇率折算本币',
    },
    {
      key: 'nav',
      label: '账户净值',
      value: navVal,
      delta: navDelta,
      unit: 'currency',
      note: isFiniteNumber(diffs?.tracking)
        ? `载体跟踪差额 ${formatSignedDelta(diffs.tracking, 2)}`
        : '账户总资产净值',
    },
  ];
}

export function formatDecisionOptionLabel(
  item: Pick<Entry, 'id' | 'created_at'>,
  index: number,
): string {
  const rawDate = typeof item.created_at === 'string' ? item.created_at.trim() : '';
  const datePart = rawDate ? rawDate.slice(0, 10) : '--';
  return `批准决定 #${index + 1} · ${datePart}`;
}

function resolveBaseCash(
  preview: BacktestPreview | null | undefined,
  initialCash: number | null,
): number | null {
  if (isFiniteNumber(initialCash) && initialCash > 0) return initialCash;
  const acctCash = preview?.account?.cash;
  if (isFiniteNumber(acctCash) && acctCash > 0) return acctCash;
  return null;
}

function buildEntryIndexNavMap(
  entries: BacktestEventEntry[] | undefined,
  baseCash: number | null,
): Map<string, number> {
  const map = new Map<string, number>();
  if (!Array.isArray(entries) || !isFiniteNumber(baseCash) || baseCash <= 0) return map;
  let bench = baseCash;
  for (const entry of entries) {
    const ev = entry?.event;
    if (!ev || typeof ev !== 'object') continue;
    const date = typeof ev.date === 'string' ? ev.date.trim() : '';
    if (!date) continue;
    if (ev.kind === 'mark' && isFiniteNumber(ev.index_return)) {
      bench = bench * (1 + ev.index_return);
      if (Number.isFinite(bench)) {
        map.set(date, Number(bench.toFixed(2)));
      }
    }
  }
  return map;
}

function resolveCurvePoints(
  preview: BacktestPreview | null | undefined,
  initialCash: number | null,
): NormalizedCurvePoint[] {
  if (!preview) return [];
  const baseCash = resolveBaseCash(preview, initialCash);
  const rawCurve = Array.isArray(preview.curve) ? preview.curve : [];

  const mergePoint = (list: NormalizedCurvePoint[], next: NormalizedCurvePoint) => {
    const prev = list[list.length - 1];
    if (prev && prev.date === next.date) {
      if (next.account_nav !== null) prev.account_nav = next.account_nav;
      if (next.vehicle_nav !== null) prev.vehicle_nav = next.vehicle_nav;
      if (next.theory_nav !== null) prev.theory_nav = next.theory_nav;
      if (next.index_nav !== null) prev.index_nav = next.index_nav;
      return;
    }
    list.push(next);
  };

  if (rawCurve.length > 0) {
    const curveHasIndex = rawCurve.some((pt) => isFiniteNumber(pt?.index_nav));
    const entryIndexMap = curveHasIndex ? null : buildEntryIndexNavMap(preview.entries, baseCash);
    const out: NormalizedCurvePoint[] = [];
    for (const pt of rawCurve) {
      const date = typeof pt?.date === 'string' ? pt.date.trim() : '';
      if (!date) continue;
      const indexNav = isFiniteNumber(pt.index_nav)
        ? pt.index_nav
        : entryIndexMap && entryIndexMap.has(date)
          ? entryIndexMap.get(date)!
          : null;
      mergePoint(out, {
        date,
        account_nav: isFiniteNumber(pt.account_nav) ? pt.account_nav : null,
        vehicle_nav: isFiniteNumber(pt.vehicle_nav) ? pt.vehicle_nav : null,
        theory_nav: isFiniteNumber(pt.theory_nav) ? pt.theory_nav : null,
        index_nav: indexNav,
      });
    }
    if (out.length >= 2) return out;
  }

  const rawEntries = Array.isArray(preview.entries) ? preview.entries : [];
  if (rawEntries.length === 0) return [];

  let units: number | null = null;
  let cumDiv = 0;
  let benchNav: number | null = baseCash;
  let hasBench = false;
  const out: NormalizedCurvePoint[] = [];

  for (const entry of rawEntries) {
    const ev = entry?.event;
    if (!ev || typeof ev !== 'object') continue;
    const kind = typeof ev.kind === 'string' ? ev.kind : '';
    const date = typeof ev.date === 'string' ? ev.date.trim() : '';
    if (!date) continue;

    if (
      kind === 'fill' &&
      entry.posted !== false &&
      units === null &&
      isFiniteNumber(ev.price) &&
      ev.price > 0 &&
      isFiniteNumber(baseCash) &&
      baseCash > 0
    ) {
      units = baseCash / ev.price;
    } else if (
      kind === 'dividend' &&
      entry.posted !== false &&
      units !== null &&
      isFiniteNumber(ev.per_share)
    ) {
      cumDiv += units * ev.per_share;
    } else if (kind === 'mark' && isFiniteNumber(ev.index_return) && benchNav !== null) {
      benchNav = benchNav * (1 + ev.index_return);
      if (Number.isFinite(benchNav)) hasBench = true;
    }

    if (kind === 'fill' || kind === 'mark' || kind === 'dividend') {
      const ledgerPrice = entry.ledger?.price;
      const vehicleNav =
        units !== null && isFiniteNumber(ledgerPrice)
          ? Number((units * ledgerPrice + cumDiv).toFixed(2))
          : null;
      mergePoint(out, {
        date,
        account_nav: isFiniteNumber(entry.ledger?.nav) ? entry.ledger.nav : null,
        vehicle_nav: vehicleNav,
        theory_nav: isFiniteNumber(entry.theory_nav) ? entry.theory_nav : null,
        index_nav: hasBench && isFiniteNumber(benchNav) ? Number(benchNav.toFixed(2)) : null,
      });
    }
  }

  return out;
}

export function buildDefaultCompareSymbols(
  items: BacktestVehicleOption[],
  currentSymbol: string,
  maxDefault = 3,
): string[] {
  const limit = Math.max(1, Math.min(maxDefault, 5));
  const out: string[] = [];
  const seen = new Set<string>();
  const trimmedCurrent = currentSymbol.trim();
  if (trimmedCurrent && items.some((item) => item.symbol === trimmedCurrent)) {
    out.push(trimmedCurrent);
    seen.add(trimmedCurrent);
  }
  for (const item of items) {
    if (out.length >= limit) break;
    if (!item.symbol || seen.has(item.symbol)) continue;
    seen.add(item.symbol);
    out.push(item.symbol);
  }
  return out;
}

export function toggleCompareSymbol(
  selected: string[],
  targetSymbol: string,
  maxCount = 5,
): string[] {
  const clean = targetSymbol.trim();
  if (!clean) return selected;
  if (selected.includes(clean)) {
    return selected.filter((sym) => sym !== clean);
  }
  if (selected.length >= maxCount) return selected;
  return [...selected, clean];
}

export function computeUnderwaterDrawdownSeries(rawVals: Array<number | null>): {
  data: Array<number | null>;
  worstPct: number | null;
} {
  const positiveCount = rawVals.filter((v): v is number => isFiniteNumber(v) && v > 0).length;
  if (positiveCount < 2) {
    return { data: [], worstPct: null };
  }
  let peak: number | null = null;
  let worst = 0;
  const data = rawVals.map((v) => {
    if (!isFiniteNumber(v) || v <= 0) return null;
    if (peak === null || v > peak) {
      peak = v;
    }
    const dd = peak > 0 ? ((v - peak) / peak) * 100 : 0;
    if (dd < worst) worst = dd;
    const rounded = Number(dd.toFixed(2));
    return Object.is(rounded, -0) ? 0 : rounded;
  });
  return { data, worstPct: Number(worst.toFixed(2)) };
}

export function buildBacktestEquityChartSpec(
  preview: BacktestPreview | null | undefined,
  initialCash: number | null,
  vehicleSymbol?: string,
): InteractiveChartSpec | null {
  const points = resolveCurvePoints(preview, initialCash);
  if (points.length < 2) return null;

  const baseCash = resolveBaseCash(preview, initialCash);
  const resolvedSymbol = (vehicleSymbol || preview?.vehicle?.symbol || '').trim();
  const dates = points.map((pt) => pt.date);

  const definitions: Array<{
    key: 'account_nav' | 'vehicle_nav' | 'theory_nav' | 'index_nav';
    name: string;
    isBenchmark?: boolean;
    style?: 'dashed' | 'solid';
  }> = [
    { key: 'account_nav', name: '个人账户', style: 'solid' },
    {
      key: 'vehicle_nav',
      name: resolvedSymbol ? `ETF 载体 (${resolvedSymbol})` : 'ETF 载体',
      style: 'solid',
    },
    { key: 'theory_nav', name: '理论策略', style: 'solid' },
    { key: 'index_nav', name: '指数基准', isBenchmark: true, style: 'dashed' },
  ];

  const normalizedSeries: ChartSeriesSpec[] = [];
  const cashSeries: ChartSeriesSpec[] = [];

  for (const def of definitions) {
    const rawVals = points.map((pt) => pt[def.key]);
    const finiteVals = rawVals.filter((v): v is number => isFiniteNumber(v));
    if (finiteVals.length < 2) continue;

    const firstPositive = finiteVals.find((v) => v > 0) ?? null;
    const normDenom = baseCash ?? firstPositive;
    const lastVal = finiteVals[finiteVals.length - 1];
    const badge =
      normDenom !== null && normDenom > 0
        ? formatSignedDelta(((lastVal - normDenom) / normDenom) * 100, 2, '%')
        : undefined;

    if (normDenom !== null && normDenom > 0) {
      normalizedSeries.push({
        name: def.name,
        data: rawVals.map((v) => (isFiniteNumber(v) ? Number((v / normDenom).toFixed(4)) : null)),
        type: 'line',
        ...(badge ? { badge } : {}),
        ...(def.isBenchmark ? { is_benchmark: true } : {}),
        ...(def.style ? { style: def.style } : {}),
      });
    }

    cashSeries.push({
      name: def.name,
      data: rawVals.map((v) => (isFiniteNumber(v) ? Number(v.toFixed(2)) : null)),
      type: 'line',
      unit: 'CNY',
      ...(badge ? { badge } : {}),
      ...(def.isBenchmark ? { is_benchmark: true } : {}),
      ...(def.style ? { style: def.style } : {}),
    });
  }

  if (normalizedSeries.length === 0 && cashSeries.length === 0) return null;

  // View 2: Relative Excess (account / index_nav + theory / index_nav, else account / vehicle_nav)
  const indexPositiveCount = points.filter(
    (pt) => isFiniteNumber(pt.index_nav) && pt.index_nav > 0,
  ).length;
  const relativeExcessSeries: ChartSeriesSpec[] = [];
  const buildRatioSeries = (
    name: string,
    numKey: 'account_nav' | 'theory_nav',
    denKey: 'index_nav' | 'vehicle_nav',
    style: 'solid' | 'dashed',
    isBenchmark = false,
  ) => {
    const ratios = points.map((pt) => {
      const num = pt[numKey];
      const den = pt[denKey];
      if (!isFiniteNumber(num) || !isFiniteNumber(den) || num <= 0 || den <= 0) return null;
      return Number((num / den).toFixed(4));
    });
    const finiteRatios = ratios.filter((v): v is number => isFiniteNumber(v));
    if (finiteRatios.length < 2) return;
    const lastRatio = finiteRatios[finiteRatios.length - 1];
    relativeExcessSeries.push({
      name,
      data: ratios,
      type: 'line',
      style,
      badge: formatSignedDelta((lastRatio - 1) * 100, 2, '%'),
      ...(isBenchmark ? { is_benchmark: true } : {}),
    });
  };

  if (indexPositiveCount >= 2) {
    buildRatioSeries('个人账户 / 指数基准', 'account_nav', 'index_nav', 'solid');
    buildRatioSeries('理论策略 / 指数基准', 'theory_nav', 'index_nav', 'dashed', true);
  } else {
    buildRatioSeries('个人账户 / ETF载体', 'account_nav', 'vehicle_nav', 'solid');
  }

  // View 3: Underwater Drawdown (% <= 0) for account vs index benchmark
  const drawdownSeries: ChartSeriesSpec[] = [];
  const acctDd = computeUnderwaterDrawdownSeries(points.map((pt) => pt.account_nav));
  if (acctDd.data.length > 0) {
    drawdownSeries.push({
      name: '个人账户回撤',
      data: acctDd.data,
      type: 'line',
      unit: '%',
      style: 'solid',
      ...(acctDd.worstPct !== null ? { badge: formatSignedDelta(acctDd.worstPct, 2, '%') } : {}),
    });
  }
  const idxDd = computeUnderwaterDrawdownSeries(points.map((pt) => pt.index_nav));
  if (idxDd.data.length > 0) {
    drawdownSeries.push({
      name: '指数基准回撤',
      data: idxDd.data,
      type: 'line',
      unit: '%',
      style: 'dashed',
      is_benchmark: true,
      ...(idxDd.worstPct !== null ? { badge: formatSignedDelta(idxDd.worstPct, 2, '%') } : {}),
    });
  }

  const views: ChartViewSpec[] = [];
  if (normalizedSeries.length > 0) {
    views.push({
      id: 'normalized',
      label: '归一化净值',
      type: 'line',
      x_axis: { categories: dates },
      y_axis: { label: '归一化净值' },
      series: normalizedSeries,
      reference_lines: [{ value: 1, label: '基准 1.00', style: 'dashed' }],
    });
  }
  if (relativeExcessSeries.length > 0) {
    views.push({
      id: 'relative_excess',
      label: '相对超额',
      type: 'line',
      x_axis: { categories: dates },
      y_axis: { label: '相对净值比' },
      series: relativeExcessSeries,
      reference_lines: [{ value: 1, label: '基准 1.00', style: 'dashed' }],
    });
  }
  if (drawdownSeries.length > 0) {
    views.push({
      id: 'drawdown',
      label: '回撤水下图',
      type: 'line',
      x_axis: { categories: dates },
      y_axis: { label: '水下回撤', unit: '%' },
      series: drawdownSeries,
      reference_lines: [{ value: 0, label: '0% 水位', style: 'dashed' }],
    });
  }
  if (cashSeries.length > 0) {
    views.push({
      id: 'cash',
      label: '账户净值 (CNY)',
      type: 'line',
      x_axis: { categories: dates },
      y_axis: { label: '账户净值', unit: 'CNY' },
      series: cashSeries,
      ...(baseCash !== null
        ? {
            reference_lines: [
              { value: baseCash, label: `初始本金 ${formatNumber(baseCash, 0)}`, style: 'dashed' },
            ],
          }
        : {}),
    });
  }

  const primaryView = views[0];
  return {
    version: 2,
    type: 'line',
    title: '净值走势对照',
    subtitle: `${dates[0]} — ${dates[dates.length - 1]} · ${dates.length} 个观测点`,
    x_axis: primaryView.x_axis,
    y_axis: primaryView.y_axis,
    series: primaryView.series,
    reference_lines: primaryView.reference_lines,
    views,
    default_view: primaryView.id,
    footnote: '仅绘制含 ≥ 2 个真实观测点的净值序列，未核验或缺失序列已自动省略。',
  };
}

export function computeBacktestMetrics(
  preview: BacktestPreview | null | undefined,
  initialCash: number | null,
): BacktestPerformanceMetrics {
  if (!preview) {
    return {
      accountReturnPct: null,
      theoryReturnPct: null,
      maxDrawdownPct: null,
      trackingDiff: null,
      tradeCount: 0,
      totalFees: null,
      totalDividends: null,
    };
  }

  const baseCash = resolveBaseCash(preview, initialCash);
  const accountNav = isFiniteNumber(preview.ledger?.nav)
    ? preview.ledger.nav
    : isFiniteNumber(preview.account?.nav)
      ? preview.account.nav
      : null;
  const theoryNav = isFiniteNumber(preview.theory?.nav) ? preview.theory.nav : null;

  const accountReturnPct =
    isFiniteNumber(accountNav) && isFiniteNumber(baseCash) && baseCash > 0
      ? ((accountNav - baseCash) / baseCash) * 100
      : null;
  const theoryReturnPct =
    isFiniteNumber(theoryNav) && isFiniteNumber(baseCash) && baseCash > 0
      ? ((theoryNav - baseCash) / baseCash) * 100
      : null;

  const trackingDiff = isFiniteNumber(preview.differences?.account_vs_theory)
    ? preview.differences.account_vs_theory
    : isFiniteNumber(accountNav) && isFiniteNumber(theoryNav)
      ? accountNav - theoryNav
      : null;

  const points = resolveCurvePoints(preview, initialCash);
  const navSeries = points
    .map((pt) => pt.account_nav)
    .filter((v): v is number => isFiniteNumber(v) && v > 0);

  let maxDrawdownPct: number | null = null;
  if (navSeries.length >= 2) {
    let peak = navSeries[0];
    let minDd = 0;
    for (let i = 1; i < navSeries.length; i += 1) {
      const val = navSeries[i];
      if (val > peak) {
        peak = val;
      } else if (peak > 0) {
        const dd = ((val - peak) / peak) * 100;
        if (dd < minDd) minDd = dd;
      }
    }
    maxDrawdownPct = minDd;
  }

  let tradeCount = 0;
  if (Array.isArray(preview.entries) && preview.entries.length > 0) {
    for (const entry of preview.entries) {
      const kind = entry?.event?.kind;
      const reason = typeof entry?.reason === 'string' ? entry.reason.trim() : '';
      if (kind === 'fill' && entry.posted !== false && !reason) {
        tradeCount += 1;
      }
    }
  } else if (Array.isArray(preview.curve) && preview.curve.length > 0) {
    for (const pt of preview.curve) {
      const reason = typeof pt?.reason === 'string' ? pt.reason.trim() : '';
      if (pt.kind === 'fill' && pt.posted !== false && !reason) {
        tradeCount += 1;
      }
    }
  }

  const totalFees = isFiniteNumber(preview.ledger?.fees) ? preview.ledger.fees : null;
  const totalDividends = isFiniteNumber(preview.ledger?.dividends) ? preview.ledger.dividends : null;

  return {
    accountReturnPct,
    theoryReturnPct,
    maxDrawdownPct,
    trackingDiff,
    tradeCount,
    totalFees,
    totalDividends,
  };
}

export function extractUnfilledReasons(entries: BacktestEventEntry[] | undefined): UnfilledEventNotice[] {
  if (!Array.isArray(entries)) return [];
  const out: UnfilledEventNotice[] = [];
  for (const row of entries) {
    const reason = typeof row?.reason === 'string' ? row.reason.trim() : '';
    if (!reason) continue;
    const event = row.event ?? {};
    out.push({
      date: typeof event.date === 'string' ? event.date : '--',
      kind: typeof event.kind === 'string' ? event.kind : 'fill',
      reason,
    });
  }
  return out;
}

function previewFromBacktestRecord(record: Entry | undefined): BacktestPreview | null {
  if (!record) return null;
  const raw = record.result as unknown as RawBacktestResult;
  const accountObj =
    raw.account && typeof raw.account === 'object'
      ? raw.account
      : typeof raw.account === 'string'
        ? { id: raw.account }
        : null;
  return {
    theory: raw.theory ?? null,
    vehicle: raw.vehicle ?? null,
    account: accountObj,
    ledger: raw.ledger ?? null,
    differences: raw.differences ?? null,
    entries: Array.isArray(raw.entries) ? raw.entries : [],
    gaps: Array.isArray(raw.gaps) ? raw.gaps : [],
  };
}

function errorMessage(error: unknown, fallback: string): string {
  const err = error as { status?: number; message?: string } | undefined;
  if (err?.status === 401 || err?.status === 403) return '当前账号无权读取回测载体或执行预演，请确认权限。';
  if (err?.message) return err.message;
  return fallback;
}

const EVENT_KIND_LABELS: Record<string, string> = {
  signal: '信号',
  fill: '成交',
  mark: '估值',
  dividend: '分红',
  fee: '费用',
  fx: '汇兑',
};

export function RsiBacktestPanel({
  draftId,
  snapshot,
  onSubmitBacktest,
  submitting = false,
  manualFallback,
  fetcher = request,
}: RsiBacktestPanelProps) {
  const entries = useMemo(() => usableEntries(snapshot), [snapshot]);
  const approvedDecisions = useMemo(
    () =>
      entries.filter((row) => {
        if (row.action !== 'decide' || row.result.status !== 'complete') return false;
        const raw = row.result as unknown as RawBacktestResult;
        return raw.decision === undefined || raw.decision === 'approve';
      }),
    [entries],
  );
  const latestPersistedBacktest = useMemo(
    () => entries.find((row) => row.action === 'backtest'),
    [entries],
  );

  const [vehiclesData, setVehiclesData] = useState<BacktestVehiclesResponse | null>(null);
  const [loadingVehicles, setLoadingVehicles] = useState(true);
  const [refreshingVehicles, setRefreshingVehicles] = useState(false);
  const [vehiclesError, setVehiclesError] = useState('');

  const [decisionId, setDecisionId] = useState(() => approvedDecisions[0]?.id ?? '');
  const [symbol, setSymbol] = useState('');
  const [accountId, setAccountId] = useState('paper-etf');
  const [initialCash, setInitialCash] = useState('100000');
  const [feeBps, setFeeBps] = useState('3');
  const [slippageBps, setSlippageBps] = useState('5');
  const [fillBasis, setFillBasis] = useState<'open' | 'close'>('open');
  const [includeDividends, setIncludeDividends] = useState(true);
  const [bindPitReceipt, setBindPitReceipt] = useState(true);

  const [plan, setPlan] = useState<BacktestPlanResponse | null>(null);
  const [planning, setPlanning] = useState(false);
  const [planError, setPlanError] = useState('');
  const [dispatchError, setDispatchError] = useState('');
  const [advancedOpen, setAdvancedOpen] = useState(() => !latestPersistedBacktest);
  const [paramsExpanded, setParamsExpanded] = useState<boolean>(false);

  const [compareSymbols, setCompareSymbols] = useState<string[]>([]);
  const [compareResult, setCompareResult] = useState<CompareEtfResponse | null>(null);
  const [comparing, setComparing] = useState(false);
  const [compareError, setCompareError] = useState('');

  const vehicleAbortRef = useRef<AbortController | null>(null);
  const planAbortRef = useRef<AbortController | null>(null);
  const compareAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!approvedDecisions.some((item) => item.id === decisionId)) {
      setDecisionId(approvedDecisions[0]?.id ?? '');
    }
  }, [approvedDecisions, decisionId]);

  const loadVehicles = useCallback(
    async (silent: boolean) => {
      vehicleAbortRef.current?.abort();
      const controller = new AbortController();
      vehicleAbortRef.current = controller;
      setVehiclesError('');
      if (silent) setRefreshingVehicles(true);
      else setLoadingVehicles(true);
      try {
        const res = await fetcher<BacktestVehiclesResponse>(
          `/${encodeURIComponent(draftId)}/rsi/backtest/vehicles`,
          controller.signal,
        );
        if (controller.signal.aborted) return;
        setVehiclesData(res);
        setSymbol((prev) => {
          if (prev && res.items.some((item) => item.symbol === prev)) return prev;
          return res.items[0]?.symbol ?? '';
        });
      } catch (err) {
        if (controller.signal.aborted) return;
        setVehiclesError(errorMessage(err, '无法加载本地 PIT 湖 ETF 载体列表。'));
      } finally {
        if (!controller.signal.aborted) {
          setLoadingVehicles(false);
          setRefreshingVehicles(false);
        }
      }
    },
    [draftId, fetcher],
  );

  useEffect(() => {
    void loadVehicles(false);
    return () => {
      vehicleAbortRef.current?.abort();
      planAbortRef.current?.abort();
      compareAbortRef.current?.abort();
    };
  }, [loadVehicles]);

  const compareCandidates = useMemo<BacktestVehicleOption[]>(() => {
    const items = vehiclesData?.items ?? [];
    if (items.length <= 5) return items;
    const active = items.find((item) => item.symbol === symbol);
    if (!active) return items.slice(0, 5);
    const others = items.filter((item) => item.symbol !== active.symbol).slice(0, 4);
    return [active, ...others];
  }, [vehiclesData, symbol]);

  useEffect(() => {
    const items = vehiclesData?.items ?? [];
    if (items.length === 0) return;
    setCompareSymbols((prev) => {
      const validPrev = prev.filter((sym) => items.some((item) => item.symbol === sym));
      if (validPrev.length > 0) return validPrev;
      return buildDefaultCompareSymbols(items, symbol || items[0]?.symbol || '');
    });
  }, [vehiclesData, symbol]);

  const selectedVehicle = useMemo(
    () => vehiclesData?.items.find((item) => item.symbol === symbol) ?? null,
    [vehiclesData, symbol],
  );

  async function handleRunCompare() {
    if (!decisionId || compareSymbols.length === 0 || comparing) return;
    compareAbortRef.current?.abort();
    const controller = new AbortController();
    compareAbortRef.current = controller;
    setCompareError('');
    setComparing(true);
    try {
      const cashNum = Number(initialCash);
      const feeNum = Number(feeBps);
      const slipNum = Number(slippageBps);
      if (!Number.isFinite(cashNum) || cashNum <= 0) {
        setCompareError('初始本金必须为大于 0 的有限数值。');
        return;
      }
      const body: CompareEtfRequest = {
        decision_id: decisionId,
        symbols: compareSymbols.slice(0, 5),
        account_id: accountId.trim() || 'paper-etf',
        initial_cash: cashNum,
        fee_bps: Number.isFinite(feeNum) && feeNum >= 0 ? feeNum : 0,
        slippage_bps: Number.isFinite(slipNum) && slipNum >= 0 ? slipNum : 0,
        fill_price_basis: fillBasis,
        include_dividends: includeDividends,
      };
      const result = await fetcher<CompareEtfResponse>(
        `/${encodeURIComponent(draftId)}/rsi/backtest/compare`,
        controller.signal,
        body,
        'POST',
      );
      if (controller.signal.aborted) return;
      setCompareResult(result);
    } catch (err) {
      if (controller.signal.aborted) return;
      setCompareError(errorMessage(err, '多标的横向对比失败，请检查研究批准与 PIT 湖数据。'));
    } finally {
      if (!controller.signal.aborted) setComparing(false);
    }
  }

  function handleSwitchCompareSymbol(targetSymbol: string) {
    if (!targetSymbol || targetSymbol === symbol) return;
    setSymbol(targetSymbol);
    setPlan(null);
    setPlanError('');
    setDispatchError('');
  }

  async function handleGeneratePlan() {
    if (!decisionId || !symbol || planning) return;
    planAbortRef.current?.abort();
    const controller = new AbortController();
    planAbortRef.current = controller;
    setPlanError('');
    setDispatchError('');
    setPlanning(true);
    try {
      const cashNum = Number(initialCash);
      const feeNum = Number(feeBps);
      const slipNum = Number(slippageBps);
      if (!Number.isFinite(cashNum) || cashNum <= 0) {
        setPlanError('初始本金必须为大于 0 的有限数值。');
        return;
      }
      const body: BacktestPlanRequest = {
        decision_id: decisionId,
        symbol,
        account_id: accountId.trim() || 'paper-etf',
        initial_cash: cashNum,
        fee_bps: Number.isFinite(feeNum) && feeNum >= 0 ? feeNum : 0,
        slippage_bps: Number.isFinite(slipNum) && slipNum >= 0 ? slipNum : 0,
        fill_price_basis: fillBasis,
        include_dividends: includeDividends,
        bind_pit_replay_receipt: bindPitReceipt,
      };
      const result = await fetcher<BacktestPlanResponse>(
        `/${encodeURIComponent(draftId)}/rsi/backtest/plan`,
        controller.signal,
        body,
        'POST',
      );
      if (controller.signal.aborted) return;
      setPlan(result);
      setAdvancedOpen(false);
    } catch (err) {
      if (controller.signal.aborted) return;
      setPlanError(errorMessage(err, '生成 PIT ETF 回测方案失败，请检查研究批准与参数。'));
    } finally {
      if (!controller.signal.aborted) setPlanning(false);
    }
  }

  async function handleDispatchBacktest() {
    if (!plan || !decisionId || !onSubmitBacktest || submitting) return;
    setDispatchError('');
    try {
      await onSubmitBacktest({
        decision_id: decisionId,
        vehicle: plan.vehicle,
        account: plan.account,
        events: plan.events,
        events_sha256: plan.events_sha256,
        pit_evidence_refs: plan.pit_evidence_refs,
        receipt_bound: plan.receipt_bound,
      });
    } catch (err) {
      setDispatchError(errorMessage(err, '提交账户回测失败，请稍后重试。'));
    }
  }

  const activePreview = useMemo<BacktestPreview | null>(() => {
    if (plan) return plan.preview;
    return previewFromBacktestRecord(latestPersistedBacktest);
  }, [plan, latestPersistedBacktest]);

  useEffect(() => {
    if (activePreview) {
      setAdvancedOpen(false);
    }
  }, [activePreview]);

  const activeInitialCash = useMemo<number | null>(() => {
    if (plan && isFiniteNumber(plan.account.cash)) return plan.account.cash;
    const rawCash = activePreview?.account?.cash;
    return isFiniteNumber(rawCash) ? rawCash : null;
  }, [plan, activePreview]);

  const activeVehicleSymbol =
    activePreview?.vehicle?.symbol || selectedVehicle?.symbol || symbol || undefined;

  const equityChartSpec = useMemo(
    () => buildBacktestEquityChartSpec(activePreview, activeInitialCash, activeVehicleSymbol),
    [activePreview, activeInitialCash, activeVehicleSymbol],
  );
  const perfMetrics = useMemo(
    () => computeBacktestMetrics(activePreview, activeInitialCash),
    [activePreview, activeInitialCash],
  );
  const attributionRows = useMemo(
    () => extractSixFactorAttribution(activePreview, activeInitialCash),
    [activePreview, activeInitialCash],
  );
  const unfilledNotices = useMemo(
    () => extractUnfilledReasons(activePreview?.entries),
    [activePreview],
  );
  const activeGaps = activePreview?.gaps ?? [];
  const pitUnavailable =
    !loadingVehicles &&
    !vehiclesError &&
    vehiclesData !== null &&
    (!vehiclesData.pit_available || vehiclesData.items.length === 0);

  const advancedDigest = `费率 ${feeBps || '0'} bps · 滑点 ${slippageBps || '0'} bps · ${
    fillBasis === 'close' ? '收盘价' : '开盘价'
  } · ${includeDividends ? '含分红' : '不含分红'} · ${accountId.trim() || 'paper-etf'}`;

  const summaryVehicleLabel = selectedVehicle
    ? `${selectedVehicle.symbol} ${selectedVehicle.name}`
    : activeVehicleSymbol || symbol || '--';
  const summaryCapitalText = isFiniteNumber(activeInitialCash)
    ? `¥${formatNumber(activeInitialCash, 0)}`
    : `¥${initialCash || '100,000'}`;
  const showConfigForm = !activePreview || paramsExpanded;

  return (
    <section
      className="rsi-m5m7-section"
      aria-label="M5 ETF 自动回测与三栏净值归因"
      data-rsi-m5-panel=""
    >
      {loadingVehicles && !vehiclesData ? (
        <StateView variant="loading" layout="table" title="正在检索本地 PIT 湖 ETF 载体…" />
      ) : null}

      {vehiclesError ? (
        <StatusBanner
          tone="danger"
          title="载体列表加载失败"
          actions={
            <Button size="sm" onClick={() => void loadVehicles(false)}>
              重试
            </Button>
          }
        >
          {vehiclesError}
        </StatusBanner>
      ) : null}

      {pitUnavailable ? (
        <StatusBanner tone="warning" title="本地 PIT 湖 ETF 行情不可用" data-rsi-pit-unavailable="">
          {vehiclesData?.reason ||
            '当前环境未检测到可用的本地 PIT 湖 ETF 日线或净值数据，自动方案生成已禁用。请展开下方「手工事件流水回退」登记真实成交流水。'}
        </StatusBanner>
      ) : null}

      {!loadingVehicles && vehiclesData?.pit_available && vehiclesData.items.length > 0 ? (
        <>
          {approvedDecisions.length === 0 ? (
            <StatusBanner tone="warning" title="尚无已批准的研究决定">
              请先在研究评审阶段批准一个策略版本，再生成 ETF 自动回测方案。
            </StatusBanner>
          ) : null}

          {activePreview ? (
            <div className="rsi-m5-summary-bar" data-rsi-m5-summary-bar="">
              <div className="rsi-m5-summary-bar-copy">
                <strong className="rsi-m5-summary-vehicle">{summaryVehicleLabel}</strong>
                <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
                <span className="rsi-num-inline">初始 {summaryCapitalText}</span>
                <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
                <span className="rsi-num-inline">费率 {feeBps || '0'} bps</span>
                <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
                <span className="rsi-num-inline">滑点 {slippageBps || '0'} bps</span>
                <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
                <span>{fillBasis === 'close' ? '收盘价' : '开盘价'}</span>
                <span className="rsi-m5-summary-sep" aria-hidden="true">·</span>
                <span>{includeDividends ? '含分红' : '不含分红'}</span>
                {plan ? (
                  <>
                    <Badge tone="neutral" size="sm">
                      事件 {plan.events.length} 条
                    </Badge>
                    <Badge
                      tone={plan.receipt_bound ? 'success' : 'warning'}
                      size="sm"
                      data-tooltip={`事件摘要 SHA256: ${plan.events_sha256}`}
                    >
                      {plan.receipt_bound ? 'PIT 凭据已绑定' : '未绑定凭据'}
                    </Badge>
                  </>
                ) : (
                  <Badge tone="neutral" size="sm">最近落账回测</Badge>
                )}
              </div>
              <div className="rsi-m5-summary-bar-actions">
                {plan && onSubmitBacktest ? (
                  <Button
                    size="sm"
                    variant="primary"
                    pending={submitting}
                    disabled={planning || submitting}
                    onClick={() => void handleDispatchBacktest()}
                  >
                    {submitting ? '正在执行…' : '执行账户回测'}
                  </Button>
                ) : null}
                <Button
                  size="sm"
                  variant="ghost"
                  aria-expanded={paramsExpanded}
                  data-rsi-m5-toggle-params=""
                  onClick={() => setParamsExpanded((open) => !open)}
                >
                  <ShellIcon name="sliders" className="ui-icon" />
                  {paramsExpanded ? '收起参数' : '调整参数'}
                </Button>
              </div>
            </div>
          ) : null}

          {showConfigForm ? (
            <div className="rsi-m5-config-drawer" data-rsi-m5-config-drawer="">
              <div className="rsi-m5-config-bar" data-rsi-m5-config-bar="">
                <Field label="研究批准决定" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      value={decisionId}
                      disabled={approvedDecisions.length === 0 || planning || submitting}
                      onChange={(e) => {
                        setDecisionId(e.currentTarget.value);
                        setPlan(null);
                        setCompareResult(null);
                        setCompareError('');
                      }}
                      data-rsi-m5-decision=""
                    >
                      {approvedDecisions.length === 0 ? (
                        <option value="">暂无已批准决定</option>
                      ) : (
                        approvedDecisions.map((item, idx) => (
                          <option key={item.id} value={item.id} title={item.id}>
                            {formatDecisionOptionLabel(item, idx)}
                          </option>
                        ))
                      )}
                    </Select>
                  )}
                </Field>

                <Field label="ETF 投资载体" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      value={symbol}
                      disabled={planning || submitting}
                      onChange={(e) => {
                        setSymbol(e.currentTarget.value);
                        setPlan(null);
                      }}
                      data-rsi-m5-vehicle=""
                    >
                      {vehiclesData.items.map((item) => (
                        <option key={item.symbol} value={item.symbol}>
                          {item.symbol} · {item.name}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>

                <Field label="初始本金 (CNY)" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-input rsi-num-inline"
                      type="number"
                      min={1}
                      step="any"
                      value={initialCash}
                      disabled={planning || submitting}
                      onChange={(e) => {
                        setInitialCash(e.currentTarget.value);
                        setPlan(null);
                        setDispatchError('');
                      }}
                    />
                  )}
                </Field>

                <div className="rsi-m5-config-actions">
                  <Button
                    variant="secondary"
                    pending={planning}
                    disabled={!decisionId || !symbol || planning || submitting}
                    onClick={() => void handleGeneratePlan()}
                    data-rsi-m5-plan-btn=""
                  >
                    {planning ? '正在生成…' : '生成回测方案'}
                  </Button>
                  <Button
                    variant="primary"
                    pending={submitting}
                    disabled={!plan || !onSubmitBacktest || planning || submitting}
                    onClick={() => void handleDispatchBacktest()}
                    data-rsi-m5-execute-btn=""
                  >
                    {submitting ? '正在执行…' : '执行账户回测'}
                  </Button>
                </div>
              </div>

              <details
                className="rsi-m5-advanced"
                data-rsi-m5-advanced=""
                open={advancedOpen}
                onToggle={(e) => setAdvancedOpen(e.currentTarget.open)}
              >
                <summary className="rsi-m5-advanced-summary">
                  <span className="rsi-m5-advanced-label">
                    <ShellIcon name="sliders" className="ui-icon" />
                    交易成本与执行口径
                  </span>
                  <span
                    className="rsi-m5-advanced-digest rsi-ellipsis rsi-num-inline"
                    data-tooltip={advancedDigest}
                  >
                    {advancedDigest}
                  </span>
                </summary>

                <div className="rsi-m5-advanced-body">
                  <div className="rsi-m5-form-grid">
                    <Field label="模拟账户标识" required>
                      {(attrs) => (
                        <input
                          {...attrs}
                          className="rwb-input"
                          type="text"
                          value={accountId}
                          disabled={planning || submitting}
                          onChange={(e) => {
                            setAccountId(e.currentTarget.value);
                            setPlan(null);
                            setDispatchError('');
                          }}
                        />
                      )}
                    </Field>

                    <Field label="双边费率 (bps)">
                      {(attrs) => (
                        <input
                          {...attrs}
                          className="rwb-input rsi-num-inline"
                          type="number"
                          min={0}
                          step="0.5"
                          value={feeBps}
                          disabled={planning || submitting}
                          onChange={(e) => {
                            setFeeBps(e.currentTarget.value);
                            setPlan(null);
                            setDispatchError('');
                          }}
                        />
                      )}
                    </Field>

                    <Field label="冲击滑点 (bps)">
                      {(attrs) => (
                        <input
                          {...attrs}
                          className="rwb-input rsi-num-inline"
                          type="number"
                          min={0}
                          step="0.5"
                          value={slippageBps}
                          disabled={planning || submitting}
                          onChange={(e) => {
                            setSlippageBps(e.currentTarget.value);
                            setPlan(null);
                            setDispatchError('');
                          }}
                        />
                      )}
                    </Field>

                    <Field label="成交价基准">
                      {(attrs) => (
                        <Select
                          {...attrs}
                          value={fillBasis}
                          disabled={planning || submitting}
                          onChange={(e) => {
                            setFillBasis(e.currentTarget.value === 'close' ? 'close' : 'open');
                            setPlan(null);
                            setDispatchError('');
                          }}
                        >
                          <option value="open">次一交易日开盘价</option>
                          <option value="close">次一交易日收盘价</option>
                        </Select>
                      )}
                    </Field>
                  </div>

                  <div className="rsi-m5-toggle-row">
                    <ToggleSwitch
                      label="计入 PIT 核验分红"
                      description="仅使用经拆分安全核验的现金分红事件，缺失则显式报缺口"
                      checked={includeDividends}
                      disabled={planning || submitting}
                      onChange={(e) => {
                        setIncludeDividends(e.currentTarget.checked);
                        setPlan(null);
                        setDispatchError('');
                      }}
                    />
                    <ToggleSwitch
                      label="绑定 PIT 回放凭据"
                      description="仅限 M5 历史回测，M6 模拟仍严格要求券商对账单"
                      checked={bindPitReceipt}
                      disabled={planning || submitting}
                      onChange={(e) => {
                        setBindPitReceipt(e.currentTarget.checked);
                        setPlan(null);
                        setDispatchError('');
                      }}
                    />
                    <RefreshButton
                      size="sm"
                      label="刷新载体"
                      loading={refreshingVehicles}
                      onClick={() => void loadVehicles(true)}
                    />
                  </div>

                  {selectedVehicle ? (
                    <div className="rsi-m5-meta-strip" data-rsi-m5-vehicle-meta="">
                      <span className="rsi-m5-meta-item">
                        PIT 湖可用 <strong className="rsi-num-inline">{vehiclesData.items.length} 只载体</strong>
                      </span>
                      <span className="rsi-m5-meta-item">
                        上市日 <strong className="rsi-num-inline">{selectedVehicle.listed_at || '--'}</strong>
                      </span>
                      <span className="rsi-m5-meta-item">
                        日线覆盖{' '}
                        <strong className="rsi-num-inline">
                          {selectedVehicle.bar_start || '--'} .. {selectedVehicle.bar_end || '--'} (
                          {formatNumber(selectedVehicle.bar_count, 0)} 条)
                        </strong>
                      </span>
                      <span className="rsi-m5-meta-item">
                        净值记录{' '}
                        <strong className="rsi-num-inline">{formatNumber(selectedVehicle.nav_count, 0)}</strong>
                      </span>
                      <span className="rsi-m5-meta-item">
                        每手份额 <strong className="rsi-num-inline">{formatNumber(selectedVehicle.lot, 0)}</strong>
                      </span>
                      <span className="rsi-m5-meta-item">
                        币种 <strong>{selectedVehicle.currency || '--'}</strong>
                      </span>
                    </div>
                  ) : null}
                </div>
              </details>
            </div>
          ) : null}
        </>
      ) : null}

      {planError ? <StatusBanner tone="danger">{planError}</StatusBanner> : null}
      {dispatchError ? <StatusBanner tone="danger">{dispatchError}</StatusBanner> : null}

      {activePreview ? (
        <div className="rsi-m5m7-subblock" data-rsi-m5-results="">
          {activeGaps.length > 0 ? (
            <StatusBanner
              tone="warning"
              title={`存在 ${activeGaps.length} 项数据或回测缺口（已如实保留，未补造）`}
              data-rsi-m5-gaps=""
            >
              <ul className="rsi-m5-gap-list">
                {activeGaps.map((item, idx) => (
                  <li key={`${item.blocked}-${idx}`} className="rsi-m5-gap-item">
                    <strong>{item.blocked}</strong>
                    <span>影响：{item.impact} · 恢复：{item.resume}</span>
                  </li>
                ))}
              </ul>
            </StatusBanner>
          ) : null}

          <div className="rsi-m5-kpi-strip" data-rsi-m5-kpis="">
            <div className="rsi-m5-kpi-item">
              <div className="rsi-m5-kpi-label">累计收益</div>
              <div className={`rsi-m5-kpi-value ${deltaToneClass(perfMetrics.accountReturnPct)}`}>
                {formatSignedDelta(perfMetrics.accountReturnPct, 2, '%')}
              </div>
              <div className="rsi-m5-kpi-meta">
                <span>理论策略</span>
                <span className={`rsi-num-inline ${deltaToneClass(perfMetrics.theoryReturnPct)}`}>
                  {formatSignedDelta(perfMetrics.theoryReturnPct, 2, '%')}
                </span>
              </div>
            </div>

            <div className="rsi-m5-kpi-item">
              <div className="rsi-m5-kpi-label">最大回撤</div>
              <div className={`rsi-m5-kpi-value ${deltaToneClass(perfMetrics.maxDrawdownPct)}`}>
                {formatSignedDelta(perfMetrics.maxDrawdownPct, 2, '%')}
              </div>
              <div className="rsi-m5-kpi-meta">
                <span>{perfMetrics.maxDrawdownPct !== null ? '账户峰值回撤' : '观测点不足'}</span>
              </div>
            </div>

            <div className="rsi-m5-kpi-item">
              <div className="rsi-m5-kpi-label">账户 vs 理论偏离</div>
              <div className={`rsi-m5-kpi-value ${deltaToneClass(perfMetrics.trackingDiff)}`}>
                {formatSignedDelta(perfMetrics.trackingDiff, 2)}
              </div>
              <div className="rsi-m5-kpi-meta">
                <span>载体跟踪差额</span>
                <span className={`rsi-num-inline ${deltaToneClass(activePreview.differences?.tracking)}`}>
                  {formatSignedDelta(activePreview.differences?.tracking, 2)}
                </span>
              </div>
            </div>

            <div className="rsi-m5-kpi-item">
              <div className="rsi-m5-kpi-label">成交与税费/分红</div>
              <div className="rsi-m5-kpi-value">
                <span className="rsi-num-inline">{formatNumber(perfMetrics.tradeCount, 0)} 笔</span>
              </div>
              <div className="rsi-m5-kpi-meta">
                <span className="rsi-num-inline">税费 {formatNumber(perfMetrics.totalFees, 2)}</span>
                <span className="rsi-num-inline">分红 {formatNumber(perfMetrics.totalDividends, 2)}</span>
              </div>
            </div>
          </div>

          <div className="rsi-m5-chart-block" data-rsi-m5-chart="">
            {equityChartSpec ? (
              <FinGPTInteractiveChart spec={equityChartSpec} wide />
            ) : (
              <div className="rsi-m5-chart-empty">
                当前记录有效净值观测点不足 2 个，暂不绘制净值曲线（未补造中间数据）。
              </div>
            )}
          </div>

          <div className="rsi-m5-summary-strip" data-rsi-m5-three-col="">
            <div className="rsi-m5-summary-col">
              <div className="rsi-m5-summary-label">
                <span>理论策略</span>
                <span
                  className={deltaToneClass(
                    isFiniteNumber(activePreview.theory?.nav) && isFiniteNumber(activeInitialCash)
                      ? activePreview.theory.nav - activeInitialCash
                      : null,
                  )}
                >
                  <span className="rsi-num-inline">
                    {formatReturnPct(activePreview.theory?.nav, activeInitialCash)}
                  </span>
                </span>
              </div>
              <div className="rsi-m5-summary-value">{formatNumber(activePreview.theory?.nav, 2)}</div>
              <div className="rsi-m5-summary-meta">
                <span>同期指数基准</span>
                <span className="rsi-num">{formatNumber(activePreview.theory?.index_nav, 2)}</span>
              </div>
            </div>

            <div className="rsi-m5-summary-col">
              <div className="rsi-m5-summary-label">
                <span>
                  投资载体 · {activePreview.vehicle?.symbol || selectedVehicle?.symbol || '--'}
                </span>
                <span
                  className={deltaToneClass(
                    isFiniteNumber(activePreview.vehicle?.nav) && isFiniteNumber(activeInitialCash)
                      ? activePreview.vehicle.nav - activeInitialCash
                      : null,
                  )}
                >
                  <span className="rsi-num-inline">
                    {formatReturnPct(activePreview.vehicle?.nav, activeInitialCash)}
                  </span>
                </span>
              </div>
              <div className="rsi-m5-summary-value">{formatNumber(activePreview.vehicle?.nav, 2)}</div>
              <div className="rsi-m5-summary-meta">
                <span>跟踪差额</span>
                <span className={`rsi-num ${deltaToneClass(activePreview.differences?.tracking)}`}>
                  {formatSignedDelta(activePreview.differences?.tracking, 2)}
                </span>
              </div>
            </div>

            <div className="rsi-m5-summary-col">
              <div className="rsi-m5-summary-label">
                <span>个人账户 · {activePreview.account?.id || accountId || '--'}</span>
                <span
                  className={deltaToneClass(
                    isFiniteNumber(activePreview.account?.nav) && isFiniteNumber(activeInitialCash)
                      ? activePreview.account.nav - activeInitialCash
                      : null,
                  )}
                >
                  <span className="rsi-num-inline">
                    {formatReturnPct(activePreview.account?.nav, activeInitialCash)}
                  </span>
                </span>
              </div>
              <div className="rsi-m5-summary-value">{formatNumber(activePreview.account?.nav, 2)}</div>
              <div className="rsi-m5-summary-meta">
                <span>账户 vs 理论差额</span>
                <span className={`rsi-num ${deltaToneClass(activePreview.differences?.account_vs_theory)}`}>
                  {formatSignedDelta(activePreview.differences?.account_vs_theory, 2)}
                </span>
              </div>
            </div>
          </div>

          <div className="rsi-m5m7-subblock">
            <div className="rsi-m5m7-subhead">
              <h3>六维账户归因明细</h3>
              <span className="rsi-m5m7-subtitle">
                初始本金 <span className="rsi-num-inline">{formatNumber(activeInitialCash, 2)}</span>
              </span>
            </div>
            <div className="rsi-m5m7-table-scroll">
              <table className="rsi-m5m7-table" data-rsi-m5-attribution="">
                <thead>
                  <tr>
                    <th>归因项</th>
                    <th className="rsi-num">账本数值</th>
                    <th className="rsi-num">变动 / 归因差额</th>
                    <th>口径说明</th>
                  </tr>
                </thead>
                <tbody>
                  {attributionRows.map((row) => (
                    <tr key={row.key} data-rsi-attr-row={row.key}>
                      <td>{row.label}</td>
                      <td className="rsi-num">
                        {row.unit === 'shares'
                          ? formatNumber(row.value, 0)
                          : row.unit === 'rate'
                            ? formatNumber(row.value, 4)
                            : formatNumber(row.value, 2)}
                      </td>
                      <td className={`rsi-num ${deltaToneClass(row.delta)}`}>
                        {formatSignedDelta(row.delta, 2)}
                      </td>
                      <td>
                        <span className="rsi-ellipsis" data-tooltip={row.note}>
                          {row.note}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {unfilledNotices.length > 0 ? (
            <div className="rsi-m5m7-subblock" data-rsi-m5-unfilled="">
              <div className="rsi-m5m7-subhead">
                <h3>未成交 / 停牌 / 限价拦截记录 ({unfilledNotices.length})</h3>
              </div>
              <div className="rsi-m5m7-table-scroll">
                <table className="rsi-m5m7-table">
                  <thead>
                    <tr>
                      <th>日期</th>
                      <th>事件</th>
                      <th>拦截原因</th>
                    </tr>
                  </thead>
                  <tbody>
                    {unfilledNotices.map((notice, idx) => (
                      <tr key={`${notice.date}-${idx}`}>
                        <td className="rsi-num-inline">{notice.date}</td>
                        <td>{EVENT_KIND_LABELS[notice.kind] || notice.kind}</td>
                        <td>
                          <span className="rsi-ellipsis" data-tooltip={notice.reason}>
                            {notice.reason}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {!loadingVehicles && vehiclesData?.pit_available && compareCandidates.length > 0 ? (
        <div className="rsi-m5-compare-section" data-rsi-m5-compare="">
          <div className="rsi-m5-compare-head">
            <div className="rsi-m5m7-title-group">
              <h3>多标的横向对比</h3>
              {compareResult ? (
                <span className="rsi-m5m7-subtitle rsi-num-inline">
                  指数基准 {formatSignedDelta(compareResult.benchmark_return_pct, 2, '%')} · 理论策略{' '}
                  {formatSignedDelta(compareResult.theory_return_pct, 2, '%')}
                </span>
              ) : (
                <span className="rsi-m5m7-subtitle">
                  同口径只读回放最多 5 只 PIT 湖 ETF（不改账本与草稿状态）
                </span>
              )}
            </div>
            <Button
              size="sm"
              variant="secondary"
              pending={comparing}
              disabled={!decisionId || compareSymbols.length === 0 || comparing || submitting}
              onClick={() => void handleRunCompare()}
              data-rsi-m5-compare-btn=""
            >
              {comparing ? '正在对比…' : '横向对比'}
            </Button>
          </div>

          <div
            className="rsi-m5-compare-toggles"
            role="group"
            aria-label="选择横向对比 ETF 标的"
            data-rsi-m5-compare-toggles=""
          >
            {compareCandidates.map((item) => {
              const isSelected = compareSymbols.includes(item.symbol);
              const atCap = !isSelected && compareSymbols.length >= 5;
              return (
                <button
                  key={item.symbol}
                  type="button"
                  className="rsi-m5-compare-toggle"
                  aria-pressed={isSelected}
                  data-selected={isSelected ? 'true' : undefined}
                  data-rsi-m5-compare-toggle={item.symbol}
                  disabled={comparing || atCap}
                  onClick={() =>
                    setCompareSymbols((prev) => toggleCompareSymbol(prev, item.symbol, 5))
                  }
                >
                  <span className="rsi-num-inline">{item.symbol}</span>
                  <span className="rsi-m5-compare-toggle-name">{item.name}</span>
                </button>
              );
            })}
          </div>

          {compareError ? <StatusBanner tone="danger">{compareError}</StatusBanner> : null}

          {compareResult ? (
            <div className="rsi-m5m7-table-scroll">
              <table className="rsi-m5m7-table" data-rsi-m5-compare-table="">
                <thead>
                  <tr>
                    <th>ETF 标的</th>
                    <th className="rsi-num">累计收益</th>
                    <th className="rsi-num">年化 CAGR</th>
                    <th className="rsi-num">最大回撤</th>
                    <th className="rsi-num">夏普</th>
                    <th className="rsi-num">跟踪偏差</th>
                    <th className="rsi-num">交易 / 受限</th>
                    <th>切换</th>
                  </tr>
                </thead>
                <tbody>
                  {compareResult.items.map((row) => {
                    const isCurrent = row.symbol === symbol;
                    const isBest = Boolean(
                      compareResult.best_symbol && row.symbol === compareResult.best_symbol,
                    );
                    return (
                      <tr
                        key={row.symbol}
                        data-rsi-compare-row={row.symbol}
                        data-eligible={row.eligible ? 'true' : 'false'}
                      >
                        <td>
                          <div className="rsi-m5-compare-symbol-cell">
                            <span className="rsi-m5-compare-symbol rsi-num-inline">
                              {row.symbol}
                            </span>
                            <span
                              className="rsi-m5-compare-name rsi-ellipsis"
                              data-tooltip={row.error ? `${row.name} · ${row.error}` : row.name}
                            >
                              {row.name}
                            </span>
                            {isBest ? (
                              <span className="rsi-m5-compare-flag rsi-num-pos">最优</span>
                            ) : null}
                            {isCurrent ? (
                              <span className="rsi-m5-compare-flag">当前</span>
                            ) : null}
                            {!row.eligible ? (
                              <span
                                className="rsi-m5-compare-flag rsi-num-warning"
                                data-tooltip={row.error || '不可交易或缺少有效行情'}
                              >
                                不可用
                              </span>
                            ) : null}
                          </div>
                        </td>
                        <td className={`rsi-num ${deltaToneClass(row.cumulative_return_pct)}`}>
                          {formatSignedDelta(row.cumulative_return_pct, 2, '%')}
                        </td>
                        <td className={`rsi-num ${deltaToneClass(row.cagr_pct)}`}>
                          {formatSignedDelta(row.cagr_pct, 2, '%')}
                        </td>
                        <td className={`rsi-num ${deltaToneClass(row.max_drawdown_pct)}`}>
                          {formatSignedDelta(row.max_drawdown_pct, 2, '%')}
                        </td>
                        <td className="rsi-num">{formatNumber(row.sharpe_zero_rf, 2)}</td>
                        <td className={`rsi-num ${deltaToneClass(row.tracking_diff_pct)}`}>
                          {formatSignedDelta(row.tracking_diff_pct, 2, '%')}
                        </td>
                        <td className="rsi-num">
                          {`${row.trade_count} / ${row.restricted_count}`}
                        </td>
                        <td>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={!row.eligible || isCurrent || planning || submitting}
                            data-rsi-m5-switch-symbol={row.symbol}
                            onClick={() => handleSwitchCompareSymbol(row.symbol)}
                          >
                            {isCurrent ? '当前标的' : '切换该标的'}
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      ) : null}

      <details className="rsi-m5-fallback" data-rsi-m5-manual-fallback="">
        <summary>手工事件流水回退（无 PIT 行情或需逐条录入券商成交时展开）</summary>
        <div className="rsi-m5-fallback-body">
          <p className="rsi-m5m7-subtitle">
            当标的未收录于本地 PIT 湖、或需要按外部券商交割单逐笔复现时，可直接使用手工回测表单提交逐日事件流水。
          </p>
          {manualFallback ?? null}
        </div>
      </details>
    </section>
  );
}
