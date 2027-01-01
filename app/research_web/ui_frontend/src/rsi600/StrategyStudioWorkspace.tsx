import { Suspense, lazy, useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import type { SelectToAskAnchor, SelectToAskTarget } from '../vibe/SelectToAskPopover';
import '../styles/rsi600-strategy-studio.css';

export type StudioTopMode = 'five_views' | 'factor_factory' | 'ml_walkforward' | 'sector_rotation';
export type StrategyViewTab = 'natural_language' | 'canvas' | 'form' | 'code' | 'results';
export type StudioNodeType =
  | 'data_source'
  | 'indicator'
  | 'factor'
  | 'signal'
  | 'risk_guard'
  | 'portfolio_weight';
export type LifecycleStage = 'R0' | 'R1' | 'R2' | 'R3' | 'R4' | 'R5' | 'R6';
export type FactorLibraryScope = 'draft' | 'shared';

export interface StudioStrategyListItem {
  strategy_id: string;
  title: string;
  preset_key?: string | null;
  is_preset: boolean;
  current_version: number;
  lifecycle_stage: LifecycleStage;
  lifecycle_label?: string;
  rebalance_freq?: string;
  universe?: string[];
  node_count: number;
  edge_count: number;
  has_reuse_provenance?: boolean;
}

export interface CanvasNode {
  id: string;
  type: StudioNodeType;
  type_label?: string;
  label: string;
  x: number;
  y: number;
  frequency: string;
  frequency_label?: string;
  available_lag: number;
  lag_badge?: string;
  params: Record<string, unknown>;
  ports?: { in: string[]; out: string[] };
  description?: string;
  code_snippet?: string;
  has_custom_code?: boolean;
}

export interface CanvasEdge {
  id: string;
  source: string;
  target: string;
  lag_offset: number;
  resample: string;
  valid?: boolean;
  lag_annotation?: string;
}

export interface StrategyDetailResponse {
  strategy: {
    strategy_id: string;
    title: string;
    preset_key?: string | null;
    current_version: number;
    viewing_version: number;
    lifecycle_stage: LifecycleStage;
    lifecycle_label?: string;
    created_at?: string;
    updated_at?: string;
  };
  ir: {
    strategy_id: string;
    title: string;
    description: string;
    universe: string[];
    rebalance_freq: string;
    lifecycle_stage: LifecycleStage;
    version: number;
    parent_version: number | null;
    params: Record<string, unknown>;
    risk_guards: Record<string, unknown>;
    nodes: CanvasNode[];
    edges: CanvasEdge[];
    assumptions?: string[];
    reuse_provenance?: ReuseProvenance | null;
  };
  views: {
    natural_language: {
      summary: string;
      step_by_step: Array<{ step: number; node_id: string; node_type: string; text: string }>;
      ambiguity_checklist: Array<{
        id: string;
        severity: string;
        item: string;
        status: string;
        note: string;
      }>;
      assumptions: string[];
      reuse_summary?: ReuseProvenance | null;
    };
    canvas: {
      nodes: CanvasNode[];
      edges: CanvasEdge[];
      validation: {
        valid: boolean;
        errors: Array<{ code: string; message: string }>;
        warnings: Array<{ code: string; message: string }>;
        topological_order: string[];
        max_effective_lag: number;
      };
    };
    form: {
      strategy_meta: {
        title: string;
        description: string;
        universe: string[];
        rebalance_freq: string;
        lifecycle_stage: LifecycleStage;
      };
      param_fields: Array<{
        scope: 'strategy' | 'node';
        node_id: string | null;
        node_label: string;
        key: string;
        label: string;
        type: string;
        value: unknown;
      }>;
      risk_guards: Record<string, unknown>;
    };
    code: {
      language: string;
      readonly: boolean;
      execution_notice: string;
      source: string;
      custom_snippets: Array<{ node_id: string; label: string; code_snippet: string }>;
      ir_hash: string;
    };
    results: {
      current_version: number;
      parent_version: number | null;
      lifecycle_stage: LifecycleStage;
      lifecycle_label?: string;
      version_diff: {
        has_parent: boolean;
        has_changes: boolean;
        from_version: number | null;
        to_version: number;
        summary_lines: string[];
      };
      experiments: Array<{
        experiment_id: string;
        strategy_version: number;
        kind: string;
        label: string;
        metrics: Record<string, unknown>;
        created_at: string;
      }>;
    };
  };
  history: Array<{
    version: number;
    parent_version: number | null;
    source_view: string;
    change_summary: string;
    ir_hash: string;
    created_at: string;
  }>;
}

export interface ReuseProvenance {
  base_preset_id?: string;
  source_strategy_id?: string;
  source_strategy_title?: string;
  target_strategy_id?: string;
  reuse_ratio_pct?: number;
  shared_components?: Array<{ id: string; name: string; origin: string }>;
  sector_specific_differences?: Array<{
    dimension: string;
    dividend_v1: string;
    sector_v2: string;
  }>;
  reused_components?: Array<{
    component: string;
    origin: string;
    status: string;
    detail: string;
  }>;
  domain_adaptations?: Array<{
    component: string;
    status: string;
    detail: string;
  }>;
}

export interface FactorItem {
  factor_id: string;
  code: string;
  name: string;
  library_scope: FactorLibraryScope;
  lifecycle_stage: LifecycleStage;
  lifecycle_label?: string;
  market: string;
  purpose: string;
  formula: string;
  available_lag: number;
  tags: string[];
  decay_status: string;
  latest_eval?: {
    status: string;
    mode: string;
    valid_periods: number;
    summary?: {
      mean_rank_ic: number | null;
      rank_ic_ir: number | null;
      net_spread_mean: number | null;
      quantile_monotonicity: number | null;
    };
  } | null;
}

export interface FactorEvaluationResult {
  status: string;
  mode: string;
  fee_bps: number;
  valid_periods: number;
  avg_cross_section: number;
  warnings: string[];
  summary: {
    mean_rank_ic: number | null;
    rank_ic_ir: number | null;
    mean_pearson_ic: number | null;
    ic_positive_ratio: number | null;
    gross_spread_mean: number | null;
    net_spread_mean: number | null;
    gross_spread_cum: number | null;
    net_spread_cum: number | null;
    avg_turnover: number | null;
    quantile_monotonicity: number | null;
  };
  quantiles: Array<{ quantile: string; index: number; mean_return: number; periods: number }>;
  decay_diagnostics: {
    status: string;
    first_half_rank_ic: number | null;
    second_half_rank_ic: number | null;
    decay_delta: number | null;
  };
  series: Array<{
    date: string;
    n_assets: number;
    rank_ic: number | null;
    pearson_ic: number | null;
    gross_spread: number;
    net_spread: number;
    turnover: number;
  }>;
}

export interface MlEvalBlock {
  n_samples: number;
  hit_rate: number | null;
  rank_ic: number | null;
  brier_score: number | null;
  ece: number | null;
  calibration_bins: Array<{
    bin_label: string;
    count: number;
    avg_pred_prob: number | null;
    observed_hit_rate: number | null;
    calibration_gap: number | null;
  }>;
}

export interface MlWalkforwardResult {
  status: string;
  mode: string;
  model_type: string;
  ridge_alpha: number;
  verdict: string;
  verdict_label: string;
  config: {
    total_periods: number;
    dev_periods: number;
    train_periods: number;
    test_periods: number;
    holdout_periods: number;
    fold_count: number;
  };
  leakage_checks: {
    grouped_by_period: boolean;
    cross_boundary_overlap: number;
    holdout_overlap: number;
    passed: boolean;
  };
  holdout_isolation: {
    dev_range: string;
    holdout_range: string;
    notice: string;
  };
  walkforward_oos: {
    baseline: MlEvalBlock;
    ml_model: MlEvalBlock;
    brier_delta: number;
    rank_ic_delta: number;
  };
  holdout_summary: {
    baseline: MlEvalBlock;
    ml_model: MlEvalBlock;
  };
  folds: Array<{
    fold_index: number;
    train_range: string;
    test_range: string;
    baseline_hit_rate: number | null;
    ml_hit_rate: number | null;
    baseline_rank_ic: number | null;
    ml_rank_ic: number | null;
    baseline_brier: number | null;
    ml_brier: number | null;
  }>;
}

export interface SectorNavPoint {
  period: string;
  signal_period: string;
  strategy_nav: number;
  benchmark_nav: number;
  strategy_return: number;
  benchmark_return: number;
  excess_return: number;
  turnover: number;
}

export interface SectorRotationResult {
  status: string;
  mode: string;
  pit_alignment: string;
  top_k: number;
  fee_bps: number;
  weighting_mode: string;
  weights: Record<string, number>;
  trade_periods: number;
  strategy_metrics: {
    cumulative_return: number | null;
    annualized_return: number | null;
    annualized_volatility: number | null;
    max_drawdown: number | null;
    sharpe_ratio: number | null;
    avg_turnover: number;
    total_fee_drag: number;
  };
  benchmark_metrics: {
    cumulative_return: number | null;
    annualized_return: number | null;
    max_drawdown: number | null;
    sharpe_ratio: number | null;
  };
  excess_metrics: {
    cumulative_excess: number;
    annualized_excess: number;
    win_rate_vs_benchmark: number;
  };
  nav_series: SectorNavPoint[];
  holdings_log: Array<{
    trade_period: string;
    signal_period: string;
    selected_sectors: Array<{
      sector_code: string;
      sector_name: string;
      weight: number;
      composite_score: number;
      realized_return: number;
    }>;
    turnover: number;
    portfolio_return: number;
    benchmark_return: number;
  }>;
  reuse_provenance: ReuseProvenance;
}

export interface StrategyStudioWorkspaceProps {
  initialStrategyId?: string;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const STUDIO_API_BASE = '/api/research/rsi-studio';
export const STUDIO_API_STRATEGIES = `${STUDIO_API_BASE}/strategies`;
export const STUDIO_API_FACTORS = `${STUDIO_API_BASE}/factors`;
export const STUDIO_API_FACTORS_EVAL = `${STUDIO_API_BASE}/factors/evaluate`;
export const STUDIO_API_ML_WALKFORWARD = `${STUDIO_API_BASE}/ml/walkforward`;
export const STUDIO_API_SECTOR_BACKTEST = `${STUDIO_API_BASE}/sector-rotation/backtest`;

export const STUDIO_TOP_MODES: readonly { key: StudioTopMode; label: string }[] = [
  { key: 'five_views', label: '策略五视图' },
  { key: 'factor_factory', label: '因子工厂' },
  { key: 'ml_walkforward', label: 'ML 滚动验证' },
  { key: 'sector_rotation', label: '行业轮动复现' },
];

export const STRATEGY_VIEW_TABS: readonly { key: StrategyViewTab; label: string }[] = [
  { key: 'natural_language', label: '自然语言' },
  { key: 'canvas', label: '节点画布' },
  { key: 'form', label: '参数表单' },
  { key: 'code', label: '专业代码' },
  { key: 'results', label: '实验结果' },
];

export const NODE_TYPE_OPTIONS: readonly { value: StudioNodeType; label: string }[] = [
  { value: 'data_source', label: '数据源' },
  { value: 'indicator', label: '指标计算' },
  { value: 'factor', label: '因子加工' },
  { value: 'signal', label: '择时/选股信号' },
  { value: 'risk_guard', label: '风控护栏' },
  { value: 'portfolio_weight', label: '组合权重' },
];

export const LIFECYCLE_STAGE_TONES: Record<LifecycleStage, Tone> = {
  R0: 'neutral',
  R1: 'neutral',
  R2: 'info',
  R3: 'info',
  R4: 'success',
  R5: 'warning',
  R6: 'success',
};

export function formatPct(value: number | null | undefined, signed = true): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  const prefix = signed && pct > 0 ? '+' : '';
  return `${prefix}${pct.toFixed(2)}%`;
}

export function formatDecimal(value: number | null | undefined, digits = 3): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '--';
  return value.toFixed(digits);
}

