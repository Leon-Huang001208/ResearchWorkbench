import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

import { createAssetF9Controller } from '../../app/research_web/ui/asset-f9-view.mjs';

const rootDir = path.resolve(new URL('../../', import.meta.url).pathname);
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');

const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
const h = (type, props, ...children) => {
  const normalizedProps = props ? { ...props } : {};
  if (children.length === 1) normalizedProps.children = children[0];
  else if (children.length > 1) normalizedProps.children = children;
  return {
    $$typeof: REACT_ELEMENT_TYPE,
    type,
    key: normalizedProps.key ?? null,
    props: normalizedProps,
  };
};

function createDomShim() {
  const listeners = Symbol('listeners');
  const matchSimple = (el, partSel) => {
    if (!el || el.nodeType !== 1) return false;
    const parts = partSel.match(
      /(:not\([^)]+\)|\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g,
    );
    if (!parts) return false;
    return parts.every((p) => {
      if (p.startsWith(':not(')) {
        return !matchSimple(el, p.slice(5, -1));
      }
      if (p.startsWith('#')) return el.getAttribute('id') === p.slice(1);
      if (p.startsWith('.')) {
        return (el.getAttribute('class') || '').split(/\s+/).includes(p.slice(1));
      }
      if (p.startsWith('[')) {
        const inner = p.slice(1, -1);
        const eq = inner.indexOf('=');
        if (eq === -1) return el.hasAttribute(inner);
        const attr = inner.slice(0, eq).trim();
        const val = inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
        if (attr === 'value' && 'value' in el) return String(el.value) === val;
        return el.getAttribute(attr) === val;
      }
      return el.tagName.toLowerCase() === p.toLowerCase();
    });
  };
  const matchesSelector = (el, sel) => {
    const groups = String(sel)
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    return groups.some((group) => {
      const tokens = group.split(/\s+/).filter(Boolean);
      if (!tokens.length) return false;
      if (!matchSimple(el, tokens[tokens.length - 1])) return false;
      let cur = el.parentNode;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
        while (cur && !matchSimple(cur, tokens[i])) cur = cur.parentNode;
        if (!cur) return false;
        cur = cur.parentNode;
      }
      return true;
    });
  };

  class Node {
    constructor(nodeType) {
      this.nodeType = nodeType;
      this.childNodes = [];
      this.parentNode = null;
      this[listeners] = new Map();
    }
    get firstChild() {
      return this.childNodes[0] || null;
    }
    get lastChild() {
      return this.childNodes[this.childNodes.length - 1] || null;
    }
    get nextSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx >= 0 ? this.parentNode.childNodes[idx + 1] || null : null;
    }
    get isConnected() {
      let cur = this;
      while (cur) {
        if (cur === documentObj) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      const idx = ref ? this.childNodes.indexOf(ref) : -1;
      if (idx === -1) this.childNodes.push(child);
      else this.childNodes.splice(idx, 0, child);
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx !== -1) this.childNodes.splice(idx, 1);
      child.parentNode = null;
      return child;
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
      if (!this[listeners].has(type)) this[listeners].set(type, new Set());
      this[listeners].get(type).add(fn);
    }
    removeEventListener(type, fn) {
      this[listeners].get(type)?.delete(fn);
    }
    dispatchEvent(event) {
      event.target = event.target || this;
      let cur = this;
      while (cur) {
        event.currentTarget = cur;
        for (const fn of [...(cur[listeners].get(event.type) || [])]) fn.call(cur, event);
        if (!event.bubbles || event._stopped) break;
        cur = cur.parentNode;
      }
      return !event.defaultPrevented;
    }
  }

  class Text extends Node {
    constructor(data) {
      super(3);
      this.nodeValue = String(data ?? '');
    }
    get textContent() {
      return this.nodeValue;
    }
    set textContent(v) {
      this.nodeValue = String(v ?? '');
    }
  }

  class Comment extends Node {
    constructor(data) {
      super(8);
      this.nodeValue = String(data ?? '');
    }
  }

  class Element extends Node {
    constructor(tag) {
      super(1);
      this.tagName = String(tag).toUpperCase();
      this.nodeName = this.tagName;
      this.attributes = new Map();
      this.style = {
        setProperty(k, v) {
          this[k] = String(v);
        },
        removeProperty(k) {
          delete this[k];
        },
      };
      this.dataset = {};
      this.scrollTop = 0;
      this.ownerDocument = documentObj;
      const self = this;
      this.classList = {
        add(...cls) {
          const set = new Set((self.getAttribute('class') || '').split(/\s+/).filter(Boolean));
          for (const c of cls) if (c) set.add(c);
          self.setAttribute('class', [...set].join(' '));
        },
        remove(...cls) {
          const set = new Set((self.getAttribute('class') || '').split(/\s+/).filter(Boolean));
          for (const c of cls) set.delete(c);
          self.setAttribute('class', [...set].join(' '));
        },
        toggle(c, force) {
          const has = this.contains(c);
          const next = force === undefined ? !has : Boolean(force);
          if (next) this.add(c);
          else this.remove(c);
          return next;
        },
        contains(c) {
          return (self.getAttribute('class') || '').split(/\s+/).includes(c);
        },
      };
    }
    get children() {
      return this.childNodes.filter((n) => n.nodeType === 1);
    }
    get id() {
      return this.getAttribute('id') || '';
    }
    set id(v) {
      this.setAttribute('id', v);
    }
    get className() {
      return this.getAttribute('class') || '';
    }
    set className(v) {
      this.setAttribute('class', v);
    }
    get hidden() {
      return this.hasAttribute('hidden');
    }
    set hidden(v) {
      if (v) this.setAttribute('hidden', '');
      else this.removeAttribute('hidden');
    }
    get disabled() {
      return this.hasAttribute('disabled');
    }
    set disabled(v) {
      if (v) this.setAttribute('disabled', '');
      else this.removeAttribute('disabled');
    }
    setAttribute(name, value) {
      const k = String(name).toLowerCase();
      const v = String(value ?? '');
      this.attributes.set(k, v);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = v;
      }
    }
    getAttribute(name) {
      const k = String(name).toLowerCase();
      return this.attributes.has(k) ? this.attributes.get(k) : null;
    }
    hasAttribute(name) {
      return this.attributes.has(String(name).toLowerCase());
    }
    removeAttribute(name) {
      const k = String(name).toLowerCase();
      this.attributes.delete(k);
      if (k.startsWith('data-')) {
        const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        delete this.dataset[camel];
      }
    }
    get textContent() {
      return this.childNodes.map((c) => c.textContent || '').join('');
    }
    set textContent(v) {
      this.childNodes = [];
      if (v !== '' && v !== null && v !== undefined) {
        this.appendChild(new Text(v));
      }
    }
    get innerHTML() {
      return '';
    }
    set innerHTML(v) {
      this.childNodes = [];
      if (v) this.appendChild(new Text(String(v)));
    }
    matches(sel) {
      return matchesSelector(this, sel);
    }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matchesSelector(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(sel) {
      const results = [];
      const walk = (node) => {
        for (const ch of node.childNodes) {
          if (ch.nodeType === 1) {
            if (matchesSelector(ch, sel)) results.push(ch);
            walk(ch);
          }
        }
      };
      walk(this);
      return results;
    }
    querySelector(sel) {
      return this.querySelectorAll(sel)[0] || null;
    }
    getBoundingClientRect() {
      return { top: 0, left: 0, bottom: 0, right: 0, width: 0, height: 0 };
    }
    getClientRects() {
      return this.hidden ? [] : [{ width: 100, height: 40 }];
    }
    focus() {
      documentObj.activeElement = this;
    }
    blur() {
      if (documentObj.activeElement === this) documentObj.activeElement = documentObj.body;
    }
    remove() {
      this.parentNode?.removeChild(this);
    }
    click() {
      const ev = new MouseEvent('click', { bubbles: true, cancelable: true });
      this.dispatchEvent(ev);
    }
  }

  class HTMLElement extends Element {}
  class HTMLDialogElement extends HTMLElement {
    get open() {
      return this.hasAttribute('open');
    }
    set open(v) {
      if (v) this.setAttribute('open', '');
      else this.removeAttribute('open');
    }
    getClientRects() {
      return this.open ? [{ width: 640, height: 480 }] : [];
    }
    showModal() {
      this.setAttribute('open', '');
    }
    close() {
      this.removeAttribute('open');
    }
  }
  class HTMLInputElement extends HTMLElement {
    constructor(tag) {
      super(tag);
      this._value = '';
      this.checked = false;
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
  }
  class HTMLSelectElement extends HTMLElement {
    constructor(tag) {
      super(tag);
      this._value = '';
    }
    get options() {
      return this.querySelectorAll('option');
    }
    get value() {
      return this._value;
    }
    set value(v) {
      this._value = String(v ?? '');
    }
  }
  class HTMLButtonElement extends HTMLElement {}
  class HTMLIFrameElement extends HTMLElement {}

  class Event {
    constructor(type, init = {}) {
      this.type = type;
      this.bubbles = Boolean(init.bubbles);
      this.cancelable = Boolean(init.cancelable);
      this.defaultPrevented = false;
      this._stopped = false;
    }
    preventDefault() {
      this.defaultPrevented = true;
    }
    stopPropagation() {
      this._stopped = true;
    }
  }
  class MouseEvent extends Event {}
  class CustomEvent extends Event {
    constructor(type, init = {}) {
      super(type, init);
      this.detail = init.detail;
    }
  }

  const documentObj = new Node(9);
  documentObj.documentElement = new HTMLElement('html');
  documentObj.body = new HTMLElement('body');
  documentObj.documentElement.appendChild(documentObj.body);
  documentObj.appendChild(documentObj.documentElement);
  documentObj.activeElement = documentObj.body;
  documentObj.defaultView = null;
  documentObj.createElement = (tag) => {
    const t = String(tag).toLowerCase();
    if (t === 'dialog') return new HTMLDialogElement('dialog');
    if (t === 'input') return new HTMLInputElement('input');
    if (t === 'select') return new HTMLSelectElement('select');
    if (t === 'button') return new HTMLButtonElement('button');
    if (t === 'iframe') return new HTMLIFrameElement('iframe');
    return new HTMLElement(t);
  };
  documentObj.createElementNS = (_, tag) => new HTMLElement(tag);
  documentObj.createTextNode = (d) => new Text(d);
  documentObj.createComment = (d) => new Comment(d);
  documentObj.createDocumentFragment = () => new Node(11);
  documentObj.querySelector = (s) => documentObj.documentElement.querySelector(s);
  documentObj.querySelectorAll = (s) => documentObj.documentElement.querySelectorAll(s);
  documentObj.getElementById = (id) => documentObj.documentElement.querySelector(`#${id}`);

  const winListeners = new Map();
  const dispatchedEvents = [];
  const windowObj = {
    document: documentObj,
    Node,
    Element,
    HTMLElement,
    HTMLDialogElement,
    HTMLInputElement,
    HTMLSelectElement,
    HTMLButtonElement,
    HTMLIFrameElement,
    Text,
    Comment,
    Event,
    MouseEvent,
    CustomEvent,
    devicePixelRatio: 1,
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    getComputedStyle: () => ({
      getPropertyValue: (prop) => (prop === '--text' ? '#111114' : ''),
    }),
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      winListeners.get(type)?.delete(fn);
    },
    dispatchEvent(ev) {
      dispatchedEvents.push(ev);
      for (const fn of [...(winListeners.get(ev.type) || [])]) fn(ev);
      return !ev.defaultPrevented;
    },
  };
  windowObj.window = windowObj;
  documentObj.defaultView = windowObj;
  return { documentObj, windowObj, dispatchedEvents };
}

