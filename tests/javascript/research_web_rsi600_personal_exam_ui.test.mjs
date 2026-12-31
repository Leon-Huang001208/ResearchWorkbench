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
const HUB_TSX = path.join(UI_SRC, 'rsi600/PersonalExamHub.tsx');
const HUB_CSS = path.join(UI_SRC, 'styles/rsi600-personal-exam.css');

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

test('RSI-600 PersonalExamHub UI: pure helpers format honestly and compute KPIs & verdicts', async () => {
  const {
    PERSONAL_EXAM_TABS,
    HANDBOOK_LAYER_LABELS,
    MEMORY_STATUS_LABELS,
    DRY_RUN_STAGE_LABELS,
    formatCountMetric,
    formatAccuracyPct,
    formatUsdMetric,
    memoryActionPath,
    examExposePath,
    templateDryRunPath,
    normalizeOverviewPayload,
    buildPersonalExamKpis,
    summarizeBlindRunVerdict,
    parseJsonObjectInput,
  } = await loadPureHelpers(HUB_TSX, 'PersonalExamHub');

  assert.deepEqual(
    PERSONAL_EXAM_TABS.map((t) => [t.key, t.label]),
    [
      ['handbook', '个人投资手册'],
      ['exams', 'AI 独立盲评考场'],
      ['memory', '可撤销长期记忆'],
      ['templates', '个人流程模板'],
    ],
  );

  assert.equal(HANDBOOK_LAYER_LABELS.hard_red_line, '硬红线');
  assert.equal(MEMORY_STATUS_LABELS.pending_user_confirm, '待用户确认');
  assert.equal(DRY_RUN_STAGE_LABELS.schema_dependency_check, '1. Schema 与依赖校验');

  assert.equal(formatCountMetric(null), '--');
  assert.equal(formatCountMetric(1200), '1,200');
  assert.equal(formatAccuracyPct(null), '--');
  assert.equal(formatAccuracyPct(0.875), '87.5%');
  assert.equal(formatUsdMetric(0.0125), '$0.0125');
  assert.equal(formatUsdMetric(undefined), '--');

  assert.equal(
    memoryActionPath('mem/1 2', 'revoke'),
    '/api/research/rsi-personal/memory/mem%2F1%202/revoke',
  );
  assert.equal(
    examExposePath('exq_01'),
    '/api/research/rsi-personal/exams/questions/exq_01/mark-exposed',
  );
  assert.equal(
    templateDryRunPath('wft_01'),
    '/api/research/rsi-personal/templates/wft_01/dry-run',
  );

  const overview = normalizeOverviewPayload({
    kpis: {
      hard_red_line_count: 3,
      confirmed_memory_count: 7,
      independent_unseen_unexposed: 18,
      workflow_template_count: 4,
    },
    handbook: { total_active_rules: 9, blocked_evaluation_count: 2 },
    memory: { pending_count: 5, revocation_required_derivations: 3 },
    exams: { exposed_retired_count: 4, blocked_runs_count: 1 },
    templates: { passed_dry_runs: 6, total_dry_runs: 8 },
  });
  const kpis = buildPersonalExamKpis(overview);
  assert.deepEqual(
    kpis.map((k) => [k.label, k.value]),
    [
      ['手册硬红线', '3'],
      ['已确认记忆', '7'],
      ['独立盲评新题', '18'],
      ['个人流程模板', '4'],
    ],
  );
  assert.match(kpis[1].sub, /衍生撤销 3/);
  assert.match(kpis[2].sub, /已暴露剔除 4/);

  const blockedVerdict = summarizeBlindRunVerdict({
    promotion_blocked: true,
    critical_regressions: [{ question_id: 'exq_1', title: 'FCF', candidate_first_error_field: 'fcf' }],
  });
  assert.equal(blockedVerdict.tone, 'danger');
  assert.match(blockedVerdict.label, /严重回退 1/);

  const passVerdict = summarizeBlindRunVerdict({
    promotion_blocked: false,
    critical_regressions: [],
  });
  assert.equal(passVerdict.tone, 'success');

  assert.deepEqual(parseJsonObjectInput('{"leverage_ratio": 0.72}'), {
    ok: true,
    value: { leverage_ratio: 0.72 },
  });
  assert.equal(parseJsonObjectInput('[1, 2]').ok, false);
  assert.equal(parseJsonObjectInput('{bad').ok, false);
});

test('RSI-600 PersonalExamHub CSS: strict V3 zero token debt, zero pills, dual reduced-motion', () => {
  const css = fs.readFileSync(HUB_CSS, 'utf8');
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare px > 3px
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [];
  for (const match of stripped.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!allowedPx.has(match[0])) barePx.push(match[0]);
  }
  assert.deepEqual(barePx, [], `Disallowed bare px values found: ${barePx.join(', ')}`);

  // Zero bare hex or rgb/rgba color literals
  const hexColors = stripped.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
  assert.deepEqual(hexColors, [], `Disallowed bare hex colors found: ${hexColors.join(', ')}`);
  assert.equal(/\brgba?\s*\(/.test(stripped), false, 'Disallowed bare rgb/rgba literal found');

  // Zero pills / capsules
  assert.equal(/999px/.test(stripped), false, 'Disallowed 999px pill radius found');
  assert.equal(/--radius-pill/.test(stripped), false, 'Disallowed --radius-pill found');

  // Tabular numerals & dual reduced-motion support
  assert.match(css, /tabular-nums/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});

test('RSI-600 PersonalExamHub TSX: exports, V3 anti-patterns absent, and API contract', () => {
  const tsx = fs.readFileSync(HUB_TSX, 'utf8');

  // Dual exports for React.lazy compatibility
  assert.match(tsx, /export function PersonalExamHub\(/);
  assert.match(tsx, /export default PersonalExamHub;/);

  // Strict UI anti-patterns absent
  assert.equal(tsx.includes('GlassCard'), false, 'Must not use GlassCard');
  assert.equal(tsx.includes('innerHTML'), false, 'Must not use innerHTML');
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false, 'Must not use dangerouslySetInnerHTML');
  assert.equal(/<svg[\s>]/.test(tsx), false, 'Must use ShellIcon instead of inline <svg>');

  // API endpoints contract
  assert.ok(tsx.includes('/api/research/rsi-personal'));
  assert.ok(tsx.includes('/handbook/rules'));
  assert.ok(tsx.includes('/handbook/evaluate'));
  assert.ok(tsx.includes('/exams/questions'));
  assert.ok(tsx.includes('/exams/blind-eval'));
  assert.ok(tsx.includes('/mark-exposed'));
  assert.ok(tsx.includes('/dry-run'));

  // Key UI sections & labels
  for (const label of [
    '手册硬红线',
    '已确认记忆',
    '独立盲评新题',
    '个人流程模板',
    '个人投资手册',
    'AI 独立盲评考场',
    '可撤销长期记忆',
    '个人流程模板',
    '硬红线阻断',
    '已剔除暴露题',
    '3 阶段 Dry-Run 诊断视图',
  ]) {
    assert.ok(tsx.includes(label), `Missing expected UI copy: ${label}`);
  }
});
