import test from 'node:test';
import { aggregateMarketBars, enrichMarketBars } from '../../app/research_web/ui/asset-indicators.mjs';
import { buildMarketChartOption, createAssetChartController, renderMarketTerminal } from '../../app/research_web/ui/asset-chart.mjs';
import { createAssetDataHubController, normalizeKlineRows, searchMultiAssetCatalog } from '../../app/research_web/ui/asset-datahub.mjs';
import assert from 'node:assert/strict';
import { createAssetPageBridge } from '../../app/research_web/ui/asset-page-bridge.mjs';
import { buildWindRailViewModel, renderWindRailBodyHtml, resolveLimitPrices } from '../../app/research_web/ui/asset-wind-rail.mjs';
import { buildF9ViewModel, buildF9FinancialsChartOption, renderF9SubTabMarkup, tabsForAssetType } from '../../app/research_web/ui/asset-f9-view.mjs';

function snapshot(symbol) {
  return {
    symbol, assetType: 'stock', activePeriod: '5m', loadedCore: true,
    klineMeta: { provider: 'daily', adjustment: 'none' },
    klineRows: ['2026-12-11', '2026-12-14', '2026-12-15'].map((date, i) => ({
      date, open: 100, close: 100 + i, high: 103, low: 99, volume: 12345,
    })),
    financials: [
      { report_date: '2026-03-31', currency: 'CNY', revenue: 5e8, net_profit: 1e8, total_assets: 4e9 },
      { report_date: '2025-03-31', currency: 'USD', revenue: 2e8, net_profit: null },
    ],
  };
}

for (const [symbol, currency] of [['09988.HK', 'HKD'], ['BABA.US', 'USD'], ['AAPL.US', 'USD'], ['BRK.B.US', 'USD']]) {
  test(`${symbol} rail and F9 preserve shares, trading dates and separate report currency`, () => {
    const dh = snapshot(symbol);
    dh.quote = { currency, volumeUnit: '股' };
    const vm = buildWindRailViewModel({ dh });
    assert.equal(vm.liveTime, '2026-12-15');
    assert.ok(vm.tradingStatus.includes(currency));
    assert.match(vm.tradingStatus, /非实时/);
    for (const cells of [vm.quoteCellsDual, vm.quoteCellsSingle]) {
      assert.equal(cells.find(c => c.k === '总量').v, '1.23万股');
      assert.ok(!cells.some(c => c.k.includes('停')));
    }
    assert.equal(resolveLimitPrices(symbol, '', 100).limitUp, null);
    assert.equal(vm.financialMatrix.rows[0].values[0].text, 'CNY');
    assert.equal(vm.financialMatrix.unitNotice, '来源原值，金额单位待核');
    assert.equal(vm.financialMatrix.rows[1].values[0].text, '500,000,000');
    assert.ok(!vm.financialMatrix.rows.some(row => row.label === '营收同比'));
    for (const isDual of [true, false]) assert.doesNotMatch(renderWindRailBodyHtml(vm, { isDual }), /涨停|跌停|两融|挂单手数/);
    const model = buildF9ViewModel(dh);
    assert.equal(model.symbol, symbol);
    assert.ok(model.marketStamp.includes(currency));
    assert.equal(model.latestFinPeriod, '2026-03-31 · CNY');
    assert.equal(model.miniBars.length, 1);
    assert.ok(!tabsForAssetType('stock', symbol).some(t => t.id === 'pit'));
    const finMarkup = renderF9SubTabMarkup('financials', dh);
    assert.match(finMarkup, /4,000,000,000/);
    assert.match(finMarkup, /金额单位待核/);
    assert.doesNotMatch(finMarkup, /40\.00亿/);
    assert.match(renderF9SubTabMarkup('materials', dh), /交易币种/);
  });
}

test('mixed currencies do not share a monetary axis and missing profit remains absent', () => {
  const { financials } = snapshot('BABA.US');
  const mixed = buildF9FinancialsChartOption(financials);
  assert.deepEqual(mixed.series[0].data, [null, null]);
  financials[1].currency = 'CNY';
  const same = buildF9FinancialsChartOption(financials);
  assert.equal(same.yAxis[0].name, '亿CNY');
  assert.deepEqual(same.series[1].data, [null, 1]);
});

test('F5 falls back to daily, retains local aggregation across F9, and isolates snapshots by listing', () => {
  const route = { page: 'assets', asset: '09988.HK', assetType: 'stock' };
  const bridge = createAssetPageBridge({ api: {}, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  const chart = bridge.assetChart;
  const state = bridge.assetDataHub.state;
  state.data = snapshot(route.asset);
  bridge.configureTerminal();
  const vm = chart.getViewModel();
  assert.equal(vm.activePeriod, 'day');
  assert.equal(vm.supportsIntraday, false);
  assert.equal(vm.hideChipPanel, true);
  assert.equal(vm.hideAdjustment, true);
  assert.equal(vm.adjustment, 'none');
  assert.equal(chart.actions.setPeriod('5m'), false);
  assert.equal(chart.actions.setAdjustment('qfq'), false);
  chart.actions.setPeriod('week');
  bridge.getF9Props().onModeChange('f9');
  state.data = snapshot(route.asset);
  bridge.getF9Props().onModeChange('f5');
  bridge.configureTerminal();
  assert.equal(chart.getViewModel().activePeriod, 'week');
  route.asset = 'BABA.US';
  assert.equal(bridge.getWindRailModel(), null);
  assert.equal(bridge.getF9Props().snapshot, null);
  state.data = snapshot(route.asset);
  bridge.configureTerminal();
  assert.equal(chart.getViewModel().activePeriod, 'day');
  assert.equal(bridge.getWindRailModel().vm.symbol, 'BABA.US');
  route.asset = '600519.SH';
  state.data = { ...snapshot(route.asset), activePeriod: 'day' };
  bridge.configureTerminal();
  assert.equal(chart.getViewModel().supportsIntraday, true);
  assert.equal(chart.getViewModel().hideAdjustment, false);
  assert.ok(tabsForAssetType('stock', route.asset).some(t => t.id === 'pit'));
});

test('index profile keeps canonical constituents and a zero weight without inventing missing weights', () => {
  const dh = { symbol: 'HSI', assetType: 'index', profile: { publisher: 'Index Co', base_date: '2000-01-01' },
    indexMembers: [{ symbol: '09988.HK', name: 'A & B', weight_pct: 0 }, { symbol: 'BABA.US' }] };
  const html = renderF9SubTabMarkup('materials', dh);
  assert.match(html, /Index Co/);
  assert.match(html, /asset=09988.HK/);
  assert.match(html, /A &amp; B/);
  assert.equal(html.match(/权重 0\.00%/g)?.length, 1);
  assert.match(html, /asset=BABA.US/);
});

test('exchange timestamps respect New York daylight saving while date-only bars keep the session date', () => {
  const dh = snapshot('BABA.US');
  for (const [date, expected] of [['2026-06-16T04:30:00Z', '2026-06-16'], ['2026-12-16T04:30:00Z', '2026-12-15'], ['2026-12-16', '2026-12-16']]) {
    dh.quote = { date };
    assert.equal(buildF9ViewModel(dh).quoteDate, expected);
  }
});

test('F9 follows a new listing but does not reopen after leaving the asset page', () => {
  const route = { page: 'assets', section: 'assets', asset: '09988.HK', assetType: 'stock' };
  const root = { querySelector: () => ({ querySelector: () => null, dataset: {} }) };
  const bridge = createAssetPageBridge({ api: {}, root, getState: () => ({ route }), render() {}, safeLog() {} });
  bridge.getF9Props().onModeChange('f9');
  bridge.cancel({ ...route, asset: 'BABA.US' });
  route.asset = 'BABA.US';
  bridge.mountIndicators();
  assert.equal(bridge.getF9Props().mode, 'f9');
  bridge.cancel({ page: 'market' });
  bridge.mountIndicators();
  assert.equal(bridge.getF9Props().mode, 'f5');
});

test('watchlist quote preserves index names, currency and original overseas volume', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const model = assetWorkspaceModel({ assetState: { watchlistItems: [
    { symbol: 'HSCI.HI', name: '恒生综合指数' }, { symbol: '09988.HK' }, { symbol: 'BABA.US' },
  ] }, assetDataHubState: { watchlistQuotes: {
    'HSCI.HI': { name: 'HSCI.HI', price: 3200, currency: 'HKD' },
    '09988.HK': { volume: 12345, volumeUnit: '股', currency: 'HKD', date: '2026-12-16' },
    'BABA.US': { volume: 12345 },
  } } });
  assert.equal(model.watchlistItems[0].name, '恒生综合指数');
  assert.equal(model.watchlistItems[0].quoteInfo, '点 · HKD · 指数快照');
  assert.equal(model.watchlistItems[1].volume, '1.23万股');
  assert.match(model.watchlistItems[1].quoteInfo, /HKD · 2026-12-16/);
  assert.match(model.watchlistItems[2].volume, /1.23万（单位待核）/);
});

test('index materials distinguish empty, failed and incomplete constituent requests', async () => {
  const rows = [{ asset: '00700.HK', source_asset: 'hk0700' }];
  for (const [first, expected, count] of [
    [{ status: 'empty', data_success: false, rows: [] }, '当前来源未提供可核验的成分', 0],
    [{ status: 'snapshot', rows: [] }, '当前来源未提供可核验的成分', 0],
    [{ status: 'failed', limitation: 'private' }, '成分查询失败，请稍后重试', 0],
    [null, '成分查询失败，请稍后重试', 0],
    [{ rows, metadata: { has_more: true } }, '后续成分页未能核实，以下为部分结果', 1],
    [{ rows }, undefined, 1],
  ]) {
    const hub = createAssetDataHubController({ api: { request: async (path, { body }) => {
      if (!path.includes('get_index_constituents')) return { rows: [] };
      if (!first || body.arguments.page > 1) throw new Error('private');
      return first;
    } } });
    await hub.activate({ asset: 'HSCI.HI', assetType: 'index', assetView: 'materials' });
    assert.equal(hub.state.data.indexMembers.length, count);
    assert.equal(hub.state.data.errors.indexMembers, expected);
  }
});

test('index materials read Web page boundaries and stop at a degraded sample', async () => {
  function page(start, size, more, returned = size) {
    const rows = Array.from({ length: returned }, (_, i) => ({ source_asset: `member${start + i}` }));
    return {
      data_success: true, status: size ? 'snapshot' : 'empty', row_count: size, rows,
      provider_metadata: { has_more: more },
      manifest: { pagination_complete: !more, sample: rows.slice(0, 3), row_count: size },
    };
  }
  const full = page(0, 500, true);
  const last = page(500, 500, false);
  const partial = '成分数据不完整，以下为部分结果';
  for (const [pages, count, error] of [
    [[page(0, 500, false)], 500, undefined],
    [[full, last], 1000, undefined],
    [Array.from({ length: 6 }, (_, i) => page(i * 500, 500, i !== 5)), 3000, undefined],
    [Array.from({ length: 6 }, (_, i) => page(i * 500, 500, true)), 3000, '成分超过查询上限，以下为部分结果'],
    [[{ ...page(0, 1, false), rows: [{ truncated: true }] }], 0, '成分查询失败，请稍后重试'],
    [[full, { ...last, provider_metadata: {} }], 1000, undefined],
    [[page(0, 500, true, 3)], 3, partial],
    [[full, page(500, 12, false, 3)], 503, partial],
    [[full, page(500, 0, false)], 500, '后续成分页未能核实，以下为部分结果'],
    [[full, { status: 'failed', data_success: false, rows: [] }], 500, '后续成分页未能核实，以下为部分结果'],
    [[page(0, 0, false)], 0, '当前来源未提供可核验的成分'],
    [[page(0, 500, true, 0)], 0, '成分查询失败，请稍后重试'],
  ]) {
    const calls = [];
    const hub = createAssetDataHubController({ api: { request: async (path, { body }) => {
      if (!path.includes('get_index_constituents')) return { rows: [] };
      const { page, page_size } = body.arguments;
      calls.push([page, page_size]);
      return pages[page - 1];
    } } });
    await hub.activate({ asset: 'HSCI.HI', assetType: 'index', assetView: 'materials' });
    assert.deepEqual(calls, pages.map((_, i) => [i + 1, 500]));
    assert.equal(hub.state.data.indexMembers.length, count);
    assert.equal(hub.state.data.errors.indexMembers, error);
  }
});

test('cold identity-only index routes resolve their exact directory name without navigation', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  for (const asset of ['HSI01045V00.HSID', 'HSI99999V00.HI', 'XNDX.GI']) {
    let calls = 0;
    const item = { asset, asset_type: 'index', name: 'Exact name', official_code: '01045.00',
      region_id: 'cross', index_type: 'PI', directory_only: true, provider: 'hang_seng_indexes' };
    const hub = createAssetDataHubController({ api: { searchAssets: async () => {
      calls++;
      if (calls === 1) return { status: 'loading', items: [] };
      if (calls === 2) return { status: 'stale', items: [{ ...item, asset: 'HSUST.HI', name: 'Other source' }] };
      return { status: 'ready', items: [item] };
    } } });
    const route = { asset, assetType: 'index', assetView: 'materials' };
    const pending = hub.activate(route);
    await new Promise(setImmediate);
    assert.equal(calls, 1);
    t.mock.timers.tick(500);
    await new Promise(setImmediate);
    assert.equal(calls, 2);
    t.mock.timers.tick(500);
    await pending;
    assert.equal(calls, 3);
    assert.equal(hub.state.data.quote.name, item.name);
    assert.equal(hub.state.data.profile.SECURITY_NAME_ABBR, item.name);
    assert.equal(hub.state.loading, false);
    assert.deepEqual(hub.state.data.klineRows, []);
  }
});

