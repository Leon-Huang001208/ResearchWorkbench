import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, SafeMarkdown, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import './styles/strategy-workspace.css';

type AnyRow = Record<string, any>;

export interface StrategyJournalWorkspaceProps {
  loading?: boolean;
  busy?: boolean;
  alertsLoading?: boolean;
  pushingAlerts?: boolean;
  creatingDraft?: boolean;
  error?: string;
  overview?: any | null;
  journal?: any | null;
  alerts?: any | null;
  onRefresh?: () => void;
  onRefreshAlerts?: () => Promise<any> | void;
  onPushAlerts?: (payload: {
    channel_id?: string | null;
    min_severity: 'critical' | 'warning' | 'info';
    dry_run: boolean;
  }) => Promise<any> | void;
  onCreateReportDraft?: (options?: {
    title?: string;
    profile?: 'aggressive' | 'balanced';
  }) => Promise<any> | void;
  onCreateJournal?: (payload: any) => Promise<any> | void;
  onUpdateJournal?: (entryId: string, payload: any) => Promise<any> | void;
  onDeleteJournal?: (entryId: string) => Promise<any> | void;
  onVetoCheck?: (symbol: string) => Promise<any>;
  onOpenAsset?: (symbol: string) => void;
}

const NOOP = () => {};

interface LogicEntityOption {
  id: string;
  symbol: string;
  name: string;
  primary_theme_slug?: string | null;
}

interface VetoCheckState {
  loading: boolean;
  checkedSymbol: string;
  is_vetoed: boolean;
  veto_reasons: string[];
  latest_close: number | null;
  latest_trade_date: string;
  name: string;
  sw1_industry: string;
  error: string;
}

