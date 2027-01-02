import {
  Suspense,
  lazy,
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ComponentType,
  type ReactNode,
} from 'react';
import { createPortal, flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { Field, GlassCard, Select, StateView } from './components';
import {
  CommandPaletteModal,
  isCommandPaletteShortcut,
  searchShellAssetsForPalette,
  type CommandPaletteItem,
} from './components/CommandPaletteModal';
import {
  UndoToastHost,
  installGlobalUndoToastBridge,
  subscribeUndoToastBus,
  type UndoToastItem,
} from './components/UndoToastHost';
import {
  COLLAB_DRAWER_EVENT,
  CollaborationCenterDrawer,
  OfflineReadOnlyBanner,
} from './components/CollaborationPanels';
import {
  WorkspaceErrorBoundary as CoreWorkspaceErrorBoundary,
  sanitizeWorkspaceErrorMessage as coreSanitizeWorkspaceErrorMessage,
  type WorkspaceErrorBoundaryProps,
} from './components/WorkspaceErrorBoundary';
import { ShellIcon } from './icons';
import { createRoutePrefetcher } from './utils/routePrefetch';
import { ContextPanel, type ContextPanelProps } from './ContextPanel';
import { applyStartupDefaultHome } from './device-prefs';
import { PrimaryRail, type PrimaryRailProps } from './PrimaryRail';
import { SecondarySidebar, type SecondarySidebarProps } from './SecondarySidebar';
import { FinGPTWorkspace } from './FinGPTWorkspace';
import './vibe/registerVibeExtensions';
import { HarnessBridgeWidget } from './HarnessBridgeWidget';
import { OverlaysHost } from './OverlaysHost';
import type { DeliveryCenter } from './DeliveryCenter';
import type { InstituteStudioWorkspaceProps } from './institute/InstituteStudioWorkspace';
import type { LogicWorkspaceProps } from './LogicWorkspace';
import type { TodayWorkspaceProps } from './TodayWorkspace';
import type { TopicsWorkspaceProps } from './TopicsWorkspace';
import type { SettingsWorkbenchProps } from './SettingsWorkbench';
import type { SimulationWorkspaceComponentProps } from './SimulationWorkspace';
import type { StrategyMacroWorkspaceProps } from './StrategyMacroWorkspace';
import type { StrategyFrameworksWorkspaceProps } from './StrategyFrameworksWorkspace';
import type { StrategyJournalWorkspaceProps } from './StrategyJournalWorkspace';
import type { StrategyEtfSimWorkspaceProps } from './StrategyEtfSimWorkspace';
import type { SkillsWorkspaceComponentProps } from './SkillsWorkspace';
import type {
  AccountHistoryWorkspaceProps,
  AssetWorkspaceProps,
  FinGPTWorkspaceProps,
  IntelWorkspaceProps,
  MarketWorkspaceProps,
  OperationsWorkspaceProps,
  OverlaysHostProps,
  ProgressWorkspaceProps,
  ReportsWorkspaceProps,
  WorkspaceNotice,
} from './workspace-types';
import { Topbar, type SearchResultsModel, type TopbarProps } from './Topbar';

// Route-level lazy loading + render-boundary memo wrappers: shell_assets.py validates
// SHA-256-pinned `chunks/*.js` alongside `shell.js`/`shell.css`, so heavy workspaces are
// split into dedicated route chunks and isolated from frequent topbar/chrome updates.
const MemoTopbar = memo(Topbar);
const MemoPrimaryRail = memo(PrimaryRail);
const MemoSecondarySidebar = memo(SecondarySidebar);
const MemoContextPanel = memo(ContextPanel);
const MemoOverlaysHost = memo(OverlaysHost);
const MemoHarnessBridgeWidget = memo(HarnessBridgeWidget);

type LazyWorkspaceEntry<C extends ComponentType<any>> = {
  Component: C;
  isResolved: () => boolean;
  preload: () => Promise<unknown>;
  subscribe: (listener: () => void) => () => void;
};

function createLazyWorkspace<C extends ComponentType<any>>(
  loader: () => Promise<{ default: C }>,
): LazyWorkspaceEntry<C> {
  let resolved: C | null = null;
  let inflight: Promise<{ default: C }> | null = null;
  const listeners = new Set<() => void>();
  const load = () => {
    if (!inflight) {
      inflight = loader().then((mod) => {
        resolved = memo(mod.default) as unknown as C;
        for (const notify of [...listeners]) {
          try {
            notify();
          } catch {
            /* ignore listener errors after host teardown */
          }
        }
        listeners.clear();
        return mod;
      });
    }
    return inflight;
  };
  const LazyInner = lazy(load);
  function LazyWorkspaceBoundary(props: Record<string, unknown>) {
    if (resolved) {
      const Comp = resolved as ComponentType<Record<string, unknown>>;
      return <Comp {...props} />;
    }
    const Inner = LazyInner as unknown as ComponentType<Record<string, unknown>>;
    return <Inner {...props} />;
  }
  return {
    Component: LazyWorkspaceBoundary as unknown as C,
    isResolved: () => resolved !== null,
    preload: load,
    subscribe(listener: () => void) {
      if (resolved) return () => {};
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

const LazySettingsWorkbench = createLazyWorkspace(() =>
  import('./SettingsWorkbench').then((m) => ({ default: m.SettingsWorkbench })),
);
const LazyInstituteStudio = createLazyWorkspace(() =>
  import('./institute/InstituteStudioWorkspace').then((m) => ({ default: m.InstituteStudioWorkspace })),
);
const LazyAgentHudRail = lazy(() =>
  import('./vibe/AgentHudRail').then((m) => ({ default: m.AgentHudRail })),
);
const LazyMarketWorkspace = createLazyWorkspace(() =>
  import('./MarketWorkspace').then((m) => ({ default: m.MarketWorkspace })),
);
const LazyAssetWorkspace = createLazyWorkspace(() =>
  import('./AssetWorkspace').then((m) => ({ default: m.AssetWorkspace })),
);
const LazyIntelWorkspace = createLazyWorkspace(() =>
  import('./IntelWorkspace').then((m) => ({ default: m.IntelWorkspace })),
);
const LazyLogicWorkspace = createLazyWorkspace(() =>
  import('./LogicWorkspace').then((m) => ({ default: m.LogicWorkspace })),
);
const LazyStrategyMacroWorkspace = createLazyWorkspace(() =>
  import('./StrategyMacroWorkspace').then((m) => ({ default: m.StrategyMacroWorkspace })),
);
const LazyStrategyFrameworksWorkspace = createLazyWorkspace(() =>
  import('./StrategyFrameworksWorkspace').then((m) => ({ default: m.StrategyFrameworksWorkspace })),
);
const LazyStrategyJournalWorkspace = createLazyWorkspace(() =>
  import('./StrategyJournalWorkspace').then((m) => ({ default: m.StrategyJournalWorkspace })),
);
const LazyStrategyEtfSimWorkspace = createLazyWorkspace(() =>
  import('./StrategyEtfSimWorkspace').then((m) => ({ default: m.StrategyEtfSimWorkspace })),
);
const LazySimulationWorkspace = createLazyWorkspace(() =>
  import('./SimulationWorkspace').then((m) => ({ default: m.SimulationWorkspace })),
);
const LazySkillsWorkspace = createLazyWorkspace(() =>
  import('./SkillsWorkspace').then((m) => ({ default: m.SkillsWorkspace })),
);
const LazyDeliveryCenter = createLazyWorkspace(() =>
  import('./DeliveryCenter').then((m) => ({ default: m.DeliveryCenter })),
);
const LazyReportsWorkspace = createLazyWorkspace(() =>
  import('./ReportsWorkspace').then((m) => ({ default: m.ReportsWorkspace })),
);
// Warm the Reports route boundary handle after module load (ws-reports is already a
// dedicated verified chunk in shell-dist/chunks/) so short-flush cold renders commit
// ReportDesk's initial periods fetch without an extra suspend-fallback tick.
void LazyReportsWorkspace.preload();
const LazyTopicsWorkspace = createLazyWorkspace(() =>
  import('./TopicsWorkspace').then((m) => ({ default: m.TopicsWorkspace })),
);
const LazyOperationsWorkspace = createLazyWorkspace(() =>
  import('./OperationsWorkspace').then((m) => ({ default: m.OperationsWorkspace })),
);
const LazyProgressWorkspace = createLazyWorkspace(() =>
  import('./ProgressWorkspace').then((m) => ({ default: m.ProgressWorkspace })),
);
const LazyAccountHistoryWorkspace = createLazyWorkspace(() =>
  import('./AccountHistoryWorkspace').then((m) => ({ default: m.AccountHistoryWorkspace })),
);
const LazyTodayWorkspace = createLazyWorkspace(() =>
  import('./TodayWorkspace').then((m) => ({ default: m.TodayWorkspace })),
);

const MemoSettingsWorkbench = LazySettingsWorkbench.Component;
const MemoInstituteStudio = LazyInstituteStudio.Component;
const MemoMarketWorkspace = LazyMarketWorkspace.Component;
const MemoAssetWorkspace = LazyAssetWorkspace.Component;
const MemoIntelWorkspace = LazyIntelWorkspace.Component;
const MemoLogicWorkspace = LazyLogicWorkspace.Component;
const MemoStrategyMacroWorkspace = LazyStrategyMacroWorkspace.Component;
const MemoStrategyFrameworksWorkspace = LazyStrategyFrameworksWorkspace.Component;
const MemoStrategyJournalWorkspace = LazyStrategyJournalWorkspace.Component;
const MemoStrategyEtfSimWorkspace = LazyStrategyEtfSimWorkspace.Component;
const MemoSimulationWorkspace = LazySimulationWorkspace.Component;
const MemoSkillsWorkspace = LazySkillsWorkspace.Component;
const MemoDeliveryCenter = LazyDeliveryCenter.Component;
const MemoReportsWorkspace = LazyReportsWorkspace.Component;
const MemoTopicsWorkspace = LazyTopicsWorkspace.Component;
const MemoOperationsWorkspace = LazyOperationsWorkspace.Component;
const MemoProgressWorkspace = LazyProgressWorkspace.Component;
const MemoAccountHistoryWorkspace = LazyAccountHistoryWorkspace.Component;
const MemoTodayWorkspace = LazyTodayWorkspace.Component;

type RouteSkeletonLayout = 'feed' | 'cards' | 'table' | 'split' | 'detail';

function resolveLazyWorkspaceForHref(href: string): LazyWorkspaceEntry<any> | null {
  const cleaned = href.trim().replace(/^#\/?/, '');
  if (!cleaned) return null;
  const [rawPath = ''] = cleaned.split('?');
  const path = rawPath.replace(/\/+$/, '').toLowerCase();
  if (!path) return null;
  if (path === 'institute' || path.startsWith('institute/')) return LazyInstituteStudio;
  if (path === 'market' || path.startsWith('market/')) return LazyMarketWorkspace;
  if (path === 'assets' || path.startsWith('assets/')) return LazyAssetWorkspace;
  if (path === 'intel' || path.startsWith('intel/') || path === 'aihot' || path.startsWith('aihot/')) {
    return LazyIntelWorkspace;
  }
  if (path === 'frameworks' || path.startsWith('frameworks/')) return LazyLogicWorkspace;
  if (path === 'simulation' || path === 'simulation/macro') return LazyStrategyMacroWorkspace;
  if (path === 'simulation/cockpit') return LazyStrategyFrameworksWorkspace;
  if (path === 'simulation/journal') return LazyStrategyJournalWorkspace;
  if (path === 'simulation/etf') return LazyStrategyEtfSimWorkspace;
  if (path.startsWith('simulation/')) return LazySimulationWorkspace;
  if (path === 'skills' || path.startsWith('skills/')) return LazySkillsWorkspace;
  if (path === 'delivery' || path.startsWith('delivery/')) return LazyDeliveryCenter;
  if (path === 'reports' || path.startsWith('reports/')) return LazyReportsWorkspace;
  if (path === 'topics' || path.startsWith('topics/')) return LazyTopicsWorkspace;
  if (path === 'operations' || path.startsWith('operations/')) return LazyOperationsWorkspace;
  if (path === 'progress' || path.startsWith('progress/')) return LazyProgressWorkspace;
  if (path === 'history' || path.startsWith('history/') || path === 'account' || path.startsWith('account/')) {
    return LazyAccountHistoryWorkspace;
  }
  if (path === 'overview' || path.startsWith('overview/') || path === 'today' || path.startsWith('today/')) return LazyTodayWorkspace;
  if (path === 'settings' || path.startsWith('settings/')) return LazySettingsWorkbench;
  return null;
}

const shellRoutePrefetcher = createRoutePrefetcher(resolveLazyWorkspaceForHref);

export function prefetchRouteChunk(href: string | null | undefined): boolean {
  return shellRoutePrefetcher.prefetchHref(href);
}

function prefetchFromEventTarget(target: EventTarget | null) {
  shellRoutePrefetcher.prefetchFromEventTarget(target);
}

const IDLE_PREFETCH_ROUTES: readonly string[] = [
  '#/market',
  '#/assets',
  '#/intel/discovery',
];

const SHELL_COMMAND_PALETTE_EVENT = 'rwb:open-command-palette';

function navigateToShellHash(href: string): void {
  if (typeof window === 'undefined' || !href) return;
  const target = href.startsWith('#') ? href : `#${href}`;
  if (window.location) {
    window.location.hash = target;
  }
}

interface ShellLakeReadiness {
  ready: boolean;
  statusLabel?: string;
  summary?: string;
  coverageCount?: number;
  latestTradeDate?: string;
  degradedReason?: string;
}

function readShellLakeReadiness(): ShellLakeReadiness {
  const injected = (globalThis as { __RWB_LAKE_READINESS__?: Partial<ShellLakeReadiness> })
    .__RWB_LAKE_READINESS__;
  if (injected && typeof injected === 'object') {
    return {
      ready: injected.ready !== false,
      statusLabel: injected.statusLabel,
      summary: injected.summary,
      coverageCount: injected.coverageCount,
      latestTradeDate: injected.latestTradeDate,
      degradedReason: injected.degradedReason,
    };
  }
  return {
    ready: true,
    statusLabel: '本地湖已就绪',
    summary: '选择下方任意投研起始场景，或按 ⌘K 搜索全市场标的（支持拼音首字母如 tftx）。',
  };
}

function buildShellCommandItems(onOpenCollab: () => void): CommandPaletteItem[] {
  return [
    {
      id: 'route-institute',
      category: 'route',
      title: '投研研究所',
      subtitle: '#/institute · 15 位卖方×红队多 Agent 协作、组织架构树与技能演进',
      keywords: ['institute', 'yanjiusuo', 'agents', 'chat', 'skills', 'decisions'],
      icon: 'robot',
      payload: { href: '#/institute' },
    },
    {
      id: 'route-today',
      category: 'route',
      title: '今日总览',
      subtitle: '#/today · 待办、审批与数据动态',
      keywords: ['today', 'jinri', 'overview'],
      icon: 'calendarClock',
      payload: { href: '#/today' },
    },
    {
      id: 'route-market',
      category: 'route',
      title: '市场全景',
      subtitle: '#/market · 全球指数、A股热点与市场宽度',
      keywords: ['market', 'shichang', 'dashboard'],
      icon: 'navMarket',
      payload: { href: '#/market' },
    },
    {
      id: 'route-assets',
      category: 'route',
      title: '自选终端',
      subtitle: '#/assets · K 线终端、筹码分布与 F9 档案',
      keywords: ['assets', 'zixuan', 'f9', 'kline'],
      icon: 'navAssets',
      payload: { href: '#/assets' },
    },
    {
      id: 'route-assets-search',
      category: 'route',
      title: '全市场看盘',
      subtitle: '#/assets/search · 多资产检索与快速看盘',
      keywords: ['search', 'kanpan', 'stock', 'etf'],
      icon: 'search',
      payload: { href: '#/assets/search' },
    },
    {
      id: 'route-intel',
      category: 'route',
      title: '实时资讯',
      subtitle: '#/intel/discovery · 7x24 快讯与催化事件',
      keywords: ['intel', 'qingbao', 'news', 'discovery'],
      icon: 'navIntel',
      payload: { href: '#/intel/discovery' },
    },
    {
      id: 'route-frameworks',
      category: 'route',
      title: '主线与逻辑',
      subtitle: '#/frameworks · 今日裁决、主线图谱与标的库',
      keywords: ['logic', 'frameworks', 'luoji', 'zhuxian'],
      icon: 'navLogic',
      payload: { href: '#/frameworks' },
    },
    {
      id: 'route-simulation',
      category: 'route',
      title: '宏观与策略配置',
      subtitle: '#/simulation/macro · 择时模型与组合回测',
      keywords: ['strategy', 'simulation', 'celue', 'macro'],
      icon: 'navStrategy',
      payload: { href: '#/simulation/macro' },
    },
    {
      id: 'route-reports',
      category: 'route',
      title: '研报中心',
      subtitle: '#/reports · 机构级研报撰写与协同审核',
      keywords: ['reports', 'yanbao', 'baogao'],
      icon: 'navReports',
      payload: { href: '#/reports' },
    },
    {
      id: 'route-delivery',
      category: 'route',
      title: '成果交付中心',
      subtitle: '#/delivery · 周期产物与渠道分发',
      keywords: ['delivery', 'chengguo', 'publish'],
      icon: 'archive',
      payload: { href: '#/delivery' },
    },
    {
      id: 'route-topics',
      category: 'route',
      title: '研究专题',
      subtitle: '#/topics · 研究框架看板与知识库',
      keywords: ['topics', 'zhuanti', 'board'],
      icon: 'layers',
      payload: { href: '#/topics' },
    },
    {
      id: 'route-skills',
      category: 'route',
      title: '能力与连接器',
      subtitle: '#/skills · AI 投研技能与数据源插件',
      keywords: ['skills', 'nengli', 'connector', 'mcp'],
      icon: 'navCapability',
      payload: { href: '#/skills' },
    },
    {
      id: 'route-settings-data',
      category: 'route',
      title: '数据源与质量中心',
      subtitle: '#/settings/data · 本地湖状态与数据源配置',
      keywords: ['datahub', 'lake', 'shuju', 'settings'],
      icon: 'database',
      payload: { href: '#/settings/data' },
    },
    {
      id: 'skill-fingpt-ask',
      category: 'skill',
      title: '新建 AI Copilot 投研对话',
      subtitle: '#/fingpt?view=ask · 深度问答、财报比对与图表生成',
      keywords: ['ai', 'copilot', 'fingpt', 'ask', 'chat'],
      icon: 'spark',
      badge: 'Copilot',
      payload: { href: '#/fingpt?view=ask' },
    },
    {
      id: 'skill-f9-diagnosis',
      category: 'skill',
      title: '个股 F9 深度诊断',
      subtitle: '快速切换资产终端检视财务、估值与事件全景',
      keywords: ['f9', 'diagnosis', 'stock', 'gegu'],
      icon: 'candles',
      badge: 'F9',
      payload: { href: '#/assets' },
    },
    {
      id: 'skill-dividend-timing',
      category: 'skill',
      title: '中证红利全收益择时复核',
      subtitle: '基于本地 PIT 研究湖检查红利择时信号',
      keywords: ['dividend', 'hongli', 'timing', 'zeshi'],
      icon: 'trendingUp',
      badge: '择时',
      payload: { href: '#/simulation/macro' },
    },
    {
      id: 'action-collab-center',
      category: 'action',
      title: '打开协作与只读 MCP 中心',
      subtitle: '查看当前角色权限、软删除回收站与外部 AI MCP 配置',
      keywords: ['collab', 'xiezuo', 'mcp', 'recycle', 'role', 'rbac'],
      icon: 'shield',
      badge: '协作',
      onSelect: onOpenCollab,
    },
  ];
}

function LazyRouteHost({
  entry,
  layout = 'cards',
  render,
}: {
  entry: LazyWorkspaceEntry<any> | null;
  layout?: RouteSkeletonLayout;
  render: () => ReactNode;
}) {
  const [, setTick] = useState(0);
  useLayoutEffect(() => {
    if (!entry || entry.isResolved()) return;
    return entry.subscribe(() => {
      try {
        flushSync(() => setTick((tick) => tick + 1));
        flushSync(() => {});
      } catch {
        /* ignore if host DOM was torn down before chunk resolved */
      }
    });
  }, [entry]);
  return <Suspense fallback={<WorkspaceRouteFallback layout={layout} />}>{render()}</Suspense>;
}

function WorkspaceRouteFallback({ layout = 'cards' }: { layout?: RouteSkeletonLayout }) {
  return (
    <div
      className="page-content rwb-route-skeleton"
      role="status"
      aria-live="polite"
      aria-busy="true"
      data-route-skeleton={layout}
    >
      <StateView variant="loading" layout={layout} title="加载工作区" />
    </div>
  );
}

export type { WorkspaceErrorBoundaryProps };

export function sanitizeWorkspaceErrorMessage(error: unknown): string {
  return coreSanitizeWorkspaceErrorMessage(error);
}

/**
 * Per-workspace ErrorBoundary wrapper delegating to `components/WorkspaceErrorBoundary.tsx`.
 * Contract markers: `data-workspace-error-boundary=`, `data-workspace-error-retry=`, "重新加载当前模块".
 */
export class WorkspaceErrorBoundary extends CoreWorkspaceErrorBoundary {}

function isEditableBlockTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || typeof el !== 'object') return false;
  const tag = String(el.tagName || '').toUpperCase();
  if (tag === 'TEXTAREA') return true;
  if (el.isContentEditable) return true;
  if (typeof el.closest === 'function') {
    if (el.closest('textarea, [contenteditable="true"], [contenteditable=""]')) return true;
  }
  return false;
}

export function focusQuickSearchFromShortcut(doc: Document | undefined = globalThis.document): boolean {
  if (!doc || typeof doc.querySelector !== 'function') return false;
  const bottomInput = doc.querySelector<HTMLInputElement>(
    '#rwb-global-quick-search .rwb-gqs-input, .rwb-gqs-input',
  );
  if (bottomInput && !bottomInput.disabled && !bottomInput.hidden) {
    bottomInput.focus({ preventScroll: true });
    if (typeof bottomInput.select === 'function' && bottomInput.value) {
      bottomInput.select();
    }
    return true;
  }
  const topbarInput = doc.querySelector<HTMLInputElement>('#global-search, [data-global-search]');
  if (topbarInput && !topbarInput.disabled && !topbarInput.closest?.('[hidden]')) {
    topbarInput.focus({ preventScroll: true });
    if (typeof topbarInput.select === 'function' && topbarInput.value) {
      topbarInput.select();
    }
    return true;
  }
  const trigger = doc.querySelector<HTMLElement>('[data-toggle-search]');
  if (trigger && typeof trigger.click === 'function') {
    trigger.click();
    return true;
  }
  return false;
}

export function handleGlobalQuickSearchShortcut(
  event: KeyboardEvent,
  doc: Document | undefined = globalThis.document,
): boolean {
  if (event.isComposing || event.defaultPrevented || event.altKey || event.shiftKey) return false;
  const isCmdOrCtrlK = (event.metaKey || event.ctrlKey) && String(event.key || '').toLowerCase() === 'k';
  if (!isCmdOrCtrlK) return false;
  if (isEditableBlockTarget(event.target)) return false;
  const focused = focusQuickSearchFromShortcut(doc);
  if (focused) {
    event.preventDefault();
  }
  return focused;
}

const EMPTY_NOTICES: WorkspaceNotice[] = [];

function mergeWorkspaceNotices(
  base: WorkspaceNotice[],
  extra?: WorkspaceNotice[],
): WorkspaceNotice[] {
  const hasBase = base.length > 0;
  const hasExtra = Boolean(extra && extra.length > 0);
  if (!hasBase && !hasExtra) return EMPTY_NOTICES;
  if (!hasBase && extra) return extra;
  if (!hasExtra) return base;
  return [...base, ...extra!];
}

type AppearanceField = { name: string; label: string; choices: [string, string][] };

export interface WorkbenchProps {
  className: string;
  topbar: TopbarProps | string;
  rail: PrimaryRailProps;
  sidebar: SecondarySidebarProps | string | null;
  page: string;
  context: ContextPanelProps | string | null;
  backdropOpen?: boolean;
  overlays: string;
  preserveFinGPT: boolean;
  appearance: { picker: string; fields: AppearanceField[] } | null;
  settings?: SettingsWorkbenchProps | null;
  fingpt?: FinGPTWorkspaceProps | null;
  institute?: InstituteStudioWorkspaceProps | null;
  market?: MarketWorkspaceProps | null;
  assets?: AssetWorkspaceProps | null;
  intel?: IntelWorkspaceProps | null;
  logic?: LogicWorkspaceProps | null;
  strategyMacro?: StrategyMacroWorkspaceProps | null;
  strategyFrameworks?: StrategyFrameworksWorkspaceProps | null;
  strategyJournal?: StrategyJournalWorkspaceProps | null;
  strategyEtf?: StrategyEtfSimWorkspaceProps | null;
  simulation?: SimulationWorkspaceComponentProps | null;
  skills?: SkillsWorkspaceComponentProps | null;
  delivery?: Parameters<typeof DeliveryCenter>[0] | null;
  reports?: ReportsWorkspaceProps | null;
  topics?: TopicsWorkspaceProps | null;
  operations?: OperationsWorkspaceProps | null;
  progress?: ProgressWorkspaceProps | null;
  accountHistory?: AccountHistoryWorkspaceProps | null;
  today?: TodayWorkspaceProps | null;
  overlaysProps?: OverlaysHostProps | null;
  notices?: WorkspaceNotice[];
  noticesHtml?: string;
}

const EMPTY_SEARCH_RESULTS: SearchResultsModel = {
  isClawNative: false,
  pending: false,
  error: '',
  unavailableCount: 0,
  hasMore: false,
  heading: '',
  emptyText: '',
  sessions: [],
  capabilities: [],
};

function normalizeTopbar(topbar: WorkbenchProps['topbar']): TopbarProps {
  if (topbar && typeof topbar === 'object') return topbar;
  return {
    secondaryOpen: false,
    searchOpen: false,
    searchQuery: '',
    breadcrumb: null,
    hasContextControl: false,
    contextOpen: false,
    runtimeStatus: null,
    searchResults: EMPTY_SEARCH_RESULTS,
  };
}

function normalizeSidebar(sidebar: WorkbenchProps['sidebar']): SecondarySidebarProps | null {
  if (!sidebar || typeof sidebar !== 'object') return null;
  return sidebar;
}

const FINGPT_PANEL_WIDTH_KEY = 'rwb.fingpt.panel_width';
const FINGPT_MIN_SPACE_WIDTH = 336;
const FINGPT_MIN_CENTER_WIDTH = 320;

function readStoredPanelWidth(): number | null {
  try {
    const raw = globalThis.localStorage?.getItem(FINGPT_PANEL_WIDTH_KEY);
    const num = raw ? Number(raw) : NaN;
    return Number.isFinite(num) && num >= FINGPT_MIN_SPACE_WIDTH && num <= 4096 ? Math.round(num) : null;
  } catch {
    return null;
  }
}

function measureSpaceWidthLimit(shell: HTMLElement | null): number {
  const available = shell?.clientWidth ?? 0;
  if (available <= 0) return 600;
  const navEl = shell?.querySelector<HTMLElement>('.navigation-column');
  const navWidth = shell?.classList.contains('sidebar-collapsed')
    ? 0
    : (navEl?.getBoundingClientRect().width || 60);
  const historyEl = shell?.querySelector<HTMLElement>('.fg-history');
  const historyWidth = historyEl ? historyEl.getBoundingClientRect().width : 0;
  return Math.max(FINGPT_MIN_SPACE_WIDTH, Math.floor(available - navWidth - historyWidth - FINGPT_MIN_CENTER_WIDTH));
}

// Keep the handle mounted on the main column even when the panel is closed.
function ResearchSplitter({ open }: { open: boolean }) {
  const handle = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: number; x: number; width: number; preferred: number | null; moved: boolean } | null>(null);
  const [preferred, setPreferred] = useState<number | null>(() => readStoredPanelWidth());
  const [defaultWidth, setDefaultWidth] = useState(400);
  const [limit, setLimit] = useState(600);
  const width = Math.max(FINGPT_MIN_SPACE_WIDTH, Math.min(preferred ?? defaultWidth, limit));
  const persistPreferred = (nextWidth: number | null) => {
    setPreferred(nextWidth);
    if (nextWidth !== null) {
      try {
        globalThis.localStorage?.setItem(FINGPT_PANEL_WIDTH_KEY, String(Math.round(nextWidth)));
      } catch {
        /* ignore storage errors */
      }
    }
  };
  useLayoutEffect(() => {
    const shell = handle.current?.parentElement;
    if (!shell || typeof ResizeObserver === 'undefined') return;
    const syncBounds = () => {
      const shellWidth = shell.clientWidth;
      if (shellWidth > 0) {
        setDefaultWidth(Math.max(FINGPT_MIN_SPACE_WIDTH, Math.round(shellWidth * 37 / 96)));
      }
      setLimit(measureSpaceWidthLimit(shell));
    };
    syncBounds();
    const observer = new ResizeObserver(() => syncBounds());
    observer.observe(shell);
    const historyEl = shell.querySelector<HTMLElement>('.fg-history');
    if (historyEl) observer.observe(historyEl);
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => {
    const shell = handle.current?.parentElement;
    shell?.style.setProperty('--fg-space-width', `${width}px`);
    return () => { shell?.style.removeProperty('--fg-space-width'); };
  }, [width]);
  function toggle() {
    handle.current?.parentElement?.querySelector<HTMLButtonElement>('.fg-space-toggle')?.click();
  }
  function resize(next: number, explicitLimit?: number) {
    const activeLimit = explicitLimit ?? measureSpaceWidthLimit(handle.current?.parentElement ?? null);
    if (activeLimit !== limit) setLimit(activeLimit);
    const visible = next > (open ? 120 : 148);
    if (visible) persistPreferred(Math.max(FINGPT_MIN_SPACE_WIDTH, Math.min(activeLimit, next)));
    else if (drag.current) persistPreferred(drag.current.preferred);
    if (visible !== open) toggle();
  }
  return <div ref={handle} className="fg-space-splitter" role="separator" tabIndex={0}
    aria-label="调整研究空间宽度" aria-orientation="vertical" aria-valuemin={0}
    aria-valuemax={limit} aria-valuenow={open ? width : 0}
    aria-valuetext={open ? `${width} 像素` : '已收起'}
    onKeyDown={e => {
      switch (e.key) {
        case 'ArrowLeft':
          if (!open) toggle();
          else {
            // A key event can arrive before ResizeObserver after a viewport change.
            const liveLimit = measureSpaceWidthLimit(e.currentTarget.parentElement);
            if (width < liveLimit) resize(Math.min(width + 24, liveLimit), liveLimit);
          }
          break;
        case 'ArrowRight': if (open) resize(width <= FINGPT_MIN_SPACE_WIDTH ? 0 : width - 24); break;
        case 'Home': resize(0); break;
        case 'End': {
          const liveLimit = measureSpaceWidthLimit(e.currentTarget.parentElement);
          resize(liveLimit, liveLimit);
          break;
        }
        case 'Enter': toggle(); break;
        default: return;
      }
      e.preventDefault();
      e.stopPropagation();
    }}
    onPointerDown={e => {
      if (!e.isPrimary || e.button !== 0) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      const liveLimit = measureSpaceWidthLimit(e.currentTarget.parentElement);
      if (liveLimit !== limit) setLimit(liveLimit);
      drag.current = { id: e.pointerId, x: e.clientX, width: open ? width : 0, preferred, moved: false };
    }}
    onPointerMove={e => {
      const start = drag.current;
      if (!start || start.id !== e.pointerId) return;
      const delta = start.x - e.clientX;
      if (Math.abs(delta) < 4 && !start.moved) return;
      start.moved = true;
      resize(start.width + delta);
    }}
    onPointerUp={e => {
      if (drag.current?.id === e.pointerId && !drag.current.moved) toggle();
    }}
    onLostPointerCapture={() => { drag.current = null; }}
  />;
}

function normalizeContext(context: WorkbenchProps['context']): ContextPanelProps | null {
  if (!context || typeof context !== 'object') return null;
  return context;
}

function parseMarkupIntoNodes(markup: string): Node[] {
  if (!markup || typeof document === 'undefined') return [];
  if (typeof DOMParser !== 'undefined') {
    const parsed = new DOMParser().parseFromString(markup, 'text/html');
    return Array.from(parsed.body.childNodes).map((child) =>
      document.importNode ? document.importNode(child, true) : child,
    );
  }
  const range = typeof document.createRange === 'function' ? document.createRange() : null;
  if (range && typeof range.createContextualFragment === 'function') {
    return Array.from(range.createContextualFragment(markup).childNodes);
  }
  const plain = markup.replace(/<[^>]+>/g, '').trim();
  return plain ? [document.createTextNode(plain)] : [];
}

// Safely parses remaining caller-supplied HTML fragments via DOMParser without innerHTML.
function ParsedFragmentHost({ markup }: { markup: string }) {
  const start = useRef<HTMLTemplateElement>(null);
  const end = useRef<HTMLTemplateElement>(null);
  useLayoutEffect(() => {
    if (!start.current || !end.current || !markup) return;
    const first = start.current;
    const last = end.current;
    const nodes = parseMarkupIntoNodes(markup);
    if (!nodes.length) return;
    const frag = document.createDocumentFragment();
    for (const node of nodes) frag.appendChild(node);
    first.after(frag);
    return () => {
      const range = document.createRange();
      range.setStartAfter(first);
      range.setEndBefore(last);
      range.deleteContents();
    };
  }, [markup]);
  return <><template ref={start} /><template ref={end} /></>;
}

function AppearanceSettings({ picker, fields }: NonNullable<WorkbenchProps['appearance']>) {
  return (
    <GlassCard title="外观" className="settings-card appearance-settings">
      <p className="muted">偏好仅保存在此浏览器。</p>
      <ParsedFragmentHost markup={picker} />
      <div className="appearance-preferences">
        {fields.map(({ name, label, choices }) => (
          <Field key={name} id={`appearance-${name}`} label={label}>
            {attributes => (
              <Select {...attributes} data-appearance-option={name}>
                {choices.map(([value, title]) => <option key={value} value={value}>{title}</option>)}
              </Select>
            )}
          </Field>
        ))}
      </div>
    </GlassCard>
  );
}

function Workbench({
  className,
  topbar,
  rail,
  sidebar,
  page,
  context,
  backdropOpen = false,
  overlays,
  preserveFinGPT,
  appearance,
  settings = null,
  fingpt = null,
  institute = null,
  market = null,
  assets = null,
  intel = null,
  logic = null,
  strategyMacro = null,
  strategyFrameworks = null,
  strategyJournal = null,
  strategyEtf = null,
  simulation = null,
  skills = null,
  delivery = null,
  reports = null,
  topics = null,
  operations = null,
  progress = null,
  accountHistory = null,
  today = null,
  overlaysProps = null,
  notices = [],
  noticesHtml = '',
}: WorkbenchProps) {
  const content = useRef<HTMLDivElement>(null);
  const lastPainted = useRef<{ node: HTMLDivElement; page: string } | null>(null);
  // The detached host lets React own the settings card when legacy markup mounts it.
  const appearanceHost = useRef<HTMLElement | null>(null);
  if (!appearanceHost.current) {
    appearanceHost.current = document.createElement('div');
    appearanceHost.current.className = 'workbench-appearance';
  }
  const settingsHost = appearanceHost.current;
  const reactFinGPT = Boolean(fingpt && !preserveFinGPT);
  const isTodayView = Boolean(today || rail.page === 'overview' || rail.page === 'today');
  const reactManaged = Boolean(
    settings ||
      isTodayView ||
      reactFinGPT ||
      institute ||
      market ||
      assets ||
      intel ||
      logic ||
      strategyMacro ||
      strategyFrameworks ||
      strategyJournal ||
      strategyEtf ||
      simulation ||
      skills ||
      delivery ||
      reports ||
      topics ||
      operations ||
      progress ||
      accountHistory,
  );

  useLayoutEffect(() => {
    if (reactManaged) {
      lastPainted.current = null;
      return;
    }
    const node = content.current;
    if (!node || (preserveFinGPT && node.querySelector('.fingpt-native-frame'))) return;
    if (lastPainted.current?.node !== node || lastPainted.current.page !== page) {
      const parsedNodes = parseMarkupIntoNodes(page);
      if (typeof node.replaceChildren === 'function') {
        node.replaceChildren(...parsedNodes);
      } else {
        while (node.firstChild) node.removeChild(node.firstChild);
        for (const child of parsedNodes) node.appendChild(child);
      }
      lastPainted.current = { node, page };
    }
    if (appearance) node.querySelector('[data-workbench-appearance]')?.replaceWith(settingsHost);
  }, [page, preserveFinGPT, appearance, settingsHost, reactManaged]);

  const topbarProps = normalizeTopbar(topbar);
  const sidebarProps = normalizeSidebar(sidebar);
  const [historyCollapsed, setHistoryCollapsed] = useState(false);
  const historyDrawer = useState(false);
  const [historyMobile, setHistoryMobile] = useState(false);
  useLayoutEffect(() => {
    if (!reactFinGPT || !window.matchMedia) return;
    const screen = window.matchMedia('(max-width: 65.625rem)');
    const update = () => {
      setHistoryMobile(screen.matches);
      historyDrawer[1](false);
    };
    update();
    screen.addEventListener('change', update);
    return () => screen.removeEventListener('change', update);
  }, [reactFinGPT]);
  const [referenceHost, setReferenceHost] = useState<HTMLDivElement | null>(null);
  const [requestedResearchTab, setRequestedResearchTab] = useState<{
    tab: 'sources' | 'activity' | 'files' | 'notes';
    seq: number;
    turnId?: string;
    branchId?: string;
  } | null>(null);
  const sharedDesk = Boolean(reactFinGPT && fingpt?.terminal?.openReferences);

  const researchHistory = sharedDesk;
  const contextProps: ContextPanelProps | null = normalizeContext(context) ?? (researchHistory ? {
    mobileOpen: historyMobile && !!topbarProps.contextOpen, badgeLabel: 'FINGPT',
    terminalTabs: ['references'], selectedTab: 'references', panelHtml: '', showLauncher: !fingpt?.sessionId,
  } : null);
  const hideLeft = researchHistory && !historyMobile && historyCollapsed;
  const renderNonSettingsMain = () => (reactFinGPT && fingpt ? (
    <div className="page-content" key="rwb-fingpt-page">
      <FinGPTWorkspace {...fingpt} historyDrawer={historyDrawer} workNotesOpen={contextProps?.selectedTab === 'workNotes'} referenceHost={referenceHost} requestedResearchTab={requestedResearchTab} researchSpaceOpen={topbarProps.contextOpen} notices={mergeWorkspaceNotices(notices, fingpt.notices)} />
    </div>
  ) : institute ? (
    <div className="page-content inst-page-host" key="rwb-institute-page" data-rwb-react-institute="1">
      <MemoInstituteStudio {...institute} />
    </div>
  ) : market ? (
    <div className="page-content" key="rwb-market-page">
      <MemoMarketWorkspace {...market} notices={mergeWorkspaceNotices(notices, market.notices)} />
    </div>
  ) : assets ? (
    <div className="page-content" key="rwb-asset-page">
      <MemoAssetWorkspace {...assets} notices={mergeWorkspaceNotices(notices, assets.notices)} />
    </div>
  ) : intel ? (
    <div className="page-content" key="rwb-intel-page">
      <MemoIntelWorkspace {...intel} notices={mergeWorkspaceNotices(notices, intel.notices)} />
    </div>
  ) : logic ? (
    <div className="page-content" key="rwb-logic-page" data-rwb-react-logic="1">
      <MemoLogicWorkspace {...logic} />
    </div>
  ) : strategyMacro ? (
    <div className="page-content" key="rwb-strategy-macro-page" data-rwb-react-strategy="1">
      <MemoStrategyMacroWorkspace {...strategyMacro} />
    </div>
  ) : strategyFrameworks ? (
    <div className="page-content" key="rwb-strategy-frameworks-page" data-rwb-react-strategy="1">
      <MemoStrategyFrameworksWorkspace {...strategyFrameworks} />
    </div>
  ) : strategyJournal ? (
    <div className="page-content" key="rwb-strategy-journal-page" data-rwb-react-strategy="1">
      <MemoStrategyJournalWorkspace {...strategyJournal} />
    </div>
  ) : strategyEtf ? (
    <div className="page-content" key="rwb-strategy-etf-page" data-rwb-react-strategy="1">
      <MemoStrategyEtfSimWorkspace {...strategyEtf} />
    </div>
  ) : simulation ? (
    <div className="page-content" key="rwb-simulation-page">
      <MemoSimulationWorkspace
        {...simulation}
        notices={mergeWorkspaceNotices(notices, simulation.notices)}
      />
    </div>
  ) : skills ? (
    <div className="page-content" key="rwb-skills-page">
      <MemoSkillsWorkspace {...skills} notices={mergeWorkspaceNotices(notices, skills.notices)} />
    </div>
  ) : delivery ? (
    <div className="page-content" key="rwb-delivery-page" data-rwb-react-delivery="1">
      <MemoDeliveryCenter {...delivery} />
    </div>
  ) : reports ? (
    <div className="page-content" key="rwb-reports-page">
      <MemoReportsWorkspace {...reports} notices={mergeWorkspaceNotices(notices, reports.notices)} />
    </div>
  ) : topics ? (
    <div className="page-content" key="rwb-topics-page" data-rwb-react-topics="1">
      <MemoTopicsWorkspace {...topics} />
    </div>
  ) : operations ? (
    <div className="page-content" key="rwb-operations-page">
      <MemoOperationsWorkspace
        {...operations}
        notices={mergeWorkspaceNotices(notices, operations.notices)}
      />
    </div>
  ) : progress ? (
    <div className="page-content" key="rwb-progress-page">
      <MemoProgressWorkspace {...progress} notices={mergeWorkspaceNotices(notices, progress.notices)} />
    </div>
  ) : accountHistory ? (
    <div className="page-content" key="rwb-account-history-page">
      <MemoAccountHistoryWorkspace
        {...accountHistory}
        notices={mergeWorkspaceNotices(notices, accountHistory.notices)}
      />
    </div>
  ) : isTodayView ? (
    <div className="page-content" key="rwb-today-page">
      <MemoTodayWorkspace
        {...(today || {})}
        accountId={today?.accountId || rail.account?.username || undefined}
        notices={mergeWorkspaceNotices(notices, today?.notices)}
      />
    </div>
  ) : (
    <div
      className="page-content"
      ref={content}
      key={preserveFinGPT ? 'rwb-native-fingpt' : 'rwb-legacy-page'}
    />
  ));
  const nonSettingsMain = useMemo(renderNonSettingsMain, [
    reactFinGPT, fingpt, institute, historyDrawer, contextProps?.selectedTab, referenceHost,
    requestedResearchTab, topbarProps.contextOpen, notices, market, assets, intel,
    logic, strategyMacro, strategyFrameworks, strategyJournal, strategyEtf,
    simulation, skills, delivery, reports, topics, operations, progress,
    accountHistory, isTodayView, today, rail.account?.username, preserveFinGPT,
  ]);

  const activeMainLazyEntry: LazyWorkspaceEntry<any> | null = reactFinGPT
    ? null
    : institute
      ? LazyInstituteStudio
      : market
        ? LazyMarketWorkspace
      : assets
        ? LazyAssetWorkspace
        : intel
          ? LazyIntelWorkspace
          : logic
            ? LazyLogicWorkspace
            : strategyMacro
              ? LazyStrategyMacroWorkspace
              : strategyFrameworks
                ? LazyStrategyFrameworksWorkspace
                : strategyJournal
                  ? LazyStrategyJournalWorkspace
                  : strategyEtf
                    ? LazyStrategyEtfSimWorkspace
                    : simulation
                      ? LazySimulationWorkspace
                      : skills
                        ? LazySkillsWorkspace
                        : delivery
                          ? LazyDeliveryCenter
                          : reports
                            ? LazyReportsWorkspace
                            : topics
                              ? LazyTopicsWorkspace
                              : operations
                                ? LazyOperationsWorkspace
                                : progress
                                  ? LazyProgressWorkspace
                                  : accountHistory
                                    ? LazyAccountHistoryWorkspace
                                    : isTodayView
                                      ? LazyTodayWorkspace
                                      : null;

  const lastBackgroundRef = useRef<{
    className: string;
    topbarProps: TopbarProps;
    sidebarProps: SecondarySidebarProps | null;
    main: React.ReactNode;
    hash: string;
    hideLeft: boolean;
    sharedDesk: boolean;
    researchHistory: boolean;
    contextProps: ContextPanelProps | null;
    fingpt: FinGPTWorkspaceProps | null;
  } | null>(null);

  if (!settings) {
    const rawHash = (typeof window !== 'undefined' ? window.location?.hash : '') || '#/market';
    const isNonSettings = !/^#\/(settings|account)(\/|\?|$)/.test(rawHash);
    const savedHash = isNonSettings ? rawHash : lastBackgroundRef.current?.hash || '#/market';
    if (isNonSettings && typeof window !== 'undefined') {
      try {
        window.sessionStorage?.setItem('rwb.last_non_settings_hash', savedHash);
      } catch {
        /* ignore storage errors */
      }
    }
    lastBackgroundRef.current = {
      className,
      topbarProps,
      sidebarProps,
      main: nonSettingsMain,
      hash: savedHash,
      hideLeft,
      sharedDesk,
      researchHistory,
      contextProps,
      fingpt,
    };
  }

  const bg = settings ? lastBackgroundRef.current : null;
  const effectiveClassName = bg ? bg.className : className;
  const effectiveTopbar = bg ? bg.topbarProps : topbarProps;
  const effectiveSidebar = bg ? bg.sidebarProps : sidebarProps;
  const effectiveHideLeft = bg ? bg.hideLeft : hideLeft;
  const effectiveSharedDesk = bg ? bg.sharedDesk : sharedDesk;
  const effectiveResearchHistory = bg ? bg.researchHistory : researchHistory;
  const effectiveContextProps = bg ? bg.contextProps : contextProps;
  const effectiveFingpt = bg ? bg.fingpt : fingpt;
  const showConversationSidebar = Boolean(effectiveSidebar && effectiveSidebar.mode === 'conversation');

  const activeMainSkeletonLayout: RouteSkeletonLayout =
    market || assets
      ? 'table'
      : intel || isTodayView || progress
        ? 'feed'
        : institute || logic || reports
          ? 'split'
          : skills || accountHistory
            ? 'detail'
            : 'cards';

  const [cmdkOpen, setCmdkOpen] = useState(false);
  const [collabOpen, setCollabOpen] = useState(false);
  const [undoToasts, setUndoToasts] = useState<UndoToastItem[]>([]);
  const [isOffline, setIsOffline] = useState<boolean>(() => {
    if (typeof navigator === 'undefined') return false;
    return navigator.onLine === false;
  });

  const handleDismissUndoToast = useCallback((id: string) => {
    setUndoToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const handleOpenCollabDrawer = useCallback(() => {
    setCollabOpen(true);
  }, []);

  const commandPaletteItems = useMemo(
    () => buildShellCommandItems(handleOpenCollabDrawer),
    [handleOpenCollabDrawer],
  );

  const handlePaletteSelect = useCallback((item: CommandPaletteItem) => {
    const href = typeof item.payload?.href === 'string' ? item.payload.href : '';
    if (href) {
      navigateToShellHash(href);
    }
  }, []);

  const handlePaletteCopilotQuery = useCallback((q: string) => {
    const trimmed = q.trim();
    if (!trimmed) return;
    navigateToShellHash(`#/fingpt?view=ask&q=${encodeURIComponent(trimmed)}`);
    if (typeof window !== 'undefined' && typeof CustomEvent === 'function') {
      try {
        window.dispatchEvent(new CustomEvent('rwb:copilot-quick-query', { detail: { query: trimmed } }));
      } catch {
        /* ignore FakeDOM CustomEvent limitations */
      }
    }
  }, []);

  const lakeReadiness = useMemo(() => readShellLakeReadiness(), []);

  useEffect(() => {
    const unsubscribeUndo = subscribeUndoToastBus((event) => {
      if (event.type === 'push') {
        setUndoToasts((prev) => [event.item, ...prev.filter((item) => item.id !== event.item.id)].slice(0, 6));
      } else if (event.type === 'dismiss') {
        setUndoToasts((prev) => prev.filter((item) => item.id !== event.id));
      } else if (event.type === 'clear') {
        setUndoToasts([]);
      }
    });
    const uninstallUndoBridge = installGlobalUndoToastBridge();
    return () => {
      unsubscribeUndo();
      uninstallUndoBridge();
    };
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
    const onFlyoutIntent = (event: Event) => {
      const el = event.target as Element | null;
      if (!el?.closest?.('.rwb-dock-flyout')) return;
      prefetchFromEventTarget(el);
    };
    const onGlobalShortcut = (event: KeyboardEvent) => {
      if (event.isComposing || event.defaultPrevented || event.altKey || event.shiftKey) return;
      if (isCommandPaletteShortcut(event) && !isEditableBlockTarget(event.target)) {
        event.preventDefault();
        setCmdkOpen((prev) => !prev);
      }
    };
    const onOpenCmdkEvent = () => setCmdkOpen(true);
    const onOpenCollabEvent = () => setCollabOpen(true);
    const onOnline = () => setIsOffline(false);
    const onOffline = () => setIsOffline(true);

    const win = typeof window !== 'undefined'
      ? (window as Window & {
          __rwbCommandPalette?: { open: () => void; close: () => void; toggle: () => void };
          __rwbCollabDrawer?: { open: () => void; close: () => void; toggle: () => void };
        })
      : undefined;
    const prevCmdkBridge = win?.__rwbCommandPalette;
    const prevCollabBridge = win?.__rwbCollabDrawer;
    const cmdkBridge = {
      open: () => setCmdkOpen(true),
      close: () => setCmdkOpen(false),
      toggle: () => setCmdkOpen((prev) => !prev),
    };
    const collabBridge = {
      open: () => setCollabOpen(true),
      close: () => setCollabOpen(false),
      toggle: () => setCollabOpen((prev) => !prev),
    };
    if (win) {
      win.__rwbCommandPalette = cmdkBridge;
      win.__rwbCollabDrawer = collabBridge;
    }

    const cancelIdlePrefetch = shellRoutePrefetcher.scheduleIdlePrefetch(IDLE_PREFETCH_ROUTES, {
      maxCount: 3,
      timeoutMs: 2500,
    });

    document.addEventListener('mouseover', onFlyoutIntent);
    document.addEventListener('focusin', onFlyoutIntent);
    window?.addEventListener?.('keydown', onGlobalShortcut);
    window?.addEventListener?.(SHELL_COMMAND_PALETTE_EVENT, onOpenCmdkEvent);
    window?.addEventListener?.(COLLAB_DRAWER_EVENT, onOpenCollabEvent);
    window?.addEventListener?.('online', onOnline);
    window?.addEventListener?.('offline', onOffline);
    return () => {
      cancelIdlePrefetch();
      document.removeEventListener('mouseover', onFlyoutIntent);
      document.removeEventListener('focusin', onFlyoutIntent);
      window?.removeEventListener?.('keydown', onGlobalShortcut);
      window?.removeEventListener?.(SHELL_COMMAND_PALETTE_EVENT, onOpenCmdkEvent);
      window?.removeEventListener?.(COLLAB_DRAWER_EVENT, onOpenCollabEvent);
      window?.removeEventListener?.('online', onOnline);
      window?.removeEventListener?.('offline', onOffline);
      if (win) {
        if (win.__rwbCommandPalette === cmdkBridge) {
          if (prevCmdkBridge === undefined) delete win.__rwbCommandPalette;
          else win.__rwbCommandPalette = prevCmdkBridge;
        }
        if (win.__rwbCollabDrawer === collabBridge) {
          if (prevCollabBridge === undefined) delete win.__rwbCollabDrawer;
          else win.__rwbCollabDrawer = prevCollabBridge;
        }
      }
    };
  }, []);

  const activeWorkspaceKey = reactFinGPT
    ? 'fingpt'
    : institute
      ? 'institute'
      : market
        ? 'market'
      : assets
        ? 'assets'
        : intel
          ? 'intel'
          : logic
            ? 'logic'
            : strategyMacro
              ? 'strategy-macro'
              : strategyFrameworks
                ? 'strategy-frameworks'
                : strategyJournal
                  ? 'strategy-journal'
                  : strategyEtf
                    ? 'strategy-etf'
                    : simulation
                      ? 'simulation'
                      : skills
                        ? 'skills'
                        : delivery
                          ? 'delivery'
                          : reports
                            ? 'reports'
                            : topics
                              ? 'topics'
                              : operations
                                ? 'operations'
                                : progress
                                  ? 'progress'
                                  : accountHistory
                                    ? 'account-history'
                                    : isTodayView
                                      ? 'overview'
                                      : rail.page || 'workspace';
  const activeWorkspaceLabel = effectiveTopbar.breadcrumb?.moduleLabel || undefined;

  return (
    <>
      <div
        className={`${effectiveClassName} rwb-single-sidebar-shell ${effectiveHideLeft ? 'sidebar-collapsed fg-history-hidden' : ''}`.trim()}
        data-shell-marker="rwb-shell-ready"
        onMouseOver={(event) => prefetchFromEventTarget(event.target)}
        onFocus={(event) => prefetchFromEventTarget(event.target)}
      >
        <MemoTopbar
          {...effectiveTopbar}
          hasContextControl={!effectiveSharedDesk && effectiveTopbar.hasContextControl}
          hasSidebarControl={true}
          showManagement={Boolean(rail.account)}
          account={rail.account}
          secondaryOpen={effectiveResearchHistory ? (historyMobile ? historyDrawer[0] : !historyCollapsed) : effectiveTopbar.secondaryOpen}
          onToggleResearchHistory={effectiveResearchHistory ? () => {
            if (historyMobile) historyDrawer[1](open => !open);
            else setHistoryCollapsed(collapsed => !collapsed);
          } : undefined}
          settingsActive={rail.page === 'settings' || rail.page === 'account'}
        />
        <div
          className="navigation-column"
          onMouseEnter={(event) => prefetchFromEventTarget(event.target)}
        >
          <MemoPrimaryRail {...rail} />
          {showConversationSidebar && effectiveSidebar ? (
            <MemoSecondarySidebar {...effectiveSidebar} />
          ) : null}
        </div>
        <main id="main" tabIndex={-1}>
          {isOffline ? (
            <div className="rwb-shell-offline-host">
              <OfflineReadOnlyBanner
                offline={true}
                localLakeReady={lakeReadiness.ready}
                onRetry={() => {
                  if (typeof navigator !== 'undefined' && navigator.onLine !== false) {
                    setIsOffline(false);
                  }
                }}
              />
            </div>
          ) : null}
          <WorkspaceErrorBoundary
            moduleKey={settings ? 'background' : activeWorkspaceKey}
            moduleLabel={settings ? undefined : activeWorkspaceLabel}
            retryLabel="重新加载当前模块"
          >
            <LazyRouteHost
              entry={settings ? null : activeMainLazyEntry}
              layout={activeMainSkeletonLayout}
              render={() =>
                settings ? (lastBackgroundRef.current?.main ?? null) : renderNonSettingsMain()
              }
            />
          </WorkspaceErrorBoundary>
          {settings ? (
            <div className="page-content rwb-settings-modal-host" key="rwb-settings-page">
              {noticesHtml ? <ParsedFragmentHost markup={noticesHtml} /> : null}
              <WorkspaceErrorBoundary
                moduleKey="settings"
                moduleLabel="系统设置"
                retryLabel="重新加载当前模块"
              >
                <LazyRouteHost
                  entry={LazySettingsWorkbench}
                  layout="detail"
                  render={() => <MemoSettingsWorkbench {...settings} />}
                />
              </WorkspaceErrorBoundary>
            </div>
          ) : null}
        </main>
        {effectiveSharedDesk && <ResearchSplitter open={!!effectiveTopbar.contextOpen} />}
        {effectiveContextProps ? <MemoContextPanel {...effectiveContextProps} spaceOpen={!!effectiveTopbar.contextOpen}
          study={effectiveResearchHistory && effectiveFingpt ? effectiveFingpt : undefined}
          referenceHost={effectiveSharedDesk ? setReferenceHost : undefined}
          onOpenResearchTab={effectiveSharedDesk ? (tab, opts) => setRequestedResearchTab((prev) => ({ tab, seq: (prev?.seq || 0) + 1, turnId: opts?.turnId, branchId: opts?.branchId })) : undefined} /> : null}
      </div>
      {backdropOpen ? (
        <button
          type="button"
          className="mobile-backdrop"
          data-close-drawers=""
          aria-label="关闭面板"
        />
      ) : null}
      {overlaysProps ? (
        <MemoOverlaysHost {...overlaysProps} />
      ) : overlays ? (
        <ParsedFragmentHost markup={overlays} />
      ) : (
        <MemoOverlaysHost />
      )}
      {!settings && appearance && createPortal(<AppearanceSettings {...appearance} />, settingsHost)}
      <div
        className="rwb-shell-ux-dock"
        role="toolbar"
        aria-label="快捷命令与协作工具栏"
        data-rwb-ux-dock="true"
      >
        <button
          type="button"
          className="rwb-shell-ux-btn"
          data-open-cmdk="true"
          aria-label="打开全局命令面板 (⌘K)"
          data-tooltip="全局命令面板 ⌘K"
          onClick={() => setCmdkOpen(true)}
        >
          <ShellIcon name="search" className="ui-icon" />
          <kbd className="rwb-cmdk-kbd">⌘K</kbd>
        </button>
        <button
          type="button"
          className="rwb-shell-ux-btn"
          data-open-collab-drawer="true"
          aria-label="打开协作与连接中心"
          data-tooltip="协作与连接中心"
          onClick={() => setCollabOpen(true)}
        >
          <ShellIcon name="shield" className="ui-icon" />
          <span>协作</span>
        </button>
      </div>
      {cmdkOpen ? (
        <CommandPaletteModal
          open={true}
          onOpenChange={setCmdkOpen}
          enableGlobalShortcut={false}
          items={commandPaletteItems}
          asyncSearch={searchShellAssetsForPalette}
          onSelectItem={handlePaletteSelect}
          onCopilotQuery={handlePaletteCopilotQuery}
        />
      ) : null}
      {collabOpen ? (
        <CollaborationCenterDrawer
          open={true}
          onClose={() => setCollabOpen(false)}
          currentRole={rail.account?.role || 'owner'}
          accountName={rail.account?.username || null}
          offline={isOffline}
          localLakeReady={lakeReadiness.ready}
        />
      ) : null}
      {undoToasts.length > 0 ? (
        <UndoToastHost items={undoToasts} onDismiss={handleDismissUndoToast} />
      ) : null}
      <MemoHarnessBridgeWidget />
      {!institute &&
      rail.page !== 'institute' &&
      typeof window !== 'undefined' &&
      /^https?:$/i.test(window.location?.protocol || '') ? (
        <Suspense fallback={null}>
          <LazyAgentHudRail
            onOpenWarRoom={() => {
              if (typeof window !== 'undefined') {
                window.location.hash = '#/institute';
              }
            }}
            onNavigate={(hash) => {
              if (typeof window !== 'undefined' && hash) {
                window.location.hash = hash.startsWith('#') ? hash : `#${hash}`;
              }
            }}
          />
        </Suspense>
      ) : null}
    </>
  );
}

export function createWorkbench(element: HTMLElement) {
  const root = createRoot(element);
  let lastProps: WorkbenchProps | null = null;
  return {
    applyStartupDefaultHome,
    paint(props: WorkbenchProps) {
      lastProps = props;
      // The app restores scroll, focus and module mounts immediately after paint.
      flushSync(() => root.render(<Workbench {...props} />));
    },
    paintTopbar(topbar: TopbarProps) {
      if (!lastProps) return;
      lastProps = { ...lastProps, topbar };
      flushSync(() => root.render(<Workbench {...lastProps!} />));
    },
  };
}
