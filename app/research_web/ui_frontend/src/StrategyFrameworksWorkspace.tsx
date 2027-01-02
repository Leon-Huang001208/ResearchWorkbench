import { lazy, useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  Badge,
  Button,
  GlassCard,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import {
  DomainExtensionMount,
  DomainLazyPane,
  DomainModuleShell,
  domainFetchJson,
} from './vibe/DomainModuleShell';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import './styles/strategy-workspace.css';

const LazyEvolutionLabPanel = lazy(() => import('./vibe/EvolutionLabPanel'));
const LazyStrategyStudioWorkspace = lazy(() => import('./rsi600/StrategyStudioWorkspace'));

type AnyRow = Record<string, any>;

export interface StrategyFrameworksWorkspaceProps {
  loading?: boolean;
  error?: string;
  profile?: 'aggressive' | 'balanced';
  overview?: any | null;
  patterns?: any | null;
  factors?: any | null;
  industries?: any | null;
  vetoes?: any | null;
  gsIndustryEtfRotation?: any[];
  factorCategory?: string;
  factorAudit?: string;
  factorQuery?: string;
  factorSort?: string;
  industrySort?: string;
  vetoQuery?: string;
  vetoReason?: string;
  onProfileChange?: (profile: 'aggressive' | 'balanced') => void;
  onRefresh?: () => void;
  onFilterFactors?: (filters: {
    category?: string;
    audit_status?: string;
    q?: string;
    sort_by?: string;
  }) => void;
  onSortIndustries?: (sortBy: string) => void;
  onFilterVetoes?: (filters: { q?: string; reason?: string; offset?: number }) => void;
  onOpenAsset?: (symbol: string) => void;
  renderAlphaPurify?: () => ReactNode;
}

const NOOP = () => {};

function toNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function pctToneClass(v: unknown): string {
  const n = toNum(v);
  if (n === null || n === 0) return 'rwb-strat-num';
  return n > 0 ? 'rwb-strat-num rwb-strat-pos' : 'rwb-strat-num rwb-strat-neg';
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

function fmtProbPct(val: unknown, digits = 1): string {
  const n = toNum(val);
  if (n === null) return '--';
  const scaled = Math.abs(n) <= 1.0001 ? n * 100 : n;
  return `${scaled.toFixed(digits)}%`;
}

function decayBadgeMeta(status: string): { tone: Tone; label: string; short: string } {
  const s = String(status || '').toUpperCase();
  if (s === 'GREEN_HEALTHY' || s === 'GREEN') return { tone: 'success', label: '绿灯运行', short: '绿灯' };
  if (s === 'YELLOW_DECAY_WATCH' || s === 'YELLOW') return { tone: 'warning', label: '黄灯观察', short: '黄灯' };
  if (s === 'RED_SUSPEND' || s === 'RED') return { tone: 'danger', label: '红灯停用', short: '红灯' };
  return { tone: 'neutral', label: status || '--', short: status || '--' };
}

function auditBadgeMeta(status: string): { tone: Tone; label: string } {
  const s = String(status || '').toLowerCase();
  if (s === 'passed' || s === 'pass') return { tone: 'success', label: '实证通过' };
  if (s.includes('fail')) return { tone: 'danger', label: '复现失败' };
  return { tone: 'warning', label: status ? status.toUpperCase() : '待审' };
}

function quadrantTone(quadrant?: string | null): Tone {
  if (!quadrant) return 'neutral';
  if (quadrant.includes('主升') || quadrant.includes('强势')) return 'success';
  if (quadrant.includes('反弹') || quadrant.includes('超跌')) return 'info';
  if (quadrant.includes('回撤') || quadrant.includes('高位')) return 'warning';
  return 'neutral';
}

function isHighCrowding(raw: unknown): boolean {
  const n = toNum(raw);
  if (n === null) return false;
  return n > 10 ? n >= 75 : n >= 0.75;
}

interface Cne6FactorRow {
  key: string;
  label: string;
  ret5d: number | null;
  ret20d: number | null;
  ret60d: number | null;
}

const CNE6_LABELS: Record<string, string> = {
  size: '市值 Size',
  midcap: '中盘 MidCap',
  momentum: '动量 Momentum',
  value: '价值 Value',
  book_to_price: '价值 BP',
  growth: '成长 Growth',
  earnings_yield: '盈利 Earnings',
  volatility: '波动 Volatility',
  resvol: '残差波动 ResVol',
  liquidity: '流动性 Liquidity',
  beta: '贝塔 Beta',
  leverage: '杠杆 Leverage',
  quality: '质量 Quality',
  dividend_yield: '股息 Dividend',
};

function normalizeCne6Pulse(raw: any): { available: boolean; asOf: string; items: Cne6FactorRow[] } {
  if (!raw || typeof raw !== 'object' || raw.available === false) {
    return { available: false, asOf: '', items: [] };
  }
  const asOf = String(raw.as_of_date || raw.as_of || raw.trade_date || '');
  const list = Array.isArray(raw.factors)
    ? raw.factors
    : Array.isArray(raw.items)
      ? raw.items
      : Array.isArray(raw.styles)
        ? raw.styles
        : null;

  const items: Cne6FactorRow[] = [];
  if (list) {
    for (const row of list) {
      if (!row || typeof row !== 'object') continue;
      const key = String(row.factor_name || row.factor || row.name || row.style || row.key || '').trim();
      if (!key) continue;
      const low = key.toLowerCase();
      items.push({
        key,
        label: String(row.label || CNE6_LABELS[low] || key),
        ret5d: toNum(row.ret_5d_pct ?? row.ret_5d ?? row['5d'] ?? row.d5),
        ret20d: toNum(row.ret_20d_pct ?? row.ret_20d ?? row['20d'] ?? row.d20),
        ret60d: toNum(row.ret_60d_pct ?? row.ret_60d ?? row['60d'] ?? row.d60),
      });
    }
  } else {
    const mapSource = raw.factors && typeof raw.factors === 'object' ? raw.factors : raw;
    for (const [k, v] of Object.entries(mapSource)) {
      if (!v || typeof v !== 'object' || Array.isArray(v)) continue;
      if (['available', 'as_of_date', 'as_of', 'trade_date', 'reason'].includes(k)) continue;
      const obj = v as AnyRow;
      const low = k.toLowerCase();
      items.push({
        key: k,
        label: String(obj.label || CNE6_LABELS[low] || k),
        ret5d: toNum(obj.ret_5d_pct ?? obj.ret_5d ?? obj['5d'] ?? obj.d5),
        ret20d: toNum(obj.ret_20d_pct ?? obj.ret_20d ?? obj['20d'] ?? obj.d20),
        ret60d: toNum(obj.ret_60d_pct ?? obj.ret_60d ?? obj['60d'] ?? obj.d60),
      });
    }
  }
  return { available: items.length > 0, asOf, items };
}

export function StrategyFrameworksWorkspace({
  loading = false,
  error = '',
  profile = 'aggressive',
  overview = null,
  patterns = null,
  factors = null,
  industries = null,
  vetoes = null,
  gsIndustryEtfRotation = [],
  factorCategory = '',
  factorAudit = 'passed',
  factorQuery = '',
  factorSort = 'oos_icir',
  industrySort = 'ret_20d',
  vetoQuery = '',
  vetoReason = '',
  onProfileChange = NOOP,
  onRefresh = NOOP,
  onFilterFactors = NOOP,
  onSortIndustries = NOOP,
  onFilterVetoes = NOOP,
  onOpenAsset,
  renderAlphaPurify,
}: StrategyFrameworksWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<'frameworks' | 'industries' | 'vetoes' | 'factors'>('frameworks');
  const [cne6Window, setCne6Window] = useState<'5d' | '20d' | '60d'>('20d');
  const [patternStatusFilter, setPatternStatusFilter] = useState<'ALL' | 'GREEN' | 'YELLOW' | 'RED'>('ALL');
  const [patternQuery, setPatternQuery] = useState('');
  const [factorSearchDraft, setFactorSearchDraft] = useState(factorQuery);
  const [vetoSearchDraft, setVetoSearchDraft] = useState(vetoQuery);
  const [vetoOffset, setVetoOffset] = useState(() => toNum(vetoes?.offset) ?? 0);

  useEffect(() => {
    setFactorSearchDraft(factorQuery);
  }, [factorQuery]);

  useEffect(() => {
    setVetoSearchDraft(vetoQuery);
  }, [vetoQuery]);

  useEffect(() => {
    const srvOffset = toNum(vetoes?.offset);
    if (srvOffset !== null) setVetoOffset(srvOffset);
  }, [vetoes?.offset]);

  const activeVetoOffset = toNum(vetoes?.offset) ?? vetoOffset;

  const lakeUnavailable = Boolean(overview && overview.available === false);
  const marketState = overview?.market_state || {};
  const allocation = overview?.allocation || {};
  const decaySummary = overview?.decay_monitor?.summary || {
    frameworks_total: 0,
    frameworks_green: 0,
    frameworks_yellow: 0,
    frameworks_red: 0,
    patterns_total: 0,
    patterns_green: 0,
    patterns_yellow: 0,
    patterns_red: 0,
  };
  const decayFrameworks: AnyRow[] = overview?.decay_monitor?.frameworks || [];
  const cne6 = useMemo(() => normalizeCne6Pulse(overview?.cne6_style_pulse), [overview?.cne6_style_pulse]);

  const { activeFrameworks, dormantFrameworks } = useMemo(() => {
    const activeIds = new Set(
      (allocation.active_frameworks || []).map((f: AnyRow) => String(f?.framework_id || f?.id || f)),
    );
    const active: AnyRow[] = [];
    const dormant: AnyRow[] = [];
    for (const fw of decayFrameworks) {
      const status = String(fw.status || '').toUpperCase();
      const isRed = status === 'RED_SUSPEND' || status === 'RED';
      const isYellow = status === 'YELLOW_DECAY_WATCH' || status === 'YELLOW';
      if (!isRed && (status === 'GREEN_HEALTHY' || (!isYellow && activeIds.has(String(fw.framework_id))))) {
        active.push(fw);
      } else {
        dormant.push(fw);
      }
    }
    return { activeFrameworks: active, dormantFrameworks: dormant };
  }, [decayFrameworks, allocation.active_frameworks]);

  /* ── Tab 1: Ablation Table ── */
  const ablationCols: DataTableColumn[] = [
    { key: 'name', label: '框架名称', align: 'left' },
    { key: 'status', label: '衰减状态', align: 'left' },
    { key: 'ks_cagr', label: '带开关年化', align: 'right' },
    { key: 'ks_dd', label: '带开关回撤', align: 'right' },
    { key: 'ks_calmar', label: 'Calmar', align: 'right' },
    { key: 'cash_ratio', label: '空仓占比', align: 'right' },
    { key: 'ai_cagr', label: '满仓年化', align: 'right' },
    { key: 'ai_dd', label: '满仓回撤', align: 'right' },
    { key: 'dd_red', label: '回撤降幅', align: 'right' },
    { key: 'weight', label: '权重乘数', align: 'right' },
  ];

  const ablationRows: DataTableRow[] = decayFrameworks.map((fw) => {
    const meta = decayBadgeMeta(fw.status);
    const ksCagr = fw.with_kill_switch?.cagr_pct ?? fw.oos_cagr_pct;
    const ksDd = fw.with_kill_switch?.max_dd_pct ?? fw.oos_max_dd_pct;
    const calmar = fw.with_kill_switch?.calmar ?? fw.oos_calmar;
    const cashRatio = fw.cash_period_ratio_pct ?? fw.with_kill_switch?.cash_period_ratio_pct;
    return {
      id: String(fw.framework_id || fw.name),
      cells: {
        name: (
          <span data-tooltip={fw.school || fw.framework_id}>
            <strong>{fw.name}</strong>
          </span>
        ),
        status: <Badge tone={meta.tone} size="sm">{meta.label}</Badge>,
        ks_cagr: <span className={pctToneClass(ksCagr)}>{fmtPct(ksCagr)}</span>,
        ks_dd: <span className="rwb-strat-num">{fmtPct(ksDd, 2, false)}</span>,
        ks_calmar: <span className="rwb-strat-num">{fmtNum(calmar, 2)}</span>,
        cash_ratio: (
          <span
            className={`rwb-strat-num${(toNum(cashRatio) ?? 0) >= 60 ? ' rwb-strat-warn' : ''}`}
            data-tooltip={(toNum(cashRatio) ?? 0) >= 60 ? '空仓占比偏高，注意核对真实资金使用效率' : undefined}
          >
            {fmtPct(cashRatio, 1, false)}
          </span>
        ),
        ai_cagr: <span className={pctToneClass(fw.always_invested?.cagr_pct)}>{fmtPct(fw.always_invested?.cagr_pct)}</span>,
        ai_dd: <span className="rwb-strat-num">{fmtPct(fw.always_invested?.max_dd_pct, 2, false)}</span>,
        dd_red: <span className="rwb-strat-num">{fmtPct(fw.dd_reduction_pct, 1, false)}</span>,
        weight: <span className="rwb-strat-num">{fmtNum(fw.recommended_weight_multiplier, 1)}x</span>,
      },
    };
  });

  /* ── Tab 1: 42 Pattern Probability Cards ── */
  const rawPatternItems: AnyRow[] = useMemo(() => {
    if (Array.isArray(patterns?.patterns)) return patterns.patterns;
    if (Array.isArray(patterns?.items)) return patterns.items;
    if (Array.isArray(patterns)) return patterns;
    return [];
  }, [patterns]);

  const filteredPatterns = useMemo(() => {
    const q = patternQuery.trim().toLowerCase();
    return rawPatternItems.filter((p) => {
      const st = String(p.status || '').toUpperCase();
      if (patternStatusFilter !== 'ALL' && !st.startsWith(patternStatusFilter)) return false;
      if (q) {
        const hay = `${p.pattern_name || ''} ${p.pattern_id || ''} ${p.category || ''} ${p.direction || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rawPatternItems, patternStatusFilter, patternQuery]);

  const patternCols: DataTableColumn[] = [
    { key: 'name', label: '形态名称', align: 'left' },
    { key: 'regime_wr', label: '当前土壤胜率', align: 'right' },
    { key: 'wr20', label: '20D 总胜率', align: 'right' },
    { key: 'sample', label: '样本量 N', align: 'right' },
    { key: 'payoff', label: '赔率', align: 'right' },
    { key: 'exp', label: '期望值', align: 'right' },
    { key: 'barrier', label: '三重障碍胜率', align: 'right' },
    { key: 'status', label: '稳定性', align: 'left' },
  ];

  const patternRows: DataTableRow[] = filteredPatterns.map((p, idx) => {
    const nCount = toNum(p.sample_count);
    const isSmall = Boolean(p.is_small_sample || (nCount !== null && nCount < 30));
    const st = decayBadgeMeta(String(p.status || ''));
    const curWr = p.current_regime_win_rate;
    const expVal = toNum(p.expectancy);
    return {
      id: String(p.pattern_id || p.pattern_name || idx),
      cells: {
        name: (
          <div data-tooltip={`${p.category || ''} ${p.direction || ''}`.trim() || undefined}>
            <strong>{p.pattern_name || p.pattern_id}</strong>
            {p.category || p.direction ? (
              <div className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                {[p.category, p.direction].filter(Boolean).join(' · ')}
              </div>
            ) : null}
          </div>
        ),
        regime_wr: <strong className="rwb-strat-num">{fmtProbPct(curWr, 1)}</strong>,
        wr20: <span className="rwb-strat-num">{fmtProbPct(p.win_rate_20d, 1)}</span>,
        sample: (
          <span className="rwb-strat-num">
            {nCount !== null ? nCount : '--'}
            {isSmall ? (
              <>
                {' '}
                <Badge tone="warning" size="sm" data-tooltip="样本量不足 30，条件胜率统计显著性有限">
                  小样本
                </Badge>
              </>
            ) : null}
          </span>
        ),
        payoff: <span className="rwb-strat-num">{fmtNum(p.payoff_ratio, 2)}</span>,
        exp: <span className={pctToneClass(expVal)}>{fmtNum(expVal, 3, true)}</span>,
        barrier: <span className="rwb-strat-num">{fmtProbPct(p.barrier_success_prob, 1)}</span>,
        status: <Badge tone={st.tone} size="sm">{st.short}</Badge>,
      },
    };
  });

  /* ── Tab 2: SW1 31-Industry 3D Rotation Table ── */
  const industryCols: DataTableColumn[] = [
    { key: 'name', label: '申万一级行业', align: 'left' },
    { key: 'r5', label: '5日', align: 'right' },
    { key: 'r20', label: '20日动量', align: 'right' },
    { key: 'r60', label: '60日趋势', align: 'right' },
    { key: 'dd60', label: '60日回撤', align: 'right' },
    { key: 'odds', label: '赔率分', align: 'right' },
    { key: 'trend', label: '趋势分', align: 'right' },
    { key: 'crowding', label: '拥挤度', align: 'right' },
    { key: 'quadrant', label: '趋势象限', align: 'left' },
    { key: 'link', label: '主线', align: 'right' },
  ];

  const industryRows: DataTableRow[] = (industries?.industries || []).map((ind: AnyRow) => {
    const crowded = isHighCrowding(ind.crowding_score);
    const quad =
      ind.quadrant ||
      (toNum(ind.ret_20d_pct) !== null && toNum(ind.ret_60d_pct) !== null
        ? toNum(ind.ret_20d_pct)! > 0 && toNum(ind.ret_60d_pct)! > 0
          ? '主升强势'
          : toNum(ind.ret_20d_pct)! > 0 && toNum(ind.ret_60d_pct)! <= 0
            ? '超跌反弹'
            : toNum(ind.ret_20d_pct)! < 0 && toNum(ind.ret_60d_pct)! > 0
              ? '高位回撤'
              : '弱势寻底'
        : null);
    return {
      id: String(ind.symbol || ind.name),
      cells: {
        name: (
          <span data-tooltip={`${ind.symbol || ''} · ${ind.trade_date || ''}`}>
            <strong>{ind.name}</strong>
          </span>
        ),
        r5: <span className={pctToneClass(ind.ret_5d_pct)}>{fmtPct(ind.ret_5d_pct)}</span>,
        r20: <span className={pctToneClass(ind.ret_20d_pct)}>{fmtPct(ind.ret_20d_pct)}</span>,
        r60: <span className={pctToneClass(ind.ret_60d_pct)}>{fmtPct(ind.ret_60d_pct)}</span>,
        dd60: <span className="rwb-strat-num">{fmtPct(ind.max_dd_60d_pct, 2, false)}</span>,
        odds: <span className="rwb-strat-num">{fmtNum(ind.odds_score, 1)}</span>,
        trend: <span className="rwb-strat-num">{fmtNum(ind.trend_score, 1)}</span>,
        crowding: (
          <span className={`rwb-strat-num${crowded ? ' rwb-strat-warn' : ''}`}>
            {fmtNum(ind.crowding_score, 1)}
            {crowded ? (
              <>
                {' '}
                <Badge tone="warning" size="sm" data-tooltip="拥挤度处于高位，注意追高风险">
                  高拥挤
                </Badge>
              </>
            ) : null}
          </span>
        ),
        quadrant: quad ? <Badge tone={quadrantTone(quad)} size="sm">{quad}</Badge> : '--',
        link: (
          <a
            className="rwb-strat-inline-link"
            href="#/frameworks/themes"
            data-tooltip={`前往 Logic OS 主线图谱查看 ${ind.name}`}
          >
            主线 ↗
          </a>
        ),
      },
    };
  });

  const gsEtfCols: DataTableColumn[] = [
    { key: 'name', label: '行业 / ETF', align: 'left' },
    { key: 'rank', label: '综合排名', align: 'right' },
    { key: 'composite', label: '综合分', align: 'right' },
    { key: 'odds', label: '赔率', align: 'right' },
    { key: 'trend', label: '趋势', align: 'right' },
    { key: 'crowding', label: '拥挤度', align: 'right' },
  ];

  const gsEtfRows: DataTableRow[] = (Array.isArray(gsIndustryEtfRotation) ? gsIndustryEtfRotation : [])
    .slice(0, 15)
    .map((row: AnyRow, idx: number) => {
      const code = String(row.code || row.etf_code || row.symbol || '').trim();
      const label = String(row.display_name || row.industry || row.name || row.entity_key || code || `ETF ${idx + 1}`);
      const crowd = row.crowding ?? row.crowding_score;
      return {
        id: String(row.entity_key || code || idx),
        cells: {
          name:
            code && onOpenAsset ? (
              <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(code)}>
                <span>{label}</span>
                <span className="rwb-strat-muted rwb-strat-num">{code}</span>
              </button>
            ) : (
              <span>
                <strong>{label}</strong>
                {code ? <span className="rwb-strat-muted rwb-strat-num"> {code}</span> : null}
              </span>
            ),
          rank: <span className="rwb-strat-num">{row.rank ?? row.composite_rank ?? '--'}</span>,
          composite: (
            <span className={pctToneClass(row.composite ?? row.composite_score ?? row.score)}>
              {fmtNum(row.composite ?? row.composite_score ?? row.score, 2)}
            </span>
          ),
          odds: <span className="rwb-strat-num">{fmtNum(row.odds ?? row.odds_score, 2)}</span>,
          trend: <span className="rwb-strat-num">{fmtNum(row.trend ?? row.trend_score, 2)}</span>,
          crowding: (
            <span className={`rwb-strat-num${isHighCrowding(crowd) ? ' rwb-strat-warn' : ''}`}>
              {fmtNum(crowd, 2)}
            </span>
          ),
        },
      };
    });

  const divergences: AnyRow[] = Array.isArray(industries?.divergences) ? industries.divergences : [];

  /* ── Tab 3: Veto Redline Radar ── */
  const vetoItems: AnyRow[] = useMemo(() => {
    if (Array.isArray(vetoes?.items)) return vetoes.items;
    if (Array.isArray(overview?.veto_summary?.items)) return overview.veto_summary.items;
    return [];
  }, [vetoes, overview]);

  const vetoTotal = toNum(vetoes?.total) ?? toNum(overview?.veto_summary?.veto_count) ?? vetoItems.length;
  const vetoAllCount = toNum(vetoes?.all_vetoed_count) ?? vetoTotal;
  const vetoLimit = toNum(vetoes?.limit) ?? 50;
  const vetoOverlap: string[] = Array.isArray(vetoes?.journal_overlap_symbols)
    ? vetoes.journal_overlap_symbols
    : [];
  const vetoReasonCounts: Array<[string, number]> = useMemo(() => {
    const rc = vetoes?.reason_counts;
    if (!rc || typeof rc !== 'object') return [];
    return Object.entries(rc)
      .map(([k, v]) => [k, Number(v) || 0] as [string, number])
      .sort((a, b) => b[1] - a[1]);
  }, [vetoes?.reason_counts]);

  const vetoCols: DataTableColumn[] = [
    { key: 'symbol', label: '标的', align: 'left' },
    { key: 'industry', label: '申万行业', align: 'left' },
    { key: 'trade_date', label: '触发日期', align: 'left' },
    { key: 'reasons', label: '触发硬红线原因', align: 'left' },
  ];

  const vetoRows: DataTableRow[] = vetoItems.map((item: AnyRow, idx: number) => {
    const sym = String(item.symbol || '').trim();
    const isHeldOverlap = Boolean(item.in_open_journal) || vetoOverlap.includes(sym);
    const reasons: string[] = Array.isArray(item.reasons)
      ? item.reasons
      : Array.isArray(item.veto_reasons)
        ? item.veto_reasons
        : item.reason
          ? [String(item.reason)]
          : [];
    return {
      id: `${sym}-${item.trade_date || idx}`,
      cells: {
        symbol: (
          <div className="rwb-strat-pill-row">
            {onOpenAsset && sym ? (
              <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(sym)}>
                <span>{item.name || sym}</span>
                <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
              </button>
            ) : (
              <span>
                <strong>{item.name || sym}</strong> <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
              </span>
            )}
            {isHeldOverlap ? <Badge tone="danger" size="sm">持仓重叠</Badge> : null}
          </div>
        ),
        industry: <span className="rwb-strat-muted">{item.sw1_industry || '--'}</span>,
        trade_date: <span className="rwb-strat-num">{item.trade_date || vetoes?.trade_date || '--'}</span>,
        reasons: (
          <div className="rwb-strat-pill-row">
            {reasons.length
              ? reasons.map((r) => (
                  <Badge key={r} tone="danger" size="sm">{r}</Badge>
                ))
              : <Badge tone="warning" size="sm">硬红线否决</Badge>}
          </div>
        ),
      },
    };
  });

  /* ── Tab 4: Quant Factor Shelf ── */
  const effectiveFactorAudit = factorAudit ?? 'passed';
  const factorCols: DataTableColumn[] = [
    { key: 'factor', label: '因子名称 / 代码', align: 'left' },
    { key: 'category', label: '类别', align: 'left' },
    { key: 'audit', label: '审计状态', align: 'left' },
    { key: 'icir', label: 'OOS ICIR', align: 'right' },
    { key: 'ic', label: 'OOS RankIC', align: 'right' },
    { key: 'neutral_ic', label: '中性化 RankIC', align: 'right' },
    { key: 'mono', label: '单调性 Spearman', align: 'right' },
    { key: 'turnover', label: '年换手率', align: 'right' },
    { key: 'cagr', label: '现金开关年化', align: 'right' },
    { key: 'dd', label: '最大回撤', align: 'right' },
  ];

  const factorRows: DataTableRow[] = (factors?.factors || []).map((f: AnyRow) => {
    const ab = auditBadgeMeta(f.quant_audit_status);
    const neutralIc = f.neutral_rank_ic ?? f.neutralized_rank_ic ?? f.oos_neutral_rank_ic ?? f.ic_neutral;
    const mono = f.monotonicity_spearman ?? f.spearman_mono ?? f.monotonicity;
    const turnoverPct = toNum(f.annual_turnover_pct);
    const turnoverMult = toNum(f.annual_turnover ?? f.turnover_annual);
    return {
      id: String(f.factor_id),
      cells: {
        factor: (
          <span data-tooltip={f.formula_desc || f.factor_id}>
            <strong>{f.factor_name}</strong>{' '}
            <span className="rwb-strat-muted rwb-strat-num">({f.factor_id})</span>
          </span>
        ),
        category: f.category || '--',
        audit: <Badge tone={ab.tone} size="sm">{ab.label}</Badge>,
        icir: <span className={pctToneClass(f.oos_icir)}>{fmtNum(f.oos_icir, 3, true)}</span>,
        ic: <span className={pctToneClass(f.oos_rank_ic ?? f.oos_ic)}>{fmtNum(f.oos_rank_ic ?? f.oos_ic, 4, true)}</span>,
        neutral_ic: <span className={pctToneClass(neutralIc)}>{fmtNum(neutralIc, 4, true)}</span>,
        mono: <span className={pctToneClass(mono)}>{fmtNum(mono, 3, true)}</span>,
        turnover: (
          <span
            className="rwb-strat-num"
            data-tooltip={
              turnoverPct === null && turnoverMult !== null
                ? `年化换手约 ${fmtNum(turnoverMult * 100, 0)}%`
                : undefined
            }
          >
            {turnoverPct !== null
              ? `${fmtNum(turnoverPct, 0)}%`
              : turnoverMult !== null
                ? `${fmtNum(turnoverMult, 1)}x`
                : '--'}
          </span>
        ),
        cagr: <span className={pctToneClass(f.oos_cagr_pct)}>{fmtPct(f.oos_cagr_pct)}</span>,
        dd: <span className="rwb-strat-num">{fmtPct(f.oos_max_dd_pct, 2, false)}</span>,
      },
    };
  });

  const renderFrameworkCard = (fw: AnyRow, dormant: boolean) => {
    const badge = decayBadgeMeta(fw.status);
    const cashRatio = fw.cash_period_ratio_pct ?? fw.with_kill_switch?.cash_period_ratio_pct;
    return (
      <article className={`rwb-strat-fw-card${dormant ? ' is-dormant' : ''}`} key={fw.framework_id || fw.name}>
        <div className="rwb-strat-fw-head">
          <div>
            <h3 className="rwb-strat-fw-title">{fw.name}</h3>
            {fw.school ? <span className="rwb-strat-kpi-sub">{fw.school}</span> : null}
          </div>
          <Badge tone={badge.tone} size="sm">{badge.label}</Badge>
        </div>
        <div className="rwb-strat-fw-meta rwb-strat-num">
          <span>OOS 年化 <strong className={pctToneClass(fw.oos_cagr_pct)}>{fmtPct(fw.oos_cagr_pct)}</strong></span>
          <span>夏普 <strong>{fmtNum(fw.oos_sharpe, 2)}</strong></span>
          <span>回撤 <strong>{fmtPct(fw.oos_max_dd_pct, 2, false)}</strong></span>
          <span>空仓 <strong>{fmtPct(cashRatio, 0, false)}</strong></span>
          <span>乘数 <strong>{fmtNum(fw.recommended_weight_multiplier, 1)}x</strong></span>
        </div>
        <p className="rwb-strat-fw-action">{fw.action || fw.kill_switch_rule || '--'}</p>
      </article>
    );
  };

  const tabItems = [
    {
      value: 'frameworks',
      label: '常胜框架 & 衰减',
      badge: decayFrameworks.length || undefined,
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-4)' }}>
          {/* Barra CNE6 Style Momentum Strip */}
          <div className="rwb-strat-cne6-bar" aria-label="Barra CNE6 风格动量条">
            <div className="rwb-strat-cne6-head">
              <div>
                <strong>Barra CNE6 风险风格动量</strong>{' '}
                <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                  辨别框架逻辑真衰减 vs 短期风格逆风{cne6.asOf ? ` · 截至 ${cne6.asOf}` : ''}
                </span>
              </div>
              <SegmentedControl
                label="Barra CNE6 风格动量周期"
                hideLegend
                size="sm"
                value={cne6Window}
                options={[
                  { value: '5d', label: '5D' },
                  { value: '20d', label: '20D' },
                  { value: '60d', label: '60D' },
                ]}
                onChange={(next) => setCne6Window(next as '5d' | '20d' | '60d')}
              />
            </div>
            {cne6.available ? (
              <div className="rwb-strat-cne6-grid">
                {cne6.items.map((f) => {
                  const val = cne6Window === '5d' ? f.ret5d : cne6Window === '60d' ? f.ret60d : f.ret20d;
                  return (
                    <span key={f.key} className="rwb-strat-cne6-item">
                      <span>{f.label}</span>
                      <strong className={pctToneClass(val)}>{fmtPct(val, 2, true)}</strong>
                    </span>
                  );
                })}
              </div>
            ) : (
              <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                当前 PIT 湖暂无 `cne6_risk_daily` 风格动量读数。
              </span>
            )}
          </div>

          {/* Active vs Dormant Framework Cards */}
          <GlassCard
            title="当期启用 (Active) vs 休眠观察 (Dormant)"
            subtitle={`绿灯 ${decaySummary.frameworks_green} · 黄灯观察 ${decaySummary.frameworks_yellow} · 红灯停用 ${decaySummary.frameworks_red}`}
          >
            {decayFrameworks.length > 0 ? (
              <div className="rwb-strat-tier">
                <div className="rwb-strat-fw-group">
                  <h4 className="rwb-strat-fw-group-title">当期启用（{activeFrameworks.length}）</h4>
                  {activeFrameworks.length > 0 ? (
                    <div className="rwb-strat-fw-grid">
                      {activeFrameworks.map((fw) => renderFrameworkCard(fw, false))}
                    </div>
                  ) : (
                    <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                      当前无绿灯满配启用框架，建议收缩权益暴露。
                    </span>
                  )}
                </div>

                {dormantFrameworks.length > 0 ? (
                  <div className="rwb-strat-fw-group">
                    <h4 className="rwb-strat-fw-group-title">降权观察 / 红灯休眠（{dormantFrameworks.length}）</h4>
                    <div className="rwb-strat-fw-grid">
                      {dormantFrameworks.map((fw) => renderFrameworkCard(fw, true))}
                    </div>
                  </div>
                ) : null}
              </div>
            ) : (
              <StateView variant="empty" title="暂无常胜框架账本" />
            )}
          </GlassCard>

          {/* Kill-Switch Ablation Table */}
          <GlassCard
            title="Kill-Switch 消融对照"
            subtitle="并列展示带风控开关 vs 满仓对照，强制核对空仓时间占比与 Calmar 比率"
          >
            <DataTable
              ariaLabel="常胜框架 Kill-Switch 消融对照表"
              columns={ablationCols}
              rows={ablationRows}
              dense
              emptyTitle="暂无消融对照数据"
              emptyText="待运行框架回测流水线后展示消融明细。"
            />
          </GlassCard>

          {/* Collapsible 42 Pattern Probability Cards */}
          <details className="rwb-strat-details" open={rawPatternItems.length > 0 && rawPatternItems.length <= 15}>
            <summary>
              <span>
                42 张形态概率卡条件胜率矩阵（{rawPatternItems.length || decaySummary.patterns_total} 张）
              </span>
              <span className="rwb-strat-pill-row">
                {patterns?.current_regime_label || marketState.regime_label ? (
                  <Badge tone="neutral" size="sm">
                    当前土壤：{patterns?.current_regime_label || marketState.regime_label}
                  </Badge>
                ) : null}
                <Badge tone="success" size="sm">绿 {decaySummary.patterns_green}</Badge>
                <Badge tone="warning" size="sm">黄 {decaySummary.patterns_yellow}</Badge>
                <Badge tone="danger" size="sm">红 {decaySummary.patterns_red}</Badge>
              </span>
            </summary>
            <div className="rwb-strat-details-body">
              <div className="rwb-strat-toolbar">
                <input
                  type="search"
                  className="rwb-strat-input"
                  aria-label="搜索形态名称或分类"
                  placeholder="搜索形态名称 / 分类 / 方向…"
                  value={patternQuery}
                  onChange={(e) => setPatternQuery(e.target.value)}
                />
                <SegmentedControl
                  label="形态稳定性筛选"
                  hideLegend
                  size="sm"
                  value={patternStatusFilter}
                  options={[
                    { value: 'ALL', label: '全部' },
                    { value: 'GREEN', label: '绿灯' },
                    { value: 'YELLOW', label: '黄灯' },
                    { value: 'RED', label: '红灯' },
                  ]}
                  onChange={(next) => setPatternStatusFilter(next as 'ALL' | 'GREEN' | 'YELLOW' | 'RED')}
                />
              </div>
              <DataTable
                ariaLabel="形态概率卡条件胜率表"
                columns={patternCols}
                rows={patternRows}
                dense
                emptyTitle="暂无匹配形态概率卡"
                emptyText="调整筛选条件或等待形态卡流水线更新。"
              />
            </div>
          </details>
        </div>
      ),
    },
    {
      value: 'industries',
      label: '行业周期 & 景气',
      badge: industries?.industries?.length || undefined,
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-4)' }}>
          <GlassCard
            title="申万 31 行业三维轮动矩阵"
            subtitle={
              industries?.as_of_date
                ? `截至 ${industries.as_of_date} · 动量 × 赔率 × 趋势 × 拥挤度`
                : 'SW1 三维轮动与四象限视图'
            }
            actions={
              <div className="rwb-strat-toolbar-group">
                <a className="rwb-strat-inline-link" href="#/frameworks/themes">
                  Logic OS 主线图谱 ↗
                </a>
                <Select
                  aria-label="行业周期排序方式"
                  value={industrySort}
                  onChange={(e) => onSortIndustries(e.target.value)}
                >
                  <option value="ret_20d">按 20 日动量</option>
                  <option value="ret_5d">按 5 日涨跌</option>
                  <option value="ret_60d">按 60 日趋势</option>
                  <option value="max_dd_60d">按 60 日回撤</option>
                  <option value="odds_score">按赔率分</option>
                  <option value="trend_score">按趋势分</option>
                  <option value="crowding_score">按拥挤度</option>
                  <option value="name">按行业名称</option>
                </Select>
              </div>
            }
          >
            <DataTable
              ariaLabel="申万 31 行业三维轮动矩阵"
              columns={industryCols}
              rows={industryRows}
              dense
              emptyTitle="暂无申万行业数据"
              emptyText="等待 PIT 湖 index_daily_bars 写入后展示。"
            />
          </GlassCard>

          <div className="rwb-strat-grid-2">
            <GlassCard
              title="国盛行业 ETF 轮动推荐"
              subtitle="直接映射可交易行业 ETF（赔率 / 趋势 / 拥挤度）"
            >
              {gsEtfRows.length > 0 ? (
                <DataTable
                  ariaLabel="国盛行业 ETF 轮动推荐表"
                  columns={gsEtfCols}
                  rows={gsEtfRows}
                  dense
                />
              ) : (
                <StateView variant="empty" title="未连接国盛行业 ETF 轮动数据">
                  若未配置国盛量化数据源，可直接参考上方本地申万 31 行业三维轮动矩阵。
                </StateView>
              )}
            </GlassCard>

            <GlassCard
              title="主线内部分化雷达"
              subtitle="同赛道领涨龙头 vs 掉队标的 20D 剪刀差（点击标的直达 F9）"
            >
              {divergences.length > 0 ? (
                <div className="rwb-strat-div-grid">
                  {divergences.slice(0, 12).map((d, idx) => {
                    const leaderSym = String(d.leader_symbol || '').trim();
                    const laggardSym = String(d.laggard_symbol || '').trim();
                    const spread = toNum(d.spread_20d_pct ?? d.spread_20d);
                    return (
                      <article key={`${d.sector_name || d.industry || d.sector || idx}-${leaderSym}-${laggardSym}`} className="rwb-strat-div-item">
                        <div className="rwb-strat-div-head">
                          <strong>{d.sector_name || d.industry || d.sector || d.sw1_industry || '同赛道分化'}</strong>
                          <span className="rwb-strat-pos rwb-strat-num">
                            剪刀差 {fmtPct(spread, 1, true)}
                          </span>
                        </div>
                        <div className="rwb-strat-div-pair">
                          <span>
                            <span className="rwb-strat-muted">龙头 </span>
                            {onOpenAsset && leaderSym ? (
                              <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(leaderSym)}>
                                {d.leader_name || leaderSym}
                              </button>
                            ) : (
                              <strong>{d.leader_name || leaderSym || '--'}</strong>
                            )}
                          </span>
                          <span className="rwb-strat-pill-row">
                            <span className="rwb-strat-muted">掉队 </span>
                            {onOpenAsset && laggardSym ? (
                              <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(laggardSym)}>
                                {d.laggard_name || laggardSym}
                              </button>
                            ) : (
                              <strong>{d.laggard_name || laggardSym || '--'}</strong>
                            )}
                            {d.laggard_vetoed ? <Badge tone="danger" size="sm">踩雷</Badge> : null}
                          </span>
                        </div>
                        {d.trade_date ? (
                          <span className="rwb-strat-muted rwb-strat-num">{d.trade_date}</span>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              ) : (
                <StateView variant="empty" title="暂无近期主线分化事件">
                  等待 `sector_divergence_events` 更新后展示龙头与掉队标的剪刀差。
                </StateView>
              )}
            </GlassCard>
          </div>

          {industries?.alt_series?.length ? (
            <GlassCard title="行业替代景气指标" subtitle="来自 PIT 湖 industry_alt_series_pit 最新读数">
              <div className="rwb-strat-pill-row">
                {industries.alt_series.map((s: AnyRow, idx: number) => (
                  <span
                    key={`${s.series_id}-${s.business_date}-${idx}`}
                    className="rwb-strat-chip"
                    data-tooltip={`${s.series_id} · ${s.business_date || ''}`}
                  >
                    <span className="rwb-strat-muted">{s.domain_tag || s.series_id}</span>
                    <strong className="rwb-strat-num">
                      {fmtNum(s.value, 2)} {s.unit || ''}
                    </strong>
                  </span>
                ))}
              </div>
            </GlassCard>
          ) : null}
        </div>
      ),
    },
    {
      value: 'vetoes',
      label: '排雷红线雷达',
      badge: vetoTotal || undefined,
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-4)' }}>
          {vetoOverlap.length > 0 ? (
            <StatusBanner tone="danger" title={`警报：${vetoOverlap.length} 只当前持仓触发排雷硬红线`}>
              <div className="rwb-strat-pill-row" style={{ marginTop: 'var(--space-1)' }}>
                <span>重叠持仓标的：</span>
                {vetoOverlap.map((sym) =>
                  onOpenAsset ? (
                    <Button key={sym} size="sm" variant="danger" onClick={() => onOpenAsset(sym)}>
                      {sym}
                    </Button>
                  ) : (
                    <Badge key={sym} tone="danger" size="sm">{sym}</Badge>
                  ),
                )}
              </div>
            </StatusBanner>
          ) : null}

          <GlassCard
            title="全量排雷红线雷达"
            subtitle={
              vetoes?.trade_date || overview?.veto_summary?.trade_date
                ? `交易日 ${vetoes?.trade_date || overview?.veto_summary?.trade_date} · 共 ${vetoTotal} 只触发硬红线`
                : '全市场硬红线排雷检索'
            }
          >
            <div className="rwb-strat-toolbar" style={{ marginBottom: 'var(--space-3)' }}>
              <input
                type="search"
                className="rwb-strat-input"
                aria-label="搜索排雷标的代码或名称"
                placeholder="输入标的代码或名称秒搜排雷记录…"
                value={vetoSearchDraft}
                onChange={(e) => {
                  const nextQ = e.target.value;
                  setVetoSearchDraft(nextQ);
                  setVetoOffset(0);
                  onFilterVetoes({ q: nextQ, reason: vetoReason, offset: 0 });
                }}
              />
              {vetoReasonCounts.length > 0 ? (
                <div className="rwb-strat-pill-row" role="group" aria-label="按红线原因筛选">
                  <button
                    type="button"
                    className={`rwb-strat-filter-pill${!vetoReason ? ' is-active' : ''}`}
                    onClick={() => {
                      setVetoOffset(0);
                      onFilterVetoes({ q: vetoSearchDraft, reason: '', offset: 0 });
                    }}
                  >
                    全部 <span className="rwb-strat-num">{vetoAllCount}</span>
                  </button>
                  {vetoReasonCounts.map(([reasonKey, count]) => (
                    <button
                      key={reasonKey}
                      type="button"
                      className={`rwb-strat-filter-pill${vetoReason === reasonKey ? ' is-active' : ''}`}
                      onClick={() => {
                        setVetoOffset(0);
                        onFilterVetoes({ q: vetoSearchDraft, reason: reasonKey, offset: 0 });
                      }}
                    >
                      <span>{reasonKey}</span>
                      <span className="rwb-strat-num">{count}</span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>

            <DataTable
              ariaLabel="排雷红线全量列表"
              columns={vetoCols}
              rows={vetoRows}
              dense
              emptyTitle="当前筛选无排雷命中标的"
              emptyText="可清空搜索条件或切换红线分类查看全量列表。"
            />

            {vetoTotal > vetoLimit ? (
              <div className="rwb-strat-pagination">
                <span className="rwb-strat-num">
                  显示第 {vetoItems.length ? activeVetoOffset + 1 : 0} – {activeVetoOffset + vetoItems.length} 条，共 {vetoTotal} 条
                </span>
                <div className="rwb-strat-toolbar-group">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={activeVetoOffset <= 0}
                    onClick={() => {
                      const next = Math.max(0, activeVetoOffset - vetoLimit);
                      setVetoOffset(next);
                      onFilterVetoes({ q: vetoSearchDraft, reason: vetoReason, offset: next });
                    }}
                  >
                    上一页
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={activeVetoOffset + vetoItems.length >= vetoTotal}
                    onClick={() => {
                      const next = activeVetoOffset + vetoLimit;
                      setVetoOffset(next);
                      onFilterVetoes({ q: vetoSearchDraft, reason: vetoReason, offset: next });
                    }}
                  >
                    下一页
                  </Button>
                </div>
              </div>
            ) : null}
          </GlassCard>
        </div>
      ),
    },
    {
      value: 'factors',
      label: '量化因子货架',
      badge: factors?.total || undefined,
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-4)' }}>
          <GlassCard
            title="量化因子货架"
            subtitle={`默认聚焦通过 R1–R10 审计的实证真因子 · 当前匹配 ${factors?.total ?? 0} 项`}
            actions={
              <SegmentedControl
                label="因子审计分层"
                hideLegend
                size="sm"
                value={effectiveFactorAudit}
                options={[
                  { value: 'passed', label: '实证上架' },
                  { value: 'failed_replication', label: '避坑库' },
                  { value: 'pending', label: '待审' },
                  { value: '', label: '全部' },
                ]}
                onChange={(nextAudit) =>
                  onFilterFactors({
                    category: factorCategory,
                    audit_status: nextAudit,
                    q: factorSearchDraft,
                    sort_by: factorSort,
                  })
                }
              />
            }
          >
            <div className="rwb-strat-toolbar" style={{ marginBottom: 'var(--space-3)' }}>
              <input
                type="search"
                className="rwb-strat-input"
                aria-label="搜索因子名称或代码"
                placeholder="搜索因子代码 / 名称 / 公式…"
                value={factorSearchDraft}
                onChange={(e) => {
                  const nextQ = e.target.value;
                  setFactorSearchDraft(nextQ);
                  onFilterFactors({
                    category: factorCategory,
                    audit_status: effectiveFactorAudit,
                    q: nextQ,
                    sort_by: factorSort,
                  });
                }}
              />
              <div className="rwb-strat-toolbar-group">
                <Select
                  aria-label="筛选因子类别"
                  value={factorCategory}
                  onChange={(e) =>
                    onFilterFactors({
                      category: e.target.value,
                      audit_status: effectiveFactorAudit,
                      q: factorSearchDraft,
                      sort_by: factorSort,
                    })
                  }
                >
                  <option value="">全部类别</option>
                  {(factors?.categories || []).map((cat: string) => (
                    <option key={cat} value={cat}>{cat}</option>
                  ))}
                </Select>
                <Select
                  aria-label="因子排序方式"
                  value={factorSort}
                  onChange={(e) =>
                    onFilterFactors({
                      category: factorCategory,
                      audit_status: effectiveFactorAudit,
                      q: factorSearchDraft,
                      sort_by: e.target.value,
                    })
                  }
                >
                  <option value="oos_icir">按 OOS ICIR</option>
                  <option value="oos_rank_ic">按 OOS RankIC</option>
                  <option value="oos_cagr">按现金开关年化</option>
                  <option value="factor_id">按因子 ID</option>
                </Select>
              </div>
            </div>

            <DataTable
              ariaLabel="PIT 量化因子货架表"
              columns={factorCols}
              rows={factorRows}
              dense
              emptyTitle="暂无匹配因子"
              emptyText="切换审计状态胶囊（如「全部」）或调整搜索条件。"
            />
          </GlassCard>
        </div>
      ),
    },
  ];

  return (
    <div className="rwb-strat-root" data-strategy-frameworks-workspace="true">
      <DomainModuleShell
        domain="strategy"
        ariaLabel="策略工作区模块切换"
        hashParam="vibe_tab"
        defaultTabId="evolution-lab"
        tabs={[
          {
            id: 'evolution-lab',
            label: '自进化实证台',
            subtitle: '中证红利 · 国家队宽基 ETF · 零成本真 PIT 四联实证',
            render: () => (
              <DomainLazyPane loadingTitle="加载自进化实证台">
                <LazyEvolutionLabPanel fetchJson={domainFetchJson} />
              </DomainLazyPane>
            ),
          },
          {
            id: 'studio',
            label: '五视图与行业轮动',
            subtitle: '策略五视图画布 · 因子表达式 · T-1 行业轮动工坊',
            render: () => (
              <DomainLazyPane loadingTitle="加载五视图与行业轮动">
                <LazyStrategyStudioWorkspace fetchJson={domainFetchJson} />
              </DomainLazyPane>
            ),
          },
          {
            id: 'alphapurify',
            label: 'Polars 因子白盒',
            subtitle: '42+ 因子清洗 · 动态权重漂移 · 分组收益白盒拆解',
            render: () =>
              renderAlphaPurify ? (
                renderAlphaPurify()
              ) : (
                <DomainExtensionMount
                  slot="strategy.alphapurify"
                  title="Polars 因子白盒"
                  description="Polars 因子清洗、分层净值与任意交易日成分权重白盒拆解"
                  loadingTitle="加载 Polars 因子白盒"
                  extensionProps={{
                    domain: 'strategy',
                    fetchJson: domainFetchJson,
                  }}
                />
              ),
          },
          {
            id: 'frameworks',
            label: '框架与轮动',
            render: () => (
              <>
                <header className="rwb-strat-header rwb-sticky-page-head">
                  <div className="rwb-strat-title-group">
                    <p className="rwb-strat-eyebrow">STRATEGY · FRAMEWORKS &amp; ROTATION</p>
                    <div className="rwb-strat-title-row">
                      <ShellIcon name="layers" />
                      <h1>框架与轮动</h1>
                      {marketState.regime_label ? (
                        <Badge tone="neutral" size="sm">{marketState.regime_label}</Badge>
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
                    <RefreshButton label="刷新" loading={loading} onClick={() => onRefresh()} />
                  </div>
                </header>

                {error ? (
                  <StatusBanner tone="danger" title="框架与轮动数据异常">
                    {error}
                  </StatusBanner>
                ) : null}

                {loading && !overview ? (
                  <StateView variant="loading" layout="table" title="正在加载框架、行业与因子数据" />
                ) : lakeUnavailable ? (
                  <StateView
                    variant="empty"
                    title="尚未检测到本地 PIT 投研数据湖"
                    action={<Button variant="primary" onClick={() => onRefresh()}>重新检测</Button>}
                  >
                    当前环境未挂载 WorkDisk 或本地 PIT SQLite 库（{overview?.reason || 'pit_lake_not_found'}）。
                  </StateView>
                ) : (
                  <>
                    <section className="rwb-strat-summary-strip" aria-label="策略资产状态摘要">
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">当前市场土壤</span>
                        <span className="rwb-strat-summary-value">
                          <span>{marketState.regime_label || '--'}</span>
                          {marketState.as_of_date ? (
                            <span className="rwb-strat-summary-sub rwb-strat-num">{marketState.as_of_date}</span>
                          ) : null}
                        </span>
                      </div>
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">框架衰减灯（绿 / 黄 / 红）</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          <Badge tone="success" size="sm">{decaySummary.frameworks_green}</Badge>
                          <Badge tone="warning" size="sm">{decaySummary.frameworks_yellow}</Badge>
                          <Badge tone="danger" size="sm">{decaySummary.frameworks_red}</Badge>
                        </span>
                      </div>
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">形态概率卡</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          {rawPatternItems.length || decaySummary.patterns_total}
                        </span>
                      </div>
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">最新排雷红线</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          <span className={vetoTotal > 0 ? 'rwb-strat-danger' : ''}>{vetoTotal}</span>
                          {vetoOverlap.length > 0 ? (
                            <Badge tone="danger" size="sm">持仓重叠 {vetoOverlap.length}</Badge>
                          ) : null}
                        </span>
                      </div>
                      <div className="rwb-strat-summary-cell">
                        <span className="rwb-strat-summary-label">匹配因子数</span>
                        <span className="rwb-strat-summary-value rwb-strat-num">
                          {factors?.total ?? '--'}
                        </span>
                      </div>
                    </section>

                    <Tabs
                      label="框架与轮动视图切换"
                      gliding
                      value={activeTab}
                      onChange={(next) => setActiveTab(next as 'frameworks' | 'industries' | 'vetoes' | 'factors')}
                      items={tabItems}
                    />
                  </>
                )}
              </>
            ),
          },
        ]}
      />
    </div>
  );
}
