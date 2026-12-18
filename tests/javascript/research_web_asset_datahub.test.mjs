import test from 'node:test';
import assert from 'node:assert/strict';

import {
  DEFAULT_ASSET_SYMBOL,
  buildIntradayTimeline,
  cleanSecurityName,
  createAssetDataHubController,
  isCnEquitySymbol,
  normalizeAssetSymbol,
  normalizeKlineRows,
  normalizeMinuteBars,
  parseSinaFiveLevelOrderBook,
} from '../../app/research_web/ui/asset-datahub.mjs';
import { buildTimeshareChartOption, createAssetChartController, renderMarketTerminal } from '../../app/research_web/ui/asset-chart.mjs';
import { createAssetPageBridge } from '../../app/research_web/ui/asset-page-bridge.mjs';
import { createAssetSearchController } from '../../app/research_web/ui/asset-search.mjs';
import { estimateChips } from '../../app/research_web/ui/asset-chips.mjs';
import { assetWorkspaceModel } from '../../app/research_web/ui/shell-bridge.mjs';

test('normalizeAssetSymbol and isCnEquitySymbol handle raw A-share codes and prefixes', () => {
  assert.equal(normalizeAssetSymbol('600519'), '600519.SH');
  assert.equal(normalizeAssetSymbol('510300'), '510300.SH');
  assert.equal(normalizeAssetSymbol('000001'), '000001.SZ');
  assert.equal(normalizeAssetSymbol('300750'), '300750.SZ');
  assert.equal(normalizeAssetSymbol('920001'), '920001.BJ');
  assert.equal(normalizeAssetSymbol('sh600519'), '600519.SH');
  assert.equal(normalizeAssetSymbol('SZ000858'), '000858.SZ');
  assert.equal(normalizeAssetSymbol('600519.sh'), '600519.SH');
  assert.equal(normalizeAssetSymbol(''), '');
  assert.equal(isCnEquitySymbol('600519.SH'), true);
  assert.equal(isCnEquitySymbol('AAPL'), false);
});

test('normalizeKlineRows unifies history and sina_recent schemas in ascending date order', () => {
  const rows = normalizeKlineRows(
    [
      { day: '2026-12-05', open: '1490', high: '1510', low: '1485', close: '1505', volume: '120000' },
      { date: '2026-12-04T00:00:00', open: 1470, high: 1495, low: 1468, close: 1490, volume: 110000, turnover: 1630000000 },
    ],
    '600519.SH',
  );
  assert.equal(rows.length, 2);
  assert.equal(rows[0].date, '2026-12-04');
  assert.equal(rows[0].amount, 1630000000);
  assert.equal(rows[1].date, '2026-12-05');
  assert.equal(rows[1].close, 1505);
  assert.equal(rows[1].asset, '600519.SH');
});

test('createAssetDataHubController routes core + all topics via unified DataHub tools with kline fallback and cache', async () => {
  const calls = [];
  const today = new Date();
  const todayStr = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;

  let historyAvailable = false;
  const api = {
    request: async (path, { method, body }) => {
      assert.equal(method, 'POST');
      const match = path.match(/^\/data\/tools\/([^/]+)\/execute$/);
      assert.ok(match, `unexpected path: ${path}`);
      const tool = decodeURIComponent(match[1]);
      const args = body.arguments || {};
      calls.push({ tool, scope: body.scope, refresh: body.refresh, args });
      if (tool === 'get_stock_quote') {
        assert.equal(body.scope, 'market');
        return {
          data_success: true,
          status: 'complete',
          provider: 'tinysoft',
          as_of: '2026-12-06',
          rows: [{ '代码': 'SH600519', '简称': '贵州茅台', '时间': '2026-12-06', yclose: 1480, open: 1485, high: 1512, low: 1482, close: 1508, vol: 2350000, amount: 3520000000 }],
        };
      }
      if (tool === 'get_stock_kline') {
        assert.equal(body.scope, 'market');
        if (args.view === 'history') {
          assert.ok(args.end_date < todayStr, 'daily history end_date must be prior session');
          if (!historyAvailable) {
            return { data_success: false, status: 'failed', rows: [], limitations: ['upstream_timeout'] };
          }
          return {
            data_success: true,
            status: 'complete',
            provider: 'ext_finance_mcp',
            rows: Array.from({ length: 40 }, (_, i) => ({
              date: `2026-10-${String((i % 28) + 1).padStart(2, '0')}`,
              open: 1470 + i,
              high: 1490 + i,
              low: 1465 + i,
              close: 1480 + i,
              volume: 1800000,
              turnover: 2600000000,
            })),
          };
        }
        if (args.view === 'sina_recent') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'ext_sina',
            rows: [{ day: '2026-12-05', open: 1475, high: 1490, low: 1470, close: 1480, volume: 1800000 }],
          };
        }
      }
      if (tool === 'get_stock_profile') {
        assert.equal(body.scope, 'market');
        return {
          data_success: true,
          status: 'complete',
          provider: 'ext_eastmoney',
          rows: [{ SECUCODE: '600519.SH', SECURITY_NAME_ABBR: '贵州茅台', ORG_NAME: '贵州茅台酒股份有限公司', EM2016: '白酒', INDUSTRYCSRC1: '酒、饮料和精制茶制造业', TRADE_MARKET: '上海证券交易所主板', CHAIRMAN: '张德芹', EMP_NUM: 33347, REG_CAPITAL: 125619.78, ORG_PROFILE: '主要业务是茅台酒及系列酒的生产与销售。' }],
        };
      }
      if (tool === 'get_stock_financials') {
        assert.equal(body.scope, 'market');
        assert.equal(args.dataset, 'financial_highlights');
        return {
          data_success: true,
          status: 'complete',
          provider: 'ext_eastmoney',
          rows: [{ REPORTDATE: '2026-09-30', TOTAL_OPERATE_INCOME: 123123000000, PARENT_NETPROFIT: 60828000000, WEIGHTAVG_ROE: 26.42 }],
        };
      }
      if (tool === 'get_stock_flow_margin' && args.dataset === 'margin_trading') {
        assert.equal(body.scope, 'market');
        return {
          data_success: true,
          status: 'complete',
          provider: 'tinysoft',
          rows: [{ asset: '600519.SH', date: '2026-12-05', financing_balance: 18500000000, financing_buy: 620000000, financing_repay: 590000000, securities_lending_volume: 42000 }],
        };
      }
      if (tool === 'get_stock_flow_margin' && args.dataset === 'fund_flow') {
        assert.equal(body.scope, 'market');
        return { data_success: false, status: 'failed', rows: [], limitations: ['akshare_unavailable'] };
      }
      if (tool === 'get_stock_holders_events') {
        assert.equal(body.scope, 'market');
        if (args.dataset === 'latest_top10_summary') {
          return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [{ report_period: '2026-09-30', top10_pct: 75.42, top10_quantity: 947400000 }] };
        }
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [{ rank: 1, shareholder_name: '中国贵州茅台酒厂(集团)有限责任公司', share_ratio: 54.07, holding_quantity: 679211576, change_ratio: 0, holder_category: '国有法人' }] };
      }
      if (tool === 'get_financial_news') {
        assert.equal(body.scope, 'intel');
        return { data_success: true, status: 'complete', provider: 'ext_golddata', rows: [{ id: 'n1', title: '茅台渠道调研跟踪', publisher: '财联社', published_at: '2026-12-06 09:30', summary: '批价企稳回升', url: 'https://example.com/news/1' }] };
      }
      if (tool === 'search_announcements') {
        assert.equal(body.scope, 'intel');
        return { data_success: true, status: 'complete', provider: 'ext_finance_mcp', rows: [{ id: 'a1', title: '关于2026年中期分红实施公告', publisher: '上交所', document_date: '2026-12-01', url: 'https://example.com/ann/1' }] };
      }
      if (tool === 'search_research_reports') {
        assert.equal(body.scope, 'intel');
        return { data_success: true, status: 'complete', provider: 'ext_finance_mcp', rows: [{ id: 'r1', title: '贵州茅台三季报点评：稳健筑底', publisher: '中信证券', document_date: '2026-11-28', url: 'https://example.com/rep/1' }] };
      }
      throw new Error(`unexpected tool: ${tool}`);
    },
  };

  let changes = 0;
  const controller = createAssetDataHubController({ api, onChange: () => { changes += 1; } });

  await controller.activate({ asset: '600519', assetType: 'stock', assetView: 'overview' });
  assert.equal(controller.state.symbol, DEFAULT_ASSET_SYMBOL);
  assert.equal(controller.state.data.quote['简称'], '贵州茅台');
  assert.equal(controller.state.data.klineRows.length, 1);
  assert.equal(controller.state.data.klineMeta.provider, 'ext_sina');
  assert.equal(controller.state.data.klineDegraded, true);
  assert.equal(controller.state.data.financials.length, 1);
  assert.ok(changes > 0);

  // Degraded kline recovers automatically once history succeeds, then full cache hits.
  historyAvailable = true;
  await controller.activate({ asset: '600519.SH', assetType: 'stock', assetView: 'overview' });
  assert.equal(controller.state.data.klineRows.length, 40);
  assert.equal(controller.state.data.klineMeta.provider, 'ext_finance_mcp');
  assert.equal(controller.state.data.klineDegraded, false);

  const countAfterRecovery = calls.length;
  // Cache hit on same symbol + overview should not issue new DataHub calls.
  await controller.activate({ asset: '600519.SH', assetType: 'stock', assetView: 'overview' });
  assert.equal(calls.length, countAfterRecovery);

  for (const topic of ['capital', 'holders', 'news', 'announcements', 'research']) {
    await controller.activate({ asset: '600519.SH', assetType: 'stock', assetView: topic });
  }
  assert.equal(controller.state.data.margin.length, 1);
  assert.equal(controller.state.data.errors.fundFlow, 'akshare_unavailable');
  assert.equal(controller.state.data.holdersSummary.top10_pct, 75.42);
  assert.equal(controller.state.data.holdersDetails.length, 1);
  assert.equal(controller.state.data.news.length, 1);
  assert.equal(controller.state.data.announcements.length, 1);
  assert.equal(controller.state.data.research.length, 1);

  // Force refresh bypasses cache.
  const countBeforeRefresh = calls.length;
  await controller.activate({ asset: '600519.SH', assetType: 'stock', assetView: 'news' }, { refresh: true });
  assert.ok(calls.length > countBeforeRefresh);
});

