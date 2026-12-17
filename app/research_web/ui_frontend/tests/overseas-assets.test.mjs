import test from 'node:test';
import assert from 'node:assert/strict';
import { canonicalSymbol, isStockCode, marketLabel, overseasIndices, rankCandidates } from '../src/asset-candidates.ts';
import {
  createAssetDataHubController, detectAssetType, isCnEquitySymbol, isSupportedAssetSymbol,
  normalizeAssetSymbol, searchMultiAssetCatalog,
} from '../../ui/asset-datahub.mjs';

test('search, route and watchlist agree on canonical HK, US and CN equity identifiers', () => {
  for (const [query, id] of [['９９８８', '09988.HK'], ['700.hk', '00700.HK'], ['baba.us', 'BABA.US'],
    ['BRK.B.US', 'BRK.B.US'], ['A123.US', 'A123.US'], ['600519.SH', '600519.SH']]) {
    assert.equal(canonicalSymbol(query), id);
    assert.equal(normalizeAssetSymbol(query), id);
    assert.equal(detectAssetType(id), 'stock');
    assert.ok(isStockCode(id) && isSupportedAssetSymbol(id));
    assert.equal(isCnEquitySymbol(id), id.endsWith('.SH'));
  }
  for (const code of ['00000.HK', '123456.HK', 'BABA', 'A..B.US', 'BAD/ID.US', 'AAPL.UK']) {
    assert.equal(isStockCode(code), false);
    assert.equal(isSupportedAssetSymbol(code), false);
  }
});

test('shared results preserve both listings and exact matches before limiting', () => {
  const hk = { asset: '9988.hk', name: '阿里巴巴-W', asset_type: 'stock', exchange: 'HKEX' };
  const us = { asset: 'BABA.US', name: '阿里巴巴', asset_type: 'stock', exchange: 'NYSE' };
  for (const key of ['阿里巴巴', 'albb']) {
    const hits = rankCandidates(key, [hk, us, { ...hk, asset: '09988.HK' }], 8);
    assert.deepEqual(hits.map(marketLabel).sort(), ['港股', '美股']);
    assert.deepEqual(hits.map((hit) => hit.asset).sort(), ['09988.HK', 'BABA.US']);
  }
  for (const key of ['9988', '09988.HK', '阿里巴巴-W']) assert.equal(rankCandidates(key, [us, hk], 1)[0].asset, '09988.HK');
  for (const key of ['baba', 'BABA.US']) assert.equal(rankCandidates(key, [hk, us], 1)[0].asset, 'BABA.US');
  assert.deepEqual(rankCandidates('bad', [{ asset: 'bad', name: 'bad' }], 8), []);
});

test('IXIC maps to NASDAQ, NDX remains a distinct index across search surfaces', () => {
  for (const [q, id] of [['IXIC', 'NASDAQ'], ['NDX', 'NDX'], ['纳斯达克 100', 'NDX'], ['纳斯达克综合', 'NASDAQ'],
    ['标普 500', 'SP500'], ['道琼斯工业平均指数', 'DJI'], ['HSI', 'HSI'], ['HSTECH', 'HSTECH'], ['HSCEI', 'HSCEI']]) {
    assert.equal(searchMultiAssetCatalog(q)[0].asset, id);
    assert.equal(overseasIndices(q)[0].asset, id);
    assert.equal(detectAssetType(id), 'index');
    assert.ok(isSupportedAssetSymbol(id));
  }
  assert.equal(normalizeAssetSymbol('us.IXIC'), 'NASDAQ');
  assert.deepEqual(searchMultiAssetCatalog('NDX').map((item) => item.asset), ['NDX']);
});

function fixture(onRequest) {
  const calls = [];
  const controller = createAssetDataHubController({ api: {
    async request(path, { body }) {
      const tool = path.split('/')[3];
      const args = body.arguments;
      calls.push({ tool, ...args });
      await onRequest?.(args);
      return { data_success: true, status: 'complete', provider: 'fixture', rows: tool === 'get_stock_financials'
        ? [{ asset: args.asset, revenue: 100 }]
        : [{ date: '2026-12-11', close: 12 }, { date: '2026-12-14', currency: args.asset === '09988.HK' ? 'HKD' : null, close: args.asset === '09988.HK' ? 13 : 14 }] };
    },
  } });
  return { controller, calls };
}

test('overseas daily bars, income and watchlist quotes never invoke domestic fallback or intraday', async () => {
  const { controller, calls } = fixture();
  for (const asset of ['09988.HK', 'BABA.US']) {
    const snapshot = await controller.activate({ asset });
    assert.equal(snapshot.financials[0].asset, asset);
    assert.equal(snapshot.quote.date, '2026-12-14');
    assert.equal(snapshot.klineAdjustment, 'none');
    assert.equal(await controller.switchPeriod(asset, '5m'), false);
    assert.equal(await controller.switchKlineAdjustment(asset, 'qfq'), false);
    await controller.loadPreviewKline(asset);
  }
  await controller.loadWatchlistQuotes(['9988', 'BABA.US', 'AAPL.US']);
  const quotes = controller.state.watchlistQuotes;
  assert.equal(quotes['09988.HK'].currency, 'HKD');
  assert.equal(quotes['BABA.US'].currency, null);
  assert.equal(quotes['AAPL.US'].asset, 'AAPL.US');
  assert.notEqual(quotes['09988.HK'].price, quotes['BABA.US'].price);
  assert.ok(calls.every((call) => call.tool === 'get_stock_financials' ? call.dataset === 'income_statement'
    : call.tool === 'get_stock_kline' && call.view === 'history' && call.adjustment === 'none'));
});

