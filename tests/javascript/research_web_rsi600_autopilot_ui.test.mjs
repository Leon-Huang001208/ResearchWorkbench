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
const HUB_TSX = path.join(UI_SRC, 'rsi600/AutopilotResearchHub.tsx');
const HUB_CSS = path.join(UI_SRC, 'styles/rsi600-autopilot.css');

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

test('RSI 600 Autopilot UI: pure helpers format budget, KPIs, tabs, and routes accurately', async () => {
  const {
    AUTOPILOT_TABS,
    TRIGGER_TYPE_OPTIONS,
    HALT_REASON_LABELS,
    formatBudgetCents,
    buildAutopilotKpis,
    normalizeOverviewPayload,
    mandateDetailPath,
    mandateAdvancePath,
    mandateIcReviewPath,
    mandateDecisionPath,
  } = await loadPureHelpers(HUB_TSX, 'AutopilotResearchHub');

  assert.deepEqual(
    AUTOPILOT_TABS.map((t) => [t.key, t.label]),
    [
      ['mandates', '自主课题'],
      ['team', '研究员团队'],
      ['ic', '投委会审议'],
      ['budget', '预算与权限'],
    ],
  );

  assert.deepEqual(
    TRIGGER_TYPE_OPTIONS.map((t) => t.value),
    ['command', 'data_event', 'long_term_goal', 'autonomous_scan'],
  );

  assert.equal(formatBudgetCents(50000, 'CNY'), '¥500.00');
  assert.equal(formatBudgetCents(1250, 'USD'), '$12.50');
  assert.equal(formatBudgetCents(null), '--');
  assert.equal(formatBudgetCents(Number.NaN), '--');

  assert.equal(
    mandateDetailPath('mnd/a b'),
    '/api/research/rsi-autopilot/mandates/mnd%2Fa%20b',
  );
  assert.equal(
    mandateAdvancePath('mnd_1'),
    '/api/research/rsi-autopilot/mandates/mnd_1/advance',
  );
  assert.equal(
    mandateIcReviewPath('mnd_1'),
    '/api/research/rsi-autopilot/mandates/mnd_1/ic-review',
  );
  assert.equal(
    mandateDecisionPath('mnd_1'),
    '/api/research/rsi-autopilot/mandates/mnd_1/decision',
  );
  assert.ok(HALT_REASON_LABELS.final_promotion_gate.includes('M7'));

  const empty = normalizeOverviewPayload({});
  const emptyKpis = buildAutopilotKpis(empty);
  assert.deepEqual(
    emptyKpis.map((k) => k.label),
    ['活跃课题', '待我决定', '月度预算余量', '急停状态'],
  );
  assert.equal(emptyKpis[0].value, '0');
  assert.equal(emptyKpis[3].value, '运行正常');

  const paused = normalizeOverviewPayload({
    mandates: [{ mandate_id: 'mnd_1' }],
    kill_switch: {
      global: { paused: true, reason: '风控急停' },
      effective_paused: true,
      blocking_reason: '风控急停',
    },
    kpis: {
      active_mandates: 1,
      pending_decisions_count: 1,
      monthly_remaining_cents: 42000,
      monthly_limit_cents: 50000,
      currency: 'CNY',
      kill_switch_active: true,
    },
  });
  const pausedKpis = buildAutopilotKpis(paused);
  assert.equal(pausedKpis[1].value, '1');
  assert.equal(pausedKpis[1].tone, 'warning');
  assert.equal(pausedKpis[2].value, '¥420.00');
  assert.equal(pausedKpis[3].value, '已急停');
  assert.equal(pausedKpis[3].tone, 'danger');
});

test('RSI 600 Autopilot CSS: strict V3 ultra-minimalist zero token debt, zero pills, dual reduced-motion', () => {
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

  // Dual reduced-motion guardrails
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});

test('RSI 600 Autopilot TSX: exports, V3 anti-pattern guardrails, and interactive controls', () => {
  const tsx = fs.readFileSync(HUB_TSX, 'utf8');

  // Both named and default export for React.lazy
  assert.match(tsx, /export\s+function\s+AutopilotResearchHub\s*\(/);
  assert.match(tsx, /export\s+default\s+AutopilotResearchHub\s*;/);

  // Strict UI anti-patterns absent
  assert.equal(tsx.includes('GlassCard'), false, 'Must not use boxy GlassCard');
  assert.equal(tsx.includes('innerHTML'), false, 'Must not use innerHTML');
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false, 'Must not use dangerouslySetInnerHTML');
  assert.equal(/<svg[\s>]/.test(tsx), false, 'Must use ShellIcon instead of inline <svg>');

  // Key API paths & UI controls
  assert.ok(tsx.includes('/api/research/rsi-autopilot'));
  assert.ok(tsx.includes('发起自主研究'));
  assert.ok(tsx.includes('全局急停'));
  assert.ok(tsx.includes('恢复运行'));
  assert.ok(tsx.includes('自主推进'));
  assert.ok(tsx.includes('红队最强反证'));
  assert.ok(tsx.includes('投委会少数意见'));
  assert.ok(tsx.includes('批准'));
  assert.ok(tsx.includes('暂缓'));
  assert.ok(tsx.includes('退回补证'));
  assert.ok(tsx.includes('拒绝'));
});