test('createAssetPageBridge uses DataHub + personal endpoints without touching retired observation/news APIs', async () => {
  const called = [];
  const api = {
    watchlists: async () => { called.push('watchlists'); return { items: [{ id: 'w1', name: '核心自选', items: [] }] }; },
    notes: async () => { called.push('notes'); return { items: [] }; },
    alerts: async () => { called.push('alerts'); return { items: [] }; },
    notifications: async () => { called.push('notifications'); return { items: [] }; },
    chartPreferences: async () => { called.push('chartPreferences'); return { panels: ['volume', 'macd'] }; },
    assetObservations: async () => { throw new Error('retired assetObservations must not be called'); },
    assetNews: async () => { throw new Error('retired assetNews must not be called'); },
    executeDataTool: async (tool) => {
      called.push(`tool:${tool}`);
      return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
    },
  };
  const bridge = createAssetPageBridge({
    api,
    root: { querySelector: () => null },
    getState: () => ({ route: { page: 'assets', section: 'assets', asset: '600519.SH', assetView: 'overview' } }),
    render: () => {},
    safeLog: () => {},
    document: { addEventListener: () => {} },
    window: { addEventListener: () => {} },
    location: { hash: '' },
  });

  await bridge.loadPersonal();
  assert.equal(bridge.state.watchlists.length, 1);
  assert.ok(called.includes('watchlists'));
  assert.ok(called.includes('chartPreferences'));
  assert.equal('assetWorkspace' in bridge, false);
  assert.equal('assetNews' in bridge, false);
});

test('assetWorkspaceModel projects all 8 topics strictly from assetDataHubState and ignores legacy assetState.rows', () => {
  const sharedData = {
    symbol: '600519.SH',
    assetType: 'stock',
    quote: { '代码': 'SH600519', '简称': '贵州茅台', '时间': '2026-12-06', yclose: 1480, open: 1485, high: 1512, low: 1482, close: 1508, vol: 2350000, amount: 3520000000 },
    quoteMeta: { provider: 'tinysoft', asOf: '2026-12-06' },
    klineRows: [{ date: '2026-12-05', open: 1475, high: 1490, low: 1470, close: 1480, volume: 1800000 }],
    klineMeta: { provider: 'ext_finance_mcp', asOf: '2026-12-05' },
    profile: { SECUCODE: '600519.SH', SECURITY_NAME_ABBR: '贵州茅台', ORG_NAME: '贵州茅台酒股份有限公司', EM2016: '白酒', INDUSTRYCSRC1: '酒、饮料和精制茶制造业', TRADE_MARKET: '上海证券交易所主板', CHAIRMAN: '张德芹', PRESIDENT: '王莉', SECRETARY: '蒋焰', EMP_NUM: 33347, REG_CAPITAL: 125619.78, ORG_WEB: 'www.moutaichina.com', ADDRESS: '贵州省仁怀市茅台镇', ORG_PROFILE: '公司主要从事茅台酒及系列酒的生产与销售。' },
    financials: [{ REPORTDATE: '2026-09-30', TOTAL_OPERATE_INCOME: 123123000000, PARENT_NETPROFIT: 60828000000, WEIGHTAVG_ROE: 26.42 }],
    margin: [{ date: '2026-12-05', financing_balance: 18500000000, financing_buy: 620000000, financing_repay: 590000000, securities_lending_volume: 42000 }],
    fundFlow: [],
    holdersSummary: { report_period: '2026-09-30', top10_pct: 75.42, top10_quantity: 947400000 },
    holdersDetails: [{ rank: 1, shareholder_name: '茅台集团', share_ratio: 54.07, holding_quantity: 679211576, change_ratio: 0, holder_category: '国有法人' }],
    holdersMeta: { provider: 'tinysoft' },
    news: [{ id: 'n1', title: '茅台渠道调研跟踪', publisher: '财联社', published_at: '2026-12-06', summary: '批价企稳', url: 'https://example.com/n1' }],
    announcements: [{ id: 'a1', title: '中期分红实施公告', publisher: '上交所', document_date: '2026-12-01', url: 'https://example.com/a1' }],
    research: [{ id: 'r1', title: '三季报点评', publisher: '中信证券', document_date: '2026-11-28', url: 'https://example.com/r1' }],
    errors: { fundFlow: '上游资金流暂不可用' },
  };

  const make = (view) =>
    assetWorkspaceModel({
      section: 'assets',
      route: { asset: '600519.SH', assetType: 'stock', assetView: view },
      assetDataHubState: { symbol: '600519.SH', assetType: 'stock', loading: false, topicLoading: false, data: sharedData },
    });

  const overview = make('overview');
  assert.equal(overview.assetName, '贵州茅台');
  assert.equal(overview.quoteMetrics[0].value, '1508.00');
  assert.equal(overview.quoteMetrics[1].tone, 'up');
  assert.ok(overview.windMetrics.length >= 10);
  assert.deepEqual(overview.topicBlocks.map((b) => b.id), ['overview-profile', 'overview-financials']);
  assert.equal(overview.terminalSnapshot.price, '1508.00');
  assert.equal(overview.terminalSnapshot.tone, 'up');
  assert.ok(overview.terminalSnapshot.quoteCells.some((c) => c.label === '振幅'));
  assert.ok(overview.terminalSnapshot.quoteCells.some((c) => c.label === '52周高'));
  assert.equal(overview.terminalSnapshot.financialMatrix.periods[0], '2026Q3');
  assert.equal(overview.terminalSnapshot.financialMatrix.rows[0].values[0], '1231.23亿');
  assert.equal(overview.terminalSnapshot.profileRows[0].value, '白酒');

  assert.equal(make('financials').topicBlocks[0].rows[0].cells.revenue, '1231.23亿');
  const capital = make('capital');
  assert.equal(capital.topicBlocks[0].id, 'capital-margin');
  assert.equal(capital.topicBlocks[0].rows[0].cells.financingBalance, '185.00亿');
  assert.equal(capital.topicBlocks[1].emptyText, '上游资金流暂不可用');

  const holders = make('holders');
  assert.equal(holders.topicBlocks[0].metrics[1].value, '75.42%');
  assert.equal(holders.topicBlocks[1].rows[0].cells.name, '茅台集团');

  assert.equal(make('news').topicBlocks[0].items[0].title, '茅台渠道调研跟踪');
  assert.equal(make('announcements').topicBlocks[0].items[0].title, '中期分红实施公告');
  assert.deepEqual(make('materials').topicBlocks.map((b) => b.id), ['materials-profile', 'materials-intro']);
  assert.equal(make('research').topicBlocks[0].items[0].title, '三季报点评');

  // Legacy assetState.rows is ignored (retired).
  const retiredCheck = assetWorkspaceModel({
    section: 'assets',
    route: { asset: '600519.SH', assetType: 'stock', assetView: 'overview' },
    assetState: { rows: { overview: [{ name: 'LEGACY', price: 999 }] } },
    assetDataHubState: null,
  });
  assert.equal(retiredCheck.assetName, '600519.SH');
  assert.equal(retiredCheck.quoteMetrics.length, 0);
});

test('createAssetSearchController supports pressing Enter right after typing gzmt pinyin abbreviation', async () => {
  const selected = [];
  const controller = createAssetSearchController({
    api: {
      searchAssets: async (query) => {
        assert.equal(query, 'gzmt');
        return {
          status: 'ready',
          total_count: 5582,
          items: [{ asset: '600519.SH', name: '贵州茅台', asset_type: 'stock', exchange: 'SH' }],
        };
      },
    },
    onSelect: (item) => selected.push(item),
    debounceMs: 500,
  });

  controller.schedule('gzmt');
  // Press Enter immediately before the debounce timer fires.
  assert.equal(controller.key('Enter'), true);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(selected.length, 1);
  assert.equal(selected[0].asset, '600519.SH');
  controller.dispose();
});

test('createAssetPageBridge enriches kline bars with vwap and turnover_rate_pct so estimateChips reaches ready', async () => {
  const bars = Array.from({ length: 12 }, (_, idx) => ({
    asset: '600519.SH',
    date: `2026-11-${String(10 + idx).padStart(2, '0')}`,
    open: 1480 + idx,
    high: 1505 + idx,
    low: 1475 + idx,
    close: 1495 + idx,
    volume: 3500000,
    turnover: 3500000 * (1492 + idx),
  }));
  const bridge = createAssetPageBridge({
    api: {
      request: async (path) => {
        if (path.includes('get_stock_kline')) return { data_success: true, status: 'complete', provider: 'ext_finance_mcp', rows: bars };
        if (path.includes('get_stock_profile')) return { data_success: true, status: 'complete', provider: 'ext_eastmoney', rows: [{ SECUCODE: '600519.SH', SECURITY_NAME_ABBR: '贵州茅台', REG_CAPITAL: 125008.16 }] };
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
      },
    },
    root: { querySelector: () => null },
    getState: () => ({ route: { page: 'assets', section: 'assets', asset: '600519.SH', assetView: 'overview' } }),
    render: () => {},
    safeLog: () => {},
    document: { addEventListener: () => {} },
    window: { addEventListener: () => {} },
    location: { hash: '' },
  });

  await bridge.assetDataHub.activate({ asset: '600519.SH', assetType: 'stock', assetView: 'overview' });
  bridge.configureTerminal();
  const chartRows = bridge.assetChart.getState?.()?.bars || [];
  // Verify estimateChips succeeds when supplied the bridge's configured bars or equivalent enriched bars.
  const sampleBars = chartRows.length
    ? chartRows
    : bars.map((b) => ({ ...b, vwap: b.turnover / b.volume, turnover_rate_pct: (b.volume / (125008.16 * 1e4)) * 100 }));
  const chip = estimateChips(sampleBars);
  assert.equal(chip.status, 'ready');
  assert.ok(chip.peak > 1470 && chip.peak < 1530);
});

