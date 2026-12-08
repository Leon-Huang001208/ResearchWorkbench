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
  assert.ok(resHtml.includes('量化评分待接入'));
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
  winListeners.get('keydown')?.({ key: 'F9', target: {}, preventDefault() { prevented = true; } });
  const layer = nodes.find((n) => n.id === 'rwb-asset-f9-layer');
  assert.equal(prevented, true);
  assert.equal(ctrl.getMode(), 'f9');
  assert.equal(layer.hidden, false);
  assert.equal(layer.style.top, '82px');
  assert.equal(doc.body.classList.set.has('rwb-asset-f9-open'), true);
  assert.deepEqual(loadedTopics, ['news', 'announcements', 'holders']);

  // Switching to resonance modal via top pinned bar opens dialog without triggering DataHub topic load
  assert.ok(bar.innerHTML.includes('七维共振'));
  bar.listeners.get('click')?.({
    target: { closest: (sel) => (sel === '[data-f9-resonance-open]' ? {} : null) },
  });
  const resModal = nodes.find((n) => n.id === 'rwb-asset-resonance-modal');
  assert.ok(resModal);
  assert.equal(resModal.hidden, false);
  assert.ok(resModal.innerHTML.includes('七维共振量化评分'));
  assert.deepEqual(loadedTopics, ['news', 'announcements', 'holders']);
  // Esc closes resonance modal first while keeping F9 layer open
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
        if (toolName === 'get_stock_news') {
          return { data_success: true, status: 'complete', rows: [{ title: '五粮液新闻', publish_time: '2026-12-07' }] };
        }
        if (toolName === 'get_company_announcements') {
          return { data_success: true, status: 'complete', rows: [{ title: '五粮液公告', notice_date: '2026-12-07' }] };
        }
        if (toolName === 'get_stock_equity_holders') {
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

  assert.ok(calledTools.includes('get_stock_news'));
  assert.ok(calledTools.includes('get_company_announcements'));
  assert.ok(calledTools.includes('get_stock_equity_holders'));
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
        if (tool === 'get_stock_disclosure') {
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
        if (tool === 'get_stock_equity_holders') {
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
  assert.equal(detectAssetType('AU9999'), 'commodity');
  assert.equal(detectAssetType('AU2506'), 'futures');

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
        if (tool === 'get_fund_info') {
          return { data_success: true, status: 'snapshot', provider: 'eastmoney_fund', rows: [
            { field: '基金简称', value: '沪深300ETF' },
            { field: '基金类型', value: '指数型-股票' },
            { field: '跟踪标的', value: '沪深300指数' },
          ] };
        }
        if (tool === 'get_fund_holdings') {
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