function getReactProps(el) {
  const key = Object.keys(el).find((k) => k.startsWith('__reactProps'));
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
  const { documentObj, windowObj, dispatchedEvents } = createDomShim();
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
    'CustomEvent',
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
    handle = shell.mountResearchShell(container, { marker: 'asset-f9-react-test' });
    await flush();
    await run({ shell, container, documentObj, windowObj, dispatchedEvents, handle });
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
}

function sampleStockSnapshot() {
  return {
    symbol: '600519.SH',
    assetType: 'stock',
    quote: {
      简称: '贵州茅台',
      最新价: 1532.88,
      昨收: 1513.0,
      今开: 1518.0,
      成交额: 65.9e8,
      时间: '2026-12-07',
      pe_ttm: 21.5,
      pb: 7.4,
    },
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
    operations: [
      { KEY_CLASSIF: '主营业务', KEYWORD: '高端白酒', MAINPOINT_CONTENT: '茅台酒产能稳健提升', IS_POINT: '0' },
      { KEY_CLASSIF: '核心竞争力', KEYWORD: '酱酒产区壁垒', MAINPOINT_CONTENT: '赤水河核心产区不可复制', IS_POINT: '1' },
    ],
    financials: [
      { REPORTDATE: '2026-09-30', TOTAL_OPERATE_INCOME: 1332.84e8, PARENT_NETPROFIT: 644.67e8, WEIGHTAVG_ROE: 24.47, TOTALOPERATEREVETZ: 15.2, PARENTNETPROFITTZ: 16.4, ROEJQ: 24.47, XSMLL: 91.2 },
      { REPORTDATE: '2025-12-31', TOTAL_OPERATE_INCOME: 1708.99e8, PARENT_NETPROFIT: 862.28e8, WEIGHTAVG_ROE: 34.12 },
      { REPORTDATE: '2024-12-31', TOTAL_OPERATE_INCOME: 1505.6e8, PARENT_NETPROFIT: 747.34e8, WEIGHTAVG_ROE: 33.8 },
    ],
    klineRows: Array.from({ length: 65 }, (_, i) => ({
      date: `2026-09-${String((i % 28) + 1).padStart(2, '0')}`,
      open: 1450 + i * 1.1,
      high: 1460 + i * 1.1,
      low: 1440 + i * 1.1,
      close: 1455 + i * 1.2,
      volume: 20000 + i * 500,
    })),
    margin: [
      { date: '2026-12-03', financing_balance: 185e8, financing_buy: 5.2e8, financing_repay: 4.8e8, securities_lending_volume: 120000 },
      { date: '2026-12-04', financing_balance: 188e8, financing_buy: 6.1e8, financing_repay: 3.1e8, securities_lending_volume: 115000 },
    ],
    marginDaysLoaded: 60,
    billboard: [
      { TRADE_DATE: '2026-11-28', CHANGE_RATE: 6.42, BILLBOARD_NET_AMT: 3.5e8, FREE_MARKET_CAP: 1.9e12, EXPLANATION: '沪股通净买入' },
    ],
    fundFlow: [
      { date: '2026-12-07', main_net_inflow: 2.35e8, super_large_inflow: 1.9e8 },
    ],
    news: [
      { id: 'n1', title: '白酒板块走强', publisher: '财联社', published_at: '2026-12-07', url: 'https://www.cls.cn/detail/1' },
      { id: 'n2', title: 'XSS 恶意链接拦截测试', publisher: '未知', published_at: '2026-12-07', url: 'javascript:alert(1)' },
    ],
    announcements: [
      { id: 'a1', title: '2026年中期分红回购实施公告', publisher: '上交所', document_date: '2026-12-04', url: 'https://www.sse.com.cn/a1' },
    ],
    announcementsHasMore: true,
    holdersSummary: { top10_pct: 72.15, report_period: '2026-09-30' },
    holdersDetails: [
      { rank: 1, shareholder_name: '茅台集团', share_ratio: 54.07, holding_quantity: 6.76e8, change_ratio: 0.0, is_state_owned: true },
    ],
    consensusExpect: {
      price: 1532.88,
      target_price: 1850.0,
      target_upside_pct: 20.69,
      rating_code: 1,
      calc_date: '2026-12-07',
      eps_consensus: { '2026': 72.5, '2027': 81.2 },
      profit_consensus: { '2026': 910.4, '2027': 1020.0 },
    },
    consensusRating: [
      { title: '茅台Q3业绩点评', org: '中信证券', rating: '买入', target_price: 1900.0, published_at: '2026-12-06' },
    ],
    consensusInvestor: [
      { title: '2026秋季渠道调研纪要', org: '公司IR', published_at: '2026-12-05' },
    ],
    consensusInteraction: [
      { title: '直营渠道占比规划', org: '上证e互动', published_at: '2026-12-04' },
    ],
    research: [
      { id: 'r1', title: '贵州茅台深度研报', publisher: '中信证券', rating: '买入', document_date: '2026-12-06', url: 'https://example.com/r1' },
    ],
    researchDaysLoaded: 60,
    loadedTopics: { news: true, announcements: true, holders: true, financials: true, capital: true, research: true },
    errors: {},
  };
}

