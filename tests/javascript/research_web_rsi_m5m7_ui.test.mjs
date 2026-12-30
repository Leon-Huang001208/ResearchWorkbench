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

const BACKTEST_TSX = path.join(UI_SRC, 'rsi/RsiBacktestPanel.tsx');
const SIM_TSX = path.join(UI_SRC, 'rsi/RsiSimulationCockpit.tsx');
const IMPROVE_TSX = path.join(UI_SRC, 'rsi/RsiImprovementCard.tsx');
const M5M7_CSS = path.join(UI_SRC, 'styles/rsi-workbench-m5m7.css');
const RSI_MODEL_TS = path.join(UI_SRC, 'rsi-model.ts');

async function importStrippedModule(tsSource) {
  const jsCode = stripTypeScriptTypes(tsSource);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

async function loadPureHelpersFromTsx(filePath, componentMarker, extraPreamble = '') {
  const raw = fs.readFileSync(filePath, 'utf-8');
  const cut = raw.indexOf(componentMarker);
  assert.ok(cut > 0, `Could not locate component marker ${componentMarker} in ${filePath}`);
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  return importStrippedModule(`${extraPreamble}\n${headerless}`);
}

test('RSI M5-M7 CSS strictly satisfies UI_STANDARDS token & hairline guardrails', () => {
  const css = fs.readFileSync(M5M7_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in rsi-workbench-m5m7.css`);
  }

  assert.match(uncommented, /font-family:\s*var\(--font-num\)/);
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /text-align:\s*right/);
  assert.match(uncommented, /1px solid var\(--line\)/);

  // --accent must only appear on persistent progress fill (never transient buttons)
  const accentBlocks = [...uncommented.matchAll(/([^{}]+)\{([^{}]*--accent[^{}]*)\}/g)];
  assert.ok(accentBlocks.length >= 1, 'Expected --accent usage on progress fill');
  for (const [, selector] of accentBlocks) {
    assert.match(selector, /progress-fill/, `Unexpected --accent usage on selector: ${selector.trim()}`);
  }
});

test('RSI M5-M7 TSX components enforce zero inline svg, zero dangerouslySetInnerHTML, ShellIcon & data-tooltip', () => {
  for (const file of [BACKTEST_TSX, SIM_TSX, IMPROVE_TSX]) {
    const src = fs.readFileSync(file, 'utf-8');
    const name = path.basename(file);
    assert.doesNotMatch(src, /<svg\b/i, `${name} must not render inline <svg>`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name} must not use dangerouslySetInnerHTML`);
    assert.match(src, /import\s+\{\s*ShellIcon\s*\}\s+from\s+'\.\.\/icons'/, `${name} must import ShellIcon`);
    assert.match(src, /import\s+'\.\.\/styles\/rsi-workbench-m5m7\.css'/, `${name} must import m5m7 CSS`);
    assert.match(src, /data-tooltip=/, `${name} must attach data-tooltip to truncated non-interactive text`);
  }
});

