import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ShellIcon } from '../icons';
import {
  AGENT_HUD_API_BASE,
  AGENT_HUD_USER_ACTION_HEADER,
  HUD_DIVISIONS,
  clampPct,
  defaultHudFetchJson,
  divisionMetaFor,
  divisionStateDisplay,
  formatBudgetLine,
  formatConfidencePct,
  formatShortTime,
  normalizeHudSnapshot,
  type AgentHudSnapshot,
  type HudBotLog,
  type HudDivision,
  type HudDivisionId,
  type HudGateItem,
  type HudHandoff,
  type HudTone,
} from './AgentHudRail';
import '../styles/vibe-agent-hud.css';

export const SELECT_TO_ASK_EVENT = 'rwb:select-to-ask';

export type DispatchPresetId =
  | 'pilot_a_dividend'
  | 'pilot_b_national_etf'
  | 'squad_gold_fed'
  | 'squad_consume_pharma'
  | 'custom';

export interface DispatchPresetSpec {
  id: Exclude<DispatchPresetId, 'custom'>;
  label: string;
  caption: string;
  icon: string;
}

export const DISPATCH_PRESETS: readonly DispatchPresetSpec[] = [
  { id: 'pilot_a_dividend', label: '中证红利 PIT 复验', caption: 'Pilot A · H00922', icon: 'flask' },
  { id: 'pilot_b_national_etf', label: '国家队 ETF 复验', caption: 'Pilot B · 8 宽基', icon: 'activity' },
  { id: 'squad_gold_fed', label: '黄金×美联储联动', caption: '总量 × 周期专班', icon: 'globe' },
  { id: 'squad_consume_pharma', label: '消费×医药联动', caption: '六大产业联动专班', icon: 'industry' },
] as const;

export interface GateRingGeometry {
  size: number;
  center: number;
  radius: number;
  circumference: number;
  dashOffset: number;
  pct: number;
  tone: HudTone;
  statusLabel: string;
}

export function gateStatusDisplay(
  stage: 'pit' | 'oos' | 'redteam',
  status: string | null | undefined,
): { label: string; tone: HudTone; fillPct: number } {
  const norm = String(status || '').trim().toLowerCase();
  if (stage === 'pit') {
    if (norm === 'pass' || norm === 'ok' || norm === 'clean') {
      return { label: '通过', tone: 'success', fillPct: 100 };
    }
    return { label: '违规拦截', tone: 'danger', fillPct: 100 };
  }
  if (stage === 'oos') {
    if (norm === 'pass' || norm === 'promoted' || norm === 'promoted_candidate') {
      return { label: '通过', tone: 'success', fillPct: 100 };
    }
    if (norm === 'observe' || norm === 'pending') {
      return { label: '待观察', tone: 'warning', fillPct: 60 };
    }
    return { label: '未通过', tone: 'danger', fillPct: 100 };
  }
  if (norm === 'pass' || norm === 'ok' || norm === 'cleared') {
    return { label: '通过', tone: 'success', fillPct: 100 };
  }
  if (norm === 'warn' || norm === 'warning' || norm === 'caution') {
    return { label: '警示', tone: 'warning', fillPct: 66 };
  }
  return { label: '一票否决', tone: 'danger', fillPct: 100 };
}

export function buildGateRingGeometry(
  stage: 'pit' | 'oos' | 'redteam',
  status: string | null | undefined,
  size = 40,
  radius = 16.5,
): GateRingGeometry {
  const info = gateStatusDisplay(stage, status);
  const center = size / 2;
  const circumference = Number((2 * Math.PI * radius).toFixed(2));
  const dashOffset = Number((circumference * (1 - info.fillPct / 100)).toFixed(2));
  return {
    size,
    center,
    radius,
    circumference,
    dashOffset,
    pct: info.fillPct,
    tone: info.tone,
    statusLabel: info.label,
  };
}

export function verdictDisplay(verdict: string | null | undefined): { label: string; tone: HudTone } {
  const norm = String(verdict || '').trim().toLowerCase();
  if (norm === 'promoted_candidate' || norm === 'promoted' || norm === 'pass') {
    return { label: '晋级候选', tone: 'success' };
  }
  if (norm === 'rejected_overfit' || norm === 'rejected' || norm === 'veto' || norm === 'fail') {
    return { label: '过拟合淘汰', tone: 'danger' };
  }
  if (norm === 'observe' || norm === 'warn' || norm === 'pending') {
    return { label: '待观察', tone: 'warning' };
  }
  return { label: norm || '待评估', tone: 'neutral' };
}