function samplePitPayload() {
  return {
    available: true,
    found: true,
    symbol: '600519.SH',
    as_of_date: '2026-12-11',
    headline_status: '多维共振偏强',
    headline_tone: 'success',
    market_context: { regime: 'bull', fan_rotation_speed: 35.2 },
    three_horizon_verdict: {
      short_term_1_15d: '短线放量企稳',
      medium_term_1_6m: '趋势多头排列',
      long_term_6m_2y: '估值处于合理偏低区间',
    },
    key_pit_metrics: {
      chip_profit_pct: 74.5,
      chip_overhead_pressure_pct: 12.8,
      chip_conc90_pct: 26.4,
      recent_30d_lhb_hits: 1,
      latest_pit_yoy_ni_pct: 16.4,
      latest_pit_roe_pct: 34.1,
      pe_ttm: 21.5,
      pb_mrq: 7.4,
      ma20: 1510.2,
      ma60: 1485.0,
    },
    recent_patterns: [
      {
        trade_date: '2026-12-11',
        pattern_id: 'vcp_breakout',
        name: 'VCP缩量突破',
        direction: 'bullish',
        sample_count: 1420,
        hist_60d_win_pct: 64.2,
        barrier_success_pct: 52.1,
        barrier_fail_pct: 22.0,
      },
    ],
    action_and_risk_plan: { suggested_action: '沿 MA20 分批持有', position_cap: '20% 上限' },
    waves: {
      total_waves: 1,
      trend_waves: [
        {
          t_start: '2026-01-15',
          t_end: '2026-11-30',
          trading_days: 180,
          ret_total_pct: 24.5,
          ret_alpha_pct: 14.2,
          capital_type: 'institution_trend',
          drivers: ['高股息重估', '业绩稳健'],
        },
      ],
      short_impulse_waves: [],
    },
    valuation_history: [{ trade_date: '2026-11-30', close: 1520.0, pe_ttm: 21.2, pb_mrq: 7.3, ps_ttm: 11.4 }],
    holder_history: [{ stat_date: '2026-09-30', available_at: '2026-10-25', holder_count: 162400, holder_chg_pct: -4.25 }],
    seven_dim_resonance: {
      dimensions: {
        fundamental: { score: 85, evidence: 'PIT ROE 34.1%' },
      },
    },
    wiki_era_slot: {
      status: 'reserved',
      era_id: '2024_2026',
      summary: null,
      note: '预留右脑 research-wiki Era 逻辑插槽',
    },
    disclaimer: '严格 PIT 历史实证统计，不构成投资建议。',
  };
}