test('a Guojin .HI selection keeps its own provider path while the directory warms up', async () => {
  const asset = 'HSUST.HI';
  const lookups = [];
  const requested = [];
  const hub = createAssetDataHubController({ api: {
    searchAssets: async symbol => {
      lookups.push(symbol);
      return { status: 'loading', items: [{ asset: 'HSI03101V00.HSID', asset_type: 'index', name: 'Other source' }] };
    },
    request: async (_, { body }) => {
      requested.push(body.arguments.index);
      return { rows: [] };
    },
  } });
  await hub.activate({ asset, assetType: 'index', assetView: 'materials' });
  assert.deepEqual(lookups, [asset]);
  assert.ok(requested.length && requested.every(index => index === asset));
  assert.notEqual(hub.state.data.profile?.SECURITY_NAME_ABBR, 'Other source');
});

test('directory retry stops on timeout or error and accepts a later refresh', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const asset = 'XNDX.GI';
  const route = { asset, assetType: 'index' };
  let calls = 0;
  const hub = createAssetDataHubController({ api: { searchAssets: async () => {
    calls++;
    if (calls === 1) return { status: 'loading', items: [] };
    if (calls === 2) throw new Error('private');
    return { status: 'ready', items: [{ asset, asset_type: 'index', name: 'Recovered' }] };
  } } });
  const pending = hub.activate(route);
  await new Promise(setImmediate);
  t.mock.timers.tick(60001);
  await pending;
  assert.equal(calls, 1);
  assert.match(hub.state.data.errors.kline, /重试/);
  await hub.activate(route);
  assert.match(hub.state.data.errors.kline, /重试/);
  await hub.activate(route, { refresh: true });
  assert.equal(hub.state.data.quote.name, 'Recovered');
  assert.doesNotMatch(hub.state.data.errors.kline, /重试/);
});

test('switching indices cancels directory delay and ignores a late lookup', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const calls = [];
  let release;
  const hub = createAssetDataHubController({ api: { searchAssets: async asset => {
    calls.push(asset);
    if (asset === 'FIRST.GI') return { status: 'loading', items: [] };
    if (asset === 'SECOND.GI') await new Promise(resolve => { release = resolve; });
    return { status: 'ready', items: [{ asset, asset_type: 'index', name: `Name ${asset}` }] };
  } } });
  const open = asset => hub.activate({ asset, assetType: 'index' });
  const first = open('FIRST.GI');
  await new Promise(setImmediate);
  const second = open('SECOND.GI');
  await first;
  await open('THIRD.GI');
  release();
  await second;
  t.mock.timers.tick(60001);
  assert.deepEqual(calls, ['FIRST.GI', 'SECOND.GI', 'THIRD.GI']);
  assert.equal(hub.state.data.quote.name, 'Name THIRD.GI');
});

test('regional Hang Seng keys stay directory-only across F5, F9, watchlist and overlay', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const { marketTagForSymbol } = await import('../../app/research_web/ui/global-quick-search.mjs');
  const calls = [];
  for (const [code, region, version, label] of [
    ['01045.00', 'cross', 'PI', '跨市场 · 价格'],
    ['13101.00', 'cross', 'TRI_Grs', '跨市场 · 全收益'],
    ['23110.00', 'overseas', 'TRI_Net', '海外 · 净全收益'],
  ]) {
    const asset = `HSI${code.replace('.', 'V')}.HSID`;
    const route = { page: 'assets', asset, assetType: 'index', assetView: 'materials' };
    const item = { asset, asset_type: 'index', name: 'Regional test', official_code: code,
      region_id: region, index_type: version, directory_only: true, provider: 'hang_seng_indexes' };
    const hub = createAssetDataHubController({ api: {
      request: async path => { calls.push(path); return {}; },
      searchAssets: async symbol => ({ items: symbol === asset ? [item] : [] }),
    } });
    assert.equal(marketTagForSymbol(asset), '恒生目录');
    hub.state.watchlistQuotes[asset] = { price: 42, volume: 111 };
    hub.state.previewBars = [{ close: 43 }];
    hub.state.benchmarkBars = [{ close: 44 }];
    await hub.activate(route);
    await hub.loadWatchlistQuotes([asset]);
    await hub.loadPreviewKline(asset);
    assert.equal(await hub.setBenchmarkOverlay(asset), false);
    assert.deepEqual(hub.state.benchmarkBars, []);
    assert.deepEqual(hub.state.previewBars, []);
    assert.deepEqual(hub.state.data.klineRows, []);
    const view = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: hub.state,
      assetState: { watchlistItems: [{ ...item, price: 45, change_pct: 2 }] } });
    assert.equal(view.terminalSnapshot.marketStamp, `${label} · ${code}`);
    assert.equal(view.watchlistItems[0].priceNum, null);
    assert.equal(view.watchlistItems[0].changePctNum, null);
    assert.ok(!(asset in view.watchlistQuotesBySymbol));
    const f9 = buildF9ViewModel(hub.state.data);
    assert.ok(f9.profileRows.some(row => row.value === `${label} · ${code}`));
    assert.match(f9.intro, /仅有指数目录/);
    const materials = renderF9SubTabMarkup('materials', hub.state.data);
    assert.doesNotMatch(materials, /region_id|index_type|directoryLabel|directoryDetails/);
    for (const text of ['官方代码', code, '指数区域', '指数版本', ...label.split(' · ')]) {
      assert.equal(materials.split(`>${text}<`).length, 2, text);
    }
  }
  assert.deepEqual(calls, []);
});

test('directory-only indices show the coverage gap on the F9 overview', () => {
  const gap = '仅有指数目录，暂无已核验的行情';
  const model = buildF9ViewModel({ symbol: 'NDX', assetType: 'index', errors: { kline: gap } });
  assert.ok(model.intro.includes(gap));
  assert.deepEqual(model.aiPrompts, []);
});


test('overseas benchmark keeps all historical bars and never dates a cached close today', async () => {
  for (const symbol of ['AAPL.US', '00700.HK', 'HSCI.HI', 'HSI']) {
    const rows = Array.from({ length: 82 }, (_, i) => ({
      date: new Date(Date.UTC(2025, 0, i + 1)).toISOString().slice(0, 10),
      open: 100, high: 110, low: 90, close: 101, volume: 15,
    }));
    const hub = createAssetDataHubController({ api: { request: async () => ({ rows }) } });
    hub.state.watchlistQuotes[symbol] = { date: rows.at(-1).date, close: 105, price: 105 };
    assert.ok(await hub.setBenchmarkOverlay(symbol));
    assert.deepEqual(hub.state.benchmarkBars.map(row => row.date), rows.map(row => row.date));
    assert.equal(hub.state.benchmarkBars.at(-1).close, 101);
  }
});

test('US statements serialize across failures and discard cancelled queued requests', async () => {
  const calls = [];
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  const hub = createAssetDataHubController({ api: { request: async (_, { body }) => {
    calls.push(body.arguments.dataset);
    if (calls.length === 1) { await gate; throw new Error('busy'); }
    return { rows: [{ revenue: 42 }] };
  } } });
  const load = dataset => hub.loadTopic(`statement:${dataset}:annual`, { symbol: 'AAPL.US', assetType: 'stock' });
  const jobs = [load('income_statement'), load('balance_sheet')];
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls, ['income_statement']);
  release();
  await Promise.all(jobs);
  assert.deepEqual(calls, ['income_statement', 'balance_sheet']);
  const cancelled = load('cash_flow');
  hub.cancel();
  await cancelled;
  assert.equal(calls.length, 2);
});

test('workspace and watchlist preserve index volume without assuming lots', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const indices = ['DJI', 'NASDAQ', 'SP500', 'NDX', 'IXIC', 'HSI', 'HSCEI', 'HSTECH', 'HSCI.HI', 'NDX.GI'];
  for (const [symbol, volume, expected] of [
    ...indices.map(code => [code, 736260000, '7.36亿（单位待核）']),
    ['DJI', 0, '0.00（单位待核）'],
    ['HSI', undefined, undefined],
    ['600519.SH', 12300, '123手'],
  ]) {
    const assetType = symbol === '600519.SH' ? 'stock' : 'index';
    const quote = { price: 100, date: '2026-12-17' };
    const cacheKey = ({ IXIC: 'NASDAQ', NDX: 'NDX.GI' })[symbol] || symbol;
    const model = assetWorkspaceModel({
      section: 'assets', route: { asset: symbol, assetType, assetView: 'overview' },
      assetState: { watchlistItems: [{ symbol, assetType }] },
      assetDataHubState: {
        symbol, assetType, data: { symbol, assetType, quote, klineRows: [{ date: quote.date, close: 100, volume }] },
        watchlistQuotes: { [cacheKey]: { ...quote, volume } },
      },
    });
    for (const cells of [model.terminalSnapshot.quoteCells, model.windMetrics]) {
      assert.equal(cells.find(cell => cell.label === '成交量')?.value, expected, symbol);
    }
    assert.equal(model.watchlistItems[0].volume, expected, symbol);
    if (assetType === 'index') assert.equal(model.watchlistItems[0].quoteInfo, '点 · 2026-12-17 · 指数快照');
  }
});

