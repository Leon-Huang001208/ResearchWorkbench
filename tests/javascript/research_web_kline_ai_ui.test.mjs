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
const BAR_TSX = path.join(UI_SRC, 'vibe/KlineAiDrawBar.tsx');
const DRAWER_TSX = path.join(UI_SRC, 'vibe/KlineSignalDrawer.tsx');
const KLINE_CSS = path.join(UI_SRC, 'styles/vibe-kline-ai.css');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');

async function loadPureModule(filePath, stopMarker, extraPreamble = '') {
  const raw = fs.readFileSync(filePath, 'utf8');
  const idx = raw.indexOf(stopMarker);
  assert.ok(idx > 0, `Could not find ${stopMarker} in ${filePath}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '')
    .replace(/^export\s+type\s+\{[\s\S]*?\}\s+from\s+['"][^'"]+['"];\s*$/gm, '');
  const jsCode = `${extraPreamble}\n${stripTypeScriptTypes(headerSlice)}`;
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

const SAMPLE_PAYLOAD = {
  symbol: '603919.SH',
  name: '金徽酒',
  as_of: '2026-12-31',
  lookback: 250,
  latest_date: '2026-12-31',
  latest_close: 19.65,
  elapsed_ms: 42.3,
  support_resistance: [
    {
      id: 'res-1',
      kind: 'resistance',
      label: '强阻力',
      price: 21.8,
      band_low: 21.55,
      band_high: 22.05,
      touches: 4,
      last_touch_date: '2026-11-18',
      strength_score: 0.91,
    },
    {
      id: 'sup-1',
      kind: 'support',
      label: '近支撑',
      price: 18.9,
      band_low: 18.7,
      band_high: 19.1,
      touches: 3,
      last_touch_date: '2026-12-22',
      strength_score: 0.85,
    },
  ],
  bos_points: [
    {
      id: 'bos-1',
      date: '2026-10-14',
      price: 20.45,
      direction: 'bullish',
      label: 'BOS+',
      ref_swing_date: '2026-09-02',
      ref_price: 20.2,
    },
    {
      id: 'bos-2',
      date: '2026-12-08',
      price: 19.15,
      direction: 'bearish',
      label: 'BOS-',
      ref_swing_date: '2026-11-05',
      ref_price: 19.3,
    },
  ],
  fvg_zones: [
    {
      id: 'fvg-1',
      direction: 'bullish',
      start_date: '2026-10-12',
      end_date: '2026-12-31',
      low: 19.4,
      high: 19.75,
      filled: false,
      filled_date: null,
      label: '未回补 FVG',
    },
  ],
  order_blocks: [
    {
      id: 'ob-1',
      direction: 'bullish',
      date: '2026-10-10',
      end_date: '2026-12-31',
      low: 18.6,
      high: 19.0,
      label: '放量多头订单块',
    },
  ],
  indicators: {
    rsi14: 48.2,
    weekly_rsi14: 51.4,
    macd: 0.12,
    ma20: 19.8,
    ma60: 20.1,
    ma200: 19.25,
    above_ma200: true,
    close: 19.65,
  },
  timing_zones: [
    {
      id: 'tz-1',
      start_date: '2026-10-08',
      end_date: '2026-11-20',
      regime: 'bullish',
      score: 76.5,
      label: '放量趋势偏多带',
      trigger_reason: '周线站稳 MA200 且量能突破前高',
      factor_breakdown: [
        { category: '趋势', name: 'MA200 偏离度', value: 2.08, unit: '%', contrib: 18.4 },
        { category: '动量', name: '日线 RSI(14)', value: 62.1, contrib: 11.2 },
      ],
      division_verdicts: [
        { division: 'total', label: '总量研究组', stance: '中性偏多', confidence: 0.72, pit_note: 'ERP 分位处于历史 68% 区间' },
        { division: 'redteam', label: '独立红队', stance: '提示回撤风险', confidence: 0.61, pit_note: '21.8 附近历史套牢盘密集' },
      ],
    },
    {
      id: 'tz-2',
      start_date: '2026-11-21',
      end_date: '2026-12-31',
      regime: 'cautious',
      score: 52.0,
      label: '缩量震荡观察带',
      trigger_reason: '靠近前高阻力后缩量回踩',
      factor_breakdown: [],
      division_verdicts: [],
    },
  ],
  thinking_steps: [
    '扫描近 250 根真实日线与周线结构 (PIT 截至 2026-12-31)',
    '识别 1 个强阻力、1 个近支撑、2 处 BOS 结构突破与 1 个未回补 FVG',
  ],
  key_levels_summary: [
    '当前价 19.65 贴近近支撑 18.90；跌破 18.90 易回探 18.60 订单块',
    '放量站上 21.80 卖方压力才算松动',
  ],
  bars_preview: [
    { date: '2026-10-08', close: 19.1 },
    { date: '2026-10-14', close: 20.45 },
    { date: '2026-11-18', close: 21.6 },
    { date: '2026-12-08', close: 19.15 },
    { date: '2026-12-31', close: 19.65 },
  ],
  accuracy_stats: {
    lookback_bars: 250,
    support_bounce: { trials: 9, win_rate_pct: 66.7, avg_fwd_10d_pct: 3.45 },
    resistance_reject: { trials: 7, win_rate_pct: 57.1, avg_fwd_10d_pct: -2.18 },
    bos_bullish: { trials: 4, win_rate_pct: 75.0, avg_fwd_20d_pct: 5.12 },
    bos_bearish: { trials: 0, win_rate_pct: null, avg_fwd_20d_pct: null },
    fvg_fill_rate_pct: 71.4,
    honesty_note: '样本数小于 10 次的结构仅作参考，不可外推高胜率。',
  },
};

test('KlineAiDrawBar: buildEChartsAiDrawOverlay generates exact markLine/markArea/markPoint, respects layer toggles & clears cleanly', async () => {
  const barMod = await loadPureModule(
    BAR_TSX,
    'export function KlineAiDrawBar(',
    'const drawerRegimeMeta = (r) => ({ label: r || "", toneClass: "" });',
  );

  const full = barMod.buildEChartsAiDrawOverlay(SAMPLE_PAYLOAD, barMod.DEFAULT_KLINE_AI_LAYERS);
  assert.equal(full.seriesId, 'rwb-kline-ai-overlay');
  assert.equal(full.hasOverlay, true);

  // markLine: 2 support/resistance + 1 MA200 = 3
  assert.equal(full.counts.supportResistance, 2);
  assert.equal(full.counts.ma200, 1);
  assert.equal(full.markLine.data.length, 3);
  assert.equal(full.markLine.data[0].yAxis, 21.8);
  assert.equal(full.markLine.data[1].yAxis, 18.9);
  assert.equal(full.markLine.data[2].name, 'MA200');
  assert.equal(full.markLine.data[2].yAxis, 19.25);

  // markArea: 2 timingZones + 2 sr_bands + 1 fvg + 1 orderBlock = 6
  assert.equal(full.counts.timingZones, 2);
  assert.equal(full.counts.fvgZones, 1);
  assert.equal(full.counts.orderBlocks, 1);
  assert.equal(full.markArea.data.length, 6);
  assert.equal(full.markArea.data[0][0].zoneId, 'tz-1');
  assert.equal(full.markArea.data[0][0].xAxis, '2026-10-08');
  assert.equal(full.markArea.data[0][1].xAxis, '2026-11-20');

  // markPoint: 2 BOS points
  assert.equal(full.counts.bosPoints, 2);
  assert.equal(full.markPoint.data.length, 2);
  assert.deepEqual(full.markPoint.data[0].coord, ['2026-10-14', 20.45]);
  assert.equal(full.markPoint.data[0].symbolRotate, 0);
  assert.equal(full.markPoint.data[1].symbolRotate, 180);

  // Series wrapper ready for ECharts setOption({ series: [overlay.series] }, false)
  assert.equal(full.series.id, 'rwb-kline-ai-overlay');
  assert.equal(full.series.type, 'line');
  assert.equal(full.series.xAxisIndex, 0);
  assert.equal(full.series.yAxisIndex, 0);

  // Layer toggling: disable timingZones, fvg, orderBlocks, ma200 -> only S/R + BOS remain
  const partial = barMod.buildEChartsAiDrawOverlay(SAMPLE_PAYLOAD, {
    timingZones: false,
    supportResistance: true,
    bos: true,
    fvg: false,
    orderBlocks: false,
    ma200: false,
  });
  assert.equal(partial.hasOverlay, true);
  assert.equal(partial.counts.timingZones, 0);
  assert.equal(partial.counts.fvgZones, 0);
  assert.equal(partial.counts.orderBlocks, 0);
  assert.equal(partial.counts.ma200, 0);
  assert.equal(partial.markLine.data.length, 2);
  assert.equal(partial.markArea.data.length, 2); // 2 SR bands only
  assert.equal(partial.markPoint.data.length, 2);

  // Turning off ALL layers returns completely empty overlay
  const allOff = barMod.buildEChartsAiDrawOverlay(SAMPLE_PAYLOAD, {
    timingZones: false,
    supportResistance: false,
    bos: false,
    fvg: false,
    orderBlocks: false,
    ma200: false,
  });
  assert.equal(allOff.hasOverlay, false);
  assert.equal(allOff.markLine.data.length, 0);
  assert.equal(allOff.markArea.data.length, 0);
  assert.equal(allOff.markPoint.data.length, 0);

  // Clearing (payload = null) returns completely empty overlay
  const cleared = barMod.buildEChartsAiDrawOverlay(null, barMod.DEFAULT_KLINE_AI_LAYERS);
  assert.equal(cleared.hasOverlay, false);
  assert.equal(cleared.markLine.data.length, 0);
  assert.equal(cleared.markArea.data.length, 0);
  assert.equal(cleared.markPoint.data.length, 0);

  // Date snapping onto xAxisDates when non-trading date is given
  const snapped = barMod.buildEChartsAiDrawOverlay(SAMPLE_PAYLOAD, barMod.DEFAULT_KLINE_AI_LAYERS, {
    xAxisDates: ['2026-10-08', '2026-10-12', '2026-10-14', '2026-11-18', '2026-12-08', '2026-12-30'],
  });
  assert.equal(snapped.markArea.data[0][1].xAxis, '2026-11-18', '2026-11-20 snaps to prior trading date 2026-11-18');

  // applyOverlayToChartInstance calls setOption cleanly and ignores null/disposed instances
  const calls = [];
  const fakeChart = {
    isDisposed: () => false,
    setOption: (opt, notMerge) => calls.push({ opt, notMerge }),
  };
  assert.equal(barMod.applyOverlayToChartInstance(fakeChart, full), true);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].notMerge, false);
  assert.equal(calls[0].opt.series[0].id, 'rwb-kline-ai-overlay');

  assert.equal(barMod.applyOverlayToChartInstance(null, cleared), false);
  assert.equal(barMod.applyOverlayToChartInstance({ isDisposed: () => true, setOption: () => {} }, cleared), false);
});

test('KlineAiDrawBar & KlineSignalDrawer: pure helpers, backend layer mapping, accuracy null-safety & FinGPT prompt builder', async () => {
  const barMod = await loadPureModule(
    BAR_TSX,
    'export function KlineAiDrawBar(',
    'const drawerRegimeMeta = (r) => ({ label: r || "", toneClass: "" });',
  );
  const drawerMod = await loadPureModule(DRAWER_TSX, 'export function KlineSignalDrawer(');

  assert.equal(
    barMod.buildKlineAiUrl('603919.SH', '2026-06-30', 180),
    '/api/research/f5-kline/603919.SH/ai-draw?lookback=180&as_of=2026-06-30',
  );
  assert.equal(
    barMod.buildKlineAiUrl('510300.SH'),
    '/api/research/f5-kline/510300.SH/ai-draw?lookback=250',
  );

  // Backend deterministic prompt layer filtering
  const filtered = barMod.applyBackendActiveLayers(['support_resistance', 'fvg']);
  assert.deepEqual(filtered, {
    timingZones: false,
    supportResistance: true,
    bos: false,
    fvg: true,
    orderBlocks: false,
    ma200: false,
  });
  assert.deepEqual(barMod.applyBackendActiveLayers(['all']), barMod.DEFAULT_KLINE_AI_LAYERS);

  // Normalization wraps both raw, { data: ... }, and nested backend engine.py { compute_ms, indicators: { latest, series } }
  const norm = barMod.normalizeKlineAiPayload({ data: SAMPLE_PAYLOAD });
  assert.equal(norm.symbol, '603919.SH');
  assert.equal(norm.support_resistance.length, 2);
  assert.equal(norm.accuracy_stats.support_bounce.trials, 9);

  const backendShape = barMod.normalizeKlineAiPayload({
    symbol: '603919.SH',
    compute_ms: 89.42,
    active_layers: ['support_resistance', 'fvg_zones'],
    indicators: {
      latest: {
        rsi14: 43.89,
        weekly_rsi14: 46.47,
        macd_dif: -0.2,
        macd_dea: 0.1,
        macd_hist: -0.49,
        ma20: 16.5,
        ma60: 16.9,
        ma200: 17.1874,
        above_ma200: false,
        close: 16.14,
      },
      series: {
        dates: ['2026-12-29', '2026-12-30', '2026-12-31'],
        close: [16.05, 16.1, 16.14],
        ma200: [17.2, 17.19, 17.1874],
      },
    },
  });
  assert.equal(backendShape.elapsed_ms, 89.42);
  assert.equal(backendShape.indicators.rsi14, 43.89);
  assert.equal(backendShape.indicators.weekly_rsi14, 46.47);
  assert.equal(backendShape.indicators.ma200, 17.1874);
  assert.equal(backendShape.bars_preview.length, 3);
  assert.equal(backendShape.bars_preview[2].close, 16.14);
  const backendOverlay = barMod.buildEChartsAiDrawOverlay(backendShape, barMod.DEFAULT_KLINE_AI_LAYERS);
  assert.equal(backendOverlay.counts.ma200, 1);
  assert.equal(backendOverlay.markLine.data[0].yAxis, 17.1874);
  assert.equal(barMod.buildInlineWaveGeometry(backendShape).polylinePoints.split(' ').length, 3);

  // Inline wave geometry
  const wave = barMod.buildInlineWaveGeometry(SAMPLE_PAYLOAD);
  assert.equal(wave.segments.length, 2);
  assert.equal(wave.markers.length, 2);
  assert.equal(wave.polylinePoints.split(' ').length, 5);

  // Accuracy stats formatting: NEVER fabricate stats when trials == 0 or null
  const validBucket = drawerMod.formatAccuracyBucket(SAMPLE_PAYLOAD.accuracy_stats.support_bounce, '10日');
  assert.equal(validBucket.hasTrials, true);
  assert.equal(validBucket.primary, '66.7%');
  assert.match(validBucket.detail, /9次/);
  assert.match(validBucket.detail, /\+3\.45%/);

  const zeroTrialsBucket = drawerMod.formatAccuracyBucket(SAMPLE_PAYLOAD.accuracy_stats.bos_bearish, '20日');
  assert.equal(zeroTrialsBucket.hasTrials, false);
  assert.equal(zeroTrialsBucket.primary, '--');
  assert.equal(zeroTrialsBucket.detail, '0 次样本');

  const nullBucket = drawerMod.formatAccuracyBucket(null, '10日');
  assert.equal(nullBucket.primary, '--');

  // FinGPT Ask prompt builder
  const prompt = drawerMod.buildSignalAskPrompt('603919.SH', SAMPLE_PAYLOAD.timing_zones[0], SAMPLE_PAYLOAD);
  assert.match(prompt, /金徽酒 \(603919\.SH\)/);
  assert.match(prompt, /2026-10-08 至 2026-11-20/);
  assert.match(prompt, /MA200 偏离度=2\.08%/);
  assert.match(prompt, /总量研究组\(中性偏多\)/);
  assert.match(prompt, /强阻力 21\.80/);
});

test('KlineAiDrawBar & KlineSignalDrawer: TSX exports, V3 guardrails, Rules of Hooks, registered ShellIcons & size budget', () => {
  const barSrc = fs.readFileSync(BAR_TSX, 'utf8');
  const drawerSrc = fs.readFileSync(DRAWER_TSX, 'utf8');
  const combinedBytes = Buffer.byteLength(barSrc, 'utf8') + Buffer.byteLength(drawerSrc, 'utf8');
  assert.ok(combinedBytes < 140 * 1024, `Combined TSX (${combinedBytes} B) must stay well under 190 KiB`);

  // Dual named + default exports
  assert.match(barSrc, /export function KlineAiDrawBar\(/);
  assert.match(barSrc, /export default KlineAiDrawBar;/);
  assert.match(barSrc, /export function buildEChartsAiDrawOverlay\(/);
  assert.match(drawerSrc, /export function KlineSignalDrawer\(/);
  assert.match(drawerSrc, /export default KlineSignalDrawer;/);

  // Required user-facing labels (#418 + #420 zero-LLM-hype refinement)
  assert.match(barSrc, /结构与择时标注/);
  assert.match(barSrc, /清除标注/);
  assert.match(barSrc, /纯代码确定性计算 · 0 Token/);
  assert.match(barSrc, /历史命中率实证（纯代码 PIT）/);
  assert.match(barSrc, /阶段择时带/);
  assert.match(barSrc, /支撑阻力/);
  assert.match(barSrc, /BOS 结构/);
  assert.match(barSrc, /FVG 缺口/);
  assert.match(barSrc, /订单块/);
  assert.match(barSrc, /200日线/);
  assert.match(barSrc, /\/api\/research\/f5-kline/);
  assert.match(barSrc, /'X-Research-User-Action': '\?1'/);

  // Drawer 3 modules + FinGPT select-to-ask handoff
  assert.match(drawerSrc, /模块 1 · 背后量化因子拆解/);
  assert.match(drawerSrc, /模块 2 · 各大组严格 PIT 裁决回放/);
  assert.match(drawerSrc, /模块 3 · 关键支撑 \/ 阻力位清单/);
  assert.match(drawerSrc, /在 FinGPT 追问/);
  assert.match(drawerSrc, /rwb:select-to-ask/);

  const registeredIcons = extractRegisteredIconNames();

  for (const [name, src] of [
    ['KlineAiDrawBar.tsx', barSrc],
    ['KlineSignalDrawer.tsx', drawerSrc],
  ]) {
    // Forbidden patterns
    assert.doesNotMatch(src, /GlassCard/, `${name}: zero GlassCard allowed`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name}: zero dangerouslySetInnerHTML allowed`);
    assert.doesNotMatch(src, /\.innerHTML\b/, `${name}: zero innerHTML allowed`);
    assert.doesNotMatch(src, /\bwindow\.(?:alert|confirm|prompt)\b/, `${name}: zero native dialogs allowed`);
    assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, `${name}: zero hardcoded hex colors in TSX`);

    // Every ShellIcon name must be registered in icons.tsx
    const usedIcons = [...src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(usedIcons.length > 0, `${name}: expected registered ShellIcon usage`);
    for (const iconName of usedIcons) {
      assert.ok(
        registeredIcons.has(iconName),
        `${name}: ShellIcon "${iconName}" is not registered in icons.tsx`,
      );
    }
  }

  // React Rules of Hooks: no hooks after return ( inside either component
  for (const [name, src, marker] of [
    ['KlineAiDrawBar.tsx', barSrc, 'export function KlineAiDrawBar('],
    ['KlineSignalDrawer.tsx', drawerSrc, 'export function KlineSignalDrawer('],
  ]) {
    const compBody = src.slice(src.indexOf(marker));
    const returnIdx = compBody.indexOf('\n  return (');
    assert.ok(returnIdx > 0, `${name}: expected main JSX return`);
    assert.doesNotMatch(
      compBody.slice(returnIdx),
      /\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
      `${name}: zero hooks allowed after return`,
    );
  }
});

test('vibe-kline-ai.css: 0 bare px > 3px, 0 bare hex/rgb colors, 0 pills/dots, Module 8 aria-pressed & dual reduced-motion', () => {
  const raw = fs.readFileSync(KLINE_CSS, 'utf8');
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

  // UI_STANDARDS §1.4 / Module 8: aria-pressed layer/segmented toggles must use pure luminance (no border/fog box)
  const activeRuleMatch = css.match(/\.vibe-kline-layer-btn\.is-active,[\s\S]*?\{([^}]*)\}/);
  assert.ok(activeRuleMatch, 'Expected .vibe-kline-layer-btn.is-active rule');
  assert.doesNotMatch(
    activeRuleMatch[1],
    /border|background/,
    'Active aria-pressed layer toggle must not draw an accent border or fog box',
  );

  // Scoped CSS guardrail: zero unscoped global .is-* selectors
  assert.doesNotMatch(
    css,
    /(?:^|\n)\s*\.is-[a-z-]+\s*(?:,|\{)/,
    'All .is-* utility selectors must be scoped under .vibe-kline-bar / .vibe-kline-drawer',
  );
});
