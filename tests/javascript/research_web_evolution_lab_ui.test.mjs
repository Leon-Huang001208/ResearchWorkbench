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
const PANEL_TSX = path.join(UI_SRC, 'vibe/EvolutionLabPanel.tsx');
const PANEL_CSS = path.join(UI_SRC, 'styles/vibe-evolution-lab.css');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');

async function loadPureHelpers() {
  const raw = fs.readFileSync(PANEL_TSX, 'utf8');
  const marker = 'export function EvolutionLabPanel(';
  const idx = raw.indexOf(marker);
  assert.ok(idx > 0, `Could not find ${marker} in ${PANEL_TSX}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

function extractRegisteredIconNames() {
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');
  const start = iconsSrc.indexOf('const ICON_ELEMENTS');
  const end = iconsSrc.indexOf('export function cleanHarnessDisplayName');
  assert.ok(start >= 0 && end > start, 'Could not locate ICON_ELEMENTS map in icons.tsx');
  const block = iconsSrc.slice(start, end);
  const names = new Set();
  for (const match of block.matchAll(/^\s{2}([a-zA-Z0-9_]+)\s*:/gm)) {
    names.add(match[1]);
  }
  return names;
}

test('EvolutionLab UI: pure formatting, verdict, normalization & KPI resolution helpers', async () => {
  const mod = await loadPureHelpers();

  assert.equal(mod.API_BASE, '/api/research/evolution-lab');
  assert.deepEqual(
    mod.SUB_TABS.map((t) => t.label),
    ['进化对比与曲线', '四联实证图', '红队复盘与拐点穿透'],
  );
  assert.deepEqual(Array.from(mod.HORIZON_OPTIONS), [5, 20, 60]);

  assert.equal(mod.formatPct(0.1425, true), '+14.25%');
  assert.equal(mod.formatPct(-0.083, true), '-8.30%');
  assert.equal(mod.formatPct(0.1425, false), '14.25%');
  assert.equal(mod.formatPct(null), '--');

  assert.equal(mod.formatPctPoint(11.4, true), '+11.40%');
  assert.equal(mod.formatPctPoint(-6.2, true), '-6.20%');
  assert.equal(mod.formatPctPoint(11.4, false), '11.40%');
  assert.equal(mod.formatPctPoint(undefined), '--');

  assert.equal(mod.formatNum(1.2345, 2, true), '+1.23');
  assert.equal(mod.formatNum(-0.5, 2, false), '-0.50');
  assert.equal(mod.formatNum(Number.NaN), '--');

  assert.equal(mod.toneClassForValue(0.01), 'vibe-evo-tone-up');
  assert.equal(mod.toneClassForValue(-0.01), 'vibe-evo-tone-down');
  assert.equal(mod.toneClassForValue(0), 'vibe-evo-tone-muted');

  assert.deepEqual(mod.verdictDisplay('promoted_candidate'), { label: '晋级候选', tone: 'success' });
  assert.deepEqual(mod.verdictDisplay('rejected_overfit'), { label: '过拟合淘汰', tone: 'danger' });
  assert.deepEqual(mod.verdictDisplay('observe'), { label: '待观察', tone: 'warning' });
  assert.deepEqual(mod.outcomeDisplay('win'), { label: '胜', tone: 'success' });
  assert.deepEqual(mod.outcomeDisplay('avoided'), { label: '规避', tone: 'warning' });
  assert.deepEqual(mod.outcomeDisplay('loss'), { label: '亏', tone: 'danger' });

  const samplePilot = {
    pilot_id: 'pilot_a_dividend',
    title: '试点 A · 中证红利 H00922',
    best_version_id: 'v2',
    versions: [
      {
        id: 'bh',
        label: '买入持有 BH',
        role: 'benchmark',
        verdict: 'benchmark',
        vault: { ann_return: 0.06, max_drawdown: -0.18, sharpe: 0.52 },
      },
      {
        id: 'v1',
        label: 'V1 基准',
        role: 'champion',
        verdict: 'baseline',
        vault: { ann_return: 0.08, max_drawdown: -0.14, sharpe: 0.78 },
      },
      {
        id: 'v2',
        label: 'V2 挑战者',
        role: 'challenger',
        verdict: 'promoted_candidate',
        verdict_reason: '2025-2026 金库年收益与回撤双优',
        vault: { ann_return: 0.125, max_drawdown: -0.095, sharpe: 1.21 },
      },
    ],
  };

  assert.equal(mod.normalizePilotsResponse({ pilots: [samplePilot] }).length, 1);
  assert.equal(mod.normalizePilotsResponse({ pilot_a: samplePilot }).length, 1);
  assert.equal(mod.normalizePilotsResponse([samplePilot]).length, 1);
  assert.equal(mod.normalizePilotRunResponse({ pilot: samplePilot })?.pilot_id, 'pilot_a_dividend');
  assert.equal(mod.normalizePilotRunResponse(samplePilot)?.pilot_id, 'pilot_a_dividend');

  const kpis = mod.resolveHeroKpis(samplePilot);
  assert.equal(kpis.bestId, 'v2');
  assert.ok(Math.abs(kpis.vaultBestAnnPct - 12.5) < 1e-6);
  assert.ok(Math.abs(kpis.vaultExcessAnnPct - 6.5) < 1e-6);
  assert.ok(Math.abs(kpis.vaultDdImprovePct - 8.5) < 1e-6);
  assert.equal(kpis.verdict, 'promoted_candidate');

  // Honest rejected_overfit case must never be glossed over
  const overfitPilot = {
    pilot_id: 'pilot_b_national_etf',
    title: '试点 B · 国家队宽基 ETF 净申赎',
    best_version_id: 'v2',
    versions: [
      { id: 'bh', label: '买入持有 BH', vault: { ann_return: 0.11, max_drawdown: -0.15 } },
      {
        id: 'v2',
        label: 'V2 挑战者',
        verdict: 'rejected_overfit',
        verdict_reason: '验证期表现优异但金库年跑输基准',
        vault: { ann_return: 0.04, max_drawdown: -0.16 },
      },
    ],
  };
  const overfitKpis = mod.resolveHeroKpis(overfitPilot);
  assert.equal(overfitKpis.verdict, 'rejected_overfit');
  assert.ok(overfitKpis.vaultExcessAnnPct < 0);
  assert.ok(overfitKpis.vaultDdImprovePct < 0);

  // schemas.py contract: best_id, overall_verdict, verdict_headline & array pit_evidence
  const schemaPilot = {
    pilot_id: 'pilot_a_dividend',
    title: '试点 A · 中证红利 H00922',
    best_id: 'v3',
    overall_verdict: 'observe',
    verdict_headline: 'V3 样本外略胜 V1 但仍跑输买入持有，维持观察',
    versions: [
      { id: 'bh', label: '买入持有 BH', vault: { ann_return: 0.0489, max_drawdown: -0.1444 } },
      { id: 'v1', label: 'V1 基准', vault: { ann_return: -0.0239, max_drawdown: -0.1277 } },
      { id: 'v3', label: 'V3 挑战者', verdict: 'observe', vault: { ann_return: -0.0202, max_drawdown: -0.1492 } },
    ],
  };
  const schemaKpis = mod.resolveHeroKpis(schemaPilot);
  assert.equal(schemaKpis.bestId, 'v3');
  assert.equal(schemaKpis.verdict, 'observe');
  assert.equal(schemaKpis.verdictReason, 'V3 样本外略胜 V1 但仍跑输买入持有，维持观察');

  const arrayCrit = mod.normalizeRedTeamCritique({
    id: 'rt-1',
    title: '2024 高拥挤滞后回撤',
    start_date: '2024-05-21',
    end_date: '2024-11-22',
    impact_pct: -10.44,
    v1_action: '满仓持有',
    addressed_by: ['V2', 'V3'],
    pit_evidence: [
      { name: 'PB_LF 分位', value: 0.91, contrib: -14.2 },
      { name: '股息利差 Z', value: -0.65, contrib: -6.0 },
    ],
    evolution_hypothesis: '引入 PB_LF 估值上限与拥挤度刹车降低高位持仓暴露',
  });
  assert.equal(arrayCrit.dateLabel, '2024-05-21 ~ 2024-11-22');
  assert.equal(arrayCrit.impactPct, -10.44);
  assert.equal(arrayCrit.v1Action, '满仓持有');
  assert.equal(arrayCrit.addressedBy, 'V2 / V3');
  assert.equal(arrayCrit.pitEvidenceText, null);
  assert.equal(arrayCrit.pitEvidenceFactors.length, 2);
  assert.equal(arrayCrit.pitEvidenceFactors[0].name, 'PB_LF 分位');
  assert.equal(arrayCrit.hypothesisText, '引入 PB_LF 估值上限与拥挤度刹车降低高位持仓暴露');

  const strCrit = mod.normalizeRedTeamCritique({
    date_range: '2024-07-15..2024-07-23',
    drawdown_pct: -2.7,
    pit_evidence: '除息日利差跳变引发短期假突破',
    hypothesis: '增加滞回缓冲区抑制单日噪声',
  });
  assert.equal(strCrit.impactPct, -2.7);
  assert.equal(strCrit.pitEvidenceText, '除息日利差跳变引发短期假突破');
  assert.equal(strCrit.pitEvidenceFactors.length, 0);
  assert.equal(strCrit.hypothesisText, '增加滞回缓冲区抑制单日噪声');
});

test('EvolutionLab UI: pure SVG geometry builders (equity, kline timing, bars, sparkline & FinGPT prompt)', async () => {
  const mod = await loadPureHelpers();

  const curves = [
    { date: '2022-01-04', split: 'train', bh_nav: 1.0, v1_nav: 1.0, v2_nav: 1.0, bh_dd: 0, best_dd: 0 },
    { date: '2023-06-30', split: 'train', bh_nav: 1.12, v1_nav: 1.16, v2_nav: 1.21, bh_dd: -0.06, best_dd: -0.03 },
    { date: '2024-03-29', split: 'val', bh_nav: 1.08, v1_nav: 1.14, v2_nav: 1.24, bh_dd: -0.11, best_dd: -0.04 },
    { date: '2025-06-30', split: 'vault', bh_nav: 1.18, v1_nav: 1.22, v2_nav: 1.38, bh_dd: -0.08, best_dd: -0.02 },
    { date: '2026-12-22', split: 'vault', bh_nav: 1.25, v1_nav: 1.30, v2_nav: 1.52, bh_dd: -0.05, best_dd: -0.01 },
  ];
  const eq = mod.buildEquitySvgGeometry(curves, 'v2');
  assert.equal(eq.bhPoints.split(' ').length, 5);
  assert.equal(eq.v1Points.split(' ').length, 5);
  assert.equal(eq.bestPoints.split(' ').length, 5);
  assert.ok(eq.bestDdAreaPath.startsWith('M ') && eq.bestDdAreaPath.endsWith(' Z'));
  assert.equal(eq.splitDividers.length, 2, 'Should emit train|val and val|vault vertical dividers');
  assert.deepEqual(
    eq.splitSpans.map((s) => s.label),
    ['训练期', '验证期', '金库盲考'],
  );

  // Empty curves guard
  const emptyEq = mod.buildEquitySvgGeometry([], 'v2');
  assert.equal(emptyEq.bhPoints, '');
  assert.equal(emptyEq.splitDividers.length, 0);

  const kline = [
    { date: '2023-01-03', close: 4800, score: 50, v1_pos: 0, best_pos: 0, split: 'train' },
    { date: '2023-06-01', close: 5100, score: 72, v1_pos: 1, best_pos: 1, split: 'train' },
    { date: '2024-02-01', close: 4950, score: 68, v1_pos: 1, best_pos: 1, split: 'val' },
    { date: '2024-09-01', close: 5300, score: 35, v1_pos: 1, best_pos: 0, split: 'val' },
    { date: '2025-05-01', close: 5600, score: 82, v1_pos: 1, best_pos: 1, split: 'vault' },
  ];
  const kl = mod.buildKlineTimingSvgGeometry(kline);
  assert.equal(kl.pricePoints.split(' ').length, 5);
  assert.equal(kl.bestBands.length, 2);
  assert.equal(kl.v1Bands.length, 1);
  assert.equal(kl.splitDividers.length, 2);

  const bars = mod.buildBarGeometry([
    { label: '<60', value: -1.4, subLabel: '胜42%' },
    { label: '60-79', value: 2.3, subLabel: '胜58%' },
    { label: '80+', value: 5.8, subLabel: '胜74%', isAdverse: false },
  ]);
  assert.equal(bars.bars.length, 3);
  assert.equal(bars.bars[0].isPositive, false);
  assert.equal(bars.bars[2].isPositive, true);
  assert.ok(bars.bars[0].y >= bars.zeroY - 0.1, 'Negative bar starts at zero baseline');
  assert.ok(bars.bars[2].y < bars.zeroY, 'Positive bar rises above zero baseline');

  const spark = mod.buildSparklineSvgGeometry([
    { date: '2024-01-02', close: 100 },
    { date: '2024-01-10', close: 106 },
    { date: '2024-01-20', close: 112 },
  ]);
  assert.equal(spark.points.split(' ').length, 3);
  assert.ok(spark.lastY < spark.firstY, 'Rising sparkline ends higher (smaller SVG y)');

  const prompt = mod.buildWaveAskPrompt(
    { pilot_id: 'pilot_a_dividend', title: '试点 A · 中证红利 H00922', versions: [] },
    {
      wave_id: 'w1',
      start_date: '2024-05-20',
      end_date: '2024-07-12',
      phase: '验证期高拥挤回撤',
      score: 41.5,
      v1_action: '满仓持有',
      best_action: '空仓规避',
      pit_factors: [{ name: 'PB_LF 分位', value: 0.92, contrib: -18 }],
      redteam_note: '股息利差收窄且红利相对全A拥挤度突破90%分位',
    },
  );
  assert.match(prompt, /试点 A · 中证红利 H00922/);
  assert.match(prompt, /2024-05-20 至 2024-07-12/);
  assert.match(prompt, /PB_LF 分位=0\.92/);
  assert.match(prompt, /股息利差收窄/);
});

test('EvolutionLab UI: TSX exports, V3 guardrails, Rules of Hooks, registered ShellIcons & size budget', () => {
  const src = fs.readFileSync(PANEL_TSX, 'utf8');
  const sizeBytes = Buffer.byteLength(src, 'utf8');
  assert.ok(sizeBytes < 150 * 1024, `TSX source (${sizeBytes} B) should stay lean well under 190 KiB`);

  // Dual export & fetchJson prop contract
  assert.match(src, /export function EvolutionLabPanel\(/);
  assert.match(src, /export default EvolutionLabPanel;/);
  assert.match(src, /fetchJson\?:\s*<T>\(path:\s*string,\s*init\?:\s*RequestInit\)\s*=>\s*Promise<T>/);
  assert.match(src, /\$\{API_BASE\}\/pilots/);
  assert.match(src, /\$\{API_BASE\}\/pilots\/\$\{encodeURIComponent\(activePilot\.pilot_id\)\}\/run/);

  // Required UI copy & structure
  assert.match(src, /零交易成本纯净回测/);
  assert.match(src, /金库盲考最优年化/);
  assert.match(src, /相对买入持有超额/);
  assert.match(src, /金库最大回撤改善/);
  assert.match(src, /进化判定结论/);
  assert.match(src, /入场阈值 \(entry_score\)/);
  assert.match(src, /滞回退出阈值 \(exit_score\)/);
  assert.match(src, /重新实证/);
  assert.match(src, /进化对比与曲线/);
  assert.match(src, /四联实证图/);
  assert.match(src, /红队复盘与拐点穿透/);
  assert.match(src, /在 FinGPT 追问/);
  assert.match(src, /data-evo-equity-svg=""/);
  assert.match(src, /data-evo-kline-svg=""/);
  assert.match(src, /data-evo-case-wall=""/);
  assert.match(src, /data-evo-wave-inspector=""/);

  // Strict forbidden patterns
  assert.doesNotMatch(src, /GlassCard/, 'Zero boxy GlassCard wrappers allowed');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'Zero dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'Zero innerHTML allowed');
  assert.doesNotMatch(src, /\bwindow\.(?:alert|confirm|prompt)\b/, 'Zero native dialogs allowed');
  assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, 'Zero hardcoded hex colors in TSX/SVG');

  // React Rules of Hooks: zero hooks after first early return inside component
  const compStart = src.indexOf('export function EvolutionLabPanel(');
  const compBody = src.slice(compStart);
  const firstEarlyReturn = compBody.indexOf('if (loading && pilots.length === 0)');
  assert.ok(firstEarlyReturn > 0, 'Expected early loading return in EvolutionLabPanel');
  assert.doesNotMatch(
    compBody.slice(firstEarlyReturn),
    /\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
    'Zero React hooks allowed after early returns',
  );

  // Every ShellIcon name used in EvolutionLabPanel.tsx must be registered in src/icons.tsx
  const registeredIcons = extractRegisteredIconNames();
  const usedIcons = [...src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(usedIcons.length > 0, 'Expected EvolutionLabPanel to use registered ShellIcon icons');
  for (const name of usedIcons) {
    assert.ok(
      registeredIcons.has(name),
      `ShellIcon "${name}" is not registered in app/research_web/ui_frontend/src/icons.tsx`,
    );
  }
});

test('EvolutionLab CSS: 0 bare px > 3px, 0 bare hex/rgb colors, 0 pills/dots & dual reduced-motion', () => {
  const raw = fs.readFileSync(PANEL_CSS, 'utf8');
  const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex colors allowed');
  assert.doesNotMatch(css, /\brgba?\s*\(/i, 'Zero bare rgb/rgba colors allowed');
  assert.doesNotMatch(css, /999px/, 'Zero pill radius 999px allowed');
  assert.doesNotMatch(css, /--radius-pill/, 'Zero --radius-pill capsules allowed');
  assert.doesNotMatch(css, /border-radius\s*:\s*50%/, 'Zero decorative circular dots allowed');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value in CSS: ${match[0]}`);
  }

  assert.match(css, /var\(--space-/);
  assert.match(css, /var\(--color-/);
  assert.match(css, /var\(--font-num\)/);
  assert.match(css, /var\(--radius-/);
  assert.match(css, /var\(--accent\)/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);

  // UI_STANDARDS §1.4 / Module 8: aria-pressed segmented controls must use pure luminance (no accent border/box)
  const segActiveMatch = css.match(/\.vibe-evo-seg-btn\.is-active[\s\S]*?\{([^}]*)\}/);
  assert.ok(segActiveMatch, 'Expected .vibe-evo-seg-btn.is-active rule');
  assert.doesNotMatch(
    segActiveMatch[1],
    /border-color|background/,
    'Segmented aria-pressed active state must not draw an accent border or fog box',
  );
});
