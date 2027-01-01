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

const PANEL_TSX = path.join(UI_SRC, 'vibe/ShadowAccountPanel.tsx');
const SHADOW_CSS = path.join(UI_SRC, 'styles/vibe-shadow.css');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');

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

test('V6 CSS: vibe-shadow.css obeys strict V3 + LangAlpha DESIGN.md token, zero-pill & reduced-motion standards', () => {
  const raw = fs.readFileSync(SHADOW_CSS, 'utf8');
  const clean = raw.replace(/\/\*[\s\S]*?\*\//g, '');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);

  assert.doesNotMatch(clean, /#[0-9a-fA-F]{3,8}\b/, 'must not contain bare hex colors');
  assert.doesNotMatch(clean, /\brgba?\s*\(/i, 'must not contain bare rgb()/rgba() colors');
  assert.doesNotMatch(clean, /border-radius\s*:\s*50%/, 'must not define circular decorative dots');
  assert.doesNotMatch(clean, /--radius-pill/, 'must not use pill radii');
  assert.doesNotMatch(clean, /999px/, 'must not use 999px pill radii');

  for (const match of clean.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `disallowed bare pixel value > 3px: ${match[0]}`);
  }

  // Border-first selection for single-variable rule selector
  assert.match(clean, /\.vibe-shadow-rule-btn\[aria-pressed='true'\]\s*\{[^}]*border-color:\s*var\(--accent\);/);
  // Shortfall row highlights via CN semantic warning/danger tokens
  assert.match(clean, /tr\[data-shortfall='true'\]\s*\{[^}]*var\(--color-warning-bg\)/);
  // Dual reduced-motion guardrails
  assert.match(clean, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(clean, /:root\[data-motion='reduced'\]/);
});

test('V6 TSX: ShadowAccountPanel obeys security, exports, icon registry, Rules of Hooks & required UI surfaces', () => {
  const src = fs.readFileSync(PANEL_TSX, 'utf8');
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');

  // Security & forbidden component guardrails
  assert.doesNotMatch(src, /<GlassCard\b/, 'must not use <GlassCard>');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'must not use dangerouslySetInnerHTML');
  assert.doesNotMatch(src, /\binnerHTML\b/, 'must not use innerHTML');
  assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/, 'must not call native dialogs');
  assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, 'must not contain bare hex colors in TSX');

  // Named + default exports & DomainExtensionProps fetchJson injection
  assert.match(src, /export function ShadowAccountPanel\s*\(/);
  assert.match(src, /export default ShadowAccountPanel;/);
  assert.match(src, /fetchJson\?:\s*<T>\(path:\s*string,\s*init\?:\s*RequestInit\)\s*=>\s*Promise<T>/);
  assert.doesNotMatch(src.slice(src.indexOf('export function ShadowAccountPanel(')), /\bapiJson</);

  // Verify all ShellIcon names are registered
  for (const match of src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)) {
    const iconName = match[1];
    assert.match(
      iconsSrc,
      new RegExp(`\\b${iconName}\\s*:`),
      `ShadowAccountPanel references unregistered ShellIcon "${iconName}"`,
    );
  }

  // Required UI copy & structures
  assert.match(src, /影子账户复盘与现金日历/);
  assert.match(src, /仅只读对账与单变量重演，禁止实盘下单/);
  assert.match(src, /首次分歧日期/);
  assert.match(src, /实盘 vs 模拟差额/);
  assert.match(src, /单变量重演改善/);
  assert.match(src, /未来30天现金缺口/);
  assert.match(src, /首次分歧与单变量重演/);
  assert.match(src, /交割单 CSV 导入/);
  assert.match(src, /30 \/ 90 天现金日历/);
  assert.match(src, /去掉第一大重仓/);
  assert.match(src, /单票上限 15%/);
  assert.match(src, /收紧止损 8%/);
  assert.match(src, /消除延迟成交/);
  assert.match(src, /滑点减半/);
  assert.match(src, /vibe-shadow-line-actual/);
  assert.match(src, /vibe-shadow-line-sim/);
  assert.match(src, /vibe-shadow-line-cf/);

  // Rules of Hooks: all hooks declared before first return in ShadowAccountPanel
  const startIdx = src.indexOf('export function ShadowAccountPanel(');
  assert.ok(startIdx > 0);
  const body = src.slice(startIdx);
  const firstReturnMatch = body.match(/\n  return[\s(]/);
  assert.ok(firstReturnMatch, 'Could not locate component return');
  const afterReturn = body.slice(firstReturnMatch.index + firstReturnMatch[0].length);
  const hookAfterReturn = afterReturn.match(/\buse(?:State|Effect|Memo|Callback|Ref|Reducer)\s*(?:<[^>]+>)?\s*\(/);
  assert.equal(hookAfterReturn, null, 'all React hooks must be declared before return');
});

test('V6 Pure Helpers: buildNavChartGeometry breaks path on insufficient_evidence & summarizes shortfall KPI', async () => {
  const helpers = await loadPureHelpers(PANEL_TSX, 'ShadowAccountPanel');

  assert.equal(helpers.RULE_PRESETS.length, 5);
  assert.equal(helpers.getDivergenceLabel('timing_delay'), '成交延迟');
  assert.equal(helpers.getDivergenceLabel('missed_signal'), '漏单未执行');
  assert.equal(helpers.formatSignedPct(2.345), '+2.35%');
  assert.equal(helpers.formatSignedPct(-1.2), '-1.20%');
  assert.equal(helpers.formatSignedPct(null), '--');

  const geom = helpers.buildNavChartGeometry(
    [
      { date: '2026-01-05', nav: 1_000_000, cash: 500_000, holdings_value: 500_000, return_pct: 0, status: 'ok', missing_symbols: [] },
      { date: '2026-01-06', nav: null, cash: 500_000, holdings_value: null, return_pct: null, status: 'insufficient_evidence', missing_symbols: ['600519.SH'] },
      { date: '2026-01-07', nav: 1_040_000, cash: 500_000, holdings_value: 540_000, return_pct: 4, status: 'ok', missing_symbols: [] },
    ],
    [
      { date: '2026-01-05', nav: 1_000_000, cash: 500_000, holdings_value: 500_000, return_pct: 0, status: 'ok', missing_symbols: [] },
      { date: '2026-01-06', nav: 1_020_000, cash: 500_000, holdings_value: 520_000, return_pct: 2, status: 'ok', missing_symbols: [] },
      { date: '2026-01-07', nav: 1_050_000, cash: 500_000, holdings_value: 550_000, return_pct: 5, status: 'ok', missing_symbols: [] },
    ],
    [
      { date: '2026-01-05', nav: 1_000_000, cash: 600_000, holdings_value: 400_000, return_pct: 0, status: 'ok', missing_symbols: [] },
      { date: '2026-01-06', nav: 1_030_000, cash: 600_000, holdings_value: 430_000, return_pct: 3, status: 'ok', missing_symbols: [] },
      { date: '2026-01-07', nav: 1_060_000, cash: 600_000, holdings_value: 460_000, return_pct: 6, status: 'ok', missing_symbols: [] },
    ],
  );
  // Actual path must have two separate `M` commands because 2026-01-06 is insufficient_evidence (never bridges/fabricates!)
  assert.equal((geom.actualPath.match(/\bM/g) || []).length, 2);
  assert.equal((geom.simPath.match(/\bM/g) || []).length, 1);
  assert.equal((geom.cfPath.match(/\bM/g) || []).length, 1);

  const shortfallSummary = helpers.summarizeShortfallKpi({
    summary: {
      min_available_cash: -20_000,
      min_available_date: '2026-01-08',
      ending_available_cash: 15_000,
      shortfall_dates: ['2026-01-08', '2026-01-09'],
      shortfall_count: 2,
      max_shortfall_amount: 20_000,
      total_pending_settlement: 45_000,
      total_expected_dividends: 12_500,
      total_planned_withdrawals: 185_000,
      withdrawal_covered: false,
    },
  });
  assert.equal(shortfallSummary.hasShortfall, true);
  assert.match(shortfallSummary.headline, /-20,000\.00/);
  assert.match(shortfallSummary.subline, /2 天缺口/);
});
