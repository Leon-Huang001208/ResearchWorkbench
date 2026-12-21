import test from 'node:test';
import assert from 'node:assert/strict';

import {
  MARKET_HUB_VIEWS,
  buildMarketRecapPrompt,
  computeMarketBreadth,
  createMarketHubAdapter,
  createMarketHubController,
  isMarketTradingSession,
  isPreOpenFlows,
  isPreOpenQuotes,
  normalizeLimitUpRows,
  resolveHubView,
} from '../../app/research_web/ui/market-hub.mjs';

test('resolveHubView maps canonical 3 market views + migrated macro/cockpit and falls back retired/legacy views to dashboard', () => {
  assert.equal(MARKET_HUB_VIEWS.length, 3);
  assert.equal(resolveHubView('dashboard'), 'dashboard');
  assert.equal(resolveHubView('ranking'), 'ranking');
  assert.equal(resolveHubView('sectors'), 'sectors');
  assert.equal(resolveHubView('macro'), 'macro');
  assert.equal(resolveHubView('cockpit'), 'cockpit');
  assert.equal(resolveHubView('calendar'), 'dashboard');
  assert.equal(resolveHubView('overview'), 'dashboard');
  assert.equal(resolveHubView('quotes'), 'dashboard');
  assert.equal(resolveHubView('workbench'), 'dashboard');
});

test('normalizeLimitUpRows parses EastMoney scaled price, streaks, seal time, and sorts by streak', () => {
  const rows = normalizeLimitUpRows([
    { c: '000721', m: 0, n: '西安饮食', p: 7550, zdp: 10.06, amount: 92893599, ltsz: 3.8e9, hs: 2.4, lbc: 3, fbt: 92500, lbt: 92500, fund: 106048900, zbc: 0, hybk: '酒店餐饮', zttj: { days: 6, ct: 4 } },
    { c: '000521', m: 0, n: '长虹美菱', p: 6680, zdp: 10.05, amount: 2.03e9, ltsz: 5.8e9, hs: 35.15, lbc: 4, fbt: 92500, lbt: 142906, fund: 41359453, zbc: 5, hybk: '白色家电', zttj: { days: 4, ct: 4 } },
  ]);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].symbol, '000521.SZ');
  assert.equal(rows[0].price, 6.68);
  assert.equal(rows[0].streak, 4);
  assert.equal(rows[0].firstSeal, '09:25');
  assert.equal(rows[1].symbol, '000721.SZ');
  assert.equal(rows[1].streakDesc, '6天4板');
  assert.equal(rows[1].isOneWord, true);
  assert.equal(rows[0].isOneWord, false);
  assert.ok(rows[1].sealRatioPct > 2.7 && rows[1].sealRatioPct < 2.8);
});

test('isMarketTradingSession and buildMarketRecapPrompt work accurately', () => {
  assert.equal(isMarketTradingSession(new Date('2026-12-09T02:00:00Z')), true);
  assert.equal(isMarketTradingSession(new Date('2026-12-09T04:00:00Z')), false);
  assert.equal(isMarketTradingSession(new Date('2026-12-12T02:00:00Z')), false);

  const prompt = buildMarketRecapPrompt(
    {
      globalIndices: [{ name: '上证综指', code: '000001.SH', price: 3635.07, change_pct: -0.12 }],
      industryFlows: [{ name: '半导体', change_pct: 2.45, main_net: 18.5e8 }],
      limitUpRows: [{ name: '长虹美菱', symbol: '000521.SZ', streak: 4, industry: '白色家电', sealFund: 4.1e7 }],
      macroSixCycle: [{ stage: 6, stage_name: '货币扩张', recommend_assets: '红利、债券', money_dr007_smoothed: 1.34 }],
    },
    { totalValid: 5487, up: 1024, down: 4463, flat: 0, limitUp: 53, limitDown: 20, totalAmount: 1.43e12, medianPct: -1.41 },
  );
  assert.match(prompt, /上证综指/);
  assert.match(prompt, /半导体/);
  assert.match(prompt, /长虹美菱/);
  assert.match(prompt, /货币扩张/);
});

