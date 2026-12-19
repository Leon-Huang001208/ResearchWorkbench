import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  buildF9ViewModel,
  createAssetF9Controller,
  renderF9OverviewMarkup,
  renderF9SubTabMarkup,
} from '../../app/research_web/ui/asset-f9-view.mjs';

const sampleSnapshot = () => ({
  symbol: '600519.SH',
  quote: { 简称: '贵州茅台', 最新价: 1532.88, 昨收: 1513.0, 今开: 1518.0, 成交额: 65.9e8, 时间: '2026-12-07' },
  profile: {
    SECURITY_NAME_ABBR: '贵州茅台',
    ORG_NAME: '贵州茅台酒股份有限公司',
    EM2016: '食品饮料-白酒',
    TRADE_MARKET: '上交所主板A股',
    CHAIRMAN: '陈华',
    EMP_NUM: 34992,
    REG_CAPITAL: 125000,
    ORG_PROFILE: '主营茅台酒及系列酒的生产与销售。',
  },
  financials: [
    { REPORTDATE: '2026-09-30', TOTAL_OPERATE_INCOME: 1332.84e8, PARENT_NETPROFIT: 644.67e8, WEIGHTAVG_ROE: 24.47 },
    { REPORTDATE: '2026-06-30', TOTAL_OPERATE_INCOME: 922.78e8, PARENT_NETPROFIT: 445.17e8, WEIGHTAVG_ROE: 16.75 },
  ],
  klineRows: [
    { date: '2025-12-31', close: 1345.0, high: 1360.0, low: 1320.0 },
    { date: '2026-12-07', close: 1532.88, high: 1532.88, low: 1507.5 },
  ],
  news: [
    { id: 'n1', title: '白酒板块走强', publisher: '财联社', published_at: '2026-12-07', url: 'https://www.cls.cn/detail/1' },
    { id: 'n2', title: '恶意链接过滤测试', publisher: '未知', published_at: '2026-12-07', url: 'javascript:alert(1)' },
  ],
  announcements: [
    { id: 'a1', title: '2026年中期分红公告', publisher: '上交所', document_date: '2026-12-04', url: 'https://www.sse.com.cn/a1' },
  ],
  holdersSummary: { top10_pct: 72.15 },
  holdersDetails: [{ rank: 1, shareholder_name: '茅台集团', share_ratio: 54.07, holding_quantity: 6.76e8 }],
  loadedTopics: { news: true, announcements: true, holders: true },
  errors: {},
});

test('buildF9ViewModel builds real metrics, miniBars, safe links, and 4 stock-specific AI prompts', () => {
  const model = buildF9ViewModel(sampleSnapshot());
  assert.equal(model.symbol, '600519.SH');
  assert.equal(model.name, '贵州茅台');
  assert.equal(model.price, '1532.88');
  assert.equal(model.tone, 'up');
  assert.equal(model.marketStamp, 'SSE CNY');
  assert.equal(model.latestFinPeriod, '26Q3');
  assert.equal(model.miniBars.length, 2);
  assert.equal(model.recentNews[0].href, 'https://www.cls.cn/detail/1');
  assert.equal(model.recentNews[1].href, '');
  assert.equal(model.aiPrompts.length, 4);
  assert.ok(model.aiPrompts[0].prompt.includes('贵州茅台'));

  const html = renderF9OverviewMarkup(model, { feedTab: 'news' });
  assert.ok(html.includes('投资逻辑拆解'));
  assert.ok(html.includes('1332.84亿'));
  assert.ok(html.includes('茅台集团'));

  const finHtml = renderF9SubTabMarkup('financials', sampleSnapshot());
  assert.ok(finHtml.includes('2026-09-30'));
  assert.ok(finHtml.includes('644.67亿'));

  const resHtml = renderF9SubTabMarkup('resonance', sampleSnapshot());
  assert.ok(resHtml.includes('七维共振量化评分'));
  assert.match(resHtml, /综合分 \d+/);
  assert.ok(resHtml.includes('基本面与经营'));
  assert.ok(resHtml.includes('系统性风险'));
});

