import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const repoRoot = new URL('../../', import.meta.url);
const readText = (relPath) => fs.readFileSync(new URL(relPath, repoRoot), 'utf8');

test('M3 React shell components avoid raw HTML injection and expose semantic contracts', () => {
  const icons = readText('app/research_web/ui_frontend/src/icons.tsx');
  const rail = readText('app/research_web/ui_frontend/src/PrimaryRail.tsx');
  const topbar = readText('app/research_web/ui_frontend/src/Topbar.tsx');
  const sidebar = readText('app/research_web/ui_frontend/src/SecondarySidebar.tsx');
  const context = readText('app/research_web/ui_frontend/src/ContextPanel.tsx');
  const workbench = readText('app/research_web/ui_frontend/src/workbench.tsx');
  const entry = readText('app/research_web/ui_frontend/src/entry.tsx');

  for (const [name, src] of [
    ['icons.tsx', icons],
    ['PrimaryRail.tsx', rail],
    ['Topbar.tsx', topbar],
    ['SecondarySidebar.tsx', sidebar],
    ['ContextPanel.tsx', context],
  ]) {
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name} must not use dangerouslySetInnerHTML`);
    assert.doesNotMatch(src, /LegacyMarkup/, `${name} must not use LegacyMarkup`);
  }

  assert.match(rail, /\/static\/assets\/brand\/brand-mark\.png/);
  assert.match(rail, /aria-current=\{active \? 'page' : undefined\}/);
  assert.match(rail, /extra="rail-settings"/);
  assert.match(rail, /href="#\/settings\/general"/);
  assert.match(rail, /data-toggle-search=""/);

  assert.match(topbar, /data-toggle-sidebar=""/);
  assert.match(topbar, /id="global-search"/);
  assert.match(topbar, /id="global-search-results"/);
  assert.match(topbar, /href="#\/settings\/model"/);

  assert.match(sidebar, /id="module-secondary-navigation"/);
  assert.match(sidebar, /const hidden = props\.collapsed && !props\.mobileOpen;/);
  assert.match(sidebar, /inert=\{hidden \? true : undefined\}/);
  assert.match(sidebar, /aria-hidden=\{hidden \? 'true' : undefined\}/);
  assert.match(sidebar, /data-nav-mode=\{props\.page\}/);

  for (const tab of ['activity', 'plan', 'evidence', 'notes', 'report', 'datasets', 'files']) {
    assert.ok(context.includes(`'${tab}'`), `ContextPanel.tsx must declare tab ${tab}`);
  }
  assert.match(context, /data-toggle-context=""/);
  assert.match(context, /data-context-tab=/);

  assert.match(workbench, /className="mobile-backdrop"/);
  assert.match(workbench, /data-close-drawers=""/);
  assert.match(workbench, /preserveFinGPT/);
  assert.match(workbench, /lastPainted/);
  assert.match(workbench, /paintTopbar/);

  assert.doesNotMatch(entry, /getElementById\s*\(\s*['"]app['"]\s*\)/);
  assert.match(entry, /export \{ PrimaryRail \} from '\.\/PrimaryRail';/);
  assert.match(entry, /export \{ Topbar \} from '\.\/Topbar';/);
  assert.match(entry, /export \{ SecondarySidebar \} from '\.\/SecondarySidebar';/);
  assert.match(entry, /export \{ CONTEXT_TABS, ContextPanel \} from '\.\/ContextPanel';/);
});

test('primaryRailModel includes glyphName, core navigation links, and account summary', async () => {
  const { primaryRailModel } = await import('../../app/research_web/ui/shell.mjs');
  const marketRail = primaryRailModel({
    route: { page: 'market' },
    runtime: { execution_engine: 'dsh', report_workflows_allowed: true },
    account: { id: 'u1', username: 'alice', role: 'admin', primary: true },
  });
  assert.ok(marketRail.links.some((link) => link.href === '#/market' && link.active));
  assert.ok(marketRail.links.every((link) => typeof link.glyphName === 'string' && link.glyphName.length > 0));
  assert.equal(marketRail.account?.username, 'alice');
  assert.equal(marketRail.account?.role, 'admin');
  assert.equal(marketRail.links.some((link) => link.href === '#/reports'), false);

  const gatedRail = primaryRailModel({
    route: { page: 'skills' },
    runtime: { execution_engine: 'dsh' },
    account: { id: 'u2', username: 'bob', role: 'user', primary: false },
  });
  assert.equal(gatedRail.links.some((link) => link.href === '#/reports'), false);
  assert.ok(gatedRail.links.some((link) => link.href === '#/skills' && link.active));
});

test('shell-bridge topbarModel, sidebarModel, contextPanelModel, and renderLegacyShell build structured models', async () => {
  const {
    topbarModel,
    searchResultsModel,
    sidebarModel,
    contextPanelModel,
    renderLegacyShell,
  } = await import('../../app/research_web/ui/shell-bridge.mjs');

  const topbar = topbarModel({
    route: { page: 'settings', settingsSection: 'model' },
    page: 'settings',
    settingsSection: 'model',
    runtime: { connected: true, credential_configured: false, message: '请配置模型' },
    search: '600519',
    sessions: [{ id: 's1', mode: 'fingpt', title: '600519 研究', updated_at: '2026-10-20T00:00:00Z' }],
    skills: [{ id: 'sk1', kind: 'skill', name: '财报解读', enabled: true }],
    searchOpen: true,
    detail: null,
  });
  assert.equal(topbar.breadcrumb?.moduleLabel, '设置');
  assert.equal(topbar.breadcrumb?.sectionLabel, '模型服务');
  assert.equal(topbar.runtimeStatus?.tone, 'warning');
  assert.equal(topbar.hasContextControl, false);
  assert.equal(topbar.searchOpen, true);
  assert.equal(topbar.searchResults.sessions.length, 1);
  assert.equal(topbar.searchResults.sessions[0].id, 's1');

  const searchRes = searchResultsModel('财报', [], [{ id: 'sk1', kind: 'skill', name: '财报解读', enabled: true }]);
  assert.equal(searchRes.capabilities[0]?.detailAttr, 'data-skill-shortcut');

  assert.deepEqual(sidebarModel({ nativeFinGPTEntry: true }), { mode: 'hidden' });

  const moduleSidebar = sidebarModel({
    route: { page: 'skills', capabilityKind: 'connector' },
    collapsed: true,
    mobileOpen: true,
  });
  assert.equal(moduleSidebar.mode, 'module');
  assert.equal(moduleSidebar.collapsed, true);
  assert.equal(moduleSidebar.mobileOpen, true);
  assert.ok(moduleSidebar.links.length > 0);

  const convSidebar = sidebarModel({
    route: { page: 'claw', sessionId: 's1' },
    sessions: [
      { id: 's1', mode: 'claw', title: 'Claw 任务一', status: 'running', project_id: 'p1', updated_at: '2026-10-20T00:00:00Z' },
      { id: 's2', mode: 'claw', title: 'Claw 任务二', status: 'completed', updated_at: '2026-10-19T00:00:00Z' },
    ],
    navigation: {
      metadata: { mode: 'claw', revision: 1, pinned: [{ kind: 'session', id: 's1' }], project_order: ['p1'] },
      projects: [{ id: 'p1', name: '研究项目', archived: false }],
      view: { expanded: ['p1'], limit: 10, collapsedSections: [] },
      loaded: true,
    },
  });
  assert.equal(convSidebar.mode, 'conversation');
  assert.equal(convSidebar.pinnedItems.length, 1);
  assert.equal(convSidebar.pinnedItems[0].session?.isExecuting, true);
  assert.equal(convSidebar.recentSessions.length, 1);
  assert.equal(convSidebar.recentSessions[0].id, 's2');

  assert.equal(contextPanelModel({ detail: null }), null);
  const ctx = contextPanelModel({
    detail: { id: 's1', mode: 'claw', activities: [], files: [{ id: 'f1', name: 'report.md' }] },
    selectedTab: 'files',
    mobileOpen: true,
  });
  assert.equal(ctx.badgeLabel, 'CLAW');
  assert.equal(ctx.selectedTab, 'files');
  assert.match(ctx.panelHtml, /report\.md/);

  const legacy = renderLegacyShell({
    className: 'app-shell has-secondary',
    topbar: '<header class="topbar"></header>',
    rail: { page: 'fingpt', links: [{ id: 'fingpt', label: 'FinGPT', href: '#/fingpt', active: true }] },
    sidebar: '<aside class="secondary-sidebar"></aside>',
    page: '<section>main</section>',
    context: '<aside class="context-panel"></aside>',
    overlays: '<button class="mobile-backdrop" data-close-drawers></button>',
  });
  assert.match(legacy, /<div class="navigation-column">/);
  assert.match(legacy, /id="main"/);
  assert.match(legacy, /class="mobile-backdrop"/);
});
