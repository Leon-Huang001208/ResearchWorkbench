import { memo, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal, flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { Field, GlassCard, Select } from './components';
import { ContextPanel, type ContextPanelProps } from './ContextPanel';
import { applyStartupDefaultHome } from './device-prefs';
import { PrimaryRail, type PrimaryRailProps } from './PrimaryRail';
import { SecondarySidebar, type SecondarySidebarProps } from './SecondarySidebar';
import { AssetWorkspace } from './AssetWorkspace';
import { AccountHistoryWorkspace } from './AccountHistoryWorkspace';
import { FinGPTWorkspace } from './FinGPTWorkspace';
import { HarnessBridgeWidget } from './HarnessBridgeWidget';
import { IntelWorkspace } from './IntelWorkspace';
import { LogicWorkspace, type LogicWorkspaceProps } from './LogicWorkspace';
import { MarketWorkspace } from './MarketWorkspace';
import { OperationsWorkspace } from './OperationsWorkspace';
import { OverlaysHost } from './OverlaysHost';
import { ProgressWorkspace } from './ProgressWorkspace';
import { DeliveryCenter } from './DeliveryCenter';
import { ReportsWorkspace } from './ReportsWorkspace';
import { TodayWorkspace, type TodayWorkspaceProps } from './TodayWorkspace';
import { TopicsWorkspace, type TopicsWorkspaceProps } from './TopicsWorkspace';
import { SettingsWorkbench, type SettingsWorkbenchProps } from './SettingsWorkbench';
import {
  SimulationWorkspace,
  type SimulationWorkspaceComponentProps,
} from './SimulationWorkspace';
import {
  StrategyMacroWorkspace,
  type StrategyMacroWorkspaceProps,
} from './StrategyMacroWorkspace';
import {
  StrategyFrameworksWorkspace,
  type StrategyFrameworksWorkspaceProps,
} from './StrategyFrameworksWorkspace';
import {
  StrategyJournalWorkspace,
  type StrategyJournalWorkspaceProps,
} from './StrategyJournalWorkspace';
import {
  StrategyEtfSimWorkspace,
  type StrategyEtfSimWorkspaceProps,
} from './StrategyEtfSimWorkspace';
import { SkillsWorkspace, type SkillsWorkspaceComponentProps } from './SkillsWorkspace';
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

// Render-boundary memo wrappers: shell_assets.py enforces a strict 3-file allowlist
// (shell.js, shell.css, THIRD_PARTY_LICENSES.md + build.json), so dynamic Vite JS chunks
// cannot be emitted. These memo boundaries isolate heavy workspaces from frequent topbar
// and shell chrome updates (e.g. paintTopbar search/status ticks).
const MemoTopbar = memo(Topbar);
const MemoPrimaryRail = memo(PrimaryRail);
const MemoSecondarySidebar = memo(SecondarySidebar);
const MemoContextPanel = memo(ContextPanel);
const MemoOverlaysHost = memo(OverlaysHost);
const MemoHarnessBridgeWidget = memo(HarnessBridgeWidget);
const MemoSettingsWorkbench = memo(SettingsWorkbench);
const MemoMarketWorkspace = memo(MarketWorkspace);
const MemoAssetWorkspace = memo(AssetWorkspace);
const MemoIntelWorkspace = memo(IntelWorkspace);
const MemoLogicWorkspace = memo(LogicWorkspace);
const MemoStrategyMacroWorkspace = memo(StrategyMacroWorkspace);
const MemoStrategyFrameworksWorkspace = memo(StrategyFrameworksWorkspace);
const MemoStrategyJournalWorkspace = memo(StrategyJournalWorkspace);
const MemoStrategyEtfSimWorkspace = memo(StrategyEtfSimWorkspace);
const MemoSimulationWorkspace = memo(SimulationWorkspace);
const MemoSkillsWorkspace = memo(SkillsWorkspace);
const MemoDeliveryCenter = memo(DeliveryCenter);
const MemoReportsWorkspace = memo(ReportsWorkspace);
const MemoTopicsWorkspace = memo(TopicsWorkspace);
const MemoOperationsWorkspace = memo(OperationsWorkspace);
const MemoProgressWorkspace = memo(ProgressWorkspace);
const MemoAccountHistoryWorkspace = memo(AccountHistoryWorkspace);
const MemoTodayWorkspace = memo(TodayWorkspace);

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

// Legacy modal fragments & appearance picker remain owned by existing callers until M4.
function LegacyMarkup({ markup }: { markup: string }) {
  const start = useRef<HTMLTemplateElement>(null);
  const end = useRef<HTMLTemplateElement>(null);
  useLayoutEffect(() => {
    if (!start.current || !end.current || !markup) return;
    const template = document.createElement('template');
    template.innerHTML = markup;
    const first = start.current;
    const last = end.current;
    first.after(template.content);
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
      <LegacyMarkup markup={picker} />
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
  const isTodayView = Boolean(today || rail.page === 'today');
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
      node.innerHTML = page;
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
  const nonSettingsMain = useMemo(() => (reactFinGPT && fingpt ? (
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
  )), [
    reactFinGPT, fingpt, historyDrawer, contextProps?.selectedTab, referenceHost,
    requestedResearchTab, topbarProps.contextOpen, notices, market, assets, intel,
    logic, strategyMacro, strategyFrameworks, strategyJournal, strategyEtf,
    simulation, skills, delivery, reports, topics, operations, progress,
    accountHistory, isTodayView, today, rail.account?.username, preserveFinGPT,
  ]);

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

  return (
    <>
      <div
        className={`${effectiveClassName} rwb-single-sidebar-shell ${effectiveHideLeft ? 'sidebar-collapsed fg-history-hidden' : ''}`.trim()}
        data-shell-marker="rwb-shell-ready"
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
        <div className="navigation-column">
          <MemoPrimaryRail {...rail} />
          {showConversationSidebar && effectiveSidebar ? (
            <MemoSecondarySidebar {...effectiveSidebar} />
          ) : null}
        </div>
        <main id="main" tabIndex={-1}>
          {settings ? (lastBackgroundRef.current?.main ?? null) : nonSettingsMain}
          {settings ? (
            <div className="page-content rwb-settings-modal-host" key="rwb-settings-page">
              {noticesHtml ? <LegacyMarkup markup={noticesHtml} /> : null}
              <MemoSettingsWorkbench {...settings} />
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
        <LegacyMarkup markup={overlays} />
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