test('createAssetF9Controller keeps pinned bar visible in F5/F9, supports shortcuts, and dispatches FinGPT', () => {
  const winListeners = new Map();
  const dispatched = [];
  const loadedTopics = [];
  let restored = 0;

  const nodes = [];
  const doc = {
    getElementById: () => null,
    querySelector: () => null,
    addEventListener() {},
    removeEventListener() {},
    createElement: (tag) => {
      const node = {
        tagName: tag.toUpperCase(),
        id: '',
        className: '',
        hidden: true,
        innerHTML: '',
        style: {},
        listeners: new Map(),
        setAttribute() {},
        getBoundingClientRect: () => ({ height: 38 }),
        addEventListener(type, fn) { this.listeners.set(type, fn); },
        removeEventListener(type) { this.listeners.delete(type); },
        remove() { node.removed = true; },
      };
      nodes.push(node);
      return node;
    },
    body: {
      classList: {
        set: new Set(),
        toggle(cls, on) { if (on) this.set.add(cls); else this.set.delete(cls); },
      },
      appendChild() {},
    },
  };
  const win = {
    addEventListener(type, fn) { winListeners.set(type, fn); },
    removeEventListener(type) { winListeners.delete(type); },
    dispatchEvent(evt) { dispatched.push(evt); },
  };
  const mainEl = {
    getBoundingClientRect: () => ({ top: 44, left: 68, width: 1200, height: 700 }),
  };

  const ctrl = createAssetF9Controller({
    getSnapshot: () => ({ ...sampleSnapshot(), loadedTopics: {} }),
    getRoute: () => ({ page: 'assets', asset: '600519.SH' }),
    isAssetDetail: () => true,
    getMainEl: () => mainEl,
    getWatchlists: () => [{ id: 'wl-1', name: '核心消费', items: [{ asset: '600519.SH' }] }],
    onLoadTopic: (t) => loadedTopics.push(t),
    onCloseRestore: () => { restored++; },
    doc,
    win,
  });

  // Initial sync in F5 mode pins the top bar while keeping F9 layer closed
  ctrl.sync();
  const bar = nodes.find((n) => n.id === 'rwb-asset-pinned-bar');
  assert.ok(bar);
  assert.equal(bar.hidden, false);
  assert.ok(bar.innerHTML.includes('贵州茅台'));
  assert.ok(bar.innerHTML.includes('F5 看盘'));
  assert.ok(bar.innerHTML.includes('★ 已自选'));
  assert.ok(bar.innerHTML.includes('发起深研'));
  assert.equal(doc.body.classList.set.has('rwb-asset-pinned-on'), true);
  assert.equal(ctrl.getMode(), 'f5');

  // Press F9 opens F9 layer directly below the pinned bar and prefetches overview feeds
  let prevented = false;
  const modals = [{ checkVisibility: () => false }, { checkVisibility: () => true }];
  doc.querySelectorAll = () => modals;
  const pressF9 = target => winListeners.get('keydown')?.({ key: 'F9', target, preventDefault() { prevented = true; } });
  pressF9({});
  modals.pop();
  pressF9({ tagName: 'INPUT' });
  pressF9({ isContentEditable: true });
  assert.equal(prevented, false);
  assert.equal(ctrl.getMode(), 'f5');
  pressF9({});
  const layer = nodes.find((n) => n.id === 'rwb-asset-f9-layer');
  assert.equal(prevented, true);
  assert.equal(ctrl.getMode(), 'f9');
  assert.equal(layer.hidden, false);
  assert.equal(layer.style.top, '82px');
  assert.equal(doc.body.classList.set.has('rwb-asset-f9-open'), true);
  assert.deepEqual(loadedTopics, ['news', 'announcements', 'holders']);

  // Switching to resonance modal via top pinned bar opens dialog and prefetches missing DataHub topics
  assert.ok(bar.innerHTML.includes('七维共振'));
  bar.listeners.get('click')?.({
    target: { closest: (sel) => (sel === '[data-f9-resonance-open]' ? {} : null) },
  });
  const resModal = nodes.find((n) => n.id === 'rwb-asset-resonance-modal');
  assert.ok(resModal);
  assert.equal(resModal.hidden, false);
  assert.ok(resModal.innerHTML.includes('七维共振量化评分'));
  assert.ok(resModal.innerHTML.includes('rwb-f9-res-overview-card'));
  assert.ok(resModal.innerHTML.includes('共振结构总览'));
  assert.ok(resModal.innerHTML.includes('rwb-f9-res-spectrum'));
  assert.ok(loadedTopics.includes('financials'));
  assert.ok(loadedTopics.includes('capital'));
  // Clicking overview jump button closes modal and switches to target F9 tab
  resModal.listeners.get('click')?.({
    target: { closest: (sel) => (sel === '[data-f9-res-jump-tab]' ? { getAttribute: () => 'financials' } : null) },
  });
  assert.equal(resModal.hidden, true);
  assert.equal(ctrl.getMode(), 'f9');
  // Re-open resonance modal and verify Esc closes it first while keeping F9 layer open
  bar.listeners.get('click')?.({
    target: { closest: (sel) => (sel === '[data-f9-resonance-open]' ? {} : null) },
  });
  assert.equal(resModal.hidden, false);
  winListeners.get('keydown')?.({ key: 'Escape', target: {}, preventDefault() {} });
  assert.equal(resModal.hidden, true);
  assert.equal(ctrl.getMode(), 'f9');

  // Click AI tile dispatches rwb:harness-open
  ctrl.open('overview');
  layer.listeners.get('click')?.({
    target: { closest: (sel) => (sel === '[data-f9-ai]' ? { getAttribute: () => 'thesis' } : null) },
  });
  assert.equal(dispatched.length, 1);
  assert.equal(dispatched[0].type, 'rwb:harness-open');
  assert.ok(dispatched[0].detail.prompt.includes('贵州茅台'));

  // Press F5 in F9 mode returns to F5 while keeping pinned bar visible
  prevented = false;
  winListeners.get('keydown')?.({ key: 'F5', target: {}, preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(ctrl.getMode(), 'f5');
  assert.equal(layer.hidden, true);
  assert.equal(bar.hidden, false);
  assert.equal(doc.body.classList.set.has('rwb-asset-f9-open'), false);
  assert.equal(restored, 1);

  ctrl.dispose();
  assert.equal(doc.body.classList.set.has('rwb-asset-pinned-on'), false);
  assert.equal(doc.body.classList.set.has('rwb-asset-f9-open'), false);
  assert.equal(bar.removed, true);
  assert.equal(layer.removed, true);
});

test('createAssetF9Controller opens layer even when onLoadTopic throws and real DataHub exposes loadTopic', async () => {
  const { createAssetDataHubController } = await import('../../app/research_web/ui/asset-datahub.mjs');
  const calledTools = [];
  const hub = createAssetDataHubController({
    api: {
      async request(path) {
        const match = String(path).match(/^\/data\/tools\/([^/]+)\/execute$/);
        const toolName = match ? decodeURIComponent(match[1]) : '';
        calledTools.push(toolName);
        if (toolName === 'get_financial_news') {
          return { data_success: true, status: 'complete', rows: [{ title: '五粮液新闻', publish_time: '2026-12-07' }] };
        }
        if (toolName === 'search_announcements') {
          return { data_success: true, status: 'complete', rows: [{ title: '五粮液公告', notice_date: '2026-12-07' }] };
        }
        if (toolName === 'get_stock_holders_events') {
          return { data_success: true, status: 'complete', rows: [{ holder_name: '宜宾发展控股集团', share_ratio: 20.4 }] };
        }
        return { data_success: true, status: 'complete', rows: [] };
      },
    },
  });

  assert.equal(typeof hub.loadTopic, 'function');
  hub.state.symbol = '000858.SZ';
  hub.state.assetType = 'stock';

  await Promise.all([
    hub.loadTopic('news'),
    hub.loadTopic('announcements'),
    hub.loadTopic('holders'),
    hub.loadTopic('resonance'),
  ]);

  assert.ok(calledTools.includes('get_financial_news'));
  assert.ok(calledTools.includes('search_announcements'));
  assert.ok(calledTools.includes('get_stock_holders_events'));
  assert.equal(hub.state.data.loadedTopics.news, true);
  assert.equal(hub.state.data.loadedTopics.announcements, true);
  assert.equal(hub.state.data.loadedTopics.holders, true);
  assert.equal(hub.state.data.news.length, 1);
  assert.equal(hub.state.data.announcements.length, 1);

  const nodes = [];
  const doc = {
    body: {
      classList: { set: new Set(), toggle(c, f) { if (f) this.set.add(c); else this.set.delete(c); } },
      appendChild(el) { nodes.push(el); return el; },
    },
    getElementById(id) { return nodes.find((n) => n.id === id) || null; },
    createElement() {
      return {
        id: '', className: '', innerHTML: '', hidden: false, style: {},
        setAttribute() {}, addEventListener() {}, removeEventListener() {}, remove() {},
        getBoundingClientRect: () => ({ height: 38 }),
      };
    },
  };
  const win = { addEventListener() {}, removeEventListener() {} };
  const ctrl = createAssetF9Controller({
    doc,
    win,
    getMainEl: () => ({ getBoundingClientRect: () => ({ top: 40, left: 60, width: 1200, height: 800 }) }),
    getSnapshot: () => ({ symbol: '000858.SZ', loadedTopics: {} }),
    getRoute: () => ({ page: 'assets', asset: '000858.SZ' }),
    isAssetDetail: () => true,
    onLoadTopic: () => { throw new Error('topic_boom'); },
  });

  assert.equal(ctrl.open('overview'), true);
  const layer = nodes.find((n) => n.id === 'rwb-asset-f9-layer');
  assert.ok(layer);
  assert.equal(layer.hidden, false);
  ctrl.dispose();
});

test('DataHub pages EastMoney disclosures and fetches holders sequentially without Tinysoft contention', async () => {
  const { createAssetDataHubController } = await import('../../app/research_web/ui/asset-datahub.mjs');
  let activeHoldersCalls = 0;
  let maxConcurrentHolders = 0;
  const pagesRequested = [];
  const hub = createAssetDataHubController({
    api: {
      async request(path, { body }) {
        const match = String(path).match(/^\/data\/tools\/([^/]+)\/execute$/);
        const tool = match ? decodeURIComponent(match[1]) : '';
        if (tool === 'search_announcements') {
          const page = body.arguments.page;
          pagesRequested.push(page);
          return {
            data_success: true,
            status: 'snapshot',
            provider: 'ext_eastmoney',
            rows: Array.from({ length: 20 }, (_, i) => ({
              art_code: `AN2026${page}${String(i).padStart(2, '0')}`,
              title: `公告 P${page}-${i}`,
              notice_date: '2026-12-05',
              columns: [{ column_name: '董事会决议' }],
            })),
          };
        }
        if (tool === 'get_stock_holders_events') {
          activeHoldersCalls += 1;
          maxConcurrentHolders = Math.max(maxConcurrentHolders, activeHoldersCalls);
          await new Promise((r) => setTimeout(r, 10));
          activeHoldersCalls -= 1;
          if (body.arguments.dataset === 'latest_top10_summary') {
            return { data_success: true, status: 'complete', rows: [{ report_period: '2026-09-30', top10_pct: 61.8 }] };
          }
          return { data_success: true, status: 'complete', rows: [{ rank: 1, shareholder_name: '宜宾发展控股', share_ratio: 34.43 }] };
        }
        return { data_success: true, status: 'complete', rows: [] };
      },
    },
  });

  hub.state.symbol = '000858.SZ';
  hub.state.assetType = 'stock';
  await hub.loadTopic('announcements');
  assert.deepEqual(pagesRequested, [1]);
  assert.equal(hub.state.data.announcements.length, 20);
  assert.equal(hub.state.data.announcementsHasMore, true);
  assert.ok(hub.state.data.announcements[0].url.includes('data.eastmoney.com/notices/detail/000858/'));

  await hub.loadMoreAnnouncements();
  assert.deepEqual(pagesRequested, [1, 2]);
  assert.equal(hub.state.data.announcements.length, 40);

  await hub.loadTopic('holders');
  assert.equal(maxConcurrentHolders, 1);
  assert.equal(hub.state.data.holdersSummary.top10_pct, 61.8);
  assert.equal(hub.state.data.holdersDetails.length, 1);

  const repWindows = [];
  const repHub = createAssetDataHubController({
    api: {
      async request(path, { body }) {
        if (String(path).includes('search_research_reports')) {
          repWindows.push([body.arguments.start_date, body.arguments.end_date]);
          const idx = repWindows.length;
          return {
            data_success: true,
            status: 'snapshot',
            rows: [{ id: `rep-${idx}`, title: `五粮液研报 #${idx}`, published_at: body.arguments.end_date }],
          };
        }
        return { data_success: true, status: 'complete', rows: [] };
      },
    },
  });
  repHub.state.symbol = '000858.SZ';
  repHub.state.assetType = 'stock';
  await repHub.loadTopic('research');
  assert.equal(repWindows.length, 2);
  assert.equal(repHub.state.data.research.length, 2);
  assert.equal(repHub.state.data.researchDaysLoaded, 60);
  await repHub.loadMoreResearch();
  assert.equal(repWindows.length, 3);
  assert.equal(repHub.state.data.research.length, 3);
  assert.equal(repHub.state.data.researchDaysLoaded, 90);
});

test('buildF9MarginChartOption and buildF9FinancialsChartOption build valid dual-axis ECharts options', async () => {
  const { buildF9MarginChartOption, buildF9FinancialsChartOption, renderF9SubTabMarkup } = await import('../../app/research_web/ui/asset-f9-view.mjs');
  const marginOpt = buildF9MarginChartOption([
    { date: '2026-12-04', financing_balance: 4888514606, financing_buy: 238474180, financing_repay: 222044691, securities_lending_volume: 803470 },
    { date: '2026-12-03', financing_balance: 4872085117, financing_buy: 210000000, financing_repay: 205000000, securities_lending_volume: 790000 },
  ]);
  assert.deepEqual(marginOpt.xAxis.data, ['2026-12-03', '2026-12-04']);
  assert.equal(marginOpt.yAxis.length, 2);
  assert.equal(marginOpt.series.length, 2);
  assert.equal(marginOpt.series[0].yAxisIndex, 0);
  assert.equal(marginOpt.series[1].yAxisIndex, 1);
  assert.match(marginOpt.tooltip.formatter([{ dataIndex: 1 }]), /融资净买入/);

  const finRows = [
    { REPORTDATE: '2026-09-30', TOTAL_OPERATE_INCOME: 328.58e8, PARENT_NETPROFIT: 97.11e8, WEIGHTAVG_ROE: 8.09 },
    { REPORTDATE: '2025-12-31', TOTAL_OPERATE_INCOME: 405.29e8, PARENT_NETPROFIT: 89.54e8, WEIGHTAVG_ROE: 6.89 },
    { REPORTDATE: '2024-12-31', TOTAL_OPERATE_INCOME: 891.75e8, PARENT_NETPROFIT: 318.53e8, WEIGHTAVG_ROE: 23.35 },
  ];
  const finAll = buildF9FinancialsChartOption(finRows, {}, 'all');
  assert.equal(finAll.xAxis.data.length, 3);
  assert.equal(finAll.series.length, 3);
  assert.equal(finAll.series[2].type, 'line');
  assert.equal(finAll.series[2].yAxisIndex, 1);

  const finFy = buildF9FinancialsChartOption(finRows, {}, 'fy');
  assert.equal(finFy.xAxis.data.length, 2);
  assert.match(renderF9SubTabMarkup('financials', { financials: finRows }, { finPeriod: 'fy' }), /data-f9-chart="financials"/);
  assert.match(renderF9SubTabMarkup('capital', { margin: [{ date: '2026-12-04', financing_balance: 48e8, securities_lending_volume: 80e4 }] }), /data-f9-chart="margin"/);
});

test('multi-asset engine detects asset types, loads index K-line & fund NAV trendline, and adapts F9 tabs', async () => {
  const {
    createAssetDataHubController,
    detectAssetType,
    normalizeNavRows,
    searchMultiAssetCatalog,
  } = await import('../../app/research_web/ui/asset-datahub.mjs');
  const { buildMarketChartOption, renderMarketTerminal } = await import('../../app/research_web/ui/asset-chart.mjs');
  const { buildF9ViewModel, renderF9OverviewMarkup, renderF9SubTabMarkup, tabsForAssetType } = await import('../../app/research_web/ui/asset-f9-view.mjs');

  assert.equal(detectAssetType('600519.SH'), 'stock');
  assert.equal(detectAssetType('000300.SH'), 'index');
  assert.equal(detectAssetType('HSI'), 'index');
  assert.equal(detectAssetType('510300.SH'), 'etf');
  assert.equal(detectAssetType('110011.OF'), 'fund');
  assert.equal(detectAssetType('113050.SH'), 'bond');
  assert.equal(detectAssetType('113052.SH'), 'bond');
  assert.equal(detectAssetType('AU9999'), 'commodity');
  assert.equal(detectAssetType('XAUUSD'), 'commodity');
  assert.equal(detectAssetType('XAGUSD'), 'commodity');
  assert.equal(detectAssetType('WTI'), 'commodity');
  assert.equal(detectAssetType('BRENT'), 'commodity');
  assert.equal(detectAssetType('LMECU'), 'commodity');
  assert.equal(detectAssetType('SHAU'), 'commodity');
  assert.equal(detectAssetType('AU0'), 'futures');
  assert.equal(detectAssetType('IF0'), 'futures');
  assert.equal(detectAssetType('TL0'), 'futures');
  assert.equal(detectAssetType('AU2506'), 'futures');

  assert.equal(searchMultiAssetCatalog('伦敦金')[0].asset, 'XAUUSD');
  assert.equal(searchMultiAssetCatalog('伦敦金')[0].asset_type, 'commodity');
  assert.ok(searchMultiAssetCatalog('XAU').some((x) => x.asset === 'XAUUSD' && x.asset_type === 'commodity'));
  assert.ok(searchMultiAssetCatalog('原油').some((x) => x.asset === 'WTI' && x.asset_type === 'commodity'));
  assert.ok(searchMultiAssetCatalog('伦铜').some((x) => x.asset === 'LMECU' && x.asset_type === 'commodity'));
  assert.ok(searchMultiAssetCatalog('沪金').some((x) => x.asset === 'AU0' && x.asset_type === 'futures'));

  const hs300Hits = searchMultiAssetCatalog('沪深300');
  assert.ok(hs300Hits.some((x) => x.asset === '000300.SH' && x.asset_type === 'index'));
  assert.ok(hs300Hits.some((x) => x.asset === '510300.SH' && x.asset_type === 'etf'));
  assert.ok(searchMultiAssetCatalog('512880').some((x) => x.asset === '512880.SH' && x.asset_type === 'etf'));

  const navBars = normalizeNavRows([
    { date: '2026-12-04', unit_nav: 4.081, cumulative_nav: 1.84, daily_change_pct: 0.42 },
    { date: '2026-12-07', unit_nav: 4.0695, cumulative_nav: 1.836, daily_change_pct: -0.29 },
  ], '510300.SH');
  assert.equal(navBars.length, 2);
  assert.equal(navBars[1].close, 4.0695);
  assert.equal(navBars[1].lineOnly, true);

  const lineOpt = buildMarketChartOption(navBars, { panels: ['macd'] }, { assetType: 'etf', chartMode: 'line', hideChipPanel: true });
  assert.equal(lineOpt.series[0].type, 'line');
  assert.equal(lineOpt.series[0].name, '单位净值');
  const lineHtml = renderMarketTerminal(navBars, { panels: ['macd'] }, { assetType: 'etf', chartMode: 'line', hideChipPanel: true });
  assert.match(lineHtml, /is-no-chips/);
  assert.match(lineHtml, /单位净值/);
  assert.doesNotMatch(lineHtml, /asset-chip-panel/);

  assert.deepEqual(tabsForAssetType('etf').map((t) => t.id), ['overview', 'holdings', 'distributions', 'materials']);
  assert.deepEqual(tabsForAssetType('index').map((t) => t.id), ['overview', 'materials']);

  const fundHub = createAssetDataHubController({
    api: {
      async request(path, { body }) {
        const tool = String(path).split('/tools/')[1]?.split('/')[0];
        if (tool === 'get_fund_detail' && body.arguments.dataset === 'nav') {
          return { data_success: true, status: 'complete', provider: 'eastmoney_fund', rows: [
            { date: '2026-12-04', unit_nav: 4.081, cumulative_nav: 1.84, daily_change_pct: 0.42 },
            { date: '2026-12-07', unit_nav: 4.0695, cumulative_nav: 1.836, daily_change_pct: -0.29 },
          ] };
        }
        if (tool === 'get_fund_detail' && body.arguments.dataset === 'profile') {
          return { data_success: true, status: 'snapshot', provider: 'eastmoney_fund', rows: [
            { field: '基金简称', value: '沪深300ETF' },
            { field: '基金类型', value: '指数型-股票' },
            { field: '跟踪标的', value: '沪深300指数' },
          ] };
        }
        if (tool === 'get_fund_detail' && body.arguments.dataset === 'holdings') {
          return { data_success: true, status: 'snapshot', provider: 'eastmoney_fund', rows: [
            { report_period: '2026-09-30', '股票代码': '300308', '股票名称': '中际旭创', '占净值 比例': '3.56%', '持股数 （万股）': '470.63', '持仓市值 （万元）': '180000' },
          ] };
        }
        return { data_success: true, status: 'complete', rows: [] };
      },
    },
  });
  await fundHub.activate({ asset: '510300.SH', assetType: 'etf', assetView: 'overview' });
  assert.equal(fundHub.state.data.chartMode, 'line');
  assert.equal(fundHub.state.data.klineRows.length, 2);
  assert.equal(fundHub.state.data.fundHoldings.length, 1);

  const f9Model = buildF9ViewModel(fundHub.state.data, '510300.SH');
  assert.equal(f9Model.assetTypeBadge, 'ETF');
  assert.equal(f9Model.price, '4.0695');
  assert.match(renderF9OverviewMarkup(f9Model), /前十大重仓股/);
  const holdingsHtml = renderF9SubTabMarkup('holdings', fundHub.state.data);
  assert.match(holdingsHtml, /300308\.SZ/);
  assert.match(holdingsHtml, /中际旭创/);
});

test('computeSevenDimensionResonance scores available DataHub dimensions and marks missing dimensions honestly', async () => {
  const { computeSevenDimensionResonance, renderF9SubTabMarkup } = await import('../../app/research_web/ui/asset-f9-view.mjs');
  const emptyRes = computeSevenDimensionResonance({});
  assert.equal(emptyRes.composite, null);
  assert.equal(emptyRes.scoredCount, 0);
  assert.ok(emptyRes.dims.every((d) => d.score === null && d.status === '待取得'));

  const klineRows = Array.from({ length: 65 }, (_, i) => ({
    date: `2026-09-${String((i % 28) + 1).padStart(2, '0')}`,
    open: 50 + i * 0.25,
    high: 51 + i * 0.25,
    low: 49.5 + i * 0.25,
    close: 50.5 + i * 0.25,
    volume: 100000 + i * 1500,
  }));
  const fullDh = {
    quote: { close: 66.5, pe_ttm: 18.5, pb: 2.3 },
    klineRows,
    financials: [{ TOTALOPERATEREVETZ: 24.5, PARENTNETPROFITTZ: 28.2, ROEJQ: 19.4, XSMLL: 48.0 }],
    fundFlow: [{ main_net_inflow: 85000000 }, { main_net_inflow: 42000000 }],
    margin: [{ rzye: 10e8 }, { rzye: 10.4e8 }],
    announcements: [{ title: '关于股份回购进展公告' }, { title: '2026年半年度分红派息实施公告' }],
    research: [{ title: '业绩超预期点评' }, { title: '深度跟踪报告' }, { title: '维持买入评级' }, { title: '渠道调研纪要' }],
  };
  const res = computeSevenDimensionResonance(fullDh);
  assert.equal(res.scoredCount, 7);
  assert.ok(res.composite >= 65 && res.composite <= 98);
  const html = renderF9SubTabMarkup('resonance', fullDh);
  assert.match(html, /综合分 \d+/);
  assert.doesNotMatch(html, /模型算法待接入/);
});

test('F9 renders F10 operations highlights in overview/materials and sell-side consensus/ratings/surveys in research', async () => {
  const { buildF9ViewModel, renderF9OverviewMarkup, renderF9SubTabMarkup } = await import('../../app/research_web/ui/asset-f9-view.mjs');
  const dh = {
    symbol: '000858.SZ',
    assetType: 'stock',
    quote: { name: '五粮液', close: 77.0, yclose: 76.59 },
    profile: { ORG_NAME: '宜宾五粮液股份有限公司', ORG_PROFILE: '白酒龙头企业' },
    operations: [
      { KEY_CLASSIF: '主营业务', KEYWORD: '白酒生产和销售', MAINPOINT_CONTENT: '五粮春与五粮醇梯队清晰', IS_POINT: '0' },
      { KEY_CLASSIF: '核心竞争力', KEYWORD: '产区优势', MAINPOINT_CONTENT: '宜宾产区生态酿造优势', IS_POINT: '1' },
    ],
    consensusExpect: {
      price: 77.0,
      target_price: 98.5,
      target_upside_pct: 27.92,
      rating_code: 1,
      calc_date: '2026-12-09',
      eps_consensus: { '2026': 7.5, '2027': 8.4 },
      profit_consensus: { '2026': 291.2, '2027': 326.1 },
    },
    consensusRating: [{ title: '渠道库存出清点评', org: '中信证券', rating: '买入', target_price: 102.0, published_at: '2026-12-08' }],
    consensusInvestor: [{ title: '12月机构调研纪要', org: '公司IR', published_at: '2026-12-07' }],
    consensusInteraction: [{ title: '春节备货进度如何', org: '互动易', published_at: '2026-12-06' }],
    research: [{ title: '五粮液点评', publisher: '中信证券', document_date: '2026-12-08' }],
  };

  const model = buildF9ViewModel(dh, '000858.SZ');
  assert.equal(model.operationsHighlights.length, 2);
  assert.equal(model.operationsHighlights[0].isPoint, true); // IS_POINT='1' prioritized first

  const overviewHtml = renderF9OverviewMarkup(model);
  assert.match(overviewHtml, /核心竞争力/);
  assert.match(overviewHtml, /产区优势/);

  const materialsHtml = renderF9SubTabMarkup('materials', dh);
  assert.match(materialsHtml, /经营要点与核心竞争力/);
  assert.match(materialsHtml, /宜宾产区生态酿造优势/);

  const researchHtml = renderF9SubTabMarkup('research', dh);
  assert.match(researchHtml, /卖方一致预期与盈利预测/);
  assert.match(researchHtml, /98\.50/);
  assert.match(researchHtml, /券商评级与目标价/);
  assert.match(researchHtml, /中信证券/);
  assert.match(researchHtml, /机构调研纪要/);
  assert.match(researchHtml, /互动易问答/);

  const quietHtml = renderF9SubTabMarkup('research', { ...dh, consensusExpect: null, consensusRating: [], consensusInvestor: [], consensusInteraction: [], consensusQuietHours: true });
  assert.match(quietHtml, /夜间静默时段/);
});

test('createAssetF9Controller avoids full-page innerHTML wipes, preserves scroll, and keeps ECharts alive on live quote ticks', () => {
  const createRichNode = (tag) => {
    let htmlValue = '';
    const classes = new Set();
    const attrs = new Map();
    const node = {
      tagName: tag.toUpperCase(),
      id: '',
      hidden: true,
      scrollTop: 0,
      style: {},
      parentNode: null,
      children: [],
      listeners: new Map(),
      innerHtmlWrites: 0,
      textContent: '',
      get className() {
        return [...classes].join(' ');
      },
      set className(val) {
        classes.clear();
        for (const cls of String(val || '').split(/\s+/).filter(Boolean)) classes.add(cls);
      },
      classList: {
        add(cls) { classes.add(cls); },
        remove(cls) { classes.delete(cls); },
        contains(cls) { return classes.has(cls); },
        toggle(cls, on) {
          const next = on === undefined ? !classes.has(cls) : Boolean(on);
          if (next) classes.add(cls);
          else classes.delete(cls);
          return next;
        },
      },
      get innerHTML() {
        return htmlValue;
      },
      set innerHTML(val) {
        htmlValue = String(val || '');
        node.innerHtmlWrites += 1;
        // Parse lightweight hooks needed for in-place patching verification
        if (node.id === 'rwb-asset-pinned-bar') {
          node._barPrice = { className: 'rwb-f9-price tone-up', textContent: '' };
          node._barDelta = { className: 'rwb-f9-delta tone-up', textContent: '' };
          node._barStamp = { className: 'rwb-f9-stamp', textContent: '' };
        }
        if (classes.has('rwb-f9-body')) {
          const kvMatches = [...htmlValue.matchAll(/<div class="rwb-f9-kv-row"><span class="rwb-f9-kv-k">([^<]+)<\/span><strong class="([^"]+)">([^<]+)<\/strong><\/div>/g)];
          node._kvRows = kvMatches.map((m) => ({
            _k: { textContent: m[1] },
            _v: { className: m[2], textContent: m[3] },
            querySelector(sel) {
              if (sel === '.rwb-f9-kv-k') return this._k;
              if (sel === '.rwb-f9-kv-v') return this._v;
              return null;
            },
          }));
          node._kvGrid = htmlValue.includes('data-f9-kv-grid="1"')
            ? {
                innerHTML: '',
                querySelectorAll(sel) {
                  return sel === '.rwb-f9-kv-row' ? node._kvRows : [];
                },
              }
            : null;
          const chartMatch = htmlValue.match(/data-f9-chart="([^"]+)"/);
          node._chartTarget = chartMatch
            ? { getAttribute: (attr) => (attr === 'data-f9-chart' ? chartMatch[1] : null) }
            : null;
        }
      },
      appendChild(child) {
        child.parentNode = node;
        node.children.push(child);
        return child;
      },
      querySelector(sel) {
        if (node.id === 'rwb-asset-pinned-bar') {
          if (sel === '.rwb-f9-price') return node._barPrice || null;
          if (sel === '.rwb-f9-delta') return node._barDelta || null;
          if (sel === '.rwb-f9-stamp') return node._barStamp || null;
        }
        if (sel === '[data-f9-kv-grid]') return node._kvGrid || null;
        if (sel === '[data-f9-chart]') {
          if (node._chartTarget) return node._chartTarget;
          for (const ch of node.children) {
            const found = ch.querySelector?.(sel);
            if (found) return found;
          }
        }
        return null;
      },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.get(k) ?? null; },
      getBoundingClientRect: () => ({ height: 38 }),
      addEventListener(type, fn) { this.listeners.set(type, fn); },
      removeEventListener(type) { this.listeners.delete(type); },
      remove() { node.parentNode = null; node.removed = true; },
    };
    return node;
  };

  const nodes = [];
  const doc = {
    getElementById: () => null,
    querySelector: () => null,
    addEventListener() {},
    removeEventListener() {},
    createElement(tag) {
      const n = createRichNode(tag);
      nodes.push(n);
      return n;
    },
    body: {
      classList: {
        set: new Set(),
        add(c) { this.set.add(c); },
        remove(c) { this.set.delete(c); },
        toggle(c, on) { if (on) this.set.add(c); else this.set.delete(c); },
      },
      appendChild(el) { el.parentNode = this; return el; },
    },
  };

  let chartInitCount = 0;
  let chartSetOptionCount = 0;
  let chartDisposeCount = 0;
  let themeTextColor = '#111111';
  const win = {
    addEventListener() {},
    removeEventListener() {},
    getComputedStyle: () => ({
      getPropertyValue: (prop) => (prop === '--text' ? themeTextColor : '#888888'),
    }),
    echarts: {
      init() {
        chartInitCount += 1;
        return {
          setOption() { chartSetOptionCount += 1; },
          resize() {},
          dispose() { chartDisposeCount += 1; },
        };
      },
    },
  };

  let snap = sampleSnapshot();
  const ctrl = createAssetF9Controller({
    getSnapshot: () => snap,
    getRoute: () => ({ page: 'assets', asset: '600519.SH' }),
    isAssetDetail: () => true,
    getMainEl: () => ({ getBoundingClientRect: () => ({ top: 44, left: 68, width: 1200, height: 700 }) }),
    getWatchlists: () => [{ id: 'wl-1', name: '核心消费', items: [{ asset: '600519.SH' }] }],
    doc,
    win,
  });

  ctrl.open('overview');
  const bar = nodes.find((n) => n.id === 'rwb-asset-pinned-bar');
  const layer = nodes.find((n) => n.id === 'rwb-asset-f9-layer');
  const tabsNav = layer.children.find((n) => n.className.includes('rwb-f9-tabs'));
  const bodyEl = layer.children.find((n) => n.className.includes('rwb-f9-body'));
  assert.ok(bar && tabsNav && bodyEl);
  assert.equal(bar.innerHtmlWrites, 1);
  assert.equal(tabsNav.innerHtmlWrites, 1);
  assert.equal(bodyEl.innerHtmlWrites, 1);
  assert.equal(bodyEl.classList.contains('is-f9-live-update'), false);

  // User scrolls down while viewing F9 overview
  bodyEl.scrollTop = 260;

  // Simulate 5s live quote tick (price & turnover change, everything else unchanged)
  snap = {
    ...snap,
    quote: { ...snap.quote, 最新价: 1538.4, 成交额: 67.2e8 },
  };
  ctrl.sync();
  assert.equal(bar.innerHtmlWrites, 1, 'pinned bar patches price in place instead of rewriting innerHTML');
  assert.equal(bar.querySelector('.rwb-f9-price').textContent, '1538.40');
  assert.equal(tabsNav.innerHtmlWrites, 1, 'tabs nav stays untouched on quote tick');
  assert.equal(bodyEl.innerHtmlWrites, 1, 'overview body patches key stats in place without rewriting innerHTML');
  assert.equal(bodyEl.scrollTop, 260, 'scroll position is preserved across live quote ticks');
  const turnoverRow = bodyEl._kvRows.find((r) => r._k.textContent === '成交额');
  assert.equal(turnoverRow._v.textContent, '67.20亿');

  // Redundant sync with identical snapshot is a complete no-op
  ctrl.sync();
  assert.equal(bar.innerHtmlWrites, 1);
  assert.equal(bodyEl.innerHtmlWrites, 1);

  // Background news update on same overview tab preserves scrollTop and suppresses entrance animation replay
  snap = {
    ...snap,
    news: [{ id: 'n3', title: '盘中快讯更新', publisher: '财联社', published_at: '2026-12-07' }, ...snap.news],
  };
  ctrl.sync();
  assert.equal(bodyEl.innerHtmlWrites, 2);
  assert.equal(bodyEl.scrollTop, 260);
  assert.equal(bodyEl.classList.contains('is-f9-live-update'), true);

  // Switching to financials tab clears live-update flag, resets scrollTop, and mounts ECharts once
  ctrl.open('financials');
  assert.equal(bodyEl.classList.contains('is-f9-live-update'), false);
  assert.equal(bodyEl.scrollTop, 0);
  assert.equal(chartInitCount, 1);
  assert.equal(chartDisposeCount, 0);

  // Live quote ticks on financials tab do NOT rewrite DOM or recreate ECharts
  bodyEl.scrollTop = 180;
  snap = { ...snap, quote: { ...snap.quote, 最新价: 1541.2, 成交额: 68.5e8 } };
  ctrl.sync();
  assert.equal(bodyEl.scrollTop, 180);
  assert.equal(chartInitCount, 1);
  assert.equal(chartDisposeCount, 0);
  assert.equal(chartSetOptionCount, 1);

  // Theme switch updates ECharts option in-place without disposing or rewriting body
  themeTextColor = '#f4f4f8';
  ctrl.sync();
  assert.equal(chartInitCount, 1);
  assert.equal(chartDisposeCount, 0);
  assert.equal(chartSetOptionCount, 2);

  ctrl.dispose();
});

