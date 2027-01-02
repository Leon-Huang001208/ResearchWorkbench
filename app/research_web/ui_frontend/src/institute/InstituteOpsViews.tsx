import React, { useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  StateView,
  StatusBanner,
  Tabs,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import '../styles/vibe-institute-org.css';
import type {
  CreateTaskPayload,
  InstituteAgent,
  InstituteArtifact,
  InstituteAuditLog,
  InstituteConnector,
  InstituteDecision,
  InstituteRoutine,
  InstituteSkill,
  InstituteTask,
  InstituteWorkspacePayload,
  SaveSkillPayload,
  UpdateTaskPayload,
} from './types';

export type InstituteOpsSection =
  | 'tasks'
  | 'decisions'
  | 'skills'
  | 'connectors'
  | 'routines'
  | 'artifacts'
  | 'audit';

export interface InstituteOpsViewsProps {
  section: InstituteOpsSection;
  data: InstituteWorkspacePayload;
  onOpenChat: (agentId: string) => void;
  onCreateTask: (payload: CreateTaskPayload) => Promise<void>;
  onUpdateTask: (taskId: string, payload: UpdateTaskPayload) => Promise<void>;
  onResolveDecision: (
    decisionId: string,
    decision: 'approve' | 'revise' | 'reject',
    note?: string,
  ) => Promise<void>;
  onSaveSkill: (payload: SaveSkillPayload) => Promise<void>;
  onToggleRoutine: (routineId: string, enabled: boolean) => Promise<void>;
  busy?: boolean;
}

function formatTimestamp(raw?: string | null): string {
  if (!raw) return '--';
  const str = String(raw).trim();
  if (!str) return '--';
  const normalized = str.replace('T', ' ').replace(/\.\d+Z?$/, '').replace(/Z$/, '');
  return normalized.length > 16 ? normalized.slice(0, 16) : normalized;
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

function getPriorityMeta(priority: string): { label: string; tone: 'danger' | 'warning' | 'neutral' } {
  const p = String(priority || '').toLowerCase();
  if (p === 'high' || p === 'urgent') return { label: '高', tone: 'danger' };
  if (p === 'medium' || p === 'normal') return { label: '中', tone: 'warning' };
  return { label: '低', tone: 'neutral' };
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
  return 'history';
}

function bumpNextVersion(version?: string): string {
  const raw = String(version || 'v1.0').trim();
  const match = raw.match(/^v?(\d+)\.(\d+)$/i);
  if (!match) return 'v1.1';
  return `v${match[1]}.${Number(match[2]) + 1}`;
}

/* ── 1. Decisions Sub-view ─────────────────────────────────────────────────── */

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
  const [statusFilter, setStatusFilter] = useState<'all' | 'pending' | 'approved' | 'revised' | 'rejected'>('all');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [submittingKey, setSubmittingKey] = useState<string | null>(null);

  const counts = useMemo(() => {
    let pending = 0;
    let approved = 0;
    let revised = 0;
    let rejected = 0;
    for (const d of decisions) {
      const m = getDecisionStatusMeta(d.status);
      if (m.isPending) pending += 1;
      else if (m.tone === 'success') approved += 1;
      else if (m.tone === 'info') revised += 1;
      else if (m.tone === 'danger') rejected += 1;
    }
    return { all: decisions.length, pending, approved, revised, rejected };
  }, [decisions]);

  const filtered = useMemo(() => {
    if (statusFilter === 'all') return decisions;
    return decisions.filter((d) => {
      const m = getDecisionStatusMeta(d.status);
      if (statusFilter === 'pending') return m.isPending;
      if (statusFilter === 'approved') return m.tone === 'success';
      if (statusFilter === 'revised') return m.tone === 'info';
      return m.tone === 'danger';
    });
  }, [decisions, statusFilter]);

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

  return (
    <section className="inst-ops-view" aria-label="待拍板决策">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">待拍板决策</h2>
          <p className="inst-ops-subtitle">
            审阅投研团队与买方红队提交的关键策略、锁仓与因子升级议案，审批记录实时写入审计流水。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <Badge tone={counts.pending > 0 ? 'warning' : 'success'}>
            待拍板 {counts.pending}
          </Badge>
        </div>
      </header>

      <div className="inst-ops-filter-bar">
        <Tabs
          label="决策状态筛选"
          gliding
          value={statusFilter}
          onChange={(v) => setStatusFilter(v as typeof statusFilter)}
          items={[
            { value: 'all', label: '全部', badge: counts.all },
            { value: 'pending', label: '待拍板', badge: counts.pending },
            { value: 'approved', label: '已批准', badge: counts.approved },
            { value: 'revised', label: '退回补证', badge: counts.revised },
            { value: 'rejected', label: '已拒绝', badge: counts.rejected },
          ]}
        />
      </div>

      {filtered.length === 0 ? (
        <StateView
          variant="empty"
          title="当前筛选下暂无决策议案"
          icon={<ShellIcon name="checkCircle" className="ui-icon" />}
          action={
            statusFilter !== 'all' ? (
              <Button variant="secondary" size="sm" onClick={() => setStatusFilter('all')}>
                查看全部
              </Button>
            ) : undefined
          }
        >
          当研究员提交回测实证或红队风控议案时，会在此呈现量化证据供你拍板。
        </StateView>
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

/* ── 2. Tasks Sub-view ─────────────────────────────────────────────────────── */

function TasksView({
  tasks,
  agents,
  onOpenChat,
  onCreateTask,
  onUpdateTask,
  busy,
}: {
  tasks: InstituteTask[];
  agents: InstituteAgent[];
  onOpenChat: (agentId: string) => void;
  onCreateTask: InstituteOpsViewsProps['onCreateTask'];
  onUpdateTask: InstituteOpsViewsProps['onUpdateTask'];
  busy?: boolean;
}) {
  const [statusFilter, setStatusFilter] = useState<'all' | 'in_progress' | 'open' | 'done' | 'blocked'>('all');
  const [query, setQuery] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [updatingTaskId, setUpdatingTaskId] = useState<string | null>(null);

  // Create task modal state
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [agentId, setAgentId] = useState(agents[0]?.id || '');
  const [priority, setPriority] = useState<'high' | 'medium' | 'low'>('medium');
  const [symbol, setSymbol] = useState('');
  const [drillHref, setDrillHref] = useState('');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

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
      if (statusFilter !== 'all' && t.status !== statusFilter) return false;
      if (!q) return true;
      return (
        String(t.code || '').toLowerCase().includes(q) ||
        String(t.title || '').toLowerCase().includes(q) ||
        String(t.agent_name || '').toLowerCase().includes(q) ||
        String(t.symbol || '').toLowerCase().includes(q)
      );
    });
  }, [tasks, statusFilter, query]);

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
        symbol: symbol.trim() || undefined,
        drill_href: drillHref.trim() || undefined,
      });
      setTitle('');
      setDescription('');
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
          <h2 className="inst-ops-title">任务工单</h2>
          <p className="inst-ops-subtitle">
            追踪各组研究员的专题派单、回测验真与跟踪工单，支持行内切状态与一键穿透标的。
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
            <span>新建任务</span>
          </Button>
        </div>
      </header>

      <div className="inst-ops-filter-bar">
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
                <th className="is-num">更新时间</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((task) => {
                const pri = getPriorityMeta(task.priority);
                const statusMeta = getTaskStatusMeta(task.status);
                const safeHref = sanitizeHref(task.drill_href);
                return (
                  <tr key={task.id}>
                    <td>
                      <span className="inst-ops-code">{task.code}</span>
                    </td>
                    <td>
                      <div className="inst-ops-cell-primary">
                        <span className="inst-ops-cell-title" data-tooltip={task.title}>
                          {task.title}
                        </span>
                        {task.description ? (
                          <span className="inst-ops-cell-sub" data-tooltip={task.description}>
                            {task.description}
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td>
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
                    <td>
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
                    <td>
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
                    <td className="is-num">{formatTimestamp(task.updated_at)}</td>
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
            <Field label="任务标题" required error={formError && !title.trim() ? formError : undefined} className="inst-org-form-full">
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

/* ── 3. Skills Pool & Version Changelog Sub-view ───────────────────────────── */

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
  const [scopeFilter, setScopeFilter] = useState<'all' | 'shared' | 'agent_specific'>('all');
  const [query, setQuery] = useState('');
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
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

  const counts = useMemo(() => {
    let shared = 0;
    let specific = 0;
    for (const s of skills) {
      if (s.scope === 'shared') shared += 1;
      else specific += 1;
    }
    return { all: skills.length, shared, agent_specific: specific };
  }, [skills]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return skills.filter((s) => {
      if (scopeFilter !== 'all' && s.scope !== scopeFilter) return false;
      if (!q) return true;
      return (
        String(s.name || '').toLowerCase().includes(q) ||
        String(s.category || '').toLowerCase().includes(q) ||
        String(s.description || '').toLowerCase().includes(q)
      );
    });
  }, [skills, scopeFilter, query]);

  const openCreateModal = () => {
    setEditingSkill(null);
    setSkillName('');
    setSkillScope('shared');
    setSkillCategory('投研方法论');
    setSkillDesc('');
    setOwnerIds([]);
    setChangeSummary('初始沉淀版本');
    setFormError(null);
    setModalOpen(true);
  };

  const openUpgradeModal = (skill: InstituteSkill) => {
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
      if (editingSkill) {
        setExpandedIds((prev) => ({ ...prev, [editingSkill.id]: true }));
      }
      setModalOpen(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '保存技能失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="inst-ops-view" aria-label="研究所技能池">
      <header className="inst-ops-header">
        <div className="inst-ops-header-copy">
          <h2 className="inst-ops-title">技能池与版本演进</h2>
          <p className="inst-ops-subtitle">
            沉淀公有投研规范与研究员专属技能，持续迭代新版本并保留完整 Changelog 演进轨迹。
          </p>
        </div>
        <div className="inst-ops-header-actions">
          <Button variant="primary" size="sm" disabled={busy} onClick={openCreateModal}>
            <ShellIcon name="plus" className="inst-ops-icon" />
            <span>新建 Skill</span>
          </Button>
        </div>
      </header>

      <div className="inst-ops-filter-bar">
        <Tabs
          label="按技能归属筛选"
          gliding
          value={scopeFilter}
          onChange={(v) => setScopeFilter(v as typeof scopeFilter)}
          items={[
            { value: 'all', label: '全部', badge: counts.all },
            { value: 'shared', label: '公有技能', badge: counts.shared },
            { value: 'agent_specific', label: '研究员专属技能', badge: counts.agent_specific },
          ]}
        />
        <div className="inst-ops-search-wrap">
          <input
            type="search"
            className="inst-ops-search-input"
            placeholder="搜索技能名称、分类或描述…"
            value={query}
            onChange={(e) => setQuery(e.currentTarget.value)}
          />
        </div>
      </div>

      {filtered.length === 0 ? (
        <StateView
          variant="empty"
          title="暂无匹配的技能"
          icon={<ShellIcon name="spark" className="ui-icon" />}
          action={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setScopeFilter('all');
                setQuery('');
              }}
            >
              重置筛选
            </Button>
          }
        >
          点击右上角“新建 Skill”沉淀你的最新投研工作流或风控规则。
        </StateView>
      ) : (
        <div className="inst-ops-skill-list">
          {filtered.map((skill) => {
            const changelog = Array.isArray(skill.changelog) ? skill.changelog : [];
            const isExpanded = Boolean(expandedIds[skill.id]);
            const ownerList = Array.isArray(skill.owner_agent_ids) ? skill.owner_agent_ids : [];
            return (
              <article key={skill.id} className="inst-ops-skill-row" data-skill-id={skill.id}>
                <div className="inst-ops-skill-top">
                  <div className="inst-ops-skill-ident">
                    <h3 className="inst-ops-skill-name">{skill.name}</h3>
                    <span className="inst-ops-version-tag">{skill.version || 'v1.0'}</span>
                    <Badge tone="neutral" size="sm">
                      {skill.scope === 'shared' ? '公有技能' : '研究员专属'}
                    </Badge>
                    {skill.category ? (
                      <Badge tone="neutral" size="sm">
                        {skill.category}
                      </Badge>
                    ) : null}
                  </div>
                  <div className="inst-ops-header-actions">
                    <Button
                      variant="ghost"
                      size="sm"
                      pressed={isExpanded}
                      onClick={() =>
                        setExpandedIds((prev) => ({ ...prev, [skill.id]: !prev[skill.id] }))
                      }
                    >
                      <ShellIcon name="history" className="inst-ops-icon" />
                      <span>版本历史 ({Math.max(1, changelog.length)})</span>
                      <ShellIcon
                        name={isExpanded ? 'chevronUp' : 'chevronDown'}
                        className="inst-ops-icon"
                      />
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={busy}
                      onClick={() => openUpgradeModal(skill)}
                    >
                      <ShellIcon name="spark" className="inst-ops-icon" />
                      <span>迭代升级</span>
                    </Button>
                  </div>
                </div>

                <p className="inst-ops-skill-desc">{skill.description}</p>

                <div className="inst-ops-skill-foot">
                  <div className="inst-ops-owner-chips">
                    {ownerList.length > 0 ? (
                      ownerList.map((aid) => {
                        const ag = agentMap.get(aid);
                        return (
                          <button
                            key={aid}
                            type="button"
                            className="inst-ops-owner-chip"
                            onClick={() => onOpenChat(aid)}
                            data-tooltip={`与 ${ag?.name || aid} 对话`}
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
                  <span className="inst-ops-audit-time">
                    更新于 {formatTimestamp(skill.updated_at)}
                  </span>
                </div>

                {isExpanded ? (
                  <div className="inst-ops-changelog" aria-label={`${skill.name} 版本演进历史`}>
                    <div className="inst-ops-changelog-head">版本演进历史 Changelog</div>
                    <ul className="inst-ops-changelog-list">
                      {changelog.length > 0 ? (
                        changelog.map((entry, idx) => (
                          <li
                            key={`${skill.id}-${entry.version}-${idx}`}
                            className="inst-ops-changelog-item"
                          >
                            <span className="inst-ops-changelog-ver">{entry.version}</span>
                            <span className="inst-ops-changelog-date">
                              {formatTimestamp(entry.date)}
                            </span>
                            <span className="inst-ops-changelog-summary">{entry.summary}</span>
                          </li>
                        ))
                      ) : (
                        <li className="inst-ops-changelog-item">
                          <span className="inst-ops-changelog-ver">{skill.version || 'v1.0'}</span>
                          <span className="inst-ops-changelog-date">
                            {formatTimestamp(skill.updated_at)}
                          </span>
                          <span className="inst-ops-changelog-summary">初始基线版本</span>
                        </li>
                      )}
                    </ul>
                  </div>
                ) : null}
              </article>
            );
          })}
        </div>
      )}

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
            <Field label="技能名称" required error={formError && !skillName.trim() ? formError : undefined}>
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

/* ── 4. Connectors Sub-view ────────────────────────────────────────────────── */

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
          <h2 className="inst-ops-title">数据与工具连接</h2>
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

                {conn.detail ? (
                  <p className="inst-ops-connector-detail">{conn.detail}</p>
                ) : null}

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

/* ── 5. Routines Sub-view ──────────────────────────────────────────────────── */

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
          <h2 className="inst-ops-title">定时自进化</h2>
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

/* ── 6. Artifacts Sub-view ─────────────────────────────────────────────────── */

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
          <h2 className="inst-ops-title">研究产物</h2>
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

/* ── 7. Audit Log Sub-view ─────────────────────────────────────────────────── */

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
          <h2 className="inst-ops-title">审计日志</h2>
          <p className="inst-ops-subtitle">
            倒序记录研究所内的新建研究员、Skill 迭代升级、决策拍板与任务派发流水。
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

/* ── Unified Dispatcher ────────────────────────────────────────────────────── */

export function InstituteOpsViews({
  section,
  data,
  onOpenChat,
  onCreateTask,
  onUpdateTask,
  onResolveDecision,
  onSaveSkill,
  onToggleRoutine,
  busy = false,
}: InstituteOpsViewsProps) {
  const agents = data.agents || [];

  switch (section) {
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
          tasks={data.tasks || []}
          agents={agents}
          onOpenChat={onOpenChat}
          onCreateTask={onCreateTask}
          onUpdateTask={onUpdateTask}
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
