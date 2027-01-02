import React, { useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  StateView,
  StatusBanner,
  Tabs,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import '../styles/vibe-institute-org.css';
import { formatRelativeTime } from './api';
import type {
  CreateCasePayload,
  CreateGoalPayload,
  CreateProjectPayload,
  CreateTaskPayload,
  InstituteAgent,
  InstituteArtifact,
  InstituteAuditLog,
  InstituteCase,
  InstituteConnector,
  InstituteDecision,
  InstituteGoal,
  InstituteProject,
  InstituteRoutine,
  InstituteRun,
  InstituteSkill,
  InstituteSmokeStatus,
  InstituteSystemStatus,
  InstituteTask,
  InstituteWorkspacePayload,
  SaveSkillPayload,
  UpdateGoalPayload,
  UpdateProjectPayload,
  UpdateTaskPayload,
} from './types';

export type InstituteOpsSection =
  | 'status'
  | 'tasks'
  | 'projects'
  | 'routines'
  | 'artifacts'
  | 'cases'
  | 'goals'
  | 'decisions'
  | 'skills'
  | 'connectors'
  | 'audit';

export interface InstituteOpsViewsProps {
  section: InstituteOpsSection;
  data: InstituteWorkspacePayload;
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onCreateTask: (payload: CreateTaskPayload) => Promise<void>;
  onUpdateTask: (taskId: string, payload: UpdateTaskPayload) => Promise<void>;
  onRunTask: (taskId: string) => Promise<void>;
  onResolveDecision: (
    decisionId: string,
    decision: 'approve' | 'revise' | 'reject',
    note?: string,
  ) => Promise<void>;
  onSaveSkill: (payload: SaveSkillPayload) => Promise<void>;
  onToggleRoutine: (routineId: string, enabled: boolean) => Promise<void>;
  onCreateProject: (payload: CreateProjectPayload) => Promise<void>;
  onUpdateProject: (projectId: string, payload: UpdateProjectPayload) => Promise<void>;
  onCreateGoal: (payload: CreateGoalPayload) => Promise<void>;
  onUpdateGoal: (goalId: string, payload: UpdateGoalPayload) => Promise<void>;
  onCreateCase: (payload: CreateCasePayload) => Promise<void>;
  onRunSmoke: () => Promise<void>;
  smokeRunning?: boolean;
  busy?: boolean;
}

const SKILL_TONES = ['accent', 'ocean', 'grove', 'iris', 'ember', 'rose'] as const;

function formatTimestamp(raw?: string | null): string {
  if (!raw) return '--';
  const str = String(raw).trim();
  if (!str) return '--';
  const normalized = str.replace('T', ' ').replace(/\.\d+Z?$/, '').replace(/Z$/, '');
  return normalized.length > 16 ? normalized.slice(0, 16) : normalized;
}

function formatDurationMs(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '--';
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return `${Math.round(ms)}ms`;
}

function formatEngineLabel(mode?: string | null): string {
  const m = String(mode || '').toLowerCase();
  if (m === 'llm' || m.includes('openai') || m.includes('cloud')) return 'LLM';
  return '本机 PIT';
}

function getInitialChar(name?: string | null): string {
  const s = String(name || '').trim();
  if (!s) return 'S';
  return s.slice(0, 1).toUpperCase();
}

function normalizeEvidenceMetrics(raw: unknown): Array<{ label: string; value: string }> {
  if (!raw) return [];
  if (Array.isArray(raw)) {
    return raw
      .map((item, idx) => {
        if (item && typeof item === 'object') {
          const rec = item as Record<string, unknown>;
          const label = String(rec.label ?? rec.name ?? rec.key ?? `指标 ${idx + 1}`);
          const val = rec.value;
          const valueStr =
            val === null || val === undefined || val === '' ? '--' : String(val);
          return { label, value: valueStr };
        }
        return { label: `指标 ${idx + 1}`, value: String(item ?? '--') };
      })
      .filter((entry) => entry.label.trim().length > 0);
  }
  if (typeof raw === 'object') {
    return Object.entries(raw as Record<string, unknown>).map(([k, v]) => ({
      label: k,
      value: v === null || v === undefined || v === '' ? '--' : String(v),
    }));
  }
  return [];
}

function getDecisionStatusMeta(status: string): {
  label: string;
  tone: 'warning' | 'success' | 'info' | 'danger' | 'neutral';
  icon: string;
  isPending: boolean;
} {
  const s = String(status || '').toLowerCase();
  if (s === 'approved' || s === 'approve') {
    return { label: '已批准', tone: 'success', icon: 'checkCircle', isPending: false };
  }
  if (s === 'revised' || s === 'revise' || s === 'needs_revision') {
    return { label: '退回补证', tone: 'info', icon: 'undo', isPending: false };
  }
  if (s === 'rejected' || s === 'reject') {
    return { label: '已拒绝', tone: 'danger', icon: 'errorCircle', isPending: false };
  }
  return { label: '待拍板', tone: 'warning', icon: 'clock', isPending: true };
}

function getTaskStatusMeta(status: string): {
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'info' | 'neutral';
  icon: string;
} {
  const s = String(status || '').toLowerCase();
  if (s === 'done' || s === 'completed') {
    return { label: '已完成', tone: 'success', icon: 'checkCircle' };
  }
  if (s === 'in_progress' || s === 'running') {
    return { label: '进行中', tone: 'info', icon: 'activity' };
  }
  if (s === 'blocked') {
    return { label: '阻塞', tone: 'danger', icon: 'warning' };
  }
  if (s === 'cancelled') {
    return { label: '已取消', tone: 'neutral', icon: 'close' };
  }
  return { label: '待办', tone: 'warning', icon: 'clock' };
}

function getPriorityMeta(priority: string): {
  label: string;
  tone: 'danger' | 'warning' | 'neutral';
} {
  const p = String(priority || '').toLowerCase();
  if (p === 'high' || p === 'urgent') return { label: '高', tone: 'danger' };
  if (p === 'medium' || p === 'normal') return { label: '中', tone: 'warning' };
  return { label: '低', tone: 'neutral' };
}

function getProjectStatusMeta(status?: string | null): {
  label: string;
  tone: 'success' | 'info' | 'warning' | 'neutral';
} {
  const s = String(status || '').toLowerCase();
  if (s === 'completed' || s === 'done') return { label: '已完成', tone: 'success' };
  if (s === 'paused' || s === 'planned') return { label: '已暂停', tone: 'warning' };
  return { label: '进行中', tone: 'info' };
}

function getGoalStatusMeta(status?: string | null): {
  label: string;
  tone: 'success' | 'info' | 'warning' | 'danger' | 'neutral';
} {
  const s = String(status || '').toLowerCase();
  if (s === 'achieved' || s === 'done') return { label: '已达成', tone: 'success' };
  if (s === 'at_risk') return { label: '存在风险', tone: 'danger' };
  if (s === 'paused') return { label: '已暂停', tone: 'warning' };
  return { label: '正常推进', tone: 'info' };
}

function getCaseVerdictMeta(verdict?: string | null): {
  label: string;
  tone: 'success' | 'danger' | 'warning' | 'neutral';
} {
  const v = String(verdict || '').toLowerCase();
  if (v === 'validated' || v.includes('验证') || v.includes('有效')) {
    return { label: '已验证', tone: 'success' };
  }
  if (v === 'rejected' || v.includes('淘汰') || v.includes('否决')) {
    return { label: '已淘汰', tone: 'danger' };
  }
  return { label: '观察中', tone: 'warning' };
}

function getSmokeCheckMeta(status?: string | null): {
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'neutral';
  icon: string;
} {
  const s = String(status || '').toLowerCase();
  if (s === 'passed' || s === 'ok' || s === 'ready' || s === 'succeeded') {
    return { label: '通过', tone: 'success', icon: 'checkCircle' };
  }
  if (s === 'degraded' || s === 'warning' || s === 'pending') {
    return { label: '降级 / 待配置', tone: 'warning', icon: 'warning' };
  }
  if (s === 'failed' || s === 'error') {
    return { label: '失败', tone: 'danger', icon: 'errorCircle' };
  }
  return { label: '未运行', tone: 'neutral', icon: 'clock' };
}

function getConnectorMeta(conn: InstituteConnector): {
  statusLabel: string;
  tone: 'success' | 'warning' | 'danger';
  statusIcon: string;
  kindIcon: string;
} {
  const s = String(conn.status || '').toLowerCase();
  const isConnected = s === 'connected' || s === 'ready' || s === 'active' || s === 'online';
  const isError = s === 'error' || s === 'failed';
  const kind = String(conn.kind || '').toLowerCase();
  let kindIcon = 'plug';
  if (kind.includes('lake') || kind.includes('parquet') || kind.includes('db') || kind.includes('data')) {
    kindIcon = 'database';
  } else if (kind.includes('kline') || kind.includes('market') || kind.includes('etf')) {
    kindIcon = 'candles';
  } else if (kind.includes('engine') || kind.includes('compute') || kind.includes('polars')) {
    kindIcon = 'cpu';
  } else if (kind.includes('macro') || kind.includes('web')) {
    kindIcon = 'globe';
  }
  return {
    statusLabel: isConnected ? '已连接' : isError ? '连接异常' : '待配置',
    tone: isConnected ? 'success' : isError ? 'danger' : 'warning',
    statusIcon: isConnected ? 'checkCircle' : isError ? 'errorCircle' : 'warning',
    kindIcon,
  };
}

function getArtifactKindMeta(kind: string): { icon: string; label: string } {
  const k = String(kind || '').toLowerCase();
  if (k.includes('kline') || k.includes('f5') || k.includes('chart')) {
    return { icon: 'candles', label: kind || 'F5 标注' };
  }
  if (k.includes('red_team') || k.includes('audit') || k.includes('veto')) {
    return { icon: 'shield', label: kind || '红队审查' };
  }
  if (k.includes('pilot') || k.includes('backtest') || k.includes('experiment')) {
    return { icon: 'flask', label: kind || '实证报告' };
  }
  return { icon: 'document', label: kind || '研究产物' };
}

function getVerdictTone(verdict: string): 'success' | 'warning' | 'danger' | 'neutral' {
  const v = String(verdict || '').toLowerCase();
  if (v.includes('pass') || v.includes('通过') || v.includes('有效') || v.includes('approve')) {
    return 'success';
  }
  if (v.includes('fail') || v.includes('否决') || v.includes('拒绝') || v.includes('reject')) {
    return 'danger';
  }
  if (v.includes('warn') || v.includes('复核') || v.includes('补证') || v.includes('待')) {
    return 'warning';
  }
  return 'neutral';
}

function getAuditIcon(action: string): string {
  const a = String(action || '').toLowerCase();
  if (a.includes('skill') || a.includes('upgrade')) return 'spark';
  if (a.includes('approve') || a.includes('decision') || a.includes('resolve')) return 'checkCircle';
  if (a.includes('reject')) return 'errorCircle';
  if (a.includes('agent') || a.includes('create_agent')) return 'user';
  if (a.includes('task')) return 'listChecks';
  if (a.includes('routine')) return 'calendarClock';
  if (a.includes('message') || a.includes('chat')) return 'chat';
  if (a.includes('smoke')) return 'flask';
  return 'history';
}

function bumpNextVersion(version?: string): string {
  const raw = String(version || 'v1.0').trim();
  const match = raw.match(/^v?(\d+)\.(\d+)$/i);
  if (!match) return 'v1.1';
  return `v${match[1]}.${Number(match[2]) + 1}`;
}

function isWithinTimeWindow(iso: string | null | undefined, windowKey: 'all' | 'today' | '7d' | 'month'): boolean {
  if (windowKey === 'all') return true;
  const ts = Date.parse(String(iso || ''));
  if (!Number.isFinite(ts)) return false;
  const diffMs = Date.now() - ts;
  if (windowKey === 'today') return diffMs <= 24 * 3600 * 1000;
  if (windowKey === '7d') return diffMs <= 7 * 24 * 3600 * 1000;
  return diffMs <= 31 * 24 * 3600 * 1000;
}

/* ── 1. Status & Integration Smoke Sub-view ────────────────────────────────── */

function StatusView({
  smokeStatus,
  systemStatus,
  recentRuns,
  onOpenChat,
  onOpenTask,
  onRunSmoke,
  smokeRunning,
  busy,
}: {
  smokeStatus?: InstituteSmokeStatus;
  systemStatus?: InstituteSystemStatus;
  recentRuns: InstituteRun[];
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onRunSmoke: () => Promise<void>;
  smokeRunning?: boolean;
  busy?: boolean;
}) {
  const checks = useMemo(() => {
    if (Array.isArray(smokeStatus?.checks) && smokeStatus.checks.length > 0) {
      return smokeStatus.checks;
    }
    return [
      { id: 'workdisk', name: 'WorkDisk Bronze 数据湖', status: 'idle', detail: '等待运行自检验证表可读性', duration_ms: 0 },
      { id: 'pilot', name: 'Pilot A/B 实证引擎', status: 'idle', detail: '等待核验锁仓与防未来函数基线', duration_ms: 0 },
      { id: 'f5', name: 'F5 0-Token 标注引擎', status: 'idle', detail: '等待核验 K 线结构标注服务', duration_ms: 0 },
      { id: 'runtime', name: 'RWB 模型运行时', status: 'idle', detail: '等待核验本机与云端 Profile 配置', duration_ms: 0 },
    ];
  }, [smokeStatus]);

  const smokeMeta = getSmokeCheckMeta(smokeStatus?.status);

  return (
    <section className="inst-ops-view" aria-label="运行状态与集成自检">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">运行状态 Status</h2>
          <p className="inst-ops-subtitle">
            实时巡检 WorkDisk 数据湖、Pilot A/B 实证、F5 标注与 RWB 模型运行时，并追踪全所执行流水。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <Button
            variant="primary"
            size="sm"
            pending={smokeRunning}
            disabled={busy}
            data-testid="inst-run-smoke-btn"
            onClick={() => void onRunSmoke()}
          >
            <ShellIcon name="flask" className="inst-ops-icon" />
            <span>运行集成自检 (Integration Smoke)</span>
          </Button>
        </div>
      </header>

      {/* 4 System Health Strip Cards */}
      <div className="inst-ops-status-kpis">
        <article className="inst-ops-status-kpi-card">
          <div className="inst-ops-status-kpi-head">
            <span>实盘交易锁</span>
            <ShellIcon name="shield" className="inst-ops-icon" />
          </div>
          <div className="inst-ops-status-kpi-val">
            {(systemStatus?.live_execution_enabled ?? 0) === 0 ? '已锁定 (只读)' : '已开启'}
          </div>
          <div className="inst-ops-status-kpi-sub">
            live_execution_enabled = {systemStatus?.live_execution_enabled ?? 0}
          </div>
        </article>

        <article className="inst-ops-status-kpi-card">
          <div className="inst-ops-status-kpi-head">
            <span>模型运行时</span>
            <ShellIcon name="cpu" className="inst-ops-icon" />
          </div>
          <div className="inst-ops-status-kpi-val" data-tooltip={systemStatus?.llm_model_label || '本机 PIT'}>
            {systemStatus?.llm_model_label || '本机 PIT 引擎'}
          </div>
          <div className="inst-ops-status-kpi-sub">
            模式：{formatEngineLabel(systemStatus?.llm_runtime_mode)}
          </div>
        </article>

        <article className="inst-ops-status-kpi-card">
          <div className="inst-ops-status-kpi-head">
            <span>WorkDisk 数据湖</span>
            <ShellIcon name="database" className="inst-ops-icon" />
          </div>
          <div className="inst-ops-status-kpi-val">
            {systemStatus?.workdisk_ready ? '已就绪' : '待挂载'}
          </div>
          <div className="inst-ops-status-kpi-sub inst-ops-num">
            {systemStatus?.workdisk_table_count ?? 0} 张数据表
          </div>
        </article>

        <article className="inst-ops-status-kpi-card">
          <div className="inst-ops-status-kpi-head">
            <span>24h 执行概况</span>
            <ShellIcon name="activity" className="inst-ops-icon" />
          </div>
          <div className="inst-ops-status-kpi-val inst-ops-num">
            {systemStatus?.runs_24h ?? recentRuns.length} 次
          </div>
          <div className="inst-ops-status-kpi-sub inst-ops-num">
            均值 {formatDurationMs(systemStatus?.avg_run_ms)} · {systemStatus?.agent_active_count ?? 0} 位活跃
          </div>
        </article>
      </div>

      {/* 4 Integration Smoke Cards */}
      <div className="inst-ops-section-block">
        <div className="inst-ops-section-head">
          <div className="inst-ops-section-title-wrap">
            <h3 className="inst-ops-section-title">引擎集成自检 (4 项实检)</h3>
            <span className="inst-org-status-chip" data-tone={smokeMeta.tone}>
              <ShellIcon name={smokeMeta.icon} className="inst-org-status-icon" />
              <span>
                {smokeStatus?.ran_at
                  ? `${smokeStatus.passed_count}/${smokeStatus.total_count} 通过 · ${formatDurationMs(smokeStatus.duration_ms)}`
                  : '尚未运行'}
              </span>
            </span>
          </div>
          <span className="inst-ops-audit-time">
            {smokeStatus?.ran_at ? `上次自检 ${formatRelativeTime(smokeStatus.ran_at)}` : '--'}
          </span>
        </div>

        <div className="inst-ops-smoke-grid">
          {checks.map((ck) => {
            const cm = getSmokeCheckMeta(ck.status);
            return (
              <article key={ck.id} className="inst-ops-smoke-card">
                <div className="inst-ops-smoke-head">
                  <span className="inst-ops-smoke-name">{ck.name}</span>
                  <span className="inst-org-status-chip" data-tone={cm.tone}>
                    <ShellIcon name={cm.icon} className="inst-org-status-icon" />
                    <span>{cm.label}</span>
                  </span>
                </div>
                <p className="inst-ops-smoke-detail">{ck.detail}</p>
                <div className="inst-ops-smoke-foot inst-ops-num">
                  耗时 {ck.duration_ms > 0 ? formatDurationMs(ck.duration_ms) : '--'}
                </div>
              </article>
            );
          })}
        </div>
      </div>

      {/* Recent Runs Live Stream Table */}
      <div className="inst-ops-section-block">
        <div className="inst-ops-section-head">
          <h3 className="inst-ops-section-title">近期全所运行流水 Runs ({recentRuns.length})</h3>
        </div>

        {recentRuns.length === 0 ? (
          <StateView
            variant="empty"
            title="尚无执行流水"
            icon={<ShellIcon name="activity" className="ui-icon" />}
          >
            运行集成自检、在工单中点击“立即执行”或与研究员对话后，将在此实时记录。
          </StateView>
        ) : (
          <div className="inst-ops-table-scroll">
            <table className="inst-ops-table">
              <thead>
                <tr>
                  <th>研究员</th>
                  <th>关联工单</th>
                  <th>触发来源</th>
                  <th>引擎与模型</th>
                  <th>状态</th>
                  <th className="is-num">耗时</th>
                  <th>产出摘要</th>
                  <th className="is-num">时间</th>
                </tr>
              </thead>
              <tbody>
                {recentRuns.map((run) => {
                  const rm = getSmokeCheckMeta(run.status);
                  return (
                    <tr key={run.id}>
                      <td>
                        <button
                          type="button"
                          className="inst-ops-agent-link"
                          onClick={() => onOpenChat(run.agent_id)}
                        >
                          <ShellIcon name="chat" className="inst-ops-icon" />
                          <span>{run.agent_name || run.agent_id}</span>
                        </button>
                      </td>
                      <td>
                        {run.task_id ? (
                          <button
                            type="button"
                            className="inst-org-inline-link inst-ops-code"
                            onClick={() => onOpenTask(run.task_id!)}
                          >
                            {run.task_code || run.task_id}
                          </button>
                        ) : (
                          <span className="inst-ops-code">--</span>
                        )}
                      </td>
                      <td>
                        <Badge tone="neutral" size="sm">
                          {run.trigger || 'task'}
                        </Badge>
                      </td>
                      <td>
                        <div className="inst-ops-cell-primary">
                          <span className="inst-ops-cell-title">
                            {formatEngineLabel(run.engine_mode)}
                          </span>
                          <span className="inst-ops-cell-sub" data-tooltip={run.model_label}>
                            {run.model_label || '--'}
                          </span>
                        </div>
                      </td>
                      <td>
                        <span className="inst-org-status-chip" data-tone={rm.tone}>
                          <ShellIcon name={rm.icon} className="inst-org-status-icon" />
                          <span>{rm.label}</span>
                        </span>
                      </td>
                      <td className="is-num">{formatDurationMs(run.duration_ms)}</td>
                      <td>
                        <span className="inst-ops-cell-sub" data-tooltip={run.summary}>
                          {run.summary || '--'}
                        </span>
                      </td>
                      <td className="is-num">{formatRelativeTime(run.finished_at || run.started_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

/* ── 2. Decisions Queue Sub-view (1:1 Paperclip Queue Layout) ──────────────── */

function DecisionsView({
  decisions,
  onOpenChat,
  onResolveDecision,
  busy,
}: {
  decisions: InstituteDecision[];
  onOpenChat: (agentId: string) => void;
  onResolveDecision: InstituteOpsViewsProps['onResolveDecision'];
  busy?: boolean;
}) {
  const [statusFilter, setStatusFilter] = useState<'all' | 'pending' | 'resolved'>('pending');
  const [timeFilter, setTimeFilter] = useState<'all' | 'today' | '7d' | 'month'>('all');
  const [autoSeedOn, setAutoSeedOn] = useState(true);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [submittingKey, setSubmittingKey] = useState<string | null>(null);

  const counts = useMemo(() => {
    let pending = 0;
    let resolved = 0;
    for (const d of decisions) {
      if (getDecisionStatusMeta(d.status).isPending) pending += 1;
      else resolved += 1;
    }
    return { all: decisions.length, pending, resolved };
  }, [decisions]);

  const filtered = useMemo(() => {
    return decisions.filter((d) => {
      const m = getDecisionStatusMeta(d.status);
      if (statusFilter === 'pending' && !m.isPending) return false;
      if (statusFilter === 'resolved' && m.isPending) return false;
      if (!isWithinTimeWindow(d.created_at, timeFilter)) return false;
      return true;
    });
  }, [decisions, statusFilter, timeFilter]);

  const handleAction = async (decisionId: string, action: 'approve' | 'revise' | 'reject') => {
    setSubmittingKey(`${decisionId}:${action}`);
    try {
      const note = (notes[decisionId] || '').trim() || undefined;
      await onResolveDecision(decisionId, action, note);
      setNotes((prev) => ({ ...prev, [decisionId]: '' }));
    } finally {
      setSubmittingKey(null);
    }
  };

  const activeCrumb =
    statusFilter === 'pending' ? '待拍板' : statusFilter === 'resolved' ? '已处理' : '全部议案';

  return (
    <section className="inst-ops-view" aria-label="决策队列">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <div className="inst-ops-crumb-row">
            <span className="inst-ops-crumb-muted">决策队列</span>
            <ShellIcon name="chevronRight" className="inst-org-status-icon" />
            <span className="inst-ops-crumb-active">{activeCrumb}</span>
          </div>
          <h2 className="inst-ops-title">待拍板决策</h2>
        </div>
        <div className="inst-ops-header-actions">
          <Badge tone={counts.pending > 0 ? 'warning' : 'success'}>
            待拍板 {counts.pending}
          </Badge>
        </div>
      </header>

      {/* Dual-row compact filter chips */}
      <div className="inst-ops-chip-bars">
        <div className="inst-ops-chip-row" role="group" aria-label="按处理状态筛选">
          {(
            [
              { id: 'all', label: `全部 ${counts.all}` },
              { id: 'pending', label: `待拍板 ${counts.pending}` },
              { id: 'resolved', label: `已处理 ${counts.resolved}` },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              className={`inst-ops-filter-chip${statusFilter === item.id ? ' is-active' : ''}`}
              aria-pressed={statusFilter === item.id}
              onClick={() => setStatusFilter(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="inst-ops-chip-row" role="group" aria-label="按时间窗口筛选">
          {(
            [
              { id: 'all', label: '全部时间' },
              { id: 'today', label: '今天' },
              { id: '7d', label: '近 7 天' },
              { id: 'month', label: '本月' },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              className={`inst-ops-filter-chip${timeFilter === item.id ? ' is-active' : ''}`}
              aria-pressed={timeFilter === item.id}
              onClick={() => setTimeFilter(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {/* Auto-seeding rule card */}
      <div className="inst-ops-autoseed-card">
        <div className="inst-ops-autoseed-left">
          <span className="inst-ops-autoseed-icon" aria-hidden="true">
            <ShellIcon name="spark" className="inst-ops-icon" />
          </span>
          <div className="inst-ops-autoseed-copy">
            <div className="inst-ops-autoseed-title">
              {autoSeedOn
                ? '自动入队规则已开启（Auto-seeding is on）'
                : '自动入队规则已暂停（Auto-seeding is off）'}
            </div>
            <p className="inst-ops-autoseed-sub">
              Pilot 候选策略晋升、锁仓参数变更与买方红队反证触发时，将自动生成实证议案进入待拍板队列。
            </p>
          </div>
        </div>
        <div className="inst-ops-autoseed-right">
          <ToggleSwitch
            label=""
            aria-label="切换自动入队规则"
            checked={autoSeedOn}
            onChange={(e) => setAutoSeedOn(e.currentTarget.checked)}
          />
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="inst-ops-dashed-empty">
          <ShellIcon name="checkCircle" className="inst-ops-empty-icon" />
          <div className="inst-ops-empty-title">当前队列暂无待处理议案</div>
          <p className="inst-ops-empty-sub">
            {statusFilter === 'pending'
              ? '所有待拍板决策均已处理完毕，可切换查看「已处理」记录。'
              : '调整状态或时间筛选以查看历史决策记录。'}
          </p>
          {statusFilter !== 'all' || timeFilter !== 'all' ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setStatusFilter('all');
                setTimeFilter('all');
              }}
            >
              查看全部议案
            </Button>
          ) : null}
        </div>
      ) : (
        <div className="inst-ops-decision-list">
          {filtered.map((item) => {
            const meta = getDecisionStatusMeta(item.status);
            const metrics = normalizeEvidenceMetrics(item.evidence_metrics);
            const safeHref = sanitizeHref(item.drill_href);
            return (
              <article
                key={item.id}
                className="inst-ops-decision-card"
                data-decision-id={item.id}
              >
                <div className="inst-ops-decision-top">
                  <div className="inst-ops-decision-badges">
                    <span className="inst-ops-code">{item.code}</span>
                    {item.category ? <Badge tone="neutral">{item.category}</Badge> : null}
                    <span className="inst-org-status-chip" data-tone={meta.tone}>
                      <ShellIcon name={meta.icon} className="inst-org-status-icon" />
                      <span>{meta.label}</span>
                    </span>
                  </div>
                  <span className="inst-ops-audit-time">{formatTimestamp(item.created_at)}</span>
                </div>

                <h3 className="inst-ops-decision-title">{item.title}</h3>
                {item.summary ? (
                  <p className="inst-ops-decision-summary">{item.summary}</p>
                ) : null}

                {metrics.length > 0 ? (
                  <div className="inst-ops-metrics-grid" aria-label="实证量化指标">
                    {metrics.map((m) => (
                      <div key={m.label} className="inst-ops-metric-item">
                        <span className="inst-ops-metric-label">{m.label}</span>
                        <span className="inst-ops-metric-value">{m.value}</span>
                      </div>
                    ))}
                  </div>
                ) : null}

                <div className="inst-ops-decision-meta">
                  <button
                    type="button"
                    className="inst-ops-agent-link"
                    onClick={() => onOpenChat(item.proposer_agent_id)}
                  >
                    <ShellIcon name="chat" className="inst-ops-icon" />
                    <span>来源：{item.proposer_name || item.proposer_agent_id}</span>
                  </button>
                  {safeHref ? (
                    <a className="inst-ops-link" href={safeHref}>
                      <ShellIcon name="externalLink" className="inst-ops-icon" />
                      <span>穿透查看实证证据</span>
                    </a>
                  ) : null}
                </div>

                {meta.isPending ? (
                  <div className="inst-ops-decision-resolve">
                    <input
                      type="text"
                      className="inst-ops-note-input"
                      placeholder="填写审批备注或补证要求（可选）…"
                      value={notes[item.id] || ''}
                      onChange={(e) => {
                        const val = e.currentTarget.value;
                        setNotes((prev) => ({ ...prev, [item.id]: val }));
                      }}
                    />
                    <Button
                      variant="primary"
                      size="sm"
                      pending={submittingKey === `${item.id}:approve`}
                      disabled={busy}
                      onClick={() => void handleAction(item.id, 'approve')}
                    >
                      <ShellIcon name="checkCircle" className="inst-ops-icon" />
                      <span>批准</span>
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      pending={submittingKey === `${item.id}:revise`}
                      disabled={busy}
                      onClick={() => void handleAction(item.id, 'revise')}
                    >
                      <ShellIcon name="undo" className="inst-ops-icon" />
                      <span>退回补证</span>
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      pending={submittingKey === `${item.id}:reject`}
                      disabled={busy}
                      onClick={() => void handleAction(item.id, 'reject')}
                    >
                      <ShellIcon name="errorCircle" className="inst-ops-icon" />
                      <span>拒绝</span>
                    </Button>
                  </div>
                ) : (
                  <div className="inst-ops-resolution-note">
                    <span>审批备注：{item.resolution_note || '无附加备注'}</span>
                    <span className="inst-ops-num">
                      处理时间：{formatTimestamp(item.resolved_at)}
                    </span>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

/* ── 3. Tasks Sub-view (List + Kanban + Inline Run + TaskDetailModal) ──────── */

function TasksView({
  tasks,
  agents,
  projects,
  goals,
  onOpenChat,
  onOpenTask,
  onCreateTask,
  onUpdateTask,
  onRunTask,
  busy,
}: {
  tasks: InstituteTask[];
  agents: InstituteAgent[];
  projects: InstituteProject[];
  goals: InstituteGoal[];
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onCreateTask: InstituteOpsViewsProps['onCreateTask'];
  onUpdateTask: InstituteOpsViewsProps['onUpdateTask'];
  onRunTask: InstituteOpsViewsProps['onRunTask'];
  busy?: boolean;
}) {
  const [displayMode, setDisplayMode] = useState<'list' | 'kanban'>('list');
  const [statusFilter, setStatusFilter] = useState<'all' | 'in_progress' | 'open' | 'done' | 'blocked'>('all');
  const [query, setQuery] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [updatingTaskId, setUpdatingTaskId] = useState<string | null>(null);
  const [runningTaskId, setRunningTaskId] = useState<string | null>(null);

  // Create task modal state
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [agentId, setAgentId] = useState(agents[0]?.id || '');
  const [priority, setPriority] = useState<'high' | 'medium' | 'low'>('medium');
  const [projectId, setProjectId] = useState('');
  const [goalId, setGoalId] = useState('');
  const [symbol, setSymbol] = useState('');
  const [drillHref, setDrillHref] = useState('');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const projectById = useMemo(() => {
    const map = new Map<string, InstituteProject>();
    projects.forEach((p) => map.set(p.id, p));
    return map;
  }, [projects]);

  const counts = useMemo(() => {
    const c = { all: tasks.length, in_progress: 0, open: 0, done: 0, blocked: 0 };
    for (const t of tasks) {
      if (t.status === 'in_progress') c.in_progress += 1;
      else if (t.status === 'open') c.open += 1;
      else if (t.status === 'done') c.done += 1;
      else if (t.status === 'blocked') c.blocked += 1;
    }
    return c;
  }, [tasks]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return tasks.filter((t) => {
      if (displayMode === 'list' && statusFilter !== 'all' && t.status !== statusFilter) {
        return false;
      }
      if (!q) return true;
      return (
        String(t.code || '').toLowerCase().includes(q) ||
        String(t.title || '').toLowerCase().includes(q) ||
        String(t.agent_name || '').toLowerCase().includes(q) ||
        String(t.symbol || '').toLowerCase().includes(q)
      );
    });
  }, [tasks, statusFilter, query, displayMode]);

  const kanbanColumns = useMemo(
    () =>
      (
        [
          { key: 'open', label: '待办', icon: 'clock', tone: 'warning' },
          { key: 'in_progress', label: '进行中', icon: 'activity', tone: 'info' },
          { key: 'blocked', label: '阻塞', icon: 'warning', tone: 'danger' },
          { key: 'done', label: '已完成', icon: 'checkCircle', tone: 'success' },
        ] as const
      ).map((col) => ({
        ...col,
        items: filtered.filter((t) => t.status === col.key),
      })),
    [filtered],
  );

  const handleStatusChange = async (
    taskId: string,
    nextStatus: 'done' | 'in_progress' | 'open' | 'blocked' | 'cancelled',
  ) => {
    setUpdatingTaskId(taskId);
    try {
      await onUpdateTask(taskId, { status: nextStatus });
    } finally {
      setUpdatingTaskId(null);
    }
  };

  const handleInlineRun = async (taskId: string) => {
    if (runningTaskId) return;
    setRunningTaskId(taskId);
    try {
      await onRunTask(taskId);
    } finally {
      setRunningTaskId(null);
    }
  };

  const handleCreateSubmit = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!title.trim()) {
      setFormError('请输入任务标题');
      return;
    }
    const targetAgent = agentId || agents[0]?.id || '';
    if (!targetAgent) {
      setFormError('请选择负责研究员');
      return;
    }
    setFormError(null);
    setCreating(true);
    try {
      await onCreateTask({
        title: title.trim(),
        description: description.trim() || undefined,
        agent_id: targetAgent,
        priority,
        project_id: projectId || undefined,
        goal_id: goalId || undefined,
        symbol: symbol.trim() || undefined,
        drill_href: drillHref.trim() || undefined,
      });
      setTitle('');
      setDescription('');
      setProjectId('');
      setGoalId('');
      setSymbol('');
      setDrillHref('');
      setPriority('medium');
      setCreateOpen(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '新建任务失败');
    } finally {
      setCreating(false);
    }
  };

  return (
    <section className="inst-ops-view" aria-label="研究所任务工单">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">任务工单 Tasks</h2>
          <p className="inst-ops-subtitle">
            点击任意工单进入完整详情与评论流，或直接行内派发研究员执行。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <SegmentedControl
            label="任务视图切换"
            hideLegend
            size="sm"
            value={displayMode}
            onChange={(val) => setDisplayMode(val as 'list' | 'kanban')}
            options={[
              { value: 'list', label: '列表' },
              { value: 'kanban', label: '看板' },
            ]}
          />
          <Button
            variant="primary"
            size="sm"
            disabled={busy}
            onClick={() => {
              setAgentId(agents[0]?.id || '');
              setFormError(null);
              setCreateOpen(true);
            }}
          >
            <ShellIcon name="plus" className="inst-ops-icon" />
            <span>新建任务</span>
          </Button>
        </div>
      </header>

      <div className="inst-ops-filter-bar">
        {displayMode === 'list' ? (
          <Tabs
            label="按工单状态筛选"
            gliding
            value={statusFilter}
            onChange={(v) => setStatusFilter(v as typeof statusFilter)}
            items={[
              { value: 'all', label: '全部', badge: counts.all },
              { value: 'in_progress', label: '进行中', badge: counts.in_progress },
              { value: 'open', label: '待办', badge: counts.open },
              { value: 'done', label: '已完成', badge: counts.done },
              { value: 'blocked', label: '阻塞', badge: counts.blocked },
            ]}
          />
        ) : (
          <span className="inst-ops-code">
            共 {filtered.length} 张工单 · 看板按状态自动分列
          </span>
        )}
        <div className="inst-ops-search-wrap">
          <input
            type="search"
            className="inst-ops-search-input"
            placeholder="搜索工单号、标题、研究员或标的…"
            value={query}
            onChange={(e) => setQuery(e.currentTarget.value)}
          />
        </div>
      </div>

      {filtered.length === 0 ? (
        <StateView
          variant="empty"
          title="没有匹配的任务工单"
          icon={<ShellIcon name="listChecks" className="ui-icon" />}
          action={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setStatusFilter('all');
                setQuery('');
              }}
            >
              重置筛选
            </Button>
          }
        >
          可重置搜索条件，或点击右上角“新建任务”向研究员派发新工单。
        </StateView>
      ) : displayMode === 'kanban' ? (
        <div className="inst-ops-kanban" role="region" aria-label="工单看板">
          {kanbanColumns.map((col) => (
            <div key={col.key} className="inst-ops-kanban-col">
              <div className="inst-ops-kanban-col-head">
                <span className="inst-org-status-chip" data-tone={col.tone}>
                  <ShellIcon name={col.icon} className="inst-org-status-icon" />
                  <span>{col.label}</span>
                </span>
                <span className="inst-ops-kanban-count">{col.items.length}</span>
              </div>

              <div className="inst-ops-kanban-cards">
                {col.items.map((task) => {
                  const pri = getPriorityMeta(task.priority);
                  const proj = task.project_id ? projectById.get(task.project_id) : null;
                  const isRunning = runningTaskId === task.id;
                  return (
                    <article
                      key={task.id}
                      className="inst-ops-kanban-card"
                      data-task-id={task.id}
                      onClick={() => onOpenTask(task.id)}
                    >
                      <div className="inst-ops-kanban-card-top">
                        <span className="inst-ops-code">{task.code}</span>
                        <Badge tone={pri.tone} size="sm">
                          {pri.label}
                        </Badge>
                      </div>
                      <h4 className="inst-ops-kanban-card-title" data-tooltip={task.title}>
                        {task.title}
                      </h4>
                      {proj || task.symbol ? (
                        <div className="inst-ops-kanban-tags">
                          {proj ? <span className="inst-ops-kanban-tag">{proj.name}</span> : null}
                          {task.symbol ? <span className="inst-ops-code">{task.symbol}</span> : null}
                        </div>
                      ) : null}
                      <div
                        className="inst-ops-kanban-card-foot"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          className="inst-ops-agent-link"
                          onClick={() => onOpenChat(task.agent_id)}
                        >
                          <span>{task.agent_name || task.agent_id}</span>
                        </button>
                        <Button
                          variant="ghost"
                          size="sm"
                          pending={isRunning}
                          disabled={busy || Boolean(runningTaskId)}
                          data-tooltip="立即派发负责人执行"
                          onClick={() => void handleInlineRun(task.id)}
                        >
                          <ShellIcon name="play" className="inst-ops-icon" />
                          <span>Run</span>
                        </Button>
                      </div>
                    </article>
                  );
                })}
                {col.items.length === 0 ? (
                  <div className="inst-ops-kanban-empty">暂无工单</div>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="inst-ops-table-scroll">
          <table className="inst-ops-table">
            <thead>
              <tr>
                <th>工单</th>
                <th>任务内容</th>
                <th>负责研究员</th>
                <th>优先级</th>
                <th>状态</th>
                <th>标的 / 穿透</th>
                <th className="is-num">操作</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((task) => {
                const pri = getPriorityMeta(task.priority);
                const statusMeta = getTaskStatusMeta(task.status);
                const safeHref = sanitizeHref(task.drill_href);
                const proj = task.project_id ? projectById.get(task.project_id) : null;
                const isRunning = runningTaskId === task.id;
                return (
                  <tr
                    key={task.id}
                    className="inst-ops-clickable-row"
                    data-task-id={task.id}
                    onClick={() => onOpenTask(task.id)}
                  >
                    <td>
                      <span className="inst-ops-code">{task.code}</span>
                    </td>
                    <td>
                      <div className="inst-ops-cell-primary">
                        <span className="inst-ops-cell-title" data-tooltip={task.title}>
                          {task.title}
                        </span>
                        <span className="inst-ops-cell-sub" data-tooltip={task.description || proj?.name}>
                          {proj ? `${proj.name} · ` : ''}
                          {task.description || formatRelativeTime(task.updated_at)}
                        </span>
                      </div>
                    </td>
                    <td onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className="inst-ops-agent-link"
                        onClick={() => onOpenChat(task.agent_id)}
                        data-tooltip={`进入与 ${task.agent_name} 的 1v1 对话`}
                      >
                        <ShellIcon name="chat" className="inst-ops-icon" />
                        <span>{task.agent_name || task.agent_id}</span>
                      </button>
                    </td>
                    <td>
                      <Badge tone={pri.tone} size="sm">
                        {pri.label}
                      </Badge>
                    </td>
                    <td onClick={(e) => e.stopPropagation()}>
                      <div className="inst-org-node-meta-row">
                        <ShellIcon name={statusMeta.icon} className="inst-org-status-icon" />
                        <select
                          aria-label={`修改工单 ${task.code} 状态`}
                          className="inst-ops-inline-select"
                          value={task.status}
                          disabled={busy || updatingTaskId === task.id}
                          onChange={(e) =>
                            void handleStatusChange(
                              task.id,
                              e.currentTarget.value as
                                | 'done'
                                | 'in_progress'
                                | 'open'
                                | 'blocked'
                                | 'cancelled',
                            )
                          }
                        >
                          <option value="open">待办</option>
                          <option value="in_progress">进行中</option>
                          <option value="done">已完成</option>
                          <option value="blocked">阻塞</option>
                          <option value="cancelled">已取消</option>
                        </select>
                      </div>
                    </td>
                    <td onClick={(e) => e.stopPropagation()}>
                      {safeHref ? (
                        <a className="inst-ops-link" href={safeHref}>
                          <ShellIcon name="externalLink" className="inst-ops-icon" />
                          <span>{task.symbol || '查看详情'}</span>
                        </a>
                      ) : task.symbol ? (
                        <span className="inst-ops-code">{task.symbol}</span>
                      ) : (
                        <span className="inst-ops-code">--</span>
                      )}
                    </td>
                    <td className="is-num" onClick={(e) => e.stopPropagation()}>
                      <div className="inst-ops-row-actions">
                        <Button
                          variant="ghost"
                          size="sm"
                          pending={isRunning}
                          disabled={busy || Boolean(runningTaskId)}
                          data-tooltip="派发负责人立即执行"
                          onClick={() => void handleInlineRun(task.id)}
                        >
                          <ShellIcon name="play" className="inst-ops-icon" />
                          <span>Run</span>
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => onOpenTask(task.id)}
                        >
                          <span>详情</span>
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <GlassModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="新建任务工单"
        size="md"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={creating}
              disabled={busy}
              onClick={() => void handleCreateSubmit()}
            >
              创建
            </Button>
          </>
        }
      >
        <form
          className="inst-org-modal-form"
          onSubmit={(e) => void handleCreateSubmit(e)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
              e.preventDefault();
              void handleCreateSubmit();
            }
          }}
        >
          <div className="inst-org-form-grid">
            <Field
              label="任务标题"
              required
              error={formError && !title.trim() ? formError : undefined}
              className="inst-org-form-full"
            >
              {(attrs) => (
                <input
                  {...attrs}
                  data-autofocus="true"
                  className="inst-org-input"
                  placeholder="例如：复核试点 B 锁仓策略回撤与换手成本"
                  value={title}
                  onChange={(e) => setTitle(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="负责研究员" required>
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={agentId}
                  onChange={(e) => setAgentId(e.currentTarget.value)}
                >
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · {a.division}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="优先级">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={priority}
                  onChange={(e) => setPriority(e.currentTarget.value as 'high' | 'medium' | 'low')}
                >
                  <option value="high">高</option>
                  <option value="medium">中</option>
                  <option value="low">低</option>
                </select>
              )}
            </Field>
            <Field label="关联项目（可选）">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={projectId}
                  onChange={(e) => setProjectId(e.currentTarget.value)}
                >
                  <option value="">不关联项目</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.code} · {p.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="关联目标（可选）">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={goalId}
                  onChange={(e) => setGoalId(e.currentTarget.value)}
                >
                  <option value="">不关联目标</option>
                  {goals.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.code} · {g.title}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="关联标的（可选）">
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：600519.SH / 510300.SH"
                  value={symbol}
                  onChange={(e) => setSymbol(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="穿透链接（可选）">
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：#/assets?symbol=600519.SH"
                  value={drillHref}
                  onChange={(e) => setDrillHref(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="任务说明" className="inst-org-form-full">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="明确交付标准、时间范围与校验口径…"
                  value={description}
                  onChange={(e) => setDescription(e.currentTarget.value)}
                />
              )}
            </Field>
          </div>
          {formError && title.trim() ? (
            <small className="rwb-field-error" role="alert">
              {formError}
            </small>
          ) : null}
        </form>
      </GlassModal>
    </section>
  );
}

/* ── 4. Projects Sub-view (1:1 Paperclip Clean Unified List) ───────────────── */

function ProjectsView({
  projects,
  tasks,
  agents,
  goals,
  onOpenChat,
  onOpenTask,
  onCreateProject,
  onUpdateProject,
  busy,
}: {
  projects: InstituteProject[];
  tasks: InstituteTask[];
  agents: InstituteAgent[];
  goals: InstituteGoal[];
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onCreateProject: InstituteOpsViewsProps['onCreateProject'];
  onUpdateProject: InstituteOpsViewsProps['onUpdateProject'];
  busy?: boolean;
}) {
  const [sortBy, setSortBy] = useState<'updated' | 'progress' | 'tasks'>('updated');
  const [expandedProjectId, setExpandedProjectId] = useState<string | null>(null);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  // Create form state
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [leadAgentId, setLeadAgentId] = useState(agents[0]?.id || '');
  const [goalId, setGoalId] = useState('');
  const [targetDate, setTargetDate] = useState('');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const sorted = useMemo(() => {
    const arr = [...projects];
    if (sortBy === 'progress') {
      arr.sort((a, b) => (b.progress_pct || 0) - (a.progress_pct || 0));
    } else if (sortBy === 'tasks') {
      arr.sort((a, b) => (b.task_count || 0) - (a.task_count || 0));
    } else {
      arr.sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')));
    }
    return arr;
  }, [projects, sortBy]);

  const tasksByProject = useMemo(() => {
    const map = new Map<string, InstituteTask[]>();
    for (const t of tasks) {
      if (!t.project_id) continue;
      const list = map.get(t.project_id) || [];
      list.push(t);
      map.set(t.project_id, list);
    }
    return map;
  }, [tasks]);

  const handleStatusChange = async (projectId: string, status: string) => {
    setUpdatingId(projectId);
    try {
      await onUpdateProject(projectId, { status });
    } finally {
      setUpdatingId(null);
    }
  };

  const handleCreate = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!name.trim()) {
      setFormError('请输入项目名称');
      return;
    }
    setFormError(null);
    setCreating(true);
    try {
      await onCreateProject({
        name: name.trim(),
        description: description.trim() || undefined,
        lead_agent_id: leadAgentId || undefined,
        goal_id: goalId || undefined,
        target_date: targetDate.trim() || undefined,
      });
      setName('');
      setDescription('');
      setGoalId('');
      setTargetDate('');
      setCreateOpen(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '新建研究项目失败');
    } finally {
      setCreating(false);
    }
  };

  return (
    <section className="inst-ops-view" aria-label="研究项目 Projects">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">研究项目 Projects</h2>
          <p className="inst-ops-subtitle">
            按专题聚合研究员、目标与工单进度，点击项目行展开关联工单。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <select
            aria-label="项目排序"
            className="inst-ops-inline-select"
            value={sortBy}
            onChange={(e) => setSortBy(e.currentTarget.value as typeof sortBy)}
          >
            <option value="updated">排序：最近更新</option>
            <option value="progress">排序：完成进度</option>
            <option value="tasks">排序：关联任务数</option>
          </select>
          <Button
            variant="primary"
            size="sm"
            disabled={busy}
            onClick={() => {
              setLeadAgentId(agents[0]?.id || '');
              setFormError(null);
              setCreateOpen(true);
            }}
          >
            <ShellIcon name="plus" className="inst-ops-icon" />
            <span>新建项目</span>
          </Button>
        </div>
      </header>

      <div className="inst-ops-section-head">
        <h3 className="inst-ops-section-title">研究项目</h3>
        <span className="inst-ops-code">{sorted.length} 个项目</span>
      </div>

      {sorted.length === 0 ? (
        <StateView
          variant="empty"
          title="尚无研究项目"
          icon={<ShellIcon name="folder" className="ui-icon" />}
          action={
            <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
              新建项目
            </Button>
          }
        >
          创建一个研究专题以组织跨组研究员协同与工单交付。
        </StateView>
      ) : (
        <div className="inst-ops-project-list-card">
          {sorted.map((project) => {
            const st = getProjectStatusMeta(project.status);
            const linkedTasks = tasksByProject.get(project.id) || [];
            const taskCount = Math.max(project.task_count || 0, linkedTasks.length);
            const doneCount =
              project.done_task_count ||
              linkedTasks.filter((t) => t.status === 'done').length;
            const expanded = expandedProjectId === project.id;

            return (
              <div
                key={project.id}
                className={`inst-ops-project-row-wrap${expanded ? ' is-expanded' : ''}`}
              >
                <div
                  className="inst-ops-project-row"
                  onClick={() =>
                    setExpandedProjectId((prev) => (prev === project.id ? null : project.id))
                  }
                >
                  <div className="inst-ops-project-left">
                    <span className="inst-ops-project-icon" aria-hidden="true">
                      <ShellIcon name="folder" className="inst-ops-icon" />
                    </span>
                    <div className="inst-ops-project-copy">
                      <div className="inst-ops-project-title-line">
                        <span className="inst-ops-project-name">{project.name}</span>
                        <span className="inst-ops-code">{project.code}</span>
                      </div>
                      <p className="inst-ops-project-desc" data-tooltip={project.description}>
                        {project.description || '暂无项目简介'}
                      </p>
                    </div>
                  </div>

                  <div
                    className="inst-ops-project-right"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {project.lead_agent_id ? (
                      <button
                        type="button"
                        className="inst-ops-agent-link"
                        onClick={() => onOpenChat(project.lead_agent_id!)}
                      >
                        <span>{project.lead_agent_name || project.lead_agent_id}</span>
                      </button>
                    ) : null}

                    <div className="inst-ops-project-progress-mini">
                      <div className="inst-ops-progress-track" aria-hidden="true">
                        <div
                          className="inst-ops-progress-fill"
                          style={{ width: `${Math.min(100, Math.max(0, project.progress_pct || 0))}%` }}
                        />
                      </div>
                      <span className="inst-ops-num">{project.progress_pct ?? 0}%</span>
                    </div>

                    <span className="inst-ops-project-tasks-count">
                      {doneCount}/{taskCount} 个任务
                    </span>

                    <select
                      aria-label={`修改项目 ${project.name} 状态`}
                      className="inst-ops-inline-select inst-ops-project-status-select"
                      data-tone={st.tone}
                      value={project.status || 'active'}
                      disabled={busy || updatingId === project.id}
                      onChange={(e) => void handleStatusChange(project.id, e.currentTarget.value)}
                    >
                      <option value="active">进行中</option>
                      <option value="paused">已暂停</option>
                      <option value="completed">已完成</option>
                    </select>
                  </div>
                </div>

                {expanded ? (
                  <div className="inst-ops-project-expand">
                    <div className="inst-ops-project-expand-meta">
                      <span>目标节点：{project.target_date || '持续滚动'}</span>
                      <span>更新时间：{formatRelativeTime(project.updated_at)}</span>
                    </div>
                    {linkedTasks.length === 0 ? (
                      <p className="inst-ops-project-expand-empty">
                        该项目下暂无已关联工单，可在「任务工单」中新建并关联本项目。
                      </p>
                    ) : (
                      <ul className="inst-org-recent-task-list">
                        {linkedTasks.map((t) => {
                          const tm = getTaskStatusMeta(t.status);
                          return (
                            <li key={t.id}>
                              <button
                                type="button"
                                className="inst-org-recent-task-row"
                                onClick={() => onOpenTask(t.id)}
                              >
                                <span className="inst-ops-code">{t.code}</span>
                                <span className="inst-org-recent-task-title">{t.title}</span>
                                <Badge tone={tm.tone} size="sm">
                                  {tm.label}
                                </Badge>
                                <span className="inst-ops-audit-time">{t.agent_name}</span>
                              </button>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}

      <GlassModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="新建研究项目"
        size="md"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={creating}
              disabled={busy}
              onClick={() => void handleCreate()}
            >
              创建
            </Button>
          </>
        }
      >
        <form className="inst-org-modal-form" onSubmit={(e) => void handleCreate(e)}>
          <div className="inst-org-form-grid">
            <Field
              label="项目名称"
              required
              error={formError && !name.trim() ? formError : undefined}
              className="inst-org-form-full"
            >
              {(attrs) => (
                <input
                  {...attrs}
                  data-autofocus="true"
                  className="inst-org-input"
                  placeholder="例如：中证红利 PIT 自进化专题"
                  value={name}
                  onChange={(e) => setName(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="牵头研究员">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={leadAgentId}
                  onChange={(e) => setLeadAgentId(e.currentTarget.value)}
                >
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · {a.division}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="目标日期（可选）">
              {(attrs) => (
                <input
                  {...attrs}
                  type="date"
                  className="inst-org-input"
                  value={targetDate}
                  onChange={(e) => setTargetDate(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="对齐研究目标 OKR（可选）" className="inst-org-form-full">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={goalId}
                  onChange={(e) => setGoalId(e.currentTarget.value)}
                >
                  <option value="">暂不关联</option>
                  {goals.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.code} · {g.title}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="研究范围与目标说明" className="inst-org-form-full">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="写明专题核心问题、数据底座与交付标准…"
                  value={description}
                  onChange={(e) => setDescription(e.currentTarget.value)}
                />
              )}
            </Field>
          </div>
          {formError && name.trim() ? (
            <small className="rwb-field-error" role="alert">
              {formError}
            </small>
          ) : null}
        </form>
      </GlassModal>
    </section>
  );
}

/* ── 5. Goals OKR Tree Sub-view ────────────────────────────────────────────── */

function GoalsView({
  goals,
  agents,
  onOpenChat,
  onCreateGoal,
  onUpdateGoal,
  busy,
}: {
  goals: InstituteGoal[];
  agents: InstituteAgent[];
  onOpenChat: (agentId: string) => void;
  onCreateGoal: InstituteOpsViewsProps['onCreateGoal'];
  onUpdateGoal: InstituteOpsViewsProps['onUpdateGoal'];
  busy?: boolean;
}) {
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [parentId, setParentId] = useState('');
  const [ownerAgentId, setOwnerAgentId] = useState(agents[0]?.id || '');
  const [targetMetric, setTargetMetric] = useState('');
  const [progressPct, setProgressPct] = useState('25');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Flatten goals into deterministic parent-child indented list
  const orderedGoals = useMemo(() => {
    const byId = new Map<string, InstituteGoal>();
    goals.forEach((g) => byId.set(g.id, g));
    const childrenMap = new Map<string, InstituteGoal[]>();
    const roots: InstituteGoal[] = [];

    for (const g of goals) {
      if (g.parent_id && g.parent_id !== g.id && byId.has(g.parent_id)) {
        const list = childrenMap.get(g.parent_id) || [];
        list.push(g);
        childrenMap.set(g.parent_id, list);
      } else {
        roots.push(g);
      }
    }

    const out: Array<{ goal: InstituteGoal; depth: number }> = [];
    const seen = new Set<string>();
    const walk = (g: InstituteGoal, depth: number) => {
      if (seen.has(g.id)) return;
      seen.add(g.id);
      out.push({ goal: g, depth });
      for (const child of childrenMap.get(g.id) || []) {
        walk(child, Math.min(depth + 1, 3));
      }
    };
    roots.forEach((r) => walk(r, 0));
    goals.forEach((g) => {
      if (!seen.has(g.id)) walk(g, 0);
    });
    return out;
  }, [goals]);

  const handlePatchGoal = async (goalId: string, patch: UpdateGoalPayload) => {
    setUpdatingId(goalId);
    try {
      await onUpdateGoal(goalId, patch);
    } finally {
      setUpdatingId(null);
    }
  };

  const handleCreate = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!title.trim()) {
      setFormError('请输入目标标题');
      return;
    }
    setFormError(null);
    setCreating(true);
    try {
      const pct = Math.min(100, Math.max(0, Number(progressPct) || 0));
      await onCreateGoal({
        title: title.trim(),
        description: description.trim() || undefined,
        parent_id: parentId || null,
        owner_agent_id: ownerAgentId || undefined,
        target_metric: targetMetric.trim() || undefined,
        progress_pct: pct,
      });
      setTitle('');
      setDescription('');
      setParentId('');
      setTargetMetric('');
      setProgressPct('25');
      setCreateOpen(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '新建目标失败');
    } finally {
      setCreating(false);
    }
  };

  return (
    <section className="inst-ops-view" aria-label="研究目标 OKR">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">研究目标 Goals</h2>
          <p className="inst-ops-subtitle">
            以层级 OKR 对齐研究所长期投研目标、量化达标口径与实时进度。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <Button
            variant="primary"
            size="sm"
            disabled={busy}
            onClick={() => {
              setOwnerAgentId(agents[0]?.id || '');
              setFormError(null);
              setCreateOpen(true);
            }}
          >
            <ShellIcon name="plus" className="inst-ops-icon" />
            <span>新建目标</span>
          </Button>
        </div>
      </header>

      {orderedGoals.length === 0 ? (
        <StateView
          variant="empty"
          title="尚无研究目标"
          icon={<ShellIcon name="milestones" className="ui-icon" />}
          action={
            <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
              新建目标
            </Button>
          }
        >
          设定北极星目标并拆解子目标，让各研究员任务清晰对齐。
        </StateView>
      ) : (
        <div className="inst-ops-goal-tree">
          {orderedGoals.map(({ goal, depth }) => {
            const st = getGoalStatusMeta(goal.status);
            const pct = Math.min(100, Math.max(0, goal.progress_pct || 0));
            const isUpdating = updatingId === goal.id;
            return (
              <article
                key={goal.id}
                className={`inst-ops-goal-card${depth > 0 ? ' is-child' : ''}`}
                data-depth={depth}
              >
                <div className="inst-ops-goal-top">
                  <div className="inst-ops-goal-ident">
                    <span className="inst-ops-code">{goal.code}</span>
                    <h3 className="inst-ops-goal-title">{goal.title}</h3>
                    {goal.target_metric ? (
                      <span className="inst-ops-goal-metric">
                        <ShellIcon name="gauge" className="inst-org-status-icon" />
                        <span>{goal.target_metric}</span>
                      </span>
                    ) : null}
                  </div>

                  <div className="inst-ops-goal-controls">
                    <select
                      aria-label={`修改目标 ${goal.code} 状态`}
                      className="inst-ops-inline-select"
                      data-tone={st.tone}
                      value={goal.status || 'on_track'}
                      disabled={busy || isUpdating}
                      onChange={(e) =>
                        void handlePatchGoal(goal.id, { status: e.currentTarget.value })
                      }
                    >
                      <option value="on_track">正常推进</option>
                      <option value="at_risk">存在风险</option>
                      <option value="achieved">已达成</option>
                      <option value="paused">已暂停</option>
                    </select>
                  </div>
                </div>

                {goal.description ? (
                  <p className="inst-ops-goal-desc">{goal.description}</p>
                ) : null}

                <div className="inst-ops-goal-foot">
                  <div className="inst-ops-goal-progress-wrap">
                    <div className="inst-ops-progress-track" aria-hidden="true">
                      <div className="inst-ops-progress-fill" style={{ width: `${pct}%` }} />
                    </div>
                    <span className="inst-ops-num inst-ops-goal-pct">{pct}%</span>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busy || isUpdating || pct <= 0}
                      aria-label="减少 10% 进度"
                      onClick={() =>
                        void handlePatchGoal(goal.id, { progress_pct: Math.max(0, pct - 10) })
                      }
                    >
                      -10%
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busy || isUpdating || pct >= 100}
                      aria-label="增加 10% 进度"
                      onClick={() =>
                        void handlePatchGoal(goal.id, { progress_pct: Math.min(100, pct + 10) })
                      }
                    >
                      +10%
                    </Button>
                  </div>

                  <div className="inst-ops-goal-meta">
                    {goal.owner_agent_id ? (
                      <button
                        type="button"
                        className="inst-ops-agent-link"
                        onClick={() => onOpenChat(goal.owner_agent_id!)}
                      >
                        <ShellIcon name="user" className="inst-org-status-icon" />
                        <span>{goal.owner_agent_name || goal.owner_agent_id}</span>
                      </button>
                    ) : null}
                    <span className="inst-ops-audit-time">{formatRelativeTime(goal.updated_at)}</span>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <GlassModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="新建研究目标 OKR"
        size="md"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={creating}
              disabled={busy}
              onClick={() => void handleCreate()}
            >
              创建
            </Button>
          </>
        }
      >
        <form className="inst-org-modal-form" onSubmit={(e) => void handleCreate(e)}>
          <div className="inst-org-form-grid">
            <Field
              label="目标标题"
              required
              error={formError && !title.trim() ? formError : undefined}
              className="inst-org-form-full"
            >
              {(attrs) => (
                <input
                  {...attrs}
                  data-autofocus="true"
                  className="inst-org-input"
                  placeholder="例如：建立无未来函数 PIT 全市场宽基择时基线"
                  value={title}
                  onChange={(e) => setTitle(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="父级目标（可选）">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={parentId}
                  onChange={(e) => setParentId(e.currentTarget.value)}
                >
                  <option value="">顶层目标</option>
                  {goals.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.code} · {g.title}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="负责研究员">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={ownerAgentId}
                  onChange={(e) => setOwnerAgentId(e.currentTarget.value)}
                >
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · {a.division}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="量化考核指标 Target Metric">
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：样本外 Sharpe ≥ 1.2 · 最大回撤 ≤ 12%"
                  value={targetMetric}
                  onChange={(e) => setTargetMetric(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="初始进度 (%)">
              {(attrs) => (
                <input
                  {...attrs}
                  type="number"
                  min={0}
                  max={100}
                  className="inst-org-input inst-ops-num"
                  value={progressPct}
                  onChange={(e) => setProgressPct(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="目标说明" className="inst-org-form-full">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="写明关键里程碑与验收标准…"
                  value={description}
                  onChange={(e) => setDescription(e.currentTarget.value)}
                />
              )}
            </Field>
          </div>
          {formError && title.trim() ? (
            <small className="rwb-field-error" role="alert">
              {formError}
            </small>
          ) : null}
        </form>
      </GlassModal>
    </section>
  );
}

/* ── 6. Cases Sub-view (PIT Historical Case Library) ───────────────────────── */

function CasesView({
  cases,
  agents,
  onOpenChat,
  onCreateCase,
  busy,
}: {
  cases: InstituteCase[];
  agents: InstituteAgent[];
  onOpenChat: (agentId: string) => void;
  onCreateCase: InstituteOpsViewsProps['onCreateCase'];
  busy?: boolean;
}) {
  const [verdictFilter, setVerdictFilter] = useState<'all' | 'validated' | 'rejected' | 'observing'>('all');
  const [query, setQuery] = useState('');
  const [createOpen, setCreateOpen] = useState(false);

  const [title, setTitle] = useState('');
  const [eventDate, setEventDate] = useState('');
  const [symbol, setSymbol] = useState('');
  const [marketRegime, setMarketRegime] = useState('');
  const [verdict, setVerdict] = useState<'validated' | 'rejected' | 'observing'>('validated');
  const [agentId, setAgentId] = useState(agents[0]?.id || '');
  const [drillHref, setDrillHref] = useState('');
  const [summary, setSummary] = useState('');
  const [lesson, setLesson] = useState('');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const counts = useMemo(() => {
    const c = { all: cases.length, validated: 0, rejected: 0, observing: 0 };
    for (const item of cases) {
      if (item.verdict === 'validated') c.validated += 1;
      else if (item.verdict === 'rejected') c.rejected += 1;
      else c.observing += 1;
    }
    return c;
  }, [cases]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return cases.filter((item) => {
      if (verdictFilter !== 'all' && item.verdict !== verdictFilter) return false;
      if (!q) return true;
      return (
        String(item.title || '').toLowerCase().includes(q) ||
        String(item.symbol || '').toLowerCase().includes(q) ||
        String(item.market_regime || '').toLowerCase().includes(q) ||
        String(item.summary || '').toLowerCase().includes(q) ||
        String(item.lesson || '').toLowerCase().includes(q)
      );
    });
  }, [cases, verdictFilter, query]);

  const handleCreate = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!title.trim()) {
      setFormError('请输入复盘案例标题');
      return;
    }
    if (!eventDate.trim()) {
      setFormError('请输入历史节点日期');
      return;
    }
    if (!summary.trim()) {
      setFormError('请填写事实复盘摘要');
      return;
    }
    setFormError(null);
    setCreating(true);
    try {
      await onCreateCase({
        title: title.trim(),
        event_date: eventDate.trim(),
        symbol: symbol.trim() || undefined,
        market_regime: marketRegime.trim() || undefined,
        verdict,
        summary: summary.trim(),
        lesson: lesson.trim() || undefined,
        agent_id: agentId || undefined,
        drill_href: drillHref.trim() || undefined,
      });
      setTitle('');
      setEventDate('');
      setSymbol('');
      setMarketRegime('');
      setDrillHref('');
      setSummary('');
      setLesson('');
      setCreateOpen(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '新建复盘案例失败');
    } finally {
      setCreating(false);
    }
  };

  return (
    <section className="inst-ops-view" aria-label="复盘案例库 Cases">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">复盘案例库 Cases</h2>
          <p className="inst-ops-subtitle">
            沉淀真实历史市场拐点与 PIT 策略反证教训，固化机构记忆防止重蹈覆辙。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <Button
            variant="primary"
            size="sm"
            disabled={busy}
            onClick={() => {
              setAgentId(agents[0]?.id || '');
              setFormError(null);
              setCreateOpen(true);
            }}
          >
            <ShellIcon name="plus" className="inst-ops-icon" />
            <span>新建复盘案例</span>
          </Button>
        </div>
      </header>

      <div className="inst-ops-filter-bar">
        <Tabs
          label="按裁决筛选复盘案例"
          gliding
          value={verdictFilter}
          onChange={(v) => setVerdictFilter(v as typeof verdictFilter)}
          items={[
            { value: 'all', label: '全部', badge: counts.all },
            { value: 'validated', label: '已验证', badge: counts.validated },
            { value: 'rejected', label: '已淘汰', badge: counts.rejected },
            { value: 'observing', label: '观察中', badge: counts.observing },
          ]}
        />
        <div className="inst-ops-search-wrap">
          <input
            type="search"
            className="inst-ops-search-input"
            placeholder="搜索拐点标题、标的、市场体制或教训…"
            value={query}
            onChange={(e) => setQuery(e.currentTarget.value)}
          />
        </div>
      </div>

      {filtered.length === 0 ? (
        <StateView
          variant="empty"
          title="暂无匹配的复盘案例"
          icon={<ShellIcon name="book" className="ui-icon" />}
          action={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setVerdictFilter('all');
                setQuery('');
              }}
            >
              重置筛选
            </Button>
          }
        >
          记录真实历史行情拐点与策略验证结论，持续扩充研究所案例库。
        </StateView>
      ) : (
        <div className="inst-ops-case-grid">
          {filtered.map((item) => {
            const vm = getCaseVerdictMeta(item.verdict);
            const safeHref = sanitizeHref(item.drill_href);
            return (
              <article key={item.id} className="inst-ops-case-card">
                <div className="inst-ops-case-top">
                  <div className="inst-ops-case-badges">
                    <span className="inst-ops-code">{item.code}</span>
                    <span className="inst-ops-case-date inst-ops-num">{item.event_date}</span>
                    {item.symbol ? <span className="inst-ops-code">{item.symbol}</span> : null}
                    {item.market_regime ? (
                      <Badge tone="neutral" size="sm">
                        {item.market_regime}
                      </Badge>
                    ) : null}
                  </div>
                  <Badge tone={vm.tone} size="sm">
                    {vm.label}
                  </Badge>
                </div>

                <h3 className="inst-ops-case-title">{item.title}</h3>
                <p className="inst-ops-case-summary">{item.summary}</p>

                {item.lesson ? (
                  <div className="inst-ops-case-lesson">
                    <span className="inst-ops-case-lesson-label">核心教训</span>
                    <p className="inst-ops-case-lesson-text">{item.lesson}</p>
                  </div>
                ) : null}

                <div className="inst-ops-case-foot">
                  {item.agent_id ? (
                    <button
                      type="button"
                      className="inst-ops-agent-link"
                      onClick={() => onOpenChat(item.agent_id!)}
                    >
                      <ShellIcon name="chat" className="inst-ops-icon" />
                      <span>{item.agent_name || item.agent_id}</span>
                    </button>
                  ) : (
                    <span className="inst-ops-code">研究所归档</span>
                  )}

                  {safeHref ? (
                    <a className="inst-ops-link" href={safeHref}>
                      <ShellIcon name="externalLink" className="inst-ops-icon" />
                      <span>穿透复盘标的</span>
                    </a>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      )}

      <GlassModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="新建复盘案例"
        size="md"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={creating}
              disabled={busy}
              onClick={() => void handleCreate()}
            >
              创建
            </Button>
          </>
        }
      >
        <form className="inst-org-modal-form" onSubmit={(e) => void handleCreate(e)}>
          <div className="inst-org-form-grid">
            <Field label="案例标题" required className="inst-org-form-full">
              {(attrs) => (
                <input
                  {...attrs}
                  data-autofocus="true"
                  className="inst-org-input"
                  placeholder="例如：2025-04 关税冲击宽基 ETF 逆势净流入护盘拐点"
                  value={title}
                  onChange={(e) => setTitle(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="事件日期" required>
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：2025-04-08"
                  value={eventDate}
                  onChange={(e) => setEventDate(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="复盘裁决">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={verdict}
                  onChange={(e) =>
                    setVerdict(e.currentTarget.value as 'validated' | 'rejected' | 'observing')
                  }
                >
                  <option value="validated">已验证</option>
                  <option value="rejected">已淘汰</option>
                  <option value="observing">观察中</option>
                </select>
              )}
            </Field>
            <Field label="关联标的（可选）">
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：510300.SH"
                  value={symbol}
                  onChange={(e) => setSymbol(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="市场体制（可选）">
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：流动性冲击 / 存量震荡"
                  value={marketRegime}
                  onChange={(e) => setMarketRegime(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="复盘研究员">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={agentId}
                  onChange={(e) => setAgentId(e.currentTarget.value)}
                >
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="穿透链接（可选）">
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="#/assets?symbol=510300.SH"
                  value={drillHref}
                  onChange={(e) => setDrillHref(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="事实复盘摘要" required className="inst-org-form-full">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="记录当时的宏观背景、资金流/筹码数据与策略实际表现…"
                  value={summary}
                  onChange={(e) => setSummary(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="核心教训与纪律更新" className="inst-org-form-full">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="沉淀可复用的规则边界或过拟合警示…"
                  value={lesson}
                  onChange={(e) => setLesson(e.currentTarget.value)}
                />
              )}
            </Field>
          </div>
          {formError ? (
            <small className="rwb-field-error" role="alert">
              {formError}
            </small>
          ) : null}
        </form>
      </GlassModal>
    </section>
  );
}

/* ── 7. Skills Pool (1:1 Paperclip 2-Col Sidebar + 3-Col Card Grid) ────────── */

function SkillsView({
  skills,
  agents,
  onOpenChat,
  onSaveSkill,
  busy,
}: {
  skills: InstituteSkill[];
  agents: InstituteAgent[];
  onOpenChat: (agentId: string) => void;
  onSaveSkill: InstituteOpsViewsProps['onSaveSkill'];
  busy?: boolean;
}) {
  const [navTab, setNavTab] = useState<'installed' | 'discover' | 'sources' | 'my_skills'>('installed');
  const [sourceFilter, setSourceFilter] = useState<'all' | 'shared' | 'agent_specific'>('all');
  const [sortBy, setSortBy] = useState<'updated' | 'name' | 'usage'>('updated');
  const [query, setQuery] = useState('');
  const [inspectSkill, setInspectSkill] = useState<InstituteSkill | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  // Skill create/upgrade form state
  const [editingSkill, setEditingSkill] = useState<InstituteSkill | null>(null);
  const [skillName, setSkillName] = useState('');
  const [skillScope, setSkillScope] = useState<'shared' | 'agent_specific'>('shared');
  const [skillCategory, setSkillCategory] = useState('投研方法论');
  const [skillDesc, setSkillDesc] = useState('');
  const [ownerIds, setOwnerIds] = useState<string[]>([]);
  const [changeSummary, setChangeSummary] = useState('');
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const agentMap = useMemo(() => {
    const map = new Map<string, InstituteAgent>();
    agents.forEach((a) => map.set(a.id, a));
    return map;
  }, [agents]);

  const usageCountBySkill = useMemo(() => {
    const map = new Map<string, number>();
    for (const a of agents) {
      for (const sid of a.skill_ids || []) {
        map.set(sid, (map.get(sid) || 0) + 1);
      }
    }
    return map;
  }, [agents]);

  const categories = useMemo(() => {
    const map = new Map<string, number>();
    for (const s of skills) {
      const cat = s.category || '投研方法论';
      map.set(cat, (map.get(cat) || 0) + 1);
    }
    return Array.from(map.entries());
  }, [skills]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = skills.filter((s) => {
      if (navTab === 'my_skills' && s.scope !== 'agent_specific') return false;
      if (navTab === 'discover' && s.scope !== 'shared') return false;
      if (sourceFilter !== 'all' && s.scope !== sourceFilter) return false;
      if (!q) return true;
      return (
        String(s.name || '').toLowerCase().includes(q) ||
        String(s.category || '').toLowerCase().includes(q) ||
        String(s.description || '').toLowerCase().includes(q)
      );
    });
    const sorted = [...list];
    if (sortBy === 'name') {
      sorted.sort((a, b) => a.name.localeCompare(b.name, 'zh-Hans-CN'));
    } else if (sortBy === 'usage') {
      sorted.sort(
        (a, b) => (usageCountBySkill.get(b.id) || 0) - (usageCountBySkill.get(a.id) || 0),
      );
    } else {
      sorted.sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')));
    }
    return sorted;
  }, [skills, navTab, sourceFilter, sortBy, query, usageCountBySkill]);

  const openCreateModal = () => {
    setEditingSkill(null);
    setSkillName('');
    setSkillScope(navTab === 'my_skills' ? 'agent_specific' : 'shared');
    setSkillCategory('投研方法论');
    setSkillDesc('');
    setOwnerIds([]);
    setChangeSummary('初始沉淀版本');
    setFormError(null);
    setModalOpen(true);
  };

  const openUpgradeModal = (skill: InstituteSkill) => {
    setInspectSkill(null);
    setEditingSkill(skill);
    setSkillName(skill.name);
    setSkillScope(skill.scope === 'agent_specific' ? 'agent_specific' : 'shared');
    setSkillCategory(skill.category || '投研方法论');
    setSkillDesc(skill.description || '');
    setOwnerIds(Array.isArray(skill.owner_agent_ids) ? [...skill.owner_agent_ids] : []);
    setChangeSummary('');
    setFormError(null);
    setModalOpen(true);
  };

  const handleSubmitSkill = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!skillName.trim()) {
      setFormError('请输入技能名称');
      return;
    }
    if (!skillDesc.trim()) {
      setFormError('请输入技能说明与执行规范');
      return;
    }
    setFormError(null);
    setSaving(true);
    try {
      await onSaveSkill({
        id: editingSkill?.id,
        name: skillName.trim(),
        scope: skillScope,
        category: skillCategory.trim() || '投研方法论',
        description: skillDesc.trim(),
        owner_agent_ids: ownerIds,
        change_summary:
          changeSummary.trim() ||
          (editingSkill ? `升级至 ${bumpNextVersion(editingSkill.version)}` : '初始沉淀版本'),
      });
      setModalOpen(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '保存技能失败');
    } finally {
      setSaving(false);
    }
  };

  const navHeading =
    navTab === 'installed'
      ? '已安装技能 Installed'
      : navTab === 'discover'
        ? '发现公有技能 Discover'
        : navTab === 'sources'
          ? '技能来源与分类 Sources'
          : '我的专属技能 My Skills';

  return (
    <section className="inst-ops-skills-shell" aria-label="研究所技能库">
      {/* Left Paperclip Skills Secondary Nav */}
      <nav className="inst-ops-skills-nav" aria-label="技能库分类导航">
        <div className="inst-org-detail-nav-group">
          <div className="inst-org-detail-nav-heading">SKILLS</div>
          <ul className="inst-org-detail-nav-list">
            <li>
              <button
                type="button"
                className={`inst-org-detail-nav-item${navTab === 'installed' ? ' is-active' : ''}`}
                onClick={() => setNavTab('installed')}
              >
                <ShellIcon name="spark" className="inst-org-btn-icon" />
                <span>已安装 Installed</span>
                <span className="inst-org-detail-nav-count">{skills.length}</span>
              </button>
            </li>
            <li>
              <button
                type="button"
                className={`inst-org-detail-nav-item${navTab === 'discover' ? ' is-active' : ''}`}
                onClick={() => setNavTab('discover')}
              >
                <ShellIcon name="globe" className="inst-org-btn-icon" />
                <span>发现 Discover</span>
              </button>
            </li>
            <li>
              <button
                type="button"
                className={`inst-org-detail-nav-item${navTab === 'sources' ? ' is-active' : ''}`}
                onClick={() => setNavTab('sources')}
              >
                <ShellIcon name="layers" className="inst-org-btn-icon" />
                <span>来源 Sources</span>
                <span className="inst-org-detail-nav-count">{categories.length}</span>
              </button>
            </li>
          </ul>
        </div>

        <div className="inst-org-detail-nav-group">
          <div className="inst-org-detail-nav-heading">AUTHOR</div>
          <ul className="inst-org-detail-nav-list">
            <li>
              <button
                type="button"
                className={`inst-org-detail-nav-item${navTab === 'my_skills' ? ' is-active' : ''}`}
                onClick={() => setNavTab('my_skills')}
              >
                <ShellIcon name="user" className="inst-org-btn-icon" />
                <span>我的技能 My Skills</span>
                <span className="inst-org-detail-nav-count">
                  {skills.filter((s) => s.scope === 'agent_specific').length}
                </span>
              </button>
            </li>
          </ul>
        </div>
      </nav>

      {/* Right Main Area */}
      <div className="inst-ops-skills-main">
        <header className="inst-ops-skills-topbar">
          <h2 className="inst-ops-title">{navHeading}</h2>
          <div className="inst-ops-skills-controls">
            <input
              type="search"
              className="inst-ops-search-input inst-ops-skills-search"
              placeholder="搜索技能名称、分类或说明…"
              value={query}
              onChange={(e) => setQuery(e.currentTarget.value)}
            />
            <select
              aria-label="技能排序"
              className="inst-ops-inline-select"
              value={sortBy}
              onChange={(e) => setSortBy(e.currentTarget.value as typeof sortBy)}
            >
              <option value="updated">Sort: 最近更新</option>
              <option value="usage">Sort: 启用人数</option>
              <option value="name">Sort: 名称</option>
            </select>
            <select
              aria-label="技能来源筛选"
              className="inst-ops-inline-select"
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.currentTarget.value as typeof sourceFilter)}
            >
              <option value="all">Source: 全部</option>
              <option value="shared">Source: 公有技能</option>
              <option value="agent_specific">Source: 专属技能</option>
            </select>
            <Button variant="primary" size="sm" disabled={busy} onClick={openCreateModal}>
              <ShellIcon name="plus" className="inst-ops-icon" />
              <span>新建</span>
            </Button>
          </div>
        </header>

        {navTab === 'sources' ? (
          <div className="inst-ops-skills-sources-grid">
            {categories.map(([cat, count]) => (
              <article key={cat} className="inst-ops-skill-card">
                <div className="inst-ops-skill-card-head">
                  <span className="inst-ops-skill-emblem" data-tone="accent" aria-hidden="true">
                    {getInitialChar(cat)}
                  </span>
                  <div className="inst-ops-skill-card-ident">
                    <h3 className="inst-ops-skill-card-name">{cat}</h3>
                    <span className="inst-ops-skill-card-sub">本地 RWB 投研技能目录</span>
                  </div>
                </div>
                <div className="inst-ops-skill-card-foot">
                  <span className="inst-ops-num">{count} 项技能</span>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setQuery(cat);
                      setNavTab('installed');
                    }}
                  >
                    浏览 →
                  </Button>
                </div>
              </article>
            ))}
          </div>
        ) : filtered.length === 0 ? (
          <StateView
            variant="empty"
            title="暂无匹配的技能"
            icon={<ShellIcon name="spark" className="ui-icon" />}
            action={
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setSourceFilter('all');
                  setQuery('');
                  setNavTab('installed');
                }}
              >
                重置筛选
              </Button>
            }
          >
            点击右上角「新建」沉淀新的投研规范或研究员专属技能。
          </StateView>
        ) : (
          <div className="inst-ops-skills-grid-3">
            {filtered.map((skill, idx) => {
              const tone = SKILL_TONES[idx % SKILL_TONES.length];
              const usedCount =
                usageCountBySkill.get(skill.id) || (skill.owner_agent_ids || []).length;
              return (
                <article
                  key={skill.id}
                  className="inst-ops-skill-card"
                  data-skill-id={skill.id}
                  onClick={() => setInspectSkill(skill)}
                >
                  <div className="inst-ops-skill-card-head">
                    <span className="inst-ops-skill-emblem" data-tone={tone} aria-hidden="true">
                      {getInitialChar(skill.name)}
                    </span>
                    <div className="inst-ops-skill-card-ident">
                      <h3 className="inst-ops-skill-card-name" data-tooltip={skill.name}>
                        {skill.name}
                      </h3>
                      <span className="inst-ops-skill-card-sub">
                        {skill.version || 'v1.0'} · {skill.category || '投研方法论'}
                      </span>
                    </div>
                  </div>

                  <p className="inst-ops-skill-card-desc" data-tooltip={skill.description}>
                    {skill.description}
                  </p>

                  <div className="inst-ops-skill-card-foot">
                    <span className="inst-ops-skill-card-usage">
                      已启用 {usedCount} 位研究员
                    </span>
                    <div className="inst-ops-skill-card-tags">
                      <Badge tone="neutral" size="sm">
                        已安装
                      </Badge>
                      <Badge tone="neutral" size="sm">
                        {skill.scope === 'shared' ? '公有' : '专属'}
                      </Badge>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* Skill Detail & Changelog Modal */}
      <GlassModal
        open={Boolean(inspectSkill)}
        onClose={() => setInspectSkill(null)}
        title={inspectSkill ? `${inspectSkill.name} · ${inspectSkill.version || 'v1.0'}` : '技能详情'}
        size="md"
        footer={
          inspectSkill ? (
            <>
              <Button variant="secondary" size="sm" onClick={() => setInspectSkill(null)}>
                关闭
              </Button>
              <Button
                variant="primary"
                size="sm"
                disabled={busy}
                onClick={() => openUpgradeModal(inspectSkill)}
              >
                <ShellIcon name="spark" className="inst-ops-icon" />
                <span>迭代升级</span>
              </Button>
            </>
          ) : undefined
        }
      >
        {inspectSkill ? (
          <div className="inst-org-modal-form">
            <div className="inst-ops-decision-badges">
              <span className="inst-ops-version-tag">{inspectSkill.version || 'v1.0'}</span>
              <Badge tone="neutral" size="sm">
                {inspectSkill.scope === 'shared' ? '公有技能' : '研究员专属'}
              </Badge>
              {inspectSkill.category ? (
                <Badge tone="neutral" size="sm">
                  {inspectSkill.category}
                </Badge>
              ) : null}
            </div>
            <p className="inst-ops-skill-desc">{inspectSkill.description}</p>

            <div className="inst-ops-owner-chips">
              {(inspectSkill.owner_agent_ids || []).length > 0 ? (
                inspectSkill.owner_agent_ids.map((aid) => {
                  const ag = agentMap.get(aid);
                  return (
                    <button
                      key={aid}
                      type="button"
                      className="inst-ops-owner-chip"
                      onClick={() => {
                        setInspectSkill(null);
                        onOpenChat(aid);
                      }}
                    >
                      <ShellIcon name="user" className="inst-org-status-icon" />
                      <span>{ag ? ag.name : aid}</span>
                    </button>
                  );
                })
              ) : (
                <span className="inst-ops-code">全所公有复用</span>
              )}
            </div>

            <div className="inst-ops-changelog">
              <div className="inst-ops-changelog-head">版本演进历史 Changelog</div>
              <ul className="inst-ops-changelog-list">
                {Array.isArray(inspectSkill.changelog) && inspectSkill.changelog.length > 0 ? (
                  inspectSkill.changelog.map((entry, idx) => (
                    <li
                      key={`${inspectSkill.id}-${entry.version}-${idx}`}
                      className="inst-ops-changelog-item"
                    >
                      <span className="inst-ops-changelog-ver">{entry.version}</span>
                      <span className="inst-ops-changelog-date">{formatTimestamp(entry.date)}</span>
                      <span className="inst-ops-changelog-summary">{entry.summary}</span>
                    </li>
                  ))
                ) : (
                  <li className="inst-ops-changelog-item">
                    <span className="inst-ops-changelog-ver">{inspectSkill.version || 'v1.0'}</span>
                    <span className="inst-ops-changelog-date">
                      {formatTimestamp(inspectSkill.updated_at)}
                    </span>
                    <span className="inst-ops-changelog-summary">初始基线版本</span>
                  </li>
                )}
              </ul>
            </div>
          </div>
        ) : null}
      </GlassModal>

      {/* Skill Create / Upgrade Modal */}
      <GlassModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={
          editingSkill
            ? `迭代升级 Skill · ${editingSkill.version} → ${bumpNextVersion(editingSkill.version)}`
            : '新建 Skill'
        }
        size="md"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={() => setModalOpen(false)}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={saving}
              disabled={busy}
              onClick={() => void handleSubmitSkill()}
            >
              {editingSkill ? '发布' : '创建'}
            </Button>
          </>
        }
      >
        <form
          className="inst-org-modal-form"
          onSubmit={(e) => void handleSubmitSkill(e)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
              e.preventDefault();
              void handleSubmitSkill();
            }
          }}
        >
          <div className="inst-org-form-grid">
            <Field
              label="技能名称"
              required
              error={formError && !skillName.trim() ? formError : undefined}
            >
              {(attrs) => (
                <input
                  {...attrs}
                  data-autofocus="true"
                  className="inst-org-input"
                  placeholder="例如：PIT 防未来函数财务校验"
                  value={skillName}
                  onChange={(e) => setSkillName(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="技能归属">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={skillScope}
                  onChange={(e) =>
                    setSkillScope(e.currentTarget.value as 'shared' | 'agent_specific')
                  }
                >
                  <option value="shared">公有技能（全所共享）</option>
                  <option value="agent_specific">研究员专属技能</option>
                </select>
              )}
            </Field>
            <Field label="技能分类" className="inst-org-form-full">
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：量化回测 / 红队风控 / 行业研究 / 数据治理"
                  value={skillCategory}
                  onChange={(e) => setSkillCategory(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="技能说明与执行规则" required className="inst-org-form-full">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="写明触发条件、数据口径、校验步骤与产出格式…"
                  value={skillDesc}
                  onChange={(e) => setSkillDesc(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field
              label={editingSkill ? '本次迭代变更摘要（写入 Changelog）' : '初始版本说明'}
              className="inst-org-form-full"
            >
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：补充 ETF 净申赎拥挤度阈值并校准回撤口径"
                  value={changeSummary}
                  onChange={(e) => setChangeSummary(e.currentTarget.value)}
                />
              )}
            </Field>
          </div>

          {agents.length > 0 ? (
            <div className="inst-org-section">
              <div className="inst-org-section-head">
                <h4 className="inst-org-section-title">归属 / 同步绑定研究员</h4>
                <span className="inst-org-section-count">已选 {ownerIds.length}</span>
              </div>
              <div className="inst-org-modal-check-grid">
                {agents.map((agent) => {
                  const checked = ownerIds.includes(agent.id);
                  return (
                    <label key={agent.id} className="inst-org-check-item">
                      <span className="inst-org-check-left">
                        <span className="inst-org-check-box">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setOwnerIds((prev) =>
                                prev.includes(agent.id)
                                  ? prev.filter((id) => id !== agent.id)
                                  : [...prev, agent.id],
                              )
                            }
                          />
                          <span className="inst-org-check-core" aria-hidden="true" />
                        </span>
                        <span className="inst-org-check-label" data-tooltip={agent.name}>
                          {agent.name}
                        </span>
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>
          ) : null}

          {formError && skillName.trim() ? (
            <small className="rwb-field-error" role="alert">
              {formError}
            </small>
          ) : null}
        </form>
      </GlassModal>
    </section>
  );
}

/* ── 8. Connectors Sub-view ────────────────────────────────────────────────── */

function ConnectorsView({
  connectors,
  agents,
}: {
  connectors: InstituteConnector[];
  agents: InstituteAgent[];
}) {
  const connectedCount = useMemo(
    () =>
      connectors.filter((c) => {
        const s = String(c.status || '').toLowerCase();
        return s === 'connected' || s === 'ready' || s === 'active' || s === 'online';
      }).length,
    [connectors],
  );
  const pendingCount = connectors.length - connectedCount;

  return (
    <section className="inst-ops-view" aria-label="数据与工具连接">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">数据与工具连接 Connectors</h2>
          <p className="inst-ops-subtitle">
            如实展示本地数据湖、宏观 PIT、F5 标注引擎及外部适配器的真实就绪状态。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <Badge tone="success">已连接 {connectedCount}</Badge>
          <Badge tone="warning">待配置 {pendingCount}</Badge>
        </div>
      </header>

      {pendingCount > 0 ? (
        <StatusBanner tone="info" title="真实连接状态说明">
          当前有 {pendingCount} 项连接尚未配置凭据或外部入口，系统按实展示为“待配置”，绝不伪报可用。
        </StatusBanner>
      ) : null}

      {connectors.length === 0 ? (
        <StateView
          variant="empty"
          title="暂无已登记的连接器"
          icon={<ShellIcon name="plug" className="ui-icon" />}
        >
          请检查本地 DataHub 与 WorkDisk 配置。
        </StateView>
      ) : (
        <div className="inst-ops-connector-grid">
          {connectors.map((conn) => {
            const meta = getConnectorMeta(conn);
            const boundAgents = agents.filter(
              (a) => Array.isArray(a.connector_ids) && a.connector_ids.includes(conn.id),
            );
            return (
              <article key={conn.id} className="inst-ops-connector-card">
                <div className="inst-ops-connector-head">
                  <div className="inst-ops-connector-ident">
                    <span className="inst-ops-connector-icon-box" aria-hidden="true">
                      <ShellIcon name={meta.kindIcon} className="inst-ops-icon" />
                    </span>
                    <div className="inst-org-node-ident">
                      <h3 className="inst-ops-connector-name" data-tooltip={conn.name}>
                        {conn.name}
                      </h3>
                      <span className="inst-ops-connector-kind">{conn.kind || 'Connector'}</span>
                    </div>
                  </div>
                  <span className="inst-org-status-chip" data-tone={meta.tone}>
                    <ShellIcon name={meta.statusIcon} className="inst-org-status-icon" />
                    <span>{meta.statusLabel}</span>
                  </span>
                </div>

                {conn.endpoint_label ? (
                  <div className="inst-ops-connector-endpoint" data-tooltip={conn.endpoint_label}>
                    {conn.endpoint_label}
                  </div>
                ) : null}

                {conn.detail ? <p className="inst-ops-connector-detail">{conn.detail}</p> : null}

                <div className="inst-ops-connector-foot">
                  <span data-tooltip={conn.coverage || '--'}>覆盖：{conn.coverage || '--'}</span>
                  <span className="inst-ops-num">绑定 {boundAgents.length} 位研究员</span>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

/* ── 9. Routines Sub-view ──────────────────────────────────────────────────── */

function RoutinesView({
  routines,
  onOpenChat,
  onToggleRoutine,
  busy,
}: {
  routines: InstituteRoutine[];
  onOpenChat: (agentId: string) => void;
  onToggleRoutine: InstituteOpsViewsProps['onToggleRoutine'];
  busy?: boolean;
}) {
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const enabledCount = useMemo(() => routines.filter((r) => r.enabled).length, [routines]);

  const handleToggle = async (routine: InstituteRoutine, nextEnabled: boolean) => {
    setTogglingId(routine.id);
    try {
      await onToggleRoutine(routine.id, nextEnabled);
    } finally {
      setTogglingId(null);
    }
  };

  return (
    <section className="inst-ops-view" aria-label="定时自进化巡检">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">定时自进化 Routines</h2>
          <p className="inst-ops-subtitle">
            管理夜间 PIT 巡检、盘后多维共振扫描与研报因子摄入等例行计划，支持一键启停。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <Badge tone="neutral">
            已启用 {enabledCount} / {routines.length}
          </Badge>
        </div>
      </header>

      {routines.length === 0 ? (
        <StateView
          variant="empty"
          title="暂无定时巡检计划"
          icon={<ShellIcon name="calendarClock" className="ui-icon" />}
        >
          当前尚未登记定时任务。
        </StateView>
      ) : (
        <div className="inst-ops-routine-list">
          {routines.map((routine) => {
            const lastMeta = getVerdictTone(routine.last_status);
            return (
              <article key={routine.id} className="inst-ops-routine-row">
                <div className="inst-ops-routine-main">
                  <div className="inst-ops-routine-top">
                    <h3 className="inst-ops-routine-name">{routine.name}</h3>
                    <span className="inst-ops-routine-schedule">{routine.schedule}</span>
                    {routine.last_status ? (
                      <Badge tone={lastMeta} size="sm">
                        {routine.last_status}
                      </Badge>
                    ) : null}
                  </div>
                  {routine.description ? (
                    <p className="inst-ops-routine-desc">{routine.description}</p>
                  ) : null}
                  <div className="inst-ops-routine-meta">
                    <button
                      type="button"
                      className="inst-ops-agent-link"
                      onClick={() => onOpenChat(routine.agent_id)}
                    >
                      <ShellIcon name="chat" className="inst-ops-icon" />
                      <span>执行研究员：{routine.agent_name || routine.agent_id}</span>
                    </button>
                    <span className="inst-ops-num">
                      上次运行：{formatTimestamp(routine.last_run_at)}
                    </span>
                  </div>
                </div>
                <div className="inst-ops-routine-control">
                  <ToggleSwitch
                    label=""
                    aria-label={`启停定时任务 ${routine.name}`}
                    checked={Boolean(routine.enabled)}
                    disabled={busy || togglingId === routine.id}
                    onChange={(e) => void handleToggle(routine, e.currentTarget.checked)}
                  />
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

/* ── 10. Artifacts Sub-view ────────────────────────────────────────────────── */

function ArtifactsView({
  artifacts,
  onOpenChat,
}: {
  artifacts: InstituteArtifact[];
  onOpenChat: (agentId: string) => void;
}) {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return artifacts;
    return artifacts.filter(
      (a) =>
        String(a.title || '').toLowerCase().includes(q) ||
        String(a.kind || '').toLowerCase().includes(q) ||
        String(a.agent_name || '').toLowerCase().includes(q) ||
        String(a.symbol || '').toLowerCase().includes(q) ||
        String(a.summary || '').toLowerCase().includes(q),
    );
  }, [artifacts, query]);

  return (
    <section className="inst-ops-view" aria-label="研究产物库">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">研究产物 Artifacts</h2>
          <p className="inst-ops-subtitle">
            汇集试点 A/B 实证报告、F5 确定性标注与买方红队审查单，支持一键穿透原工作区。
          </p>
        </div>
        <div className="inst-ops-search-wrap">
          <input
            type="search"
            className="inst-ops-search-input"
            placeholder="搜索产物标题、类型、标的或研究员…"
            value={query}
            onChange={(e) => setQuery(e.currentTarget.value)}
          />
        </div>
      </header>

      {filtered.length === 0 ? (
        <StateView
          variant="empty"
          title="暂无匹配的研究产物"
          icon={<ShellIcon name="document" className="ui-icon" />}
          action={
            query ? (
              <Button variant="secondary" size="sm" onClick={() => setQuery('')}>
                清空搜索
              </Button>
            ) : undefined
          }
        >
          随着研究员执行实证回测与标注，交付物会自动归档于此。
        </StateView>
      ) : (
        <div className="inst-ops-artifact-list">
          {filtered.map((item) => {
            const kindMeta = getArtifactKindMeta(item.kind);
            const verdictTone = getVerdictTone(item.verdict);
            const safeHref = sanitizeHref(item.drill_href);
            return (
              <article key={item.id} className="inst-ops-artifact-row">
                <div className="inst-ops-artifact-main">
                  <div className="inst-ops-artifact-top">
                    <ShellIcon name={kindMeta.icon} className="inst-ops-icon" />
                    <h3 className="inst-ops-artifact-title" data-tooltip={item.title}>
                      {item.title}
                    </h3>
                    <Badge tone="neutral" size="sm">
                      {kindMeta.label}
                    </Badge>
                    {item.symbol ? <span className="inst-ops-code">{item.symbol}</span> : null}
                    {item.verdict ? (
                      <Badge tone={verdictTone} size="sm">
                        {item.verdict}
                      </Badge>
                    ) : null}
                  </div>
                  {item.summary ? (
                    <p className="inst-ops-artifact-summary" data-tooltip={item.summary}>
                      {item.summary}
                    </p>
                  ) : null}
                  <div className="inst-ops-artifact-meta">
                    <button
                      type="button"
                      className="inst-ops-agent-link"
                      onClick={() => onOpenChat(item.agent_id)}
                    >
                      <ShellIcon name="chat" className="inst-ops-icon" />
                      <span>{item.agent_name || item.agent_id}</span>
                    </button>
                    <span className="inst-ops-num">更新于 {formatTimestamp(item.updated_at)}</span>
                  </div>
                </div>
                <div className="inst-ops-artifact-side">
                  {safeHref ? (
                    <a className="inst-ops-link" href={safeHref}>
                      <ShellIcon name="externalLink" className="inst-ops-icon" />
                      <span>穿透查看</span>
                    </a>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}

/* ── 11. Audit Log Sub-view ────────────────────────────────────────────────── */

function AuditView({ auditLogs }: { auditLogs: InstituteAuditLog[] }) {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const sorted = [...auditLogs].sort((a, b) =>
      String(b.created_at || '').localeCompare(String(a.created_at || '')),
    );
    if (!q) return sorted;
    return sorted.filter(
      (log) =>
        String(log.actor || '').toLowerCase().includes(q) ||
        String(log.action || '').toLowerCase().includes(q) ||
        String(log.target || '').toLowerCase().includes(q) ||
        String(log.detail || '').toLowerCase().includes(q),
    );
  }, [auditLogs, query]);

  return (
    <section className="inst-ops-view" aria-label="审计日志">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">审计日志 Audit</h2>
          <p className="inst-ops-subtitle">
            倒序记录研究所内的新建研究员、Skill 迭代升级、决策拍板、任务派发与集成自检流水。
          </p>
        </div>
        <div className="inst-ops-search-wrap">
          <input
            type="search"
            className="inst-ops-search-input"
            placeholder="搜索操作人、动作、目标或详情…"
            value={query}
            onChange={(e) => setQuery(e.currentTarget.value)}
          />
        </div>
      </header>

      {filtered.length === 0 ? (
        <StateView
          variant="empty"
          title="暂无匹配的审计记录"
          icon={<ShellIcon name="history" className="ui-icon" />}
          action={
            query ? (
              <Button variant="secondary" size="sm" onClick={() => setQuery('')}>
                清空搜索
              </Button>
            ) : undefined
          }
        >
          关键操作将按时间倒序自动留痕。
        </StateView>
      ) : (
        <ol className="inst-ops-audit-list">
          {filtered.map((log) => (
            <li key={log.id} className="inst-ops-audit-row">
              <span className="inst-ops-audit-icon-wrap" aria-hidden="true">
                <ShellIcon name={getAuditIcon(log.action)} className="inst-ops-icon" />
              </span>
              <div className="inst-ops-audit-body">
                <div className="inst-ops-audit-headline">
                  <span className="inst-ops-audit-actor">{log.actor || 'system'}</span>
                  <span className="inst-ops-audit-action">{log.action}</span>
                  {log.target ? (
                    <span className="inst-ops-audit-target">{log.target}</span>
                  ) : null}
                </div>
                {log.detail ? <p className="inst-ops-audit-detail">{log.detail}</p> : null}
              </div>
              <span className="inst-ops-audit-time">{formatTimestamp(log.created_at)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/* ── Unified 11-View Dispatcher ────────────────────────────────────────────── */

export function InstituteOpsViews({
  section,
  data,
  onOpenChat,
  onOpenTask,
  onCreateTask,
  onUpdateTask,
  onRunTask,
  onResolveDecision,
  onSaveSkill,
  onToggleRoutine,
  onCreateProject,
  onUpdateProject,
  onCreateGoal,
  onUpdateGoal,
  onCreateCase,
  onRunSmoke,
  smokeRunning = false,
  busy = false,
}: InstituteOpsViewsProps) {
  const agents = data.agents || [];
  const tasks = data.tasks || [];
  const projects = data.projects || [];
  const goals = data.goals || [];
  const cases = data.cases || [];

  switch (section) {
    case 'status':
      return (
        <StatusView
          smokeStatus={data.smoke_status}
          systemStatus={data.system_status}
          recentRuns={data.recent_runs || []}
          onOpenChat={onOpenChat}
          onOpenTask={onOpenTask}
          onRunSmoke={onRunSmoke}
          smokeRunning={smokeRunning}
          busy={busy}
        />
      );
    case 'decisions':
      return (
        <DecisionsView
          decisions={data.decisions || []}
          onOpenChat={onOpenChat}
          onResolveDecision={onResolveDecision}
          busy={busy}
        />
      );
    case 'tasks':
      return (
        <TasksView
          tasks={tasks}
          agents={agents}
          projects={projects}
          goals={goals}
          onOpenChat={onOpenChat}
          onOpenTask={onOpenTask}
          onCreateTask={onCreateTask}
          onUpdateTask={onUpdateTask}
          onRunTask={onRunTask}
          busy={busy}
        />
      );
    case 'projects':
      return (
        <ProjectsView
          projects={projects}
          tasks={tasks}
          agents={agents}
          goals={goals}
          onOpenChat={onOpenChat}
          onOpenTask={onOpenTask}
          onCreateProject={onCreateProject}
          onUpdateProject={onUpdateProject}
          busy={busy}
        />
      );
    case 'goals':
      return (
        <GoalsView
          goals={goals}
          agents={agents}
          onOpenChat={onOpenChat}
          onCreateGoal={onCreateGoal}
          onUpdateGoal={onUpdateGoal}
          busy={busy}
        />
      );
    case 'cases':
      return (
        <CasesView
          cases={cases}
          agents={agents}
          onOpenChat={onOpenChat}
          onCreateCase={onCreateCase}
          busy={busy}
        />
      );
    case 'skills':
      return (
        <SkillsView
          skills={data.skills || []}
          agents={agents}
          onOpenChat={onOpenChat}
          onSaveSkill={onSaveSkill}
          busy={busy}
        />
      );
    case 'connectors':
      return <ConnectorsView connectors={data.connectors || []} agents={agents} />;
    case 'routines':
      return (
        <RoutinesView
          routines={data.routines || []}
          onOpenChat={onOpenChat}
          onToggleRoutine={onToggleRoutine}
          busy={busy}
        />
      );
    case 'artifacts':
      return <ArtifactsView artifacts={data.artifacts || []} onOpenChat={onOpenChat} />;
    case 'audit':
      return <AuditView auditLogs={data.audit_logs || []} />;
    default:
      return null;
  }
}
