import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { buildWindRailViewModel, renderWindRailBodyHtml } from '../../app/research_web/ui/asset-wind-rail.mjs';
import { createAssetPageBridge } from '../../app/research_web/ui/asset-page-bridge.mjs';
import { createSearchBoxEnhancer } from '../../app/research_web/ui/search-enhance.mjs';
import { assetWorkspaceModel } from '../../app/research_web/ui/shell-bridge.mjs';

const rootDir = path.resolve(new URL('../../', import.meta.url).pathname);
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');
const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');

function h(type, props, ...children) {
  const normalizedProps = props ? { ...props } : {};
  if (children.length === 1) normalizedProps.children = children[0];
  else if (children.length > 1) normalizedProps.children = children;
  return {
    $$typeof: REACT_ELEMENT_TYPE,
    type,
    key: normalizedProps.key ?? null,
    props: normalizedProps,
  };
}

function createDomShim() {
  const listenersSymbol = Symbol('listeners');

  function matchSimple(el, selector) {
    if (!el || el.nodeType !== 1) return false;
    const sel = selector.trim();
    if (!sel) return false;
    if (sel === '*') return true;
    const parts = sel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g);
    if (!parts) return false;
    for (const part of parts) {
      if (part.startsWith('#')) {
        if (el.getAttribute('id') !== part.slice(1)) return false;
      } else if (part.startsWith('.')) {
        const classes = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
        if (!classes.includes(part.slice(1))) return false;
      } else if (part.startsWith('[')) {
        const inner = part.slice(1, -1);
        const eq = inner.indexOf('=');
        if (eq === -1) {
          if (!el.hasAttribute(inner)) return false;
        } else {
          const attrName = inner.slice(0, eq).trim();
          const expected = inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
          if (el.getAttribute(attrName) !== expected) return false;
        }
      } else if (el.tagName.toLowerCase() !== part.toLowerCase()) {
        return false;
      }
    }
    return true;
  }

  function matchSelector(el, selectorGroup) {
    return selectorGroup
      .split(',')
      .map((s) => s.trim())
      .some((sel) => {
        const tokens = sel.split(/\s+/).filter(Boolean);
        if (tokens.length === 1) return matchSimple(el, tokens[0]);
        let current = el;
        if (!matchSimple(current, tokens[tokens.length - 1])) return false;
        for (let i = tokens.length - 2; i >= 0; i -= 1) {
          let ancestor = current.parentNode;
          while (ancestor && !matchSimple(ancestor, tokens[i])) ancestor = ancestor.parentNode;
          if (!ancestor) return false;
          current = ancestor;
        }
        return true;
      });
  }

  class DomEvent {
    constructor(type, init = {}) {
      this.type = type;
      this.bubbles = Boolean(init.bubbles);
      this.cancelable = Boolean(init.cancelable);
      this.defaultPrevented = false;
      this.target = null;
      this.currentTarget = null;
      this.key = init.key ?? '';
      this.code = init.code ?? '';
      this.isComposing = Boolean(init.isComposing);
      this._stopped = false;
    }
    preventDefault() {
      this.defaultPrevented = true;
    }
    stopPropagation() {
      this._stopped = true;
    }
    stopImmediatePropagation() {
      this._stopped = true;
    }
  }

  class DomNode {
    constructor(nodeType, nodeName, ownerDocument) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.ownerDocument = ownerDocument;
      this.parentNode = null;
      this.childNodes = [];
      this[listenersSymbol] = new Map();
    }
    get firstChild() {
      return this.childNodes[0] ?? null;
    }
    get lastChild() {
      return this.childNodes[this.childNodes.length - 1] ?? null;
    }
    get nextSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx >= 0 ? this.parentNode.childNodes[idx + 1] ?? null : null;
    }
    get previousSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx > 0 ? this.parentNode.childNodes[idx - 1] ?? null : null;
    }
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (!ref) return this.appendChild(child);
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      child.parentNode = this;
      if (idx === -1) this.childNodes.push(child);
      else this.childNodes.splice(idx, 0, child);
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx >= 0) {
        this.childNodes.splice(idx, 1);
        child.parentNode = null;
      }
      return child;
    }
    remove() {
      this.parentNode?.removeChild(this);
    }
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    addEventListener(type, fn) {
      if (!this[listenersSymbol].has(type)) this[listenersSymbol].set(type, new Set());
      this[listenersSymbol].get(type).add(fn);
    }
    removeEventListener(type, fn) {
      this[listenersSymbol].get(type)?.delete(fn);
    }
    dispatchEvent(event) {
      event.target = this;
      let cur = this;
      while (cur) {
        event.currentTarget = cur;
        const set = cur[listenersSymbol]?.get(event.type);
        if (set) {
          for (const fn of [...set]) {
            fn.call(cur, event);
            if (event._stopped) break;
          }
        }
        if (event._stopped || !event.bubbles) break;
        cur = cur.parentNode;
      }
      return !event.defaultPrevented;
    }
  }

  class DomText extends DomNode {
    constructor(data, ownerDocument) {
      super(3, '#text', ownerDocument);
      this._data = String(data ?? '');
    }
    get nodeValue() {
      return this._data;
    }
    set nodeValue(v) {
      this._data = String(v ?? '');
    }
    get textContent() {
      return this._data;
    }
    set textContent(v) {
      this._data = String(v ?? '');
    }
  }

  class DomComment extends DomNode {
    constructor(data, ownerDocument) {
      super(8, '#comment', ownerDocument);
      this.nodeValue = String(data ?? '');
    }
  }

  class DomElement extends DomNode {
    constructor(tagName, ownerDocument) {
      super(1, tagName.toUpperCase(), ownerDocument);
      this.tagName = tagName.toUpperCase();
      this.attributes = new Map();
      this.style = {
        setProperty: (k, v) => {
          this.style[k] = v;
        },
        removeProperty: (k) => {
          delete this.style[k];
        },
      };
      this.dataset = new Proxy(
        {},
        {
          get: (_, prop) => {
            const attr = `data-${String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`;
            return this.attributes.has(attr) ? this.attributes.get(attr) : undefined;
          },
          set: (_, prop, val) => {
            const attr = `data-${String(prop).replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`;
            this.attributes.set(attr, String(val));
            return true;
          },
        },
      );
      this.classList = {
        add: (...cls) => {
          const cur = new Set((this.getAttribute('class') || '').split(/\s+/).filter(Boolean));
          for (const c of cls) if (c) cur.add(c);
          this.setAttribute('class', [...cur].join(' '));
        },
        remove: (...cls) => {
          const cur = new Set((this.getAttribute('class') || '').split(/\s+/).filter(Boolean));
          for (const c of cls) cur.delete(c);
          this.setAttribute('class', [...cur].join(' '));
        },
        toggle: (c, force) => {
          const has = this.classList.contains(c);
          const next = force === undefined ? !has : Boolean(force);
          if (next) this.classList.add(c);
          else this.classList.remove(c);
          return next;
        },
        contains: (c) => (this.getAttribute('class') || '').split(/\s+/).includes(c),
      };
      this._value = '';
      this.disabled = false;
      this.hidden = false;
      this.scrollTop = 0;
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
    get className() {
      return this.getAttribute('class') || '';
    }
    set className(v) {
      this.setAttribute('class', String(v ?? ''));
    }
    get id() {
      return this.getAttribute('id') || '';
    }
    set id(v) {
      this.setAttribute('id', String(v ?? ''));
    }
    get children() {
      return this.childNodes.filter((n) => n.nodeType === 1);
    }
    get childElementCount() {
      return this.children.length;
    }
    get textContent() {
      return this.childNodes.map((n) => n.textContent || '').join('');
    }
    set textContent(v) {
      this.childNodes.length = 0;
      if (v !== '' && v !== null && v !== undefined) {
        this.appendChild(new DomText(String(v), this.ownerDocument));
      }
    }
    setAttribute(name, value) {
      const k = String(name);
      this.attributes.set(k, String(value));
      if (k === 'disabled') this.disabled = true;
      if (k === 'hidden') this.hidden = true;
    }
    removeAttribute(name) {
      const k = String(name);
      this.attributes.delete(k);
      if (k === 'disabled') this.disabled = false;
      if (k === 'hidden') this.hidden = false;
    }
    getAttribute(name) {
      return this.attributes.has(String(name)) ? this.attributes.get(String(name)) : null;
    }
    hasAttribute(name) {
      return this.attributes.has(String(name));
    }
    matches(selector) {
      return matchSelector(this, selector);
    }
    closest(selector) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matchSelector(cur, selector)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(selector) {
      const out = [];
      const walk = (node) => {
        for (const child of node.childNodes) {
          if (child.nodeType === 1) {
            if (matchSelector(child, selector)) out.push(child);
            walk(child);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] ?? null;
    }
    focus() {
      this.ownerDocument.activeElement = this;
    }
    blur() {
      if (this.ownerDocument.activeElement === this) {
        this.ownerDocument.activeElement = this.ownerDocument.body;
      }
    }
    scrollIntoView() {}
  }

  class DomDocument extends DomNode {
    constructor() {
      super(9, '#document', null);
      this.ownerDocument = this;
      this.documentElement = new DomElement('html', this);
      this.head = new DomElement('head', this);
      this.body = new DomElement('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.appendChild(this.documentElement);
      this.activeElement = this.body;
      this.defaultView = null;
    }
    createElement(tag) {
      return new DomElement(tag, this);
    }
    createElementNS(_ns, tag) {
      return new DomElement(tag, this);
    }
    createTextNode(text) {
      return new DomText(text, this);
    }
    createComment(text) {
      return new DomComment(text, this);
    }
    querySelector(sel) {
      return this.documentElement.querySelector(sel);
    }
    querySelectorAll(sel) {
      return this.documentElement.querySelectorAll(sel);
    }
    getElementById(id) {
      return this.querySelector(`#${id}`);
    }
  }

  const documentObj = new DomDocument();
  const windowObj = {
    document: documentObj,
    Node: DomNode,
    Element: DomElement,
    HTMLElement: DomElement,
    HTMLDialogElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLButtonElement: DomElement,
    HTMLIFrameElement: DomElement,
    Text: DomText,
    Comment: DomComment,
    Event: DomEvent,
    MouseEvent: DomEvent,
    KeyboardEvent: DomEvent,
    innerWidth: 1600,
    matchMedia: (q) => ({ matches: q.includes('90rem'), addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() {
      return true;
    },
    requestAnimationFrame: (fn) => setTimeout(fn, 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
  };
  windowObj.window = windowObj;
  documentObj.defaultView = windowObj;
  return { documentObj, windowObj };
}

function getReactProps(el) {
  const key = Object.keys(el || {}).find((k) => k.startsWith('__reactProps'));
  return key ? el[key] : null;
}

async function flush(ticks = 6) {
  for (let i = 0; i < ticks; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

async function withDomHarness(t, run) {
  const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellDistEntry}`);
    }
    t.skip('shell-dist/shell.js is not built in pre-build unit lane');
    return;
  }
  const { documentObj, windowObj } = createDomShim();
  const keys = [
    'window',
    'document',
    'Node',
    'Element',
    'HTMLElement',
    'HTMLDialogElement',
    'HTMLInputElement',
    'HTMLSelectElement',
    'HTMLButtonElement',
    'HTMLIFrameElement',
    'Text',
    'Comment',
    'Event',
    'MouseEvent',
    'KeyboardEvent',
    'requestAnimationFrame',
    'cancelAnimationFrame',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
  }
  let handle = null;
  try {
    const shell = await import(pathToFileURL(shellDistEntry).href);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'rail-search-react-test' });
    await flush();
    await run({ shell, container, documentObj, windowObj, handle });
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
}

function makeSampleDh() {
  const klineRows = Array.from({ length: 65 }, (_, i) => ({
    date: `2026-09-${String((i % 28) + 1).padStart(2, '0')}`,
    open: 130 + i * 0.2,
    high: 133 + i * 0.2,
    low: 129 + i * 0.2,
    close: 132 + i * 0.2,
    volume: 1200000 + i * 5000,
    amount: 160000000 + i * 1000000,
  }));
  return {
    symbol: '000858.SZ',
    assetType: 'stock',
    quote: {
      '简称': '五粮液',
      '时间': '2026-12-16',
      close: 145.6,
      yclose: 143.2,
      open: 144.0,
      high: 146.5,
      low: 143.1,
      vol: 3450000,
      amount: 501200000,
    },
    orderBook: {
      yclose: 143.2,
      time: '14:32:08',
      committeeRatioPct: 18.42,
      committeeDiffLots: 240,
      maxLots: 500,
      asks: [
        { price: 145.61, lots: 120 },
        { price: 145.62, lots: 210 },
        { price: 145.63, lots: 150 },
        { price: 145.64, lots: 90 },
        { price: 145.65, lots: 80 },
      ],
      bids: [
        { price: 145.6, lots: 300 },
        { price: 145.59, lots: 260 },
        { price: 145.58, lots: 140 },
        { price: 145.57, lots: 110 },
        { price: 145.56, lots: 80 },
      ],
    },
    profile: {
      SECURITY_NAME_ABBR: '五粮液',
      EM2016: '白酒',
      INDUSTRYCSRC1: '酒、饮料和精制茶制造业',
      REG_CAPITAL: 388160.8,
      CHAIRMAN: '曾从钦',
      EMP_NUM: 25390,
      ORG_PROFILE: '主要从事白酒生产和销售。',
    },
    klineRows,
    financials: [
      { REPORTDATE: '2026-09-30', TOTAL_OPERATE_INCOME: 67916000000, PARENT_NETPROFIT: 24931000000, WEIGHTAVG_ROE: 18.42 },
      { REPORTDATE: '2026-06-30', TOTAL_OPERATE_INCOME: 50648000000, PARENT_NETPROFIT: 19057000000, WEIGHTAVG_ROE: 14.12 },
      { REPORTDATE: '2026-03-31', TOTAL_OPERATE_INCOME: 34833000000, PARENT_NETPROFIT: 14045000000, WEIGHTAVG_ROE: 10.2 },
    ],
    fundFlow: [
      { date: '2026-12-16', main_force_inflow: 85200000, super_large_inflow: 52100000 },
      { date: '2026-12-15', main_force_inflow: -31200000, super_large_inflow: -18000000 },
    ],
    margin: [{ date: '2026-12-15', financing_balance: 5400000000, financing_buy: 220000000, financing_repay: 180000000 }],
    news: [
      { title: '五粮液发布最新渠道调研纪要', published_at: '2026-12-16', url: 'https://example.com/news/1' },
      { title: '恶意协议过滤验证', published_at: '2026-12-15', url: 'javascript:alert(1)' },
    ],
    announcements: [
      { title: '关于中期分红实施公告', date: '2026-12-14', url: 'https://example.com/ann/1' },
    ],
    loadedTopics: { capital: true, news: true, announcements: true },
  };
}

test('AssetWindRail and AssetSearchBox source obey UI_STANDARDS, zero innerHTML, zero raw SVG, and zero status dots', () => {
  const railSrc = readText('app/research_web/ui_frontend/src/AssetWindRail.tsx');
  const searchSrc = readText('app/research_web/ui_frontend/src/AssetSearchBox.tsx');
  const workspaceSrc = readText('app/research_web/ui_frontend/src/AssetWorkspace.tsx');
  const bridgeSrc = readText('app/research_web/ui/asset-page-bridge.mjs');
  const appearanceCss = readText('app/research_web/ui/appearance.css');

  for (const [name, src] of [
    ['AssetWindRail.tsx', railSrc],
    ['AssetSearchBox.tsx', searchSrc],
  ]) {
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name} must not use dangerouslySetInnerHTML`);
    assert.doesNotMatch(src, /\.innerHTML\b/, `${name} must not assign innerHTML`);
    assert.doesNotMatch(src, /<svg\b/i, `${name} must not inline raw <svg>`);
    assert.doesNotMatch(src, /rwb-rail-status-dot/, `${name} must not render status dots`);
  }

  assert.ok(railSrc.includes('data-rwb-react-wind-rail="true"'));
  assert.ok(searchSrc.includes('data-rwb-react-asset-search="true"'));
  assert.ok(searchSrc.includes('data-asset-search-slot=""'));
  assert.ok(workspaceSrc.includes('AssetWindRail'));
  assert.ok(workspaceSrc.includes('AssetSearchBox'));
  assert.ok(bridgeSrc.includes('data-rwb-react-wind-rail="true"'));
  assert.ok(bridgeSrc.includes('data-rwb-react-asset-search'));
  assert.ok(appearanceCss.includes('var(--glass-menu-shadow'), 'asset-search-popup should consume optical menu shadow token');
});

test('asset-page-bridge skips legacy DOM mutations when React wind rail and asset search markers are present', () => {
  const { documentObj, windowObj } = createDomShim();
  const root = documentObj.createElement('div');
  documentObj.body.appendChild(root);

  const page = documentObj.createElement('section');
  page.setAttribute('data-asset-identity', 'stock:000858.SZ');
  page.setAttribute('data-rwb-react-asset', 'true');
  const cockpit = documentObj.createElement('div');
  cockpit.className = 'asset-wind-cockpit';
  const rail = documentObj.createElement('div');
  rail.className = 'asset-cockpit-rail';
  const hero = documentObj.createElement('div');
  hero.className = 'asset-rail-hero';
  const reactRail = documentObj.createElement('div');
  reactRail.setAttribute('data-rwb-wind-rail', '1');
  reactRail.setAttribute('data-rwb-react-wind-rail', 'true');
  reactRail.textContent = 'react-owned-rail';
  rail.appendChild(hero);
  rail.appendChild(reactRail);
  cockpit.appendChild(rail);
  page.appendChild(cockpit);

  const searchSlot = documentObj.createElement('div');
  searchSlot.setAttribute('data-asset-search-slot', '');
  searchSlot.setAttribute('data-rwb-react-asset-search', 'true');
  searchSlot.textContent = 'react-owned-search';
  page.appendChild(searchSlot);
  root.appendChild(page);

  let renders = 0;
  const bridge = createAssetPageBridge({
    api: { searchAssets: async () => ({ status: 'ready', items: [] }) },
    notify: () => {},
    root,
    getState: () => ({ route: { page: 'assets', section: 'assets', asset: '000858.SZ', assetView: 'overview' } }),
    render: () => {
      renders += 1;
    },
    safeLog: () => {},
    document: documentObj,
    window: windowObj,
    location: { hash: '#/assets?asset=000858.SZ' },
  });

  bridge.assetDataHub.state.symbol = '000858.SZ';
  bridge.assetDataHub.state.data = makeSampleDh();

  // mountSearchSlot must not overwrite React search slot
  bridge.mountSearchSlot();
  assert.equal(searchSlot.textContent, 'react-owned-search');

  // mountIndicators / syncWindRightRail must not overwrite React wind rail
  bridge.mountIndicators(true);
  assert.equal(reactRail.textContent, 'react-owned-rail');

  // getWindRailModel & getAssetSearchModel expose structured state and callbacks
  const railModel = bridge.getWindRailModel();
  assert.ok(railModel);
  assert.equal(railModel.vm.symbol, '000858.SZ');
  assert.equal(typeof railModel.onToggleLayout, 'function');
  assert.equal(typeof railModel.onToggleOrderBookUnit, 'function');
  assert.equal(typeof railModel.onSelectTab, 'function');
  assert.equal(typeof railModel.onOpenF9, 'function');

  const prevUnit = railModel.orderBookUnit;
  railModel.onToggleOrderBookUnit();
  assert.notEqual(bridge.getWindRailModel().orderBookUnit, prevUnit);
  assert.ok(renders >= 1);

  const model = assetWorkspaceModel({
    route: { page: 'assets', section: 'assets', asset: '000858.SZ', assetView: 'overview' },
    assetBridge: bridge,
    assetDataHubState: bridge.assetDataHub.state,
  });
  assert.equal(model.windRail?.vm?.symbol, '000858.SZ');
  assert.equal(typeof model.assetSearch?.searchAssets, 'function');
});

test('AssetWindRail mounts in React 19 with dual/single layouts, 手/额 toggle, tabs, F9 links, XSS/protocol safety, and skeleton loading', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const vm = buildWindRailViewModel({
      dh: makeSampleDh(),
      ext: { pe_dynamic: 16.5, pb: 4.2, total_market_cap: 5650e8, float_market_cap: 5650e8 },
      now: new Date('2026-12-16T06:32:00Z'),
    });

    const events = { layout: 0, unit: 0, tabs: [], f9: [], news: [] };
    handle.render({
      children: h(
        'div',
        null,
        h(shell.AssetWindRailLiveStamp, { liveTime: vm.liveTime, tradingStatus: vm.tradingStatus }),
        h(shell.AssetWindRailHeadTools, {
          badges: vm.badges,
          isDual: true,
          wideViewport: true,
          onToggleLayout: () => {
            events.layout += 1;
          },
        }),
        h(shell.AssetWindRail, {
          vm,
          isDual: true,
          orderBookUnit: 'amount',
          onToggleOrderBookUnit: () => {
            events.unit += 1;
          },
          onOpenF9: (tab) => {
            events.f9.push(tab);
          },
          onNewsClick: (item) => {
            events.news.push(item.title);
          },
        }),
      ),
    });
    await flush();

    // Live stamp renders text without status dots
    const liveStamp = container.querySelector('[data-rwb-rail-live-stamp]');
    assert.ok(liveStamp);
    assert.match(liveStamp.textContent, /14:32:08/);
    assert.equal(container.querySelector('.rwb-rail-status-dot'), null);

    // Dual body + orderbook + financials + mini bars + intel
    assert.ok(container.querySelector('[data-rwb-react-wind-rail="true"]'));
    assert.ok(container.querySelector('.rwb-wr-body.is-dual'));
    assert.equal(container.querySelector('.rwb-wr-tabs'), null);
    assert.ok(container.querySelector('.rwb-wr-bars-wrap'));

    // Safe external links only: https kept as <a>, javascript: downgraded to <div>
    const links = container.querySelectorAll('.rwb-wr-mini-item.is-link');
    assert.ok(links.length >= 1);
    for (const a of links) {
      assert.match(a.getAttribute('href') || '', /^https?:\/\//i);
    }
    assert.ok(container.textContent.includes('恶意协议过滤验证'));

    // Toggle layout, unit, F9 callbacks
    const layoutBtn = container.querySelector('[data-rwb-rail-layout-toggle]');
    assert.ok(layoutBtn);
    assert.equal(layoutBtn.getAttribute('aria-pressed'), 'true');
    getReactProps(layoutBtn).onClick({ preventDefault() {} });
    assert.equal(events.layout, 1);

    const unitBtn = container.querySelector('.rwb-ob-unit-btn');
    assert.ok(unitBtn);
    getReactProps(unitBtn).onClick({ preventDefault() {} });
    assert.equal(events.unit, 1);

    const f9FinBtn = container.querySelector('[data-rwb-rail-f9-tab="financials"]');
    assert.ok(f9FinBtn);
    getReactProps(f9FinBtn).onClick({ preventDefault() {} });
    assert.deepEqual(events.f9, ['financials']);

    // Single-column mode with 基本/资金/快讯 tabs + loading skeleton when orderBook is null
    const vmLoadingOb = { ...vm, orderBook: null, hasCapitalData: false, capitalRows: [] };
    handle.render({
      children: h(shell.AssetWindRail, {
        vm: vmLoadingOb,
        isDual: false,
        activeTab: 'basic',
        orderBookUnit: 'lots',
        onSelectTab: (tab) => {
          events.tabs.push(tab);
        },
        onOpenF9: (tab) => {
          events.f9.push(tab);
        },
      }),
    });
    await flush();

    assert.ok(container.querySelector('.rwb-wr-body.is-single'));
    assert.ok(container.querySelector('.rwb-wr-ob.is-empty .rwb-inline-skel-rows'));
    assert.equal(container.querySelector('.rwb-ob-book'), null, 'orderbook skeleton must be mutually exclusive with rows');

    const capitalTab = container.querySelector('[data-rwb-rail-tab="capital"]');
    assert.ok(capitalTab);
    const scrollCalls = [];
    const singlePane = container.querySelector('.rwb-wr-body.is-single .rwb-wr-pane');
    singlePane.scrollIntoView = (opts) => scrollCalls.push(opts);
    getReactProps(capitalTab).onClick({ preventDefault() {} });
    assert.deepEqual(events.tabs, ['capital']);
    assert.equal(scrollCalls.at(-1)?.behavior, 'smooth');

    // Dual reduced-motion: data-motion="reduced" forces behavior: 'auto'
    container.ownerDocument.documentElement.setAttribute('data-motion', 'reduced');
    const newsTab = container.querySelector('[data-rwb-rail-tab="news"]');
    assert.ok(newsTab);
    getReactProps(newsTab).onClick({ preventDefault() {} });
    assert.equal(scrollCalls.at(-1)?.behavior, 'auto');
    container.ownerDocument.documentElement.removeAttribute('data-motion');

    // Render capital loading skeleton
    handle.render({
      children: h(shell.AssetWindRail, {
        vm: vmLoadingOb,
        isDual: false,
        activeTab: 'capital',
        loadingTab: 'capital',
      }),
    });
    await flush();
    assert.ok(container.querySelector('.rwb-wr-mini-list .rwb-inline-skel-rows'));
  });
});

test('AssetSearchBox mounts in React 19 with pinyin Enter selection, Arrow navigation, Escape close, recent history, and cold-start/stale/error states', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const store = new Map();
    const storage = {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    };
    storage.setItem(
      'rwb.asset.recent.v1:user-a',
      JSON.stringify([{ symbol: '000858.SZ', name: '五粮液', assetType: 'stock' }]),
    );

    const selected = [];
    const calls = [];
    let mode = 'ready';

    const searchAssets = async (q, opts) => {
      calls.push({ q, signal: opts?.signal });
      if (mode === 'error') {
        throw new Error('登录状态已失效，请重新登录');
      }
      if (mode === 'stale') {
        mode = 'ready';
        return {
          status: 'stale',
          items: [{ asset: '600519.SH', name: '贵州茅台', asset_type: 'stock' }],
          total_count: 5000,
        };
      }
      if (q === 'gzmt') {
        return {
          status: 'ready',
          items: [
            { asset: '600519.SH', name: '贵州茅台', asset_type: 'stock' },
            { asset: 'javascript:alert(1)', name: 'evil', asset_type: 'stock' },
            { asset: '000858.SZ', name: '五粮液', asset_type: 'stock' },
          ],
          total_count: 5000,
        };
      }
      return { status: 'ready', items: [], total_count: 5000 };
    };

    handle.render({
      children: h(shell.AssetSearchBox, {
        className: 'asset-subnav-search',
        accountNamespace: 'user-a',
        multiAsset: true,
        debounceMs: 5,
        pollMs: 10,
        storage,
        searchAssets,
        onSelect: (item) => {
          selected.push(item);
        },
      }),
    });
    await flush();

    const slot = container.querySelector('[data-asset-search-slot][data-rwb-react-asset-search="true"]');
    assert.ok(slot);
    const input = slot.querySelector('#asset-search-input');
    assert.ok(input);
    assert.equal(input.getAttribute('role'), 'combobox');

    // Focus empty opens recent history
    getReactProps(input).onFocus();
    await flush();
    assert.ok(slot.querySelector('.asset-search-popup.is-recent'));
    assert.ok(slot.textContent.includes('五粮液'));

    // Clear recent history
    const clearBtn = slot.querySelector('[data-asset-search-clear-recent]');
    assert.ok(clearBtn);
    getReactProps(clearBtn).onMouseDown({ preventDefault() {}, stopPropagation() {} });
    await flush();
    assert.ok(slot.textContent.includes('暂无最近浏览记录'));

    // Type pinyin abbreviation 'GZMT' (NFKC + lowercase) -> filters malformed candidate
    input.value = ' ＧＺＭＴ ';
    getReactProps(input).onChange({ currentTarget: input });
    await new Promise((r) => setTimeout(r, 30));
    await flush();

    const options = slot.querySelectorAll('[data-asset-search-result]');
    assert.equal(options.length, 2, 'malformed javascript: asset must be rejected');
    assert.equal(options[0].getAttribute('aria-selected'), 'true');
    assert.ok(options[0].textContent.includes('600519.SH'));

    // ArrowDown moves selection to second item, Enter selects it
    getReactProps(input).onKeyDown({ key: 'ArrowDown', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    assert.equal(slot.querySelectorAll('[data-asset-search-result]')[1].getAttribute('aria-selected'), 'true');

    getReactProps(input).onKeyDown({ key: 'Enter', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    assert.equal(selected.length, 1);
    assert.equal(selected[0].asset, '000858.SZ');
    assert.equal(slot.querySelector('.asset-search-popup'), null);

    // Error state displays error note + borderless retry button
    mode = 'error';
    input.value = 'err';
    getReactProps(input).onChange({ currentTarget: input });
    await new Promise((r) => setTimeout(r, 30));
    await flush();
    assert.ok(slot.textContent.includes('登录状态已失效'));
    const retryBtn = slot.querySelector('[data-asset-search-retry]');
    assert.ok(retryBtn);

    // Escape 3-stage progression: (1) close popup, (2) clear text, (3) blur input
    // Also verify search-enhance.mjs skips [data-rwb-react-asset-search="true"] so native Escape never hijacks it.
    const enhancer = createSearchBoxEnhancer({ doc: container.ownerDocument });
    enhancer.scan(container);
    assert.equal(slot.classList.contains('rwb-search-enhanced'), false, 'search-enhance must skip React AssetSearchBox');

    input.focus();
    getReactProps(input).onKeyDown({ key: 'Escape', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    assert.equal(slot.querySelector('.asset-search-popup'), null, '1st Escape closes popup');
    assert.equal(input.value, 'err', '1st Escape keeps text for quick editing');

    getReactProps(input).onKeyDown({ key: 'Escape', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    assert.equal(input.value, '', '2nd Escape clears query');
    assert.equal(slot.querySelector('.asset-search-popup'), null, '2nd Escape keeps popup closed');

    getReactProps(input).onKeyDown({ key: 'Escape', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    assert.notEqual(container.ownerDocument.activeElement, input, '3rd Escape blurs input');
    enhancer.dispose();

    // Immediate Enter before debounce selects first matching candidate
    mode = 'ready';
    input.value = 'gzmt';
    getReactProps(input).onChange({ currentTarget: input });
    getReactProps(input).onKeyDown({ key: 'Enter', nativeEvent: { isComposing: false }, preventDefault() {} });
    await new Promise((r) => setTimeout(r, 30));
    await flush();
    assert.equal(selected.length, 2);
    assert.equal(selected[1].asset, '600519.SH');
  });
});

test('AssetSearchBox supports 180ms default debounce, clean 指数/ETF/A股/债券 category badges, ArrowDown recents, and 8-item localStorage cap with safe try/catch', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const store = new Map();
    const storage = {
      getItem: (k) => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: (k) => store.delete(k),
    };
    // Seed 9 existing items to verify storage write caps strictly at 8
    const seed = Array.from({ length: 9 }, (_, i) => ({
      symbol: `60000${i}.SH`,
      name: `测试股${i}`,
      assetType: 'stock',
    }));
    storage.setItem('rwb.asset.recent.v1:user-cap', JSON.stringify(seed));

    const searchCalls = [];
    const searchAssets = async (q) => {
      searchCalls.push({ q, at: Date.now() });
      return {
        status: 'ready',
        items: [
          { asset: '000300.SH', name: '沪深300', asset_type: 'index' },
          { asset: '510300.SH', name: '沪深300ETF', asset_type: 'etf' },
          { asset: '600519.SH', name: '贵州茅台', asset_type: 'stock' },
          { asset: '113050.SH', name: '南银转债', asset_type: 'bond' },
        ],
        total_count: 4,
      };
    };

    const selected = [];
    handle.render({
      children: h(shell.AssetSearchBox, {
        accountNamespace: 'user-cap',
        multiAsset: true,
        storage,
        searchAssets,
        onSelect: (item) => selected.push(item),
      }),
    });
    await flush();

    const slot = container.querySelector('[data-asset-search-slot][data-rwb-react-asset-search="true"]');
    const input = slot.querySelector('#asset-search-input');

    // ArrowDown on closed empty input opens recent history (capped at 8)
    getReactProps(input).onKeyDown({ key: 'ArrowDown', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    const recentOpts = slot.querySelectorAll('[data-asset-search-result]');
    assert.equal(recentOpts.length, 8, 'recent history popup must show at most 8 items');

    // Default 180ms debounce: rapid typing should not fire within 60ms, and should fire after ~210ms
    const t0 = Date.now();
    input.value = '300';
    getReactProps(input).onChange({ currentTarget: input });
    await new Promise((r) => setTimeout(r, 60));
    assert.equal(searchCalls.length, 0, '180ms debounce must hold request at 60ms');
    await new Promise((r) => setTimeout(r, 170));
    await flush();
    assert.equal(searchCalls.length, 1, '180ms debounce must fire after ~230ms');
    assert.ok(searchCalls[0].at - t0 >= 150, `expected >=150ms debounce, got ${searchCalls[0].at - t0}ms`);

    // Verify clean category badges: 指数 / ETF / A股 / 债券
    const badges = Array.from(slot.querySelectorAll('.asset-search-tag')).map((el) => ({
      text: el.textContent,
      cat: el.getAttribute('data-asset-category'),
    }));
    assert.deepEqual(
      badges.map((b) => b.text),
      ['指数', 'ETF', 'A股', '债券'],
    );
    assert.deepEqual(
      badges.map((b) => b.cat),
      ['指数', 'ETF', 'A股', '债券'],
    );

    // ArrowUp wraps to last item (债券), Enter selects it, and localStorage persists at most 8 items
    getReactProps(input).onKeyDown({ key: 'ArrowUp', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    getReactProps(input).onKeyDown({ key: 'Enter', nativeEvent: { isComposing: false }, preventDefault() {} });
    await flush();
    assert.equal(selected.length, 1);
    assert.equal(selected[0].asset, '113050.SH');
    const persisted = JSON.parse(storage.getItem('rwb.asset.recent.v1:user-cap'));
    assert.equal(persisted.length, 8, 'localStorage recent persistence must be capped at 8 items');
    assert.equal(persisted[0].symbol, '113050.SH');

    // Throwing storage never breaks render or selection
    const brokenStorage = {
      getItem: () => {
        throw new Error('QuotaExceededError');
      },
      setItem: () => {
        throw new Error('QuotaExceededError');
      },
      removeItem: () => {
        throw new Error('QuotaExceededError');
      },
    };
    handle.render({
      children: h(shell.AssetSearchBox, {
        accountNamespace: 'user-broken',
        multiAsset: true,
        debounceMs: 5,
        storage: brokenStorage,
        searchAssets,
        onSelect: (item) => selected.push(item),
      }),
    });
    await flush();
    const input2 = container.querySelector('#asset-search-input');
    getReactProps(input2).onFocus();
    await flush();
    assert.ok(container.textContent.includes('暂无最近浏览记录'));
  });
});

test('AssetWorkspace integrates React AssetWindRail on stock detail and AssetSearchBox on watchlist & search landings', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const dh = makeSampleDh();
    const vm = buildWindRailViewModel({
      dh,
      ext: { pe_dynamic: 16.5, pb: 4.2, total_market_cap: 5650e8, float_market_cap: 5650e8 },
      now: new Date('2026-12-16T06:32:00Z'),
    });
    const baseProps = {
      section: 'assets',
      accountNamespace: 'single-user',
      draftInstanceId: 'single-user:assets',
      symbol: '000858.SZ',
      assetType: 'stock',
      assetIdentity: 'stock:000858.SZ',
      assetName: '五粮液',
      activeTopic: 'overview',
      title: '五粮液',
      topicTabs: [{ id: 'overview', label: '概览', active: true }],
      terminalSnapshot: {
        symbol: '000858.SZ',
        price: '145.60',
        change: '+2.40',
        changePct: '+1.68%',
        tone: 'up',
        quoteDate: '2026-12-16',
        marketStamp: 'SZSE CNY',
      },
      windRail: {
        vm,
        layoutPref: 'dual',
        isDual: true,
        wideViewport: true,
        activeTab: 'basic',
        loadingTab: '',
        orderBookUnit: 'amount',
      },
    };

    handle.render({ children: h(shell.AssetWorkspace, baseProps) });
    await flush();

    assert.ok(container.querySelector('.asset-wind-cockpit.has-rail.rwb-rail-dual'));
    assert.ok(container.querySelector('.asset-cockpit-rail.rwb-has-wind-rail.is-dual'));
    assert.ok(container.querySelector('[data-rwb-react-wind-rail="true"]'));
    assert.ok(container.querySelector('[data-rwb-rail-head-tools="1"]'));
    assert.ok(container.querySelector('[data-rwb-rail-live-stamp="1"]'));
    assert.equal(container.querySelector('.asset-rail-fin'), null, 'fallback non-Wind rail must not duplicate DOM');

    // Landing mode: watchlist subnav search
    handle.render({
      children: h(shell.AssetWorkspace, {
        ...baseProps,
        symbol: '',
        assetIdentity: 'stock:',
        landingMode: 'watchlist',
        terminalSnapshot: null,
        windRail: null,
      }),
    });
    await flush();
    assert.ok(container.querySelector('.asset-subnav-search[data-asset-search-slot][data-rwb-react-asset-search="true"]'));

    // Landing mode: search hero
    handle.render({
      children: h(shell.AssetWorkspace, {
        ...baseProps,
        symbol: '',
        assetIdentity: 'stock:',
        landingMode: 'search',
        terminalSnapshot: null,
        windRail: null,
      }),
    });
    await flush();
    assert.ok(container.querySelector('.asset-landing-search[data-asset-search-slot][data-rwb-react-asset-search="true"]'));
  });
});

test('stock rail offers only connected topics in both layouts', async (t) => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    for (const symbol of ['09988.HK', 'BRK.B.US', '600519.SH']) {
      const domestic = symbol.endsWith('.SH');
      const vm = buildWindRailViewModel({ dh: { symbol, assetType: 'stock' } });
      vm.consensus = { years: [], ratingLabel: '买入' };
      for (const isDual of [true, false]) {
        const opts = { isDual, activeTab: 'news', loadingTab: 'news' };
        handle.render({ children: h(shell.AssetWindRail, { vm, ...opts }) });
        await flush();
        const html = renderWindRailBodyHtml(vm, opts);
        for (const target of ['news', 'financials', 'research']) {
          const selector = `data-rwb-rail-f9-tab="${target}"`;
          const expected = target === 'news' ? domestic : isDual && (target === 'financials' || domestic);
          assert.equal(Boolean(container.querySelector(`[${selector}]`)), expected, symbol);
          assert.equal(html.includes(selector), expected, symbol);
        }
        assert.equal(container.textContent.includes('该市场暂未接入此专题'), !domestic);
        assert.equal(html.includes('该市场暂未接入此专题'), !domestic);
        assert.equal(Boolean(container.querySelector('.rwb-wr-skel')), domestic);
        assert.equal(html.includes('rwb-wr-skel'), domestic);
      }
    }
  });
});

test('stock rail loads news and announcements only on connected markets through both event paths', async () => {
  for (const symbol of ['09988.HK', 'BRK.B.US', '600519.SH']) {
    const { documentObj, windowObj } = createDomShim();
    const root = documentObj.createElement('div');
    const route = { page: 'assets', section: 'assets', asset: symbol, assetView: 'overview' };
    const bridge = createAssetPageBridge({
      api: {}, root, document: documentObj, window: windowObj,
      getState: () => ({ route }),
      render() {}, notify() {}, safeLog() {}, location: { hash: `#/assets?asset=${symbol}` },
    });
    bridge.assetDataHub.state.symbol = symbol;
    bridge.assetDataHub.state.data = { symbol, assetType: 'stock' };
    const calls = [];
    bridge.assetDataHub.loadTopic = (topic) => { calls.push(topic); };
    const expected = symbol.endsWith('.SH') ? ['news', 'announcements'] : [];
    const rail = bridge.getWindRailModel();
    rail.onSelectTab('news');
    assert.deepEqual(calls, expected);
    calls.length = 0;
    const target = documentObj.createElement('button');
    target.setAttribute('data-rwb-rail-tab', 'news');
    assert.equal(await bridge.handleClick({ target, preventDefault() {} }), true);
    assert.deepEqual(calls, expected);
    calls.length = 0;
    route.asset = 'BABA.US';
    rail.onSelectTab('news');
    assert.equal(await bridge.handleClick({ target, preventDefault() {} }), true);
    assert.deepEqual(calls, [], 'a stale button cannot load topics before the new snapshot arrives');
  }
});

test('overseas stock quote source follows the active symbol and never uses financials', async (t) => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    for (const [symbol, provider, daily, expected] of [
      ['09988.HK', ' quote_feed ', 'daily_feed', 'quote_feed'],
      ['AAPL.US', '  ', ' daily_feed ', 'daily_feed'],
      ['AAPL.US', 42, 'daily_feed', 'daily_feed'],
      ['AAPL.US', '', ' ', ''],
      ['600519.SH', 'quote_feed', 'daily_feed', ''],
    ]) {
      const snapshot = { symbol, assetType: 'stock', profile: { TRADE_MARKET: '日线' },
        quoteMeta: { provider }, klineMeta: { provider: daily }, financialsMeta: { provider: 'reports' } };
      const vm = buildWindRailViewModel({ dh: snapshot });
      for (const isDual of [false, true]) {
        handle.render({ children: h(shell.AssetWindRail, { vm, isDual, orderBookUnit: 'amount' }) });
        await flush();
        const rows = container.querySelectorAll('.rwb-wr-prof-row');
        const html = renderWindRailBodyHtml(vm, { isDual });
        assert.equal(html.includes('行情来源'), Boolean(expected), symbol);
        if (expected) assert.ok(html.includes(expected));
        if (symbol.endsWith('.US')) assert.ok(container.textContent.includes('币种待核'));
        const sources = Array.from(rows).filter((row) => row.textContent.startsWith('行情来源'));
        assert.deepEqual(sources.map((row) => row.textContent), expected ? [`行情来源${expected}`] : [], symbol);
      }
    }
  });
});