export function formatParamPreview(params: Record<string, unknown> | undefined): string {
  if (!params) return '默认参数';
  const entries = Object.entries(params);
  if (entries.length === 0) return '默认参数';
  return entries
    .slice(0, 2)
    .map(([k, v]) => `${k}=${String(v)}`)
    .join(' · ');
}

export function computeEdgeBezierPath(
  source: { x: number; y: number },
  target: { x: number; y: number },
  nodeWidth = 188,
  nodeHeight = 76,
): { path: string; midX: number; midY: number } {
  const sx = source.x + nodeWidth;
  const sy = source.y + nodeHeight / 2;
  const tx = target.x;
  const ty = target.y + nodeHeight / 2;
  const dx = Math.max(40, Math.abs(tx - sx) * 0.45);
  const path = `M ${sx} ${sy} C ${sx + dx} ${sy}, ${tx - dx} ${ty}, ${tx} ${ty}`;
  return { path, midX: (sx + tx) / 2, midY: (sy + ty) / 2 - 6 };
}

export function buildNavChartGeometry(
  series: readonly SectorNavPoint[],
  width = 680,
  height = 200,
  padX = 44,
  padY = 18,
): {
  strategyPoints: string;
  benchmarkPoints: string;
  minNav: number;
  maxNav: number;
  yTicks: Array<{ y: number; label: string }>;
  xTicks: Array<{ x: number; label: string }>;
} {
  if (!series || series.length === 0) {
    return {
      strategyPoints: '',
      benchmarkPoints: '',
      minNav: 1,
      maxNav: 1,
      yTicks: [],
      xTicks: [],
    };
  }
  const allNavs = series.flatMap((pt) => [pt.strategy_nav, pt.benchmark_nav]);
  const rawMin = Math.min(...allNavs, 1.0);
  const rawMax = Math.max(...allNavs, 1.0);
  const span = Math.max(0.05, rawMax - rawMin);
  const minNav = rawMin - span * 0.08;
  const maxNav = rawMax + span * 0.08;
  const plotW = Math.max(10, width - padX * 2);
  const plotH = Math.max(10, height - padY * 2);

  const toX = (idx: number) =>
    series.length === 1 ? padX + plotW / 2 : padX + (idx / (series.length - 1)) * plotW;
  const toY = (nav: number) => padY + ((maxNav - nav) / Math.max(1e-6, maxNav - minNav)) * plotH;

  const strategyPoints = series
    .map((pt, idx) => `${toX(idx).toFixed(1)},${toY(pt.strategy_nav).toFixed(1)}`)
    .join(' ');
  const benchmarkPoints = series
    .map((pt, idx) => `${toX(idx).toFixed(1)},${toY(pt.benchmark_nav).toFixed(1)}`)
    .join(' ');

  const yTicks = [0, 0.5, 1].map((frac) => {
    const val = maxNav - frac * (maxNav - minNav);
    return { y: padY + frac * plotH, label: val.toFixed(2) };
  });

  const xIndices =
    series.length <= 2
      ? series.map((_, idx) => idx)
      : [0, Math.floor((series.length - 1) / 2), series.length - 1];
  const xTicks = xIndices.map((idx) => ({ x: toX(idx), label: series[idx].period }));

  return { strategyPoints, benchmarkPoints, minNav, maxNav, yTicks, xTicks };
}

