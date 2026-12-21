import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ShellIcon } from './icons';

export interface InstituteGroupOption {
  id: string;
  name: string;
  division: string;
}

export interface HarnessAttachedSkill {
  id: string;
  name: string;
  role: 'primary' | 'perspective';
  instituteGroup?: string;
  requiredTools?: string[];
  inputs?: Array<{ name: string; label?: string; required?: boolean }>;
}

export interface HarnessAttachedTool {
  id: string;
  name: string;
  domain?: string;
  sampleParams?: Record<string, unknown>;
}

export type PerspectivePresetId = 'value-defense' | 'cycle-odds' | 'growth-trading';

export interface HarnessOpenEventDetail {
  groupId?: string;
  prompt?: string;
  statusMessage?: string;
  attachSkill?: HarnessAttachedSkill;
  attachTool?: HarnessAttachedTool;
  presetPerspectiveId?: PerspectivePresetId;
  attachPerspectives?: HarnessAttachedSkill[];
  attachTools?: HarnessAttachedTool[];
  replacePerspectives?: boolean;
  structuredContext?: Record<string, unknown>;
}

interface PerspectiveOption {
  id: string;
  name: string;
}

const PERSPECTIVE_PRESETS: Array<{ id: PerspectivePresetId; label: string; ids: string[] }> = [
  {
    id: 'value-defense',
    label: '价值防错组合',
    ids: ['warren-buffett-perspective', 'charlie-munger-perspective', 'seth-klarman-perspective'],
  },
  {
    id: 'cycle-odds',
    label: '周期赔率组合',
    ids: ['howard-marks-perspective', 'ray-dalio-perspective', 'george-soros-perspective'],
  },
  {
    id: 'growth-trading',
    label: '成长与交易组合',
    ids: ['peter-lynch-perspective', 'stanley-druckenmiller-perspective', 'paul-tudor-jones-perspective'],
  },
];

const FALLBACK_PERSPECTIVES: PerspectiveOption[] = [
  { id: 'warren-buffett-perspective', name: '沃伦·巴菲特（Warren Buffett）' },
  { id: 'charlie-munger-perspective', name: '查理·芒格（Charlie Munger）' },
  { id: 'seth-klarman-perspective', name: '赛思·克拉曼（Seth Klarman）' },
  { id: 'howard-marks-perspective', name: '霍华德·马克斯（Howard Marks）' },
  { id: 'ray-dalio-perspective', name: '瑞·达利欧（Ray Dalio）' },
  { id: 'george-soros-perspective', name: '乔治·索罗斯（George Soros）' },
  { id: 'peter-lynch-perspective', name: '彼得·林奇（Peter Lynch）' },
  { id: 'stanley-druckenmiller-perspective', name: '斯坦利·德鲁肯米勒（Stanley Druckenmiller）' },
  { id: 'paul-tudor-jones-perspective', name: '保罗·都铎·琼斯（Paul Tudor Jones）' },
];

const MAX_PERSPECTIVES = 3;

function resolvePerspectivePreset(
  presetId: string,
  catalog: PerspectiveOption[],
): { label: string; items: HarnessAttachedSkill[] } | null {
  const preset = PERSPECTIVE_PRESETS.find((item) => item.id === presetId);
  if (!preset) return null;
  const byId = new Map<string, PerspectiveOption>();
  for (const item of FALLBACK_PERSPECTIVES) byId.set(item.id, item);
  for (const item of catalog) byId.set(item.id, item);
  const items: HarnessAttachedSkill[] = preset.ids
    .map((id) => byId.get(id))
    .filter((item): item is PerspectiveOption => Boolean(item))
    .slice(0, MAX_PERSPECTIVES)
    .map((item) => ({
      id: item.id,
      name: item.name,
      role: 'perspective',
      instituteGroup: 'investors',
    }));
  if (!items.length) return null;
  return { label: preset.label, items };
}

const DEFAULT_INSTITUTE_GROUPS: InstituteGroupOption[] = [
  { id: 'macro', name: '宏观经济', division: '总量研究' },
  { id: 'geopolitics', name: '地缘政治与政策', division: '总量研究' },
  { id: 'strategy', name: '策略研究', division: '总量研究' },
  { id: 'fixed_income', name: '固定收益', division: '总量研究' },
  { id: 'quant', name: '金工量化', division: '总量研究' },
  { id: 'tech', name: '大科技（TMT）', division: '产业研究' },
  { id: 'manufacturing', name: '大制造与新能源', division: '产业研究' },
  { id: 'consumer', name: '大消费', division: '产业研究' },
  { id: 'healthcare', name: '医药保健', division: '产业研究' },
  { id: 'energy_materials', name: '能源材料与基建公用', division: '产业研究' },
  { id: 'financials', name: '大金融与地产', division: '产业研究' },
  { id: 'common', name: '公共研究底座', division: '公共底座' },
  { id: 'investors', name: '买方大师视角库', division: '思维视角' },
];

