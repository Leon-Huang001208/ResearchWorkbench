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

test('Wave 9 M5 buildBacktestEquityChartSpec: 4 switchable views (normalized, relative_excess, drawdown, cash)', async () => {
  const mod = await loadBacktestHelpers();

  const fullPreview = {
    vehicle: { symbol: '515080.SH' },
    account: { id: 'paper-etf', cash: 100000, nav: 110850 },
    curve: [
      { date: '2025-01-31', account_nav: 100000, vehicle_nav: 100000, theory_nav: 100000, index_nav: 100000 },
      { date: '2025-02-28', account_nav: 110000, vehicle_nav: 109000, theory_nav: 112000, index_nav: 105000 },
      { date: '2025-03-31', account_nav: 99000, vehicle_nav: 98500, theory_nav: 101000, index_nav: 94500 },
      { date: '2025-04-30', account_nav: 110850, vehicle_nav: 110000, theory_nav: 113000, index_nav: 108000 },
    ],
  };

  const spec = mod.buildBacktestEquityChartSpec(fullPreview, 100000, '515080.SH');
  assert.ok(spec, 'Expected valid InteractiveChartSpec');
  assert.equal(spec.default_view, 'normalized');
  assert.deepEqual(
    spec.views.map((v) => ({ id: v.id, label: v.label })),
    [
      { id: 'normalized', label: '归一化净值' },
      { id: 'relative_excess', label: '相对超额' },
      { id: 'drawdown', label: '回撤水下图' },
      { id: 'cash', label: '账户净值 (CNY)' },
    ],
  );

  // View 2: Relative Excess with index_nav present
  const relView = spec.views[1];
  assert.deepEqual(
    relView.series.map((s) => ({ name: s.name, style: s.style })),
    [
      { name: '个人账户 / 指数基准', style: 'solid' },
      { name: '理论策略 / 指数基准', style: 'dashed' },
    ],
  );
  assert.deepEqual(relView.series[0].data, [1, 1.0476, 1.0476, 1.0264]);
  assert.equal(relView.series[0].badge, '+2.64%');
  assert.equal(relView.reference_lines[0].value, 1);
  assert.equal(relView.reference_lines[0].style, 'dashed');

  // View 3: Underwater Drawdown (% <= 0)
  const ddView = spec.views[2];
  assert.equal(ddView.y_axis.unit, '%');
  assert.equal(ddView.reference_lines[0].value, 0);
  assert.deepEqual(
    ddView.series.map((s) => ({ name: s.name, style: s.style, unit: s.unit })),
    [
      { name: '个人账户回撤', style: 'solid', unit: '%' },
      { name: '指数基准回撤', style: 'dashed', unit: '%' },
    ],
  );
  // Account peak 110000 -> trough 99000 = -10.00%, recovers to 110850 = 0%
  assert.deepEqual(ddView.series[0].data, [0, 0, -10, 0]);
  assert.equal(ddView.series[0].badge, '-10.00%');
  // Index peak 105000 -> trough 94500 = -10.00%, recovers to 108000 = 0%
  assert.deepEqual(ddView.series[1].data, [0, 0, -10, 0]);
  for (const series of ddView.series) {
    for (const v of series.data) {
      if (v !== null) assert.ok(v <= 0, `Drawdown point must be <= 0, got ${v}`);
    }
  }

  // View 4: Cash view
  const cashView = spec.views[3];
  assert.equal(cashView.y_axis.unit, 'CNY');
  assert.deepEqual(cashView.series[0].data, [100000, 110000, 99000, 110850]);
  assert.equal(cashView.reference_lines[0].value, 100000);
});

test('Wave 9 M5 relative_excess falls back honestly to 个人账户 / ETF载体 when index_nav is absent', async () => {
  const mod = await loadBacktestHelpers();

  const noIndexPreview = {
    vehicle: { symbol: '510880.SH' },
    account: { id: 'paper-etf', cash: 100000, nav: 106000 },
    curve: [
      { date: '2025-01-31', account_nav: 100000, vehicle_nav: 100000, theory_nav: null, index_nav: null },
      { date: '2025-02-28', account_nav: 104000, vehicle_nav: 105000, theory_nav: null, index_nav: null },
      { date: '2025-03-31', account_nav: 106000, vehicle_nav: 107000, theory_nav: null, index_nav: null },
    ],
  };

  const spec = mod.buildBacktestEquityChartSpec(noIndexPreview, 100000, '510880.SH');
  assert.ok(spec);
  const relView = spec.views.find((v) => v.id === 'relative_excess');
  assert.ok(relView, 'Expected relative_excess fallback view');
  assert.deepEqual(
    relView.series.map((s) => s.name),
    ['个人账户 / ETF载体'],
  );
  assert.equal(relView.series[0].style, 'solid');
  assert.deepEqual(relView.series[0].data, [1, 0.9905, 0.9907]);

  // Drawdown view omits 指数基准回撤 honestly when index_nav is missing
  const ddView = spec.views.find((v) => v.id === 'drawdown');
  assert.ok(ddView);
  assert.deepEqual(
    ddView.series.map((s) => s.name),
    ['个人账户回撤'],
  );
  assert.deepEqual(ddView.series[0].data, [0, 0, 0]);
});

