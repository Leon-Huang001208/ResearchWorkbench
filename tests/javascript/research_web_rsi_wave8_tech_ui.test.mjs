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

const RSI_MODEL_TS = path.join(UI_SRC, 'rsi-model.ts');
const RSI_FIELDS_TSX = path.join(UI_SRC, 'RsiFields.tsx');

async function importStrippedTs(tsPath) {
  const tsCode = fs.readFileSync(tsPath, 'utf8');
  const jsCode = stripTypeScriptTypes(tsCode);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

test('Wave 8 Tech UI: rsi-model exports technical_indicator_timing with zero runtime imports & full payload serialization', async () => {
  const modelSrc = fs.readFileSync(RSI_MODEL_TS, 'utf8');
  const importLines = modelSrc.match(/^\s*import\s+.+$/gm) || [];
  for (const line of importLines) {
    assert.match(line, /^\s*import\s+type\s+/, `rsi-model.ts must only use type-only imports, found: ${line}`);
  }

  const {
    RSI_STRATEGY_TEMPLATES,
    TECH_INDICATOR_OPTIONS,
    TECH_SIGNAL_MODE_OPTIONS,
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
  assert.equal(RSI_STRATEGY_TEMPLATES.technical_indicator_timing.label, '经典技术指标择时');
  assert.equal(isStrategyTemplateId('technical_indicator_timing'), true);
  assert.equal(getStrategyTemplateMeta('technical_indicator_timing')?.label, '经典技术指标择时');

  assert.deepEqual(
    TECH_INDICATOR_OPTIONS.map((o) => [o.id, o.label]),
    [
      ['mfi_14', 'MFI(14) 资金流量'],
      ['rsi_14', 'RSI(14) 相对强弱'],
      ['macd_hist', 'MACD 柱状线'],
      ['ma_spread', '双均线偏离'],
    ],
  );
  assert.deepEqual(
    TECH_SIGNAL_MODE_OPTIONS.map((o) => o.id),
    ['threshold', 'sign'],
  );

  // 1. M2 manual data_rule extract: technical_indicator_timing full params
  const techExtractForm = new FormData();
  techExtractForm.set('method', 'manual');
  techExtractForm.set('manual_op', 'add');
  techExtractForm.set('kind', 'rule');
  techExtractForm.set('page', '8');
  techExtractForm.set('locator', '技术指标择时');
  techExtractForm.set('quote', 'MFI(14) 低于等于 20 下期空仓，其余时间满仓');
  techExtractForm.set('rule', '经典技术指标择时');
  techExtractForm.set('key', 'yes');
  techExtractForm.set('strategy', 'technical_indicator_timing');
  techExtractForm.set('indicator', 'mfi_14');
  techExtractForm.set('signal_mode', 'threshold');
  techExtractForm.set('lower_threshold', '20');
  techExtractForm.set('upper_threshold', '80');
  techExtractForm.set('bullish_weight', '1');
  techExtractForm.set('neutral_weight', '1');
  techExtractForm.set('bearish_weight', '0');
  techExtractForm.set('fields', 'mfi_14');
  techExtractForm.set('market', 'H00922.CSI');
  techExtractForm.set('months', '60');
  techExtractForm.set('end_month', '2026-10');
  const extractPayload = payloadFor('extract', techExtractForm, []);
  assert.equal(extractPayload.items[0].data_rule.strategy, 'technical_indicator_timing');
  assert.deepEqual(extractPayload.items[0].data_rule.strategy_params, {
    indicator: 'mfi_14',
    signal_mode: 'threshold',
    lower_threshold: 20,
    upper_threshold: 80,
    bullish_weight: 1,
    neutral_weight: 1,
    bearish_weight: 0,
  });

  // 2. M2 manual data_rule extract: MACD sign mode with only indicator specified
  const macdExtractForm = new FormData();
  macdExtractForm.set('method', 'manual');
  macdExtractForm.set('manual_op', 'add');
  macdExtractForm.set('kind', 'rule');
  macdExtractForm.set('page', '12');
  macdExtractForm.set('locator', 'MACD 柱状线');
  macdExtractForm.set('quote', 'MACD 柱状线大于 0 看多满仓，否则空仓');
  macdExtractForm.set('rule', 'MACD 择时');
  macdExtractForm.set('key', 'yes');
  macdExtractForm.set('strategy', 'technical_indicator_timing');
  macdExtractForm.set('indicator', 'macd_hist');
  macdExtractForm.set('signal_mode', '');
  macdExtractForm.set('lower_threshold', '');
  macdExtractForm.set('upper_threshold', '');
  macdExtractForm.set('fields', 'macd_hist');
  macdExtractForm.set('market', '000300.SH');
  macdExtractForm.set('months', '36');
  macdExtractForm.set('end_month', '2026-10');
  const macdPayload = payloadFor('extract', macdExtractForm, []);
  assert.deepEqual(macdPayload.items[0].data_rule.strategy_params, { indicator: 'macd_hist' });

  // 3. M3 reproduce: original / migration / single-param innovation overrides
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

  const techOrig = payloadFor(
    'reproduce',
    makeReproForm({ variant: 'original', strategy_template: 'technical_indicator_timing' }),
    [],
  );
  assert.deepEqual(techOrig.parameters, {});

  const techMig = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'migration',
      strategy_template: 'technical_indicator_timing',
      market: 'HSSCSOY',
    }),
    [],
  );
  assert.deepEqual(techMig.parameters, { market: 'HSSCSOY' });

  const techInnovLower = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'technical_indicator_timing',
      lower_threshold: '25',
      upper_threshold: '',
      neutral_weight: '',
      bearish_weight: '',
    }),
    [],
  );
  assert.deepEqual(techInnovLower.parameters, { lower_threshold: 25 });

  const techInnovBear = payloadFor(
    'reproduce',
    makeReproForm({
      variant: 'innovation',
      strategy_template: 'technical_indicator_timing',
      bearish_weight: '0.2',
    }),
    [],
  );
  assert.deepEqual(techInnovBear.parameters, { bearish_weight: 0.2 });
});