test('computeMarketBreadth computes up/down/flat, median return, total amount, histogram, and movers', () => {
  const quotes = [
    { asset: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.1, amount: 5e9 },
    { asset: '000858.SZ', name: '五粮液', price: 77, change_pct: 0.5, amount: 2e9 },
    { asset: '000001.SZ', name: '平安银行', price: 10.2, change_pct: -1.4, amount: 1e9 },
    { asset: '000521.SZ', name: '长虹美菱', price: 6.68, change_pct: 10.05, amount: 2e9 },
    { asset: '300001.SZ', name: '停牌测试', price: 20, change_pct: 0, amount: 0, trade_status: 'suspended' },
  ];
  const breadth = computeMarketBreadth(quotes, [{ symbol: '000521.SZ' }]);
  assert.equal(breadth.up, 3);
  assert.equal(breadth.down, 1);
  assert.equal(breadth.totalValid, 4);
  assert.equal(breadth.limitUp, 1);
  assert.equal(breadth.totalAmount, 1e10);
  assert.equal(breadth.gainers[0].symbol, '000521.SZ');
  assert.equal(breadth.losers[0].symbol, '000001.SZ');
});

test('createMarketHubController loads all views and handles React callback actions cleanly', async () => {
  const api = {
    async request(path, { body } = {}) {
      const m = String(path).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      const args = body?.arguments || {};
      if (tool === 'get_index_quote') {
        return {
          data_success: true,
          rows: [
            { index_id: 'SSE', name: '上证综指', market: 'CN', code: '000001.SH', price: 3635.07, change: -4.52, change_pct: -0.12, daily_bars: [{ date: '2026-12-08', close: 3639.59 }, { date: '2026-12-09', close: 3635.07 }] },
            { index_id: 'HSI', name: '恒生指数', market: 'HK', code: 'HSI', price: 22443.29, change: -109.49, change_pct: -0.49, daily_bars: [{ date: '2026-12-08', close: 22552.78 }, { date: '2026-12-09', close: 22443.29 }] },
          ],
        };
      }
      if (tool === 'get_index_kline') return { data_success: true, rows: [{ 时间: '2026-12-01', close: 3000 }, { 时间: '2026-12-09', close: 3090 }] };
      if (tool === 'get_fund_quote') return { data_success: true, rows: [{ date: '2026-12-09', unit_nav: 8.12, daily_change_pct: 0.85 }] };
      if (tool === 'get_stock_kline') return { data_success: true, rows: [{ date: '2026-11-01', close: 72.0 }, { date: '2026-12-08', close: 77.0 }] };
      if (tool === 'get_stock_quote') {
        return {
          data_success: true,
          rows: [
            { asset: '000858.SZ', code: '000858', exchange: 'SZSE', name: '五粮液', price: 77.0, change_pct: 0.54, amount: 2.17e9 },
            { asset: '000521.SZ', code: '000521', exchange: 'SZSE', name: '长虹美菱', price: 6.68, change_pct: 10.05, amount: 2.03e9 },
          ],
        };
      }
      if (tool === 'get_stock_board') {
        return { data_success: true, rows: [{ c: '000521', m: 0, n: '长虹美菱', p: 6680, zdp: 10.05, amount: 2.03e9, ltsz: 5.8e9, hs: 35.1, lbc: 4, fbt: 92500, lbt: 142906, fund: 41359453, zbc: 2, hybk: '白色家电' }] };
      }
      if (tool === 'get_index_profile') {
        if (args.dataset === 'members') return { data_success: true, rows: [{ code: '000858', market: 0, name: '五粮液' }] };
        return { data_success: true, rows: [{ board_id: 'BK0420', name: '半导体', change_pct: 2.45, main_net: 18.5e8 }] };
      }
      if (tool === 'get_economic_calendar') {
        return { data_success: true, rows: [{ title: 'FOMC meeting', occurrence_start: '2026-12-16', markets: ['US', 'CN'] }] };
      }
      if (tool === 'get_macro_allocation_signals') {
        return { data_success: true, rows: [{ date: '20261204', stage: 6, stage_name: '货币扩张', total: -0.4, china_cds: 33.82 }] };
      }
      return { data_success: true, rows: [] };
    },
  };

  let recapCaptured = '';
  let starCaptured = null;
  const hub = createMarketHubController({
    api,
    getWatchlistSymbols: () => new Set(['000858.SZ']),
    onToggleWatchlist: (item) => { starCaptured = item; },
    onOpenRecap: (prompt) => { recapCaptured = prompt; },
  });

  await hub.activate({ marketView: 'dashboard' });
  assert.equal(hub.state.globalIndices.length, 2);
  assert.equal(hub.state.allQuotes.length, 2);
  assert.equal(hub.state.industryFlows.length, 1);
  assert.equal(hub.state.limitUpRows.length, 1);
  assert.equal(hub.state.upcomingEvents.length, 1);

  hub.openRecap();
  assert.match(recapCaptured, /上证综指/);

  hub.toggleWatchlist('000521.SZ', '长虹美菱');
  assert.equal(starCaptured?.symbol, '000521.SZ');

  await hub.openPreview('000858.SZ', '五粮液', [
    { symbol: '000858.SZ', name: '五粮液' },
    { symbol: '000521.SZ', name: '长虹美菱' },
  ]);
  assert.equal(hub.state.previewSymbol, '000858.SZ');
  hub.setPreviewTab('kline');
  assert.equal(hub.state.previewTab, 'kline');
  hub.stepPreview(1);
  assert.equal(hub.state.previewSymbol, '000521.SZ');
  hub.closePreview();
  assert.equal(hub.state.previewSymbol, '');

  await hub.activate({ marketView: 'sectors', marketBoardId: 'BK0420' });
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(hub.state.selectedBoardId, 'BK0420');
  assert.equal(hub.state.boardMembersById.BK0420.length, 1);
  hub.selectSectorKind('concept');
  assert.equal(hub.state.sectorKind, 'concept');
  hub.selectSectorPeriod('5d');
  assert.equal(hub.state.sectorPeriod, '5d');
  hub.closeBoard();
  assert.equal(hub.state.selectedBoardId, '');

  await hub.activate({ marketView: 'macro' });
  assert.equal(hub.state.macroSixCycle.length, 1);
  assert.equal(hub.state.macroUsdLiquidity.length, 1);
  hub.cancel();
});

