import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { ShellIcon } from '../icons';
import '../styles/vibe-agent-hud.css';

export const AGENT_HUD_API_BASE = '/api/research/agent-hud';
export const AGENT_HUD_USER_ACTION_HEADER = 'X-Research-User-Action';
export const AGENT_HUD_WAR_ROOM_HASH = '#/institute';

export type HudDivisionId = 'ic' | 'total' | 'industry' | 'quant' | 'redteam';
export type HudDivisionState = 'idle' | 'running' | 'waiting_approval';
export type HudTone = 'neutral' | 'success' | 'warning' | 'danger';

export interface HudKillSwitch {
  active: boolean;
  reason: string | null;
  updated_at: string | null;
}

export interface HudBudget {
  limit_cny: number;
  spent_cny: number;
  pct: number;
}

export interface HudSummary {
  total_runs: number;
  promoted: number;
  observe: number;
  rejected: number;
  active_specialists: number;
}

export interface HudSpecialist {
  id: string;
  name: string;
  group: string;
  state: string;
  stance: string;
  confidence: number | null;
  latest_pit_note: string;
}

export interface HudDivision {
  id: HudDivisionId;
  label: string;
  subtitle: string;
  state: HudDivisionState;
  progress_pct: number;
  active_count: number;
  latest_note: string;
  specialists: HudSpecialist[];
}

export interface HudActiveSquad {
  squad_id: string;
  title: string;
  members: string[];
  status: string;
  created_at: string;
  summary: string;
}

export interface HudHandoff {
  id: string;
  from_division: string;
  to_division: string;
  artifact_type: string;
  summary: string;
  ts: string;
}

export interface HudGateItem {
  hyp_id: string;
  title: string;
  pilot_id: string | null;
  pit_gate: string;
  oos_gate: string;
  redteam_gate: string;
  oos_sharpe: number | null;
  verdict: string;
  updated_at: string;
}

export interface HudBotLog {
  ts: string;
  division: string;
  level: string;
  message: string;
}

export interface AgentHudSnapshot {
  ok: boolean;
  updated_at: string;
  kill_switch: HudKillSwitch;
  live_execution_enabled: number;
  budget: HudBudget;
  summary: HudSummary;
  divisions: HudDivision[];
  active_squads: HudActiveSquad[];
  handoffs: HudHandoff[];
  gate_conveyor: HudGateItem[];
  bot_logs: HudBotLog[];
}

export interface HudDivisionMeta {
  id: HudDivisionId;
  label: string;
  shortLabel: string;
  subtitle: string;
  icon: string;
}

export const HUD_DIVISIONS: readonly HudDivisionMeta[] = [
  { id: 'ic', label: '投委会', shortLabel: '投委', subtitle: 'IC 决策与预算审批', icon: 'briefcase' },
  { id: 'total', label: '总量研究', shortLabel: '总量', subtitle: '宏观 · 策略 · 固收 · 金融工程 · 流动性', icon: 'globe' },
  { id: 'industry', label: '六大产业', shortLabel: '产业', subtitle: '科技 · 消费 · 医药 · 周期 · 制造 · 金融地产', icon: 'industry' },
  { id: 'quant', label: '金工量化', shortLabel: '金工', subtitle: 'Polars 因子 · PIT 回测 · 择时模型', icon: 'flask' },
  { id: 'redteam', label: '独立红队', shortLabel: '红队', subtitle: '反证证伪 · 过拟合审计 · 尾部风险', icon: 'shield' },
] as const;

export const HUD_DIVISION_INDEX: Record<HudDivisionId, number> = {
  ic: 0,
  total: 1,
  industry: 2,
  quant: 3,
  redteam: 4,
};

export interface ProgressRingGeometry {
  size: number;
  center: number;
  radius: number;
  circumference: number;
  dashOffset: number;
  pct: number;
}

export interface HandoffArcGeometry {
  id: string;
  fromIndex: number;
  toIndex: number;
  fromDivision: HudDivisionId;
  toDivision: HudDivisionId;
  path: string;
  startY: number;
  endY: number;
  label: string;
}

export function isHudDivisionId(value: unknown): value is HudDivisionId {
  return (
    value === 'ic' ||
    value === 'total' ||
    value === 'industry' ||
    value === 'quant' ||
    value === 'redteam'
  );
}

export function clampPct(value: unknown): number {
  const num = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(num)) return 0;
  return Math.max(0, Math.min(100, num));
}

export function toFiniteNumber(value: unknown, fallback = 0): number {
  const num = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(num) ? num : fallback;
}

export function normalizeDivisionState(value: unknown): HudDivisionState {
  const raw = String(value || '').trim().toLowerCase();
  if (raw === 'running' || raw === 'active') return 'running';
  if (raw === 'waiting_approval' || raw === 'waiting' || raw === 'pending') return 'waiting_approval';
  return 'idle';
}