test('overseas index snapshot uses only its own trading day without appending a partial bar', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const closed = { date: '2026-12-16', open: 91, high: 95, low: 89, close: 93, volume: 700 };
  for (const date of ['2026-12-17', '2026-12-16', null]) {
    const partial = date && { date, open: 98, high: 103, low: 97, close: 100, volume: 12345 };
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'global_indices', data_success: true, status: 'complete',
      rows: path.includes('get_index_quote') ? [{
        index_id: 'SP500', price: 100, quote_trade_date: '2026-12-17', partial_daily_bar: partial,
      }] : [closed],
    }) } });
    await hub.activate({ asset: 'SP500', assetType: 'index' });
    assert.deepEqual(hub.state.data.klineRows.map(row => row.date), [closed.date]);
    const model = assetWorkspaceModel({ section: 'assets', route: { asset: 'SP500', assetType: 'index' }, assetDataHubState: hub.state });
    const cells = Object.fromEntries(model.terminalSnapshot.quoteCells.map(cell => [cell.label, cell.value]));
    const sameDay = date === '2026-12-17';
    assert.equal(cells['最高'], sameDay ? '103.00' : undefined);
    assert.equal(cells['成交量'], sameDay ? '1.23万（单位待核）' : undefined);
    assert.equal(cells['昨收'], '93.00');
  }
});

for (const [scenario, raw, expected] of [['missing', null, undefined], ['zero', 0, '0.00（单位待核）'], ['quote only', 12345, '1.23万（单位待核）']]) {
  test(`HK index ${scenario} volume survives controller normalization and watchlist`, async () => {
    const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
    const symbol = 'HSCI.HI';
    const bar = { asset: symbol, date: '2026-12-17', open: 100, high: 105, low: 98, close: 101, volume: raw };
    const quote = { ...bar, quote_trade_date: bar.date, price: bar.close };
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'ext_gjresearch', status: 'complete', data_success: true,
      rows: path.includes('get_index_quote') ? [quote] : scenario === 'quote only' ? [] : [bar],
    }) } });
    await hub.activate({ asset: symbol, assetType: 'index' });
    await hub.loadWatchlistQuotes([symbol]);
    const model = assetWorkspaceModel({ section: 'assets', route: { asset: symbol, assetType: 'index' },
      assetState: { watchlistItems: [{ symbol }] }, assetDataHubState: hub.state });
    assert.equal(model.terminalSnapshot.quoteCells.find(c => c.label === '成交量')?.value, expected);
    assert.equal(model.watchlistItems[0].volume, expected);
    assert.equal(hub.state.data.quote.high, 105);
  });
}

test('HK daily quote uses the session reference close without rewriting split history', async () => {
  const asset = '00700.HK';
  const rows = [
    { asset: '09988.HK', name: '其他证券', date: '2014-05-15', close: 30, pre_close: 29 },
    { asset, name: '腾讯控股', date: '2014-05-15', close: 108.8, pre_close: 102.8 },
    { asset, date: '2014-05-14', close: 514, pre_close: 507.5 },
  ];
  const hub = createAssetDataHubController({ api: { request: async () => ({ rows, provider: 'ext_gjresearch' }) } });
  await hub.activate({ asset });
  await hub.loadWatchlistQuotes([asset], { refresh: true });
  assert.deepEqual(hub.state.data.klineRows.map(bar => bar.close), [514, 108.8]);
  const html = renderMarketTerminal(hub.state.data.klineRows, { period: 'day' }, { frequency: 'daily' });
  assert.ok(html.includes('+5.84%（+6.00）'));
  const chart = createAssetChartController();
  chart.configure(hub.state.data.klineRows, asset, { frequency: 'daily' });
  const movement = chart.getViewModel().readout.items.find(item => item.label === '幅');
  assert.equal(movement.value, '+5.84%（+6.00）');
  for (const period of ['week', 'month']) {
    const bars = aggregateMarketBars(enrichMarketBars(hub.state.data.klineRows), period);
    assert.equal(bars[0].sessionReferenceClose, undefined);
  }
  for (const quote of [hub.state.data.quote, hub.state.watchlistQuotes[asset]]) {
    assert.equal(quote.name, '腾讯控股');
    assert.equal(quote.yclose, 102.8);
    assert.equal(quote.change, 6);
    assert.ok(Math.abs(quote.change_pct - 5.836576) < 1e-6);
  }
});

test('daily reference is scoped to Guojin HK and falls back for unusable values', async () => {
  const hk = '00700.HK';
  const gj = 'ext_gjresearch';
  for (const [asset, provider, pre_close, previous, expected] of [
    [hk, gj, '102.8', false, 102.8], [hk, gj, null, false, null],
    ...[undefined, 0, -1, 'invalid', Infinity, true].map(value => [hk, gj, value, true, 99]),
    ['AAPL.US', gj, 90, true, 99], [hk, 'other', 90, true, 99],
  ]) {
    const rows = [{ asset, date: '2026-12-16', close: 105, pre_close }];
    if (previous) rows.push({ asset, date: '2026-12-15', close: 99 });
    const hub = createAssetDataHubController({ api: { request: async () => ({ rows, provider }) } });
    await hub.loadWatchlistQuotes([asset]);
    const quote = hub.state.watchlistQuotes[asset];
    assert.equal(quote.yclose, expected);
    assert.equal(quote.change, expected === null ? null : 105 - expected);
    if (expected === null) assert.equal(quote.change_pct, null);
  }
});

test('HK stock price precision agrees across the header, watchlist, quote rail and daily readout', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const asset = '06168.HK';
  const rows = [{ asset, date: '2026-12-17', open: 9.805, high: 9.91, low: 9.605, close: 9.665, pre_close: 9.825 }];
  const hub = createAssetDataHubController({ api: { request: async () => ({ rows, provider: 'ext_gjresearch' }) } });
  await hub.activate({ asset });
  await hub.loadWatchlistQuotes([asset], { refresh: true });
  const dh = hub.state.data;
  const model = assetWorkspaceModel({ section: 'assets', route: { asset, assetType: 'stock' },
    assetState: { watchlistItems: [{ symbol: asset }] }, assetDataHubState: hub.state });
  const metadata = { frequency: 'daily', assetIdentity: `stock:${asset}` };
  const chart = createAssetChartController();
  chart.configure(dh.klineRows, asset, metadata);
  const readout = Object.fromEntries(chart.getViewModel().readout.items.map(item => [item.label, item.value]));
  assert.deepEqual([model.terminalSnapshot.price, model.quoteMetrics[0].value, model.watchlistItems[0].price,
    model.watchlistQuotesBySymbol[asset].price, readout['收']], Array(5).fill('9.665'));
  assert.equal(buildF9ViewModel(dh).price, '9.665');
  assert.equal(readout['幅'], '-1.63%（-0.16）');
  assert.deepEqual([readout['开'], readout['高'], readout['低']], ['9.805', '9.91', '9.605']);
  assert.match(renderMarketTerminal(dh.klineRows, { period: 'day' }, metadata), /9\.665/);
  const rail = buildWindRailViewModel({ dh });
  for (const cells of [rail.quoteCellsDual, rail.quoteCellsSingle, model.terminalSnapshot.quoteCells, model.windMetrics]) {
    const values = Object.fromEntries(cells.map(cell => [cell.k ?? cell.label, cell.v ?? cell.value]));
    assert.deepEqual(['昨收', '今开', '最高', '最低'].map(key => values[key]), ['9.825', '9.805', '9.91', '9.605']);
  }
});

test('mixed watchlist keeps extra precision only for HK stock prices and changes', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const symbols = ['06168.HK', '600519.SH', 'BABA.US', 'HSCI.HI'];
  const watchlistQuotes = Object.fromEntries(symbols.map(symbol => [symbol, { price: 9.665, yclose: 9.66 }]));
  const model = assetWorkspaceModel({ section: 'assets', route: { asset: '600519.SH', assetType: 'stock' },
    assetState: { watchlistItems: symbols.map(symbol => ({ symbol })) }, assetDataHubState: { watchlistQuotes } });
  assert.equal(model.watchlistQuotesBySymbol['06168.HK'].change, '+0.005');
  assert.deepEqual(symbols.map(symbol => model.watchlistQuotesBySymbol[symbol].price), ['9.665', '9.66', '9.66', '9.66']);
});

test('K-line price axis and crosshair retain HK stock thousandths only', () => {
  const bars = enrichMarketBars(snapshot('06168.HK').klineRows);
  for (const [assetIdentity, expected] of [['stock:06168.HK', '9.665'], ['stock:BABA.US', '9.66'], ['index:HSCI.HI', '9.66']]) {
    const axis = buildMarketChartOption(bars, {}, { assetIdentity }).yAxis[0];
    assert.equal(axis.axisLabel.formatter(9.665), expected);
    assert.equal(axis.axisPointer.label.formatter({ value: 9.665 }), expected);
    assert.equal(axis.axisLabel.formatter(10), '10.00');
    assert.equal(axis.axisLabel.formatter(NaN), '—');
  }
});


test('Nasdaq-100 keeps its directory code across search, links, cache and legacy watchlists', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const { readRecentHistory, recordRecentHistory } = await import('../../app/research_web/ui/global-quick-search.mjs');
  const aliases = ['NDX', 'US.NDX', 'NDX.GI'];
  const symbols = [...aliases, 'NDX.US', 'XNDX.GI', 'NASDAQ'];
  const items = symbols.map(asset => ({ asset, name: asset, asset_type: asset === 'NDX.US' ? 'stock' : 'index' }));
  let stored = JSON.stringify(symbols.map(symbol => ({ symbol })));
  const storage = { getItem: () => stored, setItem: (_, value) => { stored = value; } };
  const expected = ['NDX.GI', 'NDX.US', 'XNDX.GI', 'NASDAQ'];
  assert.deepEqual(readRecentHistory(storage).map(item => item.asset), expected);
  recordRecentHistory(items[0], storage);
  assert.deepEqual(JSON.parse(stored).map(item => item.symbol), expected);
  const calls = [];
  const route = { page: 'assets', asset: 'US.NDX', assetType: 'index' };
  const api = {
    watchlists: async () => ({ items: [{ id: 'a', items }, { id: 'b', items: [items[0]] }] }),
    request: async path => { calls.push(path); return {}; },
    searchAssets: async code => { calls.push(code); return { items: [items[2]] }; },
  };
  const bridge = createAssetPageBridge({ api, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  await bridge.loadPersonal();
  assert.deepEqual(bridge.state.watchlists.map(wl => wl.items.map(i => i.asset)), [expected, ['NDX.GI']]);
  const hub = bridge.assetDataHub;
  for (const asset of aliases) {
    assert.equal(searchMultiAssetCatalog(asset)[0].asset, 'NDX.GI');
    route.asset = asset;
    await hub.activate(route);
    const model = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: hub.state });
    assert.equal(model.symbol, 'NDX.GI');
    assert.ok(model.topicTabs.every(tab => tab.href.includes('asset=NDX.GI&')));
    assert.equal(bridge.getF9Props().snapshot.symbol, 'NDX.GI');
    assert.match(hub.state.data.errors.kline, /仅有指数目录/);
    assert.deepEqual(hub.state.data.klineRows, []);
  }
  await hub.loadWatchlistQuotes(aliases);
  await hub.loadPreviewKline('NDX');
  assert.ok(calls.length && calls.every(code => code === 'NDX.GI'), JSON.stringify(calls));
  for (const symbol of ['NASDAQ', 'NDX.GI', 'XNDX.GI']) {
    const rows = ['IXIC', 'US.NDX', 'XNDX.GI'].map(asset => ({ asset, date: '2026-12-17', close: 123 }));
    rows.push({ ...rows[0], index_id: 'NDX' });
    assert.deepEqual(normalizeKlineRows(rows, symbol).map(row => row.asset), [symbol]);
  }
});

