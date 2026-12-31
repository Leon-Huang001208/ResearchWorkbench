import {
  Component,
  Fragment,
  Suspense,
  lazy,
  memo,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ComponentType,
  type ErrorInfo,
  type ReactNode,
} from 'react';
import { createPortal, flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { Button, Field, GlassCard, Select, StateView } from './components';
import { ContextPanel, type ContextPanelProps } from './ContextPanel';
import { applyStartupDefaultHome } from './device-prefs';
import { PrimaryRail, type PrimaryRailProps } from './PrimaryRail';
import { SecondarySidebar, type SecondarySidebarProps } from './SecondarySidebar';
import { FinGPTWorkspace } from './FinGPTWorkspace';
import { HarnessBridgeWidget } from './HarnessBridgeWidget';
import { OverlaysHost } from './OverlaysHost';
import type { DeliveryCenter } from './DeliveryCenter';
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

export function prefetchRouteChunk(href: string | null | undefined): boolean {
  if (!href || !href.startsWith('#/')) return false;
  const conn = (globalThis.navigator as { connection?: { saveData?: boolean } } | undefined)?.connection;
  if (conn?.saveData) return false;
  const entry = resolveLazyWorkspaceForHref(href);
  if (!entry || entry.isResolved()) return false;
  void entry.preload().catch(() => {
    /* ignore transient prefetch errors; actual navigation will retry */
  });
  return true;
}

function prefetchFromEventTarget(target: EventTarget | null) {
  const el = target as Element | null;
  const anchor = el?.closest?.('a[href^="#/"]') as HTMLAnchorElement | null;
  if (!anchor) return;
  const href = anchor.getAttribute('href');
  if (href) prefetchRouteChunk(href);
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

const SECRET_ERROR_PATTERNS: Array<[RegExp, string]> = [
  [/Bearer\s+[A-Za-z0-9._~+/=-]+/gi, 'Bearer [redacted]'],
  [/\bsk-[A-Za-z0-9_-]{8,}\b/g, '[redacted-key]'],
  [/\b(?:api[_-]?key|token|secret|password|authorization)\s*[:=]\s*[^\s,;'"&]+/gi, '$&'.slice(0, 0) + '[redacted]'],
];

export function sanitizeWorkspaceErrorMessage(error: unknown): string {
  const raw =
    error instanceof Error
      ? error.message || error.name
      : typeof error === 'string'
        ? error
        : '';
  let cleaned = raw.replace(/\s+/g, ' ').trim();
  for (const [pattern, replacement] of SECRET_ERROR_PATTERNS) {
    cleaned = cleaned.replace(pattern, replacement);
  }
  if (cleaned.length > 180) {
    cleaned = `${cleaned.slice(0, 177).trimEnd()}...`;
  }
  return cleaned;
}

export interface WorkspaceErrorBoundaryProps {
  moduleKey: string;
  moduleLabel?: string;
  children: ReactNode;
}

interface WorkspaceErrorBoundaryState {
  hasError: boolean;
  errorSummary: string;
  retryNonce: number;
}

export class WorkspaceErrorBoundary extends Component<
  WorkspaceErrorBoundaryProps,
  WorkspaceErrorBoundaryState
> {
  constructor(props: WorkspaceErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, errorSummary: '', retryNonce: 0 };
  }

  static getDerivedStateFromError(error: unknown): Partial<WorkspaceErrorBoundaryState> {
    return {
      hasError: true,
      errorSummary: sanitizeWorkspaceErrorMessage(error),
    };
  }

  componentDidUpdate(prevProps: WorkspaceErrorBoundaryProps) {
    if (prevProps.moduleKey !== this.props.moduleKey && this.state.hasError) {
      this.setState({ hasError: false, errorSummary: '' });
    }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    const stackLines = String(info?.componentStack || '')
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .slice(0, 4);
    try {
      globalThis.console?.error?.('[ResearchWeb] workspace_render_failed', {
        module: this.props.moduleKey,
        errorName: error?.name || 'Error',
        message: sanitizeWorkspaceErrorMessage(error),
        componentStack: stackLines,
      });
    } catch {
      /* ignore console failures in restricted hosts */
    }
  }

  private handleRetry = () => {
    this.setState((prev) => ({
      hasError: false,
      errorSummary: '',
      retryNonce: prev.retryNonce + 1,
    }));
  };

  render() {
    if (this.state.hasError) {
      const heading = this.props.moduleLabel
        ? `${this.props.moduleLabel}模块加载异常`
        : '当前模块加载异常';
      return (
        <div
          className="page-content rwb-workspace-error-boundary"
          role="alert"
          data-workspace-error-boundary={this.props.moduleKey}
        >
          <div className="rwb-workspace-error-panel">
            <h2 className="rwb-workspace-error-title">{heading}</h2>
            <p className="rwb-workspace-error-desc">
              已隔离此工作区异常，其他模块仍可正常切换与使用。
            </p>
            {this.state.errorSummary ? (
              <p className="rwb-workspace-error-detail">{this.state.errorSummary}</p>
            ) : null}
            <div className="rwb-workspace-error-actions">
              <Button
                variant="primary"
                size="sm"
                data-workspace-error-retry=""
                onClick={this.handleRetry}
              >
                重新加载当前模块
              </Button>
            </div>
          </div>
        </div>
      );
    }
    return <Fragment key={this.state.retryNonce}>{this.props.children}</Fragment>;
  }
}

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
      if (typeof DOMParser !== 'undefined') {
        const parsedNodes = parseMarkupIntoNodes(page);
        if (typeof node.replaceChildren === 'function') {
          node.replaceChildren(...parsedNodes);
        } else {
          while (node.firstChild) node.removeChild(node.firstChild);
          for (const child of parsedNodes) node.appendChild(child);
        }
      } else {
        // Minimal Node FakeDOM test harnesses lack DOMParser and parse via innerHTML.
        node.innerHTML = page;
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
    reactFinGPT, fingpt, historyDrawer, contextProps?.selectedTab, referenceHost,
    requestedResearchTab, topbarProps.contextOpen, notices, market, assets, intel,
    logic, strategyMacro, strategyFrameworks, strategyJournal, strategyEtf,
    simulation, skills, delivery, reports, topics, operations, progress,
    accountHistory, isTodayView, today, rail.account?.username, preserveFinGPT,
  ]);

  const activeMainLazyEntry: LazyWorkspaceEntry<any> | null = reactFinGPT
    ? null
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
        : logic || reports
          ? 'split'
          : skills || accountHistory
            ? 'detail'
            : 'cards';

  useEffect(() => {
    if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
    const onFlyoutIntent = (event: Event) => {
      const el = event.target as Element | null;
      if (!el?.closest?.('.rwb-dock-flyout')) return;
      prefetchFromEventTarget(el);
    };
    const onGlobalShortcut = (event: KeyboardEvent) => {
      handleGlobalQuickSearchShortcut(event, document);
    };
    document.addEventListener('mouseover', onFlyoutIntent);
    document.addEventListener('focusin', onFlyoutIntent);
    window?.addEventListener?.('keydown', onGlobalShortcut);
    return () => {
      document.removeEventListener('mouseover', onFlyoutIntent);
      document.removeEventListener('focusin', onFlyoutIntent);
      window?.removeEventListener?.('keydown', onGlobalShortcut);
    };
  }, []);

  const activeWorkspaceKey = reactFinGPT
    ? 'fingpt'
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
          <WorkspaceErrorBoundary
            moduleKey={settings ? 'background' : activeWorkspaceKey}
            moduleLabel={settings ? undefined : activeWorkspaceLabel}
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
              <WorkspaceErrorBoundary moduleKey="settings" moduleLabel="系统设置">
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
      <MemoHarnessBridgeWidget />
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