test('AssetF9View source, CSS, wiring, and guards strictly satisfy UI_STANDARDS and isolation contracts', () => {
  const f9Tsx = readText('app/research_web/ui_frontend/src/AssetF9View.tsx');
  const f9Model = readText('app/research_web/ui_frontend/src/asset-f9-model.ts');
  const f9CssRaw = readText('app/research_web/ui_frontend/src/styles/asset-f9.css');
  const f9Css = f9CssRaw.replace(/\/\*[\s\S]*?\*\//g, '');
  const assetWs = readText('app/research_web/ui_frontend/src/AssetWorkspace.tsx');
  const bridgeSrc = readText('app/research_web/ui/asset-page-bridge.mjs');
  const legacyF9Src = readText('app/research_web/ui/asset-f9-view.mjs');
  const shellBridgeSrc = readText('app/research_web/ui/shell-bridge.mjs');
  const appSrc = readText('app/research_web/ui/app.mjs');

  // Zero innerHTML, zero dangerouslySetInnerHTML, zero raw <svg>
  assert.doesNotMatch(f9Tsx, /\.innerHTML\b/);
  assert.doesNotMatch(f9Tsx, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(f9Tsx, /<svg\b/i);
  assert.doesNotMatch(f9Model, /\.innerHTML\b/);
  assert.doesNotMatch(f9Model, /dangerouslySetInnerHTML/);

  // Consumes standard UI primitives and ShellIcon + sanitizeHref
  for (const sym of [
    'Badge',
    'Button',
    'GlassModal',
    'RefreshButton',
    'StateView',
    'StatusBanner',
    'TightSelect',
    'ShellIcon',
    'sanitizeHref',
  ]) {
    assert.ok(f9Tsx.includes(sym), `AssetF9View.tsx must use ${sym}`);
  }

  // Settings modal open guard preserved in React keyboard handler
  assert.match(f9Tsx, /\.rwb-settings-modal/);

  // CSS strictly token-clean: 0 bare px > 3px, 0 bare #hex, dual reduced-motion
  const barePx = [...f9Css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !['0px', '1px', '2px', '3px'].includes(v));
  assert.deepEqual(barePx, [], `asset-f9.css must have zero bare px > 3px, found: ${barePx.join(', ')}`);
  const bareHex = [...f9Css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `asset-f9.css must have zero bare hex colors, found: ${bareHex.join(', ')}`);
  assert.match(f9Css, /@media \(prefers-reduced-motion: reduce\)/);
  assert.match(f9Css, /:root\[data-motion='reduced'\]/);
  assert.match(f9Css, /--font-num/);

  // Wiring & legacy isolation guards
  assert.match(assetWs, /<AssetF9View\b/);
  assert.match(f9Tsx, /data-rwb-react-f9="true"/);
  assert.match(bridgeSrc, /\[data-rwb-react-f9="true"\]/);
  assert.match(bridgeSrc, /getF9Props/);
  assert.match(legacyF9Src, /\[data-rwb-react-f9="true"\]/);
  assert.match(shellBridgeSrc, /f9\s*=/);
  assert.match(appSrc, /assetBridge\.getF9Props/);
  assert.ok(Buffer.byteLength(appSrc, 'utf8') <= 262144, 'app.mjs must stay within 256 KiB budget');
});

test('legacy createAssetF9Controller yields completely when [data-rwb-react-f9="true"] is mounted', () => {
  const created = [];
  const winListeners = new Map();
  const doc = {
    getElementById: () => null,
    querySelector: (sel) => (sel === '[data-rwb-react-f9="true"]' ? { tagName: 'DIV' } : null),
    addEventListener() {},
    removeEventListener() {},
    createElement: (tag) => {
      const node = { tagName: tag.toUpperCase(), id: '', style: {}, setAttribute() {}, addEventListener() {}, remove() {} };
      created.push(node);
      return node;
    },
    body: {
      classList: { toggle() {}, add() {}, remove() {} },
      appendChild() {},
    },
  };
  const win = {
    addEventListener(type, fn) {
      winListeners.set(type, fn);
    },
    removeEventListener(type) {
      winListeners.delete(type);
    },
  };

  const ctrl = createAssetF9Controller({
    getSnapshot: () => sampleStockSnapshot(),
    getRoute: () => ({ page: 'assets', asset: '600519.SH' }),
    isAssetDetail: () => true,
    doc,
    win,
  });

  ctrl.sync();
  ctrl.open('overview');
  assert.equal(created.length, 0, 'legacy controller must not create pinned bar or F9 layer when React F9 is mounted');

  let prevented = false;
  winListeners.get('keydown')?.({
    key: 'F9',
    target: {},
    preventDefault() {
      prevented = true;
    },
  });
  assert.equal(prevented, false, 'legacy F9 keydown listener must not fire when React F9 is mounted');
  ctrl.dispose();
});

test('AssetF9View renders full stock F9 tabs, keyboard shortcuts, settings-modal guard, ECharts, TightSelect, XSS safety, and PIT fetch', async (t) => {
  await withDomHarness(t, async ({ shell, container, documentObj, windowObj, dispatchedEvents, handle }) => {
    const loadedTopics = [];
    const loadedMore = [];
    let refreshed = 0;
    let closeRestored = 0;
    const toggledWatchlists = [];
    const createdWatchlists = [];

    let chartInitCount = 0;
    let chartSetOptionCount = 0;
    let chartDisposeCount = 0;
    const prevEcharts = globalThis.echarts;
    globalThis.echarts = {
      init() {
        chartInitCount += 1;
        return {
          setOption() {
            chartSetOptionCount += 1;
          },
          resize() {},
          dispose() {
            chartDisposeCount += 1;
          },
        };
      },
    };

    const pitFetches = [];
    const prevFetch = globalThis.fetch;
    globalThis.fetch = async (url, init) => {
      pitFetches.push({ url: String(url), hasSignal: Boolean(init?.signal) });
      return {
        ok: true,
        status: 200,
        async json() {
          return samplePitPayload();
        },
      };
    };

    try {
      const watchlists = [{ id: 'wl-1', name: '核心消费', items: [{ asset: '600519.SH', name: '贵州茅台' }] }];
      const snap = sampleStockSnapshot();

      const renderView = (overrides = {}) => {
        handle.render({
          children: h(shell.AssetF9View, {
            symbol: '600519.SH',
            assetType: 'stock',
            snapshot: snap,
            watchlists,
            onLoadTopic: (topic, opts) => loadedTopics.push({ topic, opts }),
            onLoadMore: (topic) => {
              loadedMore.push(topic);
              return Promise.resolve(true);
            },
            onRefresh: () => {
              refreshed += 1;
            },
            onCloseRestore: () => {
              closeRestored += 1;
            },
            onToggleWatchlist: (payload) => {
              toggledWatchlists.push(payload);
              return Promise.resolve(true);
            },
            onCreateWatchlist: (payload) => {
              createdWatchlists.push(payload);
              return Promise.resolve(true);
            },
            ...overrides,
          }),
        });
      };

      renderView();
      await flush();

      // 1. Pinned bar in F5 mode
      const rootEl = container.querySelector('[data-rwb-react-f9="true"]');
      assert.ok(rootEl, 'React F9 root marker must be mounted');
      assert.equal(rootEl.getAttribute('data-f9-mode-state'), 'f5');
      assert.ok(container.querySelector('#rwb-asset-pinned-bar'));
      assert.equal(container.querySelector('#rwb-asset-f9-layer'), null, 'F9 layer stays closed in F5 mode');
      assert.equal(documentObj.body.classList.contains('rwb-asset-pinned-on'), true);
      assert.equal(documentObj.body.classList.contains('rwb-asset-f9-open'), false);
      assert.ok(container.textContent.includes('贵州茅台'));
      assert.ok(container.textContent.includes('1532.88'));
      const starLabel = () => container.querySelector('[data-f9-star-toggle]').textContent;
      assert.equal(starLabel(), '★ 已自选');
      renderView({ watchlists: [{ ...watchlists[0], items: [] }] });
      await flush();
      assert.equal(starLabel(), '☆ 加自选');
      renderView();
      await flush();
      assert.equal(starLabel(), '★ 已自选');

      // 2. Settings modal guard blocks F9 keyboard shortcut
      const settingsModal = documentObj.createElement('div');
      settingsModal.className = 'rwb-settings-modal';
      documentObj.body.appendChild(settingsModal);
      const blockedEvt = new windowObj.Event('keydown', { cancelable: true });
      blockedEvt.key = 'F9';
      blockedEvt.target = documentObj.body;
      windowObj.dispatchEvent(blockedEvt);
      await flush();
      assert.equal(blockedEvt.defaultPrevented, false, 'F9 shortcut must be ignored when .rwb-settings-modal is open');
      assert.equal(container.querySelector('#rwb-asset-f9-layer'), null);
      settingsModal.remove();

      // 3. Editable target blocks F9 keyboard shortcut
      const inputTarget = documentObj.createElement('input');
      const inputEvt = new windowObj.Event('keydown', { cancelable: true });
      inputEvt.key = 'F9';
      inputEvt.target = inputTarget;
      windowObj.dispatchEvent(inputEvt);
      await flush();
      assert.equal(inputEvt.defaultPrevented, false);
      assert.equal(container.querySelector('#rwb-asset-f9-layer'), null);

      // 4. Press F9 opens F9 layer on overview tab
      const f9Evt = new windowObj.Event('keydown', { cancelable: true });
      f9Evt.key = 'F9';
      f9Evt.target = documentObj.body;
      windowObj.dispatchEvent(f9Evt);
      await flush();
      assert.equal(f9Evt.defaultPrevented, true);
      assert.ok(container.querySelector('#rwb-asset-f9-layer'));
      assert.equal(documentObj.body.classList.contains('rwb-asset-f9-open'), true);
      assert.ok(container.textContent.includes('酱酒产区壁垒'));
      assert.ok(container.textContent.includes('1332.84亿'));

      // XSS sanitization: safe news link renders <a>, javascript: link renders <span> (no <a>)
      const feedLinks = container.querySelectorAll('.rwb-f9-feed-row a.rwb-f9-feed-title');
      assert.equal(feedLinks.length, 1);
      assert.equal(feedLinks[0].getAttribute('href'), 'https://www.cls.cn/detail/1');
      assert.equal(feedLinks[0].getAttribute('rel'), 'noopener noreferrer');
      assert.ok(container.textContent.includes('XSS 恶意链接拦截测试'));

      // AI quick-research tile dispatches rwb:harness-open
      const aiTile = container.querySelector('[data-f9-ai="thesis"]');
      assert.ok(aiTile);
      getReactProps(aiTile).onClick();
      await flush();
      assert.ok(dispatchedEvents.some((e) => e.type === 'rwb:harness-open' && e.detail.prompt.includes('贵州茅台')));

      // 5. Switch to Financials tab: TightSelect filters periods + ECharts lifecycle
      const finTab = container.querySelector('[data-f9-tab="financials"]');
      assert.ok(finTab);
      getReactProps(finTab).onClick();
      await flush();
      assert.equal(chartInitCount, 1);
      assert.equal(chartSetOptionCount, 1);
      assert.ok(container.textContent.includes('2026-09-30'));
      assert.ok(container.textContent.includes('2025-12-31'));

      const periodSelect = container.querySelector('[data-f9-fin-period-select="true"]');
      assert.ok(periodSelect, 'Financials tab must use TightSelect with data-f9-fin-period-select');
      getReactProps(periodSelect).onChange({ target: { value: 'fy' } });
      await flush();
      assert.equal(container.textContent.includes('2026-09-30'), false, 'Annual filter must hide Q3 row');
      assert.ok(container.textContent.includes('2025-12-31'));
      assert.equal(chartInitCount, 1, 'Filtering period updates ECharts in-place without re-initializing');
      assert.equal(chartDisposeCount, 0);

      // Live quote tick on financials does NOT dispose or recreate chart
      renderView({ snapshot: { ...snap, quote: { ...snap.quote, 最新价: 1540.5 } } });
      await flush();
      assert.equal(chartInitCount, 1);
      assert.equal(chartDisposeCount, 0);

      // 6. Capital tab: margin chart + load more + billboard + fund flow
      getReactProps(container.querySelector('[data-f9-tab="capital"]')).onClick();
      await flush();
      assert.ok(container.querySelector('[data-f9-chart="margin"]'));
      assert.ok(container.textContent.includes('沪股通净买入'));
      const moreMarginBtn = container.querySelector('[data-f9-more="margin"]');
      assert.ok(moreMarginBtn);
      getReactProps(moreMarginBtn).onClick();
      assert.ok(loadedMore.includes('margin'));

      // 7. Holders, News, Announcements, Materials, Research tabs
      getReactProps(container.querySelector('[data-f9-tab="holders"]')).onClick();
      await flush();
      assert.ok(container.textContent.includes('茅台集团'));

      getReactProps(container.querySelector('[data-f9-tab="announcements"]')).onClick();
      await flush();
      assert.ok(container.textContent.includes('2026年中期分红回购实施公告'));
      getReactProps(container.querySelector('[data-f9-more="announcements"]')).onClick();
      assert.ok(loadedMore.includes('announcements'));

      getReactProps(container.querySelector('[data-f9-tab="materials"]')).onClick();
      await flush();
      assert.ok(container.textContent.includes('贵州茅台酒股份有限公司'));
      assert.ok(container.textContent.includes('赤水河核心产区不可复制'));

      getReactProps(container.querySelector('[data-f9-tab="research"]')).onClick();
      await flush();
      assert.ok(container.textContent.includes('1850.00'));
      assert.ok(container.textContent.includes('中信证券'));
      assert.ok(container.textContent.includes('2026秋季渠道调研纪要'));
      assert.ok(container.textContent.includes('直营渠道占比规划'));

      // 8. PIT tab fetches /api/research/assets/pit-insights with AbortController & renders full PIT insights
      getReactProps(container.querySelector('[data-f9-tab="pit"]')).onClick();
      await flush();
      assert.equal(pitFetches.length, 1);
      assert.ok(pitFetches[0].url.includes('/api/research/assets/pit-insights?asset=600519.SH'));
      assert.equal(pitFetches[0].hasSignal, true);
      assert.ok(container.textContent.includes('多维共振偏强'));
      assert.ok(container.textContent.includes('VCP缩量突破'));
      assert.ok(container.textContent.includes('高股息重估'));
      assert.ok(container.textContent.includes('162,400'));

      // 9. 7D Resonance modal opens, shows wiki Era slot, and jump button switches tab & closes modal
      const resOpenBtn = container.querySelector('[data-f9-resonance-open]');
      assert.ok(resOpenBtn);
      getReactProps(resOpenBtn).onClick();
      await flush();
      assert.ok(container.querySelector('[data-f9-res-overview="1"]'));
      assert.ok(container.querySelector('[data-f9-wiki-era-slot="1"]'));
      assert.ok(container.textContent.includes('Era 2024_2026'));

      // Escape closes resonance modal first while keeping F9 open
      const escResEvt = new windowObj.Event('keydown', { cancelable: true });
      escResEvt.key = 'Escape';
      escResEvt.target = documentObj.body;
      windowObj.dispatchEvent(escResEvt);
      await flush();
      assert.equal(container.querySelector('[data-f9-res-overview="1"]'), null);
      assert.ok(container.querySelector('#rwb-asset-f9-layer'), 'F9 layer stays open after closing resonance modal');

      // 10. Watchlist popover toggle & create
      const starBtn = container.querySelector('[data-f9-star-toggle]');
      getReactProps(starBtn).onClick();
      await flush();
      const wlItem = container.querySelector('[data-f9-wl-id="wl-1"]');
      assert.ok(wlItem);
      getReactProps(wlItem).onClick();
      await flush();
      assert.equal(toggledWatchlists.length, 1);
      assert.equal(toggledWatchlists[0].remove, true);

      const createInput = container.querySelector('[data-f9-wl-create] input');
      const createForm = container.querySelector('[data-f9-wl-create]');
      getReactProps(createInput).onChange({ currentTarget: { value: '消费龙头' } });
      await flush();
      getReactProps(createForm).onSubmit({ preventDefault() {} });
      await flush();
      assert.equal(createdWatchlists.length, 1);
      assert.equal(createdWatchlists[0].groupName, '消费龙头');

      // Close watchlist popover before testing top-level F9 Escape/F5 shortcuts
      getReactProps(starBtn).onClick();
      await flush();
      assert.equal(Boolean(container.querySelector('[data-f9-wl-create]')), false);

      // Refresh button triggers onRefresh
      getReactProps(container.querySelector('[data-f9-refresh]')).onClick({ preventDefault() {} });
      await flush();
      assert.equal(refreshed, 1);

      // 11. Hidden sibling [aria-modal="true"][hidden] (e.g. Topbar Cmd+K dialog) must NOT block F5 or Escape,
      // while a visible [aria-modal="true"] DOES block F5 and Escape.
      const hiddenCmdk = documentObj.createElement('div');
      hiddenCmdk.setAttribute('role', 'dialog');
      hiddenCmdk.setAttribute('aria-modal', 'true');
      hiddenCmdk.hidden = true;
      documentObj.body.appendChild(hiddenCmdk);

      const visibleModal = documentObj.createElement('div');
      visibleModal.setAttribute('role', 'dialog');
      visibleModal.setAttribute('aria-modal', 'true');
      documentObj.body.appendChild(visibleModal);

      const blockedF5 = new windowObj.Event('keydown', { cancelable: true });
      blockedF5.key = 'F5';
      blockedF5.target = documentObj.body;
      windowObj.dispatchEvent(blockedF5);
      await flush();
      assert.equal(blockedF5.defaultPrevented, false, 'Visible [aria-modal="true"] must block F5');
      assert.equal(Boolean(container.querySelector('#rwb-asset-f9-layer')), true);

      const blockedEsc = new windowObj.Event('keydown', { cancelable: true });
      blockedEsc.key = 'Escape';
      blockedEsc.target = documentObj.body;
      windowObj.dispatchEvent(blockedEsc);
      await flush();
      assert.equal(blockedEsc.defaultPrevented, false, 'Visible [aria-modal="true"] must block Escape');
      assert.equal(Boolean(container.querySelector('#rwb-asset-f9-layer')), true);

      visibleModal.remove();

      // With only hiddenCmdk in DOM, Escape closes F9 cleanly
      const escCloseEvt = new windowObj.Event('keydown', { cancelable: true });
      escCloseEvt.key = 'Escape';
      escCloseEvt.target = documentObj.body;
      windowObj.dispatchEvent(escCloseEvt);
      await flush();
      assert.equal(escCloseEvt.defaultPrevented, true, 'Hidden [aria-modal="true"] must not block Escape closing F9');
      assert.equal(Boolean(container.querySelector('#rwb-asset-f9-layer')), false, 'Escape should close F9 layer');
      assert.equal(closeRestored, 1);

      // Re-open F9 and verify F5 closes it while hiddenCmdk is still in DOM
      const reopenF9 = new windowObj.Event('keydown', { cancelable: true });
      reopenF9.key = 'F9';
      reopenF9.target = documentObj.body;
      windowObj.dispatchEvent(reopenF9);
      await flush();
      assert.equal(Boolean(container.querySelector('#rwb-asset-f9-layer')), true, 'F9 should reopen while hiddenCmdk is present');

      const f5Evt = new windowObj.Event('keydown', { cancelable: true });
      f5Evt.key = 'F5';
      f5Evt.target = documentObj.body;
      windowObj.dispatchEvent(f5Evt);
      await flush();
      assert.equal(f5Evt.defaultPrevented, true, 'Hidden [aria-modal="true"] must not block F5 closing F9');
      assert.equal(Boolean(container.querySelector('#rwb-asset-f9-layer')), false, 'F5 should close F9 layer');
      assert.equal(documentObj.body.classList.contains('rwb-asset-f9-open'), false);
      assert.equal(closeRestored, 2);
      hiddenCmdk.remove();
    } finally {
      globalThis.echarts = prevEcharts;
      globalThis.fetch = prevFetch;
    }
  });
});

test('AssetF9View adapts tabs and content for ETF multi-asset mode and wires cleanly inside AssetWorkspace', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const etfSnap = {
      symbol: '510300.SH',
      assetType: 'etf',
      quote: { 简称: '沪深300ETF', 最新价: 4.0695, change_pct: -0.29 },
      klineRows: [
        { date: '2026-12-04', close: 4.081, cumulative_nav: 1.84, daily_change_pct: 0.42 },
        { date: '2026-12-07', close: 4.0695, cumulative_nav: 1.836, daily_change_pct: -0.29 },
      ],
      fundProfile: [
        { field: '基金类型', value: '指数型-股票' },
        { field: '跟踪标的', value: '沪深300指数' },
      ],
      fundHoldings: [
        { report_period: '2026-09-30', 股票代码: '300308', 股票名称: '中际旭创', 占净值比例: '3.56%', 持股数: '470.63', 持仓市值: '180000' },
      ],
      fundDistributions: [
        { 年份: '2025', 权益登记日: '2025-12-10', 除息日: '2025-12-11', 每10份分红: '0.68元', 分红发放日: '2025-12-15' },
      ],
      loadedTopics: { holdings: true, distributions: true },
    };

    handle.render({
      children: h(shell.AssetWorkspace, {
        section: 'assets',
        accountNamespace: 'single-user',
        draftInstanceId: 'single-user:assets',
        symbol: '510300.SH',
        assetType: 'etf',
        assetIdentity: 'etf:510300.SH',
        assetName: '沪深300ETF',
        activeTopic: 'overview',
        title: '沪深300ETF',
        topicTabs: [{ id: 'overview', label: '概览', active: true }],
        f9: {
          mode: 'f9',
          activeTab: 'overview',
          snapshot: etfSnap,
          watchlists: [],
        },
      }),
    });
    await flush();

    assert.ok(container.querySelector('[data-rwb-react-f9="true"]'));
    assert.equal(container.querySelector('[data-f9-resonance-open]'), null, 'Non-stock ETF hides 7D resonance trigger');
    const tabIds = container.querySelectorAll('[data-f9-tab]').map((el) => el.getAttribute('data-f9-tab'));
    assert.ok(tabIds.includes('holdings'));
    assert.ok(tabIds.includes('distributions'));
    assert.ok(tabIds.includes('materials'));
    assert.equal(tabIds.includes('pit'), false);
    assert.ok(container.textContent.includes('前十大重仓股'));
    assert.ok(container.textContent.includes('中际旭创'));

    const holdingLinks = container.querySelectorAll('a.rwb-f9-holding-link');
    assert.ok(holdingLinks.some((a) => a.getAttribute('href')?.includes('300308.SZ')));

    // Switch to distributions tab via controlled prop update
    handle.render({
      children: h(shell.AssetWorkspace, {
        section: 'assets',
        accountNamespace: 'single-user',
        draftInstanceId: 'single-user:assets',
        symbol: '510300.SH',
        assetType: 'etf',
        assetIdentity: 'etf:510300.SH',
        assetName: '沪深300ETF',
        activeTopic: 'overview',
        title: '沪深300ETF',
        topicTabs: [{ id: 'overview', label: '概览', active: true }],
        f9: {
          mode: 'f9',
          activeTab: 'distributions',
          snapshot: etfSnap,
          watchlists: [],
        },
      }),
    });
    await flush();
    assert.ok(container.textContent.includes('历年分红记录'));
    assert.ok(container.textContent.includes('0.68元'));

    // Passing f9: null suppresses AssetF9View (e.g. valuation pilot route)
    handle.render({
      children: h(shell.AssetWorkspace, {
        section: 'assets',
        accountNamespace: 'single-user',
        draftInstanceId: 'single-user:assets',
        symbol: '510300.SH',
        assetType: 'etf',
        assetIdentity: 'etf:510300.SH',
        assetName: '沪深300ETF',
        activeTopic: 'overview',
        title: '沪深300ETF',
        topicTabs: [{ id: 'overview', label: '概览', active: true }],
        f9: null,
      }),
    });
    await flush();
    assert.equal(container.querySelector('[data-rwb-react-f9="true"]'), null);
  });
});

