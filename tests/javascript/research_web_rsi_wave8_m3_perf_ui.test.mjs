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

const SAMPLE_PERFORMANCE = {
  return_periods: 14,
  annualized_months: 14,
  start_period: '2024-01',
  end_period: '2025-02',
  cumulative_return: 0.2456,
  cagr: 0.2072,
  annual_volatility: 0.112,
  max_drawdown: -0.0625,
  sharpe_zero_rf: 1.85,
  benchmark_cumulative_return: 0.141,
  benchmark_cagr: 0.1195,
  benchmark_annual_volatility: 0.168,
  benchmark_max_drawdown: -0.142,
  excess_cumulative_return: 0.1046,
  drawdown_reduction_pct: 0.5599,
  annual_returns: [
    {
      year: '2024',
      months: 12,
      strategy_return: 0.198,
      benchmark_return: 0.125,
      excess_return: 0.073,
      avg_weight: 0.85,
    },
    {
      year: '2025',
      months: 2,
      strategy_return: 0.0397,
      benchmark_return: 0.0142,
      excess_return: 0.0255,
      avg_weight: 0.7,
    },
  ],
  theory_curve: [
    { period: '2023-12', strategy_nav: 1.0, benchmark_nav: 1.0, target_weight: 1.0 },
    { period: '2024-01', strategy_nav: 1.045, benchmark_nav: 1.045, target_weight: 1.0 },
    { period: '2024-02', strategy_nav: 1.089, benchmark_nav: 1.012, target_weight: 0.8 },
    { period: '2025-02', strategy_nav: 1.2456, benchmark_nav: 1.141, target_weight: 0.7 },
  ],
};