test('Wave 9 M5 compare helpers: default selection (current + top 2) & toggle cap at 5', async () => {
  const mod = await loadBacktestHelpers();

  const vehicles = [
    { symbol: '510880.SH', name: '红利ETF' },
    { symbol: '515080.SH', name: '中证红利ETF' },
    { symbol: '512890.SH', name: '红利低波ETF' },
    { symbol: '510300.SH', name: '沪深300ETF' },
    { symbol: '510500.SH', name: '中证500ETF' },
    { symbol: '159915.SZ', name: '创业板ETF' },
  ];

  assert.deepEqual(
    mod.buildDefaultCompareSymbols(vehicles, '512890.SH'),
    ['512890.SH', '510880.SH', '515080.SH'],
  );
  assert.deepEqual(
    mod.buildDefaultCompareSymbols(vehicles, '510880.SH'),
    ['510880.SH', '515080.SH', '512890.SH'],
  );

  // Toggle on up to 5, 6th ignored, toggling off works
  let selected = ['510880.SH', '515080.SH', '512890.SH', '510300.SH', '510500.SH'];
  assert.deepEqual(mod.toggleCompareSymbol(selected, '159915.SZ', 5), selected);
  selected = mod.toggleCompareSymbol(selected, '512890.SH', 5);
  assert.equal(selected.length, 4);
  assert.ok(!selected.includes('512890.SH'));
  selected = mod.toggleCompareSymbol(selected, '159915.SZ', 5);
  assert.equal(selected.length, 5);
  assert.ok(selected.includes('159915.SZ'));

  // Underwater drawdown edge cases
  assert.deepEqual(mod.computeUnderwaterDrawdownSeries([100]), { data: [], worstPct: null });
  const dd = mod.computeUnderwaterDrawdownSeries([100, 120, 90, null, 114, 125]);
  assert.deepEqual(dd.data, [0, 0, -25, null, -5, 0]);
  assert.equal(dd.worstPct, -25);
});

test('Wave 9 M5 UI editorial contract: borderless multi-ETF compare section, hooks safety & CSS token guardrails', () => {
  const src = fs.readFileSync(BACKTEST_TSX, 'utf-8');
  const css = fs.readFileSync(M5M7_CSS, 'utf-8').replace(/\/\*[\s\S]*?\*\//g, '');

  // Multi-ETF compare UI & endpoint wiring
  assert.match(src, /\/rsi\/backtest\/compare/);
  assert.match(src, /多标的横向对比/);
  assert.match(src, /data-rsi-m5-compare=""/);
  assert.match(src, /data-rsi-m5-compare-btn=""/);
  assert.match(src, /data-rsi-m5-compare-toggles=""/);
  assert.match(src, /data-rsi-m5-compare-table=""/);
  assert.match(src, /data-rsi-m5-switch-symbol=/);
  assert.match(src, /切换该标的/);

  // Required table headers
  for (const heading of ['ETF 标的', '累计收益', '年化 CAGR', '最大回撤', '夏普', '跟踪偏差', '交易 / 受限', '切换']) {
    assert.ok(src.includes(`>${heading}<`), `Expected compare table header: ${heading}`);
  }

  // 1-click switch sets symbol and clears stale plan
  const switchFnMatch = src.match(/function handleSwitchCompareSymbol[\s\S]*?\n  \}/);
  assert.ok(switchFnMatch, 'Expected handleSwitchCompareSymbol');
  assert.match(switchFnMatch[0], /setSymbol\(/);
  assert.match(switchFnMatch[0], /setPlan\(null\)/);

  // Rules of Hooks: no return statement before the final component JSX return inside RsiBacktestPanel
  const compStart = src.indexOf('export function RsiBacktestPanel(');
  const compBody = src.slice(compStart);
  const returnIdx = compBody.indexOf('\n  return (');
  assert.ok(returnIdx > 0, 'Expected component JSX return');
  const preReturn = compBody.slice(0, returnIdx);
  // All top-level useState/useEffect/useMemo/useCallback appear before returnIdx
  const postReturn = compBody.slice(returnIdx);
  assert.doesNotMatch(postReturn, /\buse(State|Effect|Memo|Callback|Ref)\s*\(/);
  assert.match(preReturn, /useState<CompareEtfResponse \| null>/);

  // CSS guardrails: 0 bare hex/rgba, 0 bare px > 3px, zero pill border-radius on compare toggle/view tabs
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/);
  assert.doesNotMatch(css, /\brgba?\s*\(/i);
  for (const m of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(Number(m[1]) <= 3, `Disallowed bare px > 3px: ${m[0]}`);
  }
  const toggleRule = css.match(/\.rsi-m5-compare-toggle\s*\{[^}]*\}/);
  assert.ok(toggleRule, 'Expected .rsi-m5-compare-toggle rule');
  assert.match(toggleRule[0], /border-radius:\s*0/);
  assert.match(toggleRule[0], /background:\s*transparent/);
  assert.doesNotMatch(toggleRule[0], /--radius-pill/);
});
