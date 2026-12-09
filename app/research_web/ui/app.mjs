import { trapTabFocus } from './focus-trap.mjs';
import { applyConnectionWorkspaceFilters, forgetConfigurationSecrets } from './connection-workspace.mjs';
import { nativeFinGPT, renderFinGPT, mountFinGPT, paintFinGPTShell } from './fingpt-workspace.mjs';
import { createQAMount, paintQAPage, qaRetryBlockReason, qaSendBlockReason, renderQAHistory, renderQAPage } from './qa-mount.mjs';
import { qaEnabled, isQASession, isSpecialistSession, researchSessionPage, fingptReplacement, visibleResearchSessions, isNativeFinGPTEntry } from './qa-navigation.mjs';
import { moduleKey, renderModuleSidebar, createModulePreferences, trapSecondaryFocus, closesSecondaryDrawer, focusModuleSelection } from './module-navigation.mjs';
import { renderSpecialistPanel, handleSpecialistBudgetChange } from './specialist-panel.mjs';
import { closedComposerMenu, openComposerMenu, composerMenuRows, composerMenuKey, composerSlashQuery, consumeComposerSlash, nextComposerFormats } from './composer-menu.mjs';
import { sessionMenuPosition } from './conversation-menus.mjs';
import { createConversationNavigation } from './conversation-navigation.mjs';
import { captureQuestionForm, actionQuestion, collectQuestionGroup, questionStateKey } from './questionnaire.mjs';
import { createAPI, createController, parseRoute, legacyRouteTarget, isDataWorkspaceRoute, isRunning, safeLog, collectQuestionAnswers, reconcileSessionSummary, sessionHash, waitForDataProbe, waitForIntegrationBatch, waitForLocalIntegrationProbe, waitForLocalIntegrationVerification } from './core.mjs';
import { escapeHTML as e } from './markdown.mjs';
import { createWarehousePanel } from './research-warehouse.mjs';
import { mountKnowledgeSettings } from './knowledge-settings.mjs';
import { createDisclosureState } from './disclosures.mjs';
import { createAccountMenu } from './server/account-menu.mjs';
import { createPluginWorkspace } from './plugins-workspace.mjs';
import { createAccountWorkspace, renderAccountProfile } from './server/account-workspace.mjs';
import { canUploadToSession, createUploadHandler } from './uploads.mjs';
import { createClipboardActions } from './clipboard-actions.mjs';
import { createDatasetReference } from './dataset-reference.mjs';
import { createLocalIntegrationFilter } from './local-integration-filter.mjs';
import { createOfficeAutoConsent } from './office-auto-consent.mjs';
import { createSourceConnections } from './source-connections.mjs';
import { createAssetForms } from './asset-forms.mjs';
import { createAutomationForms } from './automation-forms.mjs';
import { createSessionSearch } from './session-search.mjs';
import { downloadAnswer } from './answer-actions.mjs';
import { empty, isClawWelcome, renderClawWelcome, renderConversation, copyResearchText, renderHistory } from './views.mjs';
import { icon } from './icons.mjs';
import { renderReportWorkspace, reportHref } from './report-workspace.mjs';
import { createReportOperations } from './report-operations.mjs';
import { researchRecipes, renderResearchRecipes } from './research-report.mjs';
import { renderComposer, renderQuickSkills, removeTabbitMentionQuery, slashKey, skillMatches, tabbitKey, tabbitMentionQuery } from './composer.mjs';
import { catalogLabel, focusContextControl, focusSidebarControl, renderGlobalResults, renderResearchAttention, renderContextPanel, primaryRailModel, renderAppearancePicker, renderPrimaryRail, renderSidebar, renderTopbar, runtimeLabel } from './shell.mjs';
import { assetWorkspaceModel, contextPanelModel, createPhase3ModelBuilders, fingptWorkspaceModel, marketWorkspaceModel, sidebarModel, topbarModel, workspaceNoticesModel } from './shell-bridge.mjs';
import { marketDashboardViewModel } from './market-dashboard-view.mjs';

import { createCapabilityController } from './capability-controller.mjs';
import { renderCreationArtifacts } from './capabilities.mjs';
import { renderCapabilityPage } from './capability-workspace.mjs';
import { positionClawAutomationCards, renderAutomationDrafts, renderClawRunCards } from './claw-workspace.mjs';
import { createMCPController } from './mcp-controller.mjs';
import { createSessionActions } from './session-actions.mjs';
import { createCapabilityActions } from './capability-actions.mjs';
import { createClawActions } from './claw-actions.mjs';
import { createAssetPageBridge } from './asset-page-bridge.mjs';
import { mountGlobalQuickSearch } from './global-quick-search.mjs';
import { detectAssetType, isAShareTradingSession, normalizeAssetSymbol, readRecentAssetSymbols, searchMultiAssetCatalog } from './asset-datahub.mjs';
import { readWorkbenchQuery, renderWorkbench, startWorkbenchQuery } from './workbench.mjs';
import { readAssetObservation } from './asset-workspace.mjs';
import { assetHref, assetTopicKey } from './asset-navigation.mjs';
import { renderOperations } from './operations.mjs';
import { createIntelController, renderIntel } from './intel.mjs';
import { createEventLab, renderEventLab } from './event-lab.mjs';
import { createStrategyValidation } from './strategy-validation.mjs';
import { createDiscoveryController, renderDiscovery } from './discovery.mjs';
import { packResults } from './pack-ui.mjs';
import { createScenarioController, renderScenarioPanel, scenarioLaunchContext } from './scenarios.mjs';
import { createDossierController, renderDossiers, isDossierRoute } from './dossiers.mjs';

import { createMarketWorkspace, renderMarketWorkspace } from './market-dashboard.mjs';
import { createAihotController, renderAihot } from './aihot.mjs';
import { createProgressWorkspace } from './progress.mjs';
import { createResearchBots } from './research-bots.mjs';

import { canUseReportWorkflows } from './weekly-production.mjs';
import { buildConfigurationPayload, createExecutionEvidenceExpiry, createLocalIntegrationPollingGuard, createOfficeConsentQueue, invalidateLocalIntegrationSnapshot, nextLocalStatusExpiry, mergeIntegrationStatuses, renderConnectionCenter, renderLocalIntegrationConsole } from './connections.mjs';
import { createModelSettings } from './model-settings.mjs';
import { appearanceFields, modelConfigurationPayload, syncModelForm, renderSettingsPage, resolveSettingsSection, settingsConnectionId, settingsRefreshCatalogs, settingsSections } from './settings.mjs';
import { createSettingsOverlayGuard, isAssetOverlayBackground, isHotBackgroundRoute, isSettingsOverlayRoute } from './settings-overlay-guard.mjs';
import { refreshWorkspaceCharts } from './chart-theme-sync.mjs';
import { createToastController } from './toast.mjs';
import { createMultiSelectEnhancer } from './multi-select.mjs';
import { createTooltipController } from './tooltip.mjs';
import { createConfirmDialog } from './confirm-dialog.mjs';
import { createSearchBoxEnhancer } from './search-enhance.mjs';
import { createTableEnhancer } from './table-enhance.mjs';
import { createWatchlistColumnsController } from './watchlist-columns.mjs';
import { createWatchlistPreviewController } from './watchlist-preview.mjs';
import { createWatchlistBoardsController } from './watchlist-boards.mjs';
import { renderFrameworks } from './frameworks.mjs';
import { renderEmbeddedBot } from './frameworks/embedded.mjs';
import { createEmbedBridge, createFrameworkLoadGuard, isNativeFramework } from './frameworks/embed-bridge.mjs';
const frameworkLoadGuard = createFrameworkLoadGuard();
const frameworkEmbedBridge = createEmbedBridge({ origin: globalThis.location?.origin || null, logger: safeLog });
const settingsOverlay = createSettingsOverlayGuard();
let settingsOverlayGeneration = 0;
let frameworkEmbedFrame = null;
let lastBoundFrameworkFrame = null;
let lastBoundFrameworkSlug = '';
let lastBoundFrameworkRevision = '';
const REACT_WORKSPACE_SELECTOR = '[data-rwb-react-intel], [data-rwb-react-simulation], [data-rwb-react-skills], [data-rwb-react-reports], [data-rwb-react-operations], [data-rwb-react-claw-views], [data-rwb-react-progress], [data-rwb-react-account-history], [data-rwb-react-overlays]';
const inReactPhase3OwnedDom = (target) => Boolean(target?.closest?.(REACT_WORKSPACE_SELECTOR) && !target?.closest?.('[data-plugin-workspace]'));
const isReactPhase3OwnedEvent = (event) => {
  if (inReactPhase3OwnedDom(event?.target)) return true;
  const path = typeof event?.composedPath === 'function' ? event.composedPath() : null;
  if (Array.isArray(path)) {
    let inReact = false;
    for (const node of path) {
      if (node?.matches?.('[data-plugin-workspace]')) return false;
      if (node?.matches?.(REACT_WORKSPACE_SELECTOR)) inReact = true;
    }
    if (inReact) return true;
  }
  return event?.target?.isConnected === false;
};
const reactOverlays = { rename: null, del: null, purge: null, doc: null };
function bindFrameworkIframe(el, slug = state.route.frameworkSlug || '', revision = frameworkState.data?.snapshot?.revision || '') {
  if (!el) {
    if (!lastBoundFrameworkFrame || !lastBoundFrameworkFrame.isConnected) {
      lastBoundFrameworkFrame = null;
      lastBoundFrameworkSlug = '';
      lastBoundFrameworkRevision = '';
      frameworkEmbedFrame = null;
      frameworkEmbedBridge.clear();
    }
    return;
  }
  const nextSlug = String(slug || '');
  const nextRev = String(revision || '');
  if (el === lastBoundFrameworkFrame && el.isConnected && nextSlug === lastBoundFrameworkSlug && nextRev === lastBoundFrameworkRevision) return;
  lastBoundFrameworkFrame = el;
  lastBoundFrameworkSlug = nextSlug;
  lastBoundFrameworkRevision = nextRev;
  frameworkEmbedFrame = el;
  frameworkEmbedBridge.clear();
  if (frameworkState.data) {
    try { frameworkEmbedBridge.bind(el, frameworkState.data, crypto.randomUUID()); }
    catch (error) { safeLog('framework_embed_bind_failed', { error: error.name }); }
  }
}
frameworkEmbedBridge.setTheme(document.documentElement?.dataset?.theme || 'light');
window.addEventListener('message', event => {
  if (frameworkEmbedBridge.receive(event)) {
    updateFrameworkBotSlot();
  }
});
import { createHotController, renderHotWorkspace } from './hot-workspace.mjs';

const api = createAPI();
let modelSettingsPanel = null;
let warehousePanel = null;
let knowledgeSettingsPanel = null;
const conversationNavigation = createConversationNavigation({ api, notify: () => render(), changed: () => loadCatalog(['sessions']) });
const root = document.querySelector('#app');
const workbench = await import('/static/shell-dist/shell.js').then(async ({ createWorkbench }) => {
  const mounted = createWorkbench(root);
  await new Promise((resolve) => {
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = '/static/shell-dist/shell.css';
    let settled = false;
    const done = () => {
      if (settled) return;
      settled = true;
      resolve();
    };
    css.addEventListener('load', done, { once: true });
    css.addEventListener('error', done, { once: true });
    window.setTimeout(done, 800);
    document.head.append(css);
  });
  return mounted;
}).catch(() => {
  safeLog('workbench_shell_unavailable');
  return null;
});
const qaMount = createQAMount({ document });
const qaActive = () => qaEnabled(catalog.runtime);
const visibleSessions = (sessions = catalog.sessions) => visibleResearchSessions(sessions, qaActive());
const progress = createProgressWorkspace({root, route:()=>state.route, notify:render, logger:safeLog});
const confirmDialog = createConfirmDialog();
if (globalThis.window) {
  globalThis.window.__RWB_CONFIRM__ = confirmDialog.confirm;
}
const researchBots = createResearchBots({api, route:()=>state.route, notify:render, logger:safeLog, confirm: message => confirmDialog.confirm(message)});
root.setAttribute?.('data-account-workspace-native', '1');
const accountWorkspace = createAccountWorkspace({root,user:globalThis.__RWB_ACCOUNT__?{...globalThis.__RWB_ACCOUNT__,id:globalThis.__RWB_USER_ID__}:null,logger:safeLog,confirm: message => confirmDialog.confirm(message)});
const accountMenu = createAccountMenu({ root, user: globalThis.__RWB_ACCOUNT__, logger: safeLog });
const pluginWorkspace = createPluginWorkspace({ root, user: globalThis.__RWB_ACCOUNT__ ? { ...globalThis.__RWB_ACCOUNT__, id: globalThis.__RWB_USER_ID__ } : null, logger: safeLog });
const disclosureState = createDisclosureState({ logger: safeLog });
const nativeSessionSearch = createSessionSearch({ search: (query, mode) => api.searchSessions(query, mode), notify: updateGlobalSearchResults, logger: safeLog });

function dispatchHarnessOpen({ groupId = 'common', prompt = '', statusMessage = '' } = {}) {
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
    window.dispatchEvent(new CustomEvent('rwb:harness-open', {
      detail: { groupId, prompt, statusMessage },
    }));
  }
}

function buildTopbarModel() {
  const isLegacySessionPage = ['fingpt', 'claw', 'qa', 'specialist', 'history'].includes(state.route.page);
  return topbarModel({
    secondaryOpen: sidebarOpen,
    route: state.route,
    page: state.route.page,
    settingsSection: state.route.page === 'settings' ? currentSettingsSection() : '',
    canManageNews: aihotController.state.canManage !== false,
    account: globalThis.__RWB_ACCOUNT__,
    detail: state.detail,
    runtimeLabel: runtimeLabel(catalog),
    runtime: catalog.runtime,
    search: globalSearch,
    sessions: isLegacySessionPage ? visibleSessions() : [],
    skills: searchableCapabilityList(),
    searchOpen,
    nativeSearch: state.route.page === 'claw' ? nativeSessionSearch.state : null,
    contextOpen: window.matchMedia('(max-width: 1050px)').matches ? contextOpen : !contextCollapsed,
    nativeFinGPTEntry: isNativeFinGPTEntry(state.route),
  });
}

function updateGlobalSearchResults() {
  const results = document.getElementById('global-search-results');
  if (!results) return;
  const focused = results.contains?.(document.activeElement) ? document.activeElement?.dataset?.globalResultKey : null;
  if (workbench?.paintTopbar) {
    workbench.paintTopbar(buildTopbarModel());
  } else {
    results.innerHTML = renderGlobalResults(globalSearch, visibleSessions(), searchableCapabilityList(), { native: state.route.page === 'claw' ? nativeSessionSearch.state : null });
  }
  if (focused) ([...document.querySelectorAll('#global-search-results [data-global-result-key]')].find(item => item.dataset.globalResultKey === focused) || document.getElementById('global-search'))?.focus({ preventScroll: true });
}
const defaultCatalogNames = ['runtime', 'models', 'workspaces', 'sessions', 'capabilities', 'tools', 'reportWorkflows'];
const reportWorkflowsAllowed = canUseReportWorkflows(globalThis.__RWB_USER_ID__, globalThis.__RWB_ACCOUNT__);
if (!reportWorkflowsAllowed) defaultCatalogNames.splice(defaultCatalogNames.indexOf('reportWorkflows'), 1);
const catalog = { runtime: null, tabbit: null, integrations: { summary: {}, items: [], latest_batch: null }, localIntegrations: { categories: [], items: [], summary: {}, service: {} }, connections: { groups: [], sources: [], platform: {}, migration: {} }, models: [], sessions: [], deletedSessions: [], workspaces: [], capabilities: [], tools: [], reportWorkflows: [], automations: [], automationRuns: [], deliveryChannels: [], artifacts: [], dataCatalog: { summary: {}, capabilities: [], sources: [], bindings: [] }, errors: {}, errorDetails: {}, modelFailures: [], pending: new Set(defaultCatalogNames) };
const catalogPendingCounts = new Map();
const catalogRequestGenerations = new Map();

function startCatalogRequest(name) {
  catalogPendingCounts.set(name, (catalogPendingCounts.get(name) || 0) + 1);
  catalog.pending.add(name);
  const generation = (catalogRequestGenerations.get(name) || 0) + 1;
  catalogRequestGenerations.set(name, generation);
  return generation;
}

function isLatestCatalogRequest(name, generation) {
  return catalogRequestGenerations.get(name) === generation;
}

function finishCatalogRequest(name) {
  const remaining = (catalogPendingCounts.get(name) || 1) - 1;
  if (remaining > 0) catalogPendingCounts.set(name, remaining);
  else {
    catalogPendingCounts.delete(name);
    catalog.pending.delete(name);
  }
}
const modulePreferences = createModulePreferences();
let selectedWorkspace = ''; let selectedPreview = null; let historyFilter = ''; let success = ''; let sidebarOpen = false; let sidebarCollapsed = false; let clawSidebarView = 'sessions'; let contextOpen = false; let contextTab = 'activity'; let researchStage = null; let globalSearch = ''; let slashOpen = false;
let searchOpen = false; let slashIndex = 0; let contextCollapsed = true;
const answerFeedback = new Map(); let copiedTransient = '';
let tabbitOpen = false; let tabbitLoading = false; let tabbitIndex = 0; let tabbitCandidates = []; let tabbitRequest = 0;
let composerMenu = closedComposerMenu();
const tabbitGrants = new Set();
let quickCategory = '';
let researchDraftRoute = { page: 'fingpt', sessionId: null };
let workbenchQueries = []; let workbenchContext = {}; let workbenchBusy = false;
let workbenchLoadGeneration = 0;
const workbenchDrafts = new Map();
let etfState = { readiness: {}, runs: [], result: null };
let operationsRange = '7d';
let operationsData = { usage: null, tools: null, datahub: null, services: null, storage: null };
let reportWorkflowDetail = null; let reportWorkflowBusy = false;
let reportPageLoading = false; let reportPageError = ''; let reportReadGeneration = 0;
let automationFormOpen = false; let automationBusy = false;
let selectedConnectionConfiguration = null; const connectionConfigurationCache = {}; let connectionConfigRequestGeneration = 0; let migrationOpen = false; let connectionDetailOpen = true; let connectionProbeBusy = false; let localIntegrationProbeBusy = false; let localVerificationTarget = ''; const localAutoVerifiedTargets = new Set(); let localCategory = 'all'; let officeConsentConfirmation = ''; let localStatusExpiryTimer = null;

async function runAutoLocalVerifications({ onlyOnce = true } = {}) {
  if (localIntegrationProbeBusy || localVerificationTarget) return;
  const localItems = Array.isArray(catalog.localIntegrations?.items) ? catalog.localIntegrations.items : [];
  const statusMap = new Map(
    (catalog.localIntegrations?.integration_status?.items || []).map((it) => [it.id, it]),
  );
  const targets = [
    ['excel_app', 'excel'],
    ['word_app', 'word'],
    ['powerpoint_app', 'powerpoint'],
    ['wind_excel_addin', 'wind_excel'],
  ].filter(([itemId, target]) => {
    if (onlyOnce && localAutoVerifiedTargets.has(target)) return false;
    const item = localItems.find((it) => it.id === itemId);
    if (!item || String(item.status || '').includes('未发现')) return false;
    const st = statusMap.get(itemId);
    return st?.bucket !== 'available' && item.status !== '可用';
  });
  if (!targets.length) return;
  localIntegrationProbeBusy = true;
  render();
  try {
    for (const [, target] of targets) {
      localAutoVerifiedTargets.add(target);
      localVerificationTarget = target;
      render();
      try {
        const verAccepted = await api.verifyLocalIntegration(target, `local-auto-${target}-${crypto.randomUUID()}`);
        if (typeof verAccepted?.id === 'string' && verAccepted.id) {
          await waitForIntegrationBatch((batchId) => api.localIntegrationVerification(batchId), verAccepted.id);
        }
      } catch (verError) {
        safeLog('local_auto_verify_failed', { target, status: verError?.code || verError?.name || 'unknown' });
      }
    }
    await loadCatalog(settingsRefreshCatalogs('local'));
  } finally {
    localVerificationTarget = '';
    localIntegrationProbeBusy = false;
    render();
  }
}
let lastContextTrigger = null;
let discoveryTrackingState = { status: 'loading', mode: 'loading', httpStatus: null, detail: '', paused: false, checkedAt: '', controlPending: false, controlError: '', controlMessage: '', targetUserId: '', users: [] };
let discoveryTrackingRequestGeneration = 0;
let runtimeRefreshState = { pending: false, refreshedAt: '', error: '', errorCode: '', errorStatus: null };
let appearanceSyncState = { status: 'local', message: '当前仅保存在本机' };
let appearanceRequestGeneration = 0;
let sourceAuthCheckOverrides = {};
let deliveryChannelsSettingsState = { items: [], loading: false, saving: false, error: '', errorStatus: null, errorCode: '' };
let deliveryChannelsRequestGeneration = 0;
let chartPreferencesState = { data: null, loading: false, saving: false, error: '' };
let chartPreferencesRequestGeneration = 0;
const isMobileViewport = () => Boolean(globalThis.window?.matchMedia?.('(max-width: 1050px)')?.matches);
const executionEvidenceExpiry = createExecutionEvidenceExpiry({ getSources: () => catalog.connections.sources, isActive: () => Boolean(root.querySelector('[data-connection-workbench]')), onExpire: () => render() });
let frameworkState = { status: 'idle', catalog: null, data: null, slug: '', error: '' };
let frameworkBot = { open: false, mode: 'explain', sessionId: '', detail: null, draft: '', busy: false, error: '', errorCode: '' };
let closeFrameworkStream = () => {};
const workflowVersions = new Map();
let pageGeneration = 0;
const reportOperations = createReportOperations({
  api, scope: () => ({ generation: pageGeneration, page: state.route.page, projectId: state.route.reportProjectId }),
  detail: () => reportWorkflowDetail, setDetail: value => { reportWorkflowDetail = value; },
  allowed: () => reportWorkflowsAllowed, busy: () => reportWorkflowBusy,
  setBusy: value => { reportWorkflowBusy = value; render(); },
  feedback: value => { state.error = value.error || ''; success = value.success || ''; },
  navigate: async href => { history.pushState(null, '', href); await showRoute(); },
  refreshCatalog: () => loadCatalog(['reportWorkflows', 'sessions']),
});

let reportRefreshTimer = null;
function armReportRefresh(ticket) {
  clearTimeout(reportRefreshTimer);
  if (ticket !== pageGeneration || state.route.page !== 'reports' || state.route.reportTab !== 'production' || !reportWorkflowsAllowed || !reportWorkflowDetail?.runs?.some(run => !run.monitoring_disposition && ['queued', 'preparing_data', 'running', 'validating'].includes(run.status))) return;
  reportRefreshTimer = setTimeout(async () => {
    if (ticket !== pageGeneration) return;
    if (document.visibilityState !== 'hidden' && !reportWorkflowBusy && !reportPageLoading && !document.activeElement?.matches('input, select, textarea')) await loadReportPage(ticket);
    armReportRefresh(ticket);
  }, 10000);
}


const conversationScrollPositions = new Map();
let pendingMCPMarketTabFocus = '';
const questionDrafts = new Map();
const controller = createController({ api, onNavigate: (hash) => { history.pushState(null, '', hash); } });
const state = controller.state;
let sidebarControlFocused = false;
window.addEventListener('focusin', event => {
  sidebarControlFocused = Boolean(event.target?.matches?.('[data-toggle-sidebar], [data-collapse-sidebar]'));
});
window.addEventListener('focusout', event => {
  if (event.target?.matches?.('[data-toggle-sidebar], [data-collapse-sidebar]') && event.target.getClientRects().length) sidebarControlFocused = false;
});
window.matchMedia('(max-width: 1050px)').addEventListener?.('change', event => {
  const sidebarFocused = document.activeElement?.matches?.('[data-toggle-sidebar], [data-collapse-sidebar]') || (sidebarControlFocused && document.activeElement === document.body);
  sidebarOpen = false; contextOpen = false;
  safeLog('research_navigation_viewport_changed');
  render();
  if (sidebarFocused) focusSidebarControl(document, event.matches, !event.matches && !sidebarCollapsed);
});
const hotController = createHotController({api,onChange:()=>render(),isActive:()=>state.route.page==='intel'&&state.route.intelTab==='hot'||state.route.page==='settings'&&state.route.settingsSection==='hot'});
const clipboardActions = createClipboardActions({
  getState: () => state,
  getCopied: () => copiedTransient,
  setCopied: value => { copiedTransient = value; },
  render: () => render(),
});
const datasetReference = createDatasetReference({
  openContext: ({ collapsed, open, tab }) => {
    contextCollapsed = collapsed;
    contextOpen = open;
    contextTab = tab;
  },
  render: () => render(),
});
const localIntegrationFilter = createLocalIntegrationFilter({
  setCategory: value => { localCategory = value; },
  getConsentTarget: () => officeConsentConfirmation,
  setConsentTarget: value => { officeConsentConfirmation = value; },
  render: () => render(),
});
const intelController = createIntelController({ onChange: () => { if (state.route.page === 'intel') render(); } });
const currentEventResearchView = (route = state.route) => {
  if (route?.page === 'intel' && route.intelTab === 'timeline') return 'timeline';
  if (route?.page !== 'simulation') return null;
  if (route.simulationView === 'events') return 'studies';
  if (route.simulationView === 'scores' || route.simulationView === 'strategies') return route.simulationView;
  return null;
};
const eventLabController = createEventLab({
  request: (...args) => api.request(...args),
  onChange: () => {
    const view = currentEventResearchView();
    if (view && view !== 'strategies') render();
  },
});
const strategyController = createStrategyValidation({
  api,
  onChange: () => {
    if (currentEventResearchView() === 'strategies') render();
  },
});
const eventResearch = {
  eventLab: eventLabController,
  strategy: strategyController,
  isActiveRoute: () => Boolean(currentEventResearchView()),
  owns: event => Boolean(event.target?.closest?.('.strategy-validation') || event.target?.closest?.('.event-lab')),
  showsEtfErrors: () => state.route.page === 'simulation' && currentEventResearchView() !== 'strategies',
  render() {
    const view = currentEventResearchView();
    if (view === 'strategies') return strategyController.render();
    return view ? renderEventLab(eventLabController.state) : '';
  },
  activate() {
    const view = currentEventResearchView();
    if (view === 'strategies') return strategyController.activate();
    if (view) return eventLabController.activate(view);
  },
  deactivate() {
    eventLabController.deactivate();
    strategyController.deactivate();
  },
  restore(container) {
    const view = currentEventResearchView();
    if (view && view !== 'strategies') eventLabController.restore(container);
  },
  handleInput(event) {
    const ctrl = event.target?.closest?.('.strategy-validation') ? strategyController : event.target?.closest?.('.event-lab') ? eventLabController : null;
    if (!ctrl) return false;
    void ctrl.handle(event);
    return true;
  },
  handle: event => (event.target?.closest?.('.strategy-validation') ? strategyController : event.target?.closest?.('.event-lab') ? eventLabController : null)?.handle(event) || false,
};
const scenarioController = createScenarioController({ api, changed: () => render(), onOpen: async result => { if (controller.openScenarioHandoff(result)) await showRoute(); } });
const discoveryController = createDiscoveryController({
  api,
  onChange: () => { if (state.route.page === 'intel' && state.route.intelTab === 'discovery') render(); },
  onNavigate: () => {
    const draft = discoveryController.state.draft || {};
    const question = String(draft.question || '').trim();
    dispatchHarnessOpen({
      groupId: 'strategy',
      prompt: question || '请基于今日发现中已选线索与主题，核查原始证据并展开研究：',
      statusMessage: '已带入今日发现研究上下文',
    });
  },
});
let dossierDraftOpening = 0;
let dossierDraftOpeningGeneration = 0;
const dossierController = createDossierController({ api, onChange: () => { if (isDossierRoute(state.route)) render(); }, onNavigate: hash => { location.hash = hash; }, onDraft: async result => {
  const openingToken = ++dossierDraftOpeningGeneration;
  dossierDraftOpening = openingToken;
  let prepared = false;
  try {
    const destination = result.mode === 'fingpt' && qaActive() ? 'qa' : result.mode;
    history.pushState(null, '', `#/${destination}`);
    const ticket = pageGeneration + 1;
    await showRoute();
    if (openingToken !== dossierDraftOpening || ticket !== pageGeneration || state.route.page !== destination || state.route.sessionId || state.route.clawView) return;
    const previous = state.draft || '';
    if (!controller.setDossierDraft(previous.trim() && previous !== result.prompt ? `${previous}\n\n${result.prompt}` : result.prompt, result.context)) return;
    success = `已准备档案 v${result.context.revision} 的冻结研究草稿，请核对后发送。`;
    prepared = true;
  } catch (error) {
    if (openingToken === dossierDraftOpening) state.error = '档案研究草稿暂未准备完成，请返回档案核对后重试。';
    safeLog('dossier_draft_open_failed', { status: error.code || 'request_failed' });
  } finally {
    if (openingToken === dossierDraftOpening) {
      dossierDraftOpening = 0; render();
      if (prepared) document.getElementById('prompt')?.focus({ preventScroll: true });
    }
  }
} });
const marketController = createMarketWorkspace({ api, onChange: () => { if (state.route.page === 'market') render(); } });
const assetBridge = createAssetPageBridge({
  api,
  root,
  getState: () => state,
  render: () => render(),
  safeLog,
});
const isAssetPage = () => assetBridge.isAssetPage();
const toastController = createToastController();
const multiSelectEnhancer = createMultiSelectEnhancer();
const searchBoxEnhancer = createSearchBoxEnhancer();
const tableEnhancer = createTableEnhancer({
  onCopied: (message) => toastController.show(message, { tone: 'success', duration: 2400, dedupeKey: 'table-copy' }),
  logger: safeLog,
});
let watchlistBoards = null;
const watchlistColumns = createWatchlistColumnsController({
  getAccountId: () => globalThis.__RWB_USER_ID__ || state.account?.id || 'single-user',
  getQuotes: () => assetBridge.assetDataHub.state.watchlistQuotes,
  getExtended: () => assetBridge.assetDataHub.state.watchlistExtended,
  requestExtended: (symbols, opts) => assetBridge.assetDataHub.loadWatchlistExtendedMetrics(symbols, opts),
  onToast: (message) => toastController.show(message, { tone: 'success', duration: 2600, dedupeKey: 'wl-cols' }),
  onConfigChange: () => {
    watchlistBoards?.scan?.(root);
  },
});
const watchlistPreview = createWatchlistPreviewController({
  getQuotes: () => assetBridge.assetDataHub.state.watchlistQuotes,
  getExtended: () => assetBridge.assetDataHub.state.watchlistExtended,
  getPreviewBars: () => ({
    symbol: assetBridge.assetDataHub.state.previewSymbol,
    bars: assetBridge.assetDataHub.state.previewBars,
  }),
  getPreviewTimeshare: () => ({
    symbol: assetBridge.assetDataHub.state.previewTimeshareSymbol,
    timeline: assetBridge.assetDataHub.state.previewTimeshareTimeline,
    loading: assetBridge.assetDataHub.state.previewTimeshareLoading,
  }),
  getPreviewIntel: () => assetBridge.assetDataHub.state.watchlistPreviewIntel,
  requestExtended: (symbols, opts) => assetBridge.assetDataHub.loadWatchlistExtendedMetrics(symbols, opts),
  requestPreviewTimeshare: (sym) => assetBridge.assetDataHub.loadPreviewTimeshare(sym, { assetType: detectAssetType(sym) }),
  requestIntel: (sym, tab) => assetBridge.assetDataHub.loadWatchlistPreviewIntel(sym, tab),
  onOpenDetail: (sym, topic) => {
    snapshotAssetNavSequence();
    const targetTab = String(topic || '').trim();
    if (targetTab) {
      assetBridge.requestOpenF9?.(sym, targetTab);
    }
    location.hash = assetHref(sym, detectAssetType(sym), targetTab || 'overview');
  },
  onAskAI: ({ prompt }) => {
    dispatchHarnessOpen({ groupId: 'common', prompt });
  },
});
let liveQuotePollingEnabled = true;
watchlistBoards = createWatchlistBoardsController({
  getAccountId: () => globalThis.__RWB_USER_ID__ || state.account?.id || 'single-user',
  getColumnConfig: () => watchlistColumns.getConfig(),
  openColumnDialog: () => watchlistColumns.openDialog(),
  getQuotes: () => assetBridge.assetDataHub.state.watchlistQuotes,
  getExtended: () => assetBridge.assetDataHub.state.watchlistExtended,
  getPreviewBars: () => ({
    symbol: assetBridge.assetDataHub.state.previewSymbol,
    bars: assetBridge.assetDataHub.state.previewBars,
  }),
  getUserWatchlistSymbols: () =>
    new Set(
      (assetBridge.state.watchlists || []).flatMap((list) =>
        (list?.items || []).map((item) => normalizeAssetSymbol(item?.asset || item?.symbol || '')).filter(Boolean),
      ),
    ),
  loadBoardCatalog: (kind, opts) => assetBridge.assetDataHub.loadPredefinedBoardCatalog(kind, opts),
  loadBoardMembers: (board, opts) => assetBridge.assetDataHub.loadPredefinedBoardMembers(board, opts),
  getMarketSegmentStats: () => assetBridge.assetDataHub.getMarketSegmentStats(),
  isLiveTrading: () => liveQuotePollingEnabled && isAShareTradingSession(),
  requestQuote: (symbols) => assetBridge.assetDataHub.loadWatchlistQuotes(symbols),
  requestExtended: (symbols, opts) => assetBridge.assetDataHub.loadWatchlistExtendedMetrics(symbols, opts),
  requestPreviewKline: (sym) => assetBridge.assetDataHub.loadPreviewKline(sym),
  onAddWatchlistSymbol: async ({ asset = '', name = '' } = {}) => {
    const sym = normalizeAssetSymbol(asset);
    if (!sym) return { ok: false };
    try {
      let listId = assetBridge.state.watchlists?.[0]?.id || '';
      if (!listId) {
        const created = await api.createWatchlist({ name: '我的自选' });
        listId = created?.id || '';
      }
      if (!listId) throw new Error('未能获取目标自选板块');
      await api.addWatchlistItem(listId, {
        asset: sym,
        asset_type: detectAssetType(sym),
        name: String(name || sym).trim() || sym,
      });
      await loadAssetWorkspace(() => true, { reload: true });
      render();
      toastController.show(`已将 ${String(name || sym).trim() || sym} 加入自选`, {
        tone: 'success',
        duration: 2400,
        dedupeKey: `wl-board-add-${sym}`,
      });
      return { ok: true };
    } catch (error) {
      toastController.show(error?.message || '加入自选失败', { tone: 'error', duration: 3000, dedupeKey: 'wl-board-add-err' });
      safeLog('watchlist_board_add_symbol_failed', { symbol: sym, code: error?.code || 'failed' });
      return { ok: false };
    }
  },
  onSaveBoardAsWatchlist: async ({ name = '', items = [], totalCount = 0 } = {}) => {
    const cleanName = String(name || '').trim().slice(0, 48);
    if (!cleanName || !items.length) return { ok: false };
    try {
      toastController.show(`正在保存「${cleanName}」(${items.length} 只)…`, { tone: 'info', duration: 2400, dedupeKey: 'wl-board-save' });
      const created = await api.createWatchlist({ name: cleanName });
      const listId = created?.id || '';
      if (!listId) throw new Error('创建自定义板块失败');
      let added = 0;
      const chunkSize = 5;
      for (let i = 0; i < items.length; i += chunkSize) {
        const chunk = items.slice(i, i + chunkSize);
        const results = await Promise.allSettled(
          chunk.map((item) => {
            const sym = normalizeAssetSymbol(item.symbol || item.asset || '');
            if (!sym) return Promise.resolve();
            return api.addWatchlistItem(listId, {
              asset: sym,
              asset_type: detectAssetType(sym),
              name: String(item.name || sym).trim() || sym,
            });
          }),
        );
        added += results.filter((r) => r.status === 'fulfilled').length;
      }
      await loadAssetWorkspace(() => true, { reload: true });
      render();
      const extraHint = totalCount > items.length ? `（按当前排序取前 ${items.length} 只）` : '';
      toastController.show(`已保存为自定义板块「${cleanName}」· ${added} 只${extraHint}`, {
        tone: 'success',
        duration: 3200,
        dedupeKey: 'wl-board-save',
      });
      return { ok: true, id: listId, count: added };
    } catch (error) {
      toastController.show(error?.message || '保存为自选板块失败', { tone: 'error', duration: 3000, dedupeKey: 'wl-board-save-err' });
      safeLog('watchlist_board_save_failed', { name: cleanName, code: error?.code || 'failed' });
      return { ok: false };
    }
  },
  onOpenStock: (sym) => {
    snapshotAssetNavSequence();
    location.hash = assetHref(sym, detectAssetType(sym), 'overview');
  },
  onPreviewSync: () => {
    watchlistPreview.scan(root);
  },
  onToast: (message, opts) => {
    toastController.show(message, { duration: 2600, dedupeKey: 'wl-board', ...(opts || {}) });
  },
});
if (globalThis.window) {
  globalThis.window.__RWB_WATCHLIST_COLUMNS__ = watchlistColumns;
  globalThis.window.__RWB_WATCHLIST_PREVIEW__ = watchlistPreview;
  globalThis.window.__RWB_WATCHLIST_BOARDS__ = watchlistBoards;
}
let lastLiveBoardRefreshAt = 0;
let lastLiveSingleRefreshAt = 0;

