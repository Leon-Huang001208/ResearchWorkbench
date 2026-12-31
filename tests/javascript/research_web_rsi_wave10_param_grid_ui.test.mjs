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

const SAMPLE_GRID_RESPONSE = {
  strategy_template: 'gf_five_dim_dividend',
  market: 'H00922.CSI',
  windows: [36, 48, 60],
  thresholds: [75, 80, 85],
  baseline: { window: 60, threshold: 80 },
  best_excess_cell: {
    window: 48,
    threshold: 75,
    eligible: true,
    return_periods: 36,
    cagr_pct: 16.5,
    excess_cagr_pct: 6.0,
    cumulative_return_pct: 58.1,
    benchmark_cagr_pct: 10.5,
    max_drawdown_pct: -8.0,
    drawdown_reduction_pct: 42.0,
    sharpe_zero_rf: 1.45,
    avg_weight_pct: 78.5,
    error: null,
  },
  best_sharpe_cell: {
    window: 36,
    threshold: 80,
    eligible: true,
    return_periods: 48,
    cagr_pct: 14.2,
    excess_cagr_pct: 3.7,
    cumulative_return_pct: 62.4,
    benchmark_cagr_pct: 10.5,
    max_drawdown_pct: -4.5,
    drawdown_reduction_pct: 68.0,
    sharpe_zero_rf: 1.82,
    avg_weight_pct: 72.0,
    error: null,
  },
  best_drawdown_cell: {
    window: 36,
    threshold: 80,
    eligible: true,
    return_periods: 48,
    cagr_pct: 14.2,
    excess_cagr_pct: 3.7,
    cumulative_return_pct: 62.4,
    benchmark_cagr_pct: 10.5,
    max_drawdown_pct: -4.5,
    drawdown_reduction_pct: 68.0,
    sharpe_zero_rf: 1.82,
    avg_weight_pct: 72.0,
    error: null,
  },
  cells: [
    {
      window: 36,
      threshold: 75,
      eligible: true,
      return_periods: 48,
      cagr_pct: 11.5,
      excess_cagr_pct: 1.0,
      cumulative_return_pct: 45.0,
      benchmark_cagr_pct: 10.5,
      max_drawdown_pct: -10.0,
      drawdown_reduction_pct: 30.0,
      sharpe_zero_rf: 1.1,
      avg_weight_pct: 70.0,
      error: null,
    },
    {
      window: 36,
      threshold: 80,
      eligible: true,
      return_periods: 48,
      cagr_pct: 14.2,
      excess_cagr_pct: 3.7,
      cumulative_return_pct: 62.4,
      benchmark_cagr_pct: 10.5,
      max_drawdown_pct: -4.5,
      drawdown_reduction_pct: 68.0,
      sharpe_zero_rf: 1.82,
      avg_weight_pct: 72.0,
      error: null,
    },
    {
      window: 36,
      threshold: 85,
      eligible: true,
      return_periods: 48,
      cagr_pct: 9.0,
      excess_cagr_pct: -1.5,
      cumulative_return_pct: 34.0,
      benchmark_cagr_pct: 10.5,
      max_drawdown_pct: -14.2,
      drawdown_reduction_pct: 5.0,
      sharpe_zero_rf: 0.72,
      avg_weight_pct: 88.0,
      error: null,
    },
    {
      window: 48,
      threshold: 75,
      eligible: true,
      return_periods: 36,
      cagr_pct: 16.5,
      excess_cagr_pct: 6.0,
      cumulative_return_pct: 58.1,
      benchmark_cagr_pct: 10.5,
      max_drawdown_pct: -8.0,
      drawdown_reduction_pct: 42.0,
      sharpe_zero_rf: 1.45,
      avg_weight_pct: 78.5,
      error: null,
    },
    {
      window: 48,
      threshold: 80,
      eligible: true,
      return_periods: 36,
      cagr_pct: 10.5,
      excess_cagr_pct: 0.0,
      cumulative_return_pct: 34.9,
      benchmark_cagr_pct: 10.5,
      max_drawdown_pct: -12.0,
      drawdown_reduction_pct: 15.0,
      sharpe_zero_rf: 0.95,
      avg_weight_pct: 84.0,
      error: null,
    },
    {
      window: 48,
      threshold: 85,
      eligible: true,
      return_periods: 36,
      cagr_pct: -2.4,
      excess_cagr_pct: -4.8,
      cumulative_return_pct: -7.0,
      benchmark_cagr_pct: 2.4,
      max_drawdown_pct: -18.0,
      drawdown_reduction_pct: -12.0,
      sharpe_zero_rf: -0.25,
      avg_weight_pct: 92.0,
      error: null,
    },
    {
      window: 60,
      threshold: 75,
      eligible: false,
      return_periods: 0,
      cagr_pct: null,
      excess_cagr_pct: null,
      cumulative_return_pct: null,
      benchmark_cagr_pct: null,
      max_drawdown_pct: null,
      drawdown_reduction_pct: null,
      sharpe_zero_rf: null,
      avg_weight_pct: null,
      error: '有效月数不足',
    },
    {
      window: 60,
      threshold: 80,
      eligible: true,
      return_periods: 24,
      cagr_pct: 13.0,
      excess_cagr_pct: 2.5,
      cumulative_return_pct: 27.6,
      benchmark_cagr_pct: 10.5,
      max_drawdown_pct: -6.25,
      drawdown_reduction_pct: 52.0,
      sharpe_zero_rf: 1.35,
      avg_weight_pct: 80.0,
      error: null,
    },
    {
      window: 60,
      threshold: 85,
      eligible: true,
      return_periods: 24,
      cagr_pct: 12.1,
      excess_cagr_pct: 1.6,
      cumulative_return_pct: 25.7,
      benchmark_cagr_pct: 10.5,
      max_drawdown_pct: -7.5,
      drawdown_reduction_pct: 46.0,
      sharpe_zero_rf: 1.22,
      avg_weight_pct: 86.0,
      error: null,
    },
  ],
};

