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
const BACKTEST_TSX = path.join(UI_SRC, 'rsi/RsiBacktestPanel.tsx');
const M5M7_CSS = path.join(UI_SRC, 'styles/rsi-workbench-m5m7.css');
const SHELL_DIST_JS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const SHELL_DIST_CSS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.css');

async function loadBacktestHelpers() {
  const raw = fs.readFileSync(BACKTEST_TSX, 'utf-8');
  const cut = raw.indexOf('export function RsiBacktestPanel(');
  assert.ok(cut > 0, 'Could not locate RsiBacktestPanel component marker');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('Wave 6 M5 buildBacktestEquityChartSpec: 4-series curve, dual views (normalized + CNY), never fabricates missing series', async () => {
  const mod = await loadBacktestHelpers();

  const fullPreview = {
    vehicle: { symbol: '510880.SH' },
    account: { id: 'paper-etf', cash: 100000, nav: 110850 },
    curve: [
      { date: '2025-01-31', account_nav: 100000, vehicle_nav: 100000, theory_nav: 100000, index_nav: 100000 },
      { date: '2025-02-28', account_nav: 106000, vehicle_nav: 106500, theory_nav: 107000, index_nav: 105000 },
      { date: '2025-03-31', account_nav: 101000, vehicle_nav: 101400, theory_nav: 102000, index_nav: 100500 },
      { date: '2025-04-30', account_nav: 110850, vehicle_nav: 111200, theory_nav: 112000, index_nav: 110000 },
    ],
  };

  const spec = mod.buildBacktestEquityChartSpec(fullPreview, 100000, '510880.SH');
  assert.ok(spec, 'Expected valid InteractiveChartSpec');
  assert.equal(spec.title, '净值走势对照');
  assert.equal(spec.default_view, 'normalized');
  assert.equal(spec.views.length, 4);
  assert.equal(spec.views[0].id, 'normalized');
  assert.equal(spec.views[0].label, '归一化净值');
  assert.equal(spec.views[1].id, 'relative_excess');
  assert.equal(spec.views[1].label, '相对超额');
  assert.equal(spec.views[2].id, 'drawdown');
  assert.equal(spec.views[2].label, '回撤水下图');
  assert.equal(spec.views[3].id, 'cash');
  assert.equal(spec.views[3].label, '账户净值 (CNY)');

  // All 4 series present in both views
  assert.deepEqual(
    spec.views[0].series.map((s) => s.name),
    ['个人账户', 'ETF 载体 (510880.SH)', '理论策略', '指数基准'],
  );
  assert.deepEqual(spec.views[0].x_axis.categories, ['2025-01-31', '2025-02-28', '2025-03-31', '2025-04-30']);

  // Normalized values relative to initialCash=100000
  assert.deepEqual(spec.views[0].series[0].data, [1, 1.06, 1.01, 1.1085]);
  assert.equal(spec.views[0].series[0].badge, '+10.85%');
  assert.equal(spec.views[0].series[3].is_benchmark, true);
  assert.equal(spec.views[0].series[3].style, 'dashed');
  assert.equal(spec.views[0].reference_lines[0].value, 1);

  // Cash view preserves CNY values & initial capital reference line
  const cashView = spec.views.find((v) => v.id === 'cash');
  assert.ok(cashView);
  assert.deepEqual(cashView.series[0].data, [100000, 106000, 101000, 110850]);
  assert.equal(cashView.y_axis.unit, 'CNY');
  assert.equal(cashView.reference_lines[0].value, 100000);

  // Series with < 2 finite points MUST be excluded (never fabricated)
  const partialPreview = {
    vehicle: { symbol: '510300.SH' },
    curve: [
      { date: '2025-01-31', account_nav: 100000, vehicle_nav: null, theory_nav: 100000, index_nav: null },
      { date: '2025-02-28', account_nav: 103000, vehicle_nav: 103200, theory_nav: 103500, index_nav: null },
    ],
  };
  const partialSpec = mod.buildBacktestEquityChartSpec(partialPreview, 100000, '510300.SH');
  assert.ok(partialSpec);
  assert.deepEqual(
    partialSpec.views[0].series.map((s) => s.name),
    ['个人账户', '理论策略'],
  );

  // < 2 total points returns null (never fabricates 1-point chart)
  assert.equal(
    mod.buildBacktestEquityChartSpec(
      { curve: [{ date: '2025-01-31', account_nav: 100000, theory_nav: 100000 }] },
      100000,
    ),
    null,
  );
  assert.equal(mod.buildBacktestEquityChartSpec(null, 100000), null);
});

test('Wave 6 M5 buildBacktestEquityChartSpec: graceful fallback synthesis from persisted entries & index_return enrichment', async () => {
  const mod = await loadBacktestHelpers();

  // Persisted backtest record omits `curve` and provides only `entries`
  const persistedPreview = {
    vehicle: { symbol: '510880.SH' },
    account: { id: 'paper-etf', cash: 100000, nav: 108500 },
    entries: [
      { event: { kind: 'signal', date: '2025-01-31' }, posted: false, ledger: { nav: 100000 } },
      {
        event: { kind: 'fill', date: '2025-02-05', price: 2.5, quantity: 39000 },
        posted: true,
        theory_nav: 100000,
        ledger: { cash: 2400, price: 2.5, nav: 99900 },
      },
      {
        event: { kind: 'dividend', date: '2025-02-28', per_share: 0.05 },
        posted: true,
        theory_nav: 104000,
        ledger: { cash: 4350, price: 2.55, nav: 103800 },
      },
      {
        event: { kind: 'mark', date: '2025-02-28', price: 2.58, index_return: 0.04 },
        posted: true,
        theory_nav: 104000,
        ledger: { cash: 4350, price: 2.58, nav: 104970 },
      },
      {
        event: { kind: 'mark', date: '2025-03-31', price: 2.67, index_return: 0.05 },
        posted: true,
        theory_nav: 109200,
        ledger: { cash: 4350, price: 2.67, nav: 108480 },
      },
    ],
  };

  const spec = mod.buildBacktestEquityChartSpec(persistedPreview, 100000);
  assert.ok(spec, 'Persisted record without curve should synthesize chart from entries');
  // Same-day dividend + mark on 2025-02-28 merged cleanly into 3 unique dates
  assert.deepEqual(spec.x_axis.categories, ['2025-02-05', '2025-02-28', '2025-03-31']);
  assert.deepEqual(
    spec.views[0].series.map((s) => s.name),
    ['个人账户', 'ETF 载体 (510880.SH)', '理论策略', '指数基准'],
  );
  // Index benchmark compounded honestly from real index_return: 100000*1.04=104000, 104000*1.05=109200
  const persistedCashView = spec.views.find((v) => v.id === 'cash');
  assert.ok(persistedCashView);
  const benchCash = persistedCashView.series.find((s) => s.name === '指数基准');
  assert.deepEqual(benchCash.data, [null, 104000, 109200]);

  // Curve without index_nav gets enriched from real mark index_return in entries
  const builderLikePreview = {
    vehicle: { symbol: '510880.SH' },
    account: { id: 'paper-etf', cash: 100000, nav: 108480 },
    curve: [
      { date: '2025-02-05', kind: 'fill', posted: true, account_nav: 99900, vehicle_nav: 100000, theory_nav: 100000 },
      { date: '2025-02-28', kind: 'mark', posted: true, account_nav: 104970, vehicle_nav: 105200, theory_nav: 104000 },
      { date: '2025-03-31', kind: 'mark', posted: true, account_nav: 108480, vehicle_nav: 108800, theory_nav: 109200 },
    ],
    entries: persistedPreview.entries,
  };
  const enrichedSpec = mod.buildBacktestEquityChartSpec(builderLikePreview, 100000);
  assert.ok(enrichedSpec);
  assert.deepEqual(
    enrichedSpec.views[0].series.map((s) => s.name),
    ['个人账户', 'ETF 载体 (510880.SH)', '理论策略', '指数基准'],
  );
});

test('Wave 6 M5 computeBacktestMetrics: return, drawdown (null when <2 pts), trackingDiff, tradeCount, fees/dividends', async () => {
  const mod = await loadBacktestHelpers();

  const preview = {
    theory: { nav: 112000 },
    account: { id: 'paper-etf', cash: 100000, nav: 108000 },
    ledger: { cash: 12000, fees: 185.5, dividends: 620, nav: 108000 },
    differences: { account_vs_theory: -4000, tracking: 800 },
    curve: [
      { date: '2025-01-31', account_nav: 100000 },
      { date: '2025-02-28', account_nav: 110000 },
      { date: '2025-03-31', account_nav: 99000 },
      { date: '2025-04-30', account_nav: 108000 },
    ],
    entries: [
      { event: { kind: 'signal', date: '2025-01-31' }, posted: false, reason: '' },
      { event: { kind: 'fill', date: '2025-02-05' }, posted: true, reason: '' },
      { event: { kind: 'fill', date: '2025-03-03' }, posted: false, reason: '停牌或状态未知' },
      { event: { kind: 'fill', date: '2025-04-01' }, posted: true, reason: '' },
      { event: { kind: 'mark', date: '2025-04-30' }, posted: true, reason: '' },
    ],
  };

  const m = mod.computeBacktestMetrics(preview, 100000);
  assert.ok(Math.abs(m.accountReturnPct - 8) < 1e-9);
  assert.ok(Math.abs(m.theoryReturnPct - 12) < 1e-9);
  assert.ok(Math.abs(m.maxDrawdownPct - -10) < 1e-9, `Expected -10% MDD, got ${m.maxDrawdownPct}`);
  assert.equal(m.trackingDiff, -4000);
  assert.equal(m.tradeCount, 2, 'Unfilled/suspended fills must not count toward executed tradeCount');
  assert.equal(m.totalFees, 185.5);
  assert.equal(m.totalDividends, 620);

  // < 2 account_nav points yields maxDrawdownPct: null (never fabricated)
  const sparse = mod.computeBacktestMetrics(
    {
      account: { cash: 100000, nav: 102000 },
      curve: [{ date: '2025-01-31', account_nav: 102000 }],
    },
    100000,
  );
  assert.equal(sparse.maxDrawdownPct, null);
  assert.equal(mod.formatSignedDelta(sparse.maxDrawdownPct, 2, '%'), '--');

  // Monotonically rising curve yields 0 drawdown
  const rising = mod.computeBacktestMetrics(
    {
      account: { cash: 100000, nav: 110000 },
      curve: [
        { date: '2025-01-31', account_nav: 100000 },
        { date: '2025-02-28', account_nav: 105000 },
        { date: '2025-03-31', account_nav: 110000 },
      ],
    },
    100000,
  );
  assert.equal(rising.maxDrawdownPct, 0);

  // Null preview returns safe empty metrics
  const empty = mod.computeBacktestMetrics(null, null);
  assert.equal(empty.accountReturnPct, null);
  assert.equal(empty.maxDrawdownPct, null);
  assert.equal(empty.tradeCount, 0);
});

test('Wave 6 M5 pure Chinese attribution labels, decision label formatting & UI contract audit', async () => {
  const mod = await loadBacktestHelpers();

  const rows = mod.extractSixFactorAttribution({}, 100000);
  assert.deepEqual(
    rows.map((r) => r.label),
    ['现金余额', '期末持仓', '税费成本', '累计分红', '汇兑因素', '账户净值'],
  );
  for (const row of rows) {
    assert.doesNotMatch(row.label, /\([a-z]+\)/i, `Attribution label should be pure Chinese: ${row.label}`);
  }

  assert.equal(
    mod.formatDecisionOptionLabel(
      { id: 'c2f1a9d4e8b7409988aabbccddeeff11', created_at: '2026-12-30T08:23:58Z' },
      0,
    ),
    '批准决定 #1 · 2026-12-30',
  );

  const src = fs.readFileSync(BACKTEST_TSX, 'utf-8');
  assert.match(src, /import\s+\{\s*FinGPTInteractiveChart\s*\}\s+from\s+'\.\.\/FinGPTInteractiveChart'/);
  assert.match(src, /<FinGPTInteractiveChart\s+spec=\{equityChartSpec\}(?:\s+wide)?\s*\/>/);
  assert.match(src, /data-rsi-m5-summary-bar=""/);
  assert.match(src, /data-rsi-m5-toggle-params=""/);
  assert.match(src, /data-rsi-m5-config-bar=""/);
  assert.match(src, /data-rsi-m5-advanced=""/);
  assert.match(src, /交易成本与执行口径/);
  assert.match(src, /data-rsi-m5-kpis=""/);
  assert.match(src, /data-rsi-m5-chart=""/);
  assert.match(src, /累计收益/);
  assert.match(src, /最大回撤/);
  assert.match(src, /账户 vs 理论偏离/);
  assert.match(src, /成交与税费\/分红/);
  assert.doesNotMatch(src, /理论策略 \(Theory\)/, 'Remove English (Theory) parenthetical');
  assert.doesNotMatch(src, />\s*SHA \{plan\.events_sha256/, 'Do not splash raw SHA hex in toolbar');
  assert.match(src, /data-tooltip=\{`事件摘要 SHA256: \$\{plan\.events_sha256\}`\}/);

  // Results order: KPIs above Equity Chart inside data-rsi-m5-results
  const resultsIdx = src.indexOf('data-rsi-m5-results=""');
  const kpiIdx = src.indexOf('data-rsi-m5-kpis=""');
  const chartIdx = src.indexOf('data-rsi-m5-chart=""');
  const threeColIdx = src.indexOf('data-rsi-m5-three-col=""');
  assert.ok(resultsIdx > 0 && kpiIdx > resultsIdx && chartIdx > kpiIdx && threeColIdx > chartIdx);

  // CSS guardrails: 0 bare hex/rgba, 0 bare px > 3px, no vertical KPI borders
  const css = fs.readFileSync(M5M7_CSS, 'utf-8').replace(/\/\*[\s\S]*?\*\//g, '');
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/);
  assert.doesNotMatch(css, /\brgba?\s*\(/i);
  for (const m of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(Number(m[1]) <= 3, `Disallowed bare px > 3px: ${m[0]}`);
  }
  const kpiBlock = css.match(/\.rsi-m5-kpi-item\s*\{[^}]*\}/);
  assert.ok(kpiBlock, 'Expected .rsi-m5-kpi-item rule');
  assert.doesNotMatch(kpiBlock[0], /border-inline|border-left|border-right/, 'KPI items must not have vertical dividers');
});

test('Wave 6 M5 built shell-dist bundles interactive equity chart, KPI strip & compact config bar', () => {
  if (process.env.RWB_REQUIRE_SHELL_DIST === '1' || fs.existsSync(SHELL_DIST_JS)) {
    let js = fs.readFileSync(SHELL_DIST_JS, 'utf-8');
    const chunksDir = path.join(path.dirname(SHELL_DIST_JS), 'chunks');
    if (fs.existsSync(chunksDir)) {
      for (const file of fs.readdirSync(chunksDir).sort()) {
        if (file.endsWith('.js')) js += '\n' + fs.readFileSync(path.join(chunksDir, file), 'utf-8');
      }
    }
    const css = fs.readFileSync(SHELL_DIST_CSS, 'utf-8');
    assert.match(js, /净值走势对照/);
    assert.match(js, /归一化净值/);
    assert.match(js, /相对超额/);
    assert.match(js, /回撤水下图/);
    assert.match(js, /交易成本与执行口径/);
    assert.match(js, /账户 vs 理论偏离/);
    assert.match(css, /\.rsi-m5-config-bar/);
    assert.match(css, /\.rsi-m5-kpi-strip/);
    assert.match(css, /\.rsi-m5-chart-block/);
  }
});
