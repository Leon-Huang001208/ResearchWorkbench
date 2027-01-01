import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import '../styles/vibe-workspace.css';

export type WorkspaceKind = 'company' | 'thesis' | 'strategy' | 'portfolio';
export type ArtifactType = 'note' | 'snapshot_json' | 'snapshot_csv' | 'script' | 'html_dashboard';
export type SubagentStatus = 'queued' | 'running' | 'completed' | 'steered' | 'failed';
export type VibeRightTab = 'dashboard' | 'files' | 'skills';

export interface SteerMessage {
  message: string;
  sender: string;
  created_at: string;
}

export interface SubagentRun {
  run_id: string;
  workspace_id: string;
  role: string;
  task: string;
  status: SubagentStatus;
  tool_calls_count: number;
  tokens_used: number;
  cost_cny: number;
  findings_summary: string;
  steer_messages: SteerMessage[];
  created_at: string;
  updated_at: string;
}

export interface WorkspaceArtifact {
  artifact_id: string;
  workspace_id: string;
  filename: string;
  rel_path: string;
  artifact_type: ArtifactType;
  mime_type: string;
  sha256: string;
  size_bytes: number;
  read_only: boolean;
  summary: string;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  content?: string;
}

export interface VibeWorkspaceSummary {
  workspace_id: string;
  title: string;
  kind: WorkspaceKind;
  symbol: string;
  thesis_statement: string;
  invalidation_criteria: string;
  conviction_score: number;
  linked_draft_ids: string[];
  tags: string[];
  status: string;
  artifact_count: number;
  subagent_count: number;
  latest_dashboard_artifact_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface VibeWorkspaceDetail extends VibeWorkspaceSummary {
  artifacts: WorkspaceArtifact[];
  subagent_runs: SubagentRun[];
}

export interface RoutedSkillItem {
  skill_id: string;
  name: string;
  domain: string;
  description: string;
  score: number;
  matched_keywords: string[];
  required_mcp_tools: string[];
  sop_steps: string[];
  estimated_tokens: number;
}

export interface SkillRouteResult {
  query: string;
  max_skills: number;
  selected_skills: RoutedSkillItem[];
  selected_skill_ids: string[];
  required_mcp_tools: string[];
  prompt_snippet: string;
  budget: {
    selected_tokens: number;
    monolithic_baseline_tokens: number;
    tokens_saved: number;
    savings_pct: number;
  };
  catalog_size: number;
}

export interface VibeWorkspaceSplitPaneProps {
  apiBase?: string;
  initialWorkspaces?: VibeWorkspaceSummary[];
  defaultWorkspaceId?: string;
  onWorkspaceChange?: (workspace: VibeWorkspaceDetail | null) => void;
}

const DEFAULT_API_BASE = '/api/research/vibe-workspace';

const KIND_LABELS: Record<WorkspaceKind, string> = {
  company: '公司深度',
  thesis: '核心论点',
  strategy: '策略验证',
  portfolio: '组合跟踪',
};

const SUBAGENT_STATUS_META: Record<SubagentStatus, { label: string; tone: Tone }> = {
  queued: { label: '排队中', tone: 'neutral' },
  running: { label: '并行执行中', tone: 'info' },
  completed: { label: '已完成', tone: 'success' },
  steered: { label: '已插话纠偏', tone: 'warning' },
  failed: { label: '执行异常', tone: 'danger' },
};

const ARTIFACT_TYPE_LABELS: Record<ArtifactType, string> = {
  note: '研投笔记',
  snapshot_json: 'JSON 快照',
  snapshot_csv: 'CSV 快照',
  script: '只读脚本',
  html_dashboard: '交互仪表盘',
};

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data && typeof data.detail === 'string'
        ? data.detail
        : `请求失败 (${res.status})`;
    throw new Error(detail);
  }
  return data as T;
}

function formatBytes(size: number): string {
  if (!Number.isFinite(size) || size < 0) return '--';
  if (size < 1024) return `${size} B`;
  return `${(size / 1024).toFixed(1)} KB`;
}

