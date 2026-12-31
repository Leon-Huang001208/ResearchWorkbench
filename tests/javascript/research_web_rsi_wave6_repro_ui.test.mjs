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
const SHELL_DIST_JS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const SHELL_DIST_CSS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.css');

const REPRO_COMPARE_TSX = path.join(UI_SRC, 'rsi/RsiReproductionCompare.tsx');
const M2M4_CSS = path.join(UI_SRC, 'styles/rsi-workbench-m2m4.css');

async function loadPureHelpers(tsxPath, componentName) {
  const raw = fs.readFileSync(tsxPath, 'utf8');
  const marker = `export function ${componentName}(`;
  const idx = raw.indexOf(marker);
  assert.ok(idx > 0, `Could not find ${marker} in ${tsxPath}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

test('Wave 6 M3 Repro UI: computeReproductionKpis computes honest quant metrics across templates', async () => {
  const { computeReproductionKpis, formatKpiPct } = await loadPureHelpers(
    REPRO_COMPARE_TSX,
    'RsiReproductionCompare',
  );

  // Undefined / empty run -> fail-closed null percentages
  assert.deepEqual(computeReproductionKpis(undefined), {
    periodCount: 0,
    avgWeightPct: null,
    fullInvestedPct: null,
    triggeredCount: 0,
    minWeightPct: null,
  });
  assert.deepEqual(computeReproductionKpis({ id: 'e1', variant: 'original', status: 'complete', periods: [] }), {
    periodCount: 0,
    avgWeightPct: null,
    fullInvestedPct: null,
    triggeredCount: 0,
    minWeightPct: null,
  });

  // Periods with all null targets -> periodCount preserved, weights stay null (never fabricated 0%)
  assert.deepEqual(
    computeReproductionKpis({
      id: 'null-targets',
      variant: 'original',
      status: 'partial',
      periods: [
        { period: '2024-01', target: null },
        { period: '2024-02', target: null },
      ],
    }),
    {
      periodCount: 2,
      avgWeightPct: null,
      fullInvestedPct: null,
      triggeredCount: 0,
      minWeightPct: null,
    },
  );

  // Explicit boolean triggered (PB / GF 5-dim)
  const gfRun = {
    id: 'gf-orig',
    variant: 'original',
    status: 'complete',
    strategy_template: 'gf_five_dim_dividend',
    periods: [
      { period: '2025-01', target: 1.0, triggered: false },
      { period: '2025-02', target: 0.9995, triggered: false },
      { period: '2025-03', target: 0.8, triggered: true },
      { period: '2025-04', target: 0.6, triggered: true },
    ],
  };
  assert.deepEqual(computeReproductionKpis(gfRun), {
    periodCount: 4,
    avgWeightPct: 85.0,
    fullInvestedPct: 50.0,
    triggeredCount: 2,
    minWeightPct: 60.0,
  });

  // Composite score run using target_weight without explicit triggered boolean
  const compRun = {
    id: 'comp-orig',
    variant: 'original',
    status: 'complete',
    strategy_template: 'composite_score_timing',
    periods: [
      { period: '2025-01', target_weight: 1.0 },
      { period: '2025-02', target_weight: 0.5 },
      { period: '2025-03', target_weight: 0.0 },
    ],
  };
  assert.deepEqual(computeReproductionKpis(compRun), {
    periodCount: 3,
    avgWeightPct: 50.0,
    fullInvestedPct: 33.3,
    triggeredCount: 2,
    minWeightPct: 0.0,
  });

  assert.equal(formatKpiPct(85), '85.0%');
  assert.equal(formatKpiPct(null), '--');
  assert.equal(formatKpiPct(undefined), '--');
});

test('Wave 6 M3 Repro UI: buildReproductionPositionChartSpec handles multi-run, GF 5-dim 2nd view & fail-closed edges', async () => {
  const {
    computeVersionComparisonModel,
    buildReproductionPositionChartSpec,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  // 1. Fail-closed: < 2 periods returns null
  const onePeriodModel = computeVersionComparisonModel(
    [
      {
        id: 'r1',
        variant: 'original',
        status: 'complete',
        parameters: { market: 'H00922.CSI' },
        periods: [{ period: '2025-01', target: 1.0, triggered: false }],
      },
    ],
    null,
  );
  assert.equal(buildReproductionPositionChartSpec(onePeriodModel), null);

  // 2. Fail-closed: only blocked/partial runs returns null
  const blockedModel = computeVersionComparisonModel(
    [
      {
        id: 'r-blocked',
        variant: 'original',
        status: 'blocked',
        parameters: { market: 'H00922.CSI' },
        periods: [
          { period: '2025-01', target: 1.0 },
          { period: '2025-02', target: 0.8 },
        ],
      },
    ],
    null,
  );
  assert.equal(buildReproductionPositionChartSpec(blockedModel), null);

  // 3. Multi-run PB comparison: 3 series named by variantDisplayMeta, % y-axis, 50% ref line, divergence footnote
  const pbRuns = [
    {
      id: 'pb-orig',
      variant: 'original',
      status: 'complete',
      parameters: { market: 'H00922.CSI', threshold: 0.8, window: 60, reduction: 0.2 },
      periods: [
        { period: '2024-10', target: 1.0, triggered: false },
        { period: '2024-11', target: 1.0, triggered: false },
        { period: '2024-12', target: 0.8, triggered: true },
      ],
    },
    {
      id: 'pb-mig',
      variant: 'migration',
      status: 'complete',
      target_market: 'HSSCSOY',
      parameters: { market: 'HSSCSOY', threshold: 0.8, window: 60, reduction: 0.2 },
      periods: [
        { period: '2024-10', target: 1.0, triggered: false },
        { period: '2024-11', target: 1.0, triggered: false },
        { period: '2024-12', target: 1.0, triggered: false },
      ],
    },
    {
      id: 'pb-innov',
      variant: 'innovation',
      status: 'complete',
      parameters: { market: 'H00922.CSI', threshold: 0.75, window: 60, reduction: 0.2 },
      periods: [
        { period: '2024-10', target: 1.0, triggered: false },
        { period: '2024-11', target: 0.8, triggered: true },
        { period: '2024-12', target: 0.8, triggered: true },
      ],
    },
  ];
  const pbModel = computeVersionComparisonModel(pbRuns, null);
  const pbSpec = buildReproductionPositionChartSpec(pbModel);
  assert.ok(pbSpec, 'Expected InteractiveChartSpec for 3-run PB comparison');
  assert.equal(pbSpec.type, 'line');
  assert.equal(pbSpec.title, '策略仓位走势图');
  assert.equal(pbSpec.y_axis?.unit, '%');
  assert.deepEqual(pbSpec.x_axis?.categories, ['2024-10', '2024-11', '2024-12']);
  assert.deepEqual(
    pbSpec.series.map((s) => s.name),
    ['H00922.CSI 原版', 'HSSCSOY 迁移', '创新版'],
  );
  assert.deepEqual(pbSpec.series[0].data, [100, 100, 80]);
  assert.deepEqual(pbSpec.series[1].data, [100, 100, 100]);
  assert.deepEqual(pbSpec.series[2].data, [100, 80, 80]);
  assert.equal(pbSpec.reference_lines?.[0]?.value, 50);
  assert.match(pbSpec.footnote || '', /首次分歧期：2024-11/);
  assert.equal(pbSpec.views, undefined);

  // 4. GF 5-dim dividend single run: includes 2nd view ('dimensions') with triggered & active counts
  const gfRuns = [
    {
      id: 'gf-orig',
      variant: 'original',
      status: 'complete',
      strategy_template: 'gf_five_dim_dividend',
      parameters: { market: 'H00922.CSI', pct_threshold: 0.8, window_months: 60 },
      periods: [
        {
          period: '2026-08',
          target: 1.0,
          triggered: false,
          dimension_weights: { macro: 0.2, valuation: 0.2, crowding: 0.2, volatility: 0.2, price_volume: 0.2 },
          dimension_signals: {
            macro: { triggered: false, weight: 0.2 },
            valuation: { triggered: false, weight: 0.2 },
            crowding: { triggered: false, weight: 0.2 },
            volatility: { triggered: false, weight: 0.2 },
            price_volume: { triggered: false, weight: 0.2 },
          },
          active_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
        },
        {
          period: '2026-09',
          target: 0.6,
          triggered: true,
          dimension_weights: { macro: 0.2, valuation: 0.0, crowding: 0.2, volatility: 0.2, price_volume: 0.0 },
          dimension_signals: {
            macro: { triggered: false, weight: 0.2 },
            valuation: { triggered: true, weight: 0.0 },
            crowding: { triggered: false, weight: 0.2 },
            volatility: { triggered: false, weight: 0.2 },
            price_volume: { triggered: true, weight: 0.0 },
          },
          active_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
        },
        {
          period: '2026-10',
          target: 0.75,
          triggered: true,
          dimension_weights: { macro: 0.25, valuation: 0.0, crowding: 0.25, volatility: 0.25 },
          dimension_signals: {
            macro: { triggered: false, weight: 0.25 },
            valuation: { triggered: true, weight: 0.0 },
            crowding: { triggered: false, weight: 0.25 },
            volatility: { triggered: false, weight: 0.25 },
          },
          active_dimensions: ['macro', 'valuation', 'crowding', 'volatility'],
        },
      ],
    },
  ];
  const gfModel = computeVersionComparisonModel(gfRuns, null);
  const gfSpec = buildReproductionPositionChartSpec(gfModel);
  assert.ok(gfSpec, 'Expected InteractiveChartSpec for GF 5-dim single run');
  assert.equal(gfSpec.series.length, 1);
  assert.deepEqual(gfSpec.series[0].data, [100, 60, 75]);
  assert.equal(gfSpec.default_view, 'position');
  assert.equal(gfSpec.views?.length, 2);
  assert.equal(gfSpec.views?.[0].id, 'position');
  assert.equal(gfSpec.views?.[1].id, 'dimensions');
  assert.equal(gfSpec.views?.[1].label, '五维度触发统计');
  assert.deepEqual(gfSpec.views?.[1].series[0].data, [0, 2, 1]);
  assert.deepEqual(gfSpec.views?.[1].series[1].data, [5, 5, 4]);
});

test('Wave 6 M3 Repro UI: buildReproductionSubtitle dynamically reflects template, market & run count', async () => {
  const {
    computeVersionComparisonModel,
    buildReproductionSubtitle,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  // Single GF 5-dim run
  const singleModel = computeVersionComparisonModel(
    [
      {
        id: 'gf-1',
        variant: 'original',
        status: 'complete',
        strategy_template: 'gf_five_dim_dividend',
        parameters: { market: 'H00922.CSI' },
        periods: Array.from({ length: 48 }, (_, i) => ({
          period: `2022-${String((i % 12) + 1).padStart(2, '0')}-${i}`,
          target: 1.0,
        })),
      },
    ],
    null,
  );
  const singleSub = buildReproductionSubtitle(singleModel);
  assert.equal(singleSub, '广发五维度红利择时 · H00922.CSI · 共 48 期逐月目标仓位');
  assert.doesNotMatch(singleSub, /HSSCSOY/);

  // Two runs (original + innovation)
  const twoRunModel = computeVersionComparisonModel(
    [
      {
        id: 'r-orig',
        variant: 'original',
        status: 'complete',
        strategy_template: 'gf_five_dim_dividend',
        parameters: { market: 'H00922.CSI' },
        periods: [{ period: '2025-01', target: 1.0 }],
      },
      {
        id: 'r-innov',
        variant: 'innovation',
        status: 'complete',
        strategy_template: 'gf_five_dim_dividend',
        parameters: { market: 'H00922.CSI', pct_threshold: 0.75 },
        periods: [{ period: '2025-01', target: 0.8 }],
      },
    ],
    null,
  );
  const twoRunSub = buildReproductionSubtitle(twoRunModel);
  assert.match(twoRunSub, /对比 H00922\.CSI 原版与创新版/);
  assert.match(twoRunSub, /广发五维度红利择时/);
  assert.doesNotMatch(twoRunSub, /HSSCSOY/);
});

test('Wave 6 M3 Repro UI: TSX & CSS contracts obey UI_STANDARDS.md strictly', () => {
  const src = fs.readFileSync(REPRO_COMPARE_TSX, 'utf8');
  const css = fs.readFileSync(M2M4_CSS, 'utf8');
  const uncommentedCss = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Hardcoded old subtitle must be gone
  assert.doesNotMatch(
    src,
    /对比 H00922\.CSI 原版、HSSCSOY 迁移版与创新版的参数差异与逐期目标仓位/,
    'Hardcoded subtitle must be replaced with dynamic subtitle',
  );

  // Required Wave 6 JSX markers & FinGPTInteractiveChart reuse
  assert.match(src, /import \{ FinGPTInteractiveChart \} from '\.\.\/FinGPTInteractiveChart'/);
  assert.match(src, /<FinGPTInteractiveChart spec=\{positionChartSpec\}/);
  assert.match(src, /data-rsi-repro-chart=""/);
  assert.match(src, /data-rsi-repro-kpis=""/);
  assert.match(src, /data-rsi-repro-subtitle=""/);
  assert.match(src, /data-unrun-count=\{String\(emptySlotCount\)\}/);
  assert.match(src, /rsi-compare-version-col-empty/);
  assert.match(src, /rsi-compare-table-scroll/);

  // Guardrails: zero inline svg, zero dangerouslySetInnerHTML, zero native dialogs
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/);

  // React Rules of Hooks guard: zero hooks called after first early return in component body
  const compStart = src.indexOf('export function RsiReproductionCompare(');
  const compBody = src.slice(compStart);
  const firstReturnIdx = compBody.indexOf('if (loading && !runs.length)');
  assert.ok(firstReturnIdx > 0, 'Expected early loading guard in RsiReproductionCompare');
  assert.doesNotMatch(
    compBody.slice(firstReturnIdx),
    /\buse(?:State|Memo|Effect|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
    'No React hooks may be called after conditional early returns in RsiReproductionCompare',
  );

  // CSS token & structural compliance
  assert.doesNotMatch(uncommentedCss, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex allowed');
  assert.doesNotMatch(uncommentedCss, /\brgba?\s*\(/i, 'Zero bare rgb/rgba allowed');
  assert.doesNotMatch(uncommentedCss, /border-radius\s*:\s*50%/, 'Zero decorative circular dots allowed');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of uncommentedCss.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value: ${match[0]}`);
  }

  // Flat 4-col KPI strip without vertical dividers + sticky scrollable period table + quiet empty slot
  assert.match(uncommentedCss, /\.rsi-repro-kpis\s*\{[^}]*grid-template-columns:\s*repeat\(4,\s*minmax\(0,\s*1fr\)\)/);
  const reproKpiItemBlock = uncommentedCss.match(/\.rsi-repro-kpi-item\s*\{[^}]*\}/)?.[0] ?? '';
  assert.ok(reproKpiItemBlock.length > 0, '.rsi-repro-kpi-item must exist');
  assert.doesNotMatch(reproKpiItemBlock, /border-inline|border-left|border-right/, 'KPI items must not have vertical dividers');
  assert.match(uncommentedCss, /\.rsi-repro-kpi-value\s*\{[^}]*font-family:\s*var\(--font-num\)/);
  assert.match(uncommentedCss, /\.rsi-repro-kpi-value\s*\{[^}]*font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommentedCss, /\.rsi-compare-version-col-empty\s*\{/);
  assert.match(uncommentedCss, /\.rsi-compare-table-scroll\s*\{[^}]*max-block-size:/);
  assert.match(uncommentedCss, /\.rsi-compare-table thead th\s*\{[^}]*position:\s*sticky/);
});