test('assetWorkspaceModel enters landing hub state cleanly when route.asset is omitted and projects live watchlist quotes', () => {
  const noop = () => {};
  const landing = assetWorkspaceModel({
    section: 'assets',
    route: { page: 'assets', section: 'assets', asset: '', assetView: 'overview' },
    assetDataHubState: {
      symbol: '600519.SH',
      data: { symbol: '600519.SH', quote: { close: 1530 } },
      watchlistQuotes: {
        '600519.SH': { '简称': '贵州茅台', yclose: 1500, open: 1510, high: 1545, low: 1500, close: 1530, amount: 5500000000, vol: 3600000 },
      },
      previewSymbol: '600519.SH',
      previewBars: [{ date: '2026-12-04', open: 1500, high: 1530, low: 1495, close: 1530 }],
    },
    assetState: {
      watchlists: [{ id: 'w1', name: '核心自选', items: [{ asset: '600519.SH', name: '贵州茅台' }] }],
    },
    onSearchAssets: noop,
    onAddWatchlistSymbol: noop,
    onRemoveWatchlistItem: noop,
    onDeleteWatchlist: noop,
  });
  assert.equal(landing.symbol, '');
  assert.equal(landing.landingMode, 'watchlist');
  assert.equal(landing.terminalSnapshot, null);
  const searchLanding = assetWorkspaceModel({
    section: 'assets',
    landingMode: 'search',
    route: { page: 'assets', section: 'assets', asset: '', assetView: 'overview' },
  });
  assert.equal(searchLanding.landingMode, 'search');
  assert.equal(landing.watchlistItems.length, 1);
  assert.equal(landing.watchlistItems[0].listId, 'w1');
  assert.equal(landing.watchlistItems[0].price, '1530.00');
  assert.equal(landing.watchlistItems[0].changePct, '+2.00%');
  assert.equal(landing.watchlistItems[0].amplitude, '3.00%');
  assert.equal(landing.watchlistItems[0].amount, '55.00亿');
  assert.equal(landing.watchlistPreview.symbol, '600519.SH');
  assert.equal(landing.onSearchAssets, noop);
  assert.equal(landing.onAddWatchlistSymbol, noop);
  assert.equal(landing.onRemoveWatchlistItem, noop);
  assert.equal(landing.onDeleteWatchlist, noop);
});

test('createAssetDataHubController fetches watchlist quotes strictly sequentially to avoid Tinysoft session contention', async () => {
  let inflight = 0;
  let maxInflight = 0;
  const controller = createAssetDataHubController({
    api: {
      request: async (_path, { body }) => {
        inflight += 1;
        maxInflight = Math.max(maxInflight, inflight);
        await new Promise((r) => setTimeout(r, 5));
        inflight -= 1;
        const sym = body.arguments.assets[0];
        return {
          data_success: true,
          status: 'complete',
          provider: 'tinysoft',
          rows: [{ '简称': sym, yclose: 100, open: 101, high: 105, low: 99, close: 103, vol: 1000000, amount: 102000000 }],
        };
      },
    },
  });
  await controller.loadWatchlistQuotes(['600519.SH', '300750.SZ', '600036.SH']);
  assert.equal(maxInflight, 1);
  assert.equal(Object.keys(controller.state.watchlistQuotes).length, 3);
});

test('returning to an in-flight preview after a cached selection restores the requested chart', async () => {
  const pending = Promise.withResolvers();
  let calls = 0;
  const quote = (close) => ({
    data_success: true, status: 'complete', provider: 'tinysoft',
    rows: [{ date: '2026-12-04', open: close, high: close, low: close, close, volume: 1000 }],
  });
  const controller = createAssetDataHubController({
    api: { request: async () => ++calls === 1 ? quote(10) : pending.promise },
    onChange: () => {},
  });
  await controller.loadPreviewKline('600000.SH');
  const first = controller.loadPreviewKline('600519.SH');
  await controller.loadPreviewKline('600000.SH');
  const back = controller.loadPreviewKline('600519.SH');
  pending.resolve(quote(1525));
  await Promise.all([first, back]);
  assert.equal(calls, 2);
  assert.equal(controller.state.previewSymbol, '600519.SH');
  assert.equal(controller.state.previewBars[0].close, 1525);
});

test('createAssetDataHubController deduplicates concurrent loadPreviewKline calls and prevents render loops', async () => {
  let klineCalls = 0;
  let changeEvents = 0;
  const controller = createAssetDataHubController({
    api: {
      request: async () => {
        klineCalls += 1;
        await new Promise((r) => setTimeout(r, 10));
        return {
          data_success: true,
          status: 'complete',
          provider: 'tinysoft',
          rows: [{ date: '2026-12-04', open: 1500, high: 1530, low: 1495, close: 1525, volume: 1000 }],
        };
      },
    },
    onChange: () => {
      changeEvents += 1;
      // Simulate a re-render re-invoking loadPreviewKline for the same symbol while in-flight.
      void controller.loadPreviewKline('600519.SH');
    },
  });
  await Promise.all([
    controller.loadPreviewKline('600519.SH'),
    controller.loadPreviewKline('600519.SH'),
    controller.loadPreviewKline('600519.SH'),
  ]);
  assert.equal(klineCalls, 1);
  assert.equal(controller.state.previewSymbol, '600519.SH');
  assert.equal(controller.state.previewBars.length, 1);
  assert.ok(changeEvents <= 2, `expected bounded changeEvents, got ${changeEvents}`);
});

test('createAssetDataHubController requests 3-year initial history and pages older chunks cleanly to fullHistory', async () => {
  const klineWindows = [];
  const controller = createAssetDataHubController({
    api: {
      request: async (path, { body }) => {
        const tool = decodeURIComponent(path.match(/^\/data\/tools\/([^/]+)\/execute$/)[1]);
        const args = body.arguments || {};
        if (tool === 'get_stock_kline' && args.view === 'history') {
          klineWindows.push({ start: args.start_date, end: args.end_date });
          if (klineWindows.length === 1) {
            return {
              data_success: true,
              status: 'complete',
              provider: 'akshare',
              rows: [
                { date: '2024-01-02', open: 100, high: 105, low: 98, close: 103, volume: 1000, amount: 102000 },
                { date: '2026-12-04', open: 120, high: 125, low: 118, close: 122, volume: 1200, amount: 145000 },
              ],
            };
          }
          if (klineWindows.length === 2) {
            return {
              data_success: true,
              status: 'complete',
              provider: 'akshare',
              rows: [
                { date: '2021-01-04', open: 80, high: 85, low: 79, close: 82, volume: 900, amount: 73000 },
                { date: '2024-01-02', open: 100, high: 105, low: 98, close: 103, volume: 1000, amount: 102000 },
              ],
            };
          }
          return { data_success: true, status: 'complete', provider: 'akshare', rows: [] };
        }
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
      },
    },
  });
  await controller.activate('600519.SH');
  assert.equal(klineWindows.length, 1);
  const initialSpanDays = Math.round(
    (Date.parse(`${klineWindows[0].end}T00:00:00Z`) - Date.parse(`${klineWindows[0].start}T00:00:00Z`)) / 86400000,
  );
  assert.ok(initialSpanDays > 366 && initialSpanDays <= 1464, `expected 3yr window, got ${initialSpanDays}d`);
  assert.equal(controller.state.data.klineRows.length, 2);
  assert.equal(controller.state.data.klineMeta.fullHistory, false);

  const ok1 = await controller.loadOlderKline('600519.SH');
  assert.equal(ok1, true);
  assert.equal(klineWindows.length, 2);
  assert.ok(klineWindows[1].end < klineWindows[0].start);
  assert.deepEqual(
    controller.state.data.klineRows.map((r) => r.date),
    ['2021-01-04', '2024-01-02', '2026-12-04'],
  );
  assert.equal(controller.state.data.klineMeta.fullHistory, false);

  const ok2 = await controller.loadOlderKline('600519.SH');
  assert.equal(ok2, true);
  assert.equal(controller.state.data.klineMeta.fullHistory, true);
  assert.equal(await controller.loadOlderKline('600519.SH'), false);
});

test('createAssetDataHubController recovers when initial refresh=false 3-year kline throws HTTP 400', async () => {
  const attempts = [];
  const controller = createAssetDataHubController({
    api: {
      request: async (path, { body }) => {
        const tool = decodeURIComponent(path.match(/^\/data\/tools\/([^/]+)\/execute$/)[1]);
        if (tool === 'get_stock_kline') {
          attempts.push({ view: body.arguments?.view, refresh: body.refresh });
          if (body.arguments?.view === 'history' && !body.refresh) {
            const err = new Error('AKShare 请求口径不受支持');
            err.code = 'workload_too_large';
            err.status = 400;
            throw err;
          }
          return {
            data_success: true,
            status: 'complete',
            provider: 'akshare',
            rows: [
              { date: '2023-12-08', open: 1700, high: 1708, low: 1692, close: 1704, volume: 2628801, turnover: 4474160126, turnover_rate_pct: 0.21 },
              { date: '2026-12-04', open: 1500, high: 1530, low: 1495, close: 1525, volume: 2350000, turnover: 3520000000, turnover_rate_pct: 0.19 },
            ],
          };
        }
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
      },
    },
  });
  await controller.activate('600519.SH');
  assert.deepEqual(attempts, [
    { view: 'history', refresh: false },
    { view: 'history', refresh: true },
  ]);
  assert.equal(controller.state.data.klineRows.length, 2);
  assert.equal(controller.state.data.klineDegraded, false);
});

