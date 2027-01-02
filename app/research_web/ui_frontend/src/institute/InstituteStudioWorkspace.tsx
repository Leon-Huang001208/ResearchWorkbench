import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react';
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
  createInstituteAgent,
  createInstituteCase,
  createInstituteGoal,
  createInstituteProject,
  createInstituteTask,
  fetchInstituteWorkspace,
  normalizeInstituteSection,
  resolveAvatarToneClass,
  resolveInstituteDecision,
  runInstituteSmoke,
  runTaskAgent,
  saveInstituteSkill,
  toggleInstituteRoutine,
  updateInstituteAgent,
  updateInstituteGoal,
  updateInstituteProject,
  updateInstituteTask,
} from './api';
import { InstituteChatView } from './InstituteChatView';
import { InstituteDashboardView } from './InstituteDashboardView';
import { InstituteOpsViews } from './InstituteOpsViews';
import { InstituteOrgView } from './InstituteOrgView';
import { TaskDetailModal } from './TaskDetailModal';
import type {
  CreateAgentPayload,
  CreateCasePayload,
  CreateGoalPayload,
  CreateProjectPayload,
  CreateTaskPayload,
  InstituteDecisionAction,
  InstituteOpsSection,
  InstituteSection,
  InstituteWorkspacePayload,
  SaveSkillPayload,
  UpdateAgentPayload,
  UpdateGoalPayload,
  UpdateProjectPayload,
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
  if ((section === 'chat' || section === 'agents') && agentId) {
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
  tag?: string;
  attention?: boolean;
}

interface QuickSearchHit {
  key: string;
  kind: 'agent' | 'task' | 'project' | 'skill' | 'case';
  kindLabel: string;
  icon: string;
  title: string;
  subtitle: string;
  code?: string;
  onSelect: () => void;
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
  const [orgInitialAgentId, setOrgInitialAgentId] = useState<string | null>(
    initialRoute.section === 'agents' && initialRoute.agentId ? initialRoute.agentId : null,
  );
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);

  const [workspace, setWorkspace] = useState<InstituteWorkspacePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mutating, setMutating] = useState(false);
  const [smokeRunning, setSmokeRunning] = useState(false);

  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  // Global Institute quick search modal (Cmd+K / Search action row)
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchActiveIdx, setSearchActiveIdx] = useState(0);

  // Paperclip Command Composer Modal for New Task
  const [taskModalOpen, setTaskModalOpen] = useState(false);
  const [taskPrompt, setTaskPrompt] = useState('');
  const [taskProjectId, setTaskProjectId] = useState('');
  const [taskGoalId, setTaskGoalId] = useState('');
  const [taskAgentId, setTaskAgentId] = useState('');
  const [taskPriority, setTaskPriority] = useState<'high' | 'medium' | 'low'>('medium');
  const [taskSymbol, setTaskSymbol] = useState('');
  const [taskRunImmediately, setTaskRunImmediately] = useState(false);
  const [taskExtraOpen, setTaskExtraOpen] = useState(false);
  const [taskSubmitting, setTaskSubmitting] = useState(false);

  const hasLoadedOnceRef = useRef(false);
  const composingTaskRef = useRef(false);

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
        if (parsed.section === 'agents') {
          setOrgInitialAgentId(parsed.agentId);
        }
      }
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  // Global Cmd+K / Ctrl+K shortcut for Institute Quick Search
  useEffect(() => {
    const onGlobalKeyDown = (event: globalThis.KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'k') return;
      if (taskModalOpen || activeTaskId) return;
      const openDialog = document.querySelector('dialog[open]');
      if (openDialog && !searchOpen) return;
      event.preventDefault();
      setSearchOpen((prev) => {
        const next = !prev;
        if (next) {
          setSearchQuery('');
          setSearchActiveIdx(0);
        }
        return next;
      });
    };
    window.addEventListener('keydown', onGlobalKeyDown);
    return () => window.removeEventListener('keydown', onGlobalKeyDown);
  }, [taskModalOpen, activeTaskId, searchOpen]);

  const navigateToSection = useCallback(
    (nextSection: InstituteSection, nextAgentId?: string) => {
      const resolvedAgent = nextAgentId || selectedAgentId;
      setSection(nextSection);
      if (nextAgentId) setSelectedAgentId(nextAgentId);
      if (nextSection !== 'agents') {
        setOrgInitialAgentId(null);
      } else if (!nextAgentId) {
        setOrgInitialAgentId(null);
      }
      setMobileNavOpen(false);
      syncInstituteHash(nextSection, nextSection === 'chat' ? resolvedAgent : undefined);
    },
    [selectedAgentId],
  );

  const handleOpenChat = useCallback((agentId: string) => {
    setSelectedAgentId(agentId);
    setOrgInitialAgentId(null);
    setSection('chat');
    setMobileNavOpen(false);
    syncInstituteHash('chat', agentId);
  }, []);

  const handleOpenAgentDetail = useCallback((agentId: string) => {
    setSelectedAgentId(agentId);
    setOrgInitialAgentId(agentId);
    setSection('agents');
    setMobileNavOpen(false);
    syncInstituteHash('agents', agentId);
  }, []);

  const handleClearInitialAgent = useCallback(() => {
    setOrgInitialAgentId(null);
    syncInstituteHash('agents');
  }, []);

  const handleSelectAgentInChat = useCallback((agentId: string) => {
    setSelectedAgentId(agentId);
    syncInstituteHash('chat', agentId);
  }, []);

  const handleOpenTask = useCallback((taskId: string) => {
    if (!taskId) return;
    setActiveTaskId(taskId);
  }, []);

  const openCreateTaskModal = useCallback(
    (presetAgentId?: string) => {
      const fallbackAgent =
        presetAgentId || selectedAgentId || workspace?.agents[0]?.id || '';
      setTaskPrompt('');
      setTaskProjectId('');
      setTaskGoalId('');
      setTaskAgentId(fallbackAgent);
      setTaskPriority('medium');
      setTaskSymbol('');
      setTaskRunImmediately(false);
      setTaskExtraOpen(false);
      setTaskModalOpen(true);
    },
    [selectedAgentId, workspace],
  );

  const openQuickSearch = useCallback(() => {
    setSearchQuery('');
    setSearchActiveIdx(0);
    setSearchOpen(true);
  }, []);

  // ── Mutation Handlers ──────────────────────────────────────────────────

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

  const handleRunTask = useCallback(
    async (taskId: string) => {
      setMutating(true);
      try {
        const res = await runTaskAgent(taskId);
        notifyToast(
          `工单 ${res.task.code} 执行完成（${res.run.duration_ms}ms）`,
          { tone: 'success' },
        );
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '派发工单执行失败';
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

  const handleCreateProject = useCallback(
    async (payload: CreateProjectPayload) => {
      setMutating(true);
      try {
        const res = await createInstituteProject(payload);
        notifyToast(`已创建研究项目「${res.project.name}」`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '创建研究项目失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleUpdateProject = useCallback(
    async (projectId: string, payload: UpdateProjectPayload) => {
      setMutating(true);
      try {
        await updateInstituteProject(projectId, payload);
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '更新研究项目失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleCreateGoal = useCallback(
    async (payload: CreateGoalPayload) => {
      setMutating(true);
      try {
        const res = await createInstituteGoal(payload);
        notifyToast(`已创建研究目标「${res.goal.title}」`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '创建研究目标失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleUpdateGoal = useCallback(
    async (goalId: string, payload: UpdateGoalPayload) => {
      setMutating(true);
      try {
        await updateInstituteGoal(goalId, payload);
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '更新研究目标失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleCreateCase = useCallback(
    async (payload: CreateCasePayload) => {
      setMutating(true);
      try {
        const res = await createInstituteCase(payload);
        notifyToast(`已沉淀复盘案例「${res.case.title}」`, { tone: 'success' });
        await loadWorkspace({ silent: true });
      } catch (err) {
        const msg = err instanceof Error ? err.message : '创建复盘案例失败';
        notifyToast(msg, { tone: 'error' });
        throw err;
      } finally {
        setMutating(false);
      }
    },
    [loadWorkspace],
  );

  const handleRunSmoke = useCallback(async () => {
    if (smokeRunning) return;
    setSmokeRunning(true);
    try {
      const res = await runInstituteSmoke();
      const s = res.smoke_status;
      setWorkspace((prev) => (prev ? { ...prev, smoke_status: s } : prev));
      const tone = s.status === 'passed' ? 'success' : s.status === 'failed' ? 'error' : 'warning';
      notifyToast(
        `引擎集成自检完成：${s.passed_count}/${s.total_count} 项通过（${s.duration_ms}ms）`,
        { tone },
      );
      await loadWorkspace({ silent: true });
    } catch (err) {
      const msg = err instanceof Error ? err.message : '引擎集成自检失败';
      notifyToast(msg, { tone: 'error' });
    } finally {
      setSmokeRunning(false);
    }
  }, [smokeRunning, loadWorkspace]);

  // ── Command Composer Submit ────────────────────────────────────────────

  const handleSubmitTaskModal = async () => {
    const raw = taskPrompt.trim();
    const targetAgent = taskAgentId || workspace?.agents[0]?.id || '';
    if (!raw || !targetAgent || taskSubmitting) return;

    const lines = raw.split(/\r?\n/);
    const cleanTitle = lines[0].trim();
    const cleanDesc = lines.slice(1).join('\n').trim();
    if (!cleanTitle) return;

    setTaskSubmitting(true);
    try {
      const res = await createInstituteTask({
        title: cleanTitle,
        description: cleanDesc || undefined,
        agent_id: targetAgent,
        priority: taskPriority,
        symbol: taskSymbol.trim() || undefined,
        project_id: taskProjectId || undefined,
        goal_id: taskGoalId || undefined,
      });
      if (taskRunImmediately) {
        notifyToast(`已创建工单 ${res.task.code}，正在派发执行…`, { tone: 'info' });
        try {
          await runTaskAgent(res.task.id);
          notifyToast(`工单 ${res.task.code} 已完成首次执行`, { tone: 'success' });
        } catch (runErr) {
          notifyToast(
            runErr instanceof Error ? runErr.message : '工单已创建，但立即执行失败',
            { tone: 'warning' },
          );
        }
      } else {
        notifyToast(`已创建工单 ${res.task.code}`, { tone: 'success' });
      }
      setTaskModalOpen(false);
      await loadWorkspace({ silent: true });
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '创建工单失败', { tone: 'error' });
    } finally {
      setTaskSubmitting(false);
    }
  };

  const handleComposerKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.nativeEvent.isComposing || composingTaskRef.current) return;
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault();
      void handleSubmitTaskModal();
    }
  };

  // ── Navigation Structure (Paperclip 1:1 14 entries) ────────────────────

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
      { id: 'status', label: '运行状态 Status', icon: 'activity', tag: 'beta' },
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
      { id: 'projects', label: '研究项目 Projects', icon: 'folder' },
      { id: 'routines', label: '定时进化 Routines', icon: 'calendarClock' },
      { id: 'artifacts', label: '研究产物 Artifacts', icon: 'document' },
      { id: 'cases', label: '复盘案例 Cases', icon: 'bookOpen' },
      { id: 'goals', label: '研究目标 Goals', icon: 'milestones' },
    ],
    [openTasksCount],
  );

  const orgNav: NavEntry[] = useMemo(
    () => [
      { id: 'agents', label: '组织架构 Agents', icon: 'network' },
      { id: 'skills', label: '技能池 Skills', icon: 'spark' },
      { id: 'connectors', label: '数据连接 Connectors', icon: 'plug' },
      { id: 'audit', label: '审计日志 Audit', icon: 'history' },
    ],
    [],
  );

  const coreAgentsShortcut = useMemo(
    () => (workspace?.agents ? workspace.agents.slice(0, 4) : []),
    [workspace?.agents],
  );

  // ── Quick Search Hits (Agents / Tasks / Projects / Skills / Cases) ─────

  const quickSearchResults = useMemo<QuickSearchHit[]>(() => {
    if (!workspace) return [];
    const q = searchQuery.trim().toLowerCase();
    const hits: QuickSearchHit[] = [];

    const agentsList = Array.isArray(workspace.agents) ? workspace.agents : [];
    const tasksList = Array.isArray(workspace.tasks) ? workspace.tasks : [];
    const projectsList = Array.isArray(workspace.projects) ? workspace.projects : [];
    const skillsList = Array.isArray(workspace.skills) ? workspace.skills : [];
    const casesList = Array.isArray(workspace.cases) ? workspace.cases : [];

    for (const ag of agentsList) {
      if (
        !q ||
        ag.name.toLowerCase().includes(q) ||
        ag.role_title.toLowerCase().includes(q) ||
        ag.division.toLowerCase().includes(q)
      ) {
        hits.push({
          key: `agent-${ag.id}`,
          kind: 'agent',
          kindLabel: '研究员',
          icon: 'user',
          title: ag.name,
          subtitle: `${ag.division} · ${ag.role_title}`,
          onSelect: () => {
            setSearchOpen(false);
            handleOpenChat(ag.id);
          },
        });
      }
      if (hits.filter((h) => h.kind === 'agent').length >= (q ? 5 : 3)) break;
    }

    for (const t of tasksList) {
      if (
        !q ||
        t.title.toLowerCase().includes(q) ||
        t.code.toLowerCase().includes(q) ||
        t.agent_name.toLowerCase().includes(q) ||
        (t.symbol && t.symbol.toLowerCase().includes(q))
      ) {
        hits.push({
          key: `task-${t.id}`,
          kind: 'task',
          kindLabel: '工单',
          icon: 'listChecks',
          title: t.title,
          subtitle: `${t.agent_name}${t.symbol ? ` · ${t.symbol}` : ''}`,
          code: t.code,
          onSelect: () => {
            setSearchOpen(false);
            handleOpenTask(t.id);
          },
        });
      }
      if (hits.filter((h) => h.kind === 'task').length >= (q ? 6 : 4)) break;
    }

    for (const p of projectsList) {
      if (
        !q ||
        p.name.toLowerCase().includes(q) ||
        p.code.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q)
      ) {
        hits.push({
          key: `project-${p.id}`,
          kind: 'project',
          kindLabel: '项目',
          icon: 'folder',
          title: p.name,
          subtitle: p.description || `${p.lead_agent_name} · ${p.task_count} 个任务`,
          code: p.code,
          onSelect: () => {
            setSearchOpen(false);
            navigateToSection('projects');
          },
        });
      }
      if (hits.filter((h) => h.kind === 'project').length >= (q ? 4 : 2)) break;
    }

    for (const s of skillsList) {
      if (
        !q ||
        s.name.toLowerCase().includes(q) ||
        s.category.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q)
      ) {
        hits.push({
          key: `skill-${s.id}`,
          kind: 'skill',
          kindLabel: '技能',
          icon: 'spark',
          title: s.name,
          subtitle: `${s.category} · ${s.version}`,
          onSelect: () => {
            setSearchOpen(false);
            navigateToSection('skills');
          },
        });
      }
      if (hits.filter((h) => h.kind === 'skill').length >= (q ? 4 : 2)) break;
    }

    for (const c of casesList) {
      if (
        !q ||
        c.title.toLowerCase().includes(q) ||
        c.code.toLowerCase().includes(q) ||
        (c.symbol && c.symbol.toLowerCase().includes(q)) ||
        c.market_regime.toLowerCase().includes(q)
      ) {
        hits.push({
          key: `case-${c.id}`,
          kind: 'case',
          kindLabel: '案例',
          icon: 'bookOpen',
          title: c.title,
          subtitle: `${c.event_date}${c.symbol ? ` · ${c.symbol}` : ''} · ${c.market_regime}`,
          code: c.code,
          onSelect: () => {
            setSearchOpen(false);
            navigateToSection('cases');
          },
        });
      }
      if (hits.filter((h) => h.kind === 'case').length >= (q ? 4 : 2)) break;
    }

    return hits;
  }, [workspace, searchQuery, handleOpenChat, handleOpenTask, navigateToSection]);

  useEffect(() => {
    setSearchActiveIdx(0);
  }, [searchQuery, searchOpen]);

  const handleSearchKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return;
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setSearchActiveIdx((prev) =>
        quickSearchResults.length > 0 ? (prev + 1) % quickSearchResults.length : 0,
      );
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setSearchActiveIdx((prev) =>
        quickSearchResults.length > 0
          ? (prev - 1 + quickSearchResults.length) % quickSearchResults.length
          : 0,
      );
    } else if (event.key === 'Enter' && quickSearchResults[searchActiveIdx]) {
      event.preventDefault();
      quickSearchResults[searchActiveIdx].onSelect();
    }
  };

  // ── Command Composer Options ───────────────────────────────────────────

  const projectSelectOptions = useMemo<Array<readonly [string, string]>>(() => {
    const base: Array<readonly [string, string]> = [['', '无归属项目']];
    for (const proj of workspace?.projects || []) {
      base.push([proj.id, proj.name] as const);
    }
    return base;
  }, [workspace?.projects]);

  const goalSelectOptions = useMemo<Array<readonly [string, string]>>(() => {
    const base: Array<readonly [string, string]> = [['', '不关联目标']];
    for (const g of workspace?.goals || []) {
      base.push([g.id, `${g.code} ${g.title}`] as const);
    }
    return base;
  }, [workspace?.goals]);

  const agentModelSelectOptions = useMemo<Array<readonly [string, string]>>(() => {
    if (!workspace?.agents?.length) return [['', '暂无研究员']];
    const models = workspace.available_models || [];
    return workspace.agents.map((ag) => {
      const m = models.find((opt) => opt.id === ag.model_id);
      const modelShort = m?.id || ag.model_id || 'auto';
      return [ag.id, `${ag.name} · ${modelShort}`] as const;
    });
  }, [workspace?.agents, workspace?.available_models]);

  const priorityOptions: ReadonlyArray<readonly [string, string]> = [
    ['high', '高优先级'],
    ['medium', '中优先级'],
    ['low', '低优先级'],
  ];

  const isOpsSection = (sec: InstituteSection): sec is InstituteOpsSection =>
    sec === 'status' ||
    sec === 'tasks' ||
    sec === 'projects' ||
    sec === 'routines' ||
    sec === 'artifacts' ||
    sec === 'cases' ||
    sec === 'goals' ||
    sec === 'decisions' ||
    sec === 'skills' ||
    sec === 'connectors' ||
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
        {item.tag ? <span className="inst-nav-tag">{item.tag}</span> : null}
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

      {/* Column 1: Paperclip 1:1 Left Navigation Rail */}
      <aside className="inst-nav" aria-label="投研研究所导航">
        <div className="inst-nav-top">
          <div className="inst-brand-row">
            <span className="inst-brand-mark" aria-hidden="true">
              <ShellIcon name="robot" className="inst-icon-sm" />
            </span>
            <span className="inst-brand-name" data-tooltip={workspace?.workspace_name || '投研研究所'}>
              {workspace?.workspace_name || '投研研究所'}
            </span>
            <RefreshButton
              iconOnly
              size="sm"
              loading={refreshing}
              onClick={() => void loadWorkspace({ silent: true })}
              aria-label="刷新研究所状态"
            />
          </div>

          {/* 2 transparent borderless light action rows (Paperclip style) */}
          <div className="inst-nav-quick-actions">
            <button
              type="button"
              className="inst-nav-action-row"
              onClick={() => openCreateTaskModal()}
            >
              <span className="inst-nav-icon" aria-hidden="true">
                <ShellIcon name="compose" className="inst-icon-sm" />
              </span>
              <span className="inst-nav-label">新建任务</span>
            </button>

            <button
              type="button"
              className="inst-nav-action-row"
              onClick={openQuickSearch}
            >
              <span className="inst-nav-icon" aria-hidden="true">
                <ShellIcon name="search" className="inst-icon-sm" />
              </span>
              <span className="inst-nav-label">全局搜索</span>
              <kbd className="inst-nav-kbd">⌘K</kbd>
            </button>
          </div>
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
              const isSelectedAgent =
                (section === 'agents' && orgInitialAgentId === ag.id) ||
                (section === 'chat' && selectedAgentId === ag.id);
              return (
                <button
                  key={ag.id}
                  type="button"
                  className={`inst-nav-agent-row${isSelectedAgent ? ' is-active' : ''}`}
                  onClick={() => handleOpenAgentDetail(ag.id)}
                >
                  <span
                    className={`inst-avatar is-xs ${resolveAvatarToneClass(ag.avatar_tone, idx)}`}
                    aria-hidden="true"
                  >
                    {agentAvatarInitials(ag.name)}
                  </span>
                  <span
                    className="inst-nav-agent-name"
                    data-tooltip={`${ag.name} · ${ag.role_title}`}
                  >
                    {ag.name}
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
                smokeRunning={smokeRunning}
                onRefresh={() => void loadWorkspace({ silent: true })}
                onOpenChat={handleOpenChat}
                onOpenTask={handleOpenTask}
                onNavigateSection={(sec) => navigateToSection(sec)}
                onOpenCreateTask={openCreateTaskModal}
                onRunSmoke={handleRunSmoke}
              />
            </div>
          ) : section === 'chat' ? (
            <InstituteChatView
              agents={workspace.agents}
              tasks={workspace.tasks}
              skills={workspace.skills}
              runs={workspace.recent_runs || []}
              availableModels={workspace.available_models || []}
              selectedAgentId={selectedAgentId}
              onSelectAgent={handleSelectAgentInChat}
              onNavigateSection={(sec) => navigateToSection(sec)}
              onOpenAgentConfig={handleOpenAgentDetail}
              onOpenTask={handleOpenTask}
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
                runs={workspace.recent_runs || []}
                availableModels={workspace.available_models || []}
                tasks={workspace.tasks}
                initialAgentId={orgInitialAgentId}
                onClearInitialAgent={handleClearInitialAgent}
                onOpenChat={handleOpenChat}
                onOpenTask={handleOpenTask}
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
                onOpenTask={handleOpenTask}
                onCreateTask={handleCreateTask}
                onUpdateTask={handleUpdateTask}
                onRunTask={handleRunTask}
                onResolveDecision={handleResolveDecision}
                onSaveSkill={handleSaveSkill}
                onToggleRoutine={handleToggleRoutine}
                onCreateProject={handleCreateProject}
                onUpdateProject={handleUpdateProject}
                onCreateGoal={handleCreateGoal}
                onUpdateGoal={handleUpdateGoal}
                onCreateCase={handleCreateCase}
                onRunSmoke={handleRunSmoke}
                smokeRunning={smokeRunning}
                busy={mutating}
              />
            </div>
          ) : null
        ) : null}
      </main>

      {/* Task Detail Modal (Paperclip first-class issue detail) */}
      <TaskDetailModal
        taskId={activeTaskId}
        open={Boolean(activeTaskId)}
        onClose={() => setActiveTaskId(null)}
        agents={workspace?.agents || []}
        projects={workspace?.projects || []}
        goals={workspace?.goals || []}
        onTaskMutated={() => loadWorkspace({ silent: true })}
        onOpenChat={(agentId: string) => {
          setActiveTaskId(null);
          handleOpenChat(agentId);
        }}
      />

      {/* Institute Global Quick Search Modal (Cmd+K) */}
      <GlassModal
        title="研究所全局搜索"
        open={searchOpen}
        onClose={() => setSearchOpen(false)}
        size="md"
        className="inst-search-modal"
      >
        <div className="inst-spotlight">
          <div className="inst-spotlight-input-wrap">
            <ShellIcon name="search" className="inst-icon-sm inst-spotlight-icon" />
            <input
              type="search"
              className="inst-spotlight-input"
              placeholder="搜索研究员、工单号、研究项目、技能或复盘案例…"
              aria-label="全局搜索研究所内容"
              autoFocus
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={handleSearchKeyDown}
            />
            <kbd className="inst-nav-kbd">ESC</kbd>
          </div>

          <div className="inst-spotlight-list" role="listbox" aria-label="搜索结果">
            {quickSearchResults.length === 0 ? (
              <div className="inst-spotlight-empty">未找到匹配的研究员、工单、项目、技能或案例</div>
            ) : (
              quickSearchResults.map((hit, idx) => (
                <button
                  key={hit.key}
                  type="button"
                  role="option"
                  aria-selected={idx === searchActiveIdx}
                  className={`inst-spotlight-row${idx === searchActiveIdx ? ' is-active' : ''}`}
                  onMouseEnter={() => setSearchActiveIdx(idx)}
                  onClick={hit.onSelect}
                >
                  <span className="inst-spotlight-kind-icon" aria-hidden="true">
                    <ShellIcon name={hit.icon} className="inst-icon-sm" />
                  </span>
                  <span className="inst-spotlight-copy">
                    <span className="inst-spotlight-title" data-tooltip={hit.title}>
                      {hit.title}
                    </span>
                    <span className="inst-spotlight-sub" data-tooltip={hit.subtitle}>
                      {hit.subtitle}
                    </span>
                  </span>
                  <span className="inst-spotlight-trail">
                    {hit.code ? <span className="inst-code-tag">{hit.code}</span> : null}
                    <span className="inst-spotlight-kind-tag">{hit.kindLabel}</span>
                  </span>
                </button>
              ))
            )}
          </div>
        </div>
      </GlassModal>

      {/* Paperclip Command Composer Modal for New Task */}
      <GlassModal
        title="新建投研任务"
        open={taskModalOpen}
        onClose={() => setTaskModalOpen(false)}
        size="md"
        className="rwb-composer-dialog inst-cmd-composer-dialog"
      >
        <div className="inst-cmd-composer" onKeyDown={handleComposerKeyDown}>
          <div className="inst-cmd-top-bar">
            <span className="inst-cmd-project-wrap">
              <ShellIcon name="folder" className="inst-icon-xs" />
              <TightSelect
                label="归属研究项目"
                value={taskProjectId}
                options={projectSelectOptions}
                onChange={setTaskProjectId}
              />
            </span>
          </div>

          <textarea
            className="inst-cmd-textarea"
            placeholder="描述一个投研任务…（首行作为工单标题，换行补充研究要点与证伪条件）"
            aria-label="描述一个投研任务"
            autoFocus
            rows={5}
            value={taskPrompt}
            onCompositionStart={() => {
              composingTaskRef.current = true;
            }}
            onCompositionEnd={() => {
              composingTaskRef.current = false;
            }}
            onChange={(e) => setTaskPrompt(e.target.value)}
          />

          {taskSymbol.trim() || taskPriority !== 'medium' || taskGoalId || taskRunImmediately ? (
            <div className="inst-cmd-chips">
              {taskSymbol.trim() ? (
                <button
                  type="button"
                  className="inst-cmd-chip"
                  onClick={() => setTaskSymbol('')}
                  data-tooltip="点击移除关联标的"
                >
                  <span>标的: {taskSymbol.trim()}</span>
                  <ShellIcon name="close" className="inst-icon-xs" />
                </button>
              ) : null}
              {taskPriority !== 'medium' ? (
                <button
                  type="button"
                  className="inst-cmd-chip"
                  onClick={() => setTaskPriority('medium')}
                >
                  <span>{taskPriority === 'high' ? '高优先级' : '低优先级'}</span>
                  <ShellIcon name="close" className="inst-icon-xs" />
                </button>
              ) : null}
              {taskRunImmediately ? (
                <button
                  type="button"
                  className="inst-cmd-chip is-accent"
                  onClick={() => setTaskRunImmediately(false)}
                >
                  <ShellIcon name="play" className="inst-icon-xs" />
                  <span>建单后立即执行</span>
                  <ShellIcon name="close" className="inst-icon-xs" />
                </button>
              ) : null}
            </div>
          ) : null}

          {taskExtraOpen ? (
            <div className="inst-cmd-extra-bar">
              <input
                type="text"
                className="inst-cmd-symbol-input"
                placeholder="关联标的（如 510300.SH）"
                aria-label="关联证券代码"
                value={taskSymbol}
                onChange={(e) => setTaskSymbol(e.target.value)}
              />
              <TightSelect
                label="优先级"
                value={taskPriority}
                options={priorityOptions}
                onChange={(val) =>
                  setTaskPriority(val === 'high' || val === 'low' ? val : 'medium')
                }
              />
              {workspace?.goals?.length ? (
                <TightSelect
                  label="关联目标"
                  value={taskGoalId}
                  options={goalSelectOptions}
                  onChange={setTaskGoalId}
                />
              ) : null}
              <label className="inst-check-option">
                <input
                  type="checkbox"
                  checked={taskRunImmediately}
                  onChange={(e) => setTaskRunImmediately(e.target.checked)}
                />
                <span className="inst-check-box" aria-hidden="true" />
                <span>建单后立即 Run</span>
              </label>
            </div>
          ) : null}

          <div className="inst-cmd-foot">
            <div className="inst-cmd-foot-left">
              <button
                type="button"
                className={`inst-cmd-plus-btn${taskExtraOpen ? ' is-open' : ''}`}
                aria-label="展开标的、优先级与执行选项"
                aria-expanded={taskExtraOpen}
                data-tooltip="附加标的 / 优先级 / 立即执行"
                onClick={() => setTaskExtraOpen((prev) => !prev)}
              >
                <ShellIcon name="plus" className="inst-icon-sm" />
              </button>
            </div>

            <div className="inst-cmd-foot-right">
              <TightSelect
                label="负责人与模型"
                value={taskAgentId || workspace?.agents[0]?.id || ''}
                options={agentModelSelectOptions}
                onChange={setTaskAgentId}
              />
              <button
                type="button"
                className="inst-circle-send-btn"
                aria-label={taskSubmitting ? '正在创建任务' : '创建投研任务'}
                data-tooltip="创建任务 (⌘↵)"
                disabled={!taskPrompt.trim() || taskSubmitting}
                onClick={() => void handleSubmitTaskModal()}
              >
                <ShellIcon
                  name={taskSubmitting ? 'spinner' : 'arrowUp'}
                  className={`inst-icon-sm${taskSubmitting ? ' is-spin' : ''}`}
                />
              </button>
            </div>
          </div>
        </div>
      </GlassModal>
    </div>
  );
}

export default InstituteStudioWorkspace;
