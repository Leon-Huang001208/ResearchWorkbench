import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const root = new URL('../../', import.meta.url);
const read = (relPath) => fs.readFileSync(new URL(relPath, root), 'utf8');

test('ui_frontend package manifest and lockfile pin the approved React 19 toolchain', () => {
  const pkg = JSON.parse(read('app/research_web/ui_frontend/package.json'));
  assert.equal(pkg.name, 'rwb-ui-shell');
  assert.equal(pkg.private, true);
  assert.equal(pkg.type, 'module');
  assert.equal(pkg.scripts?.build, 'tsc --noEmit && vite build');
  assert.deepEqual(pkg.dependencies, {
    react: '19.2.0',
    'react-dom': '19.2.0',
  });
  assert.deepEqual(pkg.devDependencies, {
    '@types/react': '19.2.2',
    '@types/react-dom': '19.2.2',
    typescript: '5.9.3',
    vite: '7.2.4',
  });

  const lock = JSON.parse(read('app/research_web/ui_frontend/package-lock.json'));
  assert.equal(lock.lockfileVersion, 3);
  for (const [name, version] of [
    ['react', '19.2.0'],
    ['react-dom', '19.2.0'],
    ['@types/react', '19.2.2'],
    ['@types/react-dom', '19.2.2'],
    ['typescript', '5.9.3'],
    ['vite', '7.2.4'],
  ]) {
    assert.equal(lock.packages?.[`node_modules/${name}`]?.version, version, `${name}@${version}`);
  }
});

test('ui_frontend styles/*.css use zero bare px > 3px and zero bare hex colors', () => {
  const stylesDir = new URL('app/research_web/ui_frontend/src/styles/', root);
  const cssFiles = fs.readdirSync(stylesDir).filter((name) => name.endsWith('.css')).sort();
  assert.ok(cssFiles.includes('shell.css'), 'styles/shell.css must exist');

  for (const fileName of cssFiles) {
    const raw = fs.readFileSync(new URL(fileName, stylesDir), 'utf8');
    const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');
    const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
      .map((m) => Number(m[1]))
      .filter((value) => value > 3);
    assert.deepEqual(barePx, [], `${fileName}: Unexpected bare px > 3px: ${barePx.join(', ')}`);
    const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
    assert.deepEqual(bareHex, [], `${fileName}: Unexpected bare hex literals: ${bareHex.join(', ')}`);
    if (fileName === 'shell.css') {
      assert.match(css, /var\(--text\)/);
      assert.match(css, /var\(--surface\)/);
    }
  }
});

