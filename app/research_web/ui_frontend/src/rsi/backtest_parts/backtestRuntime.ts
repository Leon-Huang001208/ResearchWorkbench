import type { Entry } from '../../rsi-model';
import type {
  BacktestPlanRequest,
  BacktestPreview,
  CompareEtfRequest,
  RawBacktestResult,
} from './backtestTypes';

export const EVENT_KIND_LABELS: Record<string, string> = {
  signal: '信号',
  fill: '成交',
  mark: '估值',
  dividend: '分红',
  fee: '费用',
  fx: '汇兑',
};

export function btIsFinite(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function btFormatNumber(value: unknown, digits = 2): string {
  if (!btIsFinite(value)) return '--';
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function btFormatSignedDelta(value: unknown, digits = 2, suffix = ''): string {
  if (!btIsFinite(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}${suffix}`;
}

export function btFormatReturnPct(nav: unknown, initialCash: unknown): string {
  if (!btIsFinite(nav) || !btIsFinite(initialCash) || initialCash <= 0) return '--';
  return btFormatSignedDelta(((nav - initialCash) / initialCash) * 100, 2, '%');
}

export function btDeltaToneClass(value: unknown): string {
  if (!btIsFinite(value) || value === 0) return 'rsi-num-muted';
  return value > 0 ? 'rsi-num-pos' : 'rsi-num-neg';
}

export function previewFromBacktestRecord(record: Entry | undefined): BacktestPreview | null {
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

export function backtestErrorMessage(error: unknown, fallback: string): string {
  const err = error as { status?: number; message?: string } | undefined;
  if (err?.status === 401 || err?.status === 403) {
    return '当前账号无权读取回测载体或执行预演，请确认权限。';
  }
  if (err?.message) return err.message;
  return fallback;
}

export function buildBacktestPlanPayload(input: {
  decisionId: string;
  symbol: string;
  accountId: string;
  initialCash: string;
  feeBps: string;
  slippageBps: string;
  fillBasis: 'open' | 'close';
  includeDividends: boolean;
  bindPitReceipt: boolean;
}): { payload?: BacktestPlanRequest; error?: string } {
  const cashNum = Number(input.initialCash);
  if (!Number.isFinite(cashNum) || cashNum <= 0) {
    return { error: '初始本金必须为大于 0 的有限数值。' };
  }
  const feeNum = Number(input.feeBps);
  const slipNum = Number(input.slippageBps);
  return {
    payload: {
      decision_id: input.decisionId,
      symbol: input.symbol,
      account_id: input.accountId.trim() || 'paper-etf',
      initial_cash: cashNum,
      fee_bps: Number.isFinite(feeNum) && feeNum >= 0 ? feeNum : 0,
      slippage_bps: Number.isFinite(slipNum) && slipNum >= 0 ? slipNum : 0,
      fill_price_basis: input.fillBasis,
      include_dividends: input.includeDividends,
      bind_pit_replay_receipt: input.bindPitReceipt,
    },
  };
}

export function buildCompareEtfPayload(input: {
  decisionId: string;
  symbols: string[];
  accountId: string;
  initialCash: string;
  feeBps: string;
  slippageBps: string;
  fillBasis: 'open' | 'close';
  includeDividends: boolean;
}): { payload?: CompareEtfRequest; error?: string } {
  const cashNum = Number(input.initialCash);
  if (!Number.isFinite(cashNum) || cashNum <= 0) {
    return { error: '初始本金必须为大于 0 的有限数值。' };
  }
  const feeNum = Number(input.feeBps);
  const slipNum = Number(input.slippageBps);
  return {
    payload: {
      decision_id: input.decisionId,
      symbols: input.symbols.slice(0, 5),
      account_id: input.accountId.trim() || 'paper-etf',
      initial_cash: cashNum,
      fee_bps: Number.isFinite(feeNum) && feeNum >= 0 ? feeNum : 0,
      slippage_bps: Number.isFinite(slipNum) && slipNum >= 0 ? slipNum : 0,
      fill_price_basis: input.fillBasis,
      include_dividends: input.includeDividends,
    },
  };
}
