import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  StateView,
  StatusBanner,
  Tabs,
} from '../components';
import { ShellIcon } from '../icons';
import '../styles/vibe-institute-org.css';
import {
  INSTITUTE_API_BASE,
  createInstituteTask,
  fetchAgentRuns,
  formatRelativeTime,
  instituteFetchJson,
  sendAgentMessage,
} from './api';
import type {
  CreateAgentPayload,
  InstituteAgent,
  InstituteConnector,
  InstituteModelOption,
  InstituteRun,
  InstituteSkill,
  InstituteSmokeStatus,
  InstituteTask,
  UpdateAgentPayload,
} from './types';

export interface InstituteOrgViewProps {
  agents: InstituteAgent[];
  skills: InstituteSkill[];
  connectors: InstituteConnector[];
  runs: InstituteRun[];
  availableModels: InstituteModelOption[];
  initialAgentId?: string | null;
  onClearInitialAgent?: () => void;
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onCreateAgent: (payload: CreateAgentPayload) => Promise<void>;
  onUpdateAgent: (agentId: string, payload: UpdateAgentPayload) => Promise<void>;
  tasks?: InstituteTask[];
  busy?: boolean;
}

type AgentFilterKey = 'all' | 'active' | 'paused' | 'error' | 'built_in';
type OrgDisplayMode = 'tree' | 'list';
type AgentDetailSection =
  | 'overview'
  | 'instructions'
  | 'skills'
  | 'runtime'
  | 'tools'
  | 'permissions'
  | 'budgets'
  | 'runs'
  | 'activity';
type WizardStage = 'closed' | 'step1_name' | 'step2_adapter' | 'step3_configure';
type WizardStep3Pane = 'configure' | 'confirm';

interface OrgTreeNode {
  agent: InstituteAgent;
  children: OrgTreeNode[];
}

interface AdapterPreset {
  id: string;
  label: string;
  runtimeValue: string;
  icon: string;
  summary: string;
  tag: string;
}

const MIN_ZOOM = 0.35;
const MAX_ZOOM = 1.8;
const ZOOM_STEP = 0.15;

const TONE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'accent', label: '主题色' },
  { value: 'ocean', label: '深海蓝' },
  { value: 'grove', label: '林木绿' },
  { value: 'iris', label: '鸢尾紫' },
  { value: 'ember', label: '琥珀橙' },
  { value: 'rose', label: '绯红' },
  { value: 'neutral', label: '中性灰' },
];

const DIVISION_PRESETS = ['投委会', '总量研究', '产业研究', '独立制衡', '能力中枢'] as const;

const ADAPTER_PRESETS: ReadonlyArray<AdapterPreset> = [
  {
    id: 'claude_code',
    label: 'Claude Code',
    runtimeValue: 'Claude Code',
    icon: 'terminal',
    summary: 'Anthropic 深度推理与长文投研代理，支持工具编排。',
    tag: 'External CLI',
  },
  {
    id: 'codex',
    label: 'Codex',
    runtimeValue: 'Codex',
    icon: 'code',
    summary: 'OpenAI 自主代码、因子脚本与数据验真执行代理。',
    tag: 'External CLI',
  },
  {
    id: 'gemini_cli',
    label: 'Gemini CLI',
    runtimeValue: 'Gemini CLI',
    icon: 'spark',
    summary: '超长上下文研报、公告与多财报横向对比代理。',
    tag: 'External CLI',
  },
  {
    id: 'cursor',
    label: 'Cursor',
    runtimeValue: 'Cursor',
    icon: 'layers',
    summary: '面向代码库与量化策略迭代的协同研究代理。',
    tag: 'IDE Agent',
  },
  {
    id: 'openai_compatible',
    label: 'OpenAI-Compatible',
    runtimeValue: 'OpenAI-Compatible',
    icon: 'globe',
    summary: '复用 RWB 系统已配置的兼容接口与推理模型 Profile。',
    tag: 'API Runtime',
  },
  {
    id: 'ollama',
    label: 'Ollama / 本地模型',
    runtimeValue: 'Ollama Local',
    icon: 'cpu',
    summary: '本机私有化零出网推理，保护敏感投研逻辑与持仓数据。',
    tag: 'Local LLM',
  },
  {
    id: 'rwb_fingpt',
    label: 'RWB FinGPT Harness',
    runtimeValue: 'RWB FinGPT',
    icon: 'robot',
    summary: 'RWB 内置投研编排内核，自动挂载 WorkDisk 与 F5 证据链。',
    tag: 'Built-in',
  },
  {
    id: 'polars_pit',
    label: 'Polars/PIT 确定性引擎',
    runtimeValue: 'Polars/PIT',
    icon: 'database',
    summary: '0-Token 毫秒级无未来函数回测、资金流与筹码扫描引擎。',
    tag: '0-Token PIT',
  },
  {
    id: 'paperclip_runner',
    label: 'Paperclip Runner',
    runtimeValue: 'Paperclip Runner',
    icon: 'paperclip',
    summary: '标准化定时巡检、工单自动派发与审计留痕执行器。',
    tag: 'Orchestrator',
  },
];

const DETAIL_NAV_GROUPS: ReadonlyArray<{
  heading: string;
  items: ReadonlyArray<{ id: AgentDetailSection; label: string; icon: string }>;
}> = [
  {
    heading: 'AGENT',
    items: [
      { id: 'overview', label: '概览 Overview', icon: 'grid' },
      { id: 'instructions', label: '指令 Instructions', icon: 'document' },
      { id: 'skills', label: '技能 Skills', icon: 'spark' },
    ],
  },
  {
    heading: 'RUNTIME',
    items: [
      { id: 'runtime', label: '运行引擎 Runtime', icon: 'cpu' },
      { id: 'tools', label: '工具 Tools', icon: 'plug' },
    ],
  },
  {
    heading: 'GOVERNANCE',
    items: [
      { id: 'permissions', label: '权限与信任', icon: 'shield' },
      { id: 'budgets', label: '预算 Budgets', icon: 'gauge' },
    ],
  },
  {
    heading: 'AUDIT',
    items: [
      { id: 'runs', label: '运行记录 Runs', icon: 'activity' },
      { id: 'activity', label: '动态 Activity', icon: 'history' },
    ],
  },
];

