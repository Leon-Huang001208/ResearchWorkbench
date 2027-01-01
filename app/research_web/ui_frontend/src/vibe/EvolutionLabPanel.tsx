import { useCallback, useEffect, useMemo, useState } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import '../styles/vibe-evolution-lab.css';

export const API_BASE = '/api/research/evolution-lab';
export const SELECT_TO_ASK_EVENT = 'rwb:select-to-ask';
export const SELECT_TO_ASK_FINGPT_HASH = '#/fingpt?view=ask';

export type EvolutionSubTab = 'compare' | 'four_panel' | 'redteam';
export type SplitKey = 'train' | 'val' | 'vault';
export type SplitFilter = 'all' | SplitKey;

export interface SplitMetrics {
  ann_return?: number | null;
  ann_return_pct?: number | null;
  cum_return?: number | null;
  cum_return_pct?: number | null;
  sharpe?: number | null;
  max_drawdown?: number | null;
  max_drawdown_pct?: number | null;
  win_rate?: number | null;
  win_rate_pct?: number | null;
  exposure_pct?: number | null;
  decision_count?: number | null;
}

export interface EvolutionVersionRow {
  id?: string;
  version_id?: string;
  label?: string;
  name?: string;
  role?: string;
  description?: string;
  verdict?: string;
  verdict_reason?: string;
  train?: SplitMetrics;
  val?: SplitMetrics;
  vault?: SplitMetrics;
  metrics?: Partial<Record<SplitKey, SplitMetrics>>;
}

export interface TierBarPoint {
  tier: string;
  count: number;
  avg_ret_pct: number;
  win_rate_pct: number;
}

export interface ReturnHistBin {
  label: string;
  count: number;
  is_adverse_tail?: boolean;
}

export interface ReturnHistData {
  bins: ReturnHistBin[];
  median_pct: number | null;
  win_rate_pct: number | null;
  adverse_tail_pct: number | null;
  adverse_note?: string;
}

export interface YearlyStabilityPoint {
  year: number | string;
  split: string;
  bh_ret_pct: number;
  v1_ret_pct: number;
  best_ret_pct: number;
  best_id?: string;
  signal_count?: number;
}

export interface CaseSparklinePoint {
  date: string;
  close: number;
  signal?: number | null;
}

export interface CaseCardItem {
  id: string;
  title: string;
  start_date: string;
  end_date: string;
  outcome: string;
  score: number | null;
  fwd_ret_pct: number | null;
  summary: string;
  sparkline: CaseSparklinePoint[];
}

export interface FourPanelData {
  tier_bars: TierBarPoint[];
  return_hist: ReturnHistData;
  yearly_stability: YearlyStabilityPoint[];
  case_cards: CaseCardItem[];
}

export interface KlineSeriesPoint {
  date: string;
  close: number;
  open?: number;
  high?: number;
  low?: number;
  score: number | null;
  v1_pos: number;
  best_pos: number;
  split: string;
}

export interface EquityCurvePoint {
  date: string;
  split: string;
  bh_nav: number;
  v1_nav: number;
  v2_nav?: number | null;
  v3_nav?: number | null;
  best_nav?: number | null;
  bh_dd?: number | null;
  best_dd?: number | null;
  v1_dd?: number | null;
}

export interface PitFactorItem {
  name: string;
  value: number | string;
  contrib?: number | string | null;
}

export interface TimingWaveItem {
  wave_id: string;
  start_date: string;
  end_date: string;
  phase: string;
  score: number | null;
  v1_action: string;
  best_action: string;
  pit_factors: PitFactorItem[];
  redteam_note: string;
  drawdown_pct?: number | null;
  return_pct?: number | null;
}

export interface RedTeamCritiqueItem {
  id?: string;
  version?: string;
  title?: string;
  date_range?: string;
  start_date?: string;
  end_date?: string;
  impact_pct?: number | null;
  drawdown_pct?: number | null;
  v1_action?: string;
  addressed_by?: string | string[];
  diagnosis?: string;
  pit_evidence?: string | PitFactorItem[];
  evolution_hypothesis?: string;
  hypothesis?: string;
  summary?: string;
  pit_factors?: PitFactorItem[];
}

export interface HonestMeta {
  data_source: string;
  share_coverage?: string;
  date_range: string;
  rows_used: number;
  cost_bps: number;
  pit_lag_days: number;
  vault_locked: boolean;
  elapsed_ms?: number;
  token_cost_cny?: number;
}

export interface SplitRangeInfo {
  start?: string;
  end?: string;
  label?: string;
}

export interface EvolutionPilotPayload {
  pilot_id: string;
  title: string;
  subtitle?: string;
  asset_label?: string;
  hypothesis_summary?: string;
  era_note?: string;
  best_id?: string;
  best_version_id?: string;
  overall_verdict?: string;
  verdict_headline?: string;
  params?: {
    entry_score?: number;
    exit_score?: number;
    horizon_days?: number;
  };
  splits?: Record<string, string | SplitRangeInfo>;
  versions: EvolutionVersionRow[];
  redteam_critiques?: RedTeamCritiqueItem[];
  four_panel?: FourPanelData;
  kline_series?: KlineSeriesPoint[];
  equity_curves?: EquityCurvePoint[];
  timing_waves?: TimingWaveItem[];
  honest_meta?: HonestMeta;
}

export interface EvolutionSelectToAskDetail {
  payload: {
    sourceModule: 'rsi_backtest';
    selectionKind: 'chart_range';
    label: string;
    symbol?: string;
    dateRange?: { start: string; end: string };
    metrics?: Record<string, string | number | null>;
    asOf?: string;
    presetIntent: 'explain_drawdown';
    customQuestion: string;
  };
  prompt: string;
  emittedAt: number;
}

export const SUB_TABS: ReadonlyArray<{ id: EvolutionSubTab; label: string }> = [
  { id: 'compare', label: '进化对比与曲线' },
  { id: 'four_panel', label: '四联实证图' },
  { id: 'redteam', label: '红队复盘与拐点穿透' },
];

export const HORIZON_OPTIONS: readonly number[] = [5, 20, 60];

export const SPLIT_LABELS: Record<SplitKey, string> = {
  train: '训练期',
  val: '验证期',
  vault: '锁死金库年',
};

export const SPLIT_SHORT_LABELS: Record<string, string> = {
  train: '训练期',
  val: '验证期',
  vault: '金库盲考',
};

export function formatPct(value: number | null | undefined, signed = true): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  const prefix = signed && pct > 0 ? '+' : '';
  return `${prefix}${pct.toFixed(2)}%`;
}

export function formatPctPoint(value: number | null | undefined, signed = true): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const prefix = signed && value > 0 ? '+' : '';
  return `${prefix}${value.toFixed(2)}%`;
}

export function formatNum(value: number | null | undefined, digits = 2, signed = false): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const prefix = signed && value > 0 ? '+' : '';
  return `${prefix}${value.toFixed(digits)}`;
}

export function toneClassForValue(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || Math.abs(value) < 1e-12) {
    return 'vibe-evo-tone-muted';
  }
  return value > 0 ? 'vibe-evo-tone-up' : 'vibe-evo-tone-down';
}

export function verdictDisplay(verdict?: string | null): { label: string; tone: Tone } {
  const key = String(verdict ?? '').trim().toLowerCase();
  if (key === 'promoted_candidate' || key === 'promoted' || key === 'pass') {
    return { label: '晋级候选', tone: 'success' };
  }
  if (key === 'rejected_overfit' || key === 'overfit' || key === 'rejected' || key === 'fail') {
    return { label: '过拟合淘汰', tone: 'danger' };
  }
  if (key === 'observe' || key === 'watch' || key === 'hold') {
    return { label: '待观察', tone: 'warning' };
  }
  if (key === 'champion' || key === 'baseline' || key === 'v1') {
    return { label: 'V1 基准', tone: 'neutral' };
  }
  if (key === 'benchmark' || key === 'bh') {
    return { label: '买入持有对照', tone: 'neutral' };
  }
  return { label: verdict ? String(verdict) : '未判定', tone: 'neutral' };
}

export function outcomeDisplay(outcome?: string | null): { label: string; tone: Tone } {
  const key = String(outcome ?? '').trim().toLowerCase();
  if (key === 'win') return { label: '胜', tone: 'success' };
  if (key === 'avoided') return { label: '规避', tone: 'warning' };
  if (key === 'loss') return { label: '亏', tone: 'danger' };
  return { label: outcome || '--', tone: 'neutral' };
}

export function readSplitMetricPctPoint(
  metrics: SplitMetrics | undefined,
  decimalKey: 'ann_return' | 'cum_return' | 'max_drawdown' | 'win_rate',
  pctKey: 'ann_return_pct' | 'cum_return_pct' | 'max_drawdown_pct' | 'win_rate_pct',
): number | null {
  if (!metrics) return null;
  const pctVal = metrics[pctKey];
  if (typeof pctVal === 'number' && Number.isFinite(pctVal)) return pctVal;
  const decVal = metrics[decimalKey];
  if (typeof decVal === 'number' && Number.isFinite(decVal)) return decVal * 100;
  return null;
}

export function resolveVersionId(row: EvolutionVersionRow): string {
  return String(row.id ?? row.version_id ?? '').trim().toLowerCase();
}

export function resolveVersionLabel(row: EvolutionVersionRow): string {
  if (row.label) return row.label;
  if (row.name) return row.name;
  const id = resolveVersionId(row);
  if (id === 'bh' || id === 'buy_hold') return '买入持有 BH';
  if (id === 'v1') return 'V1 基准';
  if (id === 'v2') return 'V2 挑战者';
  if (id === 'v3') return 'V3 挑战者';
  return id.toUpperCase() || '--';
}

export function resolveVersionSplit(
  row: EvolutionVersionRow | undefined,
  split: SplitKey,
): SplitMetrics | undefined {
  if (!row) return undefined;
  return row[split] ?? row.metrics?.[split];
}

export function normalizePilotsResponse(raw: unknown): EvolutionPilotPayload[] {
  if (Array.isArray(raw)) {
    return raw.filter((item): item is EvolutionPilotPayload => Boolean(item && typeof item === 'object'));
  }
  if (raw && typeof raw === 'object') {
    const obj = raw as Record<string, unknown>;
    const listCandidate = obj.pilots ?? obj.items ?? obj.results ?? obj.data;
    if (Array.isArray(listCandidate)) {
      return listCandidate.filter(
        (item): item is EvolutionPilotPayload => Boolean(item && typeof item === 'object'),
      );
    }
    const keyed = [obj.pilot_a, obj.pilot_b].filter(
      (item): item is EvolutionPilotPayload => Boolean(item && typeof item === 'object'),
    );
    if (keyed.length > 0) return keyed;
    if (typeof obj.pilot_id === 'string') {
      return [obj as unknown as EvolutionPilotPayload];
    }
  }
  return [];
}