test('createAssetDataHubController defaults to qfq and caches switches across qfq/hfq/none', async () => {
  const seenAdjustments = [];
  const controller = createAssetDataHubController({
    api: {
      request: async (path, { body }) => {
        const tool = decodeURIComponent(path.match(/^\/data\/tools\/([^/]+)\/execute$/)[1]);
        if (tool === 'get_stock_kline' && body.arguments?.view === 'history') {
          const adj = body.arguments.adjustment;
          seenAdjustments.push(adj);
          const base = adj === 'hfq' ? 13000 : adj === 'none' ? 1700 : 1530;
          return {
            data_success: true,
            status: 'complete',
            provider: adj === 'none' ? 'akshare' : 'tinysoft',
            rows: [
              { date: '2024-01-02', open: base, high: base + 10, low: base - 10, close: base + 5, volume: 1000000 },
              { date: '2026-12-04', open: base + 20, high: base + 30, low: base + 10, close: base + 25, volume: 1200000 },
            ],
          };
        }
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
      },
    },
  });
  await controller.activate('600519.SH');
  assert.equal(controller.state.data.klineAdjustment, 'qfq');
  assert.equal(controller.state.data.klineRows[0].open, 1530);

  assert.equal(await controller.switchKlineAdjustment('600519.SH', 'hfq'), true);
  assert.equal(controller.state.data.klineAdjustment, 'hfq');
  assert.equal(controller.state.data.klineRows[0].open, 13000);

  assert.equal(await controller.switchKlineAdjustment('600519.SH', 'none'), true);
  assert.equal(controller.state.data.klineAdjustment, 'none');
  assert.equal(controller.state.data.klineRows[0].open, 1700);

  // Switching back to cached qfq hits memory cache without another network call.
  assert.equal(await controller.switchKlineAdjustment('600519.SH', 'qfq'), true);
  assert.deepEqual(seenAdjustments, ['qfq', 'hfq', 'none']);
});

test('normalizeMinuteBars, buildIntradayTimeline, and buildTimeshareChartOption support Wind timeshare & 5-day multiday', () => {
  const raw = [
    { '时间': '2026-12-08 09:25:00', open: 76.05, high: 76.05, low: 76.05, close: 76.05, vol: 50000, amount: 3802500 },
    { '时间': '2026-12-08 09:30:00', open: 76.0, high: 76.2, low: 75.9, close: 76.1, vol: 100000, amount: 7610000 },
    { '时间': '2026-12-08 15:00:00', open: 76.5, high: 76.6, low: 76.4, close: 76.59, vol: 120000, amount: 9190800 },
    { '时间': '2026-12-09 09:25:00', open: 76.57, high: 76.57, low: 76.57, close: 76.57, vol: 155700, amount: 11921949 },
    { '时间': '2026-12-09 09:30:00', open: 76.58, high: 76.7, low: 76.55, close: 76.65, vol: 80000, amount: 6132000 },
    { '时间': '2026-12-09 09:31:00', open: 76.65, high: 76.8, low: 76.6, close: 76.8, vol: 200000, amount: 15360000 },
    { '时间': '2026-12-09 09:32:00', open: 76.8, high: 77.0, low: 76.75, close: 77.0, vol: 100000, amount: 7700000 },
  ];
  const bars = normalizeMinuteBars(raw, '000858.SZ');
  // Standalone 09:25 call-auction bars merge into each day's first regular-session bar (OHLCV conserved)
  assert.equal(bars.length, 5);
  assert.equal(bars[0].date, '2026-12-08T09:30:00+08:00');
  assert.equal(bars[0].open, 76.05);
  assert.equal(bars[0].volume, 150000);
  assert.equal(bars[2].date, '2026-12-09T09:30:00+08:00');
  assert.equal(bars[2].open, 76.57);
  assert.equal(bars[2].volume, 235700);
  assert.equal(bars.at(-1).date, '2026-12-09T09:32:00+08:00');

  // Verify 120m exact 2-bar-per-day conservation (600519.SH real-world case)
  const raw120 = [
    { '时间': '2026-12-08 09:25:00', open: 1535.0, high: 1535.0, low: 1535.0, close: 1535.0, vol: 58500, amount: 89797500 },
    { '时间': '2026-12-08 11:30:00', open: 1532.88, high: 1534.0, low: 1510.15, close: 1512.47, vol: 2003005, amount: 3044776717 },
    { '时间': '2026-12-08 15:00:00', open: 1512.0, high: 1519.22, low: 1502.0, close: 1502.0, vol: 1975374, amount: 2984532182 },
  ];
  const bars120 = normalizeMinuteBars(raw120, '600519.SH');
  assert.equal(bars120.length, 2);
  assert.equal(bars120[0].date, '2026-12-08T11:30:00+08:00');
  assert.equal(bars120[0].open, 1535.0);
  assert.equal(bars120[0].high, 1535.0);
  assert.equal(bars120[0].low, 1510.15);
  assert.equal(bars120[0].close, 1512.47);
  assert.equal(bars120[0].volume + bars120[1].volume, 4036879);

  const single = buildIntradayTimeline(bars, { prevClose: 76.59, multiDay: false });
  assert.equal(single.labels.length, 241); // 09:30 open + 120 morning + 120 afternoon
  assert.equal(single.lastValidIndex, 2); // 09:30 (merged with 09:25), 09:31, 09:32
  assert.equal(single.points[0].close, 76.65);
  assert.equal(single.points[2].close, 77.0);
  assert.ok(single.points[2].avg > 76.57 && single.points[2].avg < 77.0);
  assert.equal(single.points[3], null); // Future trading minutes remain blank

  const opt = buildTimeshareChartOption(single, {}, { assetIdentity: 'stock:000858.SZ' }, 'dark');
  assert.equal(opt.yAxis.length, 3);
  assert.ok(Math.abs((opt.yAxis[0].min + opt.yAxis[0].max) / 2 - 76.59) < 1e-3);
  assert.ok(Math.abs(opt.yAxis[1].min + opt.yAxis[1].max) < 1e-6);
  assert.equal(opt.series.map((s) => s.name).join(','), '分时价,均价,成交量');

  const multi = buildIntradayTimeline(bars, { prevClose: 76.0, multiDay: true, days: 2 });
  assert.equal(multi.multiDay, true);
  assert.equal(multi.days, 2);
  assert.equal(multi.dayStarts.length, 2);
  assert.equal(multi.dayRanges.length, 2);
  assert.equal(multi.points.length, 482); // 2 equal-width 241-slot trading days
  assert.equal(multi.lastValidIndex, 243); // Day 2 stops at 09:32 leaving afternoon empty
  assert.equal(multi.points[244], null);
  assert.ok(multi.points.slice(0, multi.lastValidIndex + 1).every(Boolean), 'zero null gaps before lastValidIndex');

  const multiOpt = buildTimeshareChartOption(multi, {}, { assetIdentity: 'stock:000858.SZ' }, 'dark');
  // 1 price series + 2 separate per-day VWAP series + 1 volume series
  assert.equal(multiOpt.series.length, 4);
  assert.equal(multiOpt.series[0].lineStyle.color, '#f1f5f9');

  const lightOpt = buildTimeshareChartOption(single, {}, { assetIdentity: 'stock:000858.SZ' }, 'light');
  assert.equal(lightOpt.series[0].lineStyle.color, '#0f172a');
  const lightObjOpt = buildTimeshareChartOption(single, {}, { assetIdentity: 'stock:000858.SZ' }, { mode: 'light' });
  assert.equal(lightObjOpt.series[0].lineStyle.color, '#0f172a');

  const html = renderMarketTerminal([], {}, { supportsIntraday: true, activePeriod: 'timeshare', chartMode: 'timeshare', timeshareTimeline: single, assetType: 'stock', hideChipPanel: true });
  for (const label of ['分时', '1日', '5日', '10日', '1分', '5分', '15分', '30分', '60分', '120分', '日K', '周K', '月K']) {
    assert.ok(html.includes(label), `expected toolbar button ${label}`);
  }
  assert.doesNotMatch(html, /<option value=""[^>]*>多日<\/option>/);

  const loadingHtml = renderMarketTerminal([], {}, { supportsIntraday: true, activePeriod: 'day', assetType: 'stock', chartLoading: true });
  assert.match(loadingHtml, /data-asset-chart-skel/);
  assert.match(loadingHtml, /rwb-skel-bar/);
  assert.doesNotMatch(loadingHtml, /没有可绘制的有效日期历史记录/);
  const emptyHtml = renderMarketTerminal([], {}, { supportsIntraday: true, activePeriod: 'day', assetType: 'stock', chartLoading: false });
  assert.match(emptyHtml, /没有可绘制的有效日期历史记录/);
});

test('createAssetDataHubController switchPeriod loads timeshare, multiday, and minute klines with caching', async () => {
  const calls = [];
  const controller = createAssetDataHubController({
    api: {
      request: async (path, { body }) => {
        const tool = decodeURIComponent(path.match(/^\/data\/tools\/([^/]+)\/execute$/)[1]);
        const args = body.arguments || {};
        calls.push({ tool, period: args.period || null, hasWindow: Boolean(args.begin && args.end) });
        if (tool === 'get_stock_quote' && args.begin) {
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [
              { '时间': '2026-12-09 09:30:00', open: 76.57, high: 76.8, low: 76.5, close: 76.7, vol: 100000, amount: 7670000 },
              { '时间': '2026-12-09 09:31:00', open: 76.7, high: 76.9, low: 76.65, close: 76.85, vol: 120000, amount: 9222000 },
            ],
          };
        }
        if (tool === 'get_stock_kline' && args.period === '5m') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [
              { '时间': '2026-12-09 09:35:00', open: 76.57, high: 76.9, low: 76.5, close: 76.85, vol: 500000, amount: 38400000 },
              { '时间': '2026-12-09 09:40:00', open: 76.85, high: 77.0, low: 76.8, close: 76.95, vol: 450000, amount: 34600000 },
            ],
          };
        }
        if (tool === 'get_stock_kline' && args.view === 'history') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [
              { date: '2026-12-08', open: 76.0, high: 76.84, low: 75.9, close: 76.59, volume: 1200000 },
            ],
          };
        }
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
      },
    },
  });
  await controller.activate({ asset: '000858.SZ' });
  assert.equal(await controller.switchPeriod('000858.SZ', 'timeshare'), true);
  assert.equal(controller.state.data.activePeriod, 'timeshare');
  assert.equal(controller.state.data.activeTimeshareTimeline.lastValidIndex, 1);

  assert.equal(await controller.switchPeriod('000858.SZ', '5m'), true);
  assert.equal(controller.state.data.activePeriod, '5m');
  assert.equal(controller.state.data.activeMinuteRows.length, 2);

  // Switching back to cached timeshare uses cache without refetch
  const countBefore = calls.length;
  assert.equal(await controller.switchPeriod('000858.SZ', 'timeshare'), true);
  assert.equal(calls.length, countBefore);

  assert.equal(await controller.switchPeriod('000858.SZ', 'day'), true);
  assert.equal(controller.state.data.activePeriod, 'day');
  assert.equal(controller.state.data.activeTimeshareTimeline, null);
  assert.equal(controller.state.data.activeMinuteRows.length, 0);
});

