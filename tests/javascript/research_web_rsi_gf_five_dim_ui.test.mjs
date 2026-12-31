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

const RSI_MODEL_TS = path.join(UI_SRC, 'rsi-model.ts');
const RSI_FIELDS_TSX = path.join(UI_SRC, 'RsiFields.tsx');
const REPRO_COMPARE_TSX = path.join(UI_SRC, 'rsi/RsiReproductionCompare.tsx');
const M2M4_CSS = path.join(UI_SRC, 'styles/rsi-workbench-m2m4.css');

async function importStrippedTs(tsPath) {
  const tsCode = fs.readFileSync(tsPath, 'utf8');
  const jsCode = stripTypeScriptTypes(tsCode);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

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

test('GF 5-Dim UI: rsi-model exports gf_five_dim_dividend with zero runtime imports, chunk_pages & PB reduction payloads', async () => {
  const modelSrc = fs.readFileSync(RSI_MODEL_TS, 'utf8');
  const importLines = modelSrc.match(/^\s*import\s+.+$/gm) || [];
  for (const line of importLines) {
    assert.match(line, /^\s*import\s+type\s+/, `rsi-model.ts must only use type-only imports, found: ${line}`);
  }

  const {
    GF_FIVE_DIMENSIONS,
    GF_DIMENSION_LABELS,
    RSI_STRATEGY_TEMPLATES,
    isStrategyTemplateId,
    getStrategyTemplateMeta,
    payloadFor,
  } = await importStrippedTs(RSI_MODEL_TS);

  assert.deepEqual(Object.keys(RSI_STRATEGY_TEMPLATES), [
    'pb_lf_60_inclusive_full',
    'composite_score_timing',
    'sector_rotation_top_k',
    'gf_five_dim_dividend',
    'technical_indicator_timing',
  ]);
  assert.equal(RSI_STRATEGY_TEMPLATES.gf_five_dim_dividend.label, '广发五维度红利择时');
  assert.equal(isStrategyTemplateId('gf_five_dim_dividend'), true);
  assert.equal(getStrategyTemplateMeta('gf_five_dim_dividend')?.label, '广发五维度红利择时');
  assert.deepEqual(
    GF_FIVE_DIMENSIONS.map((d) => [d.id, d.label]),
    [
      ['macro', '宏观'],
      ['valuation', '估值'],
      ['crowding', '资金'],
      ['volatility', '波动'],
      ['price_volume', '价量'],
    ],
  );
  assert.equal(GF_DIMENSION_LABELS.crowding, '资金');

  // 1. M2 AI extract payload: optional chunk_pages (1-6) with or without page_range
  const aiChunkOnly = new FormData();
  aiChunkOnly.set('method', 'ai');
  aiChunkOnly.set('chunk_pages', '4');
  assert.deepEqual(payloadFor('extract', aiChunkOnly, []), { chunk_pages: 4 });

  const aiRangeAndChunk = new FormData();
  aiRangeAndChunk.set('method', 'ai');
  aiRangeAndChunk.set('start_page', '1');
  aiRangeAndChunk.set('end_page', '12');
  aiRangeAndChunk.set('chunk_pages', '3');
  assert.deepEqual(payloadFor('extract', aiRangeAndChunk, []), {
    page_range: [1, 12],
    chunk_pages: 3,
  });

  // Clamps out-of-range chunk_pages cleanly to [1, 6]
  const aiClampHigh = new FormData();
  aiClampHigh.set('method', 'ai');
  aiClampHigh.set('chunk_pages', '9');
  assert.deepEqual(payloadFor('extract', aiClampHigh, []), { chunk_pages: 6 });

  const aiClampLow = new FormData();
  aiClampLow.set('method', 'ai');
  aiClampLow.set('chunk_pages', '0');
  assert.deepEqual(payloadFor('extract', aiClampLow, []), { chunk_pages: 1 });

  // Omitting chunk_pages preserves empty / page_range-only payloads
  const aiNoChunk = new FormData();
  aiNoChunk.set('method', 'ai');
  assert.deepEqual(payloadFor('extract', aiNoChunk, []), {});

  // 2. M2 manual data_rule: gf_five_dim_dividend with custom params & subset enabled_dimensions
  const gfExtractForm = new FormData();
  gfExtractForm.set('method', 'manual');
  gfExtractForm.set('manual_op', 'add');
  gfExtractForm.set('kind', 'rule');
  gfExtractForm.set('page', '10');
  gfExtractForm.set('locator', '五维度模型');
  gfExtractForm.set('quote', '五类维度各占20%，滚动60个月分位达到80%切现金');
  gfExtractForm.set('rule', '广发五维度红利择时');
  gfExtractForm.set('key', 'yes');
  gfExtractForm.set('strategy', 'gf_five_dim_dividend');
  gfExtractForm.set('pct_threshold', '0.8');
  gfExtractForm.set('window_months', '60');
  gfExtractForm.set('mfi_oversold', '20');
  gfExtractForm.append('enabled_dimensions', 'macro');
  gfExtractForm.append('enabled_dimensions', 'valuation');
  gfExtractForm.set('fields', 'cpi_yoy,cgb_1y_ytm,pb');
  gfExtractForm.set('market', 'H00922.CSI');
  gfExtractForm.set('months', '60');
  gfExtractForm.set('end_month', '2026-10');
  const gfExtractPayload = payloadFor('extract', gfExtractForm, []);
  assert.equal(gfExtractPayload.items[0].data_rule.strategy, 'gf_five_dim_dividend');
  assert.deepEqual(gfExtractPayload.items[0].data_rule.strategy_params, {
    pct_threshold: 0.8,
    window_months: 60,
    mfi_oversold: 20,
    enabled_dimensions: ['macro', 'valuation'],
  });

  // 3. M2 manual data_rule: pb_lf_60_inclusive_full optional reduction=1 emits strategy_params
  const pbReductionForm = new FormData();
  pbReductionForm.set('method', 'manual');
  pbReductionForm.set('manual_op', 'add');
  pbReductionForm.set('kind', 'rule');
  pbReductionForm.set('page', '10');
  pbReductionForm.set('locator', '估值模块');
  pbReductionForm.set('quote', '市净率取中证红利指数的市净率LF。滚动60个月分位，月末达到80%，下一个月空仓。');
  pbReductionForm.set('rule', 'PB 单独模块空仓');
  pbReductionForm.set('key', 'yes');
  pbReductionForm.set('strategy', 'pb_lf_60_inclusive_full');
  pbReductionForm.set('reduction', '1');
  pbReductionForm.set('fields', 'pb');
  pbReductionForm.set('market', 'H00922.CSI');
  pbReductionForm.set('months', '60');
  pbReductionForm.set('end_month', '2026-10');
  const pbReductionPayload = payloadFor('extract', pbReductionForm, []);
  assert.deepEqual(pbReductionPayload.items[0].data_rule.strategy_params, { reduction: 1 });

  // 4. M3 reproduce innovation: gf_five_dim_dividend single-param overrides & PB reduction override
  const makeReproForm = (entries) => {
    const fd = new FormData();
    fd.set('coverage_id', 'cov-1');
    fd.set('assignment_id', 'asgn-1');
    fd.set('absolute', '0');
    fd.set('relative', '0');
    fd.set('sample_use', 'development');
    for (const [k, v] of Object.entries(entries)) {
      if (Array.isArray(v)) {
        for (const item of v) fd.append(k, item);
      } else {
        fd.set(k, v);
      }
    }
    return fd;
  };

  const gfInnovPct = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'gf_five_dim_dividend',
      pct_threshold: '0.75',
    }),
    [],
  );
  assert.deepEqual(gfInnovPct.parameters, { pct_threshold: 0.75 });

  const gfInnovMfi = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'gf_five_dim_dividend',
      mfi_oversold: '25',
    }),
    [],
  );
  assert.deepEqual(gfInnovMfi.parameters, { mfi_oversold: 25 });

  const gfInnovDims = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'gf_five_dim_dividend',
      enabled_dimensions: ['valuation', 'volatility'],
    }),
    [],
  );
  assert.deepEqual(gfInnovDims.parameters, { enabled_dimensions: ['valuation', 'volatility'] });

  const pbInnovReduction = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'pb_lf_60_inclusive_full',
      threshold: '',
      reduction: '1',
    }),
    [],
  );
  assert.deepEqual(pbInnovReduction.parameters, { reduction: 1 });
});

