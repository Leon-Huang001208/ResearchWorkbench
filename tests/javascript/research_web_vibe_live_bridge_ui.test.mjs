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
const COMPONENT_TSX = path.join(UI_SRC, 'vibe/LiveDataBridgeBar.tsx');
const COMPONENT_CSS = path.join(UI_SRC, 'styles/vibe-live-bridge.css');

async function loadHelpers() {
  const raw = fs.readFileSync(COMPONENT_TSX, 'utf-8');
  const cut = raw.indexOf('export function LiveDataBridgeBar(');
  assert.ok(cut > 0, 'Could not locate LiveDataBridgeBar component declaration');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('V3 LiveDataBridgeBar CSS obeys ultra-minimalist token & zero-pill/dot guardrails', () => {
  const css = fs.readFileSync(COMPONENT_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare hex / rgb / rgba color literals
  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  // Zero bare px > 3px
  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in vibe-live-bridge.css`);
  }

  // Zero pills / capsules / circular decorative dots
  assert.doesNotMatch(uncommented, /999px/);
  assert.doesNotMatch(uncommented, /--radius-pill/);
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);

  // Tabular numerals, focus ring, and dual reduced-motion support
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /var\(--focus\)/);
  assert.match(uncommented, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
});

test('V3 LiveDataBridgeBar TSX exports, props, endpoints, CN labels & anti-pattern guardrails', () => {
  const src = fs.readFileSync(COMPONENT_TSX, 'utf-8');

  // Dual named + default export
  assert.match(src, /export function LiveDataBridgeBar\(/);
  assert.match(src, /export default LiveDataBridgeBar;/);

  // Required API endpoints
  assert.match(src, /\/api\/research\/rsi-live-bridge/);
  assert.match(src, /\/status/);
  assert.match(src, /\/company\/prefill/);
  assert.match(src, /\/sector-rotation\/live/);
  assert.match(src, /\/forecasts\/settlement-hints/);

  // Required props contract
  for (const propName of [
    'mode',
    'symbol',
    'onPrefillCompany',
    'onLoadSectorPanel',
    'onSelectSettlementHint',
    'fetchJson',
  ]) {
    assert.ok(src.includes(propName), `Missing expected prop in LiveDataBridgeBar: ${propName}`);
  }

  // Required Chinese UI labels
  for (const label of [
    'PIT 湖就绪',
    '本地月度库',
    '本地数据待补齐',
    '从本地 PIT 湖预填',
    '载入真实行业面板',
    '扫描待核销参考值',
    '未自动核销，需人工确认',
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
  const compStart = src.indexOf('export function LiveDataBridgeBar(');
  assert.ok(compStart > 0);
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return (');
  assert.ok(firstReturn > 0);
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);
});

test('V3 LiveDataBridgeBar pure helpers format honest status, missing fields & settlement notes', async () => {
  const mod = await loadHelpers();

  assert.equal(mod.buildLiveBridgePath('/status'), '/api/research/rsi-live-bridge/status');
  assert.equal(
    mod.buildLiveBridgePath('company/prefill'),
    '/api/research/rsi-live-bridge/company/prefill',
  );

  assert.equal(mod.getModeActionLabel('company'), '从本地 PIT 湖预填');
  assert.equal(mod.getModeActionLabel('sector'), '载入真实行业面板');
  assert.equal(mod.getModeActionLabel('forecast'), '扫描待核销参考值');

  assert.equal(mod.formatDataOriginLabel('local_pit_lake'), '本地 PIT 湖');
  assert.equal(mod.formatDataOriginLabel('workdisk_monthly'), '本地月度库');
  assert.equal(mod.formatDataOriginLabel('unavailable'), '暂无本地数据');

  assert.equal(mod.formatMetricValue(null), '--');
  assert.equal(mod.formatMetricValue(Number.NaN), '--');
  assert.equal(mod.formatMetricValue(1520.5), '1520.5');

  // Status strip summaries
  const pitReady = mod.formatBridgeStatusSummary({
    status: 'ready',
    primary_origin: 'local_pit_lake',
    pit_lake_ready: true,
    pit_lake_latest_trade_date: '2026-09-15',
    monthly_batch_count: 24,
    monthly_receipt_count: 24,
    forecast_ledger_present: true,
    available_sources: [],
    readiness: {
      local_pit_lake: true,
      workdisk_monthly: true,
      company_prefill: true,
      sector_rotation: true,
      forecast_hints: true,
    },
  });
  assert.equal(pitReady.label, 'PIT 湖就绪');
  assert.match(pitReady.detail, /本地月度库 24 批次/);

  const monthlyOnly = mod.formatBridgeStatusSummary({
    status: 'partial',
    primary_origin: 'workdisk_monthly',
    pit_lake_ready: false,
    pit_lake_latest_trade_date: null,
    monthly_batch_count: 24,
    monthly_receipt_count: 24,
    forecast_ledger_present: false,
    available_sources: [],
    readiness: {
      local_pit_lake: false,
      workdisk_monthly: true,
      company_prefill: false,
      sector_rotation: true,
      forecast_hints: false,
    },
  });
  assert.equal(monthlyOnly.label, '本地月度库 24 批次');

  const emptyStatus = mod.formatBridgeStatusSummary(null);
  assert.equal(emptyStatus.label, '本地数据待补齐');

  // Honest missing fields note
  assert.equal(mod.formatMissingFieldsNote([]), '');
  assert.match(
    mod.formatMissingFieldsNote(['current_price', 'net_debt']),
    /最新收盘价、净负债/,
  );

  // Honest settlement hint note (always emphasizes human confirmation)
  const hintWithValue = mod.buildSettlementHintNote({
    forecast_id: 'fc_1',
    symbol: '600519.SH',
    metric: 'target_price',
    horizon_date: '2026-08-31',
    overdue: true,
    suggested_actual: 1688,
    observed_at: '2026-09-15',
    source_ref: 'local_pit_lake:bars_daily_raw:600519.SH:2026-09-15',
    data_origin: 'local_pit_lake',
    auto_settled: false,
    requires_human_confirm: true,
  });
  assert.match(hintWithValue, /1688/);
  assert.match(hintWithValue, /未自动核销，需人工确认/);

  const hintWithoutValue = mod.buildSettlementHintNote({
    forecast_id: 'fc_2',
    symbol: '600519.SH',
    metric: 'revenue',
    horizon_date: '2026-08-31',
    overdue: true,
    suggested_actual: null,
    observed_at: null,
    source_ref: null,
    data_origin: 'unavailable',
    auto_settled: false,
    requires_human_confirm: true,
  });
  assert.match(hintWithoutValue, /未自动核销，需人工确认/);
});
