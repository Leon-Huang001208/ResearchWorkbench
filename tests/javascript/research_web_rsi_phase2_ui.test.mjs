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

test('RSI Phase-2 UI: rsi-model exports RSI_STRATEGY_TEMPLATES with zero runtime imports and template-aware payloadFor', async () => {
  const modelSrc = fs.readFileSync(RSI_MODEL_TS, 'utf8');
  // Must have zero runtime imports so stripTypeScriptTypes tests stay green
  const importLines = modelSrc.match(/^\s*import\s+.+$/gm) || [];
  for (const line of importLines) {
    assert.match(line, /^\s*import\s+type\s+/, `rsi-model.ts must only use type-only imports, found: ${line}`);
  }

  const {
    RSI_STRATEGY_TEMPLATES,
    isStrategyTemplateId,
    getStrategyTemplateMeta,
    payloadFor,
  } = await importStrippedTs(RSI_MODEL_TS);

  for (const key of [
    'pb_lf_60_inclusive_full',
    'composite_score_timing',
    'sector_rotation_top_k',
  ]) {
    assert.ok(Object.prototype.hasOwnProperty.call(RSI_STRATEGY_TEMPLATES, key), `Missing Phase-2 template: ${key}`);
  }
  assert.equal(RSI_STRATEGY_TEMPLATES.pb_lf_60_inclusive_full.label, 'PB 分位择时');
  assert.equal(RSI_STRATEGY_TEMPLATES.composite_score_timing.label, '多因子综合择时');
  assert.equal(RSI_STRATEGY_TEMPLATES.sector_rotation_top_k.label, '行业轮动 Top-K');
  assert.equal(isStrategyTemplateId('composite_score_timing'), true);
  assert.equal(isStrategyTemplateId('sector_rotation_top_k'), true);
  assert.equal(isStrategyTemplateId('unknown_tpl'), false);
  assert.equal(getStrategyTemplateMeta('sector_rotation_top_k')?.label, '行业轮动 Top-K');
  assert.equal(getStrategyTemplateMeta(null), null);

  // 1. M2 data_rule extract: composite_score_timing optional params
  const compositeExtractForm = new FormData();
  compositeExtractForm.set('method', 'manual');
  compositeExtractForm.set('manual_op', 'add');
  compositeExtractForm.set('kind', 'rule');
  compositeExtractForm.set('page', '2');
  compositeExtractForm.set('locator', '模型说明');
  compositeExtractForm.set('quote', '综合得分大于0.6看多，小于-0.4看空');
  compositeExtractForm.set('rule', '多因子综合择时');
  compositeExtractForm.set('key', 'yes');
  compositeExtractForm.set('strategy', 'composite_score_timing');
  compositeExtractForm.set('bullish_threshold', '0.6');
  compositeExtractForm.set('bearish_threshold', '-0.4');
  compositeExtractForm.set('neutral_weight', '0.45');
  compositeExtractForm.set('fields', 'composite_score');
  compositeExtractForm.set('market', 'H00922.CSI');
  compositeExtractForm.set('months', '36');
  compositeExtractForm.set('end_month', '2025-12');
  const compositeExtractPayload = payloadFor('extract', compositeExtractForm, []);
  assert.equal(compositeExtractPayload.items[0].data_rule.strategy, 'composite_score_timing');
  assert.deepEqual(compositeExtractPayload.items[0].data_rule.strategy_params, {
    bullish_threshold: 0.6,
    bearish_threshold: -0.4,
    neutral_weight: 0.45,
  });

  // 2. M2 data_rule extract: sector_rotation_top_k optional params (only filled params emitted)
  const sectorExtractForm = new FormData();
  sectorExtractForm.set('method', 'manual');
  sectorExtractForm.set('manual_op', 'add');
  sectorExtractForm.set('kind', 'rule');
  sectorExtractForm.set('page', '1');
  sectorExtractForm.set('locator', '行业轮动');
  sectorExtractForm.set('quote', '每月等权配置前3个行业');
  sectorExtractForm.set('rule', 'Top-3行业轮动');
  sectorExtractForm.set('key', 'yes');
  sectorExtractForm.set('strategy', 'sector_rotation_top_k');
  sectorExtractForm.set('top_k', '3');
  sectorExtractForm.set('min_score', '');
  sectorExtractForm.set('fields', 'sector_bank,sector_energy,sector_coal,sector_util');
  sectorExtractForm.set('months', '24');
  sectorExtractForm.set('end_month', '2025-12');
  const sectorExtractPayload = payloadFor('extract', sectorExtractForm, []);
  assert.equal(sectorExtractPayload.items[0].data_rule.strategy, 'sector_rotation_top_k');
  assert.deepEqual(sectorExtractPayload.items[0].data_rule.strategy_params, { top_k: 3 });

  // 3. M2 data_rule extract: PB template omits strategy_params cleanly
  const pbExtractForm = new FormData();
  pbExtractForm.set('method', 'manual');
  pbExtractForm.set('manual_op', 'add');
  pbExtractForm.set('kind', 'formula');
  pbExtractForm.set('page', '1');
  pbExtractForm.set('locator', '公式1');
  pbExtractForm.set('quote', 'PB分位>=80%减仓');
  pbExtractForm.set('rule', 'PB规则');
  pbExtractForm.set('key', 'yes');
  pbExtractForm.set('strategy', 'pb_lf_60_inclusive_full');
  pbExtractForm.set('fields', 'pb');
  pbExtractForm.set('market', 'H00922.CSI');
  pbExtractForm.set('months', '60');
  pbExtractForm.set('end_month', '2024-12');
  const pbExtractPayload = payloadFor('extract', pbExtractForm, []);
  assert.equal(pbExtractPayload.items[0].data_rule.strategy, 'pb_lf_60_inclusive_full');
  assert.equal('strategy_params' in pbExtractPayload.items[0].data_rule, false);

  // 4. M3 reproduce payloadFor: PB original/migration/innovation 100% preserved
  const makeReproForm = (entries) => {
    const fd = new FormData();
    fd.set('coverage_id', 'cov-1');
    fd.set('assignment_id', 'asgn-1');
    fd.set('absolute', '0');
    fd.set('relative', '0');
    fd.set('sample_use', 'development');
    for (const [k, v] of Object.entries(entries)) fd.set(k, v);
    return fd;
  };
  const pbOrig = payloadFor('reproduce', makeReproForm({ variant: 'original' }), []);
  assert.deepEqual(pbOrig.parameters, {});
  assert.equal('strategy_template' in pbOrig, false);

  const pbMig = payloadFor('reproduce', makeReproForm({ variant: 'migration', market: 'HSSCSOY' }), []);
  assert.deepEqual(pbMig.parameters, { market: 'HSSCSOY' });

  const pbInnov = payloadFor('reproduce', makeReproForm({ variant: 'innovation', threshold: '0.75' }), []);
  assert.deepEqual(pbInnov.parameters, { threshold: 0.75 });

  // 5. M3 reproduce payloadFor: composite_score_timing innovation emits only filled overrides
  const compInnov = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'composite_score_timing',
      bullish_threshold: '0.7',
      bearish_threshold: '',
      neutral_weight: '0.4',
    }),
    [],
  );
  assert.deepEqual(compInnov.parameters, { bullish_threshold: 0.7, neutral_weight: 0.4 });
  assert.equal('threshold' in compInnov.parameters, false);
  assert.equal('strategy_template' in compInnov, false);

  // 6. M3 reproduce payloadFor: sector_rotation_top_k innovation emits only filled overrides
  const sectorInnov = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'sector_rotation_top_k',
      top_k: '3',
      min_score: '0.15',
    }),
    [],
  );
  assert.deepEqual(sectorInnov.parameters, { top_k: 3, min_score: 0.15 });
  assert.equal('threshold' in sectorInnov.parameters, false);
});

