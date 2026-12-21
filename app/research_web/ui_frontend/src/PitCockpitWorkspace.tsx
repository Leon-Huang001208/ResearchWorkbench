import { useEffect, useState, type FormEvent } from 'react';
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
import { DataTable, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  PitCockpitCreateJournalPayload,
  PitCockpitFactorsData,
  PitCockpitIndustriesData,
  PitCockpitJournalData,
  PitCockpitJournalEntry,
  PitCockpitOverviewData,
  PitCockpitProfileKind,
  PitCockpitUpdateJournalPayload,
} from './workspace-types';

export interface PitCockpitWorkspaceProps {
  loading?: boolean;
  busy?: boolean;
  error?: string;
  profile?: PitCockpitProfileKind;
  overview?: PitCockpitOverviewData | null;
  factors?: PitCockpitFactorsData | null;
  industries?: PitCockpitIndustriesData | null;
  journal?: PitCockpitJournalData | null;
  factorCategory?: string;
  factorAudit?: string;
  factorQuery?: string;
  factorSort?: string;
  industrySort?: string;
  onRefresh?: () => void;
  onProfileChange?: (profile: PitCockpitProfileKind) => void;
  onFilterFactors?: (filters: {
    category?: string;
    audit_status?: string;
    q?: string;
    sort_by?: string;
  }) => void;
  onSortIndustries?: (sortBy: string) => void;
  onCreateJournal?: (payload: PitCockpitCreateJournalPayload) => Promise<any> | void;
  onUpdateJournal?: (entryId: string, payload: PitCockpitUpdateJournalPayload) => Promise<any> | void;
  onDeleteJournal?: (entryId: string) => Promise<any> | void;
}

const NOOP = () => {};

function fmtNum(val: number | null | undefined, digits = 2, signed = false): string {
  if (val === null || val === undefined || val === ('' as any) || !Number.isFinite(Number(val))) return '--';
  const n = Number(val);
  const prefix = signed && n > 0 ? '+' : '';
  return `${prefix}${n.toFixed(digits)}`;
}

function fmtPct(val: number | null | undefined, digits = 2, signed = true): string {
  if (val === null || val === undefined || val === ('' as any) || !Number.isFinite(Number(val))) return '--';
  const n = Number(val);
  const prefix = signed && n > 0 ? '+' : '';
  return `${prefix}${n.toFixed(digits)}%`;
}

function pctToneClass(val: number | null | undefined): string {
  if (val === null || val === undefined || !Number.isFinite(Number(val)) || Number(val) === 0) {
    return 'rwb-cockpit-num';
  }
  return Number(val) > 0 ? 'rwb-cockpit-num rwb-cockpit-pos' : 'rwb-cockpit-num rwb-cockpit-neg';
}

function decayBadgeMeta(status: string): { tone: Tone; label: string } {
  if (status === 'GREEN_HEALTHY') return { tone: 'success', label: 'GREEN_HEALTHY · 绿灯运行' };
  if (status === 'YELLOW_DECAY_WATCH') return { tone: 'warning', label: 'YELLOW_DECAY_WATCH · 降权观察' };
  if (status === 'RED_SUSPEND') return { tone: 'danger', label: 'RED_SUSPEND · 红灯停用' };
  return { tone: 'neutral', label: status || '--' };
}

function auditBadgeMeta(status: string): { tone: Tone; label: string } {
  const s = String(status || '').toLowerCase();
  if (s === 'passed' || s === 'pass') return { tone: 'success', label: 'AUDIT_PASS' };
  if (s.includes('fail')) return { tone: 'danger', label: 'AUDIT_FAIL' };
  return { tone: 'warning', label: status ? status.toUpperCase() : 'PENDING' };
}

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

interface CockpitLogicEntityOption {
  id: string;
  symbol: string;
  name: string;
  primary_theme_slug?: string | null;
}