test('Wave 10 Param Grid UI: buildSensitivityGridModel supports all 4 metrics with semantic tones & intensity buckets', async () => {
  const {
    SENSITIVITY_METRICS,
    formatSensitivityMetricValue,
    buildSensitivityGridModel,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  assert.deepEqual(
    SENSITIVITY_METRICS.map((m) => [m.key, m.label]),
    [
      ['excess_cagr_pct', '年化超额'],
      ['max_drawdown_pct', '最大回撤'],
      ['sharpe_zero_rf', '夏普比率'],
      ['cagr_pct', '年化 CAGR'],
    ],
  );

  // Formatting checks
  assert.equal(formatSensitivityMetricValue('excess_cagr_pct', 6.0), '+6.00%');
  assert.equal(formatSensitivityMetricValue('excess_cagr_pct', -1.5), '-1.50%');
  assert.equal(formatSensitivityMetricValue('excess_cagr_pct', 0), '0.00%');
  assert.equal(formatSensitivityMetricValue('excess_cagr_pct', null), '--');
  assert.equal(formatSensitivityMetricValue('sharpe_zero_rf', 1.824), '1.82');
  assert.equal(formatSensitivityMetricValue('sharpe_zero_rf', -0.25), '-0.25');
  assert.equal(formatSensitivityMetricValue('sharpe_zero_rf', undefined), '--');
  assert.equal(formatSensitivityMetricValue('max_drawdown_pct', -6.25), '-6.25%');

  // Empty/null response returns null
  assert.equal(buildSensitivityGridModel(null, 'excess_cagr_pct'), null);
  assert.equal(buildSensitivityGridModel(undefined, 'cagr_pct'), null);

  // 1. excess_cagr_pct (年化超额)
  const excess = buildSensitivityGridModel(SAMPLE_GRID_RESPONSE, 'excess_cagr_pct');
  assert.ok(excess);
  assert.equal(excess.metricLabel, '年化超额');
  assert.equal(excess.eligibleCount, 8);
  assert.equal(excess.totalCount, 9);
  assert.deepEqual(excess.bestCell, {
    window: 48,
    threshold: 75,
    value: 6.0,
    formatted: '+6.00%',
  });
  assert.deepEqual(excess.baselineCell, { window: 60, threshold: 80 });

  const cell36x75 = excess.rows[0].cells[0]; // +1.0 / 6.0 = 0.167 -> positive, bucket 1
  assert.equal(cell36x75.tone, 'positive');
  assert.equal(cell36x75.intensity, 1);
  assert.equal(cell36x75.formatted, '+1.00%');

  const cell36x80 = excess.rows[0].cells[1]; // +3.7 / 6.0 = 0.617 -> positive, bucket 2
  assert.equal(cell36x80.tone, 'positive');
  assert.equal(cell36x80.intensity, 2);

  const cell48x75 = excess.rows[1].cells[0]; // +6.0 / 6.0 = 1.0 -> positive, bucket 3, best
  assert.equal(cell48x75.tone, 'positive');
  assert.equal(cell48x75.intensity, 3);
  assert.equal(cell48x75.isBest, true);
  assert.equal(cell48x75.isBaseline, false);

  const cell48x80 = excess.rows[1].cells[1]; // 0.0 -> neutral
  assert.equal(cell48x80.tone, 'neutral');
  assert.equal(cell48x80.formatted, '0.00%');

  const cell48x85 = excess.rows[1].cells[2]; // -4.8 / 4.8 = 1.0 -> negative, bucket 3
  assert.equal(cell48x85.tone, 'negative');
  assert.equal(cell48x85.intensity, 3);
  assert.equal(cell48x85.formatted, '-4.80%');

  const cell60x75 = excess.rows[2].cells[0]; // ineligible -> empty
  assert.equal(cell60x75.tone, 'empty');
  assert.equal(cell60x75.formatted, '--');
  assert.match(cell60x75.tooltip, /有效月数不足/);

  const cell60x80 = excess.rows[2].cells[1]; // baseline
  assert.equal(cell60x80.isBaseline, true);
  assert.equal(cell60x80.isBest, false);
  assert.match(cell60x80.tooltip, /当前基线/);

  // 2. max_drawdown_pct (最大回撤) -> least negative (-4.5%) is best!
  const dd = buildSensitivityGridModel(SAMPLE_GRID_RESPONSE, 'max_drawdown_pct');
  assert.ok(dd);
  assert.equal(dd.metricLabel, '最大回撤');
  assert.deepEqual(dd.bestCell, {
    window: 36,
    threshold: 80,
    value: -4.5,
    formatted: '-4.50%',
  });
  assert.equal(dd.rows[0].cells[1].isBest, true);
  assert.equal(dd.rows[0].cells[1].tone, 'negative');
  assert.equal(dd.rows[0].cells[1].intensity, 1); // 4.5 / 18.0 = 0.25 -> bucket 1
  assert.equal(dd.rows[1].cells[2].intensity, 3); // 18.0 / 18.0 = 1.0 -> bucket 3

  // 3. sharpe_zero_rf (夏普比率)
  const sharpe = buildSensitivityGridModel(SAMPLE_GRID_RESPONSE, 'sharpe_zero_rf');
  assert.ok(sharpe);
  assert.equal(sharpe.metricLabel, '夏普比率');
  assert.deepEqual(sharpe.bestCell, {
    window: 36,
    threshold: 80,
    value: 1.82,
    formatted: '1.82',
  });
  assert.equal(sharpe.rows[1].cells[2].tone, 'negative');
  assert.equal(sharpe.rows[1].cells[2].formatted, '-0.25');

  // 4. cagr_pct (年化 CAGR)
  const cagr = buildSensitivityGridModel(SAMPLE_GRID_RESPONSE, 'cagr_pct');
  assert.ok(cagr);
  assert.equal(cagr.metricLabel, '年化 CAGR');
  assert.deepEqual(cagr.bestCell, {
    window: 48,
    threshold: 75,
    value: 16.5,
    formatted: '+16.50%',
  });
  assert.equal(cagr.rows[1].cells[2].tone, 'negative');
  assert.equal(cagr.rows[1].cells[2].formatted, '-2.40%');
});

test('Wave 10 Param Grid UI: V3 borderless contracts, optional props, Rules of Hooks & CSS token gate', () => {
  const src = fs.readFileSync(REPRO_COMPARE_TSX, 'utf8');
  const css = fs.readFileSync(M2M4_CSS, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');

  // Backward-compatible optional props
  assert.match(src, /draftId\?:\s*string/);
  assert.match(src, /sensitivityFetcher\?:/);
  assert.match(src, /onApplySensitivityParams\?:\s*\(params:\s*\{\s*window:\s*number;\s*threshold:\s*number\s*\}\)\s*=>\s*void/);

  // Required Wave 10 UI markers, route & Chinese copy
  assert.match(src, /\/rsi\/reproduction\/sensitivity/);
  assert.match(src, /参数敏感性矩阵/);
  assert.match(src, /运行敏感性网格/);
  assert.match(src, /滚动窗口 \\ 分位阈值/);
  assert.match(src, /套用此参数/);
  assert.match(src, /data-rsi-param-sensitivity=""/);
  assert.match(src, /data-rsi-sensitivity-metrics=""/);
  assert.match(src, /data-rsi-sensitivity-run=""/);
  assert.match(src, /data-rsi-sensitivity-table=""/);
  assert.match(src, /data-rsi-sensitivity-apply=""/);

  // Zero inline SVG, zero dangerouslySetInnerHTML, zero native dialogs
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
    /\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
    'Zero React hooks allowed after early returns',
  );

  // V3 CSS token & ultra-minimalist guardrails
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex allowed');
  assert.doesNotMatch(css, /\brgba?\s*\(/i, 'Zero bare rgb/rgba allowed');
  assert.doesNotMatch(css, /border-radius\s*:\s*50%/, 'Zero decorative circular dots allowed');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value: ${match[0]}`);
  }

  // Semantic tinting via color-mix + borderless underline metric tabs (zero pill radius)
  assert.match(css, /color-mix\(in srgb,\s*var\(--color-up\)/);
  assert.match(css, /color-mix\(in srgb,\s*var\(--color-down\)/);
  const tabRule = css.match(/\.rsi-sens-metric-tab\s*\{[^}]*\}/);
  assert.ok(tabRule, 'Expected .rsi-sens-metric-tab rule');
  assert.match(tabRule[0], /border-radius:\s*0/);
  assert.match(tabRule[0], /background:\s*transparent/);
  assert.doesNotMatch(tabRule[0], /--radius-pill/);

  const cellRule = css.match(/\.rsi-sens-cell\s*\{[^}]*\}/);
  assert.ok(cellRule, 'Expected .rsi-sens-cell rule');
  assert.doesNotMatch(cellRule[0], /--radius-pill/);
});
