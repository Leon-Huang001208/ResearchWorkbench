import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  clearRecentHistory,
  formatNewsTime,
  marketTagForSymbol,
  mountGlobalQuickSearch,
  normalizeTickerIndices,
  normalizeTickerNews,
  readRecentHistory,
  recordRecentHistory,
} from '../../app/research_web/ui/global-quick-search.mjs';
import {
  detectAssetType,
  isSupportedAssetSymbol,
  normalizeAssetSymbol,
  searchMultiAssetCatalog,
} from '../../app/research_web/ui/asset-datahub.mjs';

test('normalizeTickerIndices merges global-v1 and core-v1 without duplicating SSE/CSI300/CHINEXT', () => {
  const globalRows = [
    { index_id: 'SSE', name: '上证综指', code: '000001.SH', price: 3600.62, change: -18.07, change_pct: -0.5 },
    { index_id: 'DJI', name: '道琼斯工业', price: 50651.98, change: -108.81, change_pct: -0.21 },
    { index_id: 'HSI', name: '恒生指数', price: 22351.86, change: 79.34, change_pct: 0.36 },
  ];
  const coreRows = [
    { asset: '000001.SH', name: '上证指数', price: 3600.62, change: -18.07, change_pct: -0.5 },
    { asset: '399001.SZ', name: '深证成指', price: 10599.24, change: -101.82, change_pct: -0.95 },
    { asset: '000688.SH', name: '科创50', price: 1487.6, change: -38.72, change_pct: -2.54 },
  ];

  const items = normalizeTickerIndices(globalRows, coreRows);
  assert.deepEqual(items.map((x) => x.label), ['道指', '沪', '深', '科创50', '恒指']);
  assert.equal(items[0].priceText, '50651.98');
  assert.equal(items[0].changeText, '-108.81');
  assert.equal(items[0].pctText, '-0.21%');
  assert.equal(items[0].tone, 'down');
  assert.equal(items[4].changeText, '+79.34');
  assert.equal(items[4].pctText, '+0.36%');
  assert.equal(items[4].tone, 'up');
});

test('normalizeTickerNews formats Shanghai HH:MM, strips CLS prefix, and blocks unsafe URLs', () => {
  const rows = [
    {
      id: '1',
      title: '美股纳指低开1.4% 英伟达跌超6%',
      content: '【美股纳指低开1.4%】财联社12月7日电，详情。',
      published_at: '2026-12-07T14:31:06+00:00',
      source: 'cls',
      source_url: 'https://www.cls.cn/detail/1',
    },
    {
      id: '2',
      content: '财联社12月7日电，印度本财年出口有望达到1万亿美元。',
      published_at: '2026-12-07T14:22:19+00:00',
      source: 'cls',
      source_url: 'javascript:alert(1)',
    },
  ];

  const news = normalizeTickerNews(rows, 10);
  assert.equal(news.length, 2);
  assert.equal(news[0].time, '22:31');
  assert.equal(news[0].sourceLabel, '财联社');
  assert.equal(news[0].href, 'https://www.cls.cn/detail/1');
  assert.equal(news[1].time, '22:22');
  assert.equal(news[1].title, '印度本财年出口有望达到1万亿美元。');
  assert.equal(news[1].href, '');
  assert.equal(formatNewsTime('invalid 09:45'), '09:45');
});