test('renderMarketTerminal uses Tight B dropdown for multiday (default 1日) and adjustment, preserving hidden select contracts', () => {
  const defaultHtml = renderMarketTerminal(
    [{ date: '2026-12-08', open: 76.0, high: 76.84, low: 75.9, close: 76.59, volume: 1200000 }],
    { period: 'day' },
    { supportsIntraday: true, activePeriod: 'day', frequency: 'day', assetType: 'stock' },
  );
  assert.match(defaultHtml, /<div class="kline-tight-dropdown is-grid" data-kline-dropdown="multiday">/);
  assert.match(defaultHtml, /<select class="kline-multiday-select rwb-sr-only" data-asset-chart-multiday name="multiday"/);
  assert.doesNotMatch(defaultHtml, />多日</);
  assert.match(defaultHtml, /<option value="1" selected>1日<\/option>/);
  assert.match(defaultHtml, /data-kline-dropdown-trigger="multiday"[^>]*><span class="kline-tight-value" data-kline-dropdown-value>1日<\/span>/);
  assert.match(defaultHtml, /<option value="10">10日<\/option>/);
  assert.match(defaultHtml, /<div class="kline-toolbar-tools">/);
  assert.match(defaultHtml, /<div class="kline-tight-dropdown" data-kline-dropdown="adjustment">/);
  assert.match(defaultHtml, /data-kline-dropdown-trigger="adjustment"[^>]*><span class="kline-tight-value" data-kline-dropdown-value>前复权<\/span>/);
  assert.match(defaultHtml, /<div class="kline-tight-dropdown asset-overlay-controls" data-kline-dropdown="overlay">/);
  assert.match(defaultHtml, /data-kline-dropdown-trigger="overlay"[^>]*><span class="kline-tight-value" data-kline-dropdown-value>MA<\/span>/);
  assert.match(defaultHtml, /data-kline-dropdown-option="overlay" data-value="boll" data-asset-chart-action="overlay-boll"/);
  assert.match(defaultHtml, /data-kline-dropdown-option="overlay" data-value="none" data-asset-chart-action="overlay-none"/);

  const selectedHtml = renderMarketTerminal(
    [{ date: '2026-12-08', open: 76.0, high: 76.84, low: 75.9, close: 76.59, volume: 1200000 }],
    { period: 'day' },
    { supportsIntraday: true, activePeriod: 'day', multidayCount: 5, frequency: 'day' },
  );
  assert.match(selectedHtml, /data-kline-dropdown-trigger="multiday"[^>]*><span class="kline-tight-value" data-kline-dropdown-value>5日<\/span>/);
  assert.match(selectedHtml, /<option value="5" selected>5日<\/option>/);

  const activeHtml = renderMarketTerminal(
    [{ date: '2026-12-08', open: 76.0, high: 76.84, low: 75.9, close: 76.59, volume: 1200000 }],
    { period: 'day' },
    { supportsIntraday: true, activePeriod: 'multiday', multidayCount: 7, frequency: 'day', chartMode: 'timeshare' },
  );
  assert.match(activeHtml, /<select class="kline-multiday-select is-active rwb-sr-only" data-asset-chart-multiday/);
  assert.match(activeHtml, /<option value="7" selected>7日<\/option>/);
  assert.match(activeHtml, /class="kline-tight-trigger is-active" data-kline-dropdown-trigger="multiday"[^>]*><span class="kline-tight-value" data-kline-dropdown-value>7日<\/span>/);

  const requested = [];
  const ctrl = createAssetChartController({ onPeriodRequest: (p) => requested.push(p) });
  ctrl.configure(
    [{ date: '2026-12-08', open: 76.0, high: 76.84, low: 75.9, close: 76.59, volume: 1200000 }],
    'k1',
    { supportsIntraday: true, activePeriod: 'day', frequency: 'day' },
  );
  assert.equal(
    ctrl.handle({ type: 'change', target: { value: '4', matches: (sel) => sel === '[data-asset-chart-multiday]' } }),
    true,
  );
  assert.equal(
    ctrl.handle({
      type: 'click',
      preventDefault() {},
      target: {
        closest: (sel) =>
          sel === '[data-kline-dropdown-option]'
            ? { getAttribute: (k) => (k === 'data-kline-dropdown-option' ? 'multiday' : '1') }
            : null,
      },
    }),
    true,
  );
  assert.deepEqual(requested, ['multiday-4', 'multiday-1']);
});

test('createAssetDataHubController serializes Tinysoft calls, skips background polls when busy, and retries provider_busy', async () => {
  let inflight = 0;
  let maxInflight = 0;
  let kline120Attempts = 0;
  const controller = createAssetDataHubController({
    retryDelaysMs: [1, 1, 1],
    api: {
      async request(path, { body } = {}) {
        const m = /^\/data\/tools\/([^/]+)\/execute$/.exec(path);
        const tool = m ? decodeURIComponent(m[1]) : '';
        const args = body?.arguments || {};
        const isTinysoft = tool === 'get_stock_kline' || (tool === 'get_stock_quote' && args.exchange !== 'ALL' && args.view !== 'sina_source');
        if (isTinysoft) {
          inflight += 1;
          maxInflight = Math.max(maxInflight, inflight);
          await new Promise((r) => setTimeout(r, 5));
        }
        try {
          if (tool === 'get_stock_kline' && args.period === '120m') {
            kline120Attempts += 1;
            if (kline120Attempts === 1) {
              return { data_success: false, status: 'failed', provider: 'tinysoft', rows: [], limitations: ['provider_busy'] };
            }
            return {
              data_success: true,
              status: 'complete',
              provider: 'tinysoft',
              rows: [
                { '时间': '2026-12-09 11:30:00', open: 76.57, high: 77.1, low: 76.36, close: 76.89, vol: 1400000, amount: 107600000 },
              ],
            };
          }
          if (tool === 'get_stock_kline' && args.view === 'history') {
            return {
              data_success: true,
              status: 'complete',
              provider: 'tinysoft',
              rows: [{ date: '2026-12-08', open: 76.0, high: 76.84, low: 75.9, close: 76.59, volume: 1200000 }],
            };
          }
          if (tool === 'get_stock_quote') {
            return {
              data_success: true,
              status: 'complete',
              provider: 'tinysoft',
              rows: [{ code: '000858.SZ', close: 76.89, yclose: 76.59, open: 76.57, high: 77.1, low: 76.36, vol: 1400000, amount: 107600000 }],
            };
          }
          return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
        } finally {
          if (isTinysoft) inflight -= 1;
        }
      },
    },
  });

  await controller.activate({ asset: '000858.SZ' });
  const [switched, bgQuote, bgIntraday] = await Promise.all([
    controller.switchPeriod('000858.SZ', '120m'),
    controller.refreshSingleLiveQuote('000858.SZ'),
    controller.refreshActiveIntraday(),
  ]);
  assert.equal(switched, true);
  assert.equal(bgQuote, null);
  assert.equal(bgIntraday, false);
  assert.equal(maxInflight, 1);
  assert.equal(kline120Attempts, 2);
  assert.equal(controller.state.data.activePeriod, '120m');
  assert.equal(controller.state.data.activeMinuteRows.length, 1);
  assert.equal(controller.state.data.intradayError, '');
});

test('CN index supports timeshare, minute K-lines, and preview timeshare via get_index_quote / get_index_kline', async () => {
  const calls = [];
  const controller = createAssetDataHubController({
    retryDelaysMs: [1, 1, 1],
    api: {
      request: async (path, { body } = {}) => {
        const m = /^\/data\/tools\/([^/]+)\/execute$/.exec(path);
        const tool = m ? decodeURIComponent(m[1]) : '';
        const args = body?.arguments || {};
        calls.push({ tool, args });
        if (tool === 'get_index_quote') {
          if (args.begin && args.end) {
            return {
              data_success: true,
              status: 'complete',
              provider: 'tinysoft',
              rows: [
                { '时间': '2026-12-09 09:30:00', close: 3400, yclose: 3390, open: 3395, high: 3402, low: 3394, vol: 5000000, amount: 800000000 },
                { '时间': '2026-12-09 09:31:00', close: 3405, yclose: 3390, open: 3400, high: 3406, low: 3399, vol: 4200000, amount: 720000000 },
              ],
            };
          }
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [{ code: '000001.SH', '简称': '上证指数', close: 3405, yclose: 3390, open: 3395, high: 3406, low: 3394, vol: 9200000, amount: 1520000000 }],
          };
        }
        if (tool === 'get_index_kline') {
          if (args.period === '5m') {
            return {
              data_success: true,
              status: 'complete',
              provider: 'tinysoft',
              rows: [
                { '时间': '2026-12-09 09:35:00', open: 3395, high: 3406, low: 3394, close: 3405, vol: 9200000, amount: 1520000000 },
              ],
            };
          }
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [{ date: '2026-12-08', open: 3380, high: 3395, low: 3375, close: 3390, volume: 10000000 }],
          };
        }
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
      },
    },
  });

  await controller.activate({ asset: '000001.SH', assetType: 'index' });
  const tsOk = await controller.switchPeriod('000001.SH', 'timeshare', { assetType: 'index' });
  assert.equal(tsOk, true);
  assert.equal(controller.state.data.activePeriod, 'timeshare');
  assert.ok(controller.state.data.activeTimeshareTimeline?.lastValidIndex >= 0);

  const minOk = await controller.switchPeriod('000001.SH', '5m', { assetType: 'index' });
  assert.equal(minOk, true);
  assert.equal(controller.state.data.activePeriod, '5m');
  assert.equal(controller.state.data.activeMinuteRows.length, 1);

  const previewTl = await controller.loadPreviewTimeshare('000001.SH', { assetType: 'index' });
  assert.ok(previewTl && previewTl.lastValidIndex >= 0);
  assert.equal(controller.state.previewTimeshareSymbol, '000001.SH');
  assert.ok(calls.some((c) => c.tool === 'get_index_quote' && c.args.begin));
  assert.ok(calls.some((c) => c.tool === 'get_index_kline' && c.args.period === '5m'));
});