test('GF 5-Dim UI: RsiFields renders gf_five_dim_dividend params, dimension chips, PB reduction & extract chunk_pages', () => {
  const src = fs.readFileSync(RSI_FIELDS_TSX, 'utf8');

  // GF 5-dim template params section & inputs
  assert.match(src, /GF_FIVE_DIMENSIONS/);
  assert.match(src, /data-rsi-template-params="gf_five_dim_dividend"/);
  assert.match(src, /name="pct_threshold"/);
  assert.match(src, /name="window_months"/);
  assert.match(src, /name="mfi_oversold"/);
  assert.match(src, /data-rsi-enabled-dimensions=""/);
  assert.match(src, /data-rsi-dim-option=\{dim\.id\}/);
  assert.match(src, /enabled_dimensions/);

  // Optional reduction for pb_lf_60_inclusive_full (data_rule + innovation)
  assert.match(src, /data-rsi-template-params="pb_lf_60_inclusive_full"/);
  assert.match(src, /name="reduction"/);

  // M2 extract chunk_pages input (1-6, default 4) + required concise hint
  assert.match(src, /name="chunk_pages"/);
  assert.match(src, /data-rsi-chunk-pages=""/);
  assert.match(src, /min=\{1\}/);
  assert.match(src, /max=\{6\}/);
  assert.match(src, /defaultValue=\{4\}/);
  assert.match(src, /长研报自动分段（默认每 4 页一段）/);

  // UI_STANDARDS guardrails
  assert.match(src, /rsi-m2-num/);
  assert.match(src, /data-tooltip=/);
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/);
});

