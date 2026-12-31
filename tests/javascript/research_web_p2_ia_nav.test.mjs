import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { parseRoute } from '../../app/research_web/ui/core.mjs';
import {
  OPTIONAL_WORKSPACE_ROUTES,
  PINNABLE_SHORTCUT_CATALOG,
  PRIMARY_IA_GROUPS,
  PRIMARY_NAVIGATION,
} from '../../app/research_web/ui/navigation-catalog.mjs';
import { moduleTitle, secondaryEntries } from '../../app/research_web/ui/module-navigation.mjs';

const ROOT_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const SHELL_DIST_ENTRY = path.join(ROOT_DIR, 'app/research_web/ui/shell-dist/shell.js');
const readRel = (relPath) => fs.readFileSync(path.join(ROOT_DIR, relPath), 'utf8');

function createMemoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
    removeItem(key) {
      map.delete(key);
    },
    dump() {
      return Object.fromEntries(map.entries());
    },
  };
}

test('R30.1C & R30.3C navigation catalog registers 6 core business workspaces, unified management, pinable shortcuts, and optional #/today route', () => {
  assert.deepEqual(PRIMARY_IA_GROUPS.coreBusinessPages, [
    'market',
    'assets',
    'intel',
    'frameworks',
    'simulation',
    'reports',
  ]);
  assert.equal(PRIMARY_IA_GROUPS.capabilitiesPage, 'skills');
  assert.equal(PRIMARY_IA_GROUPS.managementEntry.href, '#/settings/general');
  assert.ok(PRIMARY_IA_GROUPS.managementEntry.routes.some((r) => r.href === '#/settings/data'));
  assert.ok(PRIMARY_IA_GROUPS.managementEntry.routes.some((r) => r.href === '#/settings/channels'));

  // Preserve 100% of existing PRIMARY_NAVIGATION routes.
  for (const requiredPage of ['fingpt', 'overview', 'market', 'assets', 'intel', 'frameworks', 'simulation', 'reports', 'delivery', 'topics', 'skills']) {
    assert.ok(PRIMARY_NAVIGATION.some((item) => item.page === requiredPage), `PRIMARY_NAVIGATION keeps ${requiredPage}`);
  }

  // Overview remains optional as a homepage and is reachable directly from the rail (legacy #/today aliases cleanly).
  assert.ok(OPTIONAL_WORKSPACE_ROUTES.some((r) => r.page === 'overview' && r.href === '#/overview' && r.optional === true));
  const overviewRoute = parseRoute('#/overview');
  assert.equal(overviewRoute.page, 'overview');
  assert.equal(parseRoute('#/today').page, 'overview');
  assert.equal(moduleTitle(overviewRoute), '总览');
  const todaySecondary = secondaryEntries(overviewRoute);
  assert.equal(todaySecondary.length, 1);
  assert.equal(todaySecondary[0].href, '#/overview');
  assert.equal(todaySecondary[0].active, true);

  // Pinable shortcut catalog spans both business and management views.
  assert.ok(PINNABLE_SHORTCUT_CATALOG.some((s) => s.category === 'business' && s.href === '#/overview'));
  assert.ok(PINNABLE_SHORTCUT_CATALOG.some((s) => s.category === 'management' && s.href === '#/settings/data'));
});