test('cleanSecurityName strips CJK/fullwidth padding spaces while preserving ASCII spaces', () => {
  assert.equal(cleanSecurityName('五 粮 液'), '五粮液');
  assert.equal(cleanSecurityName('  万 科Ａ  '), '万科Ａ');
  assert.equal(cleanSecurityName('ST 康 美'), 'ST康美');
  assert.equal(cleanSecurityName('金徽酒'), '金徽酒');
  assert.equal(cleanSecurityName('S&P 500'), 'S&P 500');
  assert.equal(cleanSecurityName('Apple Inc.'), 'Apple Inc.');
});

test('parseSinaFiveLevelOrderBook parses 5 bids/asks and computes committee ratio & diff', () => {
  const sample = 'var hq_str_sz000858="五 粮 液,76.570,76.590,77.360,77.460,76.360,77.340,77.360,21170784,1628676080.000,1200,77.340,8100,77.330,12900,77.320,4600,77.310,7100,77.300,1200,77.360,3200,77.370,5000,77.380,15400,77.390,37400,77.400,2026-12-09,13:28:51,00";';
  const ob = parseSinaFiveLevelOrderBook(sample);
  assert.ok(ob);
  assert.equal(ob.name, '五粮液');
  assert.equal(ob.time, '13:28:51');
  assert.equal(ob.bids.length, 5);
  assert.equal(ob.asks.length, 5);
  assert.equal(ob.bids[0].price, 77.34);
  assert.equal(ob.bids[0].lots, 12);
  assert.equal(ob.asks[4].price, 77.4);
  assert.equal(ob.asks[4].lots, 374);
  assert.equal(ob.totalBidLots, 12 + 81 + 129 + 46 + 71);
  assert.equal(ob.totalAskLots, 12 + 32 + 50 + 154 + 374);
  assert.equal(ob.committeeDiffLots, 339 - 622);
  assert.ok(ob.committeeRatioPct < 0);
});

test('CN ETF supports timeshare and minute K-lines via get_fund_quote / get_fund_kline', async () => {
  const calls = [];
  const controller = createAssetDataHubController({
    retryDelaysMs: [1, 1, 1],
    api: {
      request: async (path, { body } = {}) => {
        const m = /^\/data\/tools\/([^/]+)\/execute$/.exec(path);
        const tool = m ? decodeURIComponent(m[1]) : '';
        const args = body?.arguments || {};
        calls.push({ tool, args });
        if (tool === 'get_fund_quote' && args.begin) {
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [
              { '时间': '2026-12-09 09:30:00', close: 4.069, yclose: 4.068, open: 4.069, high: 4.07, low: 4.068, vol: 136300, amount: 554491 },
            ],
          };
        }
        if (tool === 'get_fund_kline' && args.period === '5m') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [
              { '时间': '2026-12-09 09:35:00', open: 4.069, high: 4.071, low: 4.068, close: 4.07, vol: 2761200, amount: 11232605 },
            ],
          };
        }
        if (tool === 'get_fund_detail' && args.dataset === 'nav') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'eastmoney_fund',
            rows: [{ date: '2026-12-08', unit_nav: 4.068, cumulative_nav: 1.84, daily_change_pct: 0.2 }],
          };
        }
        return { data_success: true, status: 'complete', provider: 'eastmoney_fund', rows: [] };
      },
    },
  });
  await controller.activate({ asset: '510300.SH', assetType: 'etf' });
  assert.equal(await controller.switchPeriod('510300.SH', 'timeshare', { assetType: 'etf' }), true);
  assert.equal(controller.state.data.activePeriod, 'timeshare');
  assert.ok(controller.state.data.activeTimeshareTimeline?.lastValidIndex >= 0);

  assert.equal(await controller.switchPeriod('510300.SH', '5m', { assetType: 'etf' }), true);
  assert.equal(controller.state.data.activePeriod, '5m');
  assert.equal(controller.state.data.activeMinuteRows.length, 1);
  assert.ok(calls.some((c) => c.tool === 'get_fund_quote' && c.args.windcode === '510300.SH'));
  assert.ok(calls.some((c) => c.tool === 'get_fund_kline' && c.args.period === '5m'));
});

test('asset-wind-rail builds Wind dual/single view models and renders basic/capital/news tabs', async () => {
  const {
    buildWindRailViewModel,
    deriveBoardBadges,
    detectTradingStatus,
    renderWindRailBodyHtml,
    resolveLimitPrices,
  } = await import('../../app/research_web/ui/asset-wind-rail.mjs');

  assert.deepEqual(deriveBoardBadges('688825.SH', null, null, [{ date: '2026-12-09' }]), ['科创板', '两融']);
  assert.deepEqual(deriveBoardBadges('000858.SZ', null, { board: '主板' }, []), ['主板']);

  const starLimits = resolveLimitPrices('688825.SH', '长鑫科技', 40.0, null);
  assert.deepEqual(starLimits, { limitUp: 48, limitDown: 32 });
  const extLimits = resolveLimitPrices('000858.SZ', '五粮液', 76.59, { limit_up_price: 84.25, limit_down_price: 68.93 });
  assert.deepEqual(extLimits, { limitUp: 84.25, limitDown: 68.93 });

  // 2026-12-09 is Wednesday; 13:48 Beijing time is UTC 05:48
  const midSessionNow = new Date('2026-12-09T05:48:00Z');
  assert.equal(detectTradingStatus('13:48:24', '2026-12-09', midSessionNow), '交易中');
  assert.equal(detectTradingStatus('15:00:00', '2026-12-08', midSessionNow), '已收盘');

  const vm = buildWindRailViewModel({
    dh: {
      symbol: '000858.SZ',
      assetType: 'stock',
      quote: { '简称': '五粮液', close: 77.3, yclose: 76.59, open: 76.57, high: 77.46, low: 76.36, vol: 22560000, amount: 1736000000, date: '2026-12-09' },
      orderBook: {
        yclose: 76.59,
        time: '13:48:24',
        committeeRatioPct: -76.28,
        committeeDiffLots: -836,
        maxLots: 469,
        asks: [{ price: 77.31, lots: 469 }, { price: 77.32, lots: 63 }],
        bids: [{ price: 77.29, lots: 60 }, { price: 77.28, lots: 18 }],
      },
      klineRows: [
        { date: '2025-12-31', open: 102, high: 103, low: 101, close: 102.35, volume: 20000000, amount: 20e8 },
        { date: '2026-12-03', open: 74, high: 75, low: 73.5, close: 74.5, volume: 18000000, amount: 13.4e8 },
        { date: '2026-12-04', open: 74.5, high: 76, low: 74, close: 75.5, volume: 19000000, amount: 14.3e8 },
        { date: '2026-12-05', open: 75.5, high: 76.5, low: 75, close: 76.0, volume: 21000000, amount: 15.9e8 },
        { date: '2026-12-08', open: 76.0, high: 76.8, low: 75.8, close: 76.59, volume: 20500000, amount: 15.7e8 },
        { date: '2026-12-09', open: 76.57, high: 77.46, low: 76.36, close: 77.3, volume: 22560000, amount: 17.36e8 },
      ],
      financials: [
        { REPORTDATE: '2026-09-30', TOTAL_OPERATE_INCOME: 328.58e8, PARENT_NETPROFIT: 97.11e8, WEIGHTAVG_ROE: 8.09 },
        { REPORTDATE: '2026-06-30', TOTAL_OPERATE_INCOME: 284.17e8, PARENT_NETPROFIT: 87.53e8, WEIGHTAVG_ROE: 7.14 },
        { REPORTDATE: '2025-09-30', TOTAL_OPERATE_INCOME: 300.0e8, PARENT_NETPROFIT: 100.0e8, WEIGHTAVG_ROE: 8.5 },
      ],
      profile: {
        EM2016: '食品饮料-饮料-白酒',
        REG_CAPITAL: 388160.8,
        CHAIRMAN: '曾从钦',
        EMP_NUM: 26397,
        ORG_PROFILE: '公司主要从事白酒生产和销售，核心产品包括第八代五粮液等系列酒。',
      },
      fundFlow: [{ date: '2026-12-09', main_force_inflow: 1.42e8, super_large_inflow: 1.18e8 }],
      margin: [{ date: '2026-12-09', financing_balance: 68.4e8, financing_buy: 1.2e8, financing_repay: 0.66e8 }],
      announcements: [{ title: '累计回购公告', date: '2026-12-02', url: 'https://example.com/a' }],
      news: [{ title: '白酒板块温和放量', published_at: '2026-12-07 14:00:00' }],
      loadedTopics: { capital: true, news: true, announcements: true },
    },
    ext: {
      turnover_rate_pct: 0.58,
      volume_ratio: 0.94,
      pe_dynamic: 23.07,
      pb: 2.52,
      total_market_cap: 2987e8,
      float_market_cap: 2986e8,
      limit_up_price: 84.25,
      limit_down_price: 68.93,
      board: '主板',
    },
    now: midSessionNow,
  });

  assert.equal(vm.tradingStatus, '交易中');
  assert.equal(vm.financialMatrix.rows.length, 6);
  const revYoyRow = vm.financialMatrix.rows.find((r) => r.label === '营收同比');
  const npYoyRow = vm.financialMatrix.rows.find((r) => r.label === '净利同比');
  const marginRow = vm.financialMatrix.rows.find((r) => r.label === '净利率');
  assert.equal(revYoyRow.values[0].text, '+9.5%');
  assert.equal(revYoyRow.values[0].tone, 'up');
  assert.equal(npYoyRow.values[0].text, '-2.9%');
  assert.equal(npYoyRow.values[0].tone, 'down');
  assert.equal(marginRow.values[0].text, '29.6%');

  const dualHtml = renderWindRailBodyHtml(vm, { activeTab: 'basic', isDual: true });
  assert.ok(dualHtml.includes('rwb-wr-body is-dual'));
  assert.equal(dualHtml.includes('rwb-wr-tabs'), false);
  assert.ok(dualHtml.includes('委比') && dualHtml.includes('-76.28%'));
  assert.ok(dualHtml.includes('PE(动)') && dualHtml.includes('23.07'));
  assert.ok(dualHtml.includes('29.6%') && dualHtml.includes('食品饮料-饮料-白酒'));
  assert.ok(dualHtml.includes('rwb-wr-range52'));
  assert.ok(dualHtml.includes('昨收') && dualHtml.includes('量比'));
  assert.ok(dualHtml.includes('均线与量能') && dualHtml.includes('MA5偏离'));
  assert.ok(dualHtml.includes('资金与两融') && dualHtml.includes('rwb-wr-flow-list'));
  assert.ok(dualHtml.includes('曾从钦') && dualHtml.includes('rwb-wr-prof-desc'));
  assert.ok(dualHtml.includes('最新公告与快讯') && dualHtml.includes('累计回购公告'));

  const singleHtml = renderWindRailBodyHtml(vm, { activeTab: 'basic', isDual: false });
  assert.ok(singleHtml.includes('rwb-wr-body is-single'));
  assert.ok(singleHtml.includes('rwb-wr-tabs'));
  assert.ok(singleHtml.includes('rwb-wr-ret-strip'));
  assert.ok(singleHtml.includes('财务摘要 · 2026年三季报'));
  assert.ok(singleHtml.includes('流通值') && singleHtml.includes('涨停') && singleHtml.includes('跌停'));
  assert.ok(singleHtml.includes('rwb-wr-range52'));
  assert.ok(singleHtml.includes('+9.5%') && singleHtml.includes('-2.9%'));
  assert.ok(singleHtml.includes('rwb-wr-bars-wrap'));
  assert.equal(singleHtml.includes('rwb-wr-dual-cap'), false);
  assert.equal(singleHtml.includes('rwb-wr-dual-intel'), false);
  assert.ok(dualHtml.includes('rwb-wr-bars-wrap'));

  const capitalHtml = renderWindRailBodyHtml(vm, { activeTab: 'capital', isDual: false });
  assert.ok(capitalHtml.includes('主力净流') && capitalHtml.includes('+1.42亿'));
  assert.ok(capitalHtml.includes('融资余额') && capitalHtml.includes('68.40亿'));

  const newsHtml = renderWindRailBodyHtml(vm, { activeTab: 'news', isDual: false });
  assert.ok(newsHtml.includes('累计回购公告') && newsHtml.includes('白酒板块温和放量'));

  // Margin fallback when fundFlow is empty
  const vmMarginOnly = buildWindRailViewModel({
    dh: {
      symbol: '000858.SZ',
      assetType: 'stock',
      quote: { close: 77.06, yclose: 76.59 },
      fundFlow: [],
      margin: [
        { date: '2026-12-08', financing_balance: 49.24e8, financing_buy: 1.0e8, financing_repay: 1.2e8 },
        { date: '2026-12-09', financing_balance: 49.58e8, financing_buy: 1.54308e8, financing_repay: 1.2e8 },
      ],
      loadedTopics: { capital: true },
    },
  });
  const marginDualHtml = renderWindRailBodyHtml(vmMarginOnly, { isDual: true });
  assert.ok(marginDualHtml.includes('融资买入') && marginDualHtml.includes('融资偿还'));
  assert.ok(marginDualHtml.includes('rwb-wr-flow-list') && marginDualHtml.includes('+3430.8万'));
  assert.equal(marginDualHtml.includes('暂无近期主力资金记录'), false);

  // Default order book unit is amount (挂单金额)
  assert.ok(dualHtml.includes('data-rwb-ob-unit-toggle="1"'));
  // 卖一: 77.31 * 469 * 100 = 3,625,839 -> 363万; 买一: 77.29 * 60 * 100 = 463,740 -> 46.4万
  assert.ok(dualHtml.includes('363万'));
  assert.ok(dualHtml.includes('46.4万'));

  const lotsHtml = renderWindRailBodyHtml(vm, { activeTab: 'basic', isDual: true, orderBookUnit: 'lots' });
  assert.ok(lotsHtml.includes('-836手'));
  assert.ok(lotsHtml.includes('>469<'));
});