function readCockpitBasePath(): string {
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

function withCockpitBase(path: string): string {
  const base = readCockpitBasePath();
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

export function PitCockpitWorkspace({
  loading = false,
  busy = false,
  error = '',
  profile = 'aggressive',
  overview = null,
  factors = null,
  industries = null,
  journal = null,
  factorCategory = '',
  factorAudit = '',
  factorQuery = '',
  factorSort = 'oos_icir',
  industrySort = 'ret_20d',
  onRefresh = NOOP,
  onProfileChange = NOOP,
  onFilterFactors = NOOP,
  onSortIndustries = NOOP,
  onCreateJournal,
  onUpdateJournal,
  onDeleteJournal,
}: PitCockpitWorkspaceProps) {
  const [symbolInput, setSymbolInput] = useState('');
  const [actionInput, setActionInput] = useState<'buy' | 'sell' | 'hold' | 'skip'>('buy');
  const [tradeDateInput, setTradeDateInput] = useState(todayIso());
  const [plannedInput, setPlannedInput] = useState('');
  const [fillInput, setFillInput] = useState('');
  const [stopInput, setStopInput] = useState('');
  const [targetInput, setTargetInput] = useState('');
  const [sizeInput, setSizeInput] = useState('');
  const [frameworkInput, setFrameworkInput] = useState('');
  const [logicEntityId, setLogicEntityId] = useState('');
  const [logicEntities, setLogicEntities] = useState<CockpitLogicEntityOption[]>([]);
  const [recomputingAttribution, setRecomputingAttribution] = useState(false);
  const [notesInput, setNotesInput] = useState('');
  const [formError, setFormError] = useState('');

  useEffect(() => {
    if (typeof fetch !== 'function') return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    fetch(withCockpitBase('/api/research/logic/entities'), {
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
        const mapped: CockpitLogicEntityOption[] = [];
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
        // Silent graceful fallback when Logic OS entities endpoint is unavailable.
      });
    return () => controller?.abort();
  }, []);

  const [editingEntry, setEditingEntry] = useState<PitCockpitJournalEntry | null>(null);
  const [editStopPrice, setEditStopPrice] = useState('');
  const [editExitPrice, setEditExitPrice] = useState('');
  const [editExitDate, setEditExitDate] = useState(todayIso());
  const [editLesson, setEditLesson] = useState('');
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const [searchDraft, setSearchDraft] = useState(factorQuery);

  const lakeUnavailable = Boolean(overview && overview.available === false);
  const marketState = overview?.market_state || {};
  const allocation = overview?.allocation || {};
  const assetBar = allocation.asset_bar || { equity_pct: 0, bond_pct: 0, gold_pct: 0, cash_pct: 100 };
  const vetoSummary = overview?.veto_summary || { veto_count: 0, items: [] };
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
  const decayFrameworks = overview?.decay_monitor?.frameworks || [];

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
    const payload: PitCockpitCreateJournalPayload = {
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
            const latestRes = await fetch(withCockpitBase('/api/research/pit-cockpit/journal'), {
              credentials: 'same-origin',
              headers: { Accept: 'application/json' },
            });
            const latestData = (await latestRes.json().catch(() => null)) as {
              entries?: PitCockpitJournalEntry[];
            } | null;
            const matched = (latestData?.entries || []).find(
              (item) => item.symbol === sym && item.trade_date === payload.trade_date,
            );
            createdEntryId = matched?.entry_id || latestData?.entries?.[0]?.entry_id || '';
          } catch {
            // Fall back to existing prop entries if available.
            const fallback = (journal?.entries || []).find(
              (item) => item.symbol === sym && item.trade_date === payload.trade_date,
            );
            createdEntryId = fallback?.entry_id || '';
          }
        }
        if (createdEntryId) {
          try {
            const linkRes = await fetch(withCockpitBase('/api/research/logic/cockpit-links'), {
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
      setSymbolInput('');
      setPlannedInput('');
      setFillInput('');
      setStopInput('');
      setTargetInput('');
      setSizeInput('');
      setLogicEntityId('');
      setNotesInput('');
      notifyToast('已记录投研持仓决策与止损位', { tone: 'success' });
    } catch (err: any) {
      const msg = String(err?.message || '记录失败，请检查输入参数');
      setFormError(msg);
    }
  };

  const handleRecomputeAttribution = async () => {
    if (recomputingAttribution || typeof fetch !== 'function') return;
    setRecomputingAttribution(true);
    try {
      const res = await fetch(withCockpitBase('/api/research/logic/attribution/recompute'), {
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

  const openEditor = (entry: PitCockpitJournalEntry) => {
    setEditingEntry(entry);
    setEditStopPrice(entry.stop_loss_price != null ? String(entry.stop_loss_price) : '');
    setEditExitPrice(entry.exit_price != null ? String(entry.exit_price) : '');
    setEditExitDate(entry.exit_date || todayIso());
    setEditLesson(entry.lesson_learned || '');
  };

  const handleSaveEdit = async (closeTrade: boolean) => {
    if (!editingEntry) return;
    const payload: PitCockpitUpdateJournalPayload = {};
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

  const ablationCols: DataTableColumn[] = [
    { key: 'name', label: '框架名称', align: 'left' },
    { key: 'status', label: '衰减状态', align: 'left' },
    { key: 'ks_cagr', label: '有 Kill-Switch 年化', align: 'right' },
    { key: 'ks_dd', label: '有 Kill-Switch 回撤', align: 'right' },
    { key: 'ai_cagr', label: '满仓对照年化', align: 'right' },
    { key: 'ai_dd', label: '满仓对照回撤', align: 'right' },
    { key: 'dd_red', label: '回撤降幅', align: 'right' },
    { key: 'weight', label: '建议权重乘数', align: 'right' },
  ];

  const ablationRows: DataTableRow[] = decayFrameworks.map((fw) => {
    const meta = decayBadgeMeta(fw.status);
    return {
      id: fw.framework_id,
      cells: {
        name: (
          <span data-tooltip={fw.school || fw.framework_id}>
            {fw.name}
          </span>
        ),
        status: <Badge tone={meta.tone} size="sm">{meta.label}</Badge>,
        ks_cagr: <span className={pctToneClass(fw.with_kill_switch?.cagr_pct ?? fw.oos_cagr_pct)}>{fmtPct(fw.with_kill_switch?.cagr_pct ?? fw.oos_cagr_pct)}</span>,
        ks_dd: <span className="rwb-cockpit-num">{fmtPct(fw.with_kill_switch?.max_dd_pct ?? fw.oos_max_dd_pct, 2, false)}</span>,
        ai_cagr: <span className={pctToneClass(fw.always_invested?.cagr_pct)}>{fmtPct(fw.always_invested?.cagr_pct)}</span>,
        ai_dd: <span className="rwb-cockpit-num">{fmtPct(fw.always_invested?.max_dd_pct, 2, false)}</span>,
        dd_red: <span className="rwb-cockpit-num">{fmtPct(fw.dd_reduction_pct, 1, false)}</span>,
        weight: <span className="rwb-cockpit-num">{fmtNum(fw.recommended_weight_multiplier, 1)}x</span>,
      },
    };
  });

  const factorCols: DataTableColumn[] = [
    { key: 'factor', label: '因子', align: 'left' },
    { key: 'category', label: '类别', align: 'left' },
    { key: 'audit', label: '量化审计', align: 'left' },
    { key: 'icir', label: 'OOS ICIR', align: 'right' },
    { key: 'ic', label: 'OOS Rank IC', align: 'right' },
    { key: 'cagr', label: '现金开关年化', align: 'right' },
    { key: 'dd', label: '最大回撤', align: 'right' },
  ];

  const factorRows: DataTableRow[] = (factors?.factors || []).map((f) => {
    const ab = auditBadgeMeta(f.quant_audit_status);
    return {
      id: f.factor_id,
      cells: {
        factor: (
          <span data-tooltip={f.formula_desc || f.factor_id}>
            <strong>{f.factor_name}</strong> <small>({f.factor_id})</small>
          </span>
        ),
        category: f.category || '--',
        audit: <Badge tone={ab.tone} size="sm">{ab.label}</Badge>,
        icir: <span className={pctToneClass(f.oos_icir)}>{fmtNum(f.oos_icir, 3, true)}</span>,
        ic: <span className={pctToneClass(f.oos_rank_ic ?? f.oos_ic)}>{fmtNum(f.oos_rank_ic ?? f.oos_ic, 4, true)}</span>,
        cagr: <span className={pctToneClass(f.oos_cagr_pct)}>{fmtPct(f.oos_cagr_pct)}</span>,
        dd: <span className="rwb-cockpit-num">{fmtPct(f.oos_max_dd_pct, 2, false)}</span>,
      },
    };
  });

  const industryCols: DataTableColumn[] = [
    { key: 'name', label: '申万一级行业', align: 'left' },
    { key: 'close', label: '最新点位', align: 'right' },
    { key: 'r5', label: '5日涨跌', align: 'right' },
    { key: 'r20', label: '20日动量', align: 'right' },
    { key: 'r60', label: '60日趋势', align: 'right' },
    { key: 'dd60', label: '60日回撤', align: 'right' },
  ];

  const industryRows: DataTableRow[] = (industries?.industries || []).map((ind) => ({
    id: ind.symbol,
    cells: {
      name: (
        <span data-tooltip={`${ind.symbol} · ${ind.trade_date}`}>
          {ind.name}
        </span>
      ),
      close: <span className="rwb-cockpit-num">{fmtNum(ind.latest_close, 2)}</span>,
      r5: <span className={pctToneClass(ind.ret_5d_pct)}>{fmtPct(ind.ret_5d_pct)}</span>,
      r20: <span className={pctToneClass(ind.ret_20d_pct)}>{fmtPct(ind.ret_20d_pct)}</span>,
      r60: <span className={pctToneClass(ind.ret_60d_pct)}>{fmtPct(ind.ret_60d_pct)}</span>,
      dd60: <span className="rwb-cockpit-num">{fmtPct(ind.max_dd_60d_pct, 2, false)}</span>,
    },
  }));

  const journalEntries = journal?.entries || [];
  const journalStats = journal?.stats;

  const journalCols: DataTableColumn[] = [
    { key: 'symbol', label: '标的', align: 'left' },
    { key: 'action', label: '方向 / 日期', align: 'left' },
    { key: 'prices', label: '成交 / 止损 / 最新', align: 'right' },
    { key: 'dist', label: '距止损线', align: 'right' },
    { key: 'perf', label: '5D / 20D / 已实现', align: 'right' },
    { key: 'discipline', label: '风控纪律', align: 'left' },
    { key: 'ops', label: '操作', align: 'right' },
  ];

  const journalRows: DataTableRow[] = journalEntries.map((entry) => {
    const dist = entry.distance_to_stop_pct;
    const distClass =
      dist === null || dist === undefined
        ? 'rwb-cockpit-num'
        : dist <= 2.0
          ? 'rwb-cockpit-num rwb-cockpit-warn'
          : 'rwb-cockpit-num';
    return {
      id: entry.entry_id,
      cells: {
        symbol: (
          <div>
            <strong>{entry.name && entry.name !== entry.symbol ? `${entry.name} ` : ''}{entry.symbol}</strong>
            <div>
              <Badge tone={entry.status === 'CLOSED' ? 'neutral' : 'info'} size="sm">
                {entry.status === 'CLOSED' ? '已平仓' : '持仓中'}
              </Badge>
            </div>
          </div>
        ),
        action: (
          <div>
            <span>{entry.action.toUpperCase()}</span>
            <div className="rwb-cockpit-num">{entry.trade_date}</div>
          </div>
        ),
        prices: (
          <div className="rwb-cockpit-num">
            <div>入 {fmtNum(entry.fill_price ?? entry.planned_price)} / 损 {fmtNum(entry.stop_loss_price)}</div>
            <div>现 {fmtNum(entry.latest_close ?? entry.exit_price)}</div>
          </div>
        ),
        dist: <span className={distClass}>{fmtPct(dist)}</span>,
        perf: (() => {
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
          return (
            <div className="rwb-cockpit-num">
              <span>{fmtPct(entry.subsequent_ret_5d_pct)} / {fmtPct(entry.subsequent_ret_20d_pct)}</span>
              {entry.realized_pnl_pct !== null && entry.realized_pnl_pct !== undefined ? (
                <div className={pctToneClass(entry.realized_pnl_pct)}>实现 {fmtPct(entry.realized_pnl_pct)}</div>
              ) : null}
              {hasBetaAlpha ? (
                <div
                  className="rwb-cockpit-beta-alpha rwb-cockpit-num"
                  data-cockpit-beta-alpha=""
                  data-tooltip={baTooltip}
                >
                  <span>β {fmtPct(ba?.sector_beta_pct, 1)}</span>
                  <span aria-hidden="true">·</span>
                  <span className={pctToneClass(ba?.alpha_return_pct)}>
                    α {fmtPct(ba?.alpha_return_pct, 1)}
                  </span>
                </div>
              ) : null}
            </div>
          );
        })(),
        discipline: (() => {
          const alert = entry.logic_alert;
          const alertHref = sanitizeHref(
            alert?.href ||
              (alert?.entity_id
                ? `#/frameworks/entities/${encodeURIComponent(alert.entity_id)}`
                : undefined),
          );
          const alertTooltip = alert?.reasons?.length
            ? alert.reasons.join('；')
            : alert?.label || undefined;
          return (
            <div className="rwb-cockpit-pill-list">
              {alert ? (
                alertHref ? (
                  <a
                    className="rwb-cockpit-logic-alert-link"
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
                <Badge tone="danger" size="sm">触发排雷一票否决</Badge>
              ) : null}
              {!entry.discipline_clean ? (
                <Badge tone="warning" size="sm" data-tooltip={entry.discipline_violations.join('；')}>
                  纪律告警 ({entry.discipline_violations.length})
                </Badge>
              ) : (
                <Badge tone="success" size="sm">纪律合规</Badge>
              )}
            </div>
          );
        })(),
        ops: (
          <div className="rwb-cockpit-journal-actions">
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
                  确认删除
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => setPendingDeleteId(null)}
                >
                  取消
                </Button>
              </>
            ) : (
              <Button
                size="sm"
                variant="danger"
                disabled={busy}
                onClick={() => setPendingDeleteId(entry.entry_id)}
              >
                删除
              </Button>
            )}
          </div>
        ),
      },
    };
  });

  return (
    <div className="rwb-cockpit-root" data-pit-cockpit-workspace="true">
      <header className="rwb-cockpit-header rwb-sticky-page-head">
        <div className="rwb-cockpit-title-group">
          <p className="rwb-cockpit-eyebrow">PIT ALPHA COCKPIT · WORKDISK LAKE</p>
          <div className="rwb-cockpit-title-row">
            <ShellIcon name="shield" />
            <h1>投研指挥舱</h1>
            {marketState.regime_label ? (
              <Badge tone="info" size="sm">{marketState.regime_label}</Badge>
            ) : null}
            {overview?.available ? (
              <Badge tone={vetoSummary.veto_count > 0 ? 'danger' : 'success'} size="sm">
                排雷否决 <span className="rwb-cockpit-num">{vetoSummary.veto_count}</span> 股
              </Badge>
            ) : null}
          </div>
        </div>

        <div className="rwb-cockpit-header-actions">
          <SegmentedControl
            label="配置风险偏好"
            hideLegend
            size="sm"
            value={profile}
            options={[
              { value: 'aggressive', label: '进攻配置' },
              { value: 'balanced', label: '均衡配置' },
            ]}
            onChange={(next) => onProfileChange(next as PitCockpitProfileKind)}
          />
          <RefreshButton label="刷新指挥舱" loading={loading} onClick={() => onRefresh()} />
        </div>
      </header>

      {error ? (
        <StatusBanner tone="danger" title="指挥舱数据刷新异常">
          {error}
        </StatusBanner>
      ) : null}

      {loading && !overview ? (
        <StateView variant="loading" title="正在加载投研指挥舱" />
      ) : lakeUnavailable ? (
        <StateView
          variant="empty"
          title="尚未检测到本地 PIT 投研数据湖"
          action={<Button variant="primary" onClick={() => onRefresh()}>重新检测数据湖</Button>}
        >
          当前环境未挂载 WorkDisk 或本地 PIT SQLite 库（{overview?.reason || 'pit_lake_not_found'}）。挂载后点击刷新即可实时读取市场土壤、常胜框架、因子货架与交易账本。
        </StateView>
      ) : (
        <>
          {/* Panel 1: 市场土壤 & 周度配置 */}
          <GlassCard
            title="1. 市场土壤 & 周度配置"
            subtitle={
              marketState.as_of_date
                ? `截至 ${marketState.as_of_date} · ${allocation.regime_headline || 'Meta-Regime 动态切换视图'}`
                : 'Meta-Regime 市场状态与周度资产配置视图'
            }
          >
            <div className="rwb-cockpit-kpi-grid">
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">市场状态</span>
                <span className="rwb-cockpit-kpi-value">{marketState.regime_label || '--'}</span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">趋势强度分</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">{fmtNum(marketState.trend_score, 1)}</span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">电风扇轮动速度</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">{fmtNum(marketState.fan_rotation_speed, 1)}</span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">泡沫温度计</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">{fmtNum(marketState.bubble_temp_score, 1)}</span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">20日成长/价值</span>
                <span className={`rwb-cockpit-kpi-value ${pctToneClass(marketState.growth_vs_value_20d)}`}>
                  {fmtPct(marketState.growth_vs_value_20d)}
                </span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">已核验 ChartSpec</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">
                  {overview?.intake_summary?.chart_specs_count ?? 0}
                </span>
              </div>
            </div>

            <div className="rwb-cockpit-alloc-bar" role="img" aria-label="大类资产建议配置比例">
              <div className="rwb-cockpit-alloc-seg equity" style={{ width: `${assetBar.equity_pct}%` }} />
              <div className="rwb-cockpit-alloc-seg bond" style={{ width: `${assetBar.bond_pct}%` }} />
              <div className="rwb-cockpit-alloc-seg gold" style={{ width: `${assetBar.gold_pct}%` }} />
              <div className="rwb-cockpit-alloc-seg cash" style={{ width: `${assetBar.cash_pct}%` }} />
            </div>

            <div className="rwb-cockpit-alloc-legend">
              <span className="rwb-cockpit-legend-item">
                <span className="rwb-cockpit-swatch equity" />
                权益风险预算 <strong className="rwb-cockpit-num">{fmtPct(assetBar.equity_pct, 1, false)}</strong>
              </span>
              <span className="rwb-cockpit-legend-item">
                <span className="rwb-cockpit-swatch bond" />
                国债防御盾 <strong className="rwb-cockpit-num">{fmtPct(assetBar.bond_pct, 1, false)}</strong>
              </span>
              <span className="rwb-cockpit-legend-item">
                <span className="rwb-cockpit-swatch gold" />
                黄金对冲 <strong className="rwb-cockpit-num">{fmtPct(assetBar.gold_pct, 1, false)}</strong>
              </span>
              <span className="rwb-cockpit-legend-item">
                <span className="rwb-cockpit-swatch cash" />
                现金/货基 <strong className="rwb-cockpit-num">{fmtPct(assetBar.cash_pct, 1, false)}</strong>
              </span>
            </div>

            {vetoSummary.items.length > 0 ? (
              <div className="rwb-cockpit-veto-list" aria-label="最新排雷一票否决样本">
                {vetoSummary.items.slice(0, 4).map((item) => (
                  <div className="rwb-cockpit-veto-row" key={`${item.symbol}-${item.trade_date}`}>
                    <span>
                      <strong>{item.name}</strong> ({item.symbol}) · {item.trade_date}
                    </span>
                    <span>{item.reasons.join('；') || '触发硬红线排雷否决'}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </GlassCard>

          {/* Panel 2: 动态常胜框架 & 衰减监控 */}
          <GlassCard
            title="2. 动态常胜框架 & 衰减监控"
            subtitle={`框架健康度：绿灯 ${decaySummary.frameworks_green} · 黄灯观察 ${decaySummary.frameworks_yellow} · 红灯停用 ${decaySummary.frameworks_red}（形态卡 ${decaySummary.patterns_total} 个）`}
          >
            <div className="rwb-cockpit-fw-grid">
              {decayFrameworks.map((fw) => {
                const badge = decayBadgeMeta(fw.status);
                return (
                  <article className="rwb-cockpit-fw-card" key={fw.framework_id}>
                    <div className="rwb-cockpit-fw-head">
                      <h3 className="rwb-cockpit-fw-title">{fw.name}</h3>
                      <Badge tone={badge.tone} size="sm">{badge.label}</Badge>
                    </div>
                    <div className="rwb-cockpit-fw-meta rwb-cockpit-num">
                      <span>OOS 年化 {fmtPct(fw.oos_cagr_pct)}</span>
                      <span>夏普 {fmtNum(fw.oos_sharpe, 2)}</span>
                      <span>OOS 回撤 {fmtPct(fw.oos_max_dd_pct, 2, false)}</span>
                      <span>乘数 {fmtNum(fw.recommended_weight_multiplier, 1)}x</span>
                    </div>
                    <p className="rwb-cockpit-fw-action">{fw.action || fw.kill_switch_rule || '--'}</p>
                  </article>
                );
              })}
            </div>

            <div style={{ marginTop: 'var(--space-4)' }}>
              <DataTable
                caption="Kill-Switch 消融对照（带风控开关 vs 始终满仓对照组）"
                ariaLabel="常胜框架 Kill-Switch 消融对照表"
                columns={ablationCols}
                rows={ablationRows}
                dense
                emptyTitle="暂无常胜框架回测账本"
                emptyText="待运行框架回测与衰减监控流水线后展示消融对照结果。"
              />
            </div>
          </GlassCard>

          {/* Panel 3: 因子货架 & 31 行业周期 */}
          <div className="rwb-cockpit-grid-2">
            <GlassCard
              title="3A. 量化因子货架"
              subtitle={`共 ${factors?.total ?? 0} 个 PIT 校验因子`}
            >
              <div className="rwb-cockpit-toolbar">
                <input
                  type="search"
                  className="rwb-cockpit-input"
                  aria-label="搜索因子名称或代码"
                  placeholder="搜索因子代码/名称/公式…"
                  value={searchDraft}
                  onChange={(e) => {
                    const nextQ = e.target.value;
                    setSearchDraft(nextQ);
                    onFilterFactors({
                      category: factorCategory,
                      audit_status: factorAudit,
                      q: nextQ,
                      sort_by: factorSort,
                    });
                  }}
                />
                <Select
                  aria-label="筛选因子类别"
                  value={factorCategory}
                  onChange={(e) =>
                    onFilterFactors({
                      category: e.target.value,
                      audit_status: factorAudit,
                      q: searchDraft,
                      sort_by: factorSort,
                    })
                  }
                >
                  <option value="">全部类别</option>
                  {(factors?.categories || []).map((cat) => (
                    <option key={cat} value={cat}>{cat}</option>
                  ))}
                </Select>
                <Select
                  aria-label="筛选量化审计状态"
                  value={factorAudit}
                  onChange={(e) =>
                    onFilterFactors({
                      category: factorCategory,
                      audit_status: e.target.value,
                      q: searchDraft,
                      sort_by: factorSort,
                    })
                  }
                >
                  <option value="">全部审计状态</option>
                  <option value="passed">已通过 (passed)</option>
                  <option value="pending">待审 (pending)</option>
                  <option value="failed_replication">复现失败</option>
                </Select>
                <Select
                  aria-label="因子排序方式"
                  value={factorSort}
                  onChange={(e) =>
                    onFilterFactors({
                      category: factorCategory,
                      audit_status: factorAudit,
                      q: searchDraft,
                      sort_by: e.target.value,
                    })
                  }
                >
                  <option value="oos_icir">按 OOS ICIR</option>
                  <option value="oos_rank_ic">按 OOS Rank IC</option>
                  <option value="oos_cagr">按现金开关年化</option>
                  <option value="factor_id">按因子 ID</option>
                </Select>
              </div>
              <DataTable
                ariaLabel="PIT 量化因子货架表"
                columns={factorCols}
                rows={factorRows}
                dense
                emptyTitle="暂无匹配因子"
                emptyText="调整筛选条件或等待因子扫描流水线写入结果。"
              />
            </GlassCard>

            <GlassCard
              title="3B. 申万 31 行业周期矩阵"
              subtitle={industries?.as_of_date ? `截至 ${industries.as_of_date}` : 'SW1 动量与回撤矩阵'}
              actions={
                <Select
                  aria-label="行业周期排序方式"
                  value={industrySort}
                  onChange={(e) => onSortIndustries(e.target.value)}
                >
                  <option value="ret_20d">按 20 日动量</option>
                  <option value="ret_5d">按 5 日涨跌</option>
                  <option value="ret_60d">按 60 日趋势</option>
                  <option value="max_dd_60d">按 60 日回撤</option>
                  <option value="name">按行业名称</option>
                </Select>
              }
            >
              <DataTable
                ariaLabel="申万 31 行业周期表"
                columns={industryCols}
                rows={industryRows}
                dense
                emptyTitle="暂无行业周期数据"
                emptyText="等待 `index_daily_bars` 写入 SW1 日线后展示。"
              />
              {industries?.alt_series?.length ? (
                <div className="rwb-cockpit-pill-list" aria-label="行业替代景气指标">
                  {industries.alt_series.slice(0, 6).map((s) => (
                    <Badge key={`${s.series_id}-${s.business_date}`} tone="neutral" size="sm">
                      {s.domain_tag}: <span className="rwb-cockpit-num">{fmtNum(s.value, 2)}</span> {s.unit}
                    </Badge>
                  ))}
                </div>
              ) : null}
            </GlassCard>
          </div>

          {/* Panel 4: 个人持仓与盘中止损账本 */}
          <GlassCard
            title="4. 个人持仓与盘中止损账本"
            subtitle="记录建仓价、计划价、盘中止损线与七维/排雷纪律校验；写入均经 X-Research-User-Action 与文件锁保护"
            actions={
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
            }
          >
            <div className="rwb-cockpit-kpi-grid" style={{ marginBottom: 'var(--space-4)' }}>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">总记录 / 持仓中</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">
                  {journalStats?.total_decisions ?? 0} / {journalStats?.open_count ?? 0}
                </span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">逻辑胜率</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">
                  {fmtPct(journalStats?.logic_accuracy_pct, 1, false)}
                </span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">平均执行滑点</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">
                  {journalStats?.avg_slippage_bps != null ? `${fmtNum(journalStats.avg_slippage_bps, 1)} bps` : '--'}
                </span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">已平仓均盈亏</span>
                <span className={`rwb-cockpit-kpi-value ${pctToneClass(journalStats?.avg_closed_pnl_pct)}`}>
                  {fmtPct(journalStats?.avg_closed_pnl_pct)}
                </span>
              </div>
              <div className="rwb-cockpit-kpi-tile">
                <span className="rwb-cockpit-kpi-label">纪律违约次数</span>
                <span className="rwb-cockpit-kpi-value rwb-cockpit-num">
                  {journalStats?.discipline_violation_count ?? 0}
                </span>
              </div>
            </div>

            {journalStats && (journalStats.veto_violation_count > 0 || journalStats.framework_red_violation_count > 0) ? (
              <div style={{ marginBottom: 'var(--space-3)' }}>
                <StatusBanner tone="danger" title="检测到红线违约决策">
                  历史记录中存在 <span className="rwb-cockpit-num">{journalStats.veto_violation_count}</span> 次触及排雷一票否决买入及{' '}
                  <span className="rwb-cockpit-num">{journalStats.framework_red_violation_count}</span> 次红灯休眠期违规交易，请在复盘中强制纠正。
                </StatusBanner>
              </div>
            ) : null}

            <form className="rwb-cockpit-form-grid" onSubmit={(ev) => { void handleCreateSubmit(ev); }}>
              <Field label="标的代码" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    type="text"
                    className="rwb-cockpit-input"
                    placeholder="600519 或 300750.SZ"
                    value={symbolInput}
                    onChange={(e) => setSymbolInput(e.target.value)}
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
              <Field label="交易日期" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    type="date"
                    className="rwb-cockpit-input"
                    value={tradeDateInput}
                    onChange={(e) => setTradeDateInput(e.target.value)}
                  />
                )}
              </Field>
              <Field label="计划价格">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="number"
                    step="0.01"
                    min="0.01"
                    className="rwb-cockpit-input"
                    placeholder="如 1520.00"
                    value={plannedInput}
                    onChange={(e) => setPlannedInput(e.target.value)}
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
                    className="rwb-cockpit-input"
                    placeholder="如 1523.50"
                    value={fillInput}
                    onChange={(e) => setFillInput(e.target.value)}
                  />
                )}
              </Field>
              <Field label="盘中止损价">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="number"
                    step="0.01"
                    min="0.01"
                    className="rwb-cockpit-input"
                    placeholder="如 1440.00"
                    value={stopInput}
                    onChange={(e) => setStopInput(e.target.value)}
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
                    className="rwb-cockpit-input"
                    placeholder="可选"
                    value={targetInput}
                    onChange={(e) => setTargetInput(e.target.value)}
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
                    className="rwb-cockpit-input"
                    placeholder="如 15"
                    value={sizeInput}
                    onChange={(e) => setSizeInput(e.target.value)}
                  />
                )}
              </Field>
              <Field label="所属框架 ID">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="text"
                    className="rwb-cockpit-input"
                    placeholder="如 fw_quality_moat"
                    value={frameworkInput}
                    onChange={(e) => setFrameworkInput(e.target.value)}
                  />
                )}
              </Field>
              <Field label="关联逻辑档案">
                {(attrs) => (
                  <Select
                    {...attrs}
                    aria-label="关联逻辑档案"
                    data-cockpit-logic-entity-select=""
                    value={logicEntityId}
                    onChange={(e) => setLogicEntityId(e.target.value)}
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
              <Field label="逻辑摘要 / 备忘" className="rwb-cockpit-form-span-full">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="text"
                    className="rwb-cockpit-input"
                    placeholder="写明触发买入/放弃的核心依据与止损纪律…"
                    value={notesInput}
                    onChange={(e) => setNotesInput(e.target.value)}
                  />
                )}
              </Field>
              <div>
                <Button type="submit" variant="primary" pending={busy}>
                  <ShellIcon name="plus" />
                  写入交易账本
                </Button>
              </div>
            </form>

            {formError ? (
              <StatusBanner tone="warning" title="请核对表单字段" onDismiss={() => setFormError('')}>
                {formError}
              </StatusBanner>
            ) : null}

            {editingEntry ? (
              <div className="rwb-cockpit-inline-edit" role="region" aria-label="调整止损或平仓结算">
                <Field label={`调整 ${editingEntry.symbol} 止损价`}>
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="number"
                      step="0.01"
                      min="0.01"
                      className="rwb-cockpit-input"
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
                      className="rwb-cockpit-input"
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
                      className="rwb-cockpit-input"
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
                      className="rwb-cockpit-input"
                      value={editLesson}
                      onChange={(e) => setEditLesson(e.target.value)}
                    />
                  )}
                </Field>
                <Button size="sm" variant="primary" disabled={busy} onClick={() => { void handleSaveEdit(false); }}>
                  保存止损
                </Button>
                <Button size="sm" variant="secondary" disabled={busy} onClick={() => { void handleSaveEdit(true); }}>
                  平仓结算
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setEditingEntry(null)}>
                  取消
                </Button>
              </div>
            ) : null}

            <DataTable
              ariaLabel="个人持仓与盘中止损账本列表"
              columns={journalCols}
              rows={journalRows}
              dense
              emptyTitle="账本尚无交易记录"
              emptyText="通过上方表单记录建仓/观望决策，或等待 CLI TradeDecisionJournal 写入记录。"
            />
          </GlassCard>
        </>
      )}
    </div>
  );
}
