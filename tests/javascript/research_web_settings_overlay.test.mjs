import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { isDataWorkspaceRoute } from '../../app/research_web/ui/core.mjs';
import {
  createSettingsOverlayGuard,
  isAssetOverlayBackground,
  isHotBackgroundRoute,
  isSettingsOverlayRoute,
  routesMatch,
} from '../../app/research_web/ui/settings-overlay-guard.mjs';

test('opening appearance settings and closing back to any workspace restores without full reload', () => {
  const sampleRoutes = [
    { page: 'market', marketView: 'dashboard', marketBoardId: null, sessionId: null },
    { page: 'market', marketView: 'calendar', marketBoardId: null, sessionId: null },
    { page: 'assets', section: 'assets', asset: '000858.SZ', assetType: 'stock', assetView: 'overview', sessionId: null },
    { page: 'assets', section: 'assets', asset: '', assetType: 'stock', assetView: 'overview', sessionId: null },
    { page: 'intel', intelTab: 'discovery', sessionId: null },
    { page: 'intel', intelTab: 'hot', hotView: 'events', sessionId: null },
    { page: 'intel', intelTab: 'timeline', sessionId: null },
    { page: 'aihot', aihotTab: 'daily', aihotDate: null, sessionId: null },
    { page: 'frameworks', frameworkSlug: 'gold', frameworkTab: 'overview', sessionId: null },
    { page: 'simulation', simulationTab: 'strategies', sessionId: null },
    { page: 'reports', reportProjectId: 'weekly-macro', reportTab: 'production', sessionId: null },
    { page: 'skills', capabilityKind: 'skill', capabilityView: 'library', sessionId: null },
    { page: 'fingpt', sessionId: 'sess-123' },
    { page: 'claw', sessionId: 'sess-456' },
    { page: 'assets', section: 'assets', assetView: 'dossiers', dossierId: 'dos-1', sessionId: null },
    { page: 'operations', sessionId: null },
  ];

  for (const bg of sampleRoutes) {
    const guard = createSettingsOverlayGuard();
    // Initial load runs full route activation.
    assert.equal(
      guard.planTransition({ currentRoute: {}, requestedRoute: bg, hasWorkbench: true }),
      'full',
    );
    guard.markInitialized();

    // Entering Settings -> Appearance preserves the background page.
    const appearance = { page: 'settings', settingsSection: 'appearance', sessionId: null };
    assert.equal(
      guard.planTransition({ currentRoute: bg, requestedRoute: appearance, hasWorkbench: true }),
      'enter-overlay',
      `enter-overlay expected for ${bg.page}`,
    );
    assert.deepEqual(guard.backgroundRoute, bg);

    // Switching tabs inside Settings keeps the same background alive.
    const general = { page: 'settings', settingsSection: 'general', sessionId: null };
    assert.equal(
      guard.planTransition({ currentRoute: appearance, requestedRoute: general, hasWorkbench: true }),
      'enter-overlay',
    );
    assert.deepEqual(guard.backgroundRoute, bg);

    // Closing Settings back to the exact same page restores immediately without refetching.
    assert.equal(
      guard.planTransition({ currentRoute: general, requestedRoute: { ...bg }, hasWorkbench: true }),
      'restore-background',
      `restore-background expected for ${bg.page}`,
    );
    assert.equal(guard.backgroundRoute, null);
  }
});

test('navigating from settings to a different route or after dirtying falls back to full navigation', () => {
  const guard = createSettingsOverlayGuard();
  const market = { page: 'market', marketView: 'dashboard', sessionId: null };
  const appearance = { page: 'settings', settingsSection: 'appearance', sessionId: null };
  const assets = { page: 'assets', section: 'assets', asset: '600519.SH', assetView: 'overview', sessionId: null };

  assert.equal(guard.planTransition({ currentRoute: {}, requestedRoute: market, hasWorkbench: true }), 'full');
  guard.markInitialized();
  assert.equal(guard.planTransition({ currentRoute: market, requestedRoute: appearance, hasWorkbench: true }), 'enter-overlay');

  // Jumping from settings to a different workspace requires full activation.
  assert.equal(guard.planTransition({ currentRoute: appearance, requestedRoute: assets, hasWorkbench: true }), 'full');
  assert.equal(guard.backgroundRoute, null);

  // Visiting #/settings/hot while background is #/intel/hot dirties the background so hotController re-syncs.
  const intelHot = { page: 'intel', intelTab: 'hot', sessionId: null };
  const settingsHot = { page: 'settings', settingsSection: 'hot', sessionId: null };
  assert.equal(isHotBackgroundRoute(intelHot), true);
  assert.equal(guard.planTransition({ currentRoute: intelHot, requestedRoute: settingsHot, hasWorkbench: true }), 'enter-overlay');
  guard.markDirty();
  assert.equal(guard.planTransition({ currentRoute: settingsHot, requestedRoute: intelHot, hasWorkbench: true }), 'full');
});

