import { memo, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  GlassCard,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import './styles/strategy-workspace.css';

type AnyRow = Record<string, any>;

export interface StrategyMacroWorkspaceProps {
  loading?: boolean;
  macroLoading?: boolean;
  creatingDraft?: boolean;
  error?: string;
  profile?: 'aggressive' | 'balanced';
  overview?: any | null;
  alerts?: any | null;
  macroSixCycle?: any[];
  macroImpliedCycle?: any[];
  macroGoldDaily?: any[];
  macroGoldKline?: any[];
  macroMultiAsset?: any[];
  macroUsdLiquidity?: any[];
  macroForeignSentiment?: any[];
  macroTiming?: any[];
  gsStyleRotation?: any[];
  onProfileChange?: (profile: 'aggressive' | 'balanced') => void;
  onRefresh?: () => void;
  onOpenAsset?: (symbol: string) => void;
  onSendToEtfSim?: (draft: {
    name: string;
    holdings: Array<{ symbol: string; name?: string; weight_pct: number }>;
  }) => void;
  onCreateReportDraft?: (options?: {
    title?: string;
    profile?: 'aggressive' | 'balanced';
  }) => Promise<any> | void;
}

const NOOP = () => {};

const STAGE_NAMES: Record<number, string> = {
  1: '货币衰退',
  2: '信用扩张',
  3: '增长复苏',
  4: '信用退潮',
  5: '货币收紧',
  6: '货币扩张',
};

const SIX_CYCLE_SERIES_OPTS = [
  { id: 'dr007', field: 'money_dr007_smoothed', label: 'DR007', unit: '%', zeroLine: false },
  { id: 'money', field: 'money', label: '货币', unit: '', zeroLine: true },
  { id: 'credit', field: 'credit', label: '信用', unit: '', zeroLine: true },
  { id: 'growth', field: 'growth', label: '增长', unit: '', zeroLine: true },
] as const;

const GOLD_SEVEN_FACTORS = [
  ['bottom_rebound', '底部反弹'],
  ['top_reversal', '顶部反转'],
  ['range_breakout', '区间突破'],
  ['gold_etf_divergence', 'ETF背离'],
  ['cpi_reaction', 'CPI反应'],
  ['fomc_reaction', 'FOMC反应'],
  ['rapid_pulse', '脉冲信号'],
] as const;

const BROAD_INDICES = [
  { code: '000300.SH', label: '沪深300' },
  { code: '000905.SH', label: '中证500' },
  { code: '000852.SH', label: '中证1000' },
  { code: '399006.SZ', label: '创业板指' },
] as const;

const PULSE_SERIES_META: ReadonlyArray<{
  key: string;
  label: string;
  unit: string;
  digits: number;
  zeroLine: boolean;
}> = [
  { key: 'CN_BOND_10Y', label: '中债 10Y', unit: '%', digits: 2, zeroLine: false },
  { key: 'CN_BOND_30Y', label: '中债 30Y', unit: '%', digits: 2, zeroLine: false },
  { key: 'CN_BOND_10Y_2Y', label: '中债 10Y-2Y', unit: '%', digits: 2, zeroLine: true },
  { key: 'CN_US_10Y_SPREAD', label: '中美 10Y 利差', unit: '%', digits: 2, zeroLine: true },
  { key: 'US_HY_CREDIT_OAS', label: '美高收益 OAS', unit: '%', digits: 2, zeroLine: false },
  { key: 'US_VIX_INDEX', label: '美股 VIX', unit: '', digits: 1, zeroLine: false },
  { key: 'CN_M1_M2_SCISSORS', label: 'M1-M2 剪刀差', unit: '%', digits: 2, zeroLine: true },
  { key: 'CN_MARGIN_BALANCE_TOTAL_YI', label: '两融余额', unit: '亿', digits: 0, zeroLine: false },
  { key: 'HK_SOUTHBOUND_NET_BUY', label: '南向净买', unit: '亿', digits: 1, zeroLine: true },
];

function toNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function toneOf(v: unknown): 'up' | 'down' | 'flat' {
  const n = toNum(v);
  if (n === null || n === 0) return 'flat';
  return n > 0 ? 'up' : 'down';
}

function pctToneClass(v: unknown): string {
  const t = toneOf(v);
  if (t === 'up') return 'rwb-strat-num rwb-strat-pos';
  if (t === 'down') return 'rwb-strat-num rwb-strat-neg';
  return 'rwb-strat-num';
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

function fmtPrice(val: unknown, digits = 2): string {
  const n = toNum(val);
  if (n === null) return '--';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function fmtMoney(val: unknown): string {
  const n = toNum(val);
  if (n === null) return '--';
  const abs = Math.abs(n);
  const sign = n < 0 ? '-' : '';
  if (abs >= 1e12) return `${sign}${(abs / 1e12).toFixed(2)}万亿`;
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(abs >= 1e10 ? 1 : 2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1)}万`;
  return `${sign}${abs.toFixed(0)}`;
}

function fmtYmd(raw: unknown): string {
  const s = String(raw || '').trim();
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  return s || '--';
}

function normalizePosPct(raw: unknown): number | null {
  const n = toNum(raw);
  if (n === null) return null;
  if (n >= 0 && n <= 1.0001) return Math.round(n * 100);
  return Math.round(Math.max(0, Math.min(100, n)));
}

const StrategySeriesChart = memo(function StrategySeriesChart({
  rows,
  valueKey,
  zeroLine = true,
  tone = 'accent',
  label = '数值',
  unit = '',
  maxPoints = 60,
}: {
  rows: AnyRow[];
  valueKey: string;
  zeroLine?: boolean;
  tone?: 'up' | 'down' | 'flat' | 'accent';
  label?: string;
  unit?: string;
  maxPoints?: number;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const valid = useMemo(
    () =>
      (Array.isArray(rows) ? rows : [])
        .map((r) => ({
          date: fmtYmd(r?.date ?? r?.bar_date ?? r?.trade_date ?? r?.business_date),
          val: toNum(r?.[valueKey]),
        }))
        .filter((r): r is { date: string; val: number } => r.val !== null)
        .slice(-maxPoints),
    [rows, valueKey, maxPoints],
  );

  if (valid.length < 2) {
    return <div className="rwb-strat-chart-empty">暂无历史序列</div>;
  }

  const vals = valid.map((r) => r.val);
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (zeroLine) {
    lo = Math.min(lo, 0);
    hi = Math.max(hi, 0);
  }
  const span = Math.max(hi - lo, 0.01);
  const w = 600;
  const h = 100;
  const padTop = 8;
  const padBot = 8;
  const plotH = h - padTop - padBot;
  const xAt = (i: number) => (i / (valid.length - 1)) * w;
  const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
  const pts = valid.map((r, i) => `${xAt(i).toFixed(1)},${yAt(r.val).toFixed(1)}`).join(' ');
  const area = `0,${(padTop + plotH).toFixed(1)} ${pts} ${w},${(padTop + plotH).toFixed(1)}`;
  const pctLeft = hoverIdx !== null ? (hoverIdx / Math.max(1, valid.length - 1)) * 100 : 0;
  const hovered = hoverIdx !== null ? valid[hoverIdx] : null;

  return (
    <div className="rwb-strat-chart-wrap">
      <div
        className="rwb-strat-chart-canvas"
        onMouseMove={(ev) => {
          const rect = ev.currentTarget.getBoundingClientRect();
          if (!rect.width) return;
          const rel = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
          setHoverIdx(Math.round(rel * (valid.length - 1)));
        }}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <svg
          className={`rwb-strat-spark tone-${tone}`}
          viewBox={`0 0 ${w} ${h}`}
          preserveAspectRatio="none"
          role="img"
          aria-label={`${label}趋势图`}
        >
          {zeroLine ? (
            <line
              className="rwb-strat-spark-ref"
              x1={0}
              y1={yAt(0).toFixed(1)}
              x2={w}
              y2={yAt(0).toFixed(1)}
              vectorEffect="non-scaling-stroke"
            />
          ) : null}
          <polygon className="rwb-strat-spark-area" points={area} />
          <polyline className="rwb-strat-spark-line" points={pts} fill="none" vectorEffect="non-scaling-stroke" />
        </svg>
        {hovered ? (
          <>
            <div className="rwb-strat-crosshair" style={{ left: `${pctLeft.toFixed(2)}%` }} />
            <div
              className={`rwb-strat-tooltip${pctLeft > 62 ? ' is-left' : ''}`}
              style={{ left: `${Math.min(96, Math.max(4, pctLeft)).toFixed(2)}%` }}
            >
              <div className="rwb-strat-tip-date rwb-strat-num">{hovered.date}</div>
              <div className="rwb-strat-tip-row">
                <span>{label}</span>
                <strong className="rwb-strat-num">{`${hovered.val.toFixed(2)}${unit}`}</strong>
              </div>
            </div>
          </>
        ) : null}
      </div>
      <div className="rwb-strat-chart-xaxis rwb-strat-num">
        <span>{valid[0].date.slice(5)}</span>
        <span>{valid[valid.length - 1].date.slice(5)}</span>
      </div>
    </div>
  );
});

interface NormalizedPulseIndicator {
  key: string;
  label: string;
  unit: string;
  digits: number;
  zeroLine: boolean;
  latest: number | null;
  delta: number | null;
  asOf: string;
  series60d: AnyRow[];
  series250d: AnyRow[];
}

function normalizeMacroPitPulse(raw: any): Record<string, NormalizedPulseIndicator> {
  const result: Record<string, NormalizedPulseIndicator> = {};
  const byKeySource: Record<string, any> = {};

  if (raw && typeof raw === 'object') {
    if (raw.series && typeof raw.series === 'object' && !Array.isArray(raw.series)) {
      for (const [k, v] of Object.entries(raw.series)) {
        byKeySource[k.toUpperCase()] = v;
      }
    }
    if (raw.indicators && typeof raw.indicators === 'object' && !Array.isArray(raw.indicators)) {
      for (const [k, v] of Object.entries(raw.indicators)) {
        byKeySource[k.toUpperCase()] = { ...(byKeySource[k.toUpperCase()] || {}), ...(v as object) };
      }
    }
    if (Array.isArray(raw.indicators)) {
      for (const item of raw.indicators) {
        if (!item || typeof item !== 'object') continue;
        const k = String(item.series_id || item.key || item.code || '').toUpperCase();
        if (k) byKeySource[k] = { ...(byKeySource[k] || {}), ...item };
      }
    }
    if (Array.isArray(raw.items)) {
      for (const item of raw.items) {
        if (!item || typeof item !== 'object') continue;
        const k = String(item.series_id || item.key || item.code || '').toUpperCase();
        if (k) byKeySource[k] = { ...(byKeySource[k] || {}), ...item };
      }
    }
    if (raw.latest && typeof raw.latest === 'object' && !Array.isArray(raw.latest)) {
      for (const [k, v] of Object.entries(raw.latest)) {
        const up = k.toUpperCase();
        if (typeof v === 'number' || typeof v === 'string') {
          byKeySource[up] = { ...(byKeySource[up] || {}), latest: v };
        } else if (v && typeof v === 'object') {
          byKeySource[up] = { ...(byKeySource[up] || {}), ...v };
        }
      }
    }
    for (const meta of PULSE_SERIES_META) {
      if (raw[meta.key] !== undefined && !byKeySource[meta.key]) {
        byKeySource[meta.key] = raw[meta.key];
      }
    }
  }

  for (const meta of PULSE_SERIES_META) {
    const src = byKeySource[meta.key];
    const pts250 = Array.isArray(src?.series_250d)
      ? src.series_250d
      : Array.isArray(src?.['250d'])
        ? src['250d']
        : Array.isArray(src?.points_250d)
          ? src.points_250d
          : Array.isArray(src?.points)
            ? src.points
            : Array.isArray(src)
              ? src
              : [];
    const pts60 = Array.isArray(src?.series_60d)
      ? src.series_60d
      : Array.isArray(src?.['60d'])
        ? src['60d']
        : Array.isArray(src?.points_60d)
          ? src.points_60d
          : pts250.slice(-60);
    const lastPt = pts60.length ? pts60[pts60.length - 1] : pts250.length ? pts250[pts250.length - 1] : null;
    const prevPt = pts60.length >= 2 ? pts60[pts60.length - 2] : pts250.length >= 2 ? pts250[pts250.length - 2] : null;
    const latest = toNum(src?.latest ?? src?.latest_value ?? src?.value ?? lastPt?.value);
    const prevVal = toNum(prevPt?.value);
    const delta = toNum(src?.delta ?? src?.chg ?? src?.change_1d ?? (latest !== null && prevVal !== null ? latest - prevVal : null));
    const asOf = fmtYmd(src?.as_of ?? src?.as_of_date ?? src?.latest_date ?? src?.date ?? lastPt?.date);
    result[meta.key] = {
      ...meta,
      latest,
      delta,
      asOf,
      series60d: pts60,
      series250d: pts250.length ? pts250 : pts60,
    };
  }
  return result;
}

function findAshareTiming(timingRows: AnyRow[]): AnyRow | null {
  if (!Array.isArray(timingRows) || !timingRows.length) return null;
  const matched = timingRows.find((r) => {
    const text = `${r?.entity_key || ''} ${r?.display_name || ''} ${r?.code || ''}`.toLowerCase();
    return /a股|沪深|hs300|csi300|000300|a_share|china_equity|cn_equity/.test(text);
  });
  return matched || timingRows[0] || null;
}

interface DualConsensusResult {
  tone: Tone;
  title: string;
  detail: string;
}

function evaluateDualConsensus({
  pitAvailable,
  pitEquityPct,
  regimeLabel,
  gsAvailable,
  gsRiskOff,
  gsAsharePosPct,
  sixStage,
}: {
  pitAvailable: boolean;
  pitEquityPct: number | null;
  regimeLabel: string;
  gsAvailable: boolean;
  gsRiskOff: boolean;
  gsAsharePosPct: number | null;
  sixStage: string;
}): DualConsensusResult {
  if (!pitAvailable && !gsAvailable) {
    return {
      tone: 'neutral',
      title: '双源数据待接入',
      detail: '本地 PIT 研究湖与国盛/华源数据源均暂不可用，请检查 WorkDisk 挂载或 DataHub 连接配置。',
    };
  }
  if (!pitAvailable) {
    return {
      tone: 'info',
      title: '单源运行中 · 国盛 / 华源',
      detail: `本地 PIT 研究湖暂未挂载；当前仅参考机构量化信号（${sixStage ? `六周期 ${sixStage}` : '宏观择时'}${gsRiskOff ? ' · 避险 ON' : ''}${gsAsharePosPct !== null ? ` · A股择时 ${gsAsharePosPct}%` : ''}）。`,
    };
  }
  if (!gsAvailable) {
    return {
      tone: 'info',
      title: '单源运行中 · 本地 PIT 研究湖',
      detail: `机构宏观源未连接，当前完全由本地 PIT 土壤与利率脉冲驱动（土壤 ${regimeLabel || '--'} · 权益预算 ${fmtPct(pitEquityPct, 1, false)}）。`,
    };
  }

  const regimeLower = regimeLabel.toLowerCase();
  const pitStance: 'bullish' | 'defensive' | 'neutral' =
    (pitEquityPct !== null && pitEquityPct >= 55) || /bull|uptrend|risk_on|强势|进攻/.test(regimeLower)
      ? 'bullish'
      : (pitEquityPct !== null && pitEquityPct <= 35) || /bear|downtrend|crisis|crash|risk_off|防御|熊/.test(regimeLower)
        ? 'defensive'
        : 'neutral';

  const gsStance: 'bullish' | 'defensive' | 'neutral' =
    gsRiskOff || (gsAsharePosPct !== null && gsAsharePosPct <= 35)
      ? 'defensive'
      : gsAsharePosPct !== null && gsAsharePosPct >= 60
        ? 'bullish'
        : 'neutral';

  const gap = pitEquityPct !== null && gsAsharePosPct !== null ? Math.abs(pitEquityPct - gsAsharePosPct) : 0;
  const summaryNumbers = `PIT 权益预算 ${fmtPct(pitEquityPct, 1, false)}（${regimeLabel || '--'}） vs 国盛 A 股择时 ${gsAsharePosPct !== null ? `${gsAsharePosPct}%` : '--'}${gsRiskOff ? '（避险 ON）' : ''}`;

  if (
    (pitStance === 'bullish' && gsStance === 'defensive') ||
    (pitStance === 'defensive' && gsStance === 'bullish') ||
    gap >= 25
  ) {
    return {
      tone: 'warning',
      title: '双源分歧 · 建议核对风格与流动性',
      detail: `${summaryNumbers}。两套模型风险预算分歧较大（差值 ${gap.toFixed(1)}%），请重点核查宽基剪刀差与中债/信用利差脉冲。`,
    };
  }
  if (pitStance === 'bullish' && gsStance === 'bullish') {
    return {
      tone: 'success',
      title: '双源共振偏多',
      detail: `${summaryNumbers}。本地实证土壤与机构量化模型同向进攻，可按权益风险预算积极布局主线风格。`,
    };
  }
  if (pitStance === 'defensive' && gsStance === 'defensive') {
    return {
      tone: 'info',
      title: '双源共振防御',
      detail: `${summaryNumbers}。两套模型同步提示收缩权益暴露，优先保留国债防御盾、黄金对冲与现金仓位。`,
    };
  }
  return {
    tone: 'neutral',
    title: '双源中性均衡',
    detail: `${summaryNumbers}。当前处于震荡过渡区间，严守单笔止损预算，侧重结构性风格与低拥挤行业轮动。`,
  };
}

export function StrategyMacroWorkspace({
  loading = false,
  macroLoading = false,
  creatingDraft = false,
  error = '',
  profile = 'aggressive',
  overview = null,
  alerts = null,
  macroSixCycle = [],
  macroImpliedCycle = [],
  macroGoldDaily = [],
  macroGoldKline = [],
  macroMultiAsset = [],
  macroUsdLiquidity = [],
  macroForeignSentiment = [],
  macroTiming = [],
  gsStyleRotation = [],
  onProfileChange = NOOP,
  onRefresh = NOOP,
  onOpenAsset,
  onSendToEtfSim,
  onCreateReportDraft,
}: StrategyMacroWorkspaceProps) {
  const [sixSeriesId, setSixSeriesId] = useState<'dr007' | 'money' | 'credit' | 'growth'>('dr007');
  const [pulseSeriesKey, setPulseSeriesKey] = useState<string>('CN_BOND_10Y');
  const [pulseWindow, setPulseWindow] = useState<'60d' | '250d'>('60d');
  const [draftPending, setDraftPending] = useState(false);

  const urgentMacroAlerts = useMemo(() => {
    const list: AnyRow[] = Array.isArray(alerts?.alerts) ? alerts.alerts : [];
    return list.filter((item) => item?.kind === 'regime_shift_alert' || item?.severity === 'critical');
  }, [alerts?.alerts]);

  const handleCreateMacroDraft = async () => {
    if (!onCreateReportDraft) return;
    setDraftPending(true);
    try {
      await onCreateReportDraft({ profile });
    } catch (err: any) {
      notifyToast(String(err?.message || '生成配置周报草稿失败'), { tone: 'error' });
    } finally {
      setDraftPending(false);
    }
  };

  const pitAvailable = Boolean(overview && overview.available !== false);
  const marketState = overview?.market_state || {};
  const allocation = overview?.allocation || {};
  const assetBar = allocation.asset_bar || {
    equity_pct: 0,
    bond_pct: 0,
    gold_pct: 0,
    cash_pct: 100,
  };

  const sixLatest = macroSixCycle.length ? macroSixCycle[macroSixCycle.length - 1] : null;
  const impliedLatest = macroImpliedCycle.length ? macroImpliedCycle[0] : null;
  const multiStrategies = useMemo(
    () => (Array.isArray(macroMultiAsset) ? macroMultiAsset.filter((r) => r?.category === 'strategy') : []),
    [macroMultiAsset],
  );
  const multiWeights = useMemo(
    () =>
      (Array.isArray(macroMultiAsset) ? macroMultiAsset : [])
        .filter((r) => r?.category !== 'strategy')
        .sort(
          (a, b) =>
            (toNum(b?.weight) ?? 0) - (toNum(a?.weight) ?? 0) ||
            (toNum(b?.cycle_weight) ?? 0) - (toNum(a?.cycle_weight) ?? 0),
        ),
    [macroMultiAsset],
  );
  const gsRiskOff = useMemo(
    () => multiStrategies.some((s) => s?.risk_off === 1 || s?.risk_off === true),
    [multiStrategies],
  );
  const aShareTiming = useMemo(() => findAshareTiming(macroTiming), [macroTiming]);
  const gsAsharePosPct = normalizePosPct(aShareTiming?.position);

  const goldDailySorted = useMemo(
    () =>
      [...(Array.isArray(macroGoldDaily) ? macroGoldDaily : [])]
        .filter((r) => r && typeof r === 'object')
        .sort((a, b) => String(a.bar_date || a.date || '').localeCompare(String(b.bar_date || b.date || ''))),
    [macroGoldDaily],
  );
  const goldKlineSorted = useMemo(
    () =>
      [...(Array.isArray(macroGoldKline) ? macroGoldKline : [])]
        .filter((r) => r && typeof r === 'object' && toNum(r.bid_close ?? r.close) !== null)
        .sort((a, b) => String(a.bar_date || a.date || '').localeCompare(String(b.bar_date || b.date || ''))),
    [macroGoldKline],
  );
  const goldLatest = goldDailySorted.length ? goldDailySorted[goldDailySorted.length - 1] : null;
  const goldLastBar = goldKlineSorted.length ? goldKlineSorted[goldKlineSorted.length - 1] : null;
  const goldFirstBar = goldKlineSorted.length >= 2 ? goldKlineSorted[0] : null;
  const goldClose = toNum(goldLastBar?.bid_close ?? goldLastBar?.close);
  const goldFirstClose = toNum(goldFirstBar?.bid_close ?? goldFirstBar?.close);
  const gold60Ret =
    goldClose !== null && goldFirstClose !== null && goldFirstClose > 0
      ? ((goldClose - goldFirstClose) / goldFirstClose) * 100
      : null;
  const goldLatestVol =
    [...goldKlineSorted].reverse().find((r) => toNum(r.comex_volume) !== null)?.comex_volume ?? null;
  const goldFused = toNum(goldLatest?.fused_signal);
  const goldSignalLabel = goldFused === null ? '--' : goldFused > 0 ? '看多' : goldFused < 0 ? '偏空' : '中性';
  const goldSignalTone: Tone = goldFused === null ? 'neutral' : goldFused > 0 ? 'success' : goldFused < 0 ? 'danger' : 'neutral';
  const goldNormalized = useMemo(
    () => goldKlineSorted.map((r) => ({ date: r.bar_date || r.date, close: toNum(r.bid_close ?? r.close) })),
    [goldKlineSorted],
  );

  const gsAvailable =
    macroSixCycle.length > 0 ||
    macroImpliedCycle.length > 0 ||
    macroMultiAsset.length > 0 ||
    macroTiming.length > 0 ||
    goldDailySorted.length > 0;

  const hasAnyData = Boolean(overview) || gsAvailable;

  const consensus = useMemo(
    () =>
      evaluateDualConsensus({
        pitAvailable,
        pitEquityPct: toNum(assetBar.equity_pct),
        regimeLabel: String(marketState.regime_label || ''),
        gsAvailable,
        gsRiskOff,
        gsAsharePosPct,
        sixStage: sixLatest ? `Stage ${sixLatest.stage ?? '--'}` : '',
      }),
    [pitAvailable, assetBar.equity_pct, marketState.regime_label, gsAvailable, gsRiskOff, gsAsharePosPct, sixLatest],
  );

  const broadIndexRows = useMemo(() => {
    const raw = marketState.index_trend_scores;
    const map: Record<string, number | null> = {};
    if (Array.isArray(raw)) {
      for (const item of raw) {
        if (!item || typeof item !== 'object') continue;
        const code = String(item.symbol || item.code || item.index_code || '').toUpperCase();
        if (code) map[code] = toNum(item.score ?? item.trend_score ?? item.value);
      }
    } else if (raw && typeof raw === 'object') {
      for (const [k, v] of Object.entries(raw)) {
        const up = k.toUpperCase();
        map[up] = typeof v === 'object' && v !== null ? toNum((v as AnyRow).score ?? (v as AnyRow).trend_score ?? (v as AnyRow).value) : toNum(v);
      }
    }
    return BROAD_INDICES.map((idx) => ({
      ...idx,
      score: map[idx.code] ?? map[idx.code.slice(0, 6)] ?? null,
    }));
  }, [marketState.index_trend_scores]);

  const pulseMap = useMemo(() => normalizeMacroPitPulse(overview?.macro_pit_pulse), [overview?.macro_pit_pulse]);
  const activePulse = pulseMap[pulseSeriesKey] || pulseMap.CN_BOND_10Y;
  const activePulseRows = pulseWindow === '250d' ? activePulse.series250d : activePulse.series60d;

  const sixActiveOpt = SIX_CYCLE_SERIES_OPTS.find((o) => o.id === sixSeriesId) || SIX_CYCLE_SERIES_OPTS[0];
  const sixRecItems = String(sixLatest?.recommend_assets || '')
    .split(/[、,，\s]+/)
    .filter(Boolean);

  const impliedProbs = useMemo(
    () =>
      impliedLatest
        ? [1, 2, 3, 4, 5, 6].map((idx) => ({
            stage: idx,
            label: `S${idx} ${STAGE_NAMES[idx]}`,
            val: toNum(impliedLatest[`p${idx}`]) ?? 0,
            chg: toNum(impliedLatest[`p${idx}_chg_1w`]),
            isImplied: Math.round(toNum(impliedLatest.implied_stage) ?? -1) === idx,
            isTrue: Math.round(toNum(impliedLatest.true_stage) ?? -1) === idx,
          }))
        : [],
    [impliedLatest],
  );

  const usdLatest = macroUsdLiquidity.length ? macroUsdLiquidity[macroUsdLiquidity.length - 1] : null;
  const foreignLatest = macroForeignSentiment.length
    ? macroForeignSentiment[macroForeignSentiment.length - 1]
    : null;

  const multiCols: DataTableColumn[] = [
    { key: 'name', label: '标的', align: 'left' },
    { key: 'category', label: '大类', align: 'left' },
    { key: 'weight', label: '综合权重', align: 'right' },
    { key: 'bar', label: '占比', align: 'left' },
    { key: 'chg1w', label: '周变动', align: 'right' },
    { key: 'cycleWeight', label: '六周期权重', align: 'right' },
  ];

  const multiTableRows: DataTableRow[] = multiWeights.map((r, idx) => {
    const w = toNum(r.weight);
    const cw = toNum(r.cycle_weight);
    const wPct = w !== null ? (w <= 1.0001 ? w * 100 : w) : null;
    const cwPct = cw !== null ? (cw <= 1.0001 ? cw * 100 : cw) : null;
    const wChg = toNum(r.weight_chg_1w);
    const wChgPct = wChg !== null ? (Math.abs(wChg) <= 1.0001 ? wChg * 100 : wChg) : null;
    const code = String(r.code || r.symbol || '').trim();
    const displayName = String(r.display_name || r.entity_key || code || '--');
    return {
      id: String(r.entity_key || code || idx),
      cells: {
        name:
          code && onOpenAsset ? (
            <button
              type="button"
              className="rwb-strat-sym-btn"
              onClick={() => onOpenAsset(code)}
              data-tooltip={`查看 ${displayName} (${code})`}
            >
              <span>{displayName}</span>
              <span className="rwb-strat-muted rwb-strat-num">{code}</span>
            </button>
          ) : (
            <strong>{displayName}</strong>
          ),
        category: <Badge tone="neutral" size="sm">{r.category || '--'}</Badge>,
        weight: <strong className="rwb-strat-num">{wPct !== null ? `${wPct.toFixed(1)}%` : '--'}</strong>,
        bar: (
          <span className="rwb-strat-bar-track" style={{ display: 'block', minWidth: '4.5rem' }}>
            <span
              className="rwb-strat-bar-fill"
              style={{ width: `${wPct !== null ? Math.min(100, Math.max(0, wPct)) : 0}%` }}
            />
          </span>
        ),
        chg1w: <span className={pctToneClass(wChgPct)}>{fmtPct(wChgPct, 2, true)}</span>,
        cycleWeight: <span className="rwb-strat-num">{cwPct !== null ? `${cwPct.toFixed(1)}%` : '--'}</span>,
      },
    };
  });

  const pulseTiles = [
    {
      key: 'CN_BOND_10Y',
      label: '中债 10Y / 30Y',
      value: `${fmtNum(pulseMap.CN_BOND_10Y.latest, 2)}%`,
      sub: `30Y ${fmtNum(pulseMap.CN_BOND_30Y.latest, 2)}%`,
    },
    {
      key: 'CN_BOND_10Y_2Y',
      label: '期限利差 10Y-2Y',
      value: `${fmtNum(pulseMap.CN_BOND_10Y_2Y.latest, 2, true)}%`,
      sub: pulseMap.CN_BOND_10Y_2Y.delta !== null ? `日变动 ${fmtNum(pulseMap.CN_BOND_10Y_2Y.delta, 2, true)}` : pulseMap.CN_BOND_10Y_2Y.asOf,
    },
    {
      key: 'CN_US_10Y_SPREAD',
      label: '中美 10Y 利差',
      value: `${fmtNum(pulseMap.CN_US_10Y_SPREAD.latest, 2, true)}%`,
      sub: pulseMap.CN_US_10Y_SPREAD.delta !== null ? `日变动 ${fmtNum(pulseMap.CN_US_10Y_SPREAD.delta, 2, true)}` : pulseMap.CN_US_10Y_SPREAD.asOf,
    },
    {
      key: 'US_HY_CREDIT_OAS',
      label: '美 HY OAS / VIX',
      value: `${fmtNum(pulseMap.US_HY_CREDIT_OAS.latest, 2)}%`,
      sub: `VIX ${fmtNum(pulseMap.US_VIX_INDEX.latest, 1)}`,
    },
    {
      key: 'CN_M1_M2_SCISSORS',
      label: 'M1-M2 剪刀差',
      value: `${fmtNum(pulseMap.CN_M1_M2_SCISSORS.latest, 2, true)}%`,
      sub: pulseMap.CN_M1_M2_SCISSORS.asOf,
    },
    {
      key: 'CN_MARGIN_BALANCE_TOTAL_YI',
      label: '两融 / 南向净买',
      value: pulseMap.CN_MARGIN_BALANCE_TOTAL_YI.latest !== null ? `${fmtNum(pulseMap.CN_MARGIN_BALANCE_TOTAL_YI.latest, 0)}亿` : '--',
      sub:
        pulseMap.HK_SOUTHBOUND_NET_BUY.latest !== null
          ? `南向 ${fmtNum(pulseMap.HK_SOUTHBOUND_NET_BUY.latest, 1, true)}亿`
          : '南向 --',
    },
  ];

  const topGsStyles = useMemo(() => {
    if (!Array.isArray(gsStyleRotation) || !gsStyleRotation.length) return [];
    return [...gsStyleRotation]
      .sort((a, b) => {
        const ra = toNum(a?.rank ?? a?.composite_rank);
        const rb = toNum(b?.rank ?? b?.composite_rank);
        if (ra !== null && rb !== null) return ra - rb;
        const sa = toNum(a?.composite ?? a?.composite_score ?? a?.score) ?? -Infinity;
        const sb = toNum(b?.composite ?? b?.composite_score ?? b?.score) ?? -Infinity;
        return sb - sa;
      })
      .slice(0, 8);
  }, [gsStyleRotation]);

  const normalizeDraftWeights = (
    items: Array<{ symbol: string; name?: string; weight_pct: number }>,
  ) => {
    const sum = items.reduce((acc, item) => acc + Math.max(0, item.weight_pct), 0);
    if (sum <= 0) return [];
    const scaled = items.map((item) => ({
      ...item,
      weight_pct: Number(((Math.max(0, item.weight_pct) / sum) * 100).toFixed(1)),
    }));
    const roundedSum = scaled.reduce((acc, item) => acc + item.weight_pct, 0);
    const diff = Number((100 - roundedSum).toFixed(1));
    if (scaled.length && Math.abs(diff) >= 0.05) {
      scaled[0].weight_pct = Number(Math.max(0.1, scaled[0].weight_pct + diff).toFixed(1));
    }
    return scaled;
  };

  const handleSendPitBudgetToSim = () => {
    if (!onSendToEtfSim) return;
    const raw = [
      { symbol: '510300.SH', name: '沪深300ETF', weight_pct: toNum(assetBar.equity_pct) ?? 0 },
      { symbol: '511260.SH', name: '十年国债ETF', weight_pct: toNum(assetBar.bond_pct) ?? 0 },
      { symbol: '518880.SH', name: '黄金ETF', weight_pct: toNum(assetBar.gold_pct) ?? 0 },
      { symbol: 'CASH_CN', name: '现金(中债1Y)', weight_pct: toNum(assetBar.cash_pct) ?? 0 },
    ].filter((item) => item.weight_pct > 0);
    if (raw.length < 2) return;
    onSendToEtfSim({
      name: `PIT ${profile === 'balanced' ? '均衡' : '进攻'}风险预算`,
      holdings: normalizeDraftWeights(raw),
    });
  };

  const handleSendGsMultiToSim = () => {
    if (!onSendToEtfSim || !multiWeights.length) return;
    const buckets = new Map<string, { symbol: string; name: string; weight: number }>();
    const add = (symbol: string, name: string, weight: number) => {
      if (weight <= 0) return;
      const prev = buckets.get(symbol);
      if (prev) prev.weight += weight;
      else buckets.set(symbol, { symbol, name, weight });
    };
    for (const r of multiWeights) {
      const w = toNum(r.weight);
      if (w === null || w <= 0) continue;
      const wPct = w <= 1.0001 ? w * 100 : w;
      const rawCode = String(r.code || r.symbol || '').trim().toUpperCase();
      if (/^((51|56|58|15)\d{4}\.(SH|SZ)|CASH_CN)$/.test(rawCode)) {
        add(rawCode, String(r.display_name || rawCode), wPct);
        continue;
      }
      const text = `${r.entity_key || ''} ${r.display_name || ''} ${r.category || ''}`.toLowerCase();
      if (/恒生科技|hstech/.test(text)) add('513180.SH', '恒生科技指数ETF', wPct);
      else if (/港股|恒生|hsi/.test(text)) add('159920.SZ', '恒生ETF', wPct);
      else if (/纳指|纳斯达克|nasdaq/.test(text)) add('513100.SH', '纳指ETF', wPct);
      else if (/标普|美股|spx|us/.test(text)) add('513500.SH', '标普500ETF', wPct);
      else if (/日经|日股|nikkei/.test(text)) add('513520.SH', '日经ETF', wPct);
      else if (/可转债|转债/.test(text)) add('511380.SH', '可转债ETF', wPct);
      else if (/30年|超长债/.test(text)) add('511090.SH', '30年国债ETF', wPct);
      else if (/国债|长债|固收|利率债|bond/.test(text)) add('511260.SH', '十年国债ETF', wPct);
      else if (/黄金|gold|xau/.test(text)) add('518880.SH', '黄金ETF', wPct);
      else if (/商品|能源|原油|有色|commodity/.test(text)) add('159981.SZ', '能源化工ETF', wPct);
      else if (/现金|货基|短债|cash|短融/.test(text)) add('CASH_CN', '现金(中债1Y)', wPct);
      else if (/红利|高股息|dividend/.test(text)) add('510880.SH', '红利ETF', wPct);
      else if (/中证1000|小盘/.test(text)) add('512100.SH', '中证1000ETF', wPct);
      else if (/中证500|中盘/.test(text)) add('510500.SH', '中证500ETF', wPct);
      else if (/创业板|成长/.test(text)) add('159915.SZ', '创业板ETF', wPct);
      else add('510300.SH', '沪深300ETF', wPct);
    }
    const sorted = [...buckets.values()].sort((a, b) => b.weight - a.weight).slice(0, 8);
    if (sorted.length < 2) return;
    onSendToEtfSim({
      name: '国盛多资产权重配置',
      holdings: normalizeDraftWeights(
        sorted.map((item) => ({
          symbol: item.symbol,
          name: item.name,
          weight_pct: item.weight,
        })),
      ),
    });
  };

  return (
    <div className="rwb-strat-root" data-strategy-macro-workspace="true">
      <header className="rwb-strat-header rwb-sticky-page-head">
        <div className="rwb-strat-title-group">
          <p className="rwb-strat-eyebrow">STRATEGY · MACRO &amp; ALLOCATION</p>
          <div className="rwb-strat-title-row">
            <ShellIcon name="navStrategy" />
            <h1>宏观与配置</h1>
            {marketState.regime_label ? (
              <Badge tone="neutral" size="sm">{marketState.regime_label}</Badge>
            ) : null}
            {marketState.as_of_date ? (
              <span className="rwb-strat-muted rwb-strat-num">{marketState.as_of_date}</span>
            ) : null}
          </div>
        </div>
        <div className="rwb-strat-header-actions">
          <SegmentedControl
            label="配置风险偏好"
            hideLegend
            size="sm"
            value={profile}
            options={[
              { value: 'aggressive', label: '进攻配置' },
              { value: 'balanced', label: '均衡配置' },
            ]}
            onChange={(next) => onProfileChange(next as 'aggressive' | 'balanced')}
          />
          {onCreateReportDraft ? (
            <Button
              size="sm"
              variant="secondary"
              pending={draftPending || creatingDraft}
              disabled={draftPending || creatingDraft}
              data-macro-report-draft=""
              onClick={() => { void handleCreateMacroDraft(); }}
            >
              <ShellIcon name="document" />
              <span>生成配置周报草稿 →</span>
            </Button>
          ) : null}
          <RefreshButton label="刷新宏观" loading={loading || macroLoading} onClick={() => onRefresh()} />
        </div>
      </header>

      {urgentMacroAlerts.length > 0 ? (
        <StatusBanner
          tone={urgentMacroAlerts.some((a) => a.severity === 'critical') ? 'danger' : 'warning'}
          title={
            urgentMacroAlerts.length === 1
              ? String(urgentMacroAlerts[0].title || '策略风控预警')
              : `检测到 ${urgentMacroAlerts.length} 项高优先级策略预警`
          }
          data-macro-alert-banner=""
          actions={
            <a className="rwb-strat-inline-link" href="#/simulation/journal">
              前往持仓与风控处理 →
            </a>
          }
        >
          {urgentMacroAlerts
            .slice(0, 2)
            .map((a) => String(a.detail || a.title || ''))
            .filter(Boolean)
            .join('；')}
          {urgentMacroAlerts.length > 2 ? ` 等共 ${urgentMacroAlerts.length} 项` : ''}
        </StatusBanner>
      ) : null}

      {error ? (
        <StatusBanner tone="danger" title="宏观与配置数据加载异常">
          {error}
        </StatusBanner>
      ) : null}

      {(loading || macroLoading) && !hasAnyData ? (
        <StateView variant="loading" layout="cards" title="正在同步宏观与大类配置数据" />
      ) : (
        <>
          {/* TIER 1: 大类配置双源共识台 */}
          <section className="rwb-strat-tier" aria-label="大类配置双源共识台">
            <StatusBanner
              tone={consensus.tone}
              title={consensus.title}
              data-dual-consensus={consensus.tone}
            >
              {consensus.detail}
            </StatusBanner>

            <div className="rwb-strat-grid-2">
              {/* Left Card: Local PIT Soil & Risk Budget */}
              <GlassCard
                title="本地 PIT 实证土壤与风险预算"
                subtitle={
                  pitAvailable
                    ? `截至 ${marketState.as_of_date || '--'} · ${allocation.regime_headline || 'Meta-Regime 动态预算'}`
                    : '本地 WorkDisk PIT 研究湖状态'
                }
                actions={
                  <div className="rwb-strat-toolbar-group">
                    {marketState.hysteresis_confirm_days != null ? (
                      <Badge tone="neutral" size="sm">
                        滞回确认 <span className="rwb-strat-num">{marketState.hysteresis_confirm_days}D</span>
                      </Badge>
                    ) : null}
                    {onSendToEtfSim && pitAvailable ? (
                      <Button size="sm" variant="ghost" onClick={handleSendPitBudgetToSim}>
                        带入 ETF 组合模拟 →
                      </Button>
                    ) : null}
                  </div>
                }
              >
                {pitAvailable ? (
                  <>
                    <div className="rwb-strat-kpi-grid">
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">土壤状态</span>
                        <span className="rwb-strat-kpi-value">{marketState.regime_label || '--'}</span>
                        {marketState.sentiment_phase ? (
                          <span className="rwb-strat-kpi-sub">{marketState.sentiment_phase}</span>
                        ) : null}
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">趋势强度分</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">{fmtNum(marketState.trend_score, 1)}</span>
                        {marketState.multi_idx_above_ma20_ratio != null ? (
                          <span className="rwb-strat-kpi-sub rwb-strat-num">
                            MA20上方 {fmtPct(
                              toNum(marketState.multi_idx_above_ma20_ratio)! <= 1.0001
                                ? toNum(marketState.multi_idx_above_ma20_ratio)! * 100
                                : marketState.multi_idx_above_ma20_ratio,
                              0,
                              false,
                            )}
                          </span>
                        ) : null}
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">宽度 / 赚钱效应</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {fmtNum(marketState.breadth_score, 1)} / {fmtNum(marketState.money_effect_score, 1)}
                        </span>
                        <span className="rwb-strat-kpi-sub">市场广度与短线赚钱效应</span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">泡沫温度计</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">{fmtNum(marketState.bubble_temp_score, 1)}</span>
                        {assetBar.risk_multiplier != null ? (
                          <span className="rwb-strat-kpi-sub rwb-strat-num">风险乘数 {fmtNum(assetBar.risk_multiplier, 2)}x</span>
                        ) : null}
                      </div>
                    </div>

                    <div className="rwb-strat-alloc-bar" role="img" aria-label="股债金现风险预算配置条">
                      <div className="rwb-strat-alloc-seg equity" style={{ width: `${assetBar.equity_pct ?? 0}%` }} />
                      <div className="rwb-strat-alloc-seg bond" style={{ width: `${assetBar.bond_pct ?? 0}%` }} />
                      <div className="rwb-strat-alloc-seg gold" style={{ width: `${assetBar.gold_pct ?? 0}%` }} />
                      <div className="rwb-strat-alloc-seg cash" style={{ width: `${assetBar.cash_pct ?? 0}%` }} />
                    </div>

                    <div className="rwb-strat-alloc-legend">
                      <span className="rwb-strat-legend-item">
                        <span className="rwb-strat-swatch equity" />
                        权益预算 <strong className="rwb-strat-num">{fmtPct(assetBar.equity_pct, 1, false)}</strong>
                      </span>
                      <span className="rwb-strat-legend-item">
                        <span className="rwb-strat-swatch bond" />
                        国债防御 <strong className="rwb-strat-num">{fmtPct(assetBar.bond_pct, 1, false)}</strong>
                      </span>
                      <span className="rwb-strat-legend-item">
                        <span className="rwb-strat-swatch gold" />
                        黄金对冲 <strong className="rwb-strat-num">{fmtPct(assetBar.gold_pct, 1, false)}</strong>
                      </span>
                      <span className="rwb-strat-legend-item">
                        <span className="rwb-strat-swatch cash" />
                        现金货基 <strong className="rwb-strat-num">{fmtPct(assetBar.cash_pct, 1, false)}</strong>
                      </span>
                    </div>
                  </>
                ) : (
                  <StateView
                    variant="empty"
                    title="未检测到本地 PIT 研究湖"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>重新检测</Button>}
                  >
                    {overview?.reason || 'WorkDisk 未挂载或 PIT SQLite 不可读；右侧机构宏观信号仍独立运行。'}
                  </StateView>
                )}
              </GlassCard>

              {/* Right Card: GS / Huayuan Institutional Executive Summary */}
              <GlassCard
                title="国盛 / 华源机构配置摘要"
                subtitle={
                  sixLatest?.date
                    ? `截至 ${fmtYmd(sixLatest.date)} · 宏观六周期 × 跨资产择时`
                    : macroLoading
                      ? '正在同步机构量化信号…'
                      : '机构宏观择时总览'
                }
                actions={
                  gsAvailable ? (
                    <Badge tone={gsRiskOff ? 'danger' : 'success'} size="sm">
                      {gsRiskOff ? '避险开关 ON' : '避险开关 OFF'}
                    </Badge>
                  ) : null
                }
              >
                {gsAvailable ? (
                  <div className="rwb-strat-exec-list">
                    <div className="rwb-strat-exec-row">
                      <span className="rwb-strat-exec-key">宏观六周期</span>
                      <span className="rwb-strat-exec-val">
                        {sixLatest ? (
                          <>
                            <strong>Stage {String(sixLatest.stage ?? '--')} · {sixLatest.stage_name || STAGE_NAMES[Number(sixLatest.stage)] || '--'}</strong>
                            {sixRecItems.slice(0, 3).map((rec) => (
                              <Badge key={rec} tone="neutral" size="sm">{rec}</Badge>
                            ))}
                          </>
                        ) : (
                          '--'
                        )}
                      </span>
                    </div>
                    <div className="rwb-strat-exec-row">
                      <span className="rwb-strat-exec-key">隐含周期 vs 真实周期</span>
                      <span className="rwb-strat-exec-val rwb-strat-num">
                        {impliedLatest ? (
                          <>
                            <span>
                              隐含 S{Math.round(toNum(impliedLatest.implied_stage) || 0)} / 真实 S{Math.round(toNum(impliedLatest.true_stage) || 0)}
                            </span>
                            <Badge tone="neutral" size="sm">
                              偏离 {impliedLatest.error != null ? `${(Number(impliedLatest.error) * 100).toFixed(1)}%` : '--'}
                            </Badge>
                          </>
                        ) : (
                          '--'
                        )}
                      </span>
                    </div>
                    <div className="rwb-strat-exec-row">
                      <span className="rwb-strat-exec-key">A股 / 美股 / 黄金择时仓位</span>
                      <span className="rwb-strat-exec-val rwb-strat-num">
                        {macroTiming.length ? (
                          macroTiming.slice(0, 3).map((t) => {
                            const p = normalizePosPct(t.position);
                            return (
                              <span key={t.entity_key || t.display_name} className="rwb-strat-chip">
                                <span>{t.display_name || t.entity_key}</span>
                                <strong className={p !== null && p > 0 ? 'rwb-strat-pos' : ''}>
                                  {p !== null ? `${p}%` : '--'}
                                </strong>
                              </span>
                            );
                          })
                        ) : (
                          '--'
                        )}
                      </span>
                    </div>
                    <div className="rwb-strat-exec-row">
                      <span className="rwb-strat-exec-key">华源黄金七因子融合</span>
                      <span className="rwb-strat-exec-val">
                        <Badge tone={goldSignalTone} size="sm">
                          {goldSignalLabel}{goldFused !== null ? ` (${goldFused > 0 ? '+' : ''}${goldFused})` : ''}
                        </Badge>
                        {goldClose !== null ? (
                          <span className="rwb-strat-muted rwb-strat-num">XAU ${fmtPrice(goldClose)}</span>
                        ) : null}
                      </span>
                    </div>
                  </div>
                ) : macroLoading ? (
                  <StateView variant="loading" layout="feed" title="正在拉取机构配置摘要" />
                ) : (
                  <StateView
                    variant="empty"
                    title="未获取到国盛 / 华源配置信号"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>重试拉取</Button>}
                  >
                    若尚未配置机构量化数据源，可直接使用左侧本地 PIT 土壤与下方利率脉冲完成配置决策。
                  </StateView>
                )}
              </GlassCard>
            </div>
          </section>

          {/* TIER 2: 风格切分、利率脉冲与择时落地 */}
          <section className="rwb-strat-tier" aria-label="风格切分、利率脉冲与择时落地">
            <div className="rwb-strat-tier-head">
              <h2>风格切分、利率脉冲与择时落地</h2>
              <span className="rwb-strat-tier-meta">定权益风格 · 定债市久期 · 落地可买 ETF</span>
            </div>

            <div className="rwb-strat-grid-2">
              {/* Card A: Broad-Index Trend x Style Scissors */}
              <GlassCard
                title="宽基趋势 × 风格剪刀差"
                subtitle="四大宽基独立趋势分 · 大小盘/成长价值剪刀差 · 国盛风格轮动"
              >
                <div className="rwb-strat-bar-list">
                  {broadIndexRows.map((idx) => {
                    const s = idx.score;
                    const barW = s !== null ? Math.min(100, Math.max(0, s)) : 0;
                    const fillTone = s === null ? '' : s >= 60 ? ' tone-up' : s <= 35 ? ' tone-down' : '';
                    return (
                      <div className="rwb-strat-bar-row" key={idx.code}>
                        <span className="rwb-strat-bar-label">
                          {onOpenAsset ? (
                            <button
                              type="button"
                              className="rwb-strat-sym-btn"
                              onClick={() => onOpenAsset(idx.code)}
                            >
                              {idx.label}
                            </button>
                          ) : (
                            <strong>{idx.label}</strong>
                          )}
                          <span className="rwb-strat-muted rwb-strat-num">{idx.code.slice(0, 6)}</span>
                        </span>
                        <span className="rwb-strat-bar-track">
                          <span className={`rwb-strat-bar-fill${fillTone}`} style={{ width: `${barW}%` }} />
                        </span>
                        <span className="rwb-strat-bar-val rwb-strat-num">{fmtNum(s, 1)}</span>
                      </div>
                    );
                  })}
                </div>

                <div className="rwb-strat-kpi-grid" style={{ marginTop: 'var(--space-3)' }}>
                  <div className="rwb-strat-kpi-tile">
                    <span className="rwb-strat-kpi-label">20D 大小盘剪刀差</span>
                    <span className={`rwb-strat-kpi-value ${pctToneClass(marketState.large_vs_small_20d)}`}>
                      {fmtPct(marketState.large_vs_small_20d)}
                    </span>
                    <span className="rwb-strat-kpi-sub">正值偏大盘 · 负值偏小盘</span>
                  </div>
                  <div className="rwb-strat-kpi-tile">
                    <span className="rwb-strat-kpi-label">20D 成长 / 价值剪刀差</span>
                    <span className={`rwb-strat-kpi-value ${pctToneClass(marketState.growth_vs_value_20d)}`}>
                      {fmtPct(marketState.growth_vs_value_20d)}
                    </span>
                    <span className="rwb-strat-kpi-sub">正值偏成长 · 负值偏价值</span>
                  </div>
                </div>

                {topGsStyles.length > 0 ? (
                  <div style={{ marginTop: 'var(--space-3)' }}>
                    <div className="rwb-strat-chart-title" style={{ marginBottom: 'var(--space-1-5)' }}>
                      国盛风格轮动靠前因子
                    </div>
                    <div className="rwb-strat-pill-row">
                      {topGsStyles.map((item, i) => {
                        const name = String(item.display_name || item.style || item.name || item.entity_key || `风格${i + 1}`);
                        const rank = toNum(item.rank ?? item.composite_rank);
                        const score = toNum(item.composite ?? item.composite_score ?? item.score);
                        const odds = toNum(item.odds ?? item.odds_score);
                        const crowding = toNum(item.crowding ?? item.crowding_score);
                        const tip = [
                          rank !== null ? `排名 #${rank}` : '',
                          score !== null ? `综合 ${score.toFixed(2)}` : '',
                          odds !== null ? `赔率 ${odds.toFixed(2)}` : '',
                          crowding !== null ? `拥挤 ${crowding.toFixed(2)}` : '',
                        ]
                          .filter(Boolean)
                          .join(' · ');
                        return (
                          <span key={`${name}-${i}`} className="rwb-strat-chip" data-tooltip={tip || undefined}>
                            <span>{name}</span>
                            {rank !== null ? (
                              <strong className="rwb-strat-num">#{rank}</strong>
                            ) : score !== null ? (
                              <strong className={pctToneClass(score)}>{score.toFixed(2)}</strong>
                            ) : null}
                          </span>
                        );
                      })}
                    </div>
                  </div>
                ) : null}
              </GlassCard>

              {/* Card B: Local PIT Rate Curve, Risk Premium & Liquidity Pulse */}
              <GlassCard
                title="本地 PIT 利率曲线、风险溢价与资金脉冲"
                subtitle="全本地 SQLite 驱动 · 断网可用 · 点击指标卡切换趋势曲线"
                actions={
                  <SegmentedControl
                    label="利率脉冲时间窗"
                    hideLegend
                    size="sm"
                    value={pulseWindow}
                    options={[
                      { value: '60d', label: '60D' },
                      { value: '250d', label: '250D' },
                    ]}
                    onChange={(next) => setPulseWindow(next as '60d' | '250d')}
                  />
                }
              >
                <div className="rwb-strat-grid-3">
                  {pulseTiles.map((tile) => {
                    const isActive = pulseSeriesKey === tile.key;
                    return (
                      <button
                        key={tile.key}
                        type="button"
                        className={`rwb-strat-kpi-tile is-interactive${isActive ? ' is-active' : ''}`}
                        aria-pressed={isActive}
                        onClick={() => setPulseSeriesKey(tile.key)}
                      >
                        <span className="rwb-strat-kpi-label">{tile.label}</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">{tile.value}</span>
                        <span className="rwb-strat-kpi-sub rwb-strat-num">{tile.sub}</span>
                      </button>
                    );
                  })}
                </div>

                <div className="rwb-strat-chart-head">
                  <span className="rwb-strat-chart-title">
                    {activePulse.label} · 近 {pulseWindow === '250d' ? '250' : '60'} 日走势
                  </span>
                  <div className="rwb-strat-pill-row">
                    {(['CN_BOND_30Y', 'US_VIX_INDEX', 'HK_SOUTHBOUND_NET_BUY'] as const).map((extraKey) => {
                      const meta = pulseMap[extraKey];
                      return (
                        <button
                          key={extraKey}
                          type="button"
                          className={`rwb-strat-filter-pill${pulseSeriesKey === extraKey ? ' is-active' : ''}`}
                          onClick={() => setPulseSeriesKey(extraKey)}
                        >
                          {meta.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <StrategySeriesChart
                  rows={activePulseRows}
                  valueKey="value"
                  zeroLine={activePulse.zeroLine}
                  tone="accent"
                  label={activePulse.label}
                  unit={activePulse.unit}
                  maxPoints={pulseWindow === '250d' ? 250 : 60}
                />
              </GlassCard>
            </div>

            {/* Multi-Asset ETF Weights + Cross-Asset Timing */}
            <div className="rwb-strat-grid-2">
              <GlassCard
                title="多资产 ETF 配置权重"
                subtitle={
                  macroMultiAsset[0]
                    ? `截至 ${fmtYmd(macroMultiAsset[0].latest_date || macroMultiAsset[0].as_of)}`
                    : macroLoading
                      ? '同步中…'
                      : '国盛多资产权重模型'
                }
                actions={
                  onSendToEtfSim && multiWeights.length > 0 ? (
                    <Button size="sm" variant="ghost" onClick={handleSendGsMultiToSim}>
                      带入 ETF 组合模拟 →
                    </Button>
                  ) : null
                }
              >
                {multiStrategies.length > 0 ? (
                  <div className="rwb-strat-pill-row" style={{ marginBottom: 'var(--space-2-5)' }}>
                    {multiStrategies.map((s, idx) => (
                      <span key={s.display_name || idx} className="rwb-strat-chip">
                        <span>{s.display_name}</span>
                        <strong className="rwb-strat-num">
                          NAV {toNum(s.nav) !== null ? Number(s.nav).toFixed(3) : '--'}
                        </strong>
                        <span className={pctToneClass(s.nav_chg_1w)}>
                          周 {fmtNum(s.nav_chg_1w, 3, true)}
                        </span>
                        {s.risk_off === 1 ? <Badge tone="danger" size="sm">避险 ON</Badge> : null}
                      </span>
                    ))}
                  </div>
                ) : null}

                {multiTableRows.length > 0 ? (
                  <DataTable
                    ariaLabel="多资产 ETF 配置权重表"
                    columns={multiCols}
                    rows={multiTableRows}
                    dense
                  />
                ) : macroLoading ? (
                  <StateView variant="loading" layout="table" title="正在加载多资产配置权重" />
                ) : (
                  <StateView
                    variant="empty"
                    title="暂无多资产配置权重"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>刷新</Button>}
                  >
                    请检查国盛量化库连接状态。
                  </StateView>
                )}
              </GlassCard>

              <GlassCard
                title="大类资产量化择时信号"
                subtitle="A 股 · 美股 · 黄金 建议仓位与净值对照"
              >
                {macroTiming.length > 0 ? (
                  <div className="rwb-strat-timing-grid">
                    {macroTiming.map((r, idx) => {
                      const posPct = normalizePosPct(r.position) ?? 0;
                      const nav = toNum(r.nav);
                      const navChg = toNum(r.nav_chg_1w);
                      const bench = toNum(r.bench_nav);
                      const benchChg = toNum(r.bench_nav_chg_1w);
                      const code = String(r.code || '').trim();
                      return (
                        <article key={r.entity_key || r.display_name || idx} className="rwb-strat-timing-card">
                          <div className="rwb-strat-timing-head">
                            <strong>{r.display_name || r.entity_key}</strong>
                            {code && onOpenAsset ? (
                              <button
                                type="button"
                                className="rwb-strat-sym-btn rwb-strat-muted rwb-strat-num"
                                onClick={() => onOpenAsset(code)}
                              >
                                {code}
                              </button>
                            ) : (
                              <span className="rwb-strat-muted rwb-strat-num">{code}</span>
                            )}
                          </div>
                          <div className="rwb-strat-timing-head">
                            <span className="rwb-strat-muted">建议仓位</span>
                            <strong className={`rwb-strat-num${posPct > 0 ? ' rwb-strat-pos' : ''}`}>{posPct}%</strong>
                          </div>
                          <div className="rwb-strat-bar-track">
                            <span
                              className={`rwb-strat-bar-fill${posPct > 0 ? ' tone-up' : ''}`}
                              style={{ width: `${posPct}%` }}
                            />
                          </div>
                          <div className="rwb-strat-timing-kv rwb-strat-num">
                            <div>
                              <span>策略净值</span>
                              <strong>{nav !== null ? nav.toFixed(2) : '--'}</strong>
                              <em className={pctToneClass(navChg)}>{fmtNum(navChg, 3, true)}</em>
                            </div>
                            <div>
                              <span>基准净值</span>
                              <strong>{bench !== null ? bench.toFixed(2) : '--'}</strong>
                              <em className={pctToneClass(benchChg)}>{fmtNum(benchChg, 3, true)}</em>
                            </div>
                          </div>
                        </article>
                      );
                    })}
                  </div>
                ) : macroLoading ? (
                  <StateView variant="loading" layout="cards" title="正在加载择时信号" />
                ) : (
                  <StateView
                    variant="empty"
                    title="暂无量化择时信号"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>刷新</Button>}
                  />
                )}
              </GlassCard>
            </div>

            {/* Huayuan Gold 7-Factor + XAU Chart */}
            {(goldLatest || goldKlineSorted.length > 0) ? (
              <GlassCard
                title="华源黄金七因子择时 · 伦敦金 XAU"
                subtitle={
                  goldLatest?.bar_date
                    ? `截至 ${fmtYmd(goldLatest.bar_date)}`
                    : goldLastBar?.bar_date
                      ? `截至 ${fmtYmd(goldLastBar.bar_date)}`
                      : '黄金多维信号与近 60 日价格走势'
                }
                actions={
                  <Badge tone={goldSignalTone} size="sm">
                    融合信号 · {goldSignalLabel}
                    {goldFused !== null ? ` (${goldFused > 0 ? '+' : ''}${goldFused})` : ''}
                  </Badge>
                }
              >
                <div className="rwb-strat-gold-layout">
                  <div>
                    <div className="rwb-strat-grid-3">
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">伦敦金 XAU</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {goldClose !== null ? `$${fmtPrice(goldClose)}` : '--'}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">近 60 日涨幅</span>
                        <span className={`rwb-strat-kpi-value ${pctToneClass(gold60Ret)}`}>
                          {fmtPct(gold60Ret)}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">COMEX 成交量</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">{fmtMoney(goldLatestVol)}</span>
                      </div>
                    </div>
                    {goldLatest ? (
                      <div className="rwb-strat-gold-factors">
                        {GOLD_SEVEN_FACTORS.map(([key, label]) => {
                          const v = toNum(goldLatest[key]) ?? 0;
                          const cls = v > 0 ? 'is-bull' : v < 0 ? 'is-bear' : '';
                          const tag = v > 0 ? '多' : v < 0 ? '空' : '平';
                          return (
                            <span key={key} className={`rwb-strat-chip ${cls}`}>
                              <span>{label}</span>
                              <strong>{tag}</strong>
                            </span>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                  <div>
                    <StrategySeriesChart
                      rows={goldNormalized}
                      valueKey="close"
                      zeroLine={false}
                      tone={toneOf(gold60Ret)}
                      label="伦敦金 XAU"
                      unit=" USD"
                    />
                  </div>
                </div>
              </GlassCard>
            ) : null}
          </section>

          {/* TIER 3: 宏观周期与全球流动性底座 */}
          <section className="rwb-strat-tier" aria-label="宏观周期与全球流动性底座">
            <div className="rwb-strat-tier-head">
              <h2>宏观周期与全球流动性底座</h2>
              <span className="rwb-strat-tier-meta">国盛六周期 · 隐含周期 · 美元流动性 · 外资情绪与 5Y CDS</span>
            </div>

            <div className="rwb-strat-grid-2">
              {/* Macro Six-Cycle */}
              <GlassCard
                title="宏观六周期"
                subtitle={sixLatest ? `截至 ${fmtYmd(sixLatest.date)}` : macroLoading ? '同步中…' : '--'}
                actions={
                  <SegmentedControl
                    label="六周期走势指标"
                    hideLegend
                    size="sm"
                    value={sixSeriesId}
                    options={SIX_CYCLE_SERIES_OPTS.map((o) => ({ value: o.id, label: o.label }))}
                    onChange={(next) => setSixSeriesId(next as 'dr007' | 'money' | 'credit' | 'growth')}
                  />
                }
              >
                {sixLatest ? (
                  <>
                    <div className="rwb-strat-stage-hero">
                      <span className="rwb-strat-stage-code rwb-strat-num">
                        Stage {String(sixLatest.stage ?? '--')}
                      </span>
                      <div className="rwb-strat-stage-info">
                        <strong>
                          {sixLatest.stage_name || STAGE_NAMES[Number(sixLatest.stage)] || '阶段待更新'}
                        </strong>
                        <div className="rwb-strat-pill-row">
                          <span className="rwb-strat-muted">推荐</span>
                          {sixRecItems.length
                            ? sixRecItems.map((it) => (
                                <Badge key={it} tone="neutral" size="sm">{it}</Badge>
                              ))
                            : '--'}
                        </div>
                      </div>
                    </div>
                    <div className="rwb-strat-grid-4">
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">货币</span>
                        <span className={`rwb-strat-kpi-value ${pctToneClass(sixLatest.money)}`}>
                          {fmtNum(sixLatest.money, 2, true)}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">信用</span>
                        <span className={`rwb-strat-kpi-value ${pctToneClass(sixLatest.credit)}`}>
                          {fmtNum(sixLatest.credit, 2, true)}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">增长</span>
                        <span className={`rwb-strat-kpi-value ${pctToneClass(sixLatest.growth)}`}>
                          {fmtNum(sixLatest.growth, 2, true)}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">DR007</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {sixLatest.money_dr007_smoothed != null
                            ? `${Number(sixLatest.money_dr007_smoothed).toFixed(2)}%`
                            : '--'}
                        </span>
                      </div>
                    </div>
                    <StrategySeriesChart
                      rows={macroSixCycle}
                      valueKey={sixActiveOpt.field}
                      zeroLine={sixActiveOpt.zeroLine}
                      tone="accent"
                      label={sixActiveOpt.label}
                      unit={sixActiveOpt.unit}
                    />
                  </>
                ) : macroLoading ? (
                  <StateView variant="loading" layout="detail" title="正在加载宏观六周期" />
                ) : (
                  <StateView
                    variant="empty"
                    title="暂未获取到六周期数据"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>刷新</Button>}
                  />
                )}
              </GlassCard>

              {/* Market Implied Cycle */}
              <GlassCard
                title="市场隐含周期概率分布"
                subtitle={
                  impliedLatest
                    ? `截至 ${fmtYmd(impliedLatest.latest_date || impliedLatest.as_of)}`
                    : macroLoading
                      ? '同步中…'
                      : '--'
                }
              >
                {impliedLatest ? (
                  <>
                    <div className="rwb-strat-grid-3">
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">市场隐含阶段</span>
                        <span className="rwb-strat-kpi-value">
                          S{Math.round(toNum(impliedLatest.implied_stage) || 0)} · {STAGE_NAMES[Math.round(toNum(impliedLatest.implied_stage) || 0)] || '--'}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">宏观真实阶段</span>
                        <span className="rwb-strat-kpi-value">
                          S{Math.round(toNum(impliedLatest.true_stage) || 0)} · {STAGE_NAMES[Math.round(toNum(impliedLatest.true_stage) || 0)] || '--'}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">周期偏离度</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {impliedLatest.error != null ? `${(Number(impliedLatest.error) * 100).toFixed(1)}%` : '--'}
                        </span>
                      </div>
                    </div>
                    <div className="rwb-strat-prob-list">
                      {impliedProbs.map((p) => (
                        <div
                          key={p.stage}
                          className={`rwb-strat-prob-row${p.isImplied ? ' is-implied' : ''}${p.isTrue ? ' is-true' : ''}`}
                        >
                          <span className="rwb-strat-prob-lbl">
                            <span>{p.label}</span>
                            {p.isImplied ? <em className="rwb-strat-prob-tag">隐含</em> : null}
                            {p.isTrue ? <em className="rwb-strat-prob-tag">宏观</em> : null}
                          </span>
                          <span className="rwb-strat-bar-track">
                            <span
                              className="rwb-strat-bar-fill"
                              style={{ width: `${Math.min(100, Math.max(2, Math.round(p.val * 100)))}%` }}
                            />
                          </span>
                          <strong className="rwb-strat-num" style={{ textAlign: 'right' }}>
                            {(p.val * 100).toFixed(1)}%
                          </strong>
                          <span className={pctToneClass(p.chg)} style={{ textAlign: 'right' }}>
                            {p.chg !== null ? fmtPct(p.chg * 100, 1) : '--'}
                          </span>
                        </div>
                      ))}
                    </div>
                  </>
                ) : macroLoading ? (
                  <StateView variant="loading" layout="feed" title="正在加载市场隐含周期" />
                ) : (
                  <StateView
                    variant="empty"
                    title="暂无隐含周期数据"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>刷新</Button>}
                  />
                )}
              </GlassCard>

              {/* USD Liquidity */}
              <GlassCard
                title="美元流动性监测"
                subtitle={usdLatest ? `截至 ${fmtYmd(usdLatest.date)}` : macroLoading ? '同步中…' : '--'}
              >
                {usdLatest ? (
                  <>
                    <div className="rwb-strat-grid-3">
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">流动性总分</span>
                        <span className={`rwb-strat-kpi-value ${pctToneClass(usdLatest.total)}`}>
                          {fmtNum(usdLatest.total, 2, true)}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">净流动性 / 信贷</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {fmtNum(usdLatest.net_liquidity, 1, true)} / {fmtNum(usdLatest.fed_credit, 1, true)}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">预期 / 意外</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {fmtNum(usdLatest.market_implied, 1, true)} / {fmtNum(usdLatest.surprise, 1, true)}
                        </span>
                      </div>
                    </div>
                    <StrategySeriesChart
                      rows={macroUsdLiquidity}
                      valueKey="total"
                      zeroLine
                      tone={toneOf(usdLatest.total)}
                      label="美元流动性"
                    />
                  </>
                ) : macroLoading ? (
                  <StateView variant="loading" layout="detail" title="正在加载美元流动性" />
                ) : (
                  <StateView
                    variant="empty"
                    title="暂无美元流动性数据"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>刷新</Button>}
                  />
                )}
              </GlassCard>

              {/* Foreign Sentiment & China 5Y CDS */}
              <GlassCard
                title="外资情绪与中国主权 CDS"
                subtitle={foreignLatest ? `截至 ${fmtYmd(foreignLatest.date)}` : macroLoading ? '同步中…' : '--'}
              >
                {foreignLatest ? (
                  <>
                    <div className="rwb-strat-grid-3">
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">中国 5Y CDS</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {foreignLatest.china_cds != null ? `${Number(foreignLatest.china_cds).toFixed(2)} bp` : '--'}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">近 1 年分位</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {foreignLatest.cds_pct_1y != null
                            ? `${(Number(foreignLatest.cds_pct_1y) * 100).toFixed(1)}%`
                            : '--'}
                        </span>
                      </div>
                      <div className="rwb-strat-kpi-tile">
                        <span className="rwb-strat-kpi-label">CDS 5日均线</span>
                        <span className="rwb-strat-kpi-value rwb-strat-num">
                          {foreignLatest.china_cds_ma5 != null
                            ? `${Number(foreignLatest.china_cds_ma5).toFixed(2)} bp`
                            : '--'}
                        </span>
                      </div>
                    </div>
                    <StrategySeriesChart
                      rows={macroForeignSentiment}
                      valueKey="china_cds"
                      zeroLine={false}
                      tone="accent"
                      label="中国 5Y CDS"
                      unit=" bp"
                    />
                  </>
                ) : macroLoading ? (
                  <StateView variant="loading" layout="detail" title="正在加载外资情绪" />
                ) : (
                  <StateView
                    variant="empty"
                    title="暂无外资情绪数据"
                    action={<Button variant="secondary" size="sm" onClick={() => onRefresh()}>刷新</Button>}
                  />
                )}
              </GlassCard>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