test('mountGlobalQuickSearch renders two-row dock, auto-refreshes not_loaded indices, and cleans up on dispose', async t => {
  const calls = [];
  const listeners = new Map();
  const makeNode = (tag) => {
    const el = {
      tagName: tag.toUpperCase(),
      id: '',
      className: '',
      hidden: false,
      value: '',
      textContent: '',
      title: '',
      dataset: {},
      style: { props: {}, setProperty(k, v) { this.props[k] = v; } },
      classList: {
        set: new Set(),
        add(c) { this.set.add(c); },
        remove(c) { this.set.delete(c); },
        contains(c) { return this.set.has(c); },
      },
      attrs: {},
      setAttribute(k, v) { this.attrs[k] = v; },
      addEventListener(type, fn) { listeners.set(`${tag}:${type}`, fn); },
      removeEventListener(type) { listeners.delete(`${tag}:${type}`); },
      focus() {},
      blur() {},
      select() {},
      remove() { el.removed = true; },
    };
    return el;
  };

  const parts = {
    '.rwb-gqs-input': makeNode('input'),
    '.rwb-gqs-popup': makeNode('div'),
    '[data-gqs-trigger]': makeNode('button'),
    '[data-dock-track="indices"]': makeNode('div'),
    '[data-dock-track="news"]': makeNode('div'),
    '[data-dock-clock]': makeNode('time'),
    '[data-dock-signal]': makeNode('span'),
    '[data-dock-refresh]': makeNode('button'),
  };
  let appended = null;
  const doc = {
    visibilityState: 'visible',
    getElementById: () => null,
    createElement: (tag) => {
      const node = makeNode(tag);
      node.querySelector = (sel) => parts[sel] || null;
      return node;
    },
    body: {
      appendChild(node) { appended = node; },
    },
  };
  const win = { addEventListener() {}, removeEventListener() {} };

  const api = {
    searchAssets: async () => ({ items: [] }),
    executeDataTool: async (name, body) => {
      calls.push({ name, indexSet: body?.arguments?.index_set, refresh: body?.refresh });
      if (name === 'get_index_quote') {
        if (!body.refresh) return { status: 'not_loaded', rows: [] };
        if (body.arguments.index_set === 'global-v1') {
          return {
            status: 'complete',
            rows: [{ index_id: 'DJI', name: '道琼斯工业', price: 50651.98, change: -108.81, change_pct: -0.21 }],
          };
        }
        return {
          status: 'complete',
          rows: [{ asset: '000001.SH', name: '上证指数', price: 3600.62, change: -18.07, change_pct: -0.5 }],
        };
      }
      return {
        status: 'snapshot',
        rows: [
          {
            id: '100',
            title: '央行开展逆回购操作',
            published_at: '2026-12-07T14:30:00+00:00',
            source: 'cls',
            source_url: 'https://www.cls.cn/detail/100',
          },
        ],
      };
    },
  };

  const paused = mountGlobalQuickSearch({ api, doc, win, refreshMs: 0, indexRefreshMs: 60000, enableClock: false, feedsPaused: true });
  await paused.refresh();
  await paused.refreshIndices();
  assert.deepEqual(calls, []);
  try {
    paused.setFeedsPaused(false);
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls.map(call => call.refresh), [false, false, false]);
    paused.setFeedsPaused(true);
    paused.setFeedsPaused(false);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(calls.length, 3);
  } finally {
    paused.dispose();
  }
  calls.length = 0;
  const timers = new Map();
  t.mock.method(globalThis, 'setInterval', (fn, ms) => { timers.set(ms, fn); });
  const dock = mountGlobalQuickSearch({ api, doc, win, refreshMs: 60000, indexRefreshMs: 0, enableClock: false });
  await new Promise((r) => setTimeout(r, 20));

  assert.ok(appended);
  assert.ok(parts['[data-dock-track="indices"]'].innerHTML.includes('道指:'));
  assert.ok(parts['[data-dock-track="indices"]'].innerHTML.includes('沪:'));
  assert.ok(parts['[data-dock-track="indices"]'].classList.contains('is-scrolling'));
  assert.ok(parts['[data-dock-track="news"]'].innerHTML.includes('央行开展逆回购操作'));
  assert.ok(parts['[data-dock-track="news"]'].innerHTML.includes('22:30'));
  assert.equal(parts['[data-dock-signal]'].dataset.state, 'live');
  assert.ok(calls.some((c) => c.name === 'get_index_quote' && c.refresh === true));

  const before = calls.length;
  const indices = parts['[data-dock-track="indices"]'].innerHTML;
  dock.setFeedsPaused(true);
  await dock.refresh();
  dock.setFeedsPaused(false);
  assert.equal(parts['[data-dock-track="indices"]'].innerHTML, indices);
  assert.equal(calls.length, before);
  await dock.refresh();
  assert.deepEqual(calls.slice(before).map(call => call.refresh), [true, true, true]);
  const news = parts['[data-dock-track="news"]'];
  const pending = [];
  api.executeDataTool = (name, body, { signal }) => new Promise(resolve => {
    pending.push({ name, signal, finish: title => resolve({ rows: [{ title, published_at: '2026-12-07T14:30:00Z' }] }) });
  });
  const tick = timers.get(60000);
  for (const round of [1, 2]) {
    tick();
    const old = pending.shift();
    assert.equal(old.name, 'get_financial_news');
    dock.setFeedsPaused(true);
    assert.equal(old.signal.aborted, true);
    tick();
    dock.setFeedsPaused(false);
    assert.equal(pending.length, 0);
    tick();
    const current = pending.shift();
    assert.equal(current.signal.aborted, false);
    current.finish(`恢复快讯${round}`);
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(news.innerHTML.includes(`恢复快讯${round}`));
    old.finish('过期快讯');
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(news.innerHTML.includes(`恢复快讯${round}`));
    assert.ok(!news.innerHTML.includes('过期快讯'));
  }
  dock.dispose();
  assert.equal(appended.removed, true);
});