test('cold boot on settings or legacy non-workbench mode uses full navigation', () => {
  const appearance = { page: 'settings', settingsSection: 'appearance', sessionId: null };
  const market = { page: 'market', marketView: 'dashboard', sessionId: null };

  const cold = createSettingsOverlayGuard();
  assert.equal(cold.planTransition({ currentRoute: {}, requestedRoute: appearance, hasWorkbench: true }), 'full');
  cold.markInitialized();
  assert.equal(cold.planTransition({ currentRoute: appearance, requestedRoute: market, hasWorkbench: true }), 'full');

  const legacy = createSettingsOverlayGuard();
  legacy.markInitialized();
  assert.equal(legacy.planTransition({ currentRoute: market, requestedRoute: appearance, hasWorkbench: false }), 'full');
});

test('helper predicates distinguish settings overlay, asset K-line background, and route equality', () => {
  assert.equal(isSettingsOverlayRoute({ page: 'settings' }, false), true);
  assert.equal(isSettingsOverlayRoute({ page: 'account' }, false), false);
  assert.equal(isSettingsOverlayRoute({ page: 'account' }, true), true);
  assert.equal(isAssetOverlayBackground({ page: 'assets', section: 'assets', asset: '000858.SZ' }), true);
  assert.equal(isAssetOverlayBackground({ page: 'assets', assetView: 'dossiers' }), false);
  assert.equal(isAssetOverlayBackground({ page: 'market' }), false);
  assert.equal(routesMatch({ page: 'market', marketView: 'dashboard', extra: undefined }, { page: 'market', marketView: 'dashboard' }), true);
  assert.equal(routesMatch({ page: 'market', marketView: 'dashboard' }, { page: 'market', marketView: 'calendar' }), false);
});

test('app.mjs registers appearance MutationObserver after assetBridge and watches theme, preset, and market-color without refetching', () => {
  const src = readFileSync(new URL('../../app/research_web/ui/app.mjs', import.meta.url), 'utf8');
  const assetBridgePos = src.indexOf('const assetBridge = createAssetPageBridge(');
  const observerPos = src.indexOf('new MutationObserver(');
  assert.ok(assetBridgePos > 0 && observerPos > assetBridgePos, 'MutationObserver must be registered after assetBridge initialization');
  const observerBlock = src.slice(observerPos, observerPos + 380);
  assert.match(observerBlock, /attributeFilter:\s*\['data-theme',\s*'data-theme-preset',\s*'data-market-color'\]/);
  assert.match(observerBlock, /assetBridge\.refreshTheme\(\{\s*allowBackground:\s*true\s*\}\)/);
  assert.doesNotMatch(observerBlock, /mountIndicators|loadWorkbench|loadCatalog/);
});

test('asset-page-bridge preserves F5/F9 pinned detail state when settings overlay is open over an asset page', () => {
  const bridgeSrc = readFileSync(new URL('../../app/research_web/ui/asset-page-bridge.mjs', import.meta.url), 'utf8');
  assert.match(bridgeSrc, /import\s*\{\s*isSettingsOverlayRoute\s*\}\s*from\s*'\.\/settings-overlay-guard\.mjs'/);
  assert.match(bridgeSrc, /const hasOverlayAssetBackground = \(\) =>/);
  assert.match(bridgeSrc, /inAssetRoute = route\?\.page === 'assets' \|\| hasOverlayAssetBackground\(\)/);

  const f9Src = readFileSync(new URL('../../app/research_web/ui/asset-f9-view.mjs', import.meta.url), 'utf8');
  assert.match(f9Src, /if \(doc\?\.querySelector\?\.\('\.rwb-settings-modal'\)\) return;/);
});

