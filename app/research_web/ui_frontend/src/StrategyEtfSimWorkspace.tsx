import { memo, useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import './styles/strategy-workspace.css';

type AnyRow = Record<string, any>;

export type StrategyEtfSimMode = 'static' | 'regime_dynamic';

export interface StrategyEtfRegimeAssets {
  equity: string;
  bond: string;
  gold: string;
  cash: string;
}

export interface StrategyRegimeBucketWeights {
  equity: number;
  bond: number;
  gold: number;
  cash: number;
}

export type StrategyRegimeWeightsMatrix = Record<string, StrategyRegimeBucketWeights>;

export interface StrategyEtfSimHoldingDraft {
  symbol: string;
  name?: string;
  weight_pct: number;
}

export interface StrategyEtfSimDraft {
  name?: string;
  holdings: StrategyEtfSimHoldingDraft[];
}

export interface StrategyEtfSimRunPayload {
  mode?: StrategyEtfSimMode;
  holdings?: Array<{ symbol: string; weight_pct: number }>;
  regime_profile?: 'aggressive' | 'balanced';
  regime_assets?: StrategyEtfRegimeAssets;
  regime_weights_override?: StrategyRegimeWeightsMatrix;
  lookback?: string;
  start_date?: string;
  end_date?: string;
  rebalance_freq: string;
  benchmark: string;
  fee_bps: number;
}

export interface StrategyEtfSimWorkspaceProps {
  loading?: boolean;
  running?: boolean;
  creatingDraft?: boolean;
  error?: string;
  universe?: any | null;
  result?: any | null;
  overview?: any | null;
  alerts?: any | null;
  macroMultiAsset?: any[];
  initialDraft?: StrategyEtfSimDraft | null;
  onRunBacktest?: (payload: StrategyEtfSimRunPayload) => Promise<any> | void;
  onRefreshUniverse?: () => void;
  onCreateReportDraft?: (options?: {
    title?: string;
    profile?: 'aggressive' | 'balanced';
    etf_backtest_snapshot?: any;
  }) => Promise<any> | void;
  onOpenAsset?: (symbol: string) => void;
}

interface SavedEtfPlan {
  id: string;
  name: string;
  savedAt: string;
  holdings: StrategyEtfSimHoldingDraft[];
  rebalance_freq: string;
  benchmark: string;
  fee_bps: number;
  effectiveRange: string;
  metrics: {
    total_return_pct: number | null;
    cagr_pct: number | null;
    sharpe: number | null;
    calmar: number | null;
    max_drawdown_pct: number | null;
    excess_return_pct: number | null;
  };
}

const NOOP = () => {};
const SAVED_PLANS_KEY = 'rwb_strategy_etf_saved_plans_v1';
const MAX_SAVED_PLANS = 3;

const DEFAULT_HOLDINGS: StrategyEtfSimHoldingDraft[] = [
  { symbol: '510300.SH', name: '沪深300ETF', weight_pct: 35 },
  { symbol: '511260.SH', name: '十年国债ETF', weight_pct: 37 },
  { symbol: '518880.SH', name: '黄金ETF', weight_pct: 19 },
  { symbol: 'CASH_CN', name: '现金(中债1Y)', weight_pct: 9 },
];

const CANONICAL_REGIMES = [
  { key: 'bull_main_wave', label: '主升浪' },
  { key: 'rebound_rotation', label: '反弹轮动' },
  { key: 'range_chop', label: '震荡轮动' },
  { key: 'bubble_overheat', label: '过热泡沫' },
  { key: 'bear_defensive', label: '熊市防御' },
] as const;

const REGIME_LABELS: Record<string, string> = {
  bull_main_wave: '主升浪',
  rebound_rotation: '反弹轮动',
  range_chop: '震荡轮动',
  bubble_overheat: '过热泡沫',
  bear_defensive: '熊市防御',
};

const DEFAULT_REGIME_ASSETS: StrategyEtfRegimeAssets = {
  equity: '510300.SH',
  bond: '511260.SH',
  gold: '518880.SH',
  cash: 'CASH_CN',
};

const REGIME_BUCKET_OPTIONS: Record<keyof StrategyEtfRegimeAssets, ReadonlyArray<{ value: string; label: string }>> = {
  equity: [
    { value: '510300.SH', label: '沪深300ETF (510300.SH)' },
    { value: '510500.SH', label: '中证500ETF (510500.SH)' },
    { value: '512100.SH', label: '中证1000ETF (512100.SH)' },
    { value: '159915.SZ', label: '创业板ETF (159915.SZ)' },
    { value: '510880.SH', label: '红利ETF (510880.SH)' },
    { value: '513100.SH', label: '纳指ETF (513100.SH)' },
    { value: '513180.SH', label: '恒生科技ETF (513180.SH)' },
  ],
  bond: [
    { value: '511260.SH', label: '十年国债ETF (511260.SH)' },
    { value: '511090.SH', label: '30年国债ETF (511090.SH)' },
    { value: '511010.SH', label: '国债ETF (511010.SH)' },
    { value: '511380.SH', label: '可转债ETF (511380.SH)' },
  ],
  gold: [
    { value: '518880.SH', label: '黄金ETF (518880.SH)' },
    { value: '159934.SZ', label: '易方达黄金ETF (159934.SZ)' },
    { value: '518800.SH', label: '国泰黄金ETF (518800.SH)' },
  ],
  cash: [
    { value: 'CASH_CN', label: '现金(中债1Y) (CASH_CN)' },
    { value: '511360.SH', label: '短融ETF (511360.SH)' },
    { value: '511880.SH', label: '银华日利 (511880.SH)' },
    { value: '511990.SH', label: '华宝添益 (511990.SH)' },
  ],
};

const DEFAULT_REGIME_MATRICES: Record<'aggressive' | 'balanced', StrategyRegimeWeightsMatrix> = {
  aggressive: {
    bull_main_wave: { equity: 85, bond: 5, gold: 5, cash: 5 },
    rebound_rotation: { equity: 70, bond: 12, gold: 10, cash: 8 },
    range_chop: { equity: 40, bond: 32, gold: 18, cash: 10 },
    bubble_overheat: { equity: 20, bond: 40, gold: 25, cash: 15 },
    bear_defensive: { equity: 10, bond: 48, gold: 27, cash: 15 },
  },
  balanced: {
    bull_main_wave: { equity: 65, bond: 18, gold: 10, cash: 7 },
    rebound_rotation: { equity: 52, bond: 25, gold: 13, cash: 10 },
    range_chop: { equity: 30, bond: 38, gold: 20, cash: 12 },
    bubble_overheat: { equity: 15, bond: 45, gold: 25, cash: 15 },
    bear_defensive: { equity: 5, bond: 50, gold: 28, cash: 17 },
  },
};

function cloneMatrix(profile: 'aggressive' | 'balanced'): StrategyRegimeWeightsMatrix {
  const src = DEFAULT_REGIME_MATRICES[profile];
  const out: StrategyRegimeWeightsMatrix = {};
  for (const r of CANONICAL_REGIMES) {
    out[r.key] = { ...src[r.key] };
  }
  return out;
}

function regimeDisplayLabel(code?: string | null): string {
  const raw = String(code || '').trim();
  if (!raw) return '--';
  return REGIME_LABELS[raw] ? `${REGIME_LABELS[raw]} (${raw})` : raw;
}

const BENCHMARK_OPTIONS = [
  { value: '000300.SH', label: '沪深300 (000300.SH)' },
  { value: '000905.SH', label: '中证500 (000905.SH)' },
  { value: '000852.SH', label: '中证1000 (000852.SH)' },
  { value: '399006.SZ', label: '创业板指 (399006.SZ)' },
  { value: '60_40_CN', label: '股债60/40基准 (60_40_CN)' },
] as const;

const WARNING_LABELS: Record<string, string> = {
  unadjusted_raw_price_only: '仅使用原始未复权收盘价',
  suspected_unadjusted_split: '检测到疑似未复权拆分跳空',
  known_unadjusted_split: '已知存在历史未复权拆分（缺少复权因子）',
  money_market_off_price_yield: '货币ETF收益通过场外派息体现，净价波动平缓',
  nav_tr_stitched: '已采用 NAV 累计净值重建总回报并拼接最新日线',
  benchmark_60_40_fallback_to_000300: '股债 60/40 基准数据不足，已回退为沪深300',
  missing_bars: '缺少历史日线数据',
  missing_bond_daily_raw: '缺少国债收益率表（bond_daily_raw）',
  missing_bars_daily_raw: '缺少 ETF 日线表（bars_daily_raw）',
  market_regime_daily_missing_defaulted_range_chop: '缺少市场土壤历史表，动态择时已默认使用震荡轮动状态',
};

const BACKTEST_UNAVAILABLE_REASONS: Record<string, string> = {
  pit_lake_not_found: '未检测到本地 PIT 研究湖，无法运行组合回测。',
  pit_lake_read_error: '读取 PIT 研究湖数据时出现错误，请稍后重试。',
  insufficient_holding_data: '部分标的缺少足够的历史日线数据，无法计算组合收益。',
  insufficient_overlap_dates: '所选标的的共同交易日不足 2 天，无法对齐回测区间。',
  insufficient_window_dates: '指定时间窗口内共同交易日不足 2 天，请放宽回测区间或切换为「全样本」。',
};

function toNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function fmtNum(val: unknown, digits = 2, signed = false): string {
  const n = toNum(val);
  if (n === null) return '--';
  const prefix = signed && n > 0 ? '+' : '';
  return `${prefix}${n.toFixed(digits)}`;
}

function fmtPct(val: unknown, digits = 2, signed = true): string {
  const n = toNum(val);
  if (n === null) return '--';
  const prefix = signed && n > 0 ? '+' : '';
  return `${prefix}${n.toFixed(digits)}%`;
}

function pctToneClass(v: unknown): string {
  const n = toNum(v);
  if (n === null || n === 0) return 'rwb-strat-num';
  return n > 0 ? 'rwb-strat-num rwb-strat-pos' : 'rwb-strat-num rwb-strat-neg';
}

function returnTierMeta(tier?: string | null): { tone: Tone; label: string } {
  const t = String(tier || '').toLowerCase();
  if (t === 'adj_qfq') return { tone: 'success', label: '复权总回报' };
  if (t === 'nav_tr' || t === 'adj_tr') return { tone: 'success', label: 'NAV总回报' };
  if (t === 'cash_1y') return { tone: 'info', label: '现金1Y' };
  if (t === 'raw_close') return { tone: 'warning', label: '原始收盘价' };
  return { tone: 'neutral', label: tier || '--' };
}

function formatWarningText(code: string): string {
  const raw = String(code || '').trim();
  if (!raw) return '';
  if (WARNING_LABELS[raw]) return WARNING_LABELS[raw];
  if (raw.startsWith('window_clamped_to_inception:')) {
    const rest = raw.slice('window_clamped_to_inception:'.length);
    const [sym, dt] = rest.split('@');
    return `回测起点受限于 ${sym || '--'} 上市日（已对齐至 ${dt || '--'}）`;
  }
  if (raw.startsWith('missing_bars:')) {
    return `${raw.slice('missing_bars:'.length)} 缺少日线数据`;
  }
  const colonIdx = raw.indexOf(':');
  if (colonIdx > 0) {
    const sym = raw.slice(0, colonIdx);
    const reason = raw.slice(colonIdx + 1);
    const label = WARNING_LABELS[reason];
    if (label) return `${sym}：${label}`;
  }
  return raw;
}

function normalizeWeightsTo100(list: StrategyEtfSimHoldingDraft[]): StrategyEtfSimHoldingDraft[] {
  const filtered = list.filter((item) => item.symbol.trim());
  if (!filtered.length) return [];
  const total = filtered.reduce((acc, item) => acc + Math.max(0, Number(item.weight_pct) || 0), 0);
  if (total <= 0) {
    const eq = Number((100 / filtered.length).toFixed(1));
    return filtered.map((item, idx) => ({
      ...item,
      weight_pct:
        idx === filtered.length - 1
          ? Number((100 - eq * (filtered.length - 1)).toFixed(1))
          : eq,
    }));
  }
  const scaled = filtered.map((item) => ({
    ...item,
    weight_pct: Number(((Math.max(0, Number(item.weight_pct) || 0) / total) * 100).toFixed(1)),
  }));
  const roundedSum = scaled.reduce((acc, item) => acc + item.weight_pct, 0);
  const diff = Number((100 - roundedSum).toFixed(1));
  if (scaled.length && Math.abs(diff) >= 0.05) {
    scaled[0].weight_pct = Number(Math.max(0.1, scaled[0].weight_pct + diff).toFixed(1));
  }
  return scaled;
}

function mapGsMultiAssetToHoldings(
  multiRows: AnyRow[],
  universeBySym: Map<string, AnyRow>,
): StrategyEtfSimHoldingDraft[] {
  const rows = (Array.isArray(multiRows) ? multiRows : []).filter((r) => r && r.category !== 'strategy');
  if (!rows.length) return [];

  const buckets = new Map<string, { symbol: string; name: string; weight: number }>();

  const addBucket = (symbol: string, name: string, weight: number) => {
    if (weight <= 0) return;
    const prev = buckets.get(symbol);
    if (prev) {
      prev.weight += weight;
    } else {
      buckets.set(symbol, {
        symbol,
        name: universeBySym.get(symbol)?.name || name,
        weight,
      });
    }
  };

  for (const r of rows) {
    const rawW = toNum(r.weight);
    if (rawW === null || rawW <= 0) continue;
    const wPct = rawW <= 1.0001 ? rawW * 100 : rawW;
    const rawCode = String(r.code || r.symbol || '').trim().toUpperCase();
    if (rawCode && universeBySym.has(rawCode)) {
      addBucket(rawCode, String(r.display_name || rawCode), wPct);
      continue;
    }
    const text = `${r.entity_key || ''} ${r.display_name || ''} ${r.category || ''}`.toLowerCase();
    if (/恒生科技|hstech/.test(text)) addBucket('513180.SH', '恒生科技指数ETF', wPct);
    else if (/港股|恒生|hsi/.test(text)) addBucket('159920.SZ', '恒生ETF', wPct);
    else if (/纳指|纳斯达克|nasdaq/.test(text)) addBucket('513100.SH', '纳指ETF', wPct);
    else if (/标普|美股|spx|us/.test(text)) addBucket('513500.SH', '标普500ETF', wPct);
    else if (/日经|日股|nikkei/.test(text)) addBucket('513520.SH', '日经ETF', wPct);
    else if (/可转债|转债/.test(text)) addBucket('511380.SH', '可转债ETF', wPct);
    else if (/30年|超长债/.test(text)) addBucket('511090.SH', '30年国债ETF', wPct);
    else if (/国债|长债|固收|利率债|bond/.test(text)) addBucket('511260.SH', '十年国债ETF', wPct);
    else if (/黄金|gold|xau/.test(text)) addBucket('518880.SH', '黄金ETF', wPct);
    else if (/商品|能源|原油|有色|commodity/.test(text)) addBucket('159981.SZ', '能源化工ETF', wPct);
    else if (/现金|货基|短债|cash|短融/.test(text)) addBucket('CASH_CN', '现金(中债1Y)', wPct);
    else if (/红利|高股息|dividend/.test(text)) addBucket('510880.SH', '红利ETF', wPct);
    else if (/中证1000|小盘/.test(text)) addBucket('512100.SH', '中证1000ETF', wPct);
    else if (/中证500|中盘/.test(text)) addBucket('510500.SH', '中证500ETF', wPct);
    else if (/创业板|成长/.test(text)) addBucket('159915.SZ', '创业板ETF', wPct);
    else addBucket('510300.SH', '沪深300ETF', wPct);
  }

  const sorted = [...buckets.values()]
    .sort((a, b) => b.weight - a.weight)
    .slice(0, 8)
    .map((b) => ({ symbol: b.symbol, name: b.name, weight_pct: b.weight }));

  return normalizeWeightsTo100(sorted);
}

function readSavedPlans(): SavedEtfPlan[] {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return [];
    const raw = window.localStorage.getItem(SAVED_PLANS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.slice(0, MAX_SAVED_PLANS) : [];
  } catch {
    return [];
  }
}

function writeSavedPlans(plans: SavedEtfPlan[]): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return;
    window.localStorage.setItem(SAVED_PLANS_KEY, JSON.stringify(plans.slice(0, MAX_SAVED_PLANS)));
  } catch {
    // Ignore storage quota errors silently
  }
}