function isAssetLiveRoute() {
  const r = state.route;
  if (!r) return false;
  if (r.assetView === 'dossiers') return false;
  if (r.page === 'assets') return !/^#\/?assets\/search/i.test(globalThis.location?.hash || '');
  return r.page === 'workbench' && (r.section || 'assets') === 'assets';
}

function activeLiveStockSymbol() {
  if (!isAssetLiveRoute()) return '';
  if (state.route?.asset) {
    const sym = normalizeAssetSymbol(state.route.asset);
    return detectAssetType(sym) === 'stock' ? sym : '';
  }
  if (watchlistBoards?.isBoardsMode?.()) {
    if (watchlistBoards.getAssetClass() !== 'stocks') return '';
    const sym = normalizeAssetSymbol(watchlistBoards.getSelectedSymbol() || '');
    return detectAssetType(sym) === 'stock' ? sym : '';
  }
  const sym = normalizeAssetSymbol(watchlistPreview.getActiveSymbol() || '');
  return detectAssetType(sym) === 'stock' ? sym : '';
}

function runLiveSingleTick() {
  if (!liveQuotePollingEnabled || !isAShareTradingSession()) return;
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
  const sym = activeLiveStockSymbol();
  if (!sym) return;
  lastLiveSingleRefreshAt = Date.now();
  void assetBridge.assetDataHub.refreshSingleLiveQuote(sym);
}

function runLiveBoardTick() {
  if (!liveQuotePollingEnabled || !isAShareTradingSession()) return;
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
  if (!isAssetLiveRoute()) return;
  if (state.route?.asset) {
    lastLiveBoardRefreshAt = Date.now();
    void assetBridge.assetDataHub.refreshActiveIntraday?.();
    return;
  }
  if (watchlistBoards?.isBoardsMode?.() && watchlistBoards.getAssetClass() !== 'stocks') return;
  lastLiveBoardRefreshAt = Date.now();
  void assetBridge.assetDataHub.refreshLiveMarketSnapshot().then((snap) => {
    if (snap?.size) watchlistBoards?.applyLiveSnapshot?.(snap);
  });
}

if (typeof window !== 'undefined' && typeof window.setInterval === 'function') {
  window.setInterval(runLiveSingleTick, 5000);
  window.setInterval(runLiveBoardTick, 15000);
  document.addEventListener?.('visibilitychange', () => {
    if (document.visibilityState !== 'visible' || !liveQuotePollingEnabled || !isAShareTradingSession()) return;
    const now = Date.now();
    if (now - lastLiveSingleRefreshAt >= 5000) runLiveSingleTick();
    if (now - lastLiveBoardRefreshAt >= 15000) runLiveBoardTick();
  });
  window.__RWB_LIVE_QUOTES__ = {
    isTrading: () => isAShareTradingSession(),
    isEnabled: () => liveQuotePollingEnabled,
    setEnabled(next) {
      liveQuotePollingEnabled = Boolean(next);
      watchlistBoards?.scan?.(root);
    },
    triggerNow() {
      runLiveSingleTick();
      runLiveBoardTick();
    },
  };
}
const tooltipController = createTooltipController();
tooltipController.mount();
if (globalThis.window) {
  globalThis.window.__RWB_TOAST__ = toastController;
}
let settingsShortcutReturnHash = '';
let lastAssetNavSequence = [];
function readVisibleAssetList() {
  const rows = [];
  let activeSymbol = '';
  if (watchlistBoards?.isBoardsMode?.()) {
    const pane = root?.querySelector?.('.rwb-wlb-pane:not([hidden])');
    const trs = pane?.querySelectorAll?.('tbody tr[data-symbol]') || [];
    for (const tr of trs) {
      const sym = normalizeAssetSymbol(tr.dataset?.symbol || '');
      if (!sym) continue;
      rows.push({ row: tr, symbol: sym, assetType: detectAssetType(sym) });
    }
    activeSymbol = normalizeAssetSymbol(watchlistBoards.getSelectedSymbol() || '');
  } else {
    const table = root?.querySelector?.('table.asset-wl-table:not(.rwb-wlb-table)');
    const tbody = table?.tBodies?.[0] || table?.querySelector?.('tbody');
    for (const tr of tbody?.rows || tbody?.children || []) {
      if (tr?.tagName !== 'TR') continue;
      const codeCell =
        tr.querySelector?.('.asset-wl-code-text') ||
        tr.querySelector?.('[data-rwb-wl-builtin="code"]') ||
        (tr.cells || tr.children || [])[1];
      const raw = String(
        tr.dataset?.watchlistSymbol || tr.dataset?.symbol || codeCell?.textContent || '',
      )
        .trim()
        .toUpperCase();
      if (!/^[0-9A-Z._-]{4,16}$/.test(raw)) continue;
      const sym = normalizeAssetSymbol(raw);
      if (!sym) continue;
      rows.push({ row: tr, symbol: sym, assetType: detectAssetType(sym) });
    }
    activeSymbol = normalizeAssetSymbol(watchlistPreview.getActiveSymbol() || '');
  }
  if (rows.length) {
    lastAssetNavSequence = rows.map((item) => ({ symbol: item.symbol, assetType: item.assetType }));
  }
  return { rows, activeSymbol };
}
function snapshotAssetNavSequence() {
  try {
    readVisibleAssetList();
  } catch { /* Non-fatal sequence snapshot */ }
}
function isAssetKeyboardNavBlocked(event) {
  if (!event || event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return true;
  if (confirmDialog.isOpen || document.querySelector?.('dialog[open], [aria-modal="true"]')) return true;
  if (document.querySelector?.('.rwb-gqs-popup:not([hidden])')) return true;
  const target = event.target || document.activeElement;
  const tag = String(target?.tagName || '').toUpperCase();
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) return true;
  if (target?.isContentEditable || target?.closest?.('[contenteditable="true"]')) return true;
  return false;
}
function fallbackAssetNavSequence() {
  if (lastAssetNavSequence.length > 1) return lastAssetNavSequence;
  const seen = new Set();
  const list = [];
  for (const wl of assetBridge.state.watchlists || []) {
    for (const item of wl?.items || []) {
      const sym = normalizeAssetSymbol(item?.asset || item?.symbol || '');
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      list.push({ symbol: sym, assetType: item?.asset_type || detectAssetType(sym) });
    }
  }
  return list.length ? list : lastAssetNavSequence;
}
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('keydown', (event) => {
    if (event.defaultPrevented || event.altKey || event.shiftKey) return;
    if ((event.metaKey || event.ctrlKey) && event.key === ',') {
      if (confirmDialog.isOpen || document.querySelector?.('dialog[open]')) return;
      event.preventDefault();
      const inSettings = isSettingsOverlayRoute(state.route, Boolean(globalThis.__RWB_ACCOUNT__));
      if (inSettings) {
        const closeBtn = document.querySelector?.('.rwb-settings-modal-close, [data-settings-close]');
        if (closeBtn && typeof closeBtn.click === 'function') {
          closeBtn.click();
        } else {
          location.hash = settingsShortcutReturnHash || '#/market';
        }
      } else {
        settingsShortcutReturnHash = location.hash || '#/market';
        location.hash = '#/settings/appearance';
      }
      return;
    }
    if (isAssetKeyboardNavBlocked(event)) return;
    if (isSettingsOverlayRoute(state.route, Boolean(globalThis.__RWB_ACCOUNT__))) return;
    const isListRoute =
      state.route?.page === 'assets' &&
      !state.route?.asset &&
      state.route?.assetView !== 'dossiers' &&
      !/^#\/?assets\/search/i.test(globalThis.location?.hash || '');
    if (isListRoute && ['ArrowDown', 'ArrowUp', 'Enter', 'F9'].includes(event.key)) {
      if (event.key === 'Enter' && event.target?.closest?.('button, a[href], summary')) return;
      const { rows, activeSymbol } = readVisibleAssetList();
      if (!rows.length) return;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        let curIdx = rows.findIndex(
          (item) => item.row.classList?.contains?.('is-selected') || item.row.classList?.contains?.('active'),
        );
        if (curIdx < 0 && activeSymbol) curIdx = rows.findIndex((item) => item.symbol === activeSymbol);
        const nextIdx = curIdx < 0
          ? (event.key === 'ArrowDown' ? 0 : rows.length - 1)
          : Math.max(0, Math.min(rows.length - 1, curIdx + (event.key === 'ArrowDown' ? 1 : -1)));
        const nextItem = rows[nextIdx];
        if (nextItem?.row) {
          nextItem.row.click?.();
          nextItem.row.focus?.({ preventScroll: true });
          nextItem.row.scrollIntoView?.({ block: 'nearest' });
        }
        return;
      }
      const targetSym = activeSymbol || rows[0]?.symbol || '';
      if (!targetSym) return;
      event.preventDefault();
      if (event.key === 'F9') {
        assetBridge.requestOpenF9?.(targetSym, 'overview');
      }
      location.hash = assetHref(targetSym, detectAssetType(targetSym), 'overview');
      return;
    }
    if (isAssetPage() && state.route?.asset && ['PageDown', 'PageUp', ']', '['].includes(event.key)) {
      const seq = fallbackAssetNavSequence();
      if (seq.length < 2) return;
      const currentSym = normalizeAssetSymbol(state.route.asset);
      const curIdx = seq.findIndex((item) => item.symbol === currentSym);
      const delta = event.key === 'PageDown' || event.key === ']' ? 1 : -1;
      const nextIdx = curIdx < 0
        ? (delta > 0 ? 0 : seq.length - 1)
        : (curIdx + delta + seq.length) % seq.length;
      const next = seq[nextIdx];
      if (!next || next.symbol === currentSym) return;
      event.preventDefault();
      if (document.body?.classList?.contains?.('rwb-asset-f9-open')) {
        assetBridge.requestOpenF9?.(next.symbol, 'overview');
      }
      location.hash = assetHref(next.symbol, next.assetType || detectAssetType(next.symbol), 'overview');
      toastController.show(`翻股 ${nextIdx + 1}/${seq.length} · ${next.symbol}`, {
        tone: 'info',
        duration: 1400,
        dedupeKey: 'asset-kbd-step',
      });
    }
  });
}
let themeRevision = 0;
let lastPaintedThemeRevision = 0;
let lastToastedSuccess = '';
let lastToastedCopy = '';
let pendingPostPaintFrame = 0;

if (globalThis.MutationObserver && document.documentElement) {
  new MutationObserver(() => {
    themeRevision += 1;
    frameworkEmbedBridge.setTheme(document.documentElement.dataset.theme);
    assetBridge.refreshTheme({ allowBackground: true });
    refreshWorkspaceCharts(root, { logger: safeLog });
  }).observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
  });
}

mountGlobalQuickSearch({
  api,
  onSelect: (item) => {
    const sym = normalizeAssetSymbol(item?.asset || '');
    if (!sym) return;
    const type = item?.asset_type || detectAssetType(sym);
    location.hash = assetHref(sym, type, 'overview');
  },
});

const aihotController = createAihotController({ onChange: () => { if (state.route.page === 'aihot') render(); } });
const capabilityController = createCapabilityController({ api, onChange: () => render(), onCatalogChange: () => loadCatalog(['capabilities']) });
const capabilityState = capabilityController.state;
const mcpController = createMCPController({
  api,
  getState: () => state,
  getCapabilityState: () => capabilityState,
  getPageGeneration: () => pageGeneration,
  getDraftSessionId: () => researchDraftRoute.sessionId,
  render: () => render(),
  safeLog,
  confirm: (message) => confirmDialog.confirm(message),
});
const sessionActions = createSessionActions({
  api,
  root,
  getCatalog: () => catalog,
  getState: () => state,
  conversationNavigation,
  loadCatalog: names => loadCatalog(names),
  showRoute: () => showRoute(),
  render: () => render(),
  setSuccess: value => { success = value; },
  safeLog,
});
if (!workbench) sessionActions.bindPointerEvents();
const capabilityActions = createCapabilityActions({
  api,
  controller,
  capabilityController,
  mcpController,
  reportOperations,
  getCatalog: () => catalog,
  getState: () => state,
  getPageGeneration: () => pageGeneration,
  getDraftRoute: () => researchDraftRoute,
  getReportWorkflowBusy: () => reportWorkflowBusy,
  getAutomationBusy: () => automationBusy,
  setAutomationBusy: value => { automationBusy = value; },
  setAutomationFormOpen: value => { automationFormOpen = value; },
  setPendingMCPMarketTabFocus: value => { pendingMCPMarketTabFocus = value; },
  setReportWorkflowDetail: value => { reportWorkflowDetail = value; },
  clearReportWorkflowDetail: () => { reportWorkflowDetail = null; },
  loadReportPage: ticket => loadReportPage(ticket),
  loadCatalog: names => loadCatalog(names),
  showRoute: () => showRoute(),
  render: () => render(),
  setSuccess: value => { success = value; },
  clearSearchAndMenus: () => { slashOpen = false; globalSearch = ''; searchOpen = false; nativeSessionSearch.close(); },
  safeLog,
  confirm: (message) => confirmDialog.confirm(message),
});
const clawActions = createClawActions({
  api,
  root,
  controller,
  getCatalog: () => catalog,
  getState: () => state,
  getPageGeneration: () => pageGeneration,
  getReportWorkflowsAllowed: () => reportWorkflowsAllowed,
  getAutomationBusy: () => automationBusy,
  loadCatalog: names => loadCatalog(names),
  showRoute: () => showRoute(),
  render: () => render(),
  setSuccess: value => { success = value; },
  researchPage: () => researchPage(),
  openWorkspacePreview: fileId => {
    selectedPreview = fileId;
    contextTab = 'files';
    contextOpen = window.matchMedia('(max-width: 1050px)').matches;
    contextCollapsed = false;
    sidebarOpen = false;
  },
  safeLog,
});
const localIntegrationPollingGuard = createLocalIntegrationPollingGuard(
  () => state.route.page === 'settings' && currentSettingsSection() === 'local',
);

const officeAutoPollingGuard = createLocalIntegrationPollingGuard(
  () => state.route.page === 'settings' && currentSettingsSection() === 'local',
);
const officeConsentQueue = createOfficeConsentQueue((id, consent) => api.setIntegrationConsent(id, consent));

const officeAutoConsent = createOfficeAutoConsent({
  guard: officeAutoPollingGuard,
  queue: officeConsentQueue,
  getCatalog: () => catalog,
  loadCatalog: names => loadCatalog(names),
  fetchBatch: id => api.integrationProbeBatch(id),
  waitForBatch: (getBatch, id) => waitForIntegrationBatch(getBatch, id),
  setSuccess: value => { success = value; },
  setError: value => { state.error = value; },
  render: () => render(),
  log: safeLog,
  getPendingTarget: () => officeConsentConfirmation,
  setPendingTarget: value => { officeConsentConfirmation = value; },
});
const sourceConnections = createSourceConnections({
  getCatalog: () => catalog,
  api,
  controller,
  loadCatalog: names => loadCatalog(names),
  loadConnectionConfiguration: id => loadConnectionConfiguration(id),
  setSuccess: value => { success = value; },
  setError: value => { state.error = value; },
  clearError: () => { state.error = ''; },
  clearSuccess: () => { success = ''; },
  setProbeBusy: value => { connectionProbeBusy = value; },
  clearSelectedConfiguration: (sourceId) => {
    if (!sourceId || isActiveDataConnection(sourceId)) {
      selectedConnectionConfiguration = null;
      delete catalog.errors.connectionConfiguration;
    }
  },
  render: () => render(),
  waitForProbe: (getProbe, id) => waitForDataProbe(getProbe, id),
  waitForBatch: (getBatch, id) => waitForIntegrationBatch(getBatch, id),
  newId: () => crypto.randomUUID(),
  confirm: (_fn, message) => confirmDialog.confirm(message),
});
const assetForms = createAssetForms({
  api,
  assetState: assetBridge.state,
  assetWorkspace: { cancel: () => assetBridge.cancel() },
  assetNews: { activate: async () => {} },
  getState: () => state,
  isBusy: () => workbenchBusy,
  setBusy: value => { workbenchBusy = value; },
  owner: () => workbenchOwner(),
  generation: () => pageGeneration,
  pollObservation: async (record) => record,
  loadWorkspace: () => loadAssetWorkspace(workbenchOwner(), { reload: true }),
  render: () => render(),
  setSuccess: value => { success = value; },
  setError: value => { state.error = value; },
  replaceUrl: url => history.replaceState(null, '', url),
  assetHref: (asset, type, view) => assetHref(asset, type, view),
  readObservation: form => readAssetObservation(form),
  newId: () => crypto.randomUUID(),
  log: safeLog,
});
const automationForms = createAutomationForms({
  api,
  getCatalog: () => catalog,
  isAutomationBusy: () => automationBusy,
  setAutomationBusy: value => { automationBusy = value; },
  closeAutomationForm: () => { automationFormOpen = false; },
  isReportBusy: () => reportWorkflowBusy,
  setReportBusy: value => { reportWorkflowBusy = value; },
  loadCatalog: names => loadCatalog(names),
  render: () => render(),
  setSuccess: value => { success = value; },
  setError: value => { state.error = value; },
  clearMessages: () => { state.error = ''; success = ''; },
  reportOperations,
});

function notice(message, kind = 'error') { return message ? `<div class="notice ${kind}" role="${kind === 'error' ? 'alert' : 'status'}">${e(message)}</div>` : ''; }

function closeConnectionDrawer(workbench, { restoreFocus = true } = {}) {
  const drawer = workbench?.querySelector('[data-connection-drawer]');
  if (!drawer || drawer.hidden) return false;
  connectionDetailOpen = false;
  drawer.hidden = true;
  const selectedCard = workbench.querySelector('[data-connection-select][aria-pressed="true"]');
  selectedCard?.setAttribute('aria-expanded', 'false');
  if (restoreFocus) selectedCard?.focus?.({ preventScroll: true });
  return true;
}

const sendBlockReason = () => qaSendBlockReason({ dossierDraftOpening, state, catalog });
const retryBlockReason = () => qaRetryBlockReason({ dossierDraftOpening, state, catalog });

function composer() {
  const disabled = dossierDraftOpening || state.busy || state.loading || Boolean(state.route.sessionId && !state.detail);
  const taskPending = state.detail && (isRunning(state.detail.status) || state.detail.can_cancel || state.detail.can_recheck_stop || ['pending', 'admission_unknown'].includes(state.detail.delivery?.status));
  const runtimePending = catalog.pending.has('runtime');
  const runtimeReady = !runtimePending && catalog.runtime?.connected === true && catalog.runtime?.credential_configured !== false;
  return `<button type="button" class="button" data-scenario-open>选择研究场景</button>` + renderComposer({ models: catalog.models, model: catalog.runtime?.model, modelEndpoint: catalog.runtime?.connection?.base_url, modelProvider: catalog.runtime?.provider, page: state.route.page, draft: state.draft, attachments: state.attachments, tabbitTabs: state.tabbitTabs, tabbitCandidates, tabbitOpen, tabbitLoading, tabbitIndex, sourceScope: state.sourceScope, researchDepth: state.researchDepth, researchMode: state.researchMode, researchAsOf: state.researchAsOf, specialistBudget: state.specialistBudget, expectedFormats: state.expectedFormats, skills: catalog.capabilities, skillId: state.skillId, disabled, busy: state.busy, stopping: state.stopping, taskPending, detail: state.detail, slashOpen, slashIndex, composerMenu, capability: state.capability, toolIds: state.toolIds, tools: catalog.tools, methods: catalog.capabilities.filter(item => item.kind === 'method'), methodIds: state.methodIds, runtimeReady, runtimePending, omitDraftValue: Boolean(workbench) });
}

function landing() {
  const claw = state.route.page === 'claw';
  if (state.route.page === 'specialist') return `<div class="landing"><div class="greeting"><h1>专业协作</h1><p class="landing-subtitle">按确认预算并行研究，独立复核成果。</p></div>${composer()}</div>`;
  if (claw) return `<div class="landing claw-landing">${state.busy ? '<div class="claw-welcome-pending" role="status">正在连接会话…</div>' : state.error || state.streamError ? '<div class="claw-welcome-pending" aria-hidden="true"></div>' : renderClawWelcome()}<div class="claw-landing-editor">${composer()}</div></div>`;
  return `<div class="landing fingpt-landing"><div class="greeting"><h1>从一个问题，开始研究。</h1><p class="landing-subtitle">读懂资料，比较公司，探索行业。</p></div>${renderResearchRecipes({ busy: state.busy })}${composer()}${renderQuickSkills(catalog.capabilities, { page: state.route.page, category: quickCategory })}</div>`;
}

function qaPage() {
  return renderQAPage({ state, contextExpanded: false, composer, renderResearchAttention });
}

function paintQA() {
  paintQAPage({ root, mount: qaMount, state, catalog, controller, document, render, loadCatalog });
}

function researchPage() {
  if (state.loading) return `<div class="loading-state" role="status">正在读取会话…</div>`;
  if (state.route.sessionId && !state.detail) return `${empty('暂时无法读取这个会话', '检查连接后重试，输入内容仍会保留。')}<button class="button" data-reload-session>重新读取</button>`;
  if (!state.detail) return landing();
  const detail = state.detail;
  const cards = detail.mode === 'claw' ? positionClawAutomationCards(detail,clawActions.draftEdits,clawActions.workspace.busy) : {entries:[],unpositionedDrafts:[],unpositionedRuns:[]};
  const welcomeBlocked = state.busy || state.stopping || Boolean(state.error || state.streamError);
  if (isClawWelcome(detail, { busy: welcomeBlocked, extraEntries: cards.entries }) && !cards.unpositionedDrafts.length && !cards.unpositionedRuns.length) return landing();
  const toolNames = Object.fromEntries((catalog.tools || []).map((tool) => [tool.id, tool.name]).filter(([id, name]) => typeof id === 'string' && typeof name === 'string'));
  const canvas = `<div id="messages" class="messages" aria-label="会话消息">${renderConversation(detail, questionDrafts, { busy: welcomeBlocked || Boolean(cards.unpositionedDrafts.length || cards.unpositionedRuns.length), toolNames, feedback: Object.fromEntries(answerFeedback), copied: copiedTransient, retryAllowed: !retryBlockReason(), extraEntries: cards.entries })}</div>`;
  const sourceLabels = { required: '能力必需', 'user-selected': '用户选择', recommended: '能力推荐', 'model-supplemented': '模型补选' };
  const methodSummary = (detail.methods || []).length ? `<p class="small muted" data-method-adoption>采用方法：${detail.methods.map(item => `${e(item.title || item.method_id)} · ${e(sourceLabels[item.source] || item.source)}`).join('；')}</p>` : '';
  const methodWarning = detail.method_trace_incomplete ? notice('部分推荐或模型补选方法缺少调用证据；本次结果已降级标记 method_trace_incomplete。', 'warning') : '';
  return `<div class="conversation-scroll" data-conversation-scroll="${e(detail.id)}"><header class="session-toolbar" aria-label="会话状态与资料"><div class="session-meta">${detail.model ? `<span>${e(detail.model)}</span>` : ''}</div><div class="button-row">${detail.mode !== 'claw' ? `<button class="button small" data-upgrade ${state.busy || isRunning(detail.status) ? 'disabled' : ''}>升级为 Claw ↗</button>` : ''}<button id="session-context-toggle" class="button small context-toggle" data-toggle-context aria-expanded="false">活动与文件</button></div></header>${notice(state.streamError, 'warning')}${renderCreationArtifacts(detail, state.busy || isRunning(detail.status))}${detail.capability ? `<p class="small muted">所选能力版本：${e(detail.capability.id)} · v${e(detail.capability.version)}（选择记录，不代表每个工具已执行）</p>` : ''}${methodSummary}${methodWarning}${renderResearchAttention(detail)}${renderSpecialistPanel(detail, state.busy || state.stopping)}${packResults(detail)}${canvas}${detail.mode === 'claw' ? (cards.unpositionedDrafts.length || cards.unpositionedRuns.length ? '<p class="muted small">以下日程记录缺少唯一原生调用位置，未推断其回答顺序。</p>' : '') + renderAutomationDrafts(cards.unpositionedDrafts,clawActions.draftEdits,clawActions.workspace.busy) + (cards.unpositionedRuns.length ? renderClawRunCards(cards.unpositionedRuns) : '') : ''}</div><div class="composer-dock">${composer()}</div>`;
}

async function loadDiscoveryTrackingStatus() {
  const generation = ++discoveryTrackingRequestGeneration;
  if (!(globalThis.__RWB_ACCOUNT__ || globalThis.__RWB_USER_ID__)) {
    discoveryTrackingState = {
      status: 'standalone',
      mode: 'standalone',
      httpStatus: null,
      detail: '当前处于单机运行模式（未挂载多用户发现追踪网关）。',
      paused: false,
      checkedAt: '',
      controlPending: false,
      controlError: '',
      controlMessage: '',
      targetUserId: '',
      users: [],
    };
    if (state.route.page === 'settings') render();
    return;
  }
  discoveryTrackingState = { ...discoveryTrackingState, mode: 'loading', controlError: '', controlMessage: '' };
  if (state.route.page === 'settings') render();
  try {
    const data = await api.discoveryTrackingStatus();
    if (generation !== discoveryTrackingRequestGeneration) return;
    discoveryTrackingState = {
      ...discoveryTrackingState,
      status: String(data?.status || (data?.running ? 'running' : data?.enabled === false ? 'disabled' : 'ready')),
      mode: 'multiuser',
      httpStatus: 200,
      detail: String(data?.detail || data?.message || '多用户网关发现追踪状态已连接。'),
      paused: Boolean(data?.paused),
      checkedAt: String(data?.checked_at || ''),
      controlPending: false,
    };
    if (globalThis.__RWB_ACCOUNT__?.role === 'admin' && typeof api.serverUsers === 'function') {
      try {
        const usersResp = await api.serverUsers();
        if (generation === discoveryTrackingRequestGeneration && Array.isArray(usersResp?.items)) {
          const primaryId = usersResp.primary_user_id || null;
          discoveryTrackingState = {
            ...discoveryTrackingState,
            users: usersResp.items.filter((u) => u && u.id && u.id !== primaryId),
          };
        }
      } catch (err) {
        safeLog('discovery_users_read_skipped', { status: err?.status });
      }
    }
  } catch (error) {
    if (generation !== discoveryTrackingRequestGeneration) return;
    if (error?.status === 404) {
      discoveryTrackingState = {
        ...discoveryTrackingState,
        status: 'standalone',
        mode: 'standalone',
        httpStatus: 404,
        detail: '当前处于单机运行模式（未挂载多用户发现追踪网关）。',
        paused: false,
      };
    } else if (error?.status === 401 || error?.status === 403) {
      discoveryTrackingState = {
        ...discoveryTrackingState,
        status: 'restricted',
        mode: 'restricted',
        httpStatus: error.status,
        detail: '需要管理员权限或已认证网关会话以读取发现追踪状态。',
      };
    } else if (error?.status) {
      discoveryTrackingState = {
        ...discoveryTrackingState,
        status: `http_${error.status}`,
        mode: 'error',
        httpStatus: error.status,
        detail: `发现追踪状态查询返回 HTTP ${error.status}。`,
      };
    } else {
      discoveryTrackingState = {
        ...discoveryTrackingState,
        status: 'error',
        mode: 'error',
        httpStatus: null,
        detail: error?.message || '发现追踪状态读取失败。',
      };
    }
  }
  if (generation !== discoveryTrackingRequestGeneration) return;
  if (state.route.page === 'settings') render();
}

