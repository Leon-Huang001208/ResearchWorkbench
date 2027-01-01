import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

const SHELL_TSX = path.join(UI_SRC, 'vibe/DomainModuleShell.tsx');
const CSS_PATH = path.join(UI_SRC, 'styles/vibe-convergence.css');
const LOGIC_TSX = path.join(UI_SRC, 'LogicWorkspace.tsx');
const STRATEGY_TSX = path.join(UI_SRC, 'StrategyFrameworksWorkspace.tsx');
const SIMULATION_TSX = path.join(UI_SRC, 'SimulationWorkspace.tsx');
const ASSET_F9_TSX = path.join(UI_SRC, 'AssetF9View.tsx');

const ALLOWED_PX = new Set(['0px', '1px', '2px', '3px']);

async function loadShellHelpers() {
  const raw = fs.readFileSync(SHELL_TSX, 'utf-8');
  const cut = raw.indexOf('interface DomainErrorBoundaryProps');
  assert.ok(cut > 0, 'Could not locate DomainErrorBoundaryProps marker in DomainModuleShell.tsx');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('DomainModuleShell registry, hash deep-link, keyboard cycling, and domainFetchJson helpers', async () => {
  const mod = await loadShellHelpers();

  // 1. Extension registry lifecycle + notifications
  let notifications = 0;
  const unsub = mod.subscribeDomainExtensions(() => {
    notifications += 1;
  });
  try {
    assert.equal(mod.getDomainExtension('strategy.alphapurify'), null);
    assert.equal(mod.hasDomainExtension('strategy.alphapurify'), false);

    const DummyAlphaPurify = () => null;
    const DummyShadow = () => null;

    mod.registerDomainExtension('strategy.alphapurify', DummyAlphaPurify);
    mod.registerDomainExtension('portfolio.shadow', DummyShadow);
    assert.equal(notifications, 2);
    assert.equal(mod.getDomainExtension('strategy.alphapurify'), DummyAlphaPurify);
    assert.equal(mod.getDomainExtension('portfolio.shadow'), DummyShadow);
    assert.equal(mod.hasDomainExtension('strategy.alphapurify'), true);
    assert.deepEqual(mod.listDomainExtensionSlots(), ['portfolio.shadow', 'strategy.alphapurify']);

    mod.unregisterDomainExtension('strategy.alphapurify');
    assert.equal(mod.getDomainExtension('strategy.alphapurify'), null);
    assert.deepEqual(mod.listDomainExtensionSlots(), ['portfolio.shadow']);
    assert.equal(notifications, 3);

    mod.unregisterDomainExtension('portfolio.shadow');
    assert.deepEqual(mod.listDomainExtensionSlots(), []);
  } finally {
    unsub();
  }

  // 2. Hash deep-link parsing (strictly validates against allowed tab IDs)
  const validIds = ['frameworks', 'studio', 'alphapurify'];
  assert.equal(mod.readDomainHashTab('#/strategy/frameworks?vibe_tab=alphapurify', 'vibe_tab', validIds), 'alphapurify');
  assert.equal(mod.readDomainHashTab('#/strategy/frameworks?foo=1&vibe_tab=studio', 'vibe_tab', validIds), 'studio');
  assert.equal(mod.readDomainHashTab('#/strategy/frameworks?vibe_tab=unknown', 'vibe_tab', validIds), null);
  assert.equal(mod.readDomainHashTab('#/strategy/frameworks', 'vibe_tab', validIds), null);
  assert.equal(mod.readDomainHashTab('', 'vibe_tab', validIds), null);

  // 3. Keyboard navigation skips disabled tabs and wraps cleanly
  const tabDefs = [{ disabled: false }, { disabled: true }, { disabled: false }, { disabled: false }];
  assert.equal(mod.resolveNextEnabledTabIndex(tabDefs, 0, 'ArrowRight'), 2);
  assert.equal(mod.resolveNextEnabledTabIndex(tabDefs, 2, 'ArrowRight'), 3);
  assert.equal(mod.resolveNextEnabledTabIndex(tabDefs, 3, 'ArrowRight'), 0);
  assert.equal(mod.resolveNextEnabledTabIndex(tabDefs, 0, 'ArrowLeft'), 3);
  assert.equal(mod.resolveNextEnabledTabIndex(tabDefs, 2, 'Home'), 0);
  assert.equal(mod.resolveNextEnabledTabIndex(tabDefs, 0, 'End'), 3);
  assert.equal(mod.resolveNextEnabledTabIndex(tabDefs, 0, 'Enter'), -1);

  // 4. domainFetchJson sets same-origin, no-store, account header & CSRF header on POST
  const origFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    if (String(url).includes('/fail')) {
      return {
        ok: false,
        status: 403,
        text: async () => JSON.stringify({ detail: 'forbidden_owner' }),
      };
    }
    return {
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ ok: true, count: 42 }),
    };
  };
  try {
    const res = await mod.domainFetchJson('/api/test', { method: 'POST', body: '{}' }, 'acct-7');
    assert.deepEqual(res, { ok: true, count: 42 });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].init.credentials, 'same-origin');
    assert.equal(calls[0].init.cache, 'no-store');
    assert.equal(calls[0].init.headers.get('X-RWB-Page-User'), 'acct-7');
    assert.equal(calls[0].init.headers.get('X-Research-User-Action'), '?1');
    assert.equal(calls[0].init.headers.get('Content-Type'), 'application/json');

    await assert.rejects(
      () => mod.domainFetchJson('/api/fail', { method: 'GET' }),
      /forbidden_owner/,
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('vibe-convergence.css satisfies V3 + LangAlpha token discipline (0 bare px > 3px, 0 bare colors, 0 pills/dots, dual reduced-motion)', () => {
  const css = fs.readFileSync(CSS_PATH, 'utf-8');
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, '');

  const barePx = [];
  for (const match of withoutComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!ALLOWED_PX.has(match[0])) barePx.push(match[0]);
  }
  assert.deepEqual(barePx, [], `Unexpected bare px > 3px in vibe-convergence.css: ${barePx.join(', ')}`);

  const bareColors = [];
  for (const block of withoutComments.matchAll(/\{([^{}]*)\}/g)) {
    for (const decl of block[1].split(';')) {
      if (/^\s*--[a-z0-9-]+\s*:/.test(decl)) continue;
      if (/var\(/.test(decl)) continue;
      const hexHits = decl.match(/#[0-9a-fA-F]{3,8}\b/g);
      const fnHits = decl.match(/\b(?:rgba?|hsla?)\s*\(/gi);
      if (hexHits) bareColors.push(...hexHits);
      if (fnHits) bareColors.push(...fnHits);
    }
  }
  assert.deepEqual(bareColors, [], `Unexpected bare colors in vibe-convergence.css: ${bareColors.join(', ')}`);

  // Zero pills & zero decorative dots
  assert.equal(withoutComments.includes('999px'), false, 'vibe-convergence.css must not use 999px pills');
  assert.equal(withoutComments.includes('--radius-pill'), false, 'vibe-convergence.css must not use --radius-pill');
  assert.equal(/border-radius\s*:\s*50%/.test(withoutComments), false, 'vibe-convergence.css must not use 50% dots');

  // Border-first active tab discipline
  assert.ok(
    withoutComments.includes('border-bottom: 1px solid var(--line)'),
    'vibe-convergence.css must render hairline tab bar divider',
  );
  assert.ok(
    withoutComments.includes('border-bottom: 2px solid var(--color-text-primary, var(--text))'),
    'vibe-convergence.css must render border-first 2px active tab underline',
  );

  // Dual reduced-motion + touch targets
  assert.ok(withoutComments.includes('@media (prefers-reduced-motion: reduce)'));
  assert.ok(withoutComments.includes(":root[data-motion='reduced']"));
  assert.ok(withoutComments.includes('@media (pointer: coarse)'));
});

test('DomainModuleShell.tsx enforces zero GlassCard, zero innerHTML/dangerouslySetInnerHTML, zero pills/dots', () => {
  const src = fs.readFileSync(SHELL_TSX, 'utf-8');
  assert.equal(/<GlassCard\b/.test(src), false, 'DomainModuleShell.tsx must not use GlassCard');
  assert.equal(src.includes('innerHTML'), false, 'DomainModuleShell.tsx must not use innerHTML');
  assert.equal(src.includes('dangerouslySetInnerHTML'), false, 'DomainModuleShell.tsx must not use dangerouslySetInnerHTML');
  assert.equal(src.includes('--radius-pill'), false, 'DomainModuleShell.tsx must not use --radius-pill');
  assert.equal(src.includes('999px'), false, 'DomainModuleShell.tsx must not use 999px');
  assert.ok(src.includes('export function DomainModuleShell('));
  assert.ok(src.includes('export function DomainExtensionMount('));
  assert.ok(src.includes('export function DomainLazyPane('));
  assert.ok(src.includes('export function registerDomainExtension('));
  assert.ok(src.includes('export function getDomainExtension('));
});

test('LogicWorkspace converges KnowledgeGraphWorkspace as quiet underline tab while preserving default Logic view', () => {
  const src = fs.readFileSync(LOGIC_TSX, 'utf-8');
  assert.ok(src.includes("lazy(() => import('./rsi600/KnowledgeGraphWorkspace'))"));
  assert.ok(src.includes("domain=\"logic\""));
  assert.ok(src.includes("id: 'logic'"));
  assert.ok(src.includes("id: 'knowledge'"));
  assert.ok(src.includes("label: '知识图谱与研报谱系'"));
  assert.ok(src.includes('<LogicPulseView'));
  assert.ok(src.includes('<LogicThemesView'));
  assert.ok(src.includes('<LogicEntitiesView'));
  assert.ok(src.includes('<LogicIntakeDrawer'));
  assert.equal(/<GlassCard\b/.test(src), false);
  assert.equal(src.includes('innerHTML'), false);
});

test('StrategyFrameworksWorkspace converges StrategyStudioWorkspace and strategy.alphapurify extension slot', () => {
  const src = fs.readFileSync(STRATEGY_TSX, 'utf-8');
  assert.ok(src.includes("lazy(() => import('./rsi600/StrategyStudioWorkspace'))"));
  assert.ok(src.includes('domain="strategy"'));
  assert.ok(src.includes("id: 'frameworks'"));
  assert.ok(src.includes("id: 'studio'"));
  assert.ok(src.includes("label: '五视图与行业轮动'"));
  assert.ok(src.includes("id: 'alphapurify'"));
  assert.ok(src.includes("label: 'Polars 因子白盒'"));
  assert.ok(src.includes('slot="strategy.alphapurify"'));
  assert.ok(src.includes('renderAlphaPurify?: () => ReactNode'));
  assert.equal(src.includes('innerHTML'), false);
});

test('SimulationWorkspace converges PortfolioDecisionCenter and portfolio.shadow extension slot without GlassCard', () => {
  const src = fs.readFileSync(SIMULATION_TSX, 'utf-8');
  assert.ok(src.includes("lazy(() => import('./rsi600/PortfolioDecisionCenter'))"));
  assert.ok(src.includes('domain="simulation"'));
  assert.ok(src.includes("id: 'simulation'"));
  assert.ok(src.includes("id: 'portfolio'"));
  assert.ok(src.includes("label: '统一组合与决策书'"));
  assert.ok(src.includes("id: 'shadow'"));
  assert.ok(src.includes("label: '影子账户与现金日历'"));
  assert.ok(src.includes('slot="portfolio.shadow"'));
  assert.ok(src.includes('renderShadowAccount?: () => ReactNode'));
  assert.equal(/<GlassCard\b/.test(src), false, 'SimulationWorkspace.tsx must remain free of GlassCard');
  assert.equal(src.includes('innerHTML'), false);
});

test('AssetF9View converges DeepResearchCenter pre-bound to active F9 symbol while keeping .rwb-f9-tab intact', () => {
  const src = fs.readFileSync(ASSET_F9_TSX, 'utf-8');
  assert.ok(src.includes("lazy(() => import('./rsi600/DeepResearchCenter'))"));
  assert.ok(src.includes('domain="asset-f9"'));
  assert.ok(src.includes("id: 'f9-core'"));
  assert.ok(src.includes("id: 'deep-valuation'"));
  assert.ok(src.includes("label: '三表估值与隐含预期'"));
  assert.ok(src.includes('defaultSymbol={model.symbol || undefined}'));
  assert.ok(src.includes('data-f9-deep-valuation-symbol={model.symbol}'));
  assert.ok(src.includes('className={`rwb-f9-tab${isSelected ? \' is-active\' : \'\'}`}'));
  assert.equal(/<GlassCard\b/.test(src), false);
  assert.equal(src.includes('innerHTML'), false);
});
