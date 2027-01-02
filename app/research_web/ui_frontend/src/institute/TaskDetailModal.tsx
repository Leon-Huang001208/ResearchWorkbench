import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassModal, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { SafeMarkdown, sanitizeHref } from '../workspace-utils';
import '../styles/vibe-institute-org.css';
import {
  fetchTaskDetail,
  formatRelativeTime,
  postTaskComment,
  runTaskAgent,
  updateInstituteTask,
} from './api';
import type {
  InstituteAgent,
  InstituteGoal,
  InstituteProject,
  InstituteRun,
  InstituteTask,
  InstituteTaskComment,
  UpdateTaskPayload,
} from './types';

export interface TaskDetailModalProps {
  taskId: string | null;
  open: boolean;
  onClose: () => void;
  agents: InstituteAgent[];
  projects: InstituteProject[];
  goals: InstituteGoal[];
  onTaskMutated: () => Promise<void>;
  onOpenChat: (agentId: string) => void;
}

function getAgentInitials(name?: string | null): string {
  const clean = String(name || '').trim();
  if (!clean) return 'AG';
  if (/[\u4e00-\u9fff]/.test(clean)) return clean.slice(0, 2);
  const parts = clean.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0] || ''}${parts[1][0] || ''}`.toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

function getTaskStatusInfo(status?: string | null): {
  label: string;
  tone: 'success' | 'info' | 'warning' | 'danger' | 'neutral';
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

function getRunStatusInfo(status?: string | null): {
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'info' | 'neutral';
  icon: string;
} {
  const s = String(status || '').toLowerCase();
  if (s === 'succeeded' || s === 'done' || s === 'passed' || s === 'completed') {
    return { label: '成功', tone: 'success', icon: 'checkCircle' };
  }
  if (s === 'running' || s === 'in_progress') {
    return { label: '运行中', tone: 'info', icon: 'activity' };
  }
  if (s === 'failed' || s === 'error') {
    return { label: '失败', tone: 'danger', icon: 'errorCircle' };
  }
  return { label: status || '已记录', tone: 'neutral', icon: 'clock' };
}

function formatEngineLabel(mode?: string | null): string {
  const m = String(mode || '').toLowerCase();
  if (m === 'llm' || m.includes('openai') || m.includes('cloud')) return 'LLM';
  return '本机 PIT';
}

function formatDurationMs(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '--';
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return `${Math.round(ms)}ms`;
}

export function TaskDetailModal({
  taskId,
  open,
  onClose,
  agents,
  projects,
  goals,
  onTaskMutated,
  onOpenChat,
}: TaskDetailModalProps) {
  const [task, setTask] = useState<InstituteTask | null>(null);
  const [comments, setComments] = useState<InstituteTaskComment[]>([]);
  const [runs, setRuns] = useState<InstituteRun[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [savingProp, setSavingProp] = useState<string | null>(null);

  // Comment composer state
  const [commentText, setCommentText] = useState('');
  const [triggerRunOnComment, setTriggerRunOnComment] = useState(false);
  const [postingComment, setPostingComment] = useState(false);
  const streamEndRef = useRef<HTMLDivElement | null>(null);

  const agentById = useMemo(() => {
    const map = new Map<string, InstituteAgent>();
    agents.forEach((a) => map.set(a.id, a));
    return map;
  }, [agents]);

  const runById = useMemo(() => {
    const map = new Map<string, InstituteRun>();
    runs.forEach((r) => map.set(r.id, r));
    return map;
  }, [runs]);

  const loadDetail = useCallback(
    async (targetId: string, silent = false) => {
      if (!silent) {
        setLoading(true);
        setError(null);
      }
      setActionError(null);
      try {
        const res = await fetchTaskDetail(targetId);
        setTask(res.task || null);
        setComments(Array.isArray(res.comments) ? res.comments : []);
        setRuns(Array.isArray(res.runs) ? res.runs : []);
      } catch (err) {
        const msg = err instanceof Error ? err.message : '加载工单详情失败';
        if (!silent) setError(msg);
        else setActionError(msg);
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (!open || !taskId) return;
    let active = true;
    setLoading(true);
    setError(null);
    setActionError(null);
    setCommentText('');
    setTriggerRunOnComment(false);

    fetchTaskDetail(taskId)
      .then((res) => {
        if (!active) return;
        setTask(res.task || null);
        setComments(Array.isArray(res.comments) ? res.comments : []);
        setRuns(Array.isArray(res.runs) ? res.runs : []);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : '加载工单详情失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [open, taskId]);

  const handlePropertyUpdate = async (field: string, payload: UpdateTaskPayload) => {
    if (!task) return;
    setSavingProp(field);
    setActionError(null);
    try {
      const res = await updateInstituteTask(task.id, payload);
      if (res?.task) setTask(res.task);
      await onTaskMutated();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '更新工单属性失败');
    } finally {
      setSavingProp(null);
    }
  };

  const handleRunAgent = async () => {
    if (!task || running) return;
    setRunning(true);
    setActionError(null);
    try {
      const res = await runTaskAgent(task.id);
      if (res?.task) setTask(res.task);
      if (res?.comment) {
        setComments((prev) =>
          prev.some((c) => c.id === res.comment!.id) ? prev : [...prev, res.comment!],
        );
      }
      if (res?.run) {
        setRuns((prev) =>
          prev.some((r) => r.id === res.run!.id) ? prev : [res.run!, ...prev],
        );
      }
      await loadDetail(task.id, true);
      await onTaskMutated();
      window.requestAnimationFrame(() => {
        streamEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '派发研究员执行失败');
    } finally {
      setRunning(false);
    }
  };

  const handleSubmitComment = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!task || postingComment) return;
    const content = commentText.trim();
    if (!content) return;

    setPostingComment(true);
    setActionError(null);
    try {
      const res = await postTaskComment(task.id, {
        content,
        trigger_run: triggerRunOnComment,
      });
      setCommentText('');
      if (res?.task) setTask(res.task);
      const nextComments: InstituteTaskComment[] = [];
      if (res?.comment) nextComments.push(res.comment);
      if (res?.agent_comment) nextComments.push(res.agent_comment);
      if (nextComments.length > 0) {
        setComments((prev) => {
          const seen = new Set(prev.map((c) => c.id));
          const merged = [...prev];
          for (const item of nextComments) {
            if (!seen.has(item.id)) {
              seen.add(item.id);
              merged.push(item);
            }
          }
          return merged;
        });
      }
      if (res?.run) {
        setRuns((prev) =>
          prev.some((r) => r.id === res.run!.id) ? prev : [res.run!, ...prev],
        );
      }
      await loadDetail(task.id, true);
      await onTaskMutated();
      window.requestAnimationFrame(() => {
        streamEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '发表评论失败');
    } finally {
      setPostingComment(false);
    }
  };

  const statusMeta = getTaskStatusInfo(task?.status);
  const safeDrillHref = sanitizeHref(task?.drill_href);
  const modalTitle = task ? `${task.code} · 工单详情` : '工单详情';

  return (
    <GlassModal
      open={open && Boolean(taskId)}
      onClose={onClose}
      title={modalTitle}
      size="lg"
      className="inst-task-detail-modal"
    >
      {loading && !task ? (
        <div className="inst-task-detail-state">
          <StateView variant="loading" layout="detail" title="加载工单详情" />
        </div>
      ) : error && !task ? (
        <div className="inst-task-detail-state">
          <StateView
            variant="error"
            title="无法加载工单详情"
            action={
              taskId ? (
                <Button variant="secondary" size="sm" onClick={() => void loadDetail(taskId)}>
                  重试
                </Button>
              ) : undefined
            }
          >
            {error}
          </StateView>
        </div>
      ) : task ? (
        <div className="inst-task-detail-shell" data-task-id={task.id}>
          {actionError ? (
            <StatusBanner tone="danger" onDismiss={() => setActionError(null)}>
              {actionError}
            </StatusBanner>
          ) : null}

          <div className="inst-task-detail-layout">
            {/* ── Left Main Column (65%) ───────────────────────────── */}
            <div className="inst-task-detail-main">
              <div className="inst-task-detail-topbar">
                <div className="inst-task-detail-ident">
                  <span className="inst-task-detail-code">{task.code}</span>
                  <span className="inst-org-status-chip" data-tone={statusMeta.tone}>
                    <ShellIcon name={statusMeta.icon} className="inst-org-status-icon" />
                    <span>{statusMeta.label}</span>
                  </span>
                </div>

                <div className="inst-task-detail-actions">
                  <Button
                    variant="primary"
                    size="sm"
                    className="inst-task-detail-run-btn"
                    pending={running}
                    disabled={postingComment}
                    data-testid="inst-task-run-agent-btn"
                    onClick={() => void handleRunAgent()}
                  >
                    <ShellIcon
                      name={running ? 'spinner' : 'play'}
                      className={`inst-org-btn-icon${running ? ' inst-task-detail-spin' : ''}`}
                    />
                    <span>{running ? '执行中…' : '立即执行 (Run Agent)'}</span>
                  </Button>
                  {task.agent_id ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        onClose();
                        onOpenChat(task.agent_id);
                      }}
                    >
                      <ShellIcon name="chat" className="inst-org-btn-icon" />
                      <span>与负责人对话</span>
                    </Button>
                  ) : null}
                </div>
              </div>

              <div className="inst-task-detail-hero">
                <h3 className="inst-task-detail-title">{task.title}</h3>
                {task.description ? (
                  <div className="inst-task-detail-desc">
                    <SafeMarkdown content={task.description} />
                  </div>
                ) : (
                  <p className="inst-task-detail-desc-empty">暂无详细任务描述。</p>
                )}
              </div>

              {/* Activity & Comments Stream */}
              <div className="inst-task-detail-stream-section">
                <div className="inst-task-detail-section-head">
                  <h4 className="inst-task-detail-section-title">执行与评论流</h4>
                  <span className="inst-task-detail-count">{comments.length} 条记录</span>
                </div>

                {comments.length === 0 ? (
                  <div className="inst-task-detail-empty-stream">
                    尚无评论或执行产出。点击上方「立即执行」派发研究员，或在下方发表评论。
                  </div>
                ) : (
                  <ol className="inst-task-detail-comments">
                    {comments.map((comment) => {
                      const isAgent = comment.author_type === 'agent';
                      const isSystem = comment.author_type === 'system';
                      const authorAgent = comment.author_id
                        ? agentById.get(comment.author_id)
                        : undefined;
                      const linkedRun = comment.run_id ? runById.get(comment.run_id) : undefined;

                      if (isSystem) {
                        return (
                          <li
                            key={comment.id}
                            className="inst-task-detail-comment is-system"
                          >
                            <ShellIcon name="history" className="inst-org-status-icon" />
                            <span className="inst-task-detail-system-text">
                              {comment.content}
                            </span>
                            <span className="inst-task-detail-time">
                              {formatRelativeTime(comment.created_at)}
                            </span>
                          </li>
                        );
                      }

                      return (
                        <li
                          key={comment.id}
                          className={`inst-task-detail-comment${isAgent ? ' is-agent' : ' is-user'}`}
                        >
                          <div className="inst-task-detail-comment-head">
                            <div className="inst-task-detail-comment-author">
                              <span
                                className="inst-org-avatar inst-task-detail-comment-avatar"
                                data-tone={
                                  isAgent ? authorAgent?.avatar_tone || 'accent' : 'neutral'
                                }
                                aria-hidden="true"
                              >
                                {isAgent
                                  ? getAgentInitials(comment.author_name || authorAgent?.name)
                                  : '我'}
                              </span>
                              <span className="inst-task-detail-author-name">
                                {comment.author_name || (isAgent ? '研究员' : '投资负责人')}
                              </span>
                              {isAgent ? (
                                <Badge tone="neutral" size="sm">
                                  {linkedRun
                                    ? `${formatEngineLabel(linkedRun.engine_mode)} · ${formatDurationMs(linkedRun.duration_ms)}`
                                    : '执行报告'}
                                </Badge>
                              ) : null}
                            </div>
                            <span className="inst-task-detail-time">
                              {formatRelativeTime(comment.created_at)}
                            </span>
                          </div>
                          <div className="inst-task-detail-comment-body">
                            <SafeMarkdown content={comment.content} />
                          </div>
                        </li>
                      );
                    })}
                  </ol>
                )}
                <div ref={streamEndRef} />
              </div>

              {/* Comment Composer */}
              <form
                className="inst-task-detail-composer"
                onSubmit={(e) => void handleSubmitComment(e)}
              >
                <textarea
                  className="inst-task-detail-textarea"
                  placeholder="发表评论、补充研究约束或直接派发指令…（⌘/Ctrl + Enter 发送）"
                  value={commentText}
                  disabled={postingComment}
                  onChange={(e) => setCommentText(e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (
                      (e.metaKey || e.ctrlKey) &&
                      e.key === 'Enter' &&
                      !e.nativeEvent.isComposing
                    ) {
                      e.preventDefault();
                      void handleSubmitComment();
                    }
                  }}
                />
                <div className="inst-task-detail-composer-foot">
                  <label className="inst-task-detail-trigger-check">
                    <span className="inst-org-check-box">
                      <input
                        type="checkbox"
                        checked={triggerRunOnComment}
                        disabled={postingComment}
                        onChange={(e) => setTriggerRunOnComment(e.currentTarget.checked)}
                      />
                      <span className="inst-org-check-core" aria-hidden="true" />
                    </span>
                    <span>评论后立即派发负责人执行</span>
                  </label>

                  <Button
                    variant="primary"
                    size="sm"
                    type="submit"
                    pending={postingComment}
                    disabled={running || !commentText.trim()}
                    data-testid="inst-task-comment-submit"
                  >
                    <ShellIcon name="send" className="inst-org-btn-icon" />
                    <span>{triggerRunOnComment ? '评论并执行' : '发表评论'}</span>
                  </Button>
                </div>
              </form>
            </div>

            {/* ── Right Properties Column (35%) ────────────────────── */}
            <aside className="inst-task-detail-props" aria-label="工单属性与运行记录">
              <div className="inst-task-detail-prop-group">
                <h4 className="inst-task-detail-section-title">属性 Properties</h4>

                <div className="inst-task-detail-prop-row">
                  <label htmlFor="inst-td-status" className="inst-task-detail-prop-label">
                    状态
                  </label>
                  <select
                    id="inst-td-status"
                    className="inst-org-select inst-task-detail-prop-select"
                    value={task.status}
                    disabled={savingProp === 'status' || running}
                    onChange={(e) =>
                      void handlePropertyUpdate('status', {
                        status: e.currentTarget.value as UpdateTaskPayload['status'],
                      })
                    }
                  >
                    <option value="open">待办</option>
                    <option value="in_progress">进行中</option>
                    <option value="done">已完成</option>
                    <option value="blocked">阻塞</option>
                    <option value="cancelled">已取消</option>
                  </select>
                </div>

                <div className="inst-task-detail-prop-row">
                  <label htmlFor="inst-td-priority" className="inst-task-detail-prop-label">
                    优先级
                  </label>
                  <select
                    id="inst-td-priority"
                    className="inst-org-select inst-task-detail-prop-select"
                    value={task.priority || 'medium'}
                    disabled={savingProp === 'priority' || running}
                    onChange={(e) =>
                      void handlePropertyUpdate('priority', {
                        priority: e.currentTarget.value,
                      })
                    }
                  >
                    <option value="high">高</option>
                    <option value="medium">中</option>
                    <option value="low">低</option>
                  </select>
                </div>

                <div className="inst-task-detail-prop-row">
                  <label htmlFor="inst-td-agent" className="inst-task-detail-prop-label">
                    负责人
                  </label>
                  <select
                    id="inst-td-agent"
                    className="inst-org-select inst-task-detail-prop-select"
                    value={task.agent_id || ''}
                    disabled={savingProp === 'agent_id' || running}
                    onChange={(e) =>
                      void handlePropertyUpdate('agent_id', {
                        agent_id: e.currentTarget.value,
                      })
                    }
                  >
                    {agents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name} · {a.division}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="inst-task-detail-prop-row">
                  <label htmlFor="inst-td-project" className="inst-task-detail-prop-label">
                    研究项目
                  </label>
                  <select
                    id="inst-td-project"
                    className="inst-org-select inst-task-detail-prop-select"
                    value={task.project_id || ''}
                    disabled={savingProp === 'project_id' || running}
                    onChange={(e) =>
                      void handlePropertyUpdate('project_id', {
                        project_id: e.currentTarget.value || null,
                      })
                    }
                  >
                    <option value="">未关联项目</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.code} · {p.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="inst-task-detail-prop-row">
                  <label htmlFor="inst-td-goal" className="inst-task-detail-prop-label">
                    研究目标
                  </label>
                  <select
                    id="inst-td-goal"
                    className="inst-org-select inst-task-detail-prop-select"
                    value={task.goal_id || ''}
                    disabled={savingProp === 'goal_id' || running}
                    onChange={(e) =>
                      void handlePropertyUpdate('goal_id', {
                        goal_id: e.currentTarget.value || null,
                      })
                    }
                  >
                    <option value="">未关联目标</option>
                    {goals.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.code} · {g.title}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="inst-task-detail-prop-row">
                  <span className="inst-task-detail-prop-label">关联标的</span>
                  <div className="inst-task-detail-prop-val">
                    {task.symbol ? (
                      <span className="inst-ops-code">{task.symbol}</span>
                    ) : (
                      <span className="inst-task-detail-muted">--</span>
                    )}
                    {safeDrillHref ? (
                      <a className="inst-ops-link" href={safeDrillHref}>
                        <ShellIcon name="externalLink" className="inst-ops-icon" />
                        <span>穿透查看</span>
                      </a>
                    ) : null}
                  </div>
                </div>

                <div className="inst-task-detail-prop-row">
                  <span className="inst-task-detail-prop-label">更新时间</span>
                  <span className="inst-task-detail-prop-meta">
                    {formatRelativeTime(task.updated_at)}
                  </span>
                </div>
              </div>

              <div className="inst-task-detail-runs-group">
                <div className="inst-task-detail-section-head">
                  <h4 className="inst-task-detail-section-title">运行记录 Runs</h4>
                  <span className="inst-task-detail-count">{runs.length}</span>
                </div>

                {runs.length === 0 ? (
                  <p className="inst-task-detail-muted">尚未产生运行记录。</p>
                ) : (
                  <ul className="inst-task-detail-run-list">
                    {runs.map((run) => {
                      const rm = getRunStatusInfo(run.status);
                      return (
                        <li key={run.id} className="inst-task-detail-run-item">
                          <div className="inst-task-detail-run-top">
                            <span className="inst-org-status-chip" data-tone={rm.tone}>
                              <ShellIcon name={rm.icon} className="inst-org-status-icon" />
                              <span>{rm.label}</span>
                            </span>
                            <span className="inst-task-detail-run-engine">
                              {formatEngineLabel(run.engine_mode)}
                            </span>
                            <span className="inst-task-detail-run-dur">
                              {formatDurationMs(run.duration_ms)}
                            </span>
                          </div>
                          {run.summary ? (
                            <p className="inst-task-detail-run-summary" data-tooltip={run.summary}>
                              {run.summary}
                            </p>
                          ) : null}
                          <div className="inst-task-detail-run-foot">
                            <span className="inst-task-detail-run-model" data-tooltip={run.model_label}>
                              {run.model_label || '--'}
                            </span>
                            <span>{formatRelativeTime(run.finished_at || run.started_at)}</span>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </aside>
          </div>
        </div>
      ) : null}
    </GlassModal>
  );
}