export function normalizePilotRunResponse(raw: unknown): EvolutionPilotPayload | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.pilot_id === 'string') return obj as unknown as EvolutionPilotPayload;
  const nested = obj.pilot ?? obj.result ?? obj.data;
  if (nested && typeof nested === 'object' && typeof (nested as Record<string, unknown>).pilot_id === 'string') {
    return nested as EvolutionPilotPayload;
  }
  return null;
}

export interface HeroKpiSummary {
  bestId: string;
  bestLabel: string;
  vaultBestAnnPct: number | null;
  vaultExcessAnnPct: number | null;
  vaultBhAnnPct: number | null;
  vaultDdImprovePct: number | null;
  vaultBestDdPct: number | null;
  vaultBhDdPct: number | null;
  verdict: string;
  verdictReason: string;
}

export function resolveHeroKpis(pilot: EvolutionPilotPayload | null): HeroKpiSummary {
  if (!pilot || !Array.isArray(pilot.versions) || pilot.versions.length === 0) {
    return {
      bestId: 'v1',
      bestLabel: '--',
      vaultBestAnnPct: null,
      vaultExcessAnnPct: null,
      vaultBhAnnPct: null,
      vaultDdImprovePct: null,
      vaultBestDdPct: null,
      vaultBhDdPct: null,
      verdict: 'observe',
      verdictReason: '尚无金库实证数据',
    };
  }

  const versions = pilot.versions;
  const bhRow = versions.find((v) => {
    const id = resolveVersionId(v);
    return id === 'bh' || id === 'buy_hold' || v.role === 'benchmark';
  });
  const candidates = versions.filter((v) => v !== bhRow);

  let bestRow: EvolutionVersionRow | undefined;
  const preferredBestId = pilot.best_id ?? pilot.best_version_id;
  if (preferredBestId) {
    const target = preferredBestId.trim().toLowerCase();
    bestRow = candidates.find((v) => resolveVersionId(v) === target);
  }
  if (!bestRow) {
    bestRow = candidates.find(
      (v) => String(v.verdict ?? '').trim().toLowerCase() === 'promoted_candidate',
    );
  }
  if (!bestRow && candidates.length > 0) {
    bestRow = [...candidates].sort((a, b) => {
      const aAnn = readSplitMetricPctPoint(resolveVersionSplit(a, 'vault'), 'ann_return', 'ann_return_pct') ?? -999;
      const bAnn = readSplitMetricPctPoint(resolveVersionSplit(b, 'vault'), 'ann_return', 'ann_return_pct') ?? -999;
      return bAnn - aAnn;
    })[0];
  }

  const bestVault = resolveVersionSplit(bestRow, 'vault');
  const bhVault = resolveVersionSplit(bhRow, 'vault');
  const vaultBestAnnPct = readSplitMetricPctPoint(bestVault, 'ann_return', 'ann_return_pct');
  const vaultBhAnnPct = readSplitMetricPctPoint(bhVault, 'ann_return', 'ann_return_pct');
  const vaultBestDdPct = readSplitMetricPctPoint(bestVault, 'max_drawdown', 'max_drawdown_pct');
  const vaultBhDdPct = readSplitMetricPctPoint(bhVault, 'max_drawdown', 'max_drawdown_pct');

  const vaultExcessAnnPct =
    vaultBestAnnPct !== null && vaultBhAnnPct !== null ? vaultBestAnnPct - vaultBhAnnPct : null;
  // Max drawdown is typically negative (e.g. -18% vs -10%); improvement = abs(BH) - abs(Best)
  const vaultDdImprovePct =
    vaultBestDdPct !== null && vaultBhDdPct !== null
      ? Math.abs(vaultBhDdPct) - Math.abs(vaultBestDdPct)
      : null;

  const challengerVerdicts = candidates.filter((v) => {
    const id = resolveVersionId(v);
    return id !== 'v1' && v.role !== 'champion' && v.role !== 'baseline';
  });
  const promoted = challengerVerdicts.find(
    (v) => String(v.verdict ?? '').trim().toLowerCase() === 'promoted_candidate',
  );
  const verdictRow = promoted ?? bestRow;
  const topVerdict = typeof pilot.overall_verdict === 'string' ? pilot.overall_verdict.trim() : '';
  const verdict =
    topVerdict || String(verdictRow?.verdict ?? (promoted ? 'promoted_candidate' : 'observe'));
  const topHeadline = typeof pilot.verdict_headline === 'string' ? pilot.verdict_headline.trim() : '';
  const verdictReason =
    topHeadline ||
    verdictRow?.verdict_reason ||
    (promoted
      ? `${resolveVersionLabel(promoted)} 在锁死金库年通过样本外检验`
      : '以锁死金库年样本外净值与回撤如实判定，绝不粉饰');

  return {
    bestId: bestRow ? resolveVersionId(bestRow) : 'v1',
    bestLabel: bestRow ? resolveVersionLabel(bestRow) : '--',
    vaultBestAnnPct,
    vaultExcessAnnPct,
    vaultBhAnnPct,
    vaultDdImprovePct,
    vaultBestDdPct,
    vaultBhDdPct,
    verdict,
    verdictReason,
  };
}

export interface NormalizedCritiqueDisplay {
  dateLabel: string;
  impactPct: number | null;
  v1Action: string | null;
  addressedBy: string | null;
  pitEvidenceText: string | null;
  pitEvidenceFactors: PitFactorItem[];
  hypothesisText: string | null;
}

export function normalizeRedTeamCritique(item: RedTeamCritiqueItem): NormalizedCritiqueDisplay {
  const dateLabel =
    item.date_range ||
    (item.start_date && item.end_date ? `${item.start_date} ~ ${item.end_date}` : '');
  const rawImpact = item.impact_pct ?? item.drawdown_pct;
  const impactPct = typeof rawImpact === 'number' && Number.isFinite(rawImpact) ? rawImpact : null;
  const v1Action =
    typeof item.v1_action === 'string' && item.v1_action.trim() ? item.v1_action.trim() : null;
  const addressedBy = Array.isArray(item.addressed_by)
    ? item.addressed_by.filter(Boolean).join(' / ') || null
    : typeof item.addressed_by === 'string' && item.addressed_by.trim()
      ? item.addressed_by.trim()
      : null;

  let pitEvidenceText: string | null = null;
  let pitEvidenceFactors: PitFactorItem[] = [];
  if (Array.isArray(item.pit_evidence)) {
    pitEvidenceFactors = item.pit_evidence.filter(
      (entry): entry is PitFactorItem => Boolean(entry && typeof entry === 'object' && 'name' in entry),
    );
  } else if (typeof item.pit_evidence === 'string' && item.pit_evidence.trim()) {
    pitEvidenceText = item.pit_evidence.trim();
  }
  if (pitEvidenceFactors.length === 0 && Array.isArray(item.pit_factors)) {
    pitEvidenceFactors = item.pit_factors.filter(
      (entry): entry is PitFactorItem => Boolean(entry && typeof entry === 'object' && 'name' in entry),
    );
  }

  const rawHyp = item.evolution_hypothesis ?? item.hypothesis;
  const hypothesisText = typeof rawHyp === 'string' && rawHyp.trim() ? rawHyp.trim() : null;

  return {
    dateLabel,
    impactPct,
    v1Action,
    addressedBy,
    pitEvidenceText,
    pitEvidenceFactors,
    hypothesisText,
  };
}

export interface SplitDivider {
  x: number;
  split: string;
  label: string;
}

export interface SplitSpanLabel {
  x: number;
  split: string;
  label: string;
}

export interface EquitySvgGeometry {
  width: number;
  height: number;
  navTop: number;
  navHeight: number;
  ddTop: number;
  ddHeight: number;
  padLeft: number;
  padRight: number;
  bhPoints: string;
  v1Points: string;
  bestPoints: string;
  bhDdPoints: string;
  bestDdPoints: string;
  bestDdAreaPath: string;
  baseNavY: number;
  ddZeroY: number;
  navTicks: Array<{ y: number; label: string }>;
  ddTicks: Array<{ y: number; label: string }>;
  xLabels: Array<{ x: number; label: string }>;
  splitDividers: SplitDivider[];
  splitSpans: SplitSpanLabel[];
}

function resolveBestNavValue(point: EquityCurvePoint, bestVersionId: string): number {
  if (typeof point.best_nav === 'number' && Number.isFinite(point.best_nav)) return point.best_nav;
  if (bestVersionId === 'v3' && typeof point.v3_nav === 'number' && Number.isFinite(point.v3_nav)) {
    return point.v3_nav;
  }
  if (bestVersionId === 'v2' && typeof point.v2_nav === 'number' && Number.isFinite(point.v2_nav)) {
    return point.v2_nav;
  }
  if (typeof point.v3_nav === 'number' && Number.isFinite(point.v3_nav)) return point.v3_nav;
  if (typeof point.v2_nav === 'number' && Number.isFinite(point.v2_nav)) return point.v2_nav;
  return point.v1_nav;
}

function computeSplitBoundaries(
  items: Array<{ split?: string }>,
  mapX: (idx: number) => number,
): { dividers: SplitDivider[]; spans: SplitSpanLabel[] } {
  const dividers: SplitDivider[] = [];
  const spans: SplitSpanLabel[] = [];
  if (items.length === 0) return { dividers, spans };

  let runStart = 0;
  let current = String(items[0].split ?? 'train');
  for (let i = 1; i <= items.length; i += 1) {
    const next = i < items.length ? String(items[i].split ?? current) : null;
    if (next !== current) {
      const midX = (mapX(runStart) + mapX(i - 1)) / 2;
      spans.push({
        x: midX,
        split: current,
        label: SPLIT_SHORT_LABELS[current] ?? current,
      });
      if (next !== null && i < items.length) {
        dividers.push({
          x: mapX(i),
          split: next,
          label: SPLIT_SHORT_LABELS[next] ?? next,
        });
        runStart = i;
        current = next;
      }
    }
  }
  return { dividers, spans };
}