test('Nasdaq-100 watchlist aliases preserve non-index rows with the same code', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const items = ['NDX', 'US.NDX'].flatMap(asset => ['stock', 'index'].map(asset_type => ({ asset, asset_type })));
  items.push({ asset: 'NDX.US', asset_type: 'stock' });
  const route = { page: 'assets', asset: 'NDX.GI', assetType: 'index' };
  const api = { watchlists: async () => ({ items: [{ id: 'mixed', items }] }) };
  const bridge = createAssetPageBridge({ api, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  await bridge.loadPersonal();
  assert.deepEqual(bridge.state.watchlists[0].items.map(i => [i.asset, i.asset_type]),
    [['NDX', 'stock'], ['NDX.GI', 'index'], ['US.NDX', 'stock'], ['NDX.US', 'stock']]);
  const model = assetWorkspaceModel({ section: 'assets', route, assetState: bridge.state });
  assert.deepEqual(model.watchlistItems.map(i => i.symbol), ['NDX', 'NDX.GI', 'US.NDX', 'NDX.US']);
  assert.deepEqual(model.watchlistItems.map(i => i.active), [false, true, false, false]);
  assert.deepEqual(model.watchlistItems.filter(i => !i.navigationUnavailable).map(i => i.symbol), ['NDX.GI', 'NDX.US']);
  const { watchlistNavigationSymbol } = await import('../../app/research_web/ui/asset-datahub.mjs');
  assert.deepEqual(items.map(watchlistNavigationSymbol), ['', 'NDX.GI', '', 'NDX.GI', 'NDX.US']);
});

test('index terminal and F9 require independent YTD, 52-week and annual drawdown histories', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const bars = Array.from({ length: 370 }, (_, days) => ({
    date: new Date(Date.UTC(2026, 11, 16 - days)).toISOString().slice(0, 10),
    open: 100, close: days ? 100 : 110, high: days >= 364 ? 999 : 112, low: days >= 364 ? 1 : 99,
  })).reverse();
  function metrics(klineRows) {
    const dh = { symbol: 'NASDAQ', assetType: 'index', klineRows };
    const { terminalSnapshot } = assetWorkspaceModel({ section: 'assets', route: { asset: 'NASDAQ', assetType: 'index' }, assetDataHubState: { data: dh } });
    const values = cells => Object.fromEntries(cells.map(c => [c.label, c.value]));
    return [values([...terminalSnapshot.quoteCells, ...terminalSnapshot.returns]), values(buildF9ViewModel(dh).keyStats)];
  }
  const mixed = metrics(bars.map((b, i) => i === 20 ? { ...b, high: null, low: null } : b));
  for (const values of mixed) assert.doesNotMatch(Object.keys(values).join(), /52周/);
  assert.ok(mixed[1]['近1年最大回撤']);
  const short = metrics(bars.slice(-99));
  assert.equal(short[0]['60日'], '+10.00%');
  for (const values of short) assert.doesNotMatch(Object.keys(values).join(), /近一年|今年|52周|近1年最大回撤/);
  for (const values of metrics([bars[0], ...bars.slice(-99)])) assert.doesNotMatch(Object.keys(values).join(), /52周|近1年最大回撤/);
  const earlyDecember = [{ date: '2025-12-01', close: 90 }, ...bars.slice(-99)];
  for (const values of metrics(earlyDecember)) assert.doesNotMatch(Object.keys(values).join(), /今年|52周|近1年最大回撤/);
  const monthly = [bars[0], ...bars.filter(b => b.date.endsWith('-28')), bars.at(-1)];
  const sparse = metrics(monthly);
  assert.equal(sparse[0]['今年来'], '+10.00%');
  assert.equal(sparse[1]['今年以来'], '+10.00%');
  for (const values of sparse) assert.doesNotMatch(Object.keys(values).join(), /52周|近1年最大回撤/);
  const ytd = metrics(bars.filter(b => b.date >= '2025-12-31'));
  assert.equal(ytd[0]['今年来'], '+10.00%');
  assert.equal(ytd[1]['今年以来'], '+10.00%');
  for (const values of ytd) assert.doesNotMatch(Object.keys(values).join(), /52周|近1年最大回撤/);
  for (const values of metrics(bars)) {
    assert.equal(values['52周高'], '112.00');
    assert.equal(values['52周低'], '99.00');
  }
  assert.equal(metrics(bars.slice(-365))[1]['近1年最大回撤'], undefined);
  assert.equal(metrics(bars)[1]['近1年最大回撤'], '0.00%');
});

test('overseas index snapshot retains per-row time, feed and delay without envelope timestamps', async () => {
  for (const source of ['tencent', 'yahoo', 'https://example.invalid/feed']) {
    const row = { index_id: 'SP500', price: 100, delay_minutes: 15, source: { provider: source } };
    if (source === 'tencent') Object.assign(row, { quote_trade_date: '2026-12-17', as_of: '2026-12-17T15:55:00-05:00' });
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'global_indices', status: 'complete', as_of: '2026-12-18',
      rows: path.includes('get_index_quote') ? [row] : [],
    }) } });
    await hub.activate({ asset: 'SP500', assetType: 'index' });
    const { quote, quoteMeta } = hub.state.data;
    assert.equal(quoteMeta.provider, source.startsWith('https') ? 'global_indices' : source);
    assert.equal(quote.delay_minutes, 15);
    assert.equal(quote.date, row.quote_trade_date || '');
    assert.equal(quote.as_of, row.as_of);
    assert.notEqual(quoteMeta.asOf, '2026-12-18');
    assert.ok(!quote.currency);
  }
});

test('overseas index timestamps without trading days use the exchange calendar date', async () => {
  for (const [asset, as_of, expected] of [
    ['SP500', '2026-12-18T00:20:00Z', '2026-12-17'],
    ['HSI', '2026-12-17T22:04:00Z', '2026-12-18'],
  ]) {
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'global_indices', status: 'complete',
      rows: path.includes('get_index_quote') ? [{ asset, as_of, price: 99 }] : [],
    }) } });
    await hub.activate({ asset, assetType: 'index' });
    assert.equal(hub.state.data.quote.date, expected);
  }
});

test('impossible overseas index days cannot supply a previous close or complete a return window', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  for (const [symbol, currency] of [['NASDAQ', 'USD'], ['HSI', 'HKD']]) {
    const rows = [24, 25, 26, 27, 29].map(day => ({ date: `2026-02-${day}`, close: day === 29 ? 10 : 8, currency }));
    const klineRows = normalizeKlineRows(rows, symbol);
    const data = { symbol, assetType: 'index', klineRows, quote: { date: '2026-03-02', price: 12, currency } };
    const { terminalSnapshot } = assetWorkspaceModel({ route: { asset: symbol, assetType: 'index' }, assetDataHubState: { data } });
    assert.equal(buildF9ViewModel(data).changePct, '+50.00%');
    assert.equal(terminalSnapshot.changePct, '+50.00%');
    assert.ok(!terminalSnapshot.returns.some(item => item.label === '5日'));
    assert.equal(klineRows.length, 4);
    assert.equal(normalizeKlineRows([{ date: '2024-02-29', close: 10 }], symbol)[0]?.date, '2024-02-29');
  }
});

test('an invalid explicit index day blocks timestamp fallback and session calculations', async () => {
  const { overseasQuoteInfo, indexQuoteSession } = await import('../../app/research_web/ui/asset-format.mjs');
  const asset = 'SP500';
  const as_of = '2026-03-03T18:00:00Z';
  const bars = [{ asset, date: '2026-03-02', close: 10, currency: 'USD' }];
  for (const fields of [{ date: '2026-02-29' }, { quote_trade_date: '2026-02-29', trade_date: '2026-03-03' },
    { trade_date: '2026-02-29' }, { as_of: '2026-02-29T18:00:00Z' }, {}]) {
    const row = { asset, price: 12, currency: 'USD', as_of, ...fields,
      partial_daily_bar: { asset, date: '2026-03-03', open: 11, currency: 'USD' } };
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'global_indices', status: 'complete', rows: path.includes('get_index_quote') ? [row] : bars,
    }) } });
    await hub.activate({ asset, assetType: 'index' });
    const data = hub.state.data;
    const valid = !Object.keys(fields).length;
    const expected = valid ? '2026-03-03' : '';
    for (const quote of [row, data.quote]) {
      assert.equal(overseasQuoteInfo({ ...data, quote }).date, expected);
      assert.equal(indexQuoteSession(asset, 'index', quote), expected);
      assert.equal(buildF9ViewModel({ ...data, quote }).changePct, valid ? '+20.00%' : '');
    }
    assert.equal(data.quote.date, expected);
    assert.equal(data.quote.open, valid ? 11 : undefined);
    await hub.loadWatchlistQuotes([asset]);
    assert.equal(hub.state.watchlistQuotes[asset].date, expected);
  }
});

test('index directory carries explicit discontinuation through identity-only and legacy views', async () => {
  for (const end_date of ['2026-02-28', '2026-02-29', undefined]) {
    const asset = 'NDX.GI';
    const hub = createAssetDataHubController({ api: { searchAssets: async () => ({
      items: [{ asset, asset_type: 'index', name: '示例', status: 'discontinued', end_date }],
    }) } });
    await hub.activate({ asset, assetType: 'index' });
    const { overseasQuoteInfo } = await import('../../app/research_web/ui/asset-format.mjs');
    const info = overseasQuoteInfo({ ...hub.state.data, quote: { date: '2026-02-26' } });
    assert.equal(info.status, end_date === '2026-02-28' ? '已停编 2026-02-28' : '已停编 日期待核');
  }
});

test('index daily fallback keeps last currency and suppresses cross-currency terminal changes', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const asset = 'HSCI.HI';
  for (const currency of ['CNY', 'HKD']) {
    const bars = [{ asset, date: '2026-12-16', close: 8, currency: 'HKD' }, { asset, date: '2026-12-17', close: 12, currency }];
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'ext_gjresearch', status: 'complete', rows: path.includes('get_index_quote') ? [] : bars,
    }) } });
    const route = { asset, assetType: 'index' };
    await hub.activate(route);
    const { quote, quoteMeta } = hub.state.data;
    assert.equal(quoteMeta.frequency, 'daily');
    assert.equal(quote.currency, currency);
    assert.deepEqual([quote.yclose, quote.change, quote.change_pct], currency === 'HKD' ? [8, 4, 50] : [null, null, null]);
    const { terminalSnapshot } = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: hub.state });
    assert.equal(terminalSnapshot.quoteCells.find(c => c.label === '昨收')?.value, currency === 'HKD' ? '8.00' : undefined);
    assert.equal(terminalSnapshot.change, currency === 'HKD' ? '+4.00' : '');
  }
});