test('AssetF9View handles PIT loading/error/unavailable/abort states, quiet_hours banner, and tab keyboard navigation', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    const aborts = [];
    let releaseFirst;
    const firstGate = new Promise((resolve) => {
      releaseFirst = resolve;
    });
    let callIdx = 0;
    const prevFetch = globalThis.fetch;
    globalThis.fetch = async (url, init) => {
      callIdx += 1;
      const myCall = callIdx;
      init?.signal?.addEventListener?.('abort', () => aborts.push(myCall));
      if (myCall === 1) {
        await firstGate;
        return { ok: true, status: 200, async json() { return { available: true, found: true, symbol: '600519.SH', headline_status: '旧标的过时数据' }; } };
      }
      if (myCall === 2) {
        return { ok: false, status: 503, async json() { return {}; } };
      }
      return { ok: true, status: 200, async json() { return { available: false }; } };
    };

    try {
      const baseSnap = {
        symbol: '600519.SH',
        assetType: 'stock',
        quote: { 简称: '贵州茅台', 最新价: 1500 },
        consensusQuietHours: true,
        loadedTopics: { research: true },
        errors: {},
      };

      // 1. Quiet hours banner on research tab + tab ArrowRight keyboard nav
      handle.render({
        children: h(shell.AssetF9View, {
          symbol: '600519.SH',
          assetType: 'stock',
          snapshot: baseSnap,
          mode: 'f9',
          activeTab: 'research',
        }),
      });
      await flush();
      assert.ok(container.textContent.includes('夜间静默时段'));

      // 2. PIT loading skeleton, then switch symbol before fetch resolves -> aborts first request!
      handle.render({
        children: h(shell.AssetF9View, {
          symbol: '600519.SH',
          assetType: 'stock',
          snapshot: baseSnap,
          mode: 'f9',
          activeTab: 'pit',
        }),
      });
      await flush();
      assert.ok(container.querySelector('.rwb-state'), 'Initial PIT loading renders StateView skeleton');

      handle.render({
        children: h(shell.AssetF9View, {
          symbol: '000858.SZ',
          assetType: 'stock',
          snapshot: { ...baseSnap, symbol: '000858.SZ', quote: { 简称: '五粮液', 最新价: 120 } },
          mode: 'f9',
          activeTab: 'pit',
        }),
      });
      await flush();
      assert.ok(aborts.includes(1), 'Switching symbol aborts in-flight PIT request');
      // Release stale first request and verify it does NOT overwrite second symbol's error banner
      releaseFirst();
      await flush();
      assert.equal(container.textContent.includes('旧标的过时数据'), false);
      assert.ok(container.textContent.includes('HTTP 503'), 'PIT HTTP failure renders honest StatusBanner');

      // 3. Retry button reloads PIT and shows unavailable StatusBanner cleanly
      const retryBtn = container.querySelector('[data-f9-pit-reload="1"]');
      assert.ok(retryBtn);
      getReactProps(retryBtn).onClick();
      await flush();
      assert.ok(container.textContent.includes('未检测到本地外置盘 PIT 分析仓'));
    } finally {
      globalThis.fetch = prevFetch;
    }
  });
});