test('RSI Phase-2 UI: RsiFields renders strategy template selectors & optional parameter fields while preserving PB fields', () => {
  const src = fs.readFileSync(RSI_FIELDS_TSX, 'utf8');

  // Imports template metadata from rsi-model
  assert.match(src, /RSI_STRATEGY_TEMPLATES/);
  // Strategy selectors in both M2 data_rule and M3 reproduce
  assert.match(src, /data-rsi-strategy-select="data_rule"/);
  assert.match(src, /data-rsi-strategy-select="reproduce"/);
  assert.match(src, /name="strategy"/);
  assert.match(src, /name="strategy_template"/);
  // Optional parameter fields for composite_score_timing & sector_rotation_top_k
  assert.match(src, /data-rsi-template-params="composite_score_timing"/);
  assert.match(src, /data-rsi-template-params="sector_rotation_top_k"/);
  assert.match(src, /'bullish_threshold'/);
  assert.match(src, /'bearish_threshold'/);
  assert.match(src, /'neutral_weight'/);
  assert.match(src, /name="top_k"/);
  assert.match(src, /'min_score'/);
  // Preserves PB innovation threshold input & tabular-nums numeric inputs
  assert.match(src, /input\('threshold', '创新阈值（小数）'/);
  assert.match(src, /rsi-m2-num/);
  // UI_STANDARDS guardrails: zero inline svg, zero dangerouslySetInnerHTML, zero native dialogs
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/);
});