test('Wave 8 Tech UI: RsiFields renders indicator selector, threshold/weight fields & satisfies UI_STANDARDS', () => {
  const src = fs.readFileSync(RSI_FIELDS_TSX, 'utf8');

  assert.match(src, /TECH_INDICATOR_OPTIONS/);
  assert.match(src, /TECH_SIGNAL_MODE_OPTIONS/);
  assert.match(src, /data-rsi-template-params="technical_indicator_timing"/);
  assert.match(src, /data-rsi-tech-indicator=""/);
  assert.match(src, /data-rsi-tech-signal-mode=""/);
  assert.match(src, /name="indicator"/);
  assert.match(src, /name="signal_mode"/);
  assert.match(src, /name="lower_threshold"/);
  assert.match(src, /name="upper_threshold"/);
  assert.match(src, /name="bullish_weight"/);
  assert.match(src, /name="neutral_weight"/);
  assert.match(src, /name="bearish_weight"/);
  assert.match(src, /if \(template === 'technical_indicator_timing'\)/);

  // UI_STANDARDS guardrails
  assert.match(src, /rsi-m2-num/);
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/);
  assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/);
  assert.doesNotMatch(src, /\brgba?\s*\(/i);

  // Verify TechIndicatorParamsFields calls useState unconditionally before return
  const fnStart = src.indexOf('function TechIndicatorParamsFields(');
  assert.ok(fnStart > 0, 'TechIndicatorParamsFields must exist');
  const fnBody = src.slice(fnStart, src.indexOf('function StrategyTemplateParamsFields(', fnStart));
  const firstReturn = fnBody.indexOf('return <');
  const hookMatches = [...fnBody.matchAll(/\buse[A-Z]\w*\s*(?:<[^>]+>)?\s*\(/g)];
  assert.ok(hookMatches.length > 0, 'TechIndicatorParamsFields should invoke hooks');
  const lastHook = hookMatches.at(-1).index;
  assert.ok(lastHook < firstReturn, 'All hooks must appear before any return');
});

test('Wave 8 Tech UI: built shell-dist bundles technical_indicator_timing & all 4 indicator labels', (t) => {
  if (!fs.existsSync(SHELL_DIST_JS)) {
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
  assert.match(bundleJs, /technical_indicator_timing/);
  assert.match(bundleJs, /经典技术指标择时/);
  assert.match(bundleJs, /MFI\(14\) 资金流量/);
  assert.match(bundleJs, /RSI\(14\) 相对强弱/);
  assert.match(bundleJs, /MACD 柱状线/);
  assert.match(bundleJs, /双均线偏离/);
  assert.match(bundleJs, /lower_threshold/);
  assert.match(bundleJs, /upper_threshold/);
  assert.match(bundleJs, /bearish_weight/);
});
