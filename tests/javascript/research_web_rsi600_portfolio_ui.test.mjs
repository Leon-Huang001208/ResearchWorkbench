import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');
const PANEL_TSX = path.join(UI_SRC, 'rsi600/PortfolioDecisionCenter.tsx');
const PANEL_CSS = path.join(UI_SRC, 'styles/rsi600-portfolio.css');

async function loadPureHelpers() {
  const raw = fs.readFileSync(PANEL_TSX, 'utf8');
  const marker = 'export function PortfolioDecisionCenter(';
  const idx = raw.indexOf(marker);
  assert.ok(idx > 0, `Could not find ${marker} in ${PANEL_TSX}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

test('RSI600 PortfolioDecisionCenter: pure helpers build URLs, format numbers, validate counter-evidence & check reconciliation', async () => {
  const mod = await loadPureHelpers();

  assert.equal(mod.PORTFOLIO_API_BASE, '/api/research/rsi-portfolio');
  assert.equal(mod.buildPortfolioApiUrl('/overview'), '/api/research/rsi-portfolio/overview');
  assert.equal(
    mod.buildPortfolioApiUrl('decisions', { stage: 'investable', security_id: '600519.SH' }),
    '/api/research/rsi-portfolio/decisions?stage=investable&security_id=600519.SH',
  );

  assert.equal(mod.formatCurrency(null), '—');
  assert.equal(mod.formatCurrency(123456.78), '123,456.78');
  assert.equal(mod.formatSignedPct(0.0825), '+8.25%');
  assert.equal(mod.formatSignedPct(-0.015), '-1.50%');
  assert.equal(mod.formatSignedPct(0), '0.00%');
  assert.equal(mod.formatPlainPct(0.285), '28.5%');

  // Q198: Empty strongest_counter_evidence must fail validation
  const missingCounter = mod.validateDecisionMemoDraft({
    securityId: '600519.SH',
    asOf: '2026-06-01',
    strongestCounterEvidence: '   ',
    verdict: 'wait',
    tranchePrice: '',
    trancheEvidence: '',
    trancheCancel: '',
    exitPlan: '',
  });
  assert.match(missingCounter, /最强反证/);

  // Q293: buy_staged requires tranche price, evidence & cancel conditions
  const missingTranche = mod.validateDecisionMemoDraft({
    securityId: '600519.SH',
    asOf: '2026-06-01',
    strongestCounterEvidence: '批价持续下行',
    verdict: 'buy_staged',
    tranchePrice: '<=1450',
    trancheEvidence: '',
    trancheCancel: '',
    exitPlan: '跌破逻辑退出',
  });
  assert.match(missingTranche, /分批买入/);

  // Valid memo passes
  const ok = mod.validateDecisionMemoDraft({
    securityId: '600519.SH',
    asOf: '2026-06-01',
    strongestCounterEvidence: '批价持续下行',
    verdict: 'buy_staged',
    tranchePrice: '<=1450',
    trancheEvidence: '渠道去库完成',
    trancheCancel: '高开>3%撤单',
    exitPlan: '估值超35倍PE退出',
  });
  assert.equal(ok, null);

  // Attribution reconciliation tolerance <= 1e-6
  assert.equal(
    mod.isLayeredAttributionReconciled({ reconciled: true, reconciliation_diff: 1e-8 }),
    true,
  );
  assert.equal(
    mod.isLayeredAttributionReconciled({ reconciled: true, reconciliation_diff: 1e-3 }),
    false,
  );
  assert.equal(mod.computeWaterfallBarWidthPct(0.05, 0.1), 50);
  assert.equal(mod.computeWaterfallBarWidthPct(0, 0), 0);
});

test('RSI600 PortfolioDecisionCenter: TSX exports, V3 layout copy, Rules of Hooks & zero forbidden patterns', () => {
  const src = fs.readFileSync(PANEL_TSX, 'utf8');

  // Both named and default export required for React.lazy
  assert.match(src, /export function PortfolioDecisionCenter\(/);
  assert.match(src, /export default PortfolioDecisionCenter;/);

  // Quiet header, 4 KPI labels, 4 pure-text underline tabs
  assert.match(src, /组合与决策中心 · 仅模拟与只读复盘，禁止实盘下单/);
  assert.match(src, /总资产净值/);
  assert.match(src, /穿透风险超限/);
  assert.match(src, /机会池待审/);
  assert.match(src, /TWR \/ MWR 回报/);

  assert.match(src, /组合账本与持仓/);
  assert.match(src, /穿透风控与减仓/);
  assert.match(src, /机会池与决策书/);
  assert.match(src, /绩效与人机归因/);

  // Key interactive markers
  assert.match(src, /data-rsi600-portfolio=""/);
  assert.match(src, /data-rsi600-portfolio-kpis=""/);
  assert.match(src, /data-rsi600-portfolio-tabs=""/);
  assert.match(src, /data-rsi600-cash-buckets=""/);
  assert.match(src, /data-rsi600-trim-scenarios=""/);
  assert.match(src, /data-rsi600-memo-drawer=""/);
  assert.match(src, /data-rsi600-attribution-waterfall=""/);
  assert.match(src, /data-rsi600-human-vs-ai=""/);

  // Strict forbidden patterns
  assert.doesNotMatch(src, /GlassCard/, 'Zero <GlassCard> wrappers allowed');
  assert.doesNotMatch(src, /<svg\b/i, 'Zero inline <svg> allowed; use ShellIcon');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'Zero dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'Zero innerHTML allowed');
  assert.doesNotMatch(src, /\bwindow\.(?:alert|confirm|prompt)\b/, 'Zero native browser dialogs');

  // Rules of Hooks: zero hooks after first conditional early return
  const compStart = src.indexOf('export function PortfolioDecisionCenter(');
  const compBody = src.slice(compStart);
  const earlyReturn = compBody.indexOf('if (loading && !overview)');
  assert.ok(earlyReturn > 0, 'Expected early loading return');
  assert.doesNotMatch(
    compBody.slice(earlyReturn),
    /\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
    'Zero React hooks allowed after early returns',
  );
});

test('RSI600 Portfolio CSS: strict V3 ultra-minimalist tokens, zero pills/dots/bare colors/bare px > 3px & dual reduced-motion', () => {
  const raw = fs.readFileSync(PANEL_CSS, 'utf8');
  const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex colors allowed');
  assert.doesNotMatch(css, /\brgba?\s*\(/i, 'Zero bare rgb/rgba colors allowed');
  assert.doesNotMatch(css, /999px/, 'Zero pill radius 999px allowed');
  assert.doesNotMatch(css, /--radius-pill/, 'Zero --radius-pill capsules allowed');
  assert.doesNotMatch(css, /border-radius\s*:\s*50%/, 'Zero decorative circular dots allowed');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value: ${match[0]}`);
  }

  assert.match(css, /var\(--space-/);
  assert.match(css, /var\(--color-/);
  assert.match(css, /var\(--font-num\)/);
  assert.match(css, /var\(--radius-/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});
