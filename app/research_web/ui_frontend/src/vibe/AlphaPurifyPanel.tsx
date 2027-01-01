import { useCallback, useEffect, useMemo, useState } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import '../styles/vibe-alphapurify.css';

export type AlphaPurifyTab = 'purify' | 'backtest' | 'whitebox' | 'exposures';
export type CorrMatrixMode = 'pearson' | 'spearman';

export interface PurificationMethodItem {
  id: string;
  family: string;
  label: string;
  description: string;
  requires: string[];
}

export interface PurificationFamilyGroup {
  id: string;
  label: string;
  scope: string;
  count: number;
  methods: PurificationMethodItem[];
}

export interface MethodsCatalogResponse {
  engine: string;
  polars_version: string;
  method_count: number;
  families: PurificationFamilyGroup[];
  methods: PurificationMethodItem[];
}

export interface DistributionDiagnostics {
  row_count: number;
  valid_count: number;
  null_count: number;
  mean: number | null;
  std: number | null;
  median: number | null;
  skew: number | null;
  min: number | null;
  max: number | null;
}

export interface PurifyStepTrace {
  step: string;
  family: string;
  label: string;
  outliers_clipped: number;
  elapsed_ms: number;
  diagnostics: DistributionDiagnostics;
}

export interface PurifyResponse {
  engine: string;
  polars_version: string;
  mode: string;
  factor_col: string;
  steps: string[];
  before: DistributionDiagnostics;
  after: DistributionDiagnostics;
  outliers_clipped: number;
  elapsed_ms: number;
  step_trace: PurifyStepTrace[];
}

export interface StreamSummaryMetrics {
  periods: number;
  cumulative_gross_return: number;
  cumulative_net_return: number;
  annualized_net_return: number;
  annualized_volatility: number;
  sharpe_ratio: number;
  max_drawdown: number;
  win_rate: number;
  avg_one_way_turnover: number;
  total_fee_drag: number;
  final_nav: number;
  final_gross_nav: number;
}

export interface WhiteboxConstituent {
  asset: string;
  industry: string | null;
  factor: number | null;
  weight_start: number;
  weight_end_drifted: number;
  asset_return: number;
  return_contribution: number;
  turnover_delta: number;
}

export interface WhiteboxSnapshot {
  date: string;
  quantile: string;
  is_rebalance_date: boolean;
  constituent_count: number;
  gross_return: number;
  fee_cost: number;
  net_return: number;
  one_way_turnover: number;
  two_way_turnover: number;
  sum_weight_start: number;
  sum_weight_end_drifted: number;
  sum_return_contribution: number;
  constituents: WhiteboxConstituent[];
}

export interface WhiteboxBacktestResponse {
  engine: string;
  polars_version: string;
  mode: string;
  config: {
    n_quantiles: number;
    fee_bps: number;
    slippage_bps: number;
    rebalance_every: number;
    side_modes: string[];
    periods_per_year: number;
  };
  dates: string[];
  quantile_labels: string[];
  ic_summary: {
    ic_mean: number;
    ic_std: number;
    ic_ir: number;
    ic_win_rate: number;
    rank_ic_mean: number;
    rank_ic_std: number;
    rank_ic_ir: number;
    rank_ic_win_rate: number;
    monotonicity: number;
  };
  quantile_metrics: Record<string, StreamSummaryMetrics>;
  side_metrics: Record<string, StreamSummaryMetrics>;
  nav_series: Array<Record<string, number | string | null>>;
  whitebox_snapshots: Record<string, Record<string, WhiteboxSnapshot>>;
  elapsed_ms: number;
}

export interface FactorAttributionRow {
  factor: string;
  mean_factor_return: number;
  std_factor_return: number;
  t_stat: number;
  win_rate: number;
  cumulative_contribution: number;
  additive_contribution: number;
  variance_share: number;
}

export interface ExposuresResponse {
  engine: string;
  polars_version: string;
  mode: string;
  factor_cols: string[];
  periods: number;
  total_observations: number;
  pearson_correlation: { labels: string[]; matrix: number[][] };
  spearman_correlation: { labels: string[]; matrix: number[][] };
  attribution: FactorAttributionRow[];
  residual: {
    mean_residual: number;
    std_residual: number;
    t_stat: number;
    cumulative_residual: number;
    avg_r_squared: number;
    unexplained_variance_ratio: number;
  };
  elapsed_ms: number;
}

export interface PipelinePreset {
  id: string;
  label: string;
  steps: readonly string[];
}

export const API_BASE = '/api/research/rsi-alphapurify';

export const DEFAULT_PIPELINE_STEPS: readonly string[] = [
  'fill_industry_median',
  'mad_3',
  'industry_mcap_ols',
  'zscore',
];

export const PIPELINE_PRESETS: readonly PipelinePreset[] = [
  {
    id: 'classic_neutral',
    label: '经典多因子 (MAD3 + 行业市值中性 + Z-Score)',
    steps: ['fill_industry_median', 'mad_3', 'industry_mcap_ols', 'zscore'],
  },
  {
    id: 'robust_rankgauss',
    label: '稳健正态化 (中位数填补 + IQR1.5 + RankGauss)',
    steps: ['fill_cross_median', 'iqr_1_5', 'log_mcap_ols', 'rank_gauss'],
  },
  {
    id: 'ridge_smooth',
    label: '低换手抗共线 (Huber + Ridge中性 + EMA5 + Tanh)',
    steps: ['fill_industry_median', 'huber_clip', 'ridge_neutralize', 'ema_5', 'tanh_squash'],
  },
];

export const PANEL_TABS: ReadonlyArray<{ id: AlphaPurifyTab; label: string }> = [
  { id: 'purify', label: '因子净化流水线' },
  { id: 'backtest', label: '白盒分组回测' },
  { id: 'whitebox', label: '任意时点权重透视' },
  { id: 'exposures', label: '暴露与归因' },
];