test('GF 5-Dim UI: RsiReproductionCompare renders 5-dim badge, param diffs & dimension_weights chips with tooltips', async () => {
  const src = fs.readFileSync(REPRO_COMPARE_TSX, 'utf8');

  assert.match(src, /gf_five_dim_dividend:\s*'广发五维度红利择时'/);
  assert.match(src, /data-rsi-dimension-weights=""/);
  assert.match(src, /data-rsi-dim-chip=\{item\.dimension\}/);
  assert.match(src, /data-tooltip=\{item\.tooltip\}/);
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/);

  const {
    resolveRunStrategyTemplate,
    extractPeriodDimensionWeights,
    formatParamValue,
    translateDiffFields,
    computeVersionComparisonModel,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  // Explicit & inferred strategy resolution
  assert.deepEqual(
    resolveRunStrategyTemplate({
      id: 'gf-1',
      variant: 'original',
      status: 'complete',
      strategy_template: 'gf_five_dim_dividend',
    }),
    { id: 'gf_five_dim_dividend', label: '广发五维度红利择时' },
  );
  assert.deepEqual(
    resolveRunStrategyTemplate({
      id: 'gf-inferred',
      variant: 'original',
      status: 'complete',
      periods: [
        {
          period: '2026-10',
          target_weight: 0.6,
          dimension_weights: { macro: 0.2, valuation: 0.0, crowding: 0.2, volatility: 0.2, price_volume: 0.0 },
        },
      ],
    }),
    { id: 'gf_five_dim_dividend', label: '广发五维度红利择时' },
  );

  // Param & diff field formatting
  assert.equal(formatParamValue('pct_threshold', 0.8), '80%');
  assert.equal(formatParamValue('window_months', 60), '60 月');
  assert.equal(formatParamValue('mfi_oversold', 20), '20');
  assert.equal(
    formatParamValue('enabled_dimensions', ['macro', 'valuation', 'crowding', 'volatility', 'price_volume']),
    '宏观、估值、资金、波动、价量',
  );
  assert.equal(formatParamValue('active_only_equal_weight', true), '是');
  assert.equal(
    translateDiffFields(['dimension_weights', 'dimension_signals', 'active_dimensions']),
    '五维度权重、五维度信号、活跃维度',
  );

  // Canonical 5-dim ordering & tooltip details
  const extracted = extractPeriodDimensionWeights({
    period: '2026-10',
    target_weight: 0.6,
    dimension_weights: {
      price_volume: 0.0,
      valuation: 0.0,
      volatility: 0.2,
      crowding: 0.2,
      macro: 0.2,
    },
    dimension_signals: {
      macro: { triggered: false, weight: 0.2, detail: { cpi_pct: 0.42 } },
      valuation: { triggered: true, weight: 0.0, detail: { pb_pct: 0.85 } },
      crowding: { triggered: false, weight: 0.2 },
      volatility: { triggered: false, weight: 0.2 },
      price_volume: { triggered: true, weight: 0.0, detail: { mfi_14: 18.5 } },
    },
    active_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
  });
  assert.deepEqual(
    extracted.map((d) => [d.dimension, d.label, d.weight, d.triggered]),
    [
      ['macro', '宏观', 0.2, false],
      ['valuation', '估值', 0.0, true],
      ['crowding', '资金', 0.2, false],
      ['volatility', '波动', 0.2, false],
      ['price_volume', '价量', 0.0, true],
    ],
  );
  assert.match(extracted[1].tooltip, /估值（valuation）/);
  assert.match(extracted[1].tooltip, /0\.0%/);
  assert.match(extracted[1].tooltip, /触发减仓\/现金/);
  assert.match(extracted[1].tooltip, /pb_pct=0\.85/);
  assert.match(extracted[4].tooltip, /mfi_14=18\.50/);

  // Multi-version comparison with GF 5-dim template param diffs & first divergence
  const gfRuns = [
    {
      id: 'gf-orig',
      variant: 'original',
      status: 'complete',
      strategy_template: 'gf_five_dim_dividend',
      parameters: {
        market: 'H00922.CSI',
        pct_threshold: 0.8,
        window_months: 60,
        mfi_oversold: 20,
        enabled_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
      },
      periods: [
        {
          period: '2026-09',
          triggered: false,
          target: 1.0,
          target_weight: 1.0,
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
          period: '2026-10',
          triggered: true,
          target: 0.8,
          target_weight: 0.8,
          dimension_weights: { macro: 0.2, valuation: 0.0, crowding: 0.2, volatility: 0.2, price_volume: 0.2 },
          dimension_signals: {
            macro: { triggered: false, weight: 0.2 },
            valuation: { triggered: true, weight: 0.0, detail: { pb_pct: 0.82 } },
            crowding: { triggered: false, weight: 0.2 },
            volatility: { triggered: false, weight: 0.2 },
            price_volume: { triggered: false, weight: 0.2 },
          },
          active_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
        },
      ],
    },
    {
      id: 'gf-innov',
      variant: 'innovation',
      status: 'complete',
      strategy_template: 'gf_five_dim_dividend',
      parameters: {
        market: 'H00922.CSI',
        pct_threshold: 0.75,
        window_months: 60,
        mfi_oversold: 20,
        enabled_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
      },
      periods: [
        {
          period: '2026-09',
          triggered: true,
          target: 0.8,
          target_weight: 0.8,
          dimension_weights: { macro: 0.2, valuation: 0.0, crowding: 0.2, volatility: 0.2, price_volume: 0.2 },
          dimension_signals: {
            macro: { triggered: false, weight: 0.2 },
            valuation: { triggered: true, weight: 0.0, detail: { pb_pct: 0.77 } },
            crowding: { triggered: false, weight: 0.2 },
            volatility: { triggered: false, weight: 0.2 },
            price_volume: { triggered: false, weight: 0.2 },
          },
          active_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
        },
        {
          period: '2026-10',
          triggered: true,
          target: 0.8,
          target_weight: 0.8,
          dimension_weights: { macro: 0.2, valuation: 0.0, crowding: 0.2, volatility: 0.2, price_volume: 0.2 },
          dimension_signals: {
            macro: { triggered: false, weight: 0.2 },
            valuation: { triggered: true, weight: 0.0, detail: { pb_pct: 0.82 } },
            crowding: { triggered: false, weight: 0.2 },
            volatility: { triggered: false, weight: 0.2 },
            price_volume: { triggered: false, weight: 0.2 },
          },
          active_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
        },
      ],
    },
  ];

  const model = computeVersionComparisonModel(gfRuns, null);
  assert.equal(model.strategyByRunId['gf-orig'].label, '广发五维度红利择时');
  assert.equal(model.hasRichBreakdown, true);
  assert.equal(model.firstDivergencePeriod, '2026-09');
  assert.equal(model.divergentCount, 1);
  assert.equal(model.actionChangedCount, 1);
  assert.equal(model.rows[0].deltasByRunId['gf-innov'], -0.2);
  assert.ok(model.rows[0].diffFields.includes('dimension_weights'));
  assert.equal(model.rows[0].dimensionWeightsByRunId['gf-orig'].length, 5);
  assert.equal(model.paramDiffsByRunId['gf-innov'].length, 1);
  assert.deepEqual(model.paramDiffsByRunId['gf-innov'][0], {
    key: 'pct_threshold',
    label: '分位阈值',
    before: '80%',
    after: '75%',
  });
});

