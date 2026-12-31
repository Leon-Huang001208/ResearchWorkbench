import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const SRC_DIR = path.join(ROOT, 'app/research_web/ui_frontend/src');
const UI_FRONTEND = path.join(ROOT, 'app/research_web/ui_frontend');
const SHELL_DIST_DIR = path.join(ROOT, 'app/research_web/ui/shell-dist');
const SHELL_DIST_ENTRY = path.join(SHELL_DIST_DIR, 'shell.js');

const DEV_MIRROR_NODE_MODULES = path.join(
  os.homedir(),
  '.research-workbench-dev/frontend-cache/ui_frontend/node_modules',
);

function resolveNodeModulesDir() {
  const local = path.join(UI_FRONTEND, 'node_modules');
  if (fs.existsSync(path.join(local, 'react/index.js'))) return local;
  if (fs.existsSync(path.join(DEV_MIRROR_NODE_MODULES, 'react/index.js'))) {
    return DEV_MIRROR_NODE_MODULES;
  }
  return local;
}

function readRel(relPath) {
  return fs.readFileSync(path.join(ROOT, relPath), 'utf8');
}

function listTsFiles(dir) {
  if (!fs.existsSync(dir)) return [];
  return fs
    .readdirSync(dir)
    .filter((f) => /\.(ts|tsx)$/.test(f))
    .sort()
    .map((f) => path.join(dir, f));
}

test('Track B split architecture: all 4 megafiles are <1,000L with 0 reverse imports from *_parts/', () => {
  const targets = [
    {
      parent: 'app/research_web/ui_frontend/src/StrategyEtfSimWorkspace.tsx',
      parentStem: 'StrategyEtfSimWorkspace',
      partsDir: 'app/research_web/ui_frontend/src/strategy_etf_parts',
    },
    {
      parent: 'app/research_web/ui_frontend/src/MarketSectorsView.tsx',
      parentStem: 'MarketSectorsView',
      partsDir: 'app/research_web/ui_frontend/src/market_sectors_parts',
    },
    {
      parent: 'app/research_web/ui_frontend/src/MarketDashboardView.tsx',
      parentStem: 'MarketDashboardView',
      partsDir: 'app/research_web/ui_frontend/src/market_dashboard_parts',
    },
    {
      parent: 'app/research_web/ui_frontend/src/AssetChartTerminal.tsx',
      parentStem: 'AssetChartTerminal',
      partsDir: 'app/research_web/ui_frontend/src/asset_chart_parts',
    },
  ];

  for (const item of targets) {
    const src = readRel(item.parent);
    const lines = src.split('\n').length;
    assert.ok(lines < 1000, `${item.parent} must be <1,000 lines, got ${lines}`);
    assert.equal(src.includes('dangerouslySetInnerHTML'), false, `${item.parent} must not use dangerouslySetInnerHTML`);
    assert.equal(/\.innerHTML\s*=/.test(src), false, `${item.parent} must not assign innerHTML`);

    const parts = listTsFiles(path.join(ROOT, item.partsDir));
    assert.ok(parts.length >= 3, `${item.partsDir} should contain extracted modules`);

    const reverseImportRe = new RegExp(`from\\s+['"]\\.\\.\\/${item.parentStem}(?:\\.tsx?)?['"]`);
    for (const partFile of parts) {
      const partSrc = fs.readFileSync(partFile, 'utf8');
      assert.equal(
        reverseImportRe.test(partSrc),
        false,
        `Reverse import detected in ${path.relative(ROOT, partFile)} -> ${item.parentStem}`,
      );
      assert.equal(
        partSrc.includes('dangerouslySetInnerHTML'),
        false,
        `${path.relative(ROOT, partFile)} must not use dangerouslySetInnerHTML`,
      );
    }
  }

  // Zero raw <select> in Market split parts
  for (const dir of ['market_sectors_parts', 'market_dashboard_parts']) {
    for (const file of listTsFiles(path.join(SRC_DIR, dir))) {
      const src = fs.readFileSync(file, 'utf8');
      assert.equal(/<select[\s>]/i.test(src), false, `${path.relative(ROOT, file)} must not use raw <select>`);
    }
  }

  // Zero raw <svg> in AssetChartTerminal parts
  for (const file of listTsFiles(path.join(SRC_DIR, 'asset_chart_parts'))) {
    const src = fs.readFileSync(file, 'utf8');
    assert.equal(/<svg[\s>]/i.test(src), false, `${path.relative(ROOT, file)} must not embed raw <svg>`);
  }
});