test('F9 pit tab renders strictly-PIT diagnosis, pattern bubbles, wave attribution, valuation & holder tables', () => {
  const unavailHtml = renderF9SubTabMarkup('pit', { symbol: '300308.SZ', pitInsights: { available: false } });
  assert.ok(unavailHtml.includes('未检测到本地外置盘 PIT 分析仓'));

  const loadingHtml = renderF9SubTabMarkup('pit', { symbol: '300308.SZ', pitLoading: true });
  assert.ok(loadingHtml.includes('rwb-inline-skel-rows'));

  const pitHtml = renderF9SubTabMarkup('pit', {
    symbol: '300308.SZ',
    pitInsights: {
      available: true,
      found: true,
      symbol: '300308.SZ',
      as_of_date: '2026-12-11',
      headline_status: '情绪退潮/上方套牢沉重',
      headline_tone: 'danger',
      market_context: { regime: 'bear', fan_rotation_speed: 80.0 },
      three_horizon_verdict: {
        short_term_1_15d: '短期超卖',
        medium_term_1_6m: '上方套牢重',
        long_term_6m_2y: '长期基本面优异',
      },
      key_pit_metrics: {
        chip_profit_pct: 23.6,
        chip_overhead_pressure_pct: 40.5,
        chip_conc90_pct: 41.1,
        recent_30d_lhb_hits: 2,
        latest_pit_yoy_ni_pct: 218.3,
        latest_pit_roe_pct: 35.8,
        pe_ttm: 18.9,
        pb_mrq: 5.18,
        ma20: 434.8,
        ma60: 604.95,
      },
      recent_patterns: [
        {
          trade_date: '2026-12-11',
          pattern_id: 'kdj_oversold_golden_cross',
          name: 'KDJ超卖低位金叉',
          direction: 'bullish',
          sample_count: 12065,
          hist_60d_win_pct: 50.5,
          barrier_success_pct: 28.9,
          barrier_fail_pct: 53.1,
        },
      ],
      action_and_risk_plan: { suggested_action: '等待站稳 MA60', position_cap: '0% 观望' },
      waves: {
        total_waves: 1,
        trend_waves: [
          {
            t_start: '2026-01-01',
            t_end: '2026-07-01',
            trading_days: 120,
            ret_total_pct: 85.0,
            ret_alpha_pct: 60.0,
            capital_type: 'institution_trend',
            drivers: ['戴维斯双击'],
          },
        ],
        short_impulse_waves: [],
      },
      valuation_history: [{ trade_date: '2026-11-30', close: 420.0, pe_ttm: 19.0, pb_mrq: 5.2, ps_ttm: 6.0 }],
      holder_history: [{ stat_date: '2026-09-30', available_at: '2026-10-25', holder_count: 85000, holder_chg_pct: -6.2 }],
      disclaimer: 'PIT实证参考',
    },
  });
  assert.ok(pitHtml.includes('40.5%'));
  assert.ok(pitHtml.includes('KDJ超卖低位金叉'));
  assert.ok(pitHtml.includes('戴维斯双击'));
  assert.ok(pitHtml.includes('85,000'));
  assert.ok(pitHtml.includes('+218.3%'));
});