test('F5 and F9 stamps separate quote time, daily delay and explicit index retirement', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    for (const [symbol, quote, quoteMeta, profile, expected] of [
      ['09988.HK', { date: '2026-12-17', currency: 'HKD' }, { frequency: 'daily' }, {}, /HKD.*2026-12-17.*日线.*非实时/],
      ['BABA.US', { date: '2026-12-16', currency: 'USD', delay_minutes: 15 }, {}, {}, /USD.*2026-12-16.*延迟 15 分钟/],
      ['AAPL.US', { delay_minutes: false }, { asOf: '2026-12-18' }, {}, /币种待核.*时间待核.*延迟未知/],
      ['SP500', { date: '2026-12-17', as_of: '2026-12-18T00:20:00Z' }, { delay_minutes: 0 }, {}, /2026-12-17 19:20.*美东.*延迟 0 分钟/],
      ['HSI', { date: '2026-12-18', as_of: '2026-12-17T22:04:00Z' }, {}, {}, /2026-12-18 06:04 香港.*延迟未知/],
      ['HSI', { date: '2025-12-30' }, {}, { discontinued: true, end_date: '2025-12-31' }, /已停编 2025-12-31/],
      ['HSCI.HI', { date: '2025-12-30' }, {}, { status: 'discontinued' }, /已停编 日期待核/],
      ['NASDAQ', { date: '2025-12-30' }, {}, { discontinued: true, end_date: '2025-02-29' }, /已停编 日期待核/],
      ['NDX.GI', {}, {}, { end_date: '2026-01-01' }, /^US INDEX$/],
      ['600519.SH', { date: '2026-12-16' }, {}, {}, /^SSE CNY · 2026-12-16$/],
    ]) {
      const assetType = /\.(HK|US|SH)$/.test(symbol) ? 'stock' : 'index';
      const snapshot = { symbol, assetType, quote: symbol === 'NDX.GI' ? {} : { close: 100, ...quote }, quoteMeta, profile };
      for (const mode of ['f5', 'f9']) {
        handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode, snapshot }) });
        await flush();
        const text = container.querySelector('.rwb-f9-stamp').textContent;
        assert.match(text, expected, `${symbol} ${mode} ${text}`);
        if (symbol === 'AAPL.US') assert.doesNotMatch(text, /2026-12-18/);
        assert.doesNotMatch(text, /2025-02-29|已停编 2025-12-30|HKEX HKD.*停编|US USD.*停编/);
        if (mode === 'f9' && text.includes('已停编')) {
          assert.match(container.textContent, /历史点位/);
          assert.doesNotMatch(container.textContent, /最新点位/);
        }
      }
    }
  });
});

test('F9 Hang Seng directory materials show one localized row per identity field', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const { createAssetDataHubController } = await import('../../app/research_web/ui/asset-datahub.mjs');
    const assetType = 'index';
    for (const [code, name, region, version, label, variant] of [
      ['01045.00', 'Hang Seng China 50 Index', 'cross', 'PI', '跨市场', '价格'],
      ['13101.00', 'Hang Seng HK-US TECH Index Total Return Index', 'cross', 'TRI_Grs', '跨市场', '全收益'],
      ['23110.00', 'Hang Seng US Healthcare Index (Net Total Return Index)', 'overseas', 'TRI_Net', '海外', '净全收益'],
    ]) {
      const symbol = `HSI${code.replace('.', 'V')}.HSID`;
      const item = { asset: symbol, asset_type: assetType, name, official_code: code, region_id: region,
        index_type: version, directory_only: true, provider: 'hang_seng_indexes' };
      const hub = createAssetDataHubController({ api: { searchAssets: async () => ({ status: 'ready', items: [item] }) } });
      const snapshot = await hub.activate({ asset: symbol, assetType, assetView: 'materials' });
      handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode: 'f9', snapshot, activeTab: 'materials' }) });
      await flush();
      const rows = [...container.querySelectorAll('.is-materials .rwb-f9-kv-row')].map(row => [
        row.querySelector('.rwb-f9-kv-k').textContent, row.querySelector('.rwb-f9-kv-v').textContent,
      ]);
      assert.deepEqual(rows, [['标的代码', symbol], ['资产类别', '指数'], ['标的简称', name],
        ['官方代码', code], ['指数区域', label], ['指数版本', variant]]);
    }
  });
});

test('regional mapped price shows identity and a single actual quote source', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const { createAssetDataHubController } = await import('../../app/research_web/ui/asset-datahub.mjs');
    const symbol = 'HSUST.HI', assetType = 'index';
    const hub = createAssetDataHubController({ api: { request: async () => ({ rows: [] }) } });
    const data = await hub.activate({ asset: 'HSI03101V00.HSID', assetType, assetView: 'materials' });
    for (const provider of ['', 'ext_gjresearch']) {
      const snapshot = { ...data, quoteMeta: { provider } };
      handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode: 'f9', snapshot, activeTab: 'materials' }) });
      await flush();
      const rows = [...container.querySelectorAll('.is-materials .rwb-f9-kv-row')].map(row => row.textContent);
      assert.deepEqual(rows.filter(s => s.startsWith('行情来源')), provider ? ['行情来源国金研究'] : []);
      for (const label of ['官方代码03101.00', '指数区域跨市场', '指数版本价格']) assert.ok(rows.includes(label), label);
    }
  });
});

test('F9 index materials label unavailable and partial lists before expanding', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const symbol = 'HSCI.HI';
    const assetType = 'index';
    const list = [{ asset: '00700.HK', source_asset: 'hk0700', effective_from: '2025-05-01' }];
    for (const [indexMembers, error, expected] of [
      [undefined, undefined, undefined],
      [[], undefined, '当前成分 · 当前来源未提供可核验的成分'],
      [[], '成分查询失败', '当前成分 · 成分查询失败'],
      [list, '后续成分页未能核实，以下为部分结果', '当前成分 · 部分结果 · 1 项 · 国金未提供权重'],
      [list, undefined, '当前成分 · 1 项 · 国金未提供权重'],
    ]) {
      const snapshot = { symbol, assetType, indexMembers, errors: { indexMembers: error } };
      handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode: 'f9', snapshot, activeTab: 'materials' }) });
      await flush();
      const summary = [...container.querySelectorAll('summary')].find(node => node.textContent.startsWith('当前成分'));
      assert.equal(summary?.textContent, expected);
      if (indexMembers?.length) {
        assert.equal(summary.parentNode.querySelector('a').textContent, '00700.HK');
        if (error) assert.equal(summary.parentNode.querySelector('p').textContent, error);
      }
    }
  });
});

test('F5 and F9 keep mixed-currency index changes blank and separate quote and daily sources', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const symbol = 'HSCI.HI';
    const assetType = 'index';
    for (const currency of ['CNY', 'HKD']) {
      const snapshot = { symbol, assetType, quote: { close: 12, currency, date: '2026-12-17' },
        klineRows: [{ date: '2026-12-16', close: 8, currency: 'HKD' }, { date: '2026-12-17', close: 12, currency }],
        quoteMeta: { provider: ' ' }, klineMeta: { provider: 'other_feed' } };
      for (const mode of ['f5', 'f9']) {
        handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode, snapshot, activeTab: 'materials' }) });
        await flush();
        assert.equal(container.querySelector('.rwb-f9-delta')?.textContent, currency === 'HKD' ? '+4.00 +50.00%' : undefined);
        assert.doesNotMatch(container.textContent, /other_feed/);
      }
    }
  });
});