test('GF 5-Dim UI: rsi-workbench-m2m4.css additions are 100% token-clean with zero bare colors/px and dual reduced-motion', () => {
  const css = fs.readFileSync(M2M4_CSS, 'utf8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'Zero bare rgb/rgba colors allowed');
  assert.doesNotMatch(uncommented, /border-radius\s*:\s*50%/, 'Zero decorative circular dots allowed');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value: ${match[0]}`);
  }

  assert.match(uncommented, /\.rsi-dim-chip\s*\{/);
  assert.match(uncommented, /\.rsi-dim-chip\[data-selected='true'\]\s*\{[^}]*border-color:\s*var\(--accent\)/);
  assert.match(uncommented, /\.rsi-dim-weight-chip\[data-triggered='true'\]\s*\{[^}]*var\(--color-warning-bg\)/);
  assert.match(uncommented, /prefers-reduced-motion:\s*reduce[\s\S]*\.rsi-dim-chip/);
  assert.match(uncommented, /:root\[data-motion='reduced'\][\s\S]*\.rsi-dim-chip/);
});

test('GF 5-Dim UI: built shell-dist bundles gf_five_dim_dividend, chunk_pages & 5-dim styles', (t) => {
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

  assert.match(bundleJs, /广发五维度红利择时/);
  assert.match(bundleJs, /gf_five_dim_dividend/);
  assert.match(bundleJs, /长研报自动分段（默认每 4 页一段）/);
  assert.match(bundleJs, /chunk_pages/);
  assert.match(bundleJs, /dimension_weights/);
  assert.match(bundleJs, /pct_threshold/);
  assert.match(bundleJs, /window_months/);
  assert.match(bundleJs, /mfi_oversold/);
  assert.match(bundleCss, /\.rsi-dim-chip/);
  assert.match(bundleCss, /\.rsi-dim-weight-chip/);
});
