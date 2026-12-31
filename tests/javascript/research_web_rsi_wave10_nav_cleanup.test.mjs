import assert from 'node:assert/strict';
import fs from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import { assetTabs } from '../../app/research_web/ui/navigation-catalog.mjs';
import { secondaryEntries } from '../../app/research_web/ui/module-navigation.mjs';
import { primaryRailModel } from '../../app/research_web/ui/shell.mjs';
import { assetsDockMenu, fingptDestinations, fingptWorkbenchHref, reportsDockMenu, rsiDestinations, skillsDockMenu } from './helpers/site-navigation.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

const PRIMARY_RAIL_TSX = path.join(UI_SRC, 'PrimaryRail.tsx');
const RESEARCH_DRAFTS_TSX = path.join(UI_SRC, 'ResearchDrafts.tsx');
const TOPBAR_TSX = path.join(UI_SRC, 'Topbar.tsx');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');
const RSI_NAV_TS = path.join(UI_SRC, 'rsi-navigation.ts');

async function loadPrimaryRailActiveResolver() {
  const rsiNavSrc = fs.readFileSync(RSI_NAV_TS, 'utf-8');
  const primaryRailSrc = fs.readFileSync(PRIMARY_RAIL_TSX, 'utf-8');
  const fnStart = primaryRailSrc.indexOf('function isSubItemActive(');
  const fnEnd = primaryRailSrc.indexOf('function focusableFlyoutLinks(');
  assert.ok(fnStart > 0 && fnEnd > fnStart, 'Could not locate isSubItemActive in PrimaryRail.tsx');

  const combinedTs = [
    rsiNavSrc.replace(/export\s+/g, ''),
    primaryRailSrc.slice(fnStart, fnEnd),
    'export { rsiStages, isSubItemActive };',
  ].join('\n');
  const jsCode = stripTypeScriptTypes(combinedTs);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('Wave 10 Nav Cleanup: PrimaryRail FinGPT flyout has exactly 2 crisp 4-char items and zero dumped rsi-* stage items', () => {
  const src = fs.readFileSync(PRIMARY_RAIL_TSX, 'utf-8');
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf-8');

  const fingptBlock = src.match(/\{\s*page:\s*'fingpt',[\s\S]*?items:\s*\[([\s\S]*?)\],?\s*\}/);
  assert.ok(fingptBlock, 'PrimaryRail.tsx must define FinGPT MODULE_GROUPS entry');
  const itemsBody = fingptBlock[1];

  // Zero spread of rsiStages or raw dumped stage items
  assert.doesNotMatch(itemsBody, /Object\.entries\s*\(\s*rsiStages\s*\)/);
  assert.doesNotMatch(itemsBody, /rsi-controls|rsi-coverage|rsi-reproduction|rsi-inbox/);

  const parsedItems = [
    ...itemsBody.matchAll(
      /\{\s*id:\s*'([^']+)',\s*label:\s*'([^']+)',\s*href:\s*'([^']+)',\s*icon:\s*'([^']+)'\s*\}/g,
    ),
  ].map((m) => ({ id: m[1], label: m[2], href: m[3], icon: m[4] }));

  assert.deepEqual(parsedItems, [
    { id: 'ask', label: '新建研究', href: '#/fingpt?view=ask', icon: 'compose' },
    { id: 'rsi-workbench', label: '策略研究', href: '#/fingpt?view=projects&rsi=evidence', icon: 'chart' },
  ]);

  for (const item of parsedItems) {
    assert.match(iconsSrc, new RegExp(`\\b${item.icon}\\s*:`), `ShellIcon "${item.icon}" must exist in icons.tsx`);
  }
});

test('Wave 10 Nav Cleanup: PrimaryRail isSubItemActive highlights rsi-workbench for all 9 RSI deep links and ask for ask/projects', async () => {
  const { rsiStages, isSubItemActive } = await loadPrimaryRailActiveResolver();
  const stageKeys = Object.keys(rsiStages);
  assert.equal(stageKeys.length, 9, 'All 9 RSI stages must remain defined');

  const items = [
    { id: 'ask', label: '新建研究', href: '#/fingpt?view=ask' },
    { id: 'rsi-workbench', label: '策略研究', href: '#/fingpt?view=projects&rsi=evidence' },
  ];

  const activeIdsFor = (hash, activeView) =>
    items.filter((item) => isSubItemActive(item, hash, 'fingpt', 'fingpt', activeView)).map((item) => item.id);

  assert.deepEqual(activeIdsFor('#/fingpt?view=ask', 'ask'), ['ask']);
  assert.deepEqual(activeIdsFor('#/fingpt?view=projects', 'projects'), ['ask']);
  assert.deepEqual(activeIdsFor('#/fingpt?project=default&view=projects', 'projects'), ['ask']);

  for (const stage of stageKeys) {
    assert.deepEqual(
      activeIdsFor(`#/fingpt?view=projects&rsi=${stage}`, 'projects'),
      ['rsi-workbench'],
      `Stage "${stage}" must highlight rsi-workbench`,
    );
    assert.deepEqual(
      activeIdsFor(`#/fingpt?view=projects&rsi=${stage}&draft_id=draft-42`, 'projects'),
      ['rsi-workbench'],
      `Scoped stage "${stage}" must highlight rsi-workbench`,
    );
  }
});

test('Wave 10 Nav Cleanup: runtime secondaryEntries & primaryRailModel stay 100% synced with 2-item FinGPT flyout across all 9 RSI stages', () => {
  assert.equal(rsiDestinations.length, 9);

  for (const [legacyId, , href] of rsiDestinations) {
    const route = parseRoute(href);
    const entries = secondaryEntries(route);
    assert.equal(entries.length, 2, `${href} must yield exactly 2 FinGPT entries`);
    assert.deepEqual(
      entries.map((item) => [item.id, item.label, item.href]),
      fingptDestinations,
      href,
    );
    assert.deepEqual(
      entries.filter((item) => item.active).map((item) => item.id),
      ['rsi-workbench'],
      href,
    );
    assert.equal(
      entries.some((item) => item.id === legacyId),
      false,
      `Must not dump raw ${legacyId} into FinGPT flyout`,
    );

    const rail = primaryRailModel({ route });
    assert.equal(rail.moduleItems.fingpt.length, 2);
    assert.deepEqual(
      rail.moduleItems.fingpt.filter((item) => item.active).map((item) => item.id),
      ['rsi-workbench'],
    );
    assert.equal(
      rail.moduleItems.fingpt.some((item) => ['rsi-controls', 'rsi-coverage'].includes(item.id)),
      false,
    );

    const scopedRoute = parseRoute(`${href}&draft_id=project-9`);
    const scopedRail = primaryRailModel({ route: scopedRoute });
    assert.deepEqual(
      scopedRail.moduleItems.fingpt.map((item) => [item.id, item.href, item.active]),
      [
        ['ask', '#/fingpt?view=ask', false],
        ['rsi-workbench', `${fingptWorkbenchHref}&draft_id=project-9`, true],
      ],
    );
  }
});

test('Wave 10 Nav Cleanup: Topbar QUICK_COMMANDS includes unified 策略研究 entry', () => {
  const topbarSrc = fs.readFileSync(TOPBAR_TSX, 'utf-8');
  assert.match(
    topbarSrc,
    /\{\s*id:\s*'fingpt-rsi-workbench',\s*label:\s*'策略研究',\s*group:\s*'研究',\s*href:\s*'#\/fingpt\?view=projects&rsi=evidence',\s*icon:\s*'chart'/,
  );
});

test('Wave 10 Nav Cleanup: ResearchDrafts (entry="projects") wires 进入策略研究 & RsiAdminGrantDrawer with strict V3 & hooks hygiene', () => {
  const src = fs.readFileSync(RESEARCH_DRAFTS_TSX, 'utf-8');

  assert.match(src, /import\s+\{\s*RsiAdminGrantDrawer\s*\}\s+from\s+'\.\/rsi\/RsiAdminGrantDrawer';/);
  assert.match(src, /const\s+\[adminDrawerOpen,\s*setAdminDrawerOpen\]\s*=\s*useState\(false\);/);
  assert.match(
    src,
    /<a\s+href="#\/fingpt\?view=projects&rsi=evidence"\s+data-rsi-open-workbench="">进入策略研究<\/a>/,
  );
  assert.match(
    src,
    /<Button[\s\S]*?size="sm"[\s\S]*?variant="ghost"[\s\S]*?data-rsi-projects-admin-grants=""[\s\S]*?onClick=\{\(\)\s*=>\s*setAdminDrawerOpen\(true\)\}[\s\S]*?>\s*授权与数据绑定\s*<\/Button>/,
  );
  assert.match(
    src,
    /<RsiAdminGrantDrawer[\s\S]*?open=\{adminDrawerOpen\}[\s\S]*?onClose=\{\(\)\s*=>\s*setAdminDrawerOpen\(false\)\}[\s\S]*?onChanged=\{\(\)\s*=>\s*void\s+reset\(\)\}[\s\S]*?\/>/,
  );

  // Existing upload / import / overview links stay intact
  assert.match(src, /<PdfUploadControl current=\{current\} onUploaded=\{handleUploaded\} \/>/);
  assert.match(src, /<LocalReportImportControl current=\{current\} onImported=\{handleLocalImported\} \/>/);
  assert.match(src, /<a href="#\/overview">从总览页选择研报<\/a>/);

  // Rules of Hooks hygiene inside DraftPanel: all hooks before return
  const panelStart = src.indexOf('function DraftPanel(');
  const panelEnd = src.indexOf('function previewHref(');
  assert.ok(panelStart > 0 && panelEnd > panelStart);
  const panelBody = src.slice(panelStart, panelEnd);
  const returnIdx = panelBody.indexOf('return <section');
  assert.ok(returnIdx > 0);
  const afterReturn = panelBody.slice(returnIdx);
  assert.doesNotMatch(afterReturn, /\buse(State|Effect|Memo|Callback|Ref|SyncExternalStore)\s*\(/);

  // V3 safety: zero inline SVG, zero dangerouslySetInnerHTML, zero bare hex/rgba
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/);
});

test('Wave 10 Nav Cleanup: Assets & Skills Dock flyouts are trimmed to 2 clean items while preserving all in-page tabs & deep links', async () => {
  const src = fs.readFileSync(PRIMARY_RAIL_TSX, 'utf-8');
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf-8');
  const { isSubItemActive } = await loadPrimaryRailActiveResolver();

  // PrimaryRail.tsx MODULE_GROUPS: assets has 2 clean items (全市场看盘, 自选终端)
  const assetsBlock = src.match(/\{\s*page:\s*'assets',[\s\S]*?items:\s*\[([\s\S]*?)\],?\s*\}/);
  assert.ok(assetsBlock);
  const assetsItems = [
    ...assetsBlock[1].matchAll(
      /\{\s*id:\s*'([^']+)',\s*label:\s*'([^']+)',\s*href:\s*'([^']+)',\s*icon:\s*'([^']+)'\s*\}/g,
    ),
  ].map((m) => ({ id: m[1], label: m[2], href: m[3], icon: m[4] }));
  assert.deepEqual(assetsItems, [
    { id: 'search', label: '全市场看盘', href: '#/assets/search', icon: 'search' },
    { id: 'assets', label: '自选终端', href: '#/assets', icon: 'candles' },
  ]);
  for (const item of assetsItems) {
    assert.match(iconsSrc, new RegExp(`\\b${item.icon}\\s*:`));
  }

  // PrimaryRail.tsx MODULE_GROUPS: skills has 2 clean items (技能, 连接器)
  const skillsBlock = src.match(/\{\s*page:\s*'skills',[\s\S]*?items:\s*\[([\s\S]*?)\],?\s*\}/);
  assert.ok(skillsBlock);
  const skillsItems = [
    ...skillsBlock[1].matchAll(
      /\{\s*id:\s*'([^']+)',\s*label:\s*'([^']+)',\s*href:\s*'([^']+)',\s*icon:\s*'([^']+)'\s*\}/g,
    ),
  ].map((m) => ({ id: m[1], label: m[2], href: m[3], icon: m[4] }));
  assert.deepEqual(skillsItems, [
    { id: 'skill', label: '技能', href: '#/skills?kind=skill', icon: 'spark' },
    { id: 'connector', label: '连接器', href: '#/skills?kind=connector', icon: 'plug' },
  ]);
  for (const item of skillsItems) {
    assert.match(iconsSrc, new RegExp(`\\b${item.icon}\\s*:`));
  }

  // Legacy asset stub pages (AssetWorkbenchSection.tsx & indexes/funds/bonds tabs) are completely removed without redirect shims
  assert.equal(fs.existsSync(path.join(UI_SRC, 'assets/AssetWorkbenchSection.tsx')), false);
  assert.doesNotMatch(fs.readFileSync(path.join(UI_SRC, 'AssetWorkspace.tsx'), 'utf-8'), /AssetWorkbenchSection/);
  assert.deepEqual(assetTabs, [
    ['search', '全市场看盘', '#/assets/search'],
    ['assets', '自选终端', '#/assets'],
  ]);
  for (const retiredHash of ['#/assets/indexes', '#/assets/funds', '#/assets/bonds', '#/skills?kind=plugin']) {
    assert.equal(legacyRouteTarget(retiredHash), null, `${retiredHash} must not add a redirect shim`);
  }

  // Runtime primaryRailModel & secondaryEntries both expose 2 clean items for assets; legacy bookmarks normalize to assets
  for (const [hash, expectedDockActive, expectedInPageActive] of [
    ['#/assets/search', ['search'], ['search']],
    ['#/assets/search?asset=600000&view=news', ['search'], ['search']],
    ['#/assets', ['assets'], ['assets']],
    ['#/assets?tab=watchlist', ['assets'], ['assets']],
    ['#/assets?asset=600000&view=announcements', ['assets'], ['assets']],
    ['#/assets/indexes', ['assets'], ['assets']],
    ['#/assets/funds', ['assets'], ['assets']],
    ['#/assets/bonds', ['assets'], ['assets']],
  ]) {
    const route = parseRoute(hash);
    assert.equal(route.section, 'assets', hash);
    const rail = primaryRailModel({ route });
    assert.deepEqual(rail.moduleItems.assets.map((i) => i.href), assetsDockMenu, hash);
    assert.deepEqual(rail.moduleItems.assets.filter((i) => i.active).map((i) => i.id), expectedDockActive, hash);

    const inPage = secondaryEntries(route);
    assert.equal(inPage.length, 2, `assetTabs trimmed to 2 items for ${hash}`);
    assert.deepEqual(inPage.filter((i) => i.active).map((i) => i.id), expectedInPageActive, hash);
  }
  for (const [hash, expectedStandalone] of [
    ['#/assets/search', ['search']],
    ['#/assets/search?asset=600000&view=news', ['search']],
    ['#/assets', ['assets']],
    ['#/assets?tab=watchlist', ['assets']],
    ['#/assets?asset=600000&view=announcements', ['assets']],
  ]) {
    const standaloneActive = assetsItems.filter((i) => isSubItemActive(i, hash, 'assets', 'assets')).map((i) => i.id);
    assert.deepEqual(standaloneActive, expectedStandalone, `PrimaryRail standalone ${hash}`);
  }

  // Duplicate plugin tab removed from SkillsWorkspace (unknown kind falls back naturally to skill; plugins live in #/settings/plugins)
  const skillsConstantsSrc = fs.readFileSync(path.join(UI_SRC, 'skills/skills-constants.ts'), 'utf-8');
  const skillsWorkspaceSrc = fs.readFileSync(path.join(UI_SRC, 'SkillsWorkspace.tsx'), 'utf-8');
  const kindTabsBlock = skillsConstantsSrc.match(/export const KIND_TABS[\s\S]*?=\s*\[([\s\S]*?)\];/);
  assert.ok(kindTabsBlock);
  assert.doesNotMatch(kindTabsBlock[1], /id:\s*'plugin'/);
  assert.doesNotMatch(skillsWorkspaceSrc, /PluginsSettingsTab/);
  assert.deepEqual(
    [parseRoute('#/skills?kind=plugin').page, parseRoute('#/skills?kind=plugin').capabilityKind],
    ['skills', 'skill'],
  );

  // Runtime primaryRailModel projects 2 items for skills while secondaryEntries preserves all 5 in-page views
  for (const [hash, expectedDockActive, expectedInPageActive] of [
    ['#/skills?kind=skill', ['skill'], ['skill']],
    ['#/skills?kind=skill&view=mine', ['skill'], ['mine']],
    ['#/skills?kind=method', ['skill'], ['skill']],
    ['#/skills?view=mine&kind=workflow', ['skill'], ['mine']],
    ['#/skills?kind=connector', ['connector'], ['connector']],
    ['#/skills?kind=connector&view=market', ['connector'], ['market']],
    ['#/skills?kind=connector&view=connections', ['connector'], ['connections']],
    ['#/skills?kind=tool', ['connector'], ['connector']],
    ['#/skills?view=connections&kind=data', ['connector'], ['connections']],
  ]) {
    const route = parseRoute(hash);
    const rail = primaryRailModel({ route });
    assert.deepEqual(rail.moduleItems.skills.map((i) => i.href), skillsDockMenu, hash);
    assert.deepEqual(rail.moduleItems.skills.filter((i) => i.active).map((i) => i.id), expectedDockActive, hash);

    const standaloneActive = skillsItems.filter((i) => isSubItemActive(i, hash, 'skills', 'skills')).map((i) => i.id);
    assert.deepEqual(standaloneActive, expectedDockActive, `PrimaryRail standalone ${hash}`);

    const inPage = secondaryEntries(route);
    assert.equal(inPage.length, 5, `in-page skills tabs trimmed to 5 items for ${hash}`);
    assert.deepEqual(inPage.filter((i) => i.active).map((i) => i.id), expectedInPageActive, hash);
  }
});

test('Wave 10 Nav Cleanup: Reports Dock is a single clean item while keeping #/reports?view=local working internally', async () => {
  const src = fs.readFileSync(PRIMARY_RAIL_TSX, 'utf-8');
  const { isSubItemActive } = await loadPrimaryRailActiveResolver();

  const reportsBlock = src.match(/\{\s*page:\s*'reports',[\s\S]*?items:\s*\[([\s\S]*?)\],?\s*\}/);
  assert.ok(reportsBlock);
  const reportsItems = [
    ...reportsBlock[1].matchAll(
      /\{\s*id:\s*'([^']+)',\s*label:\s*'([^']+)',\s*href:\s*'([^']+)',\s*icon:\s*'([^']+)'\s*\}/g,
    ),
  ].map((m) => ({ id: m[1], label: m[2], href: m[3], icon: m[4] }));
  assert.deepEqual(reportsItems, [
    { id: 'reports', label: '报告', href: '#/reports', icon: 'navReports' },
  ]);

  const owner = { id: 'owner', username: 'owner', role: 'admin', primary: true };
  const member = { id: 'member', username: 'member', role: 'user', primary: false };

  for (const hash of [
    '#/reports',
    '#/reports?view=desk',
    '#/reports?view=team',
    '#/reports?view=templates',
    '#/reports?view=library',
    '#/reports?view=workflows',
    '#/reports?view=local',
    '#/reports?source_id=sample&view=local&version=A',
  ]) {
    const route = parseRoute(hash);
    const rail = primaryRailModel({ route, account: owner });
    assert.deepEqual(rail.moduleItems.reports.map((i) => i.href), reportsDockMenu, hash);
    assert.deepEqual(
      rail.moduleItems.reports.map((i) => [i.id, i.label, i.href, i.active]),
      [['reports', '报告', '#/reports', true]],
      hash,
    );

    const standaloneActive = reportsItems
      .filter((i) => isSubItemActive(i, hash, 'reports', 'reports', route.reportView))
      .map((i) => i.id);
    assert.deepEqual(standaloneActive, ['reports'], `PrimaryRail standalone ${hash}`);

    // In-page secondaryEntries still preserves full 5 tabs and #/reports?view=local for internal links
    const entries = secondaryEntries(route, { account: owner });
    assert.equal(entries.length, 5, hash);
    if (hash.includes('view=local')) {
      assert.deepEqual(entries.filter((i) => i.active).map((i) => i.id), ['local'], hash);
    }
  }

  // Restricted account gets 1 direct Dock entry pointing to #/reports?view=local
  const restrictedRail = primaryRailModel({ route: parseRoute('#/reports?view=local'), account: member });
  assert.deepEqual(
    restrictedRail.moduleItems.reports.map((i) => [i.id, i.label, i.href, i.active]),
    [['reports', '报告', '#/reports?view=local', true]],
  );
  assert.equal(secondaryEntries(parseRoute('#/reports?view=local'), { account: member }).length, 3);
});

test('Wave 10 Projects V3: centered 2-column institutional workspace hides left 16px strip and folds secondary forms into popovers', () => {
  const opsSrc = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/OperationsWorkspace.tsx'),
    'utf-8',
  );
  const panelsSrc = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/operations/ClawProjectPanels.tsx'),
    'utf-8',
  );
  const draftsSrc = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/ResearchDrafts.tsx'),
    'utf-8',
  );
  const opsCss = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/styles/phase3-ops-overlays.css'),
    'utf-8',
  );
  const rsiCss = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/styles/research-rsi.css'),
    'utf-8',
  );

  // Centered 2-column layout in OperationsWorkspace + ClawProjectPanels
  assert.match(opsSrc, /rwb-projects-v3/);
  assert.match(opsSrc, /rwb-projects-v3-head/);
  assert.match(opsSrc, /rwb-projects-v3-grid/);
  assert.match(opsSrc, /rwb-projects-v3-primary/);
  assert.match(opsSrc, /rwb-projects-v3-secondary/);
  assert.match(opsSrc, /ClawProjectHeaderActions/);
  assert.doesNotMatch(opsSrc, /<GlassCard\b/);
  assert.doesNotMatch(panelsSrc, /<GlassCard\b/);

  // Secondary forms (create / manage / reference target) tucked inside native <details> popovers
  assert.match(panelsSrc, /className="rwb-projects-v3-popover"/);
  assert.match(panelsSrc, /data-claw-project-create/);
  assert.match(panelsSrc, /data-claw-new-session/);
  assert.match(panelsSrc, /data-claw-reference-target/);
  assert.match(draftsSrc, /rwb-drafts-v3-head/);
  assert.match(draftsSrc, /data-rsi-drafts-more/);

  // CSS rules for 74rem centered 2-col layout + hiding collapsed .secondary-sidebar on [data-claw-projects]
  assert.match(opsCss, /\.rwb-projects-v3\s*\{[\s\S]*max-inline-size:\s*74rem/);
  assert.match(opsCss, /\.rwb-projects-v3-grid\s*\{[\s\S]*grid-template-columns:/);
  assert.match(
    rsiCss,
    /:has\(:is\(\.rwb-rsi,\s*\[data-claw-projects\]\)\)\s+\.navigation-column\s+\.secondary-sidebar/,
  );
});

test('Dock flyout viewport suppresses double scrollbars and uses ceil height measurement', () => {
  const shellCss = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/styles/shell.css'),
    'utf-8',
  );
  const railSrc = fs.readFileSync(PRIMARY_RAIL_TSX, 'utf-8');
  const viewportMatch = shellCss.match(/\.rwb-dock-flyout-viewport\s*\{([^}]*)\}/);
  assert.ok(viewportMatch, 'shell.css must define .rwb-dock-flyout-viewport');
  assert.match(viewportMatch[1], /overflow:\s*hidden;/);
  assert.doesNotMatch(viewportMatch[1], /overflow-y:\s*auto/);
  assert.match(railSrc, /Math\.ceil\(rectHeight \|\| flyoutBodyRef\.current\.offsetHeight\)/);
});