test('Wave 8 M3 Perf UI: pure formatting & null-safety helpers follow CN financial standards', async () => {
  const {
    formatSignedReturnPct,
    formatDrawdownReductionPct,
    formatPerformanceRatio,
    signedReturnToneClass,
    hasValidPerformance,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  // Explicit + sign on positive, - on negative, 0.00% neutral zero, -- on null/NaN
  assert.equal(formatSignedReturnPct(0.6561), '+65.61%');
  assert.equal(formatSignedReturnPct(-0.0813), '-8.13%');
  assert.equal(formatSignedReturnPct(0), '0.00%');
  assert.equal(formatSignedReturnPct(-0), '0.00%');
  assert.equal(formatSignedReturnPct(null), '--');
  assert.equal(formatSignedReturnPct(undefined), '--');
  assert.equal(formatSignedReturnPct(Number.NaN), '--');

  assert.equal(formatDrawdownReductionPct(0.5599), '+56.0%');
  assert.equal(formatDrawdownReductionPct(-0.125), '-12.5%');
  assert.equal(formatDrawdownReductionPct(0), '0.0%');
  assert.equal(formatDrawdownReductionPct(null), '--');

  assert.equal(formatPerformanceRatio(1.854), '1.85');
  assert.equal(formatPerformanceRatio(0), '0.00');
  assert.equal(formatPerformanceRatio(null), '--');
  assert.equal(formatPerformanceRatio(undefined), '--');

  // CN market tones via existing .rsi-delta-pos / .rsi-delta-neg classes
  assert.equal(signedReturnToneClass(0.05), 'rsi-delta-pos');
  assert.equal(signedReturnToneClass(-0.05), 'rsi-delta-neg');
  assert.equal(signedReturnToneClass(0), '');
  assert.equal(signedReturnToneClass(null), '');
  assert.equal(signedReturnToneClass(undefined), '');

  // Fail-closed performance guard
  assert.equal(hasValidPerformance(null), false);
  assert.equal(hasValidPerformance(undefined), false);
  assert.equal(
    hasValidPerformance({ ...SAMPLE_PERFORMANCE, return_periods: 1 }),
    false,
  );
  assert.equal(
    hasValidPerformance({
      ...SAMPLE_PERFORMANCE,
      theory_curve: [{ period: '2024-01', strategy_nav: 1.0, benchmark_nav: 1.0, target_weight: 1.0 }],
    }),
    false,
  );
  assert.equal(hasValidPerformance(SAMPLE_PERFORMANCE), true);
});

test('Wave 8 M3 Perf UI: buildReproductionPositionChartSpec adds 3rd interactive view 理论净值走势', async () => {
  const {
    computeVersionComparisonModel,
    buildReproductionPositionChartSpec,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  // 1. GF 5-dim run WITH performance -> 3 interactive views: position, dimensions, nav (理论净值走势)
  const gfRunWithPerf = {
    id: 'gf-perf',
    variant: 'original',
    status: 'complete',
    strategy_template: 'gf_five_dim_dividend',
    parameters: { market: 'H00922.CSI', pct_threshold: 0.8, window_months: 60 },
    periods: [
      {
        period: '2024-01',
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
        period: '2024-02',
        target: 0.8,
        triggered: true,
        dimension_weights: { macro: 0.2, valuation: 0.0, crowding: 0.2, volatility: 0.2, price_volume: 0.2 },
        dimension_signals: {
          macro: { triggered: false, weight: 0.2 },
          valuation: { triggered: true, weight: 0.0 },
          crowding: { triggered: false, weight: 0.2 },
          volatility: { triggered: false, weight: 0.2 },
          price_volume: { triggered: false, weight: 0.2 },
        },
        active_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
      },
    ],
    performance: SAMPLE_PERFORMANCE,
  };
  const gfSpec = buildReproductionPositionChartSpec(
    computeVersionComparisonModel([gfRunWithPerf], null),
  );
  assert.ok(gfSpec, 'Expected chart spec for GF 5-dim with performance');
  assert.equal(gfSpec.default_view, 'position');
  assert.equal(gfSpec.views?.length, 3);
  assert.deepEqual(
    gfSpec.views?.map((v) => [v.id, v.label]),
    [
      ['position', '目标仓位走势'],
      ['dimensions', '五维度触发统计'],
      ['nav', '理论净值走势'],
    ],
  );
  const navView = gfSpec.views?.[2];
  assert.equal(navView.type, 'line');
  assert.deepEqual(navView.x_axis?.categories, ['2023-12', '2024-01', '2024-02', '2025-02']);
  assert.deepEqual(
    navView.series.map((s) => s.name),
    ['策略理论净值', '买入持有基准'],
  );
  assert.deepEqual(navView.series[0].data, [1, 1.045, 1.089, 1.2456]);
  assert.equal(navView.series[0].badge, '+24.56%');
  assert.deepEqual(navView.series[1].data, [1, 1.045, 1.012, 1.141]);
  assert.equal(navView.series[1].is_benchmark, true);
  assert.equal(navView.series[1].style, 'dashed');
  assert.equal(navView.series[1].badge, '+14.10%');
  assert.equal(navView.reference_lines?.[0]?.value, 1);

  // 2. PB run WITH performance -> 2 interactive views: position, nav
  const pbRunWithPerf = {
    id: 'pb-perf',
    variant: 'original',
    status: 'complete',
    parameters: { market: 'H00922.CSI', threshold: 0.8, window: 60 },
    periods: [
      { period: '2024-01', target: 1.0, triggered: false },
      { period: '2024-02', target: 0.8, triggered: true },
    ],
    performance: SAMPLE_PERFORMANCE,
  };
  const pbSpec = buildReproductionPositionChartSpec(
    computeVersionComparisonModel([pbRunWithPerf], null),
  );
  assert.ok(pbSpec);
  assert.equal(pbSpec.views?.length, 2);
  assert.deepEqual(
    pbSpec.views?.map((v) => v.id),
    ['position', 'nav'],
  );

  // 3. PB run with performance: null -> views stays undefined (100% backward compatible)
  const pbNoPerf = buildReproductionPositionChartSpec(
    computeVersionComparisonModel([{ ...pbRunWithPerf, performance: null }], null),
  );
  assert.ok(pbNoPerf);
  assert.equal(pbNoPerf.views, undefined);
});

test('Wave 8 M3 Perf UI: TSX & CSS V3 ultra-minimalist contracts & Rules of Hooks guard', () => {
  const src = fs.readFileSync(REPRO_COMPARE_TSX, 'utf8');
  const css = fs.readFileSync(M2M4_CSS, 'utf8');
  const uncommentedCss = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Required Wave 8 JSX markers & copy
  assert.match(src, /data-rsi-repro-performance=""/);
  assert.match(src, /data-rsi-repro-perf-kpis=""/);
  assert.match(src, /data-rsi-repro-annual-table=""/);
  assert.match(src, /理论净值走势/);
  assert.match(src, /策略理论净值/);
  assert.match(src, /买入持有基准/);
  assert.match(src, /理论绩效与年度收益对照/);
  assert.match(src, /策略年化 CAGR/);
  assert.match(src, /最大回撤/);
  assert.match(src, /回撤压缩幅度/);
  assert.match(src, /相对买入持有超额/);
  assert.match(src, /<th scope="col">年份<\/th>/);
  assert.match(src, /<th scope="col" className="is-num">月数<\/th>/);
  assert.match(src, /<th scope="col" className="is-num">策略收益<\/th>/);
  assert.match(src, /<th scope="col" className="is-num">买入持有<\/th>/);
  assert.match(src, /<th scope="col" className="is-num">超额收益<\/th>/);
  assert.match(src, /<th scope="col" className="is-num">平均仓位<\/th>/);

  // Zero inline svg, zero dangerouslySetInnerHTML, zero native dialogs
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/);

  // React Rules of Hooks: zero hooks after first early return
  const compStart = src.indexOf('export function RsiReproductionCompare(');
  const compBody = src.slice(compStart);
  const firstReturnIdx = compBody.indexOf('if (loading && !runs.length)');
  assert.ok(firstReturnIdx > 0, 'Expected early loading return guard');
  assert.doesNotMatch(
    compBody.slice(firstReturnIdx),
    /\buse(?:State|Memo|Effect|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
    'Zero React hooks allowed after early returns',
  );

  // V3 CSS token & minimal guardrails
  assert.doesNotMatch(uncommentedCss, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex allowed');
  assert.doesNotMatch(uncommentedCss, /\brgba?\s*\(/i, 'Zero bare rgb/rgba allowed');
  assert.doesNotMatch(uncommentedCss, /border-radius\s*:\s*50%/, 'Zero decorative dots allowed');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of uncommentedCss.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value: ${match[0]}`);
  }
  assert.match(uncommentedCss, /\.rsi-repro-perf\s*\{/);
  assert.match(uncommentedCss, /\.rsi-repro-annual-table\s*\{/);
  assert.match(uncommentedCss, /\.rsi-repro-kpi-value\.rsi-delta-pos\s*\{[^}]*var\(--color-up\)/);
  assert.match(uncommentedCss, /\.rsi-repro-kpi-value\.rsi-delta-neg\s*\{[^}]*var\(--color-down\)/);
});

test('Wave 8 M3 Perf UI: built shell-dist bundles performance KPIs, annual table & NAV view', (t) => {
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

  assert.match(bundleJs, /理论净值走势/);
  assert.match(bundleJs, /理论绩效与年度收益对照/);
  assert.match(bundleJs, /data-rsi-repro-performance/);
  assert.match(bundleJs, /data-rsi-repro-annual-table/);
  assert.match(bundleCss, /\.rsi-repro-perf/);
  assert.match(bundleCss, /\.rsi-repro-annual-table/);
});
