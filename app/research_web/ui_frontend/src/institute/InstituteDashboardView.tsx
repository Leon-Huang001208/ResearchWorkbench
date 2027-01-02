import { useMemo } from 'react';
import { Button, RefreshButton } from '../components';
import { ShellIcon } from '../icons';
import {
  agentAvatarInitials,
  formatCnyAmount,
  formatDurationMs,
  formatRelativeTime,
  formatShortDate,
  resolveAvatarToneClass,
  smokeStatusMeta,
  taskStatusMeta,
} from './api';
import type {
  InstituteAgent,
  InstituteRecentAgentRun,
  InstituteSection,
  InstituteTask,
  InstituteWorkspacePayload,
} from './types';

export interface InstituteDashboardViewProps {
  data: InstituteWorkspacePayload;
  refreshing?: boolean;
  smokeRunning?: boolean;
  onRefresh: () => void;
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onNavigateSection: (section: InstituteSection) => void;
  onOpenCreateTask: (presetAgentId?: string) => void;
  onRunSmoke: () => Promise<void>;
}

interface RecentRunCardModel {
  agentId: string;
  agentName: string;
  avatarTone: string;
  taskId: string | null;
  taskCode: string;
  taskTitle: string;
  status: string;
  finishedAt: string | null;
}

export function InstituteDashboardView({
  data,
  refreshing,
  smokeRunning,
  onRefresh,
  onOpenChat,
  onOpenTask,
  onNavigateSection,
  onOpenCreateTask,
  onRunSmoke,
}: InstituteDashboardViewProps) {
  const { dashboard, agents, tasks, audit_logs, recent_runs, smoke_status } = data;
  const { kpis, recent_agent_runs, run_activity_14d, tasks_by_status, success_rate_14d } = dashboard;

  const agentMap = useMemo(() => {
    const map = new Map<string, InstituteAgent>();
    for (const ag of agents) {
      map.set(ag.id, ag);
    }
    return map;
  }, [agents]);

  const taskByCodeMap = useMemo(() => {
    const map = new Map<string, InstituteTask>();
    for (const t of tasks) {
      map.set(t.code, t);
    }
    return map;
  }, [tasks]);

  const recentCards = useMemo<RecentRunCardModel[]>(() => {
    const cards: RecentRunCardModel[] = [];
    const seen = new Set<string>();
    const rawRuns: InstituteRecentAgentRun[] = Array.isArray(recent_agent_runs)
      ? recent_agent_runs
      : [];

    for (const run of rawRuns) {
      if (cards.length >= 4) break;
      const agent = agentMap.get(run.agent_id);
      const taskCode = run.task_code || agent?.recent_task_code || 'RWB-000';
      const matchedTask = taskByCodeMap.get(taskCode);
      seen.add(run.agent_id);
      cards.push({
        agentId: run.agent_id,
        agentName: run.agent_name || agent?.name || run.agent_id,
        avatarTone: agent?.avatar_tone || '',
        taskId: run.task_id || matchedTask?.id || null,
        taskCode,
        taskTitle: run.task_title || agent?.last_run_summary || '等待指派新研究任务',
        status: run.status || agent?.status || 'done',
        finishedAt: run.finished_at || agent?.last_run_at || null,
      });
    }

    if (cards.length < 4) {
      for (const ag of agents) {
        if (cards.length >= 4) break;
        if (seen.has(ag.id)) continue;
        seen.add(ag.id);
        const taskCode = ag.recent_task_code || 'RWB-000';
        const matchedTask = taskByCodeMap.get(taskCode);
        cards.push({
          agentId: ag.id,
          agentName: ag.name,
          avatarTone: ag.avatar_tone,
          taskId: matchedTask?.id || null,
          taskCode,
          taskTitle: ag.last_run_summary || ag.bio || '就绪待命',
          status: ag.status === 'active' ? 'in_progress' : ag.status,
          finishedAt: ag.last_run_at,
        });
      }
    }
    return cards;
  }, [recent_agent_runs, agents, agentMap, taskByCodeMap]);

  const activityDays = useMemo(() => {
    const raw = Array.isArray(run_activity_14d) ? run_activity_14d : [];
    return raw.slice(-14);
  }, [run_activity_14d]);

  const maxRuns = useMemo(() => {
    let peak = 1;
    for (const day of activityDays) {
      const total = Math.max(0, Number(day.runs) || 0);
      if (total > peak) peak = total;
    }
    return peak;
  }, [activityDays]);

  const totalActivityRuns = useMemo(
    () => activityDays.reduce((acc, day) => acc + Math.max(0, Number(day.runs) || 0), 0),
    [activityDays],
  );

  const totalRunsCount = useMemo(() => {
    const explicit = Array.isArray(recent_runs) ? recent_runs.length : 0;
    return Math.max(explicit, totalActivityRuns, recentCards.length);
  }, [recent_runs, totalActivityRuns, recentCards.length]);

  const statusBreakdown = useMemo(() => {
    const src = tasks_by_status || { done: 0, in_progress: 0, open: 0, blocked: 0, cancelled: 0 };
    const items = [
      { key: 'done', label: '已完成', count: Math.max(0, Number(src.done) || 0), icon: 'checkCircle', tone: 'success' },
      { key: 'in_progress', label: '进行中', count: Math.max(0, Number(src.in_progress) || 0), icon: 'activity', tone: 'accent' },
      { key: 'open', label: '待办', count: Math.max(0, Number(src.open) || 0), icon: 'clock', tone: 'info' },
      { key: 'blocked', label: '阻塞', count: Math.max(0, Number(src.blocked) || 0), icon: 'warning', tone: 'warning' },
      { key: 'cancelled', label: '已取消', count: Math.max(0, Number(src.cancelled) || 0), icon: 'errorCircle', tone: 'muted' },
    ] as const;
    const total = items.reduce((sum, item) => sum + item.count, 0);
    return { items, total };
  }, [tasks_by_status]);

  const successChart = useMemo(() => {
    const series = Array.isArray(success_rate_14d?.series) ? success_rate_14d.series.slice(-14) : [];
    const width = 260;
    const height = 76;
    const padX = 6;
    const padTop = 8;
    const padBottom = 8;
    const usableW = width - padX * 2;
    const usableH = height - padTop - padBottom;

    if (series.length === 0) {
      return {
        width,
        height,
        linePath: '',
        areaPath: '',
        points: [] as Array<{ x: number; y: number; date: string; rate: number }>,
        firstDate: '--',
        lastDate: '--',
      };
    }

    const points = series.map((pt, idx) => {
      const ratioX = series.length === 1 ? 0.5 : idx / (series.length - 1);
      const rate = Math.max(0, Math.min(100, Number(pt.rate_pct) || 0));
      const x = Number((padX + ratioX * usableW).toFixed(1));
      const y = Number((padTop + (1 - rate / 100) * usableH).toFixed(1));
      return { x, y, date: pt.date, rate };
    });

    const linePath = points
      .map((pt, idx) => `${idx === 0 ? 'M' : 'L'} ${pt.x} ${pt.y}`)
      .join(' ');
    const baseY = height - padBottom;
    const areaPath = `${linePath} L ${points[points.length - 1].x} ${baseY} L ${points[0].x} ${baseY} Z`;

    return {
      width,
      height,
      linePath,
      areaPath,
      points,
      firstDate: formatShortDate(series[0]?.date),
      lastDate: formatShortDate(series[series.length - 1]?.date),
    };
  }, [success_rate_14d]);

  const recentAudit = useMemo(() => (Array.isArray(audit_logs) ? audit_logs.slice(0, 7) : []), [audit_logs]);
  const recentTasks = useMemo<InstituteTask[]>(
    () => (Array.isArray(tasks) ? tasks.slice(0, 7) : []),
    [tasks],
  );

  const budgetPct =
    kpis.budget_cap_cny > 0
      ? Math.min(100, Math.round((kpis.month_spend_cny / kpis.budget_cap_cny) * 100))
      : 0;

  const smokeMeta = smokeStatusMeta(smoke_status?.status);
  const smokeSummaryText = useMemo(() => {
    if (!smoke_status || smoke_status.status === 'idle' || !smoke_status.ran_at) {
      return '未运行 · 点击右侧按钮执行实检';
    }
    const base = `${smoke_status.passed_count}/${smoke_status.total_count} 项通过 · ${formatDurationMs(smoke_status.duration_ms)}`;
    if (smoke_status.status === 'passed') {
      return `${base} · ${formatRelativeTime(smoke_status.ran_at)}`;
    }
    return `${smokeMeta.label} · ${base}`;
  }, [smoke_status, smokeMeta.label]);

  return (
    <div className="inst-dash">
      {/* Clean single-line executive topbar */}
      <header className="inst-dash-topbar">
        <div className="inst-dash-title-group">
          <h1 className="inst-view-title">DASHBOARD / 总览</h1>
          {data.live_execution_enabled === 0 ? (
            <span className="inst-dash-lock-hint" data-tooltip="只读投研模式，实盘交易指令已锁定">
              <ShellIcon name="lock" className="inst-icon-xs" />
              <span>只读投研</span>
            </span>
          ) : null}
        </div>
        <div className="inst-view-head-actions">
          <RefreshButton loading={refreshing} onClick={onRefresh} size="sm" />
          <Button variant="secondary" size="sm" onClick={() => onNavigateSection('chat')}>
            <ShellIcon name="chat" className="ui-icon" />
            <span>团队对话</span>
          </Button>
          <Button variant="primary" size="sm" onClick={() => onOpenCreateTask()}>
            <ShellIcon name="plus" className="ui-icon" />
            <span>新建任务</span>
          </Button>
        </div>
      </header>

      {/* Row 1: AGENTS recent runs (4 equal-width ultra-clean 3-layer cards) */}
      <section className="inst-dash-section" aria-label="研究员最近运行">
        <div className="inst-section-bar">
          <span className="inst-section-eyebrow">AGENTS</span>
        </div>

        <div className="inst-dash-agents-grid">
          {recentCards.map((card, idx) => {
            const st = taskStatusMeta(card.status);
            return (
              <button
                key={card.agentId}
                type="button"
                className="inst-agent-run-card"
                onClick={() => {
                  if (card.taskId) {
                    onOpenTask(card.taskId);
                  } else {
                    onOpenChat(card.agentId);
                  }
                }}
              >
                <div className="inst-agent-run-top">
                  <span
                    className={`inst-avatar is-xs ${resolveAvatarToneClass(card.avatarTone, idx)}`}
                    aria-hidden="true"
                  >
                    {agentAvatarInitials(card.agentName)}
                  </span>
                  <span className="inst-agent-run-name" data-tooltip={card.agentName}>
                    {card.agentName}
                  </span>
                </div>

                <div className="inst-agent-run-line">
                  <span className={`inst-task-status-icon is-${st.tone}`} aria-hidden="true">
                    <ShellIcon name={st.icon} className="inst-icon-xs" />
                  </span>
                  <span className="inst-agent-run-title" data-tooltip={card.taskTitle}>
                    {card.taskTitle}
                  </span>
                  <span className="inst-code-tag">{card.taskCode}</span>
                </div>

                <div className="inst-agent-run-foot">
                  <span className="inst-meta-time">
                    {st.label} {formatRelativeTime(card.finishedAt)}
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        <div className="inst-dash-runs-more">
          <button
            type="button"
            className="inst-inline-link"
            onClick={() => onNavigateSection('status')}
          >
            <span>查看全部 {totalRunsCount} 次运行记录</span>
            <ShellIcon name="chevronRight" className="inst-icon-xs" />
          </button>
        </div>
      </section>

      {/* Row 2: 4 unified container big-number KPI cards (Paperclip screenshot 3) */}
      <section className="inst-kpi-cards" aria-label="核心运行指标">
        <button
          type="button"
          className="inst-kpi-card"
          onClick={() => onNavigateSection('agents')}
        >
          <div className="inst-kpi-card-top">
            <span className="inst-kpi-value">{kpis.agents_enabled}</span>
            <span className="inst-kpi-card-icon" aria-hidden="true">
              <ShellIcon name="robot" className="inst-icon-sm" />
            </span>
          </div>
          <span className="inst-kpi-label">启用研究员</span>
          <span className="inst-kpi-sub">
            运行 {kpis.agents_running} · 暂停 {kpis.agents_paused} · 异常 {kpis.agents_error}
          </span>
        </button>

        <button
          type="button"
          className="inst-kpi-card"
          onClick={() => onNavigateSection('tasks')}
        >
          <div className="inst-kpi-card-top">
            <span className="inst-kpi-value">{kpis.tasks_in_progress}</span>
            <span className="inst-kpi-card-icon" aria-hidden="true">
              <ShellIcon name="listChecks" className="inst-icon-sm" />
            </span>
          </div>
          <span className="inst-kpi-label">进行中任务</span>
          <span className="inst-kpi-sub">
            待办 {kpis.tasks_open} · 阻塞 {kpis.tasks_blocked}
          </span>
        </button>

        <button
          type="button"
          className="inst-kpi-card"
          onClick={() => onNavigateSection('status')}
        >
          <div className="inst-kpi-card-top">
            <span className="inst-kpi-value">{formatCnyAmount(kpis.month_spend_cny)}</span>
            <span className="inst-kpi-card-icon" aria-hidden="true">
              <ShellIcon name="gauge" className="inst-icon-sm" />
            </span>
          </div>
          <span className="inst-kpi-label">本月算力花费</span>
          <span className="inst-kpi-sub">
            预算上限 {formatCnyAmount(kpis.budget_cap_cny)} · 已用 {budgetPct}%
          </span>
        </button>

        <button
          type="button"
          className={`inst-kpi-card${kpis.pending_approvals > 0 ? ' is-attention' : ''}`}
          onClick={() => onNavigateSection('decisions')}
        >
          <div className="inst-kpi-card-top">
            <span className="inst-kpi-value">{kpis.pending_approvals}</span>
            <span className="inst-kpi-card-icon" aria-hidden="true">
              <ShellIcon name="shield" className="inst-icon-sm" />
            </span>
          </div>
          <span className="inst-kpi-label">待拍板决策</span>
          <span className="inst-kpi-sub">
            {kpis.pending_approvals > 0 ? '待投委会审定推进' : '全部事项已拍板'}
          </span>
        </button>
      </section>

      {/* Row 3: Full-width Integration Smoke clickable bar (Paperclip screenshot 3) */}
      <section className="inst-smoke-bar" aria-label="引擎集成自检">
        <button
          type="button"
          className="inst-smoke-bar-main"
          onClick={() => onNavigateSection('status')}
        >
          <span className={`inst-smoke-icon is-${smokeMeta.tone}`} aria-hidden="true">
            <ShellIcon name="flask" className="inst-icon-sm" />
          </span>
          <span className="inst-smoke-title">PIT 数据与投研引擎集成自检</span>
          <span className={`inst-smoke-status is-${smokeMeta.tone}`} data-tooltip={smokeSummaryText}>
            {smokeSummaryText}
          </span>
        </button>

        <div className="inst-smoke-bar-actions">
          <Button
            variant="secondary"
            size="sm"
            pending={smokeRunning}
            disabled={smokeRunning}
            onClick={() => void onRunSmoke()}
          >
            <ShellIcon
              name={smokeRunning ? 'spinner' : 'play'}
              className={`inst-icon-xs${smokeRunning ? ' is-spin' : ''}`}
            />
            <span>{smokeRunning ? '自检中…' : '立即自检'}</span>
          </Button>
          <button
            type="button"
            className="inst-icon-btn"
            aria-label="查看完整运行状态"
            data-tooltip="前往运行状态页"
            onClick={() => onNavigateSection('status')}
          >
            <ShellIcon name="chevronRight" className="inst-icon-sm" />
          </button>
        </div>
      </section>

      {/* Row 4: 3 x 14-day trend cards */}
      <section className="inst-dash-charts-grid" aria-label="14 天运行趋势">
        <article className="inst-chart-panel">
          <header className="inst-chart-head">
            <h2 className="inst-chart-title">Run Activity / 14 天运行活跃度</h2>
            <span className="inst-chart-kpi">{totalActivityRuns}</span>
          </header>
          <div className="inst-bar-chart" role="img" aria-label="14 天运行活跃度柱状图">
            {activityDays.length === 0 ? (
              <div className="inst-chart-empty">暂无运行记录</div>
            ) : (
              activityDays.map((day) => {
                const runs = Math.max(0, Number(day.runs) || 0);
                const failed = Math.max(0, Number(day.failed) || 0);
                const succeeded = Math.max(0, runs - failed);
                const totalPct = runs > 0 ? Math.max(12, Math.round((runs / maxRuns) * 100)) : 4;
                const failPct = runs > 0 ? Math.round((failed / runs) * totalPct) : 0;
                const okPct = Math.max(0, totalPct - failPct);
                const tip = `${day.date} · 运行 ${runs} 次（成功 ${succeeded} / 失败 ${failed}）`;
                return (
                  <div key={day.date} className="inst-bar-col" data-tooltip={tip}>
                    <div className="inst-bar-track">
                      {failed > 0 ? (
                        <span
                          className="inst-bar-seg is-failed"
                          style={{ height: `${failPct}%` }}
                        />
                      ) : null}
                      <span
                        className={`inst-bar-seg${runs === 0 ? ' is-zero' : ' is-ok'}`}
                        style={{ height: `${okPct}%` }}
                      />
                    </div>
                  </div>
                );
              })
            )}
          </div>
          <footer className="inst-chart-axis">
            <span>{activityDays[0] ? formatShortDate(activityDays[0].date) : '--'}</span>
            <span>
              {activityDays[activityDays.length - 1]
                ? formatShortDate(activityDays[activityDays.length - 1].date)
                : '--'}
            </span>
          </footer>
        </article>

        <article className="inst-chart-panel">
          <header className="inst-chart-head">
            <h2 className="inst-chart-title">Tasks by Status / 任务状态分布</h2>
            <span className="inst-chart-kpi">{statusBreakdown.total}</span>
          </header>

          <div className="inst-status-bar-track" aria-label="任务状态比例条">
            {statusBreakdown.total === 0 ? (
              <span className="inst-status-bar-seg is-empty" style={{ width: '100%' }} />
            ) : (
              statusBreakdown.items.map((item) => {
                if (item.count <= 0) return null;
                const pct = (item.count / statusBreakdown.total) * 100;
                return (
                  <span
                    key={item.key}
                    className={`inst-status-bar-seg is-${item.tone}`}
                    style={{ width: `${pct.toFixed(1)}%` }}
                    data-tooltip={`${item.label}: ${item.count} (${Math.round(pct)}%)`}
                  />
                );
              })
            )}
          </div>

          <ul className="inst-status-legend">
            {statusBreakdown.items.map((item) => {
              const pct =
                statusBreakdown.total > 0
                  ? Math.round((item.count / statusBreakdown.total) * 100)
                  : 0;
              return (
                <li key={item.key} className="inst-status-legend-row">
                  <span className={`inst-status-inline is-${item.tone}`}>
                    <ShellIcon name={item.icon} className="inst-icon-xs" />
                    <span>{item.label}</span>
                  </span>
                  <span className="inst-status-legend-nums">
                    <strong>{item.count}</strong>
                    <span className="inst-muted-pct">{pct}%</span>
                  </span>
                </li>
              );
            })}
          </ul>
        </article>

        <article className="inst-chart-panel">
          <header className="inst-chart-head">
            <h2 className="inst-chart-title">Success Rate / 执行成功率</h2>
            <span className="inst-chart-kpi is-accent">
              {typeof success_rate_14d?.rate_pct === 'number'
                ? `${success_rate_14d.rate_pct.toFixed(1)}%`
                : '--'}
            </span>
          </header>

          <div className="inst-line-chart-wrap">
            {successChart.points.length === 0 ? (
              <div className="inst-chart-empty">暂无成功率趋势</div>
            ) : (
              <svg
                className="inst-line-chart-svg"
                viewBox={`0 0 ${successChart.width} ${successChart.height}`}
                preserveAspectRatio="none"
                role="img"
                aria-label="14 天执行成功率折线图"
              >
                <line
                  x1="6"
                  y1="8"
                  x2={successChart.width - 6}
                  y2="8"
                  className="inst-line-grid"
                />
                <line
                  x1="6"
                  y1={successChart.height / 2}
                  x2={successChart.width - 6}
                  y2={successChart.height / 2}
                  className="inst-line-grid"
                />
                <line
                  x1="6"
                  y1={successChart.height - 8}
                  x2={successChart.width - 6}
                  y2={successChart.height - 8}
                  className="inst-line-grid"
                />
                <path d={successChart.areaPath} className="inst-line-area" />
                <path d={successChart.linePath} className="inst-line-stroke" />
              </svg>
            )}
          </div>

          <footer className="inst-chart-axis">
            <span>{successChart.firstDate}</span>
            <span>
              {success_rate_14d?.succeeded ?? 0}/{success_rate_14d?.total_runs ?? 0}
            </span>
            <span>{successChart.lastDate}</span>
          </footer>
        </article>
      </section>

      {/* Row 5: Bottom 2-column aligned single-line streams */}
      <section className="inst-dash-bottom-grid" aria-label="最近动态与最近任务">
        <article className="inst-stream-panel">
          <header className="inst-section-bar">
            <span className="inst-section-eyebrow">RECENT ACTIVITY / 最近动态</span>
            <button
              type="button"
              className="inst-inline-link"
              onClick={() => onNavigateSection('audit')}
            >
              <span>全部</span>
              <ShellIcon name="chevronRight" className="inst-icon-xs" />
            </button>
          </header>

          {recentAudit.length === 0 ? (
            <div className="inst-stream-empty">暂无最近动态记录</div>
          ) : (
            <ul className="inst-stream-list">
              {recentAudit.map((item, idx) => (
                <li key={item.id || `${item.actor}-${idx}`} className="inst-single-row">
                  <span
                    className={`inst-avatar is-xs ${resolveAvatarToneClass('', idx)}`}
                    aria-hidden="true"
                  >
                    {agentAvatarInitials(item.actor)}
                  </span>
                  <span
                    className="inst-single-row-text"
                    data-tooltip={`${item.actor} ${item.action} ${item.target}${item.detail ? ` — ${item.detail}` : ''}`}
                  >
                    <strong className="inst-activity-actor">{item.actor}</strong>
                    <span className="inst-activity-action"> {item.action} </span>
                    <span className="inst-activity-target">{item.target}</span>
                  </span>
                  <span className="inst-meta-time">{formatRelativeTime(item.created_at)}</span>
                </li>
              ))}
            </ul>
          )}
        </article>

        <article className="inst-stream-panel">
          <header className="inst-section-bar">
            <span className="inst-section-eyebrow">RECENT TASKS / 最近任务</span>
            <button
              type="button"
              className="inst-inline-link"
              onClick={() => onNavigateSection('tasks')}
            >
              <span>全部 ({tasks.length})</span>
              <ShellIcon name="chevronRight" className="inst-icon-xs" />
            </button>
          </header>

          {recentTasks.length === 0 ? (
            <div className="inst-stream-empty">暂无研究工单</div>
          ) : (
            <ul className="inst-stream-list">
              {recentTasks.map((task) => {
                const st = taskStatusMeta(task.status);
                return (
                  <li key={task.id} className="inst-single-row-wrap">
                    <button
                      type="button"
                      className="inst-single-row is-clickable"
                      onClick={() => onOpenTask(task.id)}
                    >
                      <span
                        className={`inst-task-status-icon is-${st.tone}`}
                        data-tooltip={st.label}
                        aria-label={st.label}
                      >
                        <ShellIcon name={st.icon} className="inst-icon-sm" />
                      </span>
                      <span className="inst-single-row-title" data-tooltip={task.title}>
                        {task.title}
                      </span>
                      <span className="inst-code-tag">{task.code}</span>
                      <span className="inst-meta-time">{formatRelativeTime(task.updated_at)}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </article>
      </section>
    </div>
  );
}