const EMPTY_VETO_CHECK: VetoCheckState = {
  loading: false,
  checkedSymbol: '',
  is_vetoed: false,
  veto_reasons: [],
  latest_close: null,
  latest_trade_date: '',
  name: '',
  sw1_industry: '',
  error: '',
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

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function extractCode6(raw: string): string {
  const m = String(raw || '').trim().match(/(\d{6})/);
  return m ? m[1] : String(raw || '').trim().toUpperCase();
}

function readBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

function logicAlertTone(rawTone?: string): Tone {
  const t = String(rawTone || '').toLowerCase();
  if (t === 'danger' || t === 'error') return 'danger';
  if (t === 'warning' || t === 'warn') return 'warning';
  if (t === 'ok' || t === 'success') return 'success';
  if (t === 'info') return 'info';
  return 'neutral';
}

function riskTone(riskPct: number | null): Tone {
  if (riskPct === null) return 'neutral';
  if (riskPct > 2.0) return 'danger';
  if (riskPct > 1.0) return 'warning';
  return 'success';
}

function decayShortTag(status: string): string {
  const s = String(status || '').toUpperCase();
  if (s === 'GREEN_HEALTHY' || s === 'GREEN') return '[绿灯]';
  if (s === 'YELLOW_DECAY_WATCH' || s === 'YELLOW') return '[黄灯]';
  if (s === 'RED_SUSPEND' || s === 'RED') return '[红灯]';
  return '';
}

function computeEntryRiskPct(entry: AnyRow): number | null {
  const direct = toNum(entry.single_trade_risk_pct);
  if (direct !== null) return direct;
  if (entry.status !== 'OPEN') return null;
  const pos = toNum(entry.position_size_pct);
  const dist = toNum(entry.distance_to_stop_pct);
  if (pos === null || dist === null) return null;
  return Number(((pos * Math.max(0, dist)) / 100).toFixed(2));
}

function openUrgencyScore(entry: AnyRow): number {
  const dist = toNum(entry.distance_to_stop_pct);
  const alertTone = String(entry.logic_alert?.tone || '').toLowerCase();
  const vetoed = Boolean(entry.veto_triggered_at_entry);
  let score = 0;
  if (dist !== null && dist <= 0) score += 10000;
  else if (dist !== null && dist <= 3) score += 3000 - dist * 100;
  if (vetoed) score += 4000;
  if (alertTone === 'danger' || alertTone === 'error') score += 2500;
  else if (alertTone === 'warning' || alertTone === 'warn') score += 1200;
  const risk = computeEntryRiskPct(entry);
  if (risk !== null) score += risk * 80;
  if (dist !== null) score += Math.max(0, 50 - dist);
  return score;
}

export function StrategyJournalWorkspace({
  loading = false,
  busy = false,
  alertsLoading = false,
  pushingAlerts = false,
  error = '',
  overview = null,
  journal = null,
  alerts = null,
  onRefresh = NOOP,
  onRefreshAlerts,
  onPushAlerts,
  onCreateJournal,
  onUpdateJournal,
  onDeleteJournal,
  onVetoCheck,
  onOpenAsset,
}: StrategyJournalWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<'open' | 'closed' | 'all' | 'review'>('open');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [alertsModalOpen, setAlertsModalOpen] = useState(false);
  const [minSeverity, setMinSeverity] = useState<'critical' | 'warning' | 'info'>('warning');
  const [selectedChannelId, setSelectedChannelId] = useState('');
  const [alertPreview, setAlertPreview] = useState<{
    title?: string;
    markdown?: string;
    alert_count?: number;
  } | null>(null);
  const [pushFeedback, setPushFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const [localPushBusy, setLocalPushBusy] = useState(false);
  const [recomputingAttribution, setRecomputingAttribution] = useState(false);

  // Entry drawer form state
  const [symbolInput, setSymbolInput] = useState('');
  const [actionInput, setActionInput] = useState<'buy' | 'sell' | 'hold' | 'skip'>('buy');
  const [tradeDateInput, setTradeDateInput] = useState(todayIso());
  const [fillInput, setFillInput] = useState('');
  const [stopInput, setStopInput] = useState('');
  const [sizeInput, setSizeInput] = useState('');
  const [frameworkInput, setFrameworkInput] = useState('');
  const [logicEntityId, setLogicEntityId] = useState('');
  const [logicEntityManual, setLogicEntityManual] = useState(false);
  const [plannedInput, setPlannedInput] = useState('');
  const [targetInput, setTargetInput] = useState('');
  const [notesInput, setNotesInput] = useState('');
  const [overrideConfirmed, setOverrideConfirmed] = useState(false);
  const [formError, setFormError] = useState('');
  const [vetoCheck, setVetoCheck] = useState<VetoCheckState>(EMPTY_VETO_CHECK);

  // Logic OS entities catalog
  const [logicEntities, setLogicEntities] = useState<LogicEntityOption[]>([]);

  // Inline stop/close editor state
  const [editingEntry, setEditingEntry] = useState<AnyRow | null>(null);
  const [editStopPrice, setEditStopPrice] = useState('');
  const [editExitPrice, setEditExitPrice] = useState('');
  const [editExitDate, setEditExitDate] = useState(todayIso());
  const [editLesson, setEditLesson] = useState('');
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const vetoReqSeqRef = useRef(0);

  // Fetch Logic OS entities (matching PitCockpitWorkspace pattern)
  useEffect(() => {
    if (typeof fetch !== 'function') return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    fetch(withBase('/api/research/logic/entities'), {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      ...(controller ? { signal: controller.signal } : {}),
    })
      .then(async (res) => {
        if (!res.ok) return null;
        return (await res.json().catch(() => null)) as Record<string, unknown> | null;
      })
      .then((data) => {
        if (!data || controller?.signal.aborted) return;
        const rawList = Array.isArray(data.items)
          ? data.items
          : Array.isArray(data.entities)
            ? data.entities
            : [];
        const mapped: LogicEntityOption[] = [];
        for (const row of rawList) {
          if (!row || typeof row !== 'object') continue;
          const r = row as Record<string, unknown>;
          const id = String(r.id || r.entity_id || '').trim();
          const symbol = String(r.symbol || '').trim();
          const name = String(r.name || symbol || id).trim();
          if (!id) continue;
          mapped.push({
            id,
            symbol,
            name,
            primary_theme_slug: r.primary_theme_slug ? String(r.primary_theme_slug) : null,
          });
        }
        setLogicEntities(mapped);
      })
      .catch(() => {
        // Silent fallback when Logic OS entities are unavailable
      });
    return () => controller?.abort();
  }, []);

  // Auto-match Logic OS entity by symbol when user types in drawer
  useEffect(() => {
    if (!drawerOpen || logicEntityManual) return;
    const code6 = extractCode6(symbolInput);
    if (!code6 || code6.length < 6) {
      if (!symbolInput.trim()) setLogicEntityId('');
      return;
    }
    const matched = logicEntities.find((ent) => extractCode6(ent.symbol) === code6);
    if (matched) setLogicEntityId(matched.id);
  }, [drawerOpen, symbolInput, logicEntities, logicEntityManual]);

  // Debounced real-time Pre-Trade Veto Check
  useEffect(() => {
    if (!drawerOpen) return;
    const sym = symbolInput.trim();
    if (extractCode6(sym).length < 6) {
      setVetoCheck(EMPTY_VETO_CHECK);
      return;
    }
    const seq = ++vetoReqSeqRef.current;
    const timer = globalThis.setTimeout(async () => {
      setVetoCheck((prev) => ({ ...prev, loading: true, checkedSymbol: sym, error: '' }));
      try {
        let data: any = null;
        if (onVetoCheck) {
          data = await onVetoCheck(sym);
        } else if (typeof fetch === 'function') {
          const res = await fetch(
            withBase(`/api/research/pit-cockpit/veto-check?symbol=${encodeURIComponent(sym)}`),
            { credentials: 'same-origin', headers: { Accept: 'application/json' } },
          );
          if (res.ok) data = await res.json().catch(() => null);
        }
        if (seq !== vetoReqSeqRef.current) return;
        if (!data || data.available === false) {
          setVetoCheck({
            ...EMPTY_VETO_CHECK,
            checkedSymbol: sym,
            error: data?.reason || '排雷服务暂不可用',
          });
          return;
        }
        setVetoCheck({
          loading: false,
          checkedSymbol: String(data.symbol || sym),
          is_vetoed: Boolean(data.is_vetoed),
          veto_reasons: Array.isArray(data.veto_reasons) ? data.veto_reasons : [],
          latest_close: toNum(data.latest_close),
          latest_trade_date: String(data.latest_trade_date || ''),
          name: String(data.name || ''),
          sw1_industry: String(data.sw1_industry || ''),
          error: '',
        });
      } catch (err: any) {
        if (seq !== vetoReqSeqRef.current) return;
        setVetoCheck({
          ...EMPTY_VETO_CHECK,
          checkedSymbol: sym,
          error: String(err?.message || '排雷校验失败'),
        });
      }
    }, 320);

    return () => globalThis.clearTimeout(timer);
  }, [drawerOpen, symbolInput, onVetoCheck]);

  const entries: AnyRow[] = useMemo(
    () => (Array.isArray(journal?.entries) ? journal.entries : []),
    [journal?.entries],
  );
  const stats = journal?.stats || {};
  const frameworks: AnyRow[] = useMemo(
    () => (Array.isArray(overview?.decay_monitor?.frameworks) ? overview.decay_monitor.frameworks : []),
    [overview?.decay_monitor?.frameworks],
  );

  const openEntries = useMemo(
    () => entries.filter((e) => e.status === 'OPEN').sort((a, b) => openUrgencyScore(b) - openUrgencyScore(a)),
    [entries],
  );
  const closedEntries = useMemo(
    () =>
      entries
        .filter((e) => e.status === 'CLOSED')
        .sort((a, b) => String(b.exit_date || b.trade_date || '').localeCompare(String(a.exit_date || a.trade_date || ''))),
    [entries],
  );

  // Portfolio summary with graceful client-side fallback if backend summary is partial
  const portfolioSummary = useMemo(() => {
    const srv = journal?.portfolio_summary || {};
    const openTotalPos =
      toNum(srv.open_total_position_pct) ??
      Number(openEntries.reduce((acc, e) => acc + (toNum(e.position_size_pct) ?? 0), 0).toFixed(1));
    const targetEquity =
      toNum(srv.target_equity_budget_pct) ?? toNum(overview?.allocation?.asset_bar?.equity_pct);
    const budgetGap =
      toNum(srv.budget_gap_pct) ??
      (targetEquity !== null ? Number((openTotalPos - targetEquity).toFixed(1)) : null);
    const totalStopRisk =
      toNum(srv.total_stop_risk_pct) ??
      Number(openEntries.reduce((acc, e) => acc + (computeEntryRiskPct(e) ?? 0), 0).toFixed(2));
    const nearStopCount =
      toNum(srv.near_stop_count) ??
      openEntries.filter((e) => {
        const d = toNum(e.distance_to_stop_pct);
        return d !== null && d <= 3.0;
      }).length;
    const logicAlertCount =
      toNum(srv.logic_alert_count) ??
      openEntries.filter((e) => {
        const t = String(e.logic_alert?.tone || '').toLowerCase();
        return t === 'danger' || t === 'warning' || t === 'error' || t === 'warn';
      }).length;
    const vetoOpenCount =
      toNum(srv.veto_open_count) ?? openEntries.filter((e) => Boolean(e.veto_triggered_at_entry)).length;
    const maxSinglePos =
      toNum(srv.max_single_position_pct) ??
      openEntries.reduce((mx, e) => Math.max(mx, toNum(e.position_size_pct) ?? 0), 0);

    const topIndustries: Array<{ name: string; weight_pct: number; count: number }> = Array.isArray(srv.top_industries)
      ? srv.top_industries
      : (() => {
          const map = new Map<string, { name: string; weight_pct: number; count: number }>();
          for (const e of openEntries) {
            const ind = String(e.sw1_industry || '').trim();
            if (!ind) continue;
            const prev = map.get(ind) || { name: ind, weight_pct: 0, count: 0 };
            prev.weight_pct = Number((prev.weight_pct + (toNum(e.position_size_pct) ?? 0)).toFixed(1));
            prev.count += 1;
            map.set(ind, prev);
          }
          return [...map.values()].sort((a, b) => b.weight_pct - a.weight_pct).slice(0, 3);
        })();

    const topThemes: Array<{
      theme_slug: string;
      theme_name: string;
      weight_pct: number;
      stop_risk_pct: number;
      count: number;
      alert?: boolean;
    }> = Array.isArray(srv.top_themes)
      ? srv.top_themes
      : (() => {
          const map = new Map<
            string,
            { theme_slug: string; theme_name: string; weight_pct: number; stop_risk_pct: number; count: number; alert: boolean }
          >();
          for (const e of openEntries) {
            const slug = String(e.logic_link?.theme_slug || '').trim();
            if (!slug) continue;
            const name = String(e.logic_link?.theme_name || slug);
            const prev = map.get(slug) || {
              theme_slug: slug,
              theme_name: name,
              weight_pct: 0,
              stop_risk_pct: 0,
              count: 0,
              alert: false,
            };
            prev.weight_pct = Number((prev.weight_pct + (toNum(e.position_size_pct) ?? 0)).toFixed(1));
            prev.stop_risk_pct = Number((prev.stop_risk_pct + (computeEntryRiskPct(e) ?? 0)).toFixed(2));
            prev.count += 1;
            prev.alert = prev.weight_pct > 30 || prev.stop_risk_pct > 4;
            map.set(slug, prev);
          }
          return [...map.values()].sort((a, b) => b.weight_pct - a.weight_pct).slice(0, 5);
        })();

    const behaviorAudit = srv.behavior_audit || {};
    const frameworkAttribution: AnyRow[] = Array.isArray(srv.framework_attribution)
      ? srv.framework_attribution
      : (() => {
          const map = new Map<
            string,
            {
              framework_id: string;
              count: number;
              closed_count: number;
              wins: number;
              pnlSum: number;
              pnlCnt: number;
              alphaSum: number;
              alphaCnt: number;
            }
          >();
          for (const e of entries) {
            const fwId = String(e.framework_id || '未归类框架');
            const prev = map.get(fwId) || {
              framework_id: fwId,
              count: 0,
              closed_count: 0,
              wins: 0,
              pnlSum: 0,
              pnlCnt: 0,
              alphaSum: 0,
              alphaCnt: 0,
            };
            prev.count += 1;
            const pnl = toNum(e.realized_pnl_pct);
            if (e.status === 'CLOSED') {
              prev.closed_count += 1;
              if (pnl !== null) {
                prev.pnlSum += pnl;
                prev.pnlCnt += 1;
                if (pnl > 0) prev.wins += 1;
              }
            }
            const alpha = toNum(e.beta_alpha?.alpha_return_pct);
            if (alpha !== null) {
              prev.alphaSum += alpha;
              prev.alphaCnt += 1;
            }
            map.set(fwId, prev);
          }
          return [...map.values()].map((item) => ({
            framework_id: item.framework_id,
            count: item.count,
            closed_count: item.closed_count,
            win_rate_pct: item.pnlCnt > 0 ? Number(((item.wins / item.pnlCnt) * 100).toFixed(1)) : null,
            avg_pnl_pct: item.pnlCnt > 0 ? Number((item.pnlSum / item.pnlCnt).toFixed(2)) : null,
            avg_alpha_pct: item.alphaCnt > 0 ? Number((item.alphaSum / item.alphaCnt).toFixed(2)) : null,
          }));
        })();

    return {
      openTotalPos,
      targetEquity,
      budgetGap,
      totalStopRisk,
      nearStopCount,
      logicAlertCount,
      vetoOpenCount,
      maxSinglePos,
      topIndustries,
      topThemes,
      behaviorAudit,
      frameworkAttribution,
    };
  }, [journal?.portfolio_summary, openEntries, entries, overview?.allocation?.asset_bar?.equity_pct]);

  const budgetStatus: { tone: Tone; label: string } = useMemo(() => {
    const gap = portfolioSummary.budgetGap;
    if (gap === null) return { tone: 'neutral', label: '预算待同步' };
    if (gap > 5) return { tone: 'danger', label: '超配预警' };
    if (gap < -15) return { tone: 'neutral', label: '低配' };
    return { tone: 'success', label: '合规' };
  }, [portfolioSummary.budgetGap]);

  // Real-time 4-Rule Pre-Trade Gate evaluation inside Entry Drawer
  const preTradeGates = useMemo(() => {
    // 1. Veto gate
    let vetoTone: Tone = 'neutral';
    let vetoStatus = '待输入标的';
    let vetoDetail = '输入 6 位标的代码自动校验';
    if (vetoCheck.loading) {
      vetoTone = 'neutral';
      vetoStatus = '校验中…';
      vetoDetail = `正在核查 ${vetoCheck.checkedSymbol}`;
    } else if (vetoCheck.error) {
      vetoTone = 'warning';
      vetoStatus = '校验受限';
      vetoDetail = vetoCheck.error;
    } else if (vetoCheck.checkedSymbol) {
      if (vetoCheck.is_vetoed) {
        vetoTone = 'danger';
        vetoStatus = '触发红线否决';
        vetoDetail = vetoCheck.veto_reasons.join('；') || '命中排雷硬红线';
      } else {
        vetoTone = 'success';
        vetoStatus = '排雷通过';
        vetoDetail = [vetoCheck.name, vetoCheck.sw1_industry, vetoCheck.latest_close != null ? `最新 ${fmtNum(vetoCheck.latest_close)}` : '']
          .filter(Boolean)
          .join(' · ') || '未触及硬红线';
      }
    }

    // 2. Framework health gate
    let fwTone: Tone = 'neutral';
    let fwStatus = '未选框架';
    let fwDetail = '可选填所属常胜框架';
    if (frameworkInput) {
      const matchedFw = frameworks.find((f) => String(f.framework_id) === frameworkInput);
      const st = String(matchedFw?.status || '').toUpperCase();
      if (st === 'GREEN_HEALTHY' || st === 'GREEN') {
        fwTone = 'success';
        fwStatus = '绿灯健康';
        fwDetail = `${matchedFw?.name || frameworkInput} · 乘数 ${fmtNum(matchedFw?.recommended_weight_multiplier, 1)}x`;
      } else if (st === 'YELLOW_DECAY_WATCH' || st === 'YELLOW') {
        fwTone = 'warning';
        fwStatus = '黄灯降权';
        fwDetail = `${matchedFw?.name || frameworkInput} 处于观察降权期`;
      } else if (st === 'RED_SUSPEND' || st === 'RED') {
        fwTone = 'danger';
        fwStatus = '红灯停用';
        fwDetail = `${matchedFw?.name || frameworkInput} 处于停用期，禁止常规买入`;
      } else {
        fwTone = 'neutral';
        fwStatus = '自定义框架';
        fwDetail = frameworkInput;
      }
    }

    // 3. Single-trade risk <= 2% gate
    const refPrice = toNum(fillInput) ?? toNum(plannedInput) ?? vetoCheck.latest_close;
    const stopPrice = toNum(stopInput);
    const posPct = toNum(sizeInput);
    let riskGateTone: Tone = 'neutral';
    let riskGateStatus = '待填仓位与止损';
    let riskGateDetail = '铁律：仓位% × 距止损% <= 2.0%';
    if (actionInput === 'buy') {
      if (stopPrice === null) {
        riskGateTone = 'danger';
        riskGateStatus = '未设止损线';
        riskGateDetail = '买入决策必须设置盘中止损价';
      } else if (refPrice !== null && refPrice > 0 && posPct !== null && posPct > 0) {
        const distPct = Math.max(0, ((refPrice - stopPrice) / refPrice) * 100);
        const estRisk = (posPct * distPct) / 100;
        riskGateTone = riskTone(estRisk);
        riskGateStatus = estRisk > 2 ? `超 2% (${estRisk.toFixed(2)}%)` : `${estRisk.toFixed(2)}%`;
        riskGateDetail = `距止损 ${distPct.toFixed(1)}% · 单笔潜在风险 ${estRisk.toFixed(2)}%`;
      }
    } else {
      riskGateTone = 'success';
      riskGateStatus = '非开仓动作';
      riskGateDetail = `${actionInput.toUpperCase()} 不新增单笔止损敞口`;
    }

    // 4. Equity budget limit gate
    let budgetGateTone: Tone = 'neutral';
    let budgetGateStatus = '待核对预算';
    let budgetGateDetail = '对比「宏观与配置」当前权益建议上限';
    const targetEq = portfolioSummary.targetEquity;
    if (targetEq !== null) {
      const addPos = actionInput === 'buy' ? (posPct ?? 0) : 0;
      const projected = Number((portfolioSummary.openTotalPos + addPos).toFixed(1));
      if (projected > targetEq) {
        budgetGateTone = 'danger';
        budgetGateStatus = `超上限 (${projected.toFixed(1)}%)`;
        budgetGateDetail = `预计总仓位 ${projected.toFixed(1)}% > 权益预算 ${targetEq.toFixed(1)}%`;
      } else {
        budgetGateTone = 'success';
        budgetGateStatus = `预算内 (${projected.toFixed(1)}%)`;
        budgetGateDetail = `当前 ${portfolioSummary.openTotalPos.toFixed(1)}% + 本笔 ${addPos.toFixed(1)}% <= 上限 ${targetEq.toFixed(1)}%`;
      }
    }

    const hasRedAlert = [vetoTone, fwTone, riskGateTone, budgetGateTone].includes('danger');
    return {
      rules: [
        { key: 'veto', title: '1. 排雷硬红线', tone: vetoTone, status: vetoStatus, detail: vetoDetail },
        { key: 'fw', title: '2. 框架健康度', tone: fwTone, status: fwStatus, detail: fwDetail },
        { key: 'risk', title: '3. 单笔风控线 (<=2%)', tone: riskGateTone, status: riskGateStatus, detail: riskGateDetail },
        { key: 'budget', title: '4. 权益预算红线', tone: budgetGateTone, status: budgetGateStatus, detail: budgetGateDetail },
      ],
      hasRedAlert,
    };
  }, [
    vetoCheck,
    frameworkInput,
    frameworks,
    fillInput,
    plannedInput,
    stopInput,
    sizeInput,
    actionInput,
    portfolioSummary.targetEquity,
    portfolioSummary.openTotalPos,
  ]);

  const resetDrawerForm = () => {
    setSymbolInput('');
    setActionInput('buy');
    setTradeDateInput(todayIso());
    setFillInput('');
    setStopInput('');
    setSizeInput('');
    setFrameworkInput('');
    setLogicEntityId('');
    setLogicEntityManual(false);
    setPlannedInput('');
    setTargetInput('');
    setNotesInput('');
    setOverrideConfirmed(false);
    setFormError('');
    setVetoCheck(EMPTY_VETO_CHECK);
  };

  const handleCreateSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setFormError('');
    const sym = symbolInput.trim();
    if (!sym) {
      setFormError('请输入标的代码（如 600519 或 300750.SZ）');
      return;
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(tradeDateInput.trim())) {
      setFormError('交易日期格式须为 YYYY-MM-DD');
      return;
    }
    if (preTradeGates.hasRedAlert && !overrideConfirmed) {
      setFormError('当前触发买前铁律红灯：请勾选下方例外确认并在逻辑摘要中写明理由后提交。');
      return;
    }

    const payload: Record<string, any> = {
      symbol: sym,
      action: actionInput,
      trade_date: tradeDateInput.trim(),
      notes: notesInput.trim(),
    };
    if (plannedInput.trim()) payload.planned_price = Number(plannedInput);
    if (fillInput.trim()) payload.fill_price = Number(fillInput);
    if (stopInput.trim()) payload.stop_loss_price = Number(stopInput);
    if (targetInput.trim()) payload.target_price = Number(targetInput);
    if (sizeInput.trim()) payload.position_size_pct = Number(sizeInput);
    if (frameworkInput.trim()) payload.framework_id = frameworkInput.trim();

    try {
      const createdRes = await onCreateJournal?.(payload);
      const selectedEntity = logicEntityId
        ? logicEntities.find((ent) => ent.id === logicEntityId) || null
        : null;
      if (selectedEntity && typeof fetch === 'function') {
        let createdEntryId = String(
          (createdRes as Record<string, any> | undefined)?.entry_id ||
            (createdRes as Record<string, any> | undefined)?.entry?.entry_id ||
            (createdRes as Record<string, any> | undefined)?.id ||
            '',
        ).trim();
        if (!createdEntryId) {
          try {
            const latestRes = await fetch(withBase('/api/research/pit-cockpit/journal'), {
              credentials: 'same-origin',
              headers: { Accept: 'application/json' },
            });
            const latestData = (await latestRes.json().catch(() => null)) as { entries?: AnyRow[] } | null;
            const matched = (latestData?.entries || []).find(
              (item) => item.symbol === sym && item.trade_date === payload.trade_date,
            );
            createdEntryId = String(matched?.entry_id || latestData?.entries?.[0]?.entry_id || '');
          } catch {
            const fallback = entries.find(
              (item) => item.symbol === sym && item.trade_date === payload.trade_date,
            );
            createdEntryId = String(fallback?.entry_id || '');
          }
        }
        if (createdEntryId) {
          try {
            const linkRes = await fetch(withBase('/api/research/logic/cockpit-links'), {
              method: 'POST',
              credentials: 'same-origin',
              headers: {
                Accept: 'application/json',
                'Content-Type': 'application/json',
                'X-Research-User-Action': '?1',
              },
              body: JSON.stringify({
                entry_id: createdEntryId,
                symbol: sym,
                entity_id: selectedEntity.id,
                ...(selectedEntity.primary_theme_slug
                  ? { theme_slug: selectedEntity.primary_theme_slug }
                  : {}),
              }),
            });
            if (linkRes.ok) {
              onRefresh();
            } else {
              notifyToast('交易已入账，但逻辑档案关联未能保存', { tone: 'warning' });
            }
          } catch {
            notifyToast('交易已入账，但逻辑档案关联未能保存', { tone: 'warning' });
          }
        }
      }
      resetDrawerForm();
      setDrawerOpen(false);
      notifyToast('已记录投研决策与止损纪律', { tone: 'success' });
    } catch (err: any) {
      setFormError(String(err?.message || '写入交易账本失败'));
    }
  };

  const handleRecomputeAttribution = async () => {
    if (recomputingAttribution || typeof fetch !== 'function') return;
    setRecomputingAttribution(true);
    try {
      const res = await fetch(withBase('/api/research/logic/attribution/recompute'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({}),
      });
      const data = (await res.json().catch(() => null)) as Record<string, unknown> | null;
      if (!res.ok) {
        const msg = String(
          (data?.detail as Record<string, unknown> | undefined)?.message ||
            data?.detail ||
            data?.message ||
            `重算归因失败 (HTTP ${res.status})`,
        );
        notifyToast(msg, { tone: 'error' });
        return;
      }
      const updatedCount =
        typeof data?.updated_links_count === 'number'
          ? data.updated_links_count
          : typeof data?.updated_links === 'number'
            ? data.updated_links
            : typeof data?.recomputed === 'number'
              ? data.recomputed
              : null;
      notifyToast(
        updatedCount !== null
          ? `已完成 Beta/Alpha 归因重算（更新 ${updatedCount} 条）`
          : '已完成 Beta/Alpha 归因重算',
        { tone: 'success' },
      );
      onRefresh();
    } catch (err: any) {
      notifyToast(String(err?.message || '重算归因失败'), { tone: 'error' });
    } finally {
      setRecomputingAttribution(false);
    }
  };

  const openEditor = (entry: AnyRow) => {
    setEditingEntry(entry);
    setEditStopPrice(entry.stop_loss_price != null ? String(entry.stop_loss_price) : '');
    setEditExitPrice(entry.exit_price != null ? String(entry.exit_price) : '');
    setEditExitDate(entry.exit_date || todayIso());
    setEditLesson(entry.lesson_learned || '');
  };

  const handleSaveEdit = async (closeTrade: boolean) => {
    if (!editingEntry) return;
    const payload: Record<string, any> = {};
    if (editStopPrice.trim()) payload.stop_loss_price = Number(editStopPrice);
    if (editLesson.trim()) payload.lesson_learned = editLesson.trim();
    if (closeTrade) {
      if (!editExitPrice.trim()) {
        notifyToast('平仓结算须填写卖出/平仓价格', { tone: 'warning' });
        return;
      }
      payload.status = 'CLOSED';
      payload.exit_price = Number(editExitPrice);
      payload.exit_date = editExitDate.trim() || todayIso();
    }
    try {
      await onUpdateJournal?.(editingEntry.entry_id, payload);
      setEditingEntry(null);
      notifyToast(closeTrade ? '已平仓并更新复盘记录' : '已更新止损线与复盘备注', { tone: 'success' });
    } catch (err: any) {
      notifyToast(String(err?.message || '更新失败'), { tone: 'error' });
    }
  };

  const buildJournalTableRows = (list: AnyRow[]): DataTableRow[] =>
    list.map((entry) => {
      const sym = String(entry.symbol || '').trim();
      const dist = toNum(entry.distance_to_stop_pct);
      const distClass =
        dist === null
          ? 'rwb-strat-num'
          : dist <= 0
            ? 'rwb-strat-num rwb-strat-danger'
            : dist <= 3.0
              ? 'rwb-strat-num rwb-strat-warn'
              : 'rwb-strat-num';
      const singleRisk = computeEntryRiskPct(entry);
      const ba = entry.beta_alpha;
      const hasBetaAlpha = Boolean(
        ba &&
          (typeof ba.sector_beta_pct === 'number' ||
            typeof ba.alpha_return_pct === 'number' ||
            typeof ba.stock_return_pct === 'number'),
      );
      const baTooltip = hasBetaAlpha
        ? `个股收益 ${fmtPct(ba?.stock_return_pct, 2)} · 行业 Beta ${fmtPct(ba?.sector_beta_pct, 2)} · 超额 Alpha ${fmtPct(ba?.alpha_return_pct, 2)}`
        : undefined;
      const alert = entry.logic_alert;
      const alertHref = sanitizeHref(
        alert?.href ||
          (alert?.entity_id ? `#/frameworks/entities/${encodeURIComponent(alert.entity_id)}` : undefined),
      );
      const alertTooltip = alert?.reasons?.length ? alert.reasons.join('；') : alert?.label || undefined;

      return {
        id: String(entry.entry_id),
        cells: {
          symbol: (
            <div>
              {onOpenAsset && sym ? (
                <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(sym)}>
                  <span>{entry.name && entry.name !== sym ? entry.name : sym}</span>
                  {entry.name && entry.name !== sym ? (
                    <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
                  ) : null}
                </button>
              ) : (
                <strong>
                  {entry.name && entry.name !== sym ? `${entry.name} ` : ''}
                  {sym}
                </strong>
              )}
              <div className="rwb-strat-pill-row" style={{ marginTop: 'var(--space-0-5)' }}>
                <Badge tone={entry.status === 'CLOSED' ? 'neutral' : 'info'} size="sm">
                  {entry.status === 'CLOSED' ? '已平仓' : '持仓中'}
                </Badge>
                {entry.sw1_industry ? (
                  <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                    {entry.sw1_industry}
                  </span>
                ) : null}
              </div>
            </div>
          ),
          action: (
            <div>
              <span>
                {String(entry.action || '').toUpperCase()}
                {entry.position_size_pct != null ? (
                  <strong className="rwb-strat-num"> · {fmtPct(entry.position_size_pct, 1, false)}</strong>
                ) : null}
              </span>
              <div className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
                {entry.trade_date}
              </div>
            </div>
          ),
          prices: (
            <div className="rwb-strat-num">
              <div>入 {fmtNum(entry.fill_price ?? entry.planned_price)} / 损 {fmtNum(entry.stop_loss_price)}</div>
              <div className="rwb-strat-muted">现 {fmtNum(entry.latest_close ?? entry.exit_price)}</div>
            </div>
          ),
          dist: <span className={distClass}>{fmtPct(dist)}</span>,
          risk:
            singleRisk !== null ? (
              <Badge tone={riskTone(singleRisk)} size="sm">
                <span className="rwb-strat-num">{singleRisk.toFixed(2)}%</span>
              </Badge>
            ) : (
              <span className="rwb-strat-muted">--</span>
            ),
          perf: (
            <div className="rwb-strat-num">
              <span>{fmtPct(entry.subsequent_ret_5d_pct)} / {fmtPct(entry.subsequent_ret_20d_pct)}</span>
              {entry.realized_pnl_pct != null ? (
                <div className={pctToneClass(entry.realized_pnl_pct)}>实现 {fmtPct(entry.realized_pnl_pct)}</div>
              ) : null}
              {hasBetaAlpha ? (
                <div className="rwb-strat-beta-alpha rwb-strat-num" data-cockpit-beta-alpha="" data-tooltip={baTooltip}>
                  <span>β {fmtPct(ba?.sector_beta_pct, 1)}</span>
                  <span aria-hidden="true">·</span>
                  <span className={pctToneClass(ba?.alpha_return_pct)}>α {fmtPct(ba?.alpha_return_pct, 1)}</span>
                </div>
              ) : null}
            </div>
          ),
          discipline: (
            <div className="rwb-strat-pill-row">
              {alert ? (
                alertHref ? (
                  <a
                    className="rwb-strat-logic-link"
                    href={alertHref}
                    data-logic-alert-link=""
                    data-tooltip={alertTooltip}
                  >
                    <Badge tone={logicAlertTone(alert.tone)} size="sm" data-logic-alert={alert.tone}>
                      {alert.label}
                    </Badge>
                  </a>
                ) : (
                  <Badge
                    tone={logicAlertTone(alert.tone)}
                    size="sm"
                    data-logic-alert={alert.tone}
                    data-tooltip={alertTooltip}
                  >
                    {alert.label}
                  </Badge>
                )
              ) : null}
              {entry.veto_triggered_at_entry ? (
                <Badge tone="danger" size="sm">排雷否决</Badge>
              ) : null}
              {entry.discipline_clean === false ? (
                <Badge
                  tone="warning"
                  size="sm"
                  data-tooltip={(entry.discipline_violations || []).join('；')}
                >
                  违约 ({(entry.discipline_violations || []).length})
                </Badge>
              ) : (
                <Badge tone="success" size="sm">合规</Badge>
              )}
            </div>
          ),
          ops: (
            <div className="rwb-strat-row-actions">
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => openEditor(entry)}>
                调止损/平仓
              </Button>
              {pendingDeleteId === entry.entry_id ? (
                <>
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={busy}
                    onClick={() => {
                      if (editingEntry?.entry_id === entry.entry_id) setEditingEntry(null);
                      setPendingDeleteId(null);
                      void onDeleteJournal?.(entry.entry_id);
                    }}
                  >
                    删除
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busy} onClick={() => setPendingDeleteId(null)}>
                    取消
                  </Button>
                </>
              ) : (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  aria-label={`删除 ${sym}`}
                  data-tooltip="删除记录"
                  onClick={() => setPendingDeleteId(entry.entry_id)}
                >
                  <ShellIcon name="trash" />
                </Button>
              )}
            </div>
          ),
        },
      };
    });

  const journalCols: DataTableColumn[] = [
    { key: 'symbol', label: '标的 / 行业', align: 'left' },
    { key: 'action', label: '方向 / 仓位', align: 'left' },
    { key: 'prices', label: '入场 / 止损 / 现价', align: 'right' },
    { key: 'dist', label: '距止损线', align: 'right' },
    { key: 'risk', label: '单笔风险', align: 'right' },
    { key: 'perf', label: '5D / 20D · β/α', align: 'right' },
    { key: 'discipline', label: '逻辑与纪律', align: 'left' },
    { key: 'ops', label: '操作', align: 'right' },
  ];

  // Closed win rate & violation stats for Review tab
  const closedWinRatePct = useMemo(() => {
    const withPnl = closedEntries.filter((e) => toNum(e.realized_pnl_pct) !== null);
    if (!withPnl.length) return null;
    const wins = withPnl.filter((e) => (toNum(e.realized_pnl_pct) ?? 0) > 0).length;
    return Number(((wins / withPnl.length) * 100).toFixed(1));
  }, [closedEntries]);

  const missingStopViolations = useMemo(
    () => entries.filter((e) => e.action === 'buy' && e.stop_loss_price == null).length,
    [entries],
  );

  const attrCols: DataTableColumn[] = [
    { key: 'group', label: '框架 / 逻辑主线', align: 'left' },
    { key: 'count', label: '总笔数', align: 'right' },
    { key: 'closed', label: '已平仓', align: 'right' },
    { key: 'winRate', label: '胜率', align: 'right' },
    { key: 'avgPnl', label: '均盈亏', align: 'right' },
    { key: 'avgAlpha', label: '平均超额 α', align: 'right' },
  ];

  const attrRows: DataTableRow[] = useMemo(() => {
    const fwRows: DataTableRow[] = portfolioSummary.frameworkAttribution.map((item, idx) => ({
      id: `fw-${item.framework_id || idx}`,
      cells: {
        group: (
          <span>
            <Badge tone="neutral" size="sm">框架</Badge> <strong>{item.framework_id || '未归类'}</strong>
          </span>
        ),
        count: <span className="rwb-strat-num">{item.count ?? 0}</span>,
        closed: <span className="rwb-strat-num">{item.closed_count ?? 0}</span>,
        winRate: <span className="rwb-strat-num">{fmtPct(item.win_rate_pct, 1, false)}</span>,
        avgPnl: <span className={pctToneClass(item.avg_pnl_pct)}>{fmtPct(item.avg_pnl_pct)}</span>,
        avgAlpha: <span className={pctToneClass(item.avg_alpha_pct)}>{fmtPct(item.avg_alpha_pct)}</span>,
      },
    }));

    // Also aggregate Theme attribution from entries that have logic_link.theme_slug
    const themeMap = new Map<
      string,
      { slug: string; name: string; count: number; closed: number; wins: number; pnlSum: number; pnlCnt: number; alphaSum: number; alphaCnt: number }
    >();
    for (const e of entries) {
      const slug = String(e.logic_link?.theme_slug || '').trim();
      if (!slug) continue;
      const prev = themeMap.get(slug) || {
        slug,
        name: String(e.logic_link?.theme_name || slug),
        count: 0,
        closed: 0,
        wins: 0,
        pnlSum: 0,
        pnlCnt: 0,
        alphaSum: 0,
        alphaCnt: 0,
      };
      prev.count += 1;
      const pnl = toNum(e.realized_pnl_pct);
      if (e.status === 'CLOSED') {
        prev.closed += 1;
        if (pnl !== null) {
          prev.pnlSum += pnl;
          prev.pnlCnt += 1;
          if (pnl > 0) prev.wins += 1;
        }
      }
      const alpha = toNum(e.beta_alpha?.alpha_return_pct);
      if (alpha !== null) {
        prev.alphaSum += alpha;
        prev.alphaCnt += 1;
      }
      themeMap.set(slug, prev);
    }

    const themeRows: DataTableRow[] = [...themeMap.values()].map((t) => {
      const wr = t.pnlCnt > 0 ? Number(((t.wins / t.pnlCnt) * 100).toFixed(1)) : null;
      const avgPnl = t.pnlCnt > 0 ? Number((t.pnlSum / t.pnlCnt).toFixed(2)) : null;
      const avgAlpha = t.alphaCnt > 0 ? Number((t.alphaSum / t.alphaCnt).toFixed(2)) : null;
      return {
        id: `theme-${t.slug}`,
        cells: {
          group: (
            <span>
              <Badge tone="info" size="sm">主线</Badge> <strong>{t.name}</strong>
            </span>
          ),
          count: <span className="rwb-strat-num">{t.count}</span>,
          closed: <span className="rwb-strat-num">{t.closed}</span>,
          winRate: <span className="rwb-strat-num">{fmtPct(wr, 1, false)}</span>,
          avgPnl: <span className={pctToneClass(avgPnl)}>{fmtPct(avgPnl)}</span>,
          avgAlpha: <span className={pctToneClass(avgAlpha)}>{fmtPct(avgAlpha)}</span>,
        },
      };
    });

    return [...fwRows, ...themeRows];
  }, [portfolioSummary.frameworkAttribution, entries]);

  const inlineEditPanel = editingEntry ? (
    <div className="rwb-strat-inline-edit" role="region" aria-label="调整止损或平仓结算">
      <Field label={`调整 ${editingEntry.symbol} 止损价`}>
        {(attrs) => (
          <input
            {...attrs}
            type="number"
            step="0.01"
            min="0.01"
            className="rwb-strat-input"
            value={editStopPrice}
            onChange={(e) => setEditStopPrice(e.target.value)}
          />
        )}
      </Field>
      <Field label="平仓价（平仓时填写）">
        {(attrs) => (
          <input
            {...attrs}
            type="number"
            step="0.01"
            min="0.01"
            className="rwb-strat-input"
            value={editExitPrice}
            onChange={(e) => setEditExitPrice(e.target.value)}
          />
        )}
      </Field>
      <Field label="平仓日期">
        {(attrs) => (
          <input
            {...attrs}
            type="date"
            className="rwb-strat-input"
            value={editExitDate}
            onChange={(e) => setEditExitDate(e.target.value)}
          />
        )}
      </Field>
      <Field label="盘后教训 / 复盘">
        {(attrs) => (
          <input
            {...attrs}
            type="text"
            className="rwb-strat-input"
            value={editLesson}
            onChange={(e) => setEditLesson(e.target.value)}
          />
        )}
      </Field>
      <Button size="sm" variant="primary" disabled={busy} onClick={() => { void handleSaveEdit(false); }}>
        保存
      </Button>
      <Button size="sm" variant="secondary" disabled={busy} onClick={() => { void handleSaveEdit(true); }}>
        平仓
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setEditingEntry(null)}>
        取消
      </Button>
    </div>
  ) : null;

  const ba = portfolioSummary.behaviorAudit;

  const tabItems = [
    {
      value: 'open',
      label: '持仓中',
      badge: openEntries.length,
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-3)' }}>
          {inlineEditPanel}
          <DataTable
            ariaLabel="当前持仓与盘中止损作战表"
            columns={journalCols}
            rows={buildJournalTableRows(openEntries)}
            dense
            emptyTitle="当前无进行中持仓"
            emptyText="点击右上角「+ 记一笔决策」登记建仓与止损线，系统将自动按风控紧迫度排序监控。"
          />
        </div>
      ),
    },
    {
      value: 'closed',
      label: '已平仓',
      badge: closedEntries.length,
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-3)' }}>
          {inlineEditPanel}
          <DataTable
            ariaLabel="已平仓交易记录表"
            columns={journalCols}
            rows={buildJournalTableRows(closedEntries)}
            dense
            emptyTitle="暂无已平仓交易"
            emptyText="在持仓中点击「调止损/平仓」并填入平仓价后即可结算归档。"
          />
        </div>
      ),
    },
    {
      value: 'all',
      label: '全部',
      badge: entries.length,
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-3)' }}>
          {inlineEditPanel}
          <DataTable
            ariaLabel="全部交易决策记录表"
            columns={journalCols}
            rows={buildJournalTableRows(entries)}
            dense
            emptyTitle="账本尚无交易记录"
            emptyText="点击右上角「+ 记一笔决策」开始记录您的买方交易与风控纪律。"
          />
        </div>
      ),
    },
    {
      value: 'review',
      label: '纪律与心魔复盘',
      panel: (
        <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-4)' }}>
          {/* Performance & 4 Discipline Violation Counts */}
          <div className="rwb-strat-grid-4">
            <div className="rwb-strat-kpi-tile">
              <span className="rwb-strat-kpi-label">已平仓胜率</span>
              <span className="rwb-strat-kpi-value rwb-strat-num">{fmtPct(closedWinRatePct, 1, false)}</span>
              <span className="rwb-strat-kpi-sub rwb-strat-num">已平仓 {stats.closed_count ?? closedEntries.length} 笔</span>
            </div>
            <div className="rwb-strat-kpi-tile">
              <span className="rwb-strat-kpi-label">已平仓均盈亏</span>
              <span className={`rwb-strat-kpi-value ${pctToneClass(stats.avg_closed_pnl_pct)}`}>
                {fmtPct(stats.avg_closed_pnl_pct)}
              </span>
              <span className="rwb-strat-kpi-sub">真实平仓收益均值</span>
            </div>
            <div className="rwb-strat-kpi-tile">
              <span className="rwb-strat-kpi-label">逻辑胜率</span>
              <span className="rwb-strat-kpi-value rwb-strat-num">{fmtPct(stats.logic_accuracy_pct, 1, false)}</span>
              <span className="rwb-strat-kpi-sub">Logic OS 逻辑验证准确率</span>
            </div>
            <div className="rwb-strat-kpi-tile">
              <span className="rwb-strat-kpi-label">平均执行滑点</span>
              <span className="rwb-strat-kpi-value rwb-strat-num">
                {stats.avg_slippage_bps != null ? `${fmtNum(stats.avg_slippage_bps, 1)} bps` : '--'}
              </span>
              <span className="rwb-strat-kpi-sub">成交价 vs 计划价偏差</span>
            </div>
          </div>

          <GlassCard title="四类纪律违约统计" subtitle="所有例外交易自动留痕，复盘时强制回溯纠正">
            <div className="rwb-strat-grid-4">
              <div className="rwb-strat-kpi-tile">
                <span className="rwb-strat-kpi-label">总纪律违约</span>
                <span className={`rwb-strat-kpi-value rwb-strat-num${(stats.discipline_violation_count ?? 0) > 0 ? ' rwb-strat-warn' : ''}`}>
                  {stats.discipline_violation_count ?? 0}
                </span>
              </div>
              <div className="rwb-strat-kpi-tile">
                <span className="rwb-strat-kpi-label">排雷红线违约</span>
                <span className={`rwb-strat-kpi-value rwb-strat-num${(stats.veto_violation_count ?? 0) > 0 ? ' rwb-strat-danger' : ''}`}>
                  {stats.veto_violation_count ?? 0}
                </span>
              </div>
              <div className="rwb-strat-kpi-tile">
                <span className="rwb-strat-kpi-label">红灯框架违约</span>
                <span className={`rwb-strat-kpi-value rwb-strat-num${(stats.framework_red_violation_count ?? 0) > 0 ? ' rwb-strat-danger' : ''}`}>
                  {stats.framework_red_violation_count ?? 0}
                </span>
              </div>
              <div className="rwb-strat-kpi-tile">
                <span className="rwb-strat-kpi-label">未设止损买入</span>
                <span className={`rwb-strat-kpi-value rwb-strat-num${missingStopViolations > 0 ? ' rwb-strat-warn' : ''}`}>
                  {missingStopViolations}
                </span>
              </div>
            </div>
          </GlassCard>

          {/* Behavior Mind-Trap Audit Cards */}
          <GlassCard title="行为心魔复盘审计" subtitle="基于本地 PIT 日线确定性复算：卖飞代价 · 扛单代价 · 排雷放弃正反馈">
            <div className="rwb-strat-grid-3">
              <article className="rwb-strat-mindtrap-card">
                <span className="rwb-strat-kpi-label">卖飞追踪（平仓后 20D 均涨跌）</span>
                <span className={`rwb-strat-mindtrap-val ${pctToneClass(ba.avg_post_exit_20d_pct)}`}>
                  {fmtPct(ba.avg_post_exit_20d_pct)}
                </span>
                <span className="rwb-strat-kpi-sub rwb-strat-num">
                  卖飞样本 {ba.missed_gain_count ?? 0} 笔（平仓后继续大涨）
                </span>
              </article>
              <article className="rwb-strat-mindtrap-card">
                <span className="rwb-strat-kpi-label">扛单代价（破止损额外回撤）</span>
                <span className={`rwb-strat-mindtrap-val ${pctToneClass(ba.avg_stop_breach_extra_dd_pct)}`}>
                  {fmtPct(ba.avg_stop_breach_extra_dd_pct)}
                </span>
                <span className="rwb-strat-kpi-sub rwb-strat-num">
                  击穿止损未走样本 {ba.stop_breach_count ?? 0} 笔
                </span>
              </article>
              <article className="rwb-strat-mindtrap-card">
                <span className="rwb-strat-kpi-label">排雷放弃验证（skip 后 20D 表现）</span>
                <span className={`rwb-strat-mindtrap-val ${pctToneClass(ba.skip_avg_20d_ret_pct)}`}>
                  {fmtPct(ba.skip_avg_20d_ret_pct)}
                </span>
                <span className="rwb-strat-kpi-sub rwb-strat-num">
                  放弃记录 {ba.skip_count ?? 0} 笔（负值代表成功避坑）
                </span>
              </article>
            </div>
          </GlassCard>

          {/* Framework / Theme Attribution Breakdown */}
          <GlassCard title="框架与逻辑主线归因拆解" subtitle="按常胜框架与 Logic OS 主线汇总胜率、平均盈亏与超额 α">
            <DataTable
              ariaLabel="框架与逻辑主线归因表"
              columns={attrCols}
              rows={attrRows}
              dense
              emptyTitle="暂无归因统计数据"
              emptyText="记录交易并关联框架或 Logic OS 档案后自动汇总。"
            />
          </GlassCard>
        </div>
      ),
    },
  ];

  const alertItems: AnyRow[] = useMemo(
    () => (Array.isArray(alerts?.alerts) ? alerts.alerts : []),
    [alerts?.alerts],
  );
  const alertCounts = useMemo(() => {
    const raw = alerts?.counts;
    if (raw && typeof raw === 'object') {
      return {
        critical: Number(raw.critical) || 0,
        warning: Number(raw.warning) || 0,
        info: Number(raw.info) || 0,
        total: Number(raw.total) || 0,
      };
    }
    const critical = alertItems.filter((a) => a.severity === 'critical').length;
    const warning = alertItems.filter((a) => a.severity === 'warning').length;
    const info = alertItems.filter((a) => a.severity === 'info').length;
    return { critical, warning, info, total: alertItems.length };
  }, [alerts?.counts, alertItems]);

  const alertChannels: AnyRow[] = useMemo(
    () => (Array.isArray(alerts?.channels) ? alerts.channels : []),
    [alerts?.channels],
  );
  const enabledAlertChannels = useMemo(
    () => alertChannels.filter((c) => c && c.enabled !== false),
    [alertChannels],
  );

  useEffect(() => {
    if (!enabledAlertChannels.length) {
      setSelectedChannelId('');
      return;
    }
    if (!selectedChannelId || !enabledAlertChannels.some((c) => String(c.id) === selectedChannelId)) {
      setSelectedChannelId(String(enabledAlertChannels[0].id || ''));
    }
  }, [enabledAlertChannels, selectedChannelId]);

  const filteredAlerts = useMemo(() => {
    const rank: Record<string, number> = { critical: 3, warning: 2, info: 1 };
    const threshold = rank[minSeverity] ?? 2;
    return alertItems.filter((item) => (rank[String(item?.severity || 'info')] ?? 1) >= threshold);
  }, [alertItems, minSeverity]);

  const handleAlertsPushAction = async (dryRun: boolean) => {
    if (!onPushAlerts) return;
    setLocalPushBusy(true);
    setPushFeedback(null);
    try {
      const res = await onPushAlerts({
        ...(selectedChannelId ? { channel_id: selectedChannelId } : {}),
        min_severity: minSeverity,
        dry_run: dryRun,
      });
      if (dryRun) {
        setAlertPreview({
          title: String(res?.title || '风控预警通知预览'),
          markdown: String(res?.markdown || '当前筛选级别下暂无可推送预警。'),
          alert_count: typeof res?.alert_count === 'number' ? res.alert_count : filteredAlerts.length,
        });
      } else if (res?.pushed === true) {
        const msg = `已推送风控预警通知（共 ${res?.alert_count ?? filteredAlerts.length} 条）`;
        setPushFeedback({ tone: 'success', text: msg });
        notifyToast(msg, { tone: 'success' });
      } else {
        const isUnconfigured = res?.reason === 'channel_not_configured';
        const msg = String(
          res?.message ||
            (isUnconfigured
              ? '尚未配置可用的通知推送通道，请前往设置页完成配置。'
              : `推送未完成（${res?.reason || 'unknown'}）`),
        );
        setPushFeedback({ tone: 'warning', text: msg });
        notifyToast(msg, { tone: 'warning' });
      }
    } catch (err: any) {
      const msg = String(err?.message || (dryRun ? '预览预警卡片失败' : '推送预警通知失败'));
      setPushFeedback({ tone: 'danger', text: msg });
      notifyToast(msg, { tone: 'error' });
    } finally {
      setLocalPushBusy(false);
    }
  };

  const lakeUnavailable = Boolean(journal && journal.available === false);

  return (
    <div className="rwb-strat-root" data-strategy-journal-workspace="true">
      <header className="rwb-strat-header rwb-sticky-page-head">
        <div className="rwb-strat-title-group">
          <p className="rwb-strat-eyebrow">STRATEGY · PORTFOLIO &amp; RISK JOURNAL</p>
          <div className="rwb-strat-title-row">
            <ShellIcon name="shield" />
            <h1>持仓与风控</h1>
            <Badge tone="info" size="sm">
              持仓中 <span className="rwb-strat-num">{openEntries.length}</span>
            </Badge>
          </div>
        </div>
        <div className="rwb-strat-header-actions">
          <Button
            variant="secondary"
            size="sm"
            data-journal-alerts-trigger=""
            onClick={() => {
              setAlertsModalOpen(true);
              setPushFeedback(null);
              if (onRefreshAlerts && !alerts) {
                void onRefreshAlerts();
              }
            }}
          >
            <ShellIcon name="bell" />
            <span>风控预警 &amp; 推送</span>
            {alertCounts.total > 0 ? (
              <Badge
                tone={alertCounts.critical > 0 ? 'danger' : alertCounts.warning > 0 ? 'warning' : 'neutral'}
                size="sm"
              >
                <span className="rwb-strat-num">{alertCounts.total}</span>
              </Badge>
            ) : null}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            data-cockpit-recompute-attribution=""
            pending={recomputingAttribution}
            disabled={busy || recomputingAttribution}
            onClick={() => { void handleRecomputeAttribution(); }}
          >
            <ShellIcon name="refresh" />
            <span>重算归因</span>
          </Button>
          <Button
            variant="primary"
            size="sm"
            data-strategy-new-decision=""
            onClick={() => setDrawerOpen(true)}
          >
            <ShellIcon name="plus" />
            <span>+ 记一笔决策</span>
          </Button>
          <RefreshButton label="刷新" loading={loading} onClick={() => onRefresh()} />
        </div>
      </header>

      {error ? (
        <StatusBanner tone="danger" title="持仓与风控数据异常">
          {error}
        </StatusBanner>
      ) : null}

      {loading && !journal ? (
        <StateView variant="loading" layout="table" title="正在加载持仓与风控账本" />
      ) : lakeUnavailable ? (
        <StateView
          variant="empty"
          title="尚未检测到本地 PIT 投研数据湖"
          action={<Button variant="primary" onClick={() => onRefresh()}>重新检测</Button>}
        >
          当前环境未挂载 WorkDisk 或本地 PIT SQLite 库（{journal?.reason || 'pit_lake_not_found'}）。
        </StateView>
      ) : (
        <>
          {/* Top Portfolio Budget & Dual-Concentration Bar */}
          <section className="rwb-strat-tier" aria-label="组合预算与双集中度对账栏">
            <div className="rwb-strat-summary-strip">
              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">总仓位 vs 权益建议上限</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  <span>{fmtPct(portfolioSummary.openTotalPos, 1, false)}</span>
                  <span className="rwb-strat-muted">/</span>
                  <span>{fmtPct(portfolioSummary.targetEquity, 1, false)}</span>
                  <Badge tone={budgetStatus.tone} size="sm">{budgetStatus.label}</Badge>
                </span>
                <span className="rwb-strat-summary-sub rwb-strat-num">
                  预算差额 {fmtPct(portfolioSummary.budgetGap, 1, true)}
                </span>
              </div>

              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">组合总潜在止损风险</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  <span className={portfolioSummary.totalStopRisk > 6 ? 'rwb-strat-danger' : portfolioSummary.totalStopRisk > 4 ? 'rwb-strat-warn' : ''}>
                    {fmtPct(portfolioSummary.totalStopRisk, 2, false)}
                  </span>
                </span>
                <span className="rwb-strat-summary-sub">全部持仓单笔风险敞口合计</span>
              </div>

              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">盘中红线预警计数</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  <Badge tone={portfolioSummary.nearStopCount > 0 ? 'warning' : 'neutral'} size="sm">
                    近止损 {portfolioSummary.nearStopCount}
                  </Badge>
                  <Badge tone={portfolioSummary.logicAlertCount > 0 ? 'danger' : 'neutral'} size="sm">
                    逻辑告警 {portfolioSummary.logicAlertCount}
                  </Badge>
                  <Badge tone={portfolioSummary.vetoOpenCount > 0 ? 'danger' : 'neutral'} size="sm">
                    排雷 {portfolioSummary.vetoOpenCount}
                  </Badge>
                </span>
              </div>

              <div className="rwb-strat-summary-cell">
                <span className="rwb-strat-summary-label">单标的最高仓位</span>
                <span className="rwb-strat-summary-value rwb-strat-num">
                  {fmtPct(portfolioSummary.maxSinglePos, 1, false)}
                </span>
                <span className="rwb-strat-summary-sub">单票集中度监控</span>
              </div>
            </div>

            <div className="rwb-strat-grid-2">
              <div className="rwb-strat-conc-card">
                <div className="rwb-strat-conc-head">
                  <span>申万一级行业集中度 Top 3</span>
                  <span className="rwb-strat-muted">按 OPEN 仓位合并</span>
                </div>
                {portfolioSummary.topIndustries.length > 0 ? (
                  <div className="rwb-strat-bar-list">
                    {portfolioSummary.topIndustries.map((ind) => (
                      <div className="rwb-strat-bar-row" key={ind.name}>
                        <span className="rwb-strat-bar-label">
                          <strong>{ind.name}</strong>
                          <span className="rwb-strat-muted rwb-strat-num">({ind.count})</span>
                        </span>
                        <span className="rwb-strat-bar-track">
                          <span
                            className={`rwb-strat-bar-fill${ind.weight_pct > 30 ? ' tone-warning' : ''}`}
                            style={{ width: `${Math.min(100, Math.max(2, ind.weight_pct))}%` }}
                          />
                        </span>
                        <span className="rwb-strat-bar-val rwb-strat-num">{ind.weight_pct.toFixed(1)}%</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                    暂无持仓行业分布数据。
                  </span>
                )}
              </div>

              <div className="rwb-strat-conc-card">
                <div className="rwb-strat-conc-head">
                  <span>Logic OS 同逻辑主线合并敞口</span>
                  <a className="rwb-strat-inline-link" href="#/frameworks/themes">主线图谱 ↗</a>
                </div>
                {portfolioSummary.topThemes.length > 0 ? (
                  <div className="rwb-strat-bar-list">
                    {portfolioSummary.topThemes.map((th) => {
                      const warned = Boolean(th.alert || th.weight_pct > 30 || th.stop_risk_pct > 4);
                      return (
                        <div className="rwb-strat-bar-row" key={th.theme_slug}>
                          <span className="rwb-strat-bar-label">
                            <strong>{th.theme_name || th.theme_slug}</strong>
                            {warned ? (
                              <Badge tone="warning" size="sm" data-tooltip="同主线仓位>30%或合并止损风险>4%，警惕伪分散">
                                集中预警
                              </Badge>
                            ) : null}
                          </span>
                          <span className="rwb-strat-bar-track">
                            <span
                              className={`rwb-strat-bar-fill${warned ? ' tone-danger' : ''}`}
                              style={{ width: `${Math.min(100, Math.max(2, th.weight_pct))}%` }}
                            />
                          </span>
                          <span className="rwb-strat-bar-val rwb-strat-num" data-tooltip={`合并止损风险 ${th.stop_risk_pct.toFixed(2)}%`}>
                            {th.weight_pct.toFixed(1)}% / 损{th.stop_risk_pct.toFixed(1)}%
                          </span>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                    关联逻辑档案后，自动穿透统计同主线合并仓位与止损风险（防伪分散）。
                  </span>
                )}
              </div>
            </div>
          </section>

          {/* Main Area: 4 View Tabs */}
          <Tabs
            label="持仓与复盘视图"
            gliding
            value={activeTab}
            onChange={(next) => setActiveTab(next as 'open' | 'closed' | 'all' | 'review')}
            items={tabItems}
          />
        </>
      )}

      {/* Risk Alerts & Controlled Channel Push Modal */}
      <GlassModal
        title="风控预警 & 通知推送"
        open={alertsModalOpen}
        size="lg"
        onClose={() => setAlertsModalOpen(false)}
      >
        <div className="rwb-strat-tier" data-journal-alerts-modal="">
          <div className="rwb-strat-toolbar">
            <div className="rwb-strat-pill-row">
              <Badge tone={alertCounts.critical > 0 ? 'danger' : 'neutral'} size="sm">
                严重 <span className="rwb-strat-num">{alertCounts.critical}</span>
              </Badge>
              <Badge tone={alertCounts.warning > 0 ? 'warning' : 'neutral'} size="sm">
                警告 <span className="rwb-strat-num">{alertCounts.warning}</span>
              </Badge>
              <Badge tone="neutral" size="sm">
                提示 <span className="rwb-strat-num">{alertCounts.info}</span>
              </Badge>
              {alerts?.as_of_date ? (
                <span className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
                  基准日 {alerts.as_of_date}
                </span>
              ) : null}
            </div>
            <SegmentedControl
              label="预警最低严重级别"
              hideLegend
              size="sm"
              value={minSeverity}
              options={[
                { value: 'critical', label: '仅严重' },
                { value: 'warning', label: '警告及以上' },
                { value: 'info', label: '全部预警' },
              ]}
              onChange={(next) => {
                setMinSeverity(next as 'critical' | 'warning' | 'info');
                setAlertPreview(null);
              }}
            />
          </div>

          {alertsLoading && !alerts ? (
            <StateView variant="loading" layout="feed" title="正在扫描持仓止损、排雷与土壤切换预警" />
          ) : filteredAlerts.length > 0 ? (
            <div className="rwb-strat-alerts-list" role="list" aria-label="实时风控预警列表">
              {filteredAlerts.map((item, idx) => {
                const sev = String(item.severity || 'info');
                const sevTone: Tone = sev === 'critical' ? 'danger' : sev === 'warning' ? 'warning' : 'neutral';
                const sevLabel = sev === 'critical' ? '严重' : sev === 'warning' ? '警告' : '提示';
                const safeActionHref = sanitizeHref(item.action_href);
                return (
                  <article
                    key={String(item.id || idx)}
                    className="rwb-strat-alert-row"
                    role="listitem"
                    data-alert-severity={sev}
                  >
                    <div className="rwb-strat-alert-head">
                      <div className="rwb-strat-pill-row">
                        <Badge tone={sevTone} size="sm">{sevLabel}</Badge>
                        <strong>{item.title || item.kind || '风控预警'}</strong>
                      </div>
                      <div className="rwb-strat-pill-row">
                        {item.symbol && onOpenAsset ? (
                          <button
                            type="button"
                            className="rwb-strat-sym-btn rwb-strat-num"
                            onClick={() => {
                              setAlertsModalOpen(false);
                              onOpenAsset(String(item.symbol));
                            }}
                          >
                            {item.symbol}
                          </button>
                        ) : item.symbol ? (
                          <span className="rwb-strat-muted rwb-strat-num">{item.symbol}</span>
                        ) : null}
                        {safeActionHref ? (
                          <a
                            className="rwb-strat-inline-link"
                            href={safeActionHref}
                            onClick={() => setAlertsModalOpen(false)}
                          >
                            查看 →
                          </a>
                        ) : null}
                      </div>
                    </div>
                    {item.detail ? <p className="rwb-strat-alert-detail">{item.detail}</p> : null}
                    {item.trade_date ? (
                      <div className="rwb-strat-alert-meta rwb-strat-num">触发日期 {item.trade_date}</div>
                    ) : null}
                  </article>
                );
              })}
            </div>
          ) : (
            <div className="rwb-strat-hint-row">
              <span>当前筛选级别下暂无触发的风控预警，持仓纪律良好。</span>
            </div>
          )}

          {/* Channel Selector & Actions */}
          <div className="rwb-strat-alert-push-box">
            {enabledAlertChannels.length > 0 ? (
              <Field label="通知推送通道">
                {(attrs) => (
                  <Select
                    {...attrs}
                    aria-label="通知推送通道"
                    value={selectedChannelId}
                    onChange={(e) => setSelectedChannelId(e.target.value)}
                  >
                    {enabledAlertChannels.map((ch) => (
                      <option key={String(ch.id)} value={String(ch.id)}>
                        {ch.name || ch.id}{ch.kind ? ` (${ch.kind})` : ''}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            ) : (
              <StatusBanner
                tone="warning"
                title="尚未配置可用的通知推送通道"
                actions={
                  <a
                    className="rwb-strat-inline-link"
                    href="#/settings/channels"
                    onClick={() => setAlertsModalOpen(false)}
                  >
                    前往通道设置 →
                  </a>
                }
              >
                仍可点击下方「预览飞书/通知卡片」检查 Markdown 内容；实际推送前需先在设置中启用飞书或 Webhook 通道。
              </StatusBanner>
            )}

            {pushFeedback ? (
              <StatusBanner
                tone={pushFeedback.tone}
                onDismiss={() => setPushFeedback(null)}
                actions={
                  pushFeedback.tone !== 'success' ? (
                    <a
                      className="rwb-strat-inline-link"
                      href="#/settings/channels"
                      onClick={() => setAlertsModalOpen(false)}
                    >
                      检查通道设置 →
                    </a>
                  ) : undefined
                }
              >
                {pushFeedback.text}
              </StatusBanner>
            ) : null}

            <div className="rwb-strat-row-actions">
              <Button
                size="sm"
                variant="secondary"
                pending={localPushBusy || pushingAlerts}
                disabled={localPushBusy || pushingAlerts || !onPushAlerts}
                data-alerts-preview-btn=""
                onClick={() => { void handleAlertsPushAction(true); }}
              >
                <ShellIcon name="eye" />
                <span>预览飞书/通知卡片</span>
              </Button>
              <Button
                size="sm"
                variant="primary"
                pending={localPushBusy || pushingAlerts}
                disabled={localPushBusy || pushingAlerts || !onPushAlerts}
                data-alerts-push-btn=""
                onClick={() => { void handleAlertsPushAction(false); }}
              >
                <ShellIcon name="send" />
                <span>立即推送通知</span>
              </Button>
            </div>
          </div>

          {alertPreview ? (
            <div className="rwb-strat-alert-preview" data-alerts-markdown-preview="">
              <div className="rwb-strat-hint-row">
                <strong>{alertPreview.title || '通知卡片 Markdown 预览'}</strong>
                <span className="rwb-strat-num">包含 {alertPreview.alert_count ?? 0} 条预警</span>
              </div>
              <SafeMarkdown content={alertPreview.markdown || ''} />
            </div>
          ) : null}
        </div>
      </GlassModal>

      {/* Fast 10-Second Entry Drawer with Real-Time 4-Rule Pre-Trade Gate */}
      <GlassModal
        title="记一笔投研决策"
        open={drawerOpen}
        drawer
        size="md"
        onClose={() => setDrawerOpen(false)}
      >
        <div className="rwb-strat-gate-grid" role="region" aria-label="买前四项铁律实时门禁">
          {preTradeGates.rules.map((rule) => (
            <div key={rule.key} className="rwb-strat-gate-item" data-gate-tone={rule.tone}>
              <div className="rwb-strat-gate-head">
                <strong>{rule.title}</strong>
                <Badge tone={rule.tone} size="sm">{rule.status}</Badge>
              </div>
              <span className="rwb-strat-gate-detail" data-tooltip={rule.detail}>{rule.detail}</span>
            </div>
          ))}
        </div>

        <form className="rwb-strat-drawer-form" onSubmit={(ev) => { void handleCreateSubmit(ev); }}>
          <div className="rwb-strat-form-row-2">
            <Field label="标的代码" required>
              {(attrs) => (
                <input
                  {...attrs}
                  type="text"
                  className="rwb-strat-input"
                  placeholder="600519 或 300750.SZ"
                  value={symbolInput}
                  onChange={(e) => {
                    setSymbolInput(e.target.value);
                    setLogicEntityManual(false);
                  }}
                />
              )}
            </Field>
            <Field label="交易方向">
              {(attrs) => (
                <Select
                  {...attrs}
                  aria-label="交易方向"
                  value={actionInput}
                  onChange={(e) => setActionInput(e.target.value as 'buy' | 'sell' | 'hold' | 'skip')}
                >
                  <option value="buy">买入 (buy)</option>
                  <option value="sell">卖出 (sell)</option>
                  <option value="hold">持有观察 (hold)</option>
                  <option value="skip">排雷放弃 (skip)</option>
                </Select>
              )}
            </Field>
          </div>

          {vetoCheck.checkedSymbol && (vetoCheck.name || vetoCheck.latest_close !== null) ? (
            <div className="rwb-strat-hint-row">
              <span>
                {vetoCheck.name ? <strong>{vetoCheck.name}</strong> : null}
                {vetoCheck.sw1_industry ? ` · ${vetoCheck.sw1_industry}` : ''}
                {vetoCheck.latest_close !== null ? ` · 参考现价 ${fmtNum(vetoCheck.latest_close)}` : ''}
              </span>
              {vetoCheck.latest_close !== null && !fillInput ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setFillInput(String(vetoCheck.latest_close))}
                >
                  填入参考价
                </Button>
              ) : null}
            </div>
          ) : null}

          <div className="rwb-strat-form-row-2">
            <Field label="交易日期" required>
              {(attrs) => (
                <input
                  {...attrs}
                  type="date"
                  className="rwb-strat-input"
                  value={tradeDateInput}
                  onChange={(e) => setTradeDateInput(e.target.value)}
                />
              )}
            </Field>
            <Field label="实际成交价">
              {(attrs) => (
                <input
                  {...attrs}
                  type="number"
                  step="0.01"
                  min="0.01"
                  className="rwb-strat-input"
                  placeholder="如 1523.50"
                  value={fillInput}
                  onChange={(e) => setFillInput(e.target.value)}
                />
              )}
            </Field>
          </div>

          <div className="rwb-strat-form-row-2">
            <Field label="盘中止损价">
              {(attrs) => (
                <input
                  {...attrs}
                  type="number"
                  step="0.01"
                  min="0.01"
                  className="rwb-strat-input"
                  placeholder="买入必填止损价"
                  value={stopInput}
                  onChange={(e) => setStopInput(e.target.value)}
                />
              )}
            </Field>
            <Field label="仓位占比 %">
              {(attrs) => (
                <input
                  {...attrs}
                  type="number"
                  step="0.5"
                  min="0"
                  max="100"
                  className="rwb-strat-input"
                  placeholder="如 10"
                  value={sizeInput}
                  onChange={(e) => setSizeInput(e.target.value)}
                />
              )}
            </Field>
          </div>

          <Field label="所属常胜框架">
            {(attrs) => (
              <Select
                {...attrs}
                aria-label="所属常胜框架"
                value={frameworkInput}
                onChange={(e) => setFrameworkInput(e.target.value)}
              >
                <option value="">不指定框架（可选）</option>
                {frameworks.map((fw) => (
                  <option key={fw.framework_id} value={fw.framework_id}>
                    {decayShortTag(fw.status)} {fw.name} ({fw.framework_id})
                  </option>
                ))}
              </Select>
            )}
          </Field>

          <Field label="关联 Logic OS 逻辑档案">
            {(attrs) => (
              <Select
                {...attrs}
                aria-label="关联逻辑档案"
                data-cockpit-logic-entity-select=""
                value={logicEntityId}
                onChange={(e) => {
                  setLogicEntityId(e.target.value);
                  setLogicEntityManual(true);
                }}
              >
                <option value="">不关联逻辑档案（可选）</option>
                {logicEntities.map((ent) => (
                  <option key={ent.id} value={ent.id}>
                    {ent.name}{ent.symbol ? ` (${ent.symbol})` : ''}
                  </option>
                ))}
              </Select>
            )}
          </Field>

          <Field label="核心逻辑摘要 / 止损纪律">
            {(attrs) => (
              <input
                {...attrs}
                type="text"
                className="rwb-strat-input"
                placeholder="写明触发买入/放弃的核心依据与例外说明…"
                value={notesInput}
                onChange={(e) => setNotesInput(e.target.value)}
              />
            )}
          </Field>

          <details className="rwb-strat-details">
            <summary>
              <span>高级字段（计划价 / 目标止盈价）</span>
              <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>用于计算滑点与盈亏比</span>
            </summary>
            <div className="rwb-strat-details-body">
              <div className="rwb-strat-form-row-2">
                <Field label="计划价格">
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="number"
                      step="0.01"
                      min="0.01"
                      className="rwb-strat-input"
                      placeholder="可选"
                      value={plannedInput}
                      onChange={(e) => setPlannedInput(e.target.value)}
                    />
                  )}
                </Field>
                <Field label="目标止盈价">
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="number"
                      step="0.01"
                      min="0.01"
                      className="rwb-strat-input"
                      placeholder="可选"
                      value={targetInput}
                      onChange={(e) => setTargetInput(e.target.value)}
                    />
                  )}
                </Field>
              </div>
            </div>
          </details>

          {preTradeGates.hasRedAlert ? (
            <label className="rwb-strat-hint-row" style={{ cursor: 'pointer' }}>
              <span>
                <input
                  type="checkbox"
                  checked={overrideConfirmed}
                  onChange={(e) => setOverrideConfirmed(e.target.checked)}
                />{' '}
                我已知悉买前铁律红灯告警，仍按买方裁量例外入账并留痕复盘
              </span>
            </label>
          ) : null}

          {formError ? (
            <StatusBanner tone="warning" title="请核对表单" onDismiss={() => setFormError('')}>
              {formError}
            </StatusBanner>
          ) : null}

          <div className="rwb-strat-row-actions">
            <Button variant="ghost" onClick={() => setDrawerOpen(false)}>
              取消
            </Button>
            <Button type="submit" variant="primary" pending={busy}>
              <ShellIcon name="save" />
              保存
            </Button>
          </div>
        </form>
      </GlassModal>
    </div>
  );
}