function getAgentInitials(name: string): string {
  const clean = String(name || '').trim();
  if (!clean) return 'AG';
  if (/[\u4e00-\u9fff]/.test(clean)) return clean.slice(0, 2);
  const parts = clean.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0] || ''}${parts[1][0] || ''}`.toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

function getAgentStatusMeta(status: string): {
  label: string;
  shortCode: string;
  tone: 'success' | 'warning' | 'danger' | 'neutral';
  icon: string;
} {
  const s = String(status || '').toLowerCase();
  if (s === 'active' || s === 'running') {
    return { label: '运行中', shortCode: 'active', tone: 'success', icon: 'checkCircle' };
  }
  if (s === 'paused') {
    return { label: '已暂停', shortCode: 'paused', tone: 'warning', icon: 'pause' };
  }
  if (s === 'error' || s === 'failed') {
    return { label: '异常', shortCode: 'error', tone: 'danger', icon: 'errorCircle' };
  }
  return { label: '待命', shortCode: 'idle', tone: 'neutral', icon: 'clock' };
}

function getConnectorStatusMeta(status: string): {
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'neutral';
} {
  const s = String(status || '').toLowerCase();
  if (s === 'connected' || s === 'ready' || s === 'active') {
    return { label: '已连接', tone: 'success' };
  }
  if (s === 'error' || s === 'failed') {
    return { label: '异常', tone: 'danger' };
  }
  return { label: '待配置', tone: 'warning' };
}

function getRunStatusMeta(status?: string | null): {
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'info' | 'neutral';
  icon: string;
} {
  const s = String(status || '').toLowerCase();
  if (s === 'succeeded' || s === 'done' || s === 'passed' || s === 'completed') {
    return { label: 'succeeded', tone: 'success', icon: 'checkCircle' };
  }
  if (s === 'running' || s === 'in_progress') {
    return { label: 'running', tone: 'info', icon: 'activity' };
  }
  if (s === 'failed' || s === 'error') {
    return { label: 'failed', tone: 'danger', icon: 'errorCircle' };
  }
  return { label: status || 'recorded', tone: 'neutral', icon: 'clock' };
}

function formatTriggerLabel(trigger?: string | null): string {
  const t = String(trigger || '').toLowerCase();
  if (t === 'chat') return '对话触发';
  if (t === 'task') return '工单执行';
  if (t === 'smoke') return '集成自检';
  if (t === 'routine') return '定时巡检';
  return trigger || '任务执行';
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

function buildOrgForest(agents: InstituteAgent[]): OrgTreeNode[] {
  const byId = new Map<string, InstituteAgent>();
  agents.forEach((a) => byId.set(a.id, a));

  const childrenMap = new Map<string, InstituteAgent[]>();
  const roots: InstituteAgent[] = [];

  agents.forEach((agent) => {
    const pid = agent.parent_id ? String(agent.parent_id) : '';
    if (pid && pid !== agent.id && byId.has(pid)) {
      const list = childrenMap.get(pid) || [];
      list.push(agent);
      childrenMap.set(pid, list);
    } else {
      roots.push(agent);
    }
  });

  const visited = new Set<string>();
  const buildNode = (agent: InstituteAgent): OrgTreeNode => {
    visited.add(agent.id);
    const rawKids = childrenMap.get(agent.id) || [];
    const kids: OrgTreeNode[] = [];
    for (const kid of rawKids) {
      if (!visited.has(kid.id)) {
        kids.push(buildNode(kid));
      }
    }
    return { agent, children: kids };
  };

  const forest = roots.filter((r) => !visited.has(r.id)).map(buildNode);
  for (const agent of agents) {
    if (!visited.has(agent.id)) {
      forest.push(buildNode(agent));
    }
  }
  return forest;
}

function collectDescendantIds(agentId: string, agents: InstituteAgent[]): Set<string> {
  const result = new Set<string>([agentId]);
  let expanded = true;
  while (expanded) {
    expanded = false;
    for (const agent of agents) {
      if (agent.parent_id && result.has(agent.parent_id) && !result.has(agent.id)) {
        result.add(agent.id);
        expanded = true;
      }
    }
  }
  return result;
}

function clampZoom(val: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.round(val * 100) / 100));
}

function OrgNodeCard({
  agent,
  selected,
  onSelect,
}: {
  agent: InstituteAgent;
  selected: boolean;
  onSelect: (agentId: string) => void;
}) {
  const engineLabel =
    agent.model_id && agent.model_id !== 'auto'
      ? agent.model_id
      : agent.runtime || 'Polars/PIT';
  const bioText = agent.bio || '等待配置职责说明';

  return (
    <button
      type="button"
      className={[
        'inst-org-node',
        selected ? 'is-selected' : '',
        agent.status === 'paused' ? 'is-paused' : '',
        agent.status === 'error' ? 'is-error' : '',
      ]
        .filter(Boolean)
        .join(' ')}
      data-agent-id={agent.id}
      aria-pressed={selected}
      onClick={(event) => {
        event.stopPropagation();
        onSelect(agent.id);
      }}
    >
      <div className="inst-org-node-head">
        <span
          className="inst-org-avatar inst-org-node-avatar"
          data-tone={agent.avatar_tone || 'accent'}
          aria-hidden="true"
        >
          {getAgentInitials(agent.name)}
        </span>
        <div className="inst-org-node-ident">
          <span className="inst-org-node-name" data-tooltip={agent.name}>
            {agent.name}
          </span>
          <span className="inst-org-node-role" data-tooltip={agent.role_title}>
            {agent.role_title}
          </span>
          <span className="inst-org-node-engine" data-tooltip={engineLabel}>
            {engineLabel}
          </span>
        </div>
      </div>

      <p className="inst-org-node-bio" data-tooltip={bioText}>
        {bioText}
      </p>
    </button>
  );
}

function OrgTreeBranch({
  node,
  selectedId,
  onSelect,
}: {
  node: OrgTreeNode;
  selectedId: string | null;
  onSelect: (agentId: string) => void;
}) {
  const hasChildren = node.children.length > 0;
  const usePairedSpine =
    hasChildren &&
    node.children.length >= 4 &&
    node.children.every((child) => child.children.length === 0);

  return (
    <div className="inst-org-tree-branch">
      <OrgNodeCard
        agent={node.agent}
        selected={selectedId === node.agent.id}
        onSelect={onSelect}
      />

      {hasChildren ? (
        usePairedSpine ? (
          <div className="inst-org-spine-wrap">
            <ul className="inst-org-spine-grid">
              {node.children.map((child) => (
                <li key={child.agent.id} className="inst-org-spine-item">
                  <OrgNodeCard
                    agent={child.agent}
                    selected={selectedId === child.agent.id}
                    onSelect={onSelect}
                  />
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="inst-org-tree-children-wrap">
            <ul className="inst-org-tree-children">
              {node.children.map((child) => (
                <li key={child.agent.id} className="inst-org-tree-item">
                  <OrgTreeBranch node={child} selectedId={selectedId} onSelect={onSelect} />
                </li>
              ))}
            </ul>
          </div>
        )
      ) : null}
    </div>
  );
}

export function InstituteOrgView({
  agents,
  skills,
  connectors,
  runs,
  availableModels,
  initialAgentId,
  onClearInitialAgent,
  onOpenChat,
  onOpenTask,
  onCreateAgent,
  onUpdateAgent,
  tasks,
  busy = false,
}: InstituteOrgViewProps) {
  const [filter, setFilter] = useState<AgentFilterKey>('all');
  const [viewMode, setViewMode] = useState<OrgDisplayMode>('tree');
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [detailSection, setDetailSection] = useState<AgentDetailSection>('overview');

  // Canvas zoom & pan state
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [transform, setTransform] = useState({ x: 24, y: 24, scale: 0.8 });
  const [isPanning, setIsPanning] = useState(false);
  const [animateStage, setAnimateStage] = useState(false);
  const panOriginRef = useRef<{
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  } | null>(null);
  const didAutoFitRef = useRef(false);

  // Detail editing state
  const [draftRole, setDraftRole] = useState('');
  const [draftDivision, setDraftDivision] = useState('');
  const [draftParentId, setDraftParentId] = useState('');
  const [draftRuntime, setDraftRuntime] = useState('');
  const [draftBio, setDraftBio] = useState('');
  const [draftSystemPrompt, setDraftSystemPrompt] = useState('');
  const [draftModelId, setDraftModelId] = useState('auto');
  const [draftBudget, setDraftBudget] = useState('100');
  const [savingDetail, setSavingDetail] = useState(false);
  const [togglingKey, setTogglingKey] = useState<string | null>(null);
  const [runningNow, setRunningNow] = useState(false);
  const [detailNotice, setDetailNotice] = useState<{ tone: 'success' | 'danger'; text: string } | null>(
    null,
  );

  // Quick dispatch task modal from agent detail header
  const [dispatchOpen, setDispatchOpen] = useState(false);
  const [dispatchTitle, setDispatchTitle] = useState('');
  const [dispatchDesc, setDispatchDesc] = useState('');
  const [dispatchPriority, setDispatchPriority] = useState<'high' | 'medium' | 'low'>('medium');
  const [dispatching, setDispatching] = useState(false);

  // Per-agent runs
  const [agentRuns, setAgentRuns] = useState<InstituteRun[]>([]);
  const [loadingRuns, setLoadingRuns] = useState(false);

  // 3-step "+ New Agent" Paperclip Wizard state
  const [wizardStage, setWizardStage] = useState<WizardStage>('closed');
  const [wizardStep3Pane, setWizardStep3Pane] = useState<WizardStep3Pane>('configure');
  const [newName, setNewName] = useState('');
  const [newRole, setNewRole] = useState('');
  const [newDivision, setNewDivision] = useState<string>('产业研究');
  const [newParentId, setNewParentId] = useState<string>('');
  const [newAdapterId, setNewAdapterId] = useState<string>('rwb_fingpt');
  const [newModelId, setNewModelId] = useState<string>('auto');
  const [newCredentialMode, setNewCredentialMode] = useState<string>('rwb_system_default');
  const [newTone, setNewTone] = useState<string>('ocean');
  const [newBio, setNewBio] = useState('');
  const [newSkillIds, setNewSkillIds] = useState<string[]>([]);
  const [newConnectorIds, setNewConnectorIds] = useState<string[]>([]);
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [testingAgent, setTestingAgent] = useState(false);
  const [testResult, setTestResult] = useState<{
    ok: boolean;
    summary: string;
    durationMs: number;
    checks?: InstituteSmokeStatus['checks'];
  } | null>(null);

  const agentById = useMemo(() => {
    const map = new Map<string, InstituteAgent>();
    agents.forEach((a) => map.set(a.id, a));
    return map;
  }, [agents]);

  const skillById = useMemo(() => {
    const map = new Map<string, InstituteSkill>();
    skills.forEach((s) => map.set(s.id, s));
    return map;
  }, [skills]);

  const counts = useMemo(() => {
    let active = 0;
    let paused = 0;
    let error = 0;
    let builtIn = 0;
    for (const a of agents) {
      if (a.status === 'active') active += 1;
      else if (a.status === 'paused') paused += 1;
      else if (a.status === 'error') error += 1;
      if (a.built_in) builtIn += 1;
    }
    return { all: agents.length, active, paused, error, built_in: builtIn };
  }, [agents]);

  const filteredAgents = useMemo(() => {
    if (filter === 'all') return agents;
    if (filter === 'built_in') return agents.filter((a) => Boolean(a.built_in));
    return agents.filter((a) => a.status === filter);
  }, [agents, filter]);

  const forest = useMemo(() => buildOrgForest(filteredAgents), [filteredAgents]);

  const selectedAgent = useMemo(
    () => (selectedAgentId ? agentById.get(selectedAgentId) || null : null),
    [selectedAgentId, agentById],
  );

  const directReports = useMemo(() => {
    if (!selectedAgent) return [];
    return agents.filter((a) => a.parent_id === selectedAgent.id);
  }, [agents, selectedAgent]);

  const modelOptions = useMemo(() => {
    const base =
      Array.isArray(availableModels) && availableModels.length > 0
        ? availableModels
        : [
            { id: 'auto', label: '自动匹配 RWB 运行时', provider: 'RWB', ready: true },
            {
              id: 'local_deterministic',
              label: '本机 PIT 确定性引擎',
              provider: 'Local',
              ready: true,
            },
          ];
    if (draftModelId && !base.some((m) => m.id === draftModelId)) {
      return [...base, { id: draftModelId, label: draftModelId, provider: 'Custom', ready: true }];
    }
    return base;
  }, [availableModels, draftModelId]);

  const selectedAdapter = useMemo(
    () => ADAPTER_PRESETS.find((a) => a.id === newAdapterId) || ADAPTER_PRESETS[6],
    [newAdapterId],
  );

  // Auto-open Agent Detail Page when navigated from Chat gear button or sidebar agent click
  useEffect(() => {
    if (!initialAgentId) return;
    if (agentById.has(initialAgentId)) {
      setWizardStage('closed');
      setSelectedAgentId(initialAgentId);
      setDetailSection('instructions');
      setDetailNotice(null);
      onClearInitialAgent?.();
    }
  }, [initialAgentId, agentById, onClearInitialAgent]);

  // Sync draft fields when selectedAgent changes
  useEffect(() => {
    if (!selectedAgent) return;
    setDraftRole(selectedAgent.role_title || '');
    setDraftDivision(selectedAgent.division || '');
    setDraftParentId(selectedAgent.parent_id || '');
    setDraftRuntime(selectedAgent.runtime || 'Polars/PIT');
    setDraftBio(selectedAgent.bio || '');
    setDraftSystemPrompt(selectedAgent.system_prompt || '');
    setDraftModelId(selectedAgent.model_id || 'auto');
    setDraftBudget(
      typeof selectedAgent.budget_limit_cny === 'number' &&
        Number.isFinite(selectedAgent.budget_limit_cny)
        ? String(selectedAgent.budget_limit_cny)
        : '100',
    );
    setDetailNotice(null);
  }, [
    selectedAgent?.id,
    selectedAgent?.role_title,
    selectedAgent?.division,
    selectedAgent?.parent_id,
    selectedAgent?.runtime,
    selectedAgent?.bio,
    selectedAgent?.system_prompt,
    selectedAgent?.model_id,
    selectedAgent?.budget_limit_cny,
  ]);

  // Fetch per-agent runs whenever an agent detail page is open
  const refreshAgentRuns = useCallback(
    async (agentId: string) => {
      setLoadingRuns(true);
      try {
        const res = await fetchAgentRuns(agentId);
        if (Array.isArray(res?.runs)) {
          setAgentRuns(res.runs);
        }
      } catch {
        // Keep seeded runs from workspace payload
      } finally {
        setLoadingRuns(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (!selectedAgent) {
      setAgentRuns([]);
      return;
    }
    const seeded = (runs || []).filter((r) => r.agent_id === selectedAgent.id);
    setAgentRuns(seeded);
    void refreshAgentRuns(selectedAgent.id);
  }, [selectedAgent?.id, runs, refreshAgentRuns]);

  const openWizard = () => {
    const defaultParent =
      agents.find((a) => a.id === 'industry_director')?.id ||
      agents.find((a) => !a.parent_id)?.id ||
      agents[0]?.id ||
      '';
    setNewName('');
    setNewRole('');
    setNewDivision('产业研究');
    setNewParentId(defaultParent);
    setNewAdapterId('rwb_fingpt');
    setNewModelId(availableModels?.[0]?.id || 'auto');
    setNewCredentialMode('rwb_system_default');
    setNewTone('ocean');
    setNewBio('');
    setNewSkillIds([]);
    setNewConnectorIds([]);
    setCreateError(null);
    setTestResult(null);
    setWizardStep3Pane('configure');
    setWizardStage('step1_name');
  };

  const closeWizard = () => {
    setWizardStage('closed');
    setCreateError(null);
  };

  const fitToView = useCallback((smooth = true) => {
    const canvas = canvasRef.current;
    const stage = stageRef.current;
    if (!canvas || !stage) return;
    const cw = canvas.clientWidth;
    const ch = canvas.clientHeight;
    const sw = stage.scrollWidth;
    const sh = stage.scrollHeight;
    if (cw <= 0 || ch <= 0 || sw <= 0 || sh <= 0) return;

    const padX = 24;
    const padY = 20;
    const scaleX = (cw - padX * 2) / sw;
    const scaleY = (ch - padY * 2) / sh;
    const nextScale = clampZoom(Math.min(1.06, Math.max(0.54, Math.min(scaleX, scaleY))));
    const nextX = Math.round((cw - sw * nextScale) / 2);
    const nextY = Math.max(16, Math.round((ch - sh * nextScale) / 2));

    setAnimateStage(smooth);
    setTransform({ x: nextX, y: nextY, scale: nextScale });
  }, []);

  const isCanvasActive =
    !selectedAgent && wizardStage !== 'step3_configure' && viewMode === 'tree';
  const lastCanvasSizeRef = useRef<{ w: number; h: number }>({ w: 0, h: 0 });

  useLayoutEffect(() => {
    if (!isCanvasActive || forest.length === 0) return;
    if (!didAutoFitRef.current) {
      didAutoFitRef.current = true;
      fitToView(false);
    }
  }, [isCanvasActive, forest.length, fitToView]);

  useEffect(() => {
    if (!isCanvasActive || forest.length === 0) return;
    const id = window.requestAnimationFrame(() => fitToView(false));
    return () => window.cancelAnimationFrame(id);
  }, [filter, isCanvasActive, forest.length, fitToView]);

  useEffect(() => {
    if (!isCanvasActive || forest.length === 0) return;
    const canvas = canvasRef.current;
    if (!canvas || typeof ResizeObserver === 'undefined') return;
    let rafId = 0;
    const ro = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const w = Math.round(entry.contentRect.width);
      const h = Math.round(entry.contentRect.height);
      const prev = lastCanvasSizeRef.current;
      if (w <= 0 || h <= 0) return;
      if (Math.abs(w - prev.w) < 8 && Math.abs(h - prev.h) < 8) return;
      lastCanvasSizeRef.current = { w, h };
      if (rafId) window.cancelAnimationFrame(rafId);
      rafId = window.requestAnimationFrame(() => fitToView(prev.w > 0));
    });
    ro.observe(canvas);
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      ro.disconnect();
    };
  }, [isCanvasActive, forest.length, fitToView]);

  const applyZoomDelta = useCallback((delta: number) => {
    const canvas = canvasRef.current;
    setAnimateStage(true);
    setTransform((prev) => {
      const nextScale = clampZoom(prev.scale + delta);
      if (nextScale === prev.scale || !canvas) return prev;
      const cx = canvas.clientWidth / 2;
      const cy = canvas.clientHeight / 2;
      const ratio = nextScale / prev.scale;
      return {
        x: Math.round(cx - (cx - prev.x) * ratio),
        y: Math.round(cy - (cy - prev.y) * ratio),
        scale: nextScale,
      };
    });
  }, []);

  const handleCanvasWheel = useCallback((event: React.WheelEvent<HTMLDivElement>) => {
    if (event.ctrlKey || event.metaKey) {
      event.preventDefault();
      const canvas = canvasRef.current;
      const rect = canvas?.getBoundingClientRect();
      const mx = rect ? event.clientX - rect.left : 0;
      const my = rect ? event.clientY - rect.top : 0;
      const factor = event.deltaY < 0 ? 0.1 : -0.1;
      setAnimateStage(false);
      setTransform((prev) => {
        const nextScale = clampZoom(prev.scale + factor);
        if (nextScale === prev.scale) return prev;
        const ratio = nextScale / prev.scale;
        return {
          x: Math.round(mx - (mx - prev.x) * ratio),
          y: Math.round(my - (my - prev.y) * ratio),
          scale: nextScale,
        };
      });
      return;
    }
    setAnimateStage(false);
    setTransform((prev) => ({
      ...prev,
      x: Math.round(prev.x - event.deltaX),
      y: Math.round(prev.y - event.deltaY),
    }));
  }, []);

  const handlePointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (event.button !== 0) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('button, a, input, select, textarea, .inst-org-zoom-controls')) {
        return;
      }
      setAnimateStage(false);
      setIsPanning(true);
      panOriginRef.current = {
        startX: event.clientX,
        startY: event.clientY,
        origX: transform.x,
        origY: transform.y,
      };
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    [transform.x, transform.y],
  );

  const handlePointerMove = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    const origin = panOriginRef.current;
    if (!origin) return;
    const dx = event.clientX - origin.startX;
    const dy = event.clientY - origin.startY;
    setTransform((prev) => ({
      ...prev,
      x: Math.round(origin.origX + dx),
      y: Math.round(origin.origY + dy),
    }));
  }, []);

  const handlePointerUp = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    if (!panOriginRef.current) return;
    panOriginRef.current = null;
    setIsPanning(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }, []);

  const enterAgentDetail = useCallback(
    (agentId: string, section: AgentDetailSection = 'overview') => {
      setWizardStage('closed');
      setSelectedAgentId(agentId);
      setDetailSection(section);
      setDetailNotice(null);
    },
    [],
  );

  const forbiddenParentIds = useMemo(
    () => (selectedAgent ? collectDescendantIds(selectedAgent.id, agents) : new Set<string>()),
    [selectedAgent, agents],
  );

  const handleSaveAgentPatch = async (patch: UpdateAgentPayload, successText: string) => {
    if (!selectedAgent) return;
    setSavingDetail(true);
    setDetailNotice(null);
    try {
      await onUpdateAgent(selectedAgent.id, patch);
      setDetailNotice({ tone: 'success', text: successText });
    } catch (err) {
      setDetailNotice({
        tone: 'danger',
        text: err instanceof Error ? err.message : '保存失败，请重试',
      });
    } finally {
      setSavingDetail(false);
    }
  };

  const handleToggleAgentStatus = async (agent: InstituteAgent) => {
    const nextStatus = agent.status === 'paused' ? 'active' : 'paused';
    setTogglingKey(`status:${agent.id}`);
    try {
      await onUpdateAgent(agent.id, { status: nextStatus });
    } finally {
      setTogglingKey(null);
    }
  };

  const handleToggleSkillBinding = async (agent: InstituteAgent, skillId: string) => {
    const current = Array.isArray(agent.skill_ids) ? agent.skill_ids : [];
    const next = current.includes(skillId)
      ? current.filter((id) => id !== skillId)
      : [...current, skillId];
    setTogglingKey(`skill:${skillId}`);
    try {
      await onUpdateAgent(agent.id, { skill_ids: next });
    } finally {
      setTogglingKey(null);
    }
  };

  const handleToggleConnectorBinding = async (agent: InstituteAgent, connectorId: string) => {
    const current = Array.isArray(agent.connector_ids) ? agent.connector_ids : [];
    const next = current.includes(connectorId)
      ? current.filter((id) => id !== connectorId)
      : [...current, connectorId];
    setTogglingKey(`conn:${connectorId}`);
    try {
      await onUpdateAgent(agent.id, { connector_ids: next });
    } finally {
      setTogglingKey(null);
    }
  };

  const handleRunAgentNow = async () => {
    if (!selectedAgent || runningNow) return;
    setRunningNow(true);
    setDetailNotice(null);
    try {
      await sendAgentMessage(selectedAgent.id, {
        content: '请立即执行当前覆盖领域的例行投研巡检，并汇报最新量化证据与核心结论。',
      });
      await refreshAgentRuns(selectedAgent.id);
      setDetailNotice({ tone: 'success', text: `${selectedAgent.name} 已完成实时运行并写入最新 Run 记录。` });
    } catch (err) {
      setDetailNotice({
        tone: 'danger',
        text: err instanceof Error ? err.message : '触发运行失败',
      });
    } finally {
      setRunningNow(false);
    }
  };

  const handleDispatchTask = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!selectedAgent || !dispatchTitle.trim()) return;
    setDispatching(true);
    try {
      const res = await createInstituteTask({
        title: dispatchTitle.trim(),
        description: dispatchDesc.trim() || undefined,
        agent_id: selectedAgent.id,
        priority: dispatchPriority,
      });
      setDispatchTitle('');
      setDispatchDesc('');
      setDispatchPriority('medium');
      setDispatchOpen(false);
      if (res?.task?.id) {
        onOpenTask(res.task.id);
      }
    } catch (err) {
      setDetailNotice({
        tone: 'danger',
        text: err instanceof Error ? err.message : '派发任务失败',
      });
    } finally {
      setDispatching(false);
    }
  };

  const handleWizardRunTest = async () => {
    if (testingAgent) return;
    setTestingAgent(true);
    setTestResult(null);
    const started = performance.now();
    try {
      const res = await instituteFetchJson<{ ok: boolean; smoke_status?: InstituteSmokeStatus }>(
        `${INSTITUTE_API_BASE}/smoke`,
        { method: 'POST', body: JSON.stringify({}) },
      );
      const smoke = res?.smoke_status;
      const elapsed = smoke?.duration_ms ?? Math.round(performance.now() - started);
      setTestResult({
        ok: Boolean(res?.ok && smoke?.status !== 'failed'),
        summary: smoke
          ? `${smoke.passed_count}/${smoke.total_count} 项检查通过 · 适配器 ${selectedAdapter.label} 可接入`
          : `连通性自检通过 · ${selectedAdapter.label}`,
        durationMs: elapsed,
        checks: smoke?.checks,
      });
    } catch (err) {
      setTestResult({
        ok: false,
        summary: err instanceof Error ? err.message : '连通性检查失败',
        durationMs: Math.round(performance.now() - started),
      });
    } finally {
      setTestingAgent(false);
    }
  };

  const handleCompleteWizardCreate = async () => {
    const trimmedName = newName.trim();
    if (!trimmedName) {
      setCreateError('请输入研究员名称');
      return;
    }
    setCreateError(null);
    setCreating(true);
    try {
      await onCreateAgent({
        name: trimmedName,
        role_title: newRole.trim() || `${selectedAdapter.label} 研究员`,
        division: newDivision.trim() || '产业研究',
        parent_id: newParentId || null,
        bio: newBio.trim() || `基于 ${selectedAdapter.label} 运行的专项投研研究员。`,
        runtime: selectedAdapter.runtimeValue,
        model_id: newModelId || 'auto',
        avatar_tone: newTone,
        skill_ids: newSkillIds,
        connector_ids: newConnectorIds,
      });
      setWizardStage('closed');
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : '创建研究员失败，请重试');
    } finally {
      setCreating(false);
    }
  };

  const filterItems = useMemo(
    () => [
      { value: 'all', label: '全部', badge: counts.all },
      { value: 'active', label: '运行中', badge: counts.active },
      { value: 'paused', label: '已暂停', badge: counts.paused },
      { value: 'error', label: '异常', badge: counts.error },
      { value: 'built_in', label: '内置', badge: counts.built_in },
    ],
    [counts],
  );

  /* ── Mode A: Wizard Step 3 Full Page (`AGENTS > 新建研究员`) ────────────── */
  if (wizardStage === 'step3_configure') {
    return (
      <section className="inst-org-view" aria-label="新建研究员配置">
        <div className="inst-org-breadcrumb-bar">
          <nav className="inst-org-breadcrumb" aria-label="面包屑导航">
            <button type="button" className="inst-org-crumb-btn" onClick={closeWizard}>
              AGENTS
            </button>
            <ShellIcon name="chevronRight" className="inst-org-status-icon" />
            <span className="inst-org-crumb-current">新建研究员</span>
          </nav>
          <div className="inst-org-toolbar-right">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setWizardStage('step2_adapter')}
            >
              <ShellIcon name="arrowLeft" className="inst-org-btn-icon" />
              <span>更换适配器</span>
            </Button>
          </div>
        </div>

        <div className="inst-org-wizard-page">
          <aside className="inst-org-wizard-rail" aria-label="配置步骤">
            <button
              type="button"
              className={`inst-org-wizard-step-btn${wizardStep3Pane === 'configure' ? ' is-active' : ''}`}
              onClick={() => setWizardStep3Pane('configure')}
            >
              <span className="inst-org-wizard-step-num">1</span>
              <span>配置 Configure</span>
            </button>
            <button
              type="button"
              className={`inst-org-wizard-step-btn${wizardStep3Pane === 'confirm' ? ' is-active' : ''}`}
              onClick={() => setWizardStep3Pane('confirm')}
            >
              <span className="inst-org-wizard-step-num">2</span>
              <span>确认 Confirmation</span>
            </button>
          </aside>

          <div className="inst-org-wizard-main">
            <header className="inst-org-detail-hero">
              <div className="inst-org-detail-hero-left">
                <span
                  className="inst-org-avatar inst-org-detail-avatar"
                  data-tone={newTone}
                  aria-hidden="true"
                >
                  {getAgentInitials(newName || '新研')}
                </span>
                <div className="inst-org-detail-hero-copy">
                  <h2 className="inst-org-detail-name">{newName || '未命名研究员'}</h2>
                  <span className="inst-org-detail-sub">
                    {selectedAdapter.label} · {newDivision} · {selectedAdapter.tag}
                  </span>
                </div>
              </div>
              <Button
                variant="primary"
                size="sm"
                pending={creating}
                disabled={busy}
                data-testid="inst-create-agent-submit"
                onClick={() => void handleCompleteWizardCreate()}
              >
                <ShellIcon name="check" className="inst-org-btn-icon" />
                <span>完成创建</span>
              </Button>
            </header>

            {createError ? (
              <StatusBanner tone="danger" onDismiss={() => setCreateError(null)}>
                {createError}
              </StatusBanner>
            ) : null}

            {wizardStep3Pane === 'configure' ? (
              <div className="inst-org-wizard-sections">
                <div className="inst-org-detail-card">
                  <h3 className="inst-org-detail-card-title">身份与汇报关系</h3>
                  <div className="inst-org-form-grid">
                    <Field label="研究员名称" required>
                      {(attrs) => (
                        <input
                          {...attrs}
                          className="inst-org-input"
                          value={newName}
                          onChange={(e) => setNewName(e.currentTarget.value)}
                        />
                      )}
                    </Field>
                    <Field label="岗位头衔">
                      {(attrs) => (
                        <input
                          {...attrs}
                          className="inst-org-input"
                          placeholder="例如：半导体设备首席研究员"
                          value={newRole}
                          onChange={(e) => setNewRole(e.currentTarget.value)}
                        />
                      )}
                    </Field>
                    <Field label="所属部门">
                      {(attrs) => (
                        <input
                          {...attrs}
                          list="inst-org-division-list"
                          className="inst-org-input"
                          value={newDivision}
                          onChange={(e) => setNewDivision(e.currentTarget.value)}
                        />
                      )}
                    </Field>
                    <Field label="汇报上级">
                      {(attrs) => (
                        <select
                          {...attrs}
                          className="inst-org-select"
                          value={newParentId}
                          onChange={(e) => setNewParentId(e.currentTarget.value)}
                        >
                          <option value="">无（顶层节点）</option>
                          {agents.map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.name} · {a.division}
                            </option>
                          ))}
                        </select>
                      )}
                    </Field>
                    <Field label="头像色系" className="inst-org-form-full">
                      {() => (
                        <div className="inst-org-tone-picker" role="radiogroup" aria-label="头像色系">
                          {TONE_OPTIONS.map((opt) => (
                            <button
                              key={opt.value}
                              type="button"
                              className={`inst-org-tone-btn${newTone === opt.value ? ' is-active' : ''}`}
                              onClick={() => setNewTone(opt.value)}
                            >
                              <span>{opt.label}</span>
                            </button>
                          ))}
                        </div>
                      )}
                    </Field>
                    <Field label="核心职责描述" className="inst-org-form-full">
                      {(attrs) => (
                        <textarea
                          {...attrs}
                          className="inst-org-textarea"
                          placeholder="覆盖行业、数据口径、研究框架与风控红线…"
                          value={newBio}
                          onChange={(e) => setNewBio(e.currentTarget.value)}
                        />
                      )}
                    </Field>
                  </div>
                  <datalist id="inst-org-division-list">
                    {DIVISION_PRESETS.map((d) => (
                      <option key={d} value={d} />
                    ))}
                  </datalist>
                </div>

                <div className="inst-org-detail-card">
                  <h3 className="inst-org-detail-card-title">连接与运行环境 Connection & Environment</h3>
                  <div className="inst-org-form-grid">
                    <Field label="已选适配器 Adapter">
                      {(attrs) => (
                        <input
                          {...attrs}
                          className="inst-org-input"
                          readOnly
                          value={`${selectedAdapter.label} (${selectedAdapter.tag})`}
                        />
                      )}
                    </Field>
                    <Field label="运行模型 Model">
                      {(attrs) => (
                        <select
                          {...attrs}
                          className="inst-org-select"
                          value={newModelId}
                          onChange={(e) => setNewModelId(e.currentTarget.value)}
                        >
                          {modelOptions.map((opt) => (
                            <option key={opt.id} value={opt.id}>
                              {opt.label}
                              {opt.provider ? ` (${opt.provider})` : ''}
                              {opt.ready === false ? ' · 待配置' : ''}
                            </option>
                          ))}
                        </select>
                      )}
                    </Field>
                    <Field label="运行环境 Environment">
                      {(attrs) => (
                        <input
                          {...attrs}
                          className="inst-org-input"
                          readOnly
                          value="Default: Local · WorkDisk PIT 只读沙箱"
                        />
                      )}
                    </Field>
                    <Field label="模型凭据来源（安全隔离）">
                      {(attrs) => (
                        <select
                          {...attrs}
                          className="inst-org-select"
                          value={newCredentialMode}
                          onChange={(e) => setNewCredentialMode(e.currentTarget.value)}
                        >
                          <option value="rwb_system_default">复用 RWB 系统已配置凭据</option>
                          <option value="local_pit_only">仅使用本机 0-Token PIT 引擎（无需密钥）</option>
                        </select>
                      )}
                    </Field>
                  </div>
                  <div className="inst-org-security-hint">
                    <ShellIcon name="lock" className="inst-org-status-icon" />
                    <span>
                      遵循密钥安全红线：本页绝不输入或存储明文 API Key。如需新增厂商凭据，请前往{' '}
                      <a className="inst-ops-link" href="#/settings">
                        系统设置 · 模型与凭据
                      </a>
                      。
                    </span>
                  </div>
                </div>

                {skills.length > 0 || connectors.length > 0 ? (
                  <div className="inst-org-detail-card">
                    <h3 className="inst-org-detail-card-title">初始技能与工具绑定</h3>
                    <div className="inst-org-form-grid">
                      {skills.length > 0 ? (
                        <div className="inst-org-section">
                          <div className="inst-org-section-head">
                            <span className="inst-org-section-title">Skills</span>
                            <span className="inst-org-section-count">已选 {newSkillIds.length}</span>
                          </div>
                          <div className="inst-org-modal-check-grid">
                            {skills.map((skill) => (
                              <label key={skill.id} className="inst-org-check-item">
                                <span className="inst-org-check-left">
                                  <span className="inst-org-check-box">
                                    <input
                                      type="checkbox"
                                      checked={newSkillIds.includes(skill.id)}
                                      onChange={() =>
                                        setNewSkillIds((prev) =>
                                          prev.includes(skill.id)
                                            ? prev.filter((id) => id !== skill.id)
                                            : [...prev, skill.id],
                                        )
                                      }
                                    />
                                    <span className="inst-org-check-core" aria-hidden="true" />
                                  </span>
                                  <span className="inst-org-check-label" data-tooltip={skill.name}>
                                    {skill.name}
                                  </span>
                                </span>
                              </label>
                            ))}
                          </div>
                        </div>
                      ) : null}

                      {connectors.length > 0 ? (
                        <div className="inst-org-section">
                          <div className="inst-org-section-head">
                            <span className="inst-org-section-title">Connectors</span>
                            <span className="inst-org-section-count">
                              已选 {newConnectorIds.length}
                            </span>
                          </div>
                          <div className="inst-org-modal-check-grid">
                            {connectors.map((conn) => (
                              <label key={conn.id} className="inst-org-check-item">
                                <span className="inst-org-check-left">
                                  <span className="inst-org-check-box">
                                    <input
                                      type="checkbox"
                                      checked={newConnectorIds.includes(conn.id)}
                                      onChange={() =>
                                        setNewConnectorIds((prev) =>
                                          prev.includes(conn.id)
                                            ? prev.filter((id) => id !== conn.id)
                                            : [...prev, conn.id],
                                        )
                                      }
                                    />
                                    <span className="inst-org-check-core" aria-hidden="true" />
                                  </span>
                                  <span className="inst-org-check-label" data-tooltip={conn.name}>
                                    {conn.name}
                                  </span>
                                </span>
                              </label>
                            ))}
                          </div>
                        </div>
                      ) : null}
                    </div>
                  </div>
                ) : null}

                {/* Test your agent card */}
                <div className="inst-org-detail-card inst-org-test-card">
                  <div className="inst-org-test-card-head">
                    <div>
                      <h3 className="inst-org-detail-card-title">测试你的研究员 Test your agent</h3>
                      <p className="inst-org-detail-card-sub">
                        实测 WorkDisk PIT 数据湖、F5 标注引擎与当前运行时的真实连通状态。
                      </p>
                    </div>
                    <Button
                      variant="secondary"
                      size="sm"
                      pending={testingAgent}
                      data-testid="inst-wizard-run-test-btn"
                      onClick={() => void handleWizardRunTest()}
                    >
                      <ShellIcon name="flask" className="inst-org-btn-icon" />
                      <span>运行测试 Run test</span>
                    </Button>
                  </div>

                  {testResult ? (
                    <div
                      className="inst-org-test-result"
                      data-tone={testResult.ok ? 'success' : 'danger'}
                    >
                      <div className="inst-org-test-result-head">
                        <ShellIcon
                          name={testResult.ok ? 'checkCircle' : 'errorCircle'}
                          className="inst-org-status-icon"
                        />
                        <span>{testResult.summary}</span>
                        <span className="inst-ops-num">{formatDurationMs(testResult.durationMs)}</span>
                      </div>
                      {Array.isArray(testResult.checks) && testResult.checks.length > 0 ? (
                        <div className="inst-org-test-checks">
                          {testResult.checks.map((ck) => (
                            <span key={ck.id} className="inst-org-test-check-chip">
                              <span>{ck.name}</span>
                              <span className="inst-ops-num">{formatDurationMs(ck.duration_ms)}</span>
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              </div>
            ) : (
              <div className="inst-org-detail-card">
                <h3 className="inst-org-detail-card-title">创建前确认 Confirmation</h3>
                <dl className="inst-org-kv-list">
                  <div className="inst-org-kv-row">
                    <dt>研究员名称</dt>
                    <dd>{newName || '--'}</dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>岗位头衔</dt>
                    <dd>{newRole || `${selectedAdapter.label} 研究员`}</dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>所属部门</dt>
                    <dd>{newDivision}</dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>汇报上级</dt>
                    <dd>{newParentId ? agentById.get(newParentId)?.name || newParentId : '顶层节点'}</dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>适配器 / 模型</dt>
                    <dd className="inst-ops-code">
                      {selectedAdapter.label} · {newModelId}
                    </dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>初始绑定</dt>
                    <dd className="inst-ops-num">
                      {newSkillIds.length} Skills · {newConnectorIds.length} Connectors
                    </dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>交易执行锁</dt>
                    <dd>只读投研模式（live_execution_enabled = 0）</dd>
                  </div>
                </dl>
              </div>
            )}

            <div className="inst-org-wizard-footer">
              <Button variant="ghost" size="sm" onClick={closeWizard}>
                取消
              </Button>
              <div className="inst-org-toolbar-right">
                {wizardStep3Pane === 'configure' ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setWizardStep3Pane('confirm')}
                  >
                    <span>下一步：确认</span>
                    <ShellIcon name="arrowRight" className="inst-org-btn-icon" />
                  </Button>
                ) : (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setWizardStep3Pane('configure')}
                  >
                    <ShellIcon name="arrowLeft" className="inst-org-btn-icon" />
                    <span>返回修改</span>
                  </Button>
                )}
                <Button
                  variant="primary"
                  size="sm"
                  pending={creating}
                  disabled={busy}
                  onClick={() => void handleCompleteWizardCreate()}
                >
                  <ShellIcon name="check" className="inst-org-btn-icon" />
                  <span>完成创建 ✓</span>
                </Button>
              </div>
            </div>
          </div>
        </div>
      </section>
    );
  }

  /* ── Mode B: Full 2-Column Agent Detail Page (`AGENTS > <研究员名>`) ─────── */
  if (selectedAgent) {
    const parentAgent = selectedAgent.parent_id ? agentById.get(selectedAgent.parent_id) : null;
    const statusMeta = getAgentStatusMeta(selectedAgent.status);
    const latestRun = agentRuns[0] || null;
    const latestRunMeta = getRunStatusMeta(latestRun?.status);
    const currentBudget =
      typeof selectedAgent.budget_limit_cny === 'number' &&
      Number.isFinite(selectedAgent.budget_limit_cny)
        ? selectedAgent.budget_limit_cny
        : 100;
    const spendCny =
      typeof selectedAgent.spend_cny === 'number' && Number.isFinite(selectedAgent.spend_cny)
        ? selectedAgent.spend_cny
        : 0;
    const spendPct =
      currentBudget > 0 ? Math.min(100, Math.round((spendCny / currentBudget) * 100)) : 0;

    const recentTasksForAgent = (tasks || []).filter((t) => t.agent_id === selectedAgent.id);
    const taskRunsFallback = agentRuns.filter((r) => Boolean(r.task_id));

    return (
      <section className="inst-org-view" aria-label={`研究员详情 · ${selectedAgent.name}`}>
        <div className="inst-org-breadcrumb-bar">
          <nav className="inst-org-breadcrumb" aria-label="面包屑导航">
            <button
              type="button"
              className="inst-org-crumb-btn"
              onClick={() => setSelectedAgentId(null)}
            >
              组织架构 AGENTS
            </button>
            <ShellIcon name="chevronRight" className="inst-org-status-icon" />
            <span className="inst-org-crumb-current">{selectedAgent.name}</span>
          </nav>
          <span className="inst-org-status-chip" data-tone={statusMeta.tone}>
            <ShellIcon name={statusMeta.icon} className="inst-org-status-icon" />
            <span>{statusMeta.label}</span>
          </span>
        </div>

        <div className="inst-org-detail-layout">
          {/* Left 4-group Paperclip Sidebar */}
          <nav className="inst-org-detail-nav" aria-label="研究员设置分区">
            {DETAIL_NAV_GROUPS.map((group) => (
              <div key={group.heading} className="inst-org-detail-nav-group">
                <div className="inst-org-detail-nav-heading">{group.heading}</div>
                <ul className="inst-org-detail-nav-list">
                  {group.items.map((item) => {
                    const active = detailSection === item.id;
                    return (
                      <li key={item.id}>
                        <button
                          type="button"
                          className={`inst-org-detail-nav-item${active ? ' is-active' : ''}`}
                          aria-current={active ? 'page' : undefined}
                          onClick={() => setDetailSection(item.id)}
                        >
                          <ShellIcon name={item.icon} className="inst-org-btn-icon" />
                          <span>{item.label}</span>
                          {item.id === 'runs' && agentRuns.length > 0 ? (
                            <span className="inst-org-detail-nav-count">{agentRuns.length}</span>
                          ) : null}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </nav>

          {/* Right Main Content */}
          <div className="inst-org-detail-main">
            <header className="inst-org-detail-hero">
              <div className="inst-org-detail-hero-left">
                <span
                  className="inst-org-avatar inst-org-detail-avatar"
                  data-tone={selectedAgent.avatar_tone || 'accent'}
                  aria-hidden="true"
                >
                  {getAgentInitials(selectedAgent.name)}
                </span>
                <div className="inst-org-detail-hero-copy">
                  <div className="inst-org-detail-name-row">
                    <h2 className="inst-org-detail-name">{selectedAgent.name}</h2>
                    {selectedAgent.built_in ? (
                      <Badge tone="neutral" size="sm">
                        内置建制
                      </Badge>
                    ) : null}
                  </div>
                  <span className="inst-org-detail-sub">
                    {selectedAgent.runtime || 'Polars/PIT'} · {selectedAgent.role_title} ·{' '}
                    {selectedAgent.division}
                  </span>
                </div>
              </div>

              <div className="inst-org-detail-hero-actions">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={busy}
                  onClick={() => setDispatchOpen(true)}
                >
                  <ShellIcon name="plus" className="inst-org-btn-icon" />
                  <span>派发任务</span>
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  pending={runningNow}
                  disabled={busy}
                  data-testid="inst-agent-run-now-btn"
                  onClick={() => void handleRunAgentNow()}
                >
                  <ShellIcon name="play" className="inst-org-btn-icon" />
                  <span>立即运行</span>
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => onOpenChat(selectedAgent.id)}
                >
                  <ShellIcon name="chat" className="inst-org-btn-icon" />
                  <span>发起对话</span>
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  pending={togglingKey === `status:${selectedAgent.id}`}
                  disabled={busy}
                  onClick={() => void handleToggleAgentStatus(selectedAgent)}
                >
                  <ShellIcon
                    name={selectedAgent.status === 'paused' ? 'play' : 'pause'}
                    className="inst-org-btn-icon"
                  />
                  <span>{selectedAgent.status === 'paused' ? '启用' : '暂停'}</span>
                </Button>
              </div>
            </header>

            {detailNotice ? (
              <StatusBanner tone={detailNotice.tone} onDismiss={() => setDetailNotice(null)}>
                {detailNotice.text}
              </StatusBanner>
            ) : null}

            {/* Section 1: Overview (1:1 Paperclip Layout) */}
            {detailSection === 'overview' ? (
              <div className="inst-org-detail-sections">
                {/* Latest Run Banner Card */}
                <section className="inst-org-detail-card inst-org-latest-run-card">
                  <div className="inst-org-latest-run-head">
                    <div className="inst-org-latest-run-ident">
                      <span className="inst-org-detail-card-eyebrow">
                        Latest Run{latestRun ? ` · ${latestRun.id.slice(0, 12)}` : ''}
                      </span>
                      {latestRun ? (
                        <span className="inst-org-status-chip" data-tone={latestRunMeta.tone}>
                          <ShellIcon name={latestRunMeta.icon} className="inst-org-status-icon" />
                          <span>{latestRunMeta.label}</span>
                        </span>
                      ) : null}
                      {latestRun?.task_id ? (
                        <button
                          type="button"
                          className="inst-org-run-task-link"
                          onClick={() => onOpenTask(latestRun.task_id!)}
                        >
                          {latestRun.task_code || latestRun.task_id}
                        </button>
                      ) : selectedAgent.recent_task_code ? (
                        <span className="inst-ops-code">{selectedAgent.recent_task_code}</span>
                      ) : null}
                    </div>
                    <span className="inst-ops-audit-time">
                      {latestRun
                        ? `${formatEngineLabel(latestRun.engine_mode)} · ${formatDurationMs(latestRun.duration_ms)} · ${formatRelativeTime(latestRun.finished_at || latestRun.started_at)}`
                        : formatRelativeTime(selectedAgent.last_run_at)}
                    </span>
                  </div>
                  <p className="inst-org-latest-run-body">
                    {latestRun?.summary ||
                      latestRun?.output_excerpt ||
                      selectedAgent.last_run_summary ||
                      '尚未产生运行记录，点击右上角「立即运行」触发一次实证巡检。'}
                  </p>
                </section>

                {/* 2x2 Matrix: Identity / Harness / Capabilities / Skills */}
                <div className="inst-org-detail-grid-2x2">
                  <section className="inst-org-detail-card">
                    <div className="inst-org-detail-card-head">
                      <h3 className="inst-org-detail-card-title">Identity · 身份与汇报线</h3>
                    </div>
                    <dl className="inst-org-kv-list">
                      <div className="inst-org-kv-row">
                        <dt>Role</dt>
                        <dd>{selectedAgent.role_title}</dd>
                      </div>
                      <div className="inst-org-kv-row">
                        <dt>Division</dt>
                        <dd>{selectedAgent.division || '--'}</dd>
                      </div>
                      <div className="inst-org-kv-row">
                        <dt>Reports to</dt>
                        <dd>
                          {parentAgent ? (
                            <button
                              type="button"
                              className="inst-org-inline-link"
                              onClick={() => enterAgentDetail(parentAgent.id, 'overview')}
                            >
                              {parentAgent.name}
                            </button>
                          ) : (
                            '顶层投委会'
                          )}
                        </dd>
                      </div>
                      <div className="inst-org-kv-row">
                        <dt>Direct reports</dt>
                        <dd>
                          {directReports.length > 0 ? (
                            <div className="inst-org-mini-chips">
                              {directReports.map((sub) => (
                                <button
                                  key={sub.id}
                                  type="button"
                                  className="inst-org-mini-chip"
                                  onClick={() => enterAgentDetail(sub.id, 'overview')}
                                >
                                  {sub.name}
                                </button>
                              ))}
                            </div>
                          ) : (
                            '0'
                          )}
                        </dd>
                      </div>
                    </dl>
                  </section>

                  <section className="inst-org-detail-card">
                    <div className="inst-org-detail-card-head">
                      <h3 className="inst-org-detail-card-title">Harness / Runtime</h3>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setDetailSection('runtime')}
                      >
                        Configure
                      </Button>
                    </div>
                    <dl className="inst-org-kv-list">
                      <div className="inst-org-kv-row">
                        <dt>Adapter</dt>
                        <dd className="inst-ops-code">{selectedAgent.runtime || 'Polars/PIT'}</dd>
                      </div>
                      <div className="inst-org-kv-row">
                        <dt>Model</dt>
                        <dd className="inst-ops-code">{selectedAgent.model_id || 'auto'}</dd>
                      </div>
                      <div className="inst-org-kv-row">
                        <dt>Budget</dt>
                        <dd className="inst-ops-num">
                          ¥{spendCny.toFixed(2)} / ¥{currentBudget.toFixed(2)}
                        </dd>
                      </div>
                      <div className="inst-org-kv-row">
                        <dt>Last run</dt>
                        <dd className="inst-ops-num">
                          {formatRelativeTime(latestRun?.finished_at || selectedAgent.last_run_at)}
                        </dd>
                      </div>
                    </dl>
                  </section>

                  <section className="inst-org-detail-card">
                    <div className="inst-org-detail-card-head">
                      <h3 className="inst-org-detail-card-title">Capabilities · 核心职责</h3>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setDetailSection('instructions')}
                      >
                        编辑指令
                      </Button>
                    </div>
                    <p className="inst-org-detail-card-text">
                      {selectedAgent.bio || '尚未填写职责描述。'}
                    </p>
                    {selectedAgent.system_prompt ? (
                      <p className="inst-org-prompt-preview" data-tooltip={selectedAgent.system_prompt}>
                        Prompt：{selectedAgent.system_prompt}
                      </p>
                    ) : null}
                  </section>

                  <section className="inst-org-detail-card">
                    <div className="inst-org-detail-card-head">
                      <h3 className="inst-org-detail-card-title">
                        Skills ({(selectedAgent.skill_ids || []).length})
                      </h3>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setDetailSection('skills')}
                      >
                        Manage
                      </Button>
                    </div>
                    {(selectedAgent.skill_ids || []).length === 0 ? (
                      <p className="inst-org-detail-card-sub">尚未绑定技能。</p>
                    ) : (
                      <div className="inst-org-skill-pills">
                        {(selectedAgent.skill_ids || []).map((sid) => {
                          const sk = skillById.get(sid);
                          return (
                            <span
                              key={sid}
                              className="inst-org-skill-pill"
                              data-tooltip={sk?.description || sid}
                            >
                              <span>{sk ? sk.name : sid}</span>
                              {sk?.version ? (
                                <span className="inst-org-skill-pill-ver">{sk.version}</span>
                              ) : null}
                            </span>
                          );
                        })}
                      </div>
                    )}
                  </section>
                </div>

                {/* Recent Tasks single-line list */}
                <section className="inst-org-detail-card">
                  <div className="inst-org-detail-card-head">
                    <h3 className="inst-org-detail-card-title">Recent Tasks</h3>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setDetailSection('runs')}
                    >
                      <span>查看全部 →</span>
                    </Button>
                  </div>
                  {recentTasksForAgent.length > 0 ? (
                    <ul className="inst-org-recent-task-list">
                      {recentTasksForAgent.slice(0, 6).map((t) => (
                        <li key={t.id}>
                          <button
                            type="button"
                            className="inst-org-recent-task-row"
                            onClick={() => onOpenTask(t.id)}
                          >
                            <span className="inst-ops-code">{t.code}</span>
                            <span className="inst-org-recent-task-title" data-tooltip={t.title}>
                              {t.title}
                            </span>
                            <Badge tone="neutral" size="sm">
                              {t.status}
                            </Badge>
                            <span className="inst-ops-audit-time">
                              {formatRelativeTime(t.updated_at)}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : taskRunsFallback.length > 0 ? (
                    <ul className="inst-org-recent-task-list">
                      {taskRunsFallback.slice(0, 6).map((run) => (
                        <li key={run.id}>
                          <button
                            type="button"
                            className="inst-org-recent-task-row"
                            onClick={() => onOpenTask(run.task_id!)}
                          >
                            <span className="inst-ops-code">{run.task_code || run.task_id}</span>
                            <span className="inst-org-recent-task-title" data-tooltip={run.summary}>
                              {run.summary || '工单执行记录'}
                            </span>
                            <span className="inst-ops-num">{formatDurationMs(run.duration_ms)}</span>
                            <span className="inst-ops-audit-time">
                              {formatRelativeTime(run.finished_at || run.started_at)}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="inst-org-detail-card-sub">
                      暂无近期关联工单，点击右上角「+ 派发任务」分配新工单。
                    </p>
                  )}
                </section>
              </div>
            ) : detailSection === 'instructions' ? (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <div>
                    <h3 className="inst-org-detail-card-title">
                      专属指令与运行模型 Instructions & Model
                    </h3>
                    <p className="inst-org-detail-card-sub">
                      每次对话与工单执行均注入以下 System Prompt 及绑定模型配置。
                    </p>
                  </div>
                  <Button
                    variant="primary"
                    size="sm"
                    pending={savingDetail}
                    disabled={busy}
                    data-testid="inst-agent-save-prompt-btn"
                    onClick={() =>
                      void handleSaveAgentPatch(
                        {
                          system_prompt: draftSystemPrompt,
                          model_id: draftModelId || 'auto',
                        },
                        '已保存研究员 System Prompt 与运行模型配置。',
                      )
                    }
                  >
                    <ShellIcon name="save" className="inst-org-btn-icon" />
                    <span>保存配置</span>
                  </Button>
                </div>

                <div className="inst-org-form-grid">
                  <Field label="运行模型 Model" className="inst-org-form-full">
                    {(attrs) => (
                      <select
                        {...attrs}
                        className="inst-org-select"
                        value={draftModelId}
                        onChange={(e) => setDraftModelId(e.currentTarget.value)}
                      >
                        {modelOptions.map((opt) => (
                          <option key={opt.id} value={opt.id}>
                            {opt.label}
                            {opt.provider ? ` (${opt.provider})` : ''}
                            {opt.ready === false ? ' · 未配置' : ''}
                          </option>
                        ))}
                      </select>
                    )}
                  </Field>
                  <Field
                    label={`System Prompt（${draftSystemPrompt.length} 字）`}
                    className="inst-org-form-full"
                  >
                    {(attrs) => (
                      <textarea
                        {...attrs}
                        className="inst-org-textarea inst-org-prompt-editor-lg"
                        placeholder="定义该研究员的投资哲学、研究框架、数据口径、风控红线与输出格式…"
                        value={draftSystemPrompt}
                        onChange={(e) => setDraftSystemPrompt(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                </div>
              </div>
            ) : detailSection === 'skills' ? (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <h3 className="inst-org-detail-card-title">绑定技能 Skills（勾选即持久化保存）</h3>
                  <span className="inst-org-section-count">
                    {(selectedAgent.skill_ids || []).length} / {skills.length}
                  </span>
                </div>
                <div className="inst-org-checklist">
                  {skills.map((skill) => {
                    const checked = (selectedAgent.skill_ids || []).includes(skill.id);
                    const disabled = busy || togglingKey === `skill:${skill.id}`;
                    return (
                      <label key={skill.id} className="inst-org-check-item">
                        <span className="inst-org-check-left">
                          <span className="inst-org-check-box">
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={disabled}
                              onChange={() => void handleToggleSkillBinding(selectedAgent, skill.id)}
                            />
                            <span className="inst-org-check-core" aria-hidden="true" />
                          </span>
                          <span className="inst-org-check-label" data-tooltip={skill.description}>
                            {skill.name}
                          </span>
                        </span>
                        <span className="inst-org-check-meta">
                          {skill.version} · {skill.scope === 'shared' ? '公有' : '专属'}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>
            ) : detailSection === 'runtime' ? (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <h3 className="inst-org-detail-card-title">Harness / Runtime 与岗位配置</h3>
                  <Button
                    variant="primary"
                    size="sm"
                    pending={savingDetail}
                    disabled={busy}
                    onClick={() =>
                      void handleSaveAgentPatch(
                        {
                          role_title: draftRole.trim() || selectedAgent.role_title,
                          division: draftDivision.trim() || selectedAgent.division,
                          parent_id: draftParentId || null,
                          runtime: draftRuntime.trim() || selectedAgent.runtime,
                          model_id: draftModelId || 'auto',
                          bio: draftBio.trim(),
                        },
                        '已保存运行引擎与岗位职责配置。',
                      )
                    }
                  >
                    <ShellIcon name="save" className="inst-org-btn-icon" />
                    <span>保存</span>
                  </Button>
                </div>

                <div className="inst-org-form-grid">
                  <Field label="运行适配器 Adapter">
                    {(attrs) => (
                      <input
                        {...attrs}
                        className="inst-org-input"
                        value={draftRuntime}
                        onChange={(e) => setDraftRuntime(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="运行模型 Model">
                    {(attrs) => (
                      <select
                        {...attrs}
                        className="inst-org-select"
                        value={draftModelId}
                        onChange={(e) => setDraftModelId(e.currentTarget.value)}
                      >
                        {modelOptions.map((opt) => (
                          <option key={opt.id} value={opt.id}>
                            {opt.label}
                            {opt.provider ? ` (${opt.provider})` : ''}
                          </option>
                        ))}
                      </select>
                    )}
                  </Field>
                  <Field label="岗位头衔">
                    {(attrs) => (
                      <input
                        {...attrs}
                        className="inst-org-input"
                        value={draftRole}
                        onChange={(e) => setDraftRole(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="所属部门">
                    {(attrs) => (
                      <input
                        {...attrs}
                        className="inst-org-input"
                        value={draftDivision}
                        onChange={(e) => setDraftDivision(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="汇报上级" className="inst-org-form-full">
                    {(attrs) => (
                      <select
                        {...attrs}
                        className="inst-org-select"
                        value={draftParentId}
                        onChange={(e) => setDraftParentId(e.currentTarget.value)}
                      >
                        <option value="">无（顶层节点）</option>
                        {agents
                          .filter((a) => !forbiddenParentIds.has(a.id))
                          .map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.name} · {a.division}
                            </option>
                          ))}
                      </select>
                    )}
                  </Field>
                  <Field label="核心职责描述" className="inst-org-form-full">
                    {(attrs) => (
                      <textarea
                        {...attrs}
                        className="inst-org-textarea"
                        value={draftBio}
                        onChange={(e) => setDraftBio(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                </div>
              </div>
            ) : detailSection === 'tools' ? (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <h3 className="inst-org-detail-card-title">绑定数据与工具 Tools / Connectors</h3>
                  <span className="inst-org-section-count">
                    {(selectedAgent.connector_ids || []).length} / {connectors.length}
                  </span>
                </div>
                <div className="inst-org-checklist">
                  {connectors.map((conn) => {
                    const checked = (selectedAgent.connector_ids || []).includes(conn.id);
                    const disabled = busy || togglingKey === `conn:${conn.id}`;
                    const cMeta = getConnectorStatusMeta(conn.status);
                    return (
                      <label key={conn.id} className="inst-org-check-item">
                        <span className="inst-org-check-left">
                          <span className="inst-org-check-box">
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={disabled}
                              onChange={() =>
                                void handleToggleConnectorBinding(selectedAgent, conn.id)
                              }
                            />
                            <span className="inst-org-check-core" aria-hidden="true" />
                          </span>
                          <span
                            className="inst-org-check-label"
                            data-tooltip={conn.detail || conn.name}
                          >
                            {conn.name}
                          </span>
                        </span>
                        <Badge tone={cMeta.tone} size="sm">
                          {cMeta.label}
                        </Badge>
                      </label>
                    );
                  })}
                </div>
              </div>
            ) : detailSection === 'permissions' ? (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <h3 className="inst-org-detail-card-title">权限与安全边界 Permissions & Trust</h3>
                  <Badge tone="success">live_execution_enabled = 0</Badge>
                </div>
                <dl className="inst-org-kv-list">
                  <div className="inst-org-kv-row">
                    <dt>实盘交易执行</dt>
                    <dd>永久硬锁定（只读投研与回测沙箱，禁止自动下单）</dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>数据访问范围</dt>
                    <dd>本机 WorkDisk PIT 数据湖、F5 标注与已授权 Connectors</dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>密钥隔离策略</dt>
                    <dd>仅经服务端受管 Profile 调用，严禁日志或前端暴露明文密钥</dd>
                  </div>
                  <div className="inst-org-kv-row">
                    <dt>审计留痕</dt>
                    <dd>全部派单、运行产出、配置修改与拍板均写入不可篡改审计表</dd>
                  </div>
                </dl>
              </div>
            ) : detailSection === 'budgets' ? (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <h3 className="inst-org-detail-card-title">月度算力预算 Budgets</h3>
                  <Button
                    variant="primary"
                    size="sm"
                    pending={savingDetail}
                    disabled={busy}
                    onClick={() => {
                      const val = Number(draftBudget);
                      void handleSaveAgentPatch(
                        {
                          budget_limit_cny:
                            Number.isFinite(val) && val >= 0 ? val : currentBudget,
                        },
                        '已更新研究员月度预算上限。',
                      );
                    }}
                  >
                    <ShellIcon name="save" className="inst-org-btn-icon" />
                    <span>保存预算</span>
                  </Button>
                </div>
                <div className="inst-org-budget-meter">
                  <div className="inst-org-budget-head">
                    <span>本月已消耗</span>
                    <span className="inst-ops-num">
                      ¥{spendCny.toFixed(2)} / ¥{currentBudget.toFixed(2)} ({spendPct}%)
                    </span>
                  </div>
                  <div className="inst-ops-progress-track" aria-hidden="true">
                    <div className="inst-ops-progress-fill" style={{ width: `${spendPct}%` }} />
                  </div>
                </div>
                <Field label="月预算上限 (CNY)">
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="number"
                      min={0}
                      step={10}
                      className="inst-org-input inst-ops-num"
                      value={draftBudget}
                      onChange={(e) => setDraftBudget(e.currentTarget.value)}
                    />
                  )}
                </Field>
              </div>
            ) : detailSection === 'runs' ? (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <h3 className="inst-org-detail-card-title">运行记录 Runs</h3>
                  <span className="inst-org-section-count">{agentRuns.length} 条</span>
                </div>
                {loadingRuns && agentRuns.length === 0 ? (
                  <StateView variant="loading" layout="table" title="加载运行记录" />
                ) : agentRuns.length === 0 ? (
                  <p className="inst-org-detail-card-sub">尚无运行记录。</p>
                ) : (
                  <ul className="inst-org-run-list">
                    {agentRuns.map((run) => {
                      const rMeta = getRunStatusMeta(run.status);
                      return (
                        <li key={run.id} className="inst-org-run-item">
                          <div className="inst-org-run-top">
                            <span className="inst-org-status-chip" data-tone={rMeta.tone}>
                              <ShellIcon name={rMeta.icon} className="inst-org-status-icon" />
                              <span>{rMeta.label}</span>
                            </span>
                            <Badge tone="neutral" size="sm">
                              {formatTriggerLabel(run.trigger)}
                            </Badge>
                            <span className="inst-org-run-engine">
                              {formatEngineLabel(run.engine_mode)}
                            </span>
                            <span className="inst-org-run-dur">
                              {formatDurationMs(run.duration_ms)}
                            </span>
                          </div>
                          {run.task_id ? (
                            <button
                              type="button"
                              className="inst-org-run-task-link"
                              onClick={() => onOpenTask(run.task_id!)}
                            >
                              <ShellIcon name="listChecks" className="inst-org-status-icon" />
                              <span>{run.task_code || run.task_id}</span>
                            </button>
                          ) : null}
                          {run.summary || run.output_excerpt ? (
                            <p
                              className="inst-org-run-summary"
                              data-tooltip={run.output_excerpt || run.summary}
                            >
                              {run.summary || run.output_excerpt}
                            </p>
                          ) : null}
                          <div className="inst-org-run-foot">
                            <span className="inst-ops-code">{run.model_label || '--'}</span>
                            <span>{formatRelativeTime(run.finished_at || run.started_at)}</span>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            ) : (
              <div className="inst-org-detail-card">
                <div className="inst-org-detail-card-head">
                  <h3 className="inst-org-detail-card-title">动态 Activity</h3>
                </div>
                {agentRuns.length === 0 ? (
                  <p className="inst-org-detail-card-sub">暂无动态流水。</p>
                ) : (
                  <ol className="inst-ops-audit-list">
                    {agentRuns.map((run) => (
                      <li key={run.id} className="inst-ops-audit-row">
                        <span className="inst-ops-audit-icon-wrap" aria-hidden="true">
                          <ShellIcon name="activity" className="inst-ops-icon" />
                        </span>
                        <div className="inst-ops-audit-body">
                          <div className="inst-ops-audit-headline">
                            <span className="inst-ops-audit-actor">{selectedAgent.name}</span>
                            <span className="inst-ops-audit-action">
                              完成 {formatTriggerLabel(run.trigger)} ({formatEngineLabel(run.engine_mode)})
                            </span>
                            {run.task_id ? (
                              <button
                                type="button"
                                className="inst-org-inline-link"
                                onClick={() => onOpenTask(run.task_id!)}
                              >
                                {run.task_code || run.task_id}
                              </button>
                            ) : null}
                          </div>
                          {run.summary ? <p className="inst-ops-audit-detail">{run.summary}</p> : null}
                        </div>
                        <span className="inst-ops-audit-time">
                          {formatRelativeTime(run.finished_at || run.started_at)}
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Quick Dispatch Task Modal */}
        <GlassModal
          open={dispatchOpen}
          onClose={() => setDispatchOpen(false)}
          title={`向 ${selectedAgent.name} 派发任务`}
          size="md"
          footer={
            <>
              <Button variant="secondary" size="sm" onClick={() => setDispatchOpen(false)}>
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                pending={dispatching}
                disabled={!dispatchTitle.trim()}
                onClick={() => void handleDispatchTask()}
              >
                派发
              </Button>
            </>
          }
        >
          <form className="inst-org-modal-form" onSubmit={(e) => void handleDispatchTask(e)}>
            <Field label="任务标题" required>
              {(attrs) => (
                <input
                  {...attrs}
                  data-autofocus="true"
                  className="inst-org-input"
                  placeholder="例如：复核 510300 筹码密集区与资金流拐点"
                  value={dispatchTitle}
                  onChange={(e) => setDispatchTitle(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="优先级">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={dispatchPriority}
                  onChange={(e) =>
                    setDispatchPriority(e.currentTarget.value as 'high' | 'medium' | 'low')
                  }
                >
                  <option value="high">高</option>
                  <option value="medium">中</option>
                  <option value="low">低</option>
                </select>
              )}
            </Field>
            <Field label="任务说明">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="写明交付标准与校验口径…"
                  value={dispatchDesc}
                  onChange={(e) => setDispatchDesc(e.currentTarget.value)}
                />
              )}
            </Field>
          </form>
        </GlassModal>
      </section>
    );
  }

  /* ── Mode C: Top-Level Org Tree / Clean List View + Wizard Modals ────────── */
  return (
    <section className="inst-org-view" aria-label="投研研究所组织架构">
      <div className="inst-org-toolbar">
        <div className="inst-org-toolbar-left">
          <h2 className="inst-org-heading">AGENTS</h2>
          <Tabs
            label="按状态筛选研究员"
            className="inst-org-filter-tabs"
            gliding
            value={filter}
            onChange={(val) => setFilter(val as AgentFilterKey)}
            items={filterItems}
          />
          <span className="inst-org-count">
            <span className="inst-org-count-num">{filteredAgents.length}</span>
          </span>
        </div>

        <div className="inst-org-toolbar-right">
          <div className="inst-org-view-toggle" role="group" aria-label="切换列表或树图视图">
            <button
              type="button"
              className={`inst-org-view-toggle-btn${viewMode === 'list' ? ' is-active' : ''}`}
              aria-label="列表视图"
              aria-pressed={viewMode === 'list'}
              data-tooltip="列表视图"
              onClick={() => setViewMode('list')}
            >
              <ShellIcon name="table" className="inst-org-btn-icon" />
            </button>
            <button
              type="button"
              className={`inst-org-view-toggle-btn${viewMode === 'tree' ? ' is-active' : ''}`}
              aria-label="组织树视图"
              aria-pressed={viewMode === 'tree'}
              data-tooltip="组织树视图"
              onClick={() => setViewMode('tree')}
            >
              <ShellIcon name="network" className="inst-org-btn-icon" />
            </button>
          </div>

          <Button
            variant="primary"
            size="sm"
            disabled={busy}
            data-testid="inst-new-agent-btn"
            onClick={openWizard}
          >
            <ShellIcon name="plus" className="inst-org-btn-icon" />
            <span>新建研究员</span>
          </Button>
        </div>
      </div>

      <div className="inst-org-body">
        {filteredAgents.length === 0 ? (
          <div className="inst-org-list-wrap">
            <StateView
              variant="empty"
              title="当前筛选下暂无研究员"
              icon={<ShellIcon name="network" className="ui-icon" />}
              action={
                <Button variant="secondary" size="sm" onClick={() => setFilter('all')}>
                  重置筛选
                </Button>
              }
            >
              尝试切换筛选页签，或点击右上角“新建研究员”扩充投研团队。
            </StateView>
          </div>
        ) : viewMode === 'tree' ? (
          <div
            ref={canvasRef}
            className={`inst-org-canvas-shell${isPanning ? ' is-panning' : ''}`}
            onWheel={handleCanvasWheel}
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
            onPointerCancel={handlePointerUp}
            aria-label="可缩放组织架构画布"
          >
            <div
              ref={stageRef}
              className={`inst-org-canvas-stage${animateStage ? ' is-animated' : ''}`}
              style={{
                transform: `translate3d(${transform.x}px, ${transform.y}px, 0) scale(${transform.scale})`,
              }}
            >
              <div className="inst-org-forest">
                {forest.map((root) => (
                  <OrgTreeBranch
                    key={root.agent.id}
                    node={root}
                    selectedId={selectedAgentId}
                    onSelect={(id) => enterAgentDetail(id, 'overview')}
                  />
                ))}
              </div>
            </div>

            {/* Paperclip vertical 3-button zoom stack: +, -, fit */}
            <div className="inst-org-zoom-controls" role="group" aria-label="画布缩放控制">
              <button
                type="button"
                className="inst-org-zoom-btn"
                aria-label="放大画布"
                data-tooltip="放大"
                onClick={() => applyZoomDelta(ZOOM_STEP)}
              >
                <ShellIcon name="plus" className="inst-org-btn-icon" />
              </button>
              <button
                type="button"
                className="inst-org-zoom-btn"
                aria-label="缩小画布"
                data-tooltip="缩小"
                onClick={() => applyZoomDelta(-ZOOM_STEP)}
              >
                <ShellIcon name="minus" className="inst-org-btn-icon" />
              </button>
              <button
                type="button"
                className="inst-org-zoom-btn"
                aria-label="居中适配画布"
                data-tooltip="居中适配"
                onClick={() => fitToView(true)}
              >
                <ShellIcon name="maximize" className="inst-org-btn-icon" />
              </button>
            </div>
          </div>
        ) : (
          /* 1:1 Paperclip 4-Column Clean Agent List View */
          <div className="inst-org-list-wrap">
            <div className="inst-ops-table-scroll">
              <table className="inst-ops-table inst-org-list-table">
                <thead>
                  <tr>
                    <th>研究员 Agent</th>
                    <th>模型与适配器 Model / Adapter</th>
                    <th>最近运行 Last Run</th>
                    <th className="is-num">操作 / 状态</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAgents.map((agent) => {
                    const statusMeta = getAgentStatusMeta(agent.status);
                    const isChief = !agent.parent_id;
                    return (
                      <tr
                        key={agent.id}
                        className="inst-org-list-row"
                        onClick={() => enterAgentDetail(agent.id, 'overview')}
                      >
                        <td>
                          <div className="inst-org-node-head">
                            <span
                              className="inst-org-avatar inst-org-node-avatar"
                              data-tone={agent.avatar_tone || 'accent'}
                              aria-hidden="true"
                            >
                              {getAgentInitials(agent.name)}
                            </span>
                            <div className="inst-ops-cell-primary">
                              <span className="inst-org-list-name-row">
                                <span className="inst-ops-cell-title" data-tooltip={agent.name}>
                                  {agent.name}
                                </span>
                                {isChief ? (
                                  <ShellIcon
                                    name="spark"
                                    className="inst-org-chief-icon"
                                  />
                                ) : null}
                              </span>
                              <span className="inst-ops-cell-sub" data-tooltip={agent.role_title}>
                                {agent.role_title}
                              </span>
                            </div>
                          </div>
                        </td>
                        <td>
                          <div className="inst-ops-cell-primary">
                            <span className="inst-ops-code">
                              {agent.model_id || 'auto'}
                            </span>
                            <span className="inst-ops-cell-sub">
                              {agent.runtime || 'Polars/PIT'}
                            </span>
                          </div>
                        </td>
                        <td className="inst-ops-num">
                          {agent.last_run_at ? formatRelativeTime(agent.last_run_at) : '—'}
                        </td>
                        <td className="is-num" onClick={(e) => e.stopPropagation()}>
                          <div className="inst-org-list-right-actions">
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => onOpenChat(agent.id)}
                            >
                              对话 Chat
                            </Button>
                            <Badge tone={statusMeta.tone} size="sm">
                              {statusMeta.shortCode}
                            </Badge>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {/* Wizard Step 1 Modal: 1. Name > 2. Adapter */}
      <GlassModal
        open={wizardStage === 'step1_name'}
        onClose={closeWizard}
        title="新建研究员 · 1 / 3"
        size="sm"
        footer={
          <>
            <Button variant="secondary" size="sm" onClick={closeWizard}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={!newName.trim()}
              data-testid="inst-wizard-step1-next"
              onClick={() => {
                if (!newName.trim()) {
                  setCreateError('请输入研究员名称');
                  return;
                }
                setCreateError(null);
                setWizardStage('step2_adapter');
              }}
            >
              <span>选择适配器 →</span>
            </Button>
          </>
        }
      >
        <form
          className="inst-org-wizard-step1"
          onSubmit={(e) => {
            e.preventDefault();
            if (!newName.trim()) {
              setCreateError('请输入研究员名称');
              return;
            }
            setCreateError(null);
            setWizardStage('step2_adapter');
          }}
        >
          <div className="inst-org-wizard-crumbs" aria-hidden="true">
            <span className="is-active">1. Name</span>
            <ShellIcon name="chevronRight" className="inst-org-status-icon" />
            <span>2. Adapter</span>
          </div>

          <div className="inst-org-wizard-center-head">
            <span className="inst-org-wizard-emblem" aria-hidden="true">
              <ShellIcon name="robot" className="ui-icon" />
            </span>
            <h3 className="inst-org-wizard-title">认识你的下一位研究员</h3>
            <p className="inst-org-wizard-sub">
              为投研团队新增一位专注特定赛道、因子或风控职责的 AI 研究员。
            </p>
          </div>

          <Field label="研究员名称" required error={createError || undefined}>
            {(attrs) => (
              <input
                {...attrs}
                data-autofocus="true"
                className="inst-org-input"
                placeholder="例如：半导体设备研究员"
                value={newName}
                onChange={(e) => {
                  setNewName(e.currentTarget.value);
                  if (createError) setCreateError(null);
                }}
              />
            )}
          </Field>

          <div className="inst-org-form-grid">
            <Field label="所属部门（可选）">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={newDivision}
                  onChange={(e) => setNewDivision(e.currentTarget.value)}
                >
                  {DIVISION_PRESETS.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="汇报上级（可选）">
              {(attrs) => (
                <select
                  {...attrs}
                  className="inst-org-select"
                  value={newParentId}
                  onChange={(e) => setNewParentId(e.currentTarget.value)}
                >
                  <option value="">顶层节点</option>
                  {agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </div>
        </form>
      </GlassModal>

      {/* Wizard Step 2 Modal: Choose an Adapter (3-Column Grid) */}
      <GlassModal
        open={wizardStage === 'step2_adapter'}
        onClose={closeWizard}
        title="选择运行适配器 Choose an adapter · 2 / 3"
        size="lg"
        footer={
          <>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setWizardStage('step1_name')}
            >
              <span>← 返回</span>
            </Button>
            <Button
              variant="primary"
              size="sm"
              data-testid="inst-wizard-step2-next"
              onClick={() => {
                setWizardStep3Pane('configure');
                setWizardStage('step3_configure');
              }}
            >
              <span>配置研究员 →</span>
            </Button>
          </>
        }
      >
        <div className="inst-org-wizard-step2">
          <div className="inst-org-wizard-crumbs" aria-hidden="true">
            <span>1. {newName}</span>
            <ShellIcon name="chevronRight" className="inst-org-status-icon" />
            <span className="is-active">2. Choose an adapter</span>
            <ShellIcon name="chevronRight" className="inst-org-status-icon" />
            <span>3. Configure</span>
          </div>

          <div className="inst-org-adapter-grid" role="radiogroup" aria-label="选择运行适配器">
            {ADAPTER_PRESETS.map((adapter) => {
              const active = newAdapterId === adapter.id;
              return (
                <button
                  key={adapter.id}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  className={`inst-org-adapter-card${active ? ' is-active' : ''}`}
                  onClick={() => setNewAdapterId(adapter.id)}
                >
                  <div className="inst-org-adapter-head">
                    <span className="inst-org-adapter-icon" aria-hidden="true">
                      <ShellIcon name={adapter.icon} className="inst-org-btn-icon" />
                    </span>
                    <Badge tone="neutral" size="sm">
                      {adapter.tag}
                    </Badge>
                  </div>
                  <div className="inst-org-adapter-title">{adapter.label}</div>
                  <p className="inst-org-adapter-desc">{adapter.summary}</p>
                </button>
              );
            })}
          </div>
        </div>
      </GlassModal>
    </section>
  );
}