const MODULE_LABELS: Record<string, string> = {
  market: '市场',
  assets: '资产',
  intel: '情报',
  aihot: 'AI 资讯',
  frameworks: '逻辑',
  simulation: '策略',
  skills: '能力',
  settings: '设置',
};

const QUICK_PROMPTS_BY_MODULE: Record<string, string[]> = {
  market: ['总结今日大盘与资金主线', '梳理近期关键财经事件', '排查异常波动板块'],
  assets: ['拆解当前标的财报与估值', '分析主力资金与技术形态', '对比同行业可比公司'],
  intel: ['提炼今日高确定性线索', '梳理主题催化与潜在风险', '归纳事件时间线脉络'],
  aihot: ['提炼今日 AI 行业核心变化', '梳理重点公司映射标的'],
  frameworks: ['按买方框架复盘当前逻辑', '检验核心假设与证伪条件'],
  simulation: ['评估当前策略回撤与胜率', '拆解调仓规则与风险敞口'],
  skills: ['推荐适合当前研究的技能组合', '检查数据源覆盖与缺口'],
};

const ENDPOINT_STORAGE_KEY = 'rwb.harness_bridge.endpoint.v1';
const POSITION_STORAGE_KEY = 'rwb.harness_bridge.pos.v1';
const FAB_SIZE = 48;
const VIEWPORT_MARGIN = 14;
const DRAG_THRESHOLD_PX = 5;

interface FabPosition {
  x: number;
  y: number;
}

const DOCK_CLEARANCE_FALLBACK_PX = 66;

function resolveBottomMargin(): number {
  if (typeof document === 'undefined' || typeof document.getElementById !== 'function') {
    return DOCK_CLEARANCE_FALLBACK_PX;
  }
  const dock = document.getElementById('rwb-global-quick-search');
  if (dock && typeof dock.getBoundingClientRect === 'function') {
    const h = Math.ceil(dock.getBoundingClientRect().height || 54);
    return Math.max(VIEWPORT_MARGIN, h + 12);
  }
  return DOCK_CLEARANCE_FALLBACK_PX;
}

function clampFabPosition(pos: FabPosition): FabPosition {
  if (typeof window === 'undefined') return pos;
  const bottomMargin = resolveBottomMargin();
  const maxX = Math.max(VIEWPORT_MARGIN, window.innerWidth - FAB_SIZE - VIEWPORT_MARGIN);
  const maxY = Math.max(VIEWPORT_MARGIN, window.innerHeight - FAB_SIZE - bottomMargin);
  return {
    x: Math.round(Math.min(Math.max(VIEWPORT_MARGIN, pos.x), maxX)),
    y: Math.round(Math.min(Math.max(VIEWPORT_MARGIN, pos.y), maxY)),
  };
}

function defaultFabPosition(): FabPosition {
  if (typeof window === 'undefined') return { x: 1200, y: 720 };
  const bottomMargin = resolveBottomMargin();
  return clampFabPosition({
    x: window.innerWidth - FAB_SIZE - 18,
    y: window.innerHeight - FAB_SIZE - bottomMargin,
  });
}

function readStoredPosition(): FabPosition {
  try {
    const raw = window.localStorage.getItem(POSITION_STORAGE_KEY);
    if (!raw) return defaultFabPosition();
    const parsed = JSON.parse(raw);
    if (typeof parsed?.x === 'number' && typeof parsed?.y === 'number') {
      return clampFabPosition({ x: parsed.x, y: parsed.y });
    }
  } catch {
    /* ignore storage errors */
  }
  return defaultFabPosition();
}

function saveStoredPosition(pos: FabPosition) {
  try {
    window.localStorage.setItem(POSITION_STORAGE_KEY, JSON.stringify(pos));
  } catch {
    /* ignore storage errors */
  }
}

export interface PageContextSnapshot {
  hash: string;
  module: string;
  asset: string;
  view: string;
}