test('R30 source contracts: all new P2 components obey UI_STANDARDS (no dangerouslySetInnerHTML, no LegacyMarkup, clean token CSS)', () => {
  const newFiles = [
    'app/research_web/ui_frontend/src/device-prefs.ts',
    'app/research_web/ui_frontend/src/safe-return.ts',
    'app/research_web/ui_frontend/src/AvatarPrefsPopover.tsx',
    'app/research_web/ui_frontend/src/TodayWorkspace.tsx',
    'app/research_web/ui_frontend/src/GlobalInboxDrawer.tsx',
    'app/research_web/ui_frontend/src/SharedConfigDiffModal.tsx',
  ];
  for (const rel of newFiles) {
    const src = readRel(rel);
    assert.equal(src.includes('dangerouslySetInnerHTML'), false, `${rel} must not use dangerouslySetInnerHTML`);
    assert.equal(src.includes('LegacyMarkup'), false, `${rel} must not use LegacyMarkup`);
  }

  const avatarSrc = readRel('app/research_web/ui_frontend/src/AvatarPrefsPopover.tsx');
  assert.match(avatarSrc, /仅当前个人账号生效/);
  assert.match(avatarSrc, /#\/settings\/general/);
  assert.match(avatarSrc, /#\/settings\/data/);
  assert.match(avatarSrc, /#\/settings\/channels/);

  const railSrc = readRel('app/research_web/ui_frontend/src/PrimaryRail.tsx');
  assert.doesNotMatch(railSrc, /data-rail-management-entry=""/);
  assert.doesNotMatch(railSrc, /data-rail-favorites=""/);
  assert.doesNotMatch(railSrc, /data-rail-pin-toggle=""/);

  const topbarSrc = readRel('app/research_web/ui_frontend/src/Topbar.tsx');
  assert.match(topbarSrc, /rwb-topbar-settings-btn/);
  assert.match(topbarSrc, /data-global-inbox-trigger=""/);
  assert.match(topbarSrc, /data-tooltip="通知"/);
  assert.match(topbarSrc, /data-safe-return-trigger=""/);
  assert.doesNotMatch(topbarSrc, /<AvatarPrefsPopover\b/);

  const inboxSrc = readRel('app/research_web/ui_frontend/src/GlobalInboxDrawer.tsx');
  assert.match(inboxSrc, /<span>通知<\/span>/);
  assert.doesNotMatch(inboxSrc, /全局待办与提醒/);
  assert.doesNotMatch(inboxSrc, /href="#\/today"/);
  assert.doesNotMatch(topbarSrc, /id: 'today'/);

  const settingsSrc = readRel('app/research_web/ui_frontend/src/SettingsWorkbench.tsx');
  const devicePrefsSrc = readRel('app/research_web/ui_frontend/src/device-prefs.ts');
  assert.doesNotMatch(settingsSrc, /'#\/today'\s*:\s*'#\/market'/);
  for (const href of [
    '#/overview',
    '#/fingpt?view=ask',
    '#/market',
    '#/assets/search',
    '#/intel/discovery',
    '#/frameworks',
    '#/simulation/macro',
    '#/reports',
    '#/delivery',
    '#/topics',
    '#/skills',
  ]) {
    assert.ok(settingsSrc.includes(`'${href}'`), `SettingsWorkbench DEFAULT_HOME_OPTIONS must include ${href}`);
    assert.ok(devicePrefsSrc.includes(`'${href}'`), `device-prefs DEFAULT_HOME_CHOICES must include ${href}`);
  }

  const overlaysSrc = readRel('app/research_web/ui_frontend/src/OverlaysHost.tsx');
  assert.match(overlaysSrc, /GlobalInboxDrawer/);

  const workbenchSrc = readRel('app/research_web/ui_frontend/src/workbench.tsx');
  assert.match(workbenchSrc, /TodayWorkspace/);

  const css = readRel('app/research_web/ui_frontend/src/styles/p2-ia-nav-prefs.css').replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)].map((m) => Number(m[1])).filter((v) => v > 3);
  assert.deepEqual(barePx, [], `p2-ia-nav-prefs.css must have zero bare px > 3px: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `p2-ia-nav-prefs.css must have zero bare hex colors: ${bareHex.join(', ')}`);
});

test('R30 runtime behavior via shell-dist: startup priority, pinable favorites, safe-return, inbox aggregation, shared diff policy, and revocation scrubbing', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }

  const shell = await import(pathToFileURL(SHELL_DIST_ENTRY).href);

  // Verify exported React components exist
  assert.equal(typeof shell.AvatarPrefsPopover, 'function');
  assert.equal(typeof shell.TodayWorkspace, 'function');
  assert.equal(typeof shell.GlobalInboxDrawer, 'function');
  assert.equal(typeof shell.SharedConfigDiffModal, 'function');

  // --- R30.1C + R30.8C: Pinable favorites & Account vs Device separation ---
  const storage = createMemoryStorage();
  const pinnedData = shell.togglePinnedFavorite(
    { id: 'mgmt-data', label: '数据源与质量', href: '#/settings/data', icon: 'database', category: 'management' },
    'analyst-a',
    storage,
  );
  assert.equal(pinnedData.pinned, true);
  assert.equal(pinnedData.favorites.length, 1);

  const pinnedReports = shell.togglePinnedFavorite(
    { id: 'reports', label: '报告工作台', href: '#/reports', icon: 'navReports', category: 'business' },
    'analyst-a',
    storage,
  );
  assert.equal(pinnedReports.favorites.length, 2);

  // Unpin works cleanly
  const unpinnedData = shell.togglePinnedFavorite(
    { id: 'mgmt-data', label: '数据源与质量', href: '#/settings/data', icon: 'database', category: 'management' },
    'analyst-a',
    storage,
  );
  assert.equal(unpinnedData.pinned, false);
  assert.equal(unpinnedData.favorites.length, 1);

  // Device layout stays isolated from account preferences
  const devA = shell.saveDeviceLayoutState(
    {
      ...shell.defaultDeviceLayoutState('dev-laptop'),
      sidebarWidth: 280,
      contextPanelWidth: 420,
      tempFilters: { market: { board: 'hs300' } },
      lastVisitedRoute: '#/reports/weekly-macro',
    },
    storage,
  );
  const devB = shell.readDeviceLayoutState(storage, 'dev-desktop');
  assert.equal(devA.sidebarWidth, 280);
  assert.equal(devB.sidebarWidth, null);
  assert.deepEqual(devB.tempFilters, {});

  // --- R30.3C: Startup Priority Resolver ---
  const accountPrefs = shell.saveAccountPreferences(
    {
      ...shell.readAccountPreferences('analyst-a', storage),
      startup: { mode: 'restore_last', defaultHome: '#/today', restoreLastView: true },
    },
    storage,
  );

  // (1) Valid deep link always wins over restore_last and default home
  const deepRes = shell.resolveStartupRoute({
    initialHash: '#/frameworks/themes',
    accountPrefs,
    deviceLayout: devA,
    canAccessRoute: () => true,
  });
  assert.equal(deepRes.source, 'deep_link');
  assert.equal(deepRes.targetHash, '#/frameworks/themes');
  assert.equal(deepRes.permissionChecked, true);

  // (2) Restore last view ONLY after permission re-check
  const restoreAllowed = shell.resolveStartupRoute({
    initialHash: '',
    accountPrefs,
    deviceLayout: devA,
    canAccessRoute: (href) => href === '#/reports/weekly-macro',
  });
  assert.equal(restoreAllowed.source, 'restore_last');
  assert.equal(restoreAllowed.targetHash, '#/reports/weekly-macro');

  // If permission for lastVisitedRoute was revoked, fall through to default/Overview!
  const restoreRevoked = shell.resolveStartupRoute({
    initialHash: '',
    accountPrefs,
    deviceLayout: devA,
    canAccessRoute: (href) => href !== '#/reports/weekly-macro',
  });
  assert.equal(restoreRevoked.source, 'overview');
  assert.equal(restoreRevoked.targetHash, '#/overview');
  assert.equal(restoreRevoked.deniedFallback, true);

  // (3) Explicit default home mode respects user's chosen default without restoring last
  const defaultPrefs = {
    ...accountPrefs,
    startup: { mode: 'default', defaultHome: '#/assets', restoreLastView: false },
  };
  const defaultRes = shell.resolveStartupRoute({
    initialHash: '',
    accountPrefs: defaultPrefs,
    deviceLayout: devA,
    canAccessRoute: () => true,
  });
  assert.equal(defaultRes.source, 'default_home');
  assert.equal(defaultRes.targetHash, '#/assets');

  // --- R30.5C: Safe Return-to-Paragraph Navigation ---
  const returnStorage = createMemoryStorage();
  const jumped = [];
  const anchor = shell.jumpToManagementWithReturnAnchor(
    {
      route: '#/reports/weekly-macro?tab=production',
      documentId: 'doc-weekly-2026w52',
      paragraphId: 'para-3-cpi',
      versionHash: 'sha-v1',
      hasUnsavedDraft: true,
      sourceLabel: '宏观周报 W52',
    },
    '#/settings/data',
    { storage: returnStorage, navigate: (href) => jumped.push(href) },
  );
  assert.deepEqual(jumped, ['#/settings/data']);
  assert.equal(shell.readSafeReturnAnchor(returnStorage)?.paragraphId, 'para-3-cpi');

  // Version changed + unsaved draft -> MUST prompt diff, NEVER silently overwrite!
  const changedDecision = shell.evaluateSafeReturn(anchor, { versionHash: 'sha-v2' });
  assert.equal(changedDecision.action, 'prompt_diff');
  assert.equal(changedDecision.versionChanged, true);
  assert.equal(changedDecision.requiresDiffReview, true);
  assert.equal(changedDecision.preserveUnsavedDraft, true);
  assert.equal(changedDecision.overwriteAllowed, false);
  assert.match(changedDecision.returnHref, /paragraph=para-3-cpi/);

  // Same version + unsaved draft -> restore while preserving draft
  const unchangedDraft = shell.evaluateSafeReturn(anchor, { versionHash: 'sha-v1' });
  assert.equal(unchangedDraft.action, 'restore_with_draft_preserved');
  assert.equal(unchangedDraft.preserveUnsavedDraft, true);
  assert.equal(unchangedDraft.overwriteAllowed, false);

  // Same version + clean doc -> direct restore
  const cleanDirect = shell.evaluateSafeReturn({ ...anchor, hasUnsavedDraft: false }, { versionHash: 'sha-v1' });
  assert.equal(cleanDirect.action, 'restore_direct');
  assert.equal(cleanDirect.requiresDiffReview, false);

  // --- R30.6B: Global Inbox Action-Grouped Aggregation ---
  const retryEvents = Array.from({ length: 10 }, (_, idx) => ({
    id: `retry-${idx + 1}`,
    kind: 'data_delay',
    title: 'Wind 日线行情同步延迟',
    summary: `第 ${idx + 1} 次重试超时`,
    rootCauseKey: 'source:wind_daily',
    status: 'retrying',
    read: idx === 0,
    timestamp: `2026-12-25T08:${String(idx).padStart(2, '0')}:00Z`,
    targetHref: '#/settings/data',
    impactedItems: ['宏观周报', '策略日报'],
  }));
  const approvalA = {
    id: 'apr-1',
    kind: 'approval',
    title: '审批：更新团队周报模板',
    status: 'pending',
    timestamp: '2026-12-25T08:30:00Z',
    targetHref: '#/reports?view=templates',
    resourceId: 'tpl-1',
  };
  const approvalB = {
    id: 'apr-2',
    kind: 'approval',
    title: '审批：新增飞书推送渠道',
    status: 'pending',
    timestamp: '2026-12-25T08:31:00Z',
    targetHref: '#/settings/channels',
    resourceId: 'chan-2',
  };
  const resolvedNotice = {
    id: 'ok-1',
    kind: 'research_todo',
    title: '隔夜宏观数据补录完成',
    status: 'succeeded',
    read: true,
    timestamp: '2026-12-25T07:00:00Z',
  };

  const agg = shell.aggregateInboxItems([...retryEvents, approvalA, approvalB, resolvedNotice]);
  // 10 retries collapsed into 1 actionable todo + 2 separate approvals = 3 actionable items
  assert.equal(agg.actionableCount, 3);
  assert.equal(agg.historyItems.length, 1);
  const delayItem = agg.actionItems.find((item) => item.rootCauseKey === 'source:wind_daily');
  assert.ok(delayItem, 'aggregated delay item must exist');
  assert.equal(delayItem.attemptCount, 10);
  assert.equal(delayItem.attempts.length, 10);
  assert.deepEqual(delayItem.impactedItems, ['宏观周报', '策略日报']);

  // Approvals remain strictly independent
  assert.equal(agg.actionItems.filter((item) => item.kind === 'approval').length, 2);

  // Permission-checked deep links block revoked routes
  const deniedLink = shell.resolveInboxDeepLink(
    { targetHref: '#/reports/secret-1', resourceId: 'secret-1' },
    (_href, rid) => rid !== 'secret-1',
  );
  assert.equal(deniedLink.allowed, false);
  assert.equal(deniedLink.href, null);

  // Live workspace feed projection (reports + catalog health + FinGPT + onboarding)
  const liveSnap = shell.buildLiveWorkspaceFeed({
    nowMs: Date.parse('2026-12-26T08:00:00Z'),
    reportWorkflows: [
      {
        id: 'etf-weekly',
        name: 'ETF 周度观察',
        status: 'enabled',
        latest_run: { id: 'run-1', status: 'awaiting_review', period_label: '2026-W50', summary: '产出已就绪', agent_name: 'codex', updated_at: '2026-12-26T07:00:00Z' },
      },
      {
        id: 'chinext-weekly',
        name: '创业板50周报',
        status: 'enabled',
        latest_run: { id: 'run-2', status: 'blocked_data', failure_code: 'provider_timeout', updated_at: '2026-12-26T06:00:00Z' },
      },
      {
        id: 'compass-weekly',
        name: '投资风向标',
        status: 'enabled',
        latest_run: { id: 'run-3', status: 'completed', updated_at: '2026-12-25T10:00:00Z' },
      },
    ],
    catalogSources: [
      { id: 'openbb', name: 'OpenBB', readiness: { allowed: true, configured: true, health: 'unavailable', integration_state: 'blocked_dependency', failure_code: 'blocked_dependency' } },
      { id: 'ifind', name: 'iFinD', readiness: { allowed: false, configured: false, health: 'untested', integration_state: 'disabled' } },
      { id: 'akshare', name: 'AKShare', readiness: { allowed: true, configured: true, health: 'healthy', integration_state: 'ready' } },
    ],
    fingptSessions: [
      { id: 's-fail', title: '茅台估值复盘', status: 'failed', model: 'deepseek-v4-pro', updated_at: '2026-12-26T05:00:00Z' },
      { id: 's-ok', title: '今日市场行情', status: 'completed', model: 'ds/flash-fast', deep_research: true, turn_count: 2, updated_at: '2026-12-26T04:00:00Z' },
    ],
    onboardingTasks: [
      { id: 'ob-1', source_name: '券商研报源', status: 'awaiting_decision', updated_at: '2026-12-26T07:30:00Z' },
    ],
  });
  assert.equal(liveSnap.pendingApprovals.length, 2, 'awaiting_review report + awaiting_decision onboarding');
  assert.equal(liveSnap.dataImpacts.length, 2, 'blocked_data report + broken allowed/configured OpenBB (disabled iFinD ignored)');
  assert.equal(liveSnap.actionItems.length, 3, 'review report + blocked report + failed FinGPT session');
  const liveAgg = shell.aggregateInboxItems(liveSnap.events);
  assert.equal(liveAgg.actionableCount, 5);
  assert.equal(liveAgg.historyItems.length, 2);

  // --- R30.7C: Shared Config Diff Preview & Lifecycle Policy ---
  const diffs = shell.computeConfigDiffs(
    { timeout: '30s', channel: 'feishu-a', unchanged: 'same' },
    { timeout: '60s', channel: 'feishu-b', unchanged: 'same' },
    { timeout: '超时阈值', channel: '默认通知渠道' },
    { scope: 'channel', highRiskFields: ['channel'] },
  );
  assert.equal(diffs.length, 2);
  assert.equal(diffs.find((d) => d.field === 'channel')?.risk, 'high');

  const personalPolicy = shell.planConfigApplyPolicy({ scope: 'personal', inFlightTaskCount: 4 });
  assert.equal(personalPolicy.applyImmediately, true);
  assert.equal(personalPolicy.requiresDiffPreview, false);
  assert.equal(personalPolicy.restartInFlightTasks, false);

  const sharedPolicy = shell.planConfigApplyPolicy({ scope: 'system', inFlightTaskCount: 3, highRisk: true });
  assert.equal(sharedPolicy.applyImmediately, false);
  assert.equal(sharedPolicy.requiresDiffPreview, true);
  assert.equal(sharedPolicy.requiresApproval, true);
  assert.equal(sharedPolicy.restartInFlightTasks, false);
  assert.equal(sharedPolicy.effectivePolicy, 'next_run_only');
  assert.deepEqual(Object.keys(shell.CONFIG_LIFECYCLE_META).sort(), ['active', 'failed', 'pending', 'saved']);

  // --- R30.8C: Immediate Revocation Scrubbing (`purgeRevokedReferences`) ---
  const scrubStorage = createMemoryStorage({
    [shell.LEGACY_RECENT_VISITS_KEY]: JSON.stringify([
      { href: '#/reports/revoked-rep', label: '机密并购报告', group: '报告' },
      { href: '#/reports/allowed-rep', label: '公开宏观周报', group: '报告' },
    ]),
  });
  shell.saveAccountPreferences(
    {
      ...shell.defaultAccountPreferences('analyst-b'),
      pinnedFavorites: [
        { id: 'fav-secret', label: '机密标的档案', href: '#/frameworks/entities/revoked-ent', category: 'business', resourceId: 'revoked-ent', pinnedAt: '2026-12-25T00:00:00Z' },
        { id: 'fav-ok', label: '市场全景', href: '#/market', category: 'business', pinnedAt: '2026-12-25T00:00:00Z' },
      ],
      namedViews: [
        { id: 'nv-1', label: '涉密研究视图', href: '#/fingpt?session=revoked-sess', resourceId: 'revoked-sess', updatedAt: '2026-12-25T00:00:00Z' },
      ],
    },
    scrubStorage,
  );
  shell.saveDeviceLayoutState(
    {
      ...shell.defaultDeviceLayoutState('dev-scrub'),
      lastVisitedRoute: '#/reports/revoked-rep',
      recentItems: [
        { resourceId: 'revoked-rep', href: '#/reports/revoked-rep', label: '机密并购报告', group: '报告' },
        { resourceId: 'allowed-rep', href: '#/reports/allowed-rep', label: '公开宏观周报', group: '报告' },
      ],
      searchHints: [
        { resourceId: 'revoked-sess', href: '#/fingpt?session=revoked-sess', label: '机密会话提示' },
        { resourceId: 'allowed-rep', href: '#/reports/allowed-rep', label: '公开周报提示' },
      ],
      unsavedDraftLocations: {
        d1: { route: '#/reports/revoked-rep', documentId: 'revoked-rep', paragraphId: 'p1', savedAt: '2026-12-25T00:00:00Z' },
      },
    },
    scrubStorage,
  );

  const purgeReport = shell.purgeRevokedReferences(['allowed-rep'], {
    accountId: 'analyst-b',
    deviceId: 'dev-scrub',
    storage: scrubStorage,
  });
  assert.ok(purgeReport.purgedCount >= 6, `expected >= 6 scrubbed references, got ${purgeReport.purgedCount}`);
  assert.equal(purgeReport.accountPrefs.pinnedFavorites.length, 1);
  assert.equal(purgeReport.accountPrefs.pinnedFavorites[0].href, '#/market');
  assert.equal(purgeReport.accountPrefs.namedViews.length, 0);
  assert.equal(purgeReport.deviceLayout.lastVisitedRoute, null);
  assert.deepEqual(purgeReport.deviceLayout.recentItems.map((i) => i.resourceId), ['allowed-rep']);
  assert.deepEqual(purgeReport.deviceLayout.searchHints.map((h) => h.resourceId), ['allowed-rep']);
  assert.deepEqual(purgeReport.deviceLayout.unsavedDraftLocations, {});
  const dumped = JSON.stringify(scrubStorage.dump());
  assert.equal(dumped.includes('机密并购报告'), false, 'revoked report title must be scrubbed');
  assert.equal(dumped.includes('机密标的档案'), false, 'revoked favorite title must be scrubbed');
  assert.equal(dumped.includes('机密会话提示'), false, 'revoked search hint must be scrubbed');
});