test('late responses cannot replace cached or invalid selections', async () => {
  const pending = Promise.withResolvers();
  const { controller } = fixture((args) => args.asset === 'AAPL.US' ? pending.promise : undefined);
  await controller.activate({ asset: 'BABA.US' });
  const slow = controller.activate({ asset: 'AAPL.US' });
  await controller.activate({ asset: 'BABA.US' });
  pending.resolve();
  await slow;
  assert.equal(controller.state.data.symbol, 'BABA.US');
  await controller.activate({ asset: 'AAPL.UK' });
  assert.equal(controller.state.data.symbol, 'AAPL.UK');
  assert.match(controller.state.error, /不支持/);
});

test('NDX remains empty when only IXIC data is available', async () => {
  const controller = createAssetDataHubController({ api: {
    async request() {
      return { data_success: true, status: 'complete', rows: [
        { index_id: 'NASDAQ', code: 'us.IXIC', date: '2026-12-14', price: 120, close: 120 },
      ] };
    },
  } });
  const snapshot = await controller.activate({ asset: 'NDX' });
  assert.equal(snapshot.quote.name, '纳斯达克100指数');
  assert.equal(snapshot.quote.price, undefined);
  assert.equal(snapshot.klineRows.length, 0);
  assert.ok(snapshot.errors.kline);
  await controller.loadWatchlistQuotes(['NDX', 'IXIC']);
  assert.equal(controller.state.watchlistQuotes.NDX, undefined);
  assert.equal(controller.state.watchlistQuotes.NASDAQ.price, 120);
});

test('empty daily history leaves independent financial data and directory identity intact', async () => {
  const controller = createAssetDataHubController({ api: {
    async searchAssets() {
      return { items: [{ asset: 'BABA.US', asset_type: 'stock', name: '阿里巴巴' },
        { asset: '09988.HK', asset_type: 'stock', name: '阿里巴巴-W' }] };
    },
    async request(path) {
      return { data_success: true, status: 'complete', rows: path.includes('financials') ? [{ revenue: 9 }] : [] };
    },
  } });
  const snapshot = await controller.activate({ asset: '09988.HK' });
  assert.equal(snapshot.profile.SECURITY_NAME_ABBR, '阿里巴巴-W');
  assert.ok(snapshot.errors.kline);
  assert.equal(snapshot.financials[0].revenue, 9);
  assert.equal(snapshot.quote, null);
});

test('HK index retains its directory name across daily quotes and F9 profile loads', async () => {
  const controller = createAssetDataHubController({ api: {
    async searchAssets() {
      return { items: [{ asset: 'HSCI.HI', asset_type: 'index', name: '恒生综合指数', official_code: '00011.00' }] };
    },
    async request(path) {
      const row = path.includes('constituents') ? { asset: '00700.HK' }
        : { asset: 'HSCI.HI', name: 'HSCI.HI', date: '2026-12-16', close: 100, price: 100 };
      return { data_success: true, status: 'complete', rows: [row] };
    },
  } });
  const data = await controller.activate({ asset: 'HSCI.HI', asset_type: 'index' });
  assert.equal(data.quote.name, '恒生综合指数');
  await controller.loadTopic('materials');
  assert.equal(controller.state.data.profile.official_code, '00011.00');
  assert.equal(controller.state.data.indexMembers[0].asset, '00700.HK');
});

test('F9 reads each annual and quarterly dataset on demand and isolates filings by listing', async () => {
  const { controller, calls } = fixture();
  await controller.activate({ asset: 'BABA.US' });
  for (const dataset of ['income_statement', 'balance_sheet', 'cash_flow', 'indicators']) {
    for (const period of ['annual', 'quarter']) {
      const key = `statement:${dataset}:${period}`;
      await controller.loadTopic(key);
      assert.equal(calls.at(-1).period, period);
      assert.equal(calls.at(-1).dataset, dataset);
      assert.equal(controller.state.data.statements[key].rows[0].asset, 'BABA.US');
    }
  }
  await controller.activate({ asset: '09988.HK' });
  assert.equal(controller.state.data.statements, undefined);
});

test('F9 paginates current members without substituting an incomplete first page', async () => {
  const controller = createAssetDataHubController({ api: {
    async request(path, { body }) {
      const count = path.includes('constituents') ? (body.arguments.page === 2 ? 82 : 500) : 0;
      return { data_success: true, rows: Array.from({ length: count }, (_, i) => ({ source_asset: `${body.arguments.page}-${i}` })) };
    },
  } });
  await controller.activate({ asset: 'HSCI.HI', asset_type: 'index' });
  await controller.loadTopic('materials');
  assert.equal(controller.state.data.indexMembers.length, 582);
});

test('F9 respects an exact full final page and preserves partial data on repeated pages', async () => {
  for (const complete of [true, false]) {
    const pages = [];
    const controller = createAssetDataHubController({ api: {
      async request(path, { body }) {
        if (!path.includes('constituents')) return { rows: [] };
        pages.push(body.arguments.page);
        return { pagination_complete: complete, rows: Array.from({ length: 500 }, (_, i) => ({ source_asset: String(i) })) };
      },
    } });
    await controller.activate({ asset: 'HSCI.HI', asset_type: 'index' });
    await controller.loadTopic('materials');
    assert.deepEqual(pages, complete ? [1] : [1, 2]);
    assert.equal(controller.state.data.indexMembers.length, 500);
    assert.equal(Boolean(controller.state.data.errors.indexMembers), !complete);
  }
});