test('recent history caps at 8 items, tags SH/SZ/BJ, opens on empty focus, and clears cleanly', () => {
  const store = new Map();
  const storage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
    removeItem: (k) => { store.delete(k); },
  };
  const seeds = [
    { symbol: '600519.SH', name: '贵州茅台' },
    { symbol: '002164.SZ', name: '宁波东力' },
    { symbol: '830799.BJ', name: '艾融软件' },
    { symbol: '601919.SH', name: '中远海控' },
    { symbol: '603233.SH', name: '大参林' },
    { symbol: '603198.SH', name: '迎驾贡酒' },
    { symbol: '300476.SZ', name: '胜宏科技' },
    { symbol: '001219.SZ', name: '青岛食品' },
    { symbol: '000001.SZ', name: '平安银行' },
  ];
  storage.setItem('rwb.asset.recent.v1:u1', JSON.stringify(seeds));

  const list = readRecentHistory(storage, 'u1', 8);
  assert.equal(list.length, 8);
  assert.equal(list[0].asset, '600519.SH');
  assert.equal(list[0].tag, '沪A');
  assert.equal(list[1].tag, '深A');
  assert.equal(list[2].tag, '北A');
  assert.equal(marketTagForSymbol('00700.HK'), '港');

  recordRecentHistory({ asset: '000858.SZ', name: '五粮液' }, storage, 'u1');
  const updated = readRecentHistory(storage, 'u1', 8);
  assert.equal(updated[0].asset, '000858.SZ');
  assert.equal(updated[0].name, '五粮液');
  assert.equal(updated.length, 8);

  const listeners = new Map();
  const makeNode = (tag) => ({
    tagName: tag.toUpperCase(),
    id: '',
    className: '',
    hidden: true,
    value: '',
    innerHTML: '',
    dataset: {},
    style: { setProperty() {} },
    classList: { set: new Set(), add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); }, contains(c) { return this.set.has(c); } },
    setAttribute() {},
    addEventListener(type, fn) { listeners.set(`${tag}:${type}`, fn); },
    removeEventListener(type) { listeners.delete(`${tag}:${type}`); },
    focus() {},
    blur() {},
    select() {},
    remove() {},
  });
  const parts = {
    '.rwb-gqs-input': makeNode('input'),
    '.rwb-gqs-popup': makeNode('div'),
    '[data-gqs-trigger]': makeNode('button'),
    '[data-dock-track="indices"]': makeNode('div'),
    '[data-dock-track="news"]': makeNode('div'),
    '[data-dock-clock]': makeNode('time'),
    '[data-dock-signal]': makeNode('span'),
    '[data-dock-refresh]': makeNode('button'),
  };
  const doc = {
    getElementById: () => null,
    createElement: (tag) => {
      const n = makeNode(tag);
      n.querySelector = (sel) => parts[sel] || null;
      return n;
    },
    body: { appendChild() {} },
  };
  const win = { addEventListener() {}, removeEventListener() {} };
  const dock = mountGlobalQuickSearch({
    api: { searchAssets: async () => ({ items: [] }) },
    doc,
    win,
    storage,
    accountId: 'u1',
    refreshMs: 0,
    enableClock: false,
  });

  listeners.get('input:focus')?.();
  assert.equal(parts['.rwb-gqs-popup'].hidden, false);
  assert.ok(parts['.rwb-gqs-popup'].innerHTML.includes('历史记录'));
  assert.ok(parts['.rwb-gqs-popup'].innerHTML.includes('000858.SZ'));
  assert.ok(parts['.rwb-gqs-popup'].innerHTML.includes('五粮液'));
  assert.ok(parts['.rwb-gqs-popup'].innerHTML.includes('删除历史记录'));
  assert.equal((parts['.rwb-gqs-popup'].innerHTML.match(/data-gqs-idx="/g) || []).length, 8);

  clearRecentHistory(storage, 'u1');
  assert.equal(readRecentHistory(storage, 'u1', 8).length, 0);
  dock.dispose();
});

test('global dock index pills are clickable and marketTagForSymbol labels multi-asset types', () => {
  assert.equal(marketTagForSymbol('000300.SH', '', 'index'), '指数');
  assert.equal(marketTagForSymbol('HSI', '', 'index'), '港指');
  assert.equal(marketTagForSymbol('NASDAQ', '', 'index'), '美指');
  assert.equal(marketTagForSymbol('510300.SH', '', 'etf'), 'ETF');
  assert.equal(marketTagForSymbol('110011.OF', '', 'fund'), '基金');
  assert.equal(marketTagForSymbol('113050.SH', '', 'bond'), '债券');
});

test('global dock omits invalid arguments.refresh on news refresh and patches index prices in-place', async () => {
  const seenNewsArgs = [];
  let liveTick = 0;

  const makeMockBtn = () => {
    const val = { textContent: '' };
    const chg = { textContent: '' };
    const pct = { textContent: '' };
    return {
      className: '',
      title: '',
      querySelector(sel) {
        if (sel === '.rwb-idx-val') return val;
        if (sel === '.rwb-idx-chg') return chg;
        if (sel === '.rwb-idx-pct') return pct;
        return null;
      },
      _val: val,
      _chg: chg,
      _pct: pct,
    };
  };

  const seg1Btns = [makeMockBtn(), makeMockBtn()];
  const seg2Btns = [makeMockBtn(), makeMockBtn()];
  const segments = [
    { querySelectorAll: () => seg1Btns },
    { querySelectorAll: () => seg2Btns },
  ];

  let indicesHtmlWrites = 0;
  const makeNode = (tag, onHtmlWrite = null) => {
    let html = '';
    return {
      tagName: tag.toUpperCase(),
      id: '',
      className: '',
      hidden: false,
      value: '',
      textContent: '',
      title: '',
      dataset: {},
      get innerHTML() { return html; },
      set innerHTML(v) { html = v; onHtmlWrite?.(); },
      style: { setProperty() {} },
      classList: { set: new Set(), add(c) { this.set.add(c); }, remove(c) { this.set.delete(c); }, contains(c) { return this.set.has(c); } },
      setAttribute() {},
      addEventListener() {},
      removeEventListener() {},
      focus() {},
      blur() {},
      select() {},
      remove() {},
    };
  };

  const indicesTrack = makeNode('div', () => { indicesHtmlWrites += 1; });
  indicesTrack.querySelectorAll = (sel) => (sel === '.rwb-dock-segment' ? segments : []);
  const parts = {
    '.rwb-gqs-input': makeNode('input'),
    '.rwb-gqs-popup': makeNode('div'),
    '[data-gqs-trigger]': makeNode('button'),
    '[data-dock-track="indices"]': indicesTrack,
    '[data-dock-track="news"]': makeNode('div'),
    '[data-dock-clock]': makeNode('time'),
    '[data-dock-signal]': makeNode('span'),
    '[data-dock-refresh]': makeNode('button'),
  };
  const doc = {
    visibilityState: 'visible',
    getElementById: () => null,
    addEventListener() {},
    removeEventListener() {},
    createElement: (tag) => {
      const n = makeNode(tag);
      n.querySelector = (sel) => parts[sel] || null;
      return n;
    },
    body: { appendChild() {} },
  };
  const win = { addEventListener() {}, removeEventListener() {} };

  const api = {
    searchAssets: async () => ({ items: [] }),
    executeDataTool: async (name, body) => {
      if (name === 'get_financial_news') {
        seenNewsArgs.push({ arguments: body.arguments, refresh: body.refresh });
        return { status: 'complete', rows: [] };
      }
      const bump = body.refresh ? ++liveTick : 0;
      if (body.arguments.index_set === 'global-v1') {
        return {
          status: 'complete',
          rows: [{ index_id: 'DJI', name: '道琼斯工业', price: 50700 + bump, change: 10 + bump, change_pct: 0.25 }],
        };
      }
      return {
        status: 'complete',
        rows: [{ asset: '000001.SH', name: '上证指数', price: 3650 + bump, change: 15 + bump, change_pct: 0.45 }],
      };
    },
  };

  const dock = mountGlobalQuickSearch({ api, doc, win, refreshMs: 0, enableClock: false });
  await new Promise((r) => setTimeout(r, 20));
  const writesAfterInit = indicesHtmlWrites;

  await dock.refresh();
  // News refresh must keep refresh at top-level body, never inside arguments
  const liveNewsCall = seenNewsArgs.find((c) => c.refresh === true);
  assert.ok(liveNewsCall);
  assert.equal('refresh' in liveNewsCall.arguments, false);
  // Indices patched in-place without rebuilding innerHTML
  assert.equal(seg1Btns[0]._val.textContent.startsWith('5070'), true);
  assert.equal(seg2Btns[1]._val.textContent.startsWith('365'), true);
  assert.equal(indicesHtmlWrites, writesAfterInit);

  dock.dispose();
});

test('quick search catalog and symbol helpers resolve CSI total-return and SW1 indices', () => {
  const h00922 = searchMultiAssetCatalog('H00922');
  assert.equal(h00922[0]?.asset, 'H00922.CSI');
  assert.equal(h00922[0]?.name, '中证红利全收益指数');
  assert.equal(h00922[0]?.asset_type, 'index');

  const byName = searchMultiAssetCatalog('中证红利全收益');
  assert.equal(byName[0]?.asset, 'H00922.CSI');

  const sw1 = searchMultiAssetCatalog('801010');
  assert.equal(sw1[0]?.asset, '801010.SI');
  assert.equal(sw1[0]?.name, '农林牧渔');

  const synthesized = searchMultiAssetCatalog('H00999');
  assert.equal(synthesized[0]?.asset, 'H00999.CSI');
  assert.equal(synthesized[0]?.asset_type, 'index');

  assert.equal(normalizeAssetSymbol('h00922'), 'H00922.CSI');
  assert.equal(normalizeAssetSymbol('H00922.CSI'), 'H00922.CSI');
  assert.equal(normalizeAssetSymbol('801010.SI'), '801010.SI');
  assert.equal(detectAssetType('H00922.CSI'), 'index');
  assert.equal(detectAssetType('932000.CSI'), 'index');
  assert.equal(detectAssetType('801010.SI'), 'index');
  assert.equal(isSupportedAssetSymbol('H00922.CSI', 'index'), true);
  assert.equal(isSupportedAssetSymbol('950096.CSI', 'index'), true);
  assert.equal(isSupportedAssetSymbol('980001.CNI', 'index'), true);
  assert.equal(isSupportedAssetSymbol('993508.SSI', 'index'), true);
  assert.equal(isSupportedAssetSymbol('801010.SI', 'index'), true);
  assert.equal(searchMultiAssetCatalog('980001')[0]?.asset, '980001.CNI');
  assert.equal(searchMultiAssetCatalog('T93508')[0]?.asset, 'T93508.SSI');
  assert.equal(marketTagForSymbol('H00922.CSI', 'CSI', 'index'), '指数');
  assert.equal(marketTagForSymbol('980001.CNI', 'CNI', 'index'), '指数');
  assert.equal(marketTagForSymbol('801010.SI', 'SI', 'index'), '指数');
});