export function divisionStateDisplay(state: HudDivisionState | string): { label: string; tone: HudTone } {
  const norm = normalizeDivisionState(state);
  if (norm === 'running') return { label: '运行中', tone: 'success' };
  if (norm === 'waiting_approval') return { label: '待审批', tone: 'warning' };
  return { label: '静默待命', tone: 'neutral' };
}

export function divisionMetaFor(id: string): HudDivisionMeta {
  const found = HUD_DIVISIONS.find((d) => d.id === id);
  return found ?? HUD_DIVISIONS[0];
}

export function formatConfidencePct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value <= 1 && value >= 0 ? value * 100 : value;
  return `${Math.round(Math.max(0, Math.min(100, pct)))}%`;
}

export function formatBudgetLine(budget: HudBudget | null | undefined): string {
  if (!budget) return '--';
  const spent = toFiniteNumber(budget.spent_cny, 0);
  const limit = toFiniteNumber(budget.limit_cny, 0);
  const pct = clampPct(budget.pct);
  if (limit <= 0) return `¥${spent.toFixed(2)} / --`;
  return `¥${spent.toFixed(2)} / ¥${limit.toFixed(0)} (${pct.toFixed(0)}%)`;
}

export function formatShortTime(ts?: string | null): string {
  const raw = String(ts || '').trim();
  if (!raw) return '--';
  const timeMatch = raw.match(/(\d{2}:\d{2}:\d{2})/);
  if (timeMatch) return timeMatch[1];
  return raw.slice(0, 16);
}

export function buildProgressRingGeometry(progressPct: number, size = 34, radius = 14.5): ProgressRingGeometry {
  const pct = clampPct(progressPct);
  const center = size / 2;
  const circumference = Number((2 * Math.PI * radius).toFixed(2));
  const dashOffset = Number((circumference * (1 - pct / 100)).toFixed(2));
  return { size, center, radius, circumference, dashOffset, pct };
}

export function buildHandoffArcGeometry(
  handoffs: readonly HudHandoff[] | null | undefined,
  slotHeight = 44,
  topOffset = 22,
  svgWidth = 14,
): HandoffArcGeometry[] {
  if (!Array.isArray(handoffs) || handoffs.length === 0) return [];
  const arcs: HandoffArcGeometry[] = [];
  const seenPairs = new Set<string>();
  for (const item of handoffs) {
    if (!item) continue;
    const fromDivision = item.from_division;
    const toDivision = item.to_division;
    if (!isHudDivisionId(fromDivision) || !isHudDivisionId(toDivision)) continue;
    if (fromDivision === toDivision) continue;
    const pairKey = `${fromDivision}->${toDivision}`;
    if (seenPairs.has(pairKey)) continue;
    seenPairs.add(pairKey);

    const fromIndex = HUD_DIVISION_INDEX[fromDivision];
    const toIndex = HUD_DIVISION_INDEX[toDivision];
    const startY = Number((topOffset + fromIndex * slotHeight).toFixed(1));
    const endY = Number((topOffset + toIndex * slotHeight).toFixed(1));
    const span = Math.abs(toIndex - fromIndex);
    const controlX = Math.max(2, Number((svgWidth - 4 - Math.min(span * 2.2, 8)).toFixed(1)));
    const midY = Number(((startY + endY) / 2).toFixed(1));
    const anchorX = svgWidth - 1;
    const path = `M ${anchorX} ${startY} Q ${controlX} ${midY} ${anchorX} ${endY}`;
    const fromLabel = divisionMetaFor(fromDivision).shortLabel;
    const toLabel = divisionMetaFor(toDivision).shortLabel;
    arcs.push({
      id: item.id || pairKey,
      fromIndex,
      toIndex,
      fromDivision,
      toDivision,
      path,
      startY,
      endY,
      label: `${fromLabel} -> ${toLabel}`,
    });
    if (arcs.length >= 3) break;
  }
  return arcs;
}