async function controlDiscoveryTracking({ action, targetUserId = '' }) {
  discoveryTrackingState = { ...discoveryTrackingState, controlPending: true, controlError: '', controlMessage: '' };
  if (state.route.page === 'settings') render();
  try {
    const body = targetUserId ? { action, target_user_id: targetUserId } : { action };
    const res = await api.controlDiscoveryTracking(body);
    discoveryTrackingState = {
      ...discoveryTrackingState,
      ...(targetUserId ? {} : { status: String(res?.status || discoveryTrackingState.status), paused: Boolean(res?.paused) }),
      checkedAt: String(res?.checked_at || new Date().toISOString()),
      controlPending: false,
      controlError: '',
      controlMessage: action === 'pause' ? '已暂停目标账号发现追踪。' : action === 'resume' ? '已恢复目标账号发现追踪。' : `已刷新托管控制状态（${res?.status || 'ok'}）。`,
    };
  } catch (error) {
    safeLog('discovery_tracking_control_failed', { status: error?.status });
    discoveryTrackingState = {
      ...discoveryTrackingState,
      controlPending: false,
      controlError: error?.message || '发现追踪控制操作失败。',
      controlMessage: '',
    };
  }
  if (state.route.page === 'settings') render();
}

async function refreshRuntimeDiagnostics() {
  if (runtimeRefreshState.pending) return;
  runtimeRefreshState = { ...runtimeRefreshState, pending: true, error: '', errorCode: '', errorStatus: null };
  if (state.route.page === 'settings') render();
  try {
    const res = await api.refreshRuntime();
    if (res?.runtime && typeof res.runtime === 'object') {
      catalog.runtime = res.runtime;
      delete catalog.errors.runtime;
      delete catalog.errorDetails.runtime;
    }
    runtimeRefreshState = {
      pending: false,
      refreshedAt: String(res?.refreshed_at || new Date().toISOString()),
      error: '',
      errorCode: '',
      errorStatus: null,
    };
  } catch (error) {
    safeLog('runtime_refresh_failed', { status: error?.status });
    runtimeRefreshState = {
      ...runtimeRefreshState,
      pending: false,
      error: error?.message || '刷新运行时诊断失败。',
      errorCode: error?.code || '',
      errorStatus: error?.status ?? null,
    };
  }
  if (state.route.page === 'settings') render();
}

async function syncAppearanceFromServer() {
  if (typeof api.getAppearance !== 'function') return;
  const generation = ++appearanceRequestGeneration;
  try {
    const data = await api.getAppearance();
    if (generation !== appearanceRequestGeneration) return;
    if (data?.customized === true && data?.preferences && typeof data.preferences === 'object') {
      globalThis.window?.ResearchWebTheme?.applyPreferences?.(data.preferences, { persist: true, silent: false });
    }
    appearanceSyncState = { status: 'synced', message: '已同步当前账号外观偏好' };
  } catch (error) {
    if (generation !== appearanceRequestGeneration) return;
    safeLog('appearance_sync_failed', { status: error?.status });
    appearanceSyncState = { status: 'local', message: '当前仅保存在本机' };
  }
  if (state.route.page === 'settings') render();
}

async function saveAppearancePreferences(payload) {
  const generation = ++appearanceRequestGeneration;
  appearanceSyncState = { status: 'saving', message: '正在同步外观偏好…' };
  if (state.route.page === 'settings') render();
  try {
    await api.updateAppearance(payload);
    if (generation === appearanceRequestGeneration) {
      appearanceSyncState = { status: 'synced', message: '已同步当前账号外观偏好' };
      if (state.route.page === 'settings') render();
    }
    return { ok: true };
  } catch (error) {
    safeLog('appearance_save_failed', { status: error?.status });
    if (generation === appearanceRequestGeneration) {
      appearanceSyncState = { status: 'local', message: '当前仅保存在本机' };
      if (state.route.page === 'settings') render();
    }
    return { ok: false, error: error?.message || '' };
  }
}

async function loadSettingsDeliveryChannels() {
  const generation = ++deliveryChannelsRequestGeneration;
  deliveryChannelsSettingsState = { ...deliveryChannelsSettingsState, loading: true, error: '', errorStatus: null, errorCode: '' };
  if (state.route.page === 'settings') render();
  try {
    const res = await api.deliveryChannels();
    if (generation !== deliveryChannelsRequestGeneration) return;
    const items = Array.isArray(res?.items) ? res.items : [];
    catalog.deliveryChannels = items;
    deliveryChannelsSettingsState = { items, loading: false, saving: false, error: '', errorStatus: null, errorCode: '' };
  } catch (error) {
    if (generation !== deliveryChannelsRequestGeneration) return;
    deliveryChannelsSettingsState = {
      items: [],
      loading: false,
      saving: false,
      error: error?.message || '读取交付渠道失败。',
      errorStatus: error?.status ?? null,
      errorCode: error?.code || '',
    };
  }
  if (generation !== deliveryChannelsRequestGeneration) return;
  if (state.route.page === 'settings') render();
}

async function saveSettingsDeliveryChannel(payload) {
  const generation = ++deliveryChannelsRequestGeneration;
  deliveryChannelsSettingsState = { ...deliveryChannelsSettingsState, saving: true };
  if (state.route.page === 'settings') render();
  try {
    await api.saveDeliveryChannel(payload);
    if (generation !== deliveryChannelsRequestGeneration) return { ok: true };
    await loadSettingsDeliveryChannels();
    return { ok: true };
  } catch (error) {
    if (generation === deliveryChannelsRequestGeneration) {
      deliveryChannelsSettingsState = {
        ...deliveryChannelsSettingsState,
        saving: false,
      };
      if (state.route.page === 'settings') render();
    }
    return { ok: false, error: error?.message || '保存交付渠道失败。' };
  }
}

async function deleteSettingsDeliveryChannel(channelId) {
  const generation = ++deliveryChannelsRequestGeneration;
  deliveryChannelsSettingsState = { ...deliveryChannelsSettingsState, saving: true };
  if (state.route.page === 'settings') render();
  try {
    const data = await api.deleteDeliveryChannel(channelId, crypto.randomUUID());
    if (generation !== deliveryChannelsRequestGeneration) return { ok: true, data };
    await loadSettingsDeliveryChannels();
    return { ok: true, data };
  } catch (error) {
    if (generation === deliveryChannelsRequestGeneration) {
      deliveryChannelsSettingsState = { ...deliveryChannelsSettingsState, saving: false };
      if (error?.status === 404 || error?.code === 'delivery_channel_not_found') {
        await loadSettingsDeliveryChannels();
      } else if (state.route.page === 'settings') {
        render();
      }
    }
    return {
      ok: false,
      error: error?.message || '删除外发渠道失败。',
      status: error?.status ?? null,
      code: error?.code || '',
    };
  }
}

async function testSettingsDeliveryChannel(channelId) {
  try {
    const data = await api.testDeliveryChannel(channelId, crypto.randomUUID());
    return { ok: true, data };
  } catch (error) {
    safeLog('delivery_channel_test_failed', { status: error?.status });
    return {
      ok: false,
      error: error?.message || '投递渠道测试发送失败。',
      status: error?.status ?? null,
      code: error?.code || '',
    };
  }
}

async function loadSettingsChartPreferences() {
  const generation = ++chartPreferencesRequestGeneration;
  chartPreferencesState = { ...chartPreferencesState, loading: true, error: '' };
  if (state.route.page === 'settings') render();
  try {
    const data = await api.assetChartPreferences();
    if (generation !== chartPreferencesRequestGeneration) return;
    chartPreferencesState = { data, loading: false, saving: false, error: '' };
  } catch (error) {
    if (generation !== chartPreferencesRequestGeneration) return;
    chartPreferencesState = {
      data: chartPreferencesState.data,
      loading: false,
      saving: false,
      error: error?.message || '读取资产图表默认偏好失败。',
    };
  }
  if (generation !== chartPreferencesRequestGeneration) return;
  if (state.route.page === 'settings') render();
}

async function saveSettingsChartPreferences(payload) {
  const generation = ++chartPreferencesRequestGeneration;
  chartPreferencesState = { ...chartPreferencesState, saving: true, error: '' };
  if (state.route.page === 'settings') render();
  try {
    const cleanBody = {
      panels: Array.isArray(payload?.panels) ? payload.panels : [],
      favorites: Array.isArray(payload?.favorites) ? payload.favorites : [],
      indicator_settings: payload?.indicator_settings || {},
      chip_settings: payload?.chip_settings || {},
    };
    const data = await api.saveAssetChartPreferences(cleanBody);
    if (generation === chartPreferencesRequestGeneration) {
      chartPreferencesState = { data, loading: false, saving: false, error: '' };
      if (state.route.page === 'settings') render();
    }
    return { ok: true };
  } catch (error) {
    if (generation === chartPreferencesRequestGeneration) {
      chartPreferencesState = {
        ...chartPreferencesState,
        saving: false,
        error: error?.message || '保存资产图表默认偏好失败。',
      };
      if (state.route.page === 'settings') render();
    }
    return { ok: false, error: error?.message || '保存资产图表默认偏好失败。' };
  }
}

function buildSettingsModel() {
  const section = currentSettingsSection();
  const busy = state.busy || connectionProbeBusy || localIntegrationProbeBusy || Boolean(localVerificationTarget);
  const selectedId = currentSettingsConnectionId();
  const effectiveConnectionConfiguration = selectedId && sourceAuthCheckOverrides[selectedId] && !selectedConnectionConfiguration?.authorization_check
    ? { ...(selectedConnectionConfiguration || {}), authorization_check: sourceAuthCheckOverrides[selectedId] }
    : selectedConnectionConfiguration;
  return {
    section,
    sections: settingsSections,
    account: globalThis.__RWB_ACCOUNT__ || null,
    busy,
    appearanceFields,
    appearanceSync: appearanceSyncState,
    onUpdateAppearance: saveAppearancePreferences,
    runtime: catalog.runtime,
    runtimeLabel: runtimeLabel(catalog),
    runtimeError: catalog.errors?.runtime || '',
    runtimeErrorCode: catalog.errorDetails?.runtime?.code || '',
    runtimeErrorStatus: catalog.errorDetails?.runtime?.status ?? null,
    runtimeRefreshedAt: runtimeRefreshState.refreshedAt,
    runtimeRefreshPending: runtimeRefreshState.pending,
    runtimeRefreshError: runtimeRefreshState.error,
    runtimeRefreshErrorCode: runtimeRefreshState.errorCode,
    runtimeRefreshErrorStatus: runtimeRefreshState.errorStatus,
    onRefreshRuntime: () => void refreshRuntimeDiagnostics(),
    tabbit: catalog.tabbit,
    tabbitError: catalog.errors?.tabbit || '',
    tabbitErrorCode: catalog.errorDetails?.tabbit?.code || '',
    tabbitErrorStatus: catalog.errorDetails?.tabbit?.status ?? null,
    localCategory,
    localIntegrations: section === 'local' ? catalog.localIntegrations : null,
    localVerificationTarget: section === 'local' ? localVerificationTarget : '',
    onToggleOfficeAutoConsent: (currentlyEnabled) => {
      void officeAutoConsent.apply({
        requested: 'all',
        currentlyEnabled: Boolean(currentlyEnabled),
        confirmed: 'true',
      });
    },
    connections: section === 'data' || section === 'knowledge' ? catalog.connections : null,
    selectedConnectionId: section === 'data' || section === 'knowledge' ? selectedId : '',
    connectionDetailOpen: section === 'data' || section === 'knowledge' ? connectionDetailOpen : false,
    selectedConnectionConfiguration: section === 'data' || section === 'knowledge' ? effectiveConnectionConfiguration : null,
    onToggleConnectionConsent: (sourceId, currentlyEnabled) => {
      void sourceConnections.setConsent({ sourceId, currentlyEnabled, skipConfirm: true });
    },
    onSaveConnectionSilent: async (sourceId, configPayload) => {
      try {
        await api.saveSourceConfiguration(sourceId, configPayload);
        const safeValues = configPayload && typeof configPayload === 'object'
          ? Object.fromEntries(
              Object.entries(configPayload).filter(([k]) => !/secret|token|password|api_key|key/i.test(k)),
            )
          : {};
        connectionConfigurationCache[sourceId] = {
          ...(connectionConfigurationCache[sourceId] || selectedConnectionConfiguration || {}),
          ...safeValues,
        };
        if (state.route.connectionId === sourceId) {
          selectedConnectionConfiguration = connectionConfigurationCache[sourceId];
        }
        render();
      } catch (error) {
        safeLog('connection_silent_save_failed', { source_id: sourceId, status: error?.status });
      }
    },
    onRemoveConnection: (sourceId) => {
      delete sourceAuthCheckOverrides[sourceId];
      delete connectionConfigurationCache[sourceId];
      void sourceConnections.remove(sourceId, { skipConfirm: true });
    },
    connectionsHtml: section === 'data' ? renderConnectionCenter({
      connections: catalog.connections,
      selectedId,
      configuration: effectiveConnectionConfiguration,
      migrationOpen,
      detailOpen: connectionDetailOpen,
      scope: 'data',
      busy,
    }) : '',
    localIntegrationsHtml: section === 'local' ? renderLocalIntegrationConsole(catalog.localIntegrations, {
      busy,
      verificationTarget: localVerificationTarget,
      category: localCategory,
      officeConsentConfirmation,
      integrationSummary: catalog.localIntegrations?.integration_status?.summary,
    }) : '',
    hotHtml: section === 'hot' ? renderHotWorkspace(hotController.state, { settings: true }) : '',
    hotState: section === 'hot' ? {
      status: hotController.state.status,
      config: hotController.state.config,
      loading: hotController.state.loading,
      busy: hotController.state.busy,
      error: hotController.state.error,
      message: hotController.state.message,
      pending: hotController.state.pending,
    } : null,
    discoveryTracking: discoveryTrackingState,
    onRefreshDiscoveryTracking: () => void loadDiscoveryTrackingStatus(),
    onControlDiscoveryTracking: controlDiscoveryTracking,
    deliveryChannels: deliveryChannelsSettingsState,
    onSaveDeliveryChannel: saveSettingsDeliveryChannel,
    onDeleteDeliveryChannel: deleteSettingsDeliveryChannel,
    onTestDeliveryChannel: testSettingsDeliveryChannel,
    chartPreferences: chartPreferencesState,
    onSaveChartPreferences: saveSettingsChartPreferences,
    operationsProps: section === 'operations' ? getPhase3Builders().buildOperationsModel('operations') : null,
    progressProps: section === 'progress' ? getPhase3Builders().buildProgressModel() : null,
    onMountPluginHost: () => { pluginWorkspace.sync(); },
  };
}

function settingsPage() {
  const section = currentSettingsSection();
  const selectedId = currentSettingsConnectionId();
  const effectiveConnectionConfiguration = selectedId && sourceAuthCheckOverrides[selectedId] && !selectedConnectionConfiguration?.authorization_check
    ? { ...(selectedConnectionConfiguration || {}), authorization_check: sourceAuthCheckOverrides[selectedId] }
    : selectedConnectionConfiguration;
  return renderSettingsPage({
    reactAppearance: Boolean(workbench),
    account: globalThis.__RWB_ACCOUNT__,
    route: state.route,
    runtime: catalog.runtime,
    runtimeError: catalog.errors?.runtime || '',
    tabbit: catalog.tabbit,
    tabbitError: catalog.errors?.tabbit || '',
    models: catalog.models,
    runtimeLabel: runtimeLabel(catalog),
    busy: state.busy || connectionProbeBusy || localIntegrationProbeBusy || Boolean(localVerificationTarget),
    modelFailures: catalog.modelFailures,
    connections: catalog.connections,
    localIntegrations: catalog.localIntegrations,
    integrations: catalog.integrations,
    localVerificationTarget,
    localCategory,
    officeConsentConfirmation,
    selectedConfiguration: effectiveConnectionConfiguration,
    migrationOpen,
    connectionDetailOpen,
    hash: location.hash,
    hotHTML: renderHotWorkspace(hotController.state,{settings:true}),
  });
}

function currentSettingsSection() {
  return resolveSettingsSection(state.route, catalog.connections.sources, globalThis.__RWB_ACCOUNT__);
}

function currentSettingsConnectionId() {
  return settingsConnectionId(location.hash, catalog.connections.sources, currentSettingsSection());
}

function isActiveDataConnection(sourceId) {
  return Boolean(sourceId) && state.route.page === 'settings' && currentSettingsSection() === 'data' && currentSettingsConnectionId() === sourceId;
}

function invalidateConnectionConfigurationRequests() {
  connectionConfigRequestGeneration += 1;
}

function mainPage() {
  if (state.route.page === 'research-bots') return researchBots.render();
  const historicalResearch = eventResearch.render();
  if (historicalResearch) return historicalResearch;
  if (state.route.page === 'reports') return renderReportWorkspace({ items: catalog.reportWorkflows, detail: reportWorkflowDetail, route: state.route, allowed: reportWorkflowsAllowed, loading: reportPageLoading, error: reportPageError, busy: reportWorkflowBusy });
  if (isDossierRoute(state.route)) return renderDossiers(dossierController.state);
  if (state.route.page === 'market') return renderMarketWorkspace(marketController, state.route);
  if (state.route.page === 'account') return renderAccountProfile(globalThis.__RWB_ACCOUNT__);
  if (state.route.page === 'claw') return clawActions.mainPage();
  if (state.route.page === 'qa') return qaPage();
  if (state.route.page === 'specialist') return researchPage();
  if (state.route.page === 'fingpt') return isNativeFinGPTEntry(state.route) ? renderFinGPT() : state.route.clawView === 'projects' ? clawActions.mainPage() : researchPage();
  if (state.route.page === 'settings') return settingsPage();
  if (isDataWorkspaceRoute(state.route)) return workbenchPage();
  if (state.route.page === 'frameworks') return renderFrameworks({ slug: state.route.frameworkSlug, anchor: state.route.frameworkTab, catalog: frameworkState.catalog, data: frameworkState.data, status: frameworkState.status, error: frameworkState.error, bot: { ...frameworkBot, bridgeReady: frameworkEmbedBridge.ready(state.route.frameworkSlug, frameworkState.data?.snapshot?.revision) } });
  if (state.route.page === 'operations') return operationsPage();
  if (state.route.page === 'intel') return state.route.intelTab === 'discovery' ? renderDiscovery(discoveryController.state) : state.route.intelTab === 'hot' ? renderHotWorkspace(hotController.state) : renderIntel(intelController.state);
  if (state.route.page === 'aihot') return renderAihot(aihotController.state);
  if (state.route.page === 'progress') return progress.render();
  if (state.route.page === 'history') return renderQAHistory(state.route, visibleSessions(state.route.historyView === 'deleted' ? catalog.deletedSessions : catalog.sessions), historyFilter, qaActive(), renderHistory);
  return capabilityPage();
}

async function loadReportPage(ticket = pageGeneration) {
  const generation = ++reportReadGeneration;
  const projectId = state.route.reportProjectId;
  if (state.route.page !== 'reports' || !reportWorkflowsAllowed || state.route.reportInvalid) {
    reportWorkflowDetail = null; reportPageLoading = false; reportPageError = ''; return;
  }
  reportPageLoading = true; reportPageError = '';
  if (reportWorkflowDetail?.id !== projectId) reportWorkflowDetail = null;
  render();
  try {
    await loadCatalog(['reportWorkflows']);
    const detail = projectId ? await api.reportWorkflow(projectId) : null;
    if (ticket !== pageGeneration || generation !== reportReadGeneration || state.route.page !== 'reports' || state.route.reportProjectId !== projectId) return;
    reportWorkflowDetail = detail;
    reportPageError = catalog.errors.reportWorkflows || '';
  } catch (error) {
    if (ticket === pageGeneration && generation === reportReadGeneration) reportPageError = error.message || '报告项目读取失败。';
    safeLog('report_workspace_read_failed', { code: error.code || 'request_failed' });
  } finally {
    if (ticket === pageGeneration && generation === reportReadGeneration) { reportPageLoading = false; render(); }
  }
}

function workbenchPage() {
  if(state.route.section==='hot')return renderHotWorkspace(hotController.state);
  return renderWorkbench({ section: state.route.section || 'assets', catalog: catalog.dataCatalog, queries: workbenchQueries, queryDraft: state.route.section === 'indexes' ? { index_data: workbenchDrafts.get('index_data'), market_bars: workbenchDrafts.get('market_bars') } : workbenchDrafts.get(state.route.section), busy: workbenchBusy, assetState: { ...assetBridge.state, route: state.route, chart: assetBridge.assetChart.getState() }, etfState });
}

function operationsPage() {
  return renderOperations(operationsData, operationsRange);
}

function capabilityPage() {
  return renderCapabilityPage({
    cap: capabilityState, catalog, messages: notice(capabilityState.error) + notice(capabilityState.success, 'success'),
    conversationBusy: state.busy, workspaceBusy: reportWorkflowBusy || automationBusy,
    running: catalog.sessions.some(session => isRunning(session.status)), automationFormOpen,
    mcpMarketplace: mcpController.state, currentSessionId: researchDraftRoute.sessionId,
  });
}

function buildSidebarModel() {
  const specialist = state.route.page === 'specialist';
  const qaSessions = ['qa', 'specialist'].includes(state.route.page)
    ? catalog.sessions.filter(specialist ? isSpecialistSession : isQASession)
    : [];
  return {
    ...sidebarModel({
      route: state.route,
      sessions: catalog.sessions,
      qaSessions,
      workspaces: catalog.workspaces,
      selectedWorkspace,
      collapsed: sidebarCollapsed,
      mobileOpen: sidebarOpen,
      detail: state.detail,
      navigation: conversationNavigation.state(state.route.page),
      openMenuId: sessionActions.sessionMenu?.id,
      canManageNews: aihotController.state.canManage !== false,
      settingsSection: state.route.page === 'settings' ? currentSettingsSection() : '',
      account: globalThis.__RWB_ACCOUNT__,
      nativeFinGPTEntry: isNativeFinGPTEntry(state.route),
    }),
    onWorkspaceChange: (value) => {
      selectedWorkspace = value;
      queueMicrotask(() => render());
    },
  };
}

function sidebar() {
  if (isNativeFinGPTEntry(state.route)) return '';
  if (['qa', 'specialist'].includes(state.route.page)) {
    const specialist = state.route.page === 'specialist';
    const title = specialist ? '专业协作' : 'FinGPT';
    const sessions = catalog.sessions.filter(specialist ? isSpecialistSession : isQASession);
    const selected = state.route.sessionId;
    return `<aside id="module-secondary-navigation" class="sidebar secondary-sidebar module-sidebar ${sidebarCollapsed ? 'collapsed' : ''} ${sidebarOpen ? 'mobile-open' : ''}" aria-label="${title}历史" ${sidebarCollapsed && !sidebarOpen ? 'inert aria-hidden="true"' : ''}><header class="sidebar-top"><h2>${title}</h2><button type="button" class="icon-button sidebar-collapse" data-collapse-sidebar aria-label="收起二级导航">${icon('sidebar')}</button></header><nav class="module-links qa-history"><a href="#/${state.route.page}">新建研究</a>${sessions.map(item => `<a href="${sessionHash(item)}"${selected === item.id ? ' aria-current="page"' : ''}>${e(item.title || '未命名研究')}</a>`).join('') || '<p class="small muted">暂无历史研究</p>'}</nav></aside>`;
  }
  if (!['fingpt','claw'].includes(state.route.page)) return renderModuleSidebar({ route: state.route, collapsed: sidebarCollapsed, mobileOpen: sidebarOpen, canManageNews: aihotController.state.canManage !== false, settingsSection: state.route.page === 'settings' ? currentSettingsSection() : '' });
  return renderSidebar({ page: state.route.page, clawView: state.route.clawView, sessionId: state.route.sessionId, sessions: catalog.sessions, workspaces: catalog.workspaces, selectedWorkspace, collapsed: sidebarCollapsed, mobileOpen: sidebarOpen, detail: state.detail, clawSidebarView, projects: clawActions.workspace.projects, navigation: conversationNavigation.state(state.route.page), openMenuId: sessionActions.sessionMenu?.id });
}

function closeGlobalSearch() {
  searchOpen = false; globalSearch = ''; nativeSessionSearch.close(); render();
  document.querySelector(window.matchMedia('(max-width: 1050px)').matches ? '.topbar .menu-toggle' : '.primary-rail .search-trigger')?.focus({ preventScroll: true });
}

function closeProjectEditor() {
  const nav = conversationNavigation.state(state.route.page);
  if (!nav?.editor || nav.busy) return;
  const id = nav.editor.id; nav.editor = null; render();
  const trigger = id ? [...root.querySelectorAll('[data-nav-project-menu]')].find(node => node.dataset.navProjectMenu === id) : root.querySelector('[data-nav-project-create]');
  trigger?.focus({ preventScroll: true });
}

function contextPanelOptions() {
  return {
    detail: state.detail,
    selectedTab: contextTab,
    researchStage,
    mobileOpen: contextOpen,
    selectedPreview,
    busy: state.busy,
    workflow: state.detail?.capability ? workflowVersions.get(`${state.detail.capability.id}:${state.detail.capability.version}`) : null,
  };
}

function contextPanel() {
  return renderContextPanel(contextPanelOptions());
}

let composingInput = null;
let renderAfterComposition = false;

function searchableCapabilityList() {
  return [...catalog.capabilities, ...catalog.tools.map(item => ({ ...item, kind: 'tool' })), ...catalog.reportWorkflows.map(item => ({ ...item, kind: 'report-workflow' })), ...(catalog.dataCatalog.capabilities || []).map(item => ({ ...item, kind: 'data' }))];
}

function openSessionOverlayDialog(kind, sessionId) {
  const list = kind === 'purge' ? catalog.deletedSessions : catalog.sessions;
  const session = list.find(item => item.id === sessionId);
  if (!session) return;
  sessionActions.sessionMenu = null;
  if (kind === 'rename') reactOverlays.rename = { sessionId: session.id, title: session.title || '', busy: false, error: '' };
  else if (kind === 'delete') reactOverlays.del = { sessionId: session.id, sessionTitle: session.title || '未命名会话', busy: false, error: '' };
  else if (kind === 'purge') reactOverlays.purge = { sessionId: session.id, sessionTitle: session.title || '未命名会话', busy: false, error: '' };
  render();
}

let phase3Builders = null;
function getPhase3Builders() {
  if (!phase3Builders) {
    phase3Builders = createPhase3ModelBuilders({
      root, document, window, location, history, api, controller, state, catalog,
      getPageGeneration: () => pageGeneration, getSuccess: () => success, setSuccess: (v) => { success = v; },
      getHistoryFilter: () => historyFilter, setHistoryFilter: (v) => { historyFilter = v; },
      getWorkbenchBusy: () => workbenchBusy, setWorkbenchBusy: (v) => { workbenchBusy = v; },
      getWorkbenchQueries: () => workbenchQueries, setWorkbenchQueries: (v) => { workbenchQueries = v; },
      workbenchDrafts, workbenchOwner, etfState,
      getFrameworkState: () => frameworkState, getFrameworkBot: () => frameworkBot, setFrameworkBot: (v) => { frameworkBot = v; },
      getCloseFrameworkStream: () => closeFrameworkStream, setCloseFrameworkStream: (v) => { closeFrameworkStream = v; },
      frameworkEmbedBridge, bindFrameworkIframe, loadFrameworkPage, sendFrameworkQuestion, verifyFrameworkQuestion,
      getAutomationFormOpen: () => automationFormOpen, setAutomationFormOpen: (v) => { automationFormOpen = v; },
      getAutomationBusy: () => automationBusy,
      getOperationsRange: () => operationsRange, setOperationsRange: (v) => { operationsRange = v; }, operationsData, loadOperations,
      getReportWorkflowDetail: () => reportWorkflowDetail, getReportPageLoading: () => reportPageLoading,
      getReportPageError: () => reportPageError, getReportWorkflowBusy: () => reportWorkflowBusy,
      reportWorkflowsAllowed, loadReportPage, reportOperations,
      qaActive, visibleSessions, isDossierRoute, render, showRoute, loadCatalog, loadWorkbench, closeProjectEditor, safeLog,
      intelController, discoveryController, hotController, dossierController, eventLabController, strategyController,
      aihotController, capabilityController, capabilityActions, mcpController, automationForms, researchBots,
      clawActions, progress, pluginWorkspace, sessionActions, conversationNavigation, scenarioController,
      reactOverlays, openSessionOverlayDialog,
    });
  }
  return phase3Builders;
}