test('ui_frontend entry exports mountResearchShell and health markers while legacy shell remains untouched', () => {
  const entry = read('app/research_web/ui_frontend/src/entry.tsx');
  assert.match(entry, /export const SHELL_VERSION\b/);
  assert.match(entry, /export const SHELL_HEALTH_MARKER\b/);
  assert.match(entry, /export function getShellHealth\(/);
  assert.match(entry, /export function mountResearchShell\(/);
  assert.match(entry, /export \{ createWorkbench \} from '\.\/workbench';/);
  for (const primitive of [
    'Badge', 'Button', 'Field', 'GlassCard', 'GlassModal', 'GlassSurface',
    'SecretInput', 'SegmentedControl', 'Select', 'StateView', 'StatusBanner',
    'Tabs', 'ToggleSwitch',
  ]) {
    assert.match(entry, new RegExp(`\\b${primitive}\\b`), `entry.tsx must export ${primitive}`);
  }
  assert.doesNotMatch(entry, /document\.getElementById\(['"]app['"]\)/);

  const indexHtml = read('app/research_web/ui/index.html');
  assert.match(indexHtml, /Research Workbench · Research/);
  const appMjs = read('app/research_web/ui/app.mjs');
  assert.match(appMjs, /const defaultCatalogNames =/);
});


test('R1 shell-dist bundle exports FinGPTWorkspace, MarketWorkspace, AssetWorkspace and shell primitives', async (t) => {
  const path = await import('node:path');
  const url = await import('node:url');
  const rootDir = path.resolve(path.dirname(url.fileURLToPath(import.meta.url)), '../..');
  const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const shellBundle = await import(url.pathToFileURL(shellDistEntry).href);
  assert.equal(typeof shellBundle.FinGPTWorkspace, 'function');
  assert.equal(typeof shellBundle.MarketWorkspace, 'function');
  assert.equal(typeof shellBundle.AssetWorkspace, 'function');
  assert.equal(typeof shellBundle.createWorkbench, 'function');
  assert.equal(typeof shellBundle.SettingsWorkbench, 'function');
  assert.equal(typeof shellBundle.PrimaryRail, 'function');
  assert.equal(typeof shellBundle.Topbar, 'function');
  assert.equal(typeof shellBundle.SecondarySidebar, 'function');
  assert.equal(typeof shellBundle.ContextPanel, 'function');
  assert.equal(typeof shellBundle.mountResearchShell, 'function');
  assert.equal(typeof shellBundle.getShellHealth, 'function');
});

test('R1 workspace source contracts, shell-bridge models, and app.mjs routing hold without shell-dist', async () => {
  const path = await import('node:path');
  const url = await import('node:url');
  const rootDir = path.resolve(path.dirname(url.fileURLToPath(import.meta.url)), '../..');

  for (const rel of [
    'app/research_web/ui_frontend/src/FinGPTWorkspace.tsx',
    'app/research_web/ui_frontend/src/MarketWorkspace.tsx',
    'app/research_web/ui_frontend/src/AssetWorkspace.tsx',
  ]) {
    const src = fs.readFileSync(path.join(rootDir, rel), 'utf8');
    assert.equal(src.includes('dangerouslySetInnerHTML'), false, `${rel} must not use dangerouslySetInnerHTML`);
    assert.equal(src.includes('LegacyMarkup'), false, `${rel} must not use LegacyMarkup`);
  }

  const bridge = await import(url.pathToFileURL(path.join(rootDir, 'app/research_web/ui/shell-bridge.mjs')).href);
  assert.equal(typeof bridge.fingptWorkspaceModel, 'function');
  assert.equal(typeof bridge.marketWorkspaceModel, 'function');
  assert.equal(typeof bridge.assetWorkspaceModel, 'function');
  assert.equal(typeof bridge.workspaceNoticesModel, 'function');
  assert.equal(typeof bridge.topbarModel, 'function');
  assert.equal(typeof bridge.sidebarModel, 'function');
  assert.equal(typeof bridge.contextPanelModel, 'function');

  const fgModel = bridge.fingptWorkspaceModel({
    page: 'fingpt',
    state: { researchMode: 'agent', sourceScope: ['datahub', 'uploads'] },
  });
  assert.deepEqual(
    fgModel.researchDepthOptions.map((o) => o.value),
    ['quick', 'deep', 'agent', 'specialist'],
  );
  assert.equal(fgModel.researchDepth, 'agent');
  assert.deepEqual(
    fgModel.researchSourceOptions.map((o) => o.value),
    ['datahub', 'web', 'uploads'],
  );
  assert.deepEqual(fgModel.researchSourceScopes, ['datahub', 'uploads']);

  const mktCalModel = bridge.marketWorkspaceModel({
    route: { page: 'market', marketView: 'calendar' },
  });
  assert.equal(mktCalModel.activeView, 'dashboard');
  assert.equal(mktCalModel.legacyQuotesBanner, false);
  assert.equal('calendarHtml' in mktCalModel, false);

  const mktLegacyQuotesModel = bridge.marketWorkspaceModel({
    route: { page: 'market', marketView: 'quotes' },
  });
  assert.equal(mktLegacyQuotesModel.activeView, 'dashboard');
  assert.equal(mktLegacyQuotesModel.legacyQuotesBanner, true);

  const assetCapModel = bridge.assetWorkspaceModel({
    section: 'assets',
    route: { asset: '600519.SH', assetType: 'stock', assetView: 'capital' },
    assetDataHubState: {
      symbol: '600519.SH',
      data: {
        symbol: '600519.SH',
        margin: [{ date: '2026-10-10', financing_balance: 15000000000, financing_buy: 500000000, financing_repay: 480000000, securities_lending_volume: 12000 }],
        fundFlow: [{ date: '2026-10-10', main_force_inflow: 120000000 }],
        errors: {},
      },
    },
  });
  assert.equal(assetCapModel.topicBlocks.length, 2);
  assert.equal(assetCapModel.topicBlocks[0].id, 'capital-margin');
  assert.equal(assetCapModel.topicBlocks[1].id, 'capital-flow');

  const appSource = read('app/research_web/ui/app.mjs');
  assert.match(appSource, /state\.route\.page === 'fingpt' && state\.route\.clawView !== 'projects'/);
  const shellLoaderSource = fs.readFileSync(
    path.join(rootDir, 'app/research_web/ui/shell-loader.mjs'),
    'utf8',
  );
  const shellBootSource = `${appSource}\n${shellLoaderSource}`;
  assert.equal(
    shellBootSource.includes('旧版降级模式'),
    false,
    'app.mjs must not render legacy fallback banner in browser sessions',
  );
  assert.equal(
    shellBootSource.includes("method: 'HEAD'"),
    false,
    'app.mjs shell-dist probe must use GET Range instead of HEAD (FastAPI static route returns 404 for HEAD)',
  );
  assert.ok(
    shellBootSource.includes("Range: 'bytes=0-0'") && shellBootSource.includes('data-shell-unavailable="1"'),
    'app.mjs / shell-loader.mjs must use Range GET probing and clean browser recovery screen when shell-dist is unavailable',
  );

  const qDrafts = new Map([
    [JSON.stringify(['s-claw-1', 'q-1']), { index: 1, collapsed: false, items: [{ selected: ['A'], custom: '' }, { selected: ['B'], custom: 'ok' }] }],
  ]);
  const clawModel = bridge.fingptWorkspaceModel({
    page: 'claw',
    detail: {
      id: 's-claw-1',
      mode: 'claw',
      approvals: [{ id: 'apr-session-1', title: '写入工作区', detail: '确认写入', status: 'pending' }],
      questions: [
        {
          id: 'q-1',
          items: [
            { id: 'step-1', question: 'Q1', options: [{ label: 'A' }] },
            { id: 'step-2', question: 'Q2', options: [{ label: 'B' }] },
          ],
        },
      ],
    },
    composerMenu: { entry: 'add', view: 'models', query: 'deep' },
    clawCommandRows: [{ value: 'm1', label: 'DeepSeek', disabled: false }],
    questionDrafts: qDrafts,
  });
  assert.equal(clawModel.approvals.length, 1);
  assert.equal(clawModel.approvals[0].id, 'apr-session-1');
  assert.equal(clawModel.pendingQuestionnaire.activeIndex, 1);
  assert.equal(clawModel.pendingQuestionnaire.steps.length, 2);
  assert.equal(clawModel.clawCommandsOpen, true);
  assert.equal(clawModel.clawCommandItems.length, 1);
  assert.equal(clawModel.clawCommandView, 'models');
  assert.equal(clawModel.busy, false);
  assert.match(appSource, /!button\.closest\?\.\('\[data-rwb-react-fingpt\]'\)/);
});

test('all ui_frontend TSX components disallow dangerouslySetInnerHTML and LegacyMarkup', async () => {
  const path = await import('node:path');
  const url = await import('node:url');
  const rootDir = path.resolve(path.dirname(url.fileURLToPath(import.meta.url)), '../..');
  const srcDir = path.join(rootDir, 'app/research_web/ui_frontend/src');

  const collectTsx = (dir) => {
    const out = [];
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) out.push(...collectTsx(full));
      else if (entry.name.endsWith('.tsx')) out.push(full);
    }
    return out;
  };

  const tsxFiles = collectTsx(srcDir).sort();
  assert.ok(tsxFiles.length > 0, 'expected .tsx files under ui_frontend/src');

  for (const absPath of tsxFiles) {
    const rel = path.relative(rootDir, absPath);
    const src = fs.readFileSync(absPath, 'utf8');
    assert.equal(src.includes('dangerouslySetInnerHTML'), false, `${rel} must not use dangerouslySetInnerHTML`);
    assert.equal(src.includes('LegacyMarkup'), false, `${rel} must not use LegacyMarkup`);
  }

  const contextPanelSrc = read('app/research_web/ui_frontend/src/ContextPanel.tsx');
  assert.equal(/\.innerHTML\b/.test(contextPanelSrc), false, 'ContextPanel.tsx must not use .innerHTML');
});

test('Wave 3 workbench hover prefetch, token-based skeleton fallback, and Vite chunk slimming contracts', () => {
  const workbenchSrc = read('app/research_web/ui_frontend/src/workbench.tsx');
  assert.match(workbenchSrc, /export function prefetchRouteChunk\(/);
  assert.match(workbenchSrc, /onMouseOver=\{.*prefetchFromEventTarget/);
  assert.match(workbenchSrc, /onFocus=\{.*prefetchFromEventTarget/);
  assert.match(workbenchSrc, /onMouseEnter=\{.*prefetchFromEventTarget/);
  assert.match(workbenchSrc, /data-route-skeleton=/);
  assert.match(workbenchSrc, /<StateView variant="loading" layout=\{layout\} title="加载工作区" \/>/);
  assert.equal(workbenchSrc.includes('<svg'), false, 'workbench.tsx must not contain inline <svg>');

  const viteCfg = read('app/research_web/ui_frontend/vite.config.mjs');
  assert.match(viteCfg, /cssMinify:\s*true/);
  assert.match(viteCfg, /cssCodeSplit:\s*false/);
  assert.match(viteCfg, /minifyIdentifiers:\s*true/);
  for (const chunkName of [
    'ws-shared',
    'ws-report-shared',
    'ws-settings-data',
    'ws-settings-integrations',
    'ws-settings-admin',
    'ws-fingpt-panel',
    'ws-fingpt-composer',
    'ws-fingpt-terminal',
    'ws-report-editor',
    'ws-datahub',
    'ws-rsi',
    'ws-simulation',
    'ws-intel-legacy',
    'ws-intel-research',
    'ws-assets-f9',
  ]) {
    assert.ok(viteCfg.includes(`'${chunkName}'`), `vite.config.mjs must define split chunk ${chunkName}`);
  }
});

test('Wave 4 workbench ErrorBoundary, Cmd/Ctrl+K quick-search shortcut, browser DOMParser path, and print/responsive CSS contracts', () => {
  const workbenchSrc = read('app/research_web/ui_frontend/src/workbench.tsx');
  assert.equal(
    (workbenchSrc.match(/\.innerHTML\b/g) || []).length,
    0,
    'workbench.tsx must contain 0 .innerHTML usages (DOMParser path only)',
  );
  assert.match(workbenchSrc, /const parsedNodes = parseMarkupIntoNodes\(page\)/);
  assert.match(workbenchSrc, /if \(typeof DOMParser !== 'undefined'\)/);
  assert.match(workbenchSrc, /export class WorkspaceErrorBoundary\b/);
  assert.match(workbenchSrc, /data-workspace-error-boundary=/);
  assert.match(workbenchSrc, /data-workspace-error-retry=/);
  assert.match(workbenchSrc, /重新加载当前模块/);
  assert.match(workbenchSrc, /export function sanitizeWorkspaceErrorMessage\(/);
  assert.match(workbenchSrc, /export function handleGlobalQuickSearchShortcut\(/);
  assert.match(workbenchSrc, /event\.metaKey \|\| event\.ctrlKey/);
  assert.match(workbenchSrc, /#rwb-global-quick-search \.rwb-gqs-input/);

  const viteCfg = read('app/research_web/ui_frontend/vite.config.mjs');
  assert.ok(viteCfg.includes("'ws-ui-core'"), 'vite.config.mjs must isolate leaf primitives in ws-ui-core');
  for (const w5Chunk of [
    'ws-rsi-core',
    'ws-rsi-panels',
    'ws-plugins',
    'ws-account',
    'ws-topics',
    'ws-overlays',
    'ws-fingpt-viewers',
    'ws-report-reader',
  ]) {
    assert.ok(viteCfg.includes(`'${w5Chunk}'`), `vite.config.mjs must define Wave 5 split chunk ${w5Chunk}`);
  }
  for (const trackBDir of [
    '/src/intel/calendar/',
    '/src/strategy/journal/',
    '/src/account/history/',
    '/src/overlays/',
    '/src/reports/editor/sidebar/',
    '/src/fingpt/composer/',
  ]) {
    assert.ok(viteCfg.includes(trackBDir), `vite.config.mjs must proactively route Track B dir ${trackBDir}`);
  }

  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css').replace(/\/\*[\s\S]*?\*\//g, '');
  assert.match(shellCss, /@media print\s*\{[\s\S]*?\.primary-rail[\s\S]*?display:\s*none\s*!important;/);
  assert.match(shellCss, /@media print\s*\{[\s\S]*?break-inside:\s*avoid;/);
  assert.match(shellCss, /@media \(max-width:\s*80rem\)/);
  assert.match(shellCss, /@media \(max-width:\s*48rem\)/);
  assert.match(shellCss, /\.rwb-workspace-error-boundary\s*\{/);
});

test('Phase 3 M1 workspace-types, workspace-utils, and EventLabSection expose required contracts', () => {
  const typesSrc = read('app/research_web/ui_frontend/src/workspace-types.ts');
  for (const iface of [
    'EventLabSectionProps',
    'IntelWorkspaceProps',
    'SimulationWorkspaceProps',
    'SkillsWorkspaceProps',
    'ReportsWorkspaceProps',
    'OperationsWorkspaceProps',
    'ProgressWorkspaceProps',
    'AccountHistoryWorkspaceProps',
    'OverlaysHostProps',
  ]) {
    assert.match(typesSrc, new RegExp(`export interface ${iface}\\b`), `workspace-types.ts must export ${iface}`);
  }

  const utilsSrc = read('app/research_web/ui_frontend/src/workspace-utils.tsx');
  assert.match(utilsSrc, /export function sanitizeHref\(/);
  assert.match(utilsSrc, /export function SafeMarkdown\(/);
  assert.match(utilsSrc, /export function DataTable\(/);
  assert.equal(utilsSrc.includes('dangerouslySetInnerHTML'), false);

  const eventLabSrc = read('app/research_web/ui_frontend/src/EventLabSection.tsx');
  assert.match(eventLabSrc, /export function EventLabSection\(/);
  for (const attr of [
    'data-event-timeline',
    'data-event-filter',
    'data-event-item',
    'data-event-lab',
    'data-event-study-run',
    'data-event-score',
  ]) {
    assert.ok(eventLabSrc.includes(attr), `EventLabSection.tsx must preserve ${attr}`);
  }
});

test('R1 high-density table scroll containers enforce keyboard focusability, region semantics, scope="col", and focus-visible CSS', () => {
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css').replace(/\/\*[\s\S]*?\*\//g, '');
  assert.match(
    shellCss,
    /\.market-table-scroll:focus-visible\s*\{[^}]*outline:\s*2px\s+solid\s+var\(--focus\);[^}]*outline-offset:\s*-2px;/,
    'shell.css must style .market-table-scroll:focus-visible with var(--focus) outline',
  );

  for (const rel of [
    'app/research_web/ui_frontend/src/workspace-utils.tsx',
    'app/research_web/ui_frontend/src/MarketWorkspace.tsx',
    'app/research_web/ui_frontend/src/AssetWorkspace.tsx',
    'app/research_web/ui_frontend/src/OperationsWorkspace.tsx',
  ]) {
    const src = read(rel);
    assert.ok(src.includes('tabIndex={0}'), `${rel} must set tabIndex={0} on .market-table-scroll`);
    assert.ok(src.includes('role="region"'), `${rel} must set role="region" on .market-table-scroll`);
    assert.ok(src.includes('aria-label='), `${rel} must set aria-label on .market-table-scroll`);
    assert.ok(src.includes('scope="col"'), `${rel} must set scope="col" on table <th> headers`);
  }
});
