import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const srcDir = path.join(rootDir, 'app/research_web/ui_frontend/src');
const uiFrontendDir = path.join(rootDir, 'app/research_web/ui_frontend');
const esbuildEntry = path.join(uiFrontendDir, 'node_modules/esbuild/lib/main.js');
const read = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');

const MARKET_TSX_FILES = [
  'app/research_web/ui_frontend/src/MarketWorkspace.tsx',
  'app/research_web/ui_frontend/src/MarketDashboardView.tsx',
  'app/research_web/ui_frontend/src/MarketRankingView.tsx',
  'app/research_web/ui_frontend/src/MarketSectorsView.tsx',
  'app/research_web/ui_frontend/src/MarketPreviewDrawer.tsx',
  'app/research_web/ui_frontend/src/MarketBriefPushModal.tsx',
];

function countBarePx(css) {
  const allowed = new Set(['0px', '1px', '2px', '3px']);
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const hits = [];
  for (const m of stripped.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!allowed.has(m[0])) hits.push(m[0]);
  }
  return hits;
}

function countBareColors(css) {
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const hits = [];
  for (const block of stripped.matchAll(/\{([^{}]*)\}/g)) {
    for (const decl of block[1].split(';')) {
      if (/^\s*--[a-z0-9-]+\s*:/.test(decl)) continue;
      if (/var\(/.test(decl)) continue;
      const found = decl.match(/#[0-9a-fA-F]{3,8}\b/g);
      if (found) hits.push(...found);
    }
  }
  return hits;
}

test('Phase 1 split architecture: slim MarketWorkspace shell (<250 lines) + 5 dedicated modules + compatibility exports', () => {
  for (const rel of MARKET_TSX_FILES) {
    assert.ok(fs.existsSync(path.join(rootDir, rel)), `Missing expected split file: ${rel}`);
  }
  const rootSrc = read('app/research_web/ui_frontend/src/MarketWorkspace.tsx');
  const lineCount = rootSrc.split('\n').length;
  assert.ok(lineCount < 250, `MarketWorkspace.tsx must stay <250 lines, got ${lineCount}`);
  assert.ok(rootSrc.includes('export const MarketHubWorkspace = MarketWorkspace'));
  assert.ok(rootSrc.includes('export function MacroPulse'));
  assert.ok(rootSrc.includes('MarketDashboardView'));
  assert.ok(rootSrc.includes('MarketRankingView'));
  assert.ok(rootSrc.includes('MarketSectorsView'));
  assert.ok(rootSrc.includes('MarketPreviewDrawer'));
  assert.ok(rootSrc.includes('MarketBriefPushModal'));
  assert.ok(rootSrc.includes('PitSoilBadge'));
  assert.ok(rootSrc.includes('data-rwb-react-market="true"'));
  assert.ok(rootSrc.includes('rwb-sticky-page-head'));
});

test('Phase 1 Market UI removes legacy FOMC MacroEventsCard, six-cycle strip, and dispatchHarnessOpen', () => {
  const allSrc = MARKET_TSX_FILES.map((rel) => read(rel)).join('\n');
  assert.equal(allSrc.includes('dispatchHarnessOpen'), false, 'Market UI must have 0 dispatchHarnessOpen calls');
  assert.equal(allSrc.includes('MacroEventsCard'), false, 'Legacy MacroEventsCard must be removed');
  assert.equal(allSrc.includes('dash-events'), false, 'Legacy dash-events slot must be removed');
  assert.equal(allSrc.includes('rwb-mkt-macro-strip'), false, 'Redundant bottom six-cycle strip must be removed');
  assert.equal(allSrc.includes('fed_fomc'), false, 'FOMC reference must not remain in Market UI');
  assert.equal(allSrc.includes('md-drawer-backdrop'), false, 'Legacy .md-drawer-backdrop must not return');
});

test('MarketDashboardView implements cross-asset tape, PIT soil badge, turnover comparison, 成交额前十, and HoldingsWatchlistCard', () => {
  const dash = read('app/research_web/ui_frontend/src/MarketDashboardView.tsx');
  // PIT soil badge
  assert.ok(dash.includes('PitSoilBadge'));
  assert.ok(dash.includes('data-mkt-pit-soil='));
  assert.ok(dash.includes('#/simulation/cockpit'));
  // Topbar actions (icon-only brief push + AI 复盘)
  assert.ok(dash.includes('data-mkt-action="recap"'));
  assert.ok(dash.includes('data-mkt-action="brief-push"'));
  assert.ok(dash.includes('推送速报'));
  assert.ok(dash.includes('is-icon-only'));
  // Plan B unified Breadth / Scale left-card header tabs & scope select
  assert.ok(dash.includes('data-mkt-left-tab="breadth"'));
  assert.ok(dash.includes('data-mkt-left-tab="scale"'));
  assert.ok(dash.includes('rwb-mkt-scope-select'));
  // Cross-asset tape
  assert.ok(dash.includes('data-mkt-slot="dash-cross-asset"'));
  assert.ok(dash.includes('crossAssetItems'));
  assert.ok(dash.includes('change_bp'));
  assert.ok(dash.includes('CROSS_ASSET_ETFS'));
  // Breadth turnover comparison & intraday estimate
  assert.ok(dash.includes('computeTurnoverComparison'));
  assert.ok(dash.includes('data-mkt-turnover-delta=""'));
  assert.ok(dash.includes('data-mkt-turnover-est=""'));
  assert.ok(dash.includes('预估全天'));
  // MoversCard 成交额前十 + HoldingBadge
  assert.ok(dash.includes('data-mkt-mover-tab="amount"'));
  assert.ok(dash.includes('成交额前十'));
  assert.ok(dash.includes('data-mkt-holding-badge=""'));
  // HoldingsWatchlistCard
  assert.ok(dash.includes('data-mkt-slot="dash-holdings-watchlist"'));
  assert.ok(dash.includes('data-mkt-hw-filter="all"'));
  assert.ok(dash.includes('data-mkt-hw-filter="holdings"'));
  assert.ok(dash.includes('data-mkt-hw-filter="watchlist"'));
  assert.ok(dash.includes('data-mkt-holdings-summary=""'));
  assert.ok(dash.includes('data-mkt-veto-badge=""'));
  assert.ok(dash.includes('#/assets'));
  assert.ok(dash.includes('#/simulation/journal'));
});

test('MarketPreviewDrawer implements identity strip, PIT veto alert, Logic OS themes, FinGPT anomaly, Logic intake, and Intel link', () => {
  const drawer = read('app/research_web/ui_frontend/src/MarketPreviewDrawer.tsx');
  assert.ok(drawer.includes('data-mkt-drawer-identity=""'));
  assert.ok(drawer.includes('data-mkt-drawer-veto=""'));
  assert.ok(drawer.includes('PIT 排雷红线'));
  assert.ok(drawer.includes('matchLogicThemesForSymbol'));
  assert.ok(drawer.includes('#/frameworks/themes'));
  assert.ok(drawer.includes('data-mkt-action="ask-anomaly"'));
  assert.ok(drawer.includes('FinGPT 问异动'));
  assert.ok(drawer.includes('buildStockAnomalyPrompt'));
  assert.ok(drawer.includes('handoffPromptToFinGPT'));
  assert.ok(drawer.includes('data-mkt-action="logic-intake"'));
  assert.ok(drawer.includes('送入逻辑拆解'));
  assert.ok(drawer.includes('handoffToLogicIntake'));
  assert.ok(drawer.includes('data-mkt-action="intel-search"'));
  assert.ok(drawer.includes('#/intel/search?asset='));
  assert.ok(drawer.includes('看相关快讯/研报'));
});

test('MarketBriefPushModal uses GlassModal, SafeMarkdown, loading skeleton, channel selector, and explicit confirm button', () => {
  const modal = read('app/research_web/ui_frontend/src/MarketBriefPushModal.tsx');
  assert.ok(modal.includes('GlassModal'));
  assert.ok(modal.includes('SafeMarkdown'));
  assert.ok(modal.includes('rwb-skel-bar'));
  assert.ok(modal.includes('data-mkt-brief-channel='));
  assert.ok(modal.includes('#/settings/channels'));
  assert.ok(modal.includes('data-mkt-action="confirm-brief-push"'));
  assert.ok(modal.includes('取消'));
  assert.ok(modal.includes('发送'));
});

test('MarketRankingView and MarketSectorsView preserve data-mkt-* hooks and include HoldingBadge', () => {
  const ranking = read('app/research_web/ui_frontend/src/MarketRankingView.tsx');
  for (const hook of ['data-mkt-ranking-mode="grid"', 'data-mkt-ranking-mode="heatmap"', 'data-mkt-ranking-nost=""', 'data-mkt-rank-panel=', 'data-mkt-rank-expand=', 'HoldingBadge']) {
    assert.ok(ranking.includes(hook), `MarketRankingView must include ${hook}`);
  }
  const sectors = read('app/research_web/ui_frontend/src/MarketSectorsView.tsx');
  for (const hook of ['data-mkt-slot="sec-sentiment"', 'data-mkt-slot="sec-sectors"', 'data-mkt-lu-streak=', 'data-mkt-lu-reset=""', 'data-mkt-lu-query=""', 'HoldingBadge']) {
    assert.ok(sectors.includes(hook), `MarketSectorsView must include ${hook}`);
  }
});

test('market-dashboard.css enforces UI_STANDARDS token gate: 0 bare px > 3 and 0 bare #hex', () => {
  const css = read('app/research_web/ui/market-dashboard.css');
  assert.deepEqual(countBarePx(css), [], 'market-dashboard.css must have 0 bare px > 3');
  assert.deepEqual(countBareColors(css), [], 'market-dashboard.css must have 0 bare #hex colors');
  assert.ok(css.includes('.rwb-mkt-soil-badge'));
  assert.ok(css.includes('.rwb-mkt-hw-row'));
  assert.ok(css.includes('.rwb-mkt-drawer-veto'));
  assert.ok(css.includes('.rwb-mkt-brief-preview'));
});

test('Market Phase 1 React runtime smoke: renders dashboard, PIT soil, cross-asset tape, holdings/watchlist, drawer closed-loop, and brief push modal', async (t) => {
  if (!fs.existsSync(path.join(srcDir, 'market-metrics.ts')) || !fs.existsSync(path.join(srcDir, 'market-handoffs.ts'))) {
    t.skip('Sibling modules market-metrics.ts / market-handoffs.ts not merged into this worktree yet');
    return;
  }
  if (!fs.existsSync(esbuildEntry)) {
    t.skip('esbuild is not installed under ui_frontend/node_modules');
    return;
  }

  const esbuild = await import(pathToFileURL(esbuildEntry).href);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-mkt-phase1-'));
  const outfile = path.join(tmpDir, 'market.mjs');
  try {
    await esbuild.build({
      entryPoints: [path.join(srcDir, 'MarketWorkspace.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      outfile,
      external: ['react', 'react-dom', 'react-dom/server', 'react/jsx-runtime'],
    });
    const React = await import(pathToFileURL(path.join(uiFrontendDir, 'node_modules/react/index.js')).href);
    const ReactDOMServer = await import(pathToFileURL(path.join(uiFrontendDir, 'node_modules/react-dom/server.node.js')).href);
    const { MarketWorkspace } = await import(pathToFileURL(outfile).href);

    const html = ReactDOMServer.renderToStaticMarkup(
      React.createElement(MarketWorkspace, {
        activeView: 'dashboard',
        pitOverview: {
          available: true,
          market_state: { regime_label: '主升浪', as_of_date: '2026-12-24' },
          allocation: { regime_headline: '积极偏多', asset_bar: { equity_pct: 75, bond_pct: 15, gold_pct: 5, cash_pct: 5 } },
        },
        crossAssetItems: [
          { id: 'FTSE_A50', code: 'FTSE_A50', label: '富时A50', category: 'equity_fx', price: 13250, change_pct: 0.85, as_of: '14:30' },
          { id: 'CN_10Y', code: 'CN_10Y', label: '中债10Y', category: 'rate', price: 1.72, change_bp: -1.5, unit: '%', as_of: '2026-12-24' },
          { id: 'MISSING', code: 'MISSING', label: '缺失项', category: 'commodity', price: null },
        ],
        allQuotes: [
          { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.1, amount: 8.5e9, turnover_rate_pct: 0.45 },
          { symbol: '000858.SZ', name: '五粮液', price: 135, change_pct: -1.2, amount: 4.2e9, turnover_rate_pct: 0.65 },
        ],
        prevDayTotalAmount: 1.0e10,
        prevDayTurnoverDate: '2026-12-23',
        quotesPreviousSession: true,
        holdingsBySymbol: {
          '600519.SH': { symbol: '600519.SH', name: '贵州茅台', trade_date: '2026-12-10' },
        },
        vetoesBySymbol: {
          '600519.SH': { symbol: '600519.SH', name: '贵州茅台', reasons: ['商誉占比偏高'] },
        },
        logicThemes: [
          { slug: 'baijiu-recovery', name: '高端消费复苏', symbols: ['600519.SH'] },
        ],
        watchedSet: new Set(['000858.SZ', '000858']),
        previewSymbol: '600519.SH',
        previewName: '贵州茅台',
        briefPushOpen: true,
        briefPushPreview: {
          pushed: false,
          dry_run: true,
          title: '盘后市场速报 · 2026-12-24',
          markdown: '## 全球核心指数\n- 富时A50 +0.85%',
          channel_id: 'ch-feishu',
          channels: [{ id: 'ch-feishu', name: '投研飞书群', kind: 'feishu', enabled: true }],
        },
        onOpenBriefPush: () => {},
      }),
    );

    assert.ok(html.includes('data-mkt-pit-soil="主升浪"'));
    assert.ok(html.includes('富时A50'));
    assert.ok(html.includes('1.72%'));
    assert.ok(html.includes('-1.5bp'));
    assert.equal(html.includes('缺失项'), false, 'Unavailable cross-asset item must be silently omitted');
    assert.ok(html.includes('data-mkt-turnover-delta'));
    assert.ok(html.includes('data-mkt-slot="dash-holdings-watchlist"'));
    assert.ok(html.includes('data-mkt-holding-badge'));
    assert.ok(html.includes('data-mkt-veto-badge'));
    assert.ok(html.includes('data-mkt-drawer-veto'));
    assert.ok(html.includes('商誉占比偏高'));
    assert.ok(html.includes('高端消费复苏'));
    assert.ok(html.includes('#/intel/search?asset=600519.SH'));
    assert.ok(html.includes('FinGPT 问异动'));
    assert.ok(html.includes('送入逻辑拆解'));
    assert.ok(html.includes('投研飞书群'));
    assert.ok(html.includes('盘后市场速报'));
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