export function normalizeHudSnapshot(raw: unknown): AgentHudSnapshot {
  const unwrapped =
    raw && typeof raw === 'object' && 'snapshot' in raw && (raw as Record<string, unknown>).snapshot
      ? (raw as Record<string, unknown>).snapshot
      : raw;
  const obj = (unwrapped && typeof unwrapped === 'object' ? unwrapped : {}) as Record<string, unknown>;

  const rawKill = (obj.kill_switch && typeof obj.kill_switch === 'object'
    ? obj.kill_switch
    : {}) as Record<string, unknown>;
  const kill_switch: HudKillSwitch = {
    active: Boolean(rawKill.active),
    reason: typeof rawKill.reason === 'string' && rawKill.reason.trim() ? rawKill.reason.trim() : null,
    updated_at: typeof rawKill.updated_at === 'string' ? rawKill.updated_at : null,
  };

  const rawBudget = (obj.budget && typeof obj.budget === 'object'
    ? obj.budget
    : {}) as Record<string, unknown>;
  const limitCny = toFiniteNumber(rawBudget.limit_cny, 0);
  const spentCny = toFiniteNumber(rawBudget.spent_cny, 0);
  const computedPct = limitCny > 0 ? (spentCny / limitCny) * 100 : 0;
  const budget: HudBudget = {
    limit_cny: limitCny,
    spent_cny: spentCny,
    pct: clampPct(rawBudget.pct !== undefined ? rawBudget.pct : computedPct),
  };

  const rawDivisions = Array.isArray(obj.divisions) ? obj.divisions : [];
  const divMap = new Map<HudDivisionId, Record<string, unknown>>();
  for (const item of rawDivisions) {
    if (item && typeof item === 'object' && isHudDivisionId((item as Record<string, unknown>).id)) {
      divMap.set((item as Record<string, unknown>).id as HudDivisionId, item as Record<string, unknown>);
    }
  }

  const divisions: HudDivision[] = HUD_DIVISIONS.map((meta) => {
    const src = divMap.get(meta.id);
    const rawSpecs = src && Array.isArray(src.specialists) ? src.specialists : [];
    const specialists: HudSpecialist[] = rawSpecs
      .filter((sp): sp is Record<string, unknown> => Boolean(sp && typeof sp === 'object'))
      .map((sp, idx) => ({
        id: String(sp.id || `${meta.id}-sp-${idx}`),
        name: String(sp.name || `专员 ${idx + 1}`),
        group: String(sp.group || meta.label),
        state: String(sp.state || 'idle'),
        stance: String(sp.stance || '中性'),
        confidence:
          typeof sp.confidence === 'number' && Number.isFinite(sp.confidence)
            ? sp.confidence
            : null,
        latest_pit_note: String(sp.latest_pit_note || ''),
      }));
    const activeCount =
      src && src.active_count !== undefined
        ? Math.max(0, Math.round(toFiniteNumber(src.active_count, 0)))
        : specialists.filter((s) => s.state === 'running' || s.state === 'active').length;
    return {
      id: meta.id,
      label: typeof src?.label === 'string' && src.label.trim() ? src.label.trim() : meta.label,
      subtitle: typeof src?.subtitle === 'string' && src.subtitle.trim() ? src.subtitle.trim() : meta.subtitle,
      state: normalizeDivisionState(src?.state),
      progress_pct: clampPct(src?.progress_pct),
      active_count: activeCount,
      latest_note: typeof src?.latest_note === 'string' ? src.latest_note.trim() : '',
      specialists,
    };
  });

  const rawSummary = (obj.summary && typeof obj.summary === 'object'
    ? obj.summary
    : {}) as Record<string, unknown>;
  const activeFromDivs = divisions.reduce((acc, d) => acc + d.active_count, 0);
  const summary: HudSummary = {
    total_runs: Math.max(0, Math.round(toFiniteNumber(rawSummary.total_runs, 0))),
    promoted: Math.max(0, Math.round(toFiniteNumber(rawSummary.promoted, 0))),
    observe: Math.max(0, Math.round(toFiniteNumber(rawSummary.observe, 0))),
    rejected: Math.max(0, Math.round(toFiniteNumber(rawSummary.rejected, 0))),
    active_specialists: Math.max(
      0,
      Math.round(toFiniteNumber(rawSummary.active_specialists, activeFromDivs)),
    ),
  };

  const active_squads: HudActiveSquad[] = Array.isArray(obj.active_squads)
    ? obj.active_squads
        .filter((sq): sq is Record<string, unknown> => Boolean(sq && typeof sq === 'object'))
        .map((sq, idx) => ({
          squad_id: String(sq.squad_id || `squad-${idx}`),
          title: String(sq.title || '联合专班'),
          members: Array.isArray(sq.members) ? sq.members.map((m) => String(m)) : [],
          status: String(sq.status || 'active'),
          created_at: String(sq.created_at || ''),
          summary: String(sq.summary || ''),
        }))
    : [];

  const handoffs: HudHandoff[] = Array.isArray(obj.handoffs)
    ? obj.handoffs
        .filter((h): h is Record<string, unknown> => Boolean(h && typeof h === 'object'))
        .map((h, idx) => ({
          id: String(h.id || `handoff-${idx}`),
          from_division: String(h.from_division || ''),
          to_division: String(h.to_division || ''),
          artifact_type: String(h.artifact_type || ''),
          summary: String(h.summary || ''),
          ts: String(h.ts || ''),
        }))
    : [];

  const gate_conveyor: HudGateItem[] = Array.isArray(obj.gate_conveyor)
    ? obj.gate_conveyor
        .filter((g): g is Record<string, unknown> => Boolean(g && typeof g === 'object'))
        .map((g, idx) => ({
          hyp_id: String(g.hyp_id || `hyp-${idx}`),
          title: String(g.title || '策略假设'),
          pilot_id: typeof g.pilot_id === 'string' && g.pilot_id.trim() ? g.pilot_id.trim() : null,
          pit_gate: String(g.pit_gate || 'pass'),
          oos_gate: String(g.oos_gate || 'observe'),
          redteam_gate: String(g.redteam_gate || 'pass'),
          oos_sharpe:
            typeof g.oos_sharpe === 'number' && Number.isFinite(g.oos_sharpe)
              ? g.oos_sharpe
              : null,
          verdict: String(g.verdict || 'observe'),
          updated_at: String(g.updated_at || ''),
        }))
    : [];

  const bot_logs: HudBotLog[] = Array.isArray(obj.bot_logs)
    ? obj.bot_logs
        .filter((l): l is Record<string, unknown> => Boolean(l && typeof l === 'object'))
        .map((l) => ({
          ts: String(l.ts || ''),
          division: String(l.division || 'ic'),
          level: String(l.level || 'info'),
          message: String(l.message || ''),
        }))
    : [];

  return {
    ok: obj.ok !== false,
    updated_at: typeof obj.updated_at === 'string' ? obj.updated_at : '',
    kill_switch,
    live_execution_enabled: toFiniteNumber(obj.live_execution_enabled, 0),
    budget,
    summary,
    divisions,
    active_squads,
    handoffs,
    gate_conveyor,
    bot_logs,
  };
}