export function VibeWorkspaceSplitPane({
  apiBase = DEFAULT_API_BASE,
  initialWorkspaces,
  defaultWorkspaceId,
  onWorkspaceChange,
}: VibeWorkspaceSplitPaneProps) {
  const [workspaces, setWorkspaces] = useState<VibeWorkspaceSummary[]>(initialWorkspaces ?? []);
  const [activeId, setActiveId] = useState<string>(
    defaultWorkspaceId ?? initialWorkspaces?.[0]?.workspace_id ?? '',
  );
  const [activeDetail, setActiveDetail] = useState<VibeWorkspaceDetail | null>(null);
  const [loading, setLoading] = useState<boolean>(!initialWorkspaces);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);

  // Create workspace inline panel
  const [showCreate, setShowCreate] = useState<boolean>(false);
  const [newTitle, setNewTitle] = useState<string>('');
  const [newKind, setNewKind] = useState<WorkspaceKind>('company');
  const [newSymbol, setNewSymbol] = useState<string>('');
  const [newThesis, setNewThesis] = useState<string>('');
  const [creating, setCreating] = useState<boolean>(false);

  // Thesis editor state
  const [thesisDraft, setThesisDraft] = useState<string>('');
  const [invalidationDraft, setInvalidationDraft] = useState<string>('');
  const [convictionDraft, setConvictionDraft] = useState<number>(50);
  const [symbolDraft, setSymbolDraft] = useState<string>('');
  const [savingThesis, setSavingThesis] = useState<boolean>(false);

  // Subagent state
  const [selectedRunId, setSelectedRunId] = useState<string>('');
  const [steerInputs, setSteerInputs] = useState<Record<string, string>>({});
  const [steeringRunId, setSteeringRunId] = useState<string | null>(null);
  const [showSpawnSubagent, setShowSpawnSubagent] = useState<boolean>(false);
  const [subRole, setSubRole] = useState<string>('');
  const [subTask, setSubTask] = useState<string>('');
  const [spawningSub, setSpawningSub] = useState<boolean>(false);

  // Right column tabs
  const [activeTab, setActiveTab] = useState<VibeRightTab>('dashboard');
  const [dashboardHtml, setDashboardHtml] = useState<string>('');
  const [dashboardMeta, setDashboardMeta] = useState<{
    filename: string;
    sha256: string;
    summary: string;
    cspSandbox: string;
  } | null>(null);
  const [compilingDashboard, setCompilingDashboard] = useState<boolean>(false);

  // Persistent files state
  const [selectedArtifactId, setSelectedArtifactId] = useState<string>('');
  const [artifactPreview, setArtifactPreview] = useState<WorkspaceArtifact | null>(null);
  const [showNewArtifact, setShowNewArtifact] = useState<boolean>(false);
  const [artFilename, setArtFilename] = useState<string>('');
  const [artType, setArtType] = useState<ArtifactType>('note');
  const [artContent, setArtContent] = useState<string>('');
  const [savingArtifact, setSavingArtifact] = useState<boolean>(false);

  // On-demand skill router state
  const [skillQuery, setSkillQuery] = useState<string>('');
  const [skillRoute, setSkillRoute] = useState<SkillRouteResult | null>(null);
  const [routingSkills, setRoutingSkills] = useState<boolean>(false);

  const loadArtifactContent = useCallback(
    async (workspaceId: string, artifactId: string, asDashboard = false) => {
      const detail = await fetchJson<WorkspaceArtifact>(
        `${apiBase}/workspaces/${encodeURIComponent(workspaceId)}/artifacts/${encodeURIComponent(artifactId)}`,
      );
      if (asDashboard && typeof detail.content === 'string') {
        setDashboardHtml(detail.content);
        setDashboardMeta({
          filename: detail.filename,
          sha256: detail.sha256,
          summary: detail.summary,
          cspSandbox: 'allow-scripts',
        });
      } else {
        setSelectedArtifactId(artifactId);
        setArtifactPreview(detail);
      }
    },
    [apiBase],
  );

  const loadWorkspaceDetail = useCallback(
    async (workspaceId: string) => {
      if (!workspaceId) {
        setActiveDetail(null);
        onWorkspaceChange?.(null);
        return;
      }
      const detail = await fetchJson<VibeWorkspaceDetail>(
        `${apiBase}/workspaces/${encodeURIComponent(workspaceId)}`,
      );
      setActiveDetail(detail);
      onWorkspaceChange?.(detail);
      setThesisDraft(detail.thesis_statement);
      setInvalidationDraft(detail.invalidation_criteria);
      setConvictionDraft(detail.conviction_score);
      setSymbolDraft(detail.symbol);
      setSelectedRunId((prev) =>
        detail.subagent_runs.some((r) => r.run_id === prev)
          ? prev
          : detail.subagent_runs[0]?.run_id ?? '',
      );

      if (detail.latest_dashboard_artifact_id) {
        try {
          await loadArtifactContent(workspaceId, detail.latest_dashboard_artifact_id, true);
        } catch {
          setDashboardHtml('');
          setDashboardMeta(null);
        }
      } else {
        setDashboardHtml('');
        setDashboardMeta(null);
      }

      if (detail.artifacts.length > 0) {
        const nextArt = detail.artifacts[0];
        try {
          await loadArtifactContent(workspaceId, nextArt.artifact_id, false);
        } catch {
          setArtifactPreview(null);
        }
      } else {
        setSelectedArtifactId('');
        setArtifactPreview(null);
      }
    },
    [apiBase, loadArtifactContent, onWorkspaceChange],
  );

  const refreshAll = useCallback(
    async (preferredId?: string) => {
      setErrorMsg(null);
      setRefreshing(true);
      try {
        const res = await fetchJson<{ items: VibeWorkspaceSummary[]; count: number }>(
          `${apiBase}/workspaces`,
        );
        const list = Array.isArray(res.items) ? res.items : [];
        setWorkspaces(list);
        const nextId =
          preferredId && list.some((w) => w.workspace_id === preferredId)
            ? preferredId
            : activeId && list.some((w) => w.workspace_id === activeId)
              ? activeId
              : list[0]?.workspace_id ?? '';
        setActiveId(nextId);
        if (nextId) {
          await loadWorkspaceDetail(nextId);
        } else {
          setActiveDetail(null);
          onWorkspaceChange?.(null);
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '加载工作区失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [activeId, apiBase, loadWorkspaceDetail, onWorkspaceChange],
  );

  useEffect(() => {
    void refreshAll(defaultWorkspaceId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiBase]);

  const handleSwitchWorkspace = useCallback(
    async (nextId: string) => {
      setActiveId(nextId);
      setErrorMsg(null);
      setStatusNotice(null);
      try {
        await loadWorkspaceDetail(nextId);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '切换工作区失败');
      }
    },
    [loadWorkspaceDetail],
  );

  const handleCreateWorkspace = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!newTitle.trim()) return;
      setCreating(true);
      setErrorMsg(null);
      try {
        const created = await fetchJson<VibeWorkspaceSummary>(`${apiBase}/workspaces`, {
          method: 'POST',
          body: JSON.stringify({
            title: newTitle.trim(),
            kind: newKind,
            symbol: newSymbol.trim(),
            thesis_statement: newThesis.trim(),
          }),
        });
        setNewTitle('');
        setNewSymbol('');
        setNewThesis('');
        setShowCreate(false);
        setStatusNotice(`已创建工作区「${created.title}」`);
        await refreshAll(created.workspace_id);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '新建工作区失败');
      } finally {
        setCreating(false);
      }
    },
    [apiBase, newKind, newSymbol, newThesis, newTitle, refreshAll],
  );

  const handleSaveThesis = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!activeId) return;
      setSavingThesis(true);
      setErrorMsg(null);
      try {
        const updated = await fetchJson<VibeWorkspaceDetail>(
          `${apiBase}/workspaces/${encodeURIComponent(activeId)}`,
          {
            method: 'PATCH',
            body: JSON.stringify({
              symbol: symbolDraft.trim(),
              thesis_statement: thesisDraft,
              invalidation_criteria: invalidationDraft,
              conviction_score: Math.max(0, Math.min(100, Math.round(convictionDraft))),
            }),
          },
        );
        setActiveDetail(updated);
        setWorkspaces((prev) =>
          prev.map((w) =>
            w.workspace_id === updated.workspace_id
              ? {
                  ...w,
                  symbol: updated.symbol,
                  conviction_score: updated.conviction_score,
                  thesis_statement: updated.thesis_statement,
                  invalidation_criteria: updated.invalidation_criteria,
                  updated_at: updated.updated_at,
                }
              : w,
          ),
        );
        onWorkspaceChange?.(updated);
        setStatusNotice('已持久化论点与失效红线');
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '保存论点失败');
      } finally {
        setSavingThesis(false);
      }
    },
    [
      activeId,
      apiBase,
      convictionDraft,
      invalidationDraft,
      onWorkspaceChange,
      symbolDraft,
      thesisDraft,
    ],
  );

  const handleSpawnSubagent = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!activeId || !subRole.trim() || !subTask.trim()) return;
      setSpawningSub(true);
      setErrorMsg(null);
      try {
        await fetchJson<SubagentRun>(
          `${apiBase}/workspaces/${encodeURIComponent(activeId)}/subagents`,
          {
            method: 'POST',
            body: JSON.stringify({
              role: subRole.trim(),
              task: subTask.trim(),
              status: 'running',
            }),
          },
        );
        setSubRole('');
        setSubTask('');
        setShowSpawnSubagent(false);
        await loadWorkspaceDetail(activeId);
        setStatusNotice('已启动并行分析子代理');
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '注册子代理失败');
      } finally {
        setSpawningSub(false);
      }
    },
    [activeId, apiBase, loadWorkspaceDetail, subRole, subTask],
  );

  const handleSteerSubagent = useCallback(
    async (runId: string, event: FormEvent) => {
      event.preventDefault();
      const message = (steerInputs[runId] ?? '').trim();
      if (!activeId || !message) return;
      setSteeringRunId(runId);
      setErrorMsg(null);
      try {
        const updatedRun = await fetchJson<SubagentRun>(
          `${apiBase}/workspaces/${encodeURIComponent(activeId)}/subagents/${encodeURIComponent(runId)}/steer`,
          {
            method: 'POST',
            body: JSON.stringify({ message }),
          },
        );
        setSteerInputs((prev) => ({ ...prev, [runId]: '' }));
        setActiveDetail((prev) =>
          prev
            ? {
                ...prev,
                subagent_runs: prev.subagent_runs.map((r) =>
                  r.run_id === updatedRun.run_id ? updatedRun : r,
                ),
              }
            : prev,
        );
        setStatusNotice(`已向「${updatedRun.role}」注入中途纠偏指令`);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '中途纠偏提交失败');
      } finally {
        setSteeringRunId(null);
      }
    },
    [activeId, apiBase, steerInputs],
  );

  const handleGenerateDashboard = useCallback(async () => {
    if (!activeId) return;
    setCompilingDashboard(true);
    setErrorMsg(null);
    try {
      const themeAttr =
        typeof document !== 'undefined' &&
        document.documentElement.getAttribute('data-theme') === 'dark'
          ? 'dark'
          : 'light';
      const result = await fetchJson<{
        workspace_id: string;
        artifact: WorkspaceArtifact;
        dashboard: {
          artifact_id: string;
          filename: string;
          sha256: string;
          html: string;
          csp_sandbox: string;
          summary: string;
        };
      }>(`${apiBase}/workspaces/${encodeURIComponent(activeId)}/html-report`, {
        method: 'POST',
        body: JSON.stringify({ theme: themeAttr }),
      });
      setDashboardHtml(result.dashboard.html);
      setDashboardMeta({
        filename: result.dashboard.filename,
        sha256: result.dashboard.sha256,
        summary: result.dashboard.summary,
        cspSandbox: result.dashboard.csp_sandbox,
      });
      setActiveTab('dashboard');
      setStatusNotice(`已生成并持久化交互仪表盘：${result.dashboard.filename}`);
      await loadWorkspaceDetail(activeId);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '生成交互仪表盘失败');
    } finally {
      setCompilingDashboard(false);
    }
  }, [activeId, apiBase, loadWorkspaceDetail]);

  const handleSaveArtifact = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!activeId || !artFilename.trim()) return;
      setSavingArtifact(true);
      setErrorMsg(null);
      try {
        const saved = await fetchJson<WorkspaceArtifact>(
          `${apiBase}/workspaces/${encodeURIComponent(activeId)}/artifacts`,
          {
            method: 'POST',
            body: JSON.stringify({
              filename: artFilename.trim(),
              artifact_type: artType,
              content: artContent,
            }),
          },
        );
        setArtFilename('');
        setArtContent('');
        setShowNewArtifact(false);
        setStatusNotice(`已保存工作区文件：${saved.rel_path}`);
        await loadWorkspaceDetail(activeId);
        await loadArtifactContent(activeId, saved.artifact_id, false);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '保存工作区文件失败');
      } finally {
        setSavingArtifact(false);
      }
    },
    [activeId, apiBase, artContent, artFilename, artType, loadArtifactContent, loadWorkspaceDetail],
  );

  const handleRouteSkills = useCallback(
    async (event?: FormEvent) => {
      event?.preventDefault();
      const q = (skillQuery || activeDetail?.thesis_statement || activeDetail?.title || '').trim();
      if (!q) return;
      setRoutingSkills(true);
      setErrorMsg(null);
      try {
        const routed = await fetchJson<SkillRouteResult>(`${apiBase}/skills/route`, {
          method: 'POST',
          body: JSON.stringify({ query: q, max_skills: 2 }),
        });
        setSkillRoute(routed);
        setActiveTab('skills');
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '按需技能路由失败');
      } finally {
        setRoutingSkills(false);
      }
    },
    [activeDetail?.thesis_statement, activeDetail?.title, apiBase, skillQuery],
  );

  const subagentTotals = useMemo(() => {
    const runs = activeDetail?.subagent_runs ?? [];
    return {
      count: runs.length,
      tools: runs.reduce((acc, r) => acc + r.tool_calls_count, 0),
      tokens: runs.reduce((acc, r) => acc + r.tokens_used, 0),
      cost: runs.reduce((acc, r) => acc + r.cost_cny, 0),
    };
  }, [activeDetail?.subagent_runs]);

  return (
    <section className="vibe-ws-root" aria-label="Vibe 持久化投研工作区">
      {/* Top Quiet Workspace Switcher Bar */}
      <header className="vibe-ws-topbar">
        <div className="vibe-ws-switcher-group">
          <label className="vibe-ws-label" htmlFor="vibe-ws-selector">
            当前工作区
          </label>
          <select
            id="vibe-ws-selector"
            className="vibe-ws-select"
            value={activeId}
            onChange={(e) => void handleSwitchWorkspace(e.target.value)}
            disabled={workspaces.length === 0}
          >
            {workspaces.length === 0 ? (
              <option value="">暂无工作区</option>
            ) : (
              workspaces.map((ws) => (
                <option key={ws.workspace_id} value={ws.workspace_id}>
                  {ws.symbol ? `${ws.symbol} · ${ws.title}` : ws.title}
                </option>
              ))
            )}
          </select>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setShowCreate((open) => !open)}
          >
            <ShellIcon name="plus" />
            <span>+ 新建工作区</span>
          </Button>
          <RefreshButton loading={refreshing} onClick={() => void refreshAll(activeId)} />
        </div>

        <div className="vibe-ws-topbar-actions">
          <span className="vibe-ws-skill-indicator" data-testid="vibe-skill-indicator">
            <ShellIcon name="spark" />
            <span>按需技能</span>
            <strong>
              {skillRoute
                ? `${skillRoute.selected_skill_ids.length}/${skillRoute.catalog_size} · 省 ${skillRoute.budget.savings_pct}%`
                : '待路由'}
            </strong>
          </span>
          <Button
            variant="primary"
            size="sm"
            pending={compilingDashboard}
            disabled={!activeId}
            onClick={() => void handleGenerateDashboard()}
          >
            <ShellIcon name="chart" />
            <span>生成交互仪表盘 /html-report</span>
          </Button>
        </div>
      </header>

      {errorMsg ? (
        <StatusBanner tone="danger" onDismiss={() => setErrorMsg(null)}>
          {errorMsg}
        </StatusBanner>
      ) : null}
      {statusNotice ? (
        <StatusBanner tone="success" onDismiss={() => setStatusNotice(null)}>
          {statusNotice}
        </StatusBanner>
      ) : null}

      {/* Edge-Selected Workspace Row Switcher */}
      {workspaces.length > 0 ? (
        <nav className="vibe-ws-strip" aria-label="持久化工作区切换列表">
          {workspaces.map((ws) => {
            const isActive = ws.workspace_id === activeId;
            return (
              <button
                key={ws.workspace_id}
                type="button"
                className={`vibe-ws-row-btn${isActive ? ' is-active' : ''}`}
                aria-current={isActive ? 'true' : undefined}
                onClick={() => void handleSwitchWorkspace(ws.workspace_id)}
              >
                <span>{ws.title}</span>
                {ws.symbol ? <span className="vibe-ws-row-symbol">{ws.symbol}</span> : null}
                <span className="vibe-ws-row-score">{ws.conviction_score}</span>
              </button>
            );
          })}
        </nav>
      ) : null}

      {/* Inline Create Workspace Form */}
      {showCreate ? (
        <form className="vibe-ws-create-panel" onSubmit={(e) => void handleCreateWorkspace(e)}>
          <div className="vibe-ws-form-grid">
            <label className="vibe-ws-field">
              <span className="vibe-ws-field-label">工作区名称</span>
              <input
                className="vibe-ws-input"
                type="text"
                required
                placeholder="例如：贵州茅台现金流与分红率跟踪"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
              />
            </label>
            <label className="vibe-ws-field">
              <span className="vibe-ws-field-label">研究类型</span>
              <select
                className="vibe-ws-input"
                value={newKind}
                onChange={(e) => setNewKind(e.target.value as WorkspaceKind)}
              >
                {(['company', 'thesis', 'strategy', 'portfolio'] as WorkspaceKind[]).map((k) => (
                  <option key={k} value={k}>
                    {KIND_LABELS[k]}
                  </option>
                ))}
              </select>
            </label>
            <label className="vibe-ws-field">
              <span className="vibe-ws-field-label">标的/代码</span>
              <input
                className="vibe-ws-input"
                type="text"
                placeholder="例如：600519.SH"
                value={newSymbol}
                onChange={(e) => setNewSymbol(e.target.value)}
              />
            </label>
          </div>
          <label className="vibe-ws-field">
            <span className="vibe-ws-field-label">初始核心论点</span>
            <textarea
              className="vibe-ws-textarea"
              placeholder="简述核心研究假设与关键验证变量…"
              value={newThesis}
              onChange={(e) => setNewThesis(e.target.value)}
            />
          </label>
          <div className="vibe-ws-form-actions">
            <Button variant="ghost" size="sm" onClick={() => setShowCreate(false)}>
              取消
            </Button>
            <Button type="submit" variant="primary" size="sm" pending={creating}>
              创建
            </Button>
          </div>
        </form>
      ) : null}

      {loading && workspaces.length === 0 ? (
        <StateView variant="loading" layout="split" title="正在加载持久化投研工作区" />
      ) : !activeDetail ? (
        <StateView variant="empty" title="尚未建立持久化投研工作区">
          点击「+ 新建工作区」创建跨会话的标的研究、并行子代理任务与交互式 HTML 仪表盘。
        </StateView>
      ) : (
        <div className="vibe-ws-split">
          {/* LEFT COLUMN: Parallel Subagent Cards + Thesis & Invalidation Editor */}
          <div className="vibe-ws-col-left">
            <div className="vibe-ws-section">
              <div className="vibe-ws-section-head">
                <h2 className="vibe-ws-section-title">并行子代理协同面板</h2>
                <div className="vibe-ws-topbar-actions">
                  <span className="vibe-ws-section-meta">
                    {subagentTotals.count} 席 · 工具调用 {subagentTotals.tools} · Token{' '}
                    {subagentTotals.tokens.toLocaleString()} · ¥{subagentTotals.cost.toFixed(2)}
                  </span>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setShowSpawnSubagent((v) => !v)}
                  >
                    <ShellIcon name="robot" />
                    <span>派发子代理</span>
                  </Button>
                </div>
              </div>

              {showSpawnSubagent ? (
                <form
                  className="vibe-ws-create-panel"
                  onSubmit={(e) => void handleSpawnSubagent(e)}
                >
                  <div className="vibe-ws-form-grid">
                    <label className="vibe-ws-field">
                      <span className="vibe-ws-field-label">角色</span>
                      <input
                        className="vibe-ws-input"
                        type="text"
                        required
                        placeholder="例如：财报勾稽专员 / 红队反证员"
                        value={subRole}
                        onChange={(e) => setSubRole(e.target.value)}
                      />
                    </label>
                    <label className="vibe-ws-field">
                      <span className="vibe-ws-field-label">并行任务</span>
                      <input
                        className="vibe-ws-input"
                        type="text"
                        required
                        placeholder="核验近 5 年经营现金流与分红覆盖率"
                        value={subTask}
                        onChange={(e) => setSubTask(e.target.value)}
                      />
                    </label>
                  </div>
                  <div className="vibe-ws-form-actions">
                    <Button variant="ghost" size="sm" onClick={() => setShowSpawnSubagent(false)}>
                      取消
                    </Button>
                    <Button type="submit" variant="primary" size="sm" pending={spawningSub}>
                      派发
                    </Button>
                  </div>
                </form>
              ) : null}

              {activeDetail.subagent_runs.length === 0 ? (
                <StateView variant="empty" title="当前暂无并行子代理运行">
                  可为财务、产业链或量化回测分别派发子代理，并在运行中途直接插话纠偏。
                </StateView>
              ) : (
                <div className="vibe-ws-subagent-list">
                  {activeDetail.subagent_runs.map((run) => {
                    const isSelected = run.run_id === selectedRunId;
                    const statusInfo = SUBAGENT_STATUS_META[run.status] ?? {
                      label: run.status,
                      tone: 'neutral' as Tone,
                    };
                    return (
                      <article
                        key={run.run_id}
                        className={`vibe-ws-subagent-card${isSelected ? ' is-selected' : ''}`}
                      >
                        <div className="vibe-ws-subagent-head">
                          <button
                            type="button"
                            className="vibe-ws-subagent-role-btn"
                            aria-pressed={isSelected}
                            onClick={() => setSelectedRunId(run.run_id)}
                          >
                            <ShellIcon name="robot" />
                            <span>角色：{run.role}</span>
                          </button>
                          <Badge tone={statusInfo.tone}>状态：{statusInfo.label}</Badge>
                        </div>

                        <p className="vibe-ws-subagent-task">{run.task}</p>

                        <div className="vibe-ws-subagent-metrics">
                          <span>
                            工具调用 <strong>{run.tool_calls_count}</strong>
                          </span>
                          <span>
                            Token <strong>{run.tokens_used.toLocaleString()}</strong>
                          </span>
                          <span>
                            费用 <strong>¥{run.cost_cny.toFixed(2)}</strong>
                          </span>
                        </div>

                        {run.findings_summary ? (
                          <p className="vibe-ws-findings">{run.findings_summary}</p>
                        ) : null}

                        {run.steer_messages.length > 0 ? (
                          <div className="vibe-ws-steer-log">
                            {run.steer_messages.map((item, idx) => (
                              <div key={`${run.run_id}-steer-${idx}`} className="vibe-ws-steer-item">
                                <strong>中途纠偏</strong>：{item.message}
                              </div>
                            ))}
                          </div>
                        ) : null}

                        <form
                          className="vibe-ws-steer-form"
                          onSubmit={(e) => void handleSteerSubagent(run.run_id, e)}
                        >
                          <input
                            className="vibe-ws-input"
                            type="text"
                            aria-label={`向 ${run.role} 发送中途插话纠偏`}
                            placeholder="中途插话纠偏（原样注入子代理上下文）…"
                            value={steerInputs[run.run_id] ?? ''}
                            onChange={(e) =>
                              setSteerInputs((prev) => ({
                                ...prev,
                                [run.run_id]: e.target.value,
                              }))
                            }
                          />
                          <Button
                            type="submit"
                            variant="secondary"
                            size="sm"
                            pending={steeringRunId === run.run_id}
                          >
                            <ShellIcon name="send" />
                            <span>纠偏</span>
                          </Button>
                        </form>
                      </article>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Thesis & Invalidation Criteria Editor */}
            <div className="vibe-ws-section">
              <div className="vibe-ws-section-head">
                <h2 className="vibe-ws-section-title">核心论点与失效红线</h2>
                <span className="vibe-ws-section-meta">
                  {KIND_LABELS[activeDetail.kind]} · {activeDetail.workspace_id}
                </span>
              </div>
              <form className="vibe-ws-thesis-form" onSubmit={(e) => void handleSaveThesis(e)}>
                <div className="vibe-ws-form-grid">
                  <label className="vibe-ws-field">
                    <span className="vibe-ws-field-label">标的/主题代码</span>
                    <input
                      className="vibe-ws-input"
                      type="text"
                      value={symbolDraft}
                      onChange={(e) => setSymbolDraft(e.target.value)}
                    />
                  </label>
                  <label className="vibe-ws-field">
                    <span className="vibe-ws-field-label">置信度（0–100）</span>
                    <div className="vibe-ws-conviction-row">
                      <input
                        className="vibe-ws-input"
                        type="number"
                        min={0}
                        max={100}
                        value={convictionDraft}
                        onChange={(e) => setConvictionDraft(Number(e.target.value))}
                      />
                      <span className="vibe-ws-conviction-val">{convictionDraft}/100</span>
                    </div>
                  </label>
                </div>

                <label className="vibe-ws-field">
                  <span className="vibe-ws-field-label">核心投研论点</span>
                  <textarea
                    className="vibe-ws-textarea"
                    value={thesisDraft}
                    placeholder="写明核心盈利驱动、预期差与时间周期…"
                    onChange={(e) => setThesisDraft(e.target.value)}
                  />
                </label>

                <label className="vibe-ws-field">
                  <span className="vibe-ws-field-label">论点失效红线（Invalidation Criteria）</span>
                  <textarea
                    className="vibe-ws-textarea"
                    value={invalidationDraft}
                    placeholder="明确触发认错撤退的定量/定性失效条件…"
                    onChange={(e) => setInvalidationDraft(e.target.value)}
                  />
                </label>

                <div className="vibe-ws-form-actions">
                  <Button type="submit" variant="primary" size="sm" pending={savingThesis}>
                    <ShellIcon name="save" />
                    <span>保存</span>
                  </Button>
                </div>
              </form>
            </div>
          </div>

          {/* RIGHT COLUMN: Pure-Text Underline Tabs */}
          <div className="vibe-ws-col-right">
            <div className="vibe-ws-tabs" role="tablist" aria-label="工作区右栏视图">
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'dashboard'}
                className={`vibe-ws-tab${activeTab === 'dashboard' ? ' is-active' : ''}`}
                onClick={() => setActiveTab('dashboard')}
              >
                <span>交互仪表盘</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'files'}
                className={`vibe-ws-tab${activeTab === 'files' ? ' is-active' : ''}`}
                onClick={() => setActiveTab('files')}
              >
                <span>工作区文件</span>
                <span className="vibe-ws-tab-count">{activeDetail.artifacts.length}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'skills'}
                className={`vibe-ws-tab${activeTab === 'skills' ? ' is-active' : ''}`}
                onClick={() => setActiveTab('skills')}
              >
                <span>按需技能路由</span>
                {skillRoute ? (
                  <span className="vibe-ws-tab-count">
                    {skillRoute.selected_skill_ids.length}
                  </span>
                ) : null}
              </button>
            </div>

            {activeTab === 'dashboard' ? (
              <div className="vibe-ws-dashboard-shell" role="tabpanel" aria-label="交互仪表盘">
                {dashboardHtml ? (
                  <>
                    <div className="vibe-ws-dashboard-meta">
                      <span>
                        {dashboardMeta?.filename ?? 'dashboard.html'} · SHA-256{' '}
                        {(dashboardMeta?.sha256 ?? '').slice(0, 12)}
                      </span>
                      <Badge tone="neutral">sandbox: allow-scripts</Badge>
                    </div>
                    <iframe
                      className="vibe-ws-iframe"
                      sandbox="allow-scripts"
                      srcDoc={dashboardHtml}
                      title={`${activeDetail.title} 交互式投研仪表盘`}
                    />
                  </>
                ) : (
                  <StateView
                    variant="empty"
                    title="尚未生成交互式 HTML 仪表盘"
                    action={
                      <Button
                        variant="primary"
                        size="sm"
                        pending={compilingDashboard}
                        onClick={() => void handleGenerateDashboard()}
                      >
                        生成仪表盘
                      </Button>
                    }
                  >
                    点击右上角「生成交互仪表盘 /html-report」在沙箱 iframe
                    中渲染曲线、事件检查器与引证视图。
                  </StateView>
                )}
              </div>
            ) : null}

            {activeTab === 'files' ? (
              <div className="vibe-ws-files-layout" role="tabpanel" aria-label="工作区文件">
                <div className="vibe-ws-section-head">
                  <span className="vibe-ws-section-meta">
                    跨会话持久化笔记、数据快照与只读分析脚本（脚本永不自动执行）
                  </span>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setShowNewArtifact((v) => !v)}
                  >
                    <ShellIcon name="plus" />
                    <span>新增文件</span>
                  </Button>
                </div>

                {showNewArtifact ? (
                  <form
                    className="vibe-ws-create-panel"
                    onSubmit={(e) => void handleSaveArtifact(e)}
                  >
                    <div className="vibe-ws-form-grid">
                      <label className="vibe-ws-field">
                        <span className="vibe-ws-field-label">相对文件名</span>
                        <input
                          className="vibe-ws-input"
                          type="text"
                          required
                          placeholder="例如：notes/q4-review.md 或 scripts/check_roe.py"
                          value={artFilename}
                          onChange={(e) => setArtFilename(e.target.value)}
                        />
                      </label>
                      <label className="vibe-ws-field">
                        <span className="vibe-ws-field-label">文件类型</span>
                        <select
                          className="vibe-ws-input"
                          value={artType}
                          onChange={(e) => setArtType(e.target.value as ArtifactType)}
                        >
                          {(['note', 'snapshot_json', 'snapshot_csv', 'script'] as ArtifactType[]).map(
                            (t) => (
                              <option key={t} value={t}>
                                {ARTIFACT_TYPE_LABELS[t]}
                              </option>
                            ),
                          )}
                        </select>
                      </label>
                    </div>
                    <label className="vibe-ws-field">
                      <span className="vibe-ws-field-label">文件内容</span>
                      <textarea
                        className="vibe-ws-textarea"
                        value={artContent}
                        placeholder="输入 Markdown 笔记、JSON/CSV 快照或只读分析脚本…"
                        onChange={(e) => setArtContent(e.target.value)}
                      />
                    </label>
                    <div className="vibe-ws-form-actions">
                      <Button variant="ghost" size="sm" onClick={() => setShowNewArtifact(false)}>
                        取消
                      </Button>
                      <Button type="submit" variant="primary" size="sm" pending={savingArtifact}>
                        保存
                      </Button>
                    </div>
                  </form>
                ) : null}

                {activeDetail.artifacts.length === 0 ? (
                  <StateView variant="empty" title="工作区暂无持久化文件">
                    可保存 Markdown 研究笔记、JSON/CSV 数据快照或只读分析脚本。
                  </StateView>
                ) : (
                  <>
                    <div className="vibe-ws-file-list">
                      {activeDetail.artifacts.map((art) => {
                        const isActive = art.artifact_id === selectedArtifactId;
                        return (
                          <button
                            key={art.artifact_id}
                            type="button"
                            className={`vibe-ws-file-row${isActive ? ' is-active' : ''}`}
                            onClick={() =>
                              void loadArtifactContent(activeDetail.workspace_id, art.artifact_id)
                            }
                          >
                            <span className="vibe-ws-file-name" data-tooltip={art.rel_path}>
                              <ShellIcon name={art.artifact_type === 'script' ? 'code' : 'document'} />
                              <span>{art.rel_path}</span>
                            </span>
                            <span className="vibe-ws-file-meta">
                              <Badge tone={art.read_only ? 'warning' : 'neutral'}>
                                {ARTIFACT_TYPE_LABELS[art.artifact_type]}
                                {art.read_only ? ' · 只读' : ''}
                              </Badge>
                              <span>{formatBytes(art.size_bytes)}</span>
                            </span>
                          </button>
                        );
                      })}
                    </div>

                    {artifactPreview ? (
                      <pre className="vibe-ws-code-preview">
                        <code>{artifactPreview.content ?? ''}</code>
                      </pre>
                    ) : null}
                  </>
                )}
              </div>
            ) : null}

            {activeTab === 'skills' ? (
              <div className="vibe-ws-skill-panel" role="tabpanel" aria-label="按需技能路由">
                <form
                  className="vibe-ws-skill-query-row"
                  onSubmit={(e) => void handleRouteSkills(e)}
                >
                  <input
                    className="vibe-ws-input"
                    type="text"
                    aria-label="输入研究问题测试按需技能路由"
                    placeholder="例如：复现红利低波策略并做三表估值与上实盘前风控核查…"
                    value={skillQuery}
                    onChange={(e) => setSkillQuery(e.target.value)}
                  />
                  <Button type="submit" variant="primary" size="sm" pending={routingSkills}>
                    <ShellIcon name="spark" />
                    <span>路由</span>
                  </Button>
                </form>

                {skillRoute ? (
                  <>
                    <div className="vibe-ws-budget-strip">
                      <div className="vibe-ws-budget-item">
                        <span className="vibe-ws-budget-label">已装载技能</span>
                        <span className="vibe-ws-budget-num">
                          {skillRoute.selected_skill_ids.length} / {skillRoute.catalog_size}
                        </span>
                      </div>
                      <div className="vibe-ws-budget-item">
                        <span className="vibe-ws-budget-label">按需 Prompt 预算</span>
                        <span className="vibe-ws-budget-num">
                          {skillRoute.budget.selected_tokens} tok
                        </span>
                      </div>
                      <div className="vibe-ws-budget-item">
                        <span className="vibe-ws-budget-label">较全量节省</span>
                        <span className="vibe-ws-budget-num">
                          -{skillRoute.budget.tokens_saved} ({skillRoute.budget.savings_pct}%)
                        </span>
                      </div>
                    </div>

                    <div className="vibe-ws-skill-cards">
                      {skillRoute.selected_skills.map((sk) => (
                        <article key={sk.skill_id} className="vibe-ws-skill-card">
                          <div className="vibe-ws-skill-card-head">
                            <span className="vibe-ws-skill-name">
                              {sk.name}（{sk.skill_id}）
                            </span>
                            <Badge tone="neutral">{sk.estimated_tokens} tok</Badge>
                          </div>
                          <div className="vibe-ws-skill-tools">
                            MCP Tools: {sk.required_mcp_tools.join(', ')}
                          </div>
                          <ul className="vibe-ws-sop-list">
                            {sk.sop_steps.map((step, idx) => (
                              <li key={`${sk.skill_id}-step-${idx}`}>{step}</li>
                            ))}
                          </ul>
                        </article>
                      ))}
                    </div>

                    <pre className="vibe-ws-code-preview">
                      <code>{skillRoute.prompt_snippet}</code>
                    </pre>
                  </>
                ) : (
                  <StateView variant="empty" title="按需技能路由就绪">
                    输入投研问题即可仅加载最相关的 1–2 个精炼 SOP 与 MCP
                    工具，避免全量提示词膨胀。
                  </StateView>
                )}
              </div>
            ) : null}
          </div>
        </div>
      )}
    </section>
  );
}

export default VibeWorkspaceSplitPane;
