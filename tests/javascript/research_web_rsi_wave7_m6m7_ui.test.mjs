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
const SIM_TSX = path.join(UI_SRC, 'rsi/RsiSimulationCockpit.tsx');
const IMPROVE_TSX = path.join(UI_SRC, 'rsi/RsiImprovementCard.tsx');
const EDITORIAL_CSS = path.join(UI_SRC, 'styles/rsi-m6m7-editorial.css');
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

test('Wave 7 M6/M7 editorial CSS enforces zero bare hex/rgba, zero bare px > 3px, zero pills/dots, --text-3xl KPIs & reduced motion', () => {
  const css = fs.readFileSync(EDITORIAL_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in rsi-m6m7-editorial.css`);
  }

  // Elevated editorial KPI typography tokens
  assert.match(uncommented, /font-size:\s*var\(--text-3xl\)/);
  assert.match(uncommented, /font-weight:\s*var\(--weight-medium\)/);
  assert.match(uncommented, /letter-spacing:\s*-0\.025em/);
  assert.match(uncommented, /font-family:\s*var\(--font-num\)/);
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);

  // Thin 3px observation track
  assert.match(uncommented, /block-size:\s*3px/);

  // Zero decorative dots (border-radius: 50% forbidden) & zero boxy color-well cards
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-well\)/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-warning-bg\)/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-success-bg\)/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-danger-bg\)/);

  // --accent strictly limited to persistent progress fill
  const accentBlocks = [...uncommented.matchAll(/([^{}]+)\{([^{}]*--accent[^{}]*)\}/g)];
  assert.ok(accentBlocks.length >= 1, 'Expected --accent usage on observation progress fill');
  for (const [, selector] of accentBlocks) {
    assert.match(selector, /progress-fill/, `Unexpected --accent usage on selector: ${selector.trim()}`);
  }

  // Dual reduced-motion support
  assert.match(uncommented, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
});

test('Wave 7 M6 RsiSimulationCockpit V3 editorial structure, Chinese labels, progress track, 4-KPI strip & required events', async () => {
  const src = fs.readFileSync(SIM_TSX, 'utf-8');

  // Imports editorial stylesheet alongside m5m7 base
  assert.match(src, /import\s+'\.\.\/styles\/rsi-m6m7-editorial\.css'/);
  assert.doesNotMatch(src, /<svg\b/i, 'Zero inline <svg>');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /rsi-num-pos/, 'M6 must not use market up color for deficits');

  // V3 Editorial markers & copy
  assert.match(src, /data-rsi-m6-kpi-strip=""/);
  assert.match(src, /data-rsi-m6-progress=""/);
  assert.match(src, /data-rsi-m6-required-events=""/);
  assert.match(src, /data-rsi-m6-gap-alert=""/);
  assert.match(src, /data-rsi-m6-latest-target=""/);
  assert.match(src, /观察进度天数/);
  assert.match(src, /剩余天数/);
  assert.match(src, /缺失对账天数/);
  assert.match(src, /最新目标仓位/);
  assert.match(src, /观察月（UTC）/);

  // Stripped raw English stage parentheticals & parameter clutter
  assert.doesNotMatch(src, /信号 \(signal\)/);
  assert.doesNotMatch(src, /委托 \(order\)/);
  assert.doesNotMatch(src, /成交 \(fill\)/);
  assert.doesNotMatch(src, /结算 \(settle\)/);
  assert.doesNotMatch(src, /\(max_order_value\)/);

  // Hooks hygiene: no React hook calls after any return statement in component body
  const compStart = src.indexOf('export function RsiSimulationCockpit(');
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return (');
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);

  // Pure helper behavior verification
  const rsiModelCode = stripTypeScriptTypes(fs.readFileSync(RSI_MODEL_TS, 'utf-8'));
  const rsiModelUrl = `data:text/javascript;base64,${Buffer.from(rsiModelCode, 'utf-8').toString('base64')}`;
  const mod = await loadPureHelpersFromTsx(
    SIM_TSX,
    'export function RsiSimulationCockpit(',
    `import { simulationRuns, usableEntries } from ${JSON.stringify(rsiModelUrl)};`,
  );

  assert.equal(mod.formatSimState('running'), '运行中');
  assert.equal(mod.formatSimState('paused'), '已暂停');
  assert.equal(mod.formatSimState('ended'), '已结束');
  assert.equal(mod.formatSimState('something_else'), '状态未知');

  const snap = {
    mode: 'real',
    revision: 4,
    draft_id: 'draft-v3',
    allowed_actions: [],
    gaps: [],
    records: [
      {
        id: 'start-v3',
        action: 'start',
        mode: 'real',
        created_at: '2026-03-01T00:00:00Z',
        actor: 'u1',
        inputs: [],
        result: {
          status: 'complete',
          gaps: [],
          state: 'running',
          account: 'acct-v3',
          version: 'rep-v3',
          duration: 60,
          elapsed_days: 18,
          required_events: ['signal', 'order', 'fill', 'settle'],
          missing_events: ['settle'],
          missing_periods: [],
          missing_days: 0,
          limits: { max_order_value: 50000 },
          started_at: '2026-03-01T00:00:00Z',
          expires_at: '2099-12-31T00:00:00Z',
          reconciled: true,
          pending: [],
        },
      },
      {
        id: 'ev-sig-v3',
        action: 'event',
        mode: 'real',
        created_at: '2026-03-05T00:00:00Z',
        actor: 'u1',
        inputs: ['start-v3'],
        result: {
          status: 'complete',
          gaps: [],
          start_id: 'start-v3',
          state: 'running',
          account: 'acct-v3',
          version: 'rep-v3',
          duration: 60,
          elapsed_days: 18,
          required_events: ['signal', 'order', 'fill', 'settle'],
          missing_events: ['settle'],
          missing_periods: [],
          missing_days: 0,
          limits: { max_order_value: 50000 },
          started_at: '2026-03-01T00:00:00Z',
          expires_at: '2099-12-31T00:00:00Z',
          reconciled: true,
          pending: [],
          event: { kind: 'signal' },
          signal: { id: 'sig-v3', observation_month: '2026-03', period: '2026-02', target: 0.85, used: true },
        },
      },
    ],
  };

  const runs = mod.extractSimulationTimelines(snap);
  assert.equal(runs.length, 1);
  assert.equal(runs[0].stateLabel, '运行中');
  assert.equal(runs[0].remainingDays, 42);
  assert.ok(Math.abs(runs[0].progressRatio - 0.3) < 1e-9);
  assert.equal(runs[0].latestTargetWeight, 0.85);
  assert.equal(runs[0].latestSignalPeriod, '2026-02');
  assert.deepEqual(runs[0].requiredEvents, ['signal', 'order', 'fill', 'settle']);
  assert.equal(runs[0].months[0].stages[0].label, '信号');
});

test('Wave 7 M7 RsiImprovementCard V3 editorial KPIs, borderless attribution, honest -- empty states & hooks hygiene', async () => {
  const src = fs.readFileSync(IMPROVE_TSX, 'utf-8');

  assert.match(src, /import\s+'\.\.\/styles\/rsi-m6m7-editorial\.css'/);
  assert.doesNotMatch(src, /<svg\b/i, 'Zero inline <svg>');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);

  // V3 editorial KPI & attribution markers
  assert.match(src, /data-rsi-m7-cumulative-deviation=""/);
  assert.match(src, /data-rsi-m7-cause-count=""/);
  assert.match(src, /data-rsi-m7-affected-count=""/);
  assert.match(src, /data-rsi-m7-attribution-summary=""/);
  assert.match(src, /累计偏差/);
  assert.match(src, /根因分类/);
  assert.match(src, /受影响记录/);
  assert.match(src, /改进版本对照/);
  assert.match(src, /偏差幅度/);
  assert.match(src, /归因原因/);
  assert.match(src, /对照基线/);
  assert.match(src, /受影响历史记录/);
  assert.match(src, /改进成本与失败记录/);

  // Zero pill chips & stripped redundant English parentheticals
  assert.doesNotMatch(src, /rsi-m7-affected-chip/);
  assert.doesNotMatch(src, /\(threshold\)/);
  assert.doesNotMatch(src, /\(before → after\)/);
  assert.doesNotMatch(src, /\(correct\)/);

  // Hooks hygiene: all hooks precede the first return statement
  const compStart = src.indexOf('export function RsiImprovementCard(');
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return (');
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);

  // Pure helper behavior: cumulative deviation, cause splitting & honest null empty states
  const mod = await loadPureHelpersFromTsx(IMPROVE_TSX, 'export function RsiImprovementCard(');

  const sparseImprove = {
    id: 'imp-empty',
    action: 'improve',
    mode: 'real',
    created_at: '2026-06-01T00:00:00Z',
    actor: 'u1',
    inputs: [],
    result: {
      status: 'partial',
      gaps: [],
      decision: null,
      activated: false,
      control: { factor: 'threshold' },
      deviation: [],
      failures: [],
    },
  };
  const emptySummary = mod.buildImprovementSummary(sparseImprove);
  assert.equal(emptySummary.cumulativeCashDeviation, null, 'Empty deviations must stay null (--), never fabricated 0');
  assert.deepEqual(emptySummary.causeCategories, []);
  assert.equal(emptySummary.beforeValue, null);
  assert.equal(emptySummary.afterValue, null);
  assert.equal(emptySummary.factorDelta, null);

  const multiDevImprove = {
    id: 'imp-multi',
    action: 'improve',
    mode: 'real',
    created_at: '2026-06-02T00:00:00Z',
    actor: 'u1',
    inputs: [],
    result: {
      status: 'complete',
      gaps: [],
      decision: 'adopt',
      activated: false,
      control: {
        baseline_id: 'base-1',
        candidate_id: 'cand-1',
        factor: 'threshold',
        before: 0.8,
        after: 0.85,
        paired: 24,
      },
      deviation: [
        { record_id: 'd1', period: '2026-01', cause: '税费、滑点', cash_difference: '-12.50' },
        { record_id: 'd2', period: '2026-02', cause: '滑点、汇率变化', cash_difference: '-7.50' },
      ],
      cost: { fees: 10, slippage: 5 },
      failures: ['timeout-1'],
    },
  };
  const multiSummary = mod.buildImprovementSummary(multiDevImprove);
  assert.ok(Math.abs(multiSummary.cumulativeCashDeviation - -20) < 1e-9);
  assert.deepEqual(multiSummary.causeCategories, ['税费', '滑点', '汇率变化']);
  assert.equal(multiSummary.failureCount, 1);
  assert.deepEqual(multiSummary.failures, ['timeout-1']);
});