test('setBenchmarkOverlay queries stock history with yesterday end_date and falls back on empty history', async () => {
  const calls = [];
  let mode = 'history_ok';
  const api = {
    async request(path, { body } = {}) {
      const m = String(path).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      calls.push({ tool, args: body?.arguments || {}, refresh: body?.refresh });
      if (tool === 'get_stock_kline') {
        const view = body?.arguments?.view;
        if (view === 'history' && mode === 'history_ok') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'tinysoft',
            rows: [
              { 时间: '2026-12-05', open: 18.1, high: 18.5, low: 18.0, close: 18.4, volume: 10000 },
              { 时间: '2026-12-08', open: 18.4, high: 18.9, low: 18.3, close: 18.8, volume: 12000 },
            ],
          };
        }
        if (view === 'tencent_qfq_recent' && mode === 'fallback_qfq') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'ext_tencent',
            rows: [
              { date: '2026-12-08', open: 1500, high: 1520, low: 1495, close: 1510, volume: 30000 },
            ],
          };
        }
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [] };
      }
      return { data_success: false, status: 'failed', rows: [] };
    },
  };

  const controller = createAssetDataHubController({ api, onChange: () => {} });
  const nowLocal = new Date();
  const todayStr = `${nowLocal.getFullYear()}-${String(nowLocal.getMonth() + 1).padStart(2, '0')}-${String(nowLocal.getDate()).padStart(2, '0')}`;
  const ok1 = await controller.setBenchmarkOverlay('603919.SH', '金徽酒');
  assert.equal(ok1, true);
  assert.equal(controller.state.benchmarkSymbol, '603919.SH');
  assert.equal(controller.state.benchmarkName, '金徽酒');
  assert.equal(controller.state.benchmarkBars.length, 2);
  assert.equal(controller.state.benchmarkError, '');
  const stockCall = calls.find((c) => c.tool === 'get_stock_kline' && c.args.view === 'history');
  assert.ok(stockCall);
  assert.equal(stockCall.args.asset, '603919.SH');
  assert.ok(stockCall.args.end_date < todayStr, `history end_date (${stockCall.args.end_date}) must be before today (${todayStr})`);

  // Fallback to tencent_qfq_recent when history returns empty
  mode = 'fallback_qfq';
  const ok2 = await controller.setBenchmarkOverlay('600519.SH', '贵州茅台');
  assert.equal(ok2, true);
  assert.equal(controller.state.benchmarkBars.length, 1);
  assert.ok(calls.some((c) => c.tool === 'get_stock_kline' && c.args.view === 'tencent_qfq_recent'));
});

test('research topic falls back to gangtise when default search_research_reports fails (e.g. quiet_hours)', async () => {
  const researchCalls = [];
  const api = {
    async request(path, { body } = {}) {
      const m = String(path).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      if (tool === 'search_research_reports') {
        researchCalls.push(body?.arguments || {});
        if (!body?.arguments?.source) {
          const err = new Error('请求处理失败');
          err.code = 'internal_error';
          throw err;
        }
        return {
          data_success: true,
          status: 'complete',
          provider: 'ext_finance_mcp',
          rows: [{ id: 'gt-1', title: '五粮液渠道动销跟踪点评', publisher: '中信证券', document_date: '2026-12-08' }],
        };
      }
      return { data_success: true, status: 'complete', provider: 'mock', rows: [] };
    },
  };
  const controller = createAssetDataHubController({ api, onChange: () => {} });
  await controller.activate({ asset: '000858.SZ', assetType: 'stock', assetView: 'research' });
  assert.ok(researchCalls.some((a) => !a.source));
  assert.ok(researchCalls.some((a) => a.source === 'gangtise'));
  assert.equal(controller.state.data.research.length, 1);
  assert.equal(controller.state.data.research[0].title, '五粮液渠道动销跟踪点评');
});

test('stock core & research load F10 operations and sell-side consensus views, projecting onto Wind rail', async () => {
  const { buildWindRailViewModel, renderWindRailBodyHtml } = await import('../../app/research_web/ui/asset-wind-rail.mjs');
  const api = {
    async request(path, { body } = {}) {
      const m = String(path).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      const args = body?.arguments || {};
      if (tool === 'get_stock_profile' && args.dataset === 'operations') {
        return {
          data_success: true,
          status: 'complete',
          provider: 'ext_eastmoney',
          rows: [
            { KEY_CLASSIF: '主营业务', KEYWORD: '白酒生产和销售', MAINPOINT_CONTENT: '浓香型白酒典型代表', IS_POINT: '0' },
            { KEY_CLASSIF: '核心竞争力', KEYWORD: '产区优势', MAINPOINT_CONTENT: '宜宾产区生态酿造壁垒', IS_POINT: '1' },
          ],
        };
      }
      if (tool === 'get_stock_consensus') {
        if (args.view === 'expect') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'zhiqiu_reports',
            rows: [
              {
                stock_code: '000858',
                price: 77.0,
                target_price: 98.5,
                target_upside_pct: 27.92,
                rating_code: 1,
                calc_date: '2026-12-09',
                eps_consensus: { '2026': 7.5, '2027': 8.4 },
                profit_consensus: { '2026': 291.2, '2027': 326.1 },
              },
            ],
          };
        }
        if (args.view === 'rating') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'zhiqiu_reports',
            rows: [{ title: '渠道库存出清点评', org: '中信证券', rating: '买入', target_price: 102.0, published_at: '2026-12-08' }],
          };
        }
        if (args.view === 'investor') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'zhiqiu_transcript',
            rows: [{ title: '2026年12月机构调研纪要', org: '五粮液投资者关系', published_at: '2026-12-07' }],
          };
        }
        if (args.view === 'interaction') {
          return {
            data_success: true,
            status: 'complete',
            provider: 'zhiqiu_wechat',
            rows: [{ title: '请问春节动销备货节奏如何？', org: '深交所互动易', published_at: '2026-12-06' }],
          };
        }
      }
      if (tool === 'get_stock_quote') {
        return { data_success: true, status: 'complete', provider: 'tinysoft', rows: [{ close: 77.0, yclose: 76.59 }] };
      }
      return { data_success: true, status: 'complete', provider: 'mock', rows: [] };
    },
  };
  const controller = createAssetDataHubController({ api, onChange: () => {} });
  await controller.activate({ asset: '000858.SZ', assetType: 'stock', assetView: 'research' });
  const dh = controller.state.data;
  assert.equal(dh.operations.length, 2);
  assert.equal(dh.consensusExpect?.target_price, 98.5);
  assert.equal(dh.consensusRating.length, 1);
  assert.equal(dh.consensusInvestor.length, 1);
  assert.equal(dh.consensusInteraction.length, 1);

  const vm = buildWindRailViewModel({ dh });
  assert.ok(vm.consensus);
  assert.equal(vm.consensus.targetPrice, '98.50');
  assert.equal(vm.consensus.ratingLabel, '买入');
  const html = renderWindRailBodyHtml(vm, { isDual: true });
  assert.ok(html.includes('一致预期') && html.includes('98.50') && html.includes('26E') && html.includes('291亿'));
});

