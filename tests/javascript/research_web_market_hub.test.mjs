import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  HK_FEATURED_POOL,
  LOGIC_INTAKE_HANDOFF_KEY,
  MARKET_FINGPT_HANDOFF_EVENT,
  MARKET_HUB_VIEWS,
  US_FEATURED_POOL,
  buildBoardAnalysisPrompt,
  buildMarketRecapPrompt,
  buildStockAnomalyPrompt,
  computeMarketBreadth,
  computeSentimentSummary,
  computeTurnoverComparison,
  createMarketHubAdapter,
  createMarketHubController,
  isMarketTradingSession,
  isPreOpenFlows,
  isPreOpenQuotes,
  normalizeBrokenLimitRows,
  normalizeDailyBillboardRows,
  normalizeLimitDownRows,
  normalizeLimitUpRows,
  normalizePrevLimitUpRows,
  resolveHubView,
} from '../../app/research_web/ui/market-hub.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');

test('resolveHubView maps canonical 3 market views and falls back migrated/retired/legacy views to dashboard', () => {
  assert.equal(MARKET_HUB_VIEWS.length, 3);
  assert.equal(resolveHubView('dashboard'), 'dashboard');
  assert.equal(resolveHubView('ranking'), 'ranking');
  assert.equal(resolveHubView('sectors'), 'sectors');
  assert.equal(resolveHubView('macro'), 'dashboard');
  assert.equal(resolveHubView('cockpit'), 'dashboard');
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

test('isMarketTradingSession, computeTurnoverComparison, and 6-section sanitized buildMarketRecapPrompt work accurately', () => {
  assert.equal(isMarketTradingSession(new Date('2026-12-09T02:00:00Z')), true); // 10:00 BJT Wed
  assert.equal(isMarketTradingSession(new Date('2026-12-09T04:00:00Z')), false); // 12:00 BJT Wed
  assert.equal(isMarketTradingSession(new Date('2026-12-12T02:00:00Z')), false); // Sat

  // Intraday 10:00 BJT (30m elapsed -> ratio ~0.27)
  const intraday = computeTurnoverComparison(4.5e11, 1.5e12, new Date('2026-12-09T02:00:00Z'), false);
  assert.equal(intraday.isIntradayEstimate, true);
  assert.ok(intraday.elapsedRatio >= 0.25 && intraday.elapsedRatio <= 0.3);
  assert.ok(intraday.estimatedFullDayAmount > 1.5e12 && intraday.estimatedFullDayAmount < 1.8e12);
  assert.equal(intraday.deltaAmount, 4.5e11 - 1.5e12);

  // Early 09:35 BJT conservative clamp (does not explode > 20x)
  const early = computeTurnoverComparison(1.0e11, 1.5e12, new Date('2026-12-09T01:35:00Z'), false);
  assert.equal(early.isIntradayEstimate, true);
  assert.ok(early.elapsedRatio >= 0.06);
  assert.ok(early.estimatedFullDayAmount <= 1.0e11 / 0.06 + 1);

  // Pre-09:35 / lunch / post-close / weekend / previous session -> no estimate
  assert.equal(computeTurnoverComparison(1e12, 1.5e12, new Date('2026-12-09T01:32:00Z'), false).isIntradayEstimate, false);
  assert.equal(computeTurnoverComparison(1e12, 1.5e12, new Date('2026-12-09T04:15:00Z'), false).isIntradayEstimate, false);
  assert.equal(computeTurnoverComparison(1.8e12, 1.5e12, new Date('2026-12-09T07:10:00Z'), false).estimatedFullDayAmount, null);
  assert.equal(computeTurnoverComparison(1.8e12, 1.5e12, new Date('2026-12-12T02:00:00Z'), false).estimatedFullDayAmount, null);
  assert.equal(computeTurnoverComparison(1.8e12, 1.5e12, new Date('2026-12-09T02:00:00Z'), true).estimatedFullDayAmount, null);

  const postClose = computeTurnoverComparison(1.8e12, 1.5e12, new Date('2026-12-09T07:10:00Z'), false);
  assert.equal(postClose.deltaAmount, 3e11);
  assert.equal(Math.round(postClose.deltaPct), 20);

  const prompt = buildMarketRecapPrompt(
    {
      globalIndices: [
        { name: '上证综指', code: '000001.SH', price: 3635.07, change_pct: -0.12 },
        { name: '纳斯达克中国金龙指数', code: 'HXC', price: 7120.5, change_pct: 1.45 },
      ],
      crossAssetItems: [
        { id: 'FTSE_A50', label: '富时A50期指', price: 13520, change_pct: 0.65, digits: 2 },
        { id: 'CN_10Y', label: '中债10Y', price: 1.72, change_bp: -1.5, unit: '%', digits: 2 },
      ],
      industryFlows: [{ name: '半导体', change_pct: 2.45, main_net: 18.5e8 }],
      limitUpRows: [{ name: '长虹美菱', symbol: '000521.SZ', streak: 4, industry: '白色家电', sealFund: 4.1e7 }],
      pitOverview: {
        available: true,
        market_state: { regime_label: '反弹轮动', as_of_date: '2026-12-09', sentiment_phase: '修复' },
        allocation: { regime_headline: '均衡成长' },
      },
      holdingsBySymbol: {
        '600519.SH': {
          symbol: '600519.SH',
          name: '贵州茅台',
          // Sensitive monetary fields must NEVER appear in recap prompt
          position_size_pct: 37.25,
          planned_price: 1499.0,
          holding_value: 9876543,
          secret_token: 'sk-never-leak',
        },
      },
      allQuotes: [{ asset: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.34, amount: 5e9 }],
    },
    { totalValid: 5487, up: 3200, down: 2100, flat: 187, limitUp: 53, limitDown: 8, totalAmount: 1.8e12, medianPct: 0.62 },
    postClose,
  );
  assert.match(prompt, /上证综指/);
  assert.match(prompt, /纳斯达克中国金龙指数/);
  assert.match(prompt, /富时A50期指/);
  assert.match(prompt, /中债10Y/);
  assert.match(prompt, /较前日 \+3000\.0亿/);
  assert.match(prompt, /半导体/);
  assert.match(prompt, /长虹美菱/);
  assert.match(prompt, /反弹轮动/);
  assert.match(prompt, /贵州茅台 \(600519\.SH\): \+2\.34%/);
  assert.doesNotMatch(prompt, /9876543/);
  assert.doesNotMatch(prompt, /1499/);
  assert.doesNotMatch(prompt, /37\.25/);
  assert.doesNotMatch(prompt, /sk-never-leak/);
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

test('staged dashboard loading, global-extended merge, cross-asset assembly, PIT/Logic hydration, and zero FOMC calls', async () => {
  const calls = [];
  let releaseLakeAnchors;
  const lakeAnchorsGate = new Promise((resolve) => { releaseLakeAnchors = resolve; });

  const globalV1Row = Object.freeze({
    index_id: 'SSE',
    name: '上证综指',
    market: 'CN',
    code: '000001.SH',
    price: 3635.07,
    change: -4.52,
    change_pct: -0.12,
    daily_bars: [{ date: '2026-12-08', close: 3639.59 }, { date: '2026-12-09', close: 3635.07 }],
  });

  const api = {
    async request(reqPath, { method = 'GET', body } = {}) {
      calls.push({ path: reqPath, method, args: body?.arguments || null });
      if (reqPath.startsWith('/pit-cockpit/journal')) {
        return {
          available: true,
          entries: [
            { entry_id: 'j1', symbol: '600519.SH', name: '贵州茅台', action: 'buy', status: 'OPEN', trade_date: '2026-12-01', position_size_pct: 15 },
            { entry_id: 'j2', symbol: '000001.SZ', name: '平安银行', action: 'buy', status: 'CLOSED', trade_date: '2026-11-10' },
            { entry_id: 'j3', symbol: '000858.SZ', name: '五粮液', action: 'skip', status: 'OPEN', trade_date: '2026-12-05' },
          ],
        };
      }
      if (reqPath.startsWith('/pit-cockpit/overview')) {
        return {
          available: true,
          market_state: { regime_label: '主升浪', as_of_date: '2026-12-09', sentiment_phase: '活跃' },
          allocation: { regime_headline: '顺势进攻' },
        };
      }
      if (reqPath.startsWith('/pit-cockpit/vetoes')) {
        return {
          available: true,
          trade_date: '2026-12-09',
          items: [{ symbol: '000521.SZ', name: '长虹美菱', trade_date: '2026-12-09', reasons: ['高质押风险'], sector_sw1: '家用电器' }],
        };
      }
      if (reqPath === '/logic/themes') {
        return {
          items: [
            { slug: 'ai-compute', name: 'AI 算力', domain: 'industry', beta_stage: 'resonance', archived: false },
            { slug: 'old-theme', name: '已归档主题', domain: 'industry', beta_stage: 'ebbing', archived: true },
          ],
        };
      }
      if (reqPath === '/logic/entities') {
        return {
          items: [
            { id: 'e1', symbol: '600519', name: '贵州茅台', primary_theme_slug: 'ai-compute', secondary_themes: [] },
          ],
        };
      }
      if (reqPath === '/market/lake-anchors') {
        await lakeAnchorsGate;
        return {
          available: true,
          as_of: '2026-12-08',
          prev_a_share_turnover: { trade_date: '2026-12-08', total_amount: 1.62e12 },
          yields: {
            cn_10y: { value: 1.72, change_bp: -1.5, date: '2026-12-08' },
            us_10y: { value: 4.41, change_bp: 2.0, date: '2026-12-08' },
          },
        };
      }
      const m = String(reqPath).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      const args = body?.arguments || {};
      if (tool === 'get_index_quote') {
        if (args.index_set === 'global-v1') {
          return {
            data_success: true,
            rows: [
              globalV1Row,
              { index_id: 'HSI', name: '恒生指数', market: 'HK', code: 'HSI', price: 22443.29, change: -109.49, change_pct: -0.49 },
            ],
          };
        }
        if (args.index_set === 'global-extended-v1') {
          return {
            data_success: true,
            rows: [
              { index_id: 'SSE', name: '上证综指', market: 'CN', code: '000001.SH', price: 9999, change_pct: 9.9 },
              { index_id: 'STAR_ALL', name: '科创综指', market: 'CN', code: '000680.SH', price: 1180.5, change_pct: 1.82 },
              { index_id: 'HXC', name: '纳斯达克中国金龙指数', market: 'US', code: 'HXC', price: 7120.5, change_pct: 1.45 },
            ],
          };
        }
        if (args.index_set === 'macro-tape-v1') {
          return {
            data_success: true,
            rows: [
              { index_id: 'FTSE_A50', symbol: 'CHA50.SGX', name: '富时A50期指', price: 13520, change_pct: 0.55, as_of: '2026-12-09' },
              { index_id: 'USDCNH', symbol: 'USDCNH', name: '离岸人民币', price: 7.2654, change_pct: -0.18, as_of: '2026-12-09', is_fx: true },
              { index_id: 'COMEXGC', symbol: 'GC.CMX', name: 'COMEX黄金', price: 2680, change_pct: 0.4, as_of: '2026-12-09' },
              { index_id: 'DXY', symbol: 'DXY', name: '美元指数', price: 106.25, change_pct: 0.21, as_of: '2026-12-09', is_fx: true },
            ],
          };
        }
      }
      if (tool === 'get_commodity_spot') {
        const prices = { XAUUSD: 2685.5, BRENT: 74.2, LMECU: 9120.0 };
        return {
          data_success: true,
          rows: [{ asset: args.asset, price: prices[args.asset], change_pct: 0.8, quote_date: '2026-12-09' }],
        };
      }
      if (tool === 'get_index_kline') return { data_success: true, rows: [{ 时间: '2026-12-01', close: 3000 }, { 时间: '2026-12-09', close: 3090 }] };
      if (tool === 'get_fund_quote') return { data_success: true, rows: [{ date: '2026-12-09', unit_nav: 1.123, daily_change_pct: 0.35 }] };
      if (tool === 'get_stock_quote') {
        return {
          data_success: true,
          rows: [
            { asset: '600519.SH', code: '600519', exchange: 'SSE', name: '贵州茅台', price: 1520.0, change_pct: 1.5, amount: 4.5e9 },
            { asset: '000521.SZ', code: '000521', exchange: 'SZSE', name: '长虹美菱', price: 6.68, change_pct: 10.05, amount: 2.03e9 },
          ],
        };
      }
      if (tool === 'get_stock_board') {
        return { data_success: true, rows: [{ c: '000521', m: 0, n: '长虹美菱', p: 6680, zdp: 10.05, amount: 2.03e9, ltsz: 5.8e9, hs: 35.1, lbc: 4, fbt: 92500, lbt: 142906, fund: 41359453, zbc: 2, hybk: '白色家电' }] };
      }
      if (tool === 'get_index_profile') {
        if (args.dataset === 'members') return { data_success: true, rows: [{ code: '600519', market: 1, name: '贵州茅台' }] };
        return { data_success: true, rows: [{ board_id: 'BK0420', name: '半导体', change_pct: 2.45, main_net: 18.5e8 }] };
      }
      return { data_success: true, rows: [] };
    },
  };

  const hub = createMarketHubController({ api });
  // Stage 1 must resolve WITHOUT waiting for Stage 2's blocked lakeAnchorsGate!
  await hub.activate({ marketView: 'dashboard' });
  assert.equal(hub.state.loading, false);
  assert.equal(hub.state.loaded.dashboard, true);
  // global-v1 rows preserved unmodified + STAR_ALL & HXC merged cleanly
  assert.equal(hub.state.globalIndices.length, 4);
  assert.equal(hub.state.globalIndices[0], globalV1Row);
  assert.equal(hub.state.globalIndices[0].price, 3635.07);
  assert.ok(hub.state.globalIndices.some((r) => r.index_id === 'STAR_ALL'));
  assert.ok(hub.state.globalIndices.some((r) => r.index_id === 'HXC'));
  // Active holdings hydrated in Stage 1, excluding CLOSED and skip
  assert.deepEqual(Object.keys(hub.state.holdingsBySymbol), ['600519.SH']);
  assert.equal(hub.state.holdingsBySymbol['600519.SH'].name, '贵州茅台');

  // Release Stage 2 gate and await secondary completion
  releaseLakeAnchors();
  await hub.waitForSecondary();

  assert.equal(hub.state.prevDayTotalAmount, 1.62e12);
  assert.equal(hub.state.prevDayTurnoverDate, '2026-12-08');
  assert.equal(hub.state.pitOverview?.market_state?.regime_label, '主升浪');
  assert.deepEqual(Object.keys(hub.state.vetoesBySymbol), ['000521.SZ']);
  assert.deepEqual(hub.state.vetoesBySymbol['000521.SZ'].reasons, ['高质押风险']);
  assert.equal(hub.state.logicThemes.length, 1);
  assert.equal(hub.state.logicThemes[0].slug, 'ai-compute');
  assert.ok(hub.state.logicThemes[0].symbols.includes('600519.SH'));
  assert.equal(hub.state.limitUpRows.length, 1);

  // Cross-asset tape canonical order & XAUUSD deduplicates COMEXGC
  const crossIds = hub.state.crossAssetItems.map((c) => c.id);
  assert.deepEqual(crossIds, [
    'FTSE_A50',
    'USDCNH',
    'DXY',
    'XAUUSD',
    'BRENT',
    'LMECU',
    'CN_10Y',
    'US_10Y',
    '511090.SH',
    '510880.SH',
  ]);
  assert.equal(hub.state.crossAssetItems.find((c) => c.id === 'CN_10Y')?.change_bp, -1.5);

  // Zero FOMC / get_economic_calendar calls!
  assert.equal(calls.some((c) => c.path.includes('get_economic_calendar')), false);
  hub.cancel();
});

test('smart live polling ONLY refreshes quotes, global/macro-tape, and today flows — NEVER static/daily endpoints', async () => {
  const calls = [];
  const api = {
    async request(reqPath, { body } = {}) {
      calls.push({ path: reqPath, args: body?.arguments || null });
      if (reqPath === '/market/lake-anchors') {
        return { available: true, prev_a_share_turnover: { trade_date: '2026-12-08', total_amount: 1.5e12 }, yields: { cn_10y: { value: 1.75, change_bp: 0.5, date: '2026-12-08' } } };
      }
      if (reqPath.startsWith('/pit-cockpit/')) return { available: false, entries: [], items: [] };
      if (reqPath.startsWith('/logic/')) return { items: [] };
      const m = String(reqPath).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      const args = body?.arguments || {};
      if (tool === 'get_stock_quote') return { data_success: true, rows: [{ asset: '600519.SH', price: 1520, change_pct: 1.1, amount: 3e9 }] };
      if (tool === 'get_index_quote') {
        if (args.index_set === 'macro-tape-v1') return { data_success: true, rows: [{ index_id: 'FTSE_A50', price: 13600, change_pct: 0.9 }] };
        return { data_success: true, rows: [{ index_id: 'SSE', market: 'CN', code: '000001.SH', price: 3650, change_pct: 0.4 }] };
      }
      if (tool === 'get_commodity_spot') return { data_success: true, rows: [{ asset: args.asset, price: 2700, change_pct: 0.5 }] };
      if (tool === 'get_index_profile') return { data_success: true, rows: [{ board_id: 'BK0420', name: '半导体', change_pct: 2.1, main_net: 10e8 }] };
      if (tool === 'get_index_kline') return { data_success: true, rows: [{ date: '2026-12-08', close: 3000 }, { date: '2026-12-09', close: 3050 }] };
      if (tool === 'get_fund_quote') return { data_success: true, rows: [{ date: '2026-12-09', unit_nav: 1.12, daily_change_pct: 0.2 }] };
      return { data_success: true, rows: [] };
    },
  };

  const hub = createMarketHubController({ api });
  await hub.activate({ marketView: 'dashboard' });
  await hub.waitForSecondary();

  calls.length = 0;
  await hub.runLivePollTick();

  const polledPaths = calls.map((c) => c.path);
  assert.ok(polledPaths.some((p) => p.includes('get_stock_quote')));
  assert.ok(polledPaths.some((p) => p.includes('get_index_quote')));
  assert.ok(polledPaths.some((p) => p.includes('get_commodity_spot')));
  assert.ok(polledPaths.some((p) => p.includes('get_index_profile')));

  // Static/daily endpoints MUST NOT be polled!
  assert.equal(polledPaths.some((p) => p.includes('get_index_kline')), false);
  assert.equal(polledPaths.some((p) => p.includes('/pit-cockpit/')), false);
  assert.equal(polledPaths.some((p) => p.includes('/logic/')), false);
  assert.equal(polledPaths.some((p) => p.includes('/market/lake-anchors')), false);
  assert.equal(polledPaths.some((p) => p.includes('get_fund_quote')), false);
  // Cached CN_10Y yield from Stage 2 must remain intact after live poll tick!
  assert.ok(hub.state.crossAssetItems.some((c) => c.id === 'CN_10Y'));
  hub.cancel();
});

test('PIT, Logic, and lake-anchors fail silently without breaking dashboard hydration', async () => {
  const api = {
    async request(reqPath) {
      if (reqPath.startsWith('/pit-cockpit/') || reqPath.startsWith('/logic/') || reqPath === '/market/lake-anchors') {
        throw new Error('workdisk_unmounted');
      }
      if (reqPath.includes('get_stock_quote')) {
        return { data_success: true, rows: [{ asset: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 1.0, amount: 2e9 }] };
      }
      return { data_success: true, rows: [] };
    },
  };

  const hub = createMarketHubController({ api });
  await hub.activate({ marketView: 'dashboard' });
  await hub.waitForSecondary();

  assert.equal(hub.state.loading, false);
  assert.equal(hub.state.pitOverview, null);
  assert.deepEqual(hub.state.holdingsBySymbol, {});
  assert.deepEqual(hub.state.vetoesBySymbol, {});
  assert.deepEqual(hub.state.logicThemes, []);
  assert.equal(hub.state.prevDayTotalAmount, null);
  assert.equal(hub.state.allQuotes.length, 1);
  hub.cancel();
});

test('brief push openBriefPush(dry_run), sendBriefPush(channelId), and closeBriefPush use userAction and sanitized snapshot', async () => {
  const pushCalls = [];
  const api = {
    async request(reqPath, opts = {}) {
      if (reqPath === '/market/brief/push') {
        pushCalls.push({ reqPath, ...opts });
        if (opts.body?.dry_run) {
          return {
            pushed: false,
            dry_run: true,
            title: '2026-12-09 盘后市场速报',
            markdown: '# 市场速报\n- 贵州茅台 +1.50%',
            channel_id: null,
            channels: [{ id: 'ch-feishu', name: '飞书投研群', kind: 'feishu', enabled: true }],
          };
        }
        return {
          pushed: true,
          dry_run: false,
          title: '2026-12-09 盘后市场速报',
          markdown: '# 市场速报\n- 贵州茅台 +1.50%',
          channel_id: opts.body?.channel_id,
          channels: [{ id: 'ch-feishu', name: '飞书投研群', kind: 'feishu', enabled: true }],
          message: '推送成功',
        };
      }
      return { data_success: true, rows: [] };
    },
  };

  const hub = createMarketHubController({ api });
  hub.state.allQuotes = [{ asset: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 1.5, amount: 4e9 }];
  hub.state.holdingsBySymbol = {
    '600519.SH': { symbol: '600519.SH', name: '贵州茅台', position_size_pct: 22, planned_price: 1400 },
  };

  const preview = await hub.openBriefPush();
  assert.equal(hub.state.briefPushOpen, true);
  assert.equal(hub.state.briefPushLoading, false);
  assert.equal(preview.dry_run, true);
  assert.equal(pushCalls[0].method, 'POST');
  assert.equal(pushCalls[0].userAction, true);
  assert.equal(pushCalls[0].body.dry_run, true);
  assert.deepEqual(pushCalls[0].body.snapshot.holdings, [{ symbol: '600519.SH', name: '贵州茅台', change_pct: 1.5 }]);

  const sent = await hub.sendBriefPush('ch-feishu');
  assert.equal(hub.state.briefPushSending, false);
  assert.equal(sent.pushed, true);
  assert.equal(pushCalls[1].userAction, true);
  assert.equal(pushCalls[1].body.dry_run, false);
  assert.equal(pushCalls[1].body.channel_id, 'ch-feishu');

  hub.closeBriefPush();
  assert.equal(hub.state.briefPushOpen, false);
  hub.cancel();
});

test('createMarketHubAdapter exposes all Phase 1 props/callbacks, routes recap & anomaly to FinGPT (zero dispatchHarnessOpen), and writes Logic intake handoff', async (t) => {
  // Source-level guarantee: ZERO dispatchHarnessOpen in market-hub.mjs
  const hubSource = fs.readFileSync(path.join(REPO_ROOT, 'app/research_web/ui/market-hub.mjs'), 'utf8');
  assert.equal(hubSource.includes('dispatchHarnessOpen'), false);

  const opened = [];
  const fingptHandoffs = [];
  const storageMap = new Map();
  const prevStorage = globalThis.sessionStorage;
  const prevLocation = globalThis.location;
  globalThis.sessionStorage = {
    setItem: (k, v) => storageMap.set(k, v),
    getItem: (k) => storageMap.get(k) ?? null,
    removeItem: (k) => storageMap.delete(k),
  };
  globalThis.location = { hash: '#/market' };
  t.after(() => {
    globalThis.sessionStorage = prevStorage;
    globalThis.location = prevLocation;
  });

  const adapter = createMarketHubAdapter({
    onOpenDetail: (symbol) => opened.push(symbol),
    onOpenFinGPT: (payload) => fingptHandoffs.push(payload),
    api: { request: async () => ({ data_success: true, rows: [] }) },
    getState: () => ({ route: { page: 'market', marketView: 'sectors' }, watchlists: [], account: { id: 'acct-42' } }),
    render: () => {},
    getToastController: () => ({ show: () => {} }),
    safeLog: () => {},
  });

  const model = adapter.buildModel({ marketView: 'sectors' });
  assert.equal(model.activeView, 'sectors');
  assert.equal(model.accountNamespace, 'acct-42');
  assert.equal('calendarHtml' in model, false);
  for (const key of [
    'pitOverview',
    'holdingsBySymbol',
    'vetoesBySymbol',
    'logicThemes',
    'crossAssetItems',
    'prevDayTotalAmount',
    'prevDayTurnoverDate',
    'briefPushOpen',
    'briefPushLoading',
    'briefPushSending',
    'briefPushPreview',
    'briefPushError',
    'accountNamespace',
  ]) {
    assert.ok(key in model, `missing state field ${key}`);
  }
  for (const cb of [
    'onOpenPreview',
    'onClosePreview',
    'onOpenBriefPush',
    'onCloseBriefPush',
    'onSendBriefPush',
    'onAskStockAnomaly',
    'onSendToLogicIntake',
  ]) {
    assert.equal(typeof model[cb], 'function', `missing callback ${cb}`);
  }

  model.onOpenDetail('600519.SH');
  assert.deepEqual(opened, ['600519.SH']);

  adapter.state.globalIndices = [{ name: '上证综指', code: '000001.SH', price: 3635, change_pct: 0.42 }];
  model.onOpenRecap();
  assert.equal(fingptHandoffs.length, 1);
  assert.equal(fingptHandoffs[0].accountNamespace, 'acct-42');
  assert.match(fingptHandoffs[0].prompt, /上证综指/);

  model.onAskStockAnomaly(
    { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 3.2, turnover_rate_pct: 0.85, amount: 5e9 },
    { isHolding: true, veto: { reasons: ['商誉减值风险'] }, themes: [{ name: '高端白酒' }] },
  );
  assert.equal(fingptHandoffs.length, 2);
  assert.match(fingptHandoffs[1].prompt, /贵州茅台/);
  assert.match(fingptHandoffs[1].prompt, /商誉减值风险/);
  assert.match(fingptHandoffs[1].prompt, /高端白酒/);

  const anomalyDirect = buildStockAnomalyPrompt({ asset: '000858.SZ', name: '五粮液', price: 77, change_pct: -2.1 });
  assert.match(anomalyDirect, /五粮液 \(000858\.SZ\)/);

  model.onSendToLogicIntake({
    title: '贵州茅台放量异动',
    text: '盘中放量突破前高',
    target_symbol: '600519.SH',
    source_label: '市场终端',
  });
  const storedRaw = storageMap.get(LOGIC_INTAKE_HANDOFF_KEY);
  assert.ok(storedRaw);
  const stored = JSON.parse(storedRaw);
  assert.equal(stored.title, '贵州茅台放量异动');
  assert.equal(stored.target_symbol, '600519.SH');
  assert.equal(stored.evidence_tier, 'L2');
  assert.equal(globalThis.location.hash, '#/frameworks?intake=1');

  const retiredCalendarModel = adapter.buildModel({ marketView: 'calendar' });
  assert.equal(retiredCalendarModel.activeView, 'dashboard');
  const legacyModel = adapter.buildModel({ marketView: 'quotes' });
  assert.equal(legacyModel.activeView, 'dashboard');
  assert.equal(legacyModel.legacyQuotesBanner, true);
  assert.equal(MARKET_FINGPT_HANDOFF_EVENT, 'rwb:market-fingpt-handoff');
});

test('quick preview drawer sends adjustment=qfq for SH/SZ kline and skips unsupported BJ kline calls', async () => {
  const klineCalls = [];
  const hub = createMarketHubController({
    api: {
      async request(reqPath, { body } = {}) {
        const m = String(reqPath).match(/\/data\/tools\/([^/]+)\/execute/);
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

  const hub = createMarketHubController({
    api: {
      async request(reqPath, { body } = {}) {
        const m = String(reqPath).match(/\/data\/tools\/([^/]+)\/execute/);
        const tool = m ? decodeURIComponent(m[1]) : '';
        const args = body?.arguments || {};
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
  await hub.waitForSecondary();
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
      id: `group/${i}`, items: assets.map((asset) => ({ asset, asset_type: 'stock' })),
    })) }),
    request: async (...args) => writes.push(args),
    addWatchlistItem: async (...args) => writes.push(args),
  };
  const adapter = createMarketHubAdapter({ api, getState: () => ({ route: { page: 'market' } }),
    render() {}, getToastController: () => ({ show: (message) => messages.push(message) }) });
  adapter.state.loaded.dashboard = true;
  t.after(() => adapter.cancel());
  return { adapter, api, writes, messages };
}

test('market stars read asset, delete the saved key once and add canonical stock', async (t) => {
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

test('market stars leave duplicate aliases and secondary groups to the manager', async (t) => {
  const { adapter, writes, messages } = marketStars(t, [['700.HK', '00700.HK', '999'], ['9988.HK']]);
  await adapter.activate();
  for (const symbol of ['00700.HK', '09988.HK', '00999.HK']) {
    assert.ok(adapter.buildModel().watchedSet.has(symbol));
    await adapter.buildModel().onToggleWatchlist(symbol);
    assert.match(messages.at(-1), /板块管理/);
  }
  assert.deepEqual(writes, []);
});

test('market stars reject failed reads, changed selections and stale account responses', async (t) => {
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

test('Phase 2 normalizers parse live-verified EastMoney broken/limit-down/prev-limit-up/daily-billboard shapes', () => {
  const broken = normalizeBrokenLimitRows([
    { c: '002156', m: 0, n: '通富微电', p: 32500, ztp: 34100, zdp: 4.84, amount: 4.2e9, hs: 11.2, fbt: 101235, zbc: 2, hybk: '半导体' },
    { c: '600111', m: 1, n: '*ST测试', p: 8100, ztp: 8400, zdp: 1.25, amount: 3e8, hs: 3.5, fbt: 93500, zbc: 1, hybk: '稀土永磁' },
  ]);
  assert.equal(broken.length, 2);
  assert.equal(broken[0].symbol, '002156.SZ');
  assert.equal(broken[0].price, 32.5);
  assert.equal(broken[0].brokenCount, 2);
  assert.equal(broken[0].firstSeal, '10:12');
  assert.ok(broken[0].highPct > 9.9 && broken[0].highPct < 10.1);
  assert.equal(broken[1].isSt, true);

  const ld = normalizeLimitDownRows([
    { c: '000002', m: 0, n: '万科A', p: 6300, zdp: -10.0, amount: 1.5e9, hs: 4.2, fund: 1.8e8, days: 2, oc: 1, hybk: '房地产开发' },
  ]);
  assert.equal(ld.length, 1);
  assert.equal(ld[0].symbol, '000002.SZ');
  assert.equal(ld[0].streak, 2);
  assert.equal(ld[0].openCount, 1);
  assert.equal(ld[0].sealFund, 1.8e8);

  const todayLu = normalizeLimitUpRows([
    { c: '000521', m: 0, n: '长虹美菱', p: 6680, zdp: 10.05, amount: 2e9, hs: 20, lbc: 3, fbt: 93000, fund: 5e7, zbc: 0, hybk: '白色家电' },
  ]);
  const prev = normalizePrevLimitUpRows(
    [
      { c: '000521', m: 0, n: '长虹美菱', p: 6680, ztp: 6680, zdp: 10.05, amount: 2e9, hs: 20, ylbc: 2, hybk: '白色家电' },
      { c: '600519', m: 1, n: '贵州茅台', p: 1500000, ztp: 1650000, zdp: -2.15, amount: 5e9, hs: 1.2, ylbc: 1, hybk: '酿酒行业' },
    ],
    todayLu,
  );
  assert.equal(prev.length, 2);
  assert.equal(prev[0].symbol, '000521.SZ');
  assert.equal(prev[0].prevStreak, 2);
  assert.equal(prev[0].isPromoted, true);
  assert.equal(prev[0].openPct, null);
  assert.equal(prev[1].symbol, '600519.SH');
  assert.equal(prev[1].isPromoted, false);

  const bb = normalizeDailyBillboardRows([
    {
      SECURITY_CODE: '300750',
      SECUCODE: '300750.SZ',
      SECURITY_NAME_ABBR: '宁德时代',
      TRADE_DATE: '2026-12-23 00:00:00',
      CLOSE_PRICE: 268.5,
      CHANGE_RATE: 8.21,
      TURNOVERRATE: 3.45,
      BILLBOARD_NET_AMT: 3.5e8,
      BILLBOARD_BUY_AMT: 8.2e8,
      BILLBOARD_SELL_AMT: 4.7e8,
      EXPLANATION: '日涨幅偏离值达7%的证券',
      EXPLAIN: '2家机构买入，成功率54.10%',
    },
  ]);
  assert.equal(bb.length, 1);
  assert.equal(bb[0].symbol, '300750.SZ');
  assert.equal(bb[0].tradeDate, '2026-12-23');
  assert.equal(bb[0].netBuy, 3.5e8);
  assert.equal(bb[0].instNetBuy, null);
  assert.equal(bb[0].explain, '2家机构买入，成功率54.10%');
});

test('computeSentimentSummary computes exact true seal rate, fallback, prev premium, promotion rates, and industry stats', () => {
  const lu = normalizeLimitUpRows([
    { c: '000521', m: 0, n: '长虹美菱', p: 6680, zdp: 10.05, amount: 2e9, hs: 20, lbc: 4, fbt: 92500, fund: 5e7, zbc: 0, hybk: '半导体' },
    { c: '002156', m: 0, n: '通富微电', p: 34100, zdp: 10.01, amount: 3e9, hs: 12, lbc: 2, fbt: 94500, fund: 8e7, zbc: 1, hybk: '半导体' },
    { c: '600519', m: 1, n: '贵州茅台', p: 1650000, zdp: 10.0, amount: 6e9, hs: 1.5, lbc: 1, fbt: 101500, fund: 1.2e8, zbc: 0, hybk: '酿酒行业' },
  ]);
  const broken = normalizeBrokenLimitRows([
    { c: '300001', m: 0, n: '特锐德', p: 25000, ztp: 27000, zdp: 3.2, amount: 1e9, hs: 8, fbt: 95000, zbc: 2, hybk: '电网设备' },
  ]);
  const ld = normalizeLimitDownRows([
    { c: '000002', m: 0, n: '万科A', p: 6300, zdp: -10.0, amount: 1.5e9, hs: 4.2, fund: 1.8e8, days: 2, oc: 0, hybk: '房地产' },
  ]);
  const prev = normalizePrevLimitUpRows(
    [
      { c: '000521', m: 0, n: '长虹美菱', p: 6680, ztp: 6680, zdp: 10.05, ylbc: 3, hybk: '半导体' },
      { c: '002156', m: 0, n: '通富微电', p: 34100, ztp: 34100, zdp: 10.01, ylbc: 1, hybk: '半导体' },
      { c: '000001', m: 0, n: '平安银行', p: 10200, ztp: 11200, zdp: -2.06, ylbc: 1, hybk: '银行' },
      { c: '000858', m: 0, n: '五粮液', p: 78000, ztp: 86000, zdp: 2.0, ylbc: 2, hybk: '酿酒行业' },
    ],
    lu,
  );

  const summary = computeSentimentSummary(lu, broken, ld, prev);
  assert.equal(summary.limitUpCount, 3);
  assert.equal(summary.brokenCount, 1);
  assert.equal(summary.limitDownCount, 1);
  assert.equal(summary.firstBoardCount, 1);
  assert.equal(summary.multiBoardCount, 2);
  assert.equal(summary.maxStreak, 4);
  assert.equal(summary.maxStreakName, '长虹美菱');
  assert.equal(summary.oneWordCount, 1);
  assert.equal(summary.trueSealRateExact, true);
  assert.equal(summary.trueSealRatePct, 75); // 3 / (3 + 1)
  assert.equal(summary.prevLimitUpAvgPct, 5); // (10.05 + 10.01 - 2.06 + 2.00) / 4 = 5.0
  assert.equal(summary.prevLimitUpWinPct, 75); // 3 / 4

  assert.deepEqual(
    summary.promotionRates.map((p) => [p.label, p.promoted, p.prevTotal, p.ratePct]),
    [
      ['1进2', 1, 2, 50],
      ['2进3', 0, 1, 0],
      ['3进4+', 1, 1, 100],
    ],
  );
  assert.equal(summary.industryLimitUpStats['半导体'].count, 2);
  assert.equal(summary.industryLimitUpStats['半导体'].leader.name, '长虹美菱');
  assert.equal(summary.industryLimitUpStats['半导体'].leader.streak, 4);

  // Fallback when broken pool is empty
  const fallback = computeSentimentSummary(lu, [], [], []);
  assert.equal(fallback.trueSealRateExact, false);
  assert.equal(fallback.trueSealRatePct, 67); // 2/3 clean seal
});

test('HK_FEATURED_POOL and US_FEATURED_POOL each contain 36 unique curated leaders', () => {
  assert.equal(HK_FEATURED_POOL.length, 36);
  assert.equal(US_FEATURED_POOL.length, 36);
  assert.equal(new Set(HK_FEATURED_POOL.map((i) => i.symbol)).size, 36);
  assert.equal(new Set(US_FEATURED_POOL.map((i) => i.symbol)).size, 36);
  assert.ok(HK_FEATURED_POOL.every((i) => /^\d{5}\.HK$/.test(i.symbol) && i.name && i.sector));
  assert.ok(US_FEATURED_POOL.every((i) => /\.US$/.test(i.symbol) && i.name && i.sector));
});

test('Phase 2 loadSectors, lake-anchors southbound/margin, on-demand overseas featured, and FinGPT board handoff work end-to-end', async () => {
  const calls = [];
  const api = {
    async request(reqPath, { body } = {}) {
      calls.push({ path: reqPath, args: body?.arguments || null });
      if (reqPath === '/market/lake-anchors') {
        return {
          available: true,
          as_of: '2026-12-17',
          prev_a_share_turnover: { trade_date: '2026-12-17', total_amount: 1.75e12 },
          yields: { cn_10y: { value: 1.71, change_bp: -0.5, date: '2026-12-17' } },
          southbound: { net_buy: 88.19, date: '2026-12-11', unit: '亿元' },
          margin: { balance: 22255.02, change: 28.48, date: '2026-12-17', unit: '亿元' },
        };
      }
      if (reqPath.startsWith('/pit-cockpit/industries')) {
        return {
          available: true,
          as_of_date: '2026-12-17',
          industries: [
            { symbol: '801080.SI', name: '电子', trade_date: '2026-12-17', ret_20d_pct: 8.4, crowding_score: 62.5, trend_score: 78.1, quadrant: '主升' },
          ],
          total: 1,
        };
      }
      if (reqPath.startsWith('/pit-cockpit/')) return { available: true, entries: [], items: [] };
      if (reqPath.startsWith('/logic/')) return { items: [] };

      const m = String(reqPath).match(/\/data\/tools\/([^/]+)\/execute/);
      const tool = m ? decodeURIComponent(m[1]) : '';
      const args = body?.arguments || {};
      if (tool === 'get_stock_board') {
        if (args.dataset === 'limit_up_pool') {
          return { data_success: true, rows: [{ c: '002156', m: 0, n: '通富微电', p: 34100, zdp: 10.01, lbc: 2, fbt: 94500, fund: 8e7, zbc: 0, hybk: '半导体' }] };
        }
        if (args.dataset === 'broken_limit_pool') {
          return { data_success: true, rows: [{ c: '300001', m: 0, n: '特锐德', p: 25000, ztp: 27000, zdp: 3.1, amount: 1e9, hs: 7.5, fbt: 95200, zbc: 1, hybk: '电网设备' }] };
        }
        if (args.dataset === 'limit_down_pool') {
          throw new Error('upstream_timeout_fail_silent');
        }
        if (args.dataset === 'prev_limit_up_pool') {
          return { data_success: true, rows: [{ c: '002156', m: 0, n: '通富微电', p: 34100, ztp: 34100, zdp: 10.01, ylbc: 1, hybk: '半导体' }] };
        }
        if (args.dataset === 'daily_billboard') {
          return {
            data_success: true,
            rows: [
              { SECURITY_CODE: '002156', SECUCODE: '002156.SZ', SECURITY_NAME_ABBR: '通富微电', TRADE_DATE: '2026-12-23', CLOSE_PRICE: 34.1, CHANGE_RATE: 10.01, BILLBOARD_NET_AMT: 2.1e8, EXPLANATION: '日涨幅偏离值达7%' },
            ],
          };
        }
      }
      if (tool === 'get_stock_quote') {
        if (args.view === 'tencent_overseas') {
          if (args.assets?.[0]?.endsWith('.HK')) {
            return {
              data_success: true,
              rows: [
                { symbol: '00700.HK', code: '00700', market: 'HK', name: '腾讯控股', price: 420.2, change: 6.8, change_pct: 1.64, amount: 8.5e9, volume: 2e7, turnover_pct: 0.22, total_market_cap: 3.9e12, currency: 'HKD', quote_time: '2026-12-24 16:00:00', source: 'tencent' },
              ],
            };
          }
          return {
            data_success: true,
            rows: [
              { symbol: 'NVDA.US', code: 'NVDA', market: 'US', name: 'NVIDIA', price: 140.5, change: 3.2, change_pct: 2.33, amount: 3.1e10, volume: 2.2e8, turnover_pct: 0.9, total_market_cap: 3.4e12, currency: 'USD', quote_time: '2026-12-23 16:00:00', source: 'tencent' },
              { symbol: 'BRK.B.US', code: 'BRK.B', market: 'US', name: 'Berkshire Hathaway', price: 460.0, change: 1.0, change_pct: 0.22, amount: 1.2e9, volume: 2.6e6, turnover_pct: 0.1, total_market_cap: 9.8e11, currency: 'USD', quote_time: '2026-12-23 16:00:00', source: 'tencent' },
            ],
          };
        }
        return { data_success: true, rows: [{ asset: '002156.SZ', name: '通富微电', price: 34.1, change_pct: 10.01, amount: 3e9, turnover_rate_pct: 12.1 }] };
      }
      if (tool === 'get_index_profile') {
        return { data_success: true, rows: [{ board_id: 'BK0420', name: '半导体', change_pct: 3.2, main_net: 24.5e8, main_ratio_pct: 4.1 }] };
      }
      return { data_success: true, rows: [] };
    },
  };

  const fingptHandoffs = [];
  const adapter = createMarketHubAdapter({
    api,
    getState: () => ({ route: { page: 'market', marketView: 'dashboard' }, watchlists: [], account: { id: 'acct-p2' } }),
    render: () => {},
    getToastController: () => ({ show: () => {} }),
    onOpenDetail: () => {},
    onOpenFinGPT: (payload) => fingptHandoffs.push(payload),
  });

  // 1. Dashboard loads southbound & margin anchors, NEVER overseas quotes
  await adapter.activate({ marketView: 'dashboard' });
  await adapter.waitForSecondary();
  assert.deepEqual(adapter.state.southboundAnchor, { net_buy: 88.19, date: '2026-12-11', unit: '亿元' });
  assert.deepEqual(adapter.state.marginAnchor, { balance: 22255.02, change: 28.48, date: '2026-12-17', unit: '亿元' });
  assert.equal(calls.some((c) => c.args?.view === 'tencent_overseas'), false);

  // 2. Live poll tick NEVER calls overseas quotes
  calls.length = 0;
  await adapter.runLivePollTick();
  assert.equal(calls.some((c) => c.args?.view === 'tencent_overseas'), false);

  // 3. Sectors loads all 5 sentiment pools (limit_down fails silently without blocking others) + SW 31 industries
  calls.length = 0;
  await adapter.activate({ marketView: 'sectors' });
  await adapter.waitForSecondary();
  assert.equal(adapter.state.limitUpRows.length, 1);
  assert.equal(adapter.state.brokenLimitRows.length, 1);
  assert.equal(adapter.state.limitDownRows.length, 0);
  assert.equal(adapter.state.prevLimitUpRows.length, 1);
  assert.equal(adapter.state.prevLimitUpRows[0].isPromoted, true);
  assert.equal(adapter.state.dailyBillboardRows.length, 1);
  assert.equal(adapter.state.swIndustries?.available, true);
  assert.equal(adapter.state.swIndustries?.industries[0]?.name, '电子');

  // 4. On-demand overseas featured fetch caches cleanly
  const model = adapter.buildModel({ marketView: 'ranking' });
  for (const field of [
    'brokenLimitRows',
    'limitDownRows',
    'prevLimitUpRows',
    'dailyBillboardRows',
    'sentimentDate',
    'sentimentLoading',
    'swIndustries',
    'swIndustriesLoading',
    'southboundAnchor',
    'marginAnchor',
    'overseasQuotesByMarket',
    'overseasLoadingByMarket',
  ]) {
    assert.ok(field in model, `missing Phase 2 field ${field}`);
  }
  assert.equal(typeof model.onLoadOverseasFeatured, 'function');
  assert.equal(typeof model.onAskBoardFinGPT, 'function');

  await model.onLoadOverseasFeatured('hk');
  await model.onLoadOverseasFeatured('hk'); // cached hit
  await model.onLoadOverseasFeatured('us');
  const overseasCalls = calls.filter((c) => c.args?.view === 'tencent_overseas');
  assert.equal(overseasCalls.length, 2);
  assert.equal(adapter.state.overseasQuotesByMarket.hk[0].symbol, '00700.HK');
  assert.equal(adapter.state.overseasQuotesByMarket.hk[0].sector, '互联网');
  assert.equal(adapter.state.overseasQuotesByMarket.hk[0].turnover_rate_pct, 0.22);
  assert.equal(adapter.state.overseasQuotesByMarket.us[1].symbol, 'BRK-B.US');
  assert.equal(adapter.state.overseasQuotesByMarket.us[1].sector, '金融蓝筹');

  // 5. FinGPT 问板块 & upgraded Market Recap Prompt
  model.onAskBoardFinGPT(
    { board_id: 'BK0420', name: '半导体', change_pct: 3.2, main_net: 24.5e8, period: 'today' },
    [{ symbol: '002156.SZ', name: '通富微电', changePct: 10.01, amount: 3e9, turnoverPct: 12.1 }],
  );
  assert.equal(fingptHandoffs.length, 1);
  assert.match(fingptHandoffs[0].prompt, /半导体/);
  assert.match(fingptHandoffs[0].prompt, /通富微电/);
  assert.match(fingptHandoffs[0].prompt, /板块涨停梯队/);

  const recapPrompt = buildMarketRecapPrompt(
    adapter.state,
    { totalValid: 5000, up: 3000, down: 1800, flat: 200, limitUp: 1, limitDown: 0, totalAmount: 1.8e12, medianPct: 0.45 },
  );
  assert.match(recapPrompt, /真封板率 50%/);
  assert.match(recapPrompt, /昨日涨停今日表现/);
  assert.match(recapPrompt, /南向资金净买入 \+88\.19亿元/);
  assert.match(recapPrompt, /全市场两融余额 22,255\.02亿元 \(\+28\.48亿元\)/);

  const directBoardPrompt = buildBoardAnalysisPrompt(
    { name: '电子', ret_20d_pct: 8.4, crowding_score: 62.5, quadrant: '主升' },
    [],
    [],
  );
  assert.match(directBoardPrompt, /电子/);
  assert.match(directBoardPrompt, /拥挤度分位 62\.5/);

  adapter.cancel();
});
