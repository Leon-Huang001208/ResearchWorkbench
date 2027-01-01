import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ChangeEvent } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import '../styles/vibe-shadow.css';

export type ShadowTabKey = 'replay' | 'import' | 'calendar';

export type SingleVariableRuleKind =
  | 'drop_top_holding'
  | 'cap_single_weight'
  | 'tighten_stop_loss'
  | 'zero_timing_delay'
  | 'halve_slippage';

export interface RulePresetOption {
  kind: SingleVariableRuleKind;
  label: string;
  override: Record<string, unknown>;
}

export interface ShadowAccountItem {
  account_id: string;
  owner: string;
  account_name: string;
  live_execution_enabled: false;
  fill_count: number;
  first_trade_date: string | null;
  last_trade_date: string | null;
  created_at: string;
  updated_at: string;
}

export interface ShadowOverviewResponse {
  owner: string;
  live_execution_enabled: false;
  disclaimer: string;
  account_count: number;
  total_fills: number;
  latest_import_at: string | null;
  accounts: ShadowAccountItem[];
}

export interface RejectedCsvRow {
  line: number;
  reason: string;
  detail: string;
}

export interface CsvImportReport {
  account_id: string;
  account_name: string;
  owner: string;
  live_execution_enabled: false;
  batch_id: string;
  encoding_detected: string;
  column_mapping: Record<string, string>;
  total_rows: number;
  inserted_count: number;
  duplicate_skipped_count: number;
  rejected_count: number;
  rejected_rows: RejectedCsvRow[];
  fills_count_in_account: number;
  imported_at: string;
}

export interface NavPoint {
  date: string;
  nav: number | null;
  cash: number;
  holdings_value: number | null;
  return_pct: number | null;
  status: 'ok' | 'insufficient_evidence';
  missing_symbols: string[];
}

export interface PathResult {
  start_date: string | null;
  end_date: string | null;
  initial_cash: number;
  final_nav: number;
  total_return_pct: number;
  max_drawdown_pct: number;
  trade_count: number;
  total_fees_and_taxes: number;
  insufficient_evidence_dates: string[];
  nav_series: NavPoint[];
}

export interface DivergenceRecord {
  date: string;
  expected_date: string | null;
  actual_date: string | null;
  symbol: string;
  divergence_type:
    | 'timing_delay'
    | 'price_slippage'
    | 'size_mismatch'
    | 'missed_signal'
    | 'extra_manual_trade';
  expected_action: string;
  actual_action: string;
  timing_delay_days: number | null;
  price_slippage_bps: number | null;
  estimated_pnl_impact: number | null;
  evidence_status: 'ok' | 'insufficient_evidence';
}

export interface CompareReplayResponse {
  account_id: string;
  owner: string;
  mode: 'account' | 'reference_demo';
  is_reference_demo: boolean;
  demo_notice?: string;
  live_execution_enabled: false;
  start_date: string | null;
  end_date: string | null;
  initial_cash: number;
  actual: PathResult;
  simulation: PathResult;
  counterfactual: PathResult | null;
  actual_vs_sim_return_gap_pct: number;
  delta_return_pct: number;
  delta_max_drawdown_pct: number;
  single_variable_changed: {
    kind: SingleVariableRuleKind;
    parameters: Record<string, unknown>;
    applied: Record<string, unknown>;
  } | null;
  first_divergence: DivergenceRecord | null;
  divergences: DivergenceRecord[];
  insufficient_evidence_dates: string[];
}

export interface CashCalendarDay {
  date: string;
  available_cash: number;
  frozen_cash: number;
  pending_inflow: number;
  dividend_inflow: number;
  withdrawal_outflow: number;
  net_available_after_obligations: number;
  shortfall: boolean;
  shortfall_amount: number;
  events: Array<{
    kind: string;
    symbol: string;
    label: string;
    settlement_type: string;
    amount: number;
  }>;
}

export interface CashCalendarResponse {
  start_date: string;
  end_date: string;
  horizon_days: number;
  live_execution_enabled: false;
  initial_available_cash: number;
  initial_frozen_cash: number;
  timeline: CashCalendarDay[];
  summary: {
    min_available_cash: number;
    min_available_date: string;
    ending_available_cash: number;
    shortfall_dates: string[];
    shortfall_count: number;
    max_shortfall_amount: number;
    total_pending_settlement: number;
    total_expected_dividends: number;
    total_planned_withdrawals: number;
    withdrawal_covered: boolean;
  };
}

export const RULE_PRESETS: RulePresetOption[] = [
  { kind: 'drop_top_holding', label: '去掉第一大重仓', override: { kind: 'drop_top_holding' } },
  {
    kind: 'cap_single_weight',
    label: '单票上限 15%',
    override: { kind: 'cap_single_weight', max_weight: 0.15 },
  },
  {
    kind: 'tighten_stop_loss',
    label: '收紧止损 8%',
    override: { kind: 'tighten_stop_loss', stop_loss_pct: 0.08 },
  },
  { kind: 'zero_timing_delay', label: '消除延迟成交', override: { kind: 'zero_timing_delay' } },
  {
    kind: 'halve_slippage',
    label: '滑点减半',
    override: { kind: 'halve_slippage', factor: 0.5 },
  },
];

export const DIVERGENCE_TYPE_LABELS: Record<DivergenceRecord['divergence_type'], string> = {
  timing_delay: '成交延迟',
  price_slippage: '价格滑点',
  size_mismatch: '仓位偏差',
  missed_signal: '漏单未执行',
  extra_manual_trade: '计划外手动交易',
};