export function formatPct(value: number | null | undefined, signed = true): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  const prefix = signed && pct > 0 ? '+' : '';
  return `${prefix}${pct.toFixed(2)}%`;
}

export function formatNum(value: number | null | undefined, digits = 4, signed = false): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const prefix = signed && value > 0 ? '+' : '';
  return `${prefix}${value.toFixed(digits)}`;
}

export function toneClassForValue(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || Math.abs(value) < 1e-12) {
    return 'vibe-ap-tone-muted';
  }
  return value > 0 ? 'vibe-ap-tone-up' : 'vibe-ap-tone-down';
}

export function correlationCellClass(value: number, isDiagonal: boolean): string {
  if (isDiagonal) return 'vibe-ap-corr-diag';
  if (!Number.isFinite(value) || Math.abs(value) < 0.15) return '';
  if (value >= 0.45) return 'vibe-ap-corr-pos-strong';
  if (value > 0) return 'vibe-ap-corr-pos-mild';
  if (value <= -0.45) return 'vibe-ap-corr-neg-strong';
  return 'vibe-ap-corr-neg-mild';
}

export function labelForSeriesKey(key: string): string {
  if (key === 'long_short') return '多空 (Top-Bottom)';
  if (key === 'long') return '多头 (Top)';
  if (key === 'short') return '空头 (-Bottom)';
  return key;
}

export interface NavPolylineSpec {
  key: string;
  label: string;
  points: string;
  seriesClass: string;
  isPrimary: boolean;
  lastValue: number;
}

export interface NavChartGeometry {
  width: number;
  height: number;
  padLeft: number;
  padRight: number;
  padTop: number;
  padBottom: number;
  minVal: number;
  maxVal: number;
  baseY: number;
  lines: NavPolylineSpec[];
  xLabels: Array<{ x: number; label: string }>;
  yTicks: Array<{ y: number; label: string }>;
}

export function buildNavChartGeometry(
  navSeries: Array<Record<string, number | string | null>>,
  quantileLabels: string[],
): NavChartGeometry {
  const width = 720;
  const height = 240;
  const padLeft = 48;
  const padRight = 16;
  const padTop = 16;
  const padBottom = 26;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const keys = [...quantileLabels, 'long_short'].filter((k) =>
    navSeries.some((row) => typeof row[k] === 'number' && Number.isFinite(row[k] as number)),
  );
  const allVals: number[] = [1.0];
  for (const row of navSeries) {
    for (const key of keys) {
      const v = row[key];
      if (typeof v === 'number' && Number.isFinite(v)) allVals.push(v);
    }
  }
  const rawMin = Math.min(...allVals);
  const rawMax = Math.max(...allVals);
  const margin = Math.max((rawMax - rawMin) * 0.08, 0.02);
  const minVal = rawMin - margin;
  const maxVal = rawMax + margin;
  const span = Math.max(maxVal - minVal, 1e-6);

  const mapX = (idx: number): number => {
    if (navSeries.length <= 1) return padLeft;
    return padLeft + (idx / (navSeries.length - 1)) * plotW;
  };
  const mapY = (val: number): number => padTop + ((maxVal - val) / span) * plotH;

  const palette = ['is-s2', 'is-s3', 'is-s4', 'is-s5', 'is-s6'];
  const lines: NavPolylineSpec[] = keys.map((key, idx) => {
    const isPrimary = key === 'long_short';
    const coords: string[] = [];
    let lastVal = 1.0;
    navSeries.forEach((row, i) => {
      const v = row[key];
      if (typeof v === 'number' && Number.isFinite(v)) {
        lastVal = v;
        coords.push(`${mapX(i).toFixed(1)},${mapY(v).toFixed(1)}`);
      }
    });
    return {
      key,
      label: labelForSeriesKey(key),
      points: coords.join(' '),
      seriesClass: isPrimary ? 'is-s1' : palette[idx % palette.length],
      isPrimary,
      lastValue: lastVal,
    };
  });

  const xLabels: Array<{ x: number; label: string }> = [];
  if (navSeries.length > 0) {
    const idxs = Array.from(
      new Set([0, Math.floor((navSeries.length - 1) / 2), navSeries.length - 1]),
    );
    for (const i of idxs) {
      xLabels.push({ x: mapX(i), label: String(navSeries[i].date ?? '') });
    }
  }

  const yTicks = [maxVal, 1.0, minVal].map((v) => ({
    y: mapY(v),
    label: v.toFixed(2),
  }));

  return {
    width,
    height,
    padLeft,
    padRight,
    padTop,
    padBottom,
    minVal,
    maxVal,
    baseY: mapY(1.0),
    lines,
    xLabels,
    yTicks,
  };
}

export function resolveWhiteboxSnapshot(
  backtest: WhiteboxBacktestResponse | null,
  date: string,
  quantile: string,
): WhiteboxSnapshot | null {
  if (!backtest || !date || !quantile) return null;
  const byDate = backtest.whitebox_snapshots[date];
  if (!byDate) return null;
  return byDate[quantile] ?? null;
}

export function computeSnapshotReconDelta(snapshot: WhiteboxSnapshot | null): number | null {
  if (!snapshot) return null;
  return Math.abs(snapshot.sum_return_contribution - snapshot.gross_return);
}

export interface AlphaPurifyPanelProps {
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
  initialSteps?: string[];
  autoRunDemo?: boolean;
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail =
      typeof (payload as { detail?: unknown }).detail === 'string'
        ? (payload as { detail: string }).detail
        : `请求失败 (${res.status})`;
    throw new Error(detail);
  }
  return payload as T;
}