test('RSI M5 RsiBacktestPanel: formatting (+ prefix, -- missing), 6-factor attribution, unfilled reasons & API contract', async () => {
  const src = fs.readFileSync(BACKTEST_TSX, 'utf-8');
  assert.match(src, /\/rsi\/backtest\/vehicles/);
  assert.match(src, /\/rsi\/backtest\/plan/);
  assert.match(src, /生成回测方案/);
  assert.match(src, /执行账户回测/);
  assert.match(src, /data-rsi-pit-unavailable=""/);
  assert.match(src, /data-rsi-m5-manual-fallback=""/);
  assert.match(src, /<details\b/);
  assert.match(src, /data-rsi-m5-gaps=""/);
  // Every plan parameter onChange handler must invalidate stale plan via setPlan(null)
  const setPlanClears = [...src.matchAll(/setPlan\(null\)/g)].length;
  assert.ok(
    setPlanClears >= 9,
    `Expected all 9 plan inputs to call setPlan(null) on change, found ${setPlanClears}`,
  );

  const mod = await loadPureHelpersFromTsx(BACKTEST_TSX, 'export function RsiBacktestPanel(');

  // Explicit + prefix on positive deltas, - on negative, -- on missing
  assert.equal(mod.formatSignedDelta(12.345, 2), '+12.35');
  assert.equal(mod.formatSignedDelta(-4.5, 2), '-4.50');
  assert.equal(mod.formatSignedDelta(0, 2), '0.00');
  assert.equal(mod.formatSignedDelta(null, 2), '--');
  assert.equal(mod.formatSignedDelta(undefined, 2), '--');
  assert.equal(mod.formatSignedDelta(Number.NaN, 2), '--');
  assert.equal(mod.formatSignedDelta(Number.POSITIVE_INFINITY, 2), '--');

  assert.equal(mod.formatNumber(102500.5, 2), '102,500.50');
  assert.equal(mod.formatNumber(null, 2), '--');

  assert.equal(mod.formatReturnPct(115000, 100000), '+15.00%');
  assert.equal(mod.formatReturnPct(95000, 100000), '-5.00%');
  assert.equal(mod.formatReturnPct(null, 100000), '--');
  assert.equal(mod.formatReturnPct(100000, 0), '--');

  // 6-factor attribution extraction
  const preview = {
    theory: { nav: 112000, index_nav: 110000 },
    vehicle: { symbol: '510880.SH', nav: 111200 },
    account: { id: 'paper-etf', cash: 100000, nav: 110850 },
    ledger: {
      cash: 12000,
      positions: { '510880.SH': 30000 },
      fees: 185.5,
      dividends: 620,
      fx: 1,
      fx_pnl: 0,
      nav: 110850,
    },
    differences: {
      tracking: 1200,
      exposure: -2000,
      execution_and_cash: -100,
      slippage: -64.5,
      fees: -185.5,
      account_vs_theory: -1150,
    },
    entries: [
      { event: { date: '2025-02-05', kind: 'fill' }, reason: '' },
      { event: { date: '2025-03-03', kind: 'fill' }, reason: '停牌或状态未知' },
      { event: { date: '2025-04-01', kind: 'fill' }, reason: '涨跌停限制' },
    ],
    gaps: [
      {
        completed: '已重放账户流水',
        blocked: '缺少指数全收益',
        impact: '无法核算跟踪差额',
        resume: '补齐同期指数收益',
      },
    ],
  };

  const rows = mod.extractSixFactorAttribution(preview, 100000);
  assert.deepEqual(
    rows.map((r) => r.key),
    ['cash', 'position', 'fees', 'dividends', 'fx', 'nav'],
  );
  assert.equal(rows.find((r) => r.key === 'cash').value, 12000);
  assert.equal(rows.find((r) => r.key === 'position').value, 30000);
  assert.equal(rows.find((r) => r.key === 'fees').delta, -185.5);
  assert.equal(rows.find((r) => r.key === 'dividends').value, 620);
  assert.equal(rows.find((r) => r.key === 'fx').value, 1);
  assert.equal(rows.find((r) => r.key === 'nav').delta, -1150);

  // Missing ledger yields null values (which render as --)
  const emptyRows = mod.extractSixFactorAttribution({}, null);
  assert.equal(emptyRows.length, 6);
  for (const row of emptyRows) {
    assert.equal(row.value, null);
  }

  // Unfilled/suspended extraction
  const unfilled = mod.extractUnfilledReasons(preview.entries);
  assert.equal(unfilled.length, 2);
  assert.equal(unfilled[0].reason, '停牌或状态未知');
  assert.equal(unfilled[1].reason, '涨跌停限制');
});