export const SAMPLE_BROKER_CSV = [
  '成交日期,证券代码,证券名称,买卖方向,成交数量,成交均价,手续费,印花税',
  '2026-01-05,510300.SH,沪深300ETF,买入,50000,3.93,58.95,0',
  '2026-01-06,300750.SZ,宁德时代,买入,2000,215.50,129.30,0',
  '2026-01-07,600519.SH,贵州茅台,买入,100,1548.00,46.44,0',
].join('\n');

export function formatCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '--';
  return new Intl.NumberFormat('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

export function formatSignedPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(digits)}%`;
}

export function formatSignedCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${formatCurrency(value)}`;
}

export function getDivergenceLabel(type: DivergenceRecord['divergence_type'] | null | undefined): string {
  if (!type) return '无分歧';
  return DIVERGENCE_TYPE_LABELS[type] ?? type;
}

export interface NavChartGeometry {
  width: number;
  height: number;
  dates: string[];
  yTicks: Array<{ y: number; label: string }>;
  xLabels: Array<{ x: number; label: string }>;
  actualPath: string;
  simPath: string;
  cfPath: string;
}

export function buildNavChartGeometry(
  actualSeries: NavPoint[],
  simSeries: NavPoint[],
  cfSeries: NavPoint[] | null,
  width = 760,
  height = 220,
): NavChartGeometry {
  const padLeft = 64;
  const padRight = 16;
  const padTop = 14;
  const padBottom = 26;
  const plotW = Math.max(1, width - padLeft - padRight);
  const plotH = Math.max(1, height - padTop - padBottom);

  const dateSet = new Set<string>();
  for (const pt of actualSeries) dateSet.add(pt.date);
  for (const pt of simSeries) dateSet.add(pt.date);
  if (cfSeries) {
    for (const pt of cfSeries) dateSet.add(pt.date);
  }
  const dates = Array.from(dateSet).sort();

  const allValues: number[] = [];
  for (const series of [actualSeries, simSeries, cfSeries ?? []]) {
    for (const pt of series) {
      if (pt.status === 'ok' && typeof pt.nav === 'number' && Number.isFinite(pt.nav)) {
        allValues.push(pt.nav);
      }
    }
  }

  let minV = allValues.length ? Math.min(...allValues) : 950_000;
  let maxV = allValues.length ? Math.max(...allValues) : 1_050_000;
  if (Math.abs(maxV - minV) < 1e-6) {
    minV *= 0.99;
    maxV *= 1.01;
  } else {
    const pad = (maxV - minV) * 0.08;
    minV -= pad;
    maxV += pad;
  }

  const xForIndex = (idx: number): number => {
    if (dates.length <= 1) return padLeft + plotW / 2;
    return padLeft + (idx / (dates.length - 1)) * plotW;
  };
  const yForValue = (val: number): number => {
    const ratio = (val - minV) / Math.max(maxV - minV, 1e-6);
    return padTop + (1 - ratio) * plotH;
  };

  const toPolyline = (series: NavPoint[] | null): string => {
    if (!series || !dates.length) return '';
    const map = new Map(series.map((p) => [p.date, p]));
    const segments: string[] = [];
    let drawing = false;
    dates.forEach((d, idx) => {
      const pt = map.get(d);
      if (!pt || pt.status !== 'ok' || typeof pt.nav !== 'number' || !Number.isFinite(pt.nav)) {
        drawing = false;
        return;
      }
      const x = xForIndex(idx).toFixed(1);
      const y = yForValue(pt.nav).toFixed(1);
      segments.push(`${drawing ? 'L' : 'M'}${x},${y}`);
      drawing = true;
    });
    return segments.join(' ');
  };

  const yTicks = [0, 0.5, 1].map((frac) => {
    const val = minV + (maxV - minV) * frac;
    return {
      y: Number(yForValue(val).toFixed(1)),
      label: `${(val / 10_000).toFixed(1)}万`,
    };
  });

  const xLabels: Array<{ x: number; label: string }> = [];
  if (dates.length > 0) {
    const pick = Array.from(new Set([0, Math.floor((dates.length - 1) / 2), dates.length - 1]));
    for (const idx of pick) {
      xLabels.push({ x: Number(xForIndex(idx).toFixed(1)), label: dates[idx].slice(5) });
    }
  }

  return {
    width,
    height,
    dates,
    yTicks,
    xLabels,
    actualPath: toPolyline(actualSeries),
    simPath: toPolyline(simSeries),
    cfPath: toPolyline(cfSeries),
  };
}

export function summarizeShortfallKpi(calendar: CashCalendarResponse | null): {
  headline: string;
  subline: string;
  hasShortfall: boolean;
} {
  if (!calendar) {
    return { headline: '--', subline: '等待测算', hasShortfall: false };
  }
  const { shortfall_count, max_shortfall_amount, shortfall_dates, min_available_cash } =
    calendar.summary;
  if (shortfall_count > 0) {
    return {
      headline: `-${formatCurrency(max_shortfall_amount)}`,
      subline: `${shortfall_count} 天缺口 · 首个 ${shortfall_dates[0] ?? '--'}`,
      hasShortfall: true,
    };
  }
  return {
    headline: '0 缺口',
    subline: `最低可用 ${formatCurrency(min_available_cash)}`,
    hasShortfall: false,
  };
}

const API_BASE = '/api/research/rsi-shadow';

async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data
        ? String((data as { detail: unknown }).detail)
        : `HTTP ${res.status}`;
    throw new Error(detail);
  }
  return data as T;
}