test('Vite chunk config routes Track B & pre-routes Track C split dirs, fixes RSI cycle, and keeps ws-assets <160 KiB', () => {
  const viteCfg = readRel('app/research_web/ui_frontend/vite.config.mjs');
  for (const expectedDir of [
    '/src/strategy_etf_parts/',
    '/src/market_sectors_parts/',
    '/src/market_dashboard_parts/',
    '/src/asset_chart_parts/',
    '/src/rsi/backtest_parts/',
    '/src/rsi/repro_parts/',
    '/src/reports/library_parts/',
    '/src/news_parts/',
    '/src/fingpt_plan_parts/',
    '/src/rsi/RsiAdminGrantDrawer',
  ]) {
    assert.ok(viteCfg.includes(expectedDir), `vite.config.mjs must route ${expectedDir}`);
  }

  if (process.env.RWB_REQUIRE_SHELL_DIST === '1' || fs.existsSync(path.join(SHELL_DIST_DIR, 'chunks'))) {
    const chunksDir = path.join(SHELL_DIST_DIR, 'chunks');
    const chunks = fs.readdirSync(chunksDir);
    const wsAssets = chunks.find((f) => /^ws-assets-(?!chart-|f9-)[A-Za-z0-9_-]+\.js$/.test(f));
    const wsAssetsChart = chunks.find((f) => /^ws-assets-chart-/.test(f));
    const wsStrategyEtf = chunks.find((f) => /^ws-strategy-etf-/.test(f));
    const wsMarketParts = chunks.find((f) => /^ws-market-parts-/.test(f));
    assert.ok(wsAssets, 'ws-assets chunk must exist');
    assert.ok(wsAssetsChart, 'ws-assets-chart chunk must exist');
    assert.ok(wsStrategyEtf, 'ws-strategy-etf chunk must exist');
    assert.ok(wsMarketParts, 'ws-market-parts chunk must exist');

    const wsAssetsBytes = fs.statSync(path.join(chunksDir, wsAssets)).size;
    assert.ok(
      wsAssetsBytes < 160 * 1024,
      `ws-assets chunk must be <160 KiB (163840 bytes), got ${wsAssetsBytes} bytes (${(wsAssetsBytes / 1024).toFixed(1)} KiB)`,
    );
  }
});