test('F5 and F9 use a row timestamp only when the explicit trading day is absent', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const symbol = 'SP500';
    const assetType = 'index';
    const klineRows = [{ date: '2026-03-02', close: 10, currency: 'USD' }];
    for (const [date, expected, stamp] of [
      ['2026-02-29', undefined, /时间待核/],
      [undefined, '+2.00 +20.00%', /2026-03-03 13:00 美东/],
    ]) {
      const quote = { date, as_of: '2026-03-03T18:00:00Z', price: 12, currency: 'USD' };
      const snapshot = { symbol, assetType, quote, klineRows };
      for (const mode of ['f5', 'f9']) {
        handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode, snapshot }) });
        await flush();
        assert.equal(container.querySelector('.rwb-f9-delta')?.textContent.trim(), expected);
        assert.match(container.querySelector('.rwb-f9-stamp').textContent, stamp);
      }
    }
  });
});

test('F5 and F9 reference the quote session even when the daily series ends earlier or later', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const assetType = 'index';
    const klineRows = [8, 10, 15].map((close, i) => ({ close, currency: 'HKD', date: `2026-12-${16 + i}` }));
    for (const [symbol, date, currency, extra, expected] of [
      ['HSCI.HI', '2026-12-19', 'HKD', {}, '-3.00 -20.00%'],
      ['HSCI.HI', '2026-12-19', 'CNY', {}, undefined],
      ['HSCI.HI', '2026-12-17', 'HKD', {}, '+4.00 +50.00%'],
      ['HSCI.HI', '2026-12-17', 'CNY', {}, undefined],
      ['HSCI.HI', '', 'HKD', {}, undefined],
      ['HSCI.HI', '', 'CNY', { yclose: 6 }, '+6.00 +100.00%'],
      ['HSCI.HI', '2026-12-17', 'HKD', { change: 3, change_pct: 33.33 }, '+3.00 +33.33%'],
      ['HSCI.HI', '2026-12-19', null, { sessionCurrency: 'CNY' }, undefined],
      ['HSCI.HI', '2026-12-19', null, { sessionCurrency: 'HKD' }, '-3.00 -20.00%'],
      ['HSCI.HI', '2026-12-19', 'HKD', { pct_chg: 5 }, '+5.00%'],
      ['HSCI.HI', '2026-12-19', 'HKD', { previous_close: 10, change: 1.99, change_pct: 19.98 }, '+1.99 +19.98%'],
      ['HSCI.HI', '2026-12-19', 'HKD', { previous_close: 10, change: 0, pct_chg: 0 }, '0.00 0.00%'],
      ['HSCI.HI', '2026-12-19', 'HKD', { previous_close: 10, change_pct: 19.98 }, '+2.00 +19.98%'],
      ['HSCI.HI', '2026-12-17', 'HKD', { discontinued: true, end_date: '2026-12-19' }, '+4.00 +50.00%'],
      ['000001.SH', '2026-12-19', 'CNY', {}, '+2.00 +20.00%'],
    ]) {
      const snapshot = { symbol, assetType, quote: { price: 12, currency, date, ...extra }, klineRows };
      for (const mode of ['f5', 'f9']) {
        handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode, snapshot }) });
        await flush();
        assert.equal(container.querySelector('.rwb-f9-delta')?.textContent.trim(), expected, `${mode} ${symbol} ${date} ${currency}`);
      }
    }
  });
});

test('index titles retain exchange words while stock titles strip quote prefixes', async t => {
  const cases = [
    ['ABQI.GI', 'index', 'NASDAQ OMX ABA Community Bank', 'NASDAQ OMX ABA Community Bank'],
    ['AAPL.US', 'stock', 'NASDAQ Apple', 'Apple'],
  ];
  await withDomHarness(t, async ({ shell, handle, container }) => {
    for (const [symbol, assetType, name, expected] of cases) {
      const snapshot = { symbol, assetType, quote: { name } };
      handle.render({ children: h(shell.AssetF9View, { symbol, assetType, snapshot }) });
      await flush();
      assert.equal(container.querySelector('.rwb-f9-name').textContent, expected);
    }
  });
});

test('F5 pinned header preserves HK stock thousandths without changing percentages', async (t) => {
  await withDomHarness(t, async ({ shell, container, handle }) => {
    for (const [symbol, yclose, price, delta] of [
      ['06168.HK', 9.825, '9.665', '-0.16 -1.63%'],
      ['06168.HK', 9.66, '9.665', '+0.005 +0.05%'],
      ['BABA.US', 9.825, '9.66', '-0.16 -1.63%'],
    ]) {
      const snapshot = { symbol, assetType: 'stock', quote: { close: 9.665, yclose } };
      handle.render({ children: h(shell.AssetF9View, { symbol, assetType: 'stock', snapshot }) });
      await flush();
      assert.equal(container.querySelector('.rwb-f9-price').textContent, price);
      assert.equal(container.querySelector('.rwb-f9-delta').textContent, delta);
    }
  });
});

test('Hong Kong profile warning remains visible alongside market and symbol', async (t) => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const symbol = '99999.HK';
    const warning = '国金暂不支持该证券的公司资料和财报';
    handle.render({ children: h(shell.AssetF9View, {
      symbol, assetType: 'stock', mode: 'f9', activeTab: 'materials', watchlists: [],
      snapshot: { symbol, assetType: 'stock', profile: { TRADE_MARKET: '港股 · 日线' }, errors: { profile: warning } },
    }) });
    await flush();
    assert.ok(container.textContent.includes('公司完整档案'));
    assert.ok(container.textContent.includes(symbol));
    assert.ok(container.textContent.includes('港股 · 日线'));
    assert.ok(container.textContent.includes(warning));
  });
});

test('F9 overview offers only connected topics in both stock feeds', async (t) => {
  const { tabsForAssetType, buildF9ViewModel, renderF9OverviewMarkup } = await import('../../app/research_web/ui/asset-f9-view.mjs');
  await withDomHarness(t, async ({ shell, handle, container }) => {
    for (const symbol of ['09988.HK', 'BRK.B.US', '600519.SH']) {
      const snapshot = { symbol, assetType: 'stock' };
      const domestic = symbol.endsWith('.SH');
      const selected = [];
      handle.render({ children: h(shell.AssetF9View, { symbol, snapshot, mode: 'f9', activeTab: 'overview', onTabChange: tab => selected.push(tab) }) });
      await flush();
      const tabs = Array.from(container.querySelectorAll('.rwb-f9-tab'), el => el.getAttribute('data-f9-tab'));
      if (!domestic) assert.deepEqual(tabs, ['overview', 'financials', 'materials']);
      assert.deepEqual(tabs, tabsForAssetType('stock', symbol).map(tab => tab.id));
      for (const feedTab of ['news', 'announcements']) {
        getReactProps(container.querySelector(`[data-f9-feed="${feedTab}"]`)).onClick();
        await flush();
        const html = renderF9OverviewMarkup(buildF9ViewModel(snapshot), { feedTab, loadingNews: true, loadingAnn: true });
        const more = container.querySelector(`.rwb-f9-link[data-f9-tab="${feedTab}"]`);
        assert.equal(Boolean(more), domestic);
        if (domestic) {
          getReactProps(more).onClick();
          assert.equal(selected.at(-1), feedTab);
        }
        assert.equal(html.includes(`data-f9-tab="${feedTab}"`), domestic);
        assert.equal(container.textContent.includes('该市场暂未接入此专题'), !domestic);
        assert.equal(html.includes('该市场暂未接入此专题'), !domestic);
      }
    }
  });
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
      for (const activeTab of ['overview', 'materials']) {
        handle.render({ children: h(shell.AssetF9View, {
          symbol, assetType: 'stock', mode: 'f9', activeTab, watchlists: [], snapshot,
        }) });
        await flush();
        const rows = container.querySelectorAll('.rwb-f9-profile-row, .rwb-f9-kv-row');
        const sources = Array.from(rows).filter((row) => row.textContent.startsWith('行情来源'));
        assert.deepEqual(sources.map((row) => row.textContent), expected ? [`行情来源${expected}`] : [], symbol);
      }
    }
  });
});