test('createMarketHubAdapter builds complete React model with callbacks and retires legacy calendar view', () => {
  const opened = [];
  const adapter = createMarketHubAdapter({
    onOpenDetail: symbol => opened.push(symbol),
    api: { request: async () => ({ data_success: true, rows: [] }) },
    getState: () => ({ route: { page: 'market', marketView: 'cockpit' }, watchlists: [] }),
    render: () => {},
    getToastController: () => ({ show: () => {} }),
    safeLog: () => {},
    dispatchHarnessOpen: () => {},
  });
  const model = adapter.buildModel({ marketView: 'cockpit' });
  assert.equal(model.activeView, 'cockpit');
  assert.equal('calendarHtml' in model, false);
  assert.equal(typeof model.onOpenPreview, 'function');
  assert.equal(typeof model.onClosePreview, 'function');
  model.onOpenDetail('600519.SH');
  assert.deepEqual(opened, ['600519.SH']);
  const retiredCalendarModel = adapter.buildModel({ marketView: 'calendar' });
  assert.equal(retiredCalendarModel.activeView, 'dashboard');
  const legacyModel = adapter.buildModel({ marketView: 'quotes' });
  assert.equal(legacyModel.activeView, 'dashboard');
  assert.equal(legacyModel.legacyQuotesBanner, true);
});

