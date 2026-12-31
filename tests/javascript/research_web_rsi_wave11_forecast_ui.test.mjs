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
const PANEL_TSX = path.join(UI_SRC, 'rsi/RsiForecastLedgerPanel.tsx');
const FORECAST_CSS = path.join(UI_SRC, 'styles/rsi-wave11-forecast.css');

async function loadPanelHelpers() {
  const raw = fs.readFileSync(PANEL_TSX, 'utf-8');
  const cut = raw.indexOf('export function RsiForecastLedgerPanel(');
  assert.ok(cut > 0, 'Could not locate RsiForecastLedgerPanel component declaration');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('Wave 11 forecast CSS obeys zero token debt, zero pills/dots, CN colors & dual reduced-motion', () => {
  const css = fs.readFileSync(FORECAST_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare hex / rgb / rgba color literals
  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  // Zero bare px > 3px
  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in rsi-wave11-forecast.css`);
  }

  // Zero pills / capsules / circular decorative dots
  assert.doesNotMatch(uncommented, /999px/);
  assert.doesNotMatch(uncommented, /--radius-pill/);
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);

  // Semantic CN market tokens, tabular-nums, and dual reduced-motion
  assert.match(uncommented, /\.rsi-fc-tone-up\s*\{[^}]*color:\s*var\(--color-up\)/);
  assert.match(uncommented, /\.rsi-fc-tone-down\s*\{[^}]*color:\s*var\(--color-down\)/);
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
});

test('Wave 11 RsiForecastLedgerPanel preserves V3 editorial source contracts, API paths, CN labels & Rules of Hooks', () => {
  const src = fs.readFileSync(PANEL_TSX, 'utf-8');

  // Props contract & exports for React.lazy mounting
  assert.match(src, /export interface RsiForecastLedgerPanelProps/);
  assert.match(src, /draftId\?:\s*string/);
  assert.match(src, /defaultSymbol\?:\s*string/);
  assert.match(src, /accountId\?:\s*string/);
  assert.match(src, /fetchJson\?:\s*<T>\(path:\s*string,\s*init\?:\s*RequestInit\)\s*=>\s*Promise<T>/);
  assert.match(src, /export default RsiForecastLedgerPanel;/);

  // API endpoints
  assert.match(src, /\/api\/research-drafts\/rsi\/forecasts/);
  assert.match(src, /\/settle`/);

  // Required Chinese UI labels
  for (const label of [
    '全部',
    '追踪中',
    '已核销',
    '记录预测',
    '已核销笔数',
    '方向胜率',
    '平均绝对误差',
    '待到期追踪',
    '核销',
    '基准',
    '悲观',
    '乐观',
    '订单验收延迟',
    '营运资金假设',
    '核心逻辑',
  ]) {
    assert.ok(src.includes(label), `Missing required CN label: ${label}`);
  }

  // Anti-pattern guardrails
  assert.doesNotMatch(src, /<GlassCard\b/, 'No boxy GlassCard wrappers allowed');
  assert.doesNotMatch(src, /<svg\b/i, 'No inline svg allowed; use ShellIcon');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'No dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'No innerHTML usage allowed');
  assert.doesNotMatch(src, /status-dot|dot-indicator/i, 'No decorative status dots allowed');

  // Rules of Hooks: no React hooks called after the component's first return
  const compStart = src.indexOf('export function RsiForecastLedgerPanel(');
  assert.ok(compStart > 0);
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return (');
  assert.ok(firstReturn > 0);
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);
});

test('Wave 11 forecast ledger helpers format honest nulls, build exact API paths & validate forms', async () => {
  const mod = await loadPanelHelpers();

  assert.equal(mod.buildForecastsListPath(undefined, 'all'), '/api/research-drafts/rsi/forecasts');
  assert.equal(
    mod.buildForecastsListPath('draft-1', 'open'),
    '/api/research-drafts/rsi/forecasts?draft_id=draft-1&status=open',
  );
  assert.equal(
    mod.buildForecastsListPath('draft-1', 'settled'),
    '/api/research-drafts/rsi/forecasts?draft_id=draft-1&status=settled',
  );
  assert.equal(
    mod.buildForecastSettlePath('fc_abc123'),
    '/api/research-drafts/rsi/forecasts/fc_abc123/settle',
  );

  // Honest null formatting (never fabricate 0.0%)
  assert.equal(mod.formatRatioPct(null), '--');
  assert.equal(mod.formatRatioPct(undefined), '--');
  assert.equal(mod.formatRatioPct(Number.NaN), '--');
  assert.equal(mod.formatRatioPct(0.75), '75.0%');

  assert.equal(mod.formatSignedPct(null), '--');
  assert.equal(mod.formatSignedPct(0.125), '+12.5%');
  assert.equal(mod.formatSignedPct(-0.042), '-4.2%');
  assert.equal(mod.formatForecastValue(null, '亿元'), '--');
  assert.equal(mod.formatForecastValue(1850, '亿元'), '1,850 亿元');

  // Draft form validation
  const badSymbol = mod.validateForecastDraftForm({
    symbol: '  ',
    entity_name: '',
    metric: 'revenue',
    unit: '亿元',
    horizon_date: '2026-10-31',
    base_value: '100',
    bull_value: '',
    bear_value: '',
    baseline_value: '',
    confidence: 'medium',
    order_acceptance_delay_days: '',
    working_capital_note: '',
    supply_chain_note: '',
    catalyst: '',
    invalidation_condition: '',
    thesis: '',
    evidence_refs: '',
  });
  assert.equal(badSymbol.ok, false);

  const badBand = mod.validateForecastDraftForm({
    symbol: '600519.SH',
    entity_name: '贵州茅台',
    metric: 'revenue',
    unit: '亿元',
    horizon_date: '2026-10-31',
    base_value: '1850',
    bull_value: '1700',
    bear_value: '1900',
    baseline_value: '',
    confidence: 'high',
    order_acceptance_delay_days: '30',
    working_capital_note: '合同负债稳健',
    supply_chain_note: '',
    catalyst: '',
    invalidation_condition: '',
    thesis: '直营提升',
    evidence_refs: '2026Q2#P10, 渠道纪要',
  });
  assert.equal(badBand.ok, false);

  const validDraft = mod.validateForecastDraftForm(
    {
      symbol: '600519.SH',
      entity_name: '贵州茅台',
      metric: 'revenue',
      unit: '亿元',
      horizon_date: '2026-10-31',
      base_value: '1850',
      bull_value: '1950',
      bear_value: '1760',
      baseline_value: '1700',
      confidence: 'high',
      order_acceptance_delay_days: '30',
      working_capital_note: '合同负债稳健',
      supply_chain_note: '',
      catalyst: '',
      invalidation_condition: '',
      thesis: '直营提升',
      evidence_refs: '2026Q2#P10, 渠道纪要',
    },
    'draft-99',
  );
  assert.equal(validDraft.ok, true);
  assert.equal(validDraft.payload.draft_id, 'draft-99');
  assert.equal(validDraft.payload.base_value, 1850);
  assert.equal(validDraft.payload.assumptions.order_acceptance_delay_days, 30);
  assert.deepEqual(validDraft.payload.evidence_refs, ['2026Q2#P10', '渠道纪要']);

  // Settle form validation
  assert.equal(
    mod.validateSettleForm({
      actual_value: '',
      observed_at: '2026-10-31',
      attribution: 'thesis_confirmed',
      settlement_note: '',
    }).ok,
    false,
  );
  const validSettle = mod.validateSettleForm({
    actual_value: '1910.5',
    observed_at: '2026-10-30',
    attribution: 'thesis_confirmed',
    settlement_note: '直营兑现超预期',
  });
  assert.equal(validSettle.ok, true);
  assert.equal(validSettle.payload.actual_value, 1910.5);
});