export function formatSharpe(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}`;
}

export function filterDivisionsBySelection(
  divisions: readonly HudDivision[],
  selected: 'all' | HudDivisionId,
): HudDivision[] {
  if (selected === 'all') return [...divisions];
  return divisions.filter((d) => d.id === selected);
}

export function collectDivisionHandoffs(
  handoffs: readonly HudHandoff[],
  divisionId: HudDivisionId,
  limit = 2,
): HudHandoff[] {
  return handoffs
    .filter((h) => h.from_division === divisionId || h.to_division === divisionId)
    .slice(0, limit);
}

export function selectLatestBotLog(logs: readonly HudBotLog[] | null | undefined): HudBotLog | null {
  if (!Array.isArray(logs) || logs.length === 0) return null;
  return logs[0] ?? null;
}

export function selectRecentBotLogs(logs: readonly HudBotLog[] | null | undefined, limit = 24): HudBotLog[] {
  if (!Array.isArray(logs) || logs.length === 0) return [];
  return logs.slice(0, Math.max(0, limit));
}

export function formatBotLogLine(entry: HudBotLog | null | undefined): string {
  if (!entry) return '[--:--:--] [ic] 暂无最新调度日志';
  const rawTs = String(entry.ts || '').trim();
  const timeMatch = rawTs.match(/(\d{2}:\d{2}:\d{2})/);
  const ts = timeMatch ? timeMatch[1] : rawTs.slice(0, 16) || '--:--:--';
  const div = String(entry.division || 'ic');
  const lvl = String(entry.level || 'info').toUpperCase();
  return `[${ts}] [${div}/${lvl}] ${entry.message || ''}`.trim();
}

export function buildGateAskPrompt(item: HudGateItem): string {
  const pit = gateStatusDisplay('pit', item.pit_gate).label;
  const oos = gateStatusDisplay('oos', item.oos_gate).label;
  const rt = gateStatusDisplay('redteam', item.redteam_gate).label;
  const verdict = verdictDisplay(item.verdict).label;
  const sharpeText = formatSharpe(item.oos_sharpe);
  const pilotTag = item.pilot_id ? `（${item.pilot_id}）` : '';
  return [
    `请基于严格 PIT 证据复盘策略假设「${item.title}」${pilotTag} [${item.hyp_id}]：`,
    `三环门禁状态：PIT 防前视=${pit}；样本外/金库盲考=${oos}（OOS Sharpe=${sharpeText}）；红队反证=${rt}；当前裁决=${verdict}。`,
    '请拆解主要因子归因、红队核心反证点以及下一步最小化可验证改进假设。',
  ].join('\n');
}

export interface AgentWarRoomPanelProps {
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
  onBackToChat?: () => void;
  onAskFinGPT?: (prompt: string) => void;
}

export function AgentWarRoomPanel({
  fetchJson,
  onBackToChat,
  onAskFinGPT,
}: AgentWarRoomPanelProps) {
  const fetcher = fetchJson ?? defaultHudFetchJson;

  const [snapshot, setSnapshot] = useState<AgentHudSnapshot>(() => normalizeHudSnapshot(null));
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);
  const [selectedDivision, setSelectedDivision] = useState<'all' | HudDivisionId>('all');
  const [dispatchingId, setDispatchingId] = useState<string | null>(null);
  const [stopping, setStopping] = useState<boolean>(false);
  const [customPrompt, setCustomPrompt] = useState<string>('');
  const [logsExpanded, setLogsExpanded] = useState<boolean>(false);

  const abortRef = useRef<AbortController | null>(null);

  const loadSnapshot = useCallback(
    async (silent = false) => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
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
        if (ctrl.signal.aborted) return;
        setSnapshot(normalizeHudSnapshot(data));
      } catch (err) {
        if (ctrl.signal.aborted) return;
        setErrorMsg(err instanceof Error ? err.message : '无法加载作战台实时状态');
      } finally {
        if (!ctrl.signal.aborted) {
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
      abortRef.current?.abort();
    };
  }, [loadSnapshot]);

  const handleDispatch = useCallback(
    async (presetId: DispatchPresetId, promptText?: string) => {
      if (dispatchingId || snapshot.kill_switch.active) return;
      setDispatchingId(presetId);
      setErrorMsg(null);
      setNoticeMsg(null);
      try {
        const payload: Record<string, unknown> = { preset_id: presetId };
        if (promptText && promptText.trim()) {
          payload.prompt = promptText.trim();
        }
        const resp = await fetcher<unknown>(`${AGENT_HUD_API_BASE}/dispatch`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            [AGENT_HUD_USER_ACTION_HEADER]: '?1',
          },
          body: JSON.stringify(payload),
        });
        setSnapshot(normalizeHudSnapshot(resp));
        const dispatchedId =
          resp && typeof resp === 'object' && typeof (resp as Record<string, unknown>).dispatched_id === 'string'
            ? String((resp as Record<string, unknown>).dispatched_id)
            : '';
        setNoticeMsg(
          dispatchedId ? `已派遣研究专班（任务号 ${dispatchedId}）` : '已派遣研究专班并刷新状态',
        );
        if (presetId === 'custom') {
          setCustomPrompt('');
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '专班派遣失败');
      } finally {
        setDispatchingId(null);
      }
    },
    [dispatchingId, fetcher, snapshot.kill_switch.active],
  );

  const handleToggleKillSwitch = useCallback(async () => {
    if (stopping) return;
    setStopping(true);
    setErrorMsg(null);
    setNoticeMsg(null);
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
          reason: nextActive ? '作战台触发全局急停' : '作战台恢复研究调度',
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
      setNoticeMsg(nextActive ? '已触发全局急停，所有专班派遣已暂停' : '已解除全局急停，恢复研究调度');
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '急停切换失败');
    } finally {
      setStopping(false);
    }
  }, [fetcher, loadSnapshot, snapshot.kill_switch.active, stopping]);

  const handleAskGate = useCallback(
    (item: HudGateItem) => {
      const prompt = buildGateAskPrompt(item);
      if (onAskFinGPT) {
        onAskFinGPT(prompt);
        return;
      }
      if (typeof window !== 'undefined' && typeof CustomEvent === 'function') {
        window.dispatchEvent(
          new CustomEvent(SELECT_TO_ASK_EVENT, {
            detail: {
              payload: {
                sourceModule: 'strategy_studio',
                selectionKind: 'table_row',
                label: item.title,
                symbol: item.pilot_id || undefined,
                metrics: {
                  pit_gate: item.pit_gate,
                  oos_gate: item.oos_gate,
                  redteam_gate: item.redteam_gate,
                  oos_sharpe: item.oos_sharpe,
                  verdict: item.verdict,
                },
                presetIntent: 'counter_evidence',
                customQuestion: prompt,
              },
              prompt,
              emittedAt: Date.now(),
            },
          }),
        );
      }
    },
    [onAskFinGPT],
  );

  const visibleDivisions = useMemo(
    () => filterDivisionsBySelection(snapshot.divisions, selectedDivision),
    [selectedDivision, snapshot.divisions],
  );

  const latestLog = selectLatestBotLog(snapshot.bot_logs);
  const recentLogs = useMemo(() => selectRecentBotLogs(snapshot.bot_logs, 24), [snapshot.bot_logs]);

  return (
    <section
      className="vibe-warroom-root"
      aria-label="FinGPT 多智能体投研作战台"
      data-agent-warroom=""
      data-kill-switch={snapshot.kill_switch.active ? 'active' : 'off'}
    >
      {/* ── A. Top Governance Strip ──────────────────────────────────────── */}
      <header className="vibe-warroom-gov" data-warroom-governance="">
        <div className="vibe-warroom-gov-head">
          <div className="vibe-warroom-title-wrap">
            {onBackToChat ? (
              <button
                type="button"
                className="vibe-hud-btn vibe-hud-btn-secondary"
                onClick={onBackToChat}
                data-warroom-back-chat=""
              >
                <ShellIcon name="arrowLeft" className="vibe-hud-mini-icon" />
                <span>返回对话</span>
              </button>
            ) : null}
            <h2 className="vibe-warroom-title">投研作战台</h2>
            <span className="vibe-warroom-subtitle">
              五大组实时编排 · 仅研究推演 (live_execution_enabled={snapshot.live_execution_enabled})
            </span>
          </div>

          <div className="vibe-warroom-gov-actions">
            <span className="vibe-warroom-updated is-num">
              更新 {formatShortTime(snapshot.updated_at)}
            </span>
            <button
              type="button"
              className="vibe-hud-icon-btn"
              onClick={() => void loadSnapshot(true)}
              disabled={refreshing}
              aria-label="刷新作战台"
              data-tooltip="刷新作战台"
            >
              <ShellIcon
                name="refresh"
                className={`vibe-hud-mini-icon${refreshing ? ' is-spinning' : ''}`}
              />
            </button>
            <button
              type="button"
              className={`vibe-hud-btn ${snapshot.kill_switch.active ? 'vibe-hud-btn-primary' : 'vibe-hud-btn-danger'}`}
              onClick={handleToggleKillSwitch}
              disabled={stopping}
              aria-busy={stopping || undefined}
              data-warroom-kill-toggle=""
            >
              <ShellIcon
                name={snapshot.kill_switch.active ? 'play' : 'stopCircle'}
                className="vibe-hud-mini-icon"
              />
              <span>{snapshot.kill_switch.active ? '恢复运行' : '全局急停'}</span>
            </button>
          </div>
        </div>

        {/* Hairline Status Banners */}
        {snapshot.kill_switch.active ? (
          <div className="vibe-hud-banner is-warning" role="status" data-warroom-kill-banner="">
            <ShellIcon name="warning" className="vibe-hud-mini-icon" />
            <span>
              全局急停已激活，新专班派遣与自动流转已冻结
              {snapshot.kill_switch.reason ? `（原因：${snapshot.kill_switch.reason}）` : ''}
            </span>
          </div>
        ) : null}

        {errorMsg ? (
          <div className="vibe-hud-banner is-danger" role="alert">
            <ShellIcon name="errorCircle" className="vibe-hud-mini-icon" />
            <span>{errorMsg}</span>
          </div>
        ) : null}

        {noticeMsg ? (
          <div className="vibe-hud-banner is-info" role="status">
            <ShellIcon name="checkCircle" className="vibe-hud-mini-icon" />
            <span>{noticeMsg}</span>
          </div>
        ) : null}

        {/* Flat KPI Strip + Budget Meter (zero vertical dividers per UI_STANDARDS) */}
        <div className="vibe-warroom-kpis" data-warroom-kpis="">
          <div className="vibe-warroom-kpi">
            <span className="vibe-warroom-kpi-label">累计运行</span>
            <span className="vibe-warroom-kpi-val is-num">{snapshot.summary.total_runs}</span>
          </div>
          <div className="vibe-warroom-kpi">
            <span className="vibe-warroom-kpi-label">晋级候选</span>
            <span className="vibe-warroom-kpi-val is-num is-success">{snapshot.summary.promoted}</span>
          </div>
          <div className="vibe-warroom-kpi">
            <span className="vibe-warroom-kpi-label">待观察</span>
            <span className="vibe-warroom-kpi-val is-num is-warning">{snapshot.summary.observe}</span>
          </div>
          <div className="vibe-warroom-kpi">
            <span className="vibe-warroom-kpi-label">过拟合淘汰</span>
            <span className="vibe-warroom-kpi-val is-num is-danger">{snapshot.summary.rejected}</span>
          </div>
          <div className="vibe-warroom-kpi">
            <span className="vibe-warroom-kpi-label">活跃专员</span>
            <span className="vibe-warroom-kpi-val is-num">{snapshot.summary.active_specialists}</span>
          </div>
          <div className="vibe-warroom-kpi vibe-warroom-kpi-budget">
            <div className="vibe-warroom-budget-head">
              <span className="vibe-warroom-kpi-label">研究预算</span>
              <span className="vibe-warroom-budget-num is-num">{formatBudgetLine(snapshot.budget)}</span>
            </div>
            <div
              className="vibe-hud-budget-track"
              role="progressbar"
              aria-valuenow={Math.round(snapshot.budget.pct)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="作战台研究预算"
            >
              <div
                className={`vibe-hud-budget-fill${snapshot.budget.pct >= 85 ? ' is-warn' : ''}`}
                style={{ width: `${clampPct(snapshot.budget.pct)}%` }}
              />
            </div>
          </div>
        </div>

        {/* Quick Joint Squad Dispatch Bar */}
        <div className="vibe-warroom-dispatch" data-warroom-dispatch="">
          <div className="vibe-warroom-dispatch-presets">
            <span className="vibe-warroom-dispatch-label">
              <ShellIcon name="zap" className="vibe-hud-mini-icon" />
              <span>快速派遣</span>
            </span>
            {DISPATCH_PRESETS.map((preset) => {
              const isBusy = dispatchingId === preset.id;
              return (
                <button
                  key={preset.id}
                  type="button"
                  className="vibe-warroom-preset-btn"
                  disabled={Boolean(dispatchingId) || snapshot.kill_switch.active}
                  aria-busy={isBusy || undefined}
                  onClick={() => void handleDispatch(preset.id)}
                  data-dispatch-preset={preset.id}
                  data-tooltip={preset.caption}
                >
                  <ShellIcon name={preset.icon} className="vibe-hud-mini-icon" />
                  <span>{preset.label}</span>
                </button>
              );
            })}
          </div>

          <form
            className="vibe-warroom-custom-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!customPrompt.trim()) return;
              void handleDispatch('custom', customPrompt);
            }}
          >
            <input
              type="text"
              className="vibe-warroom-custom-input"
              value={customPrompt}
              onChange={(e) => setCustomPrompt(e.target.value)}
              placeholder="自定义联合课题，如：核验高股息与十年期国债利差拥挤度"
              aria-label="自定义联合研究课题"
              disabled={Boolean(dispatchingId) || snapshot.kill_switch.active}
            />
            <button
              type="submit"
              className="vibe-hud-btn vibe-hud-btn-primary"
              disabled={!customPrompt.trim() || Boolean(dispatchingId) || snapshot.kill_switch.active}
            >
              <ShellIcon name="send" className="vibe-hud-mini-icon" />
              <span>派遣</span>
            </button>
          </form>
        </div>
      </header>

      {/* ── B. Middle 5-Division & Active Specialist Grid ────────────────── */}
      <div className="vibe-warroom-section" data-warroom-divisions="">
        <div className="vibe-warroom-sec-bar">
          <h3 className="vibe-warroom-sec-title">五大研究大组与 L3 专员</h3>
          {/* Pure-luminance segmented filter (UI_STANDARDS Module 8: zero border/box on aria-pressed) */}
          <div className="vibe-warroom-seg" role="group" aria-label="按大组筛选">
            <button
              type="button"
              className={`vibe-warroom-seg-btn${selectedDivision === 'all' ? ' is-active' : ''}`}
              aria-pressed={selectedDivision === 'all'}
              onClick={() => setSelectedDivision('all')}
            >
              全部
            </button>
            {HUD_DIVISIONS.map((meta) => (
              <button
                key={meta.id}
                type="button"
                className={`vibe-warroom-seg-btn${selectedDivision === meta.id ? ' is-active' : ''}`}
                aria-pressed={selectedDivision === meta.id}
                onClick={() => setSelectedDivision(meta.id)}
              >
                {meta.shortLabel}
              </button>
            ))}
          </div>
        </div>

        <div className="vibe-warroom-div-grid">
          {visibleDivisions.map((div) => {
            const meta = divisionMetaFor(div.id);
            const stateInfo = divisionStateDisplay(div.state);
            const divHandoffs = collectDivisionHandoffs(snapshot.handoffs, div.id, 2);
            return (
              <article
                key={div.id}
                className={`vibe-warroom-div-card${div.state === 'running' ? ' is-running' : ''}`}
                data-warroom-division={div.id}
              >
                <div className="vibe-warroom-div-head">
                  <div className="vibe-warroom-div-id">
                    <ShellIcon name={meta.icon} className="vibe-hud-pop-icon" />
                    <span className="vibe-warroom-div-name">{div.label}</span>
                  </div>
                  <div className="vibe-warroom-div-status">
                    <span className={`vibe-hud-status-text is-${stateInfo.tone}`}>
                      {stateInfo.label}
                    </span>
                    <span className="vibe-warroom-div-count is-num">
                      {div.active_count}/{div.specialists.length}
                    </span>
                  </div>
                </div>

                {div.latest_note ? (
                  <p className="vibe-warroom-div-note" data-tooltip={div.latest_note}>
                    {div.latest_note}
                  </p>
                ) : (
                  <p className="vibe-warroom-div-note is-muted">{div.subtitle}</p>
                )}

                {div.specialists.length > 0 ? (
                  <ul className="vibe-warroom-spec-list">
                    {div.specialists.slice(0, 4).map((sp) => (
                      <li key={sp.id} className="vibe-warroom-spec-item">
                        <div className="vibe-warroom-spec-line">
                          <span className="vibe-warroom-spec-name" data-tooltip={`${sp.name} · ${sp.group}`}>
                            {sp.name}
                          </span>
                          <span className="vibe-warroom-spec-stance">{sp.stance || '中性'}</span>
                          <span className="vibe-warroom-spec-conf is-num">
                            {formatConfidencePct(sp.confidence)}
                          </span>
                        </div>
                        {sp.latest_pit_note ? (
                          <p className="vibe-warroom-spec-pit" data-tooltip={sp.latest_pit_note}>
                            {sp.latest_pit_note}
                          </p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="vibe-hud-empty">
                    {loading ? '正在同步大组专员…' : '暂无活跃专员记录'}
                  </div>
                )}

                {divHandoffs.length > 0 ? (
                  <div className="vibe-warroom-handoff-tags">
                    {divHandoffs.map((hf) => (
                      <span
                        key={hf.id}
                        className="vibe-warroom-handoff-tag"
                        data-tooltip={hf.summary || hf.artifact_type}
                      >
                        <span>{divisionMetaFor(hf.from_division).shortLabel}</span>
                        <ShellIcon name="arrowRight" className="vibe-hud-arrow-icon" />
                        <span>{divisionMetaFor(hf.to_division).shortLabel}</span>
                        {hf.artifact_type ? (
                          <span className="vibe-warroom-handoff-kind">{hf.artifact_type}</span>
                        ) : null}
                      </span>
                    ))}
                  </div>
                ) : null}
              </article>
            );
          })}
        </div>

        {/* Active Joint Squads Summary Strip */}
        {snapshot.active_squads.length > 0 ? (
          <div className="vibe-warroom-squads-strip" data-warroom-squads="">
            <span className="vibe-warroom-squads-label">活跃专班</span>
            <div className="vibe-warroom-squads-items">
              {snapshot.active_squads.slice(0, 4).map((sq) => (
                <div key={sq.squad_id} className="vibe-warroom-squad-chip">
                  <span className="vibe-warroom-squad-title" data-tooltip={sq.summary || sq.title}>
                    {sq.title}
                  </span>
                  <span className="vibe-warroom-squad-members">
                    {sq.members.join(' · ')}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </div>

      {/* ── C. Bottom 3-Ring Strategy Gate Conveyor + bot.log ────────────── */}
      <div className="vibe-warroom-section" data-warroom-conveyor="">
        <div className="vibe-warroom-sec-bar">
          <h3 className="vibe-warroom-sec-title">
            三环策略门禁流水线 · PIT 防前视 → 样本外/金库盲考 → 红队反证
          </h3>
          <span className="vibe-warroom-sec-count is-num">
            {snapshot.gate_conveyor.length} 项假设
          </span>
        </div>

        {loading && snapshot.gate_conveyor.length === 0 ? (
          <div className="vibe-hud-empty">正在加载真实策略门禁记录…</div>
        ) : snapshot.gate_conveyor.length === 0 ? (
          <div className="vibe-hud-empty">暂无门禁流转记录，点击上方「中证红利 PIT 复验」或「国家队 ETF 复验」触发实证</div>
        ) : (
          <div className="vibe-warroom-gate-list">
            {snapshot.gate_conveyor.map((item) => {
              const pitRing = buildGateRingGeometry('pit', item.pit_gate);
              const oosRing = buildGateRingGeometry('oos', item.oos_gate);
              const rtRing = buildGateRingGeometry('redteam', item.redteam_gate);
              const verdict = verdictDisplay(item.verdict);

              return (
                <article
                  key={item.hyp_id}
                  className="vibe-warroom-gate-row"
                  data-gate-item={item.hyp_id}
                >
                  <div className="vibe-warroom-gate-meta">
                    <div className="vibe-warroom-gate-title-row">
                      <span className="vibe-warroom-gate-title" data-tooltip={item.title}>
                        {item.title}
                      </span>
                      <span className={`vibe-hud-status-text is-${verdict.tone}`}>
                        {verdict.label}
                      </span>
                    </div>
                    <div className="vibe-warroom-gate-sub is-num">
                      <span>{item.hyp_id}</span>
                      <span>OOS Sharpe {formatSharpe(item.oos_sharpe)}</span>
                      <span>{formatShortTime(item.updated_at)}</span>
                    </div>
                  </div>

                  {/* 3 SVG Ring Gauges */}
                  <div className="vibe-warroom-rings" data-gate-rings="">
                    {[
                      { key: 'pit', label: 'PIT 防前视', ring: pitRing },
                      { key: 'oos', label: '样本外/金库', ring: oosRing },
                      { key: 'redteam', label: '红队反证', ring: rtRing },
                    ].map((stage, idx) => (
                      <div key={stage.key} className="vibe-warroom-ring-step">
                        {idx > 0 ? (
                          <ShellIcon name="chevronRight" className="vibe-warroom-ring-arrow" />
                        ) : null}
                        <div className="vibe-warroom-ring-cell">
                          <div className="vibe-warroom-ring-box">
                            <svg
                              className="vibe-warroom-ring-svg"
                              viewBox={`0 0 ${stage.ring.size} ${stage.ring.size}`}
                              aria-hidden="true"
                            >
                              <circle
                                cx={stage.ring.center}
                                cy={stage.ring.center}
                                r={stage.ring.radius}
                                className="vibe-warroom-ring-track"
                              />
                              <circle
                                cx={stage.ring.center}
                                cy={stage.ring.center}
                                r={stage.ring.radius}
                                className={`vibe-warroom-ring-arc is-${stage.ring.tone}`}
                                strokeDasharray={stage.ring.circumference}
                                strokeDashoffset={stage.ring.dashOffset}
                                transform={`rotate(-90 ${stage.ring.center} ${stage.ring.center})`}
                              />
                            </svg>
                            <span className={`vibe-warroom-ring-val is-${stage.ring.tone}`}>
                              {stage.ring.statusLabel}
                            </span>
                          </div>
                          <span className="vibe-warroom-ring-label">{stage.label}</span>
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="vibe-warroom-gate-actions">
                    <button
                      type="button"
                      className="vibe-hud-btn vibe-hud-btn-secondary"
                      onClick={() => handleAskGate(item)}
                      data-gate-ask-btn={item.hyp_id}
                    >
                      <ShellIcon name="chat" className="vibe-hud-mini-icon" />
                      <span>在 FinGPT 追问</span>
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* Collapsible 1-line bot.log stream */}
      <div className="vibe-warroom-botlog" data-warroom-botlog="">
        <button
          type="button"
          className="vibe-warroom-botlog-bar"
          onClick={() => setLogsExpanded((prev) => !prev)}
          aria-expanded={logsExpanded}
          data-warroom-botlog-toggle=""
        >
          <ShellIcon name="terminal" className="vibe-hud-mini-icon" />
          <span className="vibe-warroom-botlog-name">bot.log</span>
          <span className="vibe-warroom-botlog-preview" data-tooltip={formatBotLogLine(latestLog)}>
            {formatBotLogLine(latestLog)}
          </span>
          <span className="vibe-warroom-botlog-count is-num">{snapshot.bot_logs.length}</span>
          <ShellIcon
            name={logsExpanded ? 'chevronUp' : 'chevronDown'}
            className="vibe-hud-mini-icon"
          />
        </button>

        {logsExpanded ? (
          <div className="vibe-warroom-botlog-body" role="log" aria-label="调度日志流">
            {snapshot.bot_logs.length === 0 ? (
              <div className="vibe-hud-empty">暂无 bot.log 输出</div>
            ) : (
              <ul className="vibe-warroom-botlog-list">
                {recentLogs.map((entry, idx) => (
                    <li
                      key={`${entry.ts}-${idx}`}
                      className={`vibe-warroom-botlog-line is-${String(entry.level || 'info').toLowerCase()}`}
                    >
                      <span className="vibe-warroom-botlog-ts is-num">{formatShortTime(entry.ts)}</span>
                      <span className="vibe-warroom-botlog-div">{entry.division}</span>
                      <span className="vibe-warroom-botlog-msg">{entry.message}</span>
                    </li>
                  ))}
              </ul>
            )}
          </div>
        ) : null}
      </div>
    </section>
  );
}

export default AgentWarRoomPanel;