// Run the actual shell loaders with deferred API responses, without a vendor account.
const app = readFileSync(new URL('../../app/research_web/ui/app.mjs', import.meta.url), 'utf8');
const block = (start, end) => app.slice(app.indexOf(start), app.indexOf(end, app.indexOf(start)));
function pendingPage(route) {
  const settingsOverlay = createSettingsOverlayGuard();
  settingsOverlay.markInitialized();
  const state = { route };
  const calls = [];
  const request = Promise.withResolvers();
  const context = {
    state, settingsOverlay, isAssetOverlayBackground, isDataWorkspaceRoute, safeLog() {},
    searchOpen: false, data: { toggleSearch: true }, document: { querySelector: () => null },
    pageGeneration: 1, ticket: 1, requestedRoute: route, workbenchLoadGeneration: 0,
    isAssetPage: () => isAssetOverlayBackground(state.route), isDossierRoute: () => false,
    valuationSymbol: () => '', normalizeAssetSymbol: symbol => symbol,
    assetBridge: {
      loadPersonal: () => request.promise,
      assetDataHub: { state: {}, activate: async r => calls.push(r.asset) },
      configureTerminal: () => calls.push('terminal'),
    },
    frameworkLoadGuard: { begin() {}, current: () => true }, frameworkState: {}, frameworkBot: {},
    api: { frameworks: async () => [], frameworkData: () => request.promise },
    workbenchContext: {}, catalog: { errors: {} }, render() {}, loadCatalog: async () => {},
    loadWorkflowVersion: () => request.promise, loadSettingsSection: async () => calls.push('settings'),
    eventResearch: { isActiveRoute: () => false }, pendingMCPMarketTabFocus: false,
    marketHub: { activate: async r => calls.push(r.page) },
    strategyHub: { activate: async r => calls.push(r.page) },
  };
  const loaders = runInNewContext(`
    ${block('function workspaceRoute()', 'function resetSettingsRequests(')}
    ${block('async function loadFrameworkPage(', 'async function ensureFrameworkSession(')}
    async function dispatch() { ${block('await loadWorkflowVersion();', 'if (ticket === pageGeneration && pendingMCPMarketTabFocus)')} }
    function openSearch() { ${block("if ('toggleSearch' in data)", "if ('clearCapability' in data)")} }
    ({ loadWorkbench, loadFrameworkPage, dispatch, openSearch })`, context);
  function go(next) {
    if (settingsOverlay.planTransition({ currentRoute: state.route, requestedRoute: next, hasAccount: true }) === 'full') context.pageGeneration++;
    state.route = next;
  }
  return { ...loaders, calls, request, context, go };
}

test('opening settings during personal data load preserves the asset and activates it once', async () => {
  const route = { page: 'assets', section: 'assets', asset: '600519.SH' };
  const page = pendingPage(route);
  const pending = page.loadWorkbench();
  page.go({ page: 'settings' });
  page.go({ page: 'account' });
  page.request.resolve();
  await pending;
  page.go(route);
  assert.deepEqual(page.calls, [route.asset, 'terminal']);
});

test('search navigation to a different stock invalidates the pending personal read', async () => {
  const route = { page: 'assets', section: 'assets', asset: '600519.SH' };
  const page = pendingPage(route);
  const pending = page.loadWorkbench();
  page.openSearch();
  page.go({ ...route, asset: '000858.SZ' });
  page.request.resolve();
  await pending;
  assert.deepEqual(page.calls, []);
});

test('workflow wait dispatches the original page once, never a newer destination', async () => {
  for (const next of ['settings', 'assets']) {
    const page = pendingPage({ page: 'market' });
    const pending = page.dispatch();
    page.go({ page: next, section: 'assets', asset: '600519.SH' });
    page.request.resolve();
    await pending;
    assert.deepEqual(page.calls, next === 'settings' ? ['market'] : []);
  }
});

for (const scenario of ['success', 'timeout', 'close-first', 'search', 'navigate']) {
  test(`framework response during overlay: ${scenario}`, async () => {
    const route = { page: 'frameworks', frameworkSlug: 'gold' };
    const page = pendingPage(route);
    const pending = page.loadFrameworkPage();
    if (scenario === 'search') {
      page.openSearch();
      assert.equal(page.context.searchOpen, true);
    } else page.go({ page: 'settings' });
    if (scenario === 'close-first') {
      page.go(route);
      page.go({ page: 'settings' });
      page.go(route);
    }
    if (scenario === 'navigate') {
      page.go({ page: 'market' });
      page.context.frameworkState = { status: 'new-page' };
    }
    if (scenario === 'timeout') page.request.reject(new Error('timeout'));
    else page.request.resolve({ title: 'gold' });
    await pending;
    const result = page.context.frameworkState;
    if (scenario === 'navigate') assert.equal(result.status, 'new-page');
    else if (scenario === 'timeout') {
      assert.equal(result.status, 'error');
      assert.equal(result.error, 'timeout');
    } else {
      assert.equal(result.status, 'ready');
      assert.equal(result.data.title, 'gold');
    }
  });
}