test('RSI M6 RsiSimulationCockpit: 4-condition freeze checklist, stop/reconcile/credential banners & sample guard', async () => {
  const src = fs.readFileSync(SIM_TSX, 'utf-8');
  assert.match(src, /data-rsi-m6-stop-banner=""/);
  assert.match(src, /data-rsi-m6-credential-banner=""/);
  assert.match(src, /data-rsi-m6-reconcile-banner=""/);
  assert.match(src, /data-rsi-m6-approval-separation=""/);
  assert.match(src, /ShellIcon[\s\S]*checkCircle[\s\S]*warning/);
  // Missing reconciliation days must use semantic danger token (never market direction rsi-num-pos)
  assert.match(src, /missingReconciliationDays[\s\S]*rsi-num-danger/);
  assert.doesNotMatch(src, /rsi-num-pos/);

  const rsiModelCode = stripTypeScriptTypes(fs.readFileSync(RSI_MODEL_TS, 'utf-8'));
  const rsiModelUrl = `data:text/javascript;base64,${Buffer.from(rsiModelCode, 'utf-8').toString('base64')}`;
  const mod = await loadPureHelpersFromTsx(
    SIM_TSX,
    'export function RsiSimulationCockpit(',
    `import { simulationRuns, usableEntries } from ${JSON.stringify(rsiModelUrl)};`,
  );

  // 1. Empty snapshot -> all 4 conditions unsatisfied
  const emptySnap = {
    mode: 'real',
    revision: 1,
    draft_id: 'draft-1',
    records: [],
    allowed_actions: ['freeze'],
    gaps: [],
  };
  const emptyChecks = mod.buildFreezeChecklist(emptySnap);
  assert.deepEqual(
    emptyChecks.map((c) => c.label),
    ['观察时长', '必经事件', '风险限额', '批准版本'],
  );
  assert.ok(emptyChecks.every((c) => c.satisfied === false));

  // 2. Sample run with sample_complete: true MUST NOT report observationComplete: true
  const futureExpiry = '2099-12-31T00:00:00Z';
  const sampleSnap = {
    mode: 'sample',
    revision: 8,
    draft_id: 'draft-sample',
    allowed_actions: [],
    gaps: [],
    records: [
      {
        id: 'frz-1',
        action: 'freeze',
        mode: 'sample',
        created_at: '2026-01-01T00:00:00Z',
        actor: 'u1',
        inputs: [],
        result: {
          status: 'complete',
          gaps: [],
          duration: 30,
          required_events: ['signal', 'order', 'fill', 'settle'],
          limits: { max_order_value: 50000 },
          version: 'rep-1',
          account: 'paper1',
        },
      },
      {
        id: 'apr-1',
        action: 'approve',
        mode: 'sample',
        created_at: '2026-01-01T01:00:00Z',
        actor: 'u1',
        inputs: ['frz-1'],
        result: {
          status: 'complete',
          gaps: [],
          decision: 'approve',
          state: 'approved',
          expires_at: futureExpiry,
          version: 'rep-1',
          account: 'paper1',
        },
      },
      {
        id: 'start-1',
        action: 'start',
        mode: 'sample',
        created_at: '2026-01-02T00:00:00Z',
        actor: 'u1',
        inputs: ['apr-1'],
        result: {
          status: 'complete',
          gaps: [],
          state: 'running',
          account: 'paper1',
          version: 'rep-1',
          duration: 30,
          elapsed_days: 31,
          required_events: ['signal', 'order', 'fill', 'settle'],
          missing_events: [],
          missing_periods: [],
          missing_days: 0,
          limits: { max_order_value: 50000 },
          started_at: '2026-01-02T00:00:00Z',
          expires_at: futureExpiry,
          reconciled: true,
          pending: [],
          observation_complete: false,
          sample_complete: true,
        },
      },
      {
        id: 'ev-sig',
        action: 'event',
        mode: 'sample',
        created_at: '2026-01-03T00:00:00Z',
        actor: 'u1',
        inputs: ['start-1'],
        result: {
          status: 'complete',
          gaps: [],
          start_id: 'start-1',
          state: 'running',
          account: 'paper1',
          version: 'rep-1',
          duration: 30,
          elapsed_days: 31,
          required_events: ['signal', 'order', 'fill', 'settle'],
          missing_events: [],
          missing_periods: [],
          missing_days: 0,
          limits: { max_order_value: 50000 },
          started_at: '2026-01-02T00:00:00Z',
          expires_at: futureExpiry,
          reconciled: true,
          pending: [],
          observation_complete: false,
          sample_complete: true,
          event: { kind: 'signal' },
          signal: { id: 'sig-1', observation_month: '2026-01', period: '2025-12', target: 0.8, used: false },
        },
      },
    ],
  };

  const sampleChecks = mod.buildFreezeChecklist(sampleSnap);
  assert.ok(sampleChecks.every((c) => c.satisfied === true), 'All 4 freeze conditions should be satisfied');

  const sampleTimelines = mod.extractSimulationTimelines(sampleSnap);
  assert.equal(sampleTimelines.length, 1);
  assert.equal(sampleTimelines[0].isSample, true);
  assert.equal(sampleTimelines[0].sampleComplete, true);
  assert.equal(sampleTimelines[0].observationComplete, false, 'Sample runs must never count as real observation');
  assert.equal(sampleTimelines[0].months[0].observationMonth, '2026-01');
  assert.equal(sampleTimelines[0].months[0].strategyMonth, '2025-12');
  assert.equal(sampleTimelines[0].months[0].stages[0].state, 'done');

  // 3. Real run with credential interruption & reconcile mismatch
  const realSnap = {
    mode: 'real',
    revision: 5,
    draft_id: 'draft-real',
    allowed_actions: [],
    gaps: [],
    records: [
      {
        id: 'start-r1',
        action: 'start',
        mode: 'real',
        created_at: '2026-02-01T00:00:00Z',
        actor: 'u1',
        inputs: [],
        result: {
          status: 'complete',
          gaps: [],
          state: 'running',
          account: 'real-acct',
          version: 'rep-2',
          duration: 60,
          elapsed_days: 15,
          required_events: ['signal', 'order', 'fill', 'settle'],
          missing_events: ['settle'],
          missing_periods: ['2026-01'],
          missing_days: 4,
          limits: { max_order_value: 20000 },
          started_at: '2026-02-01T00:00:00Z',
          expires_at: futureExpiry,
          reconciled: false,
          pending: ['ord-1'],
        },
      },
      {
        id: 'ev-cred-fail',
        action: 'event',
        mode: 'real',
        created_at: '2026-02-10T00:00:00Z',
        actor: 'u1',
        inputs: ['start-r1'],
        result: {
          status: 'blocked',
          gaps: [
            {
              completed: '已检查账户资料来源',
              blocked: '2026-02-10T00:00:00+00:00 账户凭据缺失，连续观察中断',
              impact: '本次运行不能通过观察或晋升',
              resume: '恢复服务端账户核验',
            },
          ],
          start_id: 'start-r1',
          state: 'paused',
          account: 'real-acct',
          version: 'rep-2',
          duration: 60,
          elapsed_days: 15,
          required_events: ['signal', 'order', 'fill', 'settle'],
          missing_events: ['settle'],
          missing_periods: ['2026-01'],
          missing_days: 4,
          limits: { max_order_value: 20000 },
          started_at: '2026-02-01T00:00:00Z',
          expires_at: futureExpiry,
          reconciled: false,
          pending: ['ord-1'],
          differences: { cash: { expected: 10000, actual: 9900 } },
        },
      },
    ],
  };

  const realTimelines = mod.extractSimulationTimelines(realSnap);
  assert.equal(realTimelines[0].credentialInterrupted, true);
  assert.equal(realTimelines[0].reconcileMismatch, true);
  assert.deepEqual(realTimelines[0].missingPeriods, ['2026-01']);
  assert.equal(realTimelines[0].missingReconciliationDays, 4);
  assert.equal(realTimelines[0].observationComplete, false);
});