export function buildEquitySvgGeometry(
  curves: EquityCurvePoint[],
  bestVersionId = 'v2',
): EquitySvgGeometry {
  const width = 760;
  const navTop = 22;
  const navHeight = 166;
  const gap = 24;
  const ddTop = navTop + navHeight + gap;
  const ddHeight = 76;
  const padBottom = 26;
  const height = ddTop + ddHeight + padBottom;
  const padLeft = 52;
  const padRight = 16;
  const plotW = width - padLeft - padRight;

  if (!Array.isArray(curves) || curves.length === 0) {
    return {
      width,
      height,
      navTop,
      navHeight,
      ddTop,
      ddHeight,
      padLeft,
      padRight,
      bhPoints: '',
      v1Points: '',
      bestPoints: '',
      bhDdPoints: '',
      bestDdPoints: '',
      bestDdAreaPath: '',
      baseNavY: navTop + navHeight / 2,
      ddZeroY: ddTop,
      navTicks: [],
      ddTicks: [],
      xLabels: [],
      splitDividers: [],
      splitSpans: [],
    };
  }

  const mapX = (idx: number): number => {
    if (curves.length <= 1) return padLeft;
    return padLeft + (idx / (curves.length - 1)) * plotW;
  };

  const navVals: number[] = [1.0];
  const ddVals: number[] = [0];
  const bestNavs: number[] = [];
  const bhDds: number[] = [];
  const bestDds: number[] = [];

  let bhPeak = -Infinity;
  let bestPeak = -Infinity;

  for (const pt of curves) {
    const bh = Number.isFinite(pt.bh_nav) ? pt.bh_nav : 1.0;
    const v1 = Number.isFinite(pt.v1_nav) ? pt.v1_nav : 1.0;
    const best = resolveBestNavValue(pt, bestVersionId);
    bestNavs.push(best);
    navVals.push(bh, v1, best);

    bhPeak = Math.max(bhPeak, bh);
    bestPeak = Math.max(bestPeak, best);

    const bhDd =
      typeof pt.bh_dd === 'number' && Number.isFinite(pt.bh_dd)
        ? pt.bh_dd > 0
          ? -pt.bh_dd
          : pt.bh_dd
        : bhPeak > 0
          ? bh / bhPeak - 1
          : 0;
    const bestDd =
      typeof pt.best_dd === 'number' && Number.isFinite(pt.best_dd)
        ? pt.best_dd > 0
          ? -pt.best_dd
          : pt.best_dd
        : bestPeak > 0
          ? best / bestPeak - 1
          : 0;
    bhDds.push(bhDd);
    bestDds.push(bestDd);
    ddVals.push(bhDd, bestDd);
  }

  const rawMinNav = Math.min(...navVals);
  const rawMaxNav = Math.max(...navVals);
  const navMargin = Math.max((rawMaxNav - rawMinNav) * 0.08, 0.03);
  const minNav = rawMinNav - navMargin;
  const maxNav = rawMaxNav + navMargin;
  const navSpan = Math.max(maxNav - minNav, 1e-6);

  const mapNavY = (v: number): number => navTop + ((maxNav - v) / navSpan) * navHeight;

  const minDd = Math.min(...ddVals, -0.05);
  const ddSpan = Math.max(Math.abs(minDd), 0.05);
  const mapDdY = (v: number): number => ddTop + (Math.min(Math.max(-v, 0), ddSpan) / ddSpan) * ddHeight;

  const bhCoords: string[] = [];
  const v1Coords: string[] = [];
  const bestCoords: string[] = [];
  const bhDdCoords: string[] = [];
  const bestDdCoords: string[] = [];

  curves.forEach((pt, idx) => {
    const x = mapX(idx).toFixed(1);
    bhCoords.push(`${x},${mapNavY(pt.bh_nav).toFixed(1)}`);
    v1Coords.push(`${x},${mapNavY(pt.v1_nav).toFixed(1)}`);
    bestCoords.push(`${x},${mapNavY(bestNavs[idx]).toFixed(1)}`);
    bhDdCoords.push(`${x},${mapDdY(bhDds[idx]).toFixed(1)}`);
    bestDdCoords.push(`${x},${mapDdY(bestDds[idx]).toFixed(1)}`);
  });

  const firstX = mapX(0).toFixed(1);
  const lastX = mapX(curves.length - 1).toFixed(1);
  const ddZeroY = mapDdY(0);
  const bestDdAreaPath =
    bestDdCoords.length > 0
      ? `M ${firstX},${ddZeroY.toFixed(1)} L ${bestDdCoords.join(' L ')} L ${lastX},${ddZeroY.toFixed(1)} Z`
      : '';

  const navTicks = [maxNav, (maxNav + minNav) / 2, minNav].map((v) => ({
    y: mapNavY(v),
    label: v.toFixed(2),
  }));

  const ddScaleFactor = Math.abs(minDd) <= 1.0 ? 100 : 1;
  const ddTicks = [0, minDd / 2, minDd].map((v) => ({
    y: mapDdY(v),
    label: `${(v * ddScaleFactor).toFixed(0)}%`,
  }));

  const xIdxs = Array.from(
    new Set([0, Math.floor((curves.length - 1) / 3), Math.floor(((curves.length - 1) * 2) / 3), curves.length - 1]),
  );
  const xLabels = xIdxs.map((i) => ({ x: mapX(i), label: curves[i].date }));
  const { dividers: splitDividers, spans: splitSpans } = computeSplitBoundaries(curves, mapX);

  return {
    width,
    height,
    navTop,
    navHeight,
    ddTop,
    ddHeight,
    padLeft,
    padRight,
    bhPoints: bhCoords.join(' '),
    v1Points: v1Coords.join(' '),
    bestPoints: bestCoords.join(' '),
    bhDdPoints: bhDdCoords.join(' '),
    bestDdPoints: bestDdCoords.join(' '),
    bestDdAreaPath,
    baseNavY: mapNavY(1.0),
    ddZeroY,
    navTicks,
    ddTicks,
    xLabels,
    splitDividers,
    splitSpans,
  };
}

export interface KlineRegimeBand {
  x: number;
  width: number;
  startDate: string;
  endDate: string;
}

export interface KlineTimingSvgGeometry {
  width: number;
  height: number;
  padLeft: number;
  padRight: number;
  padTop: number;
  plotHeight: number;
  pricePoints: string;
  bestBands: KlineRegimeBand[];
  v1Bands: KlineRegimeBand[];
  yTicks: Array<{ y: number; label: string }>;
  xLabels: Array<{ x: number; label: string }>;
  splitDividers: SplitDivider[];
  splitSpans: SplitSpanLabel[];
}

export function buildKlineTimingSvgGeometry(series: KlineSeriesPoint[]): KlineTimingSvgGeometry {
  const width = 760;
  const height = 216;
  const padLeft = 52;
  const padRight = 16;
  const padTop = 22;
  const padBottom = 26;
  const plotW = width - padLeft - padRight;
  const plotHeight = height - padTop - padBottom;

  if (!Array.isArray(series) || series.length === 0) {
    return {
      width,
      height,
      padLeft,
      padRight,
      padTop,
      plotHeight,
      pricePoints: '',
      bestBands: [],
      v1Bands: [],
      yTicks: [],
      xLabels: [],
      splitDividers: [],
      splitSpans: [],
    };
  }

  const mapX = (idx: number): number => {
    if (series.length <= 1) return padLeft;
    return padLeft + (idx / (series.length - 1)) * plotW;
  };

  const closes = series.map((p) => p.close).filter((v) => Number.isFinite(v));
  const rawMin = Math.min(...closes);
  const rawMax = Math.max(...closes);
  const margin = Math.max((rawMax - rawMin) * 0.08, 0.01);
  const minVal = rawMin - margin;
  const maxVal = rawMax + margin;
  const span = Math.max(maxVal - minVal, 1e-6);
  const mapY = (v: number): number => padTop + ((maxVal - v) / span) * plotHeight;

  const pricePoints = series
    .map((p, idx) => `${mapX(idx).toFixed(1)},${mapY(p.close).toFixed(1)}`)
    .join(' ');

  const collectBands = (pick: (p: KlineSeriesPoint) => boolean): KlineRegimeBand[] => {
    const out: KlineRegimeBand[] = [];
    const stepW = series.length > 1 ? plotW / (series.length - 1) : plotW;
    let startIdx: number | null = null;
    for (let i = 0; i <= series.length; i += 1) {
      const active = i < series.length ? pick(series[i]) : false;
      if (active && startIdx === null) {
        startIdx = i;
      } else if (!active && startIdx !== null) {
        const endIdx = i - 1;
        const x1 = mapX(startIdx);
        const x2 = mapX(endIdx);
        out.push({
          x: x1,
          width: Math.max(x2 - x1, stepW),
          startDate: series[startIdx].date,
          endDate: series[endIdx].date,
        });
        startIdx = null;
      }
    }
    return out;
  };

  const bestBands = collectBands((p) => p.best_pos > 0);
  const v1Bands = collectBands((p) => p.v1_pos > 0);
  const yTicks = [maxVal, (maxVal + minVal) / 2, minVal].map((v) => ({
    y: mapY(v),
    label: v >= 100 ? v.toFixed(0) : v.toFixed(2),
  }));
  const xIdxs = Array.from(
    new Set([0, Math.floor((series.length - 1) / 2), series.length - 1]),
  );
  const xLabels = xIdxs.map((i) => ({ x: mapX(i), label: series[i].date }));
  const { dividers: splitDividers, spans: splitSpans } = computeSplitBoundaries(series, mapX);

  return {
    width,
    height,
    padLeft,
    padRight,
    padTop,
    plotHeight,
    pricePoints,
    bestBands,
    v1Bands,
    yTicks,
    xLabels,
    splitDividers,
    splitSpans,
  };
}

export interface BarDatum {
  label: string;
  value: number;
  subLabel?: string;
  isAdverse?: boolean;
}

export interface BarRectSpec {
  label: string;
  subLabel?: string;
  value: number;
  x: number;
  y: number;
  width: number;
  height: number;
  centerX: number;
  isPositive: boolean;
  isAdverse: boolean;
}

export interface BarChartGeometry {
  width: number;
  height: number;
  padLeft: number;
  padRight: number;
  padTop: number;
  padBottom: number;
  zeroY: number;
  bars: BarRectSpec[];
  yTicks: Array<{ y: number; label: string }>;
}

