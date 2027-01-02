import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import {
  Button,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
  TightSelect,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import {
  agentAvatarInitials,
  agentStatusMeta,
  createInstituteAgent,
  createInstituteTask,
  fetchInstituteWorkspace,
  normalizeInstituteSection,
  resolveAvatarToneClass,
  resolveInstituteDecision,
  saveInstituteSkill,
  toggleInstituteRoutine,
  updateInstituteAgent,
  updateInstituteTask,
} from './api';
import { InstituteChatView } from './InstituteChatView';
import { InstituteDashboardView } from './InstituteDashboardView';
import { InstituteOpsViews } from './InstituteOpsViews';
import { InstituteOrgView } from './InstituteOrgView';
import type {
  CreateAgentPayload,
  CreateTaskPayload,
  InstituteDecisionAction,
  InstituteOpsSection,
  InstituteSection,
  InstituteWorkspacePayload,
  SaveSkillPayload,
  UpdateAgentPayload,
  UpdateTaskPayload,
} from './types';
import '../styles/vibe-institute-studio.css';

interface HashRouteState {
  section: InstituteSection;
  agentId: string;
}

function parseInstituteHash(): HashRouteState {
  if (typeof window === 'undefined') {
    return { section: 'dashboard', agentId: '' };
  }
  const rawHash = window.location.hash || '';
  const queryIdx = rawHash.indexOf('?');
  if (queryIdx < 0) {
    return { section: 'dashboard', agentId: '' };
  }
  const params = new URLSearchParams(rawHash.slice(queryIdx + 1));
  return {
    section: normalizeInstituteSection(params.get('section')),
    agentId: String(params.get('agent') || '').trim(),
  };
}

function syncInstituteHash(section: InstituteSection, agentId?: string): void {
  if (typeof window === 'undefined') return;
  const currentHash = window.location.hash || '';
  if (currentHash && !currentHash.startsWith('#/institute')) return;
  const params = new URLSearchParams();
  params.set('section', section);
  if (section === 'chat' && agentId) {
    params.set('agent', agentId);
  }
  const nextHash = `#/institute?${params.toString()}`;
  if (window.location.hash !== nextHash) {
    try {
      window.history.replaceState(null, '', nextHash);
    } catch {
      window.location.hash = nextHash;
    }
  }
}

export interface InstituteStudioWorkspaceProps {
  initialSection?: InstituteSection;
  initialAgentId?: string;
}

interface NavEntry {
  id: InstituteSection;
  label: string;
  icon: string;
  badge?: number;
  attention?: boolean;
}

export function InstituteStudioWorkspace({
  initialSection,
  initialAgentId,
}: InstituteStudioWorkspaceProps = {}) {
  const initialRoute = useMemo(() => {
    const fromHash = parseInstituteHash();
    return {
      section: initialSection ? normalizeInstituteSection(initialSection) : fromHash.section,
      agentId: initialAgentId || fromHash.agentId,
    };
  }, [initialSection, initialAgentId]);

  const [section, setSection] = useState<InstituteSection>(initialRoute.section);
  const [selectedAgentId, setSelectedAgentId] = useState<string>(initialRoute.agentId);
  const [workspace, setWorkspace] = useState<InstituteWorkspacePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mutating, setMutating] = useState(false);

  const [navSearch, setNavSearch] = useState('');
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  // Frameless task composer modal state
  const [taskModalOpen, setTaskModalOpen] = useState(false);
  const [taskTitle, setTaskTitle] = useState('');
  const [taskDesc, setTaskDesc] = useState('');
  const [taskAgentId, setTaskAgentId] = useState('');
  const [taskPriority, setTaskPriority] = useState<'high' | 'medium' | 'low'>('medium');
  const [taskSymbol, setTaskSymbol] = useState('');
  const [taskSubmitting, setTaskSubmitting] = useState(false);

  const hasLoadedOnceRef = useRef(false);

  const loadWorkspace = useCallback(async (opts?: { silent?: boolean; signal?: AbortSignal }) => {
    const silent = Boolean(opts?.silent && hasLoadedOnceRef.current);
    if (silent) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const payload = await fetchInstituteWorkspace(opts?.signal);
      if (opts?.signal?.aborted) return;
      hasLoadedOnceRef.current = true;
      setWorkspace(payload);
      setSelectedAgentId((prev) => {
        if (prev && payload.agents.some((a) => a.id === prev)) return prev;
        return payload.agents[0]?.id || '';
      });
    } catch (err) {
      if (opts?.signal?.aborted) return;
      setError(err instanceof Error ? err.message : '加载投研研究所数据失败');
    } finally {
      if (!opts?.signal?.aborted) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadWorkspace({ signal: controller.signal });
    return () => controller.abort();
  }, [loadWorkspace]);

  useEffect(() => {
    const onHashChange = () => {
      const rawHash = window.location.hash || '';
      if (!rawHash.startsWith('#/institute')) return;
      const parsed = parseInstituteHash();
      setSection(parsed.section);
      if (parsed.agentId) {
        setSelectedAgentId(parsed.agentId);
      }
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const navigateToSection = useCallback(
    (nextSection: InstituteSection, nextAgentId?: string) => {
      const resolvedAgent = nextAgentId || selectedAgentId;
      setSection(nextSection);
      if (nextAgentId) setSelectedAgentId(nextAgentId);
      setMobileNavOpen(false);
      syncInstituteHash(nextSection, nextSection === 'chat' ? resolvedAgent : undefined);
    },
    [selectedAgentId],
  );

  const handleOpenChat = useCallback(
    (agentId: string) => {
      setSelectedAgentId(agentId);
      setSection('chat');
      setMobileNavOpen(false);
      syncInstituteHash('chat', agentId);
    },
    [],
  );

  const handleSelectAgentInChat = useCallback((agentId: string) => {
    setSelectedAgentId(agentId);
    syncInstituteHash('chat', agentId);
  }, []);

  const openCreateTaskModal = useCallback(
    (presetAgentId?: string) => {
      const fallbackAgent =
        presetAgentId || selectedAgentId || workspace?.agents[0]?.id || '';
      setTaskTitle('');
      setTaskDesc('');
      setTaskAgentId(fallbackAgent);
      setTaskPriority('medium');
      setTaskSymbol('');
      setTaskModalOpen(true);
    },
    [selectedAgentId, workspace],
  );

  const handleCreateAgent = useCallback(
    async (payload: CreateAgentPayload) => {
      setMutating(true);
      try {
        const res = await createInstituteAgent(payload);
        notifyToast(`已创建研究员「${res.agent.name}」`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '创建研究员失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleUpdateAgent = useCallback(
    async (agentId: string, payload: UpdateAgentPayload) => {
      setMutating(true);
      try {
        const res = await updateInstituteAgent(agentId, payload);
        notifyToast(`已更新「${res.agent.name}」配置`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '更新研究员配置失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleCreateTask = useCallback(
    async (payload: CreateTaskPayload) => {
      setMutating(true);
      try {
        const res = await createInstituteTask(payload);
        notifyToast(`已创建工单 ${res.task.code}`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '创建工单失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleUpdateTask = useCallback(
    async (taskId: string, payload: UpdateTaskPayload) => {
      setMutating(true);
      try {
        await updateInstituteTask(taskId, payload);
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '更新工单状态失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleResolveDecision = useCallback(
    async (decisionId: string, decision: InstituteDecisionAction, note?: string) => {
      setMutating(true);
      try {
        await resolveInstituteDecision(decisionId, { decision, note });
        const verb =
          decision === 'approve' ? '已批准' : decision === 'revise' ? '已退回补证' : '已拒绝';
        notifyToast(`投委会决策${verb}`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '处理决策失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleSaveSkill = useCallback(
    async (payload: SaveSkillPayload) => {
      setMutating(true);
      try {
        const res = await saveInstituteSkill(payload);
        notifyToast(`已保存技能「${res.skill.name}」(${res.skill.version})`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '保存技能失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleToggleRoutine = useCallback(
    async (routineId: string, enabled: boolean) => {
      setMutating(true);
      try {
        const res = await toggleInstituteRoutine(routineId, enabled);
        notifyToast(
          `定时任务「${res.routine.name}」已${res.routine.enabled ? '启用' : '暂停'}`,
          { tone: 'success' },
        );
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '切换定时任务失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleSubmitTaskModal = async () => {
    const cleanTitle = taskTitle.trim();
    const targetAgent = taskAgentId || workspace?.agents[0]?.id || '';
    if (!cleanTitle || !targetAgent || taskSubmitting) return;
    setTaskSubmitting(true);
    try {
      await handleCreateTask({
        title: cleanTitle,
        description: taskDesc.trim() || undefined,
        agent_id: targetAgent,
        priority: taskPriority,
        symbol: taskSymbol.trim() || undefined,
      });
      setTaskModalOpen(false);
    } finally {
      setTaskSubmitting(false);
    }
  };

  const handleComposerKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault();
      void handleSubmitTaskModal();
    }
  };

  const pendingApprovals = workspace?.dashboard?.kpis?.pending_approvals ?? 0;
  const openTasksCount =
    (workspace?.dashboard?.kpis?.tasks_in_progress ?? 0) +
    (workspace?.dashboard?.kpis?.tasks_open ?? 0);

  const primaryNav: NavEntry[] = useMemo(
    () => [
      { id: 'dashboard', label: '总览 Dashboard', icon: 'grid' },
      {
        id: 'decisions',
        label: '待拍板 Decisions',
        icon: 'shield',
        badge: pendingApprovals > 0 ? pendingApprovals : undefined,
        attention: pendingApprovals > 0,
      },
    ],
    [pendingApprovals],
  );

  const workNav: NavEntry[] = useMemo(
    () => [
      { id: 'chat', label: '团队对话 Chat', icon: 'chat' },
      {
        id: 'tasks',
        label: '任务工单 Tasks',
        icon: 'listChecks',
        badge: openTasksCount > 0 ? openTasksCount : undefined,
      },
      { id: 'routines', label: '定时进化 Routines', icon: 'calendarClock' },
      { id: 'artifacts', label: '研究产物 Artifacts', icon: 'document' },
    ],
    [openTasksCount],
  );

  const orgNav: NavEntry[] = useMemo(
    () => [
      {
        id: 'agents',
        label: '组织架构 Agents',
        icon: 'network',
        badge: workspace?.agents?.length || undefined,
      },
      {
        id: 'skills',
        label: '技能池 Skills',
        icon: 'spark',
        badge: workspace?.skills?.length || undefined,
      },
      { id: 'connectors', label: '数据连接 Connectors', icon: 'plug' },
      { id: 'audit', label: '审计日志 Audit', icon: 'history' },
    ],
    [workspace?.agents?.length, workspace?.skills?.length],
  );

  const coreAgentsShortcut = useMemo(
    () => (workspace?.agents ? workspace.agents.slice(0, 5) : []),
    [workspace?.agents],
  );

  const quickSearchHits = useMemo(() => {
    const q = navSearch.trim().toLowerCase();
    if (!q || !workspace) return null;
    const matchedAgents = workspace.agents
      .filter(
        (ag) =>
          ag.name.toLowerCase().includes(q) ||
          ag.role_title.toLowerCase().includes(q) ||
          ag.division.toLowerCase().includes(q),
      )
      .slice(0, 4);
    const matchedTasks = workspace.tasks
      .filter(
        (t) =>
          t.title.toLowerCase().includes(q) ||
          t.code.toLowerCase().includes(q) ||
          (t.symbol && t.symbol.toLowerCase().includes(q)),
      )
      .slice(0, 4);
    return { matchedAgents, matchedTasks };
  }, [navSearch, workspace]);

  const agentSelectOptions = useMemo<Array<readonly [string, string]>>(() => {
    if (!workspace?.agents?.length) return [['', '暂无研究员']];
    return workspace.agents.map((ag) => [ag.id, `${ag.name} · ${ag.division}`] as const);
  }, [workspace?.agents]);

  const priorityOptions: ReadonlyArray<readonly [string, string]> = [
    ['high', '高优先级'],
    ['medium', '中优先级'],
    ['low', '低优先级'],
  ];

  const isOpsSection = (sec: InstituteSection): sec is InstituteOpsSection =>
    sec === 'tasks' ||
    sec === 'decisions' ||
    sec === 'skills' ||
    sec === 'connectors' ||
    sec === 'routines' ||
    sec === 'artifacts' ||
    sec === 'audit';

  const renderNavButton = (item: NavEntry) => {
    const active = section === item.id;
    return (
      <button
        key={item.id}
        type="button"
        className={`inst-nav-item${active ? ' is-active' : ''}`}
        aria-current={active ? 'page' : undefined}
        onClick={() => navigateToSection(item.id)}
      >
        <span className="inst-nav-icon" aria-hidden="true">
          <ShellIcon name={item.icon} className="inst-icon-sm" />
        </span>
        <span className="inst-nav-label">{item.label}</span>
        {item.badge !== undefined ? (
          <span className={`inst-nav-badge${item.attention ? ' is-attention' : ''}`}>
            {item.badge}
          </span>
        ) : null}
      </button>
    );
  };

  return (
    <div
      className={`inst-studio${mobileNavOpen ? ' is-nav-open' : ''}`}
      data-institute-section={section}
    >
      {/* Mobile top toggle bar */}
      <div className="inst-mobile-bar">
        <button
          type="button"
          className="inst-icon-btn"
          aria-label={mobileNavOpen ? '收起研究所导航' : '展开研究所导航'}
          onClick={() => setMobileNavOpen((prev) => !prev)}
        >
          <ShellIcon name="sidebar" className="inst-icon-sm" />
        </button>
        <span className="inst-mobile-title">{workspace?.workspace_name || '投研研究所'}</span>
        <Button variant="primary" size="sm" onClick={() => openCreateTaskModal()}>
          <ShellIcon name="plus" className="inst-icon-xs" />
          <span>新建</span>
        </Button>
      </div>

      {/* Column 1: Dedicated Paperclip-style left navigation sidebar */}
      <aside className="inst-nav" aria-label="投研研究所导航">
        <div className="inst-nav-header">
          <div className="inst-brand-row">
            <span className="inst-brand-mark" aria-hidden="true">
              <ShellIcon name="robot" className="inst-icon-md" />
            </span>
            <div className="inst-brand-copy">
              <span className="inst-brand-name">{workspace?.workspace_name || '投研研究所'}</span>
              <span className="inst-brand-tag">Paperclip 风格多 Agent 协作</span>
            </div>
            <RefreshButton
              iconOnly
              size="sm"
              loading={refreshing}
              onClick={() => void loadWorkspace({ silent: true })}
              aria-label="刷新研究所状态"
            />
          </div>

          <div className="inst-nav-actions">
            <button
              type="button"
              className="inst-new-task-btn"
              onClick={() => openCreateTaskModal()}
            >
              <ShellIcon name="plus" className="inst-icon-sm" />
              <span>新建任务</span>
            </button>

            <div className="inst-search-slot">
              <ShellIcon name="search" className="inst-search-icon" />
              <input
                type="search"
                className="inst-search-input"
                placeholder="快速搜索研究员 / 工单…"
                aria-label="快速搜索研究所"
                value={navSearch}
                onChange={(e) => setNavSearch(e.target.value)}
              />
            </div>
          </div>

          {quickSearchHits ? (
            <div className="inst-quick-hits" role="region" aria-label="快速搜索结果">
              {quickSearchHits.matchedAgents.length === 0 &&
              quickSearchHits.matchedTasks.length === 0 ? (
                <div className="inst-quick-hit-empty">无匹配研究员或工单</div>
              ) : (
                <>
                  {quickSearchHits.matchedAgents.map((ag) => (
                    <button
                      key={ag.id}
                      type="button"
                      className="inst-quick-hit-row"
                      onClick={() => {
                        setNavSearch('');
                        handleOpenChat(ag.id);
                      }}
                    >
                      <ShellIcon name="chat" className="inst-icon-xs" />
                      <span className="inst-quick-hit-text" data-tooltip={`${ag.name} · ${ag.role_title}`}>
                        {ag.name} · {ag.role_title}
                      </span>
                    </button>
                  ))}
                  {quickSearchHits.matchedTasks.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      className="inst-quick-hit-row"
                      onClick={() => {
                        setNavSearch('');
                        navigateToSection('tasks');
                      }}
                    >
                      <ShellIcon name="listChecks" className="inst-icon-xs" />
                      <span className="inst-quick-hit-text" data-tooltip={`${t.code} ${t.title}`}>
                        {t.code} {t.title}
                      </span>
                    </button>
                  ))}
                </>
              )}
            </div>
          ) : null}
        </div>

        <nav className="inst-nav-scroll" aria-label="研究所栏目">
          <div className="inst-nav-group">{primaryNav.map(renderNavButton)}</div>

          <div className="inst-nav-group">
            <div className="inst-nav-group-title">工作 WORK</div>
            {workNav.map(renderNavButton)}
          </div>

          <div className="inst-nav-group">
            <div className="inst-nav-group-title">组织 ORG</div>
            {orgNav.map(renderNavButton)}
          </div>

          <div className="inst-nav-group">
            <div className="inst-nav-group-title">研究员 AGENTS</div>
            {coreAgentsShortcut.map((ag, idx) => {
              const isSelectedChat = section === 'chat' && selectedAgentId === ag.id;
              const st = agentStatusMeta(ag.status);
              return (
                <button
                  key={ag.id}
                  type="button"
                  className={`inst-nav-agent-row${isSelectedChat ? ' is-active' : ''}`}
                  onClick={() => handleOpenChat(ag.id)}
                >
                  <span
                    className={`inst-avatar is-xs ${resolveAvatarToneClass(ag.avatar_tone, idx)}`}
                    aria-hidden="true"
                  >
                    {agentAvatarInitials(ag.name)}
                  </span>
                  <span className="inst-nav-agent-name" data-tooltip={`${ag.name} · ${ag.role_title}`}>
                    {ag.name}
                  </span>
                  <span
                    className={`inst-mate-status is-${st.tone}`}
                    data-tooltip={st.label}
                    aria-label={st.label}
                  >
                    <ShellIcon name={st.icon} className="inst-icon-xs" />
                  </span>
                </button>
              );
            })}
            <button
              type="button"
              className="inst-nav-more-btn"
              onClick={() => navigateToSection('agents')}
            >
              <span>查看全部研究员</span>
              <ShellIcon name="chevronRight" className="inst-icon-xs" />
            </button>
          </div>
        </nav>

        <footer className="inst-nav-foot">
          <ShellIcon name="shield" className="inst-icon-xs" />
          <span className="inst-nav-foot-text">
            {workspace?.live_execution_enabled === 0
              ? '只读投研 · 实盘执行已锁定'
              : '研究所协作空间'}
          </span>
        </footer>
      </aside>

      {/* Main Content Stage */}
      <main className="inst-stage" aria-label="研究所主工作区">
        {error && workspace ? (
          <div className="inst-stage-banner">
            <StatusBanner
              tone="danger"
              actions={
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void loadWorkspace({ silent: true })}
                >
                  重试
                </Button>
              }
            >
              {error}
            </StatusBanner>
          </div>
        ) : null}

        {loading && !workspace ? (
          <div className="inst-stage-padded">
            <StateView variant="loading" layout="split" title="正在加载投研研究所工作台…" />
          </div>
        ) : error && !workspace ? (
          <div className="inst-stage-padded">
            <StateView
              variant="error"
              title="无法加载投研研究所数据"
              action={
                <Button variant="primary" size="sm" onClick={() => void loadWorkspace()}>
                  重新加载
                </Button>
              }
            >
              {error}
            </StateView>
          </div>
        ) : workspace ? (
          section === 'dashboard' ? (
            <div className="inst-stage-scroll">
              <InstituteDashboardView
                data={workspace}
                refreshing={refreshing}
                onRefresh={() => void loadWorkspace({ silent: true })}
                onOpenChat={handleOpenChat}
                onNavigateSection={(sec) => navigateToSection(sec)}
                onOpenCreateTask={openCreateTaskModal}
              />
            </div>
          ) : section === 'chat' ? (
            <InstituteChatView
              agents={workspace.agents}
              tasks={workspace.tasks}
              selectedAgentId={selectedAgentId}
              onSelectAgent={handleSelectAgentInChat}
              onNavigateSection={(sec) => navigateToSection(sec)}
              onOpenCreateTask={openCreateTaskModal}
              onUpdateTask={handleUpdateTask}
              onWorkspaceMutated={() => loadWorkspace({ silent: true })}
              busy={mutating}
            />
          ) : section === 'agents' ? (
            <div className="inst-stage-fill">
              <InstituteOrgView
                agents={workspace.agents}
                skills={workspace.skills}
                connectors={workspace.connectors}
                onOpenChat={handleOpenChat}
                onCreateAgent={handleCreateAgent}
                onUpdateAgent={handleUpdateAgent}
                busy={mutating}
              />
            </div>
          ) : isOpsSection(section) ? (
            <div className="inst-stage-scroll">
              <InstituteOpsViews
                section={section}
                data={workspace}
                onOpenChat={handleOpenChat}
                onCreateTask={handleCreateTask}
                onUpdateTask={handleUpdateTask}
                onResolveDecision={handleResolveDecision}
                onSaveSkill={handleSaveSkill}
                onToggleRoutine={handleToggleRoutine}
                busy={mutating}
              />
            </div>
          ) : null
        ) : null}
      </main>

      {/* Frameless Composer Modal for + 新建任务 (UI_STANDARDS Module 10 standard) */}
      <GlassModal
        title="新建投研工单"
        open={taskModalOpen}
        onClose={() => setTaskModalOpen(false)}
        size="md"
        className="rwb-composer-dialog"
      >
        <div className="rwb-composer" onKeyDown={handleComposerKeyDown}>
          <div className="rwb-composer-canvas">
            <input
              type="text"
              className="rwb-composer-title"
              placeholder="输入研究任务标题，如：复核黄金 ETF 资金流入与实际利率背离"
              aria-label="研究任务标题"
              autoFocus
              value={taskTitle}
              onChange={(e) => setTaskTitle(e.target.value)}
            />
            <textarea
              className="rwb-composer-body"
              placeholder="补充研究目标、证伪条件、期望产出物或红队核查要点…"
              aria-label="任务详细说明"
              rows={4}
              value={taskDesc}
              onChange={(e) => setTaskDesc(e.target.value)}
            />
          </div>

          <div className="inst-composer-meta-row">
            <input
              type="text"
              className="inst-composer-symbol-input"
              placeholder="关联标的（可选，如 510300.SH / 600519.SH）"
              aria-label="关联证券代码"
              value={taskSymbol}
              onChange={(e) => setTaskSymbol(e.target.value)}
            />
          </div>

          <div className="rwb-composer-foot inst-composer-foot">
            <div className="inst-composer-foot-left">
              <TightSelect
                label="指派研究员"
                value={taskAgentId || workspace?.agents[0]?.id || ''}
                options={agentSelectOptions}
                onChange={setTaskAgentId}
              />
              <TightSelect
                label="优先级"
                value={taskPriority}
                options={priorityOptions}
                onChange={(val) =>
                  setTaskPriority(
                    val === 'high' || val === 'low' ? val : 'medium',
                  )
                }
              />
            </div>

            <div className="inst-composer-foot-right">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setTaskModalOpen(false)}
                disabled={taskSubmitting}
              >
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                pending={taskSubmitting}
                disabled={!taskTitle.trim() || taskSubmitting}
                onClick={() => void handleSubmitTaskModal()}
              >
                创建
              </Button>
            </div>
          </div>
        </div>
      </GlassModal>
    </div>
  );
}

export default InstituteStudioWorkspace;