const SSE_MERGE_KEYS = [
  'ok',
  'updated_at',
  'kill_switch',
  'live_execution_enabled',
  'budget',
  'summary',
  'divisions',
  'active_squads',
  'handoffs',
  'gate_conveyor',
  'bot_logs',
] as const;

export function mergeHudSseEvent(prev: AgentHudSnapshot, rawEvent: unknown): AgentHudSnapshot {
  if (!rawEvent || typeof rawEvent !== 'object') return prev;
  const unwrapped =
    'snapshot' in rawEvent && (rawEvent as Record<string, unknown>).snapshot
      ? (rawEvent as Record<string, unknown>).snapshot
      : rawEvent;
  if (!unwrapped || typeof unwrapped !== 'object') return prev;
  const payload = unwrapped as Record<string, unknown>;
  const merged: Record<string, unknown> = { ...prev };
  let touched = false;
  for (const key of SSE_MERGE_KEYS) {
    if (payload[key] !== undefined) {
      merged[key] = payload[key];
      touched = true;
    }
  }
  return touched ? normalizeHudSnapshot(merged) : prev;
}

export async function defaultHudFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const method = String(init?.method || 'GET').toUpperCase();
  const headers = new Headers(init?.headers || {});
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (method !== 'GET' && method !== 'HEAD') {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (!headers.has(AGENT_HUD_USER_ACTION_HEADER)) {
      headers.set(AGENT_HUD_USER_ACTION_HEADER, '?1');
    }
  }
  const resp = await fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const payload = (await resp.json()) as Record<string, unknown>;
      const msg = payload?.detail ?? payload?.error ?? payload?.message;
      if (typeof msg === 'string' && msg.trim()) detail = msg.trim();
    } catch {
      // Ignore non-JSON error body
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export interface AgentHudRailProps {
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
  onOpenWarRoom?: () => void;
  onNavigate?: (hash: string) => void;
}

export function AgentHudRail({ fetchJson, onOpenWarRoom, onNavigate }: AgentHudRailProps) {
  const fetcher = fetchJson ?? defaultHudFetchJson;
  const popoverId = useId();

  const [snapshot, setSnapshot] = useState<AgentHudSnapshot>(() => normalizeHudSnapshot(null));
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<boolean>(false);
  const [selectedDivId, setSelectedDivId] = useState<HudDivisionId | null>(null);
  const [stopping, setStopping] = useState<boolean>(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const railRef = useRef<HTMLElement | null>(null);
  const activeAbortRef = useRef<AbortController | null>(null);

  const loadSnapshot = useCallback(
    async (silent = false) => {
      activeAbortRef.current?.abort();
      const ctrl = new AbortController();
      activeAbortRef.current = ctrl;
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setErrorMsg(null);
      try {
        const data = await fetcher<unknown>(`${AGENT_HUD_API_BASE}/snapshot`, {
          method: 'GET',
          signal: ctrl.signal,
        });
        if (ctrl.signal.aborted || typeof window === 'undefined') return;
        setSnapshot(normalizeHudSnapshot(data));
      } catch (err) {
        if (ctrl.signal.aborted || typeof window === 'undefined') return;
        setErrorMsg(err instanceof Error ? err.message : '无法加载投研 HUD 状态');
      } finally {
        if (!ctrl.signal.aborted && typeof window !== 'undefined') {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [fetcher],
  );

  useEffect(() => {
    void loadSnapshot(false);
    return () => {
      activeAbortRef.current?.abort();
    };
  }, [loadSnapshot]);

  // Lightweight SSE live updates when EventSource is available in browser runtime
  useEffect(() => {
    if (fetchJson || typeof EventSource === 'undefined') return undefined;
    let closed = false;
    let source: EventSource | null = null;
    try {
      source = new EventSource(`${AGENT_HUD_API_BASE}/stream`, { withCredentials: true });
      const handleEvent = (ev: MessageEvent) => {
        if (closed || !ev.data) return;
        try {
          const parsed = JSON.parse(String(ev.data)) as Record<string, unknown>;
          if (parsed && typeof parsed === 'object') {
            if (parsed.handoff && typeof parsed.handoff === 'object' && !Array.isArray(parsed.handoffs)) {
              void loadSnapshot(true);
            } else {
              setSnapshot((prev) => mergeHudSseEvent(prev, parsed));
            }
          }
        } catch {
          // Ignore malformed keepalive frames
        }
      };
      source.addEventListener('agent.state', handleEvent as EventListener);
      source.addEventListener('agent.handoff', handleEvent as EventListener);
      source.addEventListener('pipeline.gate', handleEvent as EventListener);
      source.onerror = () => {
        source?.close();
      };
    } catch {
      source?.close();
    }
    return () => {
      closed = true;
      source?.close();
    };
  }, [fetchJson, loadSnapshot]);

  // Escape & outside-click closes the adjacent division popover cleanly
  useEffect(() => {
    if (!selectedDivId) return undefined;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setSelectedDivId(null);
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      const root = railRef.current;
      if (root && e.target instanceof Node && !root.contains(e.target)) {
        setSelectedDivId(null);
      }
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('pointerdown', onPointerDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('pointerdown', onPointerDown);
    };
  }, [selectedDivId]);

  const handoffArcs = useMemo(
    () => buildHandoffArcGeometry(snapshot.handoffs),
    [snapshot.handoffs],
  );

  const selectedDivision = useMemo(
    () => (selectedDivId ? snapshot.divisions.find((d) => d.id === selectedDivId) ?? null : null),
    [selectedDivId, snapshot.divisions],
  );

  const relatedHandoffs = useMemo(() => {
    if (!selectedDivId) return [];
    return snapshot.handoffs
      .filter((h) => h.from_division === selectedDivId || h.to_division === selectedDivId)
      .slice(0, 3);
  }, [selectedDivId, snapshot.handoffs]);

  const runningCount = useMemo(
    () => snapshot.divisions.filter((d) => d.state === 'running').length,
    [snapshot.divisions],
  );

  const handleOpenWarRoom = useCallback(() => {
    setSelectedDivId(null);
    if (onOpenWarRoom) {
      onOpenWarRoom();
      return;
    }
    if (onNavigate) {
      onNavigate(AGENT_HUD_WAR_ROOM_HASH);
      return;
    }
    if (typeof window !== 'undefined') {
      window.location.hash = AGENT_HUD_WAR_ROOM_HASH;
    }
  }, [onNavigate, onOpenWarRoom]);

  const handleToggleEmergencyStop = useCallback(async () => {
    if (stopping) return;
    setStopping(true);
    setActionError(null);
    const nextActive = !snapshot.kill_switch.active;
    try {
      const resp = await fetcher<unknown>(`${AGENT_HUD_API_BASE}/emergency-stop`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          [AGENT_HUD_USER_ACTION_HEADER]: '?1',
        },
        body: JSON.stringify({
          active: nextActive,
          reason: nextActive ? 'HUD 右缘一键全局急停' : 'HUD 手动恢复运行',
        }),
      });
      if (resp && typeof resp === 'object') {
        const record = resp as Record<string, unknown>;
        if ('divisions' in record || 'snapshot' in record) {
          setSnapshot(normalizeHudSnapshot(record));
        } else if (record.kill_switch && typeof record.kill_switch === 'object') {
          const ks = record.kill_switch as Record<string, unknown>;
          setSnapshot((prev) => ({
            ...prev,
            kill_switch: {
              active: Boolean(ks.active),
              reason: typeof ks.reason === 'string' ? ks.reason : prev.kill_switch.reason,
              updated_at: typeof ks.updated_at === 'string' ? ks.updated_at : prev.kill_switch.updated_at,
            },
          }));
          void loadSnapshot(true);
        } else {
          void loadSnapshot(true);
        }
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '急停操作失败');
    } finally {
      setStopping(false);
    }
  }, [fetcher, loadSnapshot, snapshot.kill_switch.active, stopping]);

  const handleToggleCollapse = useCallback(() => {
    setCollapsed((prev) => {
      const next = !prev;
      if (next) setSelectedDivId(null);
      return next;
    });
  }, []);

  const handleSelectDivision = useCallback((id: HudDivisionId) => {
    setActionError(null);
    setSelectedDivId((prev) => (prev === id ? null : id));
  }, []);

  const arcSvgHeight = HUD_DIVISIONS.length * 44;

  return (
    <aside
      ref={railRef}
      className={`vibe-hud-rail${collapsed ? ' is-collapsed' : ''}${snapshot.kill_switch.active ? ' is-halted' : ''}`}
      aria-label="虚拟研究院边缘控制栏"
      data-agent-hud-rail=""
      data-collapsed={collapsed ? 'true' : 'false'}
      data-kill-switch={snapshot.kill_switch.active ? 'active' : 'off'}
    >
      {collapsed ? (
        <button
          type="button"
          className="vibe-hud-tab-toggle"
          onClick={handleToggleCollapse}
          aria-expanded="false"
          aria-label="展开研究院边缘 HUD"
          data-tooltip="展开研究院 HUD"
          data-hud-collapse-toggle=""
        >
          <ShellIcon name="chevronLeft" className="vibe-hud-tab-icon" />
          <span className="vibe-hud-tab-label">HUD</span>
          {runningCount > 0 ? (
            <span className="vibe-hud-tab-count is-num">{runningCount}</span>
          ) : null}
        </button>
      ) : (
        <div className="vibe-hud-dock">
          {/* Top collapse toggle */}
          <button
            type="button"
            className="vibe-hud-edge-btn"
            onClick={handleToggleCollapse}
            aria-expanded="true"
            aria-label="收起研究院边缘 HUD"
            data-tooltip="收起边缘 HUD"
            data-hud-collapse-toggle=""
          >
            <ShellIcon name="chevronRight" className="vibe-hud-mini-icon" />
          </button>

          {/* 5 Division Hubs + Left-edge curved handoff arc pulse */}
          <div className="vibe-hud-hubs-wrap">
            {handoffArcs.length > 0 && !snapshot.kill_switch.active ? (
              <svg
                className="vibe-hud-handoff-svg"
                viewBox={`0 0 14 ${arcSvgHeight}`}
                aria-hidden="true"
                data-hud-handoff-svg=""
              >
                {handoffArcs.map((arc) => (
                  <g key={arc.id} className="vibe-hud-handoff-group">
                    <path d={arc.path} className="vibe-hud-handoff-track" />
                    <path d={arc.path} className="vibe-hud-handoff-pulse" />
                  </g>
                ))}
              </svg>
            ) : null}

            <div className="vibe-hud-hubs" role="toolbar" aria-orientation="vertical" aria-label="五大研究大组">
              {snapshot.divisions.map((div) => {
                const meta = divisionMetaFor(div.id);
                const isSelected = selectedDivId === div.id;
                const isRunning = div.state === 'running' && !snapshot.kill_switch.active;
                const isWaiting = div.state === 'waiting_approval' && !snapshot.kill_switch.active;
                const ring = buildProgressRingGeometry(
                  isRunning ? Math.max(div.progress_pct, 18) : isWaiting ? 100 : 0,
                );
                const stateInfo = divisionStateDisplay(div.state);
                const tipText = `${div.label} · ${stateInfo.label}${div.active_count > 0 ? ` · ${div.active_count} 位专员` : ''}`;

                return (
                  <button
                    key={div.id}
                    type="button"
                    className={`vibe-hud-hub${isSelected ? ' is-selected' : ''}${isRunning ? ' is-running' : ''}${isWaiting ? ' is-waiting' : ''}`}
                    onClick={() => handleSelectDivision(div.id)}
                    aria-expanded={isSelected}
                    aria-controls={isSelected ? popoverId : undefined}
                    aria-label={tipText}
                    data-tooltip={tipText}
                    data-hud-division={div.id}
                    data-hud-state={div.state}
                  >
                    <span className="vibe-hud-hub-visual">
                      {isRunning || isWaiting ? (
                        <svg
                          className="vibe-hud-ring-svg"
                          viewBox={`0 0 ${ring.size} ${ring.size}`}
                          aria-hidden="true"
                          data-hud-ring={div.id}
                        >
                          <circle
                            cx={ring.center}
                            cy={ring.center}
                            r={ring.radius}
                            className="vibe-hud-ring-track"
                          />
                          <circle
                            cx={ring.center}
                            cy={ring.center}
                            r={ring.radius}
                            className={`vibe-hud-ring-arc${isWaiting ? ' is-waiting' : ''}`}
                            strokeDasharray={ring.circumference}
                            strokeDashoffset={ring.dashOffset}
                            transform={`rotate(-90 ${ring.center} ${ring.center})`}
                          />
                        </svg>
                      ) : null}
                      <ShellIcon name={meta.icon} className="vibe-hud-hub-icon" />
                    </span>
                    <span className="vibe-hud-hub-meta">
                      <span className="vibe-hud-hub-short">{meta.shortLabel}</span>
                      {div.active_count > 0 ? (
                        <span className="vibe-hud-hub-count is-num">{div.active_count}</span>
                      ) : null}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Rail footer: War Room shortcut & Kill-Switch status */}
          <div className="vibe-hud-dock-foot">
            <button
              type="button"
              className="vibe-hud-edge-btn"
              onClick={handleOpenWarRoom}
              aria-label="进入作战台"
              data-tooltip="进入投研研究所"
              data-hud-open-warroom=""
            >
              <ShellIcon name="terminal" className="vibe-hud-mini-icon" />
            </button>
            <button
              type="button"
              className={`vibe-hud-edge-btn${snapshot.kill_switch.active ? ' is-danger' : ''}`}
              onClick={handleToggleEmergencyStop}
              disabled={stopping}
              aria-label={snapshot.kill_switch.active ? '恢复研究院运行' : '全局急停'}
              data-tooltip={snapshot.kill_switch.active ? '已急停 · 点击恢复' : '全局急停'}
              data-hud-kill-btn=""
            >
              <ShellIcon
                name={snapshot.kill_switch.active ? 'warning' : 'stopCircle'}
                className="vibe-hud-mini-icon"
              />
            </button>
          </div>
        </div>
      )}

      {/* Adjacent Border-First Division Popover */}
      {!collapsed && selectedDivision ? (
        <section
          id={popoverId}
          className="vibe-hud-popover"
          role="dialog"
          aria-label={`${selectedDivision.label} 详情`}
          data-hud-popover=""
          data-hud-popover-division={selectedDivision.id}
        >
          <header className="vibe-hud-pop-head">
            <div className="vibe-hud-pop-title-group">
              <div className="vibe-hud-pop-title-row">
                <ShellIcon name={divisionMetaFor(selectedDivision.id).icon} className="vibe-hud-pop-icon" />
                <h3 className="vibe-hud-pop-title">{selectedDivision.label}</h3>
                <span className={`vibe-hud-status-text is-${divisionStateDisplay(selectedDivision.state).tone}`}>
                  {divisionStateDisplay(selectedDivision.state).label}
                </span>
                {selectedDivision.state === 'running' ? (
                  <span className="vibe-hud-pop-pct is-num">{Math.round(selectedDivision.progress_pct)}%</span>
                ) : null}
              </div>
              <p className="vibe-hud-pop-sub" data-tooltip={selectedDivision.subtitle}>
                {selectedDivision.subtitle}
              </p>
            </div>
            <div className="vibe-hud-pop-head-actions">
              <button
                type="button"
                className="vibe-hud-icon-btn"
                onClick={() => void loadSnapshot(true)}
                disabled={refreshing}
                aria-label="刷新 HUD 状态"
                data-tooltip="刷新"
              >
                <ShellIcon
                  name="refresh"
                  className={`vibe-hud-mini-icon${refreshing ? ' is-spinning' : ''}`}
                />
              </button>
              <button
                type="button"
                className="vibe-hud-icon-btn"
                onClick={() => setSelectedDivId(null)}
                aria-label="关闭面板"
                data-tooltip="关闭"
              >
                <ShellIcon name="close" className="vibe-hud-mini-icon" />
              </button>
            </div>
          </header>

          {errorMsg || actionError ? (
            <div className="vibe-hud-banner is-danger" role="alert">
              <ShellIcon name="errorCircle" className="vibe-hud-mini-icon" />
              <span>{actionError || errorMsg}</span>
            </div>
          ) : null}

          {snapshot.kill_switch.active ? (
            <div className="vibe-hud-banner is-warning" role="status">
              <ShellIcon name="warning" className="vibe-hud-mini-icon" />
              <span>全局急停已开启{snapshot.kill_switch.reason ? `：${snapshot.kill_switch.reason}` : ''}</span>
            </div>
          ) : null}

          {selectedDivision.latest_note ? (
            <p className="vibe-hud-pop-note" data-tooltip={selectedDivision.latest_note}>
              {selectedDivision.latest_note}
            </p>
          ) : null}

          {/* L3 Specialists */}
          <div className="vibe-hud-pop-section">
            <div className="vibe-hud-pop-sec-head">
              <span className="vibe-hud-pop-sec-title">L3 专员状态</span>
              <span className="vibe-hud-pop-sec-meta is-num">
                活跃 {selectedDivision.active_count} / {selectedDivision.specialists.length}
              </span>
            </div>
            {loading && selectedDivision.specialists.length === 0 ? (
              <div className="vibe-hud-empty">正在读取 L3 专员实时快照…</div>
            ) : selectedDivision.specialists.length === 0 ? (
              <div className="vibe-hud-empty">当前大组暂无登记专员</div>
            ) : (
              <ul className="vibe-hud-spec-list">
                {selectedDivision.specialists.map((sp) => (
                  <li key={sp.id} className="vibe-hud-spec-row">
                    <div className="vibe-hud-spec-top">
                      <span className="vibe-hud-spec-name" data-tooltip={`${sp.name} · ${sp.group}`}>
                        {sp.name}
                      </span>
                      <span className="vibe-hud-spec-stance">{sp.stance || '中性'}</span>
                      <span className="vibe-hud-spec-conf is-num">{formatConfidencePct(sp.confidence)}</span>
                    </div>
                    {sp.latest_pit_note ? (
                      <p className="vibe-hud-spec-note" data-tooltip={sp.latest_pit_note}>
                        {sp.latest_pit_note}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Active Joint Squads */}
          <div className="vibe-hud-pop-section">
            <div className="vibe-hud-pop-sec-head">
              <span className="vibe-hud-pop-sec-title">活跃联合专班</span>
              <span className="vibe-hud-pop-sec-meta is-num">{snapshot.active_squads.length}</span>
            </div>
            {snapshot.active_squads.length === 0 ? (
              <div className="vibe-hud-empty">当前无运行中联合专班，可在作战台一键派遣</div>
            ) : (
              <ul className="vibe-hud-squad-list">
                {snapshot.active_squads.slice(0, 3).map((sq) => (
                  <li key={sq.squad_id} className="vibe-hud-squad-row">
                    <div className="vibe-hud-squad-top">
                      <span className="vibe-hud-squad-title" data-tooltip={sq.title}>
                        {sq.title}
                      </span>
                      <span className="vibe-hud-squad-status">{sq.status}</span>
                    </div>
                    {sq.summary ? (
                      <p className="vibe-hud-squad-summary" data-tooltip={sq.summary}>
                        {sq.summary}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Related Handoffs */}
          {relatedHandoffs.length > 0 ? (
            <div className="vibe-hud-pop-section">
              <div className="vibe-hud-pop-sec-head">
                <span className="vibe-hud-pop-sec-title">最近跨组交接</span>
              </div>
              <ul className="vibe-hud-handoff-list">
                {relatedHandoffs.map((hf) => (
                  <li key={hf.id} className="vibe-hud-handoff-row">
                    <span className="vibe-hud-handoff-route">
                      {divisionMetaFor(hf.from_division).shortLabel}
                      <ShellIcon name="arrowRight" className="vibe-hud-arrow-icon" />
                      {divisionMetaFor(hf.to_division).shortLabel}
                    </span>
                    <span className="vibe-hud-handoff-text" data-tooltip={hf.summary || hf.artifact_type}>
                      {hf.summary || hf.artifact_type || '产物移交'}
                    </span>
                    <span className="vibe-hud-handoff-ts is-num">{formatShortTime(hf.ts)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {/* Live Budget Meter */}
          <div className="vibe-hud-pop-section">
            <div className="vibe-hud-pop-sec-head">
              <span className="vibe-hud-pop-sec-title">实时算力预算</span>
              <span className="vibe-hud-pop-sec-meta is-num">{formatBudgetLine(snapshot.budget)}</span>
            </div>
            <div
              className="vibe-hud-budget-track"
              role="progressbar"
              aria-valuenow={Math.round(snapshot.budget.pct)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="算力预算消耗比例"
            >
              <div
                className={`vibe-hud-budget-fill${snapshot.budget.pct >= 85 ? ' is-warn' : ''}`}
                style={{ width: `${clampPct(snapshot.budget.pct)}%` }}
              />
            </div>
            <div className="vibe-hud-pop-guard-line">
              <span>仅研究编排 · 零实盘执行 (live={snapshot.live_execution_enabled})</span>
              <span className="is-num">{formatShortTime(snapshot.updated_at)}</span>
            </div>
          </div>

          {/* Popover Footer Actions */}
          <footer className="vibe-hud-pop-foot">
            <button
              type="button"
              className="vibe-hud-btn vibe-hud-btn-primary"
              onClick={handleOpenWarRoom}
              data-hud-enter-warroom=""
            >
              <ShellIcon name="terminal" className="vibe-hud-mini-icon" />
              <span>进入作战台</span>
            </button>
            <button
              type="button"
              className={`vibe-hud-btn ${snapshot.kill_switch.active ? 'vibe-hud-btn-secondary' : 'vibe-hud-btn-danger'}`}
              onClick={handleToggleEmergencyStop}
              disabled={stopping}
              aria-busy={stopping || undefined}
              data-hud-popover-kill=""
            >
              <ShellIcon
                name={snapshot.kill_switch.active ? 'play' : 'stopCircle'}
                className="vibe-hud-mini-icon"
              />
              <span>{snapshot.kill_switch.active ? '恢复运行' : '全局急停'}</span>
            </button>
          </footer>
        </section>
      ) : null}
    </aside>
  );
}

export default AgentHudRail;