test('computeSevenDimensionResonance backfills missing live dimensions from PIT warehouse and renders wiki Era slot', async () => {
  const { computeSevenDimensionResonance, renderF9SubTabMarkup } = await import(
    '../../app/research_web/ui/asset-f9-view.mjs'
  );
  const pitPayload = {
    available: true,
    found: true,
    symbol: '300308.SZ',
    as_of_date: '2026-12-11',
    seven_dim_resonance: {
      composite_score: 74,
      scored_count: 7,
      total_count: 7,
      dimensions: {
        fundamental: { id: 'fundamental', score: 82, stance: 'bullish', evidence: 'PIT ROE 35.0% · PE 22.0' },
        prosperity: { id: 'prosperity', score: 78, stance: 'bullish', evidence: '通信20日 +12.4%' },
        capital: { id: 'capital', score: 71, stance: 'bullish', evidence: '获利筹码 72.0% · 套牢压制 18.0%' },
        policy: { id: 'policy', score: 66, stance: 'bullish', evidence: 'PIT 财报窗口 2026-10-25' },
        sentiment: { id: 'sentiment', score: 70, stance: 'bullish', evidence: '20日 +11.2%' },
        technical: { id: 'technical', score: 80, stance: 'bullish', evidence: '站稳 MA20/MA60 · 形态 VCP' },
        macro_risk: { id: 'macro_risk', score: 69, stance: 'bullish', evidence: '大盘 range · 60日最大回撤 -9.2%' },
      },
    },
    wiki_era_slot: {
      status: 'reserved',
      slot: 'research_wiki_era',
      era_id: '2024_2026',
      summary: null,
      note: '预留右脑 research-wiki Era 逻辑插槽',
    },
  };

  const res = computeSevenDimensionResonance({ pitInsights: pitPayload });
  assert.equal(res.scoredCount, 7);
  assert.equal(res.pitBackfilledCount, 7);
  assert.equal(res.pitAsOfDate, '2026-12-11');
  assert.equal(res.dims.find((d) => d.id === 'fundamental').source, 'pit');
  assert.equal(res.dims.find((d) => d.id === 'fundamental').score, 82);

  const html = renderF9SubTabMarkup('resonance', { pitInsights: pitPayload });
  assert.ok(html.includes('PIT仓'));
  assert.ok(html.includes('data-f9-wiki-era-slot="1"'));
  assert.ok(html.includes('Era 2024_2026'));
});