test('quick preview drawer sends adjustment=qfq for SH/SZ kline and skips unsupported BJ kline calls', async () => {
  const klineCalls = [];
  const hub = createMarketHubController({
    api: {
      async request(path, { body } = {}) {
        const m = String(path).match(/\/data\/tools\/([^/]+)\/execute/);
        const tool = m ? decodeURIComponent(m[1]) : '';
        const args = body?.arguments || {};
        if (tool === 'get_stock_kline') {
          klineCalls.push(args);
          return { data_success: true, rows: [{ date: '2026-12-08', close: 10 }, { date: '2026-12-09', close: 11 }] };
        }
        return { data_success: true, rows: [] };
      },
    },
  });
  hub.state.previewTab = 'kline';
  await hub.openPreview('920670.BJ', '数字人');
  assert.equal(klineCalls.length, 0);

  await hub.openPreview('688203.SH', '海正生材');
  assert.equal(klineCalls.length, 1);
  assert.equal(klineCalls[0].adjustment, 'qfq');
  assert.equal(klineCalls[0].adjust, undefined);
  hub.cancel();
});

test('pre-open cleared quotes and sector flows are detected and fall back to previous session / 5d gracefully', async () => {
  const preOpenQuotes = [
    { asset: '600000.SH', name: '浦发银行', price: null, change_pct: 0, amount: 0, trade_status: 'normal' },
    { asset: '600016.SH', name: '民生银行', price: null, change_pct: 0, amount: 0, trade_status: 'normal' },
  ];
  assert.equal(isPreOpenQuotes(preOpenQuotes), true);
  assert.equal(
    isPreOpenQuotes([{ asset: '600000.SH', price: 10.28, change_pct: 0.1, amount: 0, trade_status: 'normal' }]),
    true,
  );
  assert.equal(
    isPreOpenQuotes([{ asset: '600000.SH', price: 10.28, change_pct: 0.1, amount: 5.2e7, trade_status: 'normal' }]),
    false,
  );
  const b = computeMarketBreadth(preOpenQuotes, []);
  assert.equal(b.totalValid, 0);
  assert.equal(b.flat, 0);

  const preOpenFlows = [{ board_id: 'BK0420', name: '航空机场', change_pct: 0, main_net: null }];
  assert.equal(isPreOpenFlows(preOpenFlows), true);
  assert.equal(isPreOpenFlows([{ board_id: 'BK0420', name: '航空机场', change_pct: 2.1, main_net: 1.5e8 }]), false);

  const calls = [];
  const hub = createMarketHubController({
    api: {
      async request(path, { body } = {}) {
        const m = String(path).match(/\/data\/tools\/([^/]+)\/execute/);
        const tool = m ? decodeURIComponent(m[1]) : '';
        const args = body?.arguments || {};
        calls.push({ tool, args });
        if (tool === 'get_stock_quote' && args.exchange === 'ALL') {
          return {
            data_success: true,
            as_of: '2026-12-10T15:00:00+08:00',
            provider_metadata: { previous_session_fallback: true, fallback_trade_date: '2026-12-10' },
            rows: [{ asset: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 1.8, amount: 4.5e9, trade_status: 'normal' }],
          };
        }
        if (tool === 'get_index_profile' && args.dataset === 'flows' && args.period === 'today') {
          return { data_success: true, as_of: '2026-12-11T09:13:00+08:00', rows: preOpenFlows };
        }
        if (tool === 'get_index_profile' && args.dataset === 'flows' && args.period === '5d') {
          return {
            data_success: true,
            as_of: '2026-12-11T09:13:00+08:00',
            rows: [{ board_id: 'BK0420', name: '航空机场', change_pct: 2.76, main_net: 24016693 }],
          };
        }
        return { data_success: true, rows: [] };
      },
    },
  });
  await hub.activate({ marketView: 'dashboard' });
  assert.equal(hub.state.quotesPreviousSession, true);
  assert.equal(hub.state.quotesTradeDate, '2026-12-10');
  assert.equal(hub.state.allQuotes.length, 1);
  assert.equal(hub.state.flowsPreviousSession, true);
  assert.equal(hub.state.flowsFallbackPeriod, '5d');
  assert.equal(hub.state.industryFlows.length, 1);
  assert.equal(hub.state.industryFlows[0].main_net, 24016693);
  hub.cancel();
});