function render() {
  if (composingInput?.isConnected !== false && composingInput) { renderAfterComposition = true; return; }
  accountWorkspace.captureFocus();
  if (!document.hidden && state.route.sessionId === state.detail?.id) conversationNavigation.markSeen(state.detail);
  // Keep the user's own dirty DOM form through unrelated catalog renders.
  // Secrets never enter application state or a server-provided refill.
  const modelForm = root.querySelector('#settings-form[data-dirty]:not(.mp-form)');
  const dirtyHotForms = [...root.querySelectorAll('[data-hot-form][data-hot-dirty]')].filter(item => !item.closest?.('[data-rwb-react-intel]'));
  const documentForm = workbench ? null : root.querySelector('#document-edit-form');
  const assetPage = root.querySelector('[data-asset-identity]');
  const overlayAssetRoute =
    isSettingsOverlayRoute(state.route, Boolean(globalThis.__RWB_ACCOUNT__)) &&
    isAssetOverlayBackground(settingsOverlay.backgroundRoute)
      ? settingsOverlay.backgroundRoute
      : null;
  const effectiveAssetRoute = overlayAssetRoute || state.route;
  const resolvedAssetSymbol = normalizeAssetSymbol(
    effectiveAssetRoute.asset || assetBridge.assetDataHub.state.symbol || '',
  );
  const resolvedAssetType = detectAssetType(resolvedAssetSymbol, effectiveAssetRoute.assetType || 'stock');
  const assetIdentity = `${resolvedAssetType}:${resolvedAssetSymbol}`;
  const keepAssetChartAlive = Boolean(
    (isAssetPage() || overlayAssetRoute) && assetPage?.dataset.assetIdentity === assetIdentity,
  );
  const assetMetricsOpen = keepAssetChartAlive && assetPage.querySelector('.asset-wind-metrics')?.classList.contains('is-open');
  const assetDetails = keepAssetChartAlive ? ['.asset-list-drawer', '.asset-personal-details', '.asset-source-summary', '.asset-identity-switch', '.asset-research-menu'].map(selector => [selector, assetPage.querySelector(selector)?.open]) : [];
  const active = document.activeElement; const focusId = active?.id;
  const focusFromOverlay = Boolean(active?.closest?.('[data-rwb-react-overlays]'));
  const scenarioNumberFocus = !workbench && active?.tagName === 'INPUT' && active.type === 'number' && active.closest?.('.scenario-panel') ? active : null;
  const modelPanelFocus = modelSettingsPanel?.element.contains(active) ? {node:active,action:active.dataset?.mpAction,profile:active.dataset?.profile} : null;
  const activeQuestion = active?.closest?.('[data-question-form]');
  const questionFocus = activeQuestion ? { session: activeQuestion.dataset.qSession, id: activeQuestion.dataset.questionForm, index: activeQuestion.dataset.qIndex, legend: active.matches('legend'), name: active.name, value: active.value } : null;
  const focusedSearchResult = active?.dataset?.globalResultKey;
  const disclosureScope = { querySelectorAll: (sel) => [...root.querySelectorAll(sel)].filter((el) => !inReactPhase3OwnedDom(el)) };
  disclosureState.capture(disclosureScope, active);
  const selection = active && ['TEXTAREA', 'INPUT'].includes(active.tagName) && active.type !== 'password' ? { start: active.selectionStart, end: active.selectionEnd } : null;
  const mainScroll = document.querySelector('#main')?.scrollTop || 0;
  const scenarioBody = workbench ? null : root.querySelector('.scenario-panel .d-drawer-body');
  const scenarioScroll = { view: scenarioBody?.dataset?.scenarioView, top: scenarioBody?.scrollTop || 0 };
  const aihotArchiveScroll = root.querySelector('.aihot-archive-scroll')?.scrollTop || 0;
  const conversationScroller = root.querySelector('[data-conversation-scroll]');
  if (conversationScroller) conversationScrollPositions.set(conversationScroller.dataset.conversationScroll, conversationScroller.scrollTop);
  const navigationList = root.querySelector('.nav-scroll');
  const renderedMode = root.querySelector('[data-nav-mode]')?.dataset.navMode;
  if (navigationList?.clientHeight > 0 && conversationNavigation.state(renderedMode)) conversationNavigation.state(renderedMode).scrollTop = navigationList.scrollTop;
  const research = ['fingpt', 'claw', 'qa', 'specialist'].includes(state.route.page);
  const hasContext = research && Boolean(state.detail) && !contextCollapsed;
  const searchableCapabilities = searchableCapabilityList();
  const visibleErrors = Object.entries(catalog.errors).filter(([name]) => {
    if (name === 'artifacts') return false;
    if (name === 'assetWorkspace') return state.route.page === 'assets' && state.route.section === 'assets';
    if (name === 'etfPaper') return eventResearch.showsEtfErrors();
    if (name === 'deliveryChannels' && state.route.page === 'settings') return false;
    if (name === 'workbenchQueries') return isDataWorkspaceRoute(state.route) && !['assets', 'etf-paper'].includes(state.route.section);
    return true;
  });
  assetBridge.disposeBeforePaint(keepAssetChartAlive);
  marketController.paint(state.route.page, () => {
    const className = ['app-shell', state.route.page === 'claw' && 'claw-shell', !hasContext && 'wide-page',
      sidebarCollapsed ? 'sidebar-collapsed' : 'has-secondary', sidebarOpen && 'navigation-open',
      hasContext && 'context-open'].filter(Boolean).join(' ');
    const rail = {
      route: nativeFinGPT() && state.route.page === 'fingpt' ? { ...state.route, page: 'qa' } : state.route,
      account: globalThis.__RWB_ACCOUNT__, runtime: catalog.runtime, qaEnabled: qaActive(),
    };
    const noticesHtml = notice(state.error) + visibleErrors.map(([name, error]) => notice(`${catalogLabel(name)}：${error}`)).join('')
      + notice(success, 'success');
    const preserveFinGPT = isNativeFinGPTEntry(state.route);
    const isSettingsPage = Boolean(
      workbench && (state.route.page === 'settings' || (state.route.page === 'account' && globalThis.__RWB_ACCOUNT__)),
    );
    const isReactFinGPTPage = Boolean(
      workbench &&
        !preserveFinGPT &&
        ((state.route.page === 'fingpt' && state.route.clawView !== 'projects') ||
          state.route.page === 'qa' ||
          state.route.page === 'specialist' ||
          (state.route.page === 'claw' && (!state.route.clawView || state.route.clawView === 'sessions'))),
    );
    const isReactMarketPage = Boolean(workbench && state.route.page === 'market');
    const isReactAssetPage = Boolean(
      workbench &&
        !isDossierRoute(state.route) &&
        (state.route.page === 'assets' ||
          (state.route.page === 'workbench' && ['assets', 'indexes', 'funds', 'bonds'].includes(state.route.section))),
    );
    const isReactIntelPage = Boolean(
      workbench &&
        (state.route.page === 'intel' ||
          state.route.page === 'aihot' ||
          isDossierRoute(state.route) ||
          (isDataWorkspaceRoute(state.route) && ['hot', 'market', 'industry', 'documents'].includes(state.route.section))),
    );
    const isReactSimulationPage = Boolean(
      workbench &&
        (state.route.page === 'frameworks' ||
          state.route.page === 'simulation' ||
          (isDataWorkspaceRoute(state.route) && state.route.section === 'etf-paper')),
    );
    const isReactSkillsPage = Boolean(workbench && state.route.page === 'skills');
    const isReactReportsPage = Boolean(workbench && state.route.page === 'reports');
    const isClawViewsPage = Boolean(
      workbench &&
        ((state.route.page === 'fingpt' && state.route.clawView === 'projects') ||
          (state.route.page === 'claw' && ['projects', 'plans', 'skills'].includes(state.route.clawView))),
    );
    const isReactOperationsPage = Boolean(
      workbench && (state.route.page === 'operations' || state.route.page === 'research-bots' || isClawViewsPage),
    );
    const isReactProgressPage = Boolean(workbench && state.route.page === 'progress');
    const isReactAccountHistoryPage = Boolean(workbench && state.route.page === 'history');
    const isReactManaged =
      isSettingsPage ||
      isReactFinGPTPage ||
      isReactMarketPage ||
      isReactAssetPage ||
      isReactIntelPage ||
      isReactSimulationPage ||
      isReactSkillsPage ||
      isReactReportsPage ||
      isReactOperationsPage ||
      isReactProgressPage ||
      isReactAccountHistoryPage;
    const page = isReactManaged ? '' : noticesHtml + mainPage();
    const overlays = workbench ? '' : sessionActions.overlaysHtml() + renderScenarioPanel(scenarioController.state);
    const accountNamespace = String(globalThis.__RWB_USER_ID__ || state.account?.id || 'single-user');
    const notices = isReactManaged
      ? workspaceNoticesModel({
          error: state.error,
          visibleErrors,
          success: '',
          labelFor: catalogLabel,
        })
      : [];
    if (workbench) {
      if (success && success !== lastToastedSuccess) {
        toastController.show(success, { tone: 'success', dedupeKey: 'app-success' });
      }
      lastToastedSuccess = success || '';
      if (copiedTransient && copiedTransient !== lastToastedCopy) {
        toastController.show('已复制到剪贴板', { tone: 'success', duration: 2200, dedupeKey: 'app-copy' });
      }
      lastToastedCopy = copiedTransient || '';
    }
    if (workbench) {
      workbench.paint({
        className,
        topbar: buildTopbarModel(),
        rail: primaryRailModel(rail),
        sidebar: buildSidebarModel(),
        page,
        context: hasContext || contextOpen ? contextPanelModel(contextPanelOptions()) : null,
        backdropOpen: Boolean((sidebarOpen && !preserveFinGPT) || contextOpen),
        overlays,
        preserveFinGPT,
        appearance: null,
        settings: isSettingsPage ? buildSettingsModel() : null,
        fingpt: isReactFinGPTPage
          ? fingptWorkspaceModel({
              page: state.route.page,
              accountNamespace,
              route: state.route,
              state,
              detail: state.detail,
              catalog,
              contextExpanded: window.matchMedia('(max-width: 1050px)').matches ? contextOpen : !contextCollapsed,
              notices,
              answerFeedback,
              copiedTransient,
              slashOpen,
              tabbitOpen,
              tabbitCandidates,
              composerMenu,
              clawCommandRows: composerMenu.entry ? currentComposerRows() : [],
              questionDrafts,
              quickSkills: state.quickSkills || [],
              landingRecipes: Object.entries(researchRecipes || {}).map(([id, prompt]) => ({
                id,
                title: id,
                description: prompt,
                prompt,
              })),
              specialist:
                state.route.page === 'specialist'
                  ? { active: true, ...(state.specialist || {}) }
                  : state.specialist || null,
              onSelectSession: (id) => {
                location.hash = sessionHash({
                  id,
                  mode: state.route.page === 'qa' ? 'fingpt' : state.route.page,
                });
              },
              onModelChange: (modelVal) => {
                if (modelVal) void configureComposerModel(modelVal);
              },
              onResearchDepthChange: (mode) => {
                try { controller.setResearchMode(mode); }
                catch (err) { state.error = err.message; }
                render();
              },
              onResearchAsOfChange: (asOf) => {
                try { controller.setResearchAsOf(asOf); }
                catch (err) { state.error = err.message; }
                render();
              },
              onResearchSourceChange: (scope, checked) => {
                try {
                  const next = checked === undefined
                    ? (state.sourceScope.includes(scope)
                        ? state.sourceScope.filter(s => s !== scope)
                        : [...state.sourceScope, scope])
                    : (checked
                        ? [...state.sourceScope, scope]
                        : state.sourceScope.filter(s => s !== scope));
                  if (next.length) controller.setSourceScope(next);
                } catch (err) {
                  state.error = err.message;
                }
                render();
              },
              onSelectSkill: (skillId, promptText) => {
                if (!skillId) {
                  controller.setCapability(null);
                  render();
                } else if (catalog.capabilities.some(c => c.id === skillId)) {
                  void capabilityActions.selectCapability(skillId);
                } else if (promptText) {
                  controller.setDraft(promptText);
                  render();
                }
              },
            })
          : null,
        market: isReactMarketPage
          ? marketWorkspaceModel({
              route: state.route,
              state,
              marketController,
              dashboard: marketDashboardViewModel(marketController.dashboard.state),
              notices,
            })
          : null,
        assets: isReactAssetPage
          ? assetWorkspaceModel({
              section: state.route.section || 'assets',
              landingMode: /^#\/assets\/search(?:[/?#]|$)/i.test(String(location.hash || '')) ? 'search' : 'watchlist',
              accountNamespace,
              draftInstanceId: `${accountNamespace}:${state.route.section || 'assets'}`,
              route: state.route,
              state,
              assetState: assetBridge.state,
              assetDataHubState: assetBridge.assetDataHub.state,
              workbenchQueries,
              dataCatalog: catalog.dataCatalog,
              notices,
              onSelectTopic: (topic) => {
                location.hash = assetHref(
                  state.route.asset || assetBridge.assetDataHub.state.symbol || '',
                  state.route.assetType || 'stock',
                  topic,
                );
              },
              onSelectSymbol: (sym) => {
                const normalized = normalizeAssetSymbol(sym);
                location.hash = assetHref(normalized, detectAssetType(normalized), state.route.assetView || 'overview');
              },
              onRefresh: () => {
                if (isDataWorkspaceRoute(state.route)) void loadWorkbench();
                else void loadAssetWorkspace(workbenchOwner(), { reload: true }).then(() => render());
              },
              onPreviewSymbol: (sym) => {
                void assetBridge.assetDataHub.loadPreviewKline?.(sym);
              },
              onSearchAssets: async (query, options = {}) => {
                const localHits = searchMultiAssetCatalog(query, { limit: 6 });
                const data = await api.searchAssets(query, options);
                if (!localHits.length) return data;
                const merged = [];
                const seen = new Set();
                const qUpper = String(query || '').trim().toUpperCase();
                const exactLocal = localHits.filter((h) => h.asset === qUpper || h.asset.split('.')[0] === qUpper || h.name.toLowerCase() === qUpper.toLowerCase());
                const restLocal = localHits.filter((h) => !exactLocal.includes(h));
                for (const item of [...exactLocal, ...(Array.isArray(data?.items) ? data.items : []), ...restLocal]) {
                  if (!item?.asset || seen.has(item.asset)) continue;
                  seen.add(item.asset);
                  merged.push(item);
                  if (merged.length >= (options?.limit || 12)) break;
                }
                return { ...(data || { status: 'ready' }), items: merged };
              },
              onCreateWatchlist: async (name) => {
                const current = workbenchOwner();
                const cleanName = String(name || '').trim();
                if (!cleanName) return { ok: false, error: '请输入板块名称。' };
                try {
                  const created = await api.createWatchlist({ name: cleanName });
                  if (!current()) return { ok: false };
                  state.error = '';
                  success = '';
                  await loadAssetWorkspace(workbenchOwner(), { reload: true });
                  render();
                  toastController.show(`已新建自选板块「${created?.name || cleanName}」`, { tone: 'success', dedupeKey: 'wl-create' });
                  return { ok: true, id: created?.id || '', name: created?.name || cleanName };
                } catch (error) {
                  const message = error?.message || '新建板块失败。';
                  if (current()) {
                    success = '';
                    state.error = message;
                    render();
                  }
                  safeLog('asset_watchlist_create_failed', { code: error?.code || 'request_failed' });
                  return { ok: false, error: message };
                }
              },
              onAddWatchlistSymbol: async ({ watchlistId = '', asset = '', name = '' } = {}) => {
                const current = workbenchOwner();
                const sym = normalizeAssetSymbol(asset);
                if (!sym) return { ok: false, error: '请输入有效的证券代码或名称。' };
                try {
                  let listId = String(watchlistId || '').trim() || assetBridge.state.watchlists?.[0]?.id || '';
                  if (!listId) {
                    const created = await api.createWatchlist({ name: '我的自选' });
                    listId = created?.id || '';
                  }
                  if (!listId) throw new Error('未能获取目标自选板块。');
                  await api.addWatchlistItem(listId, {
                    asset: sym,
                    asset_type: detectAssetType(sym),
                    name: String(name || sym).trim() || sym,
                  });
                  if (!current()) return { ok: false };
                  state.error = '';
                  success = '';
                  await loadAssetWorkspace(workbenchOwner(), { reload: true });
                  render();
                  toastController.show(`已将 ${String(name || sym).trim() || sym} 加入自选`, { tone: 'success', dedupeKey: `wl-add-${sym}` });
                  return { ok: true };
                } catch (error) {
                  const message = error?.message || '加入自选失败。';
                  if (current()) {
                    success = '';
                    state.error = message;
                    render();
                  }
                  safeLog('asset_watchlist_item_add_failed', { code: error?.code || 'request_failed' });
                  return { ok: false, error: message };
                }
              },
              onRemoveWatchlistItem: async (watchlistId, asset) => {
                const current = workbenchOwner();
                const listId = String(watchlistId || '').trim();
                const sym = normalizeAssetSymbol(asset);
                if (!listId || !sym) return { ok: false };
                try {
                  await api.request(
                    `/watchlists/${encodeURIComponent(listId)}/items/${encodeURIComponent(sym)}`,
                    { method: 'DELETE', userAction: true },
                  );
                  if (!current()) return { ok: false };
                  state.error = '';
                  success = '';
                  await loadAssetWorkspace(workbenchOwner(), { reload: true });
                  render();
                  toastController.show(`已将 ${sym} 移出自选`, { tone: 'info', dedupeKey: `wl-rm-${sym}` });
                  return { ok: true };
                } catch (error) {
                  const message = error?.message || '移出自选失败。';
                  if (current()) {
                    success = '';
                    state.error = message;
                    render();
                  }
                  safeLog('asset_watchlist_item_delete_failed', { code: error?.code || 'request_failed' });
                  return { ok: false, error: message };
                }
              },
              onDeleteWatchlist: async (watchlistId) => {
                const current = workbenchOwner();
                const listId = String(watchlistId || '').trim();
                if (!listId) return { ok: false };
                try {
                  await api.request(`/watchlists/${encodeURIComponent(listId)}`, {
                    method: 'DELETE',
                    userAction: true,
                  });
                  if (!current()) return { ok: false };
                  state.error = '';
                  success = '';
                  await loadAssetWorkspace(workbenchOwner(), { reload: true });
                  render();
                  toastController.show('已删除自选板块', { tone: 'info', dedupeKey: 'wl-del' });
                  return { ok: true };
                } catch (error) {
                  const message = error?.message || '删除自选板块失败。';
                  if (current()) {
                    success = '';
                    state.error = message;
                    render();
                  }
                  safeLog('asset_watchlist_delete_failed', { code: error?.code || 'request_failed' });
                  return { ok: false, error: message };
                }
              },
              onRenameWatchlist: async (watchlistId, name) => {
                const current = workbenchOwner();
                const listId = String(watchlistId || '').trim();
                const cleanName = String(name || '').trim();
                if (!listId || !cleanName) return { ok: false };
                const existing = Array.isArray(assetBridge.state.watchlists) ? assetBridge.state.watchlists : [];
                assetBridge.state.watchlists = existing.map((wl) =>
                  String(wl?.id || '') === listId ? { ...wl, name: cleanName } : wl,
                );
                render();
                try {
                  await api.request(`/watchlists/${encodeURIComponent(listId)}`, {
                    method: 'PATCH',
                    body: { name: cleanName },
                    userAction: true,
                  });
                  return { ok: true };
                } catch (error) {
                  safeLog('asset_watchlist_rename_failed', { code: error?.code || 'request_failed' });
                  if (current()) {
                    await loadAssetWorkspace(workbenchOwner(), { reload: true });
                    render();
                  }
                  return { ok: false, error: error?.message || '重命名板块失败。' };
                }
              },
              onReorderWatchlists: async (watchlistIds) => {
                const current = workbenchOwner();
                const ids = Array.isArray(watchlistIds) ? watchlistIds.map((id) => String(id || '').trim()).filter(Boolean) : [];
                if (!ids.length) return { ok: false };
                const existing = Array.isArray(assetBridge.state.watchlists) ? assetBridge.state.watchlists : [];
                const byId = new Map(existing.map((w) => [String(w?.id || ''), w]));
                const reordered = [];
                const seen = new Set();
                for (const id of ids) {
                  if (byId.has(id) && !seen.has(id)) {
                    reordered.push(byId.get(id));
                    seen.add(id);
                  }
                }
                for (const w of existing) {
                  const id = String(w?.id || '');
                  if (!seen.has(id)) reordered.push(w);
                }
                assetBridge.state.watchlists = reordered;
                render();
                try {
                  await api.request('/watchlists/order', {
                    method: 'PUT',
                    body: { watchlist_ids: ids },
                    userAction: true,
                  });
                  return { ok: true };
                } catch (error) {
                  safeLog('asset_watchlists_reorder_failed', { code: error?.code || 'request_failed' });
                  if (current()) {
                    await loadAssetWorkspace(workbenchOwner(), { reload: true });
                    render();
                  }
                  return { ok: false, error: error?.message || '调整板块顺序失败。' };
                }
              },
              onReorderWatchlistItems: async (watchlistId, assets) => {
                const current = workbenchOwner();
                const listId = String(watchlistId || '').trim();
                const orderedAssets = Array.isArray(assets) ? assets.map((a) => normalizeAssetSymbol(a)).filter(Boolean) : [];
                if (!listId || !orderedAssets.length) return { ok: false };
                const existing = Array.isArray(assetBridge.state.watchlists) ? assetBridge.state.watchlists : [];
                assetBridge.state.watchlists = existing.map((wl) => {
                  if (String(wl?.id || '') !== listId) return wl;
                  const items = Array.isArray(wl.items) ? wl.items : [];
                  const bySym = new Map();
                  for (const entry of items) {
                    const sym = normalizeAssetSymbol(entry?.asset || entry?.symbol);
                    if (!bySym.has(sym)) bySym.set(sym, []);
                    bySym.get(sym).push(entry);
                  }
                  const nextItems = [];
                  const used = new Set();
                  for (const sym of orderedAssets) {
                    if (bySym.has(sym) && !used.has(sym)) {
                      nextItems.push(...bySym.get(sym));
                      used.add(sym);
                    }
                  }
                  for (const entry of items) {
                    const sym = normalizeAssetSymbol(entry?.asset || entry?.symbol);
                    if (!used.has(sym)) nextItems.push(entry);
                  }
                  return { ...wl, items: nextItems };
                });
                render();
                try {
                  await api.request(`/watchlists/${encodeURIComponent(listId)}/items/order`, {
                    method: 'PUT',
                    body: { assets: orderedAssets },
                    userAction: true,
                  });
                  return { ok: true };
                } catch (error) {
                  safeLog('asset_watchlist_items_reorder_failed', { code: error?.code || 'request_failed' });
                  if (current()) {
                    await loadAssetWorkspace(workbenchOwner(), { reload: true });
                    render();
                  }
                  return { ok: false, error: error?.message || '调整自选顺序失败。' };
                }
              },
              onHandoffToFinGPT: (target) => {
                const label = String(target || state.route.asset || assetBridge.assetDataHub.state.symbol || '').trim();
                const isSymbol = Boolean(label) && !['assets', 'indexes', 'funds', 'bonds'].includes(label);
                dispatchHarnessOpen({
                  groupId: 'strategy',
                  prompt: isSymbol
                    ? `请针对标的「${label}」展开基本面、估值、资金流与风险深度研究：`
                    : '请结合当前资产观察页面展开深度研究：',
                  statusMessage: isSymbol ? `已带入标的：${label}` : '已带入当前资产上下文',
                });
              },
            })
          : null,
        intel: isReactIntelPage ? getPhase3Builders().buildIntelModel() : null,
        simulation: isReactSimulationPage ? getPhase3Builders().buildSimulationModel() : null,
        skills: isReactSkillsPage ? getPhase3Builders().buildSkillsModel() : null,
        reports: isReactReportsPage ? getPhase3Builders().buildReportsModel() : null,
        operations: isReactOperationsPage
          ? getPhase3Builders().buildOperationsModel(
              state.route.page === 'research-bots'
                ? 'research-bots'
                : isClawViewsPage
                  ? 'claw-views'
                  : 'operations',
            )
          : null,
        progress: isReactProgressPage ? getPhase3Builders().buildProgressModel() : null,
        accountHistory: isReactAccountHistoryPage ? getPhase3Builders().buildAccountHistoryModel() : null,
        overlaysProps: getPhase3Builders().buildOverlaysModel(),
        notices,
        noticesHtml: isSettingsPage ? noticesHtml : '',
      });
      return;
    }
    const topbar = renderTopbar({
      secondaryOpen: sidebarOpen, runtimeLabel: runtimeLabel(catalog), runtime: catalog.runtime,
      search: globalSearch, sessions: visibleSessions(), skills: searchableCapabilities, searchOpen,
      nativeSearch: state.route.page === 'claw' ? nativeSessionSearch.state : null,
    });
    const secondary = sidebar();
    const context = hasContext || contextOpen ? contextPanel() : '';
    const backdrop = (sidebarOpen && !preserveFinGPT) || contextOpen ? '<button class="mobile-backdrop" data-close-drawers aria-label="关闭面板"></button>' : '';
    const fallbackBanner = '<div class="notice warning" role="alert" data-shell-fallback-banner="1">现代前端壳层资产（shell-dist）未就绪，当前处于旧版降级模式，请先执行前端构建后刷新页面。</div>';
    const markup = `<div class="${className}">${topbar}<div class="navigation-column">${renderPrimaryRail(rail)}${secondary}</div><main id="main" tabindex="-1"><div class="page-content">${fallbackBanner}${page}</div></main>${context}</div>${backdrop}${overlays}`;
    paintFinGPTShell(root, markup, preserveFinGPT);
  });
  paintQA();
  if (isNativeFinGPTEntry(state.route)) void mountFinGPT(root);
  const promptNode = root.querySelector('#prompt');
  if (workbench && promptNode && !composingInput) {
    const nextDraft = state.draft || '';
    if (promptNode.value !== nextDraft) promptNode.value = nextDraft;
  }
  if (active?.isConnected && active.closest('[data-qa-app]')) active.focus({ preventScroll: true });
  if (!root.querySelector('[data-rwb-react-intel], [data-rwb-react-simulation]')) eventResearch.restore(root);
  if (!workbench) {
    root.querySelector('.app-shell').inert = scenarioController.state.open;
    if (scenarioController.state.open && !document.activeElement?.closest?.('.scenario-panel')) root.querySelector('#scenario-query')?.focus({ preventScroll: true });
  }
  executionEvidenceExpiry.sync();
  if (!workbench) {
    const newFrameworkFrame = root.querySelector('iframe[data-native-framework]');
    bindFrameworkIframe(newFrameworkFrame, state.route.frameworkSlug, frameworkState.data?.snapshot?.revision);
    updateFrameworkBotSlot();
  } else if (!root.querySelector('[data-rwb-react-simulation]')) {
    bindFrameworkIframe(null);
  }
  const freshAihotArchive = root.querySelector('.aihot-archive-scroll');
  if (freshAihotArchive) freshAihotArchive.scrollTop = aihotArchiveScroll;
  window.ResearchWebTheme?.syncControls();
  const contextExpanded = window.matchMedia('(max-width: 1050px)').matches ? contextOpen : !contextCollapsed;
  root.querySelectorAll('.session-toolbar [data-toggle-context]').forEach((node) => {
    node.setAttribute('aria-expanded', contextExpanded ? 'true' : 'false');
  });
  const freshDocumentForm = workbench ? null : root.querySelector('#document-edit-form');
  for (const [selector, open] of assetDetails) { const details = root.querySelector(selector); if (details && open !== undefined) details.open = open; }
  if (assetMetricsOpen) assetBridge.setMetricsDrawer(true, false);
  if (documentForm && freshDocumentForm && documentForm.dataset.documentBusy !== "true" && !sessionActions.documentEditorBusy && documentForm.dataset.documentRevision === freshDocumentForm.dataset.documentRevision) freshDocumentForm.replaceWith(documentForm);
  const modelPanelMount = root.querySelector(
    '[data-model-profiles-root]:not([data-model-profiles-native="true"])',
  );
  const warehouseMount = root.querySelector('[data-research-warehouse-root]');
  if (warehouseMount) {
    if (!warehousePanel) warehousePanel = createWarehousePanel({api,logger:safeLog,onValidated:()=>loadCatalog(['connections','dataCatalog'])});
    warehouseMount.replaceWith(warehousePanel.element);
  } else if (warehousePanel && !root.contains?.(warehousePanel.element)) { warehousePanel.dispose(); warehousePanel = null; }
  knowledgeSettingsPanel = mountKnowledgeSettings(root,knowledgeSettingsPanel,{api,logger:safeLog});
  if (modelPanelMount || (modelSettingsPanel && root.contains?.(modelSettingsPanel.element))) {
    const props = {runtime:catalog.runtime || {},models:catalog.models,busy:state.busy};
    if (!modelSettingsPanel) modelSettingsPanel = createModelSettings({api,...props,changed:()=>loadCatalog(['runtime','models']),logger:safeLog,confirm:message=>confirmDialog.confirm(message)});
    modelPanelMount?.replaceWith(modelSettingsPanel.element);
    modelSettingsPanel.update(props);
  } else if (modelSettingsPanel) { modelSettingsPanel.dispose(); modelSettingsPanel = null; }
  const freshModelForm = root.querySelector('#settings-form');
  if (modelForm && freshModelForm) {
    const disabled = freshModelForm.querySelector('button[type="submit"]').disabled;
    modelForm.querySelector('button[type="submit"]').disabled = disabled;
    const select = modelForm.querySelector('#settings-model');
    const selected = select.value;
    const freshSelect = freshModelForm.querySelector('#settings-model');
    select.innerHTML = freshSelect.innerHTML;
    select.disabled = freshSelect.disabled;
    if ([...select.options].some(option => option.value === selected)) select.value = selected;
    const provider = modelForm.querySelector('#provider');
    const selectedProvider = provider.value;
    provider.innerHTML = freshModelForm.querySelector('#provider').innerHTML;
    if ([...provider.options].some(option => option.value === selectedProvider)) provider.value = selectedProvider;
    freshModelForm.replaceWith(modelForm);
    syncModelForm(modelForm, { busy: state.busy });
  }
  for(const form of dirtyHotForms){
    const fresh=[...root.querySelectorAll('[data-hot-form]')].find(item=>!item.closest?.('[data-rwb-react-intel]')&&item.dataset.hotFormKey===form.dataset.hotFormKey);
    if(fresh){const blocked=form.dataset.hotForm==='filters'?hotController.state.loading:hotController.state.busy||hotController.state.pending;form.querySelectorAll('button').forEach(button=>{button.disabled=Boolean(blocked);});fresh.replaceWith(form);}
  }
  document.querySelector('#main').scrollTop = mainScroll;
  const freshConversationScroller = root.querySelector('[data-conversation-scroll]');
  if (freshConversationScroller) freshConversationScroller.scrollTop = conversationScrollPositions.get(freshConversationScroller.dataset.conversationScroll) || 0;
  if (root.querySelector('.nav-scroll')) root.querySelector('.nav-scroll').scrollTop = conversationNavigation.state(state.route.page)?.scrollTop || 0;
  disclosureState.restore(disclosureScope);
  accountMenu.sync();
  accountWorkspace.sync();
  pluginWorkspace.sync();
  const freshScenarioBody = workbench ? null : root.querySelector('.scenario-panel .d-drawer-body');
  const sameScenarioView = typeof scenarioScroll.view === 'string' && freshScenarioBody?.dataset?.scenarioView === scenarioScroll.view;
  if (sameScenarioView && scenarioNumberFocus) {
    const replacement = document.getElementById(scenarioNumberFocus.id);
    if (replacement && replacement.type === 'number' && !replacement.disabled) replacement.replaceWith(scenarioNumberFocus);
  }
  const paintFocusedElement = document.activeElement && document.activeElement !== document.body && document.activeElement !== active ? document.activeElement : null;
  if (!focusFromOverlay && !paintFocusedElement) {
    if (focusId) {
      const replacement = document.getElementById(focusId);
      if (
        replacement &&
        !replacement.disabled &&
        !(replacement === document.activeElement && inReactPhase3OwnedDom(replacement))
      ) {
        replacement.focus({ preventScroll: true });
        if (selection && selection.start !== null) replacement.setSelectionRange?.(selection.start, selection.end);
      }
    }
    else if (modelPanelFocus && modelSettingsPanel) {
      const replacement = modelPanelFocus.node.isConnected ? modelPanelFocus.node : [...modelSettingsPanel.element.querySelectorAll('[data-mp-action]')].find(node=>node.dataset.mpAction===modelPanelFocus.action&&node.dataset.profile===modelPanelFocus.profile);
      if(replacement && !replacement.disabled) replacement.focus({preventScroll:true});
    }
    else if (focusedSearchResult && searchOpen) {
      ([...root.querySelectorAll('[data-global-result-key]')].find(item => item.dataset.globalResultKey === focusedSearchResult) || document.getElementById('global-search'))?.focus({ preventScroll: true });
    }
    else if (questionFocus) {
      const form = [...root.querySelectorAll('[data-question-form]')].find(item => item.dataset.qSession === questionFocus.session && item.dataset.questionForm === questionFocus.id && item.dataset.qIndex === questionFocus.index);
      const replacement = questionFocus.legend ? form?.querySelector('legend') : [...(form?.querySelectorAll('input') || [])].find(item => item.name === questionFocus.name && item.value === questionFocus.value);
      replacement?.focus({ preventScroll: true });
    }
  }
  if (sameScenarioView) freshScenarioBody.scrollTop = scenarioScroll.top;
  if (state.busy) root.querySelectorAll('[data-approval], [data-upload], .question-form button, #rename-form button').forEach((button) => { if (!button.closest?.('[data-rwb-react-fingpt]') && !button.closest?.('[data-rwb-react-overlays]')) button.disabled = true; });
  if (!workbench) {
    const projectDialog = root.querySelector('.nav-project-dialog');
    const scenarioPanel = scenarioController.state.open ? root.querySelector('.scenario-panel') : null;
    if (projectDialog) {
      for (const sibling of root.children || []) sibling.inert = !sibling.contains(projectDialog);
      if (!projectDialog.contains(document.activeElement) || document.activeElement?.disabled) (projectDialog.querySelector('input:not(:disabled)') || projectDialog).focus({ preventScroll: true });
    } else if (scenarioController.state.open) {
      for (const sibling of root.children || []) sibling.inert = scenarioPanel ? !sibling.contains(scenarioPanel) : Boolean(sibling.matches?.('.app-shell, .mobile-backdrop'));
    } else {
      for (const sibling of root.children || []) sibling.inert = false;
    }
  }
  if (!root.querySelector('[data-rwb-react-intel]')) {
    const discoveryDialog = root.querySelector('.discovery-page .d-drawer');
    if (discoveryDialog) {
      for (const background of root.querySelectorAll('.discovery-page > :not(.d-drawer-backdrop), .navigation-column, .topbar')) background.inert = true;
      if (!discoveryDialog.contains(document.activeElement) || document.activeElement?.disabled) root.querySelector('#discovery-drawer-title')?.focus({ preventScroll: true });
    } else {
      for (const background of root.querySelectorAll('.discovery-page > *, .navigation-column, .topbar')) background.inert = false;
    }
  }
  assetBridge.mountIndicators(keepAssetChartAlive);
  assetBridge.mountSearchSlot();
  const runPostPaintEnhancements = () => {
    multiSelectEnhancer.scan(document);
    searchBoxEnhancer.scan(document);
    tableEnhancer.scan(root);
    watchlistColumns.scan(root);
    watchlistBoards.scan(root);
    watchlistPreview.scan(root);
    if (themeRevision !== lastPaintedThemeRevision) {
      lastPaintedThemeRevision = themeRevision;
      refreshWorkspaceCharts(root, { logger: safeLog });
    }
  };
  runPostPaintEnhancements();
  if (typeof globalThis.requestAnimationFrame === 'function' && !pendingPostPaintFrame) {
    pendingPostPaintFrame = globalThis.requestAnimationFrame(() => {
      pendingPostPaintFrame = 0;
      runPostPaintEnhancements();
    });
  }
  document.title = `${state.route.page === 'skills' && state.route.capabilityView === 'plans' ? '定时任务' : state.detail?.title || ({ fingpt: 'FinGPT', qa: 'FinGPT', specialist: '专业协作', claw: 'Claw', reports: '报告生产', market: '全市场概览', assets: '资产观察', simulation: '策略模拟', frameworks: '研究框架', history: '研究历史', skills: '能力中心', operations: '运行与用量', intel: '研究情报', aihot: 'AI 资讯', settings: '设置', account: '账号资料', progress: '研发进展' })[state.route.page] || '资产观察'} · Research Workbench`;
}