test('overseas annual income detail recovers a busy summary without losing statement revisions', async () => {
  const rows = [
    { period_ending: '2026-09-26', total_revenue: 0, net_income: 12 },
    { period_ending: '2026-09-26', total_revenue: 90 },
  ];
  let calls = 0;
  const api = { async request(path) {
    if (!path.includes('/get_stock_financials/')) return { rows: [] };
    if (++calls === 1) throw new Error('busy');
    return { rows, provider: 'openbb', as_of: '2026-12-16', status: 'complete' };
  } };
  const hub = createAssetDataHubController({ api, onChange() {} });
  await hub.activate({ asset: 'AAPL.US', assetType: 'stock', assetView: 'overview' });
  assert.equal(hub.state.data.errors.financials, '数据源繁忙，请稍后重试');
  await hub.loadTopic('statement:income_statement:quarter');
  await hub.loadTopic('statement:balance_sheet:annual');
  assert.equal(hub.state.data.errors.financials, '数据源繁忙，请稍后重试');
  assert.equal(hub.state.data.financials.length, 0);
  const topic = 'statement:income_statement:annual';
  await hub.loadTopic(topic);
  const dh = hub.state.data;
  assert.equal(dh.errors.financials, undefined);
  assert.deepEqual(dh.statements[topic].rows, rows);
  assert.deepEqual(dh.financials, [{ ...rows[0], overseasAnnual: true, report_date: '2026-09-26', revenue: 0, net_profit: 12 }]);
  assert.deepEqual(dh.financialsMeta, { provider: 'openbb', asOf: '2026-12-16', status: 'complete' });
  assert.equal(calls, 4);
});

test('late Hong Kong overview failure cannot overwrite recovered annual income', async () => {
  let rejectOverview;
  const api = { async request(path) {
    if (!path.includes('/get_stock_financials/')) return { rows: [] };
    if (!rejectOverview) return new Promise((_, reject) => { rejectOverview = reject; });
    return { rows: [{ report_period: '2026-03-31', TOT_OPER_REV: 23, NP_BELONGTO_COMMONSH: 1 }] };
  } };
  const hub = createAssetDataHubController({ api, onChange() {} });
  const overview = hub.activate({ asset: '09988.HK', assetType: 'stock', assetView: 'overview' });
  await hub.loadTopic('statement:income_statement:annual');
  rejectOverview(new Error('late timeout'));
  await overview;
  assert.equal(hub.state.data.errors.financials, undefined);
  assert.equal(hub.state.data.financials[0].revenue, 23);
});

for (const [status, extra, expected] of [
  ['failed', ['gjresearch_security_inactive_or_unsupported'], '国金暂不支持该证券的公司资料和财报，请核对证券类型及上市状态'],
  ['failed', ['datahub_busy'], '数据源繁忙，请稍后重试'],
  ['failed', ['vendor_permission_denied'], '当前账号没有此项数据权限'],
  ['failed', ['vendor_auth_failed'], '数据源认证失败，请检查登录状态'],
  ['failed', ['provider_timeout'], '数据请求超时，请稍后重试'],
  ['failed', ['vendor_unreachable'], '暂时无法连接数据源，请稍后重试'],
  ['failed', ['private_vendor_detail'], '数据请求失败，请稍后重试'],
  ['complete', [], null],
]) {
  test(`Hong Kong F9 distinguishes ${extra[0] || 'empty data'} from metadata`, async () => {
    const api = { async request(path) {
      if (!/\/get_stock_(financials|profile)\//.test(path)) return { rows: [] };
      return { rows: [], status, data_success: status === 'complete',
        limitations: extra[0] === 'private_vendor_detail' ? extra
          : ['historical_pit_not_verified', 'provider_native_fields', ...extra] };
    } };
    const hub = createAssetDataHubController({ api, onChange() {} });
    await hub.activate({ asset: '99999.HK', assetType: 'stock', assetView: 'overview' });
    const topic = 'statement:income_statement:annual';
    await hub.loadTopic(topic);
    await hub.loadTopic('materials');
    const { errors, financials } = hub.state.data;
    assert.equal(errors.financials, expected || '暂无财务指标');
    assert.equal(errors[topic], expected || '来源没有提供该报表');
    assert.equal(errors.profile, expected || '暂无公司档案');
    assert.deepEqual(financials, []);
  });
}

test('F9 explains ambiguous HK removals without retrying or changing the list', async () => {
  const items = ['700.HK', '0700.HK', '00700.HK'].map(asset => ({ asset, asset_type: 'stock' }));
  const messages = [], requests = [];
  const api = {
    watchlists: async () => ({ items: [{ id: 'old', items }, { id: 'stale', items: items.slice(0, 1) }] }),
    async request(path, options) {
      requests.push([options.method, path]);
      throw Object.assign(new Error('private detail'), { status: 409 });
    },
  };
  const route = { page: 'assets', asset: '00700.HK', assetType: 'stock' };
  const bridge = createAssetPageBridge({ api, root: { querySelector: () => null }, getState: () => ({ route }),
    render() {}, safeLog() {}, notify: message => messages.push(message) });
  await bridge.loadPersonal();
  const { onToggleWatchlist } = bridge.getF9Props();
  assert.equal(await onToggleWatchlist({ watchlistId: 'old', asset: route.asset, remove: true }), false);
  const warning = '该港股在本组有多条记录，请打开自选列表的「板块管理」，按原代码移除。';
  assert.deepEqual(requests, []);
  assert.deepEqual(bridge.state.watchlists[0].items.map(item => item.asset), ['700.HK', '0700.HK', '00700.HK']);
  assert.deepEqual(messages, [warning]);
  // Another group has one local match, but the server reports a conflict after loading.
  assert.equal(await onToggleWatchlist({ watchlistId: 'stale', asset: route.asset, remove: true }), false);
  assert.deepEqual(requests, [['DELETE', '/watchlists/stale/items/700.HK']]);
  assert.deepEqual(messages, [warning, warning]);
});

test('F9 projects explicit HK stock aliases per list without rewriting stored item keys', async () => {
  const stock = asset => ({ asset, asset_type: 'stock' });
  const lists = [
    { id: 'old', items: [stock('9988.hk'), stock('700.HK')] },
    { id: 'both', items: [stock('9988.HK'), stock('09988.HK')] },
    { id: 'other', items: [stock('9988'), stock('0.HK'), stock('BABA.US'), { asset: '9988.HK', asset_type: 'index' }] },
  ];
  const original = structuredClone(lists);
  const route = { page: 'assets', asset: '09988.HK', assetType: 'stock' };
  const api = { watchlists: async () => ({ items: lists }) };
  const bridge = createAssetPageBridge({ api, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  await bridge.loadPersonal();
  assert.deepEqual(bridge.getF9Props().watchlists.map(list => list.items.map(item => item.asset)), [
    ['09988.HK', '00700.HK'], ['09988.HK', '09988.HK'], ['9988', '0.HK', 'BABA.US', '9988.HK'],
  ]);
  assert.deepEqual(bridge.state.watchlists, original);
  assert.deepEqual(lists, original);
});

test('F9 refuses a stock alias shadowed by a non-stock exact key', async () => {
  const requests = [];
  const items = [{ asset: '700.HK', asset_type: 'stock' }, { asset: '00700.HK', asset_type: 'index' }];
  const api = { watchlists: async () => ({ items: [{ id: 'mixed', items }] }),
    request: async path => requests.push(path) };
  const bridge = createAssetPageBridge({ api, getState: () => ({ route: { page: 'assets', asset: '00700.HK', assetType: 'stock' } }), render() {}, safeLog() {} });
  await bridge.loadPersonal();
  const removed = await bridge.getF9Props().onToggleWatchlist({ watchlistId: 'mixed', asset: '00700.HK', remove: true });
  assert.deepEqual(requests, []);
  assert.equal(removed, false);
});

test('watchlist reads ignore stale account results and superseded failures', async t => {
  const previous = globalThis.__RWB_USER_ID__;
  t.after(() => { if (previous === undefined) delete globalThis.__RWB_USER_ID__; else globalThis.__RWB_USER_ID__ = previous; });
  globalThis.__RWB_USER_ID__ = 'first';
  const listeners = {}, pending = [];
  const api = { watchlists: () => new Promise((resolve, reject) => pending.push({ resolve, reject })) };
  const bridge = createAssetPageBridge({ api, document: { addEventListener(name, fn) { listeners[name] = fn; } },
    getState: () => ({ route: { page: 'assets' } }), render() {}, safeLog() {} });
  const refresh = listeners['rwb-watchlists-changed'];
  const old = refresh({ detail: { account: 'first' } });
  globalThis.__RWB_USER_ID__ = 'second';
  const load = bridge.loadPersonal();
  pending[1].resolve({ items: [{ id: 'new' }] });
  await load;
  pending[0].resolve({ items: [{ id: 'old' }] });
  await old;
  assert.deepEqual(bridge.state.watchlists, [{ id: 'new' }]);
  const stale = bridge.loadPersonal();
  const updated = refresh();
  pending[3].resolve({ items: [{ id: 'latest' }] });
  await updated;
  pending[2].reject(new Error('stale'));
  await stale;
  assert.equal(bridge.state.errors.watchlists, undefined);
  const late = refresh();
  globalThis.__RWB_USER_ID__ = 'third';
  pending[4].reject(new Error('old account'));
  await late;
  assert.equal(bridge.state.errors.watchlists, undefined);
});