test('independent overseas index quotes select compatible same-day fields and strictly earlier reference prices', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const symbol = 'HSCI.HI';
  const route = { page: 'assets', asset: symbol, assetType: 'index' };
  const bridge = createAssetPageBridge({ api: {}, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  let current;
  const configure = bridge.assetChart.configure;
  bridge.assetChart.configure = (rows, key, metadata, prefs) => {
    current = metadata.currentQuote;
    return configure(rows, key, metadata, prefs);
  };
  const bars = [{ date: '2026-12-16', close: 8, currency: 'HKD', open: 7 },
    { date: '2026-12-17', close: 10, currency: 'HKD', open: 9, high: 11, low: 8, volume: 100, amount: 900 }];
  for (const [fields, previous, pct, open, overrides] of [
    [{ currency: 'CNY' }, null, '', null], [{}, 10, '+20.00%', null],
    [{ date: '2026-12-17' }, 8, '+50.00%', 9], [{ date: '2026-12-16' }, null, '', 7],
    [{ date: '' }, null, '', null], [{ date: '2026-02-29' }, null, '', null],
    [{ date: '2026-12-17', currency: 'CNY' }, null, '', null],
    [{ date: '2026-12-17' }, null, '', 9, { currencyBreak: true }],
    [{ date: '2026-12-17' }, null, '', null, { mixedCurrency: true }],
    [{ currency: 'CNY', yclose: 6, open: 5 }, 6, '+100.00%', 5],
    [{ change: 3, change_pct: 33.33 }, null, '+33.33%', null],
    [{ pct_chg: 5 }, null, '+5.00%', null],
    [{ previous_close: 10, change: 1.99, change_pct: 19.98 }, 10, '+19.98%', null],
    [{ previous_close: 10, change: 0, pct_chg: 0 }, 10, '0.00%', null],
    [{ previous_close: 10, change: 1.99 }, 10, '+20.00%', null],
    [{ change_pct: 'invalid' }, 10, '+20.00%', null],
    [{ currency: 'CNY', change_pct: '   ', change: false }, null, '', null],
    [{ date: '2026-12-17', discontinued: true, end_date: '2026-12-19' }, 8, '+50.00%', 9],
  ]) {
    const quote = { price: 12, date: '2026-12-18', currency: 'HKD', ...fields };
    const dh = { symbol, assetType: 'index', quote, klineRows: overrides ? [bars[0], { ...bars[1], ...overrides }] : bars };
    bridge.assetDataHub.state.data = dh;
    bridge.configureTerminal();
    assert.deepEqual([current.yclose, current.open], [previous, open], JSON.stringify(fields));
    assert.deepEqual([current.high, current.low, current.volume, current.amount], open === 9 ? [11, 8, 100, 900] : [null, null, null, null]);
    const model = buildF9ViewModel(bridge.getF9Props().snapshot);
    assert.equal(model.changePct, pct);
    if (fields.previous_close) {
      assert.equal(current.change, fields.change);
      assert.equal(current.change_pct, Number.parseFloat(pct));
      assert.equal(model.change, fields.change ? '+1.99' : '0.00');
    }
    if (fields.discontinued) {
      assert.ok(model.keyStats.some(x => x.label === '历史点位'));
      assert.ok(!model.keyStats.some(x => x.label === '最新点位'));
    }
    assert.equal(model.keyStats.find(x => x.label === (fields.discontinued ? '当日开盘' : '今开'))?.value, open?.toFixed(2));
    const { terminalSnapshot } = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: { data: dh } });
    assert.equal(terminalSnapshot.changePct, pct);
    assert.equal(terminalSnapshot.quoteCells.find(x => x.label === (fields.discontinued ? '前收' : '昨收'))?.value, previous?.toFixed(2));
    if (fields.discontinued) {
      assert.equal(terminalSnapshot.quoteDate, '末值 2026-12-17');
      assert.equal(terminalSnapshot.quoteCells.find(x => x.label === '当日开盘')?.value, '9.00');
      assert.ok(!terminalSnapshot.returns.some(x => ['今年来', '近一年'].includes(x.label)));
    }
  }
});

test('mainland stock quotes retain the existing final-bar fallback', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const symbol = '600519.SH';
  const dh = { symbol, assetType: 'stock', quote: { price: 12, date: '2026-12-18', currency: 'CNY' },
    klineRows: [{ date: '2026-12-16', close: 8 }, { date: '2026-12-17', close: 10, open: 9 }] };
  const { terminalSnapshot } = assetWorkspaceModel({ section: 'assets', route: { asset: symbol, assetType: 'stock' }, assetDataHubState: { data: dh } });
  assert.equal(terminalSnapshot.changePct, '+50.00%');
  assert.equal(buildF9ViewModel(dh).changePct, '+50.00%');
});

test('accepted partial currency constrains index comparisons without relabelling the snapshot', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const asset = 'HSCI.HI';
  const route = { asset, assetType: 'index' };
  for (const [currency, date, expected] of [
    ['CNY', '2026-12-18', ''], ['HKD', '2026-12-18', '+20.00%'], ['CNY', '2026-12-17', '+20.00%'],
  ]) {
    const row = { asset, price: 12, quote_trade_date: '2026-12-18', partial_daily_bar: { asset, date, currency: 'HKD', open: 9 } };
    const bars = Array.from({ length: 6 }, (_, i) => ({ asset, date: `2026-12-${12 + i}`, currency, close: 10 }));
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'global_indices', status: 'complete', rows: path.includes('get_index_quote') ? [row] : bars,
    }) } });
    await hub.activate(route);
    const { quote } = hub.state.data;
    assert.equal(quote.currency, null);
    assert.equal(quote.open, date === row.quote_trade_date ? 9 : undefined);
    assert.equal(buildF9ViewModel(hub.state.data).changePct, expected);
    const { terminalSnapshot } = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: hub.state });
    assert.equal(terminalSnapshot.changePct, expected);
    assert.equal(terminalSnapshot.returns.find(x => x.label === '5日')?.value, expected || undefined);
  }
});

test('index returns count earlier sessions and stop at intervening currency breaks', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const symbol = 'HSCI.HI';
  const route = { asset: symbol, assetType: 'index' };
  const bars = Array.from({ length: 5 }, (_, i) => ({ date: `2026-01-0${i + 1}`, currency: 'HKD', close: i ? 11 : 10 }));
  const earlier = { date: '2025-12-31', currency: 'CNY', close: 8 };
  const future = { date: '2026-01-07', currency: 'CNY', close: 13 };
  const returns = (klineRows, fields = {}) => {
    const data = { symbol, assetType: 'index', klineRows, quote: { date: '2026-01-06', price: 12, currency: 'HKD', ...fields } };
    const { terminalSnapshot } = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: { data } });
    return Object.fromEntries(terminalSnapshot.returns.map(row => [row.label, row.value]));
  };
  const valid = { '5日': '+20.00%' };
  assert.deepEqual(returns(bars), valid);
  assert.deepEqual(returns([...bars, future]), valid);
  assert.deepEqual(returns([...bars, { ...future, date: '2026-01-06', currency: 'HKD' }, future]), valid);
  assert.deepEqual(returns([earlier, { ...bars[0], currencyBreak: true }, ...bars.slice(1)]), valid);
  assert.deepEqual(returns([earlier, ...bars], { date: '' }), {});
  assert.deepEqual(returns([earlier, ...bars], { currency: 'CNY' }), {});
  assert.deepEqual(returns([earlier, ...bars], { currencyBreak: true }), {});
  for (const change of [{ currency: 'CNY' }, { currencyBreak: true }, { mixedCurrency: true }]) {
    assert.deepEqual(returns([earlier, ...bars.map((bar, i) => i === 2 ? { ...bar, ...change } : bar)]), {});
  }
});

test('index YTD, 52-week and annual windows use the contiguous currency segment at the quote date', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const symbol = 'HSCI.HI';
  const route = { page: 'assets', asset: symbol, assetType: 'index' };
  const bridge = createAssetPageBridge({ api: {}, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  const bars = Array.from({ length: 370 }, (_, i) => ({ date: new Date(Date.UTC(2026, 8, 10 - 370 + i)).toISOString().slice(0, 10),
    currency: 'HKD', close: 10, high: 11, low: 9 }));
  for (const [currency, interrupted, valid, date = '2026-09-10'] of [['HKD', false, false, ''], ['CNY', false, false], ['HKD', true, false], ['HKD', false, true]]) {
    const klineRows = interrupted ? bars.map((bar, i) => i === 368 ? { ...bar, currency: 'CNY' } : bar) : bars;
    const data = { symbol, assetType: 'index', klineRows, quoteMeta: { asOf: '2026-09-10' }, quote: { date, price: 12, currency } };
    bridge.assetDataHub.state.data = data;
    const { indexAnnual } = bridge.getF9Props().snapshot;
    assert.equal(indexAnnual.previousClose, valid ? 10 : null);
    assert.equal(Boolean(indexAnnual.weeks52.length), valid);
    assert.equal(Boolean(indexAnnual.year.length), valid);
    assert.equal(buildF9ViewModel(data).keyStats.find(x => x.label === '今年以来')?.value, valid ? '+20.00%' : undefined);
    const { terminalSnapshot } = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: { data } });
    assert.deepEqual(terminalSnapshot.returns.map(x => x.value), valid ? Array(4).fill('+20.00%') : []);
  }
});

test('overseas index feeds preserve reported deltas independently of rounded prices', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const asset = 'NASDAQ';
  for (const [change, change_pct, pct_chg, expected] of [
    [2, 19.98, null, '+19.98%'], [2, 0, null, '0.00%'], [0, ' ', 0, '0.00%'], [false, ' ', null, '+20.00%'],
  ]) {
    const row = { asset, price: 12, previous_close: 10, change, change_pct, pct_chg, quote_trade_date: '2026-12-18' };
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'global_indices', status: 'complete', rows: path.includes('get_index_quote') ? [row] : [],
    }) } });
    await hub.activate({ asset, assetType: 'index' });
    assert.equal(hub.state.data.quote.change, change === false ? null : change);
    assert.equal(buildF9ViewModel(hub.state.data).changePct, expected);
    await hub.loadWatchlistQuotes([asset]);
    const { watchlistItems, watchlistQuotesBySymbol } = assetWorkspaceModel({
      assetState: { watchlistItems: [{ symbol: asset }] }, assetDataHubState: hub.state,
    });
    for (const item of [watchlistItems[0], watchlistQuotesBySymbol[asset]]) {
      assert.equal(item.changePct, expected);
      assert.equal(item.changeNum, change === false ? 2 : change);
    }
  }
});

test('an index intraday bar cannot overwrite a quote in a different currency', async () => {
  const asset = 'HSCI.HI';
  for (const currency of ['HKD', 'CNY']) {
    const row = { asset, price: 12, currency: 'CNY', quote_trade_date: '2026-12-18', previous_close: 6, amount: 1350,
      partial_daily_bar: { asset, date: '2026-12-18', currency, open: 9, high: 11, low: 8, volume: 100 } };
    const hub = createAssetDataHubController({ api: { request: async path => ({
      provider: 'global_indices', status: 'complete', rows: path.includes('get_index_quote') ? [row] : [],
    }) } });
    await hub.activate({ asset, assetType: 'index' });
    const { quote } = hub.state.data;
    assert.equal(quote.yclose, 6);
    assert.equal(quote.amount, 1350);
    assert.deepEqual([quote.open, quote.high, quote.low, quote.volume], currency === 'CNY' ? [9, 11, 8, 100] : Array(4).fill(undefined));
  }
});

