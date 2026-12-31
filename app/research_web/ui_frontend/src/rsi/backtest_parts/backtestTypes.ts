import type { ReactNode } from 'react';
import type { Gap, Snapshot } from '../../rsi-model';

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

export interface NormalizedCurvePoint {
  date: string;
  account_nav: number | null;
  vehicle_nav: number | null;
  theory_nav: number | null;
  index_nav: number | null;
}

export interface RawBacktestResult {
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