async function loadCatalog(names = defaultCatalogNames) {
  names = names.filter(name => name !== 'reportWorkflows' || reportWorkflowsAllowed);
  const requests = names.map(name => ({ name, generation: startCatalogRequest(name) }));
  render();
  await Promise.all(requests.map(async ({ name, generation }) => {
    try {
      const data = name === 'deletedSessions' ? await api.sessions('deleted') : name === 'tabbit' ? await api.tabbitStatus() : name === 'integrations' ? await api.integrations(state.route.page === 'settings' && currentSettingsSection() === 'data' ? 'data' : 'all') : await api[name]();
      if (!isLatestCatalogRequest(name, generation)) return;
      if (name === 'runtime') catalog.runtime = data;
      else if (name === 'tabbit') catalog.tabbit = data;
      else if (name === 'models') { catalog.models = data.groups || []; catalog.modelFailures = data.failures || []; }
      else if (name === 'dataCatalog') catalog.dataCatalog = {
        summary: data?.summary || {},
        capabilities: Array.isArray(data?.capabilities) ? data.capabilities : [],
        sources: Array.isArray(data?.sources) ? data.sources : [],
        bindings: Array.isArray(data?.bindings) ? data.bindings : [],
      };
      else if (name === 'connections') catalog.connections = mergeIntegrationStatuses({
        groups: Array.isArray(data?.groups) ? data.groups : [],
        sources: Array.isArray(data?.sources) ? data.sources : Array.isArray(data?.items) ? data.items : [],
        platform: data?.platform || {},
        migration: data?.migration || {},
      }, catalog.integrations);
      else if (name === 'localIntegrations') catalog.localIntegrations = {
        platform: data?.platform || 'unknown',
        service: data?.service || {},
        summary: data?.summary || {},
        categories: Array.isArray(data?.categories) ? data.categories : [],
        items: Array.isArray(data?.items) ? data.items : [],
        last_checked_at: data?.last_checked_at || null,
        integration_status: data?.integration_status ? {
          ...data.integration_status,
          items: (data.integration_status.items || []).map((item) => {
            const desired = officeConsentQueue.desired(item.id);
            return desired === undefined ? item : { ...item, details: { ...item.details, auto_probe_consent: desired } };
          }),
        } : null,
      };
      else if (name === 'integrations') {
        catalog.integrations = {
          summary: data?.summary || {},
          items: Array.isArray(data?.items) ? data.items : [],
          latest_batch: data?.latest_batch || null,
        };
        if (catalog.connections?.sources?.length) {
          catalog.connections = mergeIntegrationStatuses(catalog.connections, catalog.integrations);
        }
      }
      else if (name === 'artifacts') catalog.artifacts = data.items || [];
      else catalog[name] = data.items || [];
      delete catalog.errors[name];
      delete catalog.errorDetails[name];
      if (name === 'localIntegrations') scheduleLocalStatusRefresh();
    } catch (error) {
      if (!isLatestCatalogRequest(name, generation)) return;
      catalog.errors[name] = error.message;
      catalog.errorDetails[name] = { message: error.message || '', code: error.code || '', status: error.status ?? null };
      if (name === 'runtime' || name === 'tabbit') catalog[name] = null;
      if (name === 'localIntegrations') { catalog.localIntegrations = invalidateLocalIntegrationSnapshot(catalog.localIntegrations); scheduleLocalStatusRefresh(); }
    }
    finally {
      finishCatalogRequest(name);
      render();
    }
  }));
  if (names.includes('connections') || names.includes('integrations')) {
    catalog.connections = mergeIntegrationStatuses(catalog.connections, catalog.integrations);
  }
  render();
}

function scheduleLocalStatusRefresh() {
  clearTimeout(localStatusExpiryTimer);
  localStatusExpiryTimer = null;
  if (state.route.page !== 'settings' || currentSettingsSection() !== 'local') return;
  const delay = nextLocalStatusExpiry(catalog.localIntegrations);
  if (delay === null) return;
  localStatusExpiryTimer = setTimeout(() => {
    if (document.hidden || state.route.page !== 'settings' || currentSettingsSection() !== 'local') return;
    void loadCatalog(['localIntegrations']);
  }, Math.min(delay + 1, 2147483647));
}

function updateFrameworkBotSlot() {
  if (workbench && root.querySelector('[data-rwb-react-simulation]')) {
    render();
    return;
  }
  const slot = root.querySelector('[data-framework-bot-slot]');
  if (!slot || !frameworkState.data?.snapshot) return;
  slot.innerHTML = renderEmbeddedBot(frameworkState.data.snapshot, { ...frameworkBot, bridgeReady: frameworkEmbedBridge.ready(state.route.frameworkSlug, frameworkState.data.snapshot.revision) });
  const button = slot.querySelector('[data-framework-bot-open]');
  if (button) button.disabled = !frameworkEmbedBridge.ready(state.route.frameworkSlug, frameworkState.data.snapshot.revision);
}

function attachFrameworkStream(sessionId) {
  closeFrameworkStream();
  closeFrameworkStream = api.events(sessionId, {
    snapshot: (detail) => {
      if (frameworkBot.sessionId !== sessionId) return;
      frameworkBot.detail = detail; frameworkBot.busy = isRunning(detail.status); if (frameworkBot.revision === frameworkState.data?.snapshot?.revision) { frameworkBot.error = ''; frameworkBot.errorCode = ''; } updateFrameworkBotSlot();
    },
    error: (message) => {
      if (frameworkBot.sessionId !== sessionId) return;
      frameworkBot.error = message; updateFrameworkBotSlot();
    },
    open: async () => {
      if (frameworkBot.sessionId !== sessionId) return;
      try { const detail = await api.detail(sessionId); if (frameworkBot.sessionId !== sessionId) return; frameworkBot.detail = detail; frameworkBot.busy = isRunning(detail.status); updateFrameworkBotSlot(); }
      catch (error) { if (frameworkBot.sessionId === sessionId) { frameworkBot.error = error.message; updateFrameworkBotSlot(); } }
    },
  });
}

function scrollFrameworkTarget(anchor, behavior = 'auto') {
  const target = document.getElementById(`framework-${anchor}`);
  const main = document.querySelector('.main');
  const scroller = main?.scrollHeight > main?.clientHeight ? main : document.scrollingElement;
  if (!target || !scroller) return;
  const scrollerTop = scroller === document.scrollingElement ? 0 : scroller.getBoundingClientRect().top;
  const currentTop = scroller === document.scrollingElement ? window.scrollY : scroller.scrollTop;
  const top = currentTop + target.getBoundingClientRect().top - scrollerTop - 64;
  scroller.scrollTo({ top: Math.max(0, top), behavior });
}

async function loadFrameworkPage(ticket = pageGeneration) {
  const slug = state.route.frameworkSlug || '';
  const request = frameworkLoadGuard.begin();
  const current = () => frameworkLoadGuard.current(request) && ticket === pageGeneration && state.route.page === 'frameworks' && (state.route.frameworkSlug || '') === slug;
  const data = frameworkState.slug === slug ? frameworkState.data : null;
  frameworkState = { ...frameworkState, status: 'loading', data, slug, error: '' }; render();
  try {
    const [catalogData, fetchedData] = await Promise.all([api.frameworks(), slug ? api.frameworkData(slug) : Promise.resolve(null)]);
    if (!current()) return;
    frameworkState = { status: 'ready', catalog: catalogData, data: fetchedData, slug, error: '' };
    if (frameworkBot.sessionId && frameworkBot.revision !== fetchedData?.snapshot?.revision) {
      frameworkBot.errorCode = 'framework_snapshot_changed';
      frameworkBot.error = '数据已更新，请基于新快照重新开始。';
    }
    render();
  } catch (error) {
    if (!current()) return;
    frameworkState.status = 'error'; frameworkState.error = error.message; render();
  }
}

async function ensureFrameworkSession() {
  if (frameworkBot.sessionId) {
    if (frameworkBot.revision !== frameworkState.data?.snapshot?.revision) throw Object.assign(new Error('数据已更新，请关闭后重新开始。'), { code: 'framework_snapshot_changed' });
    return frameworkBot.sessionId;
  }
  const revision = frameworkState.data?.snapshot?.revision;
  if (!revision) throw new Error('框架快照尚未就绪。');
  const slug = state.route.frameworkSlug;
  if (!slug) throw new Error('框架路由尚未就绪。');
  if (!isNativeFramework(slug) || !frameworkEmbedBridge.ready(slug, revision)) throw new Error('看板尚未确认当前快照。');
  const botOwner = frameworkBot;
  const generation = pageGeneration;
  const created = await api.createFrameworkSession(slug, { snapshot_revision: revision, focus_section: state.route.frameworkTab || 'overview', gap_ids: [] });
  if (botOwner !== frameworkBot || generation !== pageGeneration || slug !== state.route.frameworkSlug) throw new Error('框架路由已变更。');
  frameworkBot.revision = revision;
  frameworkBot.sessionId = created.session.id; frameworkBot.mode = 'explain';
  const detail = await api.detail(created.session.id);
  if (botOwner !== frameworkBot) throw new Error('框架路由已变更。');
  frameworkBot.detail = detail;
  attachFrameworkStream(created.session.id);
  return created.session.id;
}

async function sendFrameworkQuestion(question) {
  if (frameworkBot.busy || !question.trim()) return;
  const botOwner = frameworkBot;
  const slug = state.route.frameworkSlug;
  frameworkBot.busy = true; frameworkBot.error = ''; frameworkBot.errorCode = ''; updateFrameworkBotSlot();
  try {
    const sid = await ensureFrameworkSession();
    if (botOwner !== frameworkBot || slug !== state.route.frameworkSlug) return;
    const revision = botOwner.revision;
    if (revision !== frameworkState.data?.snapshot?.revision) throw Object.assign(new Error('数据已更新，请关闭后重新开始。'), { code: 'framework_snapshot_changed' });
    await api.frameworkMessage(slug, sid, { text: question.trim(), expected_snapshot_revision: revision, mode: 'explain' }, crypto.randomUUID());
    const detail = await api.detail(sid);
    if (botOwner !== frameworkBot) return;
    frameworkBot.draft = ''; frameworkBot.detail = detail;
  } catch (error) {
    if (botOwner === frameworkBot) { frameworkBot.error = error.message; frameworkBot.errorCode = error.code || ''; }
  } finally { if (botOwner === frameworkBot) { frameworkBot.busy = false; updateFrameworkBotSlot(); } }
}

async function verifyFrameworkQuestion(question) {
  if (frameworkBot.busy || !frameworkBot.sessionId) return;
  const botOwner = frameworkBot;
  const slug = state.route.frameworkSlug;
  frameworkBot.busy = true; frameworkBot.error = ''; frameworkBot.errorCode = ''; updateFrameworkBotSlot();
  try {
    if (botOwner !== frameworkBot || slug !== state.route.frameworkSlug) return;
    const revision = botOwner.revision;
    if (revision !== frameworkState.data?.snapshot?.revision) throw Object.assign(new Error('数据已更新，请关闭后重新开始。'), { code: 'framework_snapshot_changed' });
    const result = await api.verifyFrameworkSession(slug, frameworkBot.sessionId, { expected_snapshot_revision: revision, question: question.trim() || '核验当前最重要的数据缺口与反证条件。' }, crypto.randomUUID());
    if (botOwner !== frameworkBot) return;
    frameworkBot.sessionId = result.session.id; frameworkBot.mode = 'verify'; frameworkBot.draft = '';
    const detail = await api.detail(result.session.id);
    if (botOwner !== frameworkBot) return;
    frameworkBot.detail = detail;
    attachFrameworkStream(result.session.id);
  } catch (error) {
    if (botOwner === frameworkBot) { frameworkBot.error = error.message; frameworkBot.errorCode = error.code || ''; }
  } finally { if (botOwner === frameworkBot) { frameworkBot.busy = false; updateFrameworkBotSlot(); } }
}


const operationsRangeCache = new Map();
let operationsLoadedAt = 0;

async function loadOperations({ force = false, rangeOnly = false } = {}) {
  if (force) {
    operationsRangeCache.clear();
  }
  if (rangeOnly && !force) {
    const cached = operationsRangeCache.get(operationsRange);
    if (cached) {
      operationsData.datahub = cached;
      render();
      return;
    }
    render();
    try {
      const dh = await api.operationsDatahub(operationsRange);
      operationsRangeCache.set(operationsRange, dh || null);
      operationsData.datahub = dh || null;
      delete catalog.errors['operations-datahub'];
    } catch (error) {
      catalog.errors['operations-datahub'] = error.message;
    }
    render();
    return;
  }
  if (!force && operationsData.services && Date.now() - operationsLoadedAt < 60000) {
    const cached = operationsRangeCache.get(operationsRange);
    if (cached) {
      operationsData.datahub = cached;
      render();
      return;
    }
  }
  try {
    const summary = await api.operationsSummary(operationsRange);
    for (const name of ['usage', 'tools', 'datahub', 'services', 'storage']) {
      operationsData[name] = summary[name] || null;
      delete catalog.errors[`operations-${name}`];
    }
    if (summary.datahub) operationsRangeCache.set(operationsRange, summary.datahub);
    operationsLoadedAt = Date.now();
  } catch (error) {
    for (const name of ['usage', 'tools', 'datahub', 'services', 'storage']) operationsData[name] = null;
    catalog.errors['operations-summary'] = error.message;
  }
  render();
}

// A response belongs to the navigation that requested it, even after back/forward
// returns to the same section. Server-side queries continue independently.
function workbenchOwner() {
  const ticket = pageGeneration;
  const section = state.route.section;
  return () => ticket === pageGeneration && isDataWorkspaceRoute(state.route) && state.route.section === section;
}

async function loadIndexPreview(record, current) {
  if (record?.section !== 'indexes' || !record.dataset?.dataset_id || !(record.dataset.row_count > 0)) return;
  try {
    const result = await api.datasetRows(record.session_id, record.dataset.dataset_id, 0, 30);
    if (!current()) return;
    if (!Array.isArray(result?.items)) throw new Error('invalid_snapshot_rows');
    record.previewRows = result.items;
  } catch (error) {
    if (current()) record.previewError = true;
    safeLog('index_snapshot_preview_failed', { code: error.code || 'request_failed' });
  }
}

async function loadWorkbench() {
  if (!isDataWorkspaceRoute(state.route)) return;
  if (isDossierRoute(state.route)) { await dossierController.activate(state.route); return; }
  const owner = workbenchOwner();
  const request = ++workbenchLoadGeneration;
  const current = () => owner() && request === workbenchLoadGeneration;
  const section = state.route.section || 'assets';
  if(section==='hot'){await hotController.activate(state.route);return;}

  if (section === 'etf-paper') {
    try {
      const [readiness, runs] = await Promise.all([api.etfReadiness(), api.etfRuns()]);
      if (!current()) return;
      etfState = { ...etfState, readiness, runs: runs.items || [] };
      delete catalog.errors.etfPaper;
    } catch (error) { if (current()) catalog.errors.etfPaper = error.message; safeLog('etf_paper_load_failed'); }
    if (current()) render(); return;
  }
  if (section === 'bonds') return;
  if (section === 'assets') {
    delete catalog.errors.artifacts;
    await Promise.all([loadCatalog(['dataCatalog']), loadAssetWorkspace(current)]);
    if (current()) render();
    return;
  }
  await Promise.all([
    loadCatalog(['dataCatalog']),
    (async () => {
      try {
        const data = await api.dataQueries(section);
        if (!current()) return;
        const records = Array.isArray(data.items) ? data.items : [];
        if (section === 'indexes') {
          const latest = records.reduce((current, item) => !current || item.created_at > current.created_at ? item : current, null);
          await loadIndexPreview(latest, current);
          if (!current()) return;
        }
        workbenchQueries = records;
        delete catalog.errors.workbenchQueries;
      } catch (error) {
        safeLog('business_query_index_failed', { section, code: error.code || 'request_failed' });
        if (!current()) return;
        workbenchQueries = [];
        catalog.errors.workbenchQueries = error.message;
      }
    })(),
  ]);
  if (current()) render();
}

async function loadAssetWorkspace(current = workbenchOwner(), { reload = false } = {}) {
  const ticket = pageGeneration;
  await assetBridge.loadPersonal({ reload });
  if (ticket !== pageGeneration || !current() || !isAssetPage()) return;
  const routeSymbol = normalizeAssetSymbol(state.route.asset || '');
  if (!routeSymbol) {
    assetBridge.assetDataHub.clearActive?.();
    workbenchContext = {};
    delete catalog.errors.assetWorkspace;
    const wlSymbols = (assetBridge.state.watchlists || []).flatMap((list) =>
      (list?.items || []).map((item) => item?.asset || item?.symbol).filter(Boolean),
    );
    const acct = String(globalThis.__RWB_USER_ID__ || state.account?.id || 'single-user');
    const recentSymbols = readRecentAssetSymbols(acct);
    const allSymbols = [...new Set([...wlSymbols, ...recentSymbols])];
    if (allSymbols.length) {
      const firstPreview = wlSymbols[0] || recentSymbols[0];
      void Promise.resolve(assetBridge.assetDataHub.loadWatchlistQuotes?.(allSymbols, { refresh: reload })).finally(() => {
        if (firstPreview && (!assetBridge.assetDataHub.state.previewSymbol || reload)) {
          void assetBridge.assetDataHub.loadPreviewKline?.(firstPreview);
        }
      });
    }
    return;
  }
  await assetBridge.assetDataHub.activate(state.route, {
    fallbackSymbol: routeSymbol,
    refresh: reload,
  });
  if (ticket !== pageGeneration || !current() || !isAssetPage()) return;
  assetBridge.configureTerminal();
  const dh = assetBridge.assetDataHub.state.data;
  workbenchContext = dh?.symbol
    ? {
        section: 'assets',
        asset: dh.symbol,
        asset_type: dh.assetType || 'stock',
        source: dh.quoteMeta?.provider || dh.klineMeta?.provider || 'datahub',
      }
    : {};
  delete catalog.errors.assetWorkspace;
}

function resetSettingsRequests(nextRoute) {
  if (nextRoute.page !== 'settings' || nextRoute.settingsSection !== 'general') discoveryTrackingRequestGeneration += 1;
  if (nextRoute.page !== 'settings' || nextRoute.settingsSection !== 'channels') {
    deliveryChannelsRequestGeneration += 1;
  }
  if (nextRoute.page !== 'settings' || nextRoute.settingsSection !== 'chart') {
    chartPreferencesRequestGeneration += 1;
  }
  invalidateConnectionConfigurationRequests();
  if (nextRoute.page !== 'settings' || nextRoute.settingsSection !== 'data') {
    selectedConnectionConfiguration = null;
    delete catalog.errors.connectionConfiguration;
  }
  localIntegrationPollingGuard.invalidate();
  officeAutoPollingGuard.invalidate();
  officeConsentConfirmation = '';
  localVerificationTarget = '';
}

async function loadSettingsSection(isCurrent) {
  if (state.route.page !== 'settings') return;
  migrationOpen = false;
  connectionDetailOpen = Boolean(state.route.connectionId);
  selectedConnectionConfiguration = null;
  delete catalog.errors.connectionConfiguration;
  let section = currentSettingsSection();
  const catalogs = (section === 'channels' || section === 'chart') ? [] : settingsRefreshCatalogs(section);
  if (catalogs.length) await loadCatalog(catalogs);
  if (!isCurrent()) return;
  const resolvedSection = currentSettingsSection();
  if (resolvedSection !== section) {
    section = resolvedSection;
    const resolvedCatalogs = (section === 'channels' || section === 'chart') ? [] : settingsRefreshCatalogs(section);
    if (resolvedCatalogs.length) await loadCatalog(resolvedCatalogs);
    if (!isCurrent()) return;
  }
  if (section === 'general') void loadDiscoveryTrackingStatus();
  if (section === 'channels') void loadSettingsDeliveryChannels();
  if (section === 'chart') void loadSettingsChartPreferences();
  if (section === 'data') {
    const selectedId = currentSettingsConnectionId();
    if (selectedId) await loadConnectionConfiguration(selectedId);
  }
  if (section === 'local') {
    void runAutoLocalVerifications({ onlyOnce: true });
  }
  if (section === 'hot') {
    if (isHotBackgroundRoute(settingsOverlay.backgroundRoute)) settingsOverlay.markDirty();
    await hotController.activate(state.route);
  }
  if (section === 'operations') {
    if (operationsData.services) { void loadOperations(); }
    else { await loadOperations(); }
  }
  if (section === 'progress') void progress.open();
}

async function showRoute() {
  if (/^#\/skills\?.*\bview=plans(?:&|$)/.test(location.hash)) {
    history.replaceState(null, '', '#/automations');
  }
  const legacyTarget = legacyRouteTarget(location.hash);
  if (legacyTarget) {
    history.replaceState(null, '', legacyTarget);
    location.hash = legacyTarget;
  }
  let requestedRoute = parseRoute(location.hash);
  if (requestedRoute.page === 'account' && !globalThis.__RWB_ACCOUNT__) {
    history.replaceState(null, '', '#/settings/general');
    requestedRoute = parseRoute(location.hash);
  }
  if (nativeFinGPT() && requestedRoute.page === 'fingpt' && requestedRoute.projectId && requestedRoute.clawView !== 'projects') {
    history.replaceState(null, '', `#/qa?project=${encodeURIComponent(requestedRoute.projectId)}`);
    requestedRoute = parseRoute(location.hash);
  }
  if (requestedRoute.page === 'fingpt' && qaActive() && (!nativeFinGPT() || requestedRoute.sessionId)) {
    const originalHash = location.hash;
    const id = requestedRoute.sessionId;
    let session = visibleSessions().find(item => item.id === id);
    if (id && !session) {
      try { session = await api.detail(id); }
      catch (error) {
        if (error.status !== 410 && error.status !== 404) safeLog('qa_legacy_route_lookup_failed', { status: error.code || 'request_failed' });
      }
    }
    if (location.hash !== originalHash) return;
    history.replaceState(null, '', fingptReplacement(session, id));
    requestedRoute = parseRoute(location.hash);
  } else if (['qa', 'specialist'].includes(requestedRoute.page) && catalog.runtime && !qaActive()) {
    const id = requestedRoute.page === 'specialist' ? requestedRoute.sessionId : null;
    history.replaceState(null, '', `#/fingpt${id ? `?session=${encodeURIComponent(id)}` : ''}`);
    requestedRoute = parseRoute(location.hash);
  }
  if (isNativeFinGPTEntry(requestedRoute)) {
    requestedRoute = { page: 'fingpt' };
    if (location.hash !== '#/fingpt') history.replaceState(null, '', '#/fingpt');
  }
  const overlayTransition = settingsOverlay.planTransition({
    currentRoute: state.route,
    requestedRoute,
    hasAccount: Boolean(globalThis.__RWB_ACCOUNT__),
    hasWorkbench: Boolean(workbench),
  });
  if (overlayTransition === 'enter-overlay') {
    const settingsTicket = ++settingsOverlayGeneration;
    resetSettingsRequests(requestedRoute);
    if (state.route.page === 'settings' && state.route.settingsSection === 'hot' && requestedRoute.settingsSection !== 'hot') {
      hotController.deactivate();
    }
    state.route = requestedRoute;
    state.error = '';
    if (state.route.settingsSectionFallback) safeLog('settings_section_fallback');
    render();
    await loadSettingsSection(() => settingsTicket === settingsOverlayGeneration && isSettingsOverlayRoute(state.route, Boolean(globalThis.__RWB_ACCOUNT__)));
    return;
  }
  if (overlayTransition === 'restore-background') {
    settingsOverlayGeneration += 1;
    resetSettingsRequests(requestedRoute);
    if (state.route.page === 'settings' && state.route.settingsSection === 'hot') {
      hotController.deactivate();
    }
    state.route = requestedRoute;
    state.error = '';
    sidebarCollapsed = isNativeFinGPTEntry(requestedRoute)
      ? true
      : ['claw', 'fingpt'].includes(requestedRoute.page)
        ? conversationNavigation.state(requestedRoute.page).view.collapsed
        : modulePreferences.get(moduleKey(requestedRoute));
    render();
    if (isAssetPage()) assetBridge.refreshTheme();
    return;
  }
  settingsOverlayGeneration += 1;
  const assetPage = root.querySelector('[data-asset-identity]');
  const requestedAssetSymbol = normalizeAssetSymbol(
    requestedRoute.asset || assetBridge.assetDataHub.state.symbol || '',
  );
  const requestedAssetType = detectAssetType(requestedAssetSymbol, requestedRoute.assetType || 'stock');
  const requestedAssetIdentity = `${requestedAssetType}:${requestedAssetSymbol}`;
  const sameAssetPage = isAssetPage() && requestedRoute.assetView !== 'dossiers' && ['assets', 'workbench'].includes(requestedRoute.page) && requestedRoute.section === 'assets' && assetPage?.dataset.assetIdentity === requestedAssetIdentity;
  if (sameAssetPage && requestedRoute.assetView !== state.route.assetView) {
    const ticket = ++pageGeneration;
    assetBridge.topicNavigation = ticket;
    state.route = requestedRoute;
    state.error = ''; workbenchBusy = false;
    delete assetBridge.state.errors.topic;
    render();
    try {
      await assetBridge.assetDataHub.activate(requestedRoute, { fallbackSymbol: requestedAssetSymbol });
    } catch (error) {
      if (ticket === pageGeneration) {
        assetBridge.state.errors ||= {};
        assetBridge.state.errors.topic = error.message || '页签数据读取失败，请重试。';
      }
      safeLog('asset_topic_navigation_failed', { status: 'error' });
    } finally {
      if (ticket === pageGeneration) {
        assetBridge.topicNavigation = 0;
        render();
      }
    }
    return;
  }
  assetBridge.topicNavigation = 0;
  if (isDossierRoute(requestedRoute)) controller.clearDossierHandoff(requestedRoute.dossierId || '');
  intelController.cancel();
  eventResearch.deactivate();
  discoveryController.deactivate();
  for (const sibling of root.children || []) sibling.inert = false;
  for (const background of root.querySelectorAll('.discovery-page > *, .navigation-column, .topbar')) background.inert = false;
  resetSettingsRequests(requestedRoute);
  dossierController.cancel();

  marketController.cancel();
  assetBridge.cancel();
  aihotController.cancel();
  quickCategory = '';
  if(!(requestedRoute.page==='intel'&&requestedRoute.intelTab==='hot'||requestedRoute.page==='settings'&&requestedRoute.settingsSection==='hot'))hotController.deactivate();
  if (requestedRoute.page !== 'frameworks' || requestedRoute.frameworkSlug !== state.route.frameworkSlug) {
    closeFrameworkStream(); closeFrameworkStream = () => {};
    frameworkBot = { open: false, mode: 'explain', sessionId: '', detail: null, draft: '', busy: false, error: '', errorCode: '' };
  }
  const requestedMarket = requestedRoute.page === 'skills' && requestedRoute.capabilityKind === 'connector' && requestedRoute.capabilityView === 'market';
  if (!requestedMarket) mcpController.invalidateRequests();
  composerMenu = closedComposerMenu();
  clearTimeout(reportRefreshTimer);
  const ticket = ++pageGeneration; workbenchBusy = false; nativeSessionSearch.close(); success = ''; selectedPreview = null; sidebarOpen = false; clawSidebarView = 'sessions'; contextOpen = false; contextTab = 'activity'; researchStage = null; slashOpen = false; slashIndex = 0; tabbitOpen = false; tabbitLoading = false; tabbitIndex = 0; tabbitCandidates = []; tabbitRequest += 1; globalSearch = ''; searchOpen = false; sessionActions.resetOnRoute(); reactOverlays.rename = null; reactOverlays.del = null; reactOverlays.purge = null; conversationNavigation.closeEditors(); if (scenarioController.state.open) scenarioController.close({ silent: true }); answerFeedback.clear(); copiedTransient = '';
  sidebarCollapsed = isNativeFinGPTEntry(requestedRoute) ? true : ['claw','fingpt'].includes(requestedRoute.page) ? conversationNavigation.state(requestedRoute.page).view.collapsed : modulePreferences.get(moduleKey(requestedRoute));
  sessionActions.cancelProjectMenuTimers();
  let previousSkillsView = capabilityState.view;
  const previousSkillsKind = capabilityState.kindFilter;
  if (requestedRoute.page === 'skills') {
    const previousKind = capabilityState.kindFilter;
    const nextKind = requestedRoute.capabilityKind || 'skill';
    if (previousKind !== nextKind || (capabilityState.context || '') !== (requestedRoute.capabilityContext || '')) {
      capabilityState.source = 'all'; capabilityState.group = 'all'; capabilityState.category = ''; capabilityState.status = 'all'; capabilityState.query = '';
      capabilityState.dataMarket = ''; capabilityState.dataStatus = ''; capabilityState.dataAuth = ''; capabilityState.probe = null;
      capabilityState.detail = null; capabilityState.tool = null; capabilityState.dataDetail = null; capabilityState.dataDetailKind = '';
      capabilityState.form = ''; reportWorkflowDetail = null;
      mcpController.resetOnContextChange();
      automationFormOpen = false;
    }
    capabilityState.view = requestedRoute.capabilityView || 'library';
    capabilityState.kindFilter = nextKind;
    capabilityState.context = requestedRoute.capabilityContext || '';
    if (nextKind === 'skill' && capabilityState.view === 'library') {
      capabilityState.source = requestedRoute.capabilitySource || 'all';
      capabilityState.group = requestedRoute.capabilityGroup || 'all';
    }
    capabilityState.dataView = capabilityState.context === 'data' && capabilityState.view === 'connections' ? 'sources' : 'capabilities';
    if (['skill', 'workflow'].includes(nextKind)) capabilityState.kind = nextKind;
  }
  await controller.open(requestedRoute);
  if (ticket !== pageGeneration) return;
  settingsOverlay.markInitialized();
  if (isNativeFinGPTEntry(state.route)) { render(); return; }
  if (qaActive() && ['qa', 'specialist'].includes(state.route.page) && state.detail && researchSessionPage(state.detail) !== state.route.page) {
    history.replaceState(null, '', fingptReplacement(state.detail, state.detail.id));
    return showRoute();
  }
  if (state.route.page === 'progress') return progress.open();
  if (state.route.settingsSectionFallback) safeLog('settings_section_fallback');
  if (['fingpt', 'claw', 'qa', 'specialist'].includes(state.route.page)) researchDraftRoute = { ...state.route };
  const stayedOnConnectorModalToggle =
    state.route.page === 'skills' &&
    previousSkillsKind === 'connector' &&
    state.route.capabilityKind === 'connector' &&
    (capabilityState.view === 'market' || previousSkillsView === 'market');
  if (!stayedOnConnectorModalToggle) document.querySelector('#main')?.scrollTo({ top: 0 });
  await loadWorkflowVersion();
  if (['claw', 'fingpt'].includes(state.route.page)) { sidebarCollapsed = conversationNavigation.state(state.route.page).view.collapsed; await conversationNavigation.load(state.route.page, true); }
  if (state.route.page === 'history') await loadCatalog([state.route.historyView === 'deleted' ? 'deletedSessions' : 'sessions']);
  if (state.route.page === 'reports') { await loadReportPage(ticket); armReportRefresh(ticket); }
  if (state.route.page === 'frameworks') await loadFrameworkPage(ticket);
  if (state.route.page === 'settings') {
    await loadSettingsSection(() => ticket === pageGeneration && state.route.page === 'settings');
  }
  if (state.route.page === 'skills') {
    const nextKind = state.route.capabilityKind || 'skill';
    const stayedOnConnector = previousSkillsKind === 'connector' && nextKind === 'connector';
    capabilityState.view = state.route.capabilityView || 'library';
    capabilityState.kindFilter = nextKind;
    capabilityState.context = state.route.capabilityContext || '';
    if (nextKind === 'skill' && capabilityState.view === 'library') {
      capabilityState.source = state.route.capabilitySource || 'all';
      capabilityState.group = state.route.capabilityGroup || 'all';
    }
    capabilityState.dataView = capabilityState.context === 'data' && capabilityState.view === 'connections' ? 'sources' : 'capabilities';
    if (['skill', 'workflow'].includes(nextKind)) capabilityState.kind = nextKind;
    if (nextKind === 'connector' && capabilityState.view === 'market') {
      const marketTasks = [
        mcpController.loadMarketplace({ reloadRegistries: !mcpController.state.registries.length }),
      ];
      if (!stayedOnConnector) marketTasks.push(mcpController.loadRuntimeInventory());
      if (!stayedOnConnector || !catalog.tools?.length) {
        marketTasks.push(loadCatalog(['capabilities', 'tools', 'reportWorkflows', 'dataCatalog', 'connections', 'sessions']));
      }
      await Promise.all(marketTasks);
    } else {
      if (nextKind === 'connector' && (!stayedOnConnector || previousSkillsView !== 'market')) {
        await mcpController.loadRuntimeInventory();
      }
      if (nextKind !== 'plugin' && !(stayedOnConnector && previousSkillsView === 'market' && catalog.tools?.length)) {
        await loadCatalog(['capabilities', 'tools', 'reportWorkflows', 'dataCatalog', 'connections', 'sessions']);
      } else {
        render();
      }
      if (nextKind === 'skill' && capabilityState.view === 'plans') await loadCatalog(['automations', 'automationRuns', 'deliveryChannels']);
      if (previousSkillsView === 'market') mcpController.resetOnContextChange({ resetDetailOnly: true });
    }
  }
  if (state.route.page === 'claw') {
    try { const projects = await api.clawProjects(); if (ticket === pageGeneration) clawActions.workspace.projects = projects.items || []; }
    catch (error) { if (ticket === pageGeneration) clawActions.workspace.error = error.message; safeLog('claw_project_index_failed', { status: error.code || 'request_failed' }); }
  }
  if (state.route.page === 'claw' && !state.route.sessionId && reportWorkflowsAllowed) await loadCatalog(['reportWorkflows']);
  if (['claw', 'fingpt'].includes(state.route.page) && state.route.clawView === 'projects') await clawActions.loadProjects();
  if (state.route.page === 'claw' && state.route.clawView === 'plans') await loadCatalog(['automations', 'automationRuns']);
  if (state.route.page === 'claw' && state.route.clawView === 'skills') await loadCatalog(['capabilities', 'tools']);
  if (isDataWorkspaceRoute(state.route)) await loadWorkbench();
  if (ticket !== pageGeneration) return;
  if (state.route.page === 'operations') await loadOperations();
  if (state.route.page === 'research-bots') await researchBots.activate();
  if (state.route.page === 'market') await marketController.activate(state.route);
  if (state.route.page === 'aihot') await aihotController.activate(state.route);
  if (eventResearch.isActiveRoute()) await eventResearch.activate();
  if (state.route.page === 'intel') {
    if (state.route.intelTab === 'timeline') { /* Event lab owns this tab. */ }
    else if (state.route.intelTab === 'discovery') await discoveryController.activate();
    else if (state.route.intelTab === 'hot') await hotController.activate(state.route);
    else if (state.route.intelTab === 'signals') await dossierController.activate(state.route);

    else if (state.route.intelTab !== 'search') await intelController.activate(state.route.intelTab);
  }
  if (ticket === pageGeneration && pendingMCPMarketTabFocus) {
    const expected = pendingMCPMarketTabFocus;
    pendingMCPMarketTabFocus = '';
    if (state.route.page === 'skills' && state.route.capabilityKind === 'connector' && state.route.capabilityView === expected) {
      document.getElementById(`capability-tool-tab-${expected}`)?.focus?.({ preventScroll: true });
    }
  }
}

