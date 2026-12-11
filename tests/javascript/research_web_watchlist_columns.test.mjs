import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  BUILTIN_COLUMN_MAP,
  WATCHLIST_INDICATORS,
  WATCHLIST_TEMPLATES,
  createWatchlistColumnsController,
  formatExtendedValue,
  normalizeColumnConfig,
} from '../../app/research_web/ui/watchlist-columns.mjs';
import {
  buildHorizontalCandleHTML,
  buildMiniTimeshareSVG,
  computeBarPeriodStats,
  createWatchlistPreviewController,
} from '../../app/research_web/ui/watchlist-preview.mjs';
import {
  appendLivePreviewBar,
  filterAndRankStockNews,
  isAShareTradingSession,
  normalizeLiveQuotePatch,
} from '../../app/research_web/ui/asset-datahub.mjs';

const UI = new URL('../../app/research_web/ui/', import.meta.url).pathname;

function createFakeElement(tag = 'div', doc = null) {
  const attrs = new Map();
  const listeners = new Map();
  const classes = new Set();
  const children = [];
  let _text = '';
  let _html = '';
  const el = {
    tagName: tag.toUpperCase(),
    nodeType: 1,
    ownerDocument: doc,
    parentNode: null,
    isConnected: true,
    dataset: {},
    style: {},
    disabled: false,
    hidden: false,
    open: false,
    value: '',
    colSpan: 1,
    offsetWidth: 90,
    get className() {
      return [...classes].join(' ');
    },
    set className(val) {
      classes.clear();
      String(val || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
    },
    classList: {
      add: (...names) => names.forEach((n) => classes.add(n)),
      remove: (...names) => names.forEach((n) => classes.delete(n)),
      contains: (n) => classes.has(n),
      toggle: (n, force) => {
        const next = force === undefined ? !classes.has(n) : Boolean(force);
        if (next) classes.add(n);
        else classes.delete(n);
        return next;
      },
    },
    get textContent() {
      return _text || children.map((c) => c.textContent).join('');
    },
    set textContent(val) {
      _text = String(val ?? '');
    },
    get innerHTML() {
      return _html;
    },
    set innerHTML(val) {
      _html = String(val ?? '');
    },
    get children() {
      return children;
    },
    get rows() {
      return children.filter((c) => c.tagName === 'TR');
    },
    get cells() {
      return children.filter((c) => c.tagName === 'TH' || c.tagName === 'TD');
    },
    get tHead() {
      return children.find((c) => c.tagName === 'THEAD') || null;
    },
    get tBodies() {
      return children.filter((c) => c.tagName === 'TBODY');
    },
    get previousElementSibling() {
      if (!el.parentNode) return null;
      const idx = el.parentNode.children.indexOf(el);
      return idx > 0 ? el.parentNode.children[idx - 1] : null;
    },
    setAttribute(k, v) {
      attrs.set(k, String(v));
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        el.dataset[camel] = String(v);
      }
    },
    getAttribute(k) {
      if (attrs.has(k)) return attrs.get(k);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        return el.dataset[camel] ?? null;
      }
      return null;
    },
    appendChild(child) {
      if (child.parentNode) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = el;
      child.isConnected = el.isConnected;
      children.push(child);
      return child;
    },
    insertBefore(child, ref) {
      if (child.parentNode) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = el;
      child.isConnected = el.isConnected;
      const pos = ref ? children.indexOf(ref) : -1;
      if (pos >= 0) children.splice(pos, 0, child);
      else children.push(child);
      return child;
    },
    remove() {
      if (el.parentNode) {
        const idx = el.parentNode.children.indexOf(el);
        if (idx >= 0) el.parentNode.children.splice(idx, 1);
      }
      el.parentNode = null;
      el.isConnected = false;
    },
    showModal() {
      el.open = true;
    },
    close() {
      el.open = false;
    },
    focus() {
      if (doc) doc.activeElement = el;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    dispatchEvent(event) {
      const ev = event || { type: '' };
      if (!('target' in ev) || ev.target === undefined) {
        try { ev.target = el; } catch { /* ignore */ }
      }
      if (typeof ev.preventDefault !== 'function') ev.preventDefault = () => {};
      if (typeof ev.stopPropagation !== 'function') ev.stopPropagation = () => {};
      for (const fn of [...(listeners.get(ev.type) || [])]) fn(ev);
      return true;
    },
    matches(sel) {
      return sel.split(',').map((s) => s.trim()).some((part) => {
        if (!part) return false;
        const tagAttr = part.match(/^([a-z0-9-]+)\[([^\]=]+)(?:=(.+))?\]$/i);
        if (tagAttr) {
          if (el.tagName.toLowerCase() !== tagAttr[1].toLowerCase()) return false;
          const actual = el.getAttribute(tagAttr[2]);
          if (tagAttr[3] === undefined) return actual !== null;
          return actual === tagAttr[3].replace(/^["']|["']$/g, '');
        }
        const tagClass = part.match(/^([a-z0-9-]+)\.([a-z0-9_-]+)$/i);
        if (tagClass) {
          return el.tagName.toLowerCase() === tagClass[1].toLowerCase() && classes.has(tagClass[2]);
        }
        if (part.startsWith('.')) return classes.has(part.slice(1));
        if (part.startsWith('[') && part.endsWith(']')) {
          const inner = part.slice(1, -1);
          const [k, rawVal] = inner.split('=');
          const actual = el.getAttribute(k);
          if (rawVal === undefined) return actual !== null;
          return actual === rawVal.replace(/^["']|["']$/g, '');
        }
        return el.tagName.toLowerCase() === part.toLowerCase();
      });
    },
    querySelector(sel) {
      return el.querySelectorAll(sel)[0] || null;
    },
    querySelectorAll(sel) {
      const chains = sel.split(',').map((s) => s.trim()).filter(Boolean);
      const out = [];
      const walk = (node, part) => {
        for (const child of node.children || []) {
          if (child.matches?.(part)) out.push(child);
          walk(child, part);
        }
      };
      for (const chain of chains) {
        const steps = chain.split(/\s*>\s*|\s+/).filter(Boolean);
        let pool = [el];
        for (const step of steps) {
          const next = [];
          for (const base of pool) {
            const sub = [];
            const visit = (n) => {
              for (const child of n.children || []) {
                if (child.matches?.(step)) sub.push(child);
                visit(child);
              }
            };
            visit(base);
            next.push(...sub);
          }
          pool = next;
        }
        for (const hit of pool) if (!out.includes(hit)) out.push(hit);
      }
      return out;
    },
  };
  return el;
}

function buildWatchlistDom() {
  const doc = {
    activeElement: null,
    body: null,
    createElement(tag) {
      return createFakeElement(tag, doc);
    },
    querySelectorAll(sel) {
      return doc.body.querySelectorAll(sel);
    },
  };
  doc.body = createFakeElement('body', doc);

  const section = doc.createElement('div');
  const toolbar = doc.createElement('div');
  toolbar.className = 'asset-wl-toolbar';
  const host = doc.createElement('div');
  host.className = 'asset-wl-table-wrap';
  const table = doc.createElement('table');
  table.className = 'asset-wl-table';

  const thead = doc.createElement('thead');
  const htr = doc.createElement('tr');
  for (const col of BUILTIN_COLUMN_MAP) {
    const th = doc.createElement('th');
    th.textContent = col.label;
    htr.appendChild(th);
  }
  const actTh = doc.createElement('th');
  actTh.className = 'col-act';
  htr.appendChild(actTh);
  thead.appendChild(htr);

  const tbody = doc.createElement('tbody');
  const addStockRow = (idx, sym, name, price) => {
    const tr = doc.createElement('tr');
    const vals = [String(idx), sym, name, price, '+0.5', '+1.2%', '2.0%', price, price, price, '10万手', '5亿'];
    for (const v of vals) {
      const td = doc.createElement('td');
      td.textContent = v;
      tr.appendChild(td);
    }
    const act = doc.createElement('td');
    act.className = 'col-act';
    act.textContent = '×';
    tr.appendChild(act);
    tbody.appendChild(tr);
  };
  addStockRow(1, '000858.SZ', '五粮液', '76.59');
  addStockRow(2, '600519.SH', '贵州茅台', '1502.00');

  const addRow = doc.createElement('tr');
  addRow.className = 'asset-wl-add-row';
  const addTd = doc.createElement('td');
  addTd.colSpan = 13;
  addTd.setAttribute('colspan', '13');
  addRow.appendChild(addTd);
  tbody.appendChild(addRow);

  table.appendChild(thead);
  table.appendChild(tbody);
  host.appendChild(table);
  section.appendChild(toolbar);
  section.appendChild(host);
  doc.body.appendChild(section);

  return { doc, toolbar, table, tbody, addTd };
}

test('normalizeColumnConfig and formatExtendedValue handle defaults, templates, money, pct, and missing values', () => {
  const def = normalizeColumnConfig(null);
  assert.deepEqual(def.columns, WATCHLIST_TEMPLATES[0].columns);
  assert.equal(def.freezeCount, 3);

  const custom = normalizeColumnConfig({
    columns: ['price', 'unknown_col', 'pe_dynamic', 'price'],
    freezeCount: 99,
  });
  assert.deepEqual(custom.columns, ['price', 'pe_dynamic']);
  assert.equal(custom.freezeCount, 6);

  assert.equal(formatExtendedValue({ format: 'money' }, 1587e8).text, '1587亿');
  assert.equal(formatExtendedValue({ format: 'money' }, 64.14e8).text, '64.14亿');
  assert.equal(formatExtendedValue({ format: 'signedPct' }, -12.345).text, '-12.35%');
  assert.equal(formatExtendedValue({ format: 'signedPct' }, -12.345).tone, 'tone-down');
  assert.equal(formatExtendedValue({ format: 'signedPct' }, 5.4).tone, 'tone-up');
  assert.equal(formatExtendedValue({ format: 'board' }, 'star').text, '科创板');
  assert.equal(formatExtendedValue({ format: 'ratio' }, null).text, '—');
});

test('watchlistColumnsController injects toolbar trigger, renders extended columns, freezes left columns, and sorts', () => {
  const { doc, toolbar, table, tbody, addTd } = buildWatchlistDom();
  const store = new Map();
  const storage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, v),
  };
  const requested = [];
  const extendedData = {
    '000858.SZ': {
      volume_ratio: 0.78,
      turnover_rate_pct: 5.75,
      change_60d_pct: -31.76,
      change_ytd_pct: 5.49,
      float_market_cap: 2970e8,
      total_market_cap: 2970e8,
      pe_dynamic: 12.4,
      pb: 2.3,
      sparkline: [75, 76, 77, 76.59],
    },
    '600519.SH': {
      volume_ratio: 1.25,
      turnover_rate_pct: 0.32,
      change_60d_pct: 8.5,
      change_ytd_pct: -2.1,
      float_market_cap: 18860e8,
      total_market_cap: 18860e8,
      pe_dynamic: 22.8,
      pb: 7.1,
      sparkline: [1520, 1510, 1502],
    },
  };

  const ctrl = createWatchlistColumnsController({
    doc,
    storage,
    getExtended: () => extendedData,
    requestExtended: (syms, opts) => requested.push({ syms, opts }),
  });

  assert.equal(ctrl.scan(doc.body), 1);
  assert.ok(toolbar.querySelector('.rwb-wl-col-trigger'), 'must inject 设置指标 button in toolbar');
  assert.equal(requested.length, 1);
  assert.equal(requested[0].opts.needMarketSnapshot, true);
  assert.equal(requested[0].opts.needSparkline, true);

  // Built-in unselected column ('open' is not in default Wind Classic template) is hidden, not deleted.
  const openTh = table.querySelector('[data-rwb-wl-builtin="open"]');
  assert.ok(openTh);
  assert.equal(openTh.hidden, true);

  // Extended columns exist and populate formatted values + sparkline SVG + PE ratio bar.
  const peTh = table.querySelector('th[data-rwb-wl-ext="pe_dynamic"]');
  assert.ok(peTh);
  const firstSpark = tbody.rows[0].querySelector('td[data-rwb-wl-ext="sparkline"]');
  assert.match(firstSpark.innerHTML, /<svg class="rwb-wl-spark tone-up"/);
  const firstPe = tbody.rows[0].querySelector('td[data-rwb-wl-ext="pe_dynamic"]');
  assert.match(firstPe.innerHTML, /rwb-wl-bar-fill/);

  // First 3 columns (idx, code, name) are frozen; 3rd carries edge class.
  assert.equal(table.querySelector('[data-rwb-wl-builtin="idx"]').classList.contains('rwb-wl-frozen'), true);
  assert.equal(table.querySelector('[data-rwb-wl-builtin="name"]').classList.contains('rwb-wl-frozen-edge'), true);

  // Add-row colspan matches exact visible columns (3 pinned + 17 selected + 1 act = 21).
  assert.equal(addTd.colSpan, 3 + WATCHLIST_TEMPLATES[0].columns.length + 1);

  // Clicking extended PE header sorts rows descending (22.8茅台 before 12.4五粮液) while keeping add-row last.
  peTh.dispatchEvent({ type: 'click' });
  assert.equal(peTh.getAttribute('aria-sort'), 'descending');
  assert.equal(tbody.rows[0].querySelector('[data-rwb-wl-builtin="code"]').textContent, '600519.SH');
  assert.equal(tbody.rows[2].classList.contains('asset-wl-add-row'), true);

  // Switching config to compact template removes extended columns and unhides 'open'.
  ctrl.setConfig({ columns: WATCHLIST_TEMPLATES[1].columns, freezeCount: 2 });
  assert.equal(table.querySelector('th[data-rwb-wl-ext="pe_dynamic"]'), null);
  assert.equal(table.querySelector('[data-rwb-wl-builtin="open"]').hidden, false);
  assert.equal(table.querySelector('[data-rwb-wl-builtin="code"]').classList.contains('rwb-wl-frozen-edge'), true);
  assert.equal(table.querySelector('[data-rwb-wl-builtin="name"]').classList.contains('rwb-wl-frozen'), false);

  ctrl.dispose();
});

test('watchlist columns wiring exists in app.mjs, asset-datahub.mjs, and appearance.css', () => {
  assert.ok(WATCHLIST_INDICATORS.length >= 25);
  const appJs = readFileSync(join(UI, 'app.mjs'), 'utf8');
  assert.ok(appJs.includes('createWatchlistColumnsController'));
  assert.ok(appJs.includes('__RWB_WATCHLIST_COLUMNS__'));

  const datahubJs = readFileSync(join(UI, 'asset-datahub.mjs'), 'utf8');
  assert.ok(datahubJs.includes('loadWatchlistExtendedMetrics'));

  const appearanceCss = readFileSync(join(UI, 'appearance.css'), 'utf8');
  for (const sel of [
    '.rwb-wl-col-trigger',
    'dialog.rwb-wl-col-dialog',
    '.rwb-wl-frozen',
    '.rwb-wl-bar-fill',
    '.rwb-wl-spark',
    '.rwb-wlp-ext',
    '.rwb-wlp-head-f9',
    '.rwb-wlp-flow-list',
    '.rwb-kv-deduped',
  ]) {
    assert.ok(appearanceCss.includes(sel), `appearance.css must style ${sel}`);
  }
  assert.ok(appJs.includes('createWatchlistPreviewController'));
  assert.ok(datahubJs.includes('loadWatchlistPreviewIntel'));
});

test('watchlistPreviewController computes period returns & 60d range, renders all 4 modules, and switches intel tabs', () => {
  const bars = Array.from({ length: 25 }, (_, i) => ({
    close: 100 + i,
    high: 101 + i,
    low: 99 + i,
  }));
  const stats = computeBarPeriodStats(bars, 124);
  assert.ok(Math.abs(stats.ret5d - ((124 - 119) / 119) * 100) < 0.01);
  assert.ok(Math.abs(stats.ret20d - ((124 - 104) / 104) * 100) < 0.01);
  assert.equal(stats.low60, 99);
  assert.equal(stats.high60, 125);
  assert.equal(stats.pct60, Math.round(((124 - 99) / (125 - 99)) * 100));

  const doc = {
    body: null,
    createElement(tag) {
      return createFakeElement(tag, doc);
    },
    querySelectorAll(sel) {
      return doc.body.querySelectorAll(sel);
    },
  };
  doc.body = createFakeElement('body', doc);
  const aside = doc.createElement('aside');
  aside.className = 'asset-wl-preview';
  const head = doc.createElement('div');
  head.className = 'asset-wl-preview-head';
  const headLeft = doc.createElement('div');
  const titleEl = doc.createElement('strong');
  titleEl.textContent = '五粮液';
  const codeEl = doc.createElement('span');
  codeEl.className = 'asset-recent-code';
  codeEl.textContent = '000858.SZ';
  headLeft.appendChild(titleEl);
  headLeft.appendChild(codeEl);
  head.appendChild(headLeft);
  aside.appendChild(head);
  doc.body.appendChild(aside);

  const intelReqs = [];
  const extReqs = [];
  const openedDetails = [];
  const ctrl = createWatchlistPreviewController({
    doc,
    getQuotes: () => ({ '000858.SZ': { close: 76.59 } }),
    getExtended: () => ({
      '000858.SZ': {
        board: 'main',
        industry: '白酒',
        turnover_rate_pct: 0.94,
        volume_ratio: 0.85,
        total_market_cap: 2970e8,
        float_market_cap: 2970e8,
        pe_dynamic: 12.4,
        pb: 2.3,
        change_60d_pct: 6.2,
        change_ytd_pct: -4.1,
        limit_up_price: 84.52,
        limit_down_price: 69.16,
      },
    }),
    getPreviewBars: () => ({ symbol: '000858.SZ', bars }),
    getPreviewIntel: () => ({
      '000858.SZ': {
        newsLoaded: true,
        news: [{ date: '2026-12-08', title: '五粮液发布最新经营数据', url: 'https://example.com/1' }],
        fundFlowLoaded: true,
        fundFlow: [{ date: '2026-12-08', main_force_inflow: 1.85e8 }],
      },
    }),
    requestExtended: (syms, opts) => extReqs.push({ syms, opts }),
    requestIntel: (sym, tab) => intelReqs.push({ sym, tab }),
    onOpenDetail: (sym, topic) => openedDetails.push({ sym, topic }),
  });

  assert.equal(ctrl.scan(doc.body), 1);
  assert.equal(headLeft.querySelector('.rwb-wlp-tag')?.textContent, '主板 · 白酒');
  const f9HeadBtn = head.querySelector('.rwb-wlp-head-f9');
  assert.ok(f9HeadBtn);
  assert.equal(f9HeadBtn.textContent, 'F9');
  const box = aside.querySelector('.rwb-wlp-ext');
  assert.ok(box);
  assert.match(box.innerHTML, /2970亿/);
  assert.equal(box.innerHTML.includes('涨停价'), false);
  assert.equal(box.innerHTML.includes('近60日区间'), false);
  assert.equal(box.innerHTML.includes('AI 快速诊断'), false);
  assert.match(box.innerHTML, />12-08</);
  assert.equal(box.innerHTML.includes('>26-12<'), false);
  assert.match(box.innerHTML, /五粮液发布最新经营数据/);
  assert.equal(extReqs.length, 1);
  assert.deepEqual(intelReqs[0], { sym: '000858.SZ', tab: 'news' });

  // Simulate clicking fundFlow tab & header F9 shortcut.
  const fakeTabBtn = { dataset: { wlpTab: 'fundFlow' } };
  box.dispatchEvent({ type: 'click', target: { closest: (sel) => (sel === '[data-wlp-tab]' ? fakeTabBtn : null) } });
  assert.match(box.innerHTML, /\+1\.85亿/);
  assert.deepEqual(intelReqs[1], { sym: '000858.SZ', tab: 'fundFlow' });

  f9HeadBtn.dispatchEvent({ type: 'click', target: f9HeadBtn });
  assert.deepEqual(openedDetails, [{ sym: '000858.SZ', topic: 'overview' }]);

  ctrl.dispose();
});

test('filterAndRankStockNews drops quantity false positives like 600000股 and ranks direct mentions first', () => {
  const raw = [
    {
      title: '中红医疗：截至11月30日公司累计出售回购股份600000股',
      summary: '公司累计出售回购股份600,000股',
      published_at: '2026-12-01 20:10:00',
    },
    {
      title: '瑞星股份：股东减持股份结果公告',
      summary: '当前持股600000股，占总股本0.52%',
      published_at: '2026-12-03 19:33:00',
    },
    {
      title: '银行行业资金流出榜：招商银行等6股净流出超亿元',
      summary: '601988 中国银行 -3615.65 600000',
      published_at: '2026-12-08 17:35:00',
    },
    {
      title: '26家上市银行中期分红2984亿',
      summary: '浦发银行（600000.SH）、上海银行等均实现年内上涨',
      published_at: '2026-12-08 21:35:40',
    },
    {
      title: '浦发银行发布季度业绩快报',
      summary: '浦发银行归母净利润稳健增长',
      published_at: '2026-12-05 18:00:00',
    },
  ];
  const filtered = filterAndRankStockNews(raw, { symbol: '600000.SH', name: '浦发银行' });
  assert.deepEqual(
    filtered.map((r) => r.title),
    [
      '浦发银行发布季度业绩快报',
      '26家上市银行中期分红2984亿',
      '银行行业资金流出榜：招商银行等6股净流出超亿元',
    ],
  );
});

test('appendLivePreviewBar stitches today intraday quote onto preview daily bars without duplicating dates', () => {
  const hist = [
    { asset: '000858.SZ', date: '2026-12-07', open: 75.0, high: 76.2, low: 74.8, close: 76.0, volume: 1000 },
    { asset: '000858.SZ', date: '2026-12-08', open: 76.0, high: 76.84, low: 75.9, close: 76.59, volume: 1200 },
  ];
  const liveQuote = { '时间': '2026-12-09', open: 76.57, high: 77.09, low: 76.52, close: 76.86, vol: 3713146 };
  const appended = appendLivePreviewBar(hist, liveQuote, '000858.SZ');
  assert.equal(appended.length, 3);
  assert.equal(appended.at(-1).date, '2026-12-09');
  assert.equal(appended.at(-1).high, 77.09);
  assert.equal(appended.at(-1).close, 76.86);

  // Re-stitching same date updates in place rather than duplicating
  const updated = appendLivePreviewBar(appended, { ...liveQuote, close: 77.05, high: 77.2 }, '000858.SZ');
  assert.equal(updated.length, 3);
  assert.equal(updated.at(-1).high, 77.2);
  assert.equal(updated.at(-1).close, 77.05);
});

test('buildHorizontalCandleHTML renders left/right endpoints and open->price body for bullish & bearish intraday moves', () => {
  const up = buildHorizontalCandleHTML({ low: 76.36, high: 77.09, open: 76.57, price: 76.81 });
  assert.match(up, /低 76\.36/);
  assert.match(up, /高 77\.09/);
  assert.match(up, /开 76\.57 → 现 76\.81/);
  assert.match(up, /rwb-wlp-candle-body is-up/);
  assert.equal(up.includes('分位'), false);

  const down = buildHorizontalCandleHTML({ low: 10.0, high: 11.0, open: 10.8, price: 10.2 });
  assert.match(down, /rwb-wlp-candle-body is-down/);
  assert.match(down, /left:20\.0%;width:60\.0%/);
});

test('isAShareTradingSession and normalizeLiveQuotePatch evaluate Beijing trading hours and live metrics accurately', () => {
  // Wed 2026-12-09 10:05 Beijing time (+08:00) -> trading
  assert.equal(isAShareTradingSession(new Date('2026-12-09T10:05:00+08:00')), true);
  // Wed 2026-12-09 12:15 Beijing time -> lunch break -> not trading
  assert.equal(isAShareTradingSession(new Date('2026-12-09T12:15:00+08:00')), false);
  // Wed 2026-12-09 14:30 Beijing time -> afternoon trading
  assert.equal(isAShareTradingSession(new Date('2026-12-09T14:30:00+08:00')), true);
  // Wed 2026-12-09 15:10 Beijing time -> after close -> not trading
  assert.equal(isAShareTradingSession(new Date('2026-12-09T15:10:00+08:00')), false);
  // Sat 2026-12-12 10:05 Beijing time -> weekend -> not trading
  assert.equal(isAShareTradingSession(new Date('2026-12-12T10:05:00+08:00')), false);

  const patched = normalizeLiveQuotePatch(
    { '时间': '2026-12-09', '简称': '五 粮 液', yclose: 76.59, open: 76.57, high: 77.09, low: 76.36, close: 76.75, vol: 4100000 },
    {},
    'tinysoft',
  );
  assert.equal(patched.name, '五粮液');
  assert.equal(patched.price, 76.75);
  assert.equal(patched.change, 0.16);
  assert.equal(patched.change_pct, 0.21);
  assert.equal(patched.amplitude_pct, 0.95);
});

test('buildMiniTimeshareSVG renders intraday curve, prevClose baseline, avg line, and loading fallback', () => {
  assert.match(buildMiniTimeshareSVG(null, { loading: true }), /正在加载.*分时/);
  assert.match(buildMiniTimeshareSVG(null, { loading: false }), /暂无.*分时/);
  const timeline = {
    prevClose: 100,
    lastValidIndex: 2,
    points: [
      { close: 100.5, avg: 100.2, volume: 1000 },
      { close: 101.2, avg: 100.6, volume: 2200 },
      { close: 101.8, avg: 101.0, volume: 1500 },
      null,
    ],
  };
  const svg = buildMiniTimeshareSVG(timeline);
  assert.match(svg, /<svg[^>]*viewBox="0 0 280 104"/);
  assert.match(svg, /rwb-wlp-ts-prev/);
  assert.match(svg, /rwb-wlp-ts-avg/);
  assert.match(svg, /<rect /);
});

test('watchlistPreviewController injects 分时/近60日 switch on real .asset-wl-chart-box DOM and switches to timeshare', async () => {
  const doc = {
    createElement(tag) {
      return createFakeElement(tag, doc);
    },
  };
  const aside = doc.createElement('aside');
  aside.className = 'asset-wl-preview';
  const head = doc.createElement('div');
  head.className = 'asset-wl-preview-head';
  const hgroup = doc.createElement('div');
  const code = doc.createElement('span');
  code.className = 'asset-recent-code';
  code.textContent = '000858.SZ';
  hgroup.appendChild(code);
  head.appendChild(hgroup);
  aside.appendChild(head);

  const chartBox = doc.createElement('div');
  chartBox.className = 'asset-wl-chart-box';
  const bounds = doc.createElement('div');
  bounds.className = 'asset-wl-chart-bounds';
  for (const txt of ['高 78.00', '10-01 ~ 12-09', '低 68.00']) {
    const sp = doc.createElement('span');
    sp.textContent = txt;
    bounds.appendChild(sp);
  }
  chartBox.appendChild(bounds);
  aside.appendChild(chartBox);

  const root = doc.createElement('div');
  root.appendChild(aside);

  let requestedSym = '';
  let tsState = { symbol: '', timeline: null, loading: false };
  const preview = createWatchlistPreviewController({
    doc,
    getQuotes: () => ({ '000858.SZ': { close: 76.9, yclose: 76.59, open: 76.57, high: 77.1, low: 76.36 } }),
    getExtended: () => ({ '000858.SZ': { board: 'main', industry: '白酒' } }),
    getPreviewBars: () => ({
      symbol: '000858.SZ',
      bars: [
        { date: '2026-12-08', close: 76.59, high: 76.8, low: 75.9, volume: 1000 },
        { date: '2026-12-09', close: 76.9, high: 77.1, low: 76.36, volume: 1200 },
      ],
    }),
    getPreviewTimeshare: () => tsState,
    requestPreviewTimeshare: async (sym) => {
      requestedSym = sym;
      tsState = {
        symbol: sym,
        loading: false,
        timeline: {
          prevClose: 76.59,
          lastValidIndex: 1,
          points: [
            { close: 76.6, avg: 76.6, volume: 500 },
            { close: 76.9, avg: 76.75, volume: 700 },
          ],
        },
      };
    },
  });

  preview.scan(root);
  const legend = aside.querySelector('.rwb-wlp-chart-legend');
  assert.ok(legend, 'chart legend must mount before .asset-wl-chart-box');
  assert.match(legend.innerHTML, /data-wlp-chart-mode="timeshare"/);
  assert.match(legend.innerHTML, /分时/);

  // Simulate clicking 分时 tab
  legend.dispatchEvent({
    type: 'click',
    target: {
      closest: (sel) => (sel === '[data-wlp-chart-mode]' ? { dataset: { wlpChartMode: 'timeshare' } } : null),
    },
  });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(requestedSym, '000858.SZ');
  assert.equal(chartBox.classList.contains('rwb-ts-replaced'), true);
  const tsHost = aside.querySelector('.rwb-wlp-ts-host');
  assert.ok(tsHost, 'timeshare SVG host must mount after clicking 分时');
  assert.match(tsHost.innerHTML, /rwb-wlp-ts-chart/);
  preview.dispose();
});

test('watchlistTools parses batch tokens, renders matrix SVG, and toggles list vs matrix view', async () => {
  const {
    buildMatrixTileSVG,
    createWatchlistToolsController,
    parseBatchAssetTokens,
  } = await import('../../app/research_web/ui/watchlist-tools.mjs');
  assert.deepEqual(
    parseBatchAssetTokens('600519, 000858.SZ\n300308  中际旭创；600519'),
    ['600519', '000858.SZ', '300308', '中际旭创'],
  );
  assert.match(buildMatrixTileSVG([10, 11, 10.8, 12], 'up'), /<svg class="rwb-wlm-svg tone-up"/);
  assert.match(buildMatrixTileSVG([10], 'flat'), /加载走势/);

  const { doc, table } = buildWatchlistDom();
  const tools = createWatchlistToolsController({
    doc,
    getQuotes: () => ({
      '000858.SZ': { name: '五粮液', close: 76.9, yclose: 76.59 },
      '600519.SH': { name: '贵州茅台', close: 1510, yclose: 1500 },
    }),
    getExtended: () => ({
      '000858.SZ': { sparkline: [75, 76, 76.9] },
      '600519.SH': { sparkline: [1490, 1500, 1510] },
    }),
  });
  tools.scan(doc.body);
  assert.ok(doc.body.querySelector('.rwb-wl-matrix-trigger'));
  assert.ok(doc.body.querySelector('.rwb-wl-batch-trigger'));
  tools.setMatrixMode(true);
  assert.equal(table.parentNode.classList.contains('rwb-matrix-hidden'), true);
  const matrixHost = doc.body.querySelector('.rwb-wl-matrix');
  assert.ok(matrixHost);
  assert.match(matrixHost.innerHTML, /000858\.SZ/);
  assert.match(matrixHost.innerHTML, /600519\.SH/);
  tools.dispose();

  // Predefined board pane (.rwb-wlb-pane .rwb-wlb-toolbar-right) gets 同屏矩阵 before 设置指标
  const boardPane = doc.createElement('div');
  boardPane.className = 'rwb-wlb-pane';
  const boardRight = doc.createElement('div');
  boardRight.className = 'rwb-wlb-toolbar-right';
  const boardColsBtn = doc.createElement('button');
  boardColsBtn.setAttribute('data-wlb-cols', '');
  boardColsBtn.textContent = '设置指标';
  boardRight.appendChild(boardColsBtn);
  boardPane.appendChild(boardRight);
  const boardWrap = doc.createElement('div');
  boardWrap.className = 'asset-wl-table-wrap rwb-wlb-table-wrap';
  const boardTable = doc.createElement('table');
  boardTable.className = 'asset-wl-table rwb-wlb-table';
  const boardTbody = doc.createElement('tbody');
  const bTr = doc.createElement('tr');
  bTr.dataset.symbol = '510300.SH';
  const bTd0 = doc.createElement('td'); bTd0.textContent = '1';
  const bTd1 = doc.createElement('td'); bTd1.setAttribute('data-wlb-col', 'code'); bTd1.textContent = '510300.SH';
  const bTd2 = doc.createElement('td'); bTd2.setAttribute('data-wlb-col', 'name'); bTd2.textContent = '沪深300ETF';
  const bTd3 = doc.createElement('td'); bTd3.setAttribute('data-wlb-col', 'price'); bTd3.textContent = '4.120';
  const bTd4 = doc.createElement('td'); bTd4.setAttribute('data-wlb-col', 'change_pct'); bTd4.textContent = '+1.25%';
  bTr.appendChild(bTd0); bTr.appendChild(bTd1); bTr.appendChild(bTd2); bTr.appendChild(bTd3); bTr.appendChild(bTd4);
  boardTbody.appendChild(bTr);
  boardTable.appendChild(boardTbody);
  boardWrap.appendChild(boardTable);
  boardPane.appendChild(boardWrap);
  doc.body.appendChild(boardPane);

  const boardTools = createWatchlistToolsController({
    doc,
    getQuotes: () => ({}),
    getExtended: () => ({ '510300.SH': { sparkline: [4.0, 4.08, 4.12] } }),
  });
  boardTools.scan(doc.body);
  const boardMatrixBtn = boardRight.querySelector('.rwb-wl-matrix-trigger');
  assert.ok(boardMatrixBtn, 'predefined board toolbar must mount 同屏矩阵 button');
  assert.equal(boardMatrixBtn.classList.contains('rwb-wlb-act'), true);
  assert.equal(boardRight.querySelector('.rwb-wl-batch-trigger'), null);
  boardTools.setMatrixMode(true);
  const boardMatrixHost = boardPane.querySelector('.rwb-wl-matrix');
  assert.ok(boardMatrixHost);
  assert.match(boardMatrixHost.innerHTML, /510300\.SH/);
  assert.match(boardMatrixHost.innerHTML, /4\.120/);
  assert.match(boardMatrixHost.innerHTML, /\+1\.25%/);
  boardTools.dispose();
});

test('watchlistPreview self-heals when previewSymbol drifted away from active native watchlist stock', async () => {
  const { createWatchlistPreviewController } = await import('../../app/research_web/ui/watchlist-preview.mjs');
  const { doc } = buildWatchlistDom();
  const aside = doc.createElement('aside');
  aside.className = 'asset-wl-preview';
  const head = doc.createElement('div');
  head.className = 'asset-wl-preview-head';
  const code = doc.createElement('span');
  code.className = 'asset-recent-code';
  code.textContent = '000858.SZ';
  head.appendChild(code);
  aside.appendChild(head);
  const skel = doc.createElement('div');
  skel.className = 'asset-wl-chart-empty';
  aside.appendChild(skel);
  doc.body.appendChild(aside);

  const requested = [];
  const preview = createWatchlistPreviewController({
    doc,
    getQuotes: () => ({ '000858.SZ': { close: 77.0, yclose: 76.59 } }),
    getExtended: () => ({ '000858.SZ': { sparkline: [75, 76, 77] } }),
    // Shared previewSymbol drifted to a board stock while native preview displays 000858.SZ
    getPreviewBars: () => ({ symbol: '688981.SH', bars: [{ date: '2026-12-08', close: 80 }, { date: '2026-12-09', close: 81 }] }),
    requestPreviewKline: (sym) => {
      requested.push(sym);
    },
  });
  preview.scan(doc.body);
  assert.deepEqual(requested, ['000858.SZ']);
  preview.dispose();
});

test('watchlistTools cools down sparkline requests and updates matrix tiles in-place without DOM wipe', async () => {
  const { createWatchlistToolsController } = await import('../../app/research_web/ui/watchlist-tools.mjs');
  const { doc } = buildWatchlistDom();
  const extendedCalls = [];
  let livePrice = 76.9;
  let liveSpark = [];

  const tools = createWatchlistToolsController({
    doc,
    getQuotes: () => ({
      '000858.SZ': { name: '五粮液', close: livePrice, yclose: 76.59 },
      '600519.SH': { name: '贵州茅台', close: 1510, yclose: 1500 },
    }),
    getExtended: () => ({
      '000858.SZ': liveSpark.length ? { sparkline: liveSpark } : {},
      '600519.SH': { sparkline: [1490, 1500, 1510] },
    }),
    requestExtended: (syms) => {
      extendedCalls.push(syms);
    },
  });

  tools.scan(doc.body);
  tools.setMatrixMode(true);
  // First matrix render requests sparkline for 000858.SZ once
  assert.equal(extendedCalls.length, 1);
  assert.deepEqual(extendedCalls[0], ['000858.SZ']);

  // Repeated scans while sparkline is still missing must respect cooldown
  tools.scan(doc.body);
  tools.scan(doc.body);
  assert.equal(extendedCalls.length, 1, 'repeated scan must not spam requestExtended during cooldown');

  // Simulate real DOM tiles mounted inside matrix host to assert in-place patching
  const host = doc.body.querySelector('.rwb-wl-matrix');
  assert.ok(host);
  const makeTile = (sym) => {
    const tile = doc.createElement('article');
    tile.className = 'rwb-wlm-tile';
    tile.dataset.wlmSym = sym;
    const price = doc.createElement('span');
    price.className = 'rwb-wlm-price tone-up';
    price.textContent = '0';
    const pct = doc.createElement('span');
    pct.className = 'rwb-wlm-pct tone-up';
    pct.textContent = '0%';
    const sub = doc.createElement('span');
    sub.className = 'rwb-wlm-sub';
    sub.textContent = '';
    const chart = doc.createElement('div');
    chart.className = 'rwb-wlm-chart';
    chart.dataset.wlmChartKey = '';
    tile.appendChild(price);
    tile.appendChild(pct);
    tile.appendChild(sub);
    tile.appendChild(chart);
    return { tile, price, pct, sub, chart };
  };
  const t1 = makeTile('000858.SZ');
  const t2 = makeTile('600519.SH');
  host.appendChild(t1.tile);
  host.appendChild(t2.tile);
  const initialHostHtml = host.innerHTML;

  // Update quote + sparkline and re-scan -> must patch tiles in place without replacing host.innerHTML
  livePrice = 78.2;
  liveSpark = [75, 76.5, 78.2];
  tools.scan(doc.body);

  assert.equal(host.innerHTML, initialHostHtml, 'host.innerHTML must not be wiped when page symbols are unchanged');
  assert.equal(t1.price.textContent, '78.20');
  assert.match(t1.chart.innerHTML, /<svg class="rwb-wlm-svg tone-up"/);
  assert.equal(t1.sub.textContent, '近3日 +4.3%');

  tools.dispose();
});