export function readPageContext(hashValue = ''): PageContextSnapshot {
  const raw = hashValue || (typeof window !== 'undefined' ? window.location?.hash || '' : '');
  const [pathPart, queryPart = ''] = raw.replace(/^#\/?/, '').split('?');
  const [moduleSegment = 'market', subSegment = ''] = pathPart.split('/');
  const params = new URLSearchParams(queryPart);
  return {
    hash: raw || '#/market',
    module: moduleSegment || 'market',
    asset: params.get('asset') || '',
    view: params.get('view') || subSegment || '',
  };
}

export function buildHarnessTaskPayload({
  group,
  prompt,
  context,
  primarySkill = null,
  perspectives = [],
  attachedTools = [],
}: {
  group: InstituteGroupOption;
  prompt: string;
  context: PageContextSnapshot;
  primarySkill?: HarnessAttachedSkill | null;
  perspectives?: HarnessAttachedSkill[];
  attachedTools?: HarnessAttachedTool[];
}) {
  const attachedSkills: HarnessAttachedSkill[] = [
    ...(primarySkill ? [primarySkill] : []),
    ...perspectives,
  ];
  return {
    schema_version: 'rwb-harness-dispatch-v1',
    institute_group: group.id,
    institute_group_label: `${group.division} · ${group.name}`,
    page_context: context,
    prompt: prompt.trim(),
    ...(attachedSkills.length ? { attached_skills: attachedSkills } : {}),
    ...(attachedTools.length ? { attached_tools: attachedTools } : {}),
    mcp_hint:
      '优先通过 RWB Inbound MCP 调用 list_skills / get_skill_guide 与现役 DataHub 业务工具完成核验并沉淀结果。',
  };
}

export function formatClipboardTaskBrief(payload: ReturnType<typeof buildHarnessTaskPayload>): string {
  const lines = [
    `【研究 Agent 任务】${payload.institute_group_label} (${payload.institute_group})`,
    `页面上下文：${payload.page_context.hash}` +
      (payload.page_context.asset ? ` | 标的：${payload.page_context.asset}` : ''),
    `研究问题：${payload.prompt}`,
  ];
  const skills = payload.attached_skills || [];
  const primary = skills.find((s) => s.role === 'primary');
  const reviewPerspectives = skills.filter((s) => s.role === 'perspective');
  const tools = payload.attached_tools || [];

  if (primary && reviewPerspectives.length > 0) {
    const bound = (primary.requiredTools || []).slice(0, 12);
    lines.push(
      `阶段 1（主分析）：通过 RWB Inbound MCP 调用 get_skill_guide("${primary.id}") 加载「${primary.name}」方法论` +
        (bound.length ? `，并优先使用绑定工具（${bound.join(', ')}）核验真实数据。` : '并核验真实数据。'),
    );
    lines.push(
      `阶段 2（多视角审视）：依次调用 ${reviewPerspectives.map((p) => `get_skill_guide("${p.id}")`).join('、')}，从「${reviewPerspectives.map((p) => p.name).join(' / ')}」视角输出独立质疑、证伪条件与赔率评估。`,
    );
  } else if (primary) {
    const bound = (primary.requiredTools || []).slice(0, 12);
    lines.push(`优先加载技能：get_skill_guide("${primary.id}")（${primary.name}）`);
    if (bound.length) {
      lines.push(`建议绑定工具：${bound.join(', ')}`);
    }
    if (primary.inputs?.length) {
      lines.push(
        `输入字段提示：${primary.inputs.map((i) => `${i.label || i.name}${i.required ? '(必填)' : '(可选)'}`).join('、')}`,
      );
    }
  } else if (reviewPerspectives.length > 0) {
    lines.push(
      `审视视角：依次调用 ${reviewPerspectives.map((p) => `get_skill_guide("${p.id}")`).join('、')}（${reviewPerspectives.map((p) => p.name).join(' / ')}）`,
    );
  }

  if (tools.length > 0) {
    const toolLines = tools.map((t) => {
      const sample =
        t.sampleParams && Object.keys(t.sampleParams).length > 0
          ? ` 参数=${JSON.stringify(t.sampleParams)}`
          : '';
      return `${t.id}（${t.name}）${sample}`;
    });
    lines.push(`指定数据工具：${toolLines.join('；')}`);
  }

  lines.push(`执行指引：${payload.mcp_hint}`);
  return lines.join('\n');
}

function readStoredEndpoint(): string {
  try {
    return window.localStorage.getItem(ENDPOINT_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}

export function HarnessBridgeWidget() {
  const [open, setOpen] = useState(false);
  const [drawerRendered, setDrawerRendered] = useState(false);
  const [drawerClosing, setDrawerClosing] = useState(false);
  const drawerCloseTimerRef = useRef<number | null>(null);
  const [groups, setGroups] = useState<InstituteGroupOption[]>(DEFAULT_INSTITUTE_GROUPS);
  const [selectedGroupId, setSelectedGroupId] = useState('strategy');
  const [roleMenuOpen, setRoleMenuOpen] = useState(false);
  const [roleMenuPos, setRoleMenuPos] = useState<{ top: number; left: number; width: number } | null>(null);
  const roleTriggerRef = useRef<HTMLButtonElement | null>(null);
  const roleMenuRef = useRef<HTMLDivElement | null>(null);
  const bridgeRef = useRef<HTMLDivElement | null>(null);
  const [prompt, setPrompt] = useState('');
  const [primarySkill, setPrimarySkill] = useState<HarnessAttachedSkill | null>(null);
  const [perspectives, setPerspectives] = useState<HarnessAttachedSkill[]>([]);
  const [attachedTools, setAttachedTools] = useState<HarnessAttachedTool[]>([]);
  const [investorCatalog, setInvestorCatalog] = useState<PerspectiveOption[]>(FALLBACK_PERSPECTIVES);
  const investorCatalogRef = useRef<PerspectiveOption[]>(FALLBACK_PERSPECTIVES);
  useEffect(() => {
    investorCatalogRef.current = investorCatalog;
  }, [investorCatalog]);
  const [perspectiveMenuOpen, setPerspectiveMenuOpen] = useState(false);
  const [perspectiveQuery, setPerspectiveQuery] = useState('');
  const [endpoint, setEndpoint] = useState(() =>
    typeof window !== 'undefined' ? readStoredEndpoint() : '',
  );
  const [showConfig, setShowConfig] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [context, setContext] = useState<PageContextSnapshot>(() => readPageContext());
  const [pos, setPos] = useState<FabPosition>(() => readStoredPosition());
  const [dragging, setDragging] = useState(false);
  const dragStateRef = React.useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    moved: boolean;
  } | null>(null);
  const suppressNextClickRef = React.useRef(false);

  useEffect(() => {
    const sync = () => {
      setContext(readPageContext());
      setRoleMenuOpen(false);
    };
    const onResize = () => {
      setPos((prev) => clampFabPosition(prev));
      setRoleMenuOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (roleMenuOpen) {
          e.preventDefault();
          e.stopPropagation();
          setRoleMenuOpen(false);
        } else if (open) {
          e.preventDefault();
          e.stopPropagation();
          setOpen(false);
        }
      }
    };
    const onHarnessOpen = (e: Event) => {
      const detail = (e as CustomEvent<HarnessOpenEventDetail>).detail || {};
      setContext(readPageContext());
      if (detail.groupId) {
        setSelectedGroupId(detail.groupId);
      }
      if (detail.attachSkill && detail.attachSkill.role !== 'perspective') {
        setPrimarySkill(detail.attachSkill);
      }
      const presetResolved = detail.presetPerspectiveId
        ? resolvePerspectivePreset(detail.presetPerspectiveId, investorCatalogRef.current)
        : null;
      const incomingPerspectives: HarnessAttachedSkill[] = [
        ...(presetResolved ? presetResolved.items : []),
        ...(Array.isArray(detail.attachPerspectives)
          ? detail.attachPerspectives.map((p) => ({
              ...p,
              role: 'perspective' as const,
              instituteGroup: p.instituteGroup || 'investors',
            }))
          : []),
        ...(detail.attachSkill?.role === 'perspective' ? [detail.attachSkill] : []),
      ].filter((p) => Boolean(p?.id));
      if (presetResolved || incomingPerspectives.length > 0 || detail.replacePerspectives) {
        setPerspectives((prev) => {
          const base = detail.replacePerspectives || Boolean(presetResolved) ? [] : prev;
          const merged: HarnessAttachedSkill[] = [...base];
          for (const item of incomingPerspectives) {
            if (!merged.some((existing) => existing.id === item.id)) {
              merged.push({
                ...item,
                role: 'perspective',
                instituteGroup: item.instituteGroup || 'investors',
              });
            }
          }
          return merged.slice(-MAX_PERSPECTIVES);
        });
      }
      const incomingTools: HarnessAttachedTool[] = [
        ...(Array.isArray(detail.attachTools) ? detail.attachTools : []),
        ...(detail.attachTool ? [detail.attachTool] : []),
      ].filter((t): t is HarnessAttachedTool => Boolean(t?.id));
      if (incomingTools.length > 0) {
        setAttachedTools((prev) => {
          const merged = [...prev];
          for (const tool of incomingTools) {
            const idx = merged.findIndex((t) => t.id === tool.id);
            if (idx >= 0) merged.splice(idx, 1);
            merged.push(tool);
          }
          return merged.slice(-5);
        });
      }
      if (typeof detail.prompt === 'string' && detail.prompt.trim()) {
        setPrompt((prev) => {
          if (
            detail.attachSkill?.role === 'perspective' &&
            !presetResolved &&
            !detail.replacePerspectives &&
            !detail.attachPerspectives?.length &&
            prev.trim()
          ) {
            return prev;
          }
          return detail.prompt || prev;
        });
      }
      setStatusMessage(
        detail.statusMessage || (presetResolved ? `已套用「${presetResolved.label}」` : ''),
      );
      setRoleMenuOpen(false);
      setPerspectiveMenuOpen(false);
      setOpen(true);
    };
    window.addEventListener('hashchange', sync);
    window.addEventListener('resize', onResize);
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('rwb:harness-open', onHarnessOpen);
    return () => {
      window.removeEventListener('hashchange', sync);
      window.removeEventListener('resize', onResize);
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('rwb:harness-open', onHarnessOpen);
    };
  }, [open, roleMenuOpen]);

  useEffect(() => {
    if (open) {
      if (drawerCloseTimerRef.current !== null) {
        window.clearTimeout(drawerCloseTimerRef.current);
        drawerCloseTimerRef.current = null;
      }
      setDrawerRendered(true);
      setDrawerClosing(false);
    } else if (drawerRendered) {
      setRoleMenuOpen(false);
      if (
        typeof window === 'undefined' ||
        window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ||
        document.documentElement?.dataset?.motion === 'reduced'
      ) {
        setDrawerRendered(false);
        setDrawerClosing(false);
        return;
      }
      setDrawerClosing(true);
      drawerCloseTimerRef.current = window.setTimeout(() => {
        drawerCloseTimerRef.current = null;
        setDrawerRendered(false);
        setDrawerClosing(false);
      }, 165);
    }
  }, [open, drawerRendered]);

  useEffect(() => () => {
    if (drawerCloseTimerRef.current !== null) window.clearTimeout(drawerCloseTimerRef.current);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onPointerDownOutside = (e: PointerEvent) => {
      const target = e.target as Node | null;
      const inRoleMenu = Boolean(roleMenuRef.current && roleMenuRef.current.contains(target));
      const inRoleTrigger = Boolean(roleTriggerRef.current && roleTriggerRef.current.contains(target));
      const inBridge = Boolean(bridgeRef.current && bridgeRef.current.contains(target));
      if (inRoleMenu) return;
      if (inBridge) {
        if (roleMenuOpen && !inRoleTrigger) {
          setRoleMenuOpen(false);
        }
        return;
      }
      e.stopPropagation();
      setRoleMenuOpen(false);
      setOpen(false);
    };
    window.addEventListener('pointerdown', onPointerDownOutside, true);
    return () => window.removeEventListener('pointerdown', onPointerDownOutside, true);
  }, [open, roleMenuOpen]);

  const groupedOptions = useMemo(() => {
    const map = new Map<string, InstituteGroupOption[]>();
    for (const item of groups) {
      const list = map.get(item.division) || [];
      list.push(item);
      map.set(item.division, list);
    }
    return Array.from(map.entries());
  }, [groups]);

  const toggleRoleMenu = () => {
    if (roleMenuOpen) {
      setRoleMenuOpen(false);
      return;
    }
    const trigger = roleTriggerRef.current;
    if (trigger) {
      const rect = trigger.getBoundingClientRect();
      const menuHeight = 256;
      const spaceBelow = window.innerHeight - rect.bottom - 12;
      const top =
        spaceBelow >= menuHeight || spaceBelow >= rect.top
          ? rect.bottom + 6
          : Math.max(12, rect.top - Math.min(menuHeight, rect.top - 12) - 6);
      setRoleMenuPos({
        top,
        left: Math.max(12, Math.min(rect.left, window.innerWidth - Math.max(rect.width, 224) - 12)),
        width: Math.max(rect.width, 224),
      });
    }
    setRoleMenuOpen(true);
  };

  useEffect(() => {
    if (typeof window === 'undefined') return;
    (window as unknown as Record<string, unknown>).__RWB_HARNESS_HAS_PRIMARY_SKILL__ = Boolean(primarySkill);
    if (typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      window.dispatchEvent(
        new CustomEvent('rwb:harness-state', {
          detail: { hasPrimarySkill: Boolean(primarySkill), primarySkillId: primarySkill?.id || '' },
        }),
      );
    }
  }, [primarySkill]);

  useEffect(() => {
    if (!open) return;
    setContext(readPageContext());
    fetch('/api/research/capabilities?kind=skill', { credentials: 'same-origin' })
      .then((resp) => (resp.ok ? resp.json() : null))
      .then((data) => {
        if (Array.isArray(data?.institute_groups) && data.institute_groups.length > 0) {
          setGroups(data.institute_groups);
        }
        if (Array.isArray(data?.items)) {
          const masters: PerspectiveOption[] = data.items
            .filter(
              (item: Record<string, unknown>) =>
                item &&
                item.enabled === true &&
                item.catalog_visibility !== 'internal' &&
                String(item.institute_group || '').startsWith('investors'),
            )
            .map((item: Record<string, unknown>) => ({
              id: String(item.id || ''),
              name: String(item.name || item.id || ''),
            }))
            .filter((item: PerspectiveOption) => Boolean(item.id));
          if (masters.length > 0) {
            setInvestorCatalog(masters);
          }
        }
      })
      .catch(() => {});
  }, [open]);

  const togglePerspective = (option: PerspectiveOption) => {
    setPerspectives((prev) => {
      if (prev.some((p) => p.id === option.id)) {
        return prev.filter((p) => p.id !== option.id);
      }
      if (prev.length >= MAX_PERSPECTIVES) {
        setStatusMessage(`最多同时叠加 ${MAX_PERSPECTIVES} 个大师审视视角，请先移除一个。`);
        return prev;
      }
      return [...prev, { id: option.id, name: option.name, role: 'perspective', instituteGroup: 'investors' }];
    });
  };

  const applyPerspectivePreset = (preset: { id: PerspectivePresetId; label: string; ids: string[] }) => {
    const resolved = resolvePerspectivePreset(preset.id, investorCatalog);
    if (resolved) {
      setPerspectives(resolved.items);
      setStatusMessage(`已套用「${resolved.label}」`);
      setPerspectiveMenuOpen(false);
    }
  };

  const filteredInvestors = useMemo(() => {
    const q = perspectiveQuery.trim().toLowerCase();
    if (!q) return investorCatalog;
    return investorCatalog.filter(
      (item) => item.name.toLowerCase().includes(q) || item.id.toLowerCase().includes(q),
    );
  }, [investorCatalog, perspectiveQuery]);

  const selectedGroup = useMemo(
    () => groups.find((item) => item.id === selectedGroupId) || groups[0],
    [groups, selectedGroupId],
  );

  const contextBadge = useMemo(() => {
    const modName = MODULE_LABELS[context.module] || context.module;
    return context.asset ? `${modName} · ${context.asset}` : modName;
  }, [context.module, context.asset]);

  const quickPrompts = useMemo(
    () => QUICK_PROMPTS_BY_MODULE[context.module] || QUICK_PROMPTS_BY_MODULE.market,
    [context.module],
  );

  const saveEndpoint = (nextValue: string) => {
    setEndpoint(nextValue);
    try {
      window.localStorage.setItem(ENDPOINT_STORAGE_KEY, nextValue.trim());
    } catch {
      /* ignore storage errors */
    }
  };

  const handleCopyBrief = async () => {
    if (!prompt.trim()) {
      setStatusMessage('先输入要交给 Agent 的研究问题。');
      return;
    }
    const payload = buildHarnessTaskPayload({
      group: selectedGroup,
      prompt,
      context,
      primarySkill,
      perspectives,
      attachedTools,
    });
    const text = formatClipboardTaskBrief(payload);
    try {
      await navigator.clipboard.writeText(text);
      setStatusMessage('已复制 Agent 任务指令，可直接粘贴到任意外部 Agent。');
    } catch {
      setStatusMessage('浏览器限制了剪贴板写入，请手动复制文本。');
    }
  };

  const handleDispatch = async () => {
    if (!prompt.trim()) {
      setStatusMessage('先输入要交给 Agent 的研究问题。');
      return;
    }
    const target = endpoint.trim();
    if (!target || !/^https?:\/\//i.test(target)) {
      setShowConfig(true);
      setStatusMessage('尚未配置外部 Agent 接口地址，可在此填写 Webhook 或点左下角复制指令。');
      return;
    }
    const payload = buildHarnessTaskPayload({
      group: selectedGroup,
      prompt,
      context,
      primarySkill,
      perspectives,
      attachedTools,
    });
    setBusy(true);
    setStatusMessage('正在发送给研究 Agent…');
    try {
      const resp = await fetch(target, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      setStatusMessage(`已发送至 ${selectedGroup.name} Agent。`);
      setPrompt('');
    } catch (err) {
      setStatusMessage(
        `发送失败（${err instanceof Error ? err.message : '网络错误'}），可先点复制指令继续。`,
      );
    } finally {
      setBusy(false);
    }
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragStateRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      originX: pos.x,
      originY: pos.y,
      moved: false,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    const drag = dragStateRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    const dx = e.clientX - drag.startX;
    const dy = e.clientY - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) >= DRAG_THRESHOLD_PX) {
      drag.moved = true;
      setDragging(true);
    }
    if (drag.moved) {
      setPos(clampFabPosition({ x: drag.originX + dx, y: drag.originY + dy }));
    }
  };

  const finishPointerDrag = (e: React.PointerEvent<HTMLButtonElement>) => {
    const drag = dragStateRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    if (drag.moved) {
      const finalPos = clampFabPosition({
        x: drag.originX + (e.clientX - drag.startX),
        y: drag.originY + (e.clientY - drag.startY),
      });
      setPos(finalPos);
      saveStoredPosition(finalPos);
      suppressNextClickRef.current = true;
    }
    dragStateRef.current = null;
    setDragging(false);
  };

  const handleFabClick = () => {
    if (suppressNextClickRef.current) {
      suppressNextClickRef.current = false;
      return;
    }
    setOpen((prev) => !prev);
  };

  const handleTextareaKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !busy) {
      e.preventDefault();
      void handleDispatch();
    }
  };

  const placeDrawerBelow = typeof window !== 'undefined' && pos.y < window.innerHeight * 0.45;
  const placeDrawerRight = typeof window !== 'undefined' && pos.x < window.innerWidth * 0.45;

  return (
    <>
      {drawerRendered && typeof document !== 'undefined'
        ? createPortal(
            <div
              className={`rwb-agent-backdrop${drawerClosing ? ' is-closing' : ''}`}
              aria-hidden="true"
              onPointerDown={(e) => {
                e.stopPropagation();
                setRoleMenuOpen(false);
                setOpen(false);
              }}
            />,
            document.body,
          )
        : null}
      <div
        ref={bridgeRef}
        className={`rwb-harness-bridge ${dragging ? 'is-dragging' : ''} ${placeDrawerBelow ? 'drawer-below' : 'drawer-above'} ${placeDrawerRight ? 'drawer-align-left' : 'drawer-align-right'}`}
        data-harness-bridge="1"
        style={{ left: `${pos.x}px`, top: `${pos.y}px` }}
      >
        {drawerRendered ? (
          <section
            className={`rwb-harness-drawer rwb-agent-popover${drawerClosing ? ' is-closing' : ''}`}
            role="dialog"
            aria-label="研究 Agent"
          >
          <header className="rwb-agent-head">
            <div className="rwb-agent-title-wrap">
              <span className="rwb-agent-avatar" aria-hidden="true">
                <ShellIcon name="robot" />
              </span>
              <div className="rwb-agent-title-text">
                <strong>研究 Agent</strong>
                <span className="rwb-agent-context-pill">{contextBadge}</span>
              </div>
            </div>
            <button
              type="button"
              className="rwb-agent-close"
              onClick={() => setOpen(false)}
              aria-label="关闭研究 Agent"
              title="关闭 (ESC)"
            >
              <ShellIcon name="close" />
            </button>
          </header>

          <div className="rwb-agent-body">
            <div className="rwb-agent-role-row">
              <span className="rwb-agent-role-label">研究方向</span>
              <button
                ref={roleTriggerRef}
                type="button"
                className={`rwb-agent-role-trigger ${roleMenuOpen ? 'is-open' : ''}`.trim()}
                aria-haspopup="listbox"
                aria-expanded={roleMenuOpen}
                aria-label="选择研究方向"
                onClick={toggleRoleMenu}
              >
                <span className="rwb-agent-role-value">
                  <span className="rwb-agent-role-div">{selectedGroup.division}</span>
                  <span className="rwb-agent-role-sep" aria-hidden="true">·</span>
                  <span className="rwb-agent-role-name">{selectedGroup.name}</span>
                </span>
                <span className="rwb-agent-select-chevron" aria-hidden="true">
                  <ShellIcon name="chevronDown" />
                </span>
              </button>
            </div>

            <div className="rwb-agent-chips" aria-label="快捷提问">
              {quickPrompts.map((item) => (
                <button
                  key={item}
                  type="button"
                  className="rwb-agent-chip"
                  onClick={() => {
                    setPrompt(item);
                    setStatusMessage('');
                  }}
                >
                  {item}
                </button>
              ))}
            </div>

            {primarySkill || perspectives.length > 0 || attachedTools.length > 0 ? (
              <div className="rwb-agent-attachments" aria-label="已挂载能力与工具">
                {primarySkill ? (
                  <span className="rwb-agent-attach-chip is-primary">
                    <span>
                      主技能 · {primarySkill.name}
                      {primarySkill.requiredTools?.length
                        ? ` (${primarySkill.requiredTools.length} 工具)`
                        : ''}
                    </span>
                    <button
                      type="button"
                      className="rwb-agent-attach-remove"
                      aria-label={`移除主技能 ${primarySkill.name}`}
                      onClick={() => setPrimarySkill(null)}
                    >
                      ×
                    </button>
                  </span>
                ) : null}
                {perspectives.map((p) => (
                  <span key={`p-${p.id}`} className="rwb-agent-attach-chip is-perspective">
                    <span>视角 · {p.name.replace(/（.*）/, '')}</span>
                    <button
                      type="button"
                      className="rwb-agent-attach-remove"
                      aria-label={`移除视角 ${p.name}`}
                      onClick={() => setPerspectives((prev) => prev.filter((item) => item.id !== p.id))}
                    >
                      ×
                    </button>
                  </span>
                ))}
                {attachedTools.map((t) => (
                  <span key={`t-${t.id}`} className="rwb-agent-attach-chip is-tool">
                    <span>工具 · {t.id}</span>
                    <button
                      type="button"
                      className="rwb-agent-attach-remove"
                      aria-label={`移除工具 ${t.id}`}
                      onClick={() => setAttachedTools((prev) => prev.filter((item) => item.id !== t.id))}
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            ) : null}

            <div className="rwb-agent-composer">
              <textarea
                rows={3}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={handleTextareaKeyDown}
                placeholder="输入研究问题或分析指令…（⌘↵ 发送）"
                aria-label="向研究 Agent 提问"
              />
              <div className="rwb-agent-composer-bar">
                <div className="rwb-agent-composer-tools">
                  <button
                    type="button"
                    className={`rwb-agent-tool-btn ${perspectiveMenuOpen || perspectives.length > 0 ? 'is-configured' : ''}`.trim()}
                    onClick={() => {
                      setPerspectiveMenuOpen((prev) => !prev);
                      setShowConfig(false);
                    }}
                    aria-expanded={perspectiveMenuOpen}
                    title="叠加买方大师审视视角（最多 3 位）"
                  >
                    <ShellIcon name="layers" />
                    <span>{perspectives.length ? `视角 (${perspectives.length}/3)` : '+ 审视视角'}</span>
                  </button>
                  <button
                    type="button"
                    className={`rwb-agent-tool-btn ${showConfig || endpoint.trim() ? 'is-configured' : ''}`.trim()}
                    onClick={() => {
                      setShowConfig((prev) => !prev);
                      setPerspectiveMenuOpen(false);
                    }}
                    aria-expanded={showConfig}
                    title="配置外部 Agent 接口（Webhook / Paperclip）"
                  >
                    <ShellIcon name="plug" />
                    <span>{endpoint.trim() ? '已连接口' : '接口'}</span>
                  </button>
                  <button
                    type="button"
                    className="rwb-agent-tool-btn"
                    onClick={handleCopyBrief}
                    disabled={busy}
                    title="复制结构化任务指令"
                  >
                    <ShellIcon name="copy" />
                    <span>复制</span>
                  </button>
                </div>
                <button
                  type="button"
                  className="rwb-agent-send-btn"
                  onClick={handleDispatch}
                  disabled={busy}
                >
                  <ShellIcon name="send" />
                  <span>{busy ? '发送中…' : '发送'}</span>
                </button>
              </div>
            </div>

            {perspectiveMenuOpen ? (
              <div className="rwb-agent-perspective-box" aria-label="选择审视视角">
                <div className="rwb-agent-preset-row">
                  {PERSPECTIVE_PRESETS.map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      className="rwb-agent-preset-btn"
                      onClick={() => applyPerspectivePreset(preset)}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
                <input
                  type="search"
                  className="rwb-agent-perspective-search"
                  value={perspectiveQuery}
                  onChange={(e) => setPerspectiveQuery(e.target.value)}
                  placeholder="搜索 33 位买方大师视角…"
                  aria-label="搜索买方大师视角"
                />
                <div className="rwb-agent-perspective-list">
                  {filteredInvestors.map((master) => {
                    const active = perspectives.some((p) => p.id === master.id);
                    return (
                      <button
                        key={master.id}
                        type="button"
                        className={`rwb-agent-perspective-item ${active ? 'is-active' : ''}`.trim()}
                        onClick={() => togglePerspective(master)}
                      >
                        <span>{master.name}</span>
                        {active ? <ShellIcon name="check" /> : null}
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : null}

            {showConfig ? (
              <div className="rwb-agent-endpoint-box">
                <label className="rwb-agent-endpoint-label" htmlFor="rwb-agent-endpoint-input">
                  外部 Agent 接口地址（Webhook / Paperclip）
                </label>
                <input
                  id="rwb-agent-endpoint-input"
                  type="url"
                  value={endpoint}
                  onChange={(e) => saveEndpoint(e.target.value)}
                  placeholder="http://127.0.0.1:3100/api/tasks"
                />
              </div>
            ) : null}

            {statusMessage ? (
              <p className="rwb-agent-status" role="status">
                {statusMessage}
              </p>
            ) : null}
          </div>
        </section>
      ) : null}

      <button
        type="button"
        className="rwb-harness-fab"
        data-harness-bridge-trigger="1"
        aria-expanded={open}
        aria-label="研究 Agent（点击打开，按住可拖动）"
        title="研究 Agent（点击打开 · 按住可拖动）"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishPointerDrag}
        onPointerCancel={finishPointerDrag}
        onClick={handleFabClick}
      >
        <ShellIcon name="robot" />
      </button>

      {roleMenuOpen && roleMenuPos && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={roleMenuRef}
              className="rwb-agent-role-menu"
              role="listbox"
              aria-label="选择研究方向"
              style={{
                top: `${roleMenuPos.top}px`,
                left: `${roleMenuPos.left}px`,
                width: `${roleMenuPos.width}px`,
              }}
            >
              {groupedOptions.map(([division, items]) => (
                <div key={division} className="rwb-agent-role-group">
                  <div className="rwb-agent-role-group-title">{division}</div>
                  {items.map((item) => {
                    const selected = item.id === selectedGroup.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        role="option"
                        aria-selected={selected}
                        className={`rwb-agent-role-option ${selected ? 'is-selected' : ''}`.trim()}
                        onClick={() => {
                          setSelectedGroupId(item.id);
                          setRoleMenuOpen(false);
                        }}
                      >
                        <span className="rwb-agent-role-option-label">{item.name}</span>
                        {selected ? (
                          <span className="rwb-agent-role-option-check" aria-hidden="true">
                            <ShellIcon name="check" />
                          </span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>,
            document.body,
          )
        : null}
      </div>
    </>
  );
}