async function loadConnectionConfiguration(sourceId) {
  if (!isActiveDataConnection(sourceId)) return;
  const generation = ++connectionConfigRequestGeneration;
  const source = catalog.connections.sources.find((item) => item.id === sourceId);
  if (!source || source.configuration_supported === false) {
    if (generation === connectionConfigRequestGeneration && isActiveDataConnection(sourceId)) {
      selectedConnectionConfiguration = null;
      delete catalog.errors.connectionConfiguration;
      render();
    }
    return;
  }
  try {
    const configuration = await api.sourceConfiguration(sourceId);
    if (generation !== connectionConfigRequestGeneration || !isActiveDataConnection(sourceId)) return;
    selectedConnectionConfiguration = configuration;
    connectionConfigurationCache[sourceId] = configuration;
    if (configuration?.authorization_check) delete sourceAuthCheckOverrides[sourceId];
    delete catalog.errors.connectionConfiguration;
  } catch (error) {
    if (generation !== connectionConfigRequestGeneration || !isActiveDataConnection(sourceId)) return;
    selectedConnectionConfiguration = null;
    if (error.code !== 'configuration_not_supported' && error.code !== 'not_found') {
      catalog.errors.connectionConfiguration = error.message;
    } else {
      delete catalog.errors.connectionConfiguration;
    }
  }
  render();
}

async function ensureSession() {
  if (dossierDraftOpening) return false;
  if (state.detail) return true;
  if (state.route.sessionId) return false;
  const result = await controller.create(['qa', 'specialist'].includes(state.route.page) ? 'fingpt' : state.route.page, selectedWorkspace, state.route.projectId);
  if (!result?.id) return false;
  await showRoute(); await loadCatalog(['sessions']);
  return state.detail?.id === result.id;
}

async function loadTabbitCandidates(query) {
  let request;
  try {
    if (!await ensureSession()) throw new Error('请先创建或打开一个研究会话。');
    request = ++tabbitRequest;
    tabbitOpen = true; tabbitLoading = true; tabbitIndex = 0; tabbitCandidates = []; slashOpen = false; render();
    const id = state.detail?.id;
    if (!id) throw new Error('当前会话不可用。');
    if (!tabbitGrants.has(id)) {
      const approved = globalThis.confirm?.('允许当前研究会话读取所选 Tabbit 实例的标签页标题和 URL 吗？授权仅在本次 Runtime 生命周期内有效。') !== false;
      if (!approved) { await api.tabbitAccess(id, 'deny'); tabbitOpen = false; return; }
      const access = await api.tabbitAccess(id, 'approve');
      if (access.accepted !== true) throw new Error('Tabbit 页面访问授权未生效。');
      tabbitGrants.add(id);
    }
    const result = await api.tabbitTabs(id, query, 50);
    if (request !== tabbitRequest) return;
    tabbitCandidates = Array.isArray(result.items) ? result.items.filter((item) => !state.tabbitTabs.some((selected) => selected.tab_id === item.tab_id && selected.instance_id === item.instance_id)) : [];
  } catch (error) {
    if (request === undefined || request === tabbitRequest) state.error = error?.message || 'Tabbit 标签页列表不可用。';
  } finally {
    if (request === undefined || request === tabbitRequest) { tabbitLoading = false; render(); }
  }
}

function selectTabbit(tabId) {
  const item = tabbitCandidates.find((candidate) => candidate.tab_id === Number(tabId));
  if (!item) return;
  try {
    controller.addTabbit(item);
    controller.setDraft(removeTabbitMentionQuery(state.draft));
    tabbitOpen = false; tabbitCandidates = []; tabbitIndex = 0; render();
    document.querySelector('#prompt')?.focus();
  } catch (error) { state.error = error.message; render(); }
}

function handleInput(event) {
  if (inReactPhase3OwnedDom(event.target)) return;
  if (event.target.closest?.('[data-bot-form]')) { void researchBots.handle(event); return; }
  if (eventResearch.handleInput(event)) return;
  if (event.target.closest?.('.scenario-panel')) { void scenarioController.handle(event); return; }
  if (event.target.closest?.('.discovery-page')) { void discoveryController.handle(event); return; }
  if (event.target.closest?.('[data-dossier-workspace]')) { void dossierController.handle(event); return; }

  if (state.route.page === 'market' && marketController.handleInput(event)) return;
  if (event.target.matches?.('[data-asset-list-query]')) { const query = event.target.value.trim().toUpperCase(); for (const row of root.querySelectorAll('[data-asset-list-code]')) row.hidden = !row.dataset.assetListCode.includes(query); return; }
  const hotForm=event.target.closest?.('[data-hot-form]');
  if(hotForm)hotForm.dataset.hotDirty='true';
  if (clawActions.handleInput(event)) return;
  if (event.target.matches?.('[data-intel-query], [data-intel-code]')) { void intelController.handle(event); return; }
  if (sessionActions.handleInput(event.target)) return;
  const modelForm = event.target.closest?.('#settings-form');
  if (modelForm) modelForm.dataset.dirty = 'true';
  if (event.target.id === 'framework-bot-input') frameworkBot.draft = event.target.value;
  if (event.target.id === 'composer-command-search') { composerMenu.query = event.target.value; composerMenu.index = 0; if (!event.isComposing) render(); return; }
  if (event.target.id === 'prompt') {
    controller.setDraft(event.target.value);
    for (const button of root.querySelectorAll('[data-retry-round]')) button.disabled = Boolean(retryBlockReason());
    const wasCommandOpen = Boolean(composerMenu.entry);
    if (state.route.page === 'claw' && !state.detail?.execution_context && !event.isComposing) {
      const query = composerSlashQuery(event.target.value);
      composerMenu = query === null ? closedComposerMenu() : openComposerMenu('slash', 'root', query);
      if (composerMenu.entry) { tabbitOpen = false; tabbitCandidates = []; tabbitRequest += 1; }
    }
    const wasOpen = slashOpen; slashOpen = state.route.page !== 'claw' && event.target.value.trimStart().startsWith('/'); slashIndex = 0;
    const query = state.route.page === 'qa' ? null : tabbitMentionQuery(event.target.value);
    if (query !== null && !slashOpen && !composerMenu.entry) void loadTabbitCandidates(query);
    else {
      const wasTabbitOpen = tabbitOpen;
      tabbitOpen = false; tabbitLoading = false; tabbitCandidates = []; tabbitRequest += 1;
      if (slashOpen || wasOpen || wasTabbitOpen || composerMenu.entry || wasCommandOpen) render();
    }
  }
  if (event.target.closest('#cap-editor-form')) capabilityActions.captureEditor();
  if (event.target.closest('#cap-creation-form')) capabilityState.goal = event.target.value;
  if (event.target.closest('#cap-copy-form')) capabilityState.copy = { name: document.querySelector('#cap-copy-name')?.value || '', slug: document.querySelector('#cap-copy-slug')?.value || '' };
  if ('capQuery' in event.target.dataset) { capabilityState.query = event.target.value; render(); }
  if (mcpController.handleInput(event.target)) return;
  if ('globalSearch' in event.target.dataset) {
    // IME composition must not rebuild the popover under the composing text;
    // update only the results list so the input keeps focus and composition.
    globalSearch = event.target.value;
    if (event.isComposing) return;
    event.target.setAttribute?.('aria-expanded', globalSearch.trim() ? 'true' : 'false');
    if (state.route.page === 'claw') nativeSessionSearch.update(globalSearch, 'claw');
    else updateGlobalSearchResults();
  }
  if (sessionActions.handleInput(event.target)) return;
  if ('connectionSearch' in (event.target.dataset || {})) applyConnectionWorkspaceFilters(event.target.closest('[data-connection-workbench]'));
  const projectEditor = event.target.closest?.('[data-nav-project-form]');
  if (projectEditor && conversationNavigation.state(state.route.page)?.editor) { conversationNavigation.state(state.route.page).editor.name = event.target.value; return; }
  const form = event.target.closest('[data-question-form]');
  if (form) {
    const question = state.detail?.questions?.find((item) => item.id === form.dataset.questionForm);
    if (question) captureQuestionForm(form, questionDrafts, state.detail.id, question);
  }
  if (event.target.id === 'history-search') {
    historyFilter = event.target.value;
    const view = state.route.historyView || 'active';
    const sessions = visibleSessions(view === 'deleted' ? catalog.deletedSessions : catalog.sessions);
    const historyResults = document.querySelector('#history-results');
    if (historyResults) historyResults.innerHTML = renderHistory(sessions, historyFilter, state.route.historyMode, view);
  }
}
root.addEventListener('input', handleInput);
root.addEventListener('compositionstart', event => {
  if (inReactPhase3OwnedDom(event.target)) return;
  composingInput = event.target;
});
root.addEventListener('compositionend', event => {
  if (inReactPhase3OwnedDom(event.target)) return;
  composingInput = null;
  handleInput(event);
  if (renderAfterComposition) { renderAfterComposition = false; render(); }
});

root.addEventListener('keydown', (event) => {
  if (inReactPhase3OwnedDom(event.target)) return;
  if (sidebarOpen) { trapSecondaryFocus(event, root); if (event.defaultPrevented) return; }
  if (contextOpen) {
    const mobileContext = root.querySelector('.context-panel.mobile-open');
    if (mobileContext && trapTabFocus(event, mobileContext)) return;
  }
  if (!workbench && scenarioController.state.open && scenarioController.key(event)) return;
  if (event.target.closest?.('.discovery-page')) {
    if (event.isComposing || event.keyCode === 229) return;
    const drawerKind = discoveryController.state.drawer?.kind;
    if (event.key === 'Tab' && discoveryController.state.drawer) {
      trapTabFocus(event, root.querySelector('.d-drawer'));
      return;
    }
    void discoveryController.handle(event).then(handled => {
      if (handled && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) root.querySelector(`#discovery-tab-${discoveryController.state.tab}`)?.focus({ preventScroll: true });
      if (handled && event.key === 'Escape' && drawerKind) root.querySelector(`[data-discovery-action="${drawerKind === 'tracking' ? 'tracking' : 'research'}"]`)?.focus({ preventScroll: true });
    });
    return;
  }
  if (state.route.page === 'claw' && composerMenu.entry && (event.target.id === 'prompt' || event.target.closest?.('#claw-composer-menu'))) {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === 'Enter' && event.target.closest?.('[data-cm-back], [data-cm-done]')) return;
    const rows = currentComposerRows();
    const clickedIndex = event.target.dataset?.cmRow;
    const index = clickedIndex === undefined ? composerMenu.index : Number(clickedIndex);
    const result = composerMenuKey(event.key, index, rows);
    if (result.handled) {
      event.preventDefault();
      if (result.back) backComposerMenu();
      else if (result.select) void activateComposerRow(result.select);
      else if (result.index !== undefined) {
        composerMenu.index = result.index; render();
        if (clickedIndex !== undefined) document.getElementById(`composer-command-${result.index}`)?.focus({ preventScroll: true });
        document.getElementById(`composer-command-${result.index}`)?.scrollIntoView({ block: 'nearest' });
      }
      return;
    }
  }

  if (assetBridge.handleKeydown(event)) return;
  if (state.route.page === 'aihot' && event.key === 'Escape') root.querySelectorAll('.aihot-faces[open]').forEach(item => { item.open = false; });
  if (event.isComposing || event.keyCode === 229) return;
  if (event.target.type === 'radio' && event.target.matches?.('.codex-question-option input') && ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)) {
    event.preventDefault();
    const form = event.target.closest('[data-question-form]');
    const question = state.detail?.questions?.find(item => item.id === form.dataset.questionForm);
    if (!question || form.dataset.qSession !== state.detail.id || state.busy) return;
    const inputs = [...form.querySelectorAll('input[type="radio"]')];
    const direction = ['ArrowUp', 'ArrowLeft'].includes(event.key) ? -1 : 1;
    const next = inputs[(inputs.indexOf(event.target) + direction + inputs.length) % inputs.length];
    try { next.checked = true; captureQuestionForm(form, questionDrafts, state.detail.id, question); next.focus(); }
    catch (error) { safeLog('question_option_failed'); state.error = error.message || '无法保存选项，请重试。'; render(); }
    return;
  }
  if (['radio', 'checkbox'].includes(event.target.type) && event.target.matches?.('.codex-question-option input') && ['Enter', ' '].includes(event.key)) {
    event.preventDefault();
    if (!event.repeat) event.target.click();
    return;
  }
  if (searchOpen && event.key === 'Escape') { event.preventDefault(); closeGlobalSearch(); return; }
  const assetTab = event.target.closest?.('[data-asset-tab]');
  const nextAssetTopic = assetTab && (['Enter', ' '].includes(event.key) ? assetTab.dataset.assetTab : assetTopicKey(event.key, assetTab.dataset.assetTab));
  if (isAssetPage() && nextAssetTopic) {
    event.preventDefault();
    root.querySelector(`[data-asset-tab="${nextAssetTopic}"]`)?.focus({ preventScroll: true });
    location.hash = assetHref(state.route.asset || assetBridge.assetDataHub.state.symbol || '', state.route.assetType || 'stock', nextAssetTopic);
    return;
  }
  const projectDialog = event.target.closest?.('.nav-project-dialog');
  const projectEditorState = conversationNavigation.state(state.route.page);
  if (projectDialog && projectEditorState?.editor) {
    if (event.key === 'Escape') { event.preventDefault(); closeProjectEditor(); return; }
    if (event.key === 'Tab') {
      const controls = [...projectDialog.querySelectorAll('input:not(:disabled),button:not(:disabled)')];
      if (!controls.length) { event.preventDefault(); projectDialog.focus({ preventScroll: true }); return; }
      const first = controls[0], last = controls.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      return;
    }
  }
  const activeMenu = event.target.closest?.('.conversation-action-menu[role="menu"]');
  if (activeMenu && ['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) {
    const choices = [...activeMenu.querySelectorAll('button[role="menuitem"]:not(:disabled),button[role="menuitemradio"]:not(:disabled),a[role="menuitem"]')].filter(node => node.closest('[role="menu"]') === activeMenu);
    if (choices.length) {
      event.preventDefault(); const current = choices.indexOf(event.target.closest('button,a'));
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? choices.length - 1 : (current + (event.key === 'ArrowDown' ? 1 : -1) + choices.length) % choices.length;
      choices[next].focus({ preventScroll: true }); choices[next].scrollIntoView?.({ block: 'nearest', inline: 'nearest' }); return;
    }
  }
  if (event.key === 'ArrowRight' && event.target.matches?.('[data-nav-move-menu]')) { event.preventDefault(); event.target.click(); return; }
  if (sessionActions.handleEscapeOrMenuKey(event)) return;
  const projectMenuState = conversationNavigation.state(state.route.page);
  if (projectMenuState?.menu && event.key === 'Escape') {
    event.preventDefault(); const id = projectMenuState.menu; projectMenuState.menu = null; render();
    [...root.querySelectorAll('[data-nav-project-menu]')].find(node => node.dataset.navProjectMenu === id)?.focus?.({ preventScroll: true }); return;
  }
  const modelMenu = root.querySelector('.composer-model-menu[open]');
  if (event.key === 'Escape' && modelMenu) { event.preventDefault(); modelMenu.open = false; modelMenu.querySelector('summary')?.focus(); return; }
  if (modelMenu && event.target.closest?.('.composer-model-menu') && ['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    const choices = [...modelMenu.querySelectorAll('[data-composer-model]:not(:disabled)')];
    if (choices.length) {
      event.preventDefault();
      const current = choices.indexOf(document.activeElement);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? choices.length - 1 : current < 0 ? (event.key === 'ArrowUp' ? choices.length - 1 : 0) : (current + (event.key === 'ArrowUp' ? -1 : 1) + choices.length) % choices.length;
      choices[next].focus();
    }
    return;
  }
  const legacyComposerMenu = root.querySelector('.composer-more[open]');
  if (event.key === 'Escape' && legacyComposerMenu) { event.preventDefault(); legacyComposerMenu.open = false; legacyComposerMenu.querySelector('summary')?.focus(); return; }
  if (state.route.page === 'intel' && event.key === 'Escape' && intelController.state.detailId) { event.preventDefault(); intelController.closeDetail(); focusModuleSelection(document); return; }
  if (mcpController.state.detail && event.key === 'Tab') {
    const dialog = document.querySelector('.mcp-server-dialog');
    const focusable = [...(dialog?.querySelectorAll?.('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled)') || [])];
    if (focusable.length) {
      const first = focusable[0]; const last = focusable.at(-1);
      if (!dialog.contains(document.activeElement) || (event.shiftKey && document.activeElement === first) || (!event.shiftKey && document.activeElement === last)) {
        event.preventDefault(); (event.shiftKey ? last : first).focus({ preventScroll: true });
      }
    }
    return;
  }
  if (mcpController.state.detail && event.key === 'Escape') { event.preventDefault(); mcpController.closeDialog(); return; }
  if (capabilityActions.previewIsOpen() && event.key === 'Tab') {
    const dialog = document.querySelector('.capability-preview-dialog');
    const focusable = [...(dialog?.querySelectorAll?.('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled)') || [])];
    if (focusable.length) {
      const first = focusable[0]; const last = focusable.at(-1);
      if (!dialog.contains(document.activeElement) || (event.shiftKey && document.activeElement === first) || (!event.shiftKey && document.activeElement === last)) {
        event.preventDefault(); (event.shiftKey ? last : first).focus({ preventScroll: true });
      }
    }
    return;
  }
  if (capabilityActions.previewIsOpen() && event.key === 'Escape') {
    event.preventDefault(); capabilityActions.closePreview(); return;
  }
  if (capabilityActions.handleKeydown(event)) return;
  if ('connectionGroup' in (event.target.dataset || {}) && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
    const tabs = [...event.target.closest('[role="tablist"]')?.querySelectorAll('[data-connection-group]') || []];
    if (tabs.length) {
      event.preventDefault();
      const current = tabs.indexOf(event.target);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (current + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
      tabs[next].click();
      tabs[next].focus({ preventScroll: true });
    }
    return;
  }
  if (event.target.id === 'prompt' && tabbitOpen && !event.isComposing) {
    const result = tabbitKey(event.key, tabbitIndex, tabbitCandidates);
    if (result.handled) {
      event.preventDefault();
      if (result.select !== undefined) selectTabbit(result.select);
      else { if (result.close) tabbitOpen = false; if (result.index !== undefined) tabbitIndex = result.index; render(); }
      return;
    }
  }
  if (state.route.page !== 'claw' && event.target.id === 'prompt' && (slashOpen || state.draft.trimStart().startsWith('/')) && !event.isComposing) {
    const result = slashKey(event.key, slashIndex, currentSlashMatches());
    if (result.handled) {
      event.preventDefault();
      if (result.select) void capabilityActions.selectCapability(result.select);
      else { if (result.close) slashOpen = false; if (result.index !== undefined) slashIndex = result.index; render(); }
      return;
    }
  }
  if (event.target.id === 'prompt' && event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); document.querySelector('#composer')?.requestSubmit(); }
  if (event.target.id === 'global-search' && ['ArrowDown', 'Enter'].includes(event.key)) {
    const first = document.querySelector('#global-search-results [data-global-result]');
    if (first) { event.preventDefault(); if (event.key === 'Enter') first.click(); else first.focus({ preventScroll: true }); }
    return;
  }
  if (['ArrowUp', 'ArrowDown'].includes(event.key) && event.target.matches?.('[data-global-result]')) {
    const items = [...document.querySelectorAll('#global-search-results [data-global-result]')];
    const index = items.indexOf(event.target) + (event.key === 'ArrowDown' ? 1 : -1);
    const next = index < 0 ? document.querySelector('#global-search') : items[Math.min(index, items.length - 1)];
    if (next) { event.preventDefault(); next.focus({ preventScroll: true }); }
    return;
  }
  if (event.key === 'Escape') {
    const workbench = event.target.closest?.('[data-connection-workbench]') || document.querySelector('[data-connection-workbench]');
    if (closeConnectionDrawer(workbench)) { event.preventDefault(); return; }
    event.preventDefault();
    const wasSearchOpen = searchOpen; nativeSessionSearch.close();
    const focusSession = sessionActions.resetOnEscape() || reactOverlays.rename?.sessionId || reactOverlays.del?.sessionId || reactOverlays.purge?.sessionId;
    reactOverlays.rename = null; reactOverlays.del = null; reactOverlays.purge = null;
    const wasSidebarOpen = sidebarOpen;
    const wasContextOpen = contextOpen;
    sidebarOpen = false; contextOpen = false; slashOpen = false; tabbitOpen = false; tabbitCandidates = []; tabbitRequest += 1; globalSearch = ''; searchOpen = false;
    render();
    if (wasSearchOpen) document.querySelector(window.matchMedia('(max-width: 1050px)').matches ? '.topbar .menu-toggle' : '.primary-rail .search-trigger')?.focus({ preventScroll: true });
    if (focusSession) document.querySelector(`[data-session-menu="${focusSession}"]`)?.focus({ preventScroll: true });
    else if (wasSidebarOpen) focusSidebarControl(document, window.matchMedia('(max-width: 1050px)').matches);
    else if (wasContextOpen) focusContextControl(document, lastContextTrigger);
  }
});

async function configureComposerModel(value) {
  if (state.busy || state.stopping) return;
  try {
    const selection = JSON.parse(value);
    if (selection.provider === 'openai-compatible') {
      const connection = catalog.runtime?.connection;
      if (!connection) { safeLog('compatible_connection_missing'); return; }
      for (const name of ['base_url', 'protocol', 'credential_mode']) selection[name] = connection[name];
    }
    const result = await controller.action(() => api.configure(selection), { refreshAfter: false });
    if (result?.configured) { success = state.detail ? '默认模型已更新，下次新研究生效；当前会话仍使用原模型。' : '默认模型已更新，新研究将使用此模型。'; await loadCatalog(['runtime']); }
    return Boolean(result?.configured);
  } catch { safeLog('composer_model_selection_failed'); state.error = '模型选择失败，请刷新模型目录后重试。'; render(); }
}

root.addEventListener('change', async (event) => {
  if (inReactPhase3OwnedDom(event.target)) return;
  if (event.target.closest?.('[data-bot-form]') && await researchBots.handle(event)) return;
  if (eventResearch.owns(event) && await eventResearch.handle(event)) return;
  // This local filter form is submitted explicitly; generic redraw would discard its values.
  if (event.target.closest?.('[data-report-directory-filter]')) return;
  if (event.target.matches?.('[data-report-run-select]')) {
    history.pushState(null, '', reportHref(state.route.reportProjectId, 'production', event.target.value));
    await showRoute(); return;
  }

  if (event.target.closest?.('.scenario-panel') && await scenarioController.handle(event)) return;
  if (event.target.closest?.('.discovery-page') && await discoveryController.handle(event)) return;
  if (event.target.closest?.('[data-dossier-workspace]') && await dossierController.handle(event)) return;

  if (state.route.page === 'market' && await marketController.handleChange(event)) return;
  if (event.target.matches?.('[data-etf-run]')) {
    if (!event.target.value || workbenchBusy) return;
    const current = workbenchOwner();
    workbenchBusy = true;
    try { const result = await api.etfRun(event.target.value); if (current()) etfState.result = result; }
    catch (error) { if (current()) state.error = error.message; safeLog('etf_paper_detail_failed'); }
    finally { if (current()) { workbenchBusy = false; render(); } }
    return;
  }
  if (event.target.closest?.('.intel-page') && await intelController.handle(event)) return;
  const target = event.target;
  const questionForm = target.closest?.('[data-question-form]');
  if (questionForm) { const question = state.detail?.questions?.find(q => q.id === questionForm.dataset.questionForm); if (question) captureQuestionForm(questionForm, questionDrafts, state.detail.id, question); }
  if (target.matches?.('[data-nav-move-session]')) { const mode = state.route.page; sessionActions.sessionMenu = null; await conversationNavigation.moveSession(mode, target.dataset.navMoveSession, target.value); return; }
  if('hotMaterial' in (target.dataset||{})){hotController.selectMaterial(target.value,target.checked);return;}

  if (await clawActions.handleChange(target)) return;
  if (sessionActions.handleChange(target)) return;
  if ('connectionStatus' in (target.dataset || {})) applyConnectionWorkspaceFilters(target.closest('[data-connection-workbench]'));
  if ('researchSource' in target.dataset && !target.closest?.('[data-rwb-react-fingpt]')) {
    if (target.tagName === 'SELECT') { if (target.value) controller.setSourceScope([target.value]); }
    else { const values = target.checked ? [...state.sourceScope, target.dataset.researchSource] : state.sourceScope.filter(s => s !== target.dataset.researchSource); if (values.length) controller.setSourceScope(values); }
    render();
  }
  if (handleSpecialistBudgetChange(target, controller)) { render(); return; }
  if (target.id === 'research-depth' && !target.closest?.('[data-rwb-react-fingpt]')) { controller.setResearchMode(target.value); render(); }
  if (target.id === 'research-as-of' && !target.closest?.('[data-rwb-react-fingpt]')) { controller.setResearchAsOf(target.value); render(); }
  if (target.id === 'workspace-select' && !workbench) { selectedWorkspace = target.value; render(); }
  if ('quickCategory' in target.dataset) { quickCategory = target.value; render(); }
  if (target.id === 'skill-select' && !target.closest?.('[data-rwb-react-fingpt]')) { if (target.value) await capabilityActions.selectCapability(target.value); else { controller.setCapability(null); render(); } }

  if ('capSource' in target.dataset) { capabilityState.source = target.value; render(); }
  if ('capCategory' in target.dataset) { capabilityState.category = target.value; render(); }
  if ('capStatus' in target.dataset) { capabilityState.status = target.value; render(); }
  if ('dataCategory' in target.dataset) { capabilityState.category = target.value; render(); }
  if ('dataMarket' in target.dataset) { capabilityState.dataMarket = target.value; render(); }
  if ('dataStatus' in target.dataset) { capabilityState.dataStatus = target.value; render(); }
  if ('dataAuth' in target.dataset) { capabilityState.dataAuth = target.value; render(); }
  if (await mcpController.handleChange(target)) return;
  if (target.closest('#cap-editor-form')) capabilityActions.captureEditor();
  if (target.id === 'cap-import-file' && target.files?.length) await capabilityController.import(target.files[0]);
  if ('autoFormats' in target.dataset) { controller.setFormats(target.checked ? null : []); render(); }
  if ('format' in target.dataset) {
    const selected = [...root.querySelectorAll('[data-format]:checked')].map((input) => input.dataset.format);
    controller.setFormats(selected); render();
    root.querySelector('.format-picker')?.setAttribute('open', '');
  }
  if (target.id === 'provider' || target.name === 'credential_mode') { syncModelForm(target.closest('form'), { clearKey: true }); target.closest('form').dataset.dirty = 'true'; }
  if (target.id === 'settings-model' && target.value) {
    try { const selected = JSON.parse(target.value); document.querySelector('#provider').value = selected.provider; document.querySelector('#model-id').value = selected.model; syncModelForm(target.closest('form'), { clearKey: true }); target.closest('form').dataset.dirty = 'true'; }
    catch { safeLog('invalid_model_selection'); }
  }
  if (target.id === 'model-select' && target.value && !target.closest?.('[data-rwb-react-fingpt]')) {
    await configureComposerModel(target.value);
  }
  if (target.id === 'file-input' && target.files?.length) await uploadFiles([...target.files]);
});

root.addEventListener('toggle', (event) => {
  if (inReactPhase3OwnedDom(event.target)) return;
  if (state.route.page === 'aihot' && event.target.isConnected && event.target.dataset?.aihotMonth) aihotController.toggleMonth(event.target.dataset.aihotMonth, event.target.open);
  if (state.route.page === 'aihot' && event.target.isConnected && event.target.matches?.('.aihot-faces[open]')) {
    const popup = event.target.querySelector('.aihot-participants');
    const box = event.target.querySelector('summary').getBoundingClientRect();
    if (popup) {
      const width = Math.min(280, window.innerWidth - 16);
      Object.assign(popup.style, { position: 'fixed', width: `${width}px`, left: `${Math.min(Math.max(8, box.left), window.innerWidth - width - 8)}px`, top: `${window.innerHeight - box.bottom > 260 ? box.bottom + 6 : Math.max(8, box.top - 266)}px` });
    }
  }
}, true);

root.addEventListener('error', (event) => {
  if (inReactPhase3OwnedDom(event.target)) return;
  if (event.target.matches?.('.aihot-page img')) event.target.hidden = true;
}, true);

const uploadFiles = createUploadHandler({
  state, ensureSession,
  upload: (id, files) => controller.action(() => api.upload(id, files)),
  accept: (id, files) => controller.addAttachmentsForSession(id, files),
  notify: message => { state.error = message; render(); },
  logger: safeLog,
});