test('RSI Phase-2 UI: RsiReproductionCompare renders strategy badges, template param diff strip, sector_weights & factor_breakdown', async () => {
  const src = fs.readFileSync(REPRO_COMPARE_TSX, 'utf8');

  // Template badge, diff strip, sector_weights, factor_breakdown & tooltips
  assert.match(src, /data-rsi-strategy-badge=\{strategy\.id\}/);
  assert.match(src, /data-rsi-param-diff-strip=""/);
  assert.match(src, /data-rsi-sector-weights=""/);
  assert.match(src, /data-rsi-factor-breakdown=""/);
  assert.match(src, /data-tooltip=\{tip\}/);
  // Guardrails
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/);

  const {
    resolveRunStrategyTemplate,
    extractPeriodSectorWeights,
    extractPeriodFactorBreakdown,
    formatFactorScore,
    formatParamValue,
    computeVersionComparisonModel,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  // Verify Phase-2 / Wave-5 strategy template labels align with RSI_STRATEGY_TEMPLATES
  const { RSI_STRATEGY_TEMPLATES } = await importStrippedTs(RSI_MODEL_TS);
  for (const id of [
    'pb_lf_60_inclusive_full',
    'composite_score_timing',
    'sector_rotation_top_k',
    'gf_five_dim_dividend',
  ]) {
    const meta = RSI_STRATEGY_TEMPLATES[id];
    const resolved = resolveRunStrategyTemplate({ id: 'r', variant: 'original', status: 'complete', strategy_template: id });
    assert.equal(resolved.id, id);
    assert.equal(resolved.label, meta.label);
  }

  // Factor score formatting: explicit +, neutral 0.00, -- missing
  assert.equal(formatFactorScore(0.65), '+0.65');
  assert.equal(formatFactorScore(-0.5), '-0.50');
  assert.equal(formatFactorScore(0), '0.00');
  assert.equal(formatFactorScore(null), '--');
  assert.equal(formatParamValue('top_k', 3), 'Top 3');
  assert.equal(formatParamValue('bullish_threshold', 0.6), '+0.60');
  assert.equal(formatParamValue('neutral_weight', 0.4), '40%');

  // Composite score timing multi-version comparison
  const compRuns = [
    {
      id: 'comp-orig',
      variant: 'original',
      status: 'complete',
      strategy_template: 'composite_score_timing',
      parameters: { market: 'H00922.CSI', bullish_threshold: 0.5, bearish_threshold: -0.5, neutral_weight: 0.5 },
      periods: [
        {
          period: '2025-11',
          target_weight: 1.0,
          composite_score: 0.62,
          factor_breakdown: { macro: 0.8, valuation: 0.44 },
        },
        {
          period: '2025-12',
          target_weight: 0.5,
          composite_score: 0.2,
          factor_breakdown: { macro: 0.3, valuation: 0.1 },
        },
      ],
    },
    {
      id: 'comp-innov',
      variant: 'innovation',
      status: 'complete',
      strategy_template: 'composite_score_timing',
      parameters: { market: 'H00922.CSI', bullish_threshold: 0.7, bearish_threshold: -0.5, neutral_weight: 0.4 },
      periods: [
        {
          period: '2025-11',
          target_weight: 0.4,
          composite_score: 0.62,
          factor_breakdown: { macro: 0.8, valuation: 0.44 },
        },
        {
          period: '2025-12',
          target_weight: 0.4,
          composite_score: 0.2,
          factor_breakdown: { macro: 0.3, valuation: 0.1 },
        },
      ],
    },
  ];
  const compModel = computeVersionComparisonModel(compRuns, null);
  assert.equal(compModel.strategyByRunId['comp-orig'].label, '多因子综合择时');
  assert.equal(compModel.hasRichBreakdown, true);
  assert.equal(compModel.firstDivergencePeriod, '2025-11');
  assert.equal(compModel.rows[0].baselineTarget, 1.0);
  assert.equal(compModel.rows[0].deltasByRunId['comp-innov'], -0.6);
  assert.deepEqual(
    compModel.paramDiffsByRunId['comp-innov'].map((d) => d.key),
    ['bullish_threshold', 'neutral_weight'],
  );
  assert.deepEqual(
    extractPeriodFactorBreakdown(compRuns[0].periods[0]).map((f) => f.factor),
    ['macro', 'valuation'],
  );

  // Sector rotation Top-K multi-version comparison
  const sectorRuns = [
    {
      id: 'sec-orig',
      variant: 'original',
      status: 'complete',
      parameters: {
        market: 'SW_L1',
        top_k: 2,
        universe_fields: ['sector_bank', 'sector_coal', 'sector_energy', 'sector_util'],
      },
      periods: [
        {
          period: '2025-12',
          target_weight: 1.0,
          sector_weights: { sector_energy: 0.5, sector_bank: 0.5 },
        },
      ],
    },
    {
      id: 'sec-innov',
      variant: 'innovation',
      status: 'complete',
      parameters: {
        market: 'SW_L1',
        top_k: 3,
        min_score: 0.1,
        universe_fields: ['sector_bank', 'sector_coal', 'sector_energy', 'sector_util'],
      },
      periods: [
        {
          period: '2025-12',
          target_weight: 1.0,
          sector_weights: { sector_bank: 0.3333, sector_energy: 0.3333, sector_coal: 0.3334 },
        },
      ],
    },
  ];
  const sectorModel = computeVersionComparisonModel(sectorRuns, null);
  assert.equal(sectorModel.strategyByRunId['sec-orig'].id, 'sector_rotation_top_k');
  assert.equal(sectorModel.strategyByRunId['sec-orig'].label, '行业轮动 Top-K');
  assert.equal(sectorModel.firstDivergencePeriod, '2025-12');
  assert.ok(sectorModel.rows[0].diffFields.includes('sector_weights'));
  assert.equal(sectorModel.rows[0].actionChanged, true);
  // Tie-break alphabetically when equal weight
  assert.deepEqual(
    extractPeriodSectorWeights(sectorRuns[0].periods[0]).map((s) => s.sector),
    ['sector_bank', 'sector_energy'],
  );

  // PB single-weight fallback: hasRichBreakdown stays false
  const pbRuns = [
    {
      id: 'pb-orig',
      variant: 'original',
      status: 'complete',
      parameters: { market: 'H00922.CSI', threshold: 0.8, window: 60, reduction: 0.2 },
      periods: [{ period: '2024-12', pb: 1.1, percentile: 0.85, triggered: true, target: 0.8 }],
    },
  ];
  const pbModel = computeVersionComparisonModel(pbRuns, null);
  assert.equal(pbModel.strategyByRunId['pb-orig'].id, 'pb_lf_60_inclusive_full');
  assert.equal(pbModel.strategyByRunId['pb-orig'].label, 'PB 分位择时');
  assert.equal(pbModel.hasRichBreakdown, false);
});