test('global index daily fallback identifies its own provider and trade date', async () => {
  const hub = createAssetDataHubController({ api: { request: async path => ({
    provider: 'global_indices', status: 'complete', as_of: '2026-12-18',
    metadata: { source: { provider: 'tencent' } },
    rows: path.includes('get_index_quote') ? [] : [{ date: '2026-12-16', close: 8 }],
  }) } });
  await hub.activate({ asset: 'SP500', assetType: 'index' });
  const { quoteMeta } = hub.state.data;
  assert.equal(quoteMeta.provider, 'tencent');
  assert.equal(quoteMeta.asOf, '2026-12-16');
});

test('a priced quote never borrows a different daily feed or envelope date', async () => {
  const { overseasQuoteInfo } = await import('../../app/research_web/ui/asset-format.mjs');
  const hub = createAssetDataHubController({ api: { request: async path => path.includes('get_index_quote')
    ? { status: 'complete', as_of: '2026-12-19', rows: [{ asset: 'HSCI.HI', price: 99, frequency: 'daily',
      quote_trade_date: '2026-12-17', trade_date: '2026-12-16', as_of: '2026-12-18T15:00:00+08:00' }] }
    : { provider: 'other', status: 'complete', rows: [{ date: '2026-12-16', close: 8 }] },
  } });
  await hub.activate({ asset: 'HSCI.HI', assetType: 'index' });
  const data = hub.state.data;
  assert.equal(data.quote.date, '2026-12-17');
  assert.equal(overseasQuoteInfo(data).provider, '');
  assert.equal(data.quoteMeta.frequency, 'daily');
});

test('NASDAQ rejects mixed index/stock identities but accepts unlabelled embedded daily bars', async () => {
  const bar = { date: '2026-12-17', close: 110, high: 115, low: 99, volume: 1234 };
  const conflicts = [{ asset: 'NDX.US' }, { index_id: 'NASDAQ', symbol: 'NDX.US' }, { asset_type: 'stock' }, { asset: 'IXIC', assetType: 'etf' }];
  assert.deepEqual(normalizeKlineRows(conflicts.map(fields => ({ ...fields, ...bar })), 'NASDAQ'), []);
  const quotes = [
    { index_id: 'NASDAQ', symbol: 'NDX.US', price: 123 }, { index_id: 'NASDAQ', asset_type: 'stock', price: 125 },
    { index_id: 'NASDAQ', symbol: 'us.IXIC', price: 111, quote_trade_date: bar.date,
      partial_daily_bar: { ...bar, asset: 'NDX.GI' }, daily_bars: [{ ...bar, date: '2026-12-16' }] },
  ];
  const hub = createAssetDataHubController({ api: { request: async path => ({ provider: 'global_indices', data_success: true,
    status: 'complete', rows: path.includes('get_index_quote') ? quotes : [{ ...bar, asset: 'NDX.US' }],
  }) } });
  await hub.activate({ asset: 'NASDAQ', assetType: 'index' });
  await hub.loadWatchlistQuotes(['NASDAQ']);
  assert.deepEqual(hub.state.data.klineRows.map(row => [row.asset, row.date]), [['NASDAQ', '2026-12-16']]);
  for (const quote of [hub.state.data.quote, hub.state.watchlistQuotes.NASDAQ]) {
    assert.equal(quote.price, 111);
    assert.equal(quote.volume ?? null, null);
    assert.equal(quote.high ?? null, null);
  }
});

test('explicit stock aliases never enter recent index history or replace a full stock listing', async () => {
  const { readRecentHistory } = await import('../../app/research_web/ui/global-quick-search.mjs');
  const rows = [{ symbol: 'NDX', assetType: 'stock' }, { symbol: 'US.NDX', asset_type: 'stock' },
    { symbol: 'NDX.US', assetType: 'stock' }, { symbol: 'NDX', assetType: 'index' }];
  assert.deepEqual(readRecentHistory({ getItem: () => JSON.stringify(rows) }).map(r => r.asset), ['NDX.US', 'NDX.GI']);
});

for (const [currency, pre_close, expected] of [
  ['CNY', null, null], ['CNY', 0, null], ['CNY', 10, 10], [' hkd ', null, 8], [null, null, 8],
]) {
  test(`HK prior close fallback with ${currency} and reference ${pre_close}`, async () => {
    const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
    const asset = '00700.HK';
    const rows = [
      { asset, date: '2026-12-10', close: 8, currency: 'HKD' },
      { asset, date: '2026-12-16', close: 12, currency, pre_close },
    ];
    const hub = createAssetDataHubController({ api: { request: async () => ({ rows, provider: 'ext_gjresearch' }) } });
    await hub.activate({ asset });
    await hub.loadWatchlistQuotes([asset], { refresh: true });
    const dh = hub.state.data;
    for (const quote of [dh.quote, hub.state.watchlistQuotes[asset]]) {
      assert.equal(quote.price, 12);
      assert.equal(quote.yclose, expected);
      assert.equal(quote.change, expected ? 12 - expected : null);
      assert.equal(quote.change_pct, expected ? (12 - expected) / expected * 100 : null);
    }
    const chart = createAssetChartController();
    chart.configure(dh.klineRows, asset, { frequency: 'daily' });
    const movement = chart.getViewModel().readout.items.find(item => item.label === '幅');
    assert.equal(movement.value, expected === 8 ? '+50.00%（+4.00）' : expected ? '+20.00%（+2.00）' : '—');
    const html = renderMarketTerminal(dh.klineRows, { period: 'day' }, { frequency: 'daily' });
    assert.equal(html.includes('+50.00%'), expected === 8);
    if (expected !== null) return;
    assert.equal(movement.tone, '');
    const model = assetWorkspaceModel({ section: 'assets', route: { asset, assetType: 'stock' }, assetDataHubState: hub.state });
    assert.equal(model.terminalSnapshot.changePct, '');
    assert.equal(buildF9ViewModel(dh).change, '');
    const rail = buildWindRailViewModel({ dh });
    for (const cells of [rail.quoteCellsDual, rail.quoteCellsSingle]) {
      assert.equal(cells.find(cell => cell.k === '昨收').v, '--');
    }
    const weekly = renderMarketTerminal(dh.klineRows, { period: 'week' }, { frequency: 'daily' });
    assert.doesNotMatch(weekly, /\+50\.00%/);
  });
}

test('week and month keep a dated close but never combine prices or turnover across currencies', async () => {
  const { comparablePreviousClose } = await import('../../app/research_web/ui/asset-format.mjs');
  const row = (day, price, currency) => ({
    asset: '00700.HK', date: `2026-12-${day}`, open: price, close: price, high: price, low: price,
    currency, volume: 100, amount: 100 * price,
  });
  for (const period of ['week', 'month']) {
    const first = row(14, 8, 'HKD');
    const last = row(15, 12, 'CNY');
    const [bar] = aggregateMarketBars(enrichMarketBars([first, last]), period);
    assert.equal(bar.validOHLC, false);
    assert.equal(bar.gap, true);
    assert.deepEqual([bar.open, bar.high, bar.low, bar.amount, bar.close], [null, null, null, null, 12]);
    assert.equal(bar.currency, undefined);
    assert.equal(bar.closeCurrency, 'CNY');
    assert.equal(comparablePreviousClose(bar, first), null);
    assert.equal(comparablePreviousClose(first, bar), null);
    const [same] = aggregateMarketBars(enrichMarketBars([first, row(15, 12, ' hkd ')]), period);
    assert.equal(same.validOHLC, true);
    assert.deepEqual([same.open, same.high, same.low, same.amount, same.close], [8, 12, 8, 2000, 12]);
  }
});

test('currency changes reset price indicator warmup and prevent mixed chip estimates', async () => {
  const { calculatePanelIndicators } = await import('../../app/research_web/ui/asset-indicator-library.mjs');
  const { estimateChips } = await import('../../app/research_web/ui/asset-chips.mjs');
  const daily = enrichMarketBars(Array.from({ length: 10 }, (_, i) => {
    const value = i < 5 ? 8 : 12;
    return { date: `2026-12-${10 + i}`, asset: '00700.HK', currency: i < 5 ? 'HKD' : 'CNY',
      open: value, close: value, high: value, low: value, volume: 100, turnover_rate_pct: 5 };
  }));
  const panel = calculatePanelIndicators(daily, { boll: { period: 5 } });
  for (const key of ['ma5', 'panel_boll_middle']) {
    assert.deepEqual(panel.slice(4).map(bar => bar[key]), [8, null, null, null, null, 12]);
  }
  assert.equal(estimateChips(daily).status, 'unavailable');
  assert.equal(estimateChips(daily.slice(5)).status, 'ready');
});

const hsiPrices = {
  '02033': 'HSHYLV', '02053': 'HSMCHYI', '02055': 'HSSCHKY', '02222': 'HSIT',
  '02096': 'HSTECH2L', '02284': 'HSBIO2L', '02285': 'HSBIOS', '02286': 'HSB2SI', '02287': 'HSB2LT',
  '02223': 'HSITI', '02238': 'HSSEHDE', '02288': 'HSCEISC', '02289': 'HSTECHSC',
};
const regionalPrices = {
  '03101': 'HSUST', '03102': 'HSUSB', '02162': 'SCCEA',
  '02094': 'HSSSHTS', '03100': 'HSCNE', '01041': 'AHXAH',
};
for (const [id, code] of Object.entries({ ...hsiPrices, ...regionalPrices })) {
  const legacy = `HSI${id}V00.${id in regionalPrices ? 'HSID' : 'HI'}`, canonical = `${code}.HI`;
  test(`HSI ${id} routes prices, materials and previews through one verified identity`, async () => {
    const { watchlistNavigationSymbol, watchlistEditKey } = await import('../../app/research_web/ui/asset-datahub.mjs');
    const item = { asset: legacy, asset_type: 'index' };
    assert.equal(watchlistNavigationSymbol(item), canonical);
    assert.equal(watchlistEditKey(item), legacy);
    assert.equal(watchlistNavigationSymbol({ ...item, asset_type: 'stock' }), '');
    assert.equal(watchlistNavigationSymbol({ symbol: canonical, storedAssetType: 'index', storedSymbol: legacy }), canonical);
    assert.equal(buildF9ViewModel({ assetType: 'index' }, legacy).symbol, canonical);
    const calls = [];
    const bar = { asset: canonical, date: '2026-12-14', open: 100, high: 105, low: 99, close: 101, price: 101 };
    assert.deepEqual(normalizeKlineRows([
      { ...bar, asset: legacy, index_id: canonical },
      { ...bar, asset: legacy, index_id: 'HSI12033V00.HI' },
      { ...bar, asset: 'HSI22033V00.HI' }, { ...bar, asset_type: 'stock' },
    ], legacy).map(row => row.asset), [canonical]);
    const hub = createAssetDataHubController({ api: { request: async (path, { body }) => {
      const { index } = body.arguments;
      if (index) calls.push([path, index]);
      return { data_success: true, rows: index === canonical ? [bar] : [] };
    } } });
    await hub.loadPreviewKline(legacy);
    assert.equal(hub.state.previewBars.length, 1);
    await hub.loadWatchlistQuotes([legacy, canonical]);
    assert.equal(hub.state.watchlistQuotes[canonical].price, 101);
    calls.length = 0;
    await hub.activate({ asset: legacy, assetType: 'index', assetView: 'materials' });
    assert.equal(hub.state.symbol, canonical);
    assert.equal(hub.state.data.klineRows.length, 1);
    assert.equal(hub.state.data.indexMembers.length, 1);
    if (id in regionalPrices) {
      assert.equal(hub.state.data.profile.directoryLabel, `跨市场 · 价格 · ${id}.00`);
      assert.equal(hub.state.data.profile.directoryDetails.指数版本, '价格');
      assert.equal(watchlistNavigationSymbol({ ...item, asset: `HSI${id}V00.HI` }), `HSI${id}V00.HI`);
    }
    for (const tool of ['get_index_kline', 'get_index_profile', 'get_index_constituents']) {
      assert.ok(calls.some(([path]) => path.includes(tool)), tool);
    }
    assert.ok(calls.every(([, index]) => index === canonical));
  });
}