root.addEventListener('dragstart', event => {
  const row = event.target.closest?.('[data-nav-sortable]');
  if (!row || event.target.closest?.('button') || conversationNavigation.state(state.route.page)?.busy) return;
  event.dataTransfer?.setData('application/x-rwb-navigation', JSON.stringify({ mode: state.route.page, group: row.dataset.navSortable, entity: { kind: row.dataset.navEntity, id: row.dataset.navId } }));
});
root.addEventListener('dragover', event => {
  const row = event.target.closest?.('[data-nav-sortable]'); if (!row || ![...(event.dataTransfer?.types || [])].includes('application/x-rwb-navigation')) return;
  event.preventDefault(); event.dataTransfer.dropEffect = 'move'; row.classList.add('nav-drop-target');
});
root.addEventListener('dragleave', event => event.target.closest?.('[data-nav-sortable]')?.classList.remove('nav-drop-target'));
root.addEventListener('drop', async event => {
  const row = event.target.closest?.('[data-nav-sortable]'); if (!row || ![...(event.dataTransfer?.types || [])].includes('application/x-rwb-navigation')) return;
  event.preventDefault(); row.classList.remove('nav-drop-target');
  try {
    const source = JSON.parse(event.dataTransfer.getData('application/x-rwb-navigation'));
    if (source.mode !== state.route.page || source.group !== row.dataset.navSortable) return;
    await conversationNavigation.reorder(source.mode, source.group, source.entity, { kind: row.dataset.navEntity, id: row.dataset.navId });
  } catch { safeLog('navigation_drop_rejected'); }
});
root.addEventListener('dragover', (event) => {
  if (!event.target.closest('[data-dropzone]')) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
});

root.addEventListener('drop', (event) => {
  if (!event.target.closest('[data-dropzone]')) return;
  event.preventDefault();
  void uploadFiles([...(event.dataTransfer?.files || [])]);
});

root.addEventListener('paste', (event) => {
  if (!event.target.closest('[data-paste-support]')) return;
  const files = [...(event.clipboardData?.files || [])];
  if (!files.length) return;
  event.preventDefault();
  void uploadFiles(files);
});

root.addEventListener('submit', async (event) => {
  if (inReactPhase3OwnedDom(event.target)) return;
  if (event.target.closest?.('[data-research-bots]') && await researchBots.handle(event)) return;
  if (eventResearch.owns(event) && await eventResearch.handle(event)) return;
  if (event.target.matches?.('[data-report-directory-filter]')) {
    event.preventDefault(); const values = new FormData(event.target);
    const params = new URLSearchParams({ q: String(values.get('q') || '').slice(0, 120), status: String(values.get('status') || 'all') });
    history.pushState(null, '', `#/reports?${params}`); await showRoute(); return;
  }

  if (event.target.closest?.('.scenario-panel') && await scenarioController.handle(event)) return;
  if (event.target.closest?.('.discovery-page') && await discoveryController.handle(event)) return;
  if (event.target.closest?.('[data-dossier-workspace]') && await dossierController.handle(event)) return;

  if (state.route.page === 'market' && await marketController.handleSubmit(event)) return;
  if (event.target.matches?.('[data-asset-select]')) {
    event.preventDefault(); const data = new FormData(event.target);
    location.hash = assetHref(normalizeAssetSymbol(String(data.get('asset') || '').trim()), String(data.get('asset_type') || 'stock'), state.route.assetView || 'overview'); return;
  }
  if (event.target.matches?.('[data-asset-list-filter]')) { event.preventDefault(); return; }
  if (event.target.matches?.('[data-asset-watchlist-create]')) {
    event.preventDefault(); const name = String(new FormData(event.target).get('name') || '').trim(); if (!name) return;
    try {
      await api.createWatchlist({ name });
      event.target.reset?.();
      state.error = '';
      success = '';
      await loadAssetWorkspace(workbenchOwner(), { reload: true });
    } catch (error) {
      state.error = error.message;
      safeLog('asset_watchlist_create_failed');
    }
    render();
    return;
  }

  if(event.target.matches?.('[data-news-form]')) {
    event.preventDefault(); await aihotController.management.submit(event.target,event.submitter);return;
  }
  if (event.target.matches?.('[data-etf-replay]')) {
    event.preventDefault();
    if (workbenchBusy) return;
    const file = new FormData(event.target).get('snapshot');
    if (!file || file.size > 8 * 1024 * 1024) { state.error = '输入文件须小于 8 MiB'; render(); return; }
    const current = workbenchOwner();
    workbenchBusy = true; state.error = ''; render();
    try {
      const body = JSON.parse(await file.text());
      if (!current()) return;
      const result = await api.etfReplay(body, crypto.randomUUID());
      if (!current()) return;
      etfState.result = result;
      await loadWorkbench();
    } catch (error) { if (current()) state.error = error.message; safeLog('etf_paper_replay_failed'); }
    finally { if (current()) { workbenchBusy = false; render(); } }
    return;
  }
  if (event.target.closest?.('.intel-page') && await intelController.handle(event)) return;
  event.preventDefault();
  if(event.target.matches('[data-hot-form]')){await hotController.submit(event.target);return;}
  safeLog('document_form_dispatch', { status: event.target.id === 'document-edit-form' ? 'document' : 'other' });
  if (event.target.matches('[data-nav-project-form]')) {
    const mode = state.route.page; const editor = conversationNavigation.state(mode).editor;
    if (editor) {
      const saved = await conversationNavigation.projectSave(mode, String(new FormData(event.target).get('name') || ''), editor.id);
      if (saved && state.route.page === mode) root.querySelector('[data-nav-project-create]')?.focus({ preventScroll: true });
    }
    return;
  }
  if (await clawActions.handleSubmit(event.target)) return;
  if (await sessionActions.handleSubmit(event.target)) return;
  if (event.target.matches('[data-framework-bot-form]')) { await sendFrameworkQuestion(frameworkBot.draft); return; }
  if (await mcpController.handleSubmit(event.target)) return;
  if (event.target.matches('[data-delivery-channel-form]')) {
    await automationForms.saveDeliveryChannel(event.target);
    return;
  }
  if (event.target.matches('[data-automation-form]')) {
    await automationForms.saveAutomation(event.target);
    return;
  }
  if (event.target.matches('[data-report-schedule-form]')) {
    await automationForms.saveReportSchedule(event.target);
    return;
  }
  if (event.target.matches('[data-asset-observation]')) {
    const formData = new FormData(event.target);
    const nextAsset = normalizeAssetSymbol(formData.get('asset') || state.route.asset || assetBridge.assetDataHub.state.symbol || '');
    await assetBridge.assetDataHub.activate(
      { ...state.route, asset: nextAsset || state.route.asset },
      { fallbackSymbol: nextAsset, refresh: true },
    );
    render();
    return;
  }
  if (event.target.matches('[data-watchlist-item]') && !event.target.hasAttribute('data-react-managed')) {
    await assetForms.addWatchlistItem(event.target);
    return;
  }
  if (event.target.matches('[data-asset-note]')) {
    await assetForms.saveNote(event.target);
    return;
  }
  if (event.target.matches('[data-asset-alert]')) {
    await assetForms.saveAlert(event.target);
    return;
  }
  if (event.target.matches('[data-workbench-query]')) {
    if (workbenchBusy) return;
    const current = workbenchOwner();
    const section = state.route.section;
    const query = readWorkbenchQuery(event.target);
    workbenchDrafts.set(section === 'indexes' ? query.capability : section, query);
    workbenchBusy = true; state.error = ''; render();
    try {
      let record = await startWorkbenchQuery(api, section, query, workbenchQueries, current);
      if (!current()) return;
      workbenchQueries = [...workbenchQueries.filter(item => item.id !== record.id), record]; render();
      for (let attempt = 0; attempt < 80 && record.status === 'running' && current(); attempt++) {
        await new Promise(resolve => setTimeout(resolve, 500));
        if (!current()) return;
        record = await api.dataQuery(record.id);
        if (!current()) return;
        workbenchQueries = [...workbenchQueries.filter(item => item.id !== record.id), record]; render();
      }
      if (section === 'indexes' && record.status === 'completed') {
        await loadIndexPreview(record, current);
        if (!current()) return;
        if (['complete', 'snapshot', 'partial'].includes(record.dataset?.status) && record.dataset.row_count > 0) success = '指数快照已生成。';
      } else if (record.status === 'completed') success = '真实数据快照已生成，可交给 FinGPT 或 Claw。';
      else if (record.status === 'failed') state.error = `查询失败：${record.failure_code || '未知错误'}`;
    } catch (error) { if (current()) state.error = error.message; safeLog('business_query_failed', { section, code: error.code || 'request_failed' }); }
    finally { if (current()) { workbenchBusy = false; render(); } }
    return;
  }
  if (event.target.id === 'cap-editor-form') { capabilityActions.captureEditor(); await capabilityController.save(); return; }
  if (event.target.id === 'cap-copy-form') { await capabilityController.copy(); return; }
  if (event.target.id === 'cap-creation-form') {
    const result = await controller.createCapabilitySession(capabilityState.kind, capabilityState.goal.trim());
    if (result?.id) { capabilityController.close(); await showRoute(); await loadCatalog(['sessions']); }
    return;
  }
  if (await sessionActions.handleSubmit(event.target)) return;
  if (event.target.dataset.questionForm) {
    const id = state.detail?.id; const question = state.detail?.questions?.find((item) => item.id === event.target.dataset.questionForm);
    if (!id || !question?.items?.length) return;
    if (state.busy) return;
    captureQuestionForm(event.target, questionDrafts, id, question);
    let answers;
    try { answers = collectQuestionGroup(questionDrafts, id, question); }
    catch (error) { state.error = error.message; render(); return; }
    const result = await controller.action(() => api.answer(id, question.id, answers));
    if (result) { questionDrafts.delete(questionStateKey(id, question.id)); render(); }
  }
  if (event.target.id === 'composer') {
    if (state.route.page === 'claw' && !state.detail?.execution_context && (composerMenu.entry || composerSlashQuery(state.draft) !== null)) { if (!composerMenu.entry) composerMenu = openComposerMenu('slash', 'root', composerSlashQuery(state.draft)); render(); return; }
    if (state.route.page !== 'claw' && state.draft.trimStart().startsWith('/')) { slashOpen = true; slashIndex = 0; render(); return; }
    if (!state.draft.trim() || state.busy || slashOpen) return;
    const blocked = sendBlockReason();
    if (blocked) { state.error = blocked; render(); return; }
    if (await ensureSession()) { await controller.send(); await loadCatalog(['sessions']); }
  }
  if (event.target.id === 'tabbit-settings-form') {
    const values = new FormData(event.target);
    const instance = String(values.get('instance_id') || '').trim();
    const result = await controller.action(() => api.configureTabbit({
      browser_enabled: values.get('browser_enabled') === 'on',
      web_fetch_enabled: values.get('web_fetch_enabled') === 'on',
      instance_id: instance || null,
    }), { refreshAfter: false });
    if (result) { success = 'Tabbit 配置已保存；Runtime 空闲并重启后应用。'; await loadCatalog(['tabbit']); }
    return;
  }
  if (event.target.id === 'settings-form') {
    const values = new FormData(event.target);
    // Every submit clears the password, including payload-validation failures.
    document.querySelector('#api-key').value = '';
    let payload;
    try { payload = modelConfigurationPayload(values); }
    catch (error) { values.delete('api_key'); state.error = error.message; render(); return; }
    values.delete('api_key');
    const result = await controller.action(() => {
      const pending = api.configure(payload); delete payload.api_key; return pending;
    }, { refreshAfter: false });
    if (result?.configured) { delete root.querySelector('#settings-form')?.dataset.dirty; success = '配置已保存，新会话使用此模型；真实推理待测试。API Key 不会回填。'; await loadCatalog(['runtime', 'models']); }
  }
  if (event.target.matches('[data-connection-config]')) {
    const sourceId = event.target.dataset.connectionConfig;
    const values = new FormData(event.target);
    let payload;
    try { payload = buildConfigurationPayload(sourceId, values); }
    catch (error) { state.error = error.message; render(); return; }
    event.target.querySelectorAll('input[type="password"]').forEach((input) => { input.value = ''; });
    const submit = () => {
      const pending = api.saveSourceConfiguration(sourceId, payload);
      forgetConfigurationSecrets(payload);
      for (const key of [...values.keys()]) if (/(?:password|token|api_key|cj_key)$/i.test(key)) values.delete(key);
      return pending;
    };
    const result = await controller.action(submit, { refreshAfter: false });
    if (result) {
      delete sourceAuthCheckOverrides[sourceId];
      success = `${catalog.connections.sources.find((item) => item.id === sourceId)?.name || sourceId} 配置已保存；秘密不会回填。`;
      await loadCatalog(['connections', 'dataCatalog', 'tools', 'integrations']);
      await loadConnectionConfiguration(sourceId);
    }
  }
  if (event.target.matches('[data-migration-confirm]')) {
    const values = new FormData(event.target); const sourceIds = values.getAll('source_ids').map(String);
    if (!sourceIds.length || values.get('confirm') !== 'on') { state.error = '请选择迁移目标并完成二次确认。'; render(); return; }
    const result = await controller.action(() => api.migrateConnections({ source_ids: sourceIds, confirm: true }), { refreshAfter: false });
    if (result) { migrationOpen = false; success = '旧配置已写入系统凭据库并完成回读验证。'; await loadCatalog(['connections', 'dataCatalog', 'tools', 'integrations']); }
  }
});

