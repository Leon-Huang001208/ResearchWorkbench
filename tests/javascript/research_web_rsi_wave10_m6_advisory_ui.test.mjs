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
const EDITORIAL_CSS = path.join(UI_SRC, 'styles/rsi-m6m7-editorial.css');
const RSI_MODEL_TS = path.join(UI_SRC, 'rsi-model.ts');

async function importStrippedModule(tsSource) {
  const jsCode = stripTypeScriptTypes(tsSource);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

async function loadSimulationHelpers() {
  const raw = fs.readFileSync(SIM_TSX, 'utf-8');
  const cut = raw.indexOf('export function RsiSimulationCockpit(');
  assert.ok(cut > 0, 'Could not locate RsiSimulationCockpit component declaration');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const rsiModelCode = stripTypeScriptTypes(fs.readFileSync(RSI_MODEL_TS, 'utf-8'));
  const rsiModelUrl = `data:text/javascript;base64,${Buffer.from(rsiModelCode, 'utf-8').toString('base64')}`;
  return importStrippedModule(
    `import { simulationRuns, usableEntries } from ${JSON.stringify(rsiModelUrl)};\n${headerless}`,
  );
}

test('Wave 10 M6 advisory CSS preserves zero bare colors, zero bare px > 3px, CN red/green semantic tokens & V3 borderless discipline', () => {
  const css = fs.readFileSync(EDITORIAL_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in rsi-m6m7-editorial.css`);
  }

  assert.match(uncommented, /\.rsi-m6-advisory-band\s*\{/);
  assert.match(uncommented, /\.rsi-m6-advisory-up\s*\{[^}]*color:\s*var\(--color-up\)/);
  assert.match(uncommented, /\.rsi-m6-advisory-down\s*\{[^}]*color:\s*var\(--color-down\)/);
  assert.match(uncommented, /\.rsi-m6-advisory-warn\s*\{[^}]*color:\s*var\(--color-warning\)/);
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);
});

test('Wave 10 M6 RsiSimulationCockpit renders V3 borderless rebalance advisory band, 4 KPIs, clipboard copy & intact Rules of Hooks', () => {
  const src = fs.readFileSync(SIM_TSX, 'utf-8');

  assert.match(src, /data-rsi-m6-rebalance-advisory=""/);
  assert.match(src, /data-rsi-m6-advisory-kpis=""/);
  assert.match(src, /data-rsi-m6-advisory-target=""/);
  assert.match(src, /data-rsi-m6-advisory-actual=""/);
  assert.match(src, /data-rsi-m6-advisory-drift=""/);
  assert.match(src, /data-rsi-m6-advisory-countdown=""/);
  assert.match(src, /data-rsi-m6-advisory-note=""/);
  assert.match(src, /data-rsi-m6-copy-advisory=""/);

  assert.match(src, /月度调仓提醒与仓位偏离/);
  assert.match(src, /目标仓位/);
  assert.match(src, /当前实盘仓位/);
  assert.match(src, /仓位偏离 & 建议动作/);
  assert.match(src, /下次月末复核倒计时/);
  assert.match(src, /复制调仓清单/);
  assert.match(src, /已复制/);

  // Guardrails: zero inline svg, zero dangerouslySetInnerHTML, zero rsi-num-pos, Rules of Hooks intact
  assert.doesNotMatch(src, /<svg\b/i);
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /rsi-num-pos/);

  const compStart = src.indexOf('export function RsiSimulationCockpit(');
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return (');
  assert.ok(firstReturn > 0);
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);
});

test('Wave 10 M6 buildClientRebalanceAdvisory handles empty snapshot, backend preference, client fallback, drift, limits & calendar schedule', async () => {
  const mod = await loadSimulationHelpers();
  assert.equal(typeof mod.buildClientRebalanceAdvisory, 'function');
  assert.equal(typeof mod.formatRebalanceChecklistText, 'function');

  // 1. Empty snapshot -> honest await_signal
  const emptySnap = {
    mode: 'real',
    revision: 1,
    draft_id: 'draft-empty',
    records: [],
    allowed_actions: [],
    gaps: [],
  };
  const emptyAdv = mod.buildClientRebalanceAdvisory(emptySnap, '2026-03-15T00:00:00Z');
  assert.equal(emptyAdv.has_run, false);
  assert.equal(emptyAdv.action, 'await_signal');
  assert.equal(emptyAdv.action_label, '等待月末信号');
  assert.equal(emptyAdv.target_weight, null);
  assert.equal(emptyAdv.actual_weight, null);
  assert.equal(emptyAdv.drift_weight, null);
  assert.equal(emptyAdv.next_signal_date, '2026-03-31');
  assert.equal(emptyAdv.days_to_next_signal, 16);
  assert.equal(emptyAdv.source, 'client');

  // 2. Historical run without backend rebalance_advisory -> client fallback (initial_entry + max_order_value cap)
  const historicalInitSnap = {
    mode: 'real',
    revision: 3,
    draft_id: 'draft-hist',
    allowed_actions: [],
    gaps: [],
    records: [
      {
        id: 'start-h1',
        action: 'start',
        mode: 'real',
        created_at: '2026-03-01T00:00:00Z',
        actor: 'u1',
        inputs: [],
        result: {
          status: 'complete',
          gaps: [],
          state: 'running',
          account: 'paper-hist',
          vehicle: { symbol: '510880.SH', lot: 100, currency: 'CNY' },
          limits: { max_order_value: 50000 },
          ledger: { cash: 100000, positions: {}, price: 0, fx: 1, nav: 100000 },
          pending: [],
          reconciled: false,
          expires_at: '2099-12-31T00:00:00Z',
        },
      },
      {
        id: 'ev-h1-sig',
        action: 'event',
        mode: 'real',
        created_at: '2026-03-02T00:00:00Z',
        actor: 'u1',
        inputs: ['start-h1'],
        result: {
          status: 'complete',
          gaps: [],
          start_id: 'start-h1',
          state: 'running',
          account: 'paper-hist',
          vehicle: { symbol: '510880.SH', lot: 100, currency: 'CNY' },
          limits: { max_order_value: 50000 },
          ledger: { cash: 100000, positions: {}, price: 0, fx: 1, nav: 100000 },
          pending: [],
          reconciled: false,
          expires_at: '2099-12-31T00:00:00Z',
          event: { kind: 'signal' },
          signal: { id: 'sig-1', period: '2026-02', target: 0.8, used: false },
        },
      },
    ],
  };

  const initAdv = mod.buildClientRebalanceAdvisory(historicalInitSnap, '2026-03-15T00:00:00Z');
  assert.equal(initAdv.source, 'client');
  assert.equal(initAdv.action, 'initial_entry');
  assert.equal(initAdv.action_label, '待首笔建仓');
  assert.equal(initAdv.target_weight, 0.8);
  assert.equal(initAdv.actual_weight, 0);
  assert.ok(Math.abs(initAdv.drift_weight - -0.8) < 1e-6);
  assert.equal(initAdv.uncapped_trade_value, 80000);
  assert.equal(initAdv.suggested_trade_value, 50000);
  assert.equal(initAdv.limit_exceeded, true);
  assert.equal(initAdv.reconcile_required, true);
  assert.equal(initAdv.signal_stale, false);

  // 3. Backend rebalance_advisory present -> preferred directly
  const backendSnap = {
    mode: 'real',
    revision: 4,
    draft_id: 'draft-be',
    allowed_actions: [],
    gaps: [],
    records: [
      {
        id: 'start-be1',
        action: 'start',
        mode: 'real',
        created_at: '2026-03-01T00:00:00Z',
        actor: 'u1',
        inputs: [],
        result: {
          status: 'complete',
          gaps: [],
          state: 'running',
          account: 'acct-be',
          vehicle: { symbol: '510880.SH' },
          expires_at: '2099-12-31T00:00:00Z',
          rebalance_advisory: {
            has_run: true,
            start_id: 'start-be1',
            account: 'acct-be',
            symbol: '510880.SH',
            state: 'running',
            expired: false,
            as_of: '2026-03-15',
            signal_period: '2026-03',
            target_weight: 0.6,
            actual_weight: 0.85,
            drift_weight: 0.25,
            nav: 120000,
            suggested_trade_value: -30000,
            action: 'sell',
            action_label: '减仓',
            next_signal_date: '2026-04-30',
            days_to_next_signal: 46,
            signal_stale: false,
            pending_count: 0,
            reconciled: true,
            reconcile_required: false,
            limit_exceeded: false,
            summary_note: '当前仓位 85.0% 高于目标 60.0%（偏离 +25.0%），建议减仓 30,000.00。',
          },
        },
      },
    ],
  };

  const beAdv = mod.buildClientRebalanceAdvisory(backendSnap, '2026-03-15T00:00:00Z');
  assert.equal(beAdv.source, 'backend');
  assert.equal(beAdv.action, 'sell');
  assert.equal(beAdv.action_label, '减仓');
  assert.equal(beAdv.suggested_trade_value, -30000);
  assert.equal(beAdv.next_signal_date, '2026-04-30');
  assert.equal(beAdv.days_to_next_signal, 46);

  // 4. Stale signal + controls pause override + checklist formatting
  const stalePausedSnap = {
    ...historicalInitSnap,
    controls: { research_paused: false, simulation_paused: true, reason: '风控暂停' },
  };
  const pausedAdv = mod.buildClientRebalanceAdvisory(stalePausedSnap, '2026-04-10T00:00:00Z');
  assert.equal(pausedAdv.action, 'paused_or_ended');
  assert.equal(pausedAdv.action_label, '已暂停或结束');
  assert.ok(Math.abs(pausedAdv.drift_weight - -0.8) < 1e-6);
  assert.equal(pausedAdv.suggested_trade_value, null);
  assert.equal(pausedAdv.limit_exceeded, false);
  assert.doesNotMatch(pausedAdv.summary_note, /单笔限额/);
  assert.equal(pausedAdv.signal_stale, true);
  assert.equal(pausedAdv.next_signal_date, '2026-04-30');
  assert.equal(pausedAdv.days_to_next_signal, 20);
  const pausedChecklist = mod.formatRebalanceChecklistText(pausedAdv);
  assert.doesNotMatch(pausedChecklist, /建议金额/);

  const checklistText = mod.formatRebalanceChecklistText(beAdv);
  assert.match(checklistText, /月度调仓提醒与仓位偏离清单/);
  assert.match(checklistText, /510880\.SH/);
  assert.match(checklistText, /目标仓位：60\.0%/);
  assert.match(checklistText, /当前实盘仓位：85\.0%/);
  assert.match(checklistText, /建议动作：减仓/);
  assert.match(checklistText, /2026-04-30（倒计时 46 天）/);
});