test('regional 1095-day history reports incomplete data without exposing upstream errors', async () => {
  for (const [reason, message] of [
    ['missing_required_number', '指数日线数据不完整，暂无法显示'],
    ['gjresearch_index_ambiguous', '无法核实指数身份，暂无法显示日线'],
    ['upstream_internal_detail', '指数日线读取失败，请稍后重试'],
  ]) {
    const requests = [];
    const hub = createAssetDataHubController({ api: { request: async (path, { body }) => {
      if (path.includes('get_index_quote')) return { data_success: true, rows: [{ asset: 'HSUST.HI', price: 6506.12 }] };
      if (path.includes('get_index_kline')) requests.push(body.arguments);
      return { status: 'failed', data_success: false, limitations: [reason], rows: [] };
    } } });
    await hub.activate({ asset: 'HSI03101V00.HSID', assetType: 'index' });
    assert.equal(Date.parse(requests[0].end_date) - Date.parse(requests[0].start_date), 1095 * 86400000);
    assert.equal(hub.state.data.errors.kline, message);
    assert.equal(hub.state.data.quote.price, 6506.12);
    assert.deepEqual(hub.state.data.klineRows, []);
  }
});

test('HSI F9 checks both directions, preserves edit keys and refuses ambiguous or stale removals', async () => {
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const legacy = 'HSI02033V00.HI', canonical = 'HSHYLV.HI';
  const lists = [[legacy], [canonical], [legacy, canonical], []].map((assets, i) => ({
    id: String(i), items: assets.map(asset => ({ asset, asset_type: 'index' })),
  }));
  const requests = [], messages = [];
  const route = { page: 'assets', asset: canonical, assetType: 'index' };
  const api = { watchlists: async () => ({ items: structuredClone(lists) }),
    request: async (path, options) => { if (options.method === 'DELETE') requests.push(path); } };
  const bridge = createAssetPageBridge({ api, getState: () => ({ route }), root: { querySelector: () => null },
    render() {}, safeLog() {}, notify: message => messages.push(message) });
  await bridge.loadPersonal();
  const { watchlists, onToggleWatchlist } = bridge.getF9Props();
  assert.deepEqual(watchlists.map(list => list.items.map(item => item.asset)), [[canonical], [canonical], [canonical, canonical], []]);
  const model = assetWorkspaceModel({ section: 'assets', route, assetState: { watchlistItems: lists[2].items } });
  assert.deepEqual(model.watchlistItems.map(i => [i.symbol, i.storedSymbol || i.symbol]), [[canonical, legacy], [canonical, canonical]]);
  const remove = (watchlistId, asset) => onToggleWatchlist({ watchlistId, asset, remove: true });
  assert.equal(await remove('2', canonical), false);
  assert.match(messages[0], /板块管理/);
  assert.equal(await remove('3', legacy), false);
  assert.equal(await remove('0', canonical), true);
  assert.equal(await remove('1', legacy), true);
  const prior = globalThis.__RWB_USER_ID__;
  try {
    globalThis.__RWB_USER_ID__ = 'another-account';
    assert.equal(await remove('0', canonical), false);
  } finally {
    if (prior === undefined) delete globalThis.__RWB_USER_ID__;
    else globalThis.__RWB_USER_ID__ = prior;
  }
  assert.deepEqual(requests, [`/watchlists/0/items/${legacy}`, `/watchlists/1/items/${canonical}`]);
  assert.deepEqual(bridge.state.watchlists, lists);
});

test('HSI return series and unverified prices keep their directory-only identities', async () => {
  const calls = [];
  const hub = createAssetDataHubController({ api: { request: async path => calls.push(path) } });
  for (const asset of ['HSI12033V00.HI', 'HSI22033V00.HI', 'HSI02290V00.HI', 'HSI12287V00.HI', 'HSI02096V01.HI']) {
    await hub.activate({ asset, assetType: 'index', assetView: 'materials' });
    await hub.loadPreviewKline(asset);
    await hub.loadWatchlistQuotes([asset]);
    assert.equal(hub.state.symbol, asset);
    assert.match(hub.state.data.errors.kline, /仅有指数目录/);
  }
  assert.deepEqual(calls, []);
});

function hsiHistoryFixture(asset, start, first = {}, second = {}) {
  const calls = [];
  const row = { asset, date: start, open: 100, high: 102, low: 99, close: 101 };
  const base = { source: 'ext_gjresearch', provider: 'ext_gjresearch', provider_metadata: { asset } };
  const api = { request: async (path, { body }) => {
    if (path.includes('get_index_quote')) return { ...base, rows: [{ ...row, price: 101, daily_bars: [row] }] };
    if (!path.includes('get_index_kline')) return { rows: [] };
    calls.push(body.arguments);
    if (calls.length === 1) return { ...base, status: 'failed', data_success: false, row_count: 0, rows: [],
      limitations: ['missing_required_number', 'historical_pit_not_verified'], ...first };
    return { ...base, status: 'snapshot', data_success: true, row_count: 1, rows: [row], ...second };
  } };
  return { calls, hub: createAssetDataHubController({ api }), row };
}

for (const [asset, start] of [
  ['HSSEHDE.HI', '2024-01-30'], ['HSCEISC.HI', '2026-05-18'], ['HSTECHSC.HI', '2026-05-15'],
  ['HSBIO2L.HI', '2026-04-30'], ['HSBIOS.HI', '2026-04-30'],
  ['HSB2SI.HI', '2026-04-30'], ['HSB2LT.HI', '2026-04-30'],
]) {
  test(`HSI suffix ${asset} labels partial history on F5 and F9 and stops backward paging`, async t => {
    t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-19T04:00:00Z') });
    const { calls, hub } = hsiHistoryFixture(asset, start);
    const route = { page: 'assets', asset, assetType: 'index' };
    await hub.activate(route);
    assert.equal(await hub.loadOlderKline(asset), false);
    assert.equal(calls.length, 2);
    assert.ok(calls[0].start_date < start);
    assert.equal(calls[1].start_date, start);
    assert.equal(calls[1].end_date, calls[0].end_date);
    const dh = hub.state.data;
    assert.equal(dh.klineRows.length, 1);
    assert.equal(dh.klineMeta.status, 'partial');
    assert.equal(dh.klineMeta.fullHistory, false);
    assert.equal(dh.klineMeta.loadedStartDate, start);
    const bridge = createAssetPageBridge({ api: {}, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
    bridge.assetDataHub.state.data = dh;
    bridge.configureTerminal();
    const vm = bridge.assetChart.getViewModel();
    assert.equal(vm.showHistoryStatus, true);
    assert.ok(vm.historyStatusText.includes(start));
    assert.ok(buildF9ViewModel(dh).intro.includes(start));
    const { indexAnnual } = bridge.getF9Props().snapshot;
    assert.deepEqual(indexAnnual, { weeks52: [], year: [], previousClose: null });
    await hub.activate(route, { refresh: true });
    assert.equal(calls.length, 3);
    assert.equal(calls[2].start_date, calls[0].start_date);
    assert.equal(hub.state.data.klineMeta.historyNotice, undefined);
    assert.equal(hub.state.data.klineMeta.olderUnavailable, undefined);
  });
}

test('HSI suffix rejects missing prices, mismatches and incomplete replays without quote substitution', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-19T04:00:00Z') });
  const asset = 'HSCEISC.HI', start = '2026-05-18';
  const { row } = hsiHistoryFixture(asset, start);
  for (const second of [{ data_success: false }, { status: 'partial' }, { provider: 'other' }, { row_count: 2 },
    { provider_metadata: { asset, quality_accepted: false } }, { rows: [row, row], row_count: 2 },
    ...[{ open: null }, { high: 98 }, { asset: 'HSIT.HI' }, { date: '2026-05-15' }].map(p => ({ rows: [{ ...row, ...p }] }))]) {
    const { hub } = hsiHistoryFixture(asset, start, {}, second);
    await hub.activate({ asset, assetType: 'index' });
    assert.equal(hub.state.data.klineRows.length, 0);
    assert.match(hub.state.data.errors.kline, /日线/);
    assert.ok(hub.state.data.quote);
  }
});

test('HSI suffix only narrows a matching Guojin failure inside the requested range', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-19T04:00:00Z') });
  for (const first of [{ provider: 'other' }, { limitations: ['timeout'] }, { status: 'empty' },
    { provider_metadata: { asset: 'HSIT.HI' } }, { asset: 'HSIT.HI' }, { asset: 'HSTECH2L.HI' }, { future: true }]) {
    if (first.future) t.mock.timers.setTime(Date.parse('2030-01-01T04:00:00Z'));
    const asset = first.asset || 'HSCEISC.HI';
    const { hub, calls } = hsiHistoryFixture(asset, '2026-05-18', first);
    await hub.activate({ asset, assetType: 'index' });
    assert.equal(calls[1].start_date, calls[0].start_date);
    assert.equal(hub.state.data.klineMeta.historyNotice, undefined);
  }
});