export function buildBarGeometry(
  items: BarDatum[],
  options: { width?: number; height?: number; unitSuffix?: string } = {},
): BarChartGeometry {
  const width = options.width ?? 360;
  const height = options.height ?? 172;
  const padLeft = 42;
  const padRight = 12;
  const padTop = 16;
  const padBottom = 34;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;
  const unitSuffix = options.unitSuffix ?? '%';

  if (!Array.isArray(items) || items.length === 0) {
    return {
      width,
      height,
      padLeft,
      padRight,
      padTop,
      padBottom,
      zeroY: padTop + plotH,
      bars: [],
      yTicks: [],
    };
  }

  const vals = items.map((d) => (Number.isFinite(d.value) ? d.value : 0));
  const rawMin = Math.min(0, ...vals);
  const rawMax = Math.max(0, ...vals);
  const pad = Math.max((rawMax - rawMin) * 0.14, 1);
  const minVal = rawMin < 0 ? rawMin - pad : 0;
  const maxVal = rawMax > 0 ? rawMax + pad : pad;
  const span = Math.max(maxVal - minVal, 1e-6);

  const mapY = (v: number): number => padTop + ((maxVal - v) / span) * plotH;
  const zeroY = mapY(0);

  const slotW = plotW / items.length;
  const barW = Math.max(Math.min(slotW * 0.56, 46), 8);

  const bars: BarRectSpec[] = items.map((item, idx) => {
    const val = Number.isFinite(item.value) ? item.value : 0;
    const centerX = padLeft + slotW * (idx + 0.5);
    const x = centerX - barW / 2;
    const yVal = mapY(val);
    const y = Math.min(yVal, zeroY);
    const h = Math.max(Math.abs(yVal - zeroY), 1.5);
    return {
      label: item.label,
      subLabel: item.subLabel,
      value: val,
      x,
      y,
      width: barW,
      height: h,
      centerX,
      isPositive: val >= 0,
      isAdverse: Boolean(item.isAdverse),
    };
  });

  const tickVals = rawMin < 0 ? [maxVal, 0, minVal] : [maxVal, maxVal / 2, 0];
  const yTicks = tickVals.map((v) => ({
    y: mapY(v),
    label: `${v.toFixed(unitSuffix === '%' ? 1 : 0)}${unitSuffix}`,
  }));

  return {
    width,
    height,
    padLeft,
    padRight,
    padTop,
    padBottom,
    zeroY,
    bars,
    yTicks,
  };
}

export interface SparklineGeometry {
  width: number;
  height: number;
  points: string;
  firstY: number;
  lastY: number;
}

export function buildSparklineSvgGeometry(sparkline: CaseSparklinePoint[]): SparklineGeometry {
  const width = 128;
  const height = 42;
  const padX = 4;
  const padY = 5;
  if (!Array.isArray(sparkline) || sparkline.length === 0) {
    return { width, height, points: '', firstY: height / 2, lastY: height / 2 };
  }
  const vals = sparkline.map((p) => p.close).filter((v) => Number.isFinite(v));
  const minVal = Math.min(...vals);
  const maxVal = Math.max(...vals);
  const span = Math.max(maxVal - minVal, 1e-6);
  const plotW = width - padX * 2;
  const plotH = height - padY * 2;

  const mapX = (idx: number): number =>
    sparkline.length <= 1 ? padX : padX + (idx / (sparkline.length - 1)) * plotW;
  const mapY = (v: number): number => padY + ((maxVal - v) / span) * plotH;

  const coords = sparkline.map((p, idx) => `${mapX(idx).toFixed(1)},${mapY(p.close).toFixed(1)}`);
  return {
    width,
    height,
    points: coords.join(' '),
    firstY: mapY(sparkline[0].close),
    lastY: mapY(sparkline[sparkline.length - 1].close),
  };
}

export function buildWaveAskPrompt(pilot: EvolutionPilotPayload, wave: TimingWaveItem): string {
  const factors = (wave.pit_factors ?? [])
    .map((f) => `${f.name}=${f.value}${f.contrib !== undefined && f.contrib !== null ? ` (贡献 ${f.contrib})` : ''}`)
    .join('；');
  return [
    `请结合 T-1 严格 PIT 实证证据，深度复盘【${pilot.title}】在 ${wave.start_date} 至 ${wave.end_date}（${wave.phase}）的关键择时拐点：`,
    `- 触发得分：${wave.score !== null && wave.score !== undefined ? wave.score.toFixed(1) : '--'}`,
    `- V1 基准动作：${wave.v1_action}；最优挑战者动作：${wave.best_action}`,
    factors ? `- 当期 PIT 因子拆解：${factors}` : '',
    wave.redteam_note ? `- 红队复盘记录：${wave.redteam_note}` : '',
    '请分析该拐点的宏观与微结构驱动逻辑，并判断该改进在样本外是否具有持续因果性而非过拟合。',
  ]
    .filter(Boolean)
    .join('\n');
}