test('RSI M7 RsiImprovementCard: activated:false guardrail, single-factor diff & counterfactual isolation', async () => {
  const src = fs.readFileSync(IMPROVE_TSX, 'utf-8');
  assert.match(src, /activated:\s*false/);
  assert.match(src, /data-rsi-m7-guardrail=""/);
  assert.match(src, /data-rsi-m7-counterfactual=""/);
  assert.match(src, /data-rsi-m7-invalidated=""/);

  const mod = await loadPureHelpersFromTsx(IMPROVE_TSX, 'export function RsiImprovementCard(');

  const improveRec = {
    id: 'imp-1',
    action: 'improve',
    mode: 'real',
    created_at: '2026-05-01T00:00:00Z',
    actor: 'u1',
    inputs: ['start-1'],
    result: {
      status: 'complete',
      gaps: [],
      decision: 'adopt',
      activated: false,
      requires_revalidation: true,
      reason: '降低高估区误触发频率',
      control: {
        baseline_id: 'rep-base',
        candidate_id: 'rep-cand',
        factor: 'threshold',
        before: 0.8,
        after: 0.85,
        paired: 60,
        differences: [
          { period: '2024-09', before: 0.8, after: 1.0 },
          { period: '2024-10', before: 0.8, after: 1.0 },
        ],
      },
      deviation: [
        {
          record_id: 'ev-fill-1',
          period: '2026-03',
          cause: '税费、滑点',
          costs: { 税费: '12.5', 成交价差: '5.0', 汇率变化: '0', 滑点: '8.25' },
          cash_difference: '-25.75',
        },
      ],
      cost: { fees: 12.5, slippage: '8.25' },
      failures: [],
    },
  };

  const imp = mod.buildImprovementSummary(improveRec);
  assert.equal(imp.activated, false, 'M7 must enforce activated: false guardrail');
  assert.equal(imp.requiresRevalidation, true);
  assert.equal(imp.factor, 'threshold');
  assert.equal(imp.beforeValue, 0.8);
  assert.equal(imp.afterValue, 0.85);
  assert.ok(Math.abs(imp.factorDelta - 0.05) < 1e-9);
  assert.equal(imp.deviations.length, 1);
  assert.equal(imp.deviations[0].taxAndFees, 12.5);
  assert.equal(imp.deviations[0].slippage, 8.25);
  assert.equal(imp.deviations[0].cashDifference, -25.75);
  assert.equal(imp.periodDiffs.length, 2);
  assert.ok(Math.abs(imp.periodDiffs[0].delta - 0.2) < 1e-9);

  const correctRec = {
    id: 'cor-1',
    action: 'correct',
    mode: 'real',
    created_at: '2026-05-02T00:00:00Z',
    actor: 'u1',
    inputs: ['cov-1'],
    result: {
      status: 'complete',
      gaps: [],
      record_id: 'cov-1',
      original_at: '2026-01-01T00:00:00Z',
      corrected_at: '2026-05-02T00:00:00Z',
      affected: ['rep-1', 'rev-1', 'dec-1'],
      first_difference: { field: 'pb', period: '2024-06', before: 0.78, after: 0.82 },
      replays: [
        {
          run_id: 'rep-1',
          first_difference: { period: '2024-06', before: 1.0, after: 0.8 },
        },
      ],
      approved: false,
      isolated: true,
      reason: '修正历史估值口径错误',
    },
  };

  const cf = mod.extractCounterfactualImpact(correctRec);
  assert.equal(cf.isolated, true);
  assert.equal(cf.approved, false);
  assert.equal(cf.sourceRecordId, 'cov-1');
  assert.equal(cf.originalAt, '2026-01-01T00:00:00Z');
  assert.equal(cf.correctedAt, '2026-05-02T00:00:00Z');
  assert.deepEqual(cf.affectedIds, ['rep-1', 'rev-1', 'dec-1']);
  assert.equal(cf.replays[0].firstDivergencePeriod, '2024-06');
  assert.equal(cf.replays[0].beforeTarget, 1.0);
  assert.equal(cf.replays[0].afterTarget, 0.8);
});

test('RSI M5-M7 build artifacts sanity when shell-dist is required', () => {
  if (process.env.RWB_REQUIRE_SHELL_DIST === '1' || fs.existsSync(SHELL_DIST_JS)) {
    assert.ok(fs.existsSync(SHELL_DIST_JS), 'shell.js must exist after build-ui');
    assert.ok(fs.existsSync(SHELL_DIST_CSS), 'shell.css must exist after build-ui');
    assert.ok(fs.statSync(SHELL_DIST_JS).size > 1024, 'shell.js must be non-empty');
    assert.ok(fs.statSync(SHELL_DIST_CSS).size > 1024, 'shell.css must be non-empty');
  }
});