test('HSI suffix retains the last good history on failed refresh and clears stale notices after recovery', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-19T04:00:00Z') });
  const asset = 'HSCEISC.HI', start = '2026-05-18';
  const route = { page: 'assets', asset, assetType: 'index' };
  const response = {};
  const { hub, calls } = hsiHistoryFixture(asset, start, {}, response);
  const bridge = createAssetPageBridge({ api: {}, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  await hub.activate(route);
  const saved = hub.state.data.klineRows;
  Object.assign(response, { status: 'failed', data_success: false, rows: [], row_count: 0, limitations: ['missing_required_number'] });
  await hub.activate(route, { refresh: true });
  assert.equal(calls.length, 4);
  assert.equal(calls[3].start_date, start);
  assert.deepEqual(hub.state.data.klineRows, saved);
  assert.match(hub.state.data.errors.kline, /刷新失败/);
  bridge.assetDataHub.state.data = hub.state.data;
  bridge.configureTerminal();
  assert.match(bridge.assetChart.getViewModel().historyStatusText, /刷新失败.*2026-05-18/);
  assert.match(buildF9ViewModel(hub.state.data).intro, /刷新失败.*2026-05-18/);
  for (const key of Object.keys(response)) delete response[key];
  await hub.activate(route, { refresh: true });
  assert.equal(hub.state.data.klineMeta.historyNotice, undefined);
  assert.equal(hub.state.data.errors.kline, undefined);
  bridge.assetDataHub.state.data = hub.state.data;
  bridge.configureTerminal();
  assert.equal(bridge.assetChart.getViewModel().showHistoryStatus, false);
  assert.doesNotMatch(buildF9ViewModel(hub.state.data).intro, /刷新失败/);
});

test('incomplete HK index prices preserve real fields and switch mixed periods to close lines', () => {
  const asset = 'HSHYLV.HI';
  const rows = normalizeKlineRows([
    { asset, date: '2026-12-14', open: 10, high: 14, low: 9, close: 12 },
    { asset, date: '2026-12-15', open: null, high: 15, low: 9, close: 13 },
    { asset, date: '2026-12-16', open: null, high: null, low: null, close: 17, currency: 'HKD' },
  ], asset);
  assert.deepEqual(rows.map(b => [b.open, b.high, b.low, b.close]), [[10,14,9,12], [null,15,9,13], [null,null,null,17]]);
  assert.equal(rows.at(-1).currency, 'HKD');
  const route = { page: 'assets', asset, assetType: 'index' };
  const bridge = createAssetPageBridge({ api: {}, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
  const state = bridge.assetDataHub.state;
  state.data = { symbol: asset, assetType: 'index', klineRows: rows.slice(0, 1), loadedCore: true };
  bridge.configureTerminal();
  assert.equal(bridge.assetChart.getViewModel().isLineMode, false);
  state.data = { ...state.data, klineRows: rows };
  bridge.configureTerminal();
  for (const period of ['day', 'week', 'month']) {
    bridge.assetChart.actions.setPeriod(period);
    const vm = bridge.assetChart.getViewModel();
    assert.equal(vm.isLineMode, true);
    assert.match(vm.historyStatusText, /收盘线/);
    const bars = aggregateMarketBars(enrichMarketBars(rows), period);
    assert.equal(bars.at(-1).date, '2026-12-16');
    const opt = buildMarketChartOption(bars, {}, { chartMode: 'line' });
    assert.ok(opt.yAxis[0].min < 17 && opt.yAxis[0].max > 17);
    assert.equal(opt.series.find(s => s.id === 'asset-kline-price').data.at(-1)[1], 17);
  }
});


test('published biotech index keeps pre-launch closes with a retrospective notice and no suffix retry', async () => {
  const asset = 'HSBIO2L.HI';
  const rows = [{ asset, date: '2026-04-29', close: 19875.71, currency: 'HKD' }];
  const { calls, hub } = hsiHistoryFixture(asset, '2026-04-30', {
    status: 'partial', data_success: true, row_count: 1, rows, limitations: ['index_incomplete_ohlc'],
  });
  await hub.activate({ asset, assetType: 'index' });
  assert.equal(calls.length, 1);
  assert.equal(hub.state.data.klineRows[0].close, 19875.71);
  assert.match(hub.state.data.klineMeta.historyNotice, /2026-04-30 发布前为回溯数据/);
});

test('strict rejected HK snapshot can only display a verified complete close series', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-19T04:00:00Z') });
  const asset = 'HSUST.HI';
  const row = { asset, INDEX_CODE: 'hiHSUST', date: '2026-12-17', trade_date: '2026-12-17',
    close: 12, price: 12, currency: 'HKD', CURRENCY_CODE: 'HKD', high: null, low: null, open: null };
  const raw = { provider: 'ext_gjresearch', source: 'ext_gjresearch', data_success: false, status: 'partial',
    provider_metadata: { asset, source_symbol: row.INDEX_CODE, quality_accepted: false },
    missing: ['open', 'high', 'low'], manifest: { pagination_complete: true },
    limitations: ['historical_pit_not_verified', 'index_incomplete_ohlc', 'index_volume_amount_units_unverified'],
    row_count: 1, rows: [row] };
  const quote = { ...raw, limitations: [...raw.limitations, 'daily_close_not_realtime'],
    rows: [{ ...row, realtime: false, quote_trade_date: row.date }] };
  async function load(patch, snapshot = { rows: [] }) {
    const hub = createAssetDataHubController({ api: { request: async path => path.includes('get_index_kline') ? { ...raw, ...patch } : snapshot } });
    await hub.activate({ asset, assetType: 'index' });
    return hub.state.data;
  }
  const accepted = await load({});
  assert.equal(accepted.klineRows.length, 1);
  assert.equal(accepted.klineMeta.status, 'partial');
  assert.equal(accepted.klineMeta.quality_accepted, false);
  assert.match(accepted.klineMeta.historyNotice, /收盘线/);
  const live = await load({ rows: [] }, quote);
  assert.equal(live.quote?.price, 12);
  assert.equal(live.quoteMeta.quality_accepted, false);
  assert.equal(live.quoteMeta.data_success, false);
  const fallback = await load({ rows: [{ ...row, pre_close: 13, change: -1, change_pct: -7.69 }] });
  assert.equal(fallback.quote.change_pct, -7.69);
  assert.equal(fallback.quote.change, -1);
  for (const patch of [{ missing: ['open', 'open', 'open'] }, { status: 'failed' }, { row_count: 2 }, { source: 'other' }, { manifest: { pagination_complete: false } },
    { limitations: [] }, { limitations: [...raw.limitations, 'vendor_permission_denied'] }, { missing: ['close'] },
    { rows: [row, row], row_count: 2 }, ...[{ close: null }, { close: -1 }, { date: '2027-01-01' },
      { INDEX_CODE: 'hiHSUSTN' }, { asset: 'HSUSTN.HI' }, { high: 'bad' }].map(bad => ({ rows: [{ ...row, ...bad }] }))]) {
    const rejected = await load(patch, { ...quote, ...patch });
    assert.equal(rejected.quote?.price, undefined);
    assert.equal(rejected.klineRows.length, 0);
    assert.doesNotMatch(rejected.errors.kline, /historical_pit_not_verified/);
  }
});

test('HK index daily readout uses published deltas while weeks and months compare period closes', () => {
  const asset = 'HSUST.HI';
  const bars = normalizeKlineRows([
    { asset, date: '2026-11-30', close: 6000 },
    { asset, date: '2026-12-11', close: 6400 },
    { asset, date: '2026-12-17', close: 6509.01 },
    { asset, date: '2026-12-18', close: 6506.12, pre_close: 6393.83, change: 112.29, change_pct: 1.7562 },
  ], asset);
  const meta = { frequency: 'daily', chartMode: 'line', assetType: 'index' };
  const chart = createAssetChartController();
  for (const [period, label, expected] of [['day', '日涨跌', '+1.76%（+112.29）'],
    ['week', '周涨跌', '+1.66%（+106.12）'], ['month', '月涨跌', '+8.44%（+506.12）']]) {
    chart.configure(bars, asset, { ...meta, activePeriod: period });
    const item = chart.getViewModel().readout.items.find(i => i.label === label);
    assert.equal(item?.value, expected);
    const html = renderMarketTerminal(bars, { period }, meta);
    assert.ok(html.includes(label) && html.includes(expected));
  }
  assert.equal(bars[2].close, 6509.01);
});

test('expired Guojin index requires a verified past date and keeps its last trading day', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-19T04:00:00Z') });
  const { overseasQuoteInfo } = await import('../../app/research_web/ui/asset-format.mjs');
  for (const [code, price] of [['HSSCYCI', 4456.98], ['HSSCVCI', 4606.38]]) {
    const asset = `${code}.HI`;
    const provider = 'ext_gjresearch';
    const item = { asset, name: '国金指数样本', code, market: 'HK', asset_type: 'index', provider, provider_code: `hi${code}`,
      listed_date: '20210920', expire_date: '20260814', directory_only: true };
    const profile = { asset, INDEX_CODE: `hi${code}`, SYMBOL_CODE: code, EXPIRE_DATE: '20260814' };
    let directory = item;
    let basic = profile;
    const hub = createAssetDataHubController({ api: {
      searchAssets: async () => ({ items: [directory] }),
      request: async path => ({ provider, rows: path.includes('get_index_kline')
        ? [{ asset, date: '2026-08-14', open: price, high: price, low: price, close: price, currency: 'CNY' }]
        : path.includes('get_index_profile') ? [basic] : [] }),
    } });
    async function load(assetView = 'overview') {
      await hub.activate({ asset, assetType: 'index', assetView }, { refresh: true });
      return overseasQuoteInfo(hub.state.data);
    }
    assert.equal((await load()).status, '已停编 2026-08-14');
    assert.equal(hub.state.data.quote.price, price);
    assert.equal(hub.state.data.quote.date, '2026-08-14');
    assert.doesNotMatch(JSON.stringify(buildF9ViewModel(hub.state.data, asset).keyStats), /今开|昨收|最新点位/);
    for (const patch of [{ expire_date: '' }, { expire_date: '20260229' }, { expire_date: '20261220' },
      { expire_date: '20201231' }, { provider: 'other' }, { provider_code: 'hiOTHER' }]) {
      directory = { ...item, ...patch };
      assert.equal((await load()).retired, false, JSON.stringify(patch));
    }
    directory = { ...item, expire_date: '' };
    assert.equal((await load('materials')).status, '已停编 2026-08-14');
    basic = { ...profile, INDEX_CODE: 'hiOTHER' };
    assert.equal((await load('materials')).retired, false);
  }
});

test('HK retirement refresh merges only current matching evidence in either response order', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2026-12-19T04:00:00Z') });
  const { overseasQuoteInfo } = await import('../../app/research_web/ui/asset-format.mjs');
  const asset = 'HSSCYCI.HI';
  const provider = 'ext_gjresearch';
  const item = { asset, name: '国金指数样本', asset_type: 'index', provider, provider_code: 'hiHSSCYCI', code: 'HSSCYCI', expire_date: '' };
  const profile = { asset, INDEX_CODE: 'hiHSSCYCI', SYMBOL_CODE: 'HSSCYCI', EXPIRE_DATE: '20260814', COMP_NAME: '正确' };
  for (const directoryLast of [false, true]) {
    let items = [item];
    let basic = profile;
    const hub = createAssetDataHubController({ api: {
      searchAssets: async () => {
        if (directoryLast) await new Promise(resolve => setImmediate(resolve));
        return { items };
      },
      request: async path => ({ provider, rows: path.includes('get_index_kline')
        ? [{ asset, date: '2026-08-13', open: 10, high: 10, low: 10, close: 10, currency: 'CNY' }]
        : path.includes('get_index_profile') ? [basic] : [] }),
    } });
    async function load() {
      await hub.activate({ asset, assetType: 'index', assetView: 'materials' }, { refresh: true });
      return overseasQuoteInfo(hub.state.data);
    }
    assert.equal((await load()).status, '已停编 2026-08-14');
    items = [];
    basic = { ...profile, EXPIRE_DATE: '' };
    assert.equal((await load()).retired, false);
    for (const patch of [{ INDEX_CODE: 'hiOTHER' }, { SYMBOL_CODE: 'OTHER' }, { asset: 'OTHER.HI' }]) {
      basic = { ...profile, ...patch, COMP_NAME: 'WRONG' };
      assert.equal((await load()).retired, false);
      assert.equal(hub.state.data.profile?.COMP_NAME, undefined);
    }
    items = [{ ...item, expire_date: '20260813' }];
    basic = profile;
    assert.equal((await load()).status, '已停编 日期待核');
    basic = { ...profile, EXPIRE_DATE: '' };
    assert.equal((await load()).status, '已停编 2026-08-13');
  }
});
