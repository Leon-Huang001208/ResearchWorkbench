import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  StateView,
  Tabs,
} from '../components';
import { ShellIcon } from '../icons';
import '../styles/vibe-institute-org.css';
import type {
  CreateAgentPayload,
  InstituteAgent,
  InstituteConnector,
  InstituteSkill,
  UpdateAgentPayload,
} from './types';

export interface InstituteOrgViewProps {
  agents: InstituteAgent[];
  skills: InstituteSkill[];
  connectors: InstituteConnector[];
  onOpenChat: (agentId: string) => void;
  onCreateAgent: (payload: CreateAgentPayload) => Promise<void>;
  onUpdateAgent: (agentId: string, payload: UpdateAgentPayload) => Promise<void>;
  busy?: boolean;
}

type AgentFilterKey = 'all' | 'active' | 'paused' | 'error' | 'built_in';
type OrgDisplayMode = 'tree' | 'list';

interface OrgTreeNode {
  agent: InstituteAgent;
  children: OrgTreeNode[];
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

const RUNTIME_PRESETS = ['Polars/PIT', 'Harness', 'DataHub', 'F5 Annotator', 'Custom'] as const;

function getAgentInitials(name: string): string {
  const clean = String(name || '').trim();
  if (!clean) return 'AG';
  if (/[\u4e00-\u9fff]/.test(clean)) {
    return clean.slice(0, 2);
  }
  const parts = clean.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0] || ''}${parts[1][0] || ''}`.toUpperCase();
  }
  return clean.slice(0, 2).toUpperCase();
}

function getAgentStatusMeta(status: string): {
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'neutral';
  icon: string;
} {
  const s = String(status || '').toLowerCase();
  if (s === 'active' || s === 'running') {
    return { label: '运行中', tone: 'success', icon: 'checkCircle' };
  }
  if (s === 'paused') {
    return { label: '已暂停', tone: 'warning', icon: 'pause' };
  }
  if (s === 'error' || s === 'failed') {
    return { label: '异常', tone: 'danger', icon: 'errorCircle' };
  }
  return { label: '待命', tone: 'neutral', icon: 'clock' };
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
  // Safety fallback for any disconnected cycle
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

interface OrgNodeCardProps {
  agent: InstituteAgent;
  selected: boolean;
  onSelect: (agentId: string) => void;
}

function OrgNodeCard({ agent, selected, onSelect }: OrgNodeCardProps) {
  const statusMeta = getAgentStatusMeta(agent.status);
  const skillCount = Array.isArray(agent.skill_ids) ? agent.skill_ids.length : 0;
  const runtimeLabel = agent.runtime || 'Polars/PIT';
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
        </div>
      </div>

      <div className="inst-org-node-meta-row">
        <span className="inst-org-runtime-tag" data-tooltip={runtimeLabel}>
          {runtimeLabel}
        </span>
        <span className="inst-org-status-chip" data-tone={statusMeta.tone}>
          <ShellIcon name={statusMeta.icon} className="inst-org-status-icon" />
          <span>{statusMeta.label}</span>
        </span>
      </div>

      <p className="inst-org-node-bio" data-tooltip={bioText}>
        {bioText}
      </p>

      <div className="inst-org-node-foot">
        <span className="inst-org-skill-count">
          <ShellIcon name="spark" className="inst-org-status-icon" />
          <span>{skillCount} Skills</span>
        </span>
        <span className="inst-org-division-label" data-tooltip={agent.division}>
          {agent.division}
        </span>
      </div>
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
  onOpenChat,
  onCreateAgent,
  onUpdateAgent,
  busy = false,
}: InstituteOrgViewProps) {
  const [filter, setFilter] = useState<AgentFilterKey>('all');
  const [viewMode, setViewMode] = useState<OrgDisplayMode>('tree');
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  // Canvas zoom & pan state
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [transform, setTransform] = useState({ x: 24, y: 24, scale: 0.72 });
  const [isPanning, setIsPanning] = useState(false);
  const [animateStage, setAnimateStage] = useState(false);
  const panOriginRef = useRef<{ startX: number; startY: number; origX: number; origY: number } | null>(null);
  const didAutoFitRef = useRef(false);

  // Inspector edit state
  const [draftRole, setDraftRole] = useState('');
  const [draftDivision, setDraftDivision] = useState('');
  const [draftParentId, setDraftParentId] = useState('');
  const [draftBio, setDraftBio] = useState('');
  const [savingInspector, setSavingInspector] = useState(false);
  const [togglingKey, setTogglingKey] = useState<string | null>(null);

  // Create modal form state
  const [newName, setNewName] = useState('');
  const [newRole, setNewRole] = useState('');
  const [newDivision, setNewDivision] = useState<string>('产业研究');
  const [newParentId, setNewParentId] = useState<string>('');
  const [newRuntime, setNewRuntime] = useState<string>('Polars/PIT');
  const [newTone, setNewTone] = useState<string>('ocean');
  const [newBio, setNewBio] = useState('');
  const [newSkillIds, setNewSkillIds] = useState<string[]>([]);
  const [newConnectorIds, setNewConnectorIds] = useState<string[]>([]);
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const agentById = useMemo(() => {
    const map = new Map<string, InstituteAgent>();
    agents.forEach((a) => map.set(a.id, a));
    return map;
  }, [agents]);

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

  // Sync inspector draft fields when selected agent changes
  useEffect(() => {
    if (!selectedAgent) return;
    setDraftRole(selectedAgent.role_title || '');
    setDraftDivision(selectedAgent.division || '');
    setDraftParentId(selectedAgent.parent_id || '');
    setDraftBio(selectedAgent.bio || '');
  }, [
    selectedAgent?.id,
    selectedAgent?.role_title,
    selectedAgent?.division,
    selectedAgent?.parent_id,
    selectedAgent?.bio,
  ]);

  // Set sensible default parent_id when opening create modal
  useEffect(() => {
    if (!createOpen) return;
    const defaultParent =
      agents.find((a) => a.id === 'industry_director')?.id ||
      agents.find((a) => !a.parent_id)?.id ||
      agents[0]?.id ||
      '';
    setNewParentId(defaultParent);
    setCreateError(null);
  }, [createOpen, agents]);

  // Close inspector on Escape (when create modal is not open)
  useEffect(() => {
    if (!selectedAgentId || createOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setSelectedAgentId(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedAgentId, createOpen]);

  const fitToView = useCallback((smooth = true) => {
    const canvas = canvasRef.current;
    const stage = stageRef.current;
    if (!canvas || !stage) return;
    const cw = canvas.clientWidth;
    const ch = canvas.clientHeight;
    const sw = stage.scrollWidth;
    const sh = stage.scrollHeight;
    if (cw <= 0 || ch <= 0 || sw <= 0 || sh <= 0) return;

    const padX = 16;
    const padY = 16;
    const scaleX = (cw - padX * 2) / sw;
    const scaleY = (ch - padY * 2) / sh;
    const nextScale = clampZoom(Math.min(1.05, Math.max(0.5, Math.min(scaleX, scaleY))));
    const nextX = Math.round((cw - sw * nextScale) / 2);
    const nextY = Math.max(12, Math.round((ch - sh * nextScale) / 2));

    setAnimateStage(smooth);
    setTransform({ x: nextX, y: nextY, scale: nextScale });
  }, []);

  const inspectorOpen = Boolean(selectedAgent);
  const prevInspectorOpenRef = useRef(inspectorOpen);
  const lastCanvasSizeRef = useRef<{ w: number; h: number }>({ w: 0, h: 0 });

  useLayoutEffect(() => {
    if (viewMode !== 'tree' || forest.length === 0) return;
    if (!didAutoFitRef.current) {
      didAutoFitRef.current = true;
      fitToView(false);
    }
  }, [viewMode, forest.length, fitToView]);

  // Refit when filter changes in tree mode
  useEffect(() => {
    if (viewMode !== 'tree' || forest.length === 0) return;
    const id = window.requestAnimationFrame(() => fitToView(false));
    return () => window.cancelAnimationFrame(id);
  }, [filter, viewMode, forest.length, fitToView]);

  // Smoothly re-center & avoid clipping when the right inspector drawer opens or closes
  useEffect(() => {
    const wasOpen = prevInspectorOpenRef.current;
    prevInspectorOpenRef.current = inspectorOpen;
    if (wasOpen === inspectorOpen || viewMode !== 'tree' || forest.length === 0) return;
    const id = window.requestAnimationFrame(() => fitToView(true));
    return () => window.cancelAnimationFrame(id);
  }, [inspectorOpen, viewMode, forest.length, fitToView]);

  // Re-fit when canvas container size changes (viewport resize / sidebar toggle)
  useEffect(() => {
    if (viewMode !== 'tree' || forest.length === 0) return;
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
  }, [viewMode, forest.length, fitToView]);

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
    // Smooth two-finger pan when scrolling over the canvas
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

  const inspectorDirty = Boolean(
    selectedAgent &&
      (draftRole.trim() !== (selectedAgent.role_title || '') ||
        draftDivision.trim() !== (selectedAgent.division || '') ||
        (draftParentId || null) !== (selectedAgent.parent_id || null) ||
        draftBio.trim() !== (selectedAgent.bio || '')),
  );

  const forbiddenParentIds = useMemo(
    () => (selectedAgent ? collectDescendantIds(selectedAgent.id, agents) : new Set<string>()),
    [selectedAgent, agents],
  );

  const handleSaveInspectorProfile = async () => {
    if (!selectedAgent || !inspectorDirty) return;
    setSavingInspector(true);
    try {
      await onUpdateAgent(selectedAgent.id, {
        role_title: draftRole.trim() || selectedAgent.role_title,
        division: draftDivision.trim() || selectedAgent.division,
        parent_id: draftParentId || null,
        bio: draftBio.trim(),
      });
    } finally {
      setSavingInspector(false);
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

  const resetCreateForm = () => {
    setNewName('');
    setNewRole('');
    setNewDivision('产业研究');
    setNewRuntime('Polars/PIT');
    setNewTone('ocean');
    setNewBio('');
    setNewSkillIds([]);
    setNewConnectorIds([]);
    setCreateError(null);
  };

  const handleSubmitCreateAgent = async (event?: React.FormEvent) => {
    event?.preventDefault();
    const trimmedName = newName.trim();
    const trimmedRole = newRole.trim();
    if (!trimmedName) {
      setCreateError('请输入研究员名称');
      return;
    }
    if (!trimmedRole) {
      setCreateError('请输入岗位职责头衔');
      return;
    }
    setCreateError(null);
    setCreating(true);
    try {
      await onCreateAgent({
        name: trimmedName,
        role_title: trimmedRole,
        division: newDivision.trim() || '产业研究',
        parent_id: newParentId || null,
        bio: newBio.trim(),
        runtime: newRuntime.trim() || 'Polars/PIT',
        avatar_tone: newTone,
        skill_ids: newSkillIds,
        connector_ids: newConnectorIds,
      });
      resetCreateForm();
      setCreateOpen(false);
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

  return (
    <section className="inst-org-view" aria-label="投研研究所组织架构">
      <div className="inst-org-toolbar">
        <div className="inst-org-toolbar-left">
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
            <span>位研究员</span>
          </span>
        </div>

        <div className="inst-org-toolbar-right">
          <SegmentedControl
            label="组织视图切换"
            hideLegend
            size="sm"
            value={viewMode}
            onChange={(val) => setViewMode(val as OrgDisplayMode)}
            options={[
              { value: 'tree', label: '组织树' },
              { value: 'list', label: '列表' },
            ]}
          />
          <Button
            variant="primary"
            size="sm"
            disabled={busy}
            data-testid="inst-new-agent-btn"
            onClick={() => setCreateOpen(true)}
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
                    onSelect={(id) => setSelectedAgentId(id)}
                  />
                ))}
              </div>
            </div>

            <div className="inst-org-canvas-hint" aria-hidden="true">
              拖动画布平移 · Ctrl/⌘ + 滚轮缩放 · 点击节点查看与绑定 Skills
            </div>

            <div className="inst-org-zoom-controls" role="group" aria-label="画布缩放控制">
              <button
                type="button"
                className="inst-org-zoom-btn"
                aria-label="缩小画布"
                data-tooltip="缩小"
                onClick={() => applyZoomDelta(-ZOOM_STEP)}
              >
                <ShellIcon name="minus" className="inst-org-btn-icon" />
              </button>
              <span className="inst-org-zoom-readout">{Math.round(transform.scale * 100)}%</span>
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
                aria-label="重置视图并适配居中"
                data-tooltip="重置视图"
                onClick={() => fitToView(true)}
              >
                <ShellIcon name="maximize" className="inst-org-btn-icon" />
                <span>重置视图</span>
              </button>
            </div>
          </div>
        ) : (
          <div className="inst-org-list-wrap">
            <div className="inst-ops-table-scroll">
              <table className="inst-ops-table">
                <thead>
                  <tr>
                    <th>研究员</th>
                    <th>部门</th>
                    <th>汇报上级</th>
                    <th>状态</th>
                    <th className="is-num">Skills</th>
                    <th>最近任务</th>
                    <th className="is-num">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAgents.map((agent) => {
                    const parent = agent.parent_id ? agentById.get(agent.parent_id) : null;
                    const statusMeta = getAgentStatusMeta(agent.status);
                    const skillCount = Array.isArray(agent.skill_ids) ? agent.skill_ids.length : 0;
                    const isSelected = selectedAgentId === agent.id;
                    const isToggling = togglingKey === `status:${agent.id}`;
                    return (
                      <tr
                        key={agent.id}
                        className={isSelected ? 'is-selected' : undefined}
                        onClick={() => setSelectedAgentId(agent.id)}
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
                              <span className="inst-ops-cell-title" data-tooltip={agent.name}>
                                {agent.name}
                              </span>
                              <span className="inst-ops-cell-sub" data-tooltip={agent.role_title}>
                                {agent.role_title}
                              </span>
                            </div>
                          </div>
                        </td>
                        <td>{agent.division || '--'}</td>
                        <td>{parent ? parent.name : '--'}</td>
                        <td>
                          <span className="inst-org-status-chip" data-tone={statusMeta.tone}>
                            <ShellIcon name={statusMeta.icon} className="inst-org-status-icon" />
                            <span>{statusMeta.label}</span>
                          </span>
                        </td>
                        <td className="is-num">{skillCount}</td>
                        <td>
                          <div className="inst-ops-cell-primary">
                            <span
                              className="inst-ops-cell-title"
                              data-tooltip={agent.last_run_summary || agent.recent_task_code || '--'}
                            >
                              {agent.recent_task_code ? `${agent.recent_task_code} · ` : ''}
                              {agent.last_run_summary || '--'}
                            </span>
                          </div>
                        </td>
                        <td className="is-num" onClick={(e) => e.stopPropagation()}>
                          <div className="inst-ops-row-actions">
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => onOpenChat(agent.id)}
                              aria-label={`与 ${agent.name} 对话`}
                              data-tooltip="发起 1v1 对话"
                            >
                              <ShellIcon name="chat" className="inst-org-btn-icon" />
                              <span>对话</span>
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              pending={isToggling}
                              disabled={busy}
                              onClick={() => void handleToggleAgentStatus(agent)}
                              data-tooltip={agent.status === 'paused' ? '恢复运行' : '暂停该研究员'}
                            >
                              <ShellIcon
                                name={agent.status === 'paused' ? 'play' : 'pause'}
                                className="inst-org-btn-icon"
                              />
                              <span>{agent.status === 'paused' ? '启用' : '暂停'}</span>
                            </Button>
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

        {selectedAgent ? (
          <aside className="inst-org-inspector" aria-label="研究员详情与技能配置">
            <header className="inst-org-inspector-head">
              <div className="inst-org-inspector-title-wrap">
                <span
                  className="inst-org-avatar inst-org-inspector-avatar"
                  data-tone={selectedAgent.avatar_tone || 'accent'}
                  aria-hidden="true"
                >
                  {getAgentInitials(selectedAgent.name)}
                </span>
                <div className="inst-org-inspector-titles">
                  <h3 className="inst-org-inspector-name" data-tooltip={selectedAgent.name}>
                    {selectedAgent.name}
                  </h3>
                  <span className="inst-org-inspector-sub" data-tooltip={selectedAgent.role_title}>
                    {selectedAgent.role_title} · {selectedAgent.built_in ? '内置建制' : '自定义'}
                  </span>
                </div>
              </div>
              <Button
                variant="ghost"
                size="sm"
                aria-label="关闭研究员详情"
                data-tooltip="关闭 (Esc)"
                onClick={() => setSelectedAgentId(null)}
              >
                <ShellIcon name="close" className="inst-org-btn-icon" />
              </Button>
            </header>

            <div className="inst-org-inspector-actions">
              <Button
                variant="primary"
                size="sm"
                className="inst-org-inspector-chat-btn"
                onClick={() => onOpenChat(selectedAgent.id)}
              >
                <ShellIcon name="chat" className="inst-org-btn-icon" />
                <span>发起 1v1 对话</span>
              </Button>
              <Button
                variant="secondary"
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

            <div className="inst-org-inspector-body">
              {selectedAgent.last_run_summary ? (
                <div className="inst-org-recent-box">
                  <span className="inst-org-section-title">最近执行记录</span>
                  <p className="inst-org-recent-line">{selectedAgent.last_run_summary}</p>
                  <span className="inst-org-recent-meta">
                    {selectedAgent.recent_task_code ? `${selectedAgent.recent_task_code} · ` : ''}
                    {selectedAgent.last_run_at || '--'}
                  </span>
                </div>
              ) : null}

              <div className="inst-org-section">
                <div className="inst-org-section-head">
                  <h4 className="inst-org-section-title">岗位与职责配置</h4>
                  {inspectorDirty ? (
                    <Button
                      variant="primary"
                      size="sm"
                      pending={savingInspector}
                      disabled={busy}
                      onClick={() => void handleSaveInspectorProfile()}
                    >
                      <ShellIcon name="save" className="inst-org-btn-icon" />
                      <span>保存</span>
                    </Button>
                  ) : null}
                </div>

                <div className="inst-org-form-grid">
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

              <div className="inst-org-section">
                <div className="inst-org-section-head">
                  <h4 className="inst-org-section-title">绑定技能 Skills（勾选即保存）</h4>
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

              <div className="inst-org-section">
                <div className="inst-org-section-head">
                  <h4 className="inst-org-section-title">绑定数据与工具 Connectors</h4>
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
                              onChange={() => void handleToggleConnectorBinding(selectedAgent, conn.id)}
                            />
                            <span className="inst-org-check-core" aria-hidden="true" />
                          </span>
                          <span className="inst-org-check-label" data-tooltip={conn.detail || conn.name}>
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
            </div>
          </aside>
        ) : null}
      </div>

      <GlassModal
        open={createOpen}
        onClose={() => {
          setCreateOpen(false);
          setCreateError(null);
        }}
        title="新建研究员"
        size="md"
        footer={
          <>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setCreateOpen(false);
                setCreateError(null);
              }}
            >
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={creating}
              disabled={busy}
              data-testid="inst-create-agent-submit"
              onClick={() => void handleSubmitCreateAgent()}
            >
              创建
            </Button>
          </>
        }
      >
        <form
          className="inst-org-modal-form"
          onSubmit={(e) => void handleSubmitCreateAgent(e)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
              e.preventDefault();
              void handleSubmitCreateAgent();
            }
          }}
        >
          <div className="inst-org-form-grid">
            <Field label="研究员名称" required error={createError && !newName.trim() ? createError : undefined}>
              {(attrs) => (
                <input
                  {...attrs}
                  data-autofocus="true"
                  className="inst-org-input"
                  placeholder="例如：半导体设备研究员"
                  value={newName}
                  onChange={(e) => setNewName(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="岗位头衔" required error={createError && newName.trim() && !newRole.trim() ? createError : undefined}>
              {(attrs) => (
                <input
                  {...attrs}
                  className="inst-org-input"
                  placeholder="例如：高级行业分析师"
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
            <Field label="运行引擎">
              {(attrs) => (
                <input
                  {...attrs}
                  list="inst-org-runtime-list"
                  className="inst-org-input"
                  value={newRuntime}
                  onChange={(e) => setNewRuntime(e.currentTarget.value)}
                />
              )}
            </Field>
            <Field label="头像徽标色系">
              {() => (
                <div className="inst-org-tone-picker" role="radiogroup" aria-label="头像徽标色系">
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
            <Field label="核心研究职责" className="inst-org-form-full">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="inst-org-textarea"
                  placeholder="覆盖标的、研究方法、数据口径与风控要求…"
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
          <datalist id="inst-org-runtime-list">
            {RUNTIME_PRESETS.map((r) => (
              <option key={r} value={r} />
            ))}
          </datalist>

          {skills.length > 0 ? (
            <div className="inst-org-section">
              <div className="inst-org-section-head">
                <h4 className="inst-org-section-title">初始绑定 Skills</h4>
                <span className="inst-org-section-count">已选 {newSkillIds.length}</span>
              </div>
              <div className="inst-org-modal-check-grid">
                {skills.map((skill) => {
                  const checked = newSkillIds.includes(skill.id);
                  return (
                    <label key={skill.id} className="inst-org-check-item">
                      <span className="inst-org-check-left">
                        <span className="inst-org-check-box">
                          <input
                            type="checkbox"
                            checked={checked}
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
                  );
                })}
              </div>
            </div>
          ) : null}

          {connectors.length > 0 ? (
            <div className="inst-org-section">
              <div className="inst-org-section-head">
                <h4 className="inst-org-section-title">初始绑定 Connectors</h4>
                <span className="inst-org-section-count">已选 {newConnectorIds.length}</span>
              </div>
              <div className="inst-org-modal-check-grid">
                {connectors.map((conn) => {
                  const checked = newConnectorIds.includes(conn.id);
                  return (
                    <label key={conn.id} className="inst-org-check-item">
                      <span className="inst-org-check-left">
                        <span className="inst-org-check-box">
                          <input
                            type="checkbox"
                            checked={checked}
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
                  );
                })}
              </div>
            </div>
          ) : null}

          {createError && newName.trim() && newRole.trim() ? (
            <small className="rwb-field-error" role="alert">
              {createError}
            </small>
          ) : null}
        </form>
      </GlassModal>
    </section>
  );
}