export interface EvolutionLabPanelProps {
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
  initialPilotId?: string;
  onAskFinGPT?: (prompt: string, detail: EvolutionSelectToAskDetail) => void;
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

export function EvolutionLabPanel({
  fetchJson = defaultFetchJson,
  initialPilotId,
  onAskFinGPT,
}: EvolutionLabPanelProps) {
  const [pilots, setPilots] = useState<EvolutionPilotPayload[]>([]);
  const [activePilotId, setActivePilotId] = useState<string>(initialPilotId ?? '');
  const [activeTab, setActiveTab] = useState<EvolutionSubTab>('compare');
  const [splitFilter, setSplitFilter] = useState<SplitFilter>('all');

  const [entryScore, setEntryScore] = useState<number>(65);
  const [exitScore, setExitScore] = useState<number>(45);
  const [horizonDays, setHorizonDays] = useState<number>(20);

  const [selectedCaseId, setSelectedCaseId] = useState<string>('');
  const [selectedWaveId, setSelectedWaveId] = useState<string>('');

  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [rerunning, setRerunning] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [askNotice, setAskNotice] = useState<string | null>(null);

  const loadPilots = useCallback(
    async (isRefresh = false) => {
      if (isRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setError(null);
      try {
        const raw = await fetchJson<unknown>(`${API_BASE}/pilots`);
        const list = normalizePilotsResponse(raw);
        setPilots(list);
        if (list.length > 0) {
          setActivePilotId((prev) => {
            if (prev && list.some((p) => p.pilot_id === prev)) return prev;
            if (initialPilotId && list.some((p) => p.pilot_id === initialPilotId)) {
              return initialPilotId;
            }
            return list[0].pilot_id;
          });
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '加载自进化实证台数据失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [fetchJson, initialPilotId],
  );

  useEffect(() => {
    void loadPilots(false);
  }, [loadPilots]);

  const activePilot = useMemo(() => {
    if (pilots.length === 0) return null;
    return pilots.find((p) => p.pilot_id === activePilotId) ?? pilots[0];
  }, [pilots, activePilotId]);

  useEffect(() => {
    if (!activePilot) return;
    setEntryScore(activePilot.params?.entry_score ?? 65);
    setExitScore(activePilot.params?.exit_score ?? 45);
    setHorizonDays(activePilot.params?.horizon_days ?? 20);
    const firstCase = activePilot.four_panel?.case_cards?.[0]?.id ?? '';
    setSelectedCaseId(firstCase);
    const firstWave = activePilot.timing_waves?.[0]?.wave_id ?? '';
    setSelectedWaveId(firstWave);
    setAskNotice(null);
  }, [activePilot?.pilot_id]);

  const handleRerun = useCallback(async () => {
    if (!activePilot) return;
    if (exitScore >= entryScore) {
      setError('滞回退出阈值必须严格小于入场阈值');
      return;
    }
    setRerunning(true);
    setError(null);
    try {
      const raw = await fetchJson<unknown>(
        `${API_BASE}/pilots/${encodeURIComponent(activePilot.pilot_id)}/run`,
        {
          method: 'POST',
          body: JSON.stringify({
            entry_score: entryScore,
            exit_score: exitScore,
            horizon_days: horizonDays,
          }),
        },
      );
      const updated = normalizePilotRunResponse(raw);
      if (updated) {
        setPilots((prev) =>
          prev.map((p) => (p.pilot_id === updated.pilot_id ? updated : p)),
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '重新实证运行失败');
    } finally {
      setRerunning(false);
    }
  }, [activePilot, entryScore, exitScore, fetchJson, horizonDays]);

  const handleResetParams = useCallback(() => {
    setEntryScore(65);
    setExitScore(45);
    setHorizonDays(20);
    setError(null);
  }, []);

  const heroKpis = useMemo(() => resolveHeroKpis(activePilot), [activePilot]);
  const verdictMeta = useMemo(() => verdictDisplay(heroKpis.verdict), [heroKpis.verdict]);

  const equityGeom = useMemo(
    () => buildEquitySvgGeometry(activePilot?.equity_curves ?? [], heroKpis.bestId),
    [activePilot?.equity_curves, heroKpis.bestId],
  );

  const klineGeom = useMemo(
    () => buildKlineTimingSvgGeometry(activePilot?.kline_series ?? []),
    [activePilot?.kline_series],
  );

  const tierBarGeom = useMemo(() => {
    const items: BarDatum[] = (activePilot?.four_panel?.tier_bars ?? []).map((t) => ({
      label: t.tier,
      value: t.avg_ret_pct,
      subLabel: `胜${t.win_rate_pct.toFixed(0)}% · n=${t.count}`,
    }));
    return buildBarGeometry(items, { width: 380, height: 176, unitSuffix: '%' });
  }, [activePilot?.four_panel?.tier_bars]);

  const histBarGeom = useMemo(() => {
    const items: BarDatum[] = (activePilot?.four_panel?.return_hist?.bins ?? []).map((b) => ({
      label: b.label.replace(/%~/g, '~'),
      value: b.count,
      isAdverse: Boolean(b.is_adverse_tail),
    }));
    return buildBarGeometry(items, { width: 440, height: 180, unitSuffix: '' });
  }, [activePilot?.four_panel?.return_hist?.bins]);

  const yearlyData = useMemo(
    () => activePilot?.four_panel?.yearly_stability ?? [],
    [activePilot?.four_panel?.yearly_stability],
  );

  const yearlyBounds = useMemo(() => {
    const vals: number[] = [0];
    for (const row of yearlyData) {
      if (Number.isFinite(row.bh_ret_pct)) vals.push(row.bh_ret_pct);
      if (Number.isFinite(row.v1_ret_pct)) vals.push(row.v1_ret_pct);
      if (Number.isFinite(row.best_ret_pct)) vals.push(row.best_ret_pct);
    }
    const minVal = Math.min(...vals, -5) - 3;
    const maxVal = Math.max(...vals, 5) + 3;
    return { minVal, maxVal, span: Math.max(maxVal - minVal, 1) };
  }, [yearlyData]);

  const selectedCase = useMemo(() => {
    const cards = activePilot?.four_panel?.case_cards ?? [];
    if (cards.length === 0) return null;
    return cards.find((c) => c.id === selectedCaseId) ?? cards[0];
  }, [activePilot?.four_panel?.case_cards, selectedCaseId]);

  const selectedWave = useMemo(() => {
    const waves = activePilot?.timing_waves ?? [];
    if (waves.length === 0) return null;
    return waves.find((w) => w.wave_id === selectedWaveId) ?? waves[0];
  }, [activePilot?.timing_waves, selectedWaveId]);

  const visibleSplits: SplitKey[] = useMemo(
    () => (splitFilter === 'all' ? ['train', 'val', 'vault'] : [splitFilter]),
    [splitFilter],
  );

  const handleAskWaveInFinGPT = useCallback(
    (wave: TimingWaveItem) => {
      if (!activePilot) return;
      const prompt = buildWaveAskPrompt(activePilot, wave);
      const detail: EvolutionSelectToAskDetail = {
        payload: {
          sourceModule: 'rsi_backtest',
          selectionKind: 'chart_range',
          label: `${activePilot.title} · ${wave.start_date}..${wave.end_date}`,
          symbol: activePilot.asset_label ?? activePilot.pilot_id,
          dateRange: { start: wave.start_date, end: wave.end_date },
          metrics: {
            score: wave.score,
            v1_action: wave.v1_action,
            best_action: wave.best_action,
          },
          asOf: wave.end_date,
          presetIntent: 'explain_drawdown',
          customQuestion: prompt,
        },
        prompt,
        emittedAt: Date.now(),
      };
      if (onAskFinGPT) {
        onAskFinGPT(prompt, detail);
      } else if (typeof window !== 'undefined') {
        if (typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
          window.dispatchEvent(new CustomEvent(SELECT_TO_ASK_EVENT, { detail }));
        }
        if (window.location && window.location.hash !== SELECT_TO_ASK_FINGPT_HASH) {
          window.location.hash = SELECT_TO_ASK_FINGPT_HASH;
        }
      }
      setAskNotice(`已将拐点 ${wave.start_date} ~ ${wave.end_date} 发送至 FinGPT 追问`);
    },
    [activePilot, onAskFinGPT],
  );

  // Early loading/error states strictly AFTER all React hooks
  if (loading && pilots.length === 0) {
    return (
      <div className="vibe-evo-root" data-evolution-lab-panel="">
        <StateView variant="loading" layout="detail" title="正在加载自进化实证台…" />
      </div>
    );
  }

  if (error && pilots.length === 0) {
    return (
      <div className="vibe-evo-root" data-evolution-lab-panel="">
        <StateView
          variant="error"
          title="自进化实证台加载失败"
          action={<Button variant="primary" onClick={() => void loadPilots(false)}>重试</Button>}
        >
          {error}
        </StateView>
      </div>
    );
  }

  if (!activePilot) {
    return (
      <div className="vibe-evo-root" data-evolution-lab-panel="">
        <StateView
          variant="empty"
          title="暂无试点实证数据"
          action={<Button variant="secondary" onClick={() => void loadPilots(false)}>刷新</Button>}
        >
          后端尚未返回试点 A（中证红利）或试点 B（国家队宽基 ETF）实证结果。
        </StateView>
      </div>
    );
  }

  const meta = activePilot.honest_meta;

  return (
    <section className="vibe-evo-root" data-evolution-lab-panel="" aria-label="策略自进化实证台">
      {/* 1. Quiet Editorial Header + Pilot Switcher */}
      <header className="vibe-evo-header">
        <div className="vibe-evo-header-top">
          <div className="vibe-evo-title-row">
            <h2 className="vibe-evo-title">策略 · 自进化实证台</h2>
            <div className="vibe-evo-tabs is-pilot-switcher" role="tablist" aria-label="试点切换">
              {pilots.map((pilot) => {
                const isSelected = pilot.pilot_id === activePilot.pilot_id;
                const fallbackTitle =
                  pilot.pilot_id === 'pilot_a_dividend'
                    ? '试点 A · 中证红利 H00922'
                    : pilot.pilot_id === 'pilot_b_national_etf'
                      ? '试点 B · 国家队宽基 ETF 净申赎'
                      : pilot.title;
                return (
                  <button
                    key={pilot.pilot_id}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    className={`vibe-evo-tab${isSelected ? ' is-active' : ''}`}
                    onClick={() => setActivePilotId(pilot.pilot_id)}
                  >
                    {pilot.title || fallbackTitle}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="vibe-evo-header-actions">
            <RefreshButton loading={refreshing} onClick={() => void loadPilots(true)} />
          </div>
        </div>

        <div className="vibe-evo-meta-line">
          <span className="vibe-evo-meta-item">
            <ShellIcon name="shield" className="vibe-evo-meta-icon" />
            零交易成本纯净回测（cost_bps={meta?.cost_bps ?? 0}）
          </span>
          <span className="vibe-evo-meta-item">
            <ShellIcon name="clock" className="vibe-evo-meta-icon" />
            T-{meta?.pit_lag_days ?? 1} 严格 PIT
          </span>
          <span className="vibe-evo-meta-item">
            <ShellIcon name="lock" className="vibe-evo-meta-icon" />
            {meta?.vault_locked === false ? '金库未锁' : '金库年锁死盲考'}
          </span>
          {meta?.data_source && (
            <span className="vibe-evo-meta-item" data-tooltip={meta.data_source}>
              <ShellIcon name="database" className="vibe-evo-meta-icon" />
              数据源：{meta.data_source}
            </span>
          )}
          {meta?.date_range && (
            <span className="vibe-evo-meta-item">
              <ShellIcon name="calendar" className="vibe-evo-meta-icon" />
              区间：{meta.date_range}
              {typeof meta.rows_used === 'number' ? `（${meta.rows_used} 交易日）` : ''}
            </span>
          )}
          {meta?.share_coverage && (
            <span className="vibe-evo-meta-item" data-tooltip={meta.share_coverage}>
              份额覆盖：{meta.share_coverage}
            </span>
          )}
        </div>

        {activePilot.hypothesis_summary && (
          <p className="vibe-evo-hypothesis">{activePilot.hypothesis_summary}</p>
        )}
        {activePilot.era_note && <p className="vibe-evo-era-note">{activePilot.era_note}</p>}
      </header>

      {error && (
        <StatusBanner tone="danger" title="执行提示" onDismiss={() => setError(null)}>
          {error}
        </StatusBanner>
      )}

      {askNotice && (
        <StatusBanner tone="info" title="FinGPT 联动" onDismiss={() => setAskNotice(null)}>
          {askNotice}
        </StatusBanner>
      )}

      {/* 2. Hero 4-KPI Strip (border-first, tabular-nums, zero vertical dividers) */}
      <div className="vibe-evo-kpi-strip" data-evo-kpi-strip="">
        <div className="vibe-evo-kpi">
          <span className="vibe-evo-kpi-label">金库盲考最优年化</span>
          <span className={`vibe-evo-kpi-value ${toneClassForValue(heroKpis.vaultBestAnnPct)}`}>
            {formatPctPoint(heroKpis.vaultBestAnnPct, true)}
          </span>
          <span className="vibe-evo-kpi-sub" data-tooltip={`最优版本：${heroKpis.bestLabel}`}>
            {heroKpis.bestLabel} · 买入持有 {formatPctPoint(heroKpis.vaultBhAnnPct, true)}
          </span>
        </div>

        <div className="vibe-evo-kpi">
          <span className="vibe-evo-kpi-label">相对买入持有超额</span>
          <span className={`vibe-evo-kpi-value ${toneClassForValue(heroKpis.vaultExcessAnnPct)}`}>
            {formatPctPoint(heroKpis.vaultExcessAnnPct, true)}
          </span>
          <span className="vibe-evo-kpi-sub">锁死金库年样本外年化超额（零手续费）</span>
        </div>

        <div className="vibe-evo-kpi">
          <span className="vibe-evo-kpi-label">金库最大回撤改善</span>
          <span className={`vibe-evo-kpi-value ${toneClassForValue(heroKpis.vaultDdImprovePct)}`}>
            {formatPctPoint(heroKpis.vaultDdImprovePct, true)}
          </span>
          <span className="vibe-evo-kpi-sub">
            最优 {formatPctPoint(heroKpis.vaultBestDdPct, false)} vs 买入持有{' '}
            {formatPctPoint(heroKpis.vaultBhDdPct, false)}
          </span>
        </div>

        <div className="vibe-evo-kpi">
          <span className="vibe-evo-kpi-label">进化判定结论</span>
          <span className="vibe-evo-kpi-value">
            <Badge tone={verdictMeta.tone}>{verdictMeta.label}</Badge>
          </span>
          <span className="vibe-evo-kpi-sub" data-tooltip={heroKpis.verdictReason}>
            {heroKpis.verdictReason}
          </span>
        </div>
      </div>

      {/* 3. Interactive Re-Run Bar */}
      <div className="vibe-evo-rerun-bar" data-evo-rerun-bar="">
        <div className="vibe-evo-rerun-controls">
          <label className="vibe-evo-param-field">
            <span className="vibe-evo-param-head">
              <span>入场阈值 (entry_score)</span>
              <span className="vibe-evo-param-val">{entryScore}</span>
            </span>
            <span className="vibe-evo-slider-row">
              <input
                type="range"
                className="vibe-evo-range"
                min={40}
                max={90}
                step={1}
                value={entryScore}
                aria-label="入场阈值滑块"
                onChange={(e) => setEntryScore(Number(e.target.value))}
              />
              <input
                type="number"
                className="vibe-evo-num-input"
                min={40}
                max={90}
                step={1}
                value={entryScore}
                aria-label="入场阈值数值"
                onChange={(e) => setEntryScore(Number(e.target.value))}
              />
            </span>
          </label>

          <label className="vibe-evo-param-field">
            <span className="vibe-evo-param-head">
              <span>滞回退出阈值 (exit_score)</span>
              <span className="vibe-evo-param-val">{exitScore}</span>
            </span>
            <span className="vibe-evo-slider-row">
              <input
                type="range"
                className="vibe-evo-range"
                min={15}
                max={75}
                step={1}
                value={exitScore}
                aria-label="滞回退出阈值滑块"
                onChange={(e) => setExitScore(Number(e.target.value))}
              />
              <input
                type="number"
                className="vibe-evo-num-input"
                min={15}
                max={75}
                step={1}
                value={exitScore}
                aria-label="滞回退出阈值数值"
                onChange={(e) => setExitScore(Number(e.target.value))}
              />
            </span>
          </label>

          <div className="vibe-evo-param-field">
            <span className="vibe-evo-param-head">
              <span>观察窗口</span>
              <span className="vibe-evo-param-val">{horizonDays} 日</span>
            </span>
            <div className="vibe-evo-seg-group" role="group" aria-label="观察窗口">
              {HORIZON_OPTIONS.map((days) => (
                <button
                  key={days}
                  type="button"
                  aria-pressed={horizonDays === days}
                  className={`vibe-evo-seg-btn${horizonDays === days ? ' is-active' : ''}`}
                  onClick={() => setHorizonDays(days)}
                >
                  {days}日
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="vibe-evo-rerun-actions">
          <Button variant="ghost" size="sm" onClick={handleResetParams} disabled={rerunning}>
            复位
          </Button>
          <Button
            variant="primary"
            size="md"
            pending={rerunning}
            onClick={() => void handleRerun()}
          >
            <ShellIcon name="play" className="ui-icon" />
            重新实证
          </Button>
        </div>
      </div>

      {/* 4. Sub-Tabs Navigation */}
      <div className="vibe-evo-tabs" role="tablist" aria-label="实证视图切换">
        {SUB_TABS.map((tab) => {
          const isSelected = activeTab === tab.id;
          const count =
            tab.id === 'compare'
              ? activePilot.versions.length
              : tab.id === 'four_panel'
                ? activePilot.four_panel?.case_cards?.length ?? 0
                : activePilot.timing_waves?.length ?? 0;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isSelected}
              className={`vibe-evo-tab${isSelected ? ' is-active' : ''}`}
              onClick={() => setActiveTab(tab.id)}
            >
              <span>{tab.label}</span>
              <span className="vibe-evo-tab-count">{count}</span>
            </button>
          );
        })}
      </div>

      {/* Tab 1: Evolution Comparison Table + Equity/Drawdown Curves + K-Line Timing */}
      {activeTab === 'compare' && (
        <div className="vibe-evo-section" data-evo-tab-compare="">
          <div className="vibe-evo-section-head">
            <div>
              <h3 className="vibe-evo-section-title">Champion vs Challenger 三期对照表</h3>
              <p className="vibe-evo-section-note">
                按训练期 / 验证期 / 锁死金库年严格分期审计，仅金库盲考表现用于晋级或淘汰判定。
              </p>
            </div>
            <div className="vibe-evo-seg-group" role="group" aria-label="阶段筛选">
              {(
                [
                  ['all', '全部三期'],
                  ['vault', '锁死金库年'],
                  ['val', '验证期'],
                  ['train', '训练期'],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={splitFilter === key}
                  className={`vibe-evo-seg-btn${splitFilter === key ? ' is-active' : ''}`}
                  onClick={() => setSplitFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="vibe-evo-table-scroll">
            <table className="vibe-evo-table">
              <thead>
                <tr>
                  <th>版本</th>
                  <th>样本阶段</th>
                  <th className="is-num">年化收益</th>
                  <th className="is-num">累计收益</th>
                  <th className="is-num">夏普比率</th>
                  <th className="is-num">最大回撤</th>
                  <th className="is-num">仓位占比</th>
                  <th>判定</th>
                </tr>
              </thead>
              <tbody>
                {activePilot.versions.flatMap((ver) => {
                  const vid = resolveVersionId(ver);
                  const vLabel = resolveVersionLabel(ver);
                  const vBadge = verdictDisplay(ver.verdict);
                  return visibleSplits.map((splitKey, idx) => {
                    const sm = resolveVersionSplit(ver, splitKey);
                    const annPct = readSplitMetricPctPoint(sm, 'ann_return', 'ann_return_pct');
                    const cumPct = readSplitMetricPctPoint(sm, 'cum_return', 'cum_return_pct');
                    const ddPct = readSplitMetricPctPoint(sm, 'max_drawdown', 'max_drawdown_pct');
                    const expVal =
                      typeof sm?.exposure_pct === 'number' && Number.isFinite(sm.exposure_pct)
                        ? sm.exposure_pct <= 1.0 && sm.exposure_pct > 0
                          ? sm.exposure_pct * 100
                          : sm.exposure_pct
                        : null;
                    return (
                      <tr
                        key={`${vid}-${splitKey}`}
                        className={splitKey === 'vault' ? 'is-vault-row' : undefined}
                      >
                        <td>
                          {idx === 0 ? (
                            <span
                              className="vibe-evo-version-cell"
                              data-tooltip={ver.description || vLabel}
                            >
                              {vLabel}
                            </span>
                          ) : (
                            <span className="vibe-evo-tone-muted">{vLabel}</span>
                          )}
                        </td>
                        <td>
                          <span
                            className={`vibe-evo-split-tag${splitKey === 'vault' ? ' is-vault' : ''}`}
                          >
                            {SPLIT_LABELS[splitKey]}
                          </span>
                        </td>
                        <td className={`is-num ${toneClassForValue(annPct)}`}>
                          {formatPctPoint(annPct, true)}
                        </td>
                        <td className={`is-num ${toneClassForValue(cumPct)}`}>
                          {formatPctPoint(cumPct, true)}
                        </td>
                        <td className="is-num">{formatNum(sm?.sharpe, 2, false)}</td>
                        <td className={`is-num ${toneClassForValue(ddPct)}`}>
                          {formatPctPoint(ddPct, false)}
                        </td>
                        <td className="is-num">{formatPctPoint(expVal, false)}</td>
                        <td>
                          {splitKey === 'vault' || visibleSplits.length === 1 ? (
                            <Badge tone={vBadge.tone}>{vBadge.label}</Badge>
                          ) : (
                            <span className="vibe-evo-tone-muted">--</span>
                          )}
                        </td>
                      </tr>
                    );
                  });
                })}
              </tbody>
            </table>
          </div>

          {/* Multi-track Equity & Drawdown Pure SVG */}
          <div className="vibe-evo-chart-block">
            <div className="vibe-evo-section-head">
              <h3 className="vibe-evo-section-title">多轨净值与回撤对比图</h3>
              <div className="vibe-evo-legend">
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-bh" />
                  买入持有 BH
                </span>
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-v1" />
                  V1 基准
                </span>
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-best" />
                  最优版本 ({heroKpis.bestLabel})
                </span>
              </div>
            </div>

            {equityGeom.bhPoints ? (
              <svg
                className="vibe-evo-svg"
                data-evo-equity-svg=""
                viewBox={`0 0 ${equityGeom.width} ${equityGeom.height}`}
                role="img"
                aria-label="多轨净值与回撤对比图"
              >
                {/* Split region labels */}
                {equityGeom.splitSpans.map((sp) => (
                  <text
                    key={`eq-span-${sp.split}-${sp.x.toFixed(0)}`}
                    x={sp.x}
                    y={13}
                    textAnchor="middle"
                    className="vibe-evo-svg-split-label"
                  >
                    {sp.label}
                  </text>
                ))}

                {/* NAV grid & Y ticks */}
                {equityGeom.navTicks.map((tk, i) => (
                  <g key={`nav-y-${i}`}>
                    <line
                      x1={equityGeom.padLeft}
                      x2={equityGeom.width - equityGeom.padRight}
                      y1={tk.y}
                      y2={tk.y}
                      className="vibe-evo-svg-grid"
                    />
                    <text
                      x={equityGeom.padLeft - 6}
                      y={tk.y + 3}
                      textAnchor="end"
                      className="vibe-evo-svg-axis-label"
                    >
                      {tk.label}
                    </text>
                  </g>
                ))}

                <line
                  x1={equityGeom.padLeft}
                  x2={equityGeom.width - equityGeom.padRight}
                  y1={equityGeom.baseNavY}
                  y2={equityGeom.baseNavY}
                  className="vibe-evo-svg-baseline"
                />

                {/* Drawdown grid & Y ticks */}
                {equityGeom.ddTicks.map((tk, i) => (
                  <g key={`dd-y-${i}`}>
                    <line
                      x1={equityGeom.padLeft}
                      x2={equityGeom.width - equityGeom.padRight}
                      y1={tk.y}
                      y2={tk.y}
                      className="vibe-evo-svg-grid"
                    />
                    <text
                      x={equityGeom.padLeft - 6}
                      y={tk.y + 3}
                      textAnchor="end"
                      className="vibe-evo-svg-axis-label"
                    >
                      {tk.label}
                    </text>
                  </g>
                ))}

                {/* Vertical split dividers (Train | Val | Vault) */}
                {equityGeom.splitDividers.map((div) => (
                  <line
                    key={`eq-div-${div.split}`}
                    x1={div.x}
                    x2={div.x}
                    y1={equityGeom.navTop}
                    y2={equityGeom.ddTop + equityGeom.ddHeight}
                    className="vibe-evo-svg-split-line"
                  />
                ))}

                {/* NAV polylines */}
                <polyline points={equityGeom.bhPoints} className="vibe-evo-svg-line is-bh" />
                <polyline points={equityGeom.v1Points} className="vibe-evo-svg-line is-v1" />
                <polyline points={equityGeom.bestPoints} className="vibe-evo-svg-line is-best" />

                {/* Drawdown subplot */}
                {equityGeom.bestDdAreaPath && (
                  <path d={equityGeom.bestDdAreaPath} className="vibe-evo-svg-dd-area" />
                )}
                <polyline points={equityGeom.bhDdPoints} className="vibe-evo-svg-line is-dd-bh" />
                <polyline points={equityGeom.bestDdPoints} className="vibe-evo-svg-line is-dd-best" />

                {/* X date ticks */}
                {equityGeom.xLabels.map((xl, i) => (
                  <text
                    key={`eq-x-${i}`}
                    x={xl.x}
                    y={equityGeom.height - 6}
                    textAnchor={
                      i === 0 ? 'start' : i === equityGeom.xLabels.length - 1 ? 'end' : 'middle'
                    }
                    className="vibe-evo-svg-axis-label"
                  >
                    {xl.label}
                  </text>
                ))}
              </svg>
            ) : (
              <p className="vibe-evo-empty-hint">暂无净值曲线序列数据。</p>
            )}
          </div>

          {/* K-Line Price & Timing Regime Bands Pure SVG */}
          <div className="vibe-evo-chart-block">
            <div className="vibe-evo-section-head">
              <h3 className="vibe-evo-section-title">K 线走势与择时区间带</h3>
              <div className="vibe-evo-legend">
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch" />
                  标的收盘走势
                </span>
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-band" />
                  最优模型持仓区间
                </span>
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-v1" />
                  V1 基准持仓轨
                </span>
              </div>
            </div>

            {klineGeom.pricePoints ? (
              <svg
                className="vibe-evo-svg"
                data-evo-kline-svg=""
                viewBox={`0 0 ${klineGeom.width} ${klineGeom.height}`}
                role="img"
                aria-label="K 线走势与择时区间带"
              >
                {klineGeom.splitSpans.map((sp) => (
                  <text
                    key={`kl-span-${sp.split}-${sp.x.toFixed(0)}`}
                    x={sp.x}
                    y={13}
                    textAnchor="middle"
                    className="vibe-evo-svg-split-label"
                  >
                    {sp.label}
                  </text>
                ))}

                {klineGeom.bestBands.map((band, idx) => (
                  <rect
                    key={`best-band-${idx}`}
                    x={band.x}
                    y={klineGeom.padTop}
                    width={band.width}
                    height={klineGeom.plotHeight}
                    className="vibe-evo-svg-band-best"
                  />
                ))}

                {klineGeom.v1Bands.map((band, idx) => (
                  <rect
                    key={`v1-band-${idx}`}
                    x={band.x}
                    y={klineGeom.padTop}
                    width={band.width}
                    height={5}
                    className="vibe-evo-svg-band-v1"
                  />
                ))}

                {klineGeom.yTicks.map((tk, i) => (
                  <g key={`kl-y-${i}`}>
                    <line
                      x1={klineGeom.padLeft}
                      x2={klineGeom.width - klineGeom.padRight}
                      y1={tk.y}
                      y2={tk.y}
                      className="vibe-evo-svg-grid"
                    />
                    <text
                      x={klineGeom.padLeft - 6}
                      y={tk.y + 3}
                      textAnchor="end"
                      className="vibe-evo-svg-axis-label"
                    >
                      {tk.label}
                    </text>
                  </g>
                ))}

                {klineGeom.splitDividers.map((div) => (
                  <line
                    key={`kl-div-${div.split}`}
                    x1={div.x}
                    x2={div.x}
                    y1={klineGeom.padTop}
                    y2={klineGeom.padTop + klineGeom.plotHeight}
                    className="vibe-evo-svg-split-line"
                  />
                ))}

                <polyline points={klineGeom.pricePoints} className="vibe-evo-svg-line is-price" />

                {klineGeom.xLabels.map((xl, i) => (
                  <text
                    key={`kl-x-${i}`}
                    x={xl.x}
                    y={klineGeom.height - 6}
                    textAnchor={
                      i === 0 ? 'start' : i === klineGeom.xLabels.length - 1 ? 'end' : 'middle'
                    }
                    className="vibe-evo-svg-axis-label"
                  >
                    {xl.label}
                  </text>
                ))}
              </svg>
            ) : (
              <p className="vibe-evo-empty-hint">暂无 K 线走势序列数据。</p>
            )}
          </div>
        </div>
      )}

      {/* Tab 2: 2x2 Four-Panel Empirical Proof (Video #5 style) */}
      {activeTab === 'four_panel' && (
        <div className="vibe-evo-four-grid" data-evo-four-panel="">
          {/* Panel 1: Score-Tier Average Return Bar Chart */}
          <article className="vibe-evo-quad">
            <div className="vibe-evo-quad-head">
              <h3 className="vibe-evo-quad-title">1. 分数分层平均收益</h3>
              <span className="vibe-evo-quad-sub">
                &lt;60 / 60-79 / 80+ · 窗口 {horizonDays} 日
              </span>
            </div>
            {tierBarGeom.bars.length > 0 ? (
              <svg
                className="vibe-evo-svg"
                data-evo-tier-svg=""
                viewBox={`0 0 ${tierBarGeom.width} ${tierBarGeom.height}`}
                role="img"
                aria-label="分数分层平均收益柱状图"
              >
                {tierBarGeom.yTicks.map((tk, i) => (
                  <g key={`tier-y-${i}`}>
                    <line
                      x1={tierBarGeom.padLeft}
                      x2={tierBarGeom.width - tierBarGeom.padRight}
                      y1={tk.y}
                      y2={tk.y}
                      className="vibe-evo-svg-grid"
                    />
                    <text
                      x={tierBarGeom.padLeft - 6}
                      y={tk.y + 3}
                      textAnchor="end"
                      className="vibe-evo-svg-axis-label"
                    >
                      {tk.label}
                    </text>
                  </g>
                ))}
                <line
                  x1={tierBarGeom.padLeft}
                  x2={tierBarGeom.width - tierBarGeom.padRight}
                  y1={tierBarGeom.zeroY}
                  y2={tierBarGeom.zeroY}
                  className="vibe-evo-svg-baseline"
                />
                {tierBarGeom.bars.map((bar) => (
                  <g key={`tier-${bar.label}`}>
                    <rect
                      x={bar.x}
                      y={bar.y}
                      width={bar.width}
                      height={bar.height}
                      rx={2}
                      className={bar.isPositive ? 'vibe-evo-svg-bar-up' : 'vibe-evo-svg-bar-down'}
                    />
                    <text
                      x={bar.centerX}
                      y={bar.isPositive ? bar.y - 4 : bar.y + bar.height + 11}
                      textAnchor="middle"
                      className="vibe-evo-svg-axis-label"
                    >
                      {formatPctPoint(bar.value, true)}
                    </text>
                    <text
                      x={bar.centerX}
                      y={tierBarGeom.height - 16}
                      textAnchor="middle"
                      className="vibe-evo-svg-split-label"
                    >
                      {bar.label}
                    </text>
                    {bar.subLabel && (
                      <text
                        x={bar.centerX}
                        y={tierBarGeom.height - 4}
                        textAnchor="middle"
                        className="vibe-evo-svg-axis-label"
                      >
                        {bar.subLabel}
                      </text>
                    )}
                  </g>
                ))}
              </svg>
            ) : (
              <p className="vibe-evo-empty-hint">暂无分数分层数据。</p>
            )}
          </article>

          {/* Panel 2: High-Score Return Histogram + Tail Risk */}
          <article className="vibe-evo-quad">
            <div className="vibe-evo-quad-head">
              <h3 className="vibe-evo-quad-title">2. 高分组收益分布与尾部风险</h3>
              <div className="vibe-evo-legend">
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-adverse" />
                  不利左尾区间
                </span>
              </div>
            </div>
            <div className="vibe-evo-stat-inline">
              <span>
                中位数{' '}
                <span className="vibe-evo-stat-num">
                  {formatPctPoint(activePilot.four_panel?.return_hist?.median_pct, true)}
                </span>
              </span>
              <span>
                高分组胜率{' '}
                <span className="vibe-evo-stat-num">
                  {formatPctPoint(activePilot.four_panel?.return_hist?.win_rate_pct, false)}
                </span>
              </span>
              <span>
                不利尾部占比{' '}
                <span className="vibe-evo-stat-num vibe-evo-tone-danger">
                  {formatPctPoint(activePilot.four_panel?.return_hist?.adverse_tail_pct, false)}
                </span>
              </span>
            </div>
            {histBarGeom.bars.length > 0 ? (
              <svg
                className="vibe-evo-svg"
                data-evo-hist-svg=""
                viewBox={`0 0 ${histBarGeom.width} ${histBarGeom.height}`}
                role="img"
                aria-label="高分组收益分布直方图"
              >
                {histBarGeom.yTicks.map((tk, i) => (
                  <g key={`hist-y-${i}`}>
                    <line
                      x1={histBarGeom.padLeft}
                      x2={histBarGeom.width - histBarGeom.padRight}
                      y1={tk.y}
                      y2={tk.y}
                      className="vibe-evo-svg-grid"
                    />
                    <text
                      x={histBarGeom.padLeft - 6}
                      y={tk.y + 3}
                      textAnchor="end"
                      className="vibe-evo-svg-axis-label"
                    >
                      {tk.label}
                    </text>
                  </g>
                ))}
                {histBarGeom.bars.map((bar) => (
                  <g key={`hist-${bar.label}`}>
                    <rect
                      x={bar.x}
                      y={bar.y}
                      width={bar.width}
                      height={bar.height}
                      rx={2}
                      className={
                        bar.isAdverse ? 'vibe-evo-svg-bar-adverse' : 'vibe-evo-svg-bar-normal'
                      }
                    />
                    <text
                      x={bar.centerX}
                      y={histBarGeom.height - 8}
                      textAnchor="middle"
                      className="vibe-evo-svg-axis-label is-compact"
                    >
                      {bar.label}
                    </text>
                  </g>
                ))}
              </svg>
            ) : (
              <p className="vibe-evo-empty-hint">暂无收益分布直方图数据。</p>
            )}
            {activePilot.four_panel?.return_hist?.adverse_note && (
              <p className="vibe-evo-tail-note">
                尾部警示：{activePilot.four_panel.return_hist.adverse_note}
              </p>
            )}
          </article>

          {/* Panel 3: Yearly Stability Bar Chart (Train / Val / Vault marked) */}
          <article className="vibe-evo-quad">
            <div className="vibe-evo-quad-head">
              <h3 className="vibe-evo-quad-title">3. 逐年稳定性对照（训练 / 验证 / 金库）</h3>
              <div className="vibe-evo-legend">
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-bh" />
                  BH
                </span>
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-v1" />
                  V1
                </span>
                <span className="vibe-evo-legend-item">
                  <span className="vibe-evo-legend-swatch is-best" />
                  最优
                </span>
              </div>
            </div>
            {yearlyData.length > 0 ? (
              (() => {
                const w = 380;
                const h = 186;
                const padL = 38;
                const padR = 10;
                const padT = 14;
                const padB = 34;
                const plotW = w - padL - padR;
                const plotH = h - padT - padB;
                const mapY = (v: number): number =>
                  padT + ((yearlyBounds.maxVal - v) / yearlyBounds.span) * plotH;
                const zeroY = mapY(0);
                const slotW = plotW / yearlyData.length;
                const subW = Math.max(Math.min((slotW - 6) / 3, 12), 3);

                return (
                  <svg
                    className="vibe-evo-svg"
                    data-evo-yearly-svg=""
                    viewBox={`0 0 ${w} ${h}`}
                    role="img"
                    aria-label="逐年稳定性柱状图"
                  >
                    {[yearlyBounds.maxVal, 0, yearlyBounds.minVal].map((tv, i) => (
                      <g key={`yr-y-${i}`}>
                        <line
                          x1={padL}
                          x2={w - padR}
                          y1={mapY(tv)}
                          y2={mapY(tv)}
                          className={tv === 0 ? 'vibe-evo-svg-baseline' : 'vibe-evo-svg-grid'}
                        />
                        <text
                          x={padL - 5}
                          y={mapY(tv) + 3}
                          textAnchor="end"
                          className="vibe-evo-svg-axis-label"
                        >
                          {tv.toFixed(0)}%
                        </text>
                      </g>
                    ))}
                    {yearlyData.map((row, idx) => {
                      const cx = padL + slotW * (idx + 0.5);
                      const vals: Array<{ val: number; cls: string; offset: number }> = [
                        { val: row.bh_ret_pct, cls: 'vibe-evo-svg-bar-muted', offset: -subW },
                        { val: row.v1_ret_pct, cls: 'vibe-evo-svg-bar-v1', offset: 0 },
                        { val: row.best_ret_pct, cls: 'vibe-evo-svg-bar-best', offset: subW },
                      ];
                      const splitTag =
                        row.split === 'vault' ? '金库' : row.split === 'val' ? '验证' : '训练';
                      return (
                        <g key={`yr-${row.year}`}>
                          {vals.map((item, j) => {
                            const yv = mapY(item.val);
                            const y = Math.min(yv, zeroY);
                            const bh = Math.max(Math.abs(yv - zeroY), 1.5);
                            return (
                              <rect
                                key={`yr-${row.year}-${j}`}
                                x={cx + item.offset - subW / 2}
                                y={y}
                                width={Math.max(subW - 1, 2)}
                                height={bh}
                                className={item.cls}
                              />
                            );
                          })}
                          <text
                            x={cx}
                            y={h - 17}
                            textAnchor="middle"
                            className="vibe-evo-svg-axis-label"
                          >
                            {String(row.year).slice(-2)}
                          </text>
                          <text
                            x={cx}
                            y={h - 5}
                            textAnchor="middle"
                            className="vibe-evo-svg-split-label"
                          >
                            {splitTag}
                          </text>
                        </g>
                      );
                    })}
                  </svg>
                );
              })()
            ) : (
              <p className="vibe-evo-empty-hint">暂无逐年收益对照数据。</p>
            )}
          </article>

          {/* Panel 4: 6-Card Typical Case Mini-Chart Wall */}
          <article className="vibe-evo-quad">
            <div className="vibe-evo-quad-head">
              <h3 className="vibe-evo-quad-title">4. 典型案例 6 宫格小走势墙</h3>
              <span className="vibe-evo-quad-sub">点击任意案例展开触发复盘</span>
            </div>

            {(activePilot.four_panel?.case_cards ?? []).length > 0 ? (
              <>
                <div className="vibe-evo-case-grid" data-evo-case-wall="">
                  {(activePilot.four_panel?.case_cards ?? []).slice(0, 6).map((card) => {
                    const isSelected = selectedCase?.id === card.id;
                    const badge = outcomeDisplay(card.outcome);
                    const spGeom = buildSparklineSvgGeometry(card.sparkline ?? []);
                    return (
                      <button
                        key={card.id}
                        type="button"
                        className={`vibe-evo-case-card${isSelected ? ' is-selected' : ''}`}
                        onClick={() => setSelectedCaseId(card.id)}
                      >
                        <div className="vibe-evo-case-top">
                          <span className="vibe-evo-case-title" data-tooltip={card.title}>
                            {card.title}
                          </span>
                          <Badge tone={badge.tone}>{badge.label}</Badge>
                        </div>
                        <span className="vibe-evo-case-date">
                          {card.start_date} ~ {card.end_date}
                        </span>
                        <svg
                          className="vibe-evo-svg"
                          viewBox={`0 0 ${spGeom.width} ${spGeom.height}`}
                          aria-hidden="true"
                        >
                          {spGeom.points && (
                            <polyline
                              points={spGeom.points}
                              className="vibe-evo-svg-line is-price"
                            />
                          )}
                        </svg>
                        <div className="vibe-evo-case-metrics">
                          <span className="vibe-evo-tone-muted">
                            分 {card.score !== null ? card.score.toFixed(0) : '--'}
                          </span>
                          <span className={toneClassForValue(card.fwd_ret_pct)}>
                            {formatPctPoint(card.fwd_ret_pct, true)}
                          </span>
                        </div>
                      </button>
                    );
                  })}
                </div>
                {selectedCase && (
                  <div className="vibe-evo-case-detail">
                    <strong>{selectedCase.title}</strong>（{selectedCase.start_date} ~{' '}
                    {selectedCase.end_date}，触发分{' '}
                    {selectedCase.score !== null ? selectedCase.score.toFixed(1) : '--'}，后向收益{' '}
                    {formatPctPoint(selectedCase.fwd_ret_pct, true)}）：{selectedCase.summary}
                  </div>
                )}
              </>
            ) : (
              <p className="vibe-evo-empty-hint">暂无典型案例卡片。</p>
            )}
          </article>
        </div>
      )}

      {/* Tab 3: Red-Team Diagnosis & Wave Drilldown */}
      {activeTab === 'redteam' && (
        <div className="vibe-evo-section" data-evo-tab-redteam="">
          <div className="vibe-evo-section-head">
            <div>
              <h3 className="vibe-evo-section-title">验证期红队诊断与 V2/V3 因果假设</h3>
              <p className="vibe-evo-section-note">
                仅基于验证期及之前 T-1 可得特征定位 V1 基准最大回撤波段，严禁偷看锁死金库年。
              </p>
            </div>
          </div>

          {(activePilot.redteam_critiques ?? []).length > 0 ? (
            <div className="vibe-evo-critique-list">
              {(activePilot.redteam_critiques ?? []).map((item, idx) => {
                const norm = normalizeRedTeamCritique(item);
                return (
                  <article key={item.id ?? `critique-${idx}`} className="vibe-evo-critique-item">
                    <div className="vibe-evo-critique-head">
                      <h4 className="vibe-evo-critique-title">
                        {item.title || `验证期缺陷诊断 #${idx + 1}`}
                      </h4>
                      <span className="vibe-evo-quad-sub">
                        {norm.dateLabel}
                        {norm.impactPct !== null
                          ? ` · 影响 ${formatPctPoint(norm.impactPct, true)}`
                          : ''}
                        {norm.v1Action ? ` · V1 ${norm.v1Action}` : ''}
                        {norm.addressedBy ? ` · 对应 ${norm.addressedBy}` : ''}
                      </span>
                    </div>
                    {(item.diagnosis || item.summary) && (
                      <p className="vibe-evo-critique-body">{item.diagnosis || item.summary}</p>
                    )}
                    {norm.pitEvidenceText && (
                      <p className="vibe-evo-critique-body">
                        <strong>PIT 证据：</strong>
                        {norm.pitEvidenceText}
                      </p>
                    )}
                    {norm.pitEvidenceFactors.length > 0 && (
                      <div className="vibe-evo-stat-inline">
                        <strong>PIT 证据：</strong>
                        {norm.pitEvidenceFactors.map((pf, pfIdx) => (
                          <span key={`crit-pf-${idx}-${pfIdx}`}>
                            {pf.name}{' '}
                            <span className="vibe-evo-stat-num">
                              {typeof pf.value === 'number'
                                ? formatNum(pf.value, 2, false)
                                : String(pf.value)}
                            </span>
                            {pf.contrib !== undefined && pf.contrib !== null
                              ? ` (${typeof pf.contrib === 'number' ? formatNum(pf.contrib, 2, true) : String(pf.contrib)})`
                              : ''}
                          </span>
                        ))}
                      </div>
                    )}
                    {norm.hypothesisText && (
                      <p className="vibe-evo-critique-body">
                        <strong>进化假设：</strong>
                        {norm.hypothesisText}
                      </p>
                    )}
                  </article>
                );
              })}
            </div>
          ) : (
            <p className="vibe-evo-empty-hint">暂无红队诊断记录。</p>
          )}

          <div className="vibe-evo-section-head">
            <div>
              <h3 className="vibe-evo-section-title">关键择时拐点穿透（timing_waves）</h3>
              <p className="vibe-evo-section-note">
                点击任一拐点查看当日 T-1 PIT 因子拆解、红队复盘笔记，或一键送入 FinGPT 追问。
              </p>
            </div>
          </div>

          {(activePilot.timing_waves ?? []).length > 0 ? (
            <div className="vibe-evo-wave-layout">
              <div className="vibe-evo-wave-list" role="listbox" aria-label="关键择时拐点列表">
                {(activePilot.timing_waves ?? []).map((wave) => {
                  const isSelected = selectedWave?.wave_id === wave.wave_id;
                  return (
                    <button
                      key={wave.wave_id}
                      type="button"
                      role="option"
                      aria-selected={isSelected}
                      className={`vibe-evo-wave-row${isSelected ? ' is-selected' : ''}`}
                      onClick={() => setSelectedWaveId(wave.wave_id)}
                    >
                      <div className="vibe-evo-wave-row-top">
                        <span className="vibe-evo-wave-dates">
                          {wave.start_date} ~ {wave.end_date}
                        </span>
                        <span className="vibe-evo-quad-sub">
                          {wave.phase} · 分 {wave.score !== null ? wave.score.toFixed(1) : '--'}
                        </span>
                      </div>
                      <div className="vibe-evo-wave-actions">
                        <span>V1：{wave.v1_action}</span>
                        <span>最优：{wave.best_action}</span>
                      </div>
                    </button>
                  );
                })}
              </div>

              {selectedWave && (
                <div className="vibe-evo-wave-inspector" data-evo-wave-inspector="">
                  <div className="vibe-evo-inspector-head">
                    <div>
                      <h4 className="vibe-evo-inspector-title">
                        {selectedWave.start_date} ~ {selectedWave.end_date} · {selectedWave.phase}
                      </h4>
                      <span className="vibe-evo-quad-sub">
                        触发分 {selectedWave.score !== null ? selectedWave.score.toFixed(1) : '--'}{' '}
                        · V1 {selectedWave.v1_action} → 最优 {selectedWave.best_action}
                      </span>
                    </div>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => handleAskWaveInFinGPT(selectedWave)}
                    >
                      <ShellIcon name="chat" className="ui-icon" />
                      在 FinGPT 追问
                    </Button>
                  </div>

                  {selectedWave.redteam_note && (
                    <p className="vibe-evo-redteam-note">{selectedWave.redteam_note}</p>
                  )}

                  <div className="vibe-evo-table-scroll">
                    <table className="vibe-evo-table">
                      <thead>
                        <tr>
                          <th>PIT 因子（T-1）</th>
                          <th className="is-num">观测值</th>
                          <th className="is-num">分数贡献</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(selectedWave.pit_factors ?? []).length > 0 ? (
                          selectedWave.pit_factors.map((pf, idx) => (
                            <tr key={`${selectedWave.wave_id}-pf-${idx}`}>
                              <td>{pf.name}</td>
                              <td className="is-num">
                                {typeof pf.value === 'number'
                                  ? formatNum(pf.value, 2, false)
                                  : String(pf.value)}
                              </td>
                              <td className="is-num">
                                {typeof pf.contrib === 'number'
                                  ? formatNum(pf.contrib, 2, true)
                                  : pf.contrib ?? '--'}
                              </td>
                            </tr>
                          ))
                        ) : (
                          <tr>
                            <td colSpan={3} className="vibe-evo-tone-muted">
                              该波段暂无明细因子拆解。
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <p className="vibe-evo-empty-hint">暂无关键择时波段记录。</p>
          )}
        </div>
      )}
    </section>
  );
}

export default EvolutionLabPanel;