test('React F9 consumes the same index coverage and session extremes as the terminal', async t => {
  const { createAssetPageBridge } = await import('../../app/research_web/ui/asset-page-bridge.mjs');
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const route = { asset: 'NASDAQ', assetType: 'index', page: 'assets' };
    const bridge = createAssetPageBridge({ api: {}, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
    const bars = Array.from({ length: 370 }, (_, days) => ({ date: new Date(Date.UTC(2026, 11, 16 - days)).toISOString().slice(0, 10),
      open: 100, high: 106, low: 90, close: 100 })).reverse();
    for (const klineRows of [bars.slice(-99), bars.filter(bar => bar.date.endsWith('-01')), bars]) {
      bridge.assetDataHub.state.data = { symbol: route.asset, assetType: 'index', klineRows,
        quote: { date: '2026-12-17', price: 110, high: 123, low: 80 } };
      const props = bridge.getF9Props();
      handle.render({ children: h(shell.AssetF9View, { ...props, symbol: route.asset, assetType: 'index', mode: 'f9' }) });
      await flush();
      const terminal = assetWorkspaceModel({ section: 'assets', route, assetDataHubState: bridge.assetDataHub.state }).terminalSnapshot;
      const stats = container.querySelectorAll('.rwb-f9-kv-row').map(row => row.textContent).join('|');
      assert.match(stats, /最新点位/);
      if (klineRows === bars) {
        assert.match(stats, /今年以来/);
        assert.match(stats, /近1年最大回撤/);
        for (const label of ['52周高', '52周低']) {
          const value = terminal.quoteCells.find(row => row.label === label).value;
          assert.equal(value, label === '52周高' ? '123.00' : '80.00');
          assert.ok(stats.includes(label + value));
        }
      } else assert.doesNotMatch(stats, /近1年最大回撤|52周|今年以来/);
    }
  });
});

test('React F9 shows old HK stock membership and requests removal only in the selected group', async t => {
  const { createAssetPageBridge } = await import('../../app/research_web/ui/asset-page-bridge.mjs');
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const route = { asset: '09988.HK', assetType: 'stock', page: 'assets' };
    const items = [{ id: 'old', items: [{ asset: '9988.HK', asset_type: 'stock' }] },
      { id: 'adr', items: [{ asset: 'BABA.US', asset_type: 'stock' }] },
      { id: 'other-type', items: [{ asset: route.asset, asset_type: 'etf' }] }];
    const api = { watchlists: async () => ({ items }) };
    const bridge = createAssetPageBridge({ api, root: { querySelector: () => null }, getState: () => ({ route }), render() {}, safeLog() {} });
    await bridge.loadPersonal();
    const calls = [];
    handle.render({ children: h(shell.AssetF9View, { ...bridge.getF9Props(), symbol: route.asset, assetType: 'stock',
      snapshot: { symbol: route.asset, assetType: 'stock' }, mode: 'f9', onToggleWatchlist: payload => calls.push(payload) }) });
    await flush();
    const star = container.querySelector('[data-f9-star-toggle]');
    assert.match(star.textContent, /已自选/);
    getReactProps(star).onClick();
    await flush();
    const old = container.querySelector('[data-f9-wl-id="old"]');
    assert.equal(getReactProps(old)['aria-checked'], true);
    assert.equal(getReactProps(container.querySelector('[data-f9-wl-id="adr"]'))['aria-checked'], false);
    assert.equal(getReactProps(container.querySelector('[data-f9-wl-id="other-type"]'))['aria-checked'], false);
    getReactProps(old).onClick();
    await flush();
    assert.deepEqual(calls.map(c => [c.watchlistId, c.asset, c.remove]), [['old', '09988.HK', true]]);
    assert.equal(items[0].items[0].asset, '9988.HK');
  });
});

test('expired Guojin index shows a dated historical close and historical constituents', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const symbol = 'HSSCYCI.HI';
    const assetType = 'index';
    const snapshot = { symbol, assetType, quote: { date: '2026-08-13', close: 4456.98, open: 4470, yclose: 4474.32, currency: 'CNY' },
      quoteMeta: { frequency: 'daily' }, profile: { discontinued: true, end_date: '2026-08-14', INDEX_CODE: 'hiHSSCYCI', SYMBOL_CODE: 'HSSCYCI', EXPIRE_DATE: '20260814' },
      indexMembers: [{ source_asset: 'hk0700', asset: '00700.HK', effective_from: '2024-01-01' }] };
    for (const mode of ['f5', 'f9']) {
      handle.render({ children: h(shell.AssetF9View, { symbol, assetType, mode, snapshot, activeTab: 'materials' }) });
      await flush();
      assert.match(container.querySelector('.rwb-f9-stamp').textContent, /末值 2026-08-13.*已停编 2026-08-14/);
      assert.doesNotMatch(container.textContent, /最新点位|今开|昨收|日线非实时|当前成分/);
      if (mode === 'f9') {
        assert.match(container.textContent, /历史成分.*1 项/);
        assert.doesNotMatch(container.textContent, /INDEX_CODE|SYMBOL_CODE|EXPIRE_DATE/);
        assert.match(container.textContent, /终止日期2026-08-14/);
      }
    }
  });
});

test('overseas F9 quarterly statement warns when same-provider latest date lags annual report', async t => {
  await withDomHarness(t, async ({ shell, handle, container }) => {
    const symbol = 'BABA.US';
    const snapshot = {
      symbol,
      assetType: 'stock',
      financialsMeta: { provider: 'openbb' },
      financials: [
        { report_date: '2026-03-31', revenue: 148182000, net_profit: 15330000, overseasAnnual: true },
      ],
      statements: {
        'statement:income_statement:annual': {
          provider: 'openbb',
          rows: [{ period_ending: '2026-03-31', total_revenue: 148182000 }],
        },
        'statement:income_statement:quarter': {
          provider: 'openbb',
          rows: [
            { period_ending: '2014-06-30', total_revenue: 15771000 },
            { period_ending: '2014-03-31', total_revenue: 12031000 },
          ],
        },
        'statement:balance_sheet:quarter': {
          provider: 'ext_gjresearch',
          rows: [{ period_ending: '2014-06-30', total_assets: 1000 }],
        },
      },
    };
    handle.render({
      children: h(shell.AssetF9View, {
        symbol,
        assetType: 'stock',
        mode: 'f9',
        snapshot,
        activeTab: 'financials',
      }),
    });
    await flush();
    const text = container.textContent;
    assert.match(text, /该来源（openbb）季度利润表最新截止日为 2014-06-30，早于同来源年报最新期（2026-03-31）/);
    assert.match(text, /不能推定发行人未披露最新季报/);
    assert.doesNotMatch(text, /该来源（ext_gjresearch）季度资产负债表/);
    assert.match(text, /148,182,000/);
    assert.doesNotMatch(text, /1\.48亿/);
  });
});

test('overseas F5 wind rail keeps raw financial amounts with unit-unverified notice and tooltips', async t => {
  const { buildWindRailViewModel } = await import('../../app/research_web/ui/asset-wind-rail.mjs');
  const { assetWorkspaceModel } = await import('../../app/research_web/ui/shell-bridge.mjs');
  const dh = {
    symbol: 'BABA.US',
    assetType: 'stock',
    quote: { close: 83.58, date: '2026-12-17' },
    financialsMeta: { provider: 'openbb' },
    financials: [
      { report_date: '2026-03-31', revenue: 148182000, net_profit: 15330000 },
      { report_date: '2025-03-31', revenue: 138000000, net_profit: 14000000 },
    ],
  };
  const vm = buildWindRailViewModel({ dh });
  assert.equal(vm.financialMatrix.unitNotice, '来源原值，金额单位待核');
  const revRow = vm.financialMatrix.rows.find((row) => row.label === '营业收入');
  const npRow = vm.financialMatrix.rows.find((row) => row.label === '净利润');
  assert.equal(revRow.values[0].text, '148,182,000');
  assert.match(revRow.values[0].tooltip, /来源原值 148,182,000（金额单位待核）/);
  assert.equal(npRow.values[0].text, '15,330,000');
  assert.doesNotMatch(JSON.stringify(vm.financialMatrix), /1\.48亿|1533\.0万/);

  const wsModel = assetWorkspaceModel({
    route: { page: 'assets', asset: 'BABA.US', assetType: 'stock' },
    assetDataHubState: { data: dh },
  });
  const snap = wsModel.terminalSnapshot;
  assert.equal(snap.financialMatrix.overseas, true);
  assert.equal(snap.financialMatrix.unitNotice, '来源原值，金额单位待核');
  assert.equal(snap.financialMatrix.rows[0].values[0], '148,182,000');
  assert.equal(snap.financialMatrix.rows[1].label, '净利润');
  assert.equal(snap.financialMatrix.rows[1].values[0], '15,330,000');

  await withDomHarness(t, async ({ shell, handle, container }) => {
    handle.render({
      children: h(shell.AssetWindRail, {
        vm,
        layoutPref: 'single',
        isDual: false,
        wideViewport: false,
        activeTab: 'basic',
        loadingTab: '',
        orderBookUnit: 'amount',
      }),
    });
    await flush();
    assert.match(container.textContent, /148,182,000/);
    assert.match(container.textContent, /来源原值，金额单位待核/);
    assert.doesNotMatch(container.textContent, /1\.48亿|1533\.0万/);
    const tooltipCells = [...container.querySelectorAll('td[data-tooltip]')].map((el) => el.getAttribute('data-tooltip'));
    assert.ok(tooltipCells.some((tip) => tip.includes('148,182,000') && tip.includes('金额单位待核')));
  });
});