let questionAdvanceUntil = 0;
let questionAdvanceKey = '';
root.addEventListener('pointerdown', event => {
  const form = event.target.closest?.('.codex-question-option')?.closest('[data-question-form]');
  if (form && questionAdvanceKey === questionStateKey(form.dataset.qSession, form.dataset.questionForm) && (event.detail > 1 || performance.now() < questionAdvanceUntil)) event.preventDefault();
});
root.addEventListener('click', async (event) => {
  if (isReactPhase3OwnedEvent(event)) return;
  if (event.target.closest?.('[data-research-bots]') && await researchBots.handle(event)) return;
  if (sidebarOpen && closesSecondaryDrawer(event)) { sidebarOpen=false; render(); focusSidebarControl(document,true); return; }
  if (eventResearch.owns(event) && await eventResearch.handle(event)) return;
  if (event.target.closest?.('.scenario-panel') && await scenarioController.handle(event)) return;
  const packConfigure = event.target.closest?.('[data-pack-configure]');
  if (packConfigure?.dataset?.packConfigure) {
    event.preventDefault();
    await scenarioController.open({scenario:packConfigure.dataset.packConfigure,mode:'fingpt',question:'',as_of:'',material_sessions:catalog.sessions});
    return;
  }
  const scenarioAction = event.target.closest?.('[data-scenario-open], [data-workbench-handoff]');
  if (scenarioAction) {
    const activeAsset = normalizeAssetSymbol(state.route.asset || assetBridge.assetDataHub.state.symbol || '');
    const launch = scenarioLaunchContext({ assetPage:assetBridge.isAssetPage(), route:state.route, observation: activeAsset ? { asset: activeAsset, asset_type: state.route.assetType || 'stock' } : null, observations: [], detail:state.detail, draft:state.draft, researchAsOf:state.researchAsOf }, scenarioAction.dataset);
    if (launch) {
      event.preventDefault();
      if (launch.error) { state.error = launch.error; render(); }
      else await scenarioController.open({...launch.context,material_sessions:catalog.sessions});
      return;
    }
  }
  if (event.target.closest?.('[data-dossier-workspace]') && await dossierController.handle(event)) return;
  if (state.route.page === 'market' && await marketController.handleClick(event)) return;
  if (await assetBridge.handleClick(event)) return;

  const commandTrigger = event.target.closest?.('[data-cm-open]');
  if (state.route.page === 'claw' && commandTrigger && Object.hasOwn(commandTrigger.dataset, 'cmOpen')) {
    if (commandTrigger.disabled || state.detail?.execution_restricted) return;
    const view = commandTrigger.dataset.cmOpen;
    if (composerMenu.entry && composerMenu.view === view) closeComposerMenu();
    else {
      composerMenu = openComposerMenu('add', view);
      slashOpen = false; tabbitOpen = false; tabbitCandidates = []; tabbitRequest += 1;
      root.querySelectorAll('.composer-model-menu[open], .composer-more[open]').forEach(item => { item.open = false; });
      safeLog('claw_composer_menu_opened'); focusComposerMenu();
    }
    return;
  }
  if (state.route.page === 'claw' && event.target.closest?.('#claw-composer-menu')) {
    if (event.target.closest('[data-cm-back]')) backComposerMenu();
    else if (event.target.closest('[data-cm-done]')) closeComposerMenu(true);
    else {
      const button = event.target.closest('[data-cm-row]');
      if (button && !button.disabled) { composerMenu.index = Number(button.dataset.cmRow); await activateComposerRow(currentComposerRows()[composerMenu.index]); }
    }
    return;
  }
  if (composerMenu.entry && !event.target.closest?.('#claw-composer-menu') && !(composerMenu.entry === 'slash' && event.target.id === 'prompt')) { composerMenu = closedComposerMenu(); render(); }

  if (searchOpen && !event.target.closest?.('.search-popover, [data-toggle-search]')) {
    event.preventDefault(); event.stopPropagation(); closeGlobalSearch(); return;
  }
  const closeSearchButton = event.target.closest?.('[data-close-search]');
  if (closeSearchButton && Object.hasOwn(closeSearchButton.dataset, 'closeSearch')) { closeGlobalSearch(); return; }
  const questionOption = event.target.closest?.('.codex-question-option');
  const questionInput = questionOption?.querySelector?.('input');
  if (questionInput) {
    const input = questionInput;
    const form = questionOption.closest('[data-question-form]');
    const question = state.detail?.questions?.find(item => item.id === form?.dataset.questionForm);
    const key = form && questionStateKey(form.dataset.qSession, form.dataset.questionForm);
    if (!question || form.dataset.qSession !== state.detail.id || state.busy || event.detail > 1 || (event.detail > 0 && key === questionAdvanceKey && performance.now() < questionAdvanceUntil)) { event.preventDefault(); return; }
    // Checkboxes keep native toggle/keyboard semantics; change captures their draft.
    if (input?.type !== 'radio') return;
    if (event.target !== input) { event.preventDefault(); input.checked = true; }
    try {
      captureQuestionForm(form, questionDrafts, state.detail.id, question);
      const next = Number(form.dataset.qIndex) < question.items.length - 1;
      if (next) {
        actionQuestion(questionDrafts, state.detail.id, question, 'next');
        questionAdvanceKey = key;
        questionAdvanceUntil = performance.now() + 300;
        safeLog('question_option_advanced');
      }
      state.error = ''; render();
      const nextForm = [...root.querySelectorAll('[data-question-form]')].find(item => item.dataset.questionForm === question.id);
      if (next) nextForm?.querySelector('legend')?.focus({ preventScroll: true });
      else [...(nextForm?.querySelectorAll('input[type="radio"]') || [])].find(item => item.value === input.value)?.focus({ preventScroll: true });
    } catch (error) { safeLog('question_option_failed'); state.error = error.message || '无法保存选项，请重试。'; render(); }
    return;
  }
  const modelMenu = root.querySelector('.composer-model-menu[open]');
  if (modelMenu && !event.target.closest?.('.composer-model-menu')) modelMenu.open = false;
  const legacyComposerMenu = root.querySelector('.composer-more[open]');
  if (legacyComposerMenu && !event.target.closest?.('.composer-more')) legacyComposerMenu.open = false;
  const modelChoice = event.target.closest?.('[data-composer-model]');
  if (modelChoice && Object.hasOwn(modelChoice.dataset, 'composerModel')) {
    if (modelChoice.disabled) return;
    const picker = modelChoice.closest('.composer-model-menu'); if (picker) picker.open = false;
    await configureComposerModel(modelChoice.dataset.composerModel); return;
  }
  const answerAction = event.target.closest?.('[data-claw-answer-action]');
  if (answerAction && Object.hasOwn(answerAction.dataset, 'clawAnswerAction')) {
    const index = Number(answerAction.dataset.answerIndex);
    const detail = state.detail;
    if (answerAction.disabled || detail?.mode !== 'claw' || answerAction.dataset.answerSession !== detail.id || !Number.isInteger(index) || index < 0 || detail.messages?.[index]?.role !== 'assistant') return;
    const message = detail.messages[index];
    const action = answerAction.dataset.clawAnswerAction;
    const ticket = pageGeneration;
    try {
      if (action === 'download') downloadAnswer(message.text);
      else if (action === 'share') {
        await copyResearchText(globalThis.location.href);
        if (ticket === pageGeneration && answerAction.isConnected) { answerAction.title = '已复制本机链接'; answerAction.setAttribute('aria-label', '已复制本机链接'); }
      } else if (['sources', 'files', 'process'].includes(action)) {
        contextTab = { sources: 'datasets', files: 'files', process: 'activity' }[action];
        contextCollapsed = false; contextOpen = window.matchMedia('(max-width: 1050px)').matches; sidebarOpen = false; render();
        root.querySelector('.context-tabs [aria-selected="true"]')?.focus();
      } else if (action === 'retry') {
        const blocked = retryBlockReason();
        if (detail.execution_restricted || blocked) throw new Error(blocked || '此执行会话不能重新发起研究，请返回原对话操作。');
        const source = detail.messages.slice(0, index).findLast(item => item.role === 'user');
        if (source?.text) { controller.setDraft(source.text); await controller.send(); }
      }
    } catch (error) { safeLog('claw_answer_action_failed'); if (ticket === pageGeneration) { state.error = error.message || '操作失败，请重试。'; render(); } }
    return;
  }
  const copy = event.target.closest?.('[data-copy-message]');
  if (copy && Object.hasOwn(copy.dataset,'copyMessage')) {
    const index = Number(copy.dataset.copyMessage);
    const detail = state.detail;
    if (copy.dataset.copySession !== detail?.id || !Number.isInteger(index) || index < 0 || detail.messages?.[index]?.role !== 'assistant') return;
    const ticket = pageGeneration;
    try { await copyResearchText(detail.messages[index].text); if (ticket === pageGeneration && copy.isConnected) { copy.title = '已复制'; copy.setAttribute('aria-label', '已复制回复'); } }
    catch (error) { if (ticket === pageGeneration) { state.error = error.message; render(); } }
    return;
  }
  if (state.route.page === 'aihot') {
    const sourceEdit=event.target.closest?.('[data-news-source]');
    if(sourceEdit){await aihotController.management.action('source.detail',{id:sourceEdit.dataset.newsSource});return;}
    if(event.target.closest?.('[data-news-new]')){aihotController.management.state.selection=null;aihotController.management.state.draft=null;aihotController.management.state.preview=null;render();return;}
    root.querySelectorAll('.aihot-faces[open]').forEach(item => { if (!item.contains(event.target)) item.open = false; });
    const readingAnchor=event.target.closest?.('.aihot-page a[href^="#/aihot/"]');
    if(readingAnchor && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && event.button===0) {
      if(readingAnchor.hasAttribute('data-aihot-back')) { event.preventDefault();location.hash=aihotController.back(); }
      else aihotController.prepareLink(readingAnchor.getAttribute('href'));
      return;
    }
    if (event.target.closest?.('[data-aihot-group]')) { await aihotController.loadGroup(); return; }
    const copyKind = event.target.closest?.('[data-aihot-copy]')?.dataset.aihotCopy;
    if (copyKind) { await aihotController.copy(copyKind); return; }
    if (event.target.closest?.('[data-aihot-download]')) { aihotController.download(); return; }
    const storyFilter = event.target.closest?.('[data-aihot-filter]')?.dataset.aihotFilter;
    const storyOrder = event.target.closest?.('[data-aihot-order]')?.dataset.aihotOrder;
    if (storyFilter || storyOrder) { aihotController.setStoryView({filter:storyFilter,order:storyOrder}); return; }
    if (event.target.closest?.('[data-aihot-refresh]')) { await aihotController.refresh(); return; }
    const jump = event.target.closest?.('[data-aihot-jump]');
    if (jump) {
      event.preventDefault();
      const target = document.getElementById(jump.dataset.aihotJump);
      if (target?.tagName === 'DETAILS') target.open = true;
      document.querySelector('.aihot-outline-dialog')?.close();
      target?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
      return;
    }
    if (event.target.closest?.('[data-aihot-outline]')) { document.querySelector('.aihot-outline-dialog')?.showModal(); return; }
    if (event.target.closest?.('[data-aihot-outline-close]')) { document.querySelector('.aihot-outline-dialog')?.close(); return; }
    const month = event.target.closest?.('[data-aihot-month-retry]')?.dataset.aihotMonthRetry;
    if (month) { await aihotController.loadMonth(month); return; }
  }
  if (event.target.closest?.('.discovery-page')) {
    const action = event.target.closest?.('[data-discovery-action]')?.dataset.discoveryAction;
    if (await discoveryController.handle(event)) {
      if (['research', 'tracking', 'source', 'tracking-new', 'research-new', 'history-status'].includes(action)) root.querySelector('#discovery-drawer-title')?.focus({ preventScroll: true });
      if (action === 'close') root.querySelector('[data-discovery-action="research"]')?.focus({ preventScroll: true });
      return;
    }
  }
  if (event.target.closest?.('.intel-page')) {
    const action = event.target.closest?.('[data-intel-action]')?.dataset.intelAction;
    if (await intelController.handle(event)) {
      if (['event', 'report'].includes(action)) document.querySelector('#intel-detail-title')?.focus({ preventScroll: true });
      if (action === 'close') focusModuleSelection(document);
      return;
    }
  }
  const recipe = event.target.closest?.('[data-research-recipe]')?.dataset.researchRecipe;
  if (recipe && researchRecipes[recipe]) { if (state.busy) return; controller.setDraft(researchRecipes[recipe] + '\n' + state.draft); render(); root.querySelector('#prompt')?.focus(); return; }
  const clickTarget = event.target;
  const clickedNavigationRect = clickTarget?.closest?.('.session-row, .nav-project-row')?.getBoundingClientRect?.();
  const hotAction=clickTarget?.closest?.('[data-hot-action]');
  if(hotAction?.dataset?.hotAction){await hotController.action(hotAction);return;}
  const modelAction = clickTarget?.closest?.('[data-model-clear], [data-model-test]')?.dataset;
  if (modelAction && 'modelClear' in modelAction) {
    if (!catalog.runtime?.model) { state.error = '当前模型未知，请先刷新 Runtime 状态。'; render(); return; }
    if (!(await confirmDialog.confirm('清除专属模型凭据？后续模型请求将不可用，已有会话仍保留。'))) return;
    const form = root.querySelector('#settings-form');
    const values = new FormData(form); form.querySelector('#api-key').value = '';
    values.delete('api_key');
    let payload;
    try { payload = modelConfigurationPayload(values, { clear: true }); }
    catch (error) { state.error = error.message; render(); return; }
    const result = await controller.action(() => api.configure(payload), { refreshAfter: false });
    if (result?.configured) { success = '模型凭据已清除。'; await loadCatalog(['runtime']); }
    return;
  }
  if (modelAction && 'modelTest' in modelAction) {
    const result = await controller.action(() => api.testModel(), { refreshAfter: false });
    if (result) { if (result.status === 'passed') success = '真实生成已收到最终文本；工具调用需单独验证。'; else state.error = `真实生成测试失败：${result.code || 'model_generation_failed'}`; await loadCatalog(['runtime']); }
    return;
  }
  const frameworkAnchor = clickTarget?.closest?.('[data-framework-anchor]');
  const frameworkAnchorId = frameworkAnchor?.dataset?.frameworkAnchor;
  if (frameworkAnchorId) {
    event.preventDefault?.();
    const anchor = frameworkAnchorId;
    history.replaceState(null, '', frameworkAnchor.getAttribute('href'));
    state.route.frameworkTab = anchor; render();
    requestAnimationFrame(() => scrollFrameworkTarget(anchor, matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'));
    return;
  }
  if (clickTarget?.matches?.('[data-nav-project-backdrop]')) { closeProjectEditor(); return; }
  if (clickTarget?.matches?.('[data-mcp-dialog-backdrop]')) {
    mcpController.closeDialog(); return;
  }
  if (clickTarget?.matches?.('[data-capability-dialog-backdrop]')) {
    capabilityActions.closePreview(); return;
  }
  if (clickTarget?.matches?.('[data-dialog-backdrop]')) {
    sessionActions.closeBackdrop();
    return;
  }
  const modeMenuState = conversationNavigation.state(state.route.page);
  if (modeMenuState?.menu && !clickTarget?.closest?.('.nav-project-menu') && !clickTarget?.closest?.('[data-nav-project-menu]')) { modeMenuState.menu = null; render(); }
  sessionActions.dismissOutsideMenu(clickTarget);
  const button = clickTarget?.closest?.('button'); if (!button || button.disabled || button.getAttribute?.('aria-disabled') === 'true') return;
  const data = button.dataset;
  const mode = state.route.page;
  const nav = conversationNavigation.state(mode);
  if (['qPage', 'qClose', 'qOpen', 'qSkip'].some(name => name in data)) {
    const form = button.closest('[data-question-form]');
    const question = state.detail?.questions?.find(q => q.id === form?.dataset.questionForm);
    if (!question || form.dataset.qSession !== state.detail.id || state.busy) return;
    questionAdvanceUntil = 0; questionAdvanceKey = '';
    captureQuestionForm(form, questionDrafts, state.detail.id, question);
    actionQuestion(questionDrafts, state.detail.id, question, data.qPage || ('qClose' in data ? 'close' : 'qOpen' in data ? 'open' : 'skip'));
    state.error = ''; render();
    const nextForm = [...root.querySelectorAll('[data-question-form]')].find(f => f.dataset.questionForm === question.id);
    nextForm?.querySelector('legend, [data-q-open], textarea')?.focus?.({ preventScroll: true }); return;
  }
  if (nav && 'navMoveMenu' in data && sessionActions.sessionMenu?.id === data.navMoveMenu) {
    sessionActions.openProjectMenu(button, true); return;
  }
  if (nav && 'navMoveClose' in data && sessionActions.sessionMenu) { sessionActions.sessionMenu.move = null; render(); document.querySelector('[data-nav-move-menu]')?.focus({ preventScroll: true }); return; }
  if (nav && 'navMoveTarget' in data) {
    const row = catalog.sessions.find(item => item.id === data.navSession && item.mode === mode);
    if (!row || sessionActions.sessionMenu?.id !== row.id || !nav.projects.some(item => item.id === data.navMoveTarget && !item.archived)) return;
    if ((row.project_id || 'default') !== data.navMoveTarget) {
      const moved = await conversationNavigation.moveSession(mode, row.id, data.navMoveTarget);
      if (moved) conversationNavigation.revealSession(mode, row.id, catalog.sessions);
    }
    sessionActions.sessionMenu = null; render(); [...root.querySelectorAll('[data-session-menu]')].find(node => node.dataset.sessionMenu === row.id)?.focus?.({ preventScroll: true }); return;
  }
  if (nav && 'navRetry' in data) { await conversationNavigation.load(mode, true); return; }
  if (nav && 'navSection' in data) {
    const sections = new Set(nav.view.collapsedSections || []);
    if (sections.has(data.navSection)) sections.delete(data.navSection); else sections.add(data.navSection);
    conversationNavigation.view(mode, { collapsedSections: [...sections] }); render(); return;
  }
  if (nav && 'navMore' in data) { conversationNavigation.view(mode, { limit: nav.view.limit + 10 }); render(); return; }
  if (nav && 'navProjectToggle' in data) {
    const expanded = new Set(nav.view.expanded); if (expanded.has(data.navProjectToggle)) expanded.delete(data.navProjectToggle); else expanded.add(data.navProjectToggle);
    conversationNavigation.view(mode, { expanded: [...expanded] }); render(); return;
  }
  if (nav && 'navProjectMenu' in data) {
    nav.menu = nav.menu === data.navProjectMenu ? null : data.navProjectMenu;
    const rect = clickedNavigationRect || button.getBoundingClientRect(); nav.menuPosition = sessionMenuPosition(rect, { width: window.innerWidth, height: window.innerHeight });
    render(); document.querySelector('.nav-project-menu [role="menuitem"]')?.focus({ preventScroll: true }); return;
  }
  if (nav && 'navEditorClose' in data) { closeProjectEditor(); return; }
  if (nav && ('navProjectCreate' in data || 'navProjectRename' in data)) {
    const project = nav.projects.find(p => p.id === data.navProjectRename);
    nav.editor = project ? { id: project.id, name: project.name } : { name: '' }; nav.error = ''; nav.menu = null; sessionActions.sessionMenu = null; render(); document.querySelector('#nav-project-name')?.focus(); return;
  }
  if (nav && 'navPin' in data) {
    const saved = await conversationNavigation.pin(mode, { kind: data.navPin, id: data.navId });
    if (saved) {
      if (data.navPin === 'session') conversationNavigation.revealSession(mode, data.navId, catalog.sessions);
      else {
        const section = nav.metadata.pinned.some(item => item.kind === 'project' && item.id === data.navId) ? 'pinned' : 'projects';
        conversationNavigation.view(mode, { collapsedSections: (nav.view.collapsedSections || []).filter(item => item !== section) });
      }
    }
    sessionActions.sessionMenu = null; nav.menu = null; render();
    const selector = data.navPin === 'session' ? '[data-session-menu]' : '[data-nav-project-menu]';
    [...root.querySelectorAll(selector)].find(node => (node.dataset.sessionMenu || node.dataset.navProjectMenu) === data.navId)?.focus?.({ preventScroll: true });
    return;
  }
  if (nav && 'navOrder' in data) {
    await conversationNavigation.reorder(mode, data.navGroup, { kind: data.navEntity, id: data.navId }, Number(data.navOrder));
    sessionActions.sessionMenu = null; nav.menu = null; render();
    const selector = data.navEntity === 'session' ? '[data-session-menu]' : '[data-nav-project-menu]';
    [...root.querySelectorAll(selector)].find(node => (node.dataset.sessionMenu || node.dataset.navProjectMenu) === data.navId)?.focus?.({ preventScroll: true }); return;
  }
  if (nav && 'navProjectArchive' in data) { await conversationNavigation.archive(mode, data.navProjectArchive); return; }
  if (nav && 'navNewInProject' in data) { history.pushState(null, '', `#/${mode}?project=${encodeURIComponent(data.navNewInProject)}`); await showRoute(); controller.setDraft(''); render(); document.querySelector('#prompt')?.focus(); return; }

  if (await clawActions.handleClick(data)) return;
  if ('frameworkBotOpen' in data) { if (!frameworkEmbedBridge.ready(state.route.frameworkSlug, frameworkState.data?.snapshot?.revision)) return; frameworkBot.open = true; updateFrameworkBotSlot(); requestAnimationFrame(() => document.getElementById('framework-bot-input')?.focus()); return; }
  if ('frameworkBotClose' in data) { if (frameworkBot.errorCode === 'framework_snapshot_changed') { closeFrameworkStream(); closeFrameworkStream = () => {}; frameworkBot = { open: false, sessionId: '', draft: '', busy: false, error: '', errorCode: '', mode: 'explain' }; } frameworkBot.open = false; updateFrameworkBotSlot(); return; }
  if ('frameworkRetry' in data) { await loadFrameworkPage(); return; }
  if ('frameworkGap' in data) { frameworkBot.open = true; frameworkBot.draft = '请解释当前最重要的数据缺口，以及需要什么证据才能解除“待核验”。'; updateFrameworkBotSlot(); requestAnimationFrame(() => document.getElementById('framework-bot-input')?.focus()); return; }
  if ('frameworkVerify' in data) { await verifyFrameworkQuestion(frameworkBot.draft); return; }
  if (await mcpController.handleClick(data)) return;
  if ('localCategoryTarget' in data) {
    localIntegrationFilter.selectCategory(data.localCategoryTarget);
    return;
  }
  if ('officeAutoCancel' in data) {
    localIntegrationFilter.cancelConsent();
    return;
  }
  if ('officeAutoConsent' in data) {
    await officeAutoConsent.apply({
      requested: data.officeAutoConsent,
      currentlyEnabled: data.consentEnabled === 'true',
      confirmed: data.officeAutoConfirmed,
    });
    return;
  }
  if ('connectionGroup' in data) {
    const workbench = button.closest('[data-connection-workbench]');
    if (!workbench) return;
    workbench.dataset.activeGroup = data.connectionGroup;
    workbench.querySelectorAll('[data-connection-group]').forEach((tab) => {
      const selected = tab === button;
      tab.setAttribute('aria-selected', String(selected));
      tab.tabIndex = selected ? 0 : -1;
    });
    closeConnectionDrawer(workbench, { restoreFocus: false });
    applyConnectionWorkspaceFilters(workbench);
    return;
  }
  if ('connectionDetailClose' in data) {
    closeConnectionDrawer(button.closest('[data-connection-workbench]'));
    return;
  }
  if ('connectionSelect' in data) {
    const sourceId = data.connectionSelect;
    const source = catalog.connections.sources.find((item) => item.id === sourceId);
    const section = source?.group === 'local' ? 'local' : (sourceId === 'mysql' && state.route.settingsSection === 'knowledge') ? 'knowledge' : 'data';
    if ((section === 'data' || section === 'knowledge') && state.route.connectionId === sourceId && connectionDetailOpen) {
      connectionDetailOpen = false;
      render();
      return;
    }
    state.route.settingsSection = section;
    state.route.connectionId = sourceId;
    delete state.route.legacySettingsConnection;
    history.pushState(null, '', `#/settings/${section}?connection=${encodeURIComponent(sourceId)}`);
    invalidateConnectionConfigurationRequests();
    selectedConnectionConfiguration = connectionConfigurationCache[sourceId] || null; delete catalog.errors.connectionConfiguration; connectionDetailOpen = true; state.error = ''; render();
    if (section === 'data' || section === 'knowledge') {
      await loadConnectionConfiguration(sourceId);
      if (isActiveDataConnection(sourceId)) document.querySelector('#connection-title')?.focus?.({ preventScroll: true });
    } else {
      document.querySelector('#connection-title')?.focus?.({ preventScroll: true });
    }
    return;
  }
  if ('connectionCancel' in data) { delete sourceAuthCheckOverrides[data.connectionCancel]; await loadConnectionConfiguration(data.connectionCancel); return; }
  if ('connectionRemove' in data) {
    delete sourceAuthCheckOverrides[data.connectionRemove];
    await sourceConnections.remove(data.connectionRemove);
    return;
  }
  if ('integrationConsent' in data) {
    await sourceConnections.setConsent({
      sourceId: data.integrationConsent,
      currentlyEnabled: data.consentEnabled === 'true',
    });
    return;
  }
  if ('connectionProbe' in data) {
    await sourceConnections.probe(data.connectionProbe);
    return;
  }
  if ('verifySourceAuth' in data) {
    const sourceId = data.verifySourceAuth;
    delete sourceAuthCheckOverrides[sourceId];
    const outcome = await sourceConnections.verifyAuth(sourceId);
    if (outcome === 'failed') {
      sourceAuthCheckOverrides[sourceId] = {
        status: 'failed',
        message: state.error || '授权验证失败，请核对凭据或网络连接。',
        checked_at: new Date().toISOString(),
      };
      render();
    }
    return;
  }
  if ('localIntegrationsProbe' in data) {
    state.error = ''; success = ''; localIntegrationProbeBusy = true; render();
    try {
      const accepted = await api.probeLocalIntegrations(`local-integrations-${crypto.randomUUID()}`);
      if (typeof accepted?.id !== 'string' || !accepted.id) throw new Error('服务未返回有效的探测任务，请刷新后重试。');
      const current = await waitForLocalIntegrationProbe((probeId) => api.localIntegrationProbe(probeId), accepted.id);
      if (current.status !== 'completed' || !current.snapshot) throw new Error(current?.error?.message || '本机能力检测未完成。');
      await loadCatalog(['localIntegrations']);
      success = '本机能力状态已更新。';
    } catch (error) {
      state.error = error?.message || '本机能力检测失败，请重试。';
      safeLog('local_integration_probe_failed', { status: error?.code || error?.name || 'unknown' });
    } finally {
      localIntegrationProbeBusy = false; render();
    }
    return;
  }
  if ('localIntegrationVerify' in data) {
    const target = data.localIntegrationVerify;
    const labels = { excel: 'Excel', word: 'Word', powerpoint: 'PowerPoint', wind_excel: 'Wind Excel' };
    if (!(target in labels)) return;
    const verificationTicket = localIntegrationPollingGuard.begin();
    state.error = ''; success = ''; localVerificationTarget = target; render();
    try {
      const accepted = await api.verifyLocalIntegration(target, `local-verification-${target}-${crypto.randomUUID()}`);
      if (!localIntegrationPollingGuard.isCurrent(verificationTicket)) return;
      if (typeof accepted?.id !== 'string' || !accepted.id) throw new Error('服务未返回有效的验证任务，请刷新后重试。');
      const current = await waitForLocalIntegrationVerification(
        async (verificationId) => {
          if (!localIntegrationPollingGuard.isCurrent(verificationTicket)) return { status: 'cancelled' };
          const result = await api.localIntegrationVerification(verificationId);
          return localIntegrationPollingGuard.isCurrent(verificationTicket) ? result : { status: 'cancelled' };
        },
        accepted.id,
        { maxAttempts: 740, delay: 250 },
      );
      if (!localIntegrationPollingGuard.isCurrent(verificationTicket)) return;
      if (current.status !== 'completed') throw new Error(current?.error?.message || '本机真实验证未完成。');
      await loadCatalog(['localIntegrations']);
      if (!localIntegrationPollingGuard.isCurrent(verificationTicket)) return;
      success = current.outcome === 'available'
        ? `${labels[target]} 真实验证通过。`
        : `${labels[target]} 验证完成，请根据状态说明处理。`;
    } catch (error) {
      if (!localIntegrationPollingGuard.isCurrent(verificationTicket)) return;
      state.error = error?.message || '本机真实验证失败，请重试。';
      safeLog('local_integration_verification_failed', { status: error?.code || error?.name || 'unknown' });
    } finally {
      if (localIntegrationPollingGuard.isCurrent(verificationTicket)) {
        localVerificationTarget = ''; render();
      }
    }
    return;
  }
  if ('accountAdd' in data) {
    if (data.accountAdd && !isActiveDataConnection(data.accountAdd)) return;
    const accounts = Array.isArray(selectedConnectionConfiguration?.accounts) ? selectedConnectionConfiguration.accounts : [];
    selectedConnectionConfiguration = { ...(selectedConnectionConfiguration || {}), accounts: [...accounts, { id: `account-${accounts.length + 1}`, username: '' }] };
    render(); return;
  }
  if ('migrationReview' in data) {
    try { const preview = await api.connectionMigrationPreview(); catalog.connections.migration = preview; migrationOpen = true; delete catalog.errors.migration; }
    catch (error) { catalog.errors.migration = error.message; }
    render(); return;
  }
  if ('migrationCancel' in data) { migrationOpen = false; render(); return; }
  if (workbench && ('documentCreate' in data || 'documentOpen' in data)) {
    if ('documentCreate' in data && ['docx', 'xlsx', 'pptx'].includes(data.documentCreate) && state.detail?.id) {
      reactOverlays.doc = { creating: data.documentCreate, file: { name: '新文件' }, sessionId: state.detail.id, busy: false, error: '', draft: null };
      render();
      return;
    }
    if ('documentOpen' in data) {
      const file = state.detail?.files?.find((item) => item.id === data.documentOpen);
      const format = file?.name?.split('.').pop()?.toLowerCase();
      if (!file || !['docx', 'xlsx', 'pptx'].includes(format)) return;
      const editor = { file, sessionId: state.detail.id, busy: true, result: null, error: '' };
      reactOverlays.doc = editor;
      render();
      try {
        const result = await api.documentOperation(editor.sessionId, { format, operation: 'read', mode: 'file', file_id: file.id });
        if (reactOverlays.doc === editor && state.detail?.id === editor.sessionId) editor.result = result;
      } catch (error) {
        if (reactOverlays.doc === editor) editor.error = error.message;
      } finally {
        editor.busy = false;
        render();
      }
      return;
    }
  }
  if (await sessionActions.handleClick({ event, data, button, clickedNavigationRect })) return;
  if ('skillShortcut' in data) {
    if (['fingpt', 'claw', 'qa', 'specialist'].includes(state.route.page)) {
      await capabilityActions.selectCapability(data.skillShortcut);
    } else {
      closeGlobalSearch();
      await capabilityActions.handleClick({ skillDetail: data.skillShortcut });
    }
    return;
  }
  if (await capabilityActions.handleClick(data)) return;
  if ('tabbitRefresh' in data) { await loadCatalog(['tabbit']); return; }
  if ('tabbitSelect' in data) { selectTabbit(data.tabbitSelect); return; }
  if ('removeTabbit' in data) { controller.removeTabbit(data.removeTabbit); render(); return; }
  if ('retryNativeSearch' in data && state.route.page === 'claw') { nativeSessionSearch.update(globalSearch, 'claw'); return; }
  if ('toggleSearch' in data) { if (searchOpen) { closeGlobalSearch(); return; } searchOpen = true; sidebarOpen = false; contextOpen = false; if (state.route.page === 'claw') nativeSessionSearch.update(globalSearch, 'claw'); render(); document.querySelector('#global-search')?.focus(); }
  if ('clearCapability' in data) { controller.setCapability(null); render(); }
  if ('removeTool' in data) { controller.setTools(state.toolIds.filter(id => id !== data.removeTool)); render(); }
  if ('removeMethod' in data) { controller.setMethods(state.methodIds.filter(id => id !== data.removeMethod)); render(); }
  if ('new' in data) { history.pushState(null, '', `#/${state.route.page === 'claw' ? 'claw' : state.route.page === 'specialist' ? 'specialist' : qaActive() ? 'qa' : 'fingpt'}`); await showRoute(); controller.setDraft(''); render(); document.querySelector('#prompt')?.focus(); }
  if ('refresh' in data) {
    success = '';
    state.error = '';
    if (isDataWorkspaceRoute(state.route)) await loadWorkbench();
    else if (state.route.page === 'operations') await loadOperations();
    else if (state.route.page === 'history' && state.route.historyView === 'deleted') await loadCatalog(['deletedSessions']);
    else if (state.route.page === 'settings') {
      const section = currentSettingsSection();
      if (section === 'local') {
        localIntegrationPollingGuard.invalidate(); officeAutoPollingGuard.invalidate(); officeConsentConfirmation = '';
        localVerificationTarget = '';
      }
      if (section === 'data') {
        invalidateConnectionConfigurationRequests();
        selectedConnectionConfiguration = null;
        delete catalog.errors.connectionConfiguration;
      }
      if (['data', 'local'].includes(section)) {
        const scope = section;
        if (scope === 'data') connectionProbeBusy = true;
        else localIntegrationProbeBusy = true;
        render();
        try {
          const accepted = await api.startIntegrationProbeBatch(scope, `integration-${scope}-${crypto.randomUUID()}`);
          if (typeof accepted?.id !== 'string' || !accepted.id) throw new Error('服务未返回有效的全量检测批次。');
          const completed = await waitForIntegrationBatch((batchId) => api.integrationProbeBatch(batchId), accepted.id);
          await loadCatalog(settingsRefreshCatalogs(section));
          if (section === 'local') {
            localIntegrationProbeBusy = false;
            await runAutoLocalVerifications({ onlyOnce: false });
          }
          if (completed.status === 'completed_with_failures') {
            state.error = '全量检测已完成，但部分项目失败，请根据状态说明处理。';
          } else if (completed.status === 'completed') {
            success = section === 'data' ? '数据源已完成全量重新检测。' : '本机集成已完成全量重新检测。';
          } else {
            throw new Error('全量检测未完成，请查看服务日志。');
          }
        } catch (error) {
          state.error = error?.message || '全量检测失败，请重试。';
          safeLog('integration_probe_batch_failed', { status: error?.code || error?.name || 'unknown' });
        } finally {
          connectionProbeBusy = false;
          localIntegrationProbeBusy = false;
          render();
        }
      } else if (section === 'channels') {
        await loadSettingsDeliveryChannels();
      } else if (section === 'chart') {
        await loadSettingsChartPreferences();
      } else {
        const catalogs = settingsRefreshCatalogs(section);
        if (catalogs.length) await loadCatalog(catalogs);
        if (section === 'general') await loadDiscoveryTrackingStatus();
      }
      if (section === 'data' && state.route.page === 'settings' && currentSettingsSection() === 'data') {
        const selectedId = currentSettingsConnectionId();
        if (selectedId) await loadConnectionConfiguration(selectedId);
      }
    }
    else { await loadCatalog(); await controller.refresh(); }
  }
  if ('operationsRange' in data) { operationsRange = data.operationsRange; await loadOperations({ rangeOnly: true }); }
  if ('workbenchHandoff' in data) {
    if (workbenchBusy || !data.sourceSession) return;
    const current = workbenchOwner();
    const section = state.route.section;
    const assetContext = workbenchContext;
    workbenchBusy = true; state.error = ''; render();
    try {
      const datasetIds = JSON.parse(data.datasetIds || '[]');
      let context = assetContext;
      if (section !== 'assets') {
        if (datasetIds.length !== 1) throw new Error('请选择一个有效的查询快照。');
        const manifest = await api.datasetManifest(data.sourceSession, datasetIds[0]);
        if (!current()) return;
        if (!manifest.query || !manifest.query.parameters) throw new Error('查询快照缺少原始参数，无法交接。');
        context = { section, source: manifest.query.source, parameters: manifest.query.parameters, requested_at: manifest.retrieved_at, as_of: manifest.as_of };
      }
      const result = await api.handoff({
        source_session_id: data.sourceSession,
        target_mode: data.workbenchHandoff,
        section,
        dataset_ids: datasetIds,
        context,
      }, crypto.randomUUID());
      if (!current()) return;
      const destination = result.mode === 'fingpt' && qaActive() ? 'qa' : result.mode;
      history.pushState(null, '', `#/${destination}?session=${encodeURIComponent(result.session_id)}`);
      const targetTicket = pageGeneration + 1;
      await showRoute();
      if (pageGeneration !== targetTicket || state.route.page !== destination || state.route.sessionId !== result.session_id) return;
      controller.setDraft(result.draft || '请基于冻结的页面资料继续研究。');
      success = '页面参数和数据集已冻结到新会话，确认草稿后再发送。';
      await loadCatalog(['sessions']);
      if (targetTicket === pageGeneration) render();
    } catch (error) { if (current()) state.error = error.message; safeLog('business_handoff_failed', { section, code: error.code || 'request_failed' }); }
    finally { if (current()) { workbenchBusy = false; render(); } }
  }
  if (await clawActions.handleClick(data)) return;
  if ('reloadSession' in data) await showRoute();
  if ('toggleSidebar' in data) {
    if (isNativeFinGPTEntry(state.route)) return;
    const narrow = isMobileViewport();
    if (narrow) sidebarOpen = !sidebarOpen;
    else sidebarCollapsed = !sidebarCollapsed;
    if (!narrow && ['claw','fingpt'].includes(state.route.page)) conversationNavigation.view(state.route.page, { collapsed: sidebarCollapsed });
    else if (!narrow) modulePreferences.set(moduleKey(state.route), sidebarCollapsed);
    contextOpen = false; render(); focusSidebarControl(document, narrow, narrow ? sidebarOpen : !sidebarCollapsed);
  }
  if ('toggleContext' in data) {
    const narrow = window.matchMedia('(max-width: 1050px)').matches;
    const fromInsideContext = Boolean(event.target?.closest?.('.context-panel'));
    const nextOpen = narrow ? !contextOpen : contextCollapsed;
    if (!fromInsideContext && nextOpen) {
      lastContextTrigger = event.target?.closest?.('[data-toggle-context]') || document.activeElement;
    }
    if (narrow) contextOpen = !contextOpen;
    else contextCollapsed = !contextCollapsed;
    sidebarOpen = false;
    render();
    if (narrow) {
      if (contextOpen) {
        (root.querySelector('.context-panel.mobile-open .context-close') || root.querySelector('.context-panel.mobile-open'))?.focus({ preventScroll: true });
      } else {
        focusContextControl(document, lastContextTrigger);
      }
    } else if (fromInsideContext && contextCollapsed) {
      focusContextControl(document, lastContextTrigger);
    }
  }
  if ('collapseSidebar' in data) {
    const narrow = window.matchMedia('(max-width: 1050px)').matches;
    if (narrow) sidebarOpen = false;
    else { sidebarCollapsed = true; if (['claw','fingpt'].includes(state.route.page)) conversationNavigation.view(state.route.page, { collapsed: true }); else modulePreferences.set(moduleKey(state.route), true); }
    render(); focusSidebarControl(document, window.matchMedia('(max-width: 1050px)').matches);
  }
  if ('clawSidebarView' in data) {
    clawSidebarView = data.clawSidebarView === 'workspace' ? 'workspace' : 'sessions';
    safeLog('claw_sidebar_view_changed', { status: clawSidebarView });
    render();
    document.querySelector(`[data-claw-sidebar-view="${clawSidebarView}"]`)?.focus({ preventScroll: true });
  }
  if (await clawActions.handleClick(data)) return;
  if ('showAttention' in data) { contextOpen = window.matchMedia('(max-width: 1050px)').matches; contextCollapsed = false; contextTab = 'activity'; render(); }
  if ('continueResearch' in data && state.detail?.mode === 'fingpt' && state.detail.research_quality?.status === 'incomplete') {
    if (state.busy || state.stopping || isRunning(state.detail.status) || state.detail.can_cancel || state.detail.can_recheck_stop || state.detail.execution_restricted) return;
    if (!state.draft.trim()) controller.setDraft('请基于本会话已有研究和新补充资料，继续核验尚未通过的质量检查项；保留原报告并生成新版本。');
    safeLog('research_continuation_draft_prepared', {});
    render(); document.querySelector('#prompt')?.focus(); return;
  }
  if ('reportStage' in data && state.detail?.research_report?.sections?.some(section => section.id === data.reportStage)) { researchStage = data.reportStage; contextTab = 'notes'; render(); }
  if ('contextTab' in data) { researchStage = null; contextTab = data.contextTab; contextOpen = window.matchMedia('(max-width: 1050px)').matches; contextCollapsed = false; render(); }
  if ('closeDrawers' in data) {
    const wasSidebarOpen = sidebarOpen;
    const wasContextOpen = contextOpen;
    sidebarOpen = false; contextOpen = false; render();
    if (wasSidebarOpen) focusSidebarControl(document, window.matchMedia('(max-width: 1050px)').matches);
    else if (wasContextOpen) focusContextControl(document, lastContextTrigger);
  }
  if ('upload' in data) document.querySelector('#file-input')?.click();
  if ('slashSearch' in data) { if (legacyComposerMenu) legacyComposerMenu.open = false; slashOpen = !slashOpen; tabbitOpen = false; tabbitCandidates = []; tabbitRequest += 1; slashIndex = 0; render(); document.querySelector('#prompt')?.focus(); }
  if ('removeAttachment' in data) controller.removeAttachment(data.removeAttachment);
  if ('noFormats' in data) { controller.setFormats([]); render(); }
  if (await sessionActions.handleClick({ event, data, button, clickedNavigationRect })) return;
  if ('preview' in data) { selectedPreview = data.preview; render(); }
  if ('closePreview' in data) { selectedPreview = null; render(); }
  const id = state.detail?.id;
  if (!id) return;
  if ('docRef' in data) {
    datasetReference.focus(data.docRef);
    return;
  }
  if ('copyAnswer' in data) {
    await clipboardActions.copyAnswer(data.copyAnswer);
    return;
  }
  if ('shareSession' in data) {
    await clipboardActions.shareSession();
    return;
  }
  if ('retryRound' in data) {
    const source = (state.detail?.messages || []).find((item) => item.id === data.retryRound && item.role === 'user');
    const blocked = retryBlockReason();
    if (blocked) { state.error = blocked; render(); return; }
    if (source?.text) {
      controller.setDraft(source.text);
      await controller.send();
    }
    return;
  }
  if ('answerFeedback' in data) {
    const messageId = data.message;
    const value = ['good', 'bad'].includes(data.answerFeedback) ? data.answerFeedback : null;
    if (messageId && value) {
      answerFeedback.set(messageId, answerFeedback.get(messageId) === value ? null : value);
      render();
    }
    return;
  }
  if ('specialistRefresh' in data) { await controller.refresh(); return; }
  if ('specialistResume' in data) { await controller.resumeSpecialist(await confirmDialog.confirm('确认创建关联的新尝试继续研究？旧的已受理或未知请求不会重发。', { tone: 'default', confirmText: '继续研究' })); return; }
  if ('cancel' in data) { await controller.cancel(); await loadCatalog(['sessions']); }
  if ('approval' in data) await controller.action(() => api.approve(id, data.approval, data.decision));
  if ('upgrade' in data) {
    const upgraded = await controller.upgrade();
    if (upgraded?.id) { await showRoute(); await loadCatalog(['sessions']); }
  }
  if ('refreshFiles' in data) {
    const result = await controller.action(() => api.files(id), { refreshAfter: false });
    if (result?.items && state.detail?.id === id) { state.detail.files = result.items; render(); }
  }
});

function collectAnswers(form, question) {
  try { return collectQuestionAnswers(new FormData(form), question.items); }
  catch (error) { safeLog('invalid_question_selection'); state.error = error.message; render(); return null; }
}

function composerTaskPending() { return Boolean(state.detail && (isRunning(state.detail.status) || state.detail.can_cancel || state.detail.can_recheck_stop || ['pending', 'admission_unknown'].includes(state.detail.delivery?.status))); }
function currentComposerRows() {
  return composerMenuRows(composerMenu, { skills: catalog.capabilities, methods: catalog.capabilities.filter(item => item.kind === 'method'), methodIds: state.methodIds, expectedFormats: state.expectedFormats, models: catalog.models, model: catalog.runtime?.model, modelProvider: catalog.runtime?.provider, modelEndpoint: catalog.runtime?.connection?.base_url, disabled: Boolean(state.busy || state.loading || state.route.sessionId && !state.detail || state.detail?.execution_restricted || state.detail?.execution_context), busy: state.busy || state.stopping || composerTaskPending(), uploadsAllowed: canUploadToSession(state.detail, state.sourceScope) });
}
function closeComposerMenu(consume = false) {
  const entry = composerMenu.entry;
  const modelView = composerMenu.view === 'models';
  if (consume && entry === 'slash') controller.setDraft(consumeComposerSlash(state.draft));
  composerMenu = closedComposerMenu(); render();
  document.getElementById(entry === 'slash' ? 'prompt' : modelView ? 'composer-model' : 'composer-add')?.focus({ preventScroll: true });
}
function focusComposerMenu() {
  const rows = currentComposerRows();
  if (!rows[composerMenu.index] || rows[composerMenu.index].disabled) composerMenu.index = Math.max(0, rows.findIndex(row => !row.disabled));
  render();
  const row = document.getElementById(`composer-command-${composerMenu.index}`);
  (document.getElementById('composer-command-search') || (row && !row.disabled ? row : null) || document.getElementById('claw-composer-menu'))?.focus({ preventScroll: true });
}
function backComposerMenu() {
  if (composerMenu.view === 'root') { closeComposerMenu(); return; }
  composerMenu = openComposerMenu(composerMenu.entry, 'root', composerMenu.entry === 'slash' ? composerSlashQuery(state.draft) || '' : '');
  render();
  const prompt = document.getElementById('prompt');
  if (composerMenu.entry === 'slash' && prompt && !prompt.disabled) prompt.focus({ preventScroll: true });
  else focusComposerMenu();
}
async function activateComposerRow(row) {
  if (!row || row.disabled || state.detail?.execution_restricted || state.detail?.execution_context) return;
  try {
    if (row.action === 'view') {
      composerMenu = openComposerMenu(composerMenu.entry, row.value); focusComposerMenu(); return;
    }
    if (state.busy || state.stopping || composerTaskPending()) return;
    if (row.action === 'upload') {
      if (!canUploadToSession(state.detail, state.sourceScope)) return;
      closeComposerMenu(true); document.getElementById('file-input')?.click(); return;
    }
    if (row.action === 'capability') {
      await capabilityActions.selectCapability(row.value);
      if (state.capability?.id === row.value) closeComposerMenu();
      return;
    }
    if (row.action === 'method') {
      const ids = state.methodIds;
      if (!ids.includes(row.value) && ids.length >= 3) return;
      controller.setMethods(ids.includes(row.value) ? ids.filter(id => id !== row.value) : [...ids, row.value]);
    } else if (row.action === 'format') controller.setFormats(nextComposerFormats(state.expectedFormats, row.value));
    else if (row.action === 'model') {
      const menu = composerMenu, generation = pageGeneration, draft = state.draft;
      const pending = configureComposerModel(row.value);
      document.getElementById('claw-composer-menu')?.focus({ preventScroll: true });
      const configured = await pending;
      if (configured && generation === pageGeneration && menu === composerMenu && draft === state.draft) closeComposerMenu(true);
      return;
    }
    safeLog('claw_composer_selection_changed'); render();
    document.getElementById(`composer-command-${composerMenu.index}`)?.focus({ preventScroll: true });
  } catch { safeLog('claw_composer_selection_failed'); state.error = '无法应用所选选项，请刷新目录后重试。'; render(); }
}

function currentSlashMatches() {
  return skillMatches(state.draft.trimStart().replace(/^\//, ''), catalog.capabilities).slice(0, 6);
}

async function loadWorkflowVersion() {
  const ref = state.detail?.capability;
  if (ref?.kind !== 'workflow') return;
  const key = `${ref.id}:${ref.version}`;
  if (workflowVersions.has(key)) return;
  workflowVersions.set(key, { ...ref, steps: [] });
  const versionError = '未能读取本次 Workflow 的不可变版本步骤；实际活动仍以 DSH 为准。';
  try {
    const version = await api.capabilityVersion(ref.id, ref.version);
    workflowVersions.set(key, { ...version, kind: 'workflow' });
    if (state.error === versionError) state.error = '';
  } catch { workflowVersions.delete(key); safeLog('workflow_version_read_failed'); state.error = versionError; }
  render();
}

controller.subscribe(() => { catalog.sessions = reconcileSessionSummary(catalog.sessions, state.detail); render(); void loadWorkflowVersion(); });
window.addEventListener('hashchange', () => { clearTimeout(localStatusExpiryTimer); executionEvidenceExpiry.cancel(); void showRoute(); });
window.addEventListener('pagehide', () => executionEvidenceExpiry.cancel());
window.addEventListener('pageshow', () => { if (root.querySelector('[data-connection-workbench]')) render(); });
window.addEventListener('visibilitychange', () => {
  if (!document.hidden && state.detail?.status === 'completed') render();
  if (!document.hidden && state.route.page === 'settings' && currentSettingsSection() === 'local') void loadCatalog(['localIntegrations']);
}, true);
window.addEventListener('resize', () => { if (state.route.page === 'aihot') root.querySelectorAll('.aihot-faces[open]').forEach(item => { item.open = false; }); const nav = conversationNavigation.state(state.route.page); if (sessionActions.sessionMenu || nav?.menu) { sessionActions.sessionMenu = null; if (nav) nav.menu = null; render(); } });
window.addEventListener('scroll', event => {
  if (state.route.page === 'aihot' && !event.target?.closest?.('.aihot-participants')) root.querySelectorAll('.aihot-faces[open]').forEach(item => { item.open = false; });
  if (!sessionActions.sessionMenu) return;
  // Rebuilding the sidebar restores its scrollTop asynchronously. That is not
  // a user scroll and must not immediately dismiss the menu just opened.
  const list = event.target;
  if (list?.closest?.('[role="menu"]')) return;
  const mode = list?.closest?.('[data-nav-mode]')?.dataset.navMode;
  if (list?.matches?.('.nav-scroll') && list.scrollTop === (conversationNavigation.state(mode)?.scrollTop || 0)) return;
  sessionActions.sessionMenu = null; render();
}, true);
document.querySelector('.skip-link').addEventListener('click', (event) => { event.preventDefault(); document.querySelector('#main')?.focus(); });
window.addEventListener('unhandledrejection', (event) => { event.preventDefault(); safeLog('unhandled_async_error'); state.error = '操作出现异常，请刷新状态后重试。'; render(); });
void syncAppearanceFromServer();
const researchEntry = ['fingpt', 'qa', 'specialist'].includes(parseRoute(location.hash).page);
if (researchEntry) await loadCatalog(['runtime']);
await showRoute();
await loadCatalog(researchEntry ? defaultCatalogNames.filter(name => name !== 'runtime') : defaultCatalogNames);