export function normalizeFourDimWeights(weights: {
  prosperity: number;
  earnings_revision: number;
  valuation_pct: number;
  momentum: number;
}): { prosperity: number; earnings_revision: number; valuation_pct: number; momentum: number } {
  const safe = {
    prosperity: Math.max(0, Number.isFinite(weights.prosperity) ? weights.prosperity : 0),
    earnings_revision: Math.max(
      0,
      Number.isFinite(weights.earnings_revision) ? weights.earnings_revision : 0,
    ),
    valuation_pct: Math.max(0, Number.isFinite(weights.valuation_pct) ? weights.valuation_pct : 0),
    momentum: Math.max(0, Number.isFinite(weights.momentum) ? weights.momentum : 0),
  };
  const sum = safe.prosperity + safe.earnings_revision + safe.valuation_pct + safe.momentum;
  if (sum <= 0) {
    return { prosperity: 0.3, earnings_revision: 0.25, valuation_pct: 0.25, momentum: 0.2 };
  }
  return {
    prosperity: Number((safe.prosperity / sum).toFixed(4)),
    earnings_revision: Number((safe.earnings_revision / sum).toFixed(4)),
    valuation_pct: Number((safe.valuation_pct / sum).toFixed(4)),
    momentum: Number((safe.momentum / sum).toFixed(4)),
  };
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
    ...init,
  });
  if (!res.ok) {
    let detail = `请求失败 (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: string };
      if (errBody?.detail) detail = errBody.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export function StrategyStudioWorkspace({
  initialStrategyId,
  fetchJson = defaultFetchJson,
}: StrategyStudioWorkspaceProps) {
  const [topMode, setTopMode] = useState<StudioTopMode>('five_views');
  const [viewTab, setViewTab] = useState<StrategyViewTab>('canvas');

  // Strategy studio state
  const [strategies, setStrategies] = useState<StudioStrategyListItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>(initialStrategyId || 'dividend_five_dim_v1');
  const [detail, setDetail] = useState<StrategyDetailResponse | null>(null);
  const [loadingStudio, setLoadingStudio] = useState<boolean>(true);
  const [savingStudio, setSavingStudio] = useState<boolean>(false);
  const [studioError, setStudioError] = useState<string | null>(null);
  const [studioNotice, setStudioNotice] = useState<string | null>(null);

  // New strategy inline composer
  const [showCreateStrip, setShowCreateStrip] = useState<boolean>(false);
  const [newTitle, setNewTitle] = useState<string>('');
  const [forkSourceId, setForkSourceId] = useState<string>('dividend_five_dim_v1');

  // Canvas inspector & add-node state
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [nodeLabelDraft, setNodeLabelDraft] = useState<string>('');
  const [nodeLagDraft, setNodeLagDraft] = useState<string>('1');
  const [nodeParamsDraft, setNodeParamsDraft] = useState<string>('{}');
  const [nodeSnippetDraft, setNodeSnippetDraft] = useState<string>('');
  const [showAddNode, setShowAddNode] = useState<boolean>(false);
  const [addNodeType, setAddNodeType] = useState<StudioNodeType>('indicator');
  const [addNodeLabel, setAddNodeLabel] = useState<string>('行业拥挤度过滤');
  const [addNodeParent, setAddNodeParent] = useState<string>('');
  const [addNodeLag, setAddNodeLag] = useState<string>('1');

  // Form view & NL view drafts
  const [nlInstruction, setNlInstruction] = useState<string>('');
  const [formTitle, setFormTitle] = useState<string>('');
  const [formFreq, setFormFreq] = useState<string>('monthly');
  const [formStage, setFormStage] = useState<LifecycleStage>('R3');
  const [formMaxSingleWeight, setFormMaxSingleWeight] = useState<string>('0.4');
  const [formMaxDdStop, setFormMaxDdStop] = useState<string>('0.15');
  const [formFeeBps, setFormFeeBps] = useState<string>('15');
  const [copiedCode, setCopiedCode] = useState<boolean>(false);

  // Factor Factory state
  const [factors, setFactors] = useState<FactorItem[]>([]);
  const [factorScopeFilter, setFactorScopeFilter] = useState<'all' | FactorLibraryScope>('all');
  const [factorEval, setFactorEval] = useState<FactorEvaluationResult | null>(null);
  const [loadingFactors, setLoadingFactors] = useState<boolean>(false);
  const [evaluatingFactorId, setEvaluatingFactorId] = useState<string | null>(null);
  const [showNewFactor, setShowNewFactor] = useState<boolean>(false);
  const [newFactorCode, setNewFactorCode] = useState<string>('');
  const [newFactorName, setNewFactorName] = useState<string>('');
  const [newFactorScope, setNewFactorScope] = useState<FactorLibraryScope>('draft');
  const [newFactorFormula, setNewFactorFormula] = useState<string>('');

  // ML Walk-Forward state
  const [mlTrainPeriods, setMlTrainPeriods] = useState<string>('12');
  const [mlTestPeriods, setMlTestPeriods] = useState<string>('3');
  const [mlHoldoutPeriods, setMlHoldoutPeriods] = useState<string>('6');
  const [mlAlpha, setMlAlpha] = useState<string>('1.0');
  const [mlModelType, setMlModelType] = useState<'ridge_logistic' | 'ridge_linear'>('ridge_logistic');
  const [mlResult, setMlResult] = useState<MlWalkforwardResult | null>(null);
  const [runningMl, setRunningMl] = useState<boolean>(false);

  // Sector Rotation state
  const [srTopK, setSrTopK] = useState<string>('3');
  const [srFeeBps, setSrFeeBps] = useState<string>('15');
  const [srWeightMode, setSrWeightMode] = useState<'equal' | 'score_weighted'>('equal');
  const [srWeights, setSrWeights] = useState({
    prosperity: 0.3,
    earnings_revision: 0.25,
    valuation_pct: 0.25,
    momentum: 0.2,
  });
  const [srResult, setSrResult] = useState<SectorRotationResult | null>(null);
  const [runningSr, setRunningSr] = useState<boolean>(false);
  const [s2aTarget, setS2aTarget] = useState<SelectToAskTarget | null>(null);
  const [s2aAnchor, setS2aAnchor] = useState<SelectToAskAnchor | null>(null);

  const handleLoadLiveSectorPanel = useCallback((payload: Record<string, unknown>) => {
    const backtest = payload.backtest as SectorRotationResult | null | undefined;
    if (backtest && typeof backtest === 'object') {
      setSrResult(backtest);
      setStudioNotice('已载入本地 PIT 真实行业轮动面板并完成 T-1 回测。');
    } else if (payload.status === 'insufficient_local_data') {
      setStudioNotice('本地历史数据月数不足，未捏造合成行业面板。');
    }
  }, []);

  const syncFormAndInspectorFromDetail = useCallback((nextDetail: StrategyDetailResponse) => {
    setFormTitle(nextDetail.ir.title);
    setFormFreq(nextDetail.ir.rebalance_freq);
    setFormStage(nextDetail.ir.lifecycle_stage);
    const rg = nextDetail.ir.risk_guards || {};
    setFormMaxSingleWeight(String(rg.max_single_weight ?? 0.4));
    setFormMaxDdStop(String(rg.max_drawdown_stop ?? 0.15));
    setFormFeeBps(String(nextDetail.ir.params?.fee_bps ?? 15));

    const nodes = nextDetail.views.canvas.nodes;
    if (nodes.length > 0) {
      setSelectedNodeId((prev) => {
        const keep = nodes.find((n) => n.id === prev);
        const chosen = keep || nodes[0];
        setNodeLabelDraft(chosen.label);
        setNodeLagDraft(String(chosen.available_lag));
        setNodeParamsDraft(JSON.stringify(chosen.params || {}, null, 2));
        setNodeSnippetDraft(chosen.code_snippet || '');
        return chosen.id;
      });
      setAddNodeParent((prev) => prev || nodes[0].id);
    }
  }, []);

  const loadStrategyListAndDetail = useCallback(
    async (targetId?: string) => {
      setLoadingStudio(true);
      setStudioError(null);
      try {
        const listRes = await fetchJson<{ items: StudioStrategyListItem[] }>(STUDIO_API_STRATEGIES);
        const items = listRes.items || [];
        setStrategies(items);
        const effectiveId =
          targetId ||
          (items.some((s) => s.strategy_id === selectedId)
            ? selectedId
            : items[0]?.strategy_id || 'dividend_five_dim_v1');
        setSelectedId(effectiveId);
        const detRes = await fetchJson<StrategyDetailResponse>(
          `${STUDIO_API_STRATEGIES}/${encodeURIComponent(effectiveId)}`,
        );
        setDetail(detRes);
        syncFormAndInspectorFromDetail(detRes);
      } catch (err) {
        setStudioError(err instanceof Error ? err.message : '加载策略工作台失败');
      } finally {
        setLoadingStudio(false);
      }
    },
    [fetchJson, selectedId, syncFormAndInspectorFromDetail],
  );

  const loadFactors = useCallback(async () => {
    setLoadingFactors(true);
    setStudioError(null);
    try {
      const res = await fetchJson<{ items: FactorItem[] }>(STUDIO_API_FACTORS);
      setFactors(res.items || []);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : '加载因子库失败');
    } finally {
      setLoadingFactors(false);
    }
  }, [fetchJson]);

  useEffect(() => {
    void loadStrategyListAndDetail(initialStrategyId);
  }, [initialStrategyId]);

  useEffect(() => {
    if (topMode === 'factor_factory' && factors.length === 0) {
      void loadFactors();
    }
  }, [topMode, factors.length, loadFactors]);

  const handleSelectStrategy = async (nextId: string) => {
    setSelectedId(nextId);
    setStudioNotice(null);
    await loadStrategyListAndDetail(nextId);
  };

  const handleCreateStrategy = async (event: FormEvent) => {
    event.preventDefault();
    if (!newTitle.trim()) return;
    setSavingStudio(true);
    setStudioError(null);
    try {
      const created = await fetchJson<StrategyDetailResponse>(STUDIO_API_STRATEGIES, {
        method: 'POST',
        body: JSON.stringify({
          fork_from_id: forkSourceId,
          title: newTitle.trim(),
        }),
      });
      setShowCreateStrip(false);
      setNewTitle('');
      setStudioNotice(`已基于 ${forkSourceId} 创建新策略「${created.strategy.title}」`);
      await loadStrategyListAndDetail(created.strategy.strategy_id);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : '创建策略失败');
    } finally {
      setSavingStudio(false);
    }
  };

  const handleSelectCanvasNode = (node: CanvasNode) => {
    setSelectedNodeId(node.id);
    setNodeLabelDraft(node.label);
    setNodeLagDraft(String(node.available_lag));
    setNodeParamsDraft(JSON.stringify(node.params || {}, null, 2));
    setNodeSnippetDraft(node.code_snippet || '');
  };

  const applyPatch = async (payload: Record<string, unknown>, okMessage: string) => {
    if (!detail) return;
    setSavingStudio(true);
    setStudioError(null);
    setStudioNotice(null);
    try {
      const updated = await fetchJson<StrategyDetailResponse>(
        `${STUDIO_API_STRATEGIES}/${encodeURIComponent(detail.strategy.strategy_id)}`,
        {
          method: 'PATCH',
          body: JSON.stringify(payload),
        },
      );
      setDetail(updated);
      syncFormAndInspectorFromDetail(updated);
      setStudioNotice(`${okMessage}（已生成不可变版本 v${updated.ir.version}，五视图已同步）`);
      const listRes = await fetchJson<{ items: StudioStrategyListItem[] }>(STUDIO_API_STRATEGIES);
      setStrategies(listRes.items || []);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : '保存策略变更失败');
    } finally {
      setSavingStudio(false);
    }
  };

  const handleSaveSelectedNode = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedNodeId) return;
    let parsedParams: Record<string, unknown>;
    try {
      parsedParams = JSON.parse(nodeParamsDraft || '{}') as Record<string, unknown>;
    } catch {
      setStudioError('节点参数 JSON 格式错误，请检查语法');
      return;
    }
    await applyPatch(
      {
        source_view: 'canvas',
        update_nodes: [
          {
            id: selectedNodeId,
            label: nodeLabelDraft.trim() || selectedNodeId,
            available_lag: Number.parseInt(nodeLagDraft, 10) || 0,
            params: parsedParams,
            code_snippet: nodeSnippetDraft,
          },
        ],
      },
      `节点 ${selectedNodeId} 已更新`,
    );
  };

  const handleAddCanvasNode = async (event: FormEvent) => {
    event.preventDefault();
    if (!detail || !addNodeLabel.trim()) return;
    const newId = `n_${addNodeType.slice(0, 3)}_${Date.now().toString(36).slice(-4)}`;
    const parentNode = detail.views.canvas.nodes.find((n) => n.id === addNodeParent);
    const x = parentNode ? parentNode.x + 220 : 280;
    const y = parentNode ? parentNode.y + 95 : 260;
    const newNode = {
      id: newId,
      type: addNodeType,
      label: addNodeLabel.trim(),
      frequency: detail.ir.rebalance_freq,
      available_lag: Number.parseInt(addNodeLag, 10) || 1,
      x,
      y,
      params: { enabled: true },
    };
    const addEdges =
      parentNode && addNodeType !== 'data_source'
        ? [
            {
              id: `e_${parentNode.id}_${newId}`,
              source: parentNode.id,
              target: newId,
              lag_offset: 0,
              resample: 'none',
            },
          ]
        : [];
    await applyPatch(
      {
        source_view: 'canvas',
        add_nodes: [newNode],
        add_edges: addEdges,
      },
      `已新增画布节点「${addNodeLabel.trim()}」`,
    );
    setShowAddNode(false);
  };

  const handleSaveFormView = async (event: FormEvent) => {
    event.preventDefault();
    await applyPatch(
      {
        source_view: 'form',
        title: formTitle.trim() || detail?.ir.title,
        rebalance_freq: formFreq,
        lifecycle_stage: formStage,
        params: {
          fee_bps: Number.parseFloat(formFeeBps) || 15,
        },
        risk_guards: {
          max_single_weight: Number.parseFloat(formMaxSingleWeight) || 0.4,
          max_drawdown_stop: Number.parseFloat(formMaxDdStop) || 0.15,
        },
      },
      '参数表单与风控护栏已保存',
    );
  };

  const handleApplyNlInstruction = async (event: FormEvent) => {
    event.preventDefault();
    if (!nlInstruction.trim()) return;
    await applyPatch(
      {
        source_view: 'natural_language',
        nl_instruction: nlInstruction.trim(),
      },
      '自然语言修订已解析并回写至规范 IR',
    );
    setNlInstruction('');
  };

  const handleCreateFactor = async (event: FormEvent) => {
    event.preventDefault();
    if (!newFactorCode.trim() || !newFactorName.trim()) return;
    setLoadingFactors(true);
    setStudioError(null);
    try {
      await fetchJson<FactorItem>(STUDIO_API_FACTORS, {
        method: 'POST',
        body: JSON.stringify({
          code: newFactorCode.trim(),
          name: newFactorName.trim(),
          library_scope: newFactorScope,
          formula: newFactorFormula.trim(),
          available_lag: 1,
        }),
      });
      setShowNewFactor(false);
      setNewFactorCode('');
      setNewFactorName('');
      setNewFactorFormula('');
      await loadFactors();
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : '登记因子失败');
    } finally {
      setLoadingFactors(false);
    }
  };

  const handleEvaluateFactor = async (factor?: FactorItem) => {
    setEvaluatingFactorId(factor?.factor_id || '__demo__');
    setStudioError(null);
    try {
      const res = await fetchJson<FactorEvaluationResult>(STUDIO_API_FACTORS_EVAL, {
        method: 'POST',
        body: JSON.stringify({
          factor_id: factor?.factor_id,
          factor_code: factor?.code || 'val_pb_pct_60m',
          fee_bps: 15.0,
          n_quantiles: 5,
          use_reference_demo: true,
        }),
      });
      setFactorEval(res);
      await loadFactors();
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : '截面因子评测失败');
    } finally {
      setEvaluatingFactorId(null);
    }
  };

  const handleRunMlWalkforward = async (event?: FormEvent) => {
    event?.preventDefault();
    setRunningMl(true);
    setStudioError(null);
    try {
      const res = await fetchJson<MlWalkforwardResult>(STUDIO_API_ML_WALKFORWARD, {
        method: 'POST',
        body: JSON.stringify({
          train_periods: Number.parseInt(mlTrainPeriods, 10) || 12,
          test_periods: Number.parseInt(mlTestPeriods, 10) || 3,
          holdout_periods: Number.parseInt(mlHoldoutPeriods, 10) || 6,
          ridge_alpha: Number.parseFloat(mlAlpha) || 1.0,
          model_type: mlModelType,
          use_reference_demo: true,
        }),
      });
      setMlResult(res);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : 'ML 滚动验证失败');
    } finally {
      setRunningMl(false);
    }
  };

  const handleRunSectorRotation = async (event?: FormEvent) => {
    event?.preventDefault();
    setRunningSr(true);
    setStudioError(null);
    try {
      const normW = normalizeFourDimWeights(srWeights);
      const res = await fetchJson<SectorRotationResult>(STUDIO_API_SECTOR_BACKTEST, {
        method: 'POST',
        body: JSON.stringify({
          top_k: Number.parseInt(srTopK, 10) || 3,
          fee_bps: Number.parseFloat(srFeeBps) || 15,
          weighting_mode: srWeightMode,
          weights: normW,
          strategy_id:
            detail?.strategy.strategy_id === 'sector_rotation_four_dim_v1'
              ? 'sector_rotation_four_dim_v1'
              : undefined,
        }),
      });
      setSrResult(res);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : '行业轮动回测失败');
    } finally {
      setRunningSr(false);
    }
  };

  const filteredFactors = useMemo(
    () =>
      factorScopeFilter === 'all'
        ? factors
        : factors.filter((f) => f.library_scope === factorScopeFilter),
    [factors, factorScopeFilter],
  );

  const selectedNode = useMemo(
    () => detail?.views.canvas.nodes.find((n) => n.id === selectedNodeId) || null,
    [detail, selectedNodeId],
  );

  const nodeMap = useMemo(() => {
    const map = new Map<string, CanvasNode>();
    for (const node of detail?.views.canvas.nodes || []) {
      map.set(node.id, node);
    }
    return map;
  }, [detail]);

  const navGeom = useMemo(
    () => buildNavChartGeometry(srResult?.nav_series || []),
    [srResult],
  );

  return (
    <section className="rsi-studio-ws" data-testid="rsi600-strategy-studio">
      {/* Quiet Studio Header */}
      <header className="rsi-studio-header">
        <div className="rsi-studio-header-left">
          <h2 className="rsi-studio-title">策略五视图工作台</h2>
          {detail ? (
            <div className="rsi-studio-meta">
              <Badge tone={LIFECYCLE_STAGE_TONES[detail.strategy.lifecycle_stage] || 'neutral'}>
                {detail.strategy.lifecycle_label || detail.strategy.lifecycle_stage}
              </Badge>
              <span>v{detail.ir.version}</span>
              <span>{detail.ir.nodes.length} 节点</span>
            </div>
          ) : null}
        </div>
        <div className="rsi-studio-header-controls">
          <select
            aria-label="选择策略"
            className="rsi-studio-select"
            value={selectedId}
            onChange={(e) => void handleSelectStrategy(e.target.value)}
          >
            {strategies.map((item) => (
              <option key={item.strategy_id} value={item.strategy_id}>
                {item.title} (v{item.current_version})
              </option>
            ))}
          </select>
          <Button
            variant="primary"
            size="sm"
            onClick={() => setShowCreateStrip((prev) => !prev)}
          >
            <ShellIcon name="plus" className="ui-icon" />
            新建策略
          </Button>
          <RefreshButton
            loading={loadingStudio}
            onClick={() => void loadStrategyListAndDetail(selectedId)}
          />
        </div>
      </header>

      {/* Inline Create / Fork Strip */}
      {showCreateStrip ? (
        <form className="rsi-studio-inline-strip" onSubmit={(e) => void handleCreateStrategy(e)}>
          <label className="rsi-studio-field">
            <span className="rsi-studio-field-label">新策略名称</span>
            <input
              className="rsi-studio-input"
              placeholder="例如：高股息+行业景气复合版"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              required
            />
          </label>
          <label className="rsi-studio-field">
            <span className="rsi-studio-field-label">基线模板</span>
            <select
              className="rsi-studio-select"
              value={forkSourceId}
              onChange={(e) => setForkSourceId(e.target.value)}
            >
              {strategies.map((item) => (
                <option key={item.strategy_id} value={item.strategy_id}>
                  分叉自：{item.title}
                </option>
              ))}
            </select>
          </label>
          <Button type="submit" variant="primary" size="sm" pending={savingStudio}>
            创建
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setShowCreateStrip(false)}>
            取消
          </Button>
        </form>
      ) : null}

      {studioError ? (
        <StatusBanner tone="danger" title="操作受阻" onDismiss={() => setStudioError(null)}>
          {studioError}
        </StatusBanner>
      ) : null}

      {studioNotice ? (
        <StatusBanner tone="success" onDismiss={() => setStudioNotice(null)}>
          {studioNotice}
        </StatusBanner>
      ) : null}

      {/* Top Pure-Text Underline Mode Bar */}
      <nav className="rsi-studio-mode-bar" role="tablist" aria-label="策略工作台模块">
        {STUDIO_TOP_MODES.map((mode) => (
          <button
            key={mode.key}
            type="button"
            role="tab"
            className="rsi-studio-tab"
            aria-selected={topMode === mode.key}
            onClick={() => setTopMode(mode.key)}
          >
            {mode.label}
          </button>
        ))}
      </nav>

      {/* Mode 1: 策略五视图 */}
      {topMode === 'five_views' ? (
        loadingStudio && !detail ? (
          <StateView variant="loading" layout="split" title="正在加载策略五视图 IR…" />
        ) : !detail ? (
          <StateView variant="empty" title="暂无策略数据">
            请先刷新或新建策略。
          </StateView>
        ) : (
          <div className="rsi-studio-section">
            <div className="rsi-studio-subtabs" role="tablist" aria-label="策略五视图切换">
              {STRATEGY_VIEW_TABS.map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  className="rsi-studio-tab"
                  aria-selected={viewTab === tab.key}
                  onClick={() => setViewTab(tab.key)}
                >
                  {tab.label}
                  {tab.key === 'results' ? (
                    <span className="rsi-studio-tab-count">{detail.history.length}</span>
                  ) : null}
                </button>
              ))}
            </div>

            {/* Sub-view 1: 自然语言 */}
            {viewTab === 'natural_language' ? (
              <div className="rsi-studio-section">
                <p className="rsi-nl-summary">{detail.views.natural_language.summary}</p>
                <ol className="rsi-nl-steps">
                  {detail.views.natural_language.step_by_step.map((step) => (
                    <li key={step.node_id}>{step.text}</li>
                  ))}
                </ol>

                <form
                  className="rsi-studio-inline-strip"
                  onSubmit={(e) => void handleApplyNlInstruction(e)}
                >
                  <label className="rsi-studio-field" style={{ flex: 1 }}>
                    <span className="rsi-studio-field-label">
                      自然语言结构化修订（双向同步至规范 IR 与其余四视图）
                    </span>
                    <input
                      className="rsi-studio-input"
                      placeholder="例如：调仓频率改为周频，最大单资产权重改为0.25，止损线改为0.12"
                      value={nlInstruction}
                      onChange={(e) => setNlInstruction(e.target.value)}
                    />
                  </label>
                  <Button type="submit" variant="primary" size="sm" pending={savingStudio}>
                    应用
                  </Button>
                </form>

                <div className="rsi-studio-section-head">
                  <h3 className="rsi-studio-section-title">口径与假设核查清单</h3>
                </div>
                <div className="rsi-studio-table-wrap">
                  <table className="rsi-studio-table">
                    <thead>
                      <tr>
                        <th>检查项</th>
                        <th>当前状态</th>
                        <th>审计说明</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.views.natural_language.ambiguity_checklist.map((row) => (
                        <tr key={row.id}>
                          <td>{row.item}</td>
                          <td>
                            <Badge
                              tone={
                                row.severity === 'ok'
                                  ? 'success'
                                  : row.severity === 'high'
                                    ? 'danger'
                                    : row.severity === 'warn'
                                      ? 'warning'
                                      : 'neutral'
                              }
                            >
                              {row.status}
                            </Badge>
                          </td>
                          <td>{row.note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            {/* Sub-view 2: 交互式节点画布 */}
            {viewTab === 'canvas' ? (
              <div className="rsi-canvas-layout">
                <div className="rsi-canvas-stage-wrap">
                  <div className="rsi-canvas-toolbar">
                    <div className="rsi-studio-meta">
                      <Badge tone={detail.views.canvas.validation.valid ? 'success' : 'danger'}>
                        {detail.views.canvas.validation.valid ? 'DAG 零前视已通过' : 'DAG 存在阻断'}
                      </Badge>
                      <span>最大滞后 T-{detail.views.canvas.validation.max_effective_lag}</span>
                      <span>{detail.views.canvas.edges.length} 条连边</span>
                    </div>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setShowAddNode((prev) => !prev)}
                    >
                      <ShellIcon name="plus" className="ui-icon" />
                      添加节点
                    </Button>
                  </div>

                  {showAddNode ? (
                    <form
                      className="rsi-studio-inline-strip"
                      onSubmit={(e) => void handleAddCanvasNode(e)}
                    >
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">节点类型</span>
                        <select
                          className="rsi-studio-select"
                          value={addNodeType}
                          onChange={(e) => setAddNodeType(e.target.value as StudioNodeType)}
                        >
                          {NODE_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">节点名称</span>
                        <input
                          className="rsi-studio-input"
                          value={addNodeLabel}
                          onChange={(e) => setAddNodeLabel(e.target.value)}
                          required
                        />
                      </label>
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">上游节点</span>
                        <select
                          className="rsi-studio-select"
                          value={addNodeParent}
                          onChange={(e) => setAddNodeParent(e.target.value)}
                        >
                          {detail.views.canvas.nodes.map((n) => (
                            <option key={n.id} value={n.id}>
                              {n.label} (T-{n.available_lag})
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">滞后 T-k</span>
                        <input
                          className="rsi-studio-input is-num"
                          type="number"
                          min={0}
                          max={12}
                          value={addNodeLag}
                          onChange={(e) => setAddNodeLag(e.target.value)}
                        />
                      </label>
                      <Button type="submit" variant="primary" size="sm" pending={savingStudio}>
                        添加
                      </Button>
                    </form>
                  ) : null}

                  <div className="rsi-canvas-viewport" data-testid="rsi-dag-canvas">
                    <div className="rsi-canvas-surface">
                      <svg className="rsi-canvas-edges" viewBox="0 0 1220 380" preserveAspectRatio="none">
                        {detail.views.canvas.edges.map((edge) => {
                          const src = nodeMap.get(edge.source);
                          const dst = nodeMap.get(edge.target);
                          if (!src || !dst) return null;
                          const geom = computeEdgeBezierPath(src, dst);
                          const isActive =
                            selectedNodeId === edge.source || selectedNodeId === edge.target;
                          const cls =
                            edge.valid === false
                              ? 'rsi-canvas-edge-path is-invalid'
                              : isActive
                                ? 'rsi-canvas-edge-path is-active'
                                : 'rsi-canvas-edge-path';
                          return (
                            <g key={edge.id}>
                              <path d={geom.path} className={cls} />
                              <text
                                x={geom.midX}
                                y={geom.midY}
                                textAnchor="middle"
                                className="rsi-canvas-edge-label"
                              >
                                {edge.lag_annotation || `shift=${edge.lag_offset}`}
                              </text>
                            </g>
                          );
                        })}
                      </svg>

                      {detail.views.canvas.nodes.map((node) => (
                        <button
                          key={node.id}
                          type="button"
                          className={`rsi-canvas-node${selectedNodeId === node.id ? ' is-selected' : ''}`}
                          style={{ left: `${node.x}px`, top: `${node.y}px` }}
                          onClick={() => handleSelectCanvasNode(node)}
                        >
                          <span className="rsi-canvas-node-top">
                            <span className="rsi-canvas-node-type">
                              {node.type_label || node.type}
                            </span>
                            <span className="rsi-canvas-node-lag">
                              {node.lag_badge || `T-${node.available_lag}`}
                            </span>
                          </span>
                          <span className="rsi-canvas-node-title" data-tooltip={node.label}>
                            {node.label}
                          </span>
                          <span className="rsi-canvas-node-params">
                            {formatParamPreview(node.params)}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                {/* Right-Hand Node Inspector */}
                <aside className="rsi-canvas-inspector" aria-label="节点属性检查器">
                  <h3 className="rsi-canvas-inspector-title">节点检查器</h3>
                  {selectedNode ? (
                    <form
                      className="rsi-studio-section"
                      onSubmit={(e) => void handleSaveSelectedNode(e)}
                    >
                      <div className="rsi-studio-meta">
                        <span>{selectedNode.id}</span>
                        <span>{selectedNode.type_label || selectedNode.type}</span>
                        <span>{selectedNode.frequency_label || selectedNode.frequency}</span>
                      </div>
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">节点名称</span>
                        <input
                          className="rsi-studio-input"
                          value={nodeLabelDraft}
                          onChange={(e) => setNodeLabelDraft(e.target.value)}
                        />
                      </label>
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">PIT 可见滞后期 (available_lag)</span>
                        <input
                          className="rsi-studio-input is-num"
                          type="number"
                          min={0}
                          max={24}
                          value={nodeLagDraft}
                          onChange={(e) => setNodeLagDraft(e.target.value)}
                        />
                      </label>
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">节点参数 (JSON)</span>
                        <textarea
                          className="rsi-studio-textarea is-code"
                          value={nodeParamsDraft}
                          onChange={(e) => setNodeParamsDraft(e.target.value)}
                        />
                      </label>
                      <label className="rsi-studio-field">
                        <span className="rsi-studio-field-label">
                          自定义代码片段（原样保留至代码视图，永不 eval）
                        </span>
                        <textarea
                          className="rsi-studio-textarea is-code"
                          placeholder="# 可选审计说明代码段"
                          value={nodeSnippetDraft}
                          onChange={(e) => setNodeSnippetDraft(e.target.value)}
                        />
                      </label>
                      <Button type="submit" variant="primary" size="sm" pending={savingStudio}>
                        保存
                      </Button>
                    </form>
                  ) : (
                    <p className="rsi-studio-section-note">点击左侧画布中的任意节点进行编辑。</p>
                  )}
                </aside>
              </div>
            ) : null}

            {/* Sub-view 3: 参数表单 */}
            {viewTab === 'form' ? (
              <form className="rsi-studio-section" onSubmit={(e) => void handleSaveFormView(e)}>
                <div className="rsi-form-grid">
                  <label className="rsi-studio-field">
                    <span className="rsi-studio-field-label">策略名称</span>
                    <input
                      className="rsi-studio-input"
                      value={formTitle}
                      onChange={(e) => setFormTitle(e.target.value)}
                    />
                  </label>
                  <label className="rsi-studio-field">
                    <span className="rsi-studio-field-label">调仓频率</span>
                    <select
                      className="rsi-studio-select"
                      value={formFreq}
                      onChange={(e) => setFormFreq(e.target.value)}
                    >
                      <option value="daily">日频</option>
                      <option value="weekly">周频</option>
                      <option value="monthly">月频</option>
                      <option value="quarterly">季频</option>
                    </select>
                  </label>
                  <label className="rsi-studio-field">
                    <span className="rsi-studio-field-label">R0–R6 生命周期阶段</span>
                    <select
                      className="rsi-studio-select"
                      value={formStage}
                      onChange={(e) => setFormStage(e.target.value as LifecycleStage)}
                    >
                      {(['R0', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6'] as LifecycleStage[]).map((st) => (
                        <option key={st} value={st}>
                          {st}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="rsi-studio-field">
                    <span className="rsi-studio-field-label">手续费假设 (bps)</span>
                    <input
                      className="rsi-studio-input is-num"
                      type="number"
                      step="1"
                      value={formFeeBps}
                      onChange={(e) => setFormFeeBps(e.target.value)}
                    />
                  </label>
                  <label className="rsi-studio-field">
                    <span className="rsi-studio-field-label">单资产/单行业权重上限</span>
                    <input
                      className="rsi-studio-input is-num"
                      type="number"
                      step="0.05"
                      min="0.05"
                      max="1"
                      value={formMaxSingleWeight}
                      onChange={(e) => setFormMaxSingleWeight(e.target.value)}
                    />
                  </label>
                  <label className="rsi-studio-field">
                    <span className="rsi-studio-field-label">最大回撤熔断阈值</span>
                    <input
                      className="rsi-studio-input is-num"
                      type="number"
                      step="0.01"
                      min="0.02"
                      max="0.8"
                      value={formMaxDdStop}
                      onChange={(e) => setFormMaxDdStop(e.target.value)}
                    />
                  </label>
                </div>

                <div>
                  <Button type="submit" variant="primary" size="sm" pending={savingStudio}>
                    保存
                  </Button>
                </div>

                <div className="rsi-studio-table-wrap">
                  <table className="rsi-studio-table">
                    <thead>
                      <tr>
                        <th>归属节点</th>
                        <th>参数键</th>
                        <th>类型</th>
                        <th className="is-num">当前值</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.views.form.param_fields.map((field) => (
                        <tr key={`${field.node_id || 'global'}_${field.key}`}>
                          <td>{field.node_label}</td>
                          <td>{field.key}</td>
                          <td>{field.type}</td>
                          <td className="is-num">{String(field.value)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </form>
            ) : null}

            {/* Sub-view 4: 专业代码 */}
            {viewTab === 'code' ? (
              <div className="rsi-studio-section">
                <div className="rsi-studio-section-head">
                  <p className="rsi-studio-section-note">
                    {detail.views.code.execution_notice} · IR Hash {detail.views.code.ir_hash}
                  </p>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      void navigator.clipboard?.writeText(detail.views.code.source);
                      setCopiedCode(true);
                      window.setTimeout(() => setCopiedCode(false), 1400);
                    }}
                  >
                    <ShellIcon name={copiedCode ? 'check' : 'copy'} className="ui-icon" />
                    {copiedCode ? '已复制' : '复制代码'}
                  </Button>
                </div>
                <pre className="rsi-code-block">{detail.views.code.source}</pre>
              </div>
            ) : null}

            {/* Sub-view 5: 实验结果与版本差异 */}
            {viewTab === 'results' ? (
              <div className="rsi-studio-section">
                <div className="rsi-studio-section-head">
                  <h3 className="rsi-studio-section-title">
                    版本结构差异 (
                    {detail.views.results.version_diff.from_version
                      ? `v${detail.views.results.version_diff.from_version} → v${detail.views.results.version_diff.to_version}`
                      : `v${detail.views.results.version_diff.to_version}`}
                    )
                  </h3>
                </div>
                <ul className="rsi-diff-list">
                  {detail.views.results.version_diff.summary_lines.map((line, idx) => (
                    <li key={idx}>{line}</li>
                  ))}
                </ul>

                <div className="rsi-studio-section-head">
                  <h3 className="rsi-studio-section-title">不可变版本历史</h3>
                </div>
                <div className="rsi-studio-table-wrap">
                  <table className="rsi-studio-table">
                    <thead>
                      <tr>
                        <th>版本</th>
                        <th>来源视图</th>
                        <th>变更摘要</th>
                        <th>IR 校验和</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.history.map((h) => (
                        <tr key={h.version}>
                          <td>v{h.version}</td>
                          <td>{h.source_view}</td>
                          <td>{h.change_summary}</td>
                          <td>{h.ir_hash.slice(0, 12)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {detail.views.results.experiments.length > 0 ? (
                  <>
                    <div className="rsi-studio-section-head">
                      <h3 className="rsi-studio-section-title">关联实验快照</h3>
                    </div>
                    <div className="rsi-studio-table-wrap">
                      <table className="rsi-studio-table">
                        <thead>
                          <tr>
                            <th>实验编号</th>
                            <th>版本</th>
                            <th>说明</th>
                            <th className="is-num">累计收益</th>
                            <th className="is-num">超额收益</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.views.results.experiments.map((exp) => (
                            <tr key={exp.experiment_id}>
                              <td>{exp.experiment_id}</td>
                              <td>v{exp.strategy_version}</td>
                              <td>{exp.label}</td>
                              <td className="is-num">
                                {formatPct(exp.metrics.strategy_cumulative_return as number | null)}
                              </td>
                              <td className="is-num">
                                {formatPct(exp.metrics.cumulative_excess as number | null)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                ) : null}
              </div>
            ) : null}
          </div>
        )
      ) : null}

      {/* Mode 2: 因子工厂 */}
      {topMode === 'factor_factory' ? (
        <div className="rsi-studio-section">
          <div className="rsi-studio-section-head">
            <div className="rsi-studio-subtabs" role="tablist" aria-label="因子库归属筛选">
              {(
                [
                  ['all', '全部因子'],
                  ['shared', '共享因子库'],
                  ['draft', '个人草稿库'],
                ] as const
              ).map(([scopeKey, label]) => (
                <button
                  key={scopeKey}
                  type="button"
                  role="tab"
                  className="rsi-studio-tab"
                  aria-selected={factorScopeFilter === scopeKey}
                  onClick={() => setFactorScopeFilter(scopeKey)}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="rsi-studio-header-controls">
              <Button variant="primary" size="sm" onClick={() => setShowNewFactor((v) => !v)}>
                <ShellIcon name="plus" className="ui-icon" />
                登记因子
              </Button>
              <Button
                variant="secondary"
                size="sm"
                pending={evaluatingFactorId !== null}
                onClick={() => void handleEvaluateFactor(filteredFactors[0])}
              >
                执行截面评测
              </Button>
            </div>
          </div>

          {showNewFactor ? (
            <form className="rsi-studio-inline-strip" onSubmit={(e) => void handleCreateFactor(e)}>
              <label className="rsi-studio-field">
                <span className="rsi-studio-field-label">因子代码</span>
                <input
                  className="rsi-studio-input"
                  placeholder="rev_momentum_3m"
                  value={newFactorCode}
                  onChange={(e) => setNewFactorCode(e.target.value)}
                  required
                />
              </label>
              <label className="rsi-studio-field">
                <span className="rsi-studio-field-label">因子名称</span>
                <input
                  className="rsi-studio-input"
                  placeholder="营收增速边际动量"
                  value={newFactorName}
                  onChange={(e) => setNewFactorName(e.target.value)}
                  required
                />
              </label>
              <label className="rsi-studio-field">
                <span className="rsi-studio-field-label">归属库</span>
                <select
                  className="rsi-studio-select"
                  value={newFactorScope}
                  onChange={(e) => setNewFactorScope(e.target.value as FactorLibraryScope)}
                >
                  <option value="draft">个人草稿 (draft)</option>
                  <option value="shared">共享库 (shared)</option>
                </select>
              </label>
              <label className="rsi-studio-field" style={{ flex: 1 }}>
                <span className="rsi-studio-field-label">表达式</span>
                <input
                  className="rsi-studio-input"
                  placeholder="zscore(rev_yoy_t1 - rev_yoy_t2)"
                  value={newFactorFormula}
                  onChange={(e) => setNewFactorFormula(e.target.value)}
                />
              </label>
              <Button type="submit" variant="primary" size="sm" pending={loadingFactors}>
                保存
              </Button>
            </form>
          ) : null}

          <div className="rsi-studio-table-wrap">
            <table className="rsi-studio-table">
              <thead>
                <tr>
                  <th>因子代码</th>
                  <th>名称</th>
                  <th>归属</th>
                  <th>阶段</th>
                  <th>滞后</th>
                  <th className="is-num">最新 RankIC</th>
                  <th>衰减状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {filteredFactors.map((fac) => (
                  <tr key={fac.factor_id}>
                    <td>{fac.code}</td>
                    <td>{fac.name}</td>
                    <td>{fac.library_scope === 'shared' ? '共享库' : '草稿'}</td>
                    <td>
                      <Badge tone={LIFECYCLE_STAGE_TONES[fac.lifecycle_stage] || 'neutral'}>
                        {fac.lifecycle_stage}
                      </Badge>
                    </td>
                    <td>T-{fac.available_lag}</td>
                    <td className="is-num">
                      {formatDecimal(fac.latest_eval?.summary?.mean_rank_ic, 4)}
                    </td>
                    <td>{fac.decay_status}</td>
                    <td>
                      <Button
                        variant="ghost"
                        size="sm"
                        pending={evaluatingFactorId === fac.factor_id}
                        onClick={() => void handleEvaluateFactor(fac)}
                      >
                        评测
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {factorEval ? (
            <div className="rsi-studio-section">
              {factorEval.mode === 'reference_demo' ? (
                <StatusBanner tone="info" title="参考演示面板 (mode=reference_demo)">
                  当前展示基于确定性 18 期 × 10 行业演示面板计算的真实截面统计；生产验证请通过 API 传入真实横截面 records。
                </StatusBanner>
              ) : null}
              <div className="rsi-studio-kpi-strip">
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">均值 RankIC</span>
                  <span className="rsi-studio-kpi-value">
                    {formatDecimal(factorEval.summary.mean_rank_ic, 4)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    IC_IR {formatDecimal(factorEval.summary.rank_ic_ir, 2)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">均值 Pearson IC</span>
                  <span className="rsi-studio-kpi-value">
                    {formatDecimal(factorEval.summary.mean_pearson_ic, 4)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    胜率 {formatPct(factorEval.summary.ic_positive_ratio, false)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">扣费多空月均差</span>
                  <span className="rsi-studio-kpi-value">
                    {formatPct(factorEval.summary.net_spread_mean)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    费前 {formatPct(factorEval.summary.gross_spread_mean)} · 换手{' '}
                    {formatPct(factorEval.summary.avg_turnover, false)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">分位单调性</span>
                  <span className="rsi-studio-kpi-value">
                    {formatDecimal(factorEval.summary.quantile_monotonicity, 3)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    衰减诊断：{factorEval.decay_diagnostics.status}
                  </span>
                </div>
              </div>

              <div className="rsi-quantile-bars">
                {factorEval.quantiles.map((q) => {
                  const pctScale = Math.min(100, Math.abs(q.mean_return) * 2000);
                  return (
                    <div key={q.quantile} className="rsi-quantile-cell">
                      <span className="rsi-studio-kpi-label">
                        {q.quantile} · {formatPct(q.mean_return)}
                      </span>
                      <div className="rsi-quantile-track">
                        <div
                          className={`rsi-quantile-fill${q.mean_return < 0 ? ' is-down' : ''}`}
                          style={{ inlineSize: `${Math.max(6, pctScale)}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Mode 3: ML 滚动验证 */}
      {topMode === 'ml_walkforward' ? (
        <div className="rsi-studio-section">
          <form
            className="rsi-studio-inline-strip"
            onSubmit={(e) => void handleRunMlWalkforward(e)}
          >
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">训练窗口 (期)</span>
              <input
                className="rsi-studio-input is-num"
                type="number"
                min={2}
                value={mlTrainPeriods}
                onChange={(e) => setMlTrainPeriods(e.target.value)}
              />
            </label>
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">滚动步长 (期)</span>
              <input
                className="rsi-studio-input is-num"
                type="number"
                min={1}
                value={mlTestPeriods}
                onChange={(e) => setMlTestPeriods(e.target.value)}
              />
            </label>
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">隔离 Holdout (期)</span>
              <input
                className="rsi-studio-input is-num"
                type="number"
                min={1}
                value={mlHoldoutPeriods}
                onChange={(e) => setMlHoldoutPeriods(e.target.value)}
              />
            </label>
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">L2 正则 alpha</span>
              <input
                className="rsi-studio-input is-num"
                type="number"
                step="0.5"
                min="0.1"
                value={mlAlpha}
                onChange={(e) => setMlAlpha(e.target.value)}
              />
            </label>
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">模型类型</span>
              <select
                className="rsi-studio-select"
                value={mlModelType}
                onChange={(e) =>
                  setMlModelType(e.target.value as 'ridge_logistic' | 'ridge_linear')
                }
              >
                <option value="ridge_logistic">L2 正则逻辑回归 (Ridge Logistic)</option>
                <option value="ridge_linear">L2 正则岭回归 (Ridge Linear)</option>
              </select>
            </label>
            <Button type="submit" variant="primary" size="sm" pending={runningMl}>
              运行滚动验证
            </Button>
          </form>

          {mlResult ? (
            <div className="rsi-studio-section">
              <StatusBanner tone="info" title="严格时间隔离与 Holdout 保护 (Q116)">
                {mlResult.holdout_isolation.notice}（零跨期泄漏：cross_overlap=
                {mlResult.leakage_checks.cross_boundary_overlap}，holdout_overlap=
                {mlResult.leakage_checks.holdout_overlap}；模式 {mlResult.mode}）
              </StatusBanner>

              <div className="rsi-studio-kpi-strip">
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">OOS 命中率 (ML vs 基准)</span>
                  <span className="rsi-studio-kpi-value">
                    {formatPct(mlResult.walkforward_oos.ml_model.hit_rate, false)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    基准 {formatPct(mlResult.walkforward_oos.baseline.hit_rate, false)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">OOS RankIC (ML vs 基准)</span>
                  <span className="rsi-studio-kpi-value">
                    {formatDecimal(mlResult.walkforward_oos.ml_model.rank_ic, 4)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    基准 {formatDecimal(mlResult.walkforward_oos.baseline.rank_ic, 4)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">OOS Brier 校准分 (越低越好)</span>
                  <span className="rsi-studio-kpi-value">
                    {formatDecimal(mlResult.walkforward_oos.ml_model.brier_score, 4)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    基准 {formatDecimal(mlResult.walkforward_oos.baseline.brier_score, 4)} · ECE{' '}
                    {formatDecimal(mlResult.walkforward_oos.ml_model.ece, 4)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">隔离 Holdout 命中率 / Brier</span>
                  <span className="rsi-studio-kpi-value">
                    {formatPct(mlResult.holdout_summary.ml_model.hit_rate, false)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    Brier {formatDecimal(mlResult.holdout_summary.ml_model.brier_score, 4)} ·{' '}
                    {mlResult.verdict_label}
                  </span>
                </div>
              </div>

              <div className="rsi-studio-section-head">
                <h3 className="rsi-studio-section-title">概率校准分箱表 (ML Walk-Forward OOS)</h3>
              </div>
              <div className="rsi-studio-table-wrap">
                <table className="rsi-studio-table">
                  <thead>
                    <tr>
                      <th>预测概率区间</th>
                      <th className="is-num">样本数</th>
                      <th className="is-num">平均预测概率</th>
                      <th className="is-num">实际正收益占比</th>
                      <th className="is-num">校准偏差</th>
                    </tr>
                  </thead>
                  <tbody>
                    {mlResult.walkforward_oos.ml_model.calibration_bins.map((bin) => (
                      <tr key={bin.bin_label}>
                        <td>{bin.bin_label}</td>
                        <td className="is-num">{bin.count}</td>
                        <td className="is-num">{formatPct(bin.avg_pred_prob, false)}</td>
                        <td className="is-num">{formatPct(bin.observed_hit_rate, false)}</td>
                        <td className="is-num">{formatDecimal(bin.calibration_gap, 4)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <StateView variant="empty" title="点击「运行滚动验证」启动样本外对比">
              将按期严格分组执行滚动验证，隔离末尾 Holdout 区间，并诚实对比简单等权基准与正则化 ML 模型。
            </StateView>
          )}
        </div>
      ) : null}

      {/* Mode 4: 行业轮动复现 (Q19/Q584) */}
      {topMode === 'sector_rotation' ? (
        <div className="rsi-studio-section">
          <Suspense fallback={null}>
            <LazyLiveDataBridgeBar
              mode="sector"
              onLoadSectorPanel={handleLoadLiveSectorPanel}
              fetchJson={fetchJson}
            />
          </Suspense>
          <form
            className="rsi-studio-inline-strip"
            onSubmit={(e) => void handleRunSectorRotation(e)}
          >
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">Top-K 行业数</span>
              <input
                className="rsi-studio-input is-num"
                type="number"
                min={1}
                max={8}
                value={srTopK}
                onChange={(e) => setSrTopK(e.target.value)}
              />
            </label>
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">双边费率 (bps)</span>
              <input
                className="rsi-studio-input is-num"
                type="number"
                min={0}
                max={100}
                value={srFeeBps}
                onChange={(e) => setSrFeeBps(e.target.value)}
              />
            </label>
            <label className="rsi-studio-field">
              <span className="rsi-studio-field-label">配置权重模式</span>
              <select
                className="rsi-studio-select"
                value={srWeightMode}
                onChange={(e) => setSrWeightMode(e.target.value as 'equal' | 'score_weighted')}
              >
                <option value="equal">Top-K 等权</option>
                <option value="score_weighted">四维得分加权</option>
              </select>
            </label>
            {(
              [
                ['prosperity', '景气度'],
                ['earnings_revision', '盈利上修'],
                ['valuation_pct', '估值分位'],
                ['momentum', '动量'],
              ] as const
            ).map(([k, label]) => (
              <label key={k} className="rsi-studio-field">
                <span className="rsi-studio-field-label">{label}权重</span>
                <input
                  className="rsi-studio-input is-num"
                  type="number"
                  step="0.05"
                  min="0"
                  max="1"
                  value={srWeights[k]}
                  onChange={(e) =>
                    setSrWeights((prev) => ({
                      ...prev,
                      [k]: Number.parseFloat(e.target.value) || 0,
                    }))
                  }
                />
              </label>
            ))}
            <Button type="submit" variant="primary" size="sm" pending={runningSr}>
              运行行业轮动回测
            </Button>
          </form>

          {srResult ? (
            <div className="rsi-studio-section">
              {srResult.mode === 'reference_demo' ? (
                <StatusBanner tone="info" title="参考多行业演示样本 (mode=reference_demo)">
                  严格按 T-1 零前视信号决策下月 Top-{srResult.top_k} 行业，并按真实换手扣除{' '}
                  {srResult.fee_bps} bps 成本。
                </StatusBanner>
              ) : null}

              <div className="rsi-studio-kpi-strip">
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">Top-{srResult.top_k} 累计净值收益</span>
                  <span
                    className={`rsi-studio-kpi-value${
                      (srResult.strategy_metrics.cumulative_return || 0) >= 0 ? ' is-up' : ' is-down'
                    }`}
                  >
                    {formatPct(srResult.strategy_metrics.cumulative_return)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    等权基准 {formatPct(srResult.benchmark_metrics.cumulative_return)}
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    data-s2a-trigger="strategy-sector-kpi"
                    onClick={(e) => {
                      const rect = e.currentTarget.getBoundingClientRect();
                      setS2aAnchor({ top: rect.bottom + 6, left: rect.left });
                      setS2aTarget({
                        sourceModule: 'strategy_studio',
                        selectionKind: 'metric_cell',
                        label: `行业轮动 Top-${srResult.top_k} 策略回测表现`,
                        metrics: {
                          累计净值收益: formatPct(srResult.strategy_metrics.cumulative_return),
                          年化收益率: formatPct(srResult.strategy_metrics.annualized_return),
                          最大回撤: formatPct(srResult.strategy_metrics.max_drawdown),
                          夏普比率: formatDecimal(srResult.strategy_metrics.sharpe_ratio, 2),
                        },
                      });
                    }}
                  >
                    <ShellIcon name="spark" />
                    <span>划选即问</span>
                  </Button>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">年化收益率</span>
                  <span className="rsi-studio-kpi-value">
                    {formatPct(srResult.strategy_metrics.annualized_return)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    年化超额 {formatPct(srResult.excess_metrics.annualized_excess)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">最大回撤</span>
                  <span className="rsi-studio-kpi-value is-down">
                    {formatPct(srResult.strategy_metrics.max_drawdown)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    基准回撤 {formatPct(srResult.benchmark_metrics.max_drawdown)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">夏普比率 / 胜率</span>
                  <span className="rsi-studio-kpi-value">
                    {formatDecimal(srResult.strategy_metrics.sharpe_ratio, 2)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    跑赢基准月占比 {formatPct(srResult.excess_metrics.win_rate_vs_benchmark, false)}
                  </span>
                </div>
                <div className="rsi-studio-kpi">
                  <span className="rsi-studio-kpi-label">月均单边换手</span>
                  <span className="rsi-studio-kpi-value">
                    {formatPct(srResult.strategy_metrics.avg_turnover, false)}
                  </span>
                  <span className="rsi-studio-kpi-sub">
                    累计费损 {formatPct(-srResult.strategy_metrics.total_fee_drag)}
                  </span>
                </div>
              </div>

              {/* Pure SVG NAV Comparison Line Chart */}
              <div className="rsi-nav-chart-wrap" data-testid="rsi-sector-nav-svg">
                <div className="rsi-nav-chart-legend">
                  <span className="rsi-nav-legend-item">
                    <span className="rsi-nav-legend-swatch" />
                    Top-{srResult.top_k} 行业轮动净值
                  </span>
                  <span className="rsi-nav-legend-item">
                    <span className="rsi-nav-legend-swatch is-bench" />
                    全行业等权基准净值
                  </span>
                </div>
                <svg className="rsi-nav-svg" viewBox="0 0 680 200" role="img" aria-label="行业轮动净值对比图">
                  {navGeom.yTicks.map((tick) => (
                    <g key={tick.label}>
                      <line
                        x1={44}
                        y1={tick.y}
                        x2={636}
                        y2={tick.y}
                        className="rsi-nav-grid-line"
                      />
                      <text x={38} y={tick.y + 3} textAnchor="end" className="rsi-nav-axis-text">
                        {tick.label}
                      </text>
                    </g>
                  ))}
                  <polyline points={navGeom.benchmarkPoints} className="rsi-nav-line-benchmark" />
                  <polyline points={navGeom.strategyPoints} className="rsi-nav-line-strategy" />
                  {navGeom.xTicks.map((tick) => (
                    <text
                      key={tick.label}
                      x={tick.x}
                      y={196}
                      textAnchor="middle"
                      className="rsi-nav-axis-text"
                    >
                      {tick.label}
                    </text>
                  ))}
                </svg>
              </div>

              {/* Monthly Holdings Log */}
              <div className="rsi-studio-section-head">
                <h3 className="rsi-studio-section-title">月度调仓持仓日志 (严格 T-1 信号)</h3>
              </div>
              <div className="rsi-studio-table-wrap">
                <table className="rsi-studio-table">
                  <thead>
                    <tr>
                      <th>交易期</th>
                      <th>信号期 (T-1)</th>
                      <th>入选行业</th>
                      <th className="is-num">单边换手</th>
                      <th className="is-num">组合收益</th>
                      <th className="is-num">基准收益</th>
                    </tr>
                  </thead>
                  <tbody>
                    {srResult.holdings_log.slice(-12).map((row) => (
                      <tr key={row.trade_period}>
                        <td>{row.trade_period}</td>
                        <td>{row.signal_period}</td>
                        <td>
                          {row.selected_sectors
                            .map((s) => `${s.sector_name}(${(s.weight * 100).toFixed(0)}%)`)
                            .join(' · ')}
                        </td>
                        <td className="is-num">{formatPct(row.turnover, false)}</td>
                        <td
                          className={`is-num ${
                            row.portfolio_return >= 0
                              ? 'rsi-studio-tone-up'
                              : 'rsi-studio-tone-down'
                          }`}
                        >
                          {formatPct(row.portfolio_return)}
                        </td>
                        <td className="is-num">{formatPct(row.benchmark_return)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Reuse Provenance List (Q19/Q584) */}
              <div className="rsi-studio-section-head">
                <h3 className="rsi-studio-section-title">
                  二期多资产组件复用溯源 (复用率 {srResult.reuse_provenance.reuse_ratio_pct ?? 62.5}%)
                </h3>
                <p className="rsi-studio-section-note">
                  溯源基线：{srResult.reuse_provenance.source_strategy_title || 'dividend_five_dim_v1'}
                </p>
              </div>
              <div className="rsi-studio-table-wrap">
                <table className="rsi-studio-table">
                  <thead>
                    <tr>
                      <th>模块组件</th>
                      <th>复用状态</th>
                      <th>工程说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(srResult.reuse_provenance.reused_components || []).map((item) => (
                      <tr key={item.component}>
                        <td>{item.component}</td>
                        <td>
                          <Badge tone="success">{item.status}</Badge>
                        </td>
                        <td>{item.detail}</td>
                      </tr>
                    ))}
                    {(srResult.reuse_provenance.domain_adaptations || []).map((item) => (
                      <tr key={item.component}>
                        <td>{item.component}</td>
                        <td>
                          <Badge tone="info">{item.status}</Badge>
                        </td>
                        <td>{item.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <StateView variant="empty" title="点击「运行行业轮动回测」验证二期多资产复用">
              将使用严格 T-1 四维因子（景气度/盈利上修/估值分位/动量）选出 Top-K 行业，并展示净值曲线、换手成本与复用溯源。
            </StateView>
          )}
        </div>
      ) : null}
      {s2aTarget ? (
        <Suspense fallback={null}>
          <LazySelectToAskPopover
            open={Boolean(s2aTarget)}
            target={s2aTarget}
            anchor={s2aAnchor}
            onClose={() => setS2aTarget(null)}
          />
        </Suspense>
      ) : null}
    </section>
  );
}

const LazyLiveDataBridgeBar = lazy(() => import('../vibe/LiveDataBridgeBar'));
const LazySelectToAskPopover = lazy(() => import('../vibe/SelectToAskPopover'));

export default StrategyStudioWorkspace;