test('Wave 6 M3 Repro UI: built shell-dist bundles chart, KPIs & Wave 6 styles', (t) => {
  if (!fs.existsSync(SHELL_DIST_JS) || !fs.existsSync(SHELL_DIST_CSS)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_JS}`);
    }
    t.skip('shell-dist not built in pre-build unit lane');
    return;
  }

  let bundleJs = fs.readFileSync(SHELL_DIST_JS, 'utf8');
  const chunksDir = path.join(path.dirname(SHELL_DIST_JS), 'chunks');
  if (fs.existsSync(chunksDir)) {
    for (const file of fs.readdirSync(chunksDir).sort()) {
      if (file.endsWith('.js')) bundleJs += '\n' + fs.readFileSync(path.join(chunksDir, file), 'utf8');
    }
  }
  const bundleCss = fs.readFileSync(SHELL_DIST_CSS, 'utf8');

  assert.match(bundleJs, /策略仓位走势图/);
  assert.match(bundleJs, /五维度触发统计/);
  assert.match(bundleJs, /data-rsi-repro-kpis/);
  assert.match(bundleJs, /data-rsi-repro-chart/);
  assert.match(bundleCss, /\.rsi-repro-kpis/);
  assert.match(bundleCss, /\.rsi-compare-version-col-empty/);
  assert.match(bundleCss, /\.rsi-compare-table-scroll/);
});
