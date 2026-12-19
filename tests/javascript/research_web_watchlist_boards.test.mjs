import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  ASSET_CLASS_TABS,
  CURATED_INDEX_BOARDS,
  CURATED_ETF_BOARDS,
  CURATED_BOND_BOARDS,
  CURATED_COMMODITY_BOARDS,
  CURATED_DERIVATIVES_BOARDS,
  DEFAULT_PINNED_BOARDS,
  cleanBoardName,
  boardBadgeLabel,
  parseBoardsClassFromHash,
  isBoardsRouteHash,
  normalizePinnedBoards,
  filterAndSortBoardMembers,
  createWatchlistBoardsController,
} from '../../app/research_web/ui/watchlist-boards.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '../..');

function makeMemoryStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    _map: map,
  };
}

function createMiniDOM() {
  class FakeClassList {
    constructor(el) {
      this._el = el;
      this._set = new Set();
    }
    _sync(str) {
      this._set = new Set(String(str || '').split(/\s+/).filter(Boolean));
    }
    _write() {
      this._el._className = [...this._set].join(' ');
    }
    add(...cls) {
      for (const c of cls) if (c) this._set.add(c);
      this._write();
    }
    remove(...cls) {
      for (const c of cls) this._set.delete(c);
      this._write();
    }
    toggle(c, force) {
      const next = force !== undefined ? Boolean(force) : !this._set.has(c);
      if (next) this._set.add(c);
      else this._set.delete(c);
      this._write();
      return next;
    }
    contains(c) {
      return this._set.has(c);
    }
  }

  class FakeEl {
    constructor(tag) {
      this.tagName = String(tag).toUpperCase();
      this.children = [];
      this.parentNode = null;
      this._className = '';
      this.classList = new FakeClassList(this);
      this.attrs = new Map();
      this.dataset = {};
      this.style = {};
      this.hidden = false;
      this.value = '';
      this._innerHTML = '';
      this._textContent = '';
      this._listeners = new Map();
      this.scrollTop = 0;
      this.scrollLeft = 0;
    }
    get isConnected() {
      let cur = this;
      while (cur) {
        if (cur === doc.body || cur === doc.documentElement) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    get className() {
      return this._className;
    }
    set className(v) {
      this._className = String(v || '');
      this.classList._sync(this._className);
    }
    get innerHTML() {
      return this._innerHTML;
    }
    set innerHTML(v) {
      this._innerHTML = String(v ?? '');
      this.children = [];
    }
    get textContent() {
      return this._textContent || this._innerHTML;
    }
    set textContent(v) {
      this._textContent = String(v ?? '');
    }
    setAttribute(k, v) {
      const val = String(v);
      this.attrs.set(k, val);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = val;
      }
    }
    getAttribute(k) {
      return this.attrs.has(k) ? this.attrs.get(k) : null;
    }
    appendChild(child) {
      if (child.parentNode) child.remove();
      child.parentNode = this;
      this.children.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (child.parentNode) child.remove();
      child.parentNode = this;
      const idx = this.children.indexOf(ref);
      if (idx >= 0) this.children.splice(idx, 0, child);
      else this.children.push(child);
      return child;
    }
    remove() {
      if (!this.parentNode) return;
      const idx = this.parentNode.children.indexOf(this);
      if (idx >= 0) this.parentNode.children.splice(idx, 1);
      this.parentNode = null;
    }
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(fn);
    }
    dispatch(type, event = {}) {
      const evt = {
        type,
        target: event.target || this,
        key: event.key || '',
        preventDefault() {},
        stopPropagation() {},
      };
      for (const fn of this._listeners.get(type) || []) fn(evt);
    }
    matches(sel) {
      const clean = sel.replace(/:scope\s*>\s*/g, '').trim();
      for (const part of clean.split(',').map((s) => s.trim())) {
        if (!part) continue;
        const notMatch = part.match(/:not\(([^)]+)\)/);
        const base = part.replace(/:not\([^)]+\)/g, '');
        if (notMatch && this.matches(notMatch[1])) continue;
        const tagMatch = base.match(/^[a-z0-9-]+/i);
        if (tagMatch && this.tagName !== tagMatch[0].toUpperCase()) continue;
        const classes = [...base.matchAll(/\.([a-z0-9_-]+)/gi)].map((m) => m[1]);
        if (classes.some((c) => !this.classList.contains(c))) continue;
        const attrs = [...base.matchAll(/\[([^\]=]+)(?:="([^"]*)")?\]/g)];
        let attrOk = true;
        for (const [, name, val] of attrs) {
          const actual = this.getAttribute(name);
          if (actual === null) { attrOk = false; break; }
          if (val !== undefined && actual !== val) { attrOk = false; break; }
        }
        if (attrOk) return true;
      }
      return false;
    }
    closest(sel) {
      let cur = this;
      while (cur) {
        if (cur.matches(sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(sel) {
      const directOnly = sel.trim().startsWith(':scope >');
      const out = [];
      const walk = (node, depth) => {
        for (const child of node.children) {
          if (child.matches(sel)) out.push(child);
          if (!directOnly) walk(child, depth + 1);
        }
      };
      walk(this, 0);
      return out;
    }
    querySelector(sel) {
      return this.querySelectorAll(sel)[0] || null;
    }
  }

  const doc = {
    documentElement: new FakeEl('html'),
    body: new FakeEl('body'),
    activeElement: null,
    createElement: (tag) => new FakeEl(tag),
  };
  doc.documentElement.appendChild(doc.body);
  return { doc, FakeEl };
}

test('Wind asset-class tabs, curated pools, route hash detection, and pin normalization work as expected', () => {
  assert.deepEqual(ASSET_CLASS_TABS.map((t) => t.label), ['股票', '基金', '债券', '商品', '衍生品']);
  assert.ok(CURATED_INDEX_BOARDS.length >= 12);
  assert.ok(CURATED_ETF_BOARDS.length >= 6);
  assert.ok(CURATED_BOND_BOARDS.length >= 2);
  assert.ok(CURATED_COMMODITY_BOARDS.some((b) => b.id === 'commodity:global_spot'));
  assert.ok(CURATED_COMMODITY_BOARDS.some((b) => b.id === 'commodity:futures' && b.name === '商品期货主力'));
  assert.ok(CURATED_DERIVATIVES_BOARDS.some((b) => b.id === 'derivatives:equity_index'));
  // Strict asset-class separation: all ETFs stay under 基金 (CURATED_ETF_BOARDS), never under 商品 or 债券.
  assert.equal(CURATED_BOND_BOARDS.some((b) => b.assetType === 'etf' || b.sourceKind === 'fund_nav'), false);
  assert.equal(CURATED_COMMODITY_BOARDS.some((b) => b.assetType === 'etf' || b.sourceKind === 'fund_nav'), false);
  assert.equal(CURATED_COMMODITY_BOARDS[0].id, 'commodity:global_spot');
  assert.equal(CURATED_COMMODITY_BOARDS[0].items[0].symbol, 'XAUUSD');
  // No expired 2025 futures contracts remain in curated commodity/derivatives boards.
  const allFuturesSymbols = [
    ...CURATED_COMMODITY_BOARDS.flatMap((b) => b.items || []),
    ...CURATED_DERIVATIVES_BOARDS.flatMap((b) => b.items || []),
  ]
    .filter((item) => item.asset_type === 'futures')
    .map((item) => item.symbol);
  assert.ok(allFuturesSymbols.length >= 16);
  assert.equal(allFuturesSymbols.some((sym) => /250[56]$/.test(sym)), false);
  assert.ok(allFuturesSymbols.every((sym) => sym.endsWith('0')));
  assert.ok(CURATED_INDEX_BOARDS.some((b) => b.id === 'BK0500' && b.name === '沪深300'));
  assert.equal(cleanBoardName('上证50_'), '上证50');
  assert.equal(boardBadgeLabel({ kind: 'industry' }), '行业');
  assert.equal(boardBadgeLabel({ kind: 'market' }), '板块');

  assert.equal(parseBoardsClassFromHash('#/assets?tab=stocks'), 'stocks');
  assert.equal(parseBoardsClassFromHash('#/assets?tab=boards'), 'stocks');
  assert.equal(parseBoardsClassFromHash('#/assets?tab=funds'), 'funds');
  assert.equal(parseBoardsClassFromHash('#/assets?tab=bonds'), 'bonds');
  assert.equal(parseBoardsClassFromHash('#/assets?tab=commodities'), 'commodities');
  assert.equal(parseBoardsClassFromHash('#/assets?tab=derivatives'), 'derivatives');
  assert.equal(isBoardsRouteHash('#/assets?tab=funds'), true);
  assert.equal(isBoardsRouteHash('#/assets'), false);
  assert.equal(isBoardsRouteHash('#/assets/search'), false);

  const fallback = normalizePinnedBoards([]);
  assert.equal(fallback.length, DEFAULT_PINNED_BOARDS.length);

  const custom = normalizePinnedBoards([
    { id: 'BK0500', name: 'HS300_' },
    { id: 'BK0500', name: 'duplicate' },
    { id: 'BK1201', board_id: 'BK1201', name: '电子', kind: 'industry' },
  ]);
  assert.equal(custom.length, 2);
  assert.equal(custom[0].name, '沪深300');
  assert.equal(custom[1].badge, '行业');
});

test('filterAndSortBoardMembers filters by keyword and sorts numerically with missing values last', () => {
  const rows = [
    { symbol: '600519.SH', code: '600519', name: '贵州茅台', change_pct: -1.2, amount: 6e9 },
    { symbol: '300308.SZ', code: '300308', name: '中际旭创', change_pct: 5.4, amount: 8e9 },
    { symbol: '000858.SZ', code: '000858', name: '五粮液', change_pct: null, amount: 2e9 },
    { symbol: '002594.SZ', code: '002594', name: '比亚迪', change_pct: 2.1, amount: 4e9 },
  ];

  const byPctDesc = filterAndSortBoardMembers(rows, { sortCol: 'changePct', sortDir: 'descending' });
  assert.deepEqual(byPctDesc.map((r) => r.symbol), ['300308.SZ', '002594.SZ', '600519.SH', '000858.SZ']);

  const byPctAsc = filterAndSortBoardMembers(rows, { sortCol: 'changePct', sortDir: 'ascending' });
  assert.deepEqual(byPctAsc.map((r) => r.symbol), ['600519.SH', '002594.SZ', '300308.SZ', '000858.SZ']);

  const filtered = filterAndSortBoardMembers(rows, { filter: '旭创', sortCol: 'changePct', sortDir: 'descending' });
  assert.deepEqual(filtered.map((r) => r.symbol), ['300308.SZ']);
});

test('subnav splits 自选 | 指数板块 | 搜索 cleanly and swaps full sidebar, table, and preview', async () => {
  const { doc } = createMiniDOM();
  const storage = makeMemoryStorage();
  const hashListeners = [];
  const win = {
    location: { hash: '#/assets' },
    addEventListener(type, fn) { if (type === 'hashchange') hashListeners.push(fn); },
    removeEventListener(type, fn) {
      const idx = hashListeners.indexOf(fn);
      if (idx >= 0) hashListeners.splice(idx, 1);
    },
    emitHash(nextHash) {
      this.location.hash = nextHash;
      for (const fn of [...hashListeners]) fn();
    },
  };

  // Top subnav (`自选 | 搜索`)
  const subnav = doc.createElement('nav');
  subnav.className = 'asset-subnav-links';
  const wlLink = doc.createElement('a');
  wlLink.className = 'asset-subnav-tab is-active';
  wlLink.setAttribute('href', '#/assets');
  wlLink.textContent = '自选';
  const searchLink = doc.createElement('a');
  searchLink.className = 'asset-subnav-tab';
  searchLink.setAttribute('href', '#/assets/search');
  searchLink.textContent = '搜索';
  subnav.appendChild(wlLink);
  subnav.appendChild(searchLink);
  doc.body.appendChild(subnav);

  // Terminal (`aside.asset-wl-sidebar`, `.asset-wl-main`, `aside.asset-wl-preview`)
  const terminal = doc.createElement('section');
  terminal.className = 'asset-wl-terminal';
  const sidebar = doc.createElement('aside');
  sidebar.className = 'asset-wl-sidebar';
  const customHead = doc.createElement('div');
  customHead.className = 'asset-wl-side-head';
  const customNav = doc.createElement('nav');
  customNav.className = 'asset-wl-group-list';
  sidebar.appendChild(customHead);
  sidebar.appendChild(customNav);

  const main = doc.createElement('div');
  main.className = 'asset-wl-main';
  const reactToolbar = doc.createElement('div');
  reactToolbar.className = 'asset-wl-toolbar';
  const reactTableWrap = doc.createElement('div');
  reactTableWrap.className = 'asset-wl-table-wrap';
  main.appendChild(reactToolbar);
  main.appendChild(reactTableWrap);

  const preview = doc.createElement('aside');
  preview.className = 'asset-wl-preview';
  const reactPreviewHead = doc.createElement('div');
  reactPreviewHead.className = 'asset-wl-preview-head';
  preview.appendChild(reactPreviewHead);

  terminal.appendChild(sidebar);
  terminal.appendChild(main);
  terminal.appendChild(preview);
  doc.body.appendChild(terminal);

  const requestedQuotes = [];
  const requestedKlines = [];
  let previewSyncCount = 0;

  const ctrl = createWatchlistBoardsController({
    doc,
    win,
    storage,
    getAccountId: () => 'tester',
    getColumnConfig: () => ({ columns: ['price', 'changePct', 'pe_dynamic'], freezeCount: 3 }),
    loadBoardCatalog: async (kind) =>
      kind === 'industry'
        ? [{ id: 'BK1201', board_id: 'BK1201', name: '电子', kind: 'industry', change_pct: 4.32, amount: 1e11 }]
        : [{ id: 'BK0500', board_id: 'BK0500', name: 'HS300_', kind: 'concept', change_pct: 1.14, amount: 5e10 }],
    loadBoardMembers: async () => ({
      rows: [
        { symbol: '600519.SH', code: '600519', name: '贵州茅台', price: 1502, change: -30.88, change_pct: -2.01, pe_dynamic: 21.5 },
        { symbol: '300308.SZ', code: '300308', name: '中际旭创', price: 142.5, change: 6.2, change_pct: 4.55, pe_dynamic: 28.4 },
      ],
      error: '',
    }),
    requestQuote: async (syms) => { requestedQuotes.push(...syms); },
    requestPreviewKline: async (sym) => { requestedKlines.push(sym); },
    onPreviewSync: () => { previewSyncCount += 1; },
  });

  // Initial scan on #/assets injects 5 Wind asset-class tabs between 自选 and 搜索, keeping 自选 sidebar pure
  assert.equal(ctrl.scan(doc.body), 1);
  assert.deepEqual(
    subnav.children.map((c) => c.textContent),
    ['自选', '股票', '基金', '债券', '商品', '衍生品', '搜索'],
  );
  assert.equal(subnav.children[1].getAttribute('href'), '#/assets?tab=stocks');
  assert.equal(subnav.children[2].getAttribute('href'), '#/assets?tab=funds');
  assert.equal(ctrl.isBoardsMode(), false);
  assert.equal(customHead.hidden, false);
  assert.equal(customNav.hidden, false);
  assert.equal(sidebar.querySelector('.rwb-wlb-sidebar-view'), null);

  // Clicking "股票" enters stocks subpage and auto-loads 沪深300
  subnav.dispatch('click', { target: subnav.children[1] });
  await new Promise((r) => setTimeout(r, 10));

  assert.equal(ctrl.isBoardsMode(), true);
  assert.equal(ctrl.getAssetClass(), 'stocks');
  assert.equal(win.location.hash, '#/assets?tab=stocks');
  assert.equal(subnav.classList.contains('is-boards-active'), true);
  assert.equal(subnav.children[1].classList.contains('is-active'), true);
  assert.equal(ctrl.getActiveBoard()?.id, 'BK0500');
  assert.equal(customHead.hidden, true);
  assert.equal(customNav.hidden, true);
  assert.equal(reactToolbar.hidden, true);
  assert.equal(reactToolbar.dataset.rwbBoardHidden, '1');
  assert.equal(reactTableWrap.hidden, true);
  assert.equal(reactPreviewHead.hidden, true);

  const boardsSidebarView = sidebar.querySelector('.rwb-wlb-sidebar-view');
  assert.ok(boardsSidebarView && !boardsSidebarView.hidden);
  assert.match(boardsSidebarView.innerHTML, /常用/);
  assert.match(boardsSidebarView.innerHTML, /行业/);
  assert.match(boardsSidebarView.innerHTML, /主题/);

  const boardPreview = preview.querySelector('.rwb-wlp-board-preview');
  assert.ok(boardPreview);
  assert.match(boardPreview.innerHTML, /300308\.SZ/);
  assert.deepEqual(requestedQuotes, ['300308.SZ']);
  assert.deepEqual(requestedKlines, ['300308.SZ']);
  assert.ok(previewSyncCount >= 1);

  // Silent live market snapshot refresh updates stock board prices in place without losing selection
  const snapMap = new Map([
    ['300308.SZ', { price: 145.0, change: 8.7, change_pct: 6.38, volume: 999999 }],
  ]);
  assert.equal(ctrl.applyLiveSnapshot(snapMap), true);
  assert.equal(ctrl.getSelectedSymbol(), '300308.SZ');
  assert.match(preview.querySelector('.rwb-wlp-board-preview').innerHTML, /145\.00/);

  // Clicking "基金" switches cleanly to ETF/Fund class and auto-loads 宽基 ETF
  subnav.dispatch('click', { target: subnav.children[2] });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(ctrl.getAssetClass(), 'funds');
  assert.equal(win.location.hash, '#/assets?tab=funds');
  assert.equal(ctrl.getActiveBoard()?.id, 'etf:broad');
  assert.equal(subnav.children[2].classList.contains('is-active'), true);
  assert.equal(subnav.children[1].classList.contains('is-active'), false);

  // Opening Settings appearance overlay (`#/settings/appearance`) must NOT reset background board back to 自选
  win.emitHash('#/settings/appearance');
  ctrl.scan(doc.body);
  assert.equal(ctrl.getAssetClass(), 'funds');
  assert.equal(ctrl.getActiveBoard()?.id, 'etf:broad');
  assert.equal(reactToolbar.hidden, true);
  assert.equal(subnav.classList.contains('is-boards-active'), true);
  win.emitHash('#/assets?tab=funds');
  ctrl.scan(doc.body);
  assert.equal(ctrl.getAssetClass(), 'funds');
  assert.equal(ctrl.getActiveBoard()?.id, 'etf:broad');

  // Pinning a new board persists in storage
  const pinnedNow = ctrl.togglePinBoard({ id: 'BK1201', board_id: 'BK1201', name: '电子', kind: 'industry' });
  assert.equal(pinnedNow, true);
  assert.ok(ctrl.getPinnedBoards().some((b) => b.id === 'BK1201'));
  assert.ok(storage._map.has('rwb.watchlist.boards.v1:tester'));

  // Clicking "自选" in top subnav cleanly exits boards subpage and restores custom watchlist UI
  subnav.dispatch('click', { target: wlLink });
  assert.equal(ctrl.isBoardsMode(), false);
  assert.equal(ctrl.getAssetClass(), '');
  assert.equal(win.location.hash, '#/assets');
  assert.equal(subnav.classList.contains('is-boards-active'), false);
  assert.equal(customHead.hidden, false);
  assert.equal(customNav.hidden, false);
  assert.equal(reactToolbar.hidden, false);
  assert.equal(reactTableWrap.hidden, false);
  assert.equal(reactPreviewHead.hidden, false);
  assert.equal(preview.querySelector('.rwb-wlp-board-preview'), null);
});

test('app wiring, datahub APIs, table enhancer exclusion, and preview hook are all in place', () => {
  const appSrc = fs.readFileSync(path.join(repoRoot, 'app/research_web/ui/app.mjs'), 'utf8');
  const datahubSrc = fs.readFileSync(path.join(repoRoot, 'app/research_web/ui/asset-datahub.mjs'), 'utf8');
  const colsSrc = fs.readFileSync(path.join(repoRoot, 'app/research_web/ui/watchlist-columns.mjs'), 'utf8');
  const prevSrc = fs.readFileSync(path.join(repoRoot, 'app/research_web/ui/watchlist-preview.mjs'), 'utf8');
  const tblSrc = fs.readFileSync(path.join(repoRoot, 'app/research_web/ui/table-enhance.mjs'), 'utf8');
  const cssSrc = fs.readFileSync(path.join(repoRoot, 'app/research_web/ui/appearance.css'), 'utf8');

  assert.match(appSrc, /createWatchlistBoardsController/);
  assert.match(appSrc, /watchlistBoards\.scan\(root\)/);
  assert.match(appSrc, /__RWB_WATCHLIST_BOARDS__/);
  assert.match(datahubSrc, /loadPredefinedBoardCatalog/);
  assert.match(datahubSrc, /loadPredefinedBoardMembers/);
  assert.match(colsSrc, /export function buildSparklineSVG/);
  assert.match(colsSrc, /rwb-wlb-table/);
  assert.match(prevSrc, /rwb-wlp-board-preview/);
  assert.match(tblSrc, /rwb-wlb-table/);
  assert.match(cssSrc, /rwb-wlb-sidebar-view/);
  assert.match(cssSrc, /asset-subnav-links\.is-boards-active/);
  assert.doesNotMatch(cssSrc, /a\.asset-subnav-tab\[href='#\/assets\/search'\]/);
});
