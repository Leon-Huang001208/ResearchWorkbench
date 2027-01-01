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
const PANEL_TSX = path.join(UI_SRC, 'vibe/AlphaPurifyPanel.tsx');
const PANEL_CSS = path.join(UI_SRC, 'styles/vibe-alphapurify.css');

async function loadPureHelpers() {
  const raw = fs.readFileSync(PANEL_TSX, 'utf8');
  const marker = 'export function AlphaPurifyPanel(';
  const idx = raw.indexOf(marker);
  assert.ok(idx > 0, `Could not find ${marker} in ${PANEL_TSX}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

test('AlphaPurify UI: pure helpers format KPIs, build SVG NAV geometry, resolve snapshots & classify correlations', async () => {
  const mod = await loadPureHelpers();

  assert.equal(mod.API_BASE, '/api/research/rsi-alphapurify');
  assert.equal(mod.PANEL_TABS.length, 4);
  assert.deepEqual(
    mod.PANEL_TABS.map((t) => t.label),
    ['因子净化流水线', '白盒分组回测', '任意时点权重透视', '暴露与归因'],
  );

  assert.equal(mod.formatPct(0.12345, true), '+12.35%');
  assert.equal(mod.formatPct(-0.045, true), '-4.50%');
  assert.equal(mod.formatPct(0.12345, false), '12.35%');
  assert.equal(mod.formatPct(null), '--');

  assert.equal(mod.formatNum(0.08234, 4, true), '+0.0823');
  assert.equal(mod.formatNum(null), '--');

  assert.equal(mod.toneClassForValue(0.05), 'vibe-ap-tone-up');
  assert.equal(mod.toneClassForValue(-0.05), 'vibe-ap-tone-down');
  assert.equal(mod.toneClassForValue(0), 'vibe-ap-tone-muted');

  assert.equal(mod.correlationCellClass(1.0, true), 'vibe-ap-corr-diag');
  assert.equal(mod.correlationCellClass(0.62, false), 'vibe-ap-corr-pos-strong');
  assert.equal(mod.correlationCellClass(-0.55, false), 'vibe-ap-corr-neg-strong');
  assert.equal(mod.correlationCellClass(0.05, false), '');

  const navSeries = [
    { date: '2025-01-31', Q1: 0.98, Q5: 1.03, long_short: 1.05 },
    { date: '2025-02-28', Q1: 0.96, Q5: 1.08, long_short: 1.12 },
    { date: '2025-03-31', Q1: 0.95, Q5: 1.14, long_short: 1.20 },
  ];
  const geom = mod.buildNavChartGeometry(navSeries, ['Q1', 'Q5']);
  assert.equal(geom.lines.length, 3);
  const lsLine = geom.lines.find((l) => l.key === 'long_short');
  assert.ok(lsLine);
  assert.equal(lsLine.isPrimary, true);
  assert.equal(lsLine.lastValue, 1.2);
  assert.equal(lsLine.points.split(' ').length, 3);
  assert.equal(geom.xLabels.length, 3);

  const sampleBt = {
    whitebox_snapshots: {
      '2025-03-31': {
        Q5: {
          date: '2025-03-31',
          quantile: 'Q5',
          is_rebalance_date: true,
          constituent_count: 2,
          gross_return: 0.045,
          fee_cost: 0.002,
          net_return: 0.043,
          one_way_turnover: 0.5,
          two_way_turnover: 1.0,
          sum_weight_start: 1.0,
          sum_weight_end_drifted: 1.0,
          sum_return_contribution: 0.045,
          constituents: [],
        },
      },
    },
  };
  const snap = mod.resolveWhiteboxSnapshot(sampleBt, '2025-03-31', 'Q5');
  assert.ok(snap);
  assert.equal(mod.computeSnapshotReconDelta(snap), 0);
  assert.equal(mod.resolveWhiteboxSnapshot(sampleBt, '2025-03-31', 'Q1'), null);
});

test('AlphaPurify UI: TSX exports both named & default, satisfies V3 rules, hooks order & required UI copy', () => {
  const src = fs.readFileSync(PANEL_TSX, 'utf8');

  // Dual export requirement
  assert.match(src, /export function AlphaPurifyPanel\(/);
  assert.match(src, /export default AlphaPurifyPanel;/);

  // Header, 4 KPIs, 4 pure-text underline tabs & White-Box headers
  assert.match(src, /AlphaPurify · Polars 因子净化与白盒回测/);
  assert.match(src, /RankIC 均值/);
  assert.match(src, /IC_IR/);
  assert.match(src, /多空年化净收益/);
  assert.match(src, /单边换手率/);
  assert.match(src, /因子净化流水线/);
  assert.match(src, /白盒分组回测/);
  assert.match(src, /任意时点权重透视/);
  assert.match(src, /暴露与归因/);
  assert.match(src, /期初权重/);
  assert.match(src, /漂移后权重/);
  assert.match(src, /个股收益/);
  assert.match(src, /收益贡献/);
  assert.match(src, /data-alphapurify-nav-svg=""/);

  // Strict forbidden patterns
  assert.doesNotMatch(src, /GlassCard/, 'Zero boxy GlassCard wrappers allowed');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'Zero dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'Zero innerHTML allowed');
  assert.doesNotMatch(src, /\bwindow\.(?:alert|confirm|prompt)\b/, 'Zero native dialogs');
  assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, 'Zero hardcoded hex colors in TSX/SVG');

  // Rules of Hooks: zero hooks after first early return
  const compStart = src.indexOf('export function AlphaPurifyPanel(');
  const compBody = src.slice(compStart);
  const firstEarlyReturn = compBody.indexOf('if (loading && !catalog && !backtestRes)');
  assert.ok(firstEarlyReturn > 0, 'Expected early loading return');
  assert.doesNotMatch(
    compBody.slice(firstEarlyReturn),
    /\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
    'Zero React hooks allowed after early returns',
  );
});

test('AlphaPurify CSS: zero bare colors, zero bare px > 3px, zero pills/dots, border-first & reduced motion', () => {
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
  assert.match(css, /var\(--accent\)/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});
