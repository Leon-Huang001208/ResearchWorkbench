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
const WORKSPACE_TSX = path.join(UI_SRC, 'rsi600/DeepResearchCenter.tsx');
const WORKSPACE_CSS = path.join(UI_SRC, 'styles/rsi600-deep-research.css');

async function loadHelpers() {
  const raw = fs.readFileSync(WORKSPACE_TSX, 'utf-8');
  const cut = raw.indexOf('export function DeepResearchCenter(');
  assert.ok(cut > 0, 'Could not locate DeepResearchCenter component declaration');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('Pillar 6 DeepResearchCenter CSS obeys V3 ultra-minimalist token & zero-pill/dot guardrails', () => {
  const css = fs.readFileSync(WORKSPACE_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare hex / rgb / rgba color literals
  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  // Zero bare px > 3px
  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in rsi600-deep-research.css`);
  }

  // Zero pills / capsules / circular decorative dots
  assert.doesNotMatch(uncommented, /999px/);
  assert.doesNotMatch(uncommented, /--radius-pill/);
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);

  // Tabular numerals & dual reduced-motion
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
  assert.match(uncommented, /border-block-end-color:\s*var\(--accent\)/);
});

test('Pillar 6 DeepResearchCenter TSX exports, API paths, CN labels & anti-pattern guardrails', () => {
  const src = fs.readFileSync(WORKSPACE_TSX, 'utf-8');

  // Dual named + default export for React.lazy
  assert.match(src, /export function DeepResearchCenter\(/);
  assert.match(src, /export default DeepResearchCenter;/);

  // API endpoints
  assert.match(src, /\/api\/research\/rsi-deep/);
  assert.match(src, /\/macro\/analyze/);
  assert.match(src, /\/industries\/dossier/);
  assert.match(src, /\/companies\/model/);
  assert.match(src, /\/companies\/orders\/reconcile/);

  // Required Chinese UI labels
  for (const label of [
    '宏观周期',
    '行业档案',
    '个股模型',
    '核查订单净额',
    '宏观周期与时钟',
    '行业景气模板',
    '个股三表与估值反推',
    '订单去重核查',
    '资产=负债+权益 核平',
    '安全边际上限',
    '持有期回报上限',
    '最终买价上限',
    '待核证区间',
  ]) {
    assert.ok(src.includes(label), `Missing required CN label: ${label}`);
  }

  // Strict V3 anti-pattern guardrails
  assert.doesNotMatch(src, /<GlassCard\b/, 'No GlassCard allowed');
  assert.doesNotMatch(src, /<svg\b/i, 'No inline svg allowed; use ShellIcon');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'No dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'No innerHTML usage allowed');
  assert.doesNotMatch(src, /status-dot|dot-indicator/i, 'No decorative status dots allowed');

  // Rules of Hooks: no React hooks called after the component's first return
  const compStart = src.indexOf('export function DeepResearchCenter(');
  assert.ok(compStart > 0);
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return (');
  assert.ok(firstReturn > 0);
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);
});

test('Pillar 6 DeepResearchCenter helpers validate forms, format honest nulls & build API paths', async () => {
  const mod = await loadHelpers();

  assert.equal(mod.buildDeepResearchPath('/overview'), '/api/research/rsi-deep/overview');
  assert.equal(mod.buildDeepResearchPath('companies/model'), '/api/research/rsi-deep/companies/model');

  // Honest null formatting
  assert.equal(mod.formatMoney(null), '--');
  assert.equal(mod.formatMoney(undefined), '--');
  assert.equal(mod.formatMoney(Number.NaN), '--');
  assert.equal(mod.formatPct(null), '--');
  assert.equal(mod.formatPct(0.145, true), '+14.5%');
  assert.equal(mod.formatPct(-0.082, true), '-8.2%');
  assert.equal(mod.formatMultiple(15.25), '15.25x');
  assert.equal(mod.formatMultiple(null), '--');

  // Tone mapping
  assert.equal(mod.formatActionGateTone('ready_for_deliberation'), 'rsi-dr-tone-success');
  assert.equal(mod.formatActionGateTone('wait'), 'rsi-dr-tone-warning');
  assert.equal(mod.formatActionGateTone('need_evidence'), 'rsi-dr-tone-danger');
  assert.equal(mod.formatOrderClassTone('duplicate_stripped'), 'rsi-dr-tone-danger');
  assert.equal(mod.formatOrderClassTone('pending_verification'), 'rsi-dr-tone-warning');

  // Form validation
  const defaultForm = mod.createDefaultCompanyForm('600519.sh');
  assert.equal(defaultForm.symbol, '600519.SH');
  const okRes = mod.validateCompanyModelForm(defaultForm);
  assert.equal(okRes.ok, true);
  assert.equal(okRes.payload.symbol, '600519.SH');

  const badPrice = mod.validateCompanyModelForm({ ...defaultForm, current_price: '-5' });
  assert.equal(badPrice.ok, false);

  const badAcceptance = mod.validateCompanyModelForm({ ...defaultForm, acceptance_rate: '1.5' });
  assert.equal(badAcceptance.ok, false);

  // Sample orders JSON parses cleanly and includes missing-evidence & supplement cases
  const sampleOrders = JSON.parse(mod.SAMPLE_ORDERS_JSON);
  assert.ok(Array.isArray(sampleOrders) && sampleOrders.length >= 4);
  assert.ok(sampleOrders.some((o) => o.evidence_status === 'missing'));
  assert.ok(sampleOrders.some((o) => o.event_type === 'supplement'));
});