test('visibilityRaf batcher: rAF coalescing, document.visibilityState pause/resume, and zero-timer FakeDOM fallback', async (t) => {
  const nm = resolveNodeModulesDir();
  const esbuildEntry = path.join(nm, 'esbuild/lib/main.js');
  const hasFrontendDeps =
    fs.existsSync(esbuildEntry) && fs.existsSync(path.join(nm, 'react/index.js'));

  let mod;
  let tmpDir = null;
  try {
    if (hasFrontendDeps) {
      const esbuild = await import(pathToFileURL(esbuildEntry).href);
      tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-w6-raf-'));
      const outfile = path.join(tmpDir, 'helpers.cjs');
      await esbuild.build({
        stdin: {
          contents: `
            export * from './asset_chart_parts/visibilityRaf.ts';
            export * from './asset_chart_parts/bootstrapClient.ts';
          `,
          resolveDir: SRC_DIR,
          loader: 'ts',
        },
        bundle: true,
        format: 'cjs',
        platform: 'node',
        nodePaths: [nm],
        outfile,
      });
      const imported = await import(pathToFileURL(outfile).href);
      mod = imported.default || imported;
    } else {
      // Bare node-only CI lane (no ui_frontend/node_modules): load pure TS bootstrapClient natively
      // via Node type-stripping and verify visibilityRaf source contract.
      mod = await import(pathToFileURL(path.join(SRC_DIR, 'asset_chart_parts/bootstrapClient.ts')).href);
      const rafSrc = readRel('app/research_web/ui_frontend/src/asset_chart_parts/visibilityRaf.ts');
      assert.match(rafSrc, /export function createVisibilityRafBatcher/);
      assert.match(rafSrc, /visibilitychange/);
      assert.match(rafSrc, /visibilityState/);
    }

    if (hasFrontendDeps) {
    // 1. FakeDOM synchronous fallback (no rAF, no timers)
    const syncReceived = [];
    const syncBatcher = mod.createVisibilityRafBatcher((v) => syncReceived.push(v), {
      doc: null,
      raf: null,
      caf: null,
    });
    syncBatcher.schedule(10);
    syncBatcher.schedule(20);
    assert.deepEqual(syncReceived, [10, 20], 'Without rAF, visible schedules execute synchronously without timers');
    syncBatcher.dispose();

    // 2. rAF batching + document.visibilityState pause/resume
    const listeners = new Map();
    const fakeDoc = {
      visibilityState: 'visible',
      addEventListener(evt, fn) {
        listeners.set(evt, fn);
      },
      removeEventListener(evt, fn) {
        if (listeners.get(evt) === fn) listeners.delete(evt);
      },
    };
    const rafQueue = new Map();
    let nextRafId = 1;
    const raf = (cb) => {
      const id = nextRafId++;
      rafQueue.set(id, cb);
      return id;
    };
    const caf = (id) => {
      rafQueue.delete(id);
    };

    const delivered = [];
    const batcher = mod.createVisibilityRafBatcher((v) => delivered.push(v), {
      doc: fakeDoc,
      raf,
      caf,
    });

    // Coalesce 4 rapid calls into 1 rAF delivery with latest value
    batcher.schedule(1);
    batcher.schedule(2);
    batcher.schedule(3);
    batcher.schedule(4);
    assert.equal(rafQueue.size, 1, '4 rapid updates must schedule only 1 rAF frame');
    for (const [id, cb] of [...rafQueue.entries()]) {
      rafQueue.delete(id);
      cb(16);
    }
    assert.deepEqual(delivered, [4], 'rAF batcher must deliver only the latest coalesced value');

    // Pause while document is hidden
    fakeDoc.visibilityState = 'hidden';
    listeners.get('visibilitychange')?.();
    assert.equal(batcher.isPaused(), true);
    batcher.schedule(99);
    batcher.schedule(100);
    assert.equal(rafQueue.size, 0, 'Hidden tab must not schedule rAF frames');
    assert.deepEqual(delivered, [4], 'Hidden tab must not deliver updates');

    // Resume on visibilitychange -> flushes latest pending value once
    fakeDoc.visibilityState = 'visible';
    listeners.get('visibilitychange')?.();
    assert.equal(batcher.isPaused(), false);
    assert.equal(rafQueue.size, 1, 'Becoming visible must schedule flush frame for pending update');
    for (const [id, cb] of [...rafQueue.entries()]) {
      rafQueue.delete(id);
      cb(32);
    }
    assert.deepEqual(delivered, [4, 100], 'Resume must flush only the latest pending value');

    // Dispose cleans up listener and queued rAF
    batcher.schedule(200);
    assert.equal(rafQueue.size, 1);
    batcher.dispose();
    assert.equal(rafQueue.size, 0, 'dispose() must cancel queued rAF');
    assert.equal(listeners.size, 0, 'dispose() must remove visibilitychange listener');
    }

    // 3. BFF bootstrap + columnar unpacking
    const unpacked = mod.unpackColumnarPayload({
      format: 'columnar',
      columns: ['symbol', 'trade_date', 'close'],
      rows: [
        ['600519.SH', '2026-12-30', 1520.5],
        ['000001.SZ', '2026-12-30', 12.3],
      ],
    });
    assert.deepEqual(unpacked, [
      { symbol: '600519.SH', trade_date: '2026-12-30', close: 1520.5 },
      { symbol: '000001.SZ', trade_date: '2026-12-30', close: 12.3 },
    ]);

    // Passthrough on standard object records
    const passthrough = mod.unpackColumnarPayload({
      rows: [{ symbol: '600519.SH', close: 1500 }],
    });
    assert.deepEqual(passthrough, [{ symbol: '600519.SH', close: 1500 }]);

    // fetchAssetBootstrap happy path
    const calledUrls = [];
    const okRes = await mod.fetchAssetBootstrap('600519.SH', {
      fields: ['bars', 'pit', 'watchlist'],
      fetcher: async (url) => {
        calledUrls.push(url);
        return {
          ok: true,
          status: 200,
          async json() {
            return {
              symbol: '600519.SH',
              bars: { available: true, found: true, symbol: '600519.SH', asset_meta: null, latest_bar: { close: 1520 }, coverage: null },
              watchlist: { in_watchlist: true, count: 1, watchlists: [] },
            };
          },
        };
      },
    });
    assert.equal(okRes.ok, true);
    assert.equal(okRes.fallbackUsed, false);
    assert.equal(calledUrls[0], '/api/research/assets/600519.SH/bootstrap?fields=bars%2Cpit%2Cwatchlist');
    assert.equal(okRes.data.watchlist.in_watchlist, true);

    // fetchAssetBootstrap graceful fallback on 404
    const fallbackRes = await mod.fetchAssetBootstrap('600519.SH', {
      fetcher: async () => ({ ok: false, status: 404, async json() { return {}; } }),
      fallbackLegacyFetcher: async (sym) => ({ symbol: sym, bars: { available: true, found: true, symbol: sym, asset_meta: null, latest_bar: null, coverage: null } }),
    });
    assert.equal(fallbackRes.ok, true);
    assert.equal(fallbackRes.fallbackUsed, true);
    assert.equal(fallbackRes.reason, 'http_404');

    // fetchColumnarDatasetPreview unpacks ?format=columnar
    const previewUrls = [];
    const previewRes = await mod.fetchColumnarDatasetPreview('bars_daily_raw', {
      limit: 5,
      fetcher: async (url) => {
        previewUrls.push(url);
        return {
          ok: true,
          status: 200,
          async json() {
            return {
              dataset_id: 'bars_daily_raw',
              format: 'columnar',
              columns: ['symbol', 'close'],
              column_types: { symbol: 'TEXT', close: 'DOUBLE' },
              rows: [['510300.SH', 4.12], ['511260.SH', 135.8]],
              total_count: 1000,
              sampled_count: 2,
              parquet_synced_at: '2026-12-30T08:00:00Z',
            };
          },
        };
      },
    });
    assert.equal(previewUrls[0], '/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=5&format=columnar');
    assert.equal(previewRes.ok, true);
    assert.equal(previewRes.format, 'columnar');
    assert.deepEqual(previewRes.rows, [
      { symbol: '510300.SH', close: 4.12 },
      { symbol: '511260.SH', close: 135.8 },
    ]);
  } finally {
    if (tmpDir) fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('VirtualList & VirtualMarketTable wire into MarketDashboardView & MarketSectorsView with graceful FakeDOM/SSR windowing', async (t) => {
  const nm = resolveNodeModulesDir();
  const esbuildEntry = path.join(nm, 'esbuild/lib/main.js');
  if (!fs.existsSync(esbuildEntry) || !fs.existsSync(path.join(nm, 'react-dom/server.js'))) {
    t.skip('frontend node_modules (esbuild/react) not installed in bare node-only lane');
    return;
  }
  const esbuild = await import(pathToFileURL(esbuildEntry).href);

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-w6-virt-'));
  const outfile = path.join(tmpDir, 'market-virt.cjs');
  try {
    await esbuild.build({
      stdin: {
        contents: `
          import React from 'react';
          import ReactDOMServer from 'react-dom/server';
          import { MarketDashboardView } from './MarketDashboardView';
          import { MarketSectorsView } from './MarketSectorsView';
          import { StrategyEtfSimWorkspace } from './StrategyEtfSimWorkspace';
          import { AssetChartTerminal } from './AssetChartTerminal';

          export function renderDashboard(props) {
            return ReactDOMServer.renderToStaticMarkup(React.createElement(MarketDashboardView, props));
          }
          export function renderSectors(props) {
            return ReactDOMServer.renderToStaticMarkup(React.createElement(MarketSectorsView, props));
          }
          export function renderEtf(props) {
            return ReactDOMServer.renderToStaticMarkup(React.createElement(StrategyEtfSimWorkspace, props));
          }
          export function renderChart(props) {
            return ReactDOMServer.renderToStaticMarkup(React.createElement(AssetChartTerminal, props));
          }
        `,
        resolveDir: SRC_DIR,
        loader: 'tsx',
      },
      bundle: true,
      format: 'cjs',
      platform: 'node',
      nodePaths: [nm],
      outfile,
    });
    const mod = await import(pathToFileURL(outfile).href);
    const api = mod.default || mod;

    // 1. Large HoldingsWatchlist (45 holdings > threshold 24) activates VirtualList windowing
    const largeHoldings = {};
    const largeQuotes = [];
    for (let i = 0; i < 45; i += 1) {
      const code = String(600000 + i);
      const sym = `${code}.SH`;
      largeHoldings[sym] = { symbol: sym, name: `持仓股${i}`, latest_close: 10 + i };
      largeQuotes.push({ symbol: sym, code, name: `持仓股${i}`, price: 10 + i, change_pct: 1.5, amount: 1e8 });
    }
    const dashHtml = api.renderDashboard({
      globalIndices: [],
      crossAssetItems: [],
      crossAssetByCode: {},
      allQuotes: largeQuotes,
      limitUpRows: [],
      limitUpDate: '2026-12-30',
      quotesTradeDate: '2026-12-30',
      quotesPreviousSession: false,
      industryFlows: [],
      flowsTradeDate: '2026-12-30',
      flowsPreviousSession: false,
      flowsFallbackPeriod: '',
      scaleSeriesByCode: {},
      holdingsBySymbol: largeHoldings,
      vetoesBySymbol: {},
      watchedSet: new Set(),
      previewSymbol: '',
      loading: false,
      onToggleWatchlist: () => {},
      onOpenPreview: () => {},
      onRefresh: () => {},
    });
    assert.match(dashHtml, /data-virtual-list="virtualized"/, 'Large HoldingsWatchlistCard must activate VirtualList');
    assert.match(dashHtml, /data-virtual-total="45"/);
    assert.match(dashHtml, /data-virtual-spacer="bottom"/, 'Virtualized list must emit bottom spacer');

    // 2. Large SentimentPoolTable (110 limit-up rows > threshold 60) & SectorFlowTable (75 sectors > threshold 40)
    const largeLimitUp = Array.from({ length: 110 }, (_, i) => ({
      symbol: `${String(300001 + i)}.SZ`,
      name: `涨停股${i}`,
      industry: i % 2 === 0 ? '半导体' : '机器人',
      price: 25 + i * 0.1,
      changePct: 10.0,
      streak: (i % 4) + 1,
      firstSeal: '09:35:00',
      brokenCount: 0,
      sealFund: 1.2e8,
      sealRatioPct: 5.5,
      amount: 8e8,
      turnoverPct: 9.2,
    }));
    const largeFlows = Array.from({ length: 75 }, (_, i) => ({
      board_id: `BK${1000 + i}`,
      name: `行业板块${i}`,
      change_pct: 2.1 - i * 0.05,
      main_net: (50 - i) * 1e7,
      main_ratio_pct: 3.1,
      super_net: 1e7,
      large_net: 2e7,
    }));
    const sectorsHtml = api.renderSectors({
      limitUpRows: largeLimitUp,
      limitUpDate: '2026-12-30',
      sectorKind: 'industry',
      sectorPeriod: 'today',
      sectorFlowsByKey: { 'industry:today': largeFlows },
      industryFlows: largeFlows,
      selectedBoardId: '',
      selectedBoardName: '',
      boardMembersById: {},
      boardMembersLoading: false,
      allQuotes: largeQuotes,
      holdingsBySymbol: largeHoldings,
      watchedSet: new Set(),
      previewSymbol: '',
      loading: false,
      onSelectSectorKind: () => {},
      onSelectSectorPeriod: () => {},
      onSelectBoard: () => {},
      onCloseBoard: () => {},
      onToggleWatchlist: () => {},
      onOpenPreview: () => {},
      onRefresh: () => {},
    });
    assert.match(sectorsHtml, /data-virtual-total="110"/, 'SentimentPoolTable must track all 110 rows without 60-row truncation');
    assert.match(sectorsHtml, /data-virtual-total="75"/, 'SectorFlowTable must track all 75 rows without 40-row truncation');
    const virtualizedMatches = sectorsHtml.match(/data-virtual-list="virtualized"/g) || [];
    assert.ok(virtualizedMatches.length >= 2, 'Both SentimentPoolTable and SectorFlowTable must virtualize large inputs');

    // 3. Smoke render StrategyEtfSimWorkspace & AssetChartTerminal after split
    const etfHtml = api.renderEtf({
      universe: { available: true, total: 2, items: [{ symbol: '510300.SH', name: '沪深300ETF', return_tier: 'adj_qfq' }] },
    });
    assert.match(etfHtml, /data-strategy-etf-sim-workspace="true"/);
    assert.match(etfHtml, /ETF 组合模拟/);

    const chartHtml = api.renderChart({});
    assert.match(chartHtml, /data-rwb-react-chart="true"/);
    assert.match(chartHtml, /data-kline-dropdown="adjustment"/);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('Built shell-dist exports StrategyEtfSimWorkspace, MarketWorkspace, and AssetChartTerminal cleanly', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist missing at ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist not built');
    return;
  }
  const shell = await import(pathToFileURL(SHELL_DIST_ENTRY).href);
  assert.equal(typeof shell.StrategyEtfSimWorkspace, 'function');
  assert.equal(typeof shell.MarketWorkspace, 'function');
  assert.equal(typeof shell.AssetChartTerminal, 'function');
});