const DualTrackBacktestChart = memo(function DualTrackBacktestChart({
  curve,
  benchmarkLabel,
}: {
  curve: AnyRow[];
  benchmarkLabel: string;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const points = useMemo(
    () =>
      (Array.isArray(curve) ? curve : [])
        .map((p) => ({
          date: String(p?.date || ''),
          pNav: toNum(p?.portfolio_nav),
          bNav: toNum(p?.benchmark_nav),
          dd: toNum(p?.drawdown_pct) ?? 0,
        }))
        .filter((p): p is { date: string; pNav: number; bNav: number | null; dd: number } => p.pNav !== null),
    [curve],
  );

  if (points.length < 2) {
    return <div className="rwb-strat-chart-empty">暂无净值与回撤曲线数据</div>;
  }

  const w = 680;
  const navH = 140;
  const ddH = 68;
  const padY = 10;

  const navVals: number[] = [];
  for (const p of points) {
    navVals.push(p.pNav);
    if (p.bNav !== null) navVals.push(p.bNav);
  }
  const navLo = Math.min(...navVals, 1);
  const navHi = Math.max(...navVals, 1);
  const navSpan = Math.max(navHi - navLo, 0.02);

  const ddLo = Math.min(...points.map((p) => p.dd), -1);
  const ddSpan = Math.max(Math.abs(ddLo), 1);

  const xAt = (i: number) => (i / (points.length - 1)) * w;
  const yNav = (v: number) => padY + (1 - (v - navLo) / navSpan) * (navH - padY * 2);
  const yDd = (v: number) => padY + (Math.abs(Math.min(0, v)) / ddSpan) * (ddH - padY * 2);

  const pLine = points.map((p, i) => `${xAt(i).toFixed(1)},${yNav(p.pNav).toFixed(1)}`).join(' ');
  const pArea = `0,${(navH - padY).toFixed(1)} ${pLine} ${w},${(navH - padY).toFixed(1)}`;
  const bLine = points
    .map((p, i) => (p.bNav !== null ? `${xAt(i).toFixed(1)},${yNav(p.bNav).toFixed(1)}` : null))
    .filter(Boolean)
    .join(' ');
  const ddLine = points.map((p, i) => `${xAt(i).toFixed(1)},${yDd(p.dd).toFixed(1)}`).join(' ');
  const ddArea = `0,${padY.toFixed(1)} ${ddLine} ${w},${padY.toFixed(1)}`;

  const pctLeft = hoverIdx !== null ? (hoverIdx / Math.max(1, points.length - 1)) * 100 : 0;
  const hovered = hoverIdx !== null ? points[hoverIdx] : null;

  const handleMove = (ev: React.MouseEvent<HTMLDivElement>) => {
    const rect = ev.currentTarget.getBoundingClientRect();
    if (!rect.width) return;
    const rel = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    setHoverIdx(Math.round(rel * (points.length - 1)));
  };

  return (
    <div className="rwb-strat-dual-chart">
      <div className="rwb-strat-dual-legend">
        <span className="rwb-strat-legend-item">
          <span className="rwb-strat-swatch equity" />
          组合净值
        </span>
        <span className="rwb-strat-legend-item">
          <span className="rwb-strat-swatch cash" />
          {benchmarkLabel}
        </span>
        <span className="rwb-strat-legend-item">
          <span className="rwb-strat-swatch rwb-strat-swatch-dd" />
          组合回撤 %
        </span>
      </div>

      <div
        className="rwb-strat-dual-interactive"
        onMouseMove={handleMove}
        onMouseLeave={() => setHoverIdx(null)}
      >
        {/* Track 1: NAV vs Benchmark */}
        <div className="rwb-strat-nav-canvas">
          <svg
            className="rwb-strat-spark tone-accent"
            viewBox={`0 0 ${w} ${navH}`}
            preserveAspectRatio="none"
            role="img"
            aria-label="组合与基准净值走势"
          >
            <line
              className="rwb-strat-spark-ref"
              x1={0}
              y1={yNav(1).toFixed(1)}
              x2={w}
              y2={yNav(1).toFixed(1)}
              vectorEffect="non-scaling-stroke"
            />
            <polygon className="rwb-strat-spark-area" points={pArea} />
            {bLine ? (
              <polyline
                className="rwb-strat-bench-line"
                points={bLine}
                fill="none"
                vectorEffect="non-scaling-stroke"
              />
            ) : null}
            <polyline className="rwb-strat-spark-line" points={pLine} fill="none" vectorEffect="non-scaling-stroke" />
          </svg>
        </div>

        {/* Track 2: Drawdown Area */}
        <div className="rwb-strat-dd-canvas">
          <svg
            className="rwb-strat-spark rwb-strat-dd-svg"
            viewBox={`0 0 ${w} ${ddH}`}
            preserveAspectRatio="none"
            role="img"
            aria-label="组合动态回撤曲线"
          >
            <line
              className="rwb-strat-spark-ref"
              x1={0}
              y1={padY.toFixed(1)}
              x2={w}
              y2={padY.toFixed(1)}
              vectorEffect="non-scaling-stroke"
            />
            <polygon className="rwb-strat-dd-area" points={ddArea} />
            <polyline className="rwb-strat-dd-line" points={ddLine} fill="none" vectorEffect="non-scaling-stroke" />
          </svg>
        </div>

        {hovered ? (
          <>
            <div className="rwb-strat-crosshair" style={{ left: `${pctLeft.toFixed(2)}%` }} />
            <div
              className={`rwb-strat-tooltip${pctLeft > 62 ? ' is-left' : ''}`}
              style={{ left: `${Math.min(96, Math.max(4, pctLeft)).toFixed(2)}%` }}
            >
              <div className="rwb-strat-tip-date rwb-strat-num">{hovered.date}</div>
              <div className="rwb-strat-tip-row">
                <span>组合净值</span>
                <strong className="rwb-strat-num">{hovered.pNav.toFixed(3)}</strong>
              </div>
              {hovered.bNav !== null ? (
                <div className="rwb-strat-tip-row">
                  <span>基准净值</span>
                  <strong className="rwb-strat-num">{hovered.bNav.toFixed(3)}</strong>
                </div>
              ) : null}
              <div className="rwb-strat-tip-row">
                <span>动态回撤</span>
                <strong className="rwb-strat-num rwb-strat-danger">{hovered.dd.toFixed(2)}%</strong>
              </div>
            </div>
          </>
        ) : null}
      </div>

      <div className="rwb-strat-chart-xaxis rwb-strat-num">
        <span>{points[0].date}</span>
        <span>最小回撤 {ddLo.toFixed(1)}%</span>
        <span>{points[points.length - 1].date}</span>
      </div>
    </div>
  );
});

export function StrategyEtfSimWorkspace({
  loading = false,
  running = false,
  creatingDraft = false,
  error = '',
  universe = null,
  result = null,
  overview = null,
  macroMultiAsset = [],
  initialDraft = null,
  onRunBacktest,
  onRefreshUniverse = NOOP,
  onCreateReportDraft,
  onOpenAsset,
}: StrategyEtfSimWorkspaceProps) {
  const [simMode, setSimMode] = useState<StrategyEtfSimMode>('static');
  const [regimeProfile, setRegimeProfile] = useState<'aggressive' | 'balanced'>('aggressive');
  const [regimeAssets, setRegimeAssets] = useState<StrategyEtfRegimeAssets>(DEFAULT_REGIME_ASSETS);
  const [regimeMatrix, setRegimeMatrix] = useState<StrategyRegimeWeightsMatrix>(() => cloneMatrix('aggressive'));
  const [isMatrixCustomized, setIsMatrixCustomized] = useState(false);
  const [draftPending, setDraftPending] = useState(false);

  const [planName, setPlanName] = useState('PIT 当前配置模拟');
  const [holdings, setHoldings] = useState<StrategyEtfSimHoldingDraft[]>(DEFAULT_HOLDINGS);
  const [etfSearch, setEtfSearch] = useState('');
  const [lookback, setLookback] = useState<'1Y' | '3Y' | '5Y' | 'MAX' | 'CUSTOM'>('5Y');
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [rebalanceFreq, setRebalanceFreq] = useState<'monthly' | 'quarterly' | 'none'>('quarterly');
  const [benchmark, setBenchmark] = useState<string>('000300.SH');
  const [feeBps, setFeeBps] = useState<string>('5');
  const [savedPlans, setSavedPlans] = useState<SavedEtfPlan[]>(() => readSavedPlans());
  const [localError, setLocalError] = useState('');

  const universeItems: AnyRow[] = useMemo(() => {
    if (Array.isArray(universe?.items)) return universe.items;
    if (Array.isArray(universe?.etfs)) return universe.etfs;
    if (Array.isArray(universe)) return universe;
    return [];
  }, [universe]);

  const universeBySym = useMemo(() => {
    const map = new Map<string, AnyRow>();
    for (const item of universeItems) {
      const sym = String(item?.symbol || '').trim().toUpperCase();
      if (sym) map.set(sym, item);
    }
    return map;
  }, [universeItems]);

  // Apply incoming draft when jumping from StrategyMacroWorkspace
  useEffect(() => {
    if (!initialDraft || !Array.isArray(initialDraft.holdings) || initialDraft.holdings.length < 2) return;
    setHoldings(normalizeWeightsTo100(initialDraft.holdings.slice(0, 8)));
    if (initialDraft.name) setPlanName(initialDraft.name);
    setLocalError('');
  }, [initialDraft]);

  const weightSum = useMemo(
    () => Number(holdings.reduce((acc, h) => acc + (Number(h.weight_pct) || 0), 0).toFixed(1)),
    [holdings],
  );
  const weightSumValid = Math.abs(weightSum - 100) <= 0.15;
  const holdingsValid = holdings.length >= 2 && holdings.length <= 8 && holdings.every((h) => Number(h.weight_pct) > 0);

  const matrixRowSums = useMemo(() => {
    const out: Record<string, number> = {};
    for (const r of CANONICAL_REGIMES) {
      const row = regimeMatrix[r.key] || DEFAULT_REGIME_MATRICES[regimeProfile][r.key];
      out[r.key] = Number(
        ((Number(row.equity) || 0) + (Number(row.bond) || 0) + (Number(row.gold) || 0) + (Number(row.cash) || 0)).toFixed(1),
      );
    }
    return out;
  }, [regimeMatrix, regimeProfile]);

  const matrixAllValid = useMemo(
    () => CANONICAL_REGIMES.every((r) => Math.abs((matrixRowSums[r.key] ?? 0) - 100) <= 0.1),
    [matrixRowSums],
  );

  const handleRegimeProfileChange = (next: 'aggressive' | 'balanced') => {
    setRegimeProfile(next);
    setRegimeMatrix(cloneMatrix(next));
    setIsMatrixCustomized(false);
    setLocalError('');
  };

  const handleMatrixCellChange = (
    regimeKey: string,
    bucket: keyof StrategyRegimeBucketWeights,
    rawVal: string,
  ) => {
    const parsed = rawVal === '' ? 0 : Math.max(0, Math.min(100, Number(rawVal)));
    setRegimeMatrix((prev) => ({
      ...prev,
      [regimeKey]: {
        ...(prev[regimeKey] || DEFAULT_REGIME_MATRICES[regimeProfile][regimeKey]),
        [bucket]: Number.isFinite(parsed) ? parsed : 0,
      },
    }));
    setIsMatrixCustomized(true);
  };

  const handleResetMatrix = () => {
    setRegimeMatrix(cloneMatrix(regimeProfile));
    setIsMatrixCustomized(false);
    setLocalError('');
  };

  const handleCreateWeeklyDraft = async () => {
    if (!onCreateReportDraft || !result?.available) return;
    setDraftPending(true);
    try {
      await onCreateReportDraft({
        profile: simMode === 'regime_dynamic' ? regimeProfile : (overview?.profile === 'balanced' ? 'balanced' : 'aggressive'),
        etf_backtest_snapshot: result,
      });
    } catch (err: any) {
      notifyToast(String(err?.message || '生成周报草稿失败'), { tone: 'error' });
    } finally {
      setDraftPending(false);
    }
  };

  const searchCandidates = useMemo(() => {
    const existing = new Set(holdings.map((h) => h.symbol.toUpperCase()));
    const q = etfSearch.trim().toLowerCase();
    const filtered = universeItems.filter((item) => {
      const sym = String(item?.symbol || '').toUpperCase();
      if (!sym || existing.has(sym)) return false;
      if (!q) return true;
      const hay = `${sym} ${item?.name || ''} ${item?.category || ''}`.toLowerCase();
      return hay.includes(q);
    });
    return filtered.slice(0, 10);
  }, [universeItems, holdings, etfSearch]);

  const applyPitPreset = (cashSymbol: 'CASH_CN' | '511360.SH', label: string) => {
    const bar = overview?.allocation?.asset_bar;
    const eq = toNum(bar?.equity_pct) ?? 35;
    const bd = toNum(bar?.bond_pct) ?? 37;
    const gd = toNum(bar?.gold_pct) ?? 19;
    const cs = toNum(bar?.cash_pct) ?? 9;
    const raw: StrategyEtfSimHoldingDraft[] = [
      { symbol: '510300.SH', name: universeBySym.get('510300.SH')?.name || '沪深300ETF', weight_pct: eq },
      { symbol: '511260.SH', name: universeBySym.get('511260.SH')?.name || '十年国债ETF', weight_pct: bd },
      { symbol: '518880.SH', name: universeBySym.get('518880.SH')?.name || '黄金ETF', weight_pct: gd },
      {
        symbol: cashSymbol,
        name: universeBySym.get(cashSymbol)?.name || (cashSymbol === 'CASH_CN' ? '现金(中债1Y)' : '短融ETF'),
        weight_pct: cs,
      },
    ].filter((item) => item.weight_pct > 0);
    setHoldings(normalizeWeightsTo100(raw));
    setPlanName(label);
    setLocalError('');
  };

  const applyGsPreset = () => {
    const mapped = mapGsMultiAssetToHoldings(macroMultiAsset, universeBySym);
    if (mapped.length < 2) {
      notifyToast('当前未获取到足够的国盛多资产权重，已保留当前组合', { tone: 'warning' });
      return;
    }
    setHoldings(mapped);
    setPlanName('国盛多资产权重配置');
    setLocalError('');
  };

  const applyStaticPreset = (label: string, presetHoldings: StrategyEtfSimHoldingDraft[]) => {
    setHoldings(
      presetHoldings.map((h) => ({
        ...h,
        name: universeBySym.get(h.symbol)?.name || h.name,
      })),
    );
    setPlanName(label);
    setLocalError('');
  };

  const handleAddHolding = (symbol: string, name?: string) => {
    const norm = symbol.trim().toUpperCase();
    if (!norm) return;
    if (holdings.length >= 8) {
      notifyToast('组合最多支持 8 只 ETF 标的', { tone: 'warning' });
      return;
    }
    if (holdings.some((h) => h.symbol.toUpperCase() === norm)) {
      notifyToast(`${norm} 已在组合中`, { tone: 'info' });
      return;
    }
    const remaining = Math.max(5, Number((100 - weightSum).toFixed(1)));
    setHoldings((prev) => [
      ...prev,
      { symbol: norm, name: name || universeBySym.get(norm)?.name || norm, weight_pct: remaining },
    ]);
    setEtfSearch('');
  };

  const handleRemoveHolding = (symbol: string) => {
    if (holdings.length <= 2) {
      notifyToast('组合至少需要 2 只标的', { tone: 'warning' });
      return;
    }
    setHoldings((prev) => prev.filter((h) => h.symbol !== symbol));
  };

  const handleWeightChange = (symbol: string, nextVal: string) => {
    const parsed = nextVal === '' ? 0 : Math.max(0, Math.min(100, Number(nextVal)));
    setHoldings((prev) =>
      prev.map((h) => (h.symbol === symbol ? { ...h, weight_pct: Number.isFinite(parsed) ? parsed : 0 } : h)),
    );
  };

  const handleEqualize = () => {
    const eq = Number((100 / holdings.length).toFixed(1));
    setHoldings((prev) =>
      prev.map((h, idx) => ({
        ...h,
        weight_pct: idx === prev.length - 1 ? Number((100 - eq * (prev.length - 1)).toFixed(1)) : eq,
      })),
    );
  };

  const handleRun = async () => {
    setLocalError('');
    const fee = Math.max(0, Math.min(100, toNum(feeBps) ?? 5));
    let payload: StrategyEtfSimRunPayload;

    if (simMode === 'regime_dynamic') {
      if (!matrixAllValid) {
        setLocalError('五态土壤权重矩阵中存在行合计不等于 100% 的状态，请修正后再运行动态回测。');
        return;
      }
      payload = {
        mode: 'regime_dynamic',
        regime_profile: regimeProfile,
        regime_assets: { ...regimeAssets },
        ...(isMatrixCustomized ? { regime_weights_override: regimeMatrix } : {}),
        rebalance_freq: rebalanceFreq,
        benchmark,
        fee_bps: fee,
      };
    } else {
      if (!holdingsValid) {
        setLocalError('请保持 2–8 只标的且每只权重 > 0%。');
        return;
      }
      if (!weightSumValid) {
        setLocalError(`当前权重合计 ${weightSum.toFixed(1)}%，请点击「归一化至100%」后再运行回测。`);
        return;
      }
      payload = {
        mode: 'static',
        holdings: holdings.map((h) => ({ symbol: h.symbol, weight_pct: Number(h.weight_pct) })),
        rebalance_freq: rebalanceFreq,
        benchmark,
        fee_bps: fee,
      };
    }

    if (lookback === 'CUSTOM') {
      if (customStart && customEnd && customStart >= customEnd) {
        setLocalError('自定义回测起始日期必须早于截止日期。');
        return;
      }
      if (customStart) payload.start_date = customStart;
      if (customEnd) payload.end_date = customEnd;
    } else {
      payload.lookback = lookback;
    }
    try {
      await onRunBacktest?.(payload);
    } catch (err: any) {
      setLocalError(String(err?.message || '组合回测请求失败'));
    }
  };

  const handleSaveSnapshot = () => {
    if (!result?.metrics) return;
    const m = result.metrics;
    const isDynamicResult = result.mode === 'regime_dynamic';
    const snapshotHoldings: StrategyEtfSimHoldingDraft[] =
      isDynamicResult && Array.isArray(result.holding_contributions) && result.holding_contributions.length > 0
        ? result.holding_contributions.map((h: AnyRow) => ({
            symbol: String(h.symbol || ''),
            name: String(h.name || h.symbol || ''),
            weight_pct: Number(h.weight_pct) || 0,
          }))
        : holdings.map((h) => ({ ...h }));
    const snap: SavedEtfPlan = {
      id: `${Date.now()}`,
      name:
        planName.trim() ||
        (isDynamicResult
          ? `动态择时(${regimeProfile === 'balanced' ? '均衡' : '进攻'})`
          : `方案 ${savedPlans.length + 1}`),
      savedAt: new Date().toISOString().slice(0, 16).replace('T', ' '),
      holdings: snapshotHoldings,
      rebalance_freq: result.rebalance_freq || rebalanceFreq,
      benchmark: result.benchmark || benchmark,
      fee_bps: toNum(result.fee_bps) ?? (toNum(feeBps) ?? 5),
      effectiveRange: `${result.effective_start_date || '--'} ~ ${result.effective_end_date || '--'}`,
      metrics: {
        total_return_pct: toNum(m.total_return_pct),
        cagr_pct: toNum(m.cagr_pct),
        sharpe: toNum(m.sharpe),
        calmar: toNum(m.calmar),
        max_drawdown_pct: toNum(m.max_drawdown_pct),
        excess_return_pct: toNum(m.excess_return_pct),
      },
    };
    const next = [snap, ...savedPlans].slice(0, MAX_SAVED_PLANS);
    setSavedPlans(next);
    writeSavedPlans(next);
    notifyToast(`已保存对比方案「${snap.name}」（最多保留 ${MAX_SAVED_PLANS} 套）`, { tone: 'success' });
  };

  const handleDeleteSavedPlan = (id: string) => {
    const next = savedPlans.filter((p) => p.id !== id);
    setSavedPlans(next);
    writeSavedPlans(next);
  };

  const handleLoadSavedPlan = (plan: SavedEtfPlan) => {
    setPlanName(plan.name);
    setHoldings(plan.holdings.map((h) => ({ ...h })));
    setRebalanceFreq((plan.rebalance_freq as 'monthly' | 'quarterly' | 'none') || 'quarterly');
    setBenchmark(plan.benchmark || '000300.SH');
    setFeeBps(String(plan.fee_bps ?? 5));
    notifyToast(`已载入方案「${plan.name}」`, { tone: 'info' });
  };

  const lakeUnavailable = Boolean(universe && universe.available === false);
  const metrics = result?.metrics || null;
  const regimeSummary = result?.regime_summary || null;
  const staticComparison = regimeSummary?.static_comparison || null;
  const dataWarnings: string[] = Array.isArray(result?.data_warnings) ? result.data_warnings : [];
  const activeResultBenchmark = result?.benchmark || benchmark;
  const benchmarkLabel =
    BENCHMARK_OPTIONS.find((b) => b.value === activeResultBenchmark)?.label || activeResultBenchmark;

  const regimeBreakdownCols: DataTableColumn[] = [
    { key: 'regime', label: '土壤状态', align: 'left' },
    { key: 'days', label: '持续交易日', align: 'right' },
    { key: 'share', label: '时间占比', align: 'right' },
    { key: 'cumRet', label: '状态内累计收益', align: 'right' },
  ];

  const regimeBreakdownRows: DataTableRow[] = (
    Array.isArray(regimeSummary?.regime_breakdown) ? regimeSummary.regime_breakdown : []
  ).map((item: AnyRow, idx: number) => ({
    id: String(item.regime || idx),
    cells: {
      regime: (
        <span>
          <strong>{item.label || REGIME_LABELS[item.regime] || item.regime || '--'}</strong>{' '}
          <span className="rwb-strat-muted rwb-strat-num">{item.regime || ''}</span>
        </span>
      ),
      days: <span className="rwb-strat-num">{item.days ?? '--'}</span>,
      share: <span className="rwb-strat-num">{fmtPct(item.share_pct, 1, false)}</span>,
      cumRet: <span className={pctToneClass(item.cumulative_return_pct)}>{fmtPct(item.cumulative_return_pct)}</span>,
    },
  }));

  const regimeSwitchCols: DataTableColumn[] = [
    { key: 'date', label: '切换日期', align: 'left' },
    { key: 'transition', label: '土壤切换路径', align: 'left' },
  ];

  const regimeSwitchRows: DataTableRow[] = (
    Array.isArray(regimeSummary?.switches) ? regimeSummary.switches : []
  ).map((sw: AnyRow, idx: number) => ({
    id: `${sw.date || 'sw'}-${idx}`,
    cells: {
      date: <strong className="rwb-strat-num">{sw.date || '--'}</strong>,
      transition: (
        <span className="rwb-strat-pill-row">
          <Badge tone="neutral" size="sm">{regimeDisplayLabel(sw.from_regime)}</Badge>
          <span className="rwb-strat-muted" aria-hidden="true">→</span>
          <Badge tone="info" size="sm">{regimeDisplayLabel(sw.to_regime)}</Badge>
        </span>
      ),
    },
  }));

  /* ── Result Tables ── */
  const annualCols: DataTableColumn[] = [
    { key: 'year', label: '年度', align: 'left' },
    { key: 'port', label: '组合收益', align: 'right' },
    { key: 'bench', label: '基准收益', align: 'right' },
    { key: 'excess', label: '超额收益', align: 'right' },
  ];

  const annualRows: DataTableRow[] = (Array.isArray(result?.annual_returns) ? result.annual_returns : []).map(
    (row: AnyRow, idx: number) => ({
      id: String(row.year ?? idx),
      cells: {
        year: <strong className="rwb-strat-num">{row.year}</strong>,
        port: <span className={pctToneClass(row.portfolio_pct)}>{fmtPct(row.portfolio_pct)}</span>,
        bench: <span className={pctToneClass(row.benchmark_pct)}>{fmtPct(row.benchmark_pct)}</span>,
        excess: <span className={pctToneClass(row.excess_pct)}>{fmtPct(row.excess_pct)}</span>,
      },
    }),
  );

  const contribCols: DataTableColumn[] = [
    { key: 'symbol', label: 'ETF 标的', align: 'left' },
    { key: 'tier', label: '复权层级', align: 'left' },
    { key: 'weight', label: result?.mode === 'regime_dynamic' ? '平均权重' : '目标权重', align: 'right' },
    { key: 'ret', label: '区间回报', align: 'right' },
    { key: 'contrib', label: '组合贡献', align: 'right' },
    { key: 'warnings', label: '数据提示', align: 'left' },
  ];

  const contribRows: DataTableRow[] = (
    Array.isArray(result?.holding_contributions) ? result.holding_contributions : []
  ).map((h: AnyRow, idx: number) => {
    const sym = String(h.symbol || '');
    const isCash = sym.toUpperCase() === 'CASH_CN';
    const tier = returnTierMeta(h.return_tier);
    const warns: string[] = Array.isArray(h.warnings) ? h.warnings : [];
    return {
      id: `${sym}-${idx}`,
      cells: {
        symbol:
          onOpenAsset && sym && !isCash ? (
            <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(sym)}>
              <span>{h.name || sym}</span>
              <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
            </button>
          ) : (
            <span>
              <strong>{h.name || sym}</strong> <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
            </span>
          ),
        tier: <Badge tone={tier.tone} size="sm">{tier.label}</Badge>,
        weight: <span className="rwb-strat-num">{fmtPct(h.weight_pct, 1, false)}</span>,
        ret: <span className={pctToneClass(h.total_return_pct)}>{fmtPct(h.total_return_pct)}</span>,
        contrib: <span className={pctToneClass(h.contribution_pct)}>{fmtPct(h.contribution_pct)}</span>,
        warnings: warns.length ? (
          <div className="rwb-strat-pill-row">
            {warns.map((w) => (
              <Badge key={w} tone="warning" size="sm" data-tooltip={formatWarningText(w)}>
                {formatWarningText(w)}
              </Badge>
            ))}
          </div>
        ) : (
          <span className="rwb-strat-muted">正常</span>
        ),
      },
    };
  });

  const stressCols: DataTableColumn[] = [
    { key: 'label', label: '危机压力窗口', align: 'left' },
    { key: 'dates', label: '区间日期', align: 'left' },
    { key: 'port', label: '组合表现', align: 'right' },
    { key: 'bench', label: '基准表现', align: 'right' },
    { key: 'excess', label: '危机超额', align: 'right' },
    { key: 'dd', label: '窗口回撤', align: 'right' },
    { key: 'status', label: '评估状态', align: 'left' },
  ];

  const stressRows: DataTableRow[] = (Array.isArray(result?.stress_windows) ? result.stress_windows : []).map(
    (w: AnyRow, idx: number) => {
      const isBeforeInception = w.status === 'unavailable_before_inception';
      const isOutsideLookback = w.status === 'outside_selected_lookback';
      const unavail = isBeforeInception || isOutsideLookback;
      return {
        id: String(w.window_id || w.id || idx),
        cells: {
          label: <strong>{w.label || w.window_id}</strong>,
          dates: <span className="rwb-strat-muted rwb-strat-num">{w.start_date || '--'} ~ {w.end_date || '--'}</span>,
          port: unavail ? '--' : <span className={pctToneClass(w.portfolio_return_pct)}>{fmtPct(w.portfolio_return_pct)}</span>,
          bench: unavail ? '--' : <span className={pctToneClass(w.benchmark_return_pct)}>{fmtPct(w.benchmark_return_pct)}</span>,
          excess: unavail ? '--' : <span className={pctToneClass(w.excess_return_pct)}>{fmtPct(w.excess_return_pct)}</span>,
          dd: unavail ? '--' : (
            <span className="rwb-strat-num">
              {fmtPct(w.portfolio_max_dd_pct ?? w.max_drawdown_pct, 2, false)}
            </span>
          ),
          status: isBeforeInception ? (
            <Badge tone="neutral" size="sm">
              早于起始日（受限于 {w.limiting_symbol || result?.limiting_symbol || '--'}）
            </Badge>
          ) : isOutsideLookback ? (
            <Badge tone="neutral" size="sm">超出当前回测窗口</Badge>
          ) : (
            <Badge tone="success" size="sm">已实测</Badge>
          ),
        },
      };
    },
  );

  const savedPlanCols: DataTableColumn[] = [
    { key: 'name', label: '方案名称', align: 'left' },
    { key: 'range', label: '区间 / 调仓', align: 'left' },
    { key: 'cagr', label: '年化 CAGR', align: 'right' },
    { key: 'sharpe', label: '夏普', align: 'right' },
    { key: 'calmar', label: '卡玛', align: 'right' },
    { key: 'dd', label: '最大回撤', align: 'right' },
    { key: 'excess', label: '相对基准超额', align: 'right' },
    { key: 'ops', label: '操作', align: 'right' },
  ];

  const savedPlanRows: DataTableRow[] = savedPlans.map((p) => ({
    id: p.id,
    cells: {
      name: (
        <div data-tooltip={p.holdings.map((h) => `${h.symbol} ${h.weight_pct}%`).join(' · ')}>
          <strong>{p.name}</strong>
          <div className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
            {p.holdings.map((h) => `${h.symbol.replace(/\.(SH|SZ)$/, '')} ${h.weight_pct}%`).join(' / ')}
          </div>
        </div>
      ),
      range: (
        <div className="rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
          <div>{p.effectiveRange}</div>
          <div className="rwb-strat-muted">{p.rebalance_freq} · {p.fee_bps}bps</div>
        </div>
      ),
      cagr: <span className={pctToneClass(p.metrics.cagr_pct)}>{fmtPct(p.metrics.cagr_pct)}</span>,
      sharpe: <span className="rwb-strat-num">{fmtNum(p.metrics.sharpe, 2)}</span>,
      calmar: <span className="rwb-strat-num">{fmtNum(p.metrics.calmar, 2)}</span>,
      dd: <span className="rwb-strat-num">{fmtPct(p.metrics.max_drawdown_pct, 2, false)}</span>,
      excess: <span className={pctToneClass(p.metrics.excess_return_pct)}>{fmtPct(p.metrics.excess_return_pct)}</span>,
      ops: (
        <div className="rwb-strat-row-actions">
          <Button size="sm" variant="ghost" onClick={() => handleLoadSavedPlan(p)}>
            载入
          </Button>
          <Button
            size="sm"
            variant="ghost"
            aria-label={`删除方案 ${p.name}`}
            onClick={() => handleDeleteSavedPlan(p.id)}
          >
            <ShellIcon name="trash" />
          </Button>
        </div>
      ),
    },
  }));

  return (
    <div className="rwb-strat-root" data-strategy-etf-sim-workspace="true">
      <header className="rwb-strat-header rwb-sticky-page-head">
        <div className="rwb-strat-title-group">
          <p className="rwb-strat-eyebrow">STRATEGY · ETF PORTFOLIO SIMULATION</p>
          <div className="rwb-strat-title-row">
            <ShellIcon name="pieChart" />
            <h1>ETF 组合模拟</h1>
            <Badge tone="neutral" size="sm">
              PIT 湖实盘日线 · <span className="rwb-strat-num">{universe?.total ?? (universeItems.length || '--')}</span> 只 ETF
            </Badge>
          </div>
        </div>
        <div className="rwb-strat-header-actions">
          <SegmentedControl
            label="回测模式"
            hideLegend
            size="sm"
            value={simMode}
            options={[
              { value: 'static', label: '固定权重再平衡' },
              { value: 'regime_dynamic', label: 'PIT 土壤动态择时' },
            ]}
            onChange={(next) => {
              setSimMode(next as StrategyEtfSimMode);
              setLocalError('');
            }}
          />
          {result?.available && onCreateReportDraft ? (
            <Button
              size="sm"
              variant="secondary"
              pending={draftPending || creatingDraft}
              disabled={draftPending || creatingDraft}
              data-etf-report-draft=""
              onClick={() => { void handleCreateWeeklyDraft(); }}
            >
              <ShellIcon name="document" />
              <span>送入报告起草周报 →</span>
            </Button>
          ) : null}
          <RefreshButton label="刷新标的池" loading={loading} onClick={() => onRefreshUniverse()} />
        </div>
      </header>

      {error || localError ? (
        <StatusBanner tone="danger" title="回测异常" onDismiss={localError ? () => setLocalError('') : undefined}>
          {error || localError}
        </StatusBanner>
      ) : null}

      {loading && !universe ? (
        <StateView variant="loading" layout="cards" title="正在加载 PIT 湖 ETF 标的目录" />
      ) : lakeUnavailable ? (
        <StateView
          variant="empty"
          title="尚未检测到本地 PIT 研究湖"
          action={<Button variant="primary" onClick={() => onRefreshUniverse()}>重新检测</Button>}
        >
          ETF 组合模拟直连 WorkDisk PIT 湖日线与 NAV 总回报序列，请确认磁盘已挂载。
        </StateView>
      ) : (
        <>
          {/* Quick Presets & Holdings Builder (Static vs Regime Dynamic) */}
          {simMode === 'regime_dynamic' ? (
            <GlassCard
              title="1. PIT 土壤动态择时配置器"
              subtitle="严格因果（t 日使用 t-1 日土壤状态，零未来函数），四类资产按五态矩阵动态切换并扣除真实换手费率"
              actions={
                <div className="rwb-strat-toolbar-group">
                  <SegmentedControl
                    label="动态配置档位"
                    hideLegend
                    size="sm"
                    value={regimeProfile}
                    options={[
                      { value: 'aggressive', label: '进攻配置' },
                      { value: 'balanced', label: '均衡配置' },
                    ]}
                    onChange={(next) => handleRegimeProfileChange(next as 'aggressive' | 'balanced')}
                  />
                  <Badge tone={matrixAllValid ? 'success' : 'warning'} size="sm">
                    {matrixAllValid ? '矩阵校验 100%' : '存在行合计 ≠ 100%'}
                  </Badge>
                </div>
              }
            >
              {/* 4-Bucket ETF Selector */}
              <div className="rwb-strat-preset-bar" role="group" aria-label="现金桶切换">
                <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>现金桶快捷切换：</span>
                <Button
                  size="sm"
                  variant={regimeAssets.cash === 'CASH_CN' ? 'primary' : 'secondary'}
                  onClick={() => setRegimeAssets((prev) => ({ ...prev, cash: 'CASH_CN' }))}
                >
                  含现金1Y
                </Button>
                <Button
                  size="sm"
                  variant={regimeAssets.cash !== 'CASH_CN' ? 'primary' : 'secondary'}
                  onClick={() => setRegimeAssets((prev) => ({ ...prev, cash: '511360.SH' }))}
                >
                  纯场内ETF
                </Button>
              </div>

              <div className="rwb-strat-regime-assets" data-regime-assets-picker="">
                {(
                  [
                    ['equity', '权益桶 (equity)'],
                    ['bond', '国债桶 (bond)'],
                    ['gold', '黄金桶 (gold)'],
                    ['cash', '现金桶 (cash)'],
                  ] as const
                ).map(([bucketKey, label]) => (
                  <Field key={bucketKey} label={label}>
                    {(attrs) => (
                      <Select
                        {...attrs}
                        aria-label={label}
                        value={regimeAssets[bucketKey]}
                        onChange={(e) =>
                          setRegimeAssets((prev) => ({ ...prev, [bucketKey]: e.target.value }))
                        }
                      >
                        {REGIME_BUCKET_OPTIONS[bucketKey].map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                ))}
              </div>

              {/* Collapsible 5-State Regime Weight Matrix Editor */}
              <details className="rwb-strat-details" data-regime-matrix-editor="">
                <summary>
                  <span>五态土壤权重矩阵编辑（5 状态 × 4 资产）</span>
                  <span className="rwb-strat-pill-row">
                    {isMatrixCustomized ? <Badge tone="info" size="sm">已自定义</Badge> : null}
                    <Badge tone={matrixAllValid ? 'success' : 'warning'} size="sm">
                      {matrixAllValid ? '全行 = 100%' : '请调整至 100%'}
                    </Badge>
                  </span>
                </summary>
                <div className="rwb-strat-details-body">
                  <div className="rwb-strat-hint-row">
                    <span>每行代表该土壤状态下的目标仓位（%），须精确合计为 100%。</span>
                    <Button size="sm" variant="ghost" data-regime-matrix-reset="" onClick={handleResetMatrix}>
                      恢复默认矩阵
                    </Button>
                  </div>
                  <div className="rwb-strat-matrix-scroll">
                    <table className="rwb-strat-matrix-table" aria-label="五态土壤权重矩阵">
                      <thead>
                        <tr>
                          <th>土壤状态</th>
                          <th>权益 %</th>
                          <th>国债 %</th>
                          <th>黄金 %</th>
                          <th>现金 %</th>
                          <th>行合计</th>
                        </tr>
                      </thead>
                      <tbody>
                        {CANONICAL_REGIMES.map((reg) => {
                          const row = regimeMatrix[reg.key] || DEFAULT_REGIME_MATRICES[regimeProfile][reg.key];
                          const sum = matrixRowSums[reg.key] ?? 0;
                          const rowOk = Math.abs(sum - 100) <= 0.1;
                          return (
                            <tr key={reg.key}>
                              <td>
                                <strong>{reg.label}</strong>
                                <div className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-2xs)' }}>
                                  {reg.key}
                                </div>
                              </td>
                              {(['equity', 'bond', 'gold', 'cash'] as const).map((bucket) => (
                                <td key={bucket}>
                                  <input
                                    type="number"
                                    min="0"
                                    max="100"
                                    step="1"
                                    aria-label={`${reg.label} ${bucket} 权重`}
                                    className="rwb-strat-input rwb-strat-matrix-input rwb-strat-num"
                                    value={row[bucket]}
                                    onChange={(e) => handleMatrixCellChange(reg.key, bucket, e.target.value)}
                                  />
                                </td>
                              ))}
                              <td className="rwb-strat-num">
                                <Badge tone={rowOk ? 'success' : 'danger'} size="sm">
                                  {sum.toFixed(1)}%
                                </Badge>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              </details>

              {/* Parameters & Run Bar */}
              <div className="rwb-strat-params-bar">
                <div className="rwb-strat-toolbar-group">
                  <SegmentedControl
                    label="回测时间窗口"
                    hideLegend
                    size="sm"
                    value={lookback}
                    options={[
                      { value: '1Y', label: '1Y' },
                      { value: '3Y', label: '3Y' },
                      { value: '5Y', label: '5Y' },
                      { value: 'MAX', label: '全样本' },
                      { value: 'CUSTOM', label: '自定义' },
                    ]}
                    onChange={(next) => setLookback(next as '1Y' | '3Y' | '5Y' | 'MAX' | 'CUSTOM')}
                  />
                  {lookback === 'CUSTOM' ? (
                    <>
                      <input
                        type="date"
                        aria-label="起始日期"
                        className="rwb-strat-input rwb-strat-date-input"
                        value={customStart}
                        onChange={(e) => setCustomStart(e.target.value)}
                      />
                      <span className="rwb-strat-muted">~</span>
                      <input
                        type="date"
                        aria-label="截止日期"
                        className="rwb-strat-input rwb-strat-date-input"
                        value={customEnd}
                        onChange={(e) => setCustomEnd(e.target.value)}
                      />
                    </>
                  ) : null}
                </div>

                <div className="rwb-strat-toolbar-group">
                  <Select
                    aria-label="定期再平衡频率"
                    value={rebalanceFreq}
                    onChange={(e) => setRebalanceFreq(e.target.value as 'monthly' | 'quarterly' | 'none')}
                  >
                    <option value="monthly">月度再平衡</option>
                    <option value="quarterly">季度再平衡</option>
                    <option value="none">仅土壤切换调仓</option>
                  </Select>
                  <Select
                    aria-label="对比基准"
                    value={benchmark}
                    onChange={(e) => setBenchmark(e.target.value)}
                  >
                    {BENCHMARK_OPTIONS.map((b) => (
                      <option key={b.value} value={b.value}>{b.label}</option>
                    ))}
                  </Select>
                  <Field label="交易费率 (bps)" className="rwb-strat-fee-field">
                    {(attrs) => (
                      <input
                        {...attrs}
                        type="number"
                        min="0"
                        max="100"
                        step="1"
                        className="rwb-strat-input rwb-strat-num"
                        value={feeBps}
                        onChange={(e) => setFeeBps(e.target.value)}
                      />
                    )}
                  </Field>
                  <Button
                    variant="primary"
                    size="md"
                    pending={running}
                    disabled={running || !matrixAllValid}
                    data-etf-sim-run=""
                    onClick={() => { void handleRun(); }}
                  >
                    <ShellIcon name="play" />
                    <span>{running ? '回测中…' : '运行动态择时回测'}</span>
                  </Button>
                </div>
              </div>
            </GlassCard>
          ) : (
            <GlassCard
              title="1. 组合权重配置器"
              subtitle="支持 2–8 只 ETF / 虚拟现金(中债1Y)，严格内连接对齐历史区间，绝不前向填充伪造收益"
              actions={
                <div className="rwb-strat-toolbar-group">
                  <Button size="sm" variant="ghost" onClick={handleEqualize}>
                    等权
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setHoldings((prev) => normalizeWeightsTo100(prev))}
                  >
                    归一化至100%
                  </Button>
                  <Badge tone={weightSumValid ? 'success' : 'warning'} size="sm">
                    权重和 <span className="rwb-strat-num">{weightSum.toFixed(1)}%</span>
                  </Badge>
                </div>
              }
            >
            {/* Quick Preset Bar */}
            <div className="rwb-strat-preset-bar" role="group" aria-label="快捷配置模板">
              <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>快捷模板：</span>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => applyPitPreset('CASH_CN', 'PIT当前配置(含现金1Y)')}
              >
                PIT当前配置(含现金1Y)
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => applyPitPreset('511360.SH', 'PIT纯场内ETF')}
              >
                PIT纯场内ETF
              </Button>
              <Button size="sm" variant="secondary" onClick={applyGsPreset}>
                国盛多资产权重
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() =>
                  applyStaticPreset('股债60/40', [
                    { symbol: '510300.SH', name: '沪深300ETF', weight_pct: 60 },
                    { symbol: '511260.SH', name: '十年国债ETF', weight_pct: 40 },
                  ])
                }
              >
                股债60/40
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() =>
                  applyStaticPreset('全天候均衡', [
                    { symbol: '510300.SH', name: '沪深300ETF', weight_pct: 25 },
                    { symbol: '510880.SH', name: '红利ETF', weight_pct: 15 },
                    { symbol: '511260.SH', name: '十年国债ETF', weight_pct: 35 },
                    { symbol: '518880.SH', name: '黄金ETF', weight_pct: 15 },
                    { symbol: 'CASH_CN', name: '现金(中债1Y)', weight_pct: 10 },
                  ])
                }
              >
                全天候均衡
              </Button>
            </div>

            {/* Holdings List */}
            <div className="rwb-strat-holding-list">
              {holdings.map((h) => {
                const meta = universeBySym.get(h.symbol.toUpperCase());
                const tier = returnTierMeta(meta?.return_tier || (h.symbol === 'CASH_CN' ? 'cash_1y' : undefined));
                const isCash = h.symbol.toUpperCase() === 'CASH_CN';
                return (
                  <div className="rwb-strat-holding-row" key={h.symbol}>
                    <div className="rwb-strat-holding-info">
                      {onOpenAsset && !isCash ? (
                        <button
                          type="button"
                          className="rwb-strat-sym-btn"
                          onClick={() => onOpenAsset(h.symbol)}
                        >
                          <span>{meta?.name || h.name || h.symbol}</span>
                          <span className="rwb-strat-muted rwb-strat-num">{h.symbol}</span>
                        </button>
                      ) : (
                        <span>
                          <strong>{meta?.name || h.name || h.symbol}</strong>{' '}
                          <span className="rwb-strat-muted rwb-strat-num">{h.symbol}</span>
                        </span>
                      )}
                      <div className="rwb-strat-pill-row">
                        <Badge tone={tier.tone} size="sm">{tier.label}</Badge>
                        {meta?.earliest_date ? (
                          <span className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
                            起 {meta.earliest_date}
                          </span>
                        ) : null}
                      </div>
                    </div>
                    <div className="rwb-strat-holding-weight">
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max="100"
                        aria-label={`${h.symbol} 权重占比`}
                        className="rwb-strat-input rwb-strat-num"
                        value={h.weight_pct}
                        onChange={(e) => handleWeightChange(h.symbol, e.target.value)}
                      />
                      <span className="rwb-strat-muted">%</span>
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={holdings.length <= 2}
                        aria-label={`移除 ${h.symbol}`}
                        data-tooltip="移除标的"
                        onClick={() => handleRemoveHolding(h.symbol)}
                      >
                        <ShellIcon name="trash" />
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Searchable ETF Adder */}
            {holdings.length < 8 ? (
              <div className="rwb-strat-etf-adder">
                <input
                  type="search"
                  className="rwb-strat-input"
                  aria-label="搜索并添加 ETF"
                  placeholder="搜索代码或名称添加 ETF（如 510500 / 红利 / 纳指 / 30年国债 / CASH_CN）…"
                  value={etfSearch}
                  onChange={(e) => setEtfSearch(e.target.value)}
                />
                {etfSearch.trim() ? (
                  <div className="rwb-strat-etf-results" role="listbox" aria-label="ETF 搜索候选">
                    {searchCandidates.length > 0 ? (
                      searchCandidates.map((item) => {
                        const tier = returnTierMeta(item.return_tier);
                        return (
                          <button
                            key={item.symbol}
                            type="button"
                            className="rwb-strat-etf-option"
                            onClick={() => handleAddHolding(item.symbol, item.name)}
                          >
                            <span>
                              <strong>{item.name || item.symbol}</strong>{' '}
                              <span className="rwb-strat-muted rwb-strat-num">{item.symbol}</span>
                            </span>
                            <span className="rwb-strat-pill-row">
                              <Badge tone={tier.tone} size="sm">{tier.label}</Badge>
                              {item.earliest_date ? (
                                <span className="rwb-strat-muted rwb-strat-num">{item.earliest_date}</span>
                              ) : null}
                            </span>
                          </button>
                        );
                      })
                    ) : (
                      <div className="rwb-strat-hint-row" style={{ padding: 'var(--space-2)' }}>
                        <span>未在目录中匹配到「{etfSearch.trim()}」</span>
                        <Button size="sm" variant="ghost" onClick={() => handleAddHolding(etfSearch.trim())}>
                          直接添加代码
                        </Button>
                      </div>
                    )}
                  </div>
                ) : null}
              </div>
            ) : null}

            {/* Parameters & Run Bar */}
            <div className="rwb-strat-params-bar">
              <div className="rwb-strat-toolbar-group">
                <SegmentedControl
                  label="回测时间窗口"
                  hideLegend
                  size="sm"
                  value={lookback}
                  options={[
                    { value: '1Y', label: '1Y' },
                    { value: '3Y', label: '3Y' },
                    { value: '5Y', label: '5Y' },
                    { value: 'MAX', label: '全样本' },
                    { value: 'CUSTOM', label: '自定义' },
                  ]}
                  onChange={(next) => setLookback(next as '1Y' | '3Y' | '5Y' | 'MAX' | 'CUSTOM')}
                />
                {lookback === 'CUSTOM' ? (
                  <>
                    <input
                      type="date"
                      aria-label="起始日期"
                      className="rwb-strat-input rwb-strat-date-input"
                      value={customStart}
                      onChange={(e) => setCustomStart(e.target.value)}
                    />
                    <span className="rwb-strat-muted">~</span>
                    <input
                      type="date"
                      aria-label="截止日期"
                      className="rwb-strat-input rwb-strat-date-input"
                      value={customEnd}
                      onChange={(e) => setCustomEnd(e.target.value)}
                    />
                  </>
                ) : null}
              </div>

              <div className="rwb-strat-toolbar-group">
                <Select
                  aria-label="再平衡频率"
                  value={rebalanceFreq}
                  onChange={(e) => setRebalanceFreq(e.target.value as 'monthly' | 'quarterly' | 'none')}
                >
                  <option value="monthly">月度再平衡</option>
                  <option value="quarterly">季度再平衡</option>
                  <option value="none">不调仓（买入持有）</option>
                </Select>
                <Select
                  aria-label="对比基准"
                  value={benchmark}
                  onChange={(e) => setBenchmark(e.target.value)}
                >
                  {BENCHMARK_OPTIONS.map((b) => (
                    <option key={b.value} value={b.value}>{b.label}</option>
                  ))}
                </Select>
                <Field label="交易费率 (bps)" className="rwb-strat-fee-field">
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="number"
                      min="0"
                      max="100"
                      step="1"
                      className="rwb-strat-input rwb-strat-num"
                      value={feeBps}
                      onChange={(e) => setFeeBps(e.target.value)}
                    />
                  )}
                </Field>
                <Button
                  variant="primary"
                  size="md"
                  pending={running}
                  disabled={running || !holdingsValid || !weightSumValid}
                  data-etf-sim-run=""
                  onClick={() => { void handleRun(); }}
                >
                  <ShellIcon name="play" />
                  <span>{running ? '回测中…' : '运行回测'}</span>
                </Button>
              </div>
            </div>
            </GlassCard>
          )}

          {/* Results View */}
          {running && !result ? (
            <StateView variant="loading" layout="detail" title="正在基于 PIT 湖实盘数据计算组合回测" />
          ) : result && result.available === false ? (
            <StatusBanner
              tone="warning"
              title="本次组合回测未能生成结果"
            >
              <div>
                {BACKTEST_UNAVAILABLE_REASONS[String(result.reason || '')] ||
                  `回测未返回有效区间（${result.reason || 'unknown'}）。`}
                {Array.isArray(result.missing_symbols) && result.missing_symbols.length > 0 ? (
                  <> 缺失标的：<strong className="rwb-strat-num">{result.missing_symbols.join('、')}</strong>。</>
                ) : null}
                {result.limiting_symbol ? (
                  <> 受限标的：<strong className="rwb-strat-num">{result.limiting_symbol}</strong>。</>
                ) : null}
                {dataWarnings.length > 0 ? (
                  <> 数据提示：{dataWarnings.map(formatWarningText).join('；')}</>
                ) : null}
              </div>
            </StatusBanner>
          ) : result && metrics ? (
            <section className="rwb-strat-tier" aria-label="回测结果分析">
              {/* Data Honesty Banner */}
              <StatusBanner
                tone={dataWarnings.length > 0 ? 'warning' : 'info'}
                title={`实测有效区间 ${result.effective_start_date || '--'} ~ ${result.effective_end_date || '--'}`}
                actions={
                  <div className="rwb-strat-toolbar-group">
                    <input
                      type="text"
                      className="rwb-strat-input rwb-strat-plan-input"
                      aria-label="保存方案名称"
                      placeholder="输入方案名称…"
                      value={planName}
                      onChange={(e) => setPlanName(e.target.value)}
                    />
                    <Button size="sm" variant="secondary" onClick={handleSaveSnapshot}>
                      <ShellIcon name="save" />
                      保存对比
                    </Button>
                  </div>
                }
              >
                <div>
                  起始日受限于 <strong className="rwb-strat-num">{result.limiting_symbol || '--'}</strong>
                  {result.missing_dates_dropped != null ? (
                    <> · 严格内连接剔除缺失交易日 <strong className="rwb-strat-num">{result.missing_dates_dropped}</strong> 天</>
                  ) : null}
                  {dataWarnings.length > 0 ? (
                    <> · 数据提示：{dataWarnings.map(formatWarningText).join('；')}</>
                  ) : null}
                </div>
              </StatusBanner>

              {/* KPI Strip */}
              <div className="rwb-strat-summary-strip">
                <div className="rwb-strat-summary-cell">
                  <span className="rwb-strat-summary-label">累计总回报</span>
                  <span className={`rwb-strat-summary-value ${pctToneClass(metrics.total_return_pct)}`}>
                    {fmtPct(metrics.total_return_pct)}
                  </span>
                  <span className="rwb-strat-summary-sub rwb-strat-num">
                    基准 {fmtPct(metrics.benchmark_total_return_pct)}
                  </span>
                </div>
                <div className="rwb-strat-summary-cell">
                  <span className="rwb-strat-summary-label">年化收益 CAGR</span>
                  <span className={`rwb-strat-summary-value ${pctToneClass(metrics.cagr_pct)}`}>
                    {fmtPct(metrics.cagr_pct)}
                  </span>
                  <span className="rwb-strat-summary-sub rwb-strat-num">
                    年化波动 {fmtPct(metrics.annualized_vol_pct, 2, false)}
                  </span>
                </div>
                <div className="rwb-strat-summary-cell">
                  <span className="rwb-strat-summary-label">夏普 / 卡玛比率</span>
                  <span className="rwb-strat-summary-value rwb-strat-num">
                    {fmtNum(metrics.sharpe, 2)} / {fmtNum(metrics.calmar, 2)}
                  </span>
                  <span className="rwb-strat-summary-sub">风险调整后收益效率</span>
                </div>
                <div className="rwb-strat-summary-cell">
                  <span className="rwb-strat-summary-label">最大回撤</span>
                  <span className="rwb-strat-summary-value rwb-strat-num rwb-strat-danger">
                    {fmtPct(metrics.max_drawdown_pct, 2, false)}
                  </span>
                  <span className="rwb-strat-summary-sub rwb-strat-num">
                    {metrics.max_dd_peak_date && metrics.max_dd_trough_date
                      ? `${metrics.max_dd_peak_date.slice(2)}→${metrics.max_dd_trough_date.slice(2)}`
                      : '--'}
                    {metrics.max_dd_recovery_days != null ? ` · 修复 ${metrics.max_dd_recovery_days}D` : ' · 尚未修复'}
                  </span>
                </div>
                <div className="rwb-strat-summary-cell">
                  <span className="rwb-strat-summary-label">相对基准超额</span>
                  <span className={`rwb-strat-summary-value ${pctToneClass(metrics.excess_return_pct)}`}>
                    {fmtPct(metrics.excess_return_pct)}
                  </span>
                  <span className="rwb-strat-summary-sub rwb-strat-num">
                    基准最大回撤 {fmtPct(metrics.benchmark_max_drawdown_pct, 2, false)}
                  </span>
                </div>
                <div className="rwb-strat-summary-cell">
                  <span className="rwb-strat-summary-label">累计换手 / 费率拖累</span>
                  <span className="rwb-strat-summary-value rwb-strat-num">
                    {fmtPct(metrics.total_turnover_pct, 0, false)}
                  </span>
                  <span className="rwb-strat-summary-sub rwb-strat-num">
                    费率拖累 {fmtPct(metrics.total_fee_drag_pct, 2, false)}
                  </span>
                </div>
              </div>

              {/* Dynamic vs Static Regime Summary (when mode === 'regime_dynamic') */}
              {regimeSummary ? (
                <section className="rwb-strat-tier" aria-label="土壤动态择时对比与状态拆解">
                  {staticComparison ? (
                    <div className="rwb-strat-compare-strip" data-regime-comparison-strip="">
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">动态 vs 静态年化 CAGR</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          <span className={pctToneClass(metrics.cagr_pct)}>{fmtPct(metrics.cagr_pct)}</span>
                          <span className="rwb-strat-muted">vs</span>
                          <span>{fmtPct(staticComparison.cagr_pct)}</span>
                        </span>
                        <span className="rwb-strat-summary-sub rwb-strat-num">
                          超额 CAGR{' '}
                          <strong className={pctToneClass(staticComparison.excess_cagr_pct)}>
                            {fmtPct(staticComparison.excess_cagr_pct)}
                          </strong>
                        </span>
                      </div>
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">动态 vs 静态夏普比率</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          <span>{fmtNum(metrics.sharpe, 2)}</span>
                          <span className="rwb-strat-muted">vs</span>
                          <span>{fmtNum(staticComparison.sharpe, 2)}</span>
                        </span>
                        <span className="rwb-strat-summary-sub">
                          静态基线：{staticComparison.label || '静态配置'}
                        </span>
                      </div>
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">动态 vs 静态最大回撤</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          <span className="rwb-strat-danger">{fmtPct(metrics.max_drawdown_pct, 2, false)}</span>
                          <span className="rwb-strat-muted">vs</span>
                          <span>{fmtPct(staticComparison.max_drawdown_pct, 2, false)}</span>
                        </span>
                        <span className="rwb-strat-summary-sub rwb-strat-num">
                          回撤改善{' '}
                          <strong className={pctToneClass(staticComparison.max_dd_improvement_pct)}>
                            {fmtPct(staticComparison.max_dd_improvement_pct)}
                          </strong>
                        </span>
                      </div>
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">土壤切换次数 / 档位</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          <span>{regimeSummary.switch_count ?? 0} 次</span>
                          <Badge tone="neutral" size="sm">
                            {regimeSummary.profile === 'balanced' ? '均衡配置' : '进攻配置'}
                          </Badge>
                        </span>
                        <span className="rwb-strat-summary-sub">严格 T-1 滞后因果切换</span>
                      </div>
                    </div>
                  ) : null}

                  <GlassCard
                    title="2A. 五态土壤分状态归因表"
                    subtitle="统计各 PIT 土壤状态下的持续天数、占比与区间累计收益"
                    data-regime-breakdown=""
                  >
                    <DataTable
                      ariaLabel="五态土壤分状态归因表"
                      columns={regimeBreakdownCols}
                      rows={regimeBreakdownRows}
                      dense
                      emptyTitle="暂无土壤状态拆解数据"
                    />
                  </GlassCard>

                  <details className="rwb-strat-details" data-regime-switches="">
                    <summary>
                      <span>土壤择时切换时间线（共 {regimeSummary.switch_count ?? regimeSwitchRows.length} 次）</span>
                      <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                        展示最近 {regimeSwitchRows.length} 次切换
                      </span>
                    </summary>
                    <div className="rwb-strat-details-body">
                      <DataTable
                        ariaLabel="土壤择时切换时间线表"
                        columns={regimeSwitchCols}
                        rows={regimeSwitchRows}
                        dense
                        emptyTitle="回测区间内未发生土壤状态切换"
                      />
                    </div>
                  </details>
                </section>
              ) : null}

              {/* Dual-Track Chart */}
              <GlassCard title="2. 组合净值与动态回撤曲线" subtitle={`对比基准：${benchmarkLabel}`}>
                <DualTrackBacktestChart
                  curve={Array.isArray(result.curve) ? result.curve : []}
                  benchmarkLabel={benchmarkLabel}
                />
              </GlassCard>

              {/* Annual Returns + Holdings Contribution */}
              <div className="rwb-strat-grid-2">
                <GlassCard title="3A. 分年度收益对照" subtitle="组合 vs 基准逐年收益与超额表现">
                  <DataTable
                    ariaLabel="分年度收益对照表"
                    columns={annualCols}
                    rows={annualRows}
                    dense
                    emptyTitle="暂无分年度数据"
                  />
                </GlassCard>

                <GlassCard title="3B. 成分收益贡献拆解" subtitle="标注每只 ETF 的总回报复权层级与数据警示">
                  <DataTable
                    ariaLabel="成分收益贡献表"
                    columns={contribCols}
                    rows={contribRows}
                    dense
                    emptyTitle="暂无成分贡献数据"
                  />
                </GlassCard>
              </div>

              {/* 6 Crisis Stress-Test Windows */}
              <GlassCard
                title="4. 历史危机期专项压力测试（6 大极端场景）"
                subtitle="仅对完整覆盖的危机窗口实测评估，早于成分上市日或超出当前回测窗口的区间如实标注"
              >
                <DataTable
                  ariaLabel="历史危机期专项压力测试表"
                  columns={stressCols}
                  rows={stressRows}
                  dense
                  emptyTitle="暂无压力测试结果"
                />
              </GlassCard>
            </section>
          ) : null}

          {/* Local Plan Comparison (up to 3 snapshots) */}
          {savedPlans.length > 0 ? (
            <GlassCard
              title={`已保存方案横向对比（${savedPlans.length}/${MAX_SAVED_PLANS}）`}
              subtitle="保存在本地浏览器，便于并排对比 2–3 套配置权重与风控表现"
            >
              <DataTable
                ariaLabel="本地保存 ETF 模拟方案对比表"
                columns={savedPlanCols}
                rows={savedPlanRows}
                dense
              />
            </GlassCard>
          ) : null}
        </>
      )}
    </div>
  );
}