function marketStars(t, groups) {
  const writes = [], messages = [];
  const api = {
    watchlists: async () => ({ items: groups.map((assets, i) => ({
      id: `group/${i}`, items: assets.map(asset => ({ asset, asset_type: 'stock' })),
    })) }),
    request: async (...args) => writes.push(args),
    addWatchlistItem: async (...args) => writes.push(args),
  };
  const adapter = createMarketHubAdapter({ api, getState: () => ({ route: { page: 'market' } }),
    render() {}, getToastController: () => ({ show: message => messages.push(message) }) });
  adapter.state.loaded.dashboard = true;
  t.after(() => adapter.cancel());
  return { adapter, api, writes, messages };
}

test('market stars read asset, delete the saved key once and add canonical stock', async t => {
  const { adapter, writes } = marketStars(t, [['700.HK']]);
  await adapter.activate();
  const model = adapter.buildModel();
  assert.ok(model.watchedSet.has('00700.HK'));
  await Promise.all([model.onToggleWatchlist('00700.HK'), model.onToggleWatchlist('00700.HK')]);
  assert.equal(adapter.buildModel().watchedSet.has('00700.HK'), false);
  await model.onToggleWatchlist('9988.HK', '阿里巴巴');
  assert.deepEqual(writes, [
    ['/watchlists/group%2F0/items/700.HK', { method: 'DELETE', userAction: true }],
    ['group/0', { asset: '09988.HK', name: '阿里巴巴', asset_type: 'stock' }],
  ]);
  assert.ok(adapter.buildModel().watchedSet.has('09988.HK'));
});

test('market stars leave duplicate aliases and secondary groups to the manager', async t => {
  const { adapter, writes, messages } = marketStars(t, [['700.HK', '00700.HK', '999'], ['9988.HK']]);
  await adapter.activate();
  for (const symbol of ['00700.HK', '09988.HK', '00999.HK']) {
    assert.ok(adapter.buildModel().watchedSet.has(symbol));
    await adapter.buildModel().onToggleWatchlist(symbol);
    assert.match(messages.at(-1), /板块管理/);
  }
  assert.deepEqual(writes, []);
});

test('market stars reject failed reads, changed selections and stale account responses', async t => {
  const groups = [[]];
  const { adapter, api, writes, messages } = marketStars(t, groups);
  await adapter.activate();
  groups[0].push('700.HK');
  await adapter.buildModel().onToggleWatchlist('00700.HK');
  assert.ok(adapter.buildModel().watchedSet.has('00700.HK'));
  api.watchlists = async () => { throw new Error('offline'); };
  await adapter.buildModel().onToggleWatchlist('00700.HK');
  assert.match(messages.at(-1), /失败/);
  const previous = globalThis.__RWB_USER_ID__;
  t.after(() => { if (previous === undefined) delete globalThis.__RWB_USER_ID__; else globalThis.__RWB_USER_ID__ = previous; });
  api.watchlists = async () => {
    globalThis.__RWB_USER_ID__ = 'other-account';
    return { items: [{ id: 'group/0', items: [{ asset: '700.HK', asset_type: 'stock' }] }] };
  };
  await adapter.buildModel().onToggleWatchlist('00700.HK');
  assert.equal(adapter.buildModel().watchedSet.size, 0);
  adapter.cancel();
  await adapter.buildModel().onToggleWatchlist('00700.HK');
  assert.deepEqual(writes, []);
});