test('RSI Phase-2 UI: rsi-workbench-m2m4.css additions are 100% token-clean with tabular-nums right-aligned', () => {
  const css = fs.readFileSync(M2M4_CSS, 'utf8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'Zero bare rgb/rgba colors allowed');
  assert.doesNotMatch(uncommented, /border-radius\s*:\s*50%/, 'Zero decorative circular dots allowed');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value: ${match[0]}`);
  }

  assert.match(uncommented, /\.rsi-template-params\s*\{/);
  assert.match(uncommented, /\.rsi-compare-diff-strip\s*\{/);
  assert.match(uncommented, /\.rsi-period-chip-val\s*\{[^}]*font-family:\s*var\(--font-num\)/);
  assert.match(uncommented, /\.rsi-period-chip-val\s*\{[^}]*font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /\.rsi-period-chip-val\s*\{[^}]*text-align:\s*right/);
});

test('RSI Phase-2 UI: built shell-dist bundles Phase-2 strategy templates and styles', (t) => {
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

  assert.match(bundleJs, /PB 分位择时/);
  assert.match(bundleJs, /多因子综合择时/);
  assert.match(bundleJs, /行业轮动 Top-K/);
  assert.match(bundleJs, /bullish_threshold/);
  assert.match(bundleJs, /sector_weights/);
  assert.match(bundleJs, /factor_breakdown/);
  assert.match(bundleCss, /\.rsi-template-params/);
  assert.match(bundleCss, /\.rsi-compare-diff-strip/);
  assert.match(bundleCss, /\.rsi-period-chip/);
});
