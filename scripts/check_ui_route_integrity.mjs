#!/usr/bin/env node
/**
 * Zero-browser static guardrail for Research Workbench UI routes, navigation parity,
 * internal hash links, retired-route cleanup, and legacy innerHTML/island ratchets.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEFAULT_ROOT = path.resolve(__dirname, '..');

const KNOWN_PAGES = new Set([
  'today',
  'fingpt',
  'qa',
  'specialist',
  'claw',
  'reports',
  'delivery',
  'topics',
  'market',
  'assets',
  'simulation',
  'workbench',
  'frameworks',
  'skills',
  'history',
  'operations',
  'settings',
  'account',
  'intel',
  'aihot',
  'progress',
  'research-bots',
  'automations',
]);

// Minimal allowlist for intentional legacy/redirect definitions.
const LEGACY_REDIRECT_LINK_ALLOWLIST = new Set([
  'app/research_web/ui/core.mjs',
  'app/research_web/ui/app.mjs',
  'app/research_web/ui/server/account-workspace.mjs',
]);

const RETIRED_QUICK_COMMAND_HREFS = new Set([
  '#/aihot/daily',
  '#/market?view=calendar',
  '#/market/calendar',
  '#/settings/docs',
  '#/settings/connections',
]);

// Ratchet baselines: counts may only decrease as legacy views migrate to React.
export const LEGACY_HOST_RATCHET = Object.freeze({
  tsxInnerHtmlPerFile: Object.freeze({
    'app/research_web/ui_frontend/src/ContextPanel.tsx': 1,
    'app/research_web/ui_frontend/src/workbench.tsx': 2,
  }),
  tsxLegacyHostPerFile: Object.freeze({
    'app/research_web/ui_frontend/src/workbench.tsx': 4,
  }),
  forbiddenTsxIdentifiers: Object.freeze([
    'HtmlIslandHost',
    'ReplaceWithIslandHost',
    'CalendarHostView',
  ]),
  mjsInnerHtmlTotalMax: 138,
});

function walkFiles(dir, exts, rootDir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const abs = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (['shell-dist', 'vendor', 'node_modules', '__pycache__'].includes(entry.name)) continue;
      out.push(...walkFiles(abs, exts, rootDir));
    } else if (exts.some((ext) => entry.name.endsWith(ext))) {
      out.push(path.relative(rootDir, abs).split(path.sep).join('/'));
    }
  }
  return out.sort();
}

function readRel(rootDir, relPath) {
  return fs.readFileSync(path.join(rootDir, relPath), 'utf8');
}

function extractPrimaryRailModules(primaryRailSrc) {
  const blockMatch = primaryRailSrc.match(/const MODULE_GROUPS:\s*ModuleGroupDef\[\]\s*=\s*\[([\s\S]*?)\n\];/);
  if (!blockMatch) return { modules: [], subItems: [] };
  const body = blockMatch[1];
  const modules = [];
  const subItems = [];
  const groupRegex = /\{\s*page:\s*'([^']+)',\s*title:\s*'([^']+)',\s*href:\s*'([^']+)',\s*icon:\s*'([^']+)',\s*items:\s*\[([\s\S]*?)\],?\s*\}/g;
  for (const gm of body.matchAll(groupRegex)) {
    const page = gm[1];
    const title = gm[2];
    const href = gm[3];
    const itemsBody = gm[5];
    const items = [];
    for (const im of itemsBody.matchAll(/\{\s*id:\s*'([^']+)',\s*label:\s*'([^']+)',\s*href:\s*'([^']+)',\s*icon:\s*'([^']+)'\s*\}/g)) {
      const item = { page, id: im[1], label: im[2], href: im[3], icon: im[4] };
      items.push(item);
      subItems.push(item);
    }
    modules.push({ page, title, href, items });
  }
  return { modules, subItems };
}

function extractQuickCommands(topbarSrc) {
  const blockMatch = topbarSrc.match(/const QUICK_COMMANDS:[\s\S]*?=\s*\[([\s\S]*?)\n\];/);
  if (!blockMatch) return [];
  const commands = [];
  for (const m of blockMatch[1].matchAll(/\{\s*id:\s*'([^']+)',\s*label:\s*'([^']+)',\s*group:\s*'([^']+)',\s*href:\s*'([^']+)'/g)) {
    commands.push({ id: m[1], label: m[2], group: m[3], href: m[4] });
  }
  return commands;
}

function extractPageGuideKeys(guideSrc) {
  const blockMatch = guideSrc.match(/export const PAGE_GUIDE_CATALOG:\s*Record<string,\s*PageGuideEntry>\s*=\s*\{([\s\S]*?)\n\};/);
  if (!blockMatch) return new Set();
  const keys = new Set();
  for (const m of blockMatch[1].matchAll(/^\s{2}'([a-z0-9-]+)':\s*\{/gm)) {
    keys.add(m[1]);
  }
  return keys;
}

function expectedGuideIdForHref(href) {
  const cleaned = String(href || '').trim().replace(/^#\/?/, '');
  const [rawPath = '', rawQuery = ''] = cleaned.split('?');
  const p = rawPath.replace(/\/+$/, '').toLowerCase();
  const params = new URLSearchParams(rawQuery);
  const view = (params.get('view') || '').toLowerCase();
  const kind = (params.get('kind') || '').toLowerCase();
  if (p === 'today') return 'today';
  if (p === 'fingpt' && view === 'projects') return 'fingpt-projects';
  if (p === 'fingpt' && view === 'ask') return 'fingpt-terminal';
  if (p === 'history' && params.get('mode') === 'fingpt') return 'fingpt-history';
  if (p === 'market') {
    if (view === 'ranking') return 'market-ranking';
    if (view === 'sectors') return 'market-sectors';
    if (view === 'macro') return 'market-macro';
    if (view === 'cockpit') return 'market-cockpit';
    return 'market-dashboard';
  }
  if (p === 'assets' && view === 'dossiers') return 'dossiers';
  if (p === 'assets/search') return 'assets-search';
  if (p === 'assets') return 'assets-watchlist';
  if (p === 'intel/discovery') return 'intel-discovery';
  if (p === 'intel/hot') return 'intel-hot';
  if (p === 'intel/search') return 'intel-search';
  if (p === 'intel/chain') return 'intel-chain';
  if (p === 'intel/timeline') return 'intel-timeline';
  if (p === 'frameworks') return 'frameworks';
  if (p === 'frameworks/themes') return 'frameworks-themes';
  if (p === 'frameworks/entities') return 'frameworks-entities';
  if (p === 'simulation/cockpit') return 'simulation-cockpit';
  if (p === 'simulation/macro') return 'simulation-macro';
  if (p === 'simulation/journal') return 'simulation-journal';
  if (p === 'simulation/etf') return 'simulation-etf';
  if (p === 'simulation/methods') return 'simulation-methods';
  if (p === 'simulation/etf-legacy') return 'simulation-etf-legacy';
  if (p === 'simulation/strategies') return 'simulation-strategies';
  if (p === 'simulation/events') return 'simulation-events';
  if (p === 'simulation/scores') return 'simulation-scores';
  if (p === 'reports') return 'reports';
  if (p === 'delivery') return 'delivery';
  if (p === 'topics') return 'topics';
  if (p === 'skills') return kind === 'connector' ? 'skills-connector' : 'skills';
  return '';
}

function extractLegacyArchiveHrefs(settingsTsx) {
  const start = settingsTsx.indexOf('data-settings-legacy-archive=""');
  if (start === -1) return [];
  const end = settingsTsx.indexOf('</section>', start);
  const slice = end === -1 ? settingsTsx.slice(start) : settingsTsx.slice(start, end);
  return [...slice.matchAll(/href:\s*'(#\/[^']+)'/g)].map((m) => m[1]);
}

export function scanInternalLinks(files, rootDir, { parseRoute, legacyRouteTarget, validSettingsIds }) {
  const problems = [];
  let checkedLinks = 0;
  for (const relPath of files) {
    const src = readRel(rootDir, relPath);
    for (const m of src.matchAll(/(?:["'`])(#\/[A-Za-z0-9_/?=&.-]*)(["'`$])/g)) {
      const raw = m[1];
      const closing = m[2];
      if (raw === '#/') continue;
      checkedLinks += 1;
      const isTemplatePrefix = closing === '$';
      const [pathPart] = raw.replace(/^#\/?/, '').split('?');
      const [pageSeg, secSeg] = pathPart.split('/');
      if (!pageSeg) continue;
      if (!KNOWN_PAGES.has(pageSeg)) {
        problems.push(`${relPath}: unknown route page "${raw}"`);
        continue;
      }
      if (pageSeg === 'settings' && secSeg && !isTemplatePrefix && !validSettingsIds.has(secSeg)) {
        problems.push(`${relPath}: unknown settings section link "${raw}"`);
        continue;
      }
      if (!isTemplatePrefix && pageSeg === 'settings') {
        const parsed = parseRoute(raw);
        if (parsed.settingsSectionFallback) {
          problems.push(`${relPath}: settings route triggers fallback "${raw}"`);
        }
      }
      if (!isTemplatePrefix && !LEGACY_REDIRECT_LINK_ALLOWLIST.has(relPath)) {
        const redirectTarget = legacyRouteTarget(raw);
        if (redirectTarget) {
          problems.push(`${relPath}: internal link "${raw}" hits retired redirect -> "${redirectTarget}"`);
        }
      }
    }
  }
  return { checkedLinks, problems };
}

export async function runRouteIntegrityCheck(rootDir = DEFAULT_ROOT) {
  const problems = [];

  const coreUrl = pathToFileURL(path.join(rootDir, 'app/research_web/ui/core.mjs')).href;
  const navCatalogUrl = pathToFileURL(path.join(rootDir, 'app/research_web/ui/navigation-catalog.mjs')).href;
  const settingsUrl = pathToFileURL(path.join(rootDir, 'app/research_web/ui/settings.mjs')).href;
  const shellUrl = pathToFileURL(path.join(rootDir, 'app/research_web/ui/shell.mjs')).href;
  const [{ parseRoute, legacyRouteTarget }, { PRIMARY_NAVIGATION, settingsSections }, { resolveSettingsSection }, { primaryRailModel }] =
    await Promise.all([import(coreUrl), import(navCatalogUrl), import(settingsUrl), import(shellUrl)]);

  const primaryRailSrc = readRel(rootDir, 'app/research_web/ui_frontend/src/PrimaryRail.tsx');
  const topbarSrc = readRel(rootDir, 'app/research_web/ui_frontend/src/Topbar.tsx');
  const pageGuideSrc = readRel(rootDir, 'app/research_web/ui_frontend/src/page-guide-catalog.ts');
  const settingsTsx = readRel(rootDir, 'app/research_web/ui_frontend/src/SettingsWorkbench.tsx');

  // 1. Cross-list consistency
  const { modules: railModules, subItems: railSubItems } = extractPrimaryRailModules(primaryRailSrc);
  const quickCommands = extractQuickCommands(topbarSrc);
  const guideKeys = extractPageGuideKeys(pageGuideSrc);

  if (!railModules.length || !railSubItems.length) {
    problems.push('PrimaryRail.tsx: failed to extract MODULE_GROUPS');
  }
  if (!quickCommands.length) {
    problems.push('Topbar.tsx: failed to extract QUICK_COMMANDS');
  }

  // The ordered business catalog is followed by two management entries. Account is login-only.
  const catalogPages = PRIMARY_NAVIGATION.map((m) => m.page);
  const businessPages = railModules.slice(0, catalogPages.length).map((m) => m.page);
  if (JSON.stringify(businessPages) !== JSON.stringify(catalogPages)) {
    problems.push(`PrimaryRail pages ${JSON.stringify(businessPages)} != navigation-catalog PRIMARY_NAVIGATION ${JSON.stringify(catalogPages)}`);
  }
  const management = railModules.slice(catalogPages.length).map(({ page, href }) => [page, href]);
  const expectedManagement = [['settings', '#/settings/general'], ['account', '#/account']];
  if (JSON.stringify(management) !== JSON.stringify(expectedManagement)) {
    problems.push(`PrimaryRail management entries ${JSON.stringify(management)} != ${JSON.stringify(expectedManagement)}`);
  }
  for (const account of [null, { role: 'member' }, { role: 'admin' }]) {
    const role = account?.role || 'anonymous';
    const model = primaryRailModel({ route: parseRoute('#/settings/general'), account });
    const expected = settingsSections
      .filter(section => (!section.accountOnly || account) && (!section.adminOnly || role === 'admin'))
      .map(section => `#/settings/${section.id}`);
    expected.push('#/history');
    const actual = model.moduleItems?.settings?.map(item => item.href);
    if (model.page !== 'settings' || JSON.stringify(actual) !== JSON.stringify(expected)) {
      problems.push(`PrimaryRail settings for ${role}: ${JSON.stringify(actual)} != ${JSON.stringify(expected)}`);
    }
    const profile = primaryRailModel({ route: parseRoute('#/account'), account });
    if (profile.page !== 'account' || Boolean(profile.account) !== Boolean(account)) {
      problems.push(`PrimaryRail account projection is inconsistent for ${role}`);
    }
  }

  // Topbar QUICK_COMMANDS covers every active PrimaryRail subpage & excludes retired routes
  const cmdByHref = new Map(quickCommands.map((c) => [c.href, c]));
  for (const item of railSubItems) {
    if (!cmdByHref.has(item.href)) {
      problems.push(`Topbar.tsx QUICK_COMMANDS missing active PrimaryRail subpage "${item.label}" (${item.href})`);
    }
  }
  for (const cmd of quickCommands) {
    if (RETIRED_QUICK_COMMAND_HREFS.has(cmd.href)) {
      problems.push(`Topbar.tsx QUICK_COMMANDS contains retired route "${cmd.href}" (${cmd.id})`);
    }
    const redirect = legacyRouteTarget(cmd.href);
    if (redirect) {
      problems.push(`Topbar.tsx QUICK_COMMANDS "${cmd.href}" hits legacy redirect -> "${redirect}"`);
    }
  }
  if (cmdByHref.get('#/assets')?.label !== '自选终端') {
    problems.push(`Topbar.tsx QUICK_COMMANDS label for #/assets must be "自选终端", got "${cmdByHref.get('#/assets')?.label || ''}"`);
  }
  if (cmdByHref.get('#/assets/search')?.label !== '全市场看盘') {
    problems.push(`Topbar.tsx QUICK_COMMANDS label for #/assets/search must be "全市场看盘", got "${cmdByHref.get('#/assets/search')?.label || ''}"`);
  }

  // page-guide-catalog.ts covers every active PrimaryRail subpage & removes retired market-calendar
  if (guideKeys.has('market-calendar')) {
    problems.push('page-guide-catalog.ts still defines retired "market-calendar" guide');
  }
  for (const item of railSubItems) {
    const guideId = expectedGuideIdForHref(item.href);
    if (!guideId || !guideKeys.has(guideId)) {
      problems.push(`page-guide-catalog.ts missing guide "${guideId || '?'}" for active PrimaryRail route "${item.href}"`);
    }
  }
  for (const requiredResolver of [
    "path === 'fingpt' && view === 'projects') return PAGE_GUIDE_CATALOG['fingpt-projects']",
    "view === 'cockpit'",
    "path === 'simulation/strategies'",
    "path === 'simulation/events'",
    "path === 'simulation/scores'",
  ]) {
    if (!pageGuideSrc.includes(requiredResolver)) {
      problems.push(`page-guide-catalog.ts resolvePageGuide missing branch: ${requiredResolver}`);
    }
  }

  // Settings parity across navigation-catalog.mjs, core.mjs, and settings.mjs (adminOnly guard)
  const validSettingsIds = new Set([...settingsSections.map((s) => s.id), 'account']);
  for (const section of settingsSections) {
    const parsed = parseRoute(`#/settings/${section.id}`);
    if (parsed.settingsSection !== section.id || parsed.settingsSectionFallback) {
      problems.push(`core.mjs parseRoute rejected navigation-catalog settings section "${section.id}"`);
    }
    if (section.adminOnly) {
      const nonAdminResolved = resolveSettingsSection({ settingsSection: section.id }, [], { role: 'member' });
      const anonResolved = resolveSettingsSection({ settingsSection: section.id }, [], null);
      const adminResolved = resolveSettingsSection({ settingsSection: section.id }, [], { role: 'admin' });
      if (nonAdminResolved !== 'general' || anonResolved !== 'general') {
        problems.push(`settings.mjs resolveSettingsSection failed to guard adminOnly section "${section.id}"`);
      }
      if (adminResolved !== section.id) {
        problems.push(`settings.mjs resolveSettingsSection blocked admin from "${section.id}"`);
      }
    }
  }

  // Active PrimaryRail routes must not be listed as archived in #/settings/legacy
  const activeRailHrefs = new Set(railSubItems.map((i) => i.href));
  for (const legacyHref of extractLegacyArchiveHrefs(settingsTsx)) {
    if (activeRailHrefs.has(legacyHref)) {
      problems.push(`SettingsWorkbench.tsx #/settings/legacy archive lists active primary-nav route "${legacyHref}"`);
    }
  }

  // Retired route redirects & deleted dead stack assertions
  if (legacyRouteTarget('#/market?view=calendar') !== '#/intel/timeline') {
    problems.push('core.mjs legacyRouteTarget must redirect #/market?view=calendar -> #/intel/timeline');
  }
  if (legacyRouteTarget('#/settings/docs') !== '#/settings/general') {
    problems.push('core.mjs legacyRouteTarget must redirect #/settings/docs -> #/settings/general');
  }
  if (parseRoute('#/market?view=calendar').marketView === 'calendar') {
    problems.push('core.mjs parseRoute must not keep retired marketView "calendar"');
  }
  if (!parseRoute('#/settings/docs').settingsSectionFallback) {
    problems.push('core.mjs parseRoute must not keep retired settings section "docs" in active whitelist');
  }
  const marketCalendarPath = path.join(rootDir, 'app/research_web/ui/market-calendar.mjs');
  if (fs.existsSync(marketCalendarPath)) {
    const stubSrc = fs.readFileSync(marketCalendarPath, 'utf8');
    if (
      !stubSrc.includes("RETIRED_MARKET_CALENDAR_REDIRECT = '#/intel/timeline'") ||
      stubSrc.length >= 512 ||
      /\.innerHTML\b|createFinancialCalendarController|renderFinancialCalendar/.test(stubSrc)
    ) {
      problems.push('app/research_web/ui/market-calendar.mjs must remain a minimal retired stub');
    }
  }
  for (const runtimeFile of [
    'app/research_web/ui/app.mjs',
    'app/research_web/ui/market-hub.mjs',
    'app/research_web/ui/market-dashboard.mjs',
    'app/research_web/ui/index.html',
  ]) {
    if (readRel(rootDir, runtimeFile).includes('market-calendar.mjs')) {
      problems.push(`${runtimeFile}: must not import retired market-calendar.mjs`);
    }
  }

  // 2. Internal hash link scan across ui_frontend/src and ui
  const tsxFiles = walkFiles(path.join(rootDir, 'app/research_web/ui_frontend/src'), ['.ts', '.tsx'], rootDir);
  const mjsFiles = walkFiles(path.join(rootDir, 'app/research_web/ui'), ['.mjs'], rootDir);
  const linkScan = scanInternalLinks([...tsxFiles, ...mjsFiles], rootDir, {
    parseRoute,
    legacyRouteTarget,
    validSettingsIds,
  });
  problems.push(...linkScan.problems);

  // 3. Legacy innerHTML / LegacyMarkup / IslandHost ratchet
  const tsxInnerHtml = {};
  const tsxLegacyHosts = {};
  for (const relPath of tsxFiles) {
    const src = readRel(rootDir, relPath);
    const innerCount = (src.match(/\.innerHTML\b/g) || []).length;
    if (innerCount > 0) tsxInnerHtml[relPath] = innerCount;
    const allowedInner = LEGACY_HOST_RATCHET.tsxInnerHtmlPerFile[relPath] ?? 0;
    if (innerCount > allowedInner) {
      problems.push(`${relPath}: .innerHTML count ${innerCount} exceeds ratchet budget ${allowedInner}`);
    }

    const hostCount = (src.match(/\b(?:LegacyMarkup|HtmlIslandHost|ReplaceWithIslandHost)\b/g) || []).length;
    if (hostCount > 0) tsxLegacyHosts[relPath] = hostCount;
    const allowedHosts = LEGACY_HOST_RATCHET.tsxLegacyHostPerFile[relPath] ?? 0;
    if (hostCount > allowedHosts) {
      problems.push(`${relPath}: legacy host count ${hostCount} exceeds ratchet budget ${allowedHosts}`);
    }

    for (const forbidden of LEGACY_HOST_RATCHET.forbiddenTsxIdentifiers) {
      if (new RegExp(`\\b${forbidden}\\b`).test(src)) {
        problems.push(`${relPath}: forbidden retired legacy host identifier "${forbidden}" reintroduced`);
      }
    }
  }

  let mjsInnerHtmlTotal = 0;
  for (const relPath of mjsFiles) {
    const src = readRel(rootDir, relPath);
    mjsInnerHtmlTotal += (src.match(/\.innerHTML\b/g) || []).length;
  }
  if (mjsInnerHtmlTotal > LEGACY_HOST_RATCHET.mjsInnerHtmlTotalMax) {
    problems.push(
      `app/research_web/ui/**/*.mjs: .innerHTML total ${mjsInnerHtmlTotal} exceeds ratchet budget ${LEGACY_HOST_RATCHET.mjsInnerHtmlTotalMax}`,
    );
  }

  return {
    status: problems.length ? 'FAIL' : 'PASS',
    primaryModules: businessPages.length,
    managementModules: management.length,
    activeSubpages: railSubItems.length,
    quickCommands: quickCommands.length,
    pageGuides: guideKeys.size,
    checkedLinks: linkScan.checkedLinks,
    tsxInnerHtmlTotal: Object.values(tsxInnerHtml).reduce((a, b) => a + b, 0),
    tsxLegacyHostTotal: Object.values(tsxLegacyHosts).reduce((a, b) => a + b, 0),
    mjsInnerHtmlTotal,
    mjsInnerHtmlBudget: LEGACY_HOST_RATCHET.mjsInnerHtmlTotalMax,
    problems,
  };
}

const isDirectRun = process.argv[1] && path.resolve(process.argv[1]) === __filename;
if (isDirectRun) {
  const result = await runRouteIntegrityCheck(DEFAULT_ROOT);
  if (result.status !== 'PASS') {
    console.error(JSON.stringify(result, null, 2));
    process.exit(1);
  }
  console.log(JSON.stringify(result, null, 2));
}