export function AlphaPurifyPanel({
  fetchJson = defaultFetchJson,
  initialSteps,
  autoRunDemo = true,
}: AlphaPurifyPanelProps) {
  const [activeTab, setActiveTab] = useState<AlphaPurifyTab>('purify');
  const [catalog, setCatalog] = useState<MethodsCatalogResponse | null>(null);
  const [steps, setSteps] = useState<string[]>(() =>
    initialSteps && initialSteps.length > 0 ? [...initialSteps] : [...DEFAULT_PIPELINE_STEPS],
  );
  const [purifyRes, setPurifyRes] = useState<PurifyResponse | null>(null);
  const [backtestRes, setBacktestRes] = useState<WhiteboxBacktestResponse | null>(null);
  const [exposuresRes, setExposuresRes] = useState<ExposuresResponse | null>(null);

  const [nQuantiles, setNQuantiles] = useState<number>(5);
  const [feeBps, setFeeBps] = useState<number>(15);
  const [slippageBps, setSlippageBps] = useState<number>(5);
  const [rebalanceEvery, setRebalanceEvery] = useState<number>(1);
  const [applyPurifyBeforeBacktest, setApplyPurifyBeforeBacktest] = useState<boolean>(true);

  const [selectedDate, setSelectedDate] = useState<string>('');
  const [selectedQuantile, setSelectedQuantile] = useState<string>('Q5');
  const [corrMode, setCorrMode] = useState<CorrMatrixMode>('pearson');

  const [loading, setLoading] = useState<boolean>(false);
  const [runningPurify, setRunningPurify] = useState<boolean>(false);
  const [runningBacktest, setRunningBacktest] = useState<boolean>(false);
  const [runningExposures, setRunningExposures] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const runPurify = useCallback(
    async (pipelineSteps: string[]) => {
      if (pipelineSteps.length === 0) {
        setError('请至少选择一个因子净化步骤');
        return;
      }
      setRunningPurify(true);
      setError(null);
      try {
        const res = await fetchJson<PurifyResponse>(`${API_BASE}/purify`, {
          method: 'POST',
          body: JSON.stringify({
            steps: pipelineSteps,
            use_reference_demo: true,
            include_records: false,
          }),
        });
        setPurifyRes(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : '因子净化执行失败');
      } finally {
        setRunningPurify(false);
      }
    },
    [fetchJson],
  );

  const runBacktest = useCallback(
    async (opts?: {
      stepsOverride?: string[];
      q?: number;
      fee?: number;
      slip?: number;
      reb?: number;
      usePurify?: boolean;
    }) => {
      setRunningBacktest(true);
      setError(null);
      const activeSteps = opts?.stepsOverride ?? steps;
      const qCount = opts?.q ?? nQuantiles;
      const feeVal = opts?.fee ?? feeBps;
      const slipVal = opts?.slip ?? slippageBps;
      const rebVal = opts?.reb ?? rebalanceEvery;
      const doPurify = opts?.usePurify ?? applyPurifyBeforeBacktest;
      try {
        const res = await fetchJson<WhiteboxBacktestResponse>(`${API_BASE}/whitebox-backtest`, {
          method: 'POST',
          body: JSON.stringify({
            use_reference_demo: true,
            purify_steps: doPurify && activeSteps.length > 0 ? activeSteps : null,
            n_quantiles: qCount,
            fee_bps: feeVal,
            slippage_bps: slipVal,
            rebalance_every: rebVal,
            side_modes: ['long', 'short', 'long_short'],
          }),
        });
        setBacktestRes(res);
        if (res.dates.length > 0) {
          setSelectedDate((prev) => (prev && res.dates.includes(prev) ? prev : res.dates[res.dates.length - 1]));
        }
        const topQ = res.quantile_labels[res.quantile_labels.length - 1] ?? 'Q5';
        setSelectedQuantile((prev) => {
          const validKeys = [...res.quantile_labels, 'long', 'short', 'long_short'];
          return prev && validKeys.includes(prev) ? prev : topQ;
        });
      } catch (err) {
        setError(err instanceof Error ? err.message : '白盒分组回测执行失败');
      } finally {
        setRunningBacktest(false);
      }
    },
    [fetchJson, steps, nQuantiles, feeBps, slippageBps, rebalanceEvery, applyPurifyBeforeBacktest],
  );

  const runExposures = useCallback(async () => {
    setRunningExposures(true);
    setError(null);
    try {
      const res = await fetchJson<ExposuresResponse>(`${API_BASE}/exposures`, {
        method: 'POST',
        body: JSON.stringify({
          use_reference_demo: true,
          factor_cols: ['factor', 'beta', 'value', 'momentum', 'volatility'],
          standardize_factors: true,
        }),
      });
      setExposuresRes(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '因子暴露与归因计算失败');
    } finally {
      setRunningExposures(false);
    }
  }, [fetchJson]);

  const bootstrapAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const cat = await fetchJson<MethodsCatalogResponse>(`${API_BASE}/methods`, { method: 'GET' });
      setCatalog(cat);
      if (autoRunDemo) {
        await Promise.all([runPurify(steps), runBacktest(), runExposures()]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法加载 AlphaPurify 方法目录');
    } finally {
      setLoading(false);
    }
  }, [fetchJson, autoRunDemo, runPurify, runBacktest, runExposures, steps]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    fetchJson<MethodsCatalogResponse>(`${API_BASE}/methods`, { method: 'GET' })
      .then((cat) => {
        if (!active) return;
        setCatalog(cat);
        if (autoRunDemo) {
          return Promise.all([
            fetchJson<PurifyResponse>(`${API_BASE}/purify`, {
              method: 'POST',
              body: JSON.stringify({
                steps,
                use_reference_demo: true,
                include_records: false,
              }),
            }).then((p) => {
              if (active) setPurifyRes(p);
            }),
            fetchJson<WhiteboxBacktestResponse>(`${API_BASE}/whitebox-backtest`, {
              method: 'POST',
              body: JSON.stringify({
                use_reference_demo: true,
                purify_steps: steps,
                n_quantiles: nQuantiles,
                fee_bps: feeBps,
                slippage_bps: slippageBps,
                rebalance_every: rebalanceEvery,
                side_modes: ['long', 'short', 'long_short'],
              }),
            }).then((bt) => {
              if (!active) return;
              setBacktestRes(bt);
              if (bt.dates.length > 0) setSelectedDate(bt.dates[bt.dates.length - 1]);
              if (bt.quantile_labels.length > 0) {
                setSelectedQuantile(bt.quantile_labels[bt.quantile_labels.length - 1]);
              }
            }),
            fetchJson<ExposuresResponse>(`${API_BASE}/exposures`, {
              method: 'POST',
              body: JSON.stringify({
                use_reference_demo: true,
                factor_cols: ['factor', 'beta', 'value', 'momentum', 'volatility'],
                standardize_factors: true,
              }),
            }).then((ex) => {
              if (active) setExposuresRes(ex);
            }),
          ]);
        }
        return undefined;
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'AlphaPurify 初始化失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
    // Run once on initial mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const toggleStep = useCallback((methodId: string) => {
    setSteps((prev) =>
      prev.includes(methodId) ? prev.filter((id) => id !== methodId) : [...prev, methodId],
    );
  }, []);

  const removeStepAt = useCallback((idx: number) => {
    setSteps((prev) => prev.filter((_, i) => i !== idx));
  }, []);

  const navGeometry = useMemo(
    () =>
      backtestRes
        ? buildNavChartGeometry(backtestRes.nav_series, backtestRes.quantile_labels)
        : null,
    [backtestRes],
  );

  const activeSnapshot = useMemo(
    () => resolveWhiteboxSnapshot(backtestRes, selectedDate, selectedQuantile),
    [backtestRes, selectedDate, selectedQuantile],
  );

  const reconDelta = useMemo(() => computeSnapshotReconDelta(activeSnapshot), [activeSnapshot]);

  const corrMatrix = useMemo(() => {
    if (!exposuresRes) return null;
    return corrMode === 'pearson'
      ? exposuresRes.pearson_correlation
      : exposuresRes.spearman_correlation;
  }, [exposuresRes, corrMode]);

  const lsMetrics = backtestRes?.side_metrics?.long_short ?? null;
  const rankIcMean = backtestRes?.ic_summary?.rank_ic_mean ?? null;
  const icIr = backtestRes?.ic_summary?.rank_ic_ir ?? backtestRes?.ic_summary?.ic_ir ?? null;

  if (loading && !catalog && !backtestRes) {
    return <StateView variant="loading" layout="table" title="正在加载 Polars 因子净化与白盒引擎…" />;
  }

  return (
    <section className="vibe-ap-root" data-vibe-alphapurify-panel="">
      {/* ── Quiet Header ── */}
      <header className="vibe-ap-header" data-alphapurify-header="">
        <div className="vibe-ap-header-copy">
          <h2 className="vibe-ap-title">AlphaPurify · Polars 因子净化与白盒回测</h2>
          <div className="vibe-ap-meta">
            <span>Polars {catalog?.polars_version ?? backtestRes?.polars_version ?? '--'}</span>
            <span>{catalog ? `${catalog.method_count} 项方法` : '42+ 项方法'}</span>
            {backtestRes?.mode === 'reference_demo' ? (
              <Badge tone="neutral">演示参考面板 (reference_demo)</Badge>
            ) : null}
          </div>
        </div>
        <div className="vibe-ap-header-actions">
          <Button
            variant="primary"
            size="sm"
            pending={runningPurify || runningBacktest}
            onClick={() => {
              void runPurify(steps);
              void runBacktest();
            }}
          >
            一键运行净化与回测
          </Button>
          <RefreshButton loading={loading} onClick={() => void bootstrapAll()} />
        </div>
      </header>

      {error ? (
        <StatusBanner tone="danger" title="执行异常" onDismiss={() => setError(null)}>
          {error}
        </StatusBanner>
      ) : null}

      {/* ── 4-KPI Strip ── */}
      <div className="vibe-ap-kpi-strip" data-alphapurify-kpis="">
        <div className="vibe-ap-kpi">
          <span className="vibe-ap-kpi-label">RankIC 均值</span>
          <span className={`vibe-ap-kpi-value ${toneClassForValue(rankIcMean)}`}>
            {formatNum(rankIcMean, 4, true)}
          </span>
          <span className="vibe-ap-kpi-sub">
            胜率 {formatPct(backtestRes?.ic_summary?.rank_ic_win_rate, false)} · 单调性{' '}
            {formatNum(backtestRes?.ic_summary?.monotonicity, 2)}
          </span>
        </div>

        <div className="vibe-ap-kpi">
          <span className="vibe-ap-kpi-label">IC_IR</span>
          <span className={`vibe-ap-kpi-value ${toneClassForValue(icIr)}`}>
            {formatNum(icIr, 3, true)}
          </span>
          <span className="vibe-ap-kpi-sub">
            Pearson IC {formatNum(backtestRes?.ic_summary?.ic_mean, 4, true)}
          </span>
        </div>

        <div className="vibe-ap-kpi">
          <span className="vibe-ap-kpi-label">多空年化净收益</span>
          <span className={`vibe-ap-kpi-value ${toneClassForValue(lsMetrics?.annualized_net_return)}`}>
            {formatPct(lsMetrics?.annualized_net_return, true)}
          </span>
          <span className="vibe-ap-kpi-sub">
            夏普 {formatNum(lsMetrics?.sharpe_ratio, 2)} · 回撤{' '}
            {formatPct(lsMetrics?.max_drawdown, false)}
          </span>
        </div>

        <div className="vibe-ap-kpi">
          <span className="vibe-ap-kpi-label">单边换手率</span>
          <span className="vibe-ap-kpi-value">
            {formatPct(lsMetrics?.avg_one_way_turnover, false)}
          </span>
          <span className="vibe-ap-kpi-sub">
            累计费滑损耗 {formatPct(lsMetrics?.total_fee_drag, false)}
          </span>
        </div>
      </div>

      {/* ── Pure-Text Underline Tabs ── */}
      <nav className="vibe-ap-tabs" role="tablist" aria-label="AlphaPurify 工作区页签" data-alphapurify-tabs="">
        {PANEL_TABS.map((tab) => {
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              className={`vibe-ap-tab${isActive ? ' is-active' : ''}`}
              onClick={() => setActiveTab(tab.id)}
            >
              <span>{tab.label}</span>
              {tab.id === 'purify' ? (
                <span className="vibe-ap-tab-count">{steps.length}</span>
              ) : null}
            </button>
          );
        })}
      </nav>

      {/* ── Tab 1: Factor Purification Pipeline ── */}
      {activeTab === 'purify' ? (
        <div className="vibe-ap-section" data-alphapurify-tab-purify="">
          <div className="vibe-ap-section-head">
            <div>
              <h3 className="vibe-ap-section-title">多步 Polars 截面/时序净化流水线</h3>
              <p className="vibe-ap-section-note">
                严格按单日截面分组（零前视），支持自由串联去极值、填补、中性化、标准化与因果平滑。
              </p>
            </div>
            <div className="vibe-ap-presets">
              {PIPELINE_PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className="vibe-ap-preset-btn"
                  onClick={() => {
                    const nextSteps = [...preset.steps];
                    setSteps(nextSteps);
                    void runPurify(nextSteps);
                  }}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <div className="vibe-ap-active-pipeline" data-alphapurify-pipeline-steps="">
            <span className="vibe-ap-field-label">已选流水线：</span>
            {steps.length === 0 ? (
              <span className="vibe-ap-section-note">尚未选择步骤，请从下方 5 大方法族点选。</span>
            ) : (
              steps.map((stepId, idx) => (
                <span key={`${stepId}-${idx}`} className="vibe-ap-step-item">
                  <span className="vibe-ap-step-idx">{idx + 1}.</span>
                  <span className="vibe-ap-step-code">{stepId}</span>
                  <button
                    type="button"
                    className="vibe-ap-step-remove"
                    aria-label={`移除步骤 ${stepId}`}
                    onClick={() => removeStepAt(idx)}
                  >
                    <ShellIcon name="close" className="ui-icon" />
                  </button>
                </span>
              ))
            )}
            <Button
              variant="primary"
              size="sm"
              pending={runningPurify}
              onClick={() => void runPurify(steps)}
            >
              执行净化
            </Button>
            {steps.length > 0 ? (
              <Button variant="ghost" size="sm" onClick={() => setSteps([])}>
                清空
              </Button>
            ) : null}
          </div>

          {/* Before vs After Distribution Diagnostics Table */}
          {purifyRes ? (
            <div className="vibe-ap-table-scroll" data-alphapurify-diagnostics="">
              <table className="vibe-ap-table">
                <thead>
                  <tr>
                    <th>分布诊断阶段</th>
                    <th className="is-num">有效样本</th>
                    <th className="is-num">缺失值</th>
                    <th className="is-num">均值</th>
                    <th className="is-num">标准差</th>
                    <th className="is-num">偏度 (Skew)</th>
                    <th className="is-num">最小值</th>
                    <th className="is-num">最大值</th>
                    <th className="is-num">截断极值数</th>
                    <th className="is-num">耗时 (ms)</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>净化前 (Raw)</td>
                    <td className="is-num">{purifyRes.before.valid_count}</td>
                    <td className="is-num">{purifyRes.before.null_count}</td>
                    <td className="is-num">{formatNum(purifyRes.before.mean, 4)}</td>
                    <td className="is-num">{formatNum(purifyRes.before.std, 4)}</td>
                    <td className="is-num">{formatNum(purifyRes.before.skew, 3)}</td>
                    <td className="is-num">{formatNum(purifyRes.before.min, 3)}</td>
                    <td className="is-num">{formatNum(purifyRes.before.max, 3)}</td>
                    <td className="is-num">--</td>
                    <td className="is-num">--</td>
                  </tr>
                  <tr>
                    <td>
                      <strong>净化后 ({purifyRes.engine})</strong>
                    </td>
                    <td className="is-num">{purifyRes.after.valid_count}</td>
                    <td className="is-num">{purifyRes.after.null_count}</td>
                    <td className="is-num">{formatNum(purifyRes.after.mean, 4)}</td>
                    <td className="is-num">{formatNum(purifyRes.after.std, 4)}</td>
                    <td className="is-num">{formatNum(purifyRes.after.skew, 3)}</td>
                    <td className="is-num">{formatNum(purifyRes.after.min, 3)}</td>
                    <td className="is-num">{formatNum(purifyRes.after.max, 3)}</td>
                    <td className="is-num">{purifyRes.outliers_clipped}</td>
                    <td className="is-num">{formatNum(purifyRes.elapsed_ms, 2)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          ) : null}

          {/* 5-Family 44-Method Selector */}
          <div className="vibe-ap-family-grid" data-alphapurify-method-catalog="">
            {(catalog?.families ?? []).map((fam) => (
              <div key={fam.id} className="vibe-ap-family-block">
                <div className="vibe-ap-family-head">
                  <span className="vibe-ap-family-title">{fam.label}</span>
                  <span className="vibe-ap-family-count">{fam.count} 项</span>
                </div>
                <div className="vibe-ap-method-list">
                  {fam.methods.map((m) => {
                    const selected = steps.includes(m.id);
                    return (
                      <button
                        key={m.id}
                        type="button"
                        aria-pressed={selected}
                        data-tooltip={m.description}
                        className={`vibe-ap-choice-btn${selected ? ' is-selected' : ''}`}
                        onClick={() => toggleStep(m.id)}
                      >
                        <span className="vibe-ap-step-code">{m.id}</span>
                        <span>{m.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {/* ── Tab 2: White-Box Quantile Backtest ── */}
      {activeTab === 'backtest' ? (
        <div className="vibe-ap-section" data-alphapurify-tab-backtest="">
          <div className="vibe-ap-toolbar">
            <label className="vibe-ap-field">
              <span className="vibe-ap-field-label">分位组数</span>
              <input
                type="number"
                min={2}
                max={10}
                className="vibe-ap-input is-num"
                value={nQuantiles}
                onChange={(e) => setNQuantiles(Math.max(2, Math.min(10, Number(e.target.value) || 5)))}
              />
            </label>
            <label className="vibe-ap-field">
              <span className="vibe-ap-field-label">单边佣金 (bps)</span>
              <input
                type="number"
                min={0}
                max={500}
                step={1}
                className="vibe-ap-input is-num"
                value={feeBps}
                onChange={(e) => setFeeBps(Math.max(0, Number(e.target.value) || 0))}
              />
            </label>
            <label className="vibe-ap-field">
              <span className="vibe-ap-field-label">单边滑点 (bps)</span>
              <input
                type="number"
                min={0}
                max={500}
                step={1}
                className="vibe-ap-input is-num"
                value={slippageBps}
                onChange={(e) => setSlippageBps(Math.max(0, Number(e.target.value) || 0))}
              />
            </label>
            <label className="vibe-ap-field">
              <span className="vibe-ap-field-label">调仓周期 (期)</span>
              <input
                type="number"
                min={1}
                max={12}
                className="vibe-ap-input is-num"
                value={rebalanceEvery}
                onChange={(e) => setRebalanceEvery(Math.max(1, Number(e.target.value) || 1))}
              />
            </label>
            <label className="vibe-ap-checkbox-row">
              <input
                type="checkbox"
                checked={applyPurifyBeforeBacktest}
                onChange={(e) => setApplyPurifyBeforeBacktest(e.target.checked)}
              />
              <span>先应用当前净化流水线 ({steps.length} 步)</span>
            </label>
            <Button
              variant="primary"
              size="sm"
              pending={runningBacktest}
              onClick={() => void runBacktest()}
            >
              运行回测
            </Button>
          </div>

          {/* Pure SVG Multi-Quantile NAV Chart */}
          {navGeometry && navGeometry.lines.length > 0 ? (
            <div className="vibe-ap-chart-wrap" data-alphapurify-nav-chart="">
              <div className="vibe-ap-chart-legend">
                {navGeometry.lines.map((line) => (
                  <span key={line.key} className="vibe-ap-legend-item">
                    <span className={`vibe-ap-legend-line ${line.seriesClass}`} />
                    <span>
                      {line.label}: {line.lastValue.toFixed(3)}
                    </span>
                  </span>
                ))}
              </div>
              <svg
                className="vibe-ap-svg"
                viewBox={`0 0 ${navGeometry.width} ${navGeometry.height}`}
                role="img"
                aria-label="多分位组与多空净值曲线图"
                data-alphapurify-nav-svg=""
              >
                {navGeometry.yTicks.map((tick, idx) => (
                  <g key={`ytick-${idx}`}>
                    <line
                      x1={navGeometry.padLeft}
                      x2={navGeometry.width - navGeometry.padRight}
                      y1={tick.y}
                      y2={tick.y}
                      className="vibe-ap-svg-grid"
                    />
                    <text
                      x={navGeometry.padLeft - 6}
                      y={tick.y + 3}
                      textAnchor="end"
                      className="vibe-ap-svg-axis-label"
                    >
                      {tick.label}
                    </text>
                  </g>
                ))}
                <line
                  x1={navGeometry.padLeft}
                  x2={navGeometry.width - navGeometry.padRight}
                  y1={navGeometry.baseY}
                  y2={navGeometry.baseY}
                  className="vibe-ap-svg-base"
                />
                {navGeometry.lines.map((line) => (
                  <polyline
                    key={line.key}
                    points={line.points}
                    className={`vibe-ap-svg-line ${line.seriesClass}${line.isPrimary ? ' is-primary' : ''}`}
                  />
                ))}
                {navGeometry.xLabels.map((xl, idx) => (
                  <text
                    key={`xlabel-${idx}`}
                    x={xl.x}
                    y={navGeometry.height - 6}
                    textAnchor={idx === 0 ? 'start' : idx === navGeometry.xLabels.length - 1 ? 'end' : 'middle'}
                    className="vibe-ap-svg-axis-label"
                  >
                    {xl.label}
                  </text>
                ))}
              </svg>
            </div>
          ) : (
            <StateView variant="empty" title="暂无净值曲线">
              点击运行回测生成分组净值曲线。
            </StateView>
          )}

          {/* Quantile & Side Metrics Table */}
          {backtestRes ? (
            <div className="vibe-ap-table-scroll" data-alphapurify-quantile-table="">
              <table className="vibe-ap-table">
                <thead>
                  <tr>
                    <th>分位 / 组合方向</th>
                    <th className="is-num">累计毛收益</th>
                    <th className="is-num">累计净收益</th>
                    <th className="is-num">年化净收益</th>
                    <th className="is-num">夏普比率</th>
                    <th className="is-num">最大回撤</th>
                    <th className="is-num">月度胜率</th>
                    <th className="is-num">单边换手</th>
                    <th className="is-num">费滑损耗</th>
                    <th className="is-num">期末净值</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    ...backtestRes.quantile_labels.map((ql) => ({
                      key: ql,
                      label: ql,
                      metrics: backtestRes.quantile_metrics[ql],
                    })),
                    ...(['long', 'short', 'long_short'] as const)
                      .filter((s) => Boolean(backtestRes.side_metrics[s]))
                      .map((s) => ({
                        key: s,
                        label: labelForSeriesKey(s),
                        metrics: backtestRes.side_metrics[s],
                      })),
                  ].map((row) => (
                    <tr key={row.key}>
                      <td>
                        <strong>{row.label}</strong>
                      </td>
                      <td className={`is-num ${toneClassForValue(row.metrics.cumulative_gross_return)}`}>
                        {formatPct(row.metrics.cumulative_gross_return)}
                      </td>
                      <td className={`is-num ${toneClassForValue(row.metrics.cumulative_net_return)}`}>
                        {formatPct(row.metrics.cumulative_net_return)}
                      </td>
                      <td className={`is-num ${toneClassForValue(row.metrics.annualized_net_return)}`}>
                        {formatPct(row.metrics.annualized_net_return)}
                      </td>
                      <td className="is-num">{formatNum(row.metrics.sharpe_ratio, 2)}</td>
                      <td className="is-num">{formatPct(row.metrics.max_drawdown, false)}</td>
                      <td className="is-num">{formatPct(row.metrics.win_rate, false)}</td>
                      <td className="is-num">{formatPct(row.metrics.avg_one_way_turnover, false)}</td>
                      <td className="is-num">{formatPct(row.metrics.total_fee_drag, false)}</td>
                      <td className="is-num">{formatNum(row.metrics.final_nav, 4)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* ── Tab 3: Arbitrary (Date × Quantile) White-Box Constituent Inspection ── */}
      {activeTab === 'whitebox' ? (
        <div className="vibe-ap-section" data-alphapurify-tab-whitebox="">
          <div className="vibe-ap-toolbar">
            <label className="vibe-ap-field">
              <span className="vibe-ap-field-label">截面积分日期</span>
              <select
                className="vibe-ap-select"
                value={selectedDate}
                onChange={(e) => setSelectedDate(e.target.value)}
                data-alphapurify-date-select=""
              >
                {(backtestRes?.dates ?? []).map((dt) => (
                  <option key={dt} value={dt}>
                    {dt}
                  </option>
                ))}
              </select>
            </label>

            <div className="vibe-ap-field">
              <span className="vibe-ap-field-label">分位组 / 方向</span>
              <div className="vibe-ap-method-list" data-alphapurify-quantile-selector="">
                {[...(backtestRes?.quantile_labels ?? []), 'long', 'short', 'long_short'].map(
                  (qKey) => {
                    const active = selectedQuantile === qKey;
                    return (
                      <button
                        key={qKey}
                        type="button"
                        aria-pressed={active}
                        className={`vibe-ap-choice-btn${active ? ' is-selected' : ''}`}
                        onClick={() => setSelectedQuantile(qKey)}
                      >
                        {labelForSeriesKey(qKey)}
                      </button>
                    );
                  },
                )}
              </div>
            </div>
          </div>

          {activeSnapshot ? (
            <>
              <div className="vibe-ap-audit-strip" data-alphapurify-audit-strip="">
                <span className="vibe-ap-audit-item">
                  <span>状态</span>
                  <Badge tone={activeSnapshot.is_rebalance_date ? 'info' : 'neutral'}>
                    {activeSnapshot.is_rebalance_date ? '调仓日' : '持仓漂移日'}
                  </Badge>
                </span>
                <span className="vibe-ap-audit-item">
                  <span>成分股</span>
                  <span className="vibe-ap-audit-num">{activeSnapshot.constituent_count}</span>
                </span>
                <span className="vibe-ap-audit-item">
                  <span>期初权重和</span>
                  <span className="vibe-ap-audit-num">
                    {formatPct(activeSnapshot.sum_weight_start, false)}
                  </span>
                </span>
                <span className="vibe-ap-audit-item">
                  <span>漂移后权重和</span>
                  <span className="vibe-ap-audit-num">
                    {formatPct(activeSnapshot.sum_weight_end_drifted, false)}
                  </span>
                </span>
                <span className="vibe-ap-audit-item">
                  <span>组毛收益</span>
                  <span className={`vibe-ap-audit-num ${toneClassForValue(activeSnapshot.gross_return)}`}>
                    {formatPct(activeSnapshot.gross_return)}
                  </span>
                </span>
                <span className="vibe-ap-audit-item">
                  <span>组净收益</span>
                  <span className={`vibe-ap-audit-num ${toneClassForValue(activeSnapshot.net_return)}`}>
                    {formatPct(activeSnapshot.net_return)}
                  </span>
                </span>
                <span className="vibe-ap-audit-item">
                  <span>白盒对账差</span>
                  <Badge tone={reconDelta !== null && reconDelta < 1e-6 ? 'success' : 'warning'}>
                    {reconDelta !== null ? `|Δ|=${reconDelta.toExponential(1)}` : '--'}
                  </Badge>
                </span>
              </div>

              <div className="vibe-ap-table-scroll" data-alphapurify-whitebox-table="">
                <table className="vibe-ap-table">
                  <thead>
                    <tr>
                      <th>标的</th>
                      <th>行业</th>
                      <th className="is-num">T-1 因子值</th>
                      <th className="is-num">期初权重</th>
                      <th className="is-num">漂移后权重</th>
                      <th className="is-num">换手变动</th>
                      <th className="is-num">个股收益</th>
                      <th className="is-num">收益贡献</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activeSnapshot.constituents.map((item) => (
                      <tr key={item.asset}>
                        <td className="vibe-ap-code-cell">{item.asset}</td>
                        <td>{item.industry ?? '--'}</td>
                        <td className="is-num">{formatNum(item.factor, 4)}</td>
                        <td className="is-num">{formatPct(item.weight_start, false)}</td>
                        <td className="is-num">{formatPct(item.weight_end_drifted, false)}</td>
                        <td className={`is-num ${toneClassForValue(item.turnover_delta)}`}>
                          {formatPct(item.turnover_delta, true)}
                        </td>
                        <td className={`is-num ${toneClassForValue(item.asset_return)}`}>
                          {formatPct(item.asset_return, true)}
                        </td>
                        <td className={`is-num ${toneClassForValue(item.return_contribution)}`}>
                          {formatPct(item.return_contribution, true)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <StateView variant="empty" title="暂无可透视的白盒快照">
              请先在「白盒分组回测」运行回测，再选择任意日期与分位组检查权重与个股贡献。
            </StateView>
          )}
        </div>
      ) : null}

      {/* ── Tab 4: Factor Correlation & Return Attribution ── */}
      {activeTab === 'exposures' ? (
        <div className="vibe-ap-section" data-alphapurify-tab-exposures="">
          <div className="vibe-ap-section-head">
            <div>
              <h3 className="vibe-ap-section-title">因子相关性矩阵与 Fama-MacBeth 收益归因</h3>
              <p className="vibe-ap-section-note">
                跨期截面平均 R² {formatPct(exposuresRes?.residual?.avg_r_squared, false)} · 未解释方差{' '}
                {formatPct(exposuresRes?.residual?.unexplained_variance_ratio, false)}
              </p>
            </div>
            <div className="vibe-ap-header-actions">
              <button
                type="button"
                aria-pressed={corrMode === 'pearson'}
                className={`vibe-ap-choice-btn${corrMode === 'pearson' ? ' is-selected' : ''}`}
                onClick={() => setCorrMode('pearson')}
              >
                Pearson 相关
              </button>
              <button
                type="button"
                aria-pressed={corrMode === 'spearman'}
                className={`vibe-ap-choice-btn${corrMode === 'spearman' ? ' is-selected' : ''}`}
                onClick={() => setCorrMode('spearman')}
              >
                Spearman 秩相关
              </button>
              <Button
                variant="secondary"
                size="sm"
                pending={runningExposures}
                onClick={() => void runExposures()}
              >
                重算归因
              </Button>
            </div>
          </div>

          {corrMatrix ? (
            <div className="vibe-ap-table-scroll" data-alphapurify-corr-matrix="">
              <table className="vibe-ap-table">
                <thead>
                  <tr>
                    <th>因子 ({corrMode === 'pearson' ? 'Pearson' : 'Spearman'})</th>
                    {corrMatrix.labels.map((col) => (
                      <th key={col} className="is-num">
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {corrMatrix.labels.map((rowLabel, rIdx) => (
                    <tr key={rowLabel}>
                      <td className="vibe-ap-code-cell">{rowLabel}</td>
                      {corrMatrix.matrix[rIdx].map((val, cIdx) => (
                        <td
                          key={`${rowLabel}-${cIdx}`}
                          className={`is-num ${correlationCellClass(val, rIdx === cIdx)}`}
                        >
                          {formatNum(val, 3, rIdx !== cIdx)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {exposuresRes ? (
            <div className="vibe-ap-table-scroll" data-alphapurify-attribution-table="">
              <table className="vibe-ap-table">
                <thead>
                  <tr>
                    <th>归因因子</th>
                    <th className="is-num">期均收益</th>
                    <th className="is-num">期收益标准差</th>
                    <th className="is-num">Fama-MacBeth t</th>
                    <th className="is-num">正收益胜率</th>
                    <th className="is-num">累计复利贡献</th>
                    <th className="is-num">方差解释占比</th>
                  </tr>
                </thead>
                <tbody>
                  {exposuresRes.attribution.map((row) => (
                    <tr key={row.factor}>
                      <td className="vibe-ap-code-cell">{row.factor}</td>
                      <td className={`is-num ${toneClassForValue(row.mean_factor_return)}`}>
                        {formatPct(row.mean_factor_return)}
                      </td>
                      <td className="is-num">{formatPct(row.std_factor_return, false)}</td>
                      <td className={`is-num ${toneClassForValue(row.t_stat)}`}>
                        {formatNum(row.t_stat, 2, true)}
                      </td>
                      <td className="is-num">{formatPct(row.win_rate, false)}</td>
                      <td className={`is-num ${toneClassForValue(row.cumulative_contribution)}`}>
                        {formatPct(row.cumulative_contribution)}
                      </td>
                      <td className="is-num">{formatPct(row.variance_share, false)}</td>
                    </tr>
                  ))}
                  <tr>
                    <td>
                      <strong>未解释残差 (Residual α)</strong>
                    </td>
                    <td className={`is-num ${toneClassForValue(exposuresRes.residual.mean_residual)}`}>
                      {formatPct(exposuresRes.residual.mean_residual)}
                    </td>
                    <td className="is-num">{formatPct(exposuresRes.residual.std_residual, false)}</td>
                    <td className={`is-num ${toneClassForValue(exposuresRes.residual.t_stat)}`}>
                      {formatNum(exposuresRes.residual.t_stat, 2, true)}
                    </td>
                    <td className="is-num">--</td>
                    <td className={`is-num ${toneClassForValue(exposuresRes.residual.cumulative_residual)}`}>
                      {formatPct(exposuresRes.residual.cumulative_residual)}
                    </td>
                    <td className="is-num">
                      {formatPct(exposuresRes.residual.unexplained_variance_ratio, false)}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

export default AlphaPurifyPanel;