function buildDefaultCalendarRequest(horizonDays: 30 | 90) {
  const start = '2026-01-05';
  return {
    start_date: start,
    horizon_days: horizonDays,
    available_cash: 120_000,
    frozen_cash: 15_000,
    pending_settlements: [
      { trade_date: '2026-01-05', t_plus: 1, amount: 45_000, symbol: '510300.SH', label: 'ETF卖出T+1交收' },
      { date: '2026-01-09', amount: 30_000, symbol: '600519.SH', label: '跨市T+2交收', settlement_type: 'T+2' },
    ],
    expected_dividends: [
      { date: '2026-01-16', amount: 12_500, symbol: '600519.SH', label: '现金分红预计到账' },
      ...(horizonDays === 90
        ? [{ date: '2026-03-05', amount: 18_000, symbol: '510300.SH', label: '季度分红预计到账' }]
        : []),
    ],
    planned_withdrawals: [
      { date: '2026-01-08', amount: 185_000, label: '计划资金调出（触发缺口提示）' },
      ...(horizonDays === 90
        ? [{ date: '2026-02-20', amount: 60_000, label: '季度生活备用金提取' }]
        : []),
    ],
  };
}

export interface ShadowAccountPanelProps {
  apiBase?: string;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
  symbol?: string;
  accountId?: string;
  domain?: string;
  onNavigate?: (hash: string) => void;
}

