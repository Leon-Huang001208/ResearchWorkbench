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
const WORKSPACE_TSX = path.join(UI_SRC, 'rsi600/StrategyStudioWorkspace.tsx');
const WORKSPACE_CSS = path.join(UI_SRC, 'styles/rsi600-strategy-studio.css');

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

test('RSI600 Strategy Studio UI: pure helpers format honestly and compute SVG/canvas geometry', async () => {
  const {
    STUDIO_API_STRATEGIES,
    STUDIO_API_FACTORS,
    STUDIO_API_FACTORS_EVAL,
    STUDIO_API_ML_WALKFORWARD,
    STUDIO_API_SECTOR_BACKTEST,
    STUDIO_TOP_MODES,
    STRATEGY_VIEW_TABS,
    formatPct,
    formatDecimal,
    formatParamPreview,
    computeEdgeBezierPath,
    buildNavChartGeometry,
    normalizeFourDimWeights,
  } = await loadPureHelpers(WORKSPACE_TSX, 'StrategyStudioWorkspace');

  assert.equal(STUDIO_API_STRATEGIES, '/api/research/rsi-studio/strategies');
  assert.equal(STUDIO_API_FACTORS, '/api/research/rsi-studio/factors');
  assert.equal(STUDIO_API_FACTORS_EVAL, '/api/research/rsi-studio/factors/evaluate');
  assert.equal(STUDIO_API_ML_WALKFORWARD, '/api/research/rsi-studio/ml/walkforward');
  assert.equal(STUDIO_API_SECTOR_BACKTEST, '/api/research/rsi-studio/sector-rotation/backtest');

  assert.deepEqual(
    STUDIO_TOP_MODES.map((m) => m.label),
    ['策略五视图', '因子工厂', 'ML 滚动验证', '行业轮动复现'],
  );
  assert.deepEqual(
    STRATEGY_VIEW_TABS.map((t) => t.label),
    ['自然语言', '节点画布', '参数表单', '专业代码', '实验结果'],
  );

  assert.equal(formatPct(null), '--');
  assert.equal(formatPct(undefined), '--');
  assert.equal(formatPct(0.1234), '+12.34%');
  assert.equal(formatPct(-0.052), '-5.20%');
  assert.equal(formatPct(0.5, false), '50.00%');
  assert.equal(formatDecimal(null), '--');
  assert.equal(formatDecimal(0.12345, 3), '0.123');
  assert.equal(formatParamPreview({}), '默认参数');
  assert.equal(formatParamPreview({ top_k: 3, fee_bps: 15 }), 'top_k=3 · fee_bps=15');

  const edgeGeom = computeEdgeBezierPath({ x: 40, y: 80 }, { x: 300, y: 160 });
  assert.ok(edgeGeom.path.startsWith('M 228 118 C '));
  assert.ok(edgeGeom.midX > 228 && edgeGeom.midX < 300);

  const navGeom = buildNavChartGeometry([
    {
      period: '2025-02',
      signal_period: '2025-01',
      strategy_nav: 1.02,
      benchmark_nav: 1.01,
      strategy_return: 0.02,
      benchmark_return: 0.01,
      excess_return: 0.01,
      turnover: 0.5,
    },
    {
      period: '2025-03',
      signal_period: '2025-02',
      strategy_nav: 1.08,
      benchmark_nav: 1.03,
      strategy_return: 0.0588,
      benchmark_return: 0.0198,
      excess_return: 0.039,
      turnover: 0.33,
    },
  ]);
  assert.equal(navGeom.yTicks.length, 3);
  assert.equal(navGeom.xTicks.length, 2);
  assert.ok(navGeom.strategyPoints.includes(','));
  assert.ok(navGeom.benchmarkPoints.includes(','));

  const normW = normalizeFourDimWeights({
    prosperity: 3,
    earnings_revision: 3,
    valuation_pct: 2,
    momentum: 2,
  });
  assert.equal(normW.prosperity, 0.3);
  assert.equal(normW.earnings_revision, 0.3);
  assert.equal(normW.valuation_pct, 0.2);
  assert.equal(normW.momentum, 0.2);
});

test('RSI600 Strategy Studio UI: TSX structure and V3 ultra-minimalist CSS zero-debt contract', () => {
  const tsx = fs.readFileSync(WORKSPACE_TSX, 'utf8');
  const css = fs.readFileSync(WORKSPACE_CSS, 'utf8');

  // Named + default export for React.lazy
  assert.match(tsx, /export function StrategyStudioWorkspace\s*\(/);
  assert.match(tsx, /export default StrategyStudioWorkspace;/);

  // Interactive canvas, factor factory, ML walkforward, sector rotation & reuse provenance
  assert.ok(tsx.includes('data-testid="rsi-dag-canvas"'));
  assert.ok(tsx.includes('节点检查器'));
  assert.ok(tsx.includes('添加节点'));
  assert.ok(tsx.includes('执行截面评测'));
  assert.ok(tsx.includes('运行滚动验证'));
  assert.ok(tsx.includes('严格时间隔离与 Holdout 保护'));
  assert.ok(tsx.includes('data-testid="rsi-sector-nav-svg"'));
  assert.ok(tsx.includes('二期多资产组件复用溯源'));

  // Forbidden anti-patterns in TSX
  assert.doesNotMatch(tsx, /dangerouslySetInnerHTML|innerHTML/);
  assert.doesNotMatch(tsx, /<GlassCard\b/);

  // Forbidden anti-patterns in CSS: zero pills, zero bare hex/rgb/rgba, zero bare px > 3px
  const cssNoComments = css.replace(/\/\*[\s\S]*?\*\//g, '');
  assert.doesNotMatch(cssNoComments, /999px|--radius-pill/);
  assert.doesNotMatch(cssNoComments, /#[0-9a-fA-F]{3,8}\b/);
  assert.doesNotMatch(cssNoComments, /\brgba?\s*\(/);

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePxHits = [];
  for (const match of cssNoComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!allowedPx.has(match[0])) barePxHits.push(match[0]);
  }
  assert.deepEqual(barePxHits, [], `Found disallowed bare px in CSS: ${barePxHits.join(', ')}`);

  // Dual reduced-motion support
  assert.ok(css.includes('@media (prefers-reduced-motion: reduce)'));
  assert.ok(css.includes(":root[data-motion='reduced']"));
});