export function ShadowAccountPanel({
  apiBase = API_BASE,
  fetchJson = apiJson,
}: ShadowAccountPanelProps) {
  const [activeTab, setActiveTab] = useState<ShadowTabKey>('replay');
  const [selectedRule, setSelectedRule] = useState<SingleVariableRuleKind>('drop_top_holding');
  const [overview, setOverview] = useState<ShadowOverviewResponse | null>(null);
  const [replay, setReplay] = useState<CompareReplayResponse | null>(null);
  const [calendar, setCalendar] = useState<CashCalendarResponse | null>(null);
  const [horizonDays, setHorizonDays] = useState<30 | 90>(30);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // CSV Import state
  const [accountName, setAccountName] = useState<string>('个人实盘影子账户');
  const [csvText, setCsvText] = useState<string>('');
  const [csvBase64, setCsvBase64] = useState<string | null>(null);
  const [importing, setImporting] = useState<boolean>(false);
  const [importReport, setImportReport] = useState<CsvImportReport | null>(null);

  // Cash Calendar editable inputs
  const [calAvailableCash, setCalAvailableCash] = useState<string>('120000');
  const [calFrozenCash, setCalFrozenCash] = useState<string>('15000');
  const [calWithdrawalAmount, setCalWithdrawalAmount] = useState<string>('185000');
  const [calWithdrawalDate, setCalWithdrawalDate] = useState<string>('2026-01-08');
  const [calSubmitting, setCalSubmitting] = useState<boolean>(false);

  const selectedRulePreset = useMemo(
    () => RULE_PRESETS.find((r) => r.kind === selectedRule) ?? RULE_PRESETS[0],
    [selectedRule],
  );

  const fetchReplay = useCallback(
    async (ruleOverride: Record<string, unknown>) => {
      const res = await fetchJson<CompareReplayResponse>(`${apiBase}/compare-replay`, {
        method: 'POST',
        body: JSON.stringify({
          mode: 'reference_demo',
          initial_cash: 1_000_000,
          rule_override: ruleOverride,
        }),
      });
      setReplay(res);
    },
    [apiBase, fetchJson],
  );

  const fetchCalendar = useCallback(
    async (
      horizon: 30 | 90,
      overrideAvail?: number,
      overrideFrozen?: number,
      overrideWdAmt?: number,
      overrideWdDate?: string,
    ) => {
      const base = buildDefaultCalendarRequest(horizon);
      if (overrideAvail !== undefined && Number.isFinite(overrideAvail) && overrideAvail >= 0) {
        base.available_cash = overrideAvail;
      }
      if (overrideFrozen !== undefined && Number.isFinite(overrideFrozen) && overrideFrozen >= 0) {
        base.frozen_cash = overrideFrozen;
      }
      if (
        overrideWdAmt !== undefined &&
        Number.isFinite(overrideWdAmt) &&
        overrideWdAmt > 0 &&
        overrideWdDate
      ) {
        base.planned_withdrawals = [
          { date: overrideWdDate, amount: overrideWdAmt, label: '计划出金' },
          ...(horizon === 90
            ? [{ date: '2026-02-20', amount: 60_000, label: '季度生活备用金提取' }]
            : []),
        ];
      }
      const res = await fetchJson<CashCalendarResponse>(`${apiBase}/cash-calendar`, {
        method: 'POST',
        body: JSON.stringify(base),
      });
      setCalendar(res);
    },
    [apiBase, fetchJson],
  );

  const loadAll = useCallback(
    async (isInitial: boolean) => {
      if (isInitial) setLoading(true);
      else setRefreshing(true);
      setErrorMsg(null);
      try {
        const [ov] = await Promise.all([
          fetchJson<ShadowOverviewResponse>(`${apiBase}/overview`),
          fetchReplay(selectedRulePreset.override),
          fetchCalendar(horizonDays),
        ]);
        setOverview(ov);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '加载影子账户数据失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [apiBase, fetchCalendar, fetchJson, fetchReplay, horizonDays, selectedRulePreset.override],
  );

  useEffect(() => {
    void loadAll(true);
  }, [loadAll]);

  const handleSelectRule = useCallback(
    async (preset: RulePresetOption) => {
      setSelectedRule(preset.kind);
      setErrorMsg(null);
      try {
        await fetchReplay(preset.override);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '单变量重演计算失败');
      }
    },
    [fetchReplay],
  );

  const handleHorizonSwitch = useCallback(
    async (nextHorizon: 30 | 90) => {
      setHorizonDays(nextHorizon);
      setErrorMsg(null);
      try {
        await fetchCalendar(
          nextHorizon,
          Number(calAvailableCash),
          Number(calFrozenCash),
          Number(calWithdrawalAmount),
          calWithdrawalDate,
        );
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '现金日历测算失败');
      }
    },
    [calAvailableCash, calFrozenCash, calWithdrawalAmount, calWithdrawalDate, fetchCalendar],
  );

  const handleRecalcCalendar = useCallback(async () => {
    setCalSubmitting(true);
    setErrorMsg(null);
    try {
      await fetchCalendar(
        horizonDays,
        Number(calAvailableCash),
        Number(calFrozenCash),
        Number(calWithdrawalAmount),
        calWithdrawalDate,
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '现金日历测算失败');
    } finally {
      setCalSubmitting(false);
    }
  }, [
    calAvailableCash,
    calFrozenCash,
    calWithdrawalAmount,
    calWithdrawalDate,
    fetchCalendar,
    horizonDays,
  ]);

  const handleFileUpload = useCallback((event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const buf = reader.result;
      if (buf instanceof ArrayBuffer) {
        const bytes = new Uint8Array(buf);
        let binary = '';
        for (let i = 0; i < bytes.length; i += 1) {
          binary += String.fromCharCode(bytes[i]);
        }
        setCsvBase64(btoa(binary));
        try {
          setCsvText(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
        } catch {
          setCsvText(`（已读取原始字节文件 ${file.name}，${bytes.length} bytes，导入时后端自动识别 GBK/GB18030/UTF-8）`);
        }
      }
    };
    reader.readAsArrayBuffer(file);
  }, []);

  const handleImportCsv = useCallback(async () => {
    if (!csvBase64 && !csvText.trim()) {
      setErrorMsg('请先粘贴交割单 CSV 内容或选择本地 CSV 文件');
      return;
    }
    setImporting(true);
    setErrorMsg(null);
    try {
      const payload = csvBase64
        ? { account_name: accountName.trim() || '个人实盘影子账户', csv_base64: csvBase64 }
        : { account_name: accountName.trim() || '个人实盘影子账户', csv_content: csvText };
      const report = await fetchJson<CsvImportReport>(`${apiBase}/import-csv`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      setImportReport(report);
      const ov = await fetchJson<ShadowOverviewResponse>(`${apiBase}/overview`);
      setOverview(ov);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '导入交割单失败');
    } finally {
      setImporting(false);
    }
  }, [accountName, apiBase, csvBase64, csvText, fetchJson]);

  const chartGeometry = useMemo(() => {
    if (!replay) return null;
    return buildNavChartGeometry(
      replay.actual.nav_series,
      replay.simulation.nav_series,
      replay.counterfactual?.nav_series ?? null,
    );
  }, [replay]);

  const shortfallKpi = useMemo(() => summarizeShortfallKpi(calendar), [calendar]);

  const firstDiv = replay?.first_divergence ?? null;
  const gapPct = replay?.actual_vs_sim_return_gap_pct ?? null;
  const cfDeltaPct = replay?.delta_return_pct ?? null;
  const cfDdDelta = replay?.delta_max_drawdown_pct ?? null;

  return (
    <section className="vibe-shadow-root" aria-label="影子账户复盘与现金日历">
      {/* Quiet Header */}
      <header className="vibe-shadow-header">
        <div className="vibe-shadow-title-group">
          <h2 className="vibe-shadow-title">影子账户复盘与现金日历</h2>
          <p className="vibe-shadow-subtitle">仅只读对账与单变量重演，禁止实盘下单</p>
        </div>
        <div className="vibe-shadow-header-meta">
          <span
            className="vibe-shadow-mode-tag"
            data-demo={replay?.is_reference_demo ? 'true' : 'false'}
          >
            {replay?.is_reference_demo ? '参考演示数据 (reference_demo)' : '已连接影子账户'}
          </span>
          <Badge tone="neutral">只读复盘 · 零实盘权限</Badge>
          <RefreshButton
            loading={refreshing}
            onClick={() => void loadAll(false)}
            aria-label="刷新影子账户与现金日历"
          />
        </div>
      </header>

      {errorMsg ? (
        <StatusBanner tone="danger" onDismiss={() => setErrorMsg(null)}>
          {errorMsg}
        </StatusBanner>
      ) : null}

      {/* 4-KPI Strip */}
      <div className="vibe-shadow-kpis" role="region" aria-label="核心对账与现金指标">
        <div className="vibe-shadow-kpi">
          <span className="vibe-shadow-kpi-label">首次分歧日期</span>
          <span className="vibe-shadow-kpi-value">{firstDiv ? firstDiv.date : '--'}</span>
          <span className="vibe-shadow-kpi-sub">
            {firstDiv ? `${firstDiv.symbol} · ${getDivergenceLabel(firstDiv.divergence_type)}` : '暂无分歧记录'}
          </span>
        </div>

        <div className="vibe-shadow-kpi">
          <span className="vibe-shadow-kpi-label">实盘 vs 模拟差额</span>
          <span
            className={`vibe-shadow-kpi-value ${
              gapPct !== null && gapPct > 0
                ? 'vibe-shadow-tone-up'
                : gapPct !== null && gapPct < 0
                  ? 'vibe-shadow-tone-down'
                  : ''
            }`}
          >
            {formatSignedPct(gapPct)}
          </span>
          <span className="vibe-shadow-kpi-sub">
            {replay
              ? `实盘 ${formatSignedPct(replay.actual.total_return_pct)} · 模拟 ${formatSignedPct(replay.simulation.total_return_pct)}`
              : '--'}
          </span>
        </div>

        <div className="vibe-shadow-kpi">
          <span className="vibe-shadow-kpi-label">单变量重演改善</span>
          <span
            className={`vibe-shadow-kpi-value ${
              cfDeltaPct !== null && cfDeltaPct > 0
                ? 'vibe-shadow-tone-up'
                : cfDeltaPct !== null && cfDeltaPct < 0
                  ? 'vibe-shadow-tone-down'
                  : ''
            }`}
          >
            {formatSignedPct(cfDeltaPct)}
          </span>
          <span className="vibe-shadow-kpi-sub">
            {selectedRulePreset.label}
            {cfDdDelta !== null ? ` · 回撤 ${formatSignedPct(cfDdDelta)}` : ''}
          </span>
        </div>

        <div className="vibe-shadow-kpi">
          <span className="vibe-shadow-kpi-label">未来30天现金缺口</span>
          <span
            className={`vibe-shadow-kpi-value ${
              shortfallKpi.hasShortfall ? 'vibe-shadow-tone-danger' : 'vibe-shadow-tone-success'
            }`}
          >
            {shortfallKpi.headline}
          </span>
          <span className="vibe-shadow-kpi-sub">{shortfallKpi.subline}</span>
        </div>
      </div>

      {/* Pure-Text Underline Tabs */}
      <nav className="vibe-shadow-tabs" role="tablist" aria-label="影子账户视图切换">
        <button
          type="button"
          role="tab"
          className="vibe-shadow-tab"
          aria-selected={activeTab === 'replay'}
          onClick={() => setActiveTab('replay')}
        >
          首次分歧与单变量重演
          {replay ? <span className="vibe-shadow-tab-count">{replay.divergences.length}</span> : null}
        </button>
        <button
          type="button"
          role="tab"
          className="vibe-shadow-tab"
          aria-selected={activeTab === 'import'}
          onClick={() => setActiveTab('import')}
        >
          交割单 CSV 导入
          {overview ? <span className="vibe-shadow-tab-count">{overview.total_fills}</span> : null}
        </button>
        <button
          type="button"
          role="tab"
          className="vibe-shadow-tab"
          aria-selected={activeTab === 'calendar'}
          onClick={() => setActiveTab('calendar')}
        >
          30 / 90 天现金日历
          {calendar ? (
            <span className="vibe-shadow-tab-count">{calendar.summary.shortfall_count}</span>
          ) : null}
        </button>
      </nav>

      {loading && !replay ? (
        <StateView variant="loading" layout="table" title="正在加载影子账户与现金日历..." />
      ) : null}

      {/* Tab 1: First Divergence & Single-Variable Replay */}
      {activeTab === 'replay' && replay ? (
        <div className="vibe-shadow-section" role="tabpanel">
          {replay.insufficient_evidence_dates.length > 0 ? (
            <StatusBanner tone="warning">
              存在缺失市价的交易日（{replay.insufficient_evidence_dates.join(', ')}），已标记为
              insufficient_evidence 且绝不虚构价格。
            </StatusBanner>
          ) : null}

          <div className="vibe-shadow-block">
            <div className="vibe-shadow-block-head">
              <h3 className="vibe-shadow-block-title">单变量规则反事实重演</h3>
              <span className="vibe-shadow-block-meta">每次严格仅变更 1 条规则 · 相同初始快照</span>
            </div>
            <div className="vibe-shadow-rule-bar" role="group" aria-label="单变量规则选择">
              {RULE_PRESETS.map((preset) => (
                <button
                  key={preset.kind}
                  type="button"
                  className="vibe-shadow-rule-btn"
                  aria-pressed={selectedRule === preset.kind}
                  onClick={() => void handleSelectRule(preset)}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          {/* First Observable Divergence Callout */}
          <div className="vibe-shadow-divergence-strip">
            <div className="vibe-shadow-block-head">
              <h3 className="vibe-shadow-block-title">首次可观测分歧定位</h3>
              <span className="vibe-shadow-block-meta">
                {firstDiv ? `${firstDiv.date} · ${firstDiv.symbol}` : '实盘与模拟完全一致'}
              </span>
            </div>
            {firstDiv ? (
              <div className="vibe-shadow-divergence-row">
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">分歧类型</span>
                  <span className="vibe-shadow-divergence-v">
                    {getDivergenceLabel(firstDiv.divergence_type)}
                  </span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">模拟预期</span>
                  <span className="vibe-shadow-divergence-v">{firstDiv.expected_action}</span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">实盘实际</span>
                  <span className="vibe-shadow-divergence-v">{firstDiv.actual_action}</span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">延迟天数</span>
                  <span className="vibe-shadow-divergence-v">
                    {firstDiv.timing_delay_days !== null ? `${firstDiv.timing_delay_days} 天` : '--'}
                  </span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">滑点</span>
                  <span className="vibe-shadow-divergence-v">
                    {firstDiv.price_slippage_bps !== null ? `${firstDiv.price_slippage_bps.toFixed(1)} bps` : '--'}
                  </span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">估算盈亏影响</span>
                  <span
                    className={`vibe-shadow-divergence-v ${
                      firstDiv.estimated_pnl_impact !== null && firstDiv.estimated_pnl_impact < 0
                        ? 'vibe-shadow-tone-down'
                        : 'vibe-shadow-tone-up'
                    }`}
                  >
                    {formatSignedCurrency(firstDiv.estimated_pnl_impact)}
                  </span>
                </span>
              </div>
            ) : null}
          </div>

          {/* Pure SVG 3-Line NAV Chart */}
          {chartGeometry ? (
            <div className="vibe-shadow-chart-wrap">
              <div className="vibe-shadow-block-head">
                <h3 className="vibe-shadow-block-title">三轨净值对比曲线</h3>
                <div className="vibe-shadow-chart-legend" aria-label="图例">
                  <span className="vibe-shadow-legend-item">
                    <span className="vibe-shadow-legend-swatch" data-series="actual" />
                    实盘流水
                  </span>
                  <span className="vibe-shadow-legend-item">
                    <span className="vibe-shadow-legend-swatch" data-series="simulation" />
                    模拟基准
                  </span>
                  <span className="vibe-shadow-legend-item">
                    <span className="vibe-shadow-legend-swatch" data-series="counterfactual" />
                    单变量重演（{selectedRulePreset.label}）
                  </span>
                </div>
              </div>
              <svg
                className="vibe-shadow-svg"
                viewBox={`0 0 ${chartGeometry.width} ${chartGeometry.height}`}
                role="img"
                aria-label="实盘流水、模拟基准与单变量重演净值对比折线图"
              >
                {chartGeometry.yTicks.map((tick) => (
                  <g key={tick.y}>
                    <line
                      className="vibe-shadow-grid-line"
                      x1={64}
                      x2={chartGeometry.width - 16}
                      y1={tick.y}
                      y2={tick.y}
                    />
                    <text className="vibe-shadow-axis-label" x={58} y={tick.y + 3} textAnchor="end">
                      {tick.label}
                    </text>
                  </g>
                ))}
                {chartGeometry.xLabels.map((xl) => (
                  <text
                    key={`${xl.x}-${xl.label}`}
                    className="vibe-shadow-axis-label"
                    x={xl.x}
                    y={chartGeometry.height - 6}
                    textAnchor="middle"
                  >
                    {xl.label}
                  </text>
                ))}
                {chartGeometry.simPath ? (
                  <path className="vibe-shadow-line-sim" d={chartGeometry.simPath} />
                ) : null}
                {chartGeometry.cfPath ? (
                  <path className="vibe-shadow-line-cf" d={chartGeometry.cfPath} />
                ) : null}
                {chartGeometry.actualPath ? (
                  <path className="vibe-shadow-line-actual" d={chartGeometry.actualPath} />
                ) : null}
              </svg>
            </div>
          ) : null}

          {/* Side-by-Side Comparison Table */}
          <div className="vibe-shadow-block">
            <div className="vibe-shadow-block-head">
              <h3 className="vibe-shadow-block-title">三轨绩效对照</h3>
              <span className="vibe-shadow-block-meta">初始资金 {formatCurrency(replay.initial_cash)}</span>
            </div>
            <div className="vibe-shadow-table-scroll">
              <table className="vibe-shadow-table">
                <thead>
                  <tr>
                    <th>轨迹</th>
                    <th className="is-num">期末净值</th>
                    <th className="is-num">累计收益率</th>
                    <th className="is-num">最大回撤</th>
                    <th className="is-num">成交笔数</th>
                    <th className="is-num">税费合计</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>实盘流水</td>
                    <td className="is-num">{formatCurrency(replay.actual.final_nav)}</td>
                    <td className="is-num">{formatSignedPct(replay.actual.total_return_pct)}</td>
                    <td className="is-num">{replay.actual.max_drawdown_pct.toFixed(2)}%</td>
                    <td className="is-num">{replay.actual.trade_count}</td>
                    <td className="is-num">{formatCurrency(replay.actual.total_fees_and_taxes)}</td>
                  </tr>
                  <tr>
                    <td>模拟基准</td>
                    <td className="is-num">{formatCurrency(replay.simulation.final_nav)}</td>
                    <td className="is-num">{formatSignedPct(replay.simulation.total_return_pct)}</td>
                    <td className="is-num">{replay.simulation.max_drawdown_pct.toFixed(2)}%</td>
                    <td className="is-num">{replay.simulation.trade_count}</td>
                    <td className="is-num">{formatCurrency(replay.simulation.total_fees_and_taxes)}</td>
                  </tr>
                  {replay.counterfactual ? (
                    <tr>
                      <td>单变量重演（{selectedRulePreset.label}）</td>
                      <td className="is-num">{formatCurrency(replay.counterfactual.final_nav)}</td>
                      <td className="is-num">
                        {formatSignedPct(replay.counterfactual.total_return_pct)}
                      </td>
                      <td className="is-num">{replay.counterfactual.max_drawdown_pct.toFixed(2)}%</td>
                      <td className="is-num">{replay.counterfactual.trade_count}</td>
                      <td className="is-num">
                        {formatCurrency(replay.counterfactual.total_fees_and_taxes)}
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </div>

          {/* Divergence Ledger */}
          <div className="vibe-shadow-block">
            <div className="vibe-shadow-block-head">
              <h3 className="vibe-shadow-block-title">分歧台账</h3>
              <span className="vibe-shadow-block-meta">按首次可观测时间排序</span>
            </div>
            <div className="vibe-shadow-table-scroll">
              <table className="vibe-shadow-table">
                <thead>
                  <tr>
                    <th>日期</th>
                    <th>标的</th>
                    <th>分歧类型</th>
                    <th>模拟预期</th>
                    <th>实盘实际</th>
                    <th className="is-num">延迟(天)</th>
                    <th className="is-num">滑点(bps)</th>
                    <th className="is-num">估算盈亏影响</th>
                  </tr>
                </thead>
                <tbody>
                  {replay.divergences.map((div, idx) => (
                    <tr key={`${div.date}-${div.symbol}-${div.divergence_type}-${idx}`}>
                      <td>{div.date}</td>
                      <td>{div.symbol}</td>
                      <td>{getDivergenceLabel(div.divergence_type)}</td>
                      <td>{div.expected_action}</td>
                      <td>{div.actual_action}</td>
                      <td className="is-num">
                        {div.timing_delay_days !== null ? div.timing_delay_days : '--'}
                      </td>
                      <td className="is-num">
                        {div.price_slippage_bps !== null ? div.price_slippage_bps.toFixed(1) : '--'}
                      </td>
                      <td className="is-num">{formatSignedCurrency(div.estimated_pnl_impact)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}

      {/* Tab 2: Broker CSV Import */}
      {activeTab === 'import' ? (
        <div className="vibe-shadow-section" role="tabpanel">
          <div className="vibe-shadow-block">
            <div className="vibe-shadow-block-head">
              <h3 className="vibe-shadow-block-title">券商交割单 CSV 导入与自动去重</h3>
              <span className="vibe-shadow-block-meta">
                支持 UTF-8 / UTF-8-SIG / GBK / GB18030 · SHA-256 幂等去重
              </span>
            </div>

            <div className="vibe-shadow-form-grid">
              <div className="vibe-shadow-form-row">
                <label className="vibe-shadow-field">
                  <span className="vibe-shadow-label">影子账户名称</span>
                  <input
                    type="text"
                    className="vibe-shadow-input"
                    value={accountName}
                    onChange={(e) => setAccountName(e.target.value)}
                    placeholder="例如：华泰主账户只读复盘"
                  />
                </label>

                <label className="vibe-shadow-file-label">
                  <ShellIcon name="upload" className="vibe-shadow-icon" />
                  <span>选择 CSV 文件</span>
                  <input
                    type="file"
                    accept=".csv,.txt"
                    className="vibe-shadow-file-input"
                    onChange={handleFileUpload}
                  />
                </label>

                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setCsvBase64(null);
                    setCsvText(SAMPLE_BROKER_CSV);
                  }}
                >
                  填入示例交割单
                </Button>
              </div>

              <label className="vibe-shadow-field">
                <span className="vibe-shadow-label">
                  粘贴交割单正文（自动识别中文/英文表头：成交日期/证券代码/买卖方向/成交数量/成交均价/手续费/印花税）
                </span>
                <textarea
                  className="vibe-shadow-textarea"
                  value={csvText}
                  onChange={(e) => {
                    setCsvBase64(null);
                    setCsvText(e.target.value);
                  }}
                  placeholder={SAMPLE_BROKER_CSV}
                />
              </label>

              <div className="vibe-shadow-actions">
                <Button variant="primary" pending={importing} onClick={() => void handleImportCsv()}>
                  导入交割单
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => {
                    setCsvText('');
                    setCsvBase64(null);
                    setImportReport(null);
                  }}
                >
                  清空
                </Button>
              </div>
            </div>

            {importReport ? (
              <div className="vibe-shadow-report-strip" role="status" aria-live="polite">
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">编码识别</span>
                  <span className="vibe-shadow-divergence-v">{importReport.encoding_detected}</span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">新增入库</span>
                  <span className="vibe-shadow-divergence-v vibe-shadow-tone-success">
                    {importReport.inserted_count}
                  </span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">重复跳过</span>
                  <span className="vibe-shadow-divergence-v">
                    {importReport.duplicate_skipped_count}
                  </span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">异常拒收</span>
                  <span
                    className={`vibe-shadow-divergence-v ${
                      importReport.rejected_count > 0 ? 'vibe-shadow-tone-danger' : ''
                    }`}
                  >
                    {importReport.rejected_count}
                  </span>
                </span>
                <span className="vibe-shadow-divergence-kv">
                  <span className="vibe-shadow-divergence-k">账户累计成交</span>
                  <span className="vibe-shadow-divergence-v">
                    {importReport.fills_count_in_account}
                  </span>
                </span>
              </div>
            ) : null}

            {importReport && importReport.rejected_rows.length > 0 ? (
              <div className="vibe-shadow-table-scroll">
                <table className="vibe-shadow-table">
                  <thead>
                    <tr>
                      <th className="is-num">行号</th>
                      <th>拒收原因</th>
                      <th>明细</th>
                    </tr>
                  </thead>
                  <tbody>
                    {importReport.rejected_rows.map((row) => (
                      <tr key={`${row.line}-${row.reason}`}>
                        <td className="is-num">{row.line}</td>
                        <td>{row.reason}</td>
                        <td>{row.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </div>

          {/* Persisted Shadow Accounts */}
          <div className="vibe-shadow-block">
            <div className="vibe-shadow-block-head">
              <h3 className="vibe-shadow-block-title">已建影子账户</h3>
              <span className="vibe-shadow-block-meta">
                共 {overview?.account_count ?? 0} 个 · SQLite WAL 租户隔离
              </span>
            </div>
            <div className="vibe-shadow-table-scroll">
              <table className="vibe-shadow-table">
                <thead>
                  <tr>
                    <th>账户名称</th>
                    <th>账户编号</th>
                    <th className="is-num">成交条数</th>
                    <th>起止日期</th>
                    <th>实盘权限</th>
                  </tr>
                </thead>
                <tbody>
                  {(overview?.accounts ?? []).map((acct) => (
                    <tr key={acct.account_id}>
                      <td>{acct.account_name}</td>
                      <td>{acct.account_id}</td>
                      <td className="is-num">{acct.fill_count}</td>
                      <td>
                        {acct.first_trade_date && acct.last_trade_date
                          ? `${acct.first_trade_date} ~ ${acct.last_trade_date}`
                          : '--'}
                      </td>
                      <td>禁止（只读）</td>
                    </tr>
                  ))}
                  {(!overview || overview.accounts.length === 0) ? (
                    <tr>
                      <td colSpan={5}>尚未导入交割单，请在上方粘贴或上传券商 CSV。</td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}

      {/* Tab 3: 30 / 90 Day Cash Calendar */}
      {activeTab === 'calendar' && calendar ? (
        <div className="vibe-shadow-section" role="tabpanel">
          <div className="vibe-shadow-block">
            <div className="vibe-shadow-block-head">
              <h3 className="vibe-shadow-block-title">现金日历参数与窗口</h3>
              <div className="vibe-shadow-horizon-bar" role="group" aria-label="现金日历窗口">
                <button
                  type="button"
                  className="vibe-shadow-rule-btn"
                  aria-pressed={horizonDays === 30}
                  onClick={() => void handleHorizonSwitch(30)}
                >
                  30 天日历
                </button>
                <button
                  type="button"
                  className="vibe-shadow-rule-btn"
                  aria-pressed={horizonDays === 90}
                  onClick={() => void handleHorizonSwitch(90)}
                >
                  90 天日历
                </button>
              </div>
            </div>

            <div className="vibe-shadow-form-row">
              <label className="vibe-shadow-field">
                <span className="vibe-shadow-label">期初可用现金</span>
                <input
                  type="number"
                  min={0}
                  className="vibe-shadow-input"
                  value={calAvailableCash}
                  onChange={(e) => setCalAvailableCash(e.target.value)}
                />
              </label>
              <label className="vibe-shadow-field">
                <span className="vibe-shadow-label">冻结资金</span>
                <input
                  type="number"
                  min={0}
                  className="vibe-shadow-input"
                  value={calFrozenCash}
                  onChange={(e) => setCalFrozenCash(e.target.value)}
                />
              </label>
              <label className="vibe-shadow-field">
                <span className="vibe-shadow-label">计划出金日期</span>
                <input
                  type="date"
                  className="vibe-shadow-input"
                  value={calWithdrawalDate}
                  onChange={(e) => setCalWithdrawalDate(e.target.value)}
                />
              </label>
              <label className="vibe-shadow-field">
                <span className="vibe-shadow-label">计划出金金额</span>
                <input
                  type="number"
                  min={0}
                  className="vibe-shadow-input"
                  value={calWithdrawalAmount}
                  onChange={(e) => setCalWithdrawalAmount(e.target.value)}
                />
              </label>
              <Button variant="primary" pending={calSubmitting} onClick={() => void handleRecalcCalendar()}>
                重新测算
              </Button>
            </div>
          </div>

          <div className="vibe-shadow-summary-strip">
            <div className="vibe-shadow-kpi">
              <span className="vibe-shadow-kpi-label">窗口最低可用</span>
              <span
                className={`vibe-shadow-kpi-value ${
                  calendar.summary.min_available_cash < 0 ? 'vibe-shadow-tone-danger' : ''
                }`}
              >
                {formatCurrency(calendar.summary.min_available_cash)}
              </span>
              <span className="vibe-shadow-kpi-sub">{calendar.summary.min_available_date}</span>
            </div>
            <div className="vibe-shadow-kpi">
              <span className="vibe-shadow-kpi-label">待交收流入</span>
              <span className="vibe-shadow-kpi-value">
                {formatCurrency(calendar.summary.total_pending_settlement)}
              </span>
              <span className="vibe-shadow-kpi-sub">T+1 / T+2 结算</span>
            </div>
            <div className="vibe-shadow-kpi">
              <span className="vibe-shadow-kpi-label">预计分红</span>
              <span className="vibe-shadow-kpi-value">
                {formatCurrency(calendar.summary.total_expected_dividends)}
              </span>
              <span className="vibe-shadow-kpi-sub">窗口内现金分红</span>
            </div>
            <div className="vibe-shadow-kpi">
              <span className="vibe-shadow-kpi-label">计划出金</span>
              <span className="vibe-shadow-kpi-value">
                {formatCurrency(calendar.summary.total_planned_withdrawals)}
              </span>
              <span className="vibe-shadow-kpi-sub">刚性现金流出</span>
            </div>
            <div className="vibe-shadow-kpi">
              <span className="vibe-shadow-kpi-label">出金覆盖状态</span>
              <span
                className={`vibe-shadow-kpi-value ${
                  calendar.summary.withdrawal_covered
                    ? 'vibe-shadow-tone-success'
                    : 'vibe-shadow-tone-warning'
                }`}
              >
                {calendar.summary.withdrawal_covered ? '安全覆盖' : '存在缺口'}
              </span>
              <span className="vibe-shadow-kpi-sub">
                {calendar.summary.shortfall_count} 个缺口日
              </span>
            </div>
          </div>

          <div className="vibe-shadow-table-scroll">
            <table className="vibe-shadow-table">
              <thead>
                <tr>
                  <th>日期</th>
                  <th className="is-num">可用现金</th>
                  <th className="is-num">冻结资金</th>
                  <th className="is-num">待交收入账</th>
                  <th className="is-num">分红入账</th>
                  <th className="is-num">计划出金</th>
                  <th className="is-num">履约后净可用</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                {calendar.timeline.map((day) => (
                  <tr key={day.date} data-shortfall={day.shortfall ? 'true' : 'false'}>
                    <td>{day.date}</td>
                    <td className="is-num">{formatCurrency(day.available_cash)}</td>
                    <td className="is-num">{formatCurrency(day.frozen_cash)}</td>
                    <td className="is-num">
                      {day.pending_inflow > 0 ? `+${formatCurrency(day.pending_inflow)}` : '--'}
                    </td>
                    <td className="is-num">
                      {day.dividend_inflow > 0 ? `+${formatCurrency(day.dividend_inflow)}` : '--'}
                    </td>
                    <td className="is-num">
                      {day.withdrawal_outflow > 0
                        ? `-${formatCurrency(day.withdrawal_outflow)}`
                        : '--'}
                    </td>
                    <td className="is-num">
                      {formatCurrency(day.net_available_after_obligations)}
                    </td>
                    <td>
                      {day.shortfall ? (
                        <Badge tone="warning">缺口 -{formatCurrency(day.shortfall_amount)}</Badge>
                      ) : day.events.length > 0 ? (
                        <Badge tone="neutral">{day.events[0].label || '有资金流'}</Badge>
                      ) : (
                        '--'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </section>
  );
}

export default ShadowAccountPanel;
